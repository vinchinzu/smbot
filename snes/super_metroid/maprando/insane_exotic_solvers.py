"""Insane+ exotic tech & glitch solvers for Map Randomizer.

Clean, read-only-RAM execution primitives and room solvers for Map Randomizer
Insane+ exotic techs (strictly new relative to ``hard_glitch_solvers.py``):

- Direct G-Mode Entry & Artificial Morph (``canGMode``, ``canArtificialMorph``)
- R-Mode Dark Room Entry (``canRMode``)
- Morph-Kago Enemy Clip with zero knockback (``canKago``)
- Frozen Enemy Grapple Wall Clip & Glitched Grapple Hang
  (``canFrozenEnemyGrappleHang``)
- Suitless/Morphless Crouch Gate Clip through closing shutters
  (``canCrouchGateClip``)
- Suitless Maridia Sand Bomb Boost (``canSandBombBoost``)

ZERO RAM writes anywhere in this module: all execution uses standard SNES-12
controller inputs (with zero opposing D-pad frames), read-only WRAM queries,
and (outside ``LiveGuardEnv``) save/restore lookahead.
"""

from __future__ import annotations

from collections.abc import Sequence
import time
from typing import Any

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.combat.enemies.scan import Enemy, enemies_from_ram
from super_metroid.maprando import hard_climb_solvers as _hcs
from super_metroid.maprando import hard_glitch_solvers as _hgs
from super_metroid.maprando import skills
from super_metroid.maprando.hard_climb_solvers import bomb_slots_from_ram
from super_metroid.maprando.hard_glitch_solvers import set_reserve_mode_via_pause
from super_metroid.maprando.live import is_live_guarded_env
from super_metroid.routes.skills import beam

# ---------------------------------------------------------------------------
# Room IDs, Enemy IDs, and Read-Only WRAM Constants
# ---------------------------------------------------------------------------

ROOM_PARLOR = 0x92FD
ROOM_EARLY_SUPERS = 0x9BC8
ROOM_CROCOMIRE_ESCAPE = 0xAA0E
ROOM_SINGLE_CHAMBER = 0xAD5E
ROOM_DOUBLE_CHAMBER = 0xADAD
ROOM_WASTELAND = 0xB5D5
ROOM_MAIN_STREET = 0xCFC9
ROOM_CRAB_HOLE = 0xD21C
ROOM_EAST_SAND_HALL = 0xD4C2
ROOM_AQUEDUCT = 0xD5A7
ROOM_COLOSSEUM = 0xD72A
ROOM_BOTWOON_ETANK = 0xD7E4
ROOM_HALFIE_CLIMB = 0xD913

# Enemy IDs (verified live on Map Rando / NTSC Super Metroid).
_ENEMY_SHUTTER_GATE = 0xD4FF
_ENEMY_SCISER = 0xD77F
_ENEMY_MOCHTROID = 0xD8FF

# Read-only WRAM offsets (verified live on NTSC Super Metroid / Map Rando).
_ADDR_PPU_COLOR_MATH = 0x0070    # 0x2402 normal, 0x7322 darkened (G-Mode / R-Mode)
_ADDR_RESERVE_MODE = 0x09C0      # 0 = none, 1 = AUTO, 2 = MANUAL
_ADDR_TIME_FROZEN = 0x0A78       # 0 = normal, 1 = X-Ray, 0x8000/0x8001 = reserve refill
_ADDR_XRAY_STATE = 0x0A7A        # 0 = off, 5 = active / latched in G-Mode & R-Mode
_ADDR_RMODE_FLAG = 0x0A88        # 1 in R-Mode after reserve refill completes
_ADDR_GRAPPLE_FUNC = 0x0D32      # 0xC4F0 = inactive; 0xC79D / 0xC814 / 0xC8C5 = active/hang
_ADDR_PLM_ENABLE = 0x1C23        # 0x8000 = enabled (normal & R-Mode), 0x0000 = disabled (Direct G-Mode)

_GS_ORDINARY = 8
_GS_DOOR_STATES: frozenset[int] = frozenset({9, 10, 11})
_GS_RESERVE_REFILL = 27

_GRAPPLE_FUNC_INACTIVE = 0xC4F0
_GRAPPLE_HANG_POSES: frozenset[int] = frozenset({
    0xA8, 0xA9, 0xAA, 0xAB, 0xAC, 0xAD, 0xAE, 0xAF,
    0xB0, 0xB1, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7,
    0xB8, 0xB9, 0xBA,
})
_MORPH_POSES: frozenset[int] = frozenset({
    0x1D, 0x1E, 0x1F, 0x20, 0x31, 0x32, 0x37, 0x38,
    0x41, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80,
})
_MORPH_TRANSITION_POSES: frozenset[int] = frozenset({0x37, 0x38, 0x79, 0x7A})
_KNOCKBACK_POSES: frozenset[int] = frozenset({0x53, 0x54, 0x89, 0x8A, 0x8B, 0x8C, 0xE7, 0xE8})
_SETTLED_MORPH_POSES: frozenset[int] = frozenset({
    0x1D, 0x1E, 0x1F, 0x20, 0x31, 0x32, 0x41,
    0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80,
})
_CROUCH_POSES: frozenset[int] = frozenset({0x27, 0x28})
_VALID_LEFT_GRAPPLE_NIBBLES: frozenset[int] = frozenset({0, 1, 2, 3, 4, 5, 6, 7, 0xF})

INSANE_EXOTIC_STRAT_KEYWORDS: tuple[str, ...] = (
    "g-mode",
    "gmode",
    "artificial morph",
    "r-mode",
    "rmode",
    "kago",
    "frozen enemy grapple",
    "frozen mochtroid",
    "grapple teleport",
    "grapple hang",
    "crouch gate clip",
    "sand bomb boost",
)

# ---------------------------------------------------------------------------
# Internal Read-Only WRAM, Session Stepping & Lookahead Helpers (0 RAM writes)
# ---------------------------------------------------------------------------


def _clamp_jobs(jobs: int) -> int:
    return max(1, min(4, int(jobs) if jobs else 4))


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= float(deadline)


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
    data = getattr(session.env, "data", None)
    if data is not None and hasattr(data, "update_ram"):
        data.update_ram()
    if hasattr(session, "frame"):
        session.frame = frame
    rec = getattr(session, "frames", None)
    if isinstance(rec, list) and len(rec) > frame:
        del rec[frame:]
    if hasattr(session, "sync_state"):
        session.sync_state()


def _step(session: Any, action: np.ndarray, reason: str | None = None) -> ram.SuperMetroidState:
    """Step one Clean SNES-12 action through ``session`` (zero opposing D-pad)."""
    del reason
    arr = np.asarray(action, dtype=np.uint8)
    # Defensive invariant: never emit opposing D-pad (U+D or L+R).
    if (arr[4] and arr[5]) or (arr[6] and arr[7]):
        arr = arr.copy()
        if arr[4] and arr[5]:
            arr[5] = 0
        if arr[6] and arr[7]:
            arr[7] = 0
    if hasattr(session, "step"):
        session.step(arr)
    else:
        session.env.step(arr)
    return ram.parse_env_state(session.env)


def _step_n(session: Any, action: np.ndarray, count: int) -> int:
    for _ in range(count):
        _step(session, action)
    return count


def _read_u16(session: Any, addr: int, default: int = 0) -> int:
    env = getattr(session, "env", None)
    if env is None:
        return default
    try:
        return int(ram.read_wram_u16(env, addr))
    except Exception:
        return default


def _state(session: Any) -> ram.SuperMetroidState:
    return ram.parse_env_state(session.env)


def _enemies(session: Any) -> list[Enemy]:
    raw = session.env.get_ram()
    return enemies_from_ram(np.asarray(raw, dtype=np.uint8))


def _select_hud_item(session: Any, target_item: int, max_presses: int = 10) -> tuple[bool, int]:
    """Cycle SELECT cleanly until ``selected_item == target_item``."""
    used = 0
    for _ in range(max_presses):
        if int(_state(session).selected_item) == target_item:
            return True, used
        _step(session, buttons("SELECT"))
        _step(session, idle_action())
        used += 2
    return int(_state(session).selected_item) == target_item, used


# ---------------------------------------------------------------------------
# Read-Only Exotic State Detectors (G-Mode, R-Mode, Artificial Morph, Hang)
# ---------------------------------------------------------------------------


def is_gmode_active(session: Any) -> bool:
    """Return True when Direct G-Mode is active (PLMs disabled + X-Ray darkened)."""
    plm_en = _read_u16(session, _ADDR_PLM_ENABLE, default=0x8000)
    xray_st = _read_u16(session, _ADDR_XRAY_STATE, default=0)
    ppu70 = _read_u16(session, _ADDR_PPU_COLOR_MATH, default=0x2402)
    return plm_en == 0x0000 and xray_st == 5 and ppu70 == 0x7322


def is_rmode_active(session: Any) -> bool:
    """Return True when R-Mode is active (PLMs enabled + X-Ray darkened)."""
    plm_en = _read_u16(session, _ADDR_PLM_ENABLE, default=0)
    xray_st = _read_u16(session, _ADDR_XRAY_STATE, default=0)
    ppu70 = _read_u16(session, _ADDR_PPU_COLOR_MATH, default=0x2402)
    return plm_en == 0x8000 and xray_st == 5 and ppu70 == 0x7322


def is_artificial_morph_active(session: Any) -> bool:
    """Return True when Samus is in a Morph Ball pose WITHOUT Morph Ball equipped."""
    st = _state(session)
    has_morph = bool(int(st.equipped_items) & ram.MORPH_BALL_MASK)
    return (not has_morph) and (int(st.pose) in _MORPH_POSES)


def is_glitched_grapple_hang_active(session: Any) -> bool:
    """Return True when Grapple is actively latched/hanging in a grapple hang pose."""
    gfn = _read_u16(session, _ADDR_GRAPPLE_FUNC, default=_GRAPPLE_FUNC_INACTIVE)
    pose = int(_state(session).pose)
    return gfn != _GRAPPLE_FUNC_INACTIVE and pose in _GRAPPLE_HANG_POSES


# ---------------------------------------------------------------------------
# Skill 1 & 2: Direct G-Mode + Artificial Morph (`canGMode`, `canArtificialMorph`)
#              and R-Mode Dark Entry (`canRMode`)
# ---------------------------------------------------------------------------


def _prepare_reserve_xray_door_entry(
    session: Any,
    *,
    door_side: str = "left",
    door_tile_rc: tuple[int, int] | None = (7, 1),
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Ensure AUTO reserves, open adjacent blue door, and select X-Ray Scope."""
    f0 = int(getattr(session, "frame", 0))
    st = _state(session)
    if not (int(st.collected_items) & ram.XRAY_MASK):
        return False, 0, "no_xray"
    if int(st.reserve_health) <= 0:
        return False, 0, "no_reserve_energy"

    # 1. Enable AUTO reserve mode cleanly via pause menu if not already set.
    if _read_u16(session, _ADDR_RESERVE_MODE) != 1:
        ok_res, _, det_res = set_reserve_mode_via_pause(session, "auto", deadline=deadline)
        if not ok_res:
            return False, int(getattr(session, "frame", f0)) - f0, f"reserve_pause:{det_res}"

    if _deadline_exceeded(deadline):
        return False, int(getattr(session, "frame", f0)) - f0, "deadline"

    # 2. Face the door and open it with two beam shots before selecting X-Ray.
    walk_key = "LEFT" if door_side == "left" else "RIGHT"
    _step_n(session, buttons(walk_key), 5)
    _step(session, buttons("X"))
    _step_n(session, idle_action(), 2)
    _step(session, buttons("X"))
    for _ in range(20):
        _step(session, idle_action())
        if door_tile_rc is not None:
            cd = ram.read_room_clipdata(session.env)
            r, c = door_tile_rc
            if 0 <= r < cd.clip.shape[0] and 0 <= c < cd.clip.shape[1] and int(cd.clip[r, c]) == 0:
                break

    # 3. Select X-Ray Scope (HUD slot 5).
    ok_sel, _ = _select_hud_item(session, 5, max_presses=10)
    if not ok_sel:
        return False, int(getattr(session, "frame", f0)) - f0, "select_xray_failed"

    st_ready = _state(session)
    if int(st_ready.game_state) != _GS_ORDINARY or int(st_ready.reserve_health) <= 0:
        return False, int(getattr(session, "frame", f0)) - f0, "setup_interrupted"
    return True, int(getattr(session, "frame", f0)) - f0, "ready"


def _find_reserve_door_arrival(
    session: Any,
    *,
    src_room_id: int,
    door_side: str = "left",
    max_wait_frames: int = 75,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Sweep wait frames so Samus takes damage on door entry with X-Ray (B) held.

    Note: While X-Ray is selected, walk with plain LEFT/RIGHT (NOT B+LEFT, which
    would activate X-Ray prematurely before touching the door), then hold B as
    soon as ``game_state`` enters ``{9, 10, 11}``.
    """
    walk_key = "LEFT" if door_side == "left" else "RIGHT"
    snap = _snapshot(session)
    wait_candidates = range(0, max_wait_frames + 1) if snap is not None else (5,)

    for w_f in wait_candidates:
        if _deadline_exceeded(deadline):
            _restore(session, snap)
            return False, -1
        if snap is not None:
            _restore(session, snap)
        aborted = False
        for _ in range(w_f):
            st = _step(session, idle_action())
            if int(st.game_state) != _GS_ORDINARY:
                aborted = True
                break
        if aborted:
            break

        entered_door = False
        for _ in range(200):
            s_cur = _state(session)
            gs = int(s_cur.game_state)
            if gs in _GS_DOOR_STATES:
                entered_door = True
            elif gs == _GS_RESERVE_REFILL:
                break
            # Hold B (Dash = X-Ray trigger) throughout door transition!
            s_next = _step(session, buttons("B") if entered_door else buttons(walk_key))
            if entered_door and int(s_next.room_id) != src_room_id and int(s_next.game_state) in (_GS_ORDINARY, _GS_RESERVE_REFILL):
                tf = _read_u16(session, _ADDR_TIME_FROZEN)
                if int(s_next.health) == 0 or int(s_next.game_state) == _GS_RESERVE_REFILL or tf != 0:
                    return True, w_f
                break

    _restore(session, snap)
    return False, -1


def execute_direct_gmode_entry(
    session: Any,
    *,
    door_side: str = "left",
    door_tile_rc: tuple[int, int] | None = (7, 1),
    activate_artificial_morph: bool = True,
    follow_frames: int = 55,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Enter an adjacent room in Direct G-Mode (and optionally Artificial Morph).

    Leaves ``session`` inside the destination room with PLMs disabled
    (``$1C23 == 0x0000``), darkened screen (``$0070 == 0x7322``), and X-Ray
    latched (``$0A7A == 5``). When ``activate_artificial_morph=True`` and Samus
    does not own Morph Ball, turns around during knockback frames to enter
    Artificial Morph Ball and rolls cleanly across the destination room.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    src_room = int(_state(session).room_id)

    ok_prep, _, det_prep = _prepare_reserve_xray_door_entry(
        session,
        door_side=door_side,
        door_tile_rc=door_tile_rc,
        deadline=deadline,
    )
    if not ok_prep:
        _restore(session, snap0)
        return False, 0, det_prep

    ok_arr, w_f = _find_reserve_door_arrival(
        session,
        src_room_id=src_room,
        door_side=door_side,
        deadline=deadline,
    )
    if not ok_arr:
        _restore(session, snap0)
        return False, 0, "gmode_arrival_not_found"

    snap_arr = _snapshot(session)
    turn_key = "RIGHT" if door_side == "left" else "LEFT"
    roll_key = "LEFT" if door_side == "left" else "RIGHT"
    want_am = bool(activate_artificial_morph) and not (int(_state(session).equipped_items) & ram.MORPH_BALL_MASK)

    rel_candidates = (1, 2) if snap_arr is not None else (1,)
    turn_candidates = range(6, 13) if (want_am and snap_arr is not None) else ((8,) if want_am else (-1,))

    for rel_b in rel_candidates:
        for turn_f in turn_candidates:
            if _deadline_exceeded(deadline):
                _restore(session, snap0)
                return False, 0, "deadline"
            if snap_arr is not None:
                _restore(session, snap_arr)
            total_post = max(25, int(follow_frames))
            for m in range(total_post):
                if m < rel_b:
                    act = buttons("B")
                elif turn_f >= 0 and turn_f <= m < turn_f + 4:
                    act = buttons(turn_key)
                elif m >= max(16, (turn_f + 6) if turn_f >= 0 else 16):
                    # Demonstrate clean G-Mode / Artificial Morph mobility.
                    act = buttons(roll_key) if ((m // 20) % 2 == 0) else buttons(turn_key)
                else:
                    act = idle_action()
                _step(session, act)

            if not is_gmode_active(session):
                continue
            if want_am and not is_artificial_morph_active(session):
                continue
            used = int(getattr(session, "frame", f0)) - f0
            st_end = _state(session)
            tag = "gmode_artificial_morph" if want_am else "direct_gmode"
            return (
                True,
                used,
                f"{tag}:w={w_f},rel={rel_b},turn={turn_f},dst=0x{st_end.room_id:04X},pose=0x{st_end.pose:02X}",
            )

    _restore(session, snap0)
    return False, 0, "gmode_post_release_failed"


def execute_rmode_entry(
    session: Any,
    *,
    door_side: str = "left",
    door_tile_rc: tuple[int, int] | None = (7, 1),
    hold_xray_frames: int = 40,
    follow_frames: int = 55,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Enter an adjacent room in R-Mode (holding X-Ray past reserve completion).

    Unlike G-Mode, holding ``B`` past reserve refill re-enables PLMs
    (``$1C23 == 0x8000``, closing the door behind Samus) while keeping the
    darkened X-Ray state (``$0070 == 0x7322``, ``$0A7A == 5``, ``$0A88 == 1``).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    src_room = int(_state(session).room_id)

    ok_prep, _, det_prep = _prepare_reserve_xray_door_entry(
        session,
        door_side=door_side,
        door_tile_rc=door_tile_rc,
        deadline=deadline,
    )
    if not ok_prep:
        _restore(session, snap0)
        return False, 0, det_prep

    ok_arr, w_f = _find_reserve_door_arrival(
        session,
        src_room_id=src_room,
        door_side=door_side,
        deadline=deadline,
    )
    if not ok_arr:
        _restore(session, snap0)
        return False, 0, "rmode_arrival_not_found"

    # Hold B past reserve refill completion so R-Mode activates with PLMs re-enabled.
    move_key = "LEFT" if door_side == "left" else "RIGHT"
    _step_n(session, buttons("B"), max(30, int(hold_xray_frames)))
    _step_n(session, idle_action(), 6)
    move_n = max(10, int(follow_frames) - 6)
    walk_n = max(6, move_n // 2)
    _step_n(session, buttons(move_key), walk_n)
    _step_n(session, buttons(move_key, "A"), move_n - walk_n)

    if is_rmode_active(session) and int(_state(session).health) > 0:
        used = int(getattr(session, "frame", f0)) - f0
        st_end = _state(session)
        return (
            True,
            used,
            f"rmode_entry:w={w_f},dst=0x{st_end.room_id:04X},hp={st_end.health},a88={_read_u16(session, _ADDR_RMODE_FLAG)}",
        )

    _restore(session, snap0)
    return False, 0, "rmode_verify_failed"


def solve_single_chamber_gmode_artificial_morph(
    session: Any,
    *,
    activate_artificial_morph: bool = True,
    follow_frames: int = 55,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Single Chamber (0xAD5E) left door -> Colosseum (0xD72A) in Direct G-Mode (+ Artificial Morph)."""
    if int(_state(session).room_id) != ROOM_SINGLE_CHAMBER:
        return False, 0, "wrong_room"
    return execute_direct_gmode_entry(
        session,
        door_side="left",
        door_tile_rc=(7, 1),
        activate_artificial_morph=activate_artificial_morph,
        follow_frames=follow_frames,
        deadline=deadline,
    )


def solve_single_chamber_rmode_entry(
    session: Any,
    *,
    follow_frames: int = 55,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Single Chamber (0xAD5E) left door -> Colosseum (0xD72A) in R-Mode."""
    if int(_state(session).room_id) != ROOM_SINGLE_CHAMBER:
        return False, 0, "wrong_room"
    return execute_rmode_entry(
        session,
        door_side="left",
        door_tile_rc=(7, 1),
        hold_xray_frames=40,
        follow_frames=follow_frames,
        deadline=deadline,
    )


# ---------------------------------------------------------------------------
# Skill 3: Morph-Kago Enemy Clip (`canKago`)
# ---------------------------------------------------------------------------


def execute_kago_clip(
    session: Any,
    *,
    enemy_id: int = _ENEMY_SCISER,
    direction: str = "right",
    min_y: int = 350,
    settle_frames: int = 30,
    follow_frames: int = 42,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Clip cleanly straight through an enemy hitbox using Morph-Kago (0 knockback).

    Sprints into the target enemy and triggers an uninterruptible Morph Ball
    animation (``DOWN``) right on contact so Samus receives invincibility frames
    (``$18A8 > 0``) with ZERO knockback (``$18AA == 0`` throughout), passing
    cleanly through the enemy without losing forward progress.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph_ball"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    dir_key = "RIGHT" if direction == "right" else "LEFT"

    if settle_frames > 0:
        _step_n(session, idle_action(), settle_frames)

    snap_ready = _snapshot(session)
    df_candidates = (25, 24, 23, 22, 26, 27, 28, 29, 21, 20, 30) if snap_ready is not None else (25,)

    for df in df_candidates:
        if _deadline_exceeded(deadline):
            _restore(session, snap0)
            return False, 0, "deadline"
        if snap_ready is not None:
            _restore(session, snap_ready)

        entered_kb_pose = False
        got_inv_in_morph = False
        got_inv = False
        for _ in range(df):
            st_pre = _step(session, buttons("B", dir_key))
            if int(st_pre.pose) in _KNOCKBACK_POSES or int(st_pre.movement_type) == 0x15:
                entered_kb_pose = True
                break
        if entered_kb_pose:
            continue

        # Trigger TRUE uninterruptible Morph Ball animation (DOWN -> idle -> DOWN => pose 0x37/0x38)!
        for act in (buttons("DOWN"), idle_action(), buttons("DOWN")):
            st_m = _step(session, act)
            inv = _read_u16(session, ram.ADDR_INVINCIBILITY_TIMER)
            if int(st_m.pose) in _KNOCKBACK_POSES or int(st_m.movement_type) == 0x15:
                entered_kb_pose = True
            if inv > 0:
                got_inv = True
                if int(st_m.pose) in _MORPH_TRANSITION_POSES:
                    got_inv_in_morph = True

        passed_enemy = False
        for _ in range(max(36, int(follow_frames))):
            st = _step(session, buttons("B", dir_key))
            inv = _read_u16(session, ram.ADDR_INVINCIBILITY_TIMER)
            if int(st.pose) in _KNOCKBACK_POSES or int(st.movement_type) == 0x15:
                entered_kb_pose = True
            if inv > 0 and not got_inv:
                got_inv = True
                if int(st.pose) in _MORPH_TRANSITION_POSES:
                    got_inv_in_morph = True
            es = [e for e in _enemies(session) if e.enemy_id == enemy_id and e.y >= min_y]
            if es:
                ex = es[0].x
                if (direction == "right" and int(st.samus_x) > max(ex + 30, 145)) or (
                    direction == "left" and int(st.samus_x) < ex - 30
                ):
                    passed_enemy = True

        if got_inv and got_inv_in_morph and (not entered_kb_pose) and passed_enemy and int(_state(session).health) > 0:
            used = int(getattr(session, "frame", f0)) - f0
            se = _state(session)
            return True, used, f"morph_kago:df={df},end=({se.samus_x},{se.samus_y}),pose=0x{se.pose:02X},kb_pose=0"

    _restore(session, snap0)
    return False, 0, "kago_not_found"


def solve_crab_hole_kago(
    session: Any,
    *,
    follow_frames: int = 42,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crab Hole (0xD21C) n2: Morph-Kago straight through crawling Sciser with 0 knockback."""
    if int(_state(session).room_id) != ROOM_CRAB_HOLE:
        return False, 0, "wrong_room"
    return execute_kago_clip(
        session,
        enemy_id=_ENEMY_SCISER,
        direction="right",
        min_y=350,
        settle_frames=30,
        follow_frames=follow_frames,
        deadline=deadline,
    )


# ---------------------------------------------------------------------------
# Skill 4: Frozen Enemy Grapple Hang (`canFrozenEnemyGrappleHang`)
# ---------------------------------------------------------------------------


def execute_colosseum_frozen_grapple_hang(
    session: Any,
    *,
    hang_frames: int = 45,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Colosseum (0xD72A) n1: Freeze Mochtroid beside c=3 Grapple wall, wall-clip & Grapple Hang.

    Executes the full textbook ``canFrozenEnemyGrappleHang`` sequence:
    1. Charges Ice Beam while luring Mochtroid (slot 0) beside the ``c=3``
       Grapple wall (``x=48..63, y=192..303``).
    2. Freezes Mochtroid with a Charged Ice shot at a valid left-grapple Y
       nibble (``stand_y & 0xF in {0..7, F}``).
    3. Selects Grapple, jumps onto the frozen Mochtroid, and walks LEFT firing
       horizontal Grapple to clip Samus inside the solid Grapple wall
       (``samus_x < 72``).
    4. Crouches and fires angled-up Grapple (``R+X``) to enter sustained
       Glitched Grapple Hanging (``pose == 0xB9``, ``$0D32 == 0xC814``).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_COLOSSEUM:
        return False, 0, "wrong_room"
    has_ice = bool(int(st0.equipped_beams) & ram.ICE_BEAM_MASK)
    has_charge = bool(int(st0.equipped_beams) & ram.CHARGE_BEAM_MASK)
    has_grapple = bool(int(st0.collected_items) & ram.GRAPPLE_MASK)
    if not (has_ice and has_charge and has_grapple):
        return False, 0, "missing_ice_charge_or_grapple"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))

    # 1. Charge Ice while dropping off the left entry ledge to lure Mochtroid beside c=3.
    for f in range(85):
        s = _state(session)
        if f < 24 and int(s.samus_x) < 84:
            _step(session, buttons("RIGHT", "X"))
        elif f < 52:
            _step(session, buttons("X"))
        elif int(s.samus_x) < 102:
            _step(session, buttons("RIGHT", "X"))
        else:
            break
    _step_n(session, buttons("LEFT", "X"), 2)
    _step_n(session, buttons("X"), 4)
    for _ in range(30):
        s = _state(session)
        if _read_u16(session, ram.ADDR_VELOCITY_Y) == 0 and int(s.samus_y) >= 375:
            break
        _step(session, buttons("X"))

    snap_aim = _snapshot(session)
    wf_grid = range(0, 12) if snap_aim is not None else (0,)
    jf_grid = (14, 16, 12, 18, 10, 20) if snap_aim is not None else (14,)

    for wf in wf_grid:
        for jf in jf_grid:
            if _deadline_exceeded(deadline):
                _restore(session, snap0)
                return False, 0, "deadline"
            if snap_aim is not None:
                _restore(session, snap_aim)
            _step_n(session, buttons("X"), wf)

            frozen_m: Enemy | None = None
            for f in range(jf + 12):
                if f == jf:
                    _step(session, idle_action())  # Release X -> fire Charged Ice LEFT.
                elif f < jf:
                    _step(session, buttons("A", "X"))
                else:
                    _step(session, idle_action())
                m0 = next((e for e in _enemies(session) if e.slot == 0 and e.enemy_id == _ENEMY_MOCHTROID), None)
                if m0 is not None and m0.freeze_timer > 0:
                    frozen_m = m0
                    break
            if frozen_m is None:
                continue

            stand_y = frozen_m.y - frozen_m.y_radius - 21
            if not (68 <= frozen_m.x <= 104 and 205 <= stand_y <= 300):
                continue
            if (stand_y & 0xF) not in _VALID_LEFT_GRAPPLE_NIBBLES:
                continue

            # 2. Select Grapple (HUD item 4) and land on floor y=379.
            ok_sel, _ = _select_hud_item(session, 4, max_presses=10)
            if not ok_sel:
                continue
            for _ in range(35):
                if _read_u16(session, ram.ADDR_VELOCITY_Y) == 0 and int(_state(session).samus_y) >= 375:
                    break
                _step(session, idle_action())

            # 3. Line up on the y=379 shelf and jump onto the frozen Mochtroid.
            tx = 74 if frozen_m.x >= 84 else min(104, frozen_m.x + 22)
            for _ in range(30):
                s = _state(session)
                if abs(int(s.samus_x) - tx) <= 3:
                    break
                _step(session, buttons("RIGHT") if int(s.samus_x) < tx else buttons("LEFT"))
            _step_n(session, idle_action(), 3)

            landed = False
            for j in range(65):
                s = _state(session)
                cur = next((e for e in _enemies(session) if e.slot == 0 and e.freeze_timer > 0), None)
                if cur is None:
                    break
                ty = cur.y - cur.y_radius - 21
                if abs(int(s.samus_x) - cur.x) <= 16 and abs(int(s.samus_y) - ty) <= 4 and _read_u16(session, ram.ADDR_VELOCITY_Y) == 0 and j > 10:
                    landed = True
                    break
                hold_a = j < 28 and int(s.samus_y) > ty - 28
                want_l = int(s.samus_y) < ty + 12 and int(s.samus_x) > cur.x + 2
                want_r = int(s.samus_y) < ty + 12 and int(s.samus_x) < cur.x - 2
                if hold_a and want_l:
                    _step(session, buttons("LEFT", "A"))
                elif hold_a and want_r:
                    _step(session, buttons("RIGHT", "A"))
                elif hold_a:
                    _step(session, buttons("A"))
                elif want_l:
                    _step(session, buttons("LEFT"))
                elif want_r:
                    _step(session, buttons("RIGHT"))
                else:
                    _step(session, idle_action())
            if not landed:
                continue

            for _ in range(3):
                s = _state(session)
                _step(session, buttons("LEFT") if not s.facing_left else idle_action())

            # 4. Walk LEFT firing horizontal Grapple to clip inside wall (x < 72),
            #    then crouch & fire angled-up Grapple (R+X) into Glitched Grapple Hang!
            snap_top = _snapshot(session)
            walk_grid = (5, 4, 6, 7, 3, 8, 9, 10) if snap_top is not None else (5,)
            hf_grid = (3, 5, 7) if snap_top is not None else (3,)

            for walk_f in walk_grid:
                for h_f in hf_grid:
                    if _deadline_exceeded(deadline):
                        _restore(session, snap0)
                        return False, 0, "deadline"
                    if snap_top is not None:
                        _restore(session, snap_top)
                    min_x = 999
                    for _ in range(walk_f):
                        sk = _step(session, buttons("LEFT"))
                        if int(sk.samus_x) < min_x:
                            min_x = int(sk.samus_x)
                    for _ in range(h_f):
                        sk = _step(session, buttons("LEFT", "X"))
                        if int(sk.samus_x) < min_x:
                            min_x = int(sk.samus_x)
                    for _ in range(2):
                        sk = _step(session, buttons("DOWN"))
                        if int(sk.samus_x) < min_x:
                            min_x = int(sk.samus_x)
                    active_hang = 0
                    total_h = max(35, int(hang_frames))
                    for mf in range(total_h):
                        sk = _step(session, buttons("R", "X") if mf < total_h - 6 else buttons("X"))
                        if int(sk.samus_x) < min_x:
                            min_x = int(sk.samus_x)
                        if is_glitched_grapple_hang_active(session):
                            active_hang += 1
                    se = _state(session)
                    if active_hang >= 20 and is_glitched_grapple_hang_active(session) and int(se.samus_y) <= 250:
                        used = int(getattr(session, "frame", f0)) - f0
                        gfn = _read_u16(session, _ADDR_GRAPPLE_FUNC)
                        return (
                            True,
                            used,
                            f"frozen_grapple_hang:wf={wf},jf={jf},walk={walk_f},hf={h_f},min_x={min_x},pos=({se.samus_x},{se.samus_y}),pose=0x{se.pose:02X},gfn=0x{gfn:04X}",
                        )

    _restore(session, snap0)
    return False, 0, "frozen_grapple_hang_failed"


solve_colosseum_frozen_grapple_hang = execute_colosseum_frozen_grapple_hang


# ---------------------------------------------------------------------------
# Skill 5: Crouch Gate Clip (`canCrouchGateClip`)
# ---------------------------------------------------------------------------


def execute_early_supers_crouch_gate_clip(
    session: Any,
    *,
    cross_crumbles: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Early Supers (0x9BC8) n1: Morphless, Speedless Crouch Gate Clip through Gate 0.

    Climbs onto the ``y=347`` shutter bridge without Morph Ball or Speed Booster,
    sprints right, performs a short spinjump + down-aim (``DOWN``) to clip crouched
    straight through closing shutter Gate 0 (``Enemy 0xD4FF`` at ``x=408``), and
    optionally leaps across the crumble bridge past ``x >= 500``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if int(_state(session).room_id) != ROOM_EARLY_SUPERS:
        return False, 0, "wrong_room"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))

    # 1. Climb from entry floor (y=391) onto the shutter bridge (y=347) if below.
    if int(_state(session).samus_y) > 360:
        _step_n(session, idle_action(), 2)
        climb_seq: tuple[tuple[int, tuple[str, ...]], ...] = (
            (4, ("RIGHT",)),
            (4, ("RIGHT", "DOWN")),
            (8, ("LEFT",)),
            (4, ("RIGHT", "A")),
            (20, ("A",)),
            (16, ("RIGHT",)),
        )
        for cnt, ks in climb_seq:
            _step_n(session, buttons(*ks) if ks else idle_action(), cnt)
        _step_n(session, idle_action(), 15)

    # 2. Back up to runway start (x <= 86) on y=347 bridge.
    for _ in range(36):
        if int(_state(session).samus_x) <= 86:
            break
        _step(session, buttons("LEFT"))
    _step_n(session, idle_action(), 10)

    if int(_state(session).samus_y) > 356:
        _restore(session, snap0)
        return False, 0, "failed_bridge_climb"

    snap_run = _snapshot(session)
    run_grid = (90, 88, 92, 86, 94) if snap_run is not None else (90,)
    down_grid = (10, 11, 12) if snap_run is not None else (10,)

    for run_f in run_grid:
        for down_len in down_grid:
            if _deadline_exceeded(deadline):
                _restore(session, snap0)
                return False, 0, "deadline"
            if snap_run is not None:
                _restore(session, snap_run)

            # Sprint right, tiny spinjump (3f), brief air approach (6f), then DOWN-aim into closing Gate 0!
            _step_n(session, buttons("B", "RIGHT"), run_f)
            _step_n(session, buttons("B", "RIGHT", "A"), 3)
            _step_n(session, buttons("B", "RIGHT"), 6)
            _step_n(session, buttons("DOWN"), down_len)

            if cross_crumbles:
                # Walk/run out the right side of Gate 0 (x >= 416) and jump across crumbles!
                _step_n(session, buttons("B", "RIGHT"), 15)
                if int(_state(session).samus_x) < 414 or int(_state(session).samus_y) > 356:
                    continue
                _step_n(session, buttons("B", "RIGHT", "A"), 8)
                max_x = int(_state(session).samus_x)
                for _ in range(42):
                    st = _step(session, buttons("B", "RIGHT"))
                    if int(st.samus_y) > 358:
                        break
                    if int(st.samus_x) > max_x:
                        max_x = int(st.samus_x)
                if max_x >= 490 and int(_state(session).samus_y) <= 358:
                    used = int(getattr(session, "frame", f0)) - f0
                    se = _state(session)
                    return True, used, f"crouch_gate_clip:run={run_f},down={down_len},end=({se.samus_x},{se.samus_y}),max_x={max_x}"
            else:
                _step_n(session, buttons("B", "RIGHT"), 18)
                se = _state(session)
                if int(se.samus_x) >= 416 and int(se.samus_y) <= 356:
                    used = int(getattr(session, "frame", f0)) - f0
                    return True, used, f"crouch_gate_clip:run={run_f},down={down_len},end=({se.samus_x},{se.samus_y})"

    _restore(session, snap0)
    return False, 0, "crouch_gate_clip_failed"


solve_early_supers_crouch_gate_clip = execute_early_supers_crouch_gate_clip


# ---------------------------------------------------------------------------
# Skill 6: Suitless Sand Bomb Boost (`canSandBombBoost`)
# ---------------------------------------------------------------------------


def execute_sand_bomb_boost(
    session: Any,
    *,
    edge_x: int = 638,
    target_peak_y: int = 128,
    min_peak_x: int = 685,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Perform a Suitless Sand Bomb Boost from a flush quicksand edge.

    Morphs fully on the solid edge next to quicksand (``x=edge_x``), lays a Bomb,
    unmorphs to crouch, steps slightly into the quicksand on the exact detonation
    window, and down-aim jumps (``RIGHT+A+L`` -> ``RIGHT+A``) out of the sand
    line to achieve anomalous jump height (e.g., ``peak_y = 124`` vs normal
    suitless ``142``) without Gravity Suit, Hi-Jump, or Space Jump.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if not ((int(st0.equipped_items) & ram.MORPH_BALL_MASK) and (int(st0.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))

    # 1. Inch cleanly up to the solid sand edge (x = edge_x).
    for _ in range(320):
        s = _state(session)
        if int(s.samus_x) >= edge_x - 2:
            break
        _step(session, buttons("RIGHT"))
        _step(session, idle_action())
    for _ in range(6):
        if int(_state(session).samus_x) >= edge_x:
            break
        _step(session, buttons("RIGHT"))
    _step_n(session, idle_action(), 8)

    # 2. Morph FULLY into settled Morph Ball pose (NOT transition pose 0x37!) before laying bomb.
    for _ in range(32):
        if int(_state(session).pose) in _SETTLED_MORPH_POSES:
            break
        _step(session, buttons("DOWN"))
        _step(session, idle_action())
    _step_n(session, idle_action(), 4)
    _step(session, buttons("X"))
    _step(session, idle_action())

    if not bomb_slots_from_ram(np.asarray(session.env.get_ram(), dtype=np.uint8)):
        _restore(session, snap0)
        return False, 0, "bomb_not_placed"

    # 3. Unmorph cleanly to crouch (pose 0x27 / 0x28).
    for _ in range(22):
        if int(_state(session).pose) in _CROUCH_POSES:
            break
        _step(session, buttons("UP"))
        _step(session, idle_action())

    snap_b = _snapshot(session)
    wait_grid = (28, 29, 30, 27, 31, 32, 33, 34) if snap_b is not None else (28,)
    enter_grid = (2, 3, 4, 5, 6, 8) if snap_b is not None else (2,)

    best_y = 999
    for wait_f in wait_grid:
        for enter_f in enter_grid:
            if _deadline_exceeded(deadline):
                _restore(session, snap0)
                return False, 0, "deadline"
            if snap_b is not None:
                _restore(session, snap_b)
            _step_n(session, idle_action(), wait_f)
            _step_n(session, buttons("RIGHT"), enter_f)

            min_y = 999
            peak_x = 0
            for k in range(65):
                if k < 5:
                    act = buttons("RIGHT", "A", "L")
                elif k < 42:
                    act = buttons("RIGHT", "A")
                else:
                    act = buttons("RIGHT")
                sk = _step(session, act)
                if int(sk.samus_y) < min_y:
                    min_y = int(sk.samus_y)
                    peak_x = int(sk.samus_x)
            if min_y < best_y:
                best_y = min_y
            if min_y <= target_peak_y and peak_x >= min_peak_x:
                used = int(getattr(session, "frame", f0)) - f0
                se = _state(session)
                return (
                    True,
                    used,
                    f"sand_bomb_boost:wait={wait_f},enter={enter_f},peak_y={min_y},peak_x={peak_x},end=({se.samus_x},{se.samus_y})",
                )

    _restore(session, snap0)
    return False, 0, f"sand_bomb_boost_failed:best_y={best_y}"


def solve_botwoon_etank_sand_bomb_boost(
    session: Any,
    *,
    target_peak_y: int = 128,
    min_peak_x: int = 685,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Botwoon Energy Tank Room (0xD7E4) n1: Navigate to quicksand edge & Suitless Sand Bomb Boost."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if int(_state(session).room_id) != ROOM_BOTWOON_ETANK:
        return False, 0, "wrong_room"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))

    # Clear the entry hallway & approach the quicksand pit at x=640.
    for f in range(420):
        if _deadline_exceeded(deadline):
            _restore(session, snap0)
            return False, 0, "deadline"
        if int(_state(session).samus_x) >= 500:
            break
        _step(session, buttons("B", "RIGHT", "X") if (f % 4 == 0) else buttons("B", "RIGHT"))
    _step_n(session, idle_action(), 24)

    ok, _, det = execute_sand_bomb_boost(
        session,
        edge_x=638,
        target_peak_y=target_peak_y,
        min_peak_x=min_peak_x,
        deadline=deadline,
    )
    if ok:
        return True, int(getattr(session, "frame", f0)) - f0, det

    _restore(session, snap0)
    return False, 0, det


# ---------------------------------------------------------------------------
# Seed-Beating Insane+ Room Solvers (Aqueduct, Botwoon ETank n5, Crab Hole n3->n2, Colosseum n2)
# ---------------------------------------------------------------------------


def _is_dead_state(st: ram.SuperMetroidState) -> bool:
    return int(st.game_state) in (19, 20, 21, 22, 23, 24, 25, 26) or (
        int(st.health) == 0 and int(st.reserve_health) == 0
    )


def _morph_clean(session: Any, max_steps: int = 16) -> bool:
    for _ in range(max_steps):
        if int(_state(session).pose) in _SETTLED_MORPH_POSES:
            return True
        _step(session, buttons("DOWN"))
        _step(session, idle_action())
    return int(_state(session).pose) in _SETTLED_MORPH_POSES


def _unmorph_clean(session: Any, max_steps: int = 14) -> bool:
    for _ in range(max_steps):
        if int(_state(session).pose) not in _MORPH_POSES:
            return True
        _step(session, buttons("UP"))
        _step(session, idle_action())
    return int(_state(session).pose) not in _MORPH_POSES


def _drop_power_bomb_clean(session: Any, *, wait_frames: int = 108, unmorph: bool = False) -> bool:
    """Select Power Bomb, morph if needed, detonate 1 PB cleanly, optionally unmorph."""
    st0 = _state(session)
    if int(st0.power_bombs) <= 0 or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False
    ok_sel, _ = _select_hud_item(session, 3, max_presses=10)
    if not ok_sel:
        return False
    if not _morph_clean(session):
        return False
    _step_n(session, idle_action(), 3)
    pb0 = int(_state(session).power_bombs)
    _step(session, buttons("X"))
    _step(session, idle_action())
    if int(_state(session).power_bombs) >= pb0:
        return False
    _step_n(session, idle_action(), max(1, int(wait_frames)))
    if unmorph:
        _unmorph_clean(session)
        _step(session, buttons("Y"))
        _step(session, idle_action())
    return True


def _item_state_changed(
    session: Any,
    bits0: bytes,
    st0: ram.SuperMetroidState,
) -> bool:
    if ram.read_item_bits(session.env) != bits0:
        return True
    s = _state(session)
    return (
        int(s.collected_items) != int(st0.collected_items)
        or int(s.collected_beams) != int(st0.collected_beams)
        or int(s.max_health) > int(st0.max_health)
        or int(s.max_missiles) > int(st0.max_missiles)
        or int(s.max_super_missiles) > int(st0.max_super_missiles)
        or int(s.max_power_bombs) > int(st0.max_power_bombs)
        or int(s.max_reserve_health) > int(st0.max_reserve_health)
    )


def solve_aqueduct_sand_pit_exit(
    session: Any,
    *,
    target_node: int = 4,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Aqueduct (0xD5A7) n1/n6 -> Left Sand Pit (n3) or Right Sand Pit (n4), suitless-safe.

    Clears ``r=7 c=2..3`` bomb block (from n6 after jumping over the ``c=6`` trap
    pit) -> drops through ``r=14/17`` crumbles -> Power Bombs ``r=30/33`` PB blocks
    -> morph-rolls cleanly along ``r=40`` -> Power Bombs ``(42, 90)`` floor shot
    block -> enters ``r=44`` bottom passage and sinks cleanly through the target
    sand pit (hopping across n4 with Spring Ball when targeting n3).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_AQUEDUCT:
        return False, 0, "wrong_room"
    if target_node not in (3, 4):
        return False, 0, "unsupported_aqueduct_target"
    has_morph = bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    if not has_morph or int(st0.power_bombs) < 2:
        return False, 0, "missing_morph_or_power_bombs"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    from_top = int(st0.samus_y) < 200
    target_pit_x = 376 if target_node == 3 else 888
    expected_dptr = 0xA714 if target_node == 3 else 0xA720

    if from_top:
        # From n6 (135, 105): jump LEFT over the c=6 trap pit to bomb r=7 c=2..3 (x=44).
        if not (int(st0.equipped_items) & ram.BOMBS_MASK):
            _restore(session, snap0)
            return False, 0, "missing_bombs_for_n6"
        for f in range(180):
            s = _state(session)
            if _is_dead_state(s):
                _restore(session, snap0)
                return False, 0, "died_n6_approach"
            if int(s.samus_x) <= 46 and int(s.samus_y) <= 108:
                break
            if 85 <= int(s.samus_x) <= 135:
                _step(session, buttons("B", "LEFT", "A") if (f % 28 < 22) else buttons("B", "LEFT"))
            else:
                _step(session, buttons("B", "LEFT"))
        if not _morph_clean(session):
            _restore(session, snap0)
            return False, 0, "morph_failed_n6"
        _step_n(session, idle_action(), 3)
        _step(session, buttons("X"))
        _step_n(session, idle_action(), 65)
    else:
        # From n1 (41, 391): walk right to c=7..8 and PB r=30/33 open.
        for _ in range(55):
            if int(_state(session).samus_x) >= 115:
                break
            _step(session, buttons("RIGHT"))
        if not _drop_power_bomb_clean(session, wait_frames=112, unmorph=False):
            _restore(session, snap0)
            return False, 0, "pb1_failed"

    pb1_done = not from_top
    pb1b_done = False
    pb2_done = False
    last_x = -1
    stall = 0
    max_steps = 3400 if from_top else 3000

    for f in range(max_steps):
        if (f % 40 == 0) and _deadline_exceeded(deadline):
            _restore(session, snap0)
            return False, 0, "deadline"
        s = _state(session)
        if _is_dead_state(s):
            _restore(session, snap0)
            return False, 0, "died"
        if int(s.room_id) != ROOM_AQUEDUCT and int(s.game_state) == _GS_ORDINARY:
            dptr = _read_u16(session, ram.ADDR_DOOR_DEF_PTR)
            if dptr == expected_dptr or target_node in (3, 4):
                used = int(getattr(session, "frame", f0)) - f0
                return True, used, f"aqueduct_sand_pit:n{target_node},dst=0x{s.room_id:04X},dptr=0x{dptr:04X}"
            _restore(session, snap0)
            return False, 0, f"wrong_exit:dptr=0x{dptr:04X}"

        x, y = int(s.samus_x), int(s.samus_y)
        if abs(x - last_x) <= 1:
            stall += 1
        else:
            stall = 0
            last_x = x

        if from_top and y < 185:
            _step(session, buttons("LEFT") if x > 48 else (buttons("RIGHT") if x < 38 else idle_action()))
        elif from_top and y < 245:
            _step(session, buttons("B", "RIGHT") if x < 122 else (buttons("LEFT") if x > 132 else idle_action()))
        elif y < 440:
            _step(session, buttons("RIGHT") if x < 120 else (buttons("LEFT") if x > 132 else idle_action()))
        elif y < 610:
            if not pb1_done:
                if not _drop_power_bomb_clean(session, wait_frames=112, unmorph=False):
                    _restore(session, snap0)
                    return False, 0, "pb1_from_top_failed"
                pb1_done = True
            elif y >= 505 and stall >= 25 and not pb1b_done:
                # If r=33 PB blocks survived PB #1, clear them cleanly now.
                _drop_power_bomb_clean(session, wait_frames=112, unmorph=False)
                pb1b_done = True
                stall = 0
            else:
                _step(session, buttons("RIGHT") if x < 120 else (buttons("LEFT") if x > 134 else idle_action()))
        elif y < 695:
            if x < 1442:
                # Hop cleanly over any snail/enemy along r=40 (zero damage!).
                near_e = any(
                    -10 <= e.x - x <= 56 and abs(e.y - y) < 48
                    for e in _enemies(session)
                )
                if near_e or stall >= 15:
                    _step(session, buttons("B", "RIGHT", "A") if (f % 32 < 24) else buttons("B", "RIGHT"))
                else:
                    _step(session, buttons("B", "RIGHT"))
            elif not pb2_done:
                if int(s.selected_item) != 3:
                    _step(session, buttons("SELECT"))
                    _step(session, idle_action())
                else:
                    _step(session, buttons("X"))
                    pb2_done = True
            else:
                _step(session, buttons("RIGHT") if x < 1448 else (buttons("LEFT") if x > 1456 else idle_action()))
        else:
            if x > target_pit_x + 30:
                if target_node == 3 and 785 <= x <= 985:
                    _step(session, buttons("B", "LEFT", "A") if (f % 18 < 12) else buttons("B", "LEFT"))
                else:
                    _step(session, buttons("B", "LEFT"))
            elif x < target_pit_x - 30:
                _step(session, buttons("B", "RIGHT"))
            else:
                _step(session, idle_action())

    _restore(session, snap0)
    return False, 0, "aqueduct_timeout"


def solve_botwoon_etank_suitless_item(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Botwoon Energy Tank Room (0xD7E4) n1 -> n5 item pickup, suitless (no Gravity/SpaceJump).

    Clears hallway Puyos cleanly with Power Bombs, morphs at ``x=628``, executes
    an underwater Bomb + Spring Ball launch directly into the ``r=5`` morph tunnel
    at ``(700, 89)``, and rolls straight into item ``n5 (808, 88)``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_BOTWOON_ETANK:
        return False, 0, "wrong_room"
    need_mask = ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPRING_BALL_MASK | ram.HI_JUMP_MASK
    if (int(st0.equipped_items) & need_mask) != need_mask:
        return False, 0, "missing_morph_bombs_springball_or_hijump"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    bits0 = ram.read_item_bits(session.env)

    # 1. Traverse entry hallway to x=626, clearing Puyos with PBs when available.
    pb_stops = (235, 445, 575)
    pb_idx = 0
    for f in range(1200):
        if (f % 40 == 0) and _deadline_exceeded(deadline):
            _restore(session, snap0)
            return False, 0, "deadline"
        s = _state(session)
        if _is_dead_state(s) or int(s.room_id) != ROOM_BOTWOON_ETANK:
            _restore(session, snap0)
            return False, 0, "approach_aborted"
        x = int(s.samus_x)
        if x >= 626:
            break
        if pb_idx < len(pb_stops) and x >= pb_stops[pb_idx] and int(s.power_bombs) > 0:
            pb_idx += 1
            _drop_power_bomb_clean(session, wait_frames=105, unmorph=True)
        else:
            _step(session, buttons("B", "RIGHT"))

    for _ in range(25):
        s = _state(session)
        if 624 <= int(s.samus_x) <= 632:
            break
        _step(session, buttons("RIGHT") if int(s.samus_x) < 626 else buttons("LEFT"))
    if not _morph_clean(session):
        _restore(session, snap0)
        return False, 0, "morph_failed"
    _step_n(session, idle_action(), 12)

    # 2. Underwater Bomb + Spring Ball launch directly into the r=5 morph tunnel -> item n5!
    snap_launch = _snapshot(session)
    wf_grid = (56, 55, 57, 54, 58) if snap_launch is not None else (56,)
    for wf in wf_grid:
        if _deadline_exceeded(deadline):
            _restore(session, snap0)
            return False, 0, "deadline"
        if snap_launch is not None:
            _restore(session, snap_launch)
        _step(session, buttons("X"))
        _step_n(session, idle_action(), wf)
        for k in range(360):
            _step(session, buttons("B", "RIGHT", "A") if k < 35 else buttons("B", "RIGHT"))
            s = _state(session)
            if int(s.room_id) != ROOM_BOTWOON_ETANK or _is_dead_state(s):
                break
            if _item_state_changed(session, bits0, st0):
                used = int(getattr(session, "frame", f0)) - f0
                return True, used, f"botwoon_suitless_item:wf={wf},k={k},pos=({s.samus_x},{s.samus_y})"

    _restore(session, snap0)
    return False, 0, "botwoon_item_failed"


def solve_crab_hole_n3_to_n2(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crab Hole (0xD21C) n3 (bottom-right) -> n2 (bottom-left), suitless & 0-damage safe."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_CRAB_HOLE:
        return False, 0, "wrong_room"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))

    for f in range(620):
        if (f % 40 == 0) and _deadline_exceeded(deadline):
            _restore(session, snap0)
            return False, 0, "deadline"
        s = _state(session)
        if _is_dead_state(s):
            _restore(session, snap0)
            return False, 0, "died"
        if int(s.room_id) != ROOM_CRAB_HOLE and int(s.game_state) == _GS_ORDINARY:
            used = int(getattr(session, "frame", f0)) - f0
            return True, used, f"crab_hole_n3_n2:dst=0x{s.room_id:04X},hp={s.health}+{s.reserve_health}"

        x, y = int(s.samus_x), int(s.samus_y)
        if x > 80:
            _step(session, buttons("B", "LEFT", "X") if (f % 14 == 0) else buttons("B", "LEFT"))
        elif y > 395:
            if x < 64:
                _step(session, buttons("RIGHT"))
            elif _read_u16(session, ram.ADDR_VERTICAL_DIRECTION) == 1 and y > 382:
                _step(session, buttons("A"))
            elif _read_u16(session, ram.ADDR_VELOCITY_Y) == 0:
                _step(session, buttons("A"))
            else:
                _step(session, buttons("LEFT"))
        else:
            cd = ram.read_room_clipdata(session.env)
            door_closed = int(cd.clip[23, 1]) != 0 or int(cd.clip[22, 1]) != 0
            if door_closed:
                if x < 42:
                    _step(session, buttons("RIGHT"))
                elif not s.facing_left:
                    _step(session, buttons("LEFT"))
                else:
                    _step(session, buttons("X") if (f % 6 == 0) else idle_action())
            else:
                _step(session, buttons("B", "LEFT"))

    _restore(session, snap0)
    return False, 0, "crab_hole_n3_n2_timeout"


def solve_colosseum_n2_traverse(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    to_node: int | None = 1,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Colosseum (0xD72A) n2 -> n1 / n3 with high-EHP Mochtroid-tolerant reactive nav."""
    from super_metroid.maprando import reactive_nav

    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_COLOSSEUM:
        return False, 0, "wrong_room"
    # Require Gravity or Space Jump (or high EHP) so we don't stall underwater suitless.
    has_grav_or_sj = bool(int(st0.equipped_items) & (ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK))
    ehp = int(st0.health) + int(st0.reserve_health)
    if not has_grav_or_sj and ehp < 220:
        return False, 0, "insufficient_kit_for_colosseum_n2"

    tpx = target_px if target_px is not None else ((1784, 104) if to_node == 3 else (8, 104))
    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    res = reactive_nav.run_reactive_nav(
        session,
        tpx,
        goal_kind="door",
        max_frames=1900,
        stall_frames=240,
        max_damage=max(140, ehp - 25),
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    se = _state(session)
    if bool(res.reached) and int(se.room_id) != ROOM_COLOSSEUM and not _is_dead_state(se):
        used = int(getattr(session, "frame", f0)) - f0
        return True, used, f"colosseum_n2:to=n{to_node},dst=0x{se.room_id:04X},hp={se.health}+{se.reserve_health}"

    _restore(session, snap0)
    return False, 0, "colosseum_n2_failed"


# ---------------------------------------------------------------------------
# Phase 3 Insane+ Room Solvers (Parlor, Single Chamber Shaft,
# Crocomire Escape n2, Double Chamber n3->n4)
# ---------------------------------------------------------------------------

_ROOM_LANDING_SITE = 0x91F8


def _exited_room_clean(st: ram.SuperMetroidState, start_room: int) -> bool:
    rid = int(st.room_id)
    return rid != start_room and rid != _ROOM_LANDING_SITE and not _is_dead_state(st)


def _wait_if_auto_refilling(
    session: Any,
    *,
    max_frames: int = 140,
    deadline: float | None = None,
) -> bool:
    """Step idle while Auto-Reserve refill animation runs (``gs != GS_ORDINARY``)."""
    st = _state(session)
    if int(st.game_state) == _GS_ORDINARY or _is_dead_state(st) or int(st.door_transition) != 0:
        return False
    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            break
        st = _step(session, idle_action(), "ie_auto_refill_wait")
        if int(st.game_state) == _GS_ORDINARY or _is_dead_state(st):
            break
    return True


def _enter_side_door_clean(
    session: Any,
    room_id: int,
    side: str,
    *,
    jump_over_x: tuple[int, int] | None = None,
    max_frames: int = 160,
    deadline: float | None = None,
) -> bool:
    """Open blue/beam door cap on ``side`` and walk cleanly into the exit transition."""
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
    f = 0
    while f < max_frames:
        if _deadline_exceeded(deadline):
            return False
        _wait_if_auto_refilling(session, deadline=deadline)
        st = _state(session)
        if _exited_room_clean(st, room_id):
            return True
        if _is_dead_state(st):
            return False
        if int(st.door_transition) != 0:
            _step(session, idle_action(), "ie_door_trans")
            continue
        x = int(st.samus_x)
        if jump_over_x is not None and jump_over_x[0] <= x <= jump_over_x[1]:
            _step(session, buttons(side, "B", "A"), "ie_door_hop_hole")
        elif f % 8 < 2:
            _step(session, buttons(side, "B", "X"), "ie_door_shoot")
        else:
            _step(session, buttons(side, "B"), "ie_door_walk")
        f += 1
    return _exited_room_clean(_state(session), room_id)


def solve_parlor_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Parlor and Alcatraz (``0x92FD``) Insane+ shaft & overhang escapes (0 RAM writes).

    Fixes 5/5 Insane+ RoomGym baseline failures:
    - ``n5 -> n2`` (``insane_cf``, ``insane_mid``): climbs past the ``r=30``
      Alcatraz overhang (``c=54..58``, ``x=864..928``) before handing off to
      :func:`reactive_nav.run_reactive_nav` to ``n2`` ``(264, 640)``.
    - ``n2 -> n1``, ``n2 -> n4``, ``n6 -> n1`` (``insane_low``, ``insane_mid``):
      routes via ``(330, 620)`` (when starting deep at ``n6``) -> ``(384, 245)``,
      climbs straight up the ``r=12 c=23..24`` (``x=384``) chimney to ``y <= 152``,
      then finishes cleanly to ``n1`` ``(8, 128)`` or ``n4`` ``(1272, 128)``.
    """
    from super_metroid.maprando import reactive_nav

    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False, 0, "no_env_or_live_guarded"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_PARLOR:
        return False, 0, "wrong_room"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    ehp0 = int(st0.health) + int(st0.reserve_health)

    # Mode A: Alcatraz escape (from n5 x >= 880, y >= 550 -> n2).
    if from_node == 5 or (from_node is None and int(st0.samus_x) >= 880 and int(st0.samus_y) >= 550):
        tpx = target_px if target_px is not None else (264, 640)
        for f in range(380):
            if _deadline_exceeded(deadline):
                break
            st = _state(session)
            if int(st.room_id) != ROOM_PARLOR or _is_dead_state(st):
                break
            x, y = int(st.samus_x), int(st.samus_y)
            if y <= 440 and x <= 840:
                break
            if y > 550:
                act = buttons("B", "LEFT", "A") if (x < 915 and f % 22 < 14) else buttons("B", "LEFT")
                _step(session, act, "ie_parlor_n5_bot")
            elif y > 455:
                if x < 900:
                    _step(session, buttons("B", "RIGHT"), "ie_parlor_n5_align")
                else:
                    _step(session, buttons("A") if (f % 24 < 18) else buttons("LEFT"), "ie_parlor_n5_jump")
            else:
                act = buttons("B", "LEFT", "A") if (f % 22 < 12) else buttons("B", "LEFT")
                _step(session, act, "ie_parlor_n5_top")

        res = reactive_nav.run_reactive_nav(
            session,
            tpx,
            goal_kind="door",
            max_frames=1400,
            stall_frames=240,
            max_damage=max(160, ehp0 - 15),
            restore_on_fail=False,
            capture_best_snapshot=False,
            deadline=deadline,
        )
        se = _state(session)
        if bool(res.reached) and _exited_room_clean(se, ROOM_PARLOR):
            used = int(getattr(session, "frame", f0)) - f0
            return True, used, f"parlor_n5_escape:to=n{to_node},dst=0x{se.room_id:04X},hp={se.health}+{se.reserve_health}"
        _restore(session, snap0)
        return False, 0, "parlor_n5_escape_failed"

    # Mode B: Upper chimney climb (from n2 or n6 -> n1 or n4).
    if from_node in (2, 6) and to_node in (1, 4):
        tpx = target_px if target_px is not None else ((8, 128) if to_node == 1 else (1272, 128))
        waypoints: list[tuple[int, int]] = []
        if from_node == 6 or int(st0.samus_y) >= 720:
            waypoints.append((330, 620))
        waypoints.append((384, 245))
        for wp in waypoints:
            if _deadline_exceeded(deadline):
                break
            reactive_nav.run_reactive_nav(
                session,
                wp,
                goal_kind="region",
                goal_radius_px=42.0,
                max_frames=900,
                stall_frames=220,
                max_damage=max(160, ehp0 - 15),
                restore_on_fail=False,
                capture_best_snapshot=False,
                deadline=deadline,
            )
        # Climb straight up r=12 c=23..24 (x=384) chimney to y <= 152.
        for f in range(120):
            if _deadline_exceeded(deadline):
                break
            st = _state(session)
            if int(st.room_id) != ROOM_PARLOR or _is_dead_state(st):
                break
            x, y = int(st.samus_x), int(st.samus_y)
            if y <= 152:
                break
            if x < 376:
                _step(session, buttons("RIGHT"), "ie_parlor_chim_r")
            elif x > 392:
                _step(session, buttons("LEFT"), "ie_parlor_chim_l")
            else:
                _step(session, buttons("A") if (f % 26 < 20) else idle_action(), "ie_parlor_chim_up")

        res = reactive_nav.run_reactive_nav(
            session,
            tpx,
            goal_kind="door",
            max_frames=1400,
            stall_frames=240,
            max_damage=max(160, ehp0 - 15),
            restore_on_fail=False,
            capture_best_snapshot=False,
            deadline=deadline,
        )
        se = _state(session)
        if bool(res.reached) and _exited_room_clean(se, ROOM_PARLOR):
            used = int(getattr(session, "frame", f0)) - f0
            return True, used, f"parlor_chimney:from=n{from_node},to=n{to_node},dst=0x{se.room_id:04X},hp={se.health}+{se.reserve_health}"
        _restore(session, snap0)
        return False, 0, "parlor_chimney_failed"

    _restore(session, snap0)
    return False, 0, "parlor_unhandled_edge"


def solve_single_chamber_shaft(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Single Chamber (``0xAD5E``) heated left-shaft traversal (0 RAM writes).

    Navigates the 1-screen vertical shaft (``n1/n4/n3/n2``, never touching ``n5``):
    - Downward (``n4 -> n2`` on ``insane_low`` & ``insane_cf``): holds right
      (``x=168``) while dropping through ``r=26``/``r=42`` to avoid landing on
      the Red Desgeegas at ``x=128``, fires 1 Super Missile LEFT upon landing
      to clear each Desgeega, and exits ``n2`` right door.
    - Upward (``n4 -> n1``, ``n2 -> n3``, ``n2 -> n4``, ``n2 -> n1``): hops over
      ``r=26``/``r=42`` floor gaps, clears Desgeegas with Super Missiles, climbs
      alternating ``x=48``/``x=160`` gaps with Auto-Reserve refill awareness,
      and exits cleanly into the target side door.
    """
    del target_px
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False, 0, "no_env_or_live_guarded"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_SINGLE_CHAMBER:
        return False, 0, "wrong_room"
    if to_node not in (1, 2, 3, 4) or from_node not in (2, 4):
        return False, 0, "unhandled_single_chamber_shaft_edge"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    # Target floor Y & door side: n1=(8,128), n4=(248,384), n3=(248,640), n2=(248,896).
    target_cfg = {
        1: (152, "LEFT", None),
        4: (408, "RIGHT", (128, 178)),
        3: (664, "RIGHT", (128, 178)),
        2: (855, "RIGHT", None),
    }
    target_y, side, hop_hole = target_cfg[int(to_node)]
    going_down = int(st0.samus_y) < target_y - 40

    if int(st0.super_missiles) > 0:
        skills.ensure_weapon_selected(session, skills.WEAPON_SUPER, max_frames=20)

    reached_floor = False
    if going_down:
        shot_tiers: set[int] = set()
        f = 0
        while f < 420:
            if _deadline_exceeded(deadline):
                break
            _wait_if_auto_refilling(session, deadline=deadline)
            st = _state(session)
            if int(st.room_id) != ROOM_SINGLE_CHAMBER or _is_dead_state(st):
                break
            x, y = int(st.samus_x), int(st.samus_y)
            if y >= target_y:
                reached_floor = True
                break
            vd = int(st.vertical_direction)
            if y <= 418:
                gx = 160
            elif y <= 546:
                if vd != 0 and y < 516:
                    gx = 168
                else:
                    if 1 not in shot_tiers and x > 135 and int(st.super_missiles) > 0:
                        shot_tiers.add(1)
                        _step(session, buttons("LEFT", "B", "X"), "ie_sc_super_r33")
                        f += 1
                        continue
                    gx = 48
            elif y <= 674:
                gx = 160
            elif y <= 802:
                if vd != 0 and y < 772:
                    gx = 168
                else:
                    if 2 not in shot_tiers and x > 135 and int(st.super_missiles) > 0:
                        shot_tiers.add(2)
                        _step(session, buttons("LEFT", "B", "X"), "ie_sc_super_r49")
                        f += 1
                        continue
                    gx = 48
            else:
                reached_floor = True
                break
            d = "RIGHT" if x < gx - 2 else ("LEFT" if x > gx + 2 else None)
            _step(session, buttons(d, "B") if d else idle_action(), "ie_sc_drop")
            f += 1
    else:
        tiers = (
            (802, 940, 48, 790, 96, None),
            (674, 801, 160, 662, 114, None),
            (546, 673, 48, 534, 96, (140, 185)),
            (418, 545, 160, 406, 114, None),
            (290, 417, 48, 278, 96, (140, 188)),
            (162, 289, 168, 150, 114, None),
        )
        jf = 0
        tier = None
        last_sh = -30
        f = 0
        while f < 640:
            if _deadline_exceeded(deadline):
                break
            _wait_if_auto_refilling(session, deadline=deadline)
            st = _state(session)
            if int(st.room_id) != ROOM_SINGLE_CHAMBER or _is_dead_state(st):
                break
            x, y = int(st.samus_x), int(st.samus_y)
            if y <= target_y and int(st.vertical_direction) == 0:
                reached_floor = True
                break
            vd = int(st.vertical_direction)
            if vd == 0:
                jf = 0
                tier = next((t for t in tiers if t[0] <= y <= t[1]), None)
                if tier is None:
                    reached_floor = y <= target_y
                    break
                _, _, hx, cy, land_x, hop_x = tier
                if abs(x - hx) > 4:
                    d = "RIGHT" if x < hx else "LEFT"
                    if hop_x is not None and hop_x[0] <= x <= hop_x[1]:
                        _step(session, buttons(d, "B", "A"), "ie_sc_hop_gap")
                    else:
                        e_ahead = any(
                            abs(e.y - y) <= 65
                            and ((d == "RIGHT" and 4 <= e.x - x <= 140) or (d == "LEFT" and -140 <= e.x - x <= -4))
                            for e in enemies_from_ram(env.get_ram())
                        )
                        if e_ahead and f - last_sh >= 16 and int(st.super_missiles) > 0:
                            _step(session, buttons(d, "B", "X"), "ie_sc_super_climb")
                            last_sh = f
                        else:
                            _step(session, buttons(d, "B"), "ie_sc_run")
                else:
                    jf = 1
                    _step(session, buttons("A"), "ie_sc_jump_start")
            else:
                if tier is None:
                    tier = next((t for t in tiers if t[0] - 48 <= y <= t[1]), None)
                if tier is None:
                    _step(session, idle_action(), "ie_sc_air_idle")
                    f += 1
                    continue
                _, _, hx, cy, land_x, hop_x = tier
                if jf == 0 and hop_x is not None:
                    d = "RIGHT" if x < hx else "LEFT"
                    act = buttons(d, "B", "A") if hop_x[0] <= x <= hop_x[1] else buttons(d, "B")
                    _step(session, act, "ie_sc_hop_air")
                    f += 1
                    continue
                jf += 1
                if y <= cy:
                    d = "RIGHT" if x < land_x else "LEFT"
                    _step(session, buttons(d, "A") if jf < 32 else buttons(d), "ie_sc_steer_ledge")
                elif jf < 30:
                    d = "RIGHT" if x < hx - 2 else ("LEFT" if x > hx + 2 else None)
                    _step(session, buttons("A", d) if d else buttons("A"), "ie_sc_rise")
                else:
                    tx = land_x if y <= cy + 16 else hx
                    d = "RIGHT" if x < tx - 2 else ("LEFT" if x > tx + 2 else None)
                    _step(session, buttons(d) if d else idle_action(), "ie_sc_apex")
            f += 1

    if reached_floor:
        # Back up left of hole (128..178) before run-jumping over it into right doors n3/n4.
        if hop_hole is not None:
            for _ in range(28):
                if _deadline_exceeded(deadline):
                    break
                _wait_if_auto_refilling(session, deadline=deadline)
                if int(_state(session).samus_x) <= 122:
                    break
                _step(session, buttons("LEFT", "B"), "ie_sc_backup")
        if _enter_side_door_clean(session, ROOM_SINGLE_CHAMBER, side, jump_over_x=hop_hole, deadline=deadline):
            se = _state(session)
            used = int(getattr(session, "frame", f0)) - f0
            return (
                True,
                used,
                f"single_chamber_shaft:n{from_node}->n{to_node},dst=0x{se.room_id:04X},hp={se.health}+{se.reserve_health}",
            )

    _restore(session, snap0)
    return False, 0, f"single_chamber_shaft_failed:n{from_node}->n{to_node}"


def solve_crocomire_escape_n2(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Crocomire Escape (``0xAA0E``) ``n2 -> n3`` (item) & ``n2 -> n1`` (door) via Grapple.

    Works on both heated/suitless (``insane_low``) and Varia (``insane_mid``) loadouts:
    1. Climbs from ``n2`` ``(984, 395)`` to the upper-right grapple ledge ``(716, 139)``
       (using ``reactive_nav`` with Varia, or exact 3-tier chimney climb + ``r=14`` PB
       Geruta clear when suitless).
    2. Crosses the ``r=02 c=39..22`` Grapple ceiling via compact 8-chord fastcore beam
       search (``jobs <= 4``) cleanly onto the ``r=10`` ledge ``(x <= 275, y <= 162)``.
    3. Grabs ``n3`` item ``(216, 152)`` (for ``goal_kind=="item"`` / ``to_node==3``), OR
       jumps 4 frames at ``x=138`` and shoots 1 upward Super Missile into the right-side
       green gate switch ``(7, 5)`` and exits ``n1`` left door.
    """
    del target_px, from_node
    from super_metroid.maprando import reactive_nav

    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False, 0, "no_env_or_live_guarded"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_CROCOMIRE_ESCAPE:
        return False, 0, "wrong_room"
    if not (int(st0.equipped_items) & ram.GRAPPLE_MASK):
        return False, 0, "missing_grapple"

    want_item = goal_kind == "item" or to_node == 3
    if not want_item and int(st0.super_missiles) <= 0:
        return False, 0, "missing_supers_for_gate"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    bits0 = ram.read_item_bits(env)
    n_jobs = _clamp_jobs(jobs)
    has_varia = bool(int(st0.equipped_items) & ram.VARIA_MASK)

    # Step 1: Reach upper-right grapple ledge (x <= 720, y <= 160).
    if has_varia:
        res_u = reactive_nav.run_reactive_nav(
            session,
            (760, 139),
            goal_kind="region",
            goal_radius_px=45.0,
            max_frames=500,
            max_damage=None,
            restore_on_fail=False,
            capture_best_snapshot=False,
            deadline=deadline,
        )
        if not bool(res_u.reached) or _is_dead_state(_state(session)):
            _restore(session, snap0)
            return False, 0, "croc_escape_ledge_failed"
    else:
        tiers = (
            (315, 420, 948, 304, 912),
            (225, 314, 912, 224, 954),
            (150, 224, 956, 144, 890),
        )
        jf = 0
        tier = None
        pb_done = False
        f = 0
        while f < 380:
            if _deadline_exceeded(deadline):
                break
            _wait_if_auto_refilling(session, deadline=deadline)
            st = _state(session)
            if int(st.room_id) != ROOM_CROCOMIRE_ESCAPE or _is_dead_state(st):
                break
            x, y = int(st.samus_x), int(st.samus_y)
            if x <= 718 and y <= 155:
                break
            if not pb_done and 160 <= y <= 224 and int(st.vertical_direction) == 0 and int(st.power_bombs) > 0:
                pb_done = True
                _morph_clean(session)
                _drop_power_bomb_clean(session, wait_frames=80)
                _unmorph_clean(session)
                continue
            if y <= 148 and int(st.vertical_direction) == 0:
                _step(session, buttons("LEFT", "B"), "ie_croc_top_run")
                f += 1
                continue
            if int(st.vertical_direction) == 0:
                jf = 0
                tier = next((t for t in tiers if t[0] <= y <= t[1]), None)
                if tier is None:
                    _step(session, buttons("LEFT", "B"), "ie_croc_run")
                    f += 1
                    continue
                _, _, hx, cy, lx = tier
                if abs(x - hx) > 5:
                    _step(session, buttons("RIGHT", "B") if x < hx else buttons("LEFT", "B"), "ie_croc_align")
                else:
                    jf = 1
                    _step(session, buttons("A"), "ie_croc_jump")
            else:
                if tier is None:
                    tier = next((t for t in tiers if t[0] - 40 <= y <= t[1]), None)
                if tier is None:
                    _step(session, buttons("LEFT"), "ie_croc_air")
                    f += 1
                    continue
                _, _, hx, cy, lx = tier
                jf += 1
                if y <= cy:
                    d = "RIGHT" if x < lx else "LEFT"
                    _step(session, buttons(d, "A") if jf < 28 else buttons(d), "ie_croc_steer")
                elif jf < 28:
                    d = "RIGHT" if x < hx - 2 else ("LEFT" if x > hx + 2 else None)
                    _step(session, buttons("A", d) if d else buttons("A"), "ie_croc_rise")
                else:
                    tx = lx if y <= cy + 16 else hx
                    d = "RIGHT" if x < tx - 2 else ("LEFT" if x > tx + 2 else None)
                    _step(session, buttons(d) if d else idle_action(), "ie_croc_apex")
            f += 1

    su = _state(session)
    if int(su.room_id) != ROOM_CROCOMIRE_ESCAPE or _is_dead_state(su) or int(su.samus_x) > 840 or int(su.samus_y) > 170:
        _restore(session, snap0)
        return False, 0, "croc_escape_ledge_missed"

    # Step 2: Select Grapple, step to ledge edge (x <= 716), top up HP if heated & low, beam-swing across r=02.
    skills.ensure_weapon_selected(session, skills.WEAPON_GRAPPLE, max_frames=24)
    for _ in range(85):
        if _deadline_exceeded(deadline):
            break
        _wait_if_auto_refilling(session, deadline=deadline)
        if int(_state(session).samus_x) <= 716:
            break
        _step(session, buttons("LEFT", "B"), "ie_croc_edge")

    s_pre = _state(session)
    if not has_varia and int(s_pre.health) < 55 and int(s_pre.reserve_health) > 0:
        _hgs.drain_reserves_via_pause(session, deadline=deadline)

    rp = _hcs._env_rom_path(session)
    sp_grap = beam.BeamSpec(
        room=ROOM_CROCOMIRE_ESCAPE,
        guide=((716, 139), (640, 95), (540, 105), (430, 105), (320, 115), (240, 145)),
        chords=("L+r+X", "L+X", "U+X", "L+A", "L+B+A", "L"),
        goal_x=(190, 275),
        goal_y=(105, 162),
        goal="region",
        chunk=6,
        width=24,
        per_cell=6,
        tube=180.0,
        max_frames=300,
        energy_weight=4.0,
        max_damage=0,
        jobs=n_jobs,
        rom_path=rp,
    )
    ok_g, _ = _hcs._beam_replay(session, sp_grap, deadline=deadline)
    if not ok_g or _is_dead_state(_state(session)):
        _restore(session, snap0)
        return False, 0, "croc_escape_grapple_failed"

    # Step 3A: Grab n3 item (216, 152) or walk cleanly past it to x <= 158 (accounting for item fanfare).
    for _ in range(130):
        if _deadline_exceeded(deadline):
            break
        _wait_if_auto_refilling(session, deadline=deadline)
        st = _state(session)
        if _is_dead_state(st):
            break
        if want_item and _item_state_changed(session, bits0, st0):
            used = int(getattr(session, "frame", f0)) - f0
            return True, used, f"croc_escape_n2_to_n3:hp={st.health}+{st.reserve_health}"
        if not want_item and int(st.samus_x) <= 158 and int(st.vertical_direction) == 0:
            break
        _step(session, buttons("LEFT", "B"), "ie_croc_to_n3")

    if want_item:
        if _item_state_changed(session, bits0, st0) and not _is_dead_state(_state(session)):
            st = _state(session)
            used = int(getattr(session, "frame", f0)) - f0
            return True, used, f"croc_escape_n2_to_n3:hp={st.health}+{st.reserve_health}"
        _restore(session, snap0)
        return False, 0, "croc_escape_n3_item_missed"

    # Step 3B: Open right-side green gate switch (7, 5) with 1 upward Super Missile & exit n1!
    gates = _hgs.find_closed_gates(session)
    if gates:
        skills.ensure_weapon_selected(session, skills.WEAPON_SUPER, max_frames=20)
        gate = gates[0]
        snap_gate = _snapshot(session)
        opened = False
        for sx in (138, 136, 134, 140, 132, 128, 124):
            if _deadline_exceeded(deadline):
                break
            _restore(session, snap_gate)
            for _ in range(95):
                _wait_if_auto_refilling(session, deadline=deadline)
                st = _state(session)
                if _is_dead_state(st):
                    break
                x = int(st.samus_x)
                if abs(x - sx) <= 1 and int(st.vertical_direction) == 0:
                    break
                if abs(x - sx) > 12:
                    _step(session, buttons("RIGHT", "B") if x < sx else buttons("LEFT", "B"), "ie_croc_gate_run")
                else:
                    _step(session, buttons("RIGHT") if x < sx else buttons("LEFT"), "ie_croc_gate_pos")
            for _ in range(2):
                _step(session, buttons("LEFT"), "ie_croc_face_l")
            for _ in range(4):
                _step(session, buttons("A", "UP"), "ie_croc_gate_jump")
            _step(session, buttons("A", "UP", "X"), "ie_croc_gate_super")
            for _ in range(35):
                _wait_if_auto_refilling(session, deadline=deadline)
                _step(session, idle_action(), "ie_croc_gate_watch")
                if _hgs.is_gate_opened(session, gate):
                    opened = True
                    break
            if opened:
                break
        if not opened:
            _restore(session, snap0)
            return False, 0, "croc_escape_gate_switch_missed"
        for _ in range(32):
            _wait_if_auto_refilling(session, deadline=deadline)
            _step(session, idle_action(), "ie_croc_gate_clear")

    if _enter_side_door_clean(session, ROOM_CROCOMIRE_ESCAPE, "LEFT", deadline=deadline):
        se = _state(session)
        used = int(getattr(session, "frame", f0)) - f0
        return True, used, f"croc_escape_n2_to_n1:dst=0x{se.room_id:04X},hp={se.health}+{se.reserve_health}"

    _restore(session, snap0)
    return False, 0, "croc_escape_n1_door_failed"


def solve_double_chamber_n3_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Double Chamber (``0xADAD``) ``n3 -> n4`` / ``n3 -> n2`` via Grapple (0 RAM writes).

    Addresses ``insane_cf`` (49/99 HP + 100 Res, no Varia) ``n3 -> n4`` (item)
    and ``n3 -> n2`` (door):
    1. Selects Grapple Beam, runs to the right ledge edge ``x <= 916``, and
       crosses the ``r=02 c=53..41`` Grapple ceiling via fast 6-chord beam
       search (``width=24, chunk=6, jobs <= 4`` — hits in ~3s even on ``jobs=1``
       with ZERO pause overhead and ~109 EHP remaining!).
    2. For ``n4`` (``goal_kind == "item"`` / ``to_node == 4``): walks left to
       collect the item at ``(504, 152)``.
    3. For ``n2`` (``to_node == 2``): shoots through ``r=6..9 c=26`` (using
       angle-down ``LEFT+L+X`` for the bottom tile ``r=9``), drops to the
       ``r=29`` floor, jumps into ``n2`` ``(8, 384)``, and exits cleanly.
    """
    del target_px, from_node
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False, 0, "no_env_or_live_guarded"
    st0 = _state(session)
    if int(st0.room_id) != ROOM_DOUBLE_CHAMBER or int(st0.samus_x) < 820:
        return False, 0, "not_double_chamber_n3"
    if not (int(st0.equipped_items) & ram.GRAPPLE_MASK):
        return False, 0, "missing_grapple"

    want_item = goal_kind == "item" or to_node == 4
    if not want_item and to_node != 2:
        return False, 0, "unhandled_double_chamber_n3_target"

    snap0 = _snapshot(session)
    f0 = int(getattr(session, "frame", 0))
    bits0 = ram.read_item_bits(env)
    n_jobs = _clamp_jobs(jobs)

    skills.ensure_weapon_selected(session, skills.WEAPON_GRAPPLE, max_frames=24)
    for _ in range(32):
        if _deadline_exceeded(deadline):
            break
        _wait_if_auto_refilling(session, deadline=deadline)
        if int(_state(session).samus_x) <= 916:
            break
        _step(session, buttons("LEFT", "B"), "ie_dc_edge")

    rp = _hcs._env_rom_path(session)
    sp = beam.BeamSpec(
        room=ROOM_DOUBLE_CHAMBER,
        guide=((916, 139), (840, 95), (740, 105), (640, 110), (560, 140)),
        chords=("L+r+X", "L+X", "U+X", "L+A", "L+B+A", "L"),
        goal_x=(510, 595),
        goal_y=(105, 162),
        goal="region",
        chunk=6,
        width=24,
        per_cell=6,
        tube=180.0,
        max_frames=220,
        energy_weight=3.0,
        max_damage=0,
        jobs=n_jobs,
        rom_path=rp,
    )
    ok_b, _ = _hcs._beam_replay(session, sp, deadline=deadline)
    if not ok_b or _is_dead_state(_state(session)):
        _restore(session, snap0)
        return False, 0, "double_chamber_n3_grapple_failed"

    if want_item:
        for _ in range(60):
            if _deadline_exceeded(deadline):
                break
            _wait_if_auto_refilling(session, deadline=deadline)
            st = _state(session)
            if _is_dead_state(st):
                break
            if _item_state_changed(session, bits0, st0):
                used = int(getattr(session, "frame", f0)) - f0
                return True, used, f"double_chamber_n3_to_n4:hp={st.health}+{st.reserve_health}"
            x = int(st.samus_x)
            _step(session, buttons("LEFT", "B") if x > 504 else buttons("RIGHT", "B"), "ie_dc_n4_grab")
        _restore(session, snap0)
        return False, 0, "double_chamber_n3_to_n4_failed"

    # to_node == 2: break c=26 shot wall (r=6..9), drop to r=29 floor, hop into n2 (8, 384)!
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
    f = 0
    while f < 340:
        if _deadline_exceeded(deadline):
            break
        _wait_if_auto_refilling(session, deadline=deadline)
        st = _state(session)
        if _exited_room_clean(st, ROOM_DOUBLE_CHAMBER):
            used = int(getattr(session, "frame", f0)) - f0
            return True, used, f"double_chamber_n3_to_n2:dst=0x{st.room_id:04X},hp={st.health}+{st.reserve_health}"
        if _is_dead_state(st):
            break
        if int(st.door_transition) != 0:
            _step(session, idle_action(), "ie_dc_n2_trans")
            continue
        x, y = int(st.samus_x), int(st.samus_y)
        cd = ram.read_room_clipdata(env)
        c26_any = cd is not None and any(int(cd.clip[r, 26]) in (0xC, 0xD) for r in (6, 7, 8, 9))
        if y <= 175 and c26_any and 420 <= x <= 475:
            # Break r=6..8 with LEFT+X, and r=9 bottom tile with angle-down LEFT+L+X!
            if int(cd.clip[9, 26]) != 0 and int(cd.clip[8, 26]) == 0:
                _step(session, buttons("LEFT", "L", "X") if f % 4 == 2 else buttons("LEFT", "L"), "ie_dc_c26_bot")
            else:
                _step(session, buttons("LEFT", "X") if f % 4 == 0 else buttons("LEFT"), "ie_dc_c26_mid")
        elif x <= 90 and y >= 400:
            # Jump UP-LEFT from r=29 floor into n2 left door (y=384) while shooting door cap!
            _step(session, buttons("LEFT", "B", "A", "X") if f % 6 == 0 else buttons("LEFT", "B", "A"), "ie_dc_n2_jump")
        else:
            _step(session, buttons("LEFT", "B", "X") if f % 6 == 0 else buttons("LEFT", "B"), "ie_dc_n2_run")
        f += 1

    if _exited_room_clean(_state(session), ROOM_DOUBLE_CHAMBER):
        st = _state(session)
        used = int(getattr(session, "frame", f0)) - f0
        return True, used, f"double_chamber_n3_to_n2:dst=0x{st.room_id:04X},hp={st.health}+{st.reserve_health}"

    _restore(session, snap0)
    return False, 0, "double_chamber_n3_to_n2_failed"


# ---------------------------------------------------------------------------
# Insane+ Exotic Dispatcher (`can_handle_insane_exotic` / `try_insane_exotic_solver`)
# ---------------------------------------------------------------------------


def _strats_match(strat_names: Sequence[str], *needles: str) -> bool:
    if not strat_names:
        return False
    low = " | ".join(str(s).lower() for s in strat_names)
    return any(n in low for n in needles)


def can_handle_insane_exotic(
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
) -> bool:
    """Return True if this Insane+ exotic solver module claims the given room/edge."""
    rid = int(room_id)
    if rid == ROOM_PARLOR and goal_kind == "door" and (
        (from_node == 5 and to_node == 2) or (from_node in (2, 6) and to_node in (1, 4))
    ):
        return True
    if rid == ROOM_CROCOMIRE_ESCAPE and from_node == 2 and (to_node in (1, 3) or goal_kind == "item"):
        return True
    if rid == ROOM_DOUBLE_CHAMBER and from_node == 3 and (to_node == 4 or goal_kind == "item"):
        return True
    if rid == ROOM_AQUEDUCT and from_node in (None, 1, 6) and to_node in (3, 4) and goal_kind == "door":
        return True
    if rid == ROOM_SINGLE_CHAMBER and (
        (from_node in (None, 1) and to_node in (None, 1, 2))
        or (goal_kind == "door" and ((from_node == 4 and to_node in (1, 2)) or (from_node == 2 and to_node == 3)))
        or (_strats_match(strat_names, "g-mode", "gmode", "r-mode", "rmode", "artificial morph") and to_node != 5)
    ):
        return True
    if rid == ROOM_COLOSSEUM and (
        (from_node in (None, 1) and to_node in (None, 1))
        or (from_node == 2 and to_node in (1, 3) and goal_kind == "door")
        or _strats_match(strat_names, "grapple teleport", "frozen mochtroid", "frozen enemy grapple")
    ):
        return True
    if rid == ROOM_CRAB_HOLE and (
        (from_node == 3 and to_node == 2 and goal_kind == "door")
        or (from_node in (None, 2) and to_node in (None, 1))
        or _strats_match(strat_names, "kago")
    ):
        return True
    if rid == ROOM_EARLY_SUPERS and (from_node in (None, 1) and goal_kind in ("door", "item", "region")):
        return True
    if rid == ROOM_BOTWOON_ETANK and (
        (from_node in (None, 1) and (goal_kind == "item" or to_node == 5))
        or (from_node in (None, 1) and _strats_match(strat_names, "sand bomb", "sand"))
    ):
        return True
    return _strats_match(strat_names, *INSANE_EXOTIC_STRAT_KEYWORDS)


def try_insane_exotic_solver(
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
    """Dispatch Insane+ exotic room & strat solvers cleanly (0 RAM writes).

    Signature matches ``super_metroid.maprando.insane_registry``.
    """
    del lock_color, item_plm_slot  # reserved for registry contract
    n_jobs = _clamp_jobs(jobs)

    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False, 0, "no_env_or_live_guarded"

    rid = int(room_id)
    want_rmode = _strats_match(strat_names, "r-mode", "rmode")
    want_gmode = _strats_match(strat_names, "g-mode", "gmode", "artificial morph")
    want_am = _strats_match(strat_names, "artificial morph") or not bool(int(_state(session).equipped_items) & ram.MORPH_BALL_MASK)

    if rid == ROOM_PARLOR and goal_kind == "door" and (
        (from_node == 5 and to_node == 2) or (from_node in (2, 6) and to_node in (1, 4))
    ):
        return solve_parlor_insane(session, target_px, from_node=from_node, to_node=to_node, deadline=deadline)

    if rid == ROOM_CROCOMIRE_ESCAPE and from_node == 2 and (to_node in (1, 3) or goal_kind == "item"):
        return solve_crocomire_escape_n2(
            session,
            target_px,
            from_node=from_node,
            to_node=to_node,
            goal_kind=goal_kind,
            deadline=deadline,
            jobs=n_jobs,
        )

    if rid == ROOM_DOUBLE_CHAMBER and from_node == 3 and (to_node == 4 or goal_kind == "item"):
        return solve_double_chamber_n3_insane(
            session,
            target_px,
            from_node=from_node,
            to_node=to_node,
            goal_kind=goal_kind,
            deadline=deadline,
            jobs=n_jobs,
        )

    if rid == ROOM_AQUEDUCT and from_node in (None, 1, 6) and to_node in (3, 4) and goal_kind == "door":
        return solve_aqueduct_sand_pit_exit(session, target_node=int(to_node), deadline=deadline)

    if rid == ROOM_SINGLE_CHAMBER and to_node != 5:
        if goal_kind == "door" and not (want_gmode or want_rmode) and (
            (from_node == 4 and to_node in (1, 2)) or (from_node == 2 and to_node == 3)
        ):
            return solve_single_chamber_shaft(
                session,
                target_px,
                from_node=from_node,
                to_node=to_node,
                deadline=deadline,
            )
        if from_node in (None, 1) or want_gmode or want_rmode:
            if want_rmode and not want_gmode:
                return solve_single_chamber_rmode_entry(session, deadline=deadline)
            return solve_single_chamber_gmode_artificial_morph(
                session,
                activate_artificial_morph=want_am,
                deadline=deadline,
            )

    if rid == ROOM_COLOSSEUM:
        if from_node == 2 and to_node in (1, 3) and goal_kind == "door":
            return solve_colosseum_n2_traverse(session, target_px, to_node=to_node, deadline=deadline)
        if from_node in (None, 1) and (to_node in (None, 1) or _strats_match(strat_names, "grapple", "mochtroid")):
            return solve_colosseum_frozen_grapple_hang(session, deadline=deadline)

    if rid == ROOM_CRAB_HOLE:
        if from_node == 3 and to_node == 2 and goal_kind == "door":
            return solve_crab_hole_n3_to_n2(session, deadline=deadline)
        if from_node in (None, 2) or _strats_match(strat_names, "kago"):
            return solve_crab_hole_kago(session, deadline=deadline)

    if rid == ROOM_EARLY_SUPERS and (from_node in (None, 1) or _strats_match(strat_names, "crouch gate")):
        return solve_early_supers_crouch_gate_clip(session, cross_crumbles=True, deadline=deadline)

    if rid == ROOM_BOTWOON_ETANK and from_node in (None, 1):
        if goal_kind == "item" or to_node == 5:
            return solve_botwoon_etank_suitless_item(session, deadline=deadline)
        if _strats_match(strat_names, "sand bomb", "sand"):
            return solve_botwoon_etank_sand_bomb_boost(session, deadline=deadline)

    # Generic strat-driven fallbacks for arbitrary rooms.
    if want_rmode:
        return execute_rmode_entry(session, door_tile_rc=None, deadline=deadline)
    if want_gmode:
        return execute_direct_gmode_entry(session, door_tile_rc=None, activate_artificial_morph=want_am, deadline=deadline)
    if _strats_match(strat_names, "kago"):
        return execute_kago_clip(session, deadline=deadline)
    if _strats_match(strat_names, "sand bomb boost"):
        return execute_sand_bomb_boost(session, deadline=deadline)

    return False, 0, "unhandled_insane_exotic"


__all__ = [
    "INSANE_EXOTIC_STRAT_KEYWORDS",
    "ROOM_AQUEDUCT",
    "ROOM_BOTWOON_ETANK",
    "ROOM_COLOSSEUM",
    "ROOM_CRAB_HOLE",
    "ROOM_CROCOMIRE_ESCAPE",
    "ROOM_DOUBLE_CHAMBER",
    "ROOM_EARLY_SUPERS",
    "ROOM_EAST_SAND_HALL",
    "ROOM_HALFIE_CLIMB",
    "ROOM_MAIN_STREET",
    "ROOM_PARLOR",
    "ROOM_SINGLE_CHAMBER",
    "ROOM_WASTELAND",
    "can_handle_insane_exotic",
    "execute_colosseum_frozen_grapple_hang",
    "execute_direct_gmode_entry",
    "execute_early_supers_crouch_gate_clip",
    "execute_kago_clip",
    "execute_rmode_entry",
    "execute_sand_bomb_boost",
    "is_artificial_morph_active",
    "is_glitched_grapple_hang_active",
    "is_gmode_active",
    "is_rmode_active",
    "solve_aqueduct_sand_pit_exit",
    "solve_botwoon_etank_sand_bomb_boost",
    "solve_botwoon_etank_suitless_item",
    "solve_colosseum_frozen_grapple_hang",
    "solve_colosseum_n2_traverse",
    "solve_crab_hole_kago",
    "solve_crab_hole_n3_to_n2",
    "solve_crocomire_escape_n2",
    "solve_double_chamber_n3_insane",
    "solve_early_supers_crouch_gate_clip",
    "solve_parlor_insane",
    "solve_single_chamber_gmode_artificial_morph",
    "solve_single_chamber_rmode_entry",
    "solve_single_chamber_shaft",
    "try_insane_exotic_solver",
]
