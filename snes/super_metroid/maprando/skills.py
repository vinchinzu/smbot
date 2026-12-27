"""Deterministic Map Rando execution micro-skills.

Reusable, read-only-RAM execution skills for :mod:`super_metroid.maprando.runner`:
weapon selection, locked door cap unlocking, elevator riding, single-wall spire
wall-jump climbing, Gunship/refill stations, and Map-Rando-safe gray-door clear
and drop-sweep wrappers. Zero RAM writes.
"""

from __future__ import annotations

import inspect
import math
import time
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import plm, ram
from super_metroid.combat.enemies.scan import enemies_from_ram
from super_metroid.dev import common
from super_metroid.rooms import pathfind
from super_metroid.rooms.pathfind import InventoryCaps
from super_metroid.routes.controller_common import CROUCH_POSES, POSE_ELEVATOR, is_morph
from super_metroid.routes.skills import beam

# Selected-item indices ($7E:09D2).
WEAPON_BEAM = 0
WEAPON_MISSILE = 1
WEAPON_SUPER = 2
WEAPON_POWER_BOMB = 3
WEAPON_GRAPPLE = 4
WEAPON_XRAY = 5

ADDR_PROJECTILE_COUNT = 0x0CCE
ADDR_BOMB_COUNTER = 0x0CD2
_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_NORMAL = 0xE695
_SAMUS_INPUT_CARRIED = 0xE713
_ADDR_MESSAGE_BOX_INDEX = 0x1C1F
_ADDR_ROOM_KILL_TARGET = 0x0E52
_ADDR_ELEVATOR_PROPERTIES = 0x0E16
_ADDR_ELEVATOR_STATUS = 0x0E18
_ENEMY_ELEVATOR = 0xD73F
_LANDING_POSES: frozenset[int] = frozenset({0xA4, 0xA5})
_RESPAWN_SHOT_BLOCK_PLM_IDS: frozenset[int] = frozenset({0xD064, 0xD068, 0xD06C, 0xD070})
_NON_FARMABLE_ENEMY_IDS: frozenset[int] = frozenset({_ENEMY_ELEVATOR, 0xD53F})
_CORRIDOR_BLOCKER_ENEMY_IDS: frozenset[int] = frozenset({0xE6FF, 0xE73F})  # Fune, Namihe

_ROOM_LANDING_SITE = 0x91F8
_ROOM_CRAB_HOLE = 0xD21C
_ROOM_MAIN_STREET = 0xCFC9
_ROOM_AQUEDUCT = 0xD5A7
_ROOM_RED_TOWER = 0xA253
_ROOM_SPRING_BALL_MAZE = 0xB510
_ROOM_BOTWOON_HALLWAY = 0xD617
_ROOM_SHAKTOOL = 0xD8C5
_ROOM_BOTWOON_ETANK = 0xD7E4
_ROOM_BIG_BOY = 0xDCB1
_ROOM_MISSION_IMPOSSIBLE = 0x9E11
_ROOM_WRECKED_SHIP_SHAFT = 0xCAF6
_ROOM_WATERWAY_ETANK = 0xA0D2
_ENEMY_RISING_SHUTTER = 0xD53F
_SHIP_POS_PX = (1152, 1088)
_SHIP_DETECT_RADIUS_PX = 140.0

# Gadora PLM IDs and known eye-open / defeated instruction pointers (bank $84).
_GADORA_PLM_IDS: frozenset[int] = frozenset({0xDB48, 0xDB4C, 0xDB52, 0xDB56, 0xDB5A, 0xDB60})
_GADORA_BODY_IDS: frozenset[int] = frozenset({0xDB48, 0xDB56})
_GADORA_OPEN_INSTRS: frozenset[int] = frozenset({0xD846, 0xD985, 0xD98D, 0xD995})
_GADORA_DEFEATED_INSTRS: frozenset[int] = frozenset({0xD8D7, 0xD8DB, 0xC4B8})

_BEAM_LOCK_MASKS: dict[str, int] = {
    "blue": 0, "beam": 0, "open": 0, "none": 0,
    "charge": ram.CHARGE_BEAM_MASK, "ice": ram.ICE_BEAM_MASK,
    "wave": ram.WAVE_BEAM_MASK, "spazer": ram.SPAZER_BEAM_MASK, "plasma": ram.PLASMA_BEAM_MASK,
}
_PASSABLE_CAP_CLIPS: frozenset[int] = frozenset({0x0, 0x9})

# Wall-jump chord palette proven on 0-item single-wall spires (Landing Site east spire).
WALL_JUMP_CHORDS: tuple[str, ...] = (
    "-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
    "R+A/L+A/L+A", "L+A/R+A/R+A", "R/L+A/L+A", "L/R+A/R+A",
)


# ---------------------------------------------------------------------------
# Internal session, RAM, and pose helpers
# ---------------------------------------------------------------------------


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _deadline_kwargs(fn: Any, deadline: float | None) -> dict[str, Any]:
    if deadline is None:
        return {}
    try:
        sig = inspect.signature(fn)
        if "deadline" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        ):
            return {"deadline": deadline}
    except (TypeError, ValueError):
        pass
    return {}


def _sync_session(session: Any) -> ram.SuperMetroidState:
    if hasattr(session, "sync_state"):
        return session.sync_state()
    env = getattr(session, "env", None)
    if env is not None:
        session.state = ram.parse_env_state(env, frame=int(getattr(session, "frame", 0)))
    return session.state


def _restore_snapshot(session: Any, blob: bytes, frame: int | None = None) -> None:
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        env.em.set_state(blob)
    if frame is not None:
        session.frame = frame
        rec = getattr(session, "frames", None)
        if isinstance(rec, list) and len(rec) > frame:
            del rec[frame:]
    _sync_session(session)


def _step(session: Any, *names: str, reason: str = "skill") -> ram.SuperMetroidState:
    return session.step(buttons(*names) if names else idle_action(), reason)


def _step_for(session: Any, count: int, *names: str, stop: Callable[[], bool] | None = None, reason: str = "skill") -> int:
    used = 0
    for _ in range(max(0, count)):
        if stop is not None and stop():
            break
        _step(session, *names, reason=reason)
        used += 1
    return used


def _read_u16(session: Any, addr: int, default: int = 0) -> int:
    env = getattr(session, "env", None)
    try:
        return int(ram.read_wram_u16(env, addr)) if env is not None else default
    except Exception:
        return default


def _ram_bytes(session: Any) -> np.ndarray | None:
    env = getattr(session, "env", None)
    try:
        raw = env.get_ram() if (env is not None and hasattr(env, "get_ram")) else None
    except Exception:
        return None
    return None if raw is None else np.asarray(raw, dtype=np.uint8)


def _read_cap_clip(session: Any, cap_px: tuple[int, int]) -> int | None:
    env = getattr(session, "env", None)
    try:
        clipdata = ram.read_room_clipdata(env) if env is not None else None
    except Exception:
        return None
    if clipdata is None or clipdata.clip.size == 0:
        return None
    bx, by = int(cap_px[0]) // 16, int(cap_px[1]) // 16
    return int(clipdata.clip[by, bx]) if (0 <= bx < clipdata.width and 0 <= by < clipdata.height) else None


def _find_door_plm_near(ram_buf: np.ndarray | None, cap_px: tuple[int, int], radius_px: float = 48.0) -> plm.DoorPlm | None:
    if ram_buf is None or len(ram_buf) < plm.ADDR_PLM_VAR + plm.N_PLMS * 2:
        return None
    matches = [
        (math.hypot(d.px - cap_px[0], d.py - cap_px[1]), d)
        for d in plm.door_plms(ram_buf)
        if math.hypot(d.px - cap_px[0], d.py - cap_px[1]) <= radius_px
    ]
    return min(matches, key=lambda pair: pair[0])[1] if matches else None


def _plm_slot_state(ram_buf: np.ndarray | None, slot: int | None) -> tuple[int, int] | None:
    if ram_buf is None or slot is None:
        return None
    id_addr, inst_addr = plm.ADDR_PLM_ID + 2 * slot, plm.ADDR_PLM_INST + 2 * slot
    if inst_addr + 1 >= len(ram_buf):
        return None
    return (
        int(ram_buf[id_addr]) | (int(ram_buf[id_addr + 1]) << 8),
        int(ram_buf[inst_addr]) | (int(ram_buf[inst_addr + 1]) << 8),
    )


_LOW_MOVEMENT_TYPES: frozenset[int] = frozenset({0x04, 0x05, 0x07, 0x08, 0x11, 0x12, 0x13})
_MORPH_MOVEMENT_TYPES: frozenset[int] = frozenset({0x04, 0x07, 0x08, 0x11, 0x12, 0x13})
_EXTRA_LOW_POSES: frozenset[int] = frozenset({0x3D, 0x3E})


def _is_morphed_state(st: ram.SuperMetroidState) -> bool:
    return is_morph(int(st.pose)) or int(st.movement_type) in _MORPH_MOVEMENT_TYPES


def _is_standing_pose(pose: int) -> bool:
    return not is_morph(pose) and pose not in CROUCH_POSES and pose not in _EXTRA_LOW_POSES


def _is_low_state(st: ram.SuperMetroidState) -> bool:
    return not _is_standing_pose(int(st.pose)) or int(st.movement_type) in _LOW_MOVEMENT_TYPES


def _is_standing_at_rest(st: ram.SuperMetroidState) -> bool:
    return (
        int(st.vertical_direction) == 0
        and int(st.movement_type) == 0
        and int(st.velocity_y) == 0
        and int(st.velocity_x) == 0
        and int(getattr(st, "momentum_x", 0)) == 0
        and _is_standing_pose(int(st.pose))
    )


def _stand_up(session: Any, max_frames: int = 24) -> tuple[bool, int]:
    frames = 0
    while frames < max_frames and _is_low_state(session.state):
        _step(session, "UP", reason="skill_stand_up")
        frames += 1
        if frames < max_frames and _is_low_state(session.state):
            _step(session, reason="skill_stand_gap")
            frames += 1
    return not _is_low_state(session.state), frames


def _morph_down(session: Any, max_frames: int = 36) -> tuple[bool, int]:
    frames = 0
    while frames < max_frames and not _is_morphed_state(session.state):
        for btn, n in ((("DOWN",), 2), ((), 2), (("DOWN",), 3), ((), 5)):
            used = _step_for(
                session,
                min(n, max_frames - frames),
                *btn,
                stop=lambda: _is_morphed_state(session.state),
                reason="skill_morph",
            )
            frames += used
            if frames >= max_frames or _is_morphed_state(session.state):
                break
    return _is_morphed_state(session.state), frames


def _wait_door_transition(
    session: Any,
    start_room_id: int,
    *,
    max_frames: int = 320,
    settle_frames: int = 2,
    hold_buttons: Sequence[str] = (),
    deadline: float | None = None,
) -> tuple[bool, int]:
    frames = 0
    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, frames
        st = session.state
        if int(st.room_id) != start_room_id and int(st.game_state) == ram.GS_ORDINARY and int(st.door_transition) == 0:
            if settle_frames > 0:
                frames += _step_for(session, settle_frames, *hold_buttons, reason="skill_door_settle")
            return True, frames
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames
        _step(session, *hold_buttons, reason="skill_door_wait")
        frames += 1
    st = session.state
    return (int(st.room_id) != start_room_id and int(st.game_state) == ram.GS_ORDINARY and int(st.door_transition) == 0), frames


# ---------------------------------------------------------------------------
# 1. Weapon selection & door unlocking micro-skills
# ---------------------------------------------------------------------------


def _has_weapon_item(st: ram.SuperMetroidState, target: int) -> bool:
    checks = {
        WEAPON_BEAM: True,
        WEAPON_MISSILE: int(st.missiles) > 0,
        WEAPON_SUPER: int(st.super_missiles) > 0,
        WEAPON_POWER_BOMB: int(st.power_bombs) > 0,
        WEAPON_GRAPPLE: bool(st.grapple),
        WEAPON_XRAY: bool(st.xray),
    }
    return bool(checks.get(target, False))


def _pulse_until(session: Any, btn: str, target_pred: Callable[[], bool], max_frames: int, reason: str) -> int:
    frames = 0
    while frames < max_frames and not target_pred():
        _step(session, btn, reason=reason)
        frames += 1
        if frames < max_frames and not target_pred():
            _step(session, reason=f"{reason}_gap")
            frames += 1
    return frames


def ensure_weapon_selected(session: Any, target_item_index: int, max_frames: int = 40) -> tuple[bool, int]:
    """Select ``target_item_index`` (0=Beam..5=X-Ray) using Y cancel and SELECT cycling."""
    target = int(target_item_index)
    if target < WEAPON_BEAM or target > WEAPON_XRAY or not _has_weapon_item(session.state, target):
        return False, 0
    if int(session.state.selected_item) == target:
        return True, 0
    if max_frames <= 0:
        return False, 0

    frames = 0
    if target == WEAPON_BEAM:
        frames += _pulse_until(session, "Y", lambda: int(session.state.selected_item) == WEAPON_BEAM, max_frames, "skill_weapon_cancel")
        return int(session.state.selected_item) == WEAPON_BEAM, frames

    if int(session.state.selected_item) > target and frames < max_frames:
        _step(session, "Y", reason="skill_weapon_reset")
        frames += 1
        if int(session.state.selected_item) != target and frames < max_frames:
            _step(session, reason="skill_weapon_reset_gap")
            frames += 1

    frames += _pulse_until(
        session,
        "SELECT",
        lambda: int(session.state.selected_item) == target or not _has_weapon_item(session.state, target),
        max_frames - frames,
        "skill_weapon_select",
    )
    return int(session.state.selected_item) == target, frames


def _aim_buttons_for_cap(st: ram.SuperMetroidState, cap_px: tuple[int, int], door_direction: str | None) -> tuple[str, tuple[str, ...]]:
    dx, dy = int(cap_px[0]) - int(st.samus_x), int(cap_px[1]) - int(st.samus_y)
    dnorm = (door_direction or "").strip().lower()
    if dnorm in ("left", "west", "right", "east"):
        if dx > 0:
            return "right", ("RIGHT",)
        if dx < 0:
            return "left", ("LEFT",)
        return ("right", ("RIGHT",)) if dnorm in ("right", "east") else ("left", ("LEFT",))
    if dnorm == "up":
        return "up", ("UP",)
    if dnorm == "down":
        return "down", ("DOWN",)
    if abs(dy) > abs(dx) + 20:
        return ("up", ("UP",)) if dy < 0 else ("down", ("RIGHT" if dx >= 0 else "LEFT", "L"))
    if dx > 0:
        return "right", ("RIGHT",)
    if dx < 0:
        return "left", ("LEFT",)
    fallback = {"right": ("RIGHT",), "east": ("RIGHT",), "left": ("LEFT",), "west": ("LEFT",), "up": ("UP",), "down": ("RIGHT", "L")}
    if dnorm in fallback:
        axis = "right" if dnorm in ("right", "east") else ("left" if dnorm in ("left", "west") else dnorm)
        return axis, fallback[dnorm]
    return ("right", ("RIGHT",)) if st.facing_right else ("left", ("LEFT",))


def _is_facing_axis(st: ram.SuperMetroidState, axis: str) -> bool:
    return bool(st.facing_right) if axis == "right" else (bool(st.facing_left) if axis == "left" else True)


def _is_door_cap_open(
    session: Any,
    cap_px: tuple[int, int],
    *,
    start_room_id: int,
    init_slot: int | None,
    init_pid: int | None,
    init_clip: int | None,
    lock_color: str,
) -> bool:
    st = session.state
    if int(st.room_id) != start_room_id or int(st.door_transition) != 0:
        return True
    cur_clip = _read_cap_clip(session, cap_px)
    slot_info = _plm_slot_state(_ram_bytes(session), init_slot)

    if lock_color in ("gadora", "eye"):
        gadora_gone = init_slot is None or (
            slot_info is not None and (slot_info[0] == 0 or slot_info[0] not in _GADORA_PLM_IDS or slot_info[1] in _GADORA_DEFEATED_INSTRS)
        )
        return gadora_gone and (cur_clip is None or cur_clip in _PASSABLE_CAP_CLIPS)

    if cur_clip is not None and cur_clip in _PASSABLE_CAP_CLIPS:
        if init_clip is None or init_clip not in _PASSABLE_CAP_CLIPS or init_slot is None:
            return True

    if init_slot is not None and slot_info is not None:
        pid = slot_info[0]
        if pid == 0:
            return True
        if init_pid is not None and pid != init_pid:
            cls = plm.classify_door_plm(pid)
            if (cls is None or cls[0] == "blue") and (cur_clip is None or cur_clip in _PASSABLE_CAP_CLIPS):
                return True
    return False


def _select_door_weapon(st: ram.SuperMetroidState, color: str) -> int | None:
    if color in _BEAM_LOCK_MASKS:
        mask = _BEAM_LOCK_MASKS[color]
        return WEAPON_BEAM if (mask == 0 or bool(int(st.collected_beams) & mask)) else None
    if color in ("red", "missile"):
        return WEAPON_SUPER if int(st.super_missiles) >= 1 else (WEAPON_MISSILE if int(st.missiles) >= 5 else None)
    if color in ("green", "super"):
        return WEAPON_SUPER if int(st.super_missiles) >= 1 else None
    if color in ("gadora", "eye"):
        return WEAPON_SUPER if int(st.super_missiles) >= 1 else (WEAPON_MISSILE if int(st.missiles) >= 3 else None)
    return None


def _open_yellow_door(
    session: Any,
    is_open: Callable[[], bool],
    max_frames: int,
    deadline: float | None = None,
) -> tuple[bool, int]:
    st = session.state
    if int(st.power_bombs) < 1 or not bool(st.morph_ball) or _deadline_exceeded(deadline):
        return False, 0
    ok_sel, frames = ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=min(40, max_frames))
    if not ok_sel or _deadline_exceeded(deadline):
        return False, frames
    ok_morph, used = _morph_down(session, max_frames=min(36, max_frames - frames))
    frames += used
    if not ok_morph or _deadline_exceeded(deadline):
        return False, frames

    pb_before, laid = int(session.state.power_bombs), False
    for _ in range(4):
        if frames >= max_frames or is_open() or _deadline_exceeded(deadline):
            break
        _step(session, "X", reason="skill_yellow_lay_pb")
        frames += 1
        if int(session.state.power_bombs) < pb_before:
            laid = True
            break
        if frames < max_frames:
            _step(session, reason="skill_yellow_pb_gap")
            frames += 1
            if int(session.state.power_bombs) < pb_before:
                laid = True
                break
    if not laid and not is_open():
        return False, frames

    frames += _step_for(
        session,
        max_frames - frames,
        stop=lambda: is_open() or _deadline_exceeded(deadline),
        reason="skill_yellow_wait_blast",
    )
    opened = is_open()
    if opened and frames < max_frames and not _deadline_exceeded(deadline):
        _, u = _stand_up(session, max_frames=min(24, max_frames - frames))
        frames += u
    return opened, frames


def _open_gadora_door(
    session: Any,
    cap_px: tuple[int, int],
    door_direction: str | None,
    target_weapon: int,
    init_plm: plm.DoorPlm | None,
    is_open: Callable[[], bool],
    max_frames: int,
    deadline: float | None = None,
) -> tuple[bool, int]:
    ram_buf = _ram_bytes(session)
    gadora_slot = next(
        (d.slot for d in (plm.door_plms(ram_buf) if ram_buf is not None else ()) if d.plm_id in _GADORA_BODY_IDS and math.hypot(d.px - cap_px[0], d.py - cap_px[1]) <= 64.0),
        init_plm.slot if (init_plm is not None and init_plm.plm_id in _GADORA_PLM_IDS) else None,
    )
    frames = shots_fired = cooldown = wait_since = 0
    max_shots = 2 if target_weapon == WEAPON_SUPER else 5

    while frames < max_frames and not is_open() and not _deadline_exceeded(deadline):
        g_info = _plm_slot_state(_ram_bytes(session), gadora_slot)
        alive = g_info is not None and g_info[0] in _GADORA_PLM_IDS and g_info[1] not in _GADORA_DEFEATED_INSTRS

        if gadora_slot is not None and not alive:
            if int(session.state.selected_item) != WEAPON_BEAM:
                _, u = ensure_weapon_selected(session, WEAPON_BEAM, max_frames=min(10, max_frames - frames))
                frames += u
            _, aim_btns = _aim_buttons_for_cap(session.state, cap_px, door_direction)
            if cooldown <= 0 and frames < max_frames:
                _step(session, *aim_btns, "X", reason="skill_gadora_blue_shell")
                frames += 1
                cooldown = 12
            elif frames < max_frames:
                _step(session, reason="skill_gadora_wait_open")
                frames += 1
                cooldown -= 1
            continue

        eye_open = g_info is not None and g_info[1] in _GADORA_OPEN_INSTRS
        periodic_ready = (gadora_slot is None and wait_since >= 2) or wait_since >= 75
        if (eye_open or periodic_ready) and cooldown <= 0 and shots_fired < max_shots:
            if not _has_weapon_item(session.state, target_weapon):
                break
            if int(session.state.selected_item) != target_weapon:
                ok_s, u = ensure_weapon_selected(session, target_weapon, max_frames=min(20, max_frames - frames))
                frames += u
                if not ok_s:
                    break
            _, aim_btns = _aim_buttons_for_cap(session.state, cap_px, door_direction)
            frames += _step_for(session, min(2, max_frames - frames), *aim_btns, "X", stop=is_open, reason="skill_gadora_fire")
            shots_fired += 1
            cooldown = 28 if target_weapon == WEAPON_SUPER else 12
            wait_since = 0
        else:
            _step(session, reason="skill_gadora_wait_eye")
            frames += 1
            cooldown = max(0, cooldown - 1)
            wait_since += 1
    return is_open(), frames


def open_locked_door_at_cap(
    session: Any,
    cap_px: tuple[int, int],
    lock_color: str,
    *,
    door_direction: str | None = None,
    max_frames: int = 240,
    cancel_to_beam: bool = False,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Deterministically unlock a door cap at ``cap_px`` for ``lock_color``.

    Handles beam/blue/colored-beam, red (prefers 1 Super else 5 Missiles),
    green (1 Super), yellow (Power Bomb), and Gadora locks. Watches live ``$7F``
    clipdata and door PLM slots so we stop immediately once open.
    """
    if _deadline_exceeded(deadline):
        return False, 0
    color = (lock_color or "blue").strip().lower()
    st = session.state
    start_room_id = int(st.room_id)
    init_plm = _find_door_plm_near(_ram_bytes(session), cap_px)
    init_slot = init_plm.slot if init_plm is not None else None
    init_pid = init_plm.plm_id if init_plm is not None else None
    init_clip = _read_cap_clip(session, cap_px)

    if init_plm is None and init_clip is not None and init_clip in _PASSABLE_CAP_CLIPS:
        return True, 0

    def _opened() -> bool:
        return _is_door_cap_open(
            session, cap_px, start_room_id=start_room_id, init_slot=init_slot, init_pid=init_pid, init_clip=init_clip, lock_color=color
        )

    def _finish(ok: bool, used: int) -> tuple[bool, int]:
        if ok and cancel_to_beam and used < max_frames and int(session.state.selected_item) != WEAPON_BEAM and not _deadline_exceeded(deadline):
            _, c = ensure_weapon_selected(session, WEAPON_BEAM, max_frames=max_frames - used)
            used += c
        return ok, used

    if color in ("yellow", "power_bomb", "pb"):
        ok, used = _open_yellow_door(session, _opened, max_frames, deadline=deadline)
        return _finish(ok, used)

    target_weapon = _select_door_weapon(st, color)
    if target_weapon is None:
        return False, 0

    ok_stand, frames = _stand_up(session, max_frames=min(24, max_frames))
    if (not ok_stand and frames >= max_frames) or _deadline_exceeded(deadline):
        return False, frames

    ok_sel, used = ensure_weapon_selected(session, target_weapon, max_frames=min(40, max_frames - frames))
    frames += used
    if not ok_sel or _deadline_exceeded(deadline):
        return False, frames

    axis, aim_btns = _aim_buttons_for_cap(session.state, cap_px, door_direction)
    frames += _step_for(session, min(4, max_frames - frames), *aim_btns, stop=lambda: _is_facing_axis(session.state, axis), reason="skill_door_face")

    if color == "charge":
        while frames < max_frames and not _opened() and not _deadline_exceeded(deadline):
            _, aim_btns = _aim_buttons_for_cap(session.state, cap_px, door_direction)
            hold_n = min(65, max(1, max_frames - frames - 4))
            frames += _step_for(
                session, hold_n, *aim_btns, "X",
                stop=lambda: _opened() or _deadline_exceeded(deadline),
                reason="skill_charge_hold",
            )
            if _opened() or frames >= max_frames or _deadline_exceeded(deadline):
                break
            _step(session, *aim_btns, reason="skill_charge_release")
            frames += 1
            frames += _step_for(
                session, min(28, max_frames - frames),
                stop=lambda: _opened() or _deadline_exceeded(deadline),
                reason="skill_charge_wait",
            )
        return _finish(_opened(), frames)

    if color in ("gadora", "eye"):
        ok, used = _open_gadora_door(session, cap_px, door_direction, target_weapon, init_plm, _opened, max_frames - frames, deadline=deadline)
        return _finish(ok, frames + used)

    is_floor_hatch = (door_direction or "").strip().lower() == "down"
    is_ceiling_hatch = (door_direction or "").strip().lower() == "up"
    is_side_hatch = (door_direction or "").strip().lower() in ("left", "west", "right", "east")
    check_side_ammo = is_side_hatch and target_weapon in (WEAPON_MISSILE, WEAPON_SUPER)

    def _side_aligned(cur: ram.SuperMetroidState) -> bool:
        cap_y = int(cap_px[1])
        return (
            int(cur.vertical_direction) == 0
            and int(cur.movement_type) not in (3, 20)
            and (cap_y - 24) <= int(cur.samus_y) <= (cap_y + 64)
        )

    def _wait_side_ground(limit: int = 30) -> bool:
        nonlocal frames
        if not check_side_ammo:
            return True
        wait_g = 0
        while (
            wait_g < min(limit, max_frames - frames)
            and (int(session.state.vertical_direction) != 0 or int(session.state.movement_type) in (3, 20))
            and not _opened()
            and not _deadline_exceeded(deadline)
        ):
            _step(session, reason="skill_door_settle_ground")
            frames += 1
            wait_g += 1
        return _side_aligned(session.state)

    if check_side_ammo and not _wait_side_ground(30):
        return _finish(_opened(), frames)

    gap = 32 if target_weapon == WEAPON_SUPER else (10 if target_weapon == WEAPON_MISSILE else 12)
    max_shots = 2 if target_weapon == WEAPON_SUPER else (6 if target_weapon == WEAPON_MISSILE else 8)
    shots = 0
    while frames < max_frames and not _opened() and shots < max_shots and not _deadline_exceeded(deadline):
        if check_side_ammo and shots > 0 and not _wait_side_ground(20):
            break
        if not _has_weapon_item(session.state, target_weapon):
            break
        if int(session.state.selected_item) != target_weapon:
            ok_s, u = ensure_weapon_selected(session, target_weapon, max_frames=min(20, max_frames - frames))
            frames += u
            if not ok_s:
                break
        _, aim_btns = _aim_buttons_for_cap(session.state, cap_px, door_direction)
        if is_floor_hatch:
            # Stand fully before hopping so A actually jumps instead of uncrouching,
            # then aim DOWN airborne and wait neutrally so we never land crouched.
            if _is_low_state(session.state) and frames < max_frames:
                _, u = _stand_up(session, max_frames=min(12, max_frames - frames))
                frames += u
            if int(session.state.vertical_direction) == 0 and frames < max_frames:
                frames += _step_for(session, min(6, max_frames - frames), reason="skill_door_floor_settle")
                frames += _step_for(session, min(6, max_frames - frames), "A", stop=_opened, reason="skill_door_floor_hop")
                frames += _step_for(session, min(2, max_frames - frames), "DOWN", stop=_opened, reason="skill_door_floor_aim")
            frames += _step_for(session, min(4, max_frames - frames), "DOWN", "X", stop=_opened, reason=f"skill_door_fire_{color}")
            shots += 1
            frames += _step_for(
                session, min(max(gap, 22), max_frames - frames),
                stop=lambda: _opened() or _deadline_exceeded(deadline),
                reason=f"skill_door_wait_{color}",
            )
            continue
        if is_ceiling_hatch:
            hatch_cx = int(cap_px[0]) + 24
            cap_y = int(cap_px[1])
            # Stay close beneath the 4-tile ceiling hatch so every shot hits on-screen.
            # If falling without footing (e.g. Fish Tank), Space-Jump back up before firing.
            if int(session.state.samus_y) > cap_y + 110:
                if bool(int(session.state.equipped_items) & ram.SPACE_JUMP_MASK) and frames < max_frames:
                    from super_metroid.maprando import reactive_nav

                    f_pre = int(getattr(session, "frame", 0))
                    reactive_nav.run_reactive_nav(
                        session, (hatch_cx, cap_y + 44), goal_kind="region", goal_radius_px=24.0,
                        max_frames=min(420, max_frames - frames), stall_frames=180,
                        restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
                    )
                    frames += max(0, int(getattr(session, "frame", f_pre)) - f_pre)
                if int(session.state.samus_y) > cap_y + 140:
                    break
            frames += _step_for(session, min(2, max_frames - frames), "UP", stop=_opened, reason="skill_door_ceil_aim")
            frames += _step_for(session, min(2, max_frames - frames), "UP", "X", stop=_opened, reason=f"skill_door_fire_{color}")
            shots += 1
            for _ in range(min(gap, max_frames - frames)):
                if _opened() or _deadline_exceeded(deadline):
                    break
                dx_h = hatch_cx - int(session.state.samus_x)
                btns_w = ("RIGHT",) if dx_h > 14 else (("LEFT",) if dx_h < -14 else ("UP",))
                _step(session, *btns_w, reason=f"skill_door_wait_{color}")
                frames += 1
            continue
        frames += _step_for(session, min(2, max_frames - frames), *aim_btns, "X", stop=_opened, reason=f"skill_door_fire_{color}")
        shots += 1
        frames += _step_for(
            session, min(gap, max_frames - frames),
            stop=lambda: _opened() or _deadline_exceeded(deadline),
            reason=f"skill_door_wait_{color}",
        )

    frames += _step_for(
        session, min(20, max_frames - frames),
        stop=lambda: _opened() or _deadline_exceeded(deadline),
        reason="skill_door_tail",
    )
    return _finish(_opened(), frames)


# ---------------------------------------------------------------------------
# 2. Elevator riding skill
# ---------------------------------------------------------------------------


def is_elevator_node(room_model: Any, node_id: int) -> bool:
    """Return True if ``node_id`` in ``room_model`` is an elevator node."""
    nodes = getattr(room_model, "nodes", None) if room_model is not None else None
    node = nodes.get(node_id) if nodes is not None else None
    if node is None:
        return False
    if str(getattr(node, "node_sub_type", "") or "").strip().lower() == "elevator":
        return True
    node_type = str(getattr(node, "node_type", "") or "").strip().lower()
    name = str(getattr(node, "name", "") or "").strip().lower()
    return "elevator" in name and node_type not in ("junction", "item", "utility", "event")


def elevator_direction_for_node(room_model: Any, node_id: int) -> str | None:
    """Infer ``'UP'`` or ``'DOWN'`` for an elevator node from ``door_orientation``."""
    nodes = getattr(room_model, "nodes", None) if room_model is not None else None
    node = nodes.get(node_id) if nodes is not None else None
    orient = str(getattr(node, "door_orientation", "") or "").strip().lower() if node is not None else ""
    return "UP" if orient == "up" else ("DOWN" if orient == "down" else None)


def elevator_boarding_position(env: Any, door_px: tuple[int, int]) -> tuple[int, int]:
    """Use the live platform when the door tile is below or above its boarding point."""
    elevators = [enemy for enemy in enemies_from_ram(env.get_ram()) if enemy.enemy_id == _ENEMY_ELEVATOR]
    if not elevators:
        return door_px
    platform = min(elevators, key=lambda enemy: math.hypot(enemy.x - door_px[0], enemy.y - door_px[1]))
    return platform.x, platform.y - 16


def _elevator_started(
    st: ram.SuperMetroidState,
    start_room_id: int,
    session: Any | None = None,
) -> bool:
    if (
        int(st.room_id) != start_room_id
        or int(st.door_transition) != 0
        or int(st.game_state) != ram.GS_ORDINARY
    ):
        return True
    env = getattr(session, "env", None) if session is not None else None
    has_wram = env is not None and (
        getattr(env, "wram", None) is not None or callable(getattr(env, "get_ram", None))
    )
    if has_wram:
        # $0E18 (elevator_status): 0=idle, 1=departing, 2=transition/riding, 3=arriving/settling.
        # On arrival at an elevator, Samus still has pose=0x9B/$0A60=0xE913/$0E18=3 until
        # the platform finishes settling; only status 1 or 2 means we started leaving.
        elev_status = _read_u16(session, _ADDR_ELEVATOR_STATUS, 0)
        return elev_status in (1, 2)
    return int(st.pose) == POSE_ELEVATOR


def board_and_ride_elevator(
    session: Any,
    pad_px: tuple[int, int],
    start_room_id: int,
    *,
    direction: str | None = None,
    max_align_frames: int = 120,
    max_ride_frames: int = 900,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Align onto an elevator pad, press DOWN/UP from full rest, and ride to the destination room."""
    frames = align_used = 0
    # If Samus is still being carried onto the platform from an incoming elevator ride
    # ($0E18 == 3), let the arrival finish before trying to board/depart.
    if _read_u16(session, _ADDR_ELEVATOR_STATUS, 0) == 3:
        frames += _step_for(
            session,
            240,
            stop=lambda: (
                _read_u16(session, _ADDR_ELEVATOR_STATUS, 0) != 3
                or int(session.state.room_id) != start_room_id
                or _deadline_exceeded(deadline)
            ),
            reason="skill_elev_arrival_settle",
        )
        if _deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
    # After arriving on an elevator, Samus remains in POSE_ELEVATOR (0x9B) with
    # elevator_properties ($0E16) == 0 until she taps Left/Right to step onto
    # the platform in a normal standing pose.
    if (
        int(session.state.pose) == POSE_ELEVATOR
        and _read_u16(session, _ADDR_ELEVATOR_STATUS, 0) == 0
    ):
        frames += _step_for(
            session,
            3,
            "RIGHT",
            stop=lambda: int(session.state.pose) != POSE_ELEVATOR,
            reason="skill_elev_unfreeze_pose",
        )
        frames += _step_for(
            session,
            10,
            stop=lambda: (
                _read_u16(session, _ADDR_ELEVATOR_PROPERTIES, 0) != 0
                or int(session.state.room_id) != start_room_id
            ),
            reason="skill_elev_unfreeze_settle",
        )
    pad_x, pad_y = int(pad_px[0]), int(pad_px[1])
    has_live_elev = False
    elev_stand_y = pad_y
    env = getattr(session, "env", None)
    ram_init = _ram_bytes(session)
    if ram_init is not None:
        try:
            elevs = [e for e in enemies_from_ram(ram_init) if e.enemy_id == _ENEMY_ELEVATOR]
            if elevs:
                plat = min(elevs, key=lambda e: math.hypot(int(e.x) - pad_x, int(e.y) - pad_y))
                pad_x = int(plat.x)
                # Standing Samus rests ~26 px above the elevator enemy center (e.g. 680 on 706).
                elev_stand_y = int(plat.y) - 26
                has_live_elev = True
        except Exception:
            pass

    tol, triggered = 4, False
    try_order = ("UP", "DOWN") if (direction or "").strip().upper() == "UP" else ("DOWN", "UP")
    prev_x = int(session.state.samus_x)
    same_x_frames = 0
    reapproaches = 0
    trigger_cycles = 0

    while align_used < max_align_frames and not triggered:
        if _deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        st = session.state
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames, "dead"
        if _elevator_started(st, start_room_id, session):
            triggered = True
            break
        if _is_low_state(st):
            _, u = _stand_up(session, max_frames=min(24, max_align_frames - align_used))
            frames += u
            align_used += u
            prev_x = int(session.state.samus_x)
            same_x_frames = 0
            continue

        cur_x, cur_y = int(st.samus_x), int(st.samus_y)
        dx = pad_x - cur_x
        below_pad = has_live_elev and cur_y > elev_stand_y + 12

        # If Samus arrived beside/below a floating elevator pedestal (e.g. Business Center n7
        # or Green Brinstar Main Shaft n1), use reactive nav to climb back onto the pedestal top.
        if (
            has_live_elev
            and env is not None
            and reapproaches < 2
            and int(st.vertical_direction) == 0
            and (cur_y > elev_stand_y + 44 or (below_pad and abs(dx) > 48))
        ):
            reapproaches += 1
            try:
                from super_metroid.maprando import reactive_nav

                r_el = reactive_nav.run_reactive_nav(
                    session,
                    (pad_x, elev_stand_y),
                    goal_kind="region",
                    goal_radius_px=16.0,
                    max_frames=min(240, max(90, max_align_frames)),
                    stall_frames=100,
                    restore_on_fail=False,
                    capture_best_snapshot=False,
                    deadline=deadline,
                )
                frames += int(r_el.frames)
                if r_el.reason == "deadline_exceeded":
                    return False, frames, "deadline_exceeded"
                prev_x = int(session.state.samus_x)
                same_x_frames = 0
                continue
            except Exception:
                pass

        # Hop over a 1-tile pedestal curb or climb a small vertical lip onto the elevator pad.
        if (
            int(st.vertical_direction) == 0
            and int(st.velocity_y) == 0
            and (below_pad or (abs(dx) > tol and same_x_frames >= 3))
        ):
            hop_dir = "RIGHT" if dx >= 0 else "LEFT"
            hop_used = _step_for(
                session,
                min(14, max_align_frames - align_used),
                hop_dir,
                "A",
                stop=lambda: (
                    _elevator_started(session.state, start_room_id, session)
                    or (
                        int(session.state.samus_y) <= elev_stand_y - 2
                        and abs(pad_x - int(session.state.samus_x)) <= tol + 6
                    )
                ),
                reason="skill_elev_hop",
            )
            frames += hop_used
            align_used += hop_used
            if _elevator_started(session.state, start_room_id, session):
                triggered = True
                break
            steer_used = _step_for(
                session,
                min(18, max_align_frames - align_used),
                hop_dir,
                stop=lambda: (
                    _elevator_started(session.state, start_room_id, session)
                    or (
                        int(session.state.vertical_direction) == 0
                        and int(session.state.velocity_y) == 0
                    )
                    or abs(pad_x - int(session.state.samus_x)) <= tol
                ),
                reason="skill_elev_hop_land",
            )
            frames += steer_used
            align_used += steer_used
            prev_x = int(session.state.samus_x)
            same_x_frames = 0
            continue

        if abs(dx) > tol:
            _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_elev_align")
            frames += 1
            align_used += 1
            new_x = int(session.state.samus_x)
            same_x_frames = same_x_frames + 1 if new_x == prev_x else 0
            prev_x = new_x
            if abs(dx) <= 14 and align_used < max_align_frames:
                _step(session, reason="skill_elev_brake")
                frames += 1
                align_used += 1
                prev_x = int(session.state.samus_x)
            continue
        same_x_frames = 0
        if not _is_standing_at_rest(st) or int(st.pose) in _LANDING_POSES:
            _step(session, reason="skill_elev_rest")
            frames += 1
            align_used += 1
            prev_x = int(session.state.samus_x)
            continue
        # On real ROMs, wait for the elevator enemy's contact flag ($0E16 != 0) before sending
        # the newly-pressed UP/DOWN edge; holding UP while $0E16 is still 0 wastes the edge.
        if has_live_elev and _read_u16(session, _ADDR_ELEVATOR_PROPERTIES, 1) == 0:
            wait_e = _step_for(
                session,
                min(10, max_align_frames - align_used),
                stop=lambda: (
                    _elevator_started(session.state, start_room_id, session)
                    or _read_u16(session, _ADDR_ELEVATOR_PROPERTIES, 1) != 0
                ),
                reason="skill_elev_contact_wait",
            )
            frames += wait_e
            align_used += wait_e
            if _elevator_started(session.state, start_room_id, session):
                triggered = True
                break

        for trig in try_order:
            if align_used >= max_align_frames or _deadline_exceeded(deadline):
                break
            if not _is_standing_at_rest(session.state) or int(session.state.pose) in _LANDING_POSES:
                _, u = _stand_up(session, max_frames=min(12, max_align_frames - align_used))
                frames += u
                align_used += u
                u2 = _step_for(
                    session,
                    max_align_frames - align_used,
                    stop=lambda: (
                        _is_standing_at_rest(session.state)
                        and int(session.state.pose) not in _LANDING_POSES
                    ),
                    reason="skill_elev_rest2",
                )
                frames += u2
                align_used += u2
            if align_used >= max_align_frames:
                break
            # The elevator checks newly-pressed UP/DOWN from rest: send two distinct pulses
            # separated by an idle gap so a missed landing/contact edge always gets a fresh edge.
            for _pulse_i in range(2):
                if align_used >= max_align_frames or _deadline_exceeded(deadline):
                    break
                _step(session, reason="skill_elev_register_rest")
                frames += 1
                align_used += 1
                u3 = _step_for(
                    session,
                    min(5, max_align_frames - align_used),
                    trig,
                    stop=lambda: _elevator_started(session.state, start_room_id, session),
                    reason=f"skill_elev_{trig.lower()}",
                )
                frames += u3
                align_used += u3
                if _elevator_started(session.state, start_room_id, session):
                    triggered = True
                    break
                u4 = _step_for(
                    session,
                    min(3, max_align_frames - align_used),
                    stop=lambda: _elevator_started(session.state, start_room_id, session),
                    reason="skill_elev_check",
                )
                frames += u4
                align_used += u4
                if _elevator_started(session.state, start_room_id, session):
                    triggered = True
                    break
                if trig == "DOWN" and _is_low_state(session.state):
                    # DOWN crouched Samus instead of starting an elevator -> don't repeat DOWN;
                    # stand back up cleanly and try the opposite direction.
                    _, u5 = _stand_up(session, max_frames=min(12, max_align_frames - align_used))
                    frames += u5
                    align_used += u5
                    break
            if triggered:
                break

        if not triggered:
            trigger_cycles += 1
            if has_live_elev and abs(int(session.state.samus_y) - elev_stand_y) > 12 and trigger_cycles < 3:
                continue
            if trigger_cycles == 1 and abs(pad_x - int(session.state.samus_x)) > 1:
                tol = 1
                continue
            if abs(pad_x - int(session.state.samus_x)) <= tol:
                break

    if _deadline_exceeded(deadline):
        return False, frames, "deadline_exceeded"
    if not triggered:
        return False, frames, "elevator_not_triggered"

    stable_y, last_y = 0, -1
    ride_cap = max(int(max_ride_frames), 1)
    ride_used = 0
    while ride_used < ride_cap:
        if _deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        st = session.state
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames, "dead"
        in_dest = int(st.room_id) != start_room_id
        carried = (
            _read_u16(session, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_CARRIED
            or _read_u16(session, _ADDR_ELEVATOR_STATUS, 0) != 0
        )
        # Tall elevator shafts (e.g. Blue Brinstar -> Morph Ball Room, ~694f) keep carrying
        # Samus through the destination room past a short caller ride cap; never abort mid-ride.
        if in_dest and carried and ride_cap < 900:
            ride_cap = 900
        # A descending arrival can have ordinary game state and pose 0 while
        # the platform is still carrying Samus through the destination shaft.
        if (
            in_dest and int(st.game_state) == ram.GS_ORDINARY
            and int(st.door_transition) == 0
            and _read_u16(session, _ADDR_SAMUS_INPUT_HANDLER) != _SAMUS_INPUT_CARRIED
        ):
            if int(st.pose) != POSE_ELEVATOR:
                frames += _step_for(session, 4, reason="skill_elev_settle")
                return True, frames, "ok"
            if int(st.samus_y) == last_y and int(st.velocity_y) == 0:
                stable_y += 1
                if stable_y >= 6:
                    frames += _step_for(session, 4, reason="skill_elev_settle")
                    return True, frames, "ok"
            else:
                stable_y, last_y = 0, int(st.samus_y)
        _step(session, reason="skill_elev_ride")
        frames += 1
        ride_used += 1

    return False, frames, "elevator_ride_timeout"


# ---------------------------------------------------------------------------
# 3. Single-wall / spire wall-jump climbing skill
# ---------------------------------------------------------------------------


def build_wall_jump_chords(
    *,
    include_shoot: bool = False,
    include_air_shoot: bool = False,
    include_morph: bool = False,
    include_bomb: bool = False,
) -> tuple[str, ...]:
    """Return a wall-jump-friendly chord palette for :class:`beam.BeamSpec`."""
    chords = list(WALL_JUMP_CHORDS)
    if include_shoot:
        chords.extend(("L+X", "R+X", "L+B+X", "R+B+X"))
    if include_air_shoot:
        chords.extend(("L+A+X", "R+A+X", "U+X"))
    if include_morph:
        chords.extend(("D/-/-", "D+A", "U/-/-"))
    if include_bomb:
        chords.append("X/-/-")
    return tuple(dict.fromkeys(chords))


def _budget_aware_beam_width(
    width: int,
    *,
    jobs: int,
    n_chords: int,
    max_frames: int,
    chunk: int,
    deadline: float | None,
) -> int:
    """Scale beam ``width`` down when ``deadline`` is tight so search reaches real depth."""
    if deadline is None:
        return int(width)
    rem_s = max(0.0, deadline - time.monotonic())
    if rem_s >= 28.0:
        return int(width)
    eff_jobs = max(1, int(jobs)) if int(jobs) > 0 else 4
    target_depths = max(35, min(int(max_frames) // max(1, int(chunk)), 105))
    budget_frames = rem_s * 0.85 * 6500.0 * eff_jobs
    frames_per_depth_per_w = max(1, int(n_chords) + 1) * max(1, int(chunk))
    fit_width = int(budget_frames / max(1, target_depths * frames_per_depth_per_w))
    return max(36, min(int(width), fit_width))


def _detect_overhead_shot_blocks(
    session: Any,
    clipdata: ram.RoomClipdata | None,
    guide: Sequence[tuple[int, int]],
) -> tuple[int, ...]:
    """Detect live or respawning overhead shot blocks along ascending segments of ``guide``.

    Catches both intact ``0xC`` shootable tiles and temporarily broken regenerating shot blocks
    that currently host an active respawn PLM (``0xD064/0xD068/0xD06C/0xD070``), which can
    re-solidify overhead mid-climb (e.g. Bubble Mountain n8->n3).
    """
    if clipdata is None or clipdata.clip.size == 0 or len(guide) < 2:
        return ()
    h, w = int(clipdata.height), int(clipdata.width)
    respawn_tiles: set[tuple[int, int]] = set()
    wram = _ram_bytes(session)
    if wram is not None and len(wram) >= plm.ADDR_PLM_BLOCK + 2 * plm.N_PLMS:
        for slot in range(plm.N_PLMS):
            pid_a = plm.ADDR_PLM_ID + 2 * slot
            pid = int(wram[pid_a]) | (int(wram[pid_a + 1]) << 8)
            if pid in _RESPAWN_SHOT_BLOCK_PLM_IDS:
                blk_a = plm.ADDR_PLM_BLOCK + 2 * slot
                bi = (int(wram[blk_a]) | (int(wram[blk_a + 1]) << 8)) // 2
                bx_p, by_p = bi % w, bi // w
                if 0 <= bx_p < w and 0 <= by_p < h:
                    respawn_tiles.add((bx_p, by_p))

    found_addrs: list[int] = []
    seen: set[tuple[int, int]] = set()

    def _check(bx: int, by: int) -> None:
        if not (0 <= bx < w and 0 <= by < h) or (bx, by) in seen:
            return
        seen.add((bx, by))
        is_respawn = (bx, by) in respawn_tiles
        c = int(clipdata.clip[by, bx])
        b = int(clipdata.bts[by, bx]) if clipdata.bts.size > 0 else 0
        is_live_shot = c == 0xC and (b <= 7 or 0x40 <= b <= 0x43)
        if is_respawn or is_live_shot:
            found_addrs.append(ram.ADDR_LEVEL_DATA + 2 * (by * w + bx))

    for (ax, ay), (bx_px, by_px) in zip(guide, guide[1:]):
        x0, y0 = int(ax) // 16, int(ay) // 16
        x1, y1 = int(bx_px) // 16, int(by_px) // 16
        if y1 >= y0:
            continue
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for s in range(steps + 1):
            bx = int(round(x0 + (x1 - x0) * (s / steps)))
            by = int(round(y0 + (y1 - y0) * (s / steps)))
            _check(bx, by)
            _check(bx - 1, by)
            _check(bx + 1, by)
            if len(found_addrs) >= 8:
                return tuple(found_addrs[:8])
    return tuple(found_addrs[:8])


def _is_obstacle_tile(clip: np.ndarray, bts: np.ndarray | None, bx: int, by: int) -> bool:
    """Return True if ``(bx, by)`` blocks a guide straight-line shortcut (including ceiling slopes)."""
    h, w = clip.shape
    if not (0 <= bx < w and 0 <= by < h):
        return False
    c = int(clip[by, bx])
    if c in (0x0, 0x9, 0xC, 0xF):
        return False
    if c == 0x1 and (bts is None or (int(bts[by, bx]) & 0x80) == 0):
        return False
    return True


def _segment_hits_obstacle(
    clip: np.ndarray,
    bts: np.ndarray | None,
    a: tuple[int, int],
    b: tuple[int, int],
) -> bool:
    """Return True if segment ``a -> b`` hits any solid or ceiling-slope tile (sampled every 8 px)."""
    if clip.ndim != 2 or clip.size == 0:
        return False
    ax, ay = float(a[0]), float(a[1])
    bx, by = float(b[0]), float(b[1])
    dist = math.hypot(bx - ax, by - ay)
    steps = max(1, int(math.ceil(dist / 8.0)))
    for i in range(steps + 1):
        t = i / steps
        px = ax + (bx - ax) * t
        py = ay + (by - ay) * t
        if _is_obstacle_tile(clip, bts, int(px) // 16, int(py) // 16):
            return True
    return False


def _simplify_guide(
    pts: Sequence[tuple[int, int]],
    eps: float = 52.0,
    *,
    clip: np.ndarray | None = None,
    bts: np.ndarray | None = None,
) -> list[tuple[int, int]]:
    """Ramer-Douglas-Peucker simplification that preserves waypoints around obstacles."""
    if len(pts) <= 2:
        return [(int(p[0]), int(p[1])) for p in pts]
    ax, ay = pts[0]
    bx, by = pts[-1]
    dx, dy = bx - ax, by - ay
    denom = math.hypot(dx, dy)
    best_i, best_d = 1, -1.0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        d = math.hypot(px - ax, py - ay) if denom < 1e-6 else abs(dy * px - dx * py + bx * ay - by * ax) / denom
        if d > best_d:
            best_d, best_i = d, i
    hit_obs = clip is not None and _segment_hits_obstacle(clip, bts, (int(ax), int(ay)), (int(bx), int(by)))
    if best_d > eps or hit_obs:
        split_i = best_i if best_d > 1e-6 else len(pts) // 2
        return (
            _simplify_guide(pts[: split_i + 1], eps, clip=clip, bts=bts)[:-1]
            + _simplify_guide(pts[split_i:], eps, clip=clip, bts=bts)
        )
    return [(int(ax), int(ay)), (int(bx), int(by))]


def _anchor_guide(
    guide: Sequence[tuple[int, int]],
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    *,
    simplify_eps: float = 52.0,
    clip: np.ndarray | None = None,
    bts: np.ndarray | None = None,
) -> tuple[tuple[int, int], ...]:
    pts = [(int(p[0]), int(p[1])) for p in guide] or [start_px, target_px]
    if math.hypot(pts[0][0] - start_px[0], pts[0][1] - start_px[1]) > 24.0:
        pts.insert(0, start_px)
    if math.hypot(pts[-1][0] - target_px[0], pts[-1][1] - target_px[1]) > 48.0:
        pts.append(target_px)
    dedup: list[tuple[int, int]] = []
    for p in pts:
        if not dedup or dedup[-1] != p:
            dedup.append(p)
    simplified = _simplify_guide(dedup, eps=simplify_eps, clip=clip, bts=bts) if simplify_eps > 0 else dedup
    return tuple(simplified if len(simplified) > 1 else [dedup[0], target_px])


def _has_wall_adjacent(clipdata: ram.RoomClipdata, x: int, y: int, direction: str) -> bool:
    """Return True if a solid/wall tile sits immediately next to Samus in ``direction``."""
    dx_offsets = (9, 13) if direction == "RIGHT" else (-9, -13)
    for dx in dx_offsets:
        bx = (x + dx) // 16
        if not (0 <= bx < clipdata.width):
            continue
        for dy in (-10, 0, 10):
            by = (y + dy) // 16
            if 0 <= by < clipdata.height and int(clipdata.clip[by, bx]) not in (0x0, 0x9):
                return True
    return False


def _try_closed_loop_walljump_climb(
    session: Any,
    guide: Sequence[tuple[int, int]],
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    clipdata: ram.RoomClipdata | None,
    max_frames: int,
    deadline: float | None,
    nav_meta: dict[str, Any] | None = None,
    goal: str | None = None,
    goal_items: int = 0,
    goal_words: tuple[tuple[int, int, int], ...] = (),
) -> tuple[bool, int, str]:
    """Tier-0.5 fast closed-loop wall-latch climber (up to 4 cheap rollouts, <=0.35s total)."""
    if clipdata is None or clipdata.clip.size == 0 or _deadline_exceeded(deadline):
        return False, 0, "closed_loop_skip"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "closed_loop_skip"

    st0 = session.state
    if not (0 <= int(st0.samus_x) < clipdata.width * 16 and 0 <= int(st0.samus_y) < clipdata.height * 16):
        return False, 0, "closed_loop_skip"
    if not bool(np.any((clipdata.clip != 0x0) & (clipdata.clip != 0x9))):
        return False, 0, "closed_loop_skip"

    tgt_x, tgt_y = int(target_px[0]), int(target_px[1])
    start_room_id = int(st0.room_id)
    start_health = int(st0.health)
    start_items = int(st0.collected_items)
    start_beams = int(st0.collected_beams)
    start_max_m = int(st0.max_missiles)
    start_max_s = int(st0.max_super_missiles)
    start_max_p = int(st0.max_power_bombs)
    start_max_h = int(st0.max_health)
    start_max_r = int(st0.max_reserve_health)
    pre_snap = env.em.get_state()
    pre_frame = int(getattr(session, "frame", 0))

    def _item_reached(st_cur: ram.SuperMetroidState) -> bool:
        if int(st_cur.room_id) != start_room_id:
            return False
        if goal_words:
            for addr, mask, expected in goal_words:
                val = int(ram.read_wram_u16(env, addr))
                if (val & mask) != (expected & mask):
                    return False
            return True
        if goal_items:
            if goal == "beam":
                return bool((int(st_cur.collected_beams) & goal_items) == goal_items)
            if goal == "missiles":
                return int(st_cur.max_missiles) >= goal_items
            if goal == "supers":
                return int(st_cur.max_super_missiles) >= goal_items
            if goal == "power_bombs":
                return int(st_cur.max_power_bombs) >= goal_items
            if goal == "energy":
                return int(st_cur.max_health) >= goal_items
            if goal == "reserve":
                return int(st_cur.max_reserve_health) >= goal_items
            return bool((int(st_cur.collected_items) & goal_items) == goal_items)
        return (
            int(st_cur.collected_items) != start_items
            or int(st_cur.collected_beams) != start_beams
            or int(st_cur.max_missiles) > start_max_m
            or int(st_cur.max_super_missiles) > start_max_s
            or int(st_cur.max_power_bombs) > start_max_p
            or int(st_cur.max_health) > start_max_h
            or int(st_cur.max_reserve_health) > start_max_r
        )

    climb_y = min(tgt_y, min((int(py) for _, py in guide), default=tgt_y))
    climb_dy = max(0, int(st0.samus_y) - climb_y)
    wall_cap = time.monotonic() + (1.8 if climb_dy >= 240 else 1.2)
    if deadline is not None:
        wall_cap = min(wall_cap, deadline)
    max_frames_trial = min(max_frames, 720 if climb_dy >= 320 else 420)
    cd_w, cd_h = clipdata.width, clipdata.height

    def _is_solid(bx: int, by: int) -> bool:
        return 0 <= bx < cd_w and 0 <= by < cd_h and int(clipdata.clip[by, bx]) not in (0x0, 0x9)

    def _has_overhead(bx: int, by: int) -> bool:
        return any(_is_solid(bx, by - k) for k in range(2, 9))

    approach_x: int | None = None
    for (ax, ay), (bx, by) in zip(guide, guide[1:]):
        if by < ay - 16:
            approach_x = int(ax)
            break

    # Detect whether the climb base is a chimney (walls on both sides) or a single wall.
    probe_x = approach_x if approach_x is not None else int(st0.samus_x)
    probe_y = max(32, int(st0.samus_y) - 32)
    wall_left = any(
        0 <= (probe_x - d) // 16 < clipdata.width
        and int(clipdata.clip[min(clipdata.height - 1, probe_y // 16), (probe_x - d) // 16]) not in (0x0, 0x9)
        for d in (16, 32, 48, 64, 80)
    )
    wall_right = any(
        0 <= (probe_x + d) // 16 < clipdata.width
        and int(clipdata.clip[min(clipdata.height - 1, probe_y // 16), (probe_x + d) // 16]) not in (0x0, 0x9)
        for d in (16, 32, 48, 64, 80)
    )
    if wall_left and wall_right:
        d_first = "RIGHT" if tgt_x >= probe_x else "LEFT"
        d_other = "LEFT" if d_first == "RIGHT" else "RIGHT"
        trials: tuple[tuple[str, str, int], ...] = (
            ("chimney", d_first, 0),
            ("chimney", d_other, 0),
            ("single", d_first, 8),
            ("single", d_other, 8),
            ("single", d_first, 5),
            ("single", d_other, 5),
        )
    elif wall_right or (not wall_left and tgt_x >= probe_x):
        trials = (
            ("single", "RIGHT", 8),
            ("single", "RIGHT", 5),
            ("single", "RIGHT", 11),
            ("single", "RIGHT", 15),
            ("chimney", "RIGHT", 0),
            ("chimney", "LEFT", 0),
            ("single", "LEFT", 8),
        )
    else:
        trials = (
            ("single", "LEFT", 8),
            ("single", "LEFT", 5),
            ("single", "LEFT", 11),
            ("single", "LEFT", 15),
            ("chimney", "LEFT", 0),
            ("chimney", "RIGHT", 0),
            ("single", "RIGHT", 8),
        )

    for trial_idx, (wall_mode, first_dir, single_turn_f) in enumerate(trials):
        if trial_idx > 0:
            _restore_snapshot(session, pre_snap, pre_frame)
        if time.monotonic() >= wall_cap:
            break

        frames = 0
        last_in_room_px: tuple[int, int] | None = (int(session.state.samus_x), int(session.state.samus_y))

        def _emit(*btns: str, reason: str = "skill_wj_cl") -> ram.SuperMetroidState:
            nonlocal frames, last_in_room_px
            st_now = _step(session, *btns, reason=reason)
            frames += 1
            if int(st_now.room_id) == start_room_id and int(st_now.game_state) == ram.GS_ORDINARY:
                last_in_room_px = (int(st_now.samus_x), int(st_now.samus_y))
            return st_now

        def _aborted(st_cur: ram.SuperMetroidState) -> bool:
            max_loss = min(30, max(1, start_health - 5)) if start_health > 5 else max(1, start_health - 1)
            return (
                bool(getattr(st_cur, "dead", False))
                or int(st_cur.health) <= 0
                or int(st_cur.health) < start_health - max_loss
                or time.monotonic() >= wall_cap
            )

        # Brief horizontal approach toward the first ascending guide segment.
        prev_a_held = False
        if approach_x is not None and abs(int(session.state.samus_x) - approach_x) > 28:
            app_prev_x = int(session.state.samus_x)
            app_stuck = 0
            while frames < min(48, max_frames_trial) and abs(int(session.state.samus_x) - approach_x) > 20:
                st = session.state
                if _aborted(st) or int(st.room_id) != start_room_id:
                    break
                mdir = "RIGHT" if approach_x > int(st.samus_x) else "LEFT"
                app_stuck = app_stuck + 1 if int(st.samus_x) == app_prev_x else 0
                app_prev_x = int(st.samus_x)
                if app_stuck >= 4 and not prev_a_held:
                    _emit(mdir, "B", "A", reason="skill_wj_cl_app_hop")
                    prev_a_held = True
                    app_stuck = 0
                else:
                    _emit(mdir, "B", reason="skill_wj_cl_app")
                    prev_a_held = False

        push_dir = first_dir
        prev_x = int(session.state.samus_x)
        same_x_count = 0
        release_rem = 0
        release_dir = ""
        pending_kick = False
        turn_rem = 0
        turn_dir = ""
        kick_cooldown = 0
        unpin_rem = 0
        reached_top = False
        top_glide = False
        best_y = int(session.state.samus_y)
        no_climb_frames = 0
        overhang_seen = False

        while frames < max_frames_trial:
            st = session.state
            if _aborted(st):
                break
            if int(st.room_id) != start_room_id:
                if (
                    goal_kind == "door"
                    and last_in_room_px is not None
                    and math.hypot(last_in_room_px[0] - tgt_x, last_in_room_px[1] - tgt_y) <= 96.0
                ):
                    ok_door, wait_f = _wait_door_transition(session, start_room_id, deadline=deadline)
                    if ok_door:
                        if nav_meta is not None:
                            nav_meta["last_in_room_px"] = list(last_in_room_px)
                            nav_meta["wj_tier"] = "closed_loop"
                        return True, frames + wait_f, "ok"
                break

            cur_x, cur_y = int(st.samus_x), int(st.samus_y)
            if cur_y < best_y - 12:
                best_y = cur_y
                no_climb_frames = 0
            else:
                no_climb_frames += 1
                stall_cap = 180 if overhang_seen else 110
                if no_climb_frames >= stall_cap and cur_y > tgt_y + 28:
                    break
            if cur_y <= climb_y + 28:
                if (
                    goal_kind == "region"
                    and (
                        (int(st.vertical_direction) == 0 and abs(cur_x - tgt_x) <= 44 and abs(cur_y - tgt_y) <= 32)
                        or (abs(cur_x - tgt_x) <= 16 and abs(cur_y - tgt_y) <= 24)
                    )
                ):
                    if nav_meta is not None and last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(last_in_room_px)
                        nav_meta["wj_tier"] = "closed_loop"
                    return True, frames, "ok"
                door_crest_y = (climb_y - 16) if climb_y < tgt_y else (climb_y + 4)
                if goal_kind == "door" and cur_y <= door_crest_y:
                    reached_top = True
                    break
                if goal_kind == "item":
                    if _item_reached(st):
                        if nav_meta is not None and last_in_room_px is not None:
                            nav_meta["last_in_room_px"] = list(last_in_room_px)
                            nav_meta["wj_tier"] = "closed_loop"
                        return True, frames, "ok"
                    # If target item is behind a 0xC shot block in the wall (e.g. Mama Turtle n3),
                    # fire a quick Beam shot when aligned at target height without leaving the climb loop!
                    tgt_tx_i, tgt_ty_i = tgt_x // 16, tgt_y // 16
                    if (
                        0 <= tgt_tx_i < cd_w
                        and 0 <= tgt_ty_i < cd_h
                        and abs(cur_y - tgt_y) <= 10
                        and abs(cur_x - tgt_x) <= 80
                    ):
                        live_cd = ram.read_room_clipdata(env)
                        if (
                            live_cd.clip.shape == clipdata.clip.shape
                            and int(live_cd.clip[tgt_ty_i, tgt_tx_i]) == 0xC
                        ):
                            steer_sh = "RIGHT" if tgt_x >= cur_x else "LEFT"
                            _emit(steer_sh, "X", reason="skill_wj_cl_item_shot")
                            prev_a_held = False
                            continue
                        if cur_y <= tgt_y + 12 and abs(cur_x - tgt_x) <= 64:
                            steer_in = "RIGHT" if tgt_x >= cur_x else "LEFT"
                            _emit(steer_in, "B", "A", reason="skill_wj_cl_item_grab")
                            prev_a_held = True
                            continue

            same_x_count = same_x_count + 1 if cur_x == prev_x else 0
            prev_x = cur_x
            if kick_cooldown > 0:
                kick_cooldown -= 1

            pose = int(st.pose)
            vdir = int(st.vertical_direction)
            yspd = int(st.velocity_y)

            tx_cur, ty_cur = cur_x // 16, cur_y // 16

            # Once above the top lip on a region leg, latch top_glide and steer straight onto
            # the target platform without reversing back to the wall mid-arc (Kassiuz, Swiss Cheese).
            if goal_kind == "region":
                if cur_y > tgt_y + 36 or (vdir == 0 and yspd == 0 and abs(cur_x - tgt_x) > 64):
                    top_glide = False
                elif (
                    (cur_y <= tgt_y + 28 and abs(cur_x - tgt_x) <= 56)
                    or (abs(cur_x - tgt_x) <= 72 and cur_y <= tgt_y - 8)
                    or (abs(cur_x - tgt_x) > 72 and cur_y <= tgt_y - 24)
                    or (cur_y <= tgt_y - 10 and _is_solid(tx_cur, ty_cur - 1))
                    or (
                        vdir == 1
                        and cur_y <= (tgt_y + 12 if _is_solid(tx_cur, ty_cur - 2) else (tgt_y - 8 if abs(cur_x - tgt_x) > 72 else tgt_y + 16))
                        and ((pose == 0x83 and tgt_x > cur_x) or (pose == 0x84 and tgt_x < cur_x))
                    )
                ):
                    top_glide = True
            if top_glide:
                steer = "RIGHT" if tgt_x >= cur_x else "LEFT"
                if vdir == 0 and yspd == 0:
                    _emit(steer, "B", reason="skill_wj_cl_top_run")
                    prev_a_held = False
                else:
                    _emit(steer, "B", "A", reason="skill_wj_cl_top")
                    prev_a_held = True
                continue

            def _head_bonk_lip(away_dir_str: str) -> bool:
                away_s_h = 1 if away_dir_str == "RIGHT" else -1
                return (
                    (_is_solid(tx_cur, ty_cur - 1) or _is_solid(tx_cur, ty_cur - 2))
                    and not _is_solid(tx_cur + away_s_h, ty_cur - 1)
                    and not _is_solid(tx_cur + away_s_h, ty_cur - 2)
                    and not _is_solid(tx_cur, ty_cur + 2)
                )

            def _overhang_lip_above(away_dir_str: str) -> bool:
                away_s_h = 1 if away_dir_str == "RIGHT" else -1
                return (
                    any(_is_solid(tx_cur, ty_cur - k) for k in (3, 4, 5))
                    and not _is_solid(tx_cur + away_s_h, ty_cur - 3)
                    and not _is_solid(tx_cur + away_s_h, ty_cur - 4)
                )

            # Wall-jump latch poses: 0x83 faces RIGHT (kicks RIGHT off left wall),
            # 0x84 faces LEFT (kicks LEFT off right wall). Require wall adjacency so
            # pose 0x83/0x84 never re-triggers a phantom kick in mid-air when turn_f >= kick_cooldown.
            wall_for_pose = "LEFT" if pose == 0x83 else "RIGHT"
            away_for_pose = "RIGHT" if pose == 0x83 else "LEFT"
            if (
                pose in (0x83, 0x84)
                and kick_cooldown == 0
                and _has_wall_adjacent(clipdata, cur_x, cur_y, wall_for_pose)
                and not _head_bonk_lip(away_for_pose)
            ):
                away = away_for_pose
                release_rem = 0
                pending_kick = False
                kick_cooldown = 10
                if wall_mode == "chimney":
                    sign_a = 1 if away == "RIGHT" else -1
                    py_c = max(0, min(clipdata.height - 1, (cur_y - 16) // 16))
                    opp_wall = any(
                        0 <= (cur_x + sign_a * d) // 16 < clipdata.width
                        and int(clipdata.clip[py_c, (cur_x + sign_a * d) // 16]) not in (0x0, 0x9)
                        for d in (16, 32, 48, 64, 80, 96)
                    )
                    if opp_wall:
                        push_dir = away
                    else:
                        turn_dir = away
                        turn_rem = 11 if _overhang_lip_above(away) else 7
                else:
                    turn_dir = away
                    turn_rem = max(0, single_turn_f - 1)
                    if _overhang_lip_above(away):
                        turn_rem = max(turn_rem, 11)
                _emit(away, "A", reason="skill_wj_cl_kick")
                prev_a_held = True
                continue

            if release_rem > 0:
                release_rem -= 1
                if release_rem == 0:
                    pending_kick = True
                _emit(release_dir, reason="skill_wj_cl_release")
                prev_a_held = False
                continue

            if pending_kick:
                pending_kick = False
                kick_cooldown = 10
                if wall_mode == "chimney":
                    sign_a = 1 if release_dir == "RIGHT" else -1
                    py_c = max(0, min(clipdata.height - 1, (cur_y - 16) // 16))
                    opp_wall = any(
                        0 <= (cur_x + sign_a * d) // 16 < clipdata.width
                        and int(clipdata.clip[py_c, (cur_x + sign_a * d) // 16]) not in (0x0, 0x9)
                        for d in (16, 32, 48, 64, 80, 96)
                    )
                    if opp_wall:
                        push_dir = release_dir
                    else:
                        turn_dir = release_dir
                        turn_rem = 11 if _overhang_lip_above(release_dir) else 7
                else:
                    turn_dir = release_dir
                    turn_rem = max(0, single_turn_f - 1)
                    if _overhang_lip_above(release_dir):
                        turn_rem = max(turn_rem, 11)
                _emit(release_dir, "A", reason="skill_wj_cl_kick2")
                prev_a_held = True
                continue

            if vdir == 0 and yspd == 0:
                turn_rem = 0
                kick_cooldown = 0
                if not _is_standing_pose(pose):
                    if frames % 4 < 2:
                        _emit("UP", reason="skill_wj_cl_stand")
                    else:
                        _emit(reason="skill_wj_cl_stand_rel")
                    prev_a_held = False
                    continue
                if wall_mode == "single":
                    push_sign = 1 if push_dir == "RIGHT" else -1
                    away_dir = "LEFT" if push_dir == "RIGHT" else "RIGHT"
                    away_sign = -push_sign
                    tx_g, ty_g = cur_x // 16, cur_y // 16
                    foot_ty = (cur_y + 22) // 16
                    ov_here = _has_overhead(tx_g, ty_g)
                    ov_next = _has_overhead(tx_g + push_sign, ty_g) and (
                        _is_solid(tx_g + push_sign, foot_ty)
                        or _is_solid(tx_g + push_sign, foot_ty + 1)
                    )
                    has_open_sky_away = any(
                        not _has_overhead(tx_g + away_sign * d, ty_g) for d in range(1, 7)
                    )
                    if (ov_here or ov_next) and has_open_sky_away:
                        overhang_seen = True
                        can_step_away = (
                            not _is_solid(tx_g + away_sign, ty_g)
                            and (
                                _is_solid(tx_g + away_sign, foot_ty)
                                or _is_solid(tx_g + away_sign, foot_ty + 1)
                            )
                        )
                        if ov_here and can_step_away:
                            # Back out from underneath a ceiling overhang cave onto clear sky.
                            _emit(away_dir, "B", reason="skill_wj_cl_ov_back")
                            prev_a_held = False
                            continue
                        want_fac = ram.FACING_LEFT if away_dir == "LEFT" else ram.FACING_RIGHT
                        if (
                            prev_a_held
                            or (int(st.velocity_x) == 0 and int(getattr(st, "momentum_x", 0)) == 0)
                            or int(st.facing) != want_fac
                        ):
                            _emit(away_dir, "B", reason="skill_wj_cl_ov_run")
                            prev_a_held = False
                        else:
                            # Swing out into clear sky before steering into the overhang lip face.
                            turn_dir = away_dir
                            turn_rem = max(5, single_turn_f)
                            _emit(away_dir, "B", "A", reason="skill_wj_cl_ov_spin")
                            prev_a_held = True
                        continue
                tx_g0, foot_ty0 = cur_x // 16, (cur_y + 22) // 16
                push_s0 = 1 if push_dir == "RIGHT" else -1
                cliff_ahead = (
                    not _is_solid(tx_g0 + push_s0, foot_ty0)
                    and not _is_solid(tx_g0 + push_s0, foot_ty0 + 1)
                )
                if unpin_rem > 0:
                    unpin_rem -= 1
                    away_u = "LEFT" if push_dir == "RIGHT" else "RIGHT"
                    _emit(away_u, "B", reason="skill_wj_cl_unpin")
                    prev_a_held = False
                elif (
                    same_x_count >= 2
                    and int(st.velocity_x) == 0
                    and int(getattr(st, "momentum_x", 0)) == 0
                    and not _is_solid(tx_g0 - push_s0, cur_y // 16)
                ):
                    # Unstick from being pressed flush against push_dir wall so Samus can build run speed
                    # (only when space behind Samus is open — never back into a wall behind her!).
                    unpin_rem = 5
                    away_u = "LEFT" if push_dir == "RIGHT" else "RIGHT"
                    _emit(away_u, "B", reason="skill_wj_cl_unpin")
                    prev_a_held = False
                elif cliff_ahead:
                    away_c = "LEFT" if push_dir == "RIGHT" else "RIGHT"
                    if prev_a_held or (int(st.velocity_x) == 0 and int(getattr(st, "momentum_x", 0)) == 0):
                        # Back up briefly onto the pillar before launching so Samus enters
                        # a real spin-jump (0x19/0x1A), never a non-spinning 0x51/0x52 jump!
                        unpin_rem = 4
                        _emit(away_c, "B", reason="skill_wj_cl_lip_rel")
                        prev_a_held = False
                    else:
                        _emit(push_dir, "B", "A", reason="skill_wj_cl_spin")
                        prev_a_held = True
                elif prev_a_held or (int(st.velocity_x) == 0 and int(getattr(st, "momentum_x", 0)) == 0):
                    _emit(push_dir, "B", reason="skill_wj_cl_run")
                    prev_a_held = False
                else:
                    _emit(push_dir, "B", "A", reason="skill_wj_cl_spin")
                    prev_a_held = True
                continue

            if turn_rem > 0:
                turn_rem -= 1
                _emit(turn_dir, "A", reason="skill_wj_cl_turn")
                prev_a_held = True
                continue

            under_overhang = False
            if wall_mode == "single":
                away_s = -1 if push_dir == "RIGHT" else 1
                tx_a, ty_a = cur_x // 16, cur_y // 16
                # Only skip kicks inside a deep >=2-tile cave overhang (not a 1-tile wall recess
                # like Mama Turtle where kicking away immediately clears the 1-tile lip).
                under_overhang = (
                    _has_overhead(tx_a, ty_a)
                    and _has_overhead(tx_a + away_s, ty_a)
                    and any(not _has_overhead(tx_a + away_s * d, ty_a) for d in range(2, 7))
                )
            away_spin = "LEFT" if push_dir == "RIGHT" else "RIGHT"
            if (
                pose in (0x19, 0x1A)
                and same_x_count >= 1
                and kick_cooldown == 0
                and not under_overhang
                and not _head_bonk_lip(away_spin)
                and _has_wall_adjacent(clipdata, cur_x, cur_y, push_dir)
            ):
                away = away_spin
                release_dir = away
                release_rem = 1
                _emit(away, reason="skill_wj_cl_rel0")
                prev_a_held = False
                continue

            if (
                goal_kind == "region"
                and (
                    (cur_y <= tgt_y + 28 and abs(cur_x - tgt_x) <= 56)
                    or cur_y <= tgt_y - 10
                )
            ):
                steer = "RIGHT" if tgt_x >= cur_x else "LEFT"
                _emit(steer, "A", reason="skill_wj_cl_top")
                prev_a_held = True
            else:
                _emit(push_dir, "A", reason="skill_wj_cl_air")
                prev_a_held = True

        if reached_top and goal_kind == "item":
            item_a_held = prev_a_held
            for it_i in range(140):
                st = session.state
                if _aborted(st) or int(st.room_id) != start_room_id:
                    break
                if _item_reached(st):
                    if nav_meta is not None and last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(last_in_room_px)
                        nav_meta["wj_tier"] = "closed_loop"
                    return True, frames, "ok"
                cur_x, cur_y = int(st.samus_x), int(st.samus_y)
                dx = tgt_x - cur_x
                steer = "RIGHT" if dx >= 0 else "LEFT"
                btns_it: list[str] = [steer, "B"]
                vdir_it = int(st.vertical_direction)
                if vdir_it == 1:
                    btns_it.append("A")
                    item_a_held = True
                elif vdir_it == 0 and cur_y > tgt_y + 12 and not item_a_held:
                    btns_it.append("A")
                    item_a_held = True
                else:
                    item_a_held = False
                if abs(cur_y - tgt_y) <= 28 and abs(dx) <= 72 and (it_i % 4 < 2):
                    btns_it.append("X")
                _emit(*btns_it, reason="skill_wj_cl_item")

        if reached_top and goal_kind == "door":
            door_a_held = prev_a_held
            far_corridor = abs(int(session.state.samus_x) - tgt_x) > 96
            blind_cap = 75 if far_corridor else 140
            for d_i in range(blind_cap):
                st = session.state
                if _aborted(st):
                    break
                if int(st.room_id) != start_room_id:
                    ok_door, wait_f = _wait_door_transition(session, start_room_id, deadline=deadline)
                    if ok_door:
                        if nav_meta is not None and last_in_room_px is not None:
                            nav_meta["last_in_room_px"] = list(last_in_room_px)
                            nav_meta["wj_tier"] = "closed_loop"
                        return True, frames + wait_f, "ok"
                    break
                cur_x, cur_y = int(st.samus_x), int(st.samus_y)
                dx = tgt_x - cur_x
                # Once grounded near the top crest with a long corridor/tunnel still ahead
                # (e.g. Climb n2->n4 bomb tunnel at (30, 118)), hand off to reactive_nav!
                if (
                    far_corridor
                    and d_i >= 8
                    and int(st.vertical_direction) == 0
                    and cur_y <= climb_y + 40
                    and abs(dx) > 80
                ):
                    break
                steer = "RIGHT" if dx >= 0 else "LEFT"
                btns: list[str] = [steer, "B"]
                vdir_d = int(st.vertical_direction)
                if vdir_d == 1:
                    # Keep holding A through the entire final upward arc onto the door ledge.
                    btns.append("A")
                    door_a_held = True
                elif vdir_d == 0 and cur_y > tgt_y + 12 and not door_a_held:
                    btns.append("A")
                    door_a_held = True
                else:
                    door_a_held = False
                if abs(cur_y - tgt_y) <= 36 and abs(dx) <= 72 and (d_i % 4 < 2):
                    btns.append("X")
                _emit(*btns, reason="skill_wj_cl_door")

            # Horizontal corridor/tunnel/ammo-door finish via reactive_nav when the climb
            # reached crest height and the door lies across a corridor or bomb/morph obstacle.
            st_post = session.state
            if (
                int(st_post.room_id) == start_room_id
                and int(st_post.health) > 0
                and int(st_post.samus_y) <= climb_y + 56
                and abs(int(st_post.samus_x) - tgt_x) > 64
                and not _deadline_exceeded(deadline)
            ):
                from super_metroid.maprando import reactive_nav

                rn_dl = time.monotonic() + 3.0
                if deadline is not None:
                    rn_dl = min(rn_dl, deadline)
                rn_res = reactive_nav.run_reactive_nav(
                    session,
                    target_px,
                    goal_kind="door",
                    max_frames=min(1200, max(600, max_frames)),
                    stall_frames=220,
                    restore_on_fail=False,
                    capture_best_snapshot=False,
                    deadline=rn_dl,
                )
                frames += int(rn_res.frames)
                if rn_res.reached:
                    if nav_meta is not None:
                        if rn_res.last_in_room_px is not None:
                            nav_meta["last_in_room_px"] = list(rn_res.last_in_room_px)
                        elif last_in_room_px is not None:
                            nav_meta["last_in_room_px"] = list(last_in_room_px)
                        nav_meta["wj_tier"] = "closed_loop"
                    return True, frames, "ok"

    _restore_snapshot(session, pre_snap, pre_frame)
    return False, 0, "closed_loop_no_hit"


def _try_closed_loop_stepped_climb(
    session: Any,
    guide: Sequence[tuple[int, int]],
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    clipdata: ram.RoomClipdata | None,
    max_frames: int,
    deadline: float | None,
    nav_meta: dict[str, Any] | None = None,
    goal: str | None = None,
    goal_items: int = 0,
    goal_words: tuple[tuple[int, int, int], ...] = (),
) -> tuple[bool, int, str]:
    """Tier-0.5b stepped closed-loop climber for diagonal / multi-ledge ascending legs.

    Breaks a multi-waypoint climb into short horizontal ledge hops (reactive_nav) and local
    vertical wall-kick rises (_try_closed_loop_walljump_climb), restoring bit-exact on miss.
    """
    if clipdata is None or clipdata.clip.size == 0 or len(guide) < 3 or _deadline_exceeded(deadline):
        return False, 0, "stepped_skip"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "stepped_skip"

    st0 = session.state
    start_room_id = int(st0.room_id)
    start_hp = int(st0.health)
    tgt_x, tgt_y = int(target_px[0]), int(target_px[1])
    if abs(tgt_x - int(st0.samus_x)) < 48 and len(guide) < 4:
        return False, 0, "stepped_skip"
    if not bool(np.any((clipdata.clip != 0x0) & (clipdata.clip != 0x9))):
        return False, 0, "stepped_skip"

    # Decimate guide into distinct checkpoints spaced >= 72px apart, preserving height turns.
    checkpoints: list[tuple[int, int]] = []
    last_pt = (int(st0.samus_x), int(st0.samus_y))
    for pt in guide[1:]:
        px, py = int(pt[0]), int(pt[1])
        if math.hypot(px - last_pt[0], py - last_pt[1]) >= 72.0:
            checkpoints.append((px, py))
            last_pt = (px, py)
    if not checkpoints or math.hypot(checkpoints[-1][0] - tgt_x, checkpoints[-1][1] - tgt_y) > 40.0:
        checkpoints.append((tgt_x, tgt_y))
    if len(checkpoints) < 2 or len(checkpoints) > 14:
        return False, 0, "stepped_skip"

    from super_metroid.maprando import reactive_nav

    pre_snap = env.em.get_state()
    pre_frame = int(getattr(session, "frame", 0))
    step_cap = time.monotonic() + 2.8
    if deadline is not None:
        step_cap = min(step_cap, deadline)
    max_loss = min(45, max(1, start_hp - 10)) if start_hp > 10 else max(1, start_hp - 1)
    total_frames = 0
    last_px: tuple[int, int] = (int(st0.samus_x), int(st0.samus_y))

    def _alive_ok() -> bool:
        st_c = session.sync_state()
        return (
            not bool(getattr(st_c, "dead", False))
            and int(st_c.health) > 0
            and int(st_c.health) >= start_hp - max_loss
            and time.monotonic() < step_cap
            and total_frames < max_frames
        )

    def _wp_passed(cx: int, cy: int, wp_pt: tuple[int, int], next_pt: tuple[int, int] | None) -> bool:
        if math.hypot(cx - wp_pt[0], cy - wp_pt[1]) <= 28.0:
            return True
        if abs(cx - wp_pt[0]) <= 40 and wp_pt[1] - 56 <= cy <= wp_pt[1] + 20:
            return True
        if next_pt is not None and cy <= wp_pt[1] + 24:
            if math.hypot(cx - next_pt[0], cy - next_pt[1]) < math.hypot(wp_pt[0] - next_pt[0], wp_pt[1] - next_pt[1]) - 16.0:
                return True
        return False

    for ci, wp in enumerate(checkpoints):
        if not _alive_ok():
            break
        st_c = session.state
        if int(st_c.room_id) != start_room_id:
            if goal_kind == "door" and math.hypot(last_px[0] - tgt_x, last_px[1] - tgt_y) <= 96.0:
                ok_d, wf = _wait_door_transition(session, start_room_id, deadline=deadline)
                if ok_d:
                    if nav_meta is not None:
                        nav_meta["last_in_room_px"] = list(last_px)
                        nav_meta["wj_tier"] = "closed_loop_stepped"
                    return True, total_frames + wf, "ok"
            break
        cur_x, cur_y = int(st_c.samus_x), int(st_c.samus_y)
        last_px = (cur_x, cur_y)
        is_last = ci == len(checkpoints) - 1
        next_wp = checkpoints[ci + 1] if ci + 1 < len(checkpoints) else None
        if not is_last and _wp_passed(cur_x, cur_y, wp, next_wp):
            continue

        dy_up = cur_y - wp[1]
        hop_ok = False
        hop_dl = min(step_cap, time.monotonic() + 0.70)

        if is_last and goal_kind in ("door", "item") and dy_up < 48:
            r_fin = reactive_nav.run_reactive_nav(
                session, target_px, goal_kind=goal_kind,
                max_frames=min(300, max(80, max_frames - total_frames)), stall_frames=85,
                restore_on_fail=False, capture_best_snapshot=False, deadline=hop_dl,
            )
            total_frames += int(r_fin.frames)
            if r_fin.last_in_room_px is not None:
                last_px = r_fin.last_in_room_px
            if r_fin.reached and _alive_ok():
                if nav_meta is not None:
                    nav_meta["last_in_room_px"] = list(last_px)
                    nav_meta["wj_tier"] = "closed_loop_stepped"
                return True, total_frames, "ok"
            break

        if dy_up >= 48:
            cl_ok, cl_f, _ = _try_closed_loop_walljump_climb(
                session,
                ((cur_x, cur_y), wp),
                wp,
                goal_kind=goal_kind if (is_last and goal_kind in ("door", "item")) else "region",
                clipdata=clipdata,
                max_frames=min(360, max(120, max_frames - total_frames)),
                deadline=hop_dl,
                nav_meta=nav_meta,
                goal=goal if is_last else None,
                goal_items=goal_items if is_last else 0,
                goal_words=goal_words if is_last else (),
            )
            if cl_ok:
                total_frames += cl_f
                hop_ok = True
                if is_last and goal_kind in ("door", "item"):
                    if nav_meta is not None:
                        nav_meta["wj_tier"] = "closed_loop_stepped"
                    return True, total_frames, "ok"

        if not hop_ok and _alive_ok() and int(session.state.room_id) == start_room_id:
            r_hop = reactive_nav.run_reactive_nav(
                session, wp, goal_kind="region", goal_radius_px=28.0,
                max_frames=min(240, max(80, max_frames - total_frames)), stall_frames=65,
                restore_on_fail=False, capture_best_snapshot=False, deadline=hop_dl,
            )
            total_frames += int(r_hop.frames)
            if r_hop.last_in_room_px is not None:
                last_px = r_hop.last_in_room_px
            st_after = session.sync_state()
            hop_ok = bool(r_hop.reached) or (
                not is_last
                and int(st_after.room_id) == start_room_id
                and _wp_passed(int(st_after.samus_x), int(st_after.samus_y), wp, next_wp)
            )

        if not hop_ok:
            break

    st_end = session.sync_state()
    if (
        int(st_end.room_id) == start_room_id
        and int(st_end.health) > 0
        and int(st_end.health) >= start_hp - max_loss
        and goal_kind == "region"
        and abs(int(st_end.samus_y) - tgt_y) <= 40
        and 44 < abs(int(st_end.samus_x) - tgt_x) <= 112
        and time.monotonic() < step_cap
    ):
        r_close = reactive_nav.run_reactive_nav(
            session, target_px, goal_kind="region", goal_radius_px=32.0,
            max_frames=min(160, max(40, max_frames - total_frames)), stall_frames=50,
            restore_on_fail=False, capture_best_snapshot=False, deadline=step_cap,
        )
        total_frames += int(r_close.frames)
        st_end = session.sync_state()
    if (
        int(st_end.room_id) == start_room_id
        and int(st_end.health) > 0
        and int(st_end.health) >= start_hp - max_loss
        and goal_kind == "region"
        and abs(int(st_end.samus_x) - tgt_x) <= 44
        and abs(int(st_end.samus_y) - tgt_y) <= 36
    ):
        if nav_meta is not None:
            nav_meta["last_in_room_px"] = [int(st_end.samus_x), int(st_end.samus_y)]
            nav_meta["wj_tier"] = "closed_loop_stepped"
        return True, total_frames, "ok"

    _restore_snapshot(session, pre_snap, pre_frame)
    return False, 0, "stepped_no_hit"


def climb_wall_jump_leg(
    session: Any,
    guide: Sequence[tuple[int, int]],
    target_px: tuple[int, int],
    *,
    goal_kind: str = "region",
    goal: str | None = None,
    goal_items: int = 0,
    goal_words: tuple[tuple[int, int, int], ...] = (),
    include_shoot: bool = False,
    include_morph: bool = False,
    include_bomb: bool = False,
    strat_names: Sequence[str] = (),
    rom_path: str | None = None,
    width: int = 180,
    max_frames: int = 600,
    jobs: int = 8,
    overhead_blocks: tuple[int, ...] = (),
    stall_depths: int = 55,
    simplify_eps: float = 52.0,
    tube: float = 96.0,
    max_drop: int = 80,
    deadline: float | None = None,
    log: Callable[[str], None] | None = None,
    nav_meta: dict[str, Any] | None = None,
) -> tuple[bool, int, str]:
    """Climb a single-wall spire or shaft via closed-loop Tier-0.5 + wall-jump beam search."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"

    st = _sync_session(session)
    start_room_id = int(st.room_id)
    tgt_px = (int(target_px[0]), int(target_px[1]))

    clipdata: ram.RoomClipdata | None = None
    try:
        cd = ram.read_room_clipdata(env)
        if cd.clip.size > 0:
            clipdata = cd
    except Exception:
        clipdata = None

    auto_overhead = _detect_overhead_shot_blocks(session, clipdata, guide)
    eff_overhead = tuple(dict.fromkeys((*overhead_blocks, *auto_overhead)))[:8]

    # Only tighten simplification for genuine multi-turn zigzag shafts (not open cliff walls
    # like Landing Site where tiny step kinks trap lookahead on a single sheer wall).
    x_reversals = 0
    prev_dx_sign = 0
    for (ax, _ay), (bx, _by) in zip(guide, guide[1:]):
        dx_g = int(bx) - int(ax)
        if abs(dx_g) >= 24:
            sgn = 1 if dx_g > 0 else -1
            if prev_dx_sign != 0 and sgn != prev_dx_sign:
                x_reversals += 1
            prev_dx_sign = sgn
    multi_turn_climb = (
        clipdata is not None
        and clipdata.width <= 48
        and (int(st.samus_y) - int(tgt_px[1])) >= 160
        and len(guide) >= 6
        and x_reversals >= 1
    )
    eff_simplify_eps = min(simplify_eps, 24.0) if multi_turn_climb else simplify_eps
    use_obs_clip = clipdata is not None and (multi_turn_climb or clipdata.width <= 24)
    anchored = _anchor_guide(
        guide,
        (int(st.samus_x), int(st.samus_y)),
        tgt_px,
        simplify_eps=eff_simplify_eps,
        clip=clipdata.clip if use_obs_clip else None,
        bts=clipdata.bts if use_obs_clip else None,
    )

    near_foes: list[Any] = []
    wram_e = _ram_bytes(session)
    if wram_e is not None and anchored:
        g_xs = [int(p[0]) for p in anchored]
        g_ys = [int(p[1]) for p in anchored]
        x_lo, x_hi = min(g_xs) - 64, max(g_xs) + 64
        y_lo, y_hi = min(g_ys) - 64, max(g_ys) + 64
        near_foes = [
            e for e in enemies_from_ram(wram_e)
            if 0 < int(e.hp) <= 120
            and int(e.enemy_id) not in _NON_FARMABLE_ENEMY_IDS
            and x_lo <= int(e.x) <= x_hi
            and y_lo <= int(e.y) <= y_hi
        ]
        near_foes.sort(key=lambda e: math.hypot(int(e.x) - int(st.samus_x), int(e.y) - int(st.samus_y)))

    has_kill_strat = any("kill" in str(s).lower() for s in strat_names)
    eff_include_shoot = bool(
        include_shoot
        or has_kill_strat
        or (near_foes and (width >= 200 or int(st.health) <= 30))
    )

    # 1. Try fast zero-PB closed-loop wall-jump climb first (scaling frame cap with shaft
    # height so tall shafts like Kassiuz Room 768px aren't cut off at 600f).
    cl_eligible = (
        clipdata is not None
        and not eff_overhead
        and goal_kind in ("door", "region", "item")
        and (goal is None or goal_kind == "item")
        and int(st.samus_y) - int(tgt_px[1]) >= 48
    )
    cl_max_frames = min(1400, max(int(max_frames), int((int(st.samus_y) - int(tgt_px[1])) * 1.4)))
    cl_detail = ""
    if cl_eligible:
        cl_ok, cl_frames, cl_detail = _try_closed_loop_walljump_climb(
            session,
            anchored,
            tgt_px,
            goal_kind=goal_kind,
            clipdata=clipdata,
            max_frames=cl_max_frames,
            deadline=deadline,
            nav_meta=nav_meta,
            goal=goal,
            goal_items=goal_items,
            goal_words=goal_words,
        )
        if cl_ok:
            return True, cl_frames, cl_detail
        if _deadline_exceeded(deadline):
            return False, 0, "deadline_exceeded"
        st = _sync_session(session)
        # 1b. Stepped multi-ledge closed-loop fallback when direct single-wall/chimney misses
        # (skipped when unit tests explicitly stub _try_closed_loop_walljump_climb with "skip").
        if cl_detail != "skip":
            st_ok, st_frames, st_detail = _try_closed_loop_stepped_climb(
                session,
                guide,
                tgt_px,
                goal_kind=goal_kind,
                clipdata=clipdata,
                max_frames=cl_max_frames,
                deadline=deadline,
                nav_meta=nav_meta,
                goal=goal,
                goal_items=goal_items,
                goal_words=goal_words,
            )
            if st_ok:
                return True, st_frames, st_detail
            if _deadline_exceeded(deadline):
                return False, 0, "deadline_exceeded"
            st = _sync_session(session)

    # 2. Fallback PB pre-clear: when a climb shaft is swarming with chaser/flying enemies
    # (e.g. Maridia Swiss Cheese Memus "Kill the Menus") and direct CL failed, clear the
    # shaft with 1 PB and retry closed-loop wall-jumping cleanly without knockback.
    pb_clear_frames = 0
    if (
        cl_eligible
        and ((has_kill_strat and len(near_foes) >= 1) or len(near_foes) >= 2)
        and bool(int(st.collected_items) & ram.MORPH_BALL_MASK)
        and int(st.power_bombs) >= 1
        and not _deadline_exceeded(deadline)
    ):
        pb_snap, pb_f0 = env.em.get_state(), int(getattr(session, "frame", 0))
        pb_before_n = len(near_foes)
        _step_for(session, 30, reason="skill_wj_pb_land", stop=lambda: int(session.state.vertical_direction) == 0)
        if int(session.state.room_id) == start_room_id and int(session.state.health) > 0:
            ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=24)
            if not _is_morphed_state(session.state):
                _step_for(session, 4, "DOWN", reason="skill_wj_pb_crouch")
                _step_for(session, 3, reason="skill_wj_pb_gap")
                _step_for(session, 4, "DOWN", reason="skill_wj_pb_morph")
                _step_for(session, 3, reason="skill_wj_pb_gap2")
            if _is_morphed_state(session.state):
                _step_for(session, 3, "X", reason="skill_wj_pb_lay")
                _step_for(session, 135, reason="skill_wj_pb_wait")
                ensure_weapon_selected(session, WEAPON_BEAM, max_frames=24)
                _step_for(session, 4, "UP", reason="skill_wj_pb_stand1")
                _step_for(session, 4, reason="skill_wj_pb_stand_gap")
                _step_for(session, 4, "UP", reason="skill_wj_pb_stand2")
                _step_for(session, 3, reason="skill_wj_pb_stand_gap2")
        wram_after = _ram_bytes(session)
        still_foes = (
            [
                e for e in enemies_from_ram(wram_after)
                if 0 < int(e.hp) <= 120
                and int(e.enemy_id) not in _NON_FARMABLE_ENEMY_IDS
                and x_lo <= int(e.x) <= x_hi
                and y_lo <= int(e.y) <= y_hi
            ]
            if wram_after is not None and anchored
            else near_foes
        )
        if int(session.state.room_id) == start_room_id and int(session.state.health) > 0 and len(still_foes) < pb_before_n:
            pb_clear_frames = int(getattr(session, "frame", pb_f0)) - pb_f0
            near_foes = still_foes
            st = _sync_session(session)
            if not near_foes:
                eff_include_shoot = bool(include_shoot)
            cl_ok2, cl_frames2, cl_detail2 = _try_closed_loop_walljump_climb(
                session,
                anchored,
                tgt_px,
                goal_kind=goal_kind,
                clipdata=clipdata,
                max_frames=cl_max_frames,
                deadline=deadline,
                nav_meta=nav_meta,
                goal_items=goal_items,
                goal_words=goal_words,
            )
            if cl_ok2:
                return True, cl_frames2 + pb_clear_frames, cl_detail2
            if _deadline_exceeded(deadline):
                _restore_snapshot(session, pb_snap, pb_f0)
                return False, 0, "deadline_exceeded"
        else:
            _restore_snapshot(session, pb_snap, pb_f0)
            st = _sync_session(session)

    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)

    want_air_shoot = bool(
        eff_include_shoot and not eff_overhead and (has_kill_strat or bool(near_foes))
    )
    if eff_include_shoot:
        chords = build_wall_jump_chords(
            include_shoot=True, include_air_shoot=want_air_shoot,
            include_morph=include_morph, include_bomb=include_bomb,
        )
    elif goal_kind == "door":
        chords = build_wall_jump_chords(
            include_shoot=False, include_morph=include_morph, include_bomb=include_bomb,
        )
        ref_x = anchored[-2][0] if len(anchored) >= 2 else int(st.samus_x)
        if tgt_px[0] > ref_x + 16:
            door_shoots: tuple[str, ...] = ("R+X",)
        elif tgt_px[0] < ref_x - 16:
            door_shoots = ("L+X",)
        else:
            door_shoots = ("L+X", "R+X")
        chords = tuple(dict.fromkeys((*chords, *door_shoots)))
    else:
        chords = build_wall_jump_chords(
            include_shoot=False, include_morph=include_morph, include_bomb=include_bomb,
        )
    if eff_include_shoot and goal_kind == "item" and "X" not in chords:
        chords += ("X",)
    if eff_overhead and "U+X" not in chords:
        chords += ("U+X",)

    complex_shaft = len(anchored) >= 7 and (
        clipdata is None
        or (clipdata.width <= 24 and (int(st.samus_y) - int(tgt_px[1])) >= 400)
    )
    eff_max_drop = max(max_drop, 152) if complex_shaft else max_drop
    eff_miss_cost = 12.0 if complex_shaft else 25.0
    eff_footing_quota = 0.45 if complex_shaft else 0.25
    eff_tube = max(tube, 112.0) if complex_shaft else tube
    eff_stall_depths = max(stall_depths, 75 if include_bomb else (65 if complex_shaft else stall_depths))
    # On narrow multi-turn zigzag shafts, cap lookahead and tube so _progress cannot
    # skip ahead across a switchback ceiling and stall underneath a future segment.
    if multi_turn_climb:
        eff_lookahead = 2
        if not complex_shaft:
            eff_tube = min(eff_tube, 64.0)
    else:
        eff_lookahead = 6

    spec_goal = goal if goal is not None else ("door" if goal_kind == "door" else "region")
    region_grounded = bool(
        spec_goal == "region"
        and clipdata is not None
        and clipdata.clip.size > 0
        and 0 <= tgt_px[0] // 16 < clipdata.width
        and 0 <= tgt_px[1] // 16 < clipdata.height
        and pathfind.is_grounded_tile(
            clipdata.clip,
            clipdata.bts,
            tgt_px[0] // 16,
            tgt_px[1] // 16,
            caps=pathfind.inventory_caps_from_state(st),
        )
    )
    pad = 56 if goal_kind == "door" else (48 if goal_kind == "item" else (24 if region_grounded else 36))
    watch_list: list[tuple[int, int]] = []
    if eff_overhead or eff_include_shoot:
        watch_list.append((ADDR_PROJECTILE_COUNT, 1))
    if include_bomb:
        watch_list.append((ADDR_BOMB_COUNTER, 1))
    if near_foes:
        # Watch Samus i-frames ($18A8) so climb search does not collapse post-hit branches.
        watch_list.append((0x18A8, 4))
    watch = tuple(dict.fromkeys(watch_list))
    rewards: list[tuple[int, int, int, float]] = [(addr, 4096, 0, 120.0) for addr in eff_overhead]
    if eff_include_shoot and not eff_overhead and near_foes:
        for foe in near_foes[:4]:
            rewards.append((0x0F78 + int(foe.slot) * 0x40 + 0x14, 1, 0, 40.0))
    eff_energy_weight = (5.0 if int(st.health) > 45 else 12.0) if near_foes else 25.0
    eff_width = _budget_aware_beam_width(
        width, jobs=jobs, n_chords=len(chords), max_frames=max_frames, chunk=3, deadline=deadline,
    )
    spec = beam.BeamSpec(
        room=start_room_id,
        guide=anchored,
        chords=chords,
        watch=watch,
        reward=tuple(rewards),
        goal_x=(tgt_px[0] - pad, tgt_px[0] + pad),
        goal_y=(tgt_px[1] - pad, tgt_px[1] + pad),
        goal=spec_goal,
        goal_grounded=region_grounded,
        goal_items=goal_items,
        goal_words=goal_words,
        chunk=3,
        width=eff_width,
        tube=eff_tube,
        energy_weight=eff_energy_weight,
        max_damage=max(1, int(st.health) - 20) if int(st.health) > 20 else max(1, int(st.health) - 1),
        max_frames=max_frames,
        extra_frames=6 if (goal_kind in ("region", "door") and int(st.health) <= 40) else 0,
        jobs=jobs,
        max_drop=eff_max_drop,
        miss_cost=eff_miss_cost,
        footing_quota=eff_footing_quota,
        segment_climbing=True,
        lookahead_segs=eff_lookahead,
        rom_path=use_rom,
        stall_depths=eff_stall_depths,
    )

    pre_snap = env.em.get_state()
    pre_frame = int(getattr(session, "frame", 0))
    want_keep = 6 if goal_kind in ("region", "door") else 1
    hits = beam.beam_search(
        pre_snap, spec, keep=want_keep, rom_path=use_rom, log=log, **_deadline_kwargs(beam.beam_search, deadline)
    )
    if not hits:
        _restore_snapshot(session, pre_snap, pre_frame)
        return False, 0, "deadline_exceeded" if _deadline_exceeded(deadline) else "wall_jump_no_hit"

    if goal_kind == "door":
        for h_i, hit in enumerate(hits):
            if h_i > 0:
                _restore_snapshot(session, pre_snap, pre_frame)
            total_frames = 0
            last_px: tuple[int, int] | None = None
            for row in hit.actions:
                st_cur = session.step(row, "skill_wall_jump")
                total_frames += 1
                if int(st_cur.room_id) == start_room_id and int(st_cur.game_state) == ram.GS_ORDINARY:
                    last_px = (int(st_cur.samus_x), int(st_cur.samus_y))
            if nav_meta is not None and last_px is not None:
                nav_meta["last_in_room_px"] = list(last_px)
            ok_door, wait_frames = _wait_door_transition(session, start_room_id, deadline=deadline)
            total_frames += wait_frames
            if ok_door:
                return True, total_frames, "ok"
            if _deadline_exceeded(deadline):
                _restore_snapshot(session, pre_snap, pre_frame)
                return False, 0, "deadline_exceeded"
        _restore_snapshot(session, pre_snap, pre_frame)
        return False, 0, "wall_jump_door_timeout"

    chosen_hit = hits[0]
    if goal_kind == "region" and len(hits) > 1:
        # Verify the handoff perch does not get hit/killed immediately on the next few frames.
        idle_act = idle_action()
        best_rank: tuple[int, int, int] = (-1, -1, 0)
        for h_i, hit in enumerate(hits):
            _restore_snapshot(session, pre_snap, pre_frame)
            for row in hit.actions:
                session.step(row, "skill_wj_probe")
            hp_at_hit = int(session.state.health)
            alive = True
            min_hp = hp_at_hit
            for _ in range(6):
                st_p = session.step(idle_act, "skill_wj_probe_idle")
                cur_hp = int(st_p.health)
                if cur_hp <= 0 or bool(getattr(st_p, "dead", False)) or int(st_p.game_state) != ram.GS_ORDINARY:
                    alive = False
                    min_hp = 0
                    break
                if cur_hp < min_hp:
                    min_hp = cur_hp
            rank = (1 if alive else 0, min_hp, -h_i)
            if rank > best_rank:
                best_rank = rank
                chosen_hit = hit
            if alive and min_hp >= hp_at_hit:
                break
        _restore_snapshot(session, pre_snap, pre_frame)

    total_frames = 0
    last_px = None
    for row in chosen_hit.actions:
        st_cur = session.step(row, "skill_wall_jump")
        total_frames += 1
        if int(st_cur.room_id) == start_room_id and int(st_cur.game_state) == ram.GS_ORDINARY:
            last_px = (int(st_cur.samus_x), int(st_cur.samus_y))
    if nav_meta is not None and last_px is not None:
        nav_meta["last_in_room_px"] = list(last_px)

    return True, total_frames, "ok"


# ---------------------------------------------------------------------------
# 4. Ship / Refill station skill
# ---------------------------------------------------------------------------


def is_refill_node(room_model: Any, node_id: int) -> bool:
    """Return True if ``node_id`` in ``room_model`` is the Gunship or a refill station."""
    nodes = getattr(room_model, "nodes", None) if room_model is not None else None
    node = nodes.get(node_id) if nodes is not None else None
    if node is None:
        return False
    if str(getattr(node, "node_sub_type", "") or "").strip().lower() in ("ship", "energy", "missile", "refill"):
        return True
    node_type = str(getattr(node, "node_type", "") or "").strip().lower()
    name = str(getattr(node, "name", "") or "").strip().lower()
    return node_type == "utility" and any(k in name for k in ("ship", "refill", "recharge", "energy", "missile"))


def _refill_satisfied(st: ram.SuperMetroidState, station_kind: str) -> bool:
    hp_full = int(st.health) >= int(st.max_health)
    m_full = int(st.missiles) >= int(st.max_missiles)
    if station_kind == "ship":
        return hp_full and m_full and int(st.super_missiles) >= int(st.max_super_missiles) and int(st.power_bombs) >= int(st.max_power_bombs)
    return m_full if station_kind == "missile" else (hp_full if station_kind == "energy" else hp_full and m_full)


def use_refill_station(
    session: Any,
    pad_px: tuple[int, int],
    *,
    station_kind: str = "auto",
    max_frames: int = 300,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Align onto the Gunship or Energy/Missile refill pad, refill to max, and exit cleanly."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    st = session.state
    kind = (station_kind or "auto").strip().lower()
    if kind == "auto":
        if int(st.room_id) == _ROOM_LANDING_SITE and math.hypot(pad_px[0] - _SHIP_POS_PX[0], pad_px[1] - _SHIP_POS_PX[1]) <= _SHIP_DETECT_RADIUS_PX:
            kind = "ship"
        else:
            kind = "energy" if int(st.health) < int(st.max_health) else ("missile" if int(st.missiles) < int(st.max_missiles) else "energy")

    def controllable() -> bool:
        current = session.state
        return (
            int(current.game_state) == ram.GS_ORDINARY
            and int(current.door_transition) == 0
            and _read_u16(session, _ADDR_SAMUS_INPUT_HANDLER, _SAMUS_INPUT_NORMAL) == _SAMUS_INPUT_NORMAL
        )

    if _refill_satisfied(st, kind) and controllable():
        return True, 0, "already_full"

    # Locate live refill pod PLM so energy/missile stations can drop off the pedestal lip
    # onto the floor side and nudge into the trigger hitbox instead of stalling on top.
    _REFILL_PLM_IDS = {"energy": 0xB6DF, "missile": 0xB6EB}
    pod_plm_px: tuple[int, int] | None = None
    if kind in _REFILL_PLM_IDS:
        rbuf = _ram_bytes(session)
        want_pid = _REFILL_PLM_IDS[kind]
        if rbuf is not None:
            for slot in range(plm.N_PLMS):
                id_a = plm.ADDR_PLM_ID + 2 * slot
                if id_a + 1 >= len(rbuf):
                    break
                pid = int(rbuf[id_a]) | (int(rbuf[id_a + 1]) << 8)
                if pid == want_pid:
                    blk_a = plm.ADDR_PLM_BLOCK + 2 * slot
                    bi = (int(rbuf[blk_a]) | (int(rbuf[blk_a + 1]) << 8)) // 2
                    w = _read_u16(session, ram.ADDR_ROOM_WIDTH, 1) or 1
                    pod_plm_px = ((bi % w) * 16 + 8, (bi // w) * 16 + 8)
                    break

    frames, pad_x, pad_y, docked = 0, int(pad_px[0]), int(pad_px[1]), False
    last_x = int(st.samus_x)
    stuck_x_frames = 0
    dock_wait_frames = 0
    station_wait_frames = 0
    while frames < max_frames:
        if _deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        st = session.state
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames, "dead"
        refilled = _refill_satisfied(st, kind)
        # $1C1F keeps the last message ID even after normal control resumes.
        if not controllable():
            stuck_x_frames = 0
            dock_wait_frames = 0
            station_wait_frames = 0
            if refilled or _read_u16(session, _ADDR_MESSAGE_BOX_INDEX, 0):
                # Message-box input loop polls at 30Hz (every 2 frames); hold B for 2
                # frames with a 3-frame gap (odd period 5) so both parities are hit.
                frames += _step_for(session, min(2, max_frames - frames), "B", reason="skill_refill_dismiss")
                frames += _step_for(session, min(3, max_frames - frames), reason="skill_refill_dismiss_gap")
            else:
                _step(session, reason="skill_refill_wait")
                frames += 1
            continue
        if refilled:
            frames += _step_for(session, min(4, max_frames - frames), reason="skill_refill_settle")
            break
        if not _is_standing_pose(int(st.pose)) or int(st.movement_type) in _LOW_MOVEMENT_TYPES:
            _, u = _stand_up(session, max_frames=min(12, max_frames - frames))
            frames += u
            last_x = int(session.state.samus_x)
            stuck_x_frames = 0
            continue

        cur_x, cur_y = int(st.samus_x), int(st.samus_y)
        dx = pad_x - cur_x
        if abs(dx) > 6:
            docked = False
            dock_wait_frames = 0
            station_wait_frames = 0
            move_btn = "RIGHT" if dx > 0 else "LEFT"
            if abs(cur_x - last_x) == 0:
                stuck_x_frames += 1
            else:
                stuck_x_frames = 0
            last_x = cur_x
            # Hop up onto the Gunship / station lip if walking horizontally is blocked.
            if stuck_x_frames >= 4 or (kind == "ship" and cur_y > pad_y + 10 and abs(dx) <= 48 and stuck_x_frames >= 2):
                stuck_x_frames = 0
                hop_up = min(10, max_frames - frames)
                frames += _step_for(session, hop_up, "A", move_btn, reason="skill_refill_hop")
                hop_air = min(6, max_frames - frames)
                frames += _step_for(session, hop_air, move_btn, reason="skill_refill_hop_air")
                last_x = int(session.state.samus_x)
                continue
            _step(session, move_btn, reason="skill_refill_align")
            frames += 1
            continue
        stuck_x_frames = 0
        last_x = cur_x
        if kind == "ship":
            if not _is_standing_at_rest(st):
                _step(session, reason="skill_ship_rest")
                frames += 1
            elif not docked:
                frames += _step_for(session, min(4, max_frames - frames), "DOWN", reason="skill_ship_dock")
                docked = True
                dock_wait_frames = 0
            else:
                _step(session, reason="skill_ship_wait")
                frames += 1
                dock_wait_frames += 1
                if dock_wait_frames >= 20:
                    docked = False
                    dock_wait_frames = 0
        else:
            # If Samus hopped on top of a refill pedestal instead of the floor beside it,
            # step off away from the pod PLM to drop to pad_y, then walk back in.
            if cur_y < pad_y - 16 and pod_plm_px is not None:
                drop_btn = "RIGHT" if pad_x >= pod_plm_px[0] else "LEFT"
                _step(session, drop_btn, reason="skill_station_drop_off")
                frames += 1
                station_wait_frames = 0
            elif station_wait_frames >= 12 and pod_plm_px is not None and abs(cur_x - pod_plm_px[0]) > 4:
                nudge_btn = "RIGHT" if pod_plm_px[0] > cur_x else "LEFT"
                _step(session, nudge_btn, reason="skill_station_nudge")
                frames += 1
            else:
                _step(session, *(("RIGHT" if dx > 0 else "LEFT",) if abs(dx) > 2 else ()), reason="skill_station")
                frames += 1
                station_wait_frames += 1

    if controllable() and _refill_satisfied(session.state, kind):
        return True, frames, "ok"
    return False, frames, "refill_timeout"


# ---------------------------------------------------------------------------
# 5. Room obstacle and gray-door wrappers
# ---------------------------------------------------------------------------


def clear_pb_wall_nearby(
    session: Any,
    wall_px: tuple[int, int],
    *,
    approach_px: tuple[int, int] | None = None,
    wall_check_blk: tuple[int, int] | None = None,
    max_frames: int = 1200,
    deadline: float | None = None,
) -> int:
    """Breach a breakable ``0xF`` wall using one Power Bomb (no regular Bombs needed)."""
    from super_metroid.maprando import reactive_nav

    st = session.state
    if not (bool(st.morph_ball) and int(st.power_bombs) > 0) or _deadline_exceeded(deadline):
        return 0
    wx, wy = (int(wall_px[0]) // 16, int(wall_px[1]) // 16) if wall_check_blk is None else wall_check_blk
    clip0 = _read_cap_clip(session, (wx * 16 + 8, wy * 16 + 8))
    if clip0 in _PASSABLE_CAP_CLIPS:
        return 0

    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))
    start_room = int(st.room_id)
    try:
        if approach_px is not None:
            r_app = reactive_nav.run_reactive_nav(
                session, approach_px, goal_kind="region", goal_radius_px=28.0,
                max_frames=min(max_frames, 900), stall_frames=200, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if not r_app.reached or int(session.state.room_id) != start_room or _deadline_exceeded(deadline):
                _restore_snapshot(session, snapshot, frame)
                return 0
        ok_sel, _ = ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=40)
        if not ok_sel or _deadline_exceeded(deadline):
            _restore_snapshot(session, snapshot, frame)
            return 0
        ok_m, _ = _morph_down(session, max_frames=36)
        if not ok_m or _deadline_exceeded(deadline):
            _restore_snapshot(session, snapshot, frame)
            return 0
        pb0 = int(session.state.power_bombs)
        for t in range(8):
            if int(session.state.power_bombs) < pb0 or _deadline_exceeded(deadline):
                break
            _step(session, *(() if t % 2 else ("X",)), reason="skill_pb_wall_lay")
        if int(session.state.power_bombs) >= pb0:
            _restore_snapshot(session, snapshot, frame)
            return 0
        opened = False
        for _ in range(180):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0 or int(session.state.room_id) != start_room:
                break
            _step(session, reason="skill_pb_wall_wait")
            c = _read_cap_clip(session, (wx * 16 + 8, wy * 16 + 8))
            if c in _PASSABLE_CAP_CLIPS:
                opened = True
                break
        if opened:
            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
            _stand_up(session, max_frames=24)
            return max(0, int(getattr(session, "frame", frame)) - frame)
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return 0


def _find_elevated_bomb_tunnel(
    clipdata: ram.RoomClipdata,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
) -> tuple[int, int, int] | None:
    """Locate a 1-tile-tall ``0xF`` tunnel entry with ceiling above and no floor under its shaft mouth."""
    h, w = clipdata.height, clipdata.width
    if h < 4 or w < 4:
        return None
    sx, sy = int(start_px[0]), int(start_px[1])
    tx, ty = int(target_px[0]), int(target_px[1])
    best: tuple[float, int, int, int] | None = None
    for by in range(1, h - 1):
        for bx in range(1, w - 1):
            if int(clipdata.clip[by, bx]) != 0xF:
                continue
            # Require a 1-tile-tall horizontal tunnel (solid directly above and below).
            if int(clipdata.clip[by - 1, bx]) != 0x8 or int(clipdata.clip[by + 1, bx]) != 0x8:
                continue
            for adir in (1, -1):
                behind_x = bx + adir
                if not (0 <= behind_x < w):
                    continue
                # Skip dead-end bomb blocks backed by a solid wall or spikes.
                if int(clipdata.clip[by, behind_x]) in (0x8, 0xA, 0xE):
                    continue
                # Walk back along any 1-tile-tall tunnel mouth to find the vertical shaft column.
                mouth_x = bx - adir
                steps = 0
                while (
                    0 <= mouth_x < w
                    and steps < 8
                    and int(clipdata.clip[by, mouth_x]) in _PASSABLE_CAP_CLIPS
                    and int(clipdata.clip[by - 1, mouth_x]) == 0x8
                    and int(clipdata.clip[by + 1, mouth_x]) == 0x8
                ):
                    mouth_x -= adir
                    steps += 1
                if not (0 <= mouth_x < w):
                    continue
                if int(clipdata.clip[by, mouth_x]) not in _PASSABLE_CAP_CLIPS:
                    continue
                if int(clipdata.clip[by + 1, mouth_x]) not in _PASSABLE_CAP_CLIPS:
                    continue
                mpx = mouth_x * 16 + 8
                bpx = bx * 16 + 8
                # Direct 0-tile mouth must lie between start and target horizontally;
                # recessed tunnel mouths (steps > 0) may zig-zag in a vertical shaft.
                if steps == 0:
                    if adir > 0 and not (sx < bpx <= tx + 32):
                        continue
                    if adir < 0 and not (tx - 32 <= bpx < sx):
                        continue
                dist = math.hypot(mpx - sx, (by * 16 + 8) - sy)
                cand = (dist, bx, by, adir)
                if best is None or cand[0] < best[0]:
                    best = cand
    return None if best is None else (best[1], best[2], best[3])


def enter_elevated_bomb_tunnel(
    session: Any,
    block_blk: tuple[int, int],
    approach_dir: int,
    *,
    max_frames: int = 900,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Break and enter an elevated 1-tile-tall ``0xF`` tunnel via rising mid-air morph bomb.

    Works without Spring Ball: jumps straight up from below the opening, morphs
    while rising with ``A`` held (``DOWN+A``, ``A``, ``DOWN+A``), lays a hovering
    mid-air bomb to clear the block, unmorphs cleanly on the floor, then repeats
    the rising mid-air morph to coast into the opened tunnel.
    """
    from super_metroid.maprando import reactive_nav

    st = session.state
    if not (bool(st.morph_ball) and bool(int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    bx, by = int(block_blk[0]), int(block_blk[1])
    adir = 1 if approach_dir >= 0 else -1
    push = "RIGHT" if adir > 0 else "LEFT"
    tunnel_y = by * 16 + 8
    start_room = int(st.room_id)
    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))

    # Walk back along any 1-tile-tall tunnel mouth to locate the open vertical shaft column.
    mouth_x = bx - adir
    env_cd = getattr(session, "env", None)
    if env_cd is not None:
        try:
            cd_live = ram.read_room_clipdata(env_cd)
        except Exception:
            cd_live = None
        if cd_live is not None and 0 < by < cd_live.height - 1:
            steps = 0
            while (
                0 <= mouth_x < cd_live.width
                and steps < 8
                and int(cd_live.clip[by, mouth_x]) in _PASSABLE_CAP_CLIPS
                and int(cd_live.clip[by - 1, mouth_x]) == 0x8
                and int(cd_live.clip[by + 1, mouth_x]) == 0x8
            ):
                mouth_x -= adir
                steps += 1
    has_recessed_mouth = mouth_x != bx - adir

    def _aborted() -> bool:
        cur = session.state
        return (
            _deadline_exceeded(deadline)
            or int(cur.health) <= 0
            or bool(getattr(cur, "dead", False))
            or int(cur.room_id) != start_room
        )

    def _settle_standing(limit: int = 90) -> bool:
        for t in range(limit):
            if _aborted():
                return False
            cur = session.state
            if int(cur.vertical_direction) == 0 and int(cur.velocity_y) == 0 and int(cur.movement_type) in (0, 1) and not _is_low_state(cur):
                if t >= 4:
                    return True
            if _is_low_state(cur):
                if abs(int(cur.samus_x) - (mouth_x * 16 + 8)) > 6:
                    _step(session, "RIGHT" if mouth_x * 16 + 8 > int(cur.samus_x) else "LEFT", reason="skill_ebt_roll_clear")
                else:
                    _step(session, *(("UP",) if (t < 60 and t % 4 < 2) else ()), reason="skill_ebt_stand")
            else:
                _step(session, push, reason="skill_ebt_settle")
        cur = session.state
        return int(cur.vertical_direction) == 0 and not _is_low_state(cur)

    def _rising_morph(lay_bomb: bool, off: int, *, enter_col: int | None = None) -> bool:
        from super_metroid.routes.controller_common import space_jump_want_a

        trigger_y = tunnel_y + off
        prev_a = False
        has_sj = bool(int(session.state.equipped_items) & ram.SPACE_JUMP_MASK)
        mouth_px_x = mouth_x * 16 + 8
        opp_push = "LEFT" if push == "RIGHT" else "RIGHT"
        # When Space Jump is available and the tunnel lies >52px above our standing floor,
        # launch a spin jump and Space-Jump up to trigger_y instead of a short plain jump.
        if has_sj and int(session.state.samus_y) > trigger_y + 52 and int(session.state.movement_type) not in (3, 20):
            for _ in range(4):
                if _aborted():
                    return False
                _step(session, opp_push, "B", reason="skill_ebt_sj_turn")
            for _ in range(8):
                if _aborted():
                    return False
                _step(session, push, "B", reason="skill_ebt_sj_run")
                if int(session.state.movement_type) == 1:
                    break
            _step(session, push, "B", "A", reason="skill_ebt_sj_launch")
            prev_a = True
        for _ in range(180 if has_sj else 90):
            if _aborted():
                return False
            cur = session.state
            if int(cur.samus_y) <= trigger_y and int(cur.vertical_direction) == 1:
                break
            if has_sj and int(cur.movement_type) in (3, 20):
                want_a = space_jump_want_a(cur, prev_a, fall_speed=1, cut_vy=1)
                btns_r: list[str] = ["A"] if want_a else []
                if int(cur.samus_x) < mouth_px_x - 6:
                    btns_r.append("RIGHT")
                elif int(cur.samus_x) > mouth_px_x + 6:
                    btns_r.append("LEFT")
                _step(session, *btns_r, reason="skill_ebt_sj_rise")
                prev_a = want_a
            else:
                want_a = True
                _step(session, "A", reason="skill_ebt_rise")
                prev_a = want_a
        if _aborted():
            return False
        _step(session, "DOWN", "A", reason="skill_ebt_da1")
        _step(session, "A", reason="skill_ebt_gap1")
        _step(session, "DOWN", "A", reason="skill_ebt_da2")
        if not _is_morphed_state(session.state):
            _step(session, "A", reason="skill_ebt_gap2")
            _step(session, "DOWN", "A", reason="skill_ebt_da3")
        stop_col = bx if enter_col is None else enter_col
        for t in range(44):
            if _aborted():
                return False
            cur = session.state
            btns: list[str] = [push]
            if int(cur.vertical_direction) == 1:
                btns.append("A")
            if lay_bomb and t < 10 and _is_morphed_state(cur) and int(cur.samus_y) <= tunnel_y + 10 and t % 2 == 0:
                btns.append("X")
            _step(session, *btns, reason="skill_ebt_coast")
            cur = session.state
            if not lay_bomb:
                entered_x = int(cur.samus_x) >= stop_col * 16 + 4 if adir > 0 else int(cur.samus_x) <= (stop_col + 1) * 16 - 4
                if entered_x and by * 16 - 4 <= int(cur.samus_y) <= (by + 1) * 16 + 4:
                    return True
        return False

    try:
        # 1. Bring Samus to the floor directly beneath the open vertical shaft mouth.
        app_y = tunnel_y
        if env_cd is not None:
            try:
                cd_floor = ram.read_room_clipdata(env_cd)
            except Exception:
                cd_floor = None
            if cd_floor is not None and 0 <= mouth_x < cd_floor.width:
                for fy in range(by + 1, min(cd_floor.height, by + 12)):
                    if int(cd_floor.clip[fy, mouth_x]) not in _PASSABLE_CAP_CLIPS:
                        app_y = fy * 16 - 21
                        break
        app_target = (mouth_x * 16 + 8, app_y)
        r_app = reactive_nav.run_reactive_nav(
            session, app_target, goal_kind="region", goal_radius_px=32.0,
            max_frames=max(900, max_frames), stall_frames=240, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if not r_app.reached or _aborted():
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "approach_failed"

        if has_recessed_mouth:
            # Tunnel has a 1-tile floor inside the mouth: enter it first, then roll and bomb.
            if not _settle_standing() or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return False, 0, "settle_failed"
            mouth_first = mouth_x + adir
            pre_snap, pre_frame = session.env.em.get_state(), int(getattr(session, "frame", 0))
            entered_mouth = False
            for off in (26, 22, 30, 18, 34):
                if off != 26:
                    _restore_snapshot(session, pre_snap, pre_frame)
                if _rising_morph(lay_bomb=False, off=off, enter_col=mouth_first):
                    entered_mouth = True
                    break
            if not entered_mouth or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return False, 0, "mouth_entry_missed"
            # Roll to the bomb block, bomb it, and roll through to the far side.
            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
            target_bomb_x = (bx - adir) * 16 + 8
            for t in range(180):
                if _aborted():
                    break
                cur = session.state
                c_blk = _read_cap_clip(session, (bx * 16 + 8, tunnel_y))
                if c_blk in _PASSABLE_CAP_CLIPS:
                    exit_x = (bx + adir) * 16 + 8
                    if (adir > 0 and int(cur.samus_x) >= exit_x) or (adir < 0 and int(cur.samus_x) <= exit_x):
                        used = max(0, int(getattr(session, "frame", frame)) - frame)
                        return True, used, "ok"
                    _step(session, push, reason="skill_ebt_roll_out")
                elif abs(int(cur.samus_x) - target_bomb_x) > 10:
                    _step(session, push if (adir > 0 and int(cur.samus_x) < target_bomb_x) or (adir < 0 and int(cur.samus_x) > target_bomb_x) else ("LEFT" if push == "RIGHT" else "RIGHT"), reason="skill_ebt_roll_to_bomb")
                else:
                    _step(session, *(() if t % 12 >= 2 else ("X",)), reason="skill_ebt_tunnel_bomb")
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "tunnel_bomb_timeout"

        # 2. Direct 0-tile mouth: break the bomb block with a hovering mid-air bomb.
        cur_clip = _read_cap_clip(session, (bx * 16 + 8, tunnel_y))
        if cur_clip not in _PASSABLE_CAP_CLIPS:
            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
            if not _settle_standing() or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return False, 0, "settle_failed"
            _rising_morph(lay_bomb=True, off=26)
            broke = False
            for _ in range(90):
                if _aborted():
                    break
                _step(session, reason="skill_ebt_wait_boom")
                if _read_cap_clip(session, (bx * 16 + 8, tunnel_y)) in _PASSABLE_CAP_CLIPS:
                    broke = True
                    break
            if not broke:
                _restore_snapshot(session, snapshot, frame)
                return False, 0, "bomb_missed"

        # 3. Unmorph cleanly and mid-air morph directly into the opened 1-tile tunnel.
        if not _settle_standing() or _aborted():
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "post_boom_settle_failed"
        post_snap, post_frame = session.env.em.get_state(), int(getattr(session, "frame", 0))
        for off in (26, 22, 30, 18, 34):
            if off != 26:
                _restore_snapshot(session, post_snap, post_frame)
            if _rising_morph(lay_bomb=False, off=off):
                used = max(0, int(getattr(session, "frame", frame)) - frame)
                return True, used, "ok"
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return False, 0, "tunnel_entry_missed"


def _clear_landing_site_bomb_wall_sj(
    session: Any,
    *,
    westbound: bool,
    deadline: float | None = None,
) -> int:
    """Spring-Ball- and Space-Jump-safe Landing Site bomb wall breach using ``_is_morphed_state``."""
    from super_metroid.maprando import reactive_nav

    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        cur = session.state
        return (
            _deadline_exceeded(deadline)
            or int(cur.room_id) != _ROOM_LANDING_SITE
            or int(cur.health) <= 0
            or bool(getattr(cur, "dead", False))
        )

    def _midair_morph() -> None:
        for btn_seq in (("DOWN",), (), ("DOWN",)):
            if _aborted() or _is_morphed_state(session.state):
                return
            _step(session, *btn_seq, reason="landing_sj_morph")
        if not _aborted() and not _is_morphed_state(session.state):
            _step(session, reason="landing_sj_morph_gap")
            if not _aborted() and not _is_morphed_state(session.state):
                _step(session, "DOWN", reason="landing_sj_morph2")

    try:
        if not westbound:
            # Eastbound: morph on solid floor and pulse RIGHT + X until past the cliff lip.
            ok_m, _ = _morph_down(session, max_frames=36)
            if not ok_m or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return 0
            for i in range(420):
                if _aborted():
                    _restore_snapshot(session, snapshot, frame)
                    return 0
                cur = session.state
                if int(cur.samus_x) >= 640:
                    _stand_up(session, max_frames=24)
                    return max(0, int(getattr(session, "frame", frame)) - frame)
                if not _is_morphed_state(cur):
                    _morph_down(session, max_frames=24)
                if i % 28 in (0, 1):
                    _step(session, "RIGHT", "X", reason="landing_sj_east_bomb")
                else:
                    _step(session, "RIGHT", reason="landing_sj_east_roll")
            _restore_snapshot(session, snapshot, frame)
            return 0

        # Westbound with Space Jump: approach wall face, mid-air bomb outer 2x2 column,
        # re-approach and mid-air morph into the opened 2-tile alcove, then bomb west.
        if int(session.state.samus_x) > 1300:
            reactive_nav.run_reactive_nav(
                session, (1152, 1088), goal_kind="region", goal_radius_px=96.0,
                max_frames=1200, stall_frames=300, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if _aborted():
                _restore_snapshot(session, snapshot, frame)
                return 0
        # Open the outer bomb block column (bx=38, by=39..40) via hovering mid-air bomb if still solid.
        if _read_cap_clip(session, (38 * 16 + 8, 40 * 16 + 8)) not in _PASSABLE_CAP_CLIPS:
            r1 = reactive_nav.run_reactive_nav(
                session, (612, 616), goal_kind="region", goal_radius_px=24.0,
                max_frames=900, stall_frames=300, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if not r1.reached or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return 0
            _midair_morph()
            for t in range(6):
                if _aborted():
                    _restore_snapshot(session, snapshot, frame)
                    return 0
                if _is_morphed_state(session.state) and t % 2 == 0:
                    _step(session, "LEFT", "X", reason="landing_sj_outer_bomb")
                else:
                    _step(session, "LEFT", reason="landing_sj_outer_hug")
            _stand_up(session, max_frames=12)
            reactive_nav.run_reactive_nav(
                session, (612, 616), goal_kind="region", goal_radius_px=24.0,
                max_frames=260, stall_frames=120, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            for _ in range(70):
                if _aborted():
                    _restore_snapshot(session, snapshot, frame)
                    return 0
                if _read_cap_clip(session, (38 * 16 + 8, 40 * 16 + 8)) in _PASSABLE_CAP_CLIPS:
                    break
                _step(session, reason="landing_sj_outer_wait")
            if _read_cap_clip(session, (38 * 16 + 8, 40 * 16 + 8)) not in _PASSABLE_CAP_CLIPS:
                _restore_snapshot(session, snapshot, frame)
                return 0
        # Fly to the opened 2-tile mouth, mid-air morph onto solid floor, and bomb straight west.
        if int(session.state.samus_y) > 638 or int(session.state.samus_x) > 645:
            reactive_nav.run_reactive_nav(
                session, (612, 616), goal_kind="region", goal_radius_px=24.0,
                max_frames=260, stall_frames=120, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if _aborted():
                _restore_snapshot(session, snapshot, frame)
                return 0
        _midair_morph()
        for i in range(420):
            if _aborted():
                _restore_snapshot(session, snapshot, frame)
                return 0
            cur = session.state
            if int(cur.samus_x) <= 450 and 580 <= int(cur.samus_y) <= 740:
                _stand_up(session, max_frames=24)
                return max(0, int(getattr(session, "frame", frame)) - frame)
            if int(cur.samus_y) > 740:
                # Fell off the cliff before entering the alcove -> abort cleanly.
                break
            if not _is_morphed_state(cur):
                _morph_down(session, max_frames=24)
            if i >= 18 and i % 28 in (0, 1):
                _step(session, "LEFT", "X", reason="landing_sj_west_bomb")
            else:
                _step(session, "LEFT", reason="landing_sj_west_roll")
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return 0


def clear_landing_site_bomb_wall(
    session: Any, target_px: tuple[int, int], *, deadline: float | None = None,
) -> int:
    """Cross the Gauntlet wall and hand off to navigation in the same room."""
    from super_metroid.routes.controller_common import hold, unmorph, wait_until
    from super_metroid.routes.rooms.gauntlet.landing_to_gauntlet import (
        bomb_gauntlet_wall, play_landing_to_gauntlet,
    )
    from super_metroid.routes.skills.geometry import PhaseStop

    state = session.state
    upper_east = state.samus_x >= 1900 and state.samus_y < 510
    westbound = target_px[0] <= 32 and 624 <= target_px[1] <= 672 and (
        upper_east or state.samus_y >= 900
    )
    eastbound = state.samus_x <= 100 and 600 <= state.samus_y <= 700 and target_px[0] > 657
    if state.room_id != _ROOM_LANDING_SITE or not (westbound or eastbound):
        return 0
    has_bombs = bool(int(state.equipped_items) & ram.BOMBS_MASK)
    has_sj = bool(int(state.equipped_items) & ram.SPACE_JUMP_MASK)
    has_spring = bool(int(state.equipped_items) & ram.SPRING_BALL_MASK)
    if not has_bombs and int(state.power_bombs) > 0 and bool(state.morph_ball):
        if westbound:
            return clear_pb_wall_nearby(
                session, (600, 600), approach_px=(632, 600), wall_check_blk=(37, 37), deadline=deadline,
            )
    if has_bombs and bool(state.morph_ball) and ((westbound and has_sj) or (eastbound and has_spring)):
        used_sj = _clear_landing_site_bomb_wall_sj(session, westbound=westbound, deadline=deadline)
        if used_sj > 0:
            return used_sj
        if has_spring or _deadline_exceeded(deadline):
            return 0
    snapshot, frame = session.env.em.get_state(), session.frame
    try:
        if westbound:
            if upper_east:
                # Hop west over the x=1984 ridge and drop from the east cliff to the open floor.
                ridge_prev_x = int(session.state.samus_x)
                ridge_stuck = 0
                for _ in range(600):
                    st_r = session.state
                    if (
                        st_r.room_id != _ROOM_LANDING_SITE
                        or st_r.health <= 0
                        or _deadline_exceeded(deadline)
                        or (st_r.samus_x <= 864 and st_r.samus_y >= 1100 and int(st_r.vertical_direction) == 0)
                    ):
                        break
                    ridge_stuck = ridge_stuck + 1 if int(st_r.samus_x) == ridge_prev_x else 0
                    ridge_prev_x = int(st_r.samus_x)
                    if (
                        int(st_r.samus_y) < 550
                        and (
                            (int(st_r.vertical_direction) == 0 and (ridge_stuck >= 2 or 1975 <= int(st_r.samus_x) <= 2030))
                            or (int(st_r.vertical_direction) == 1 and int(st_r.samus_x) >= 1950)
                        )
                    ):
                        _step(session, "LEFT", "B", "A", reason="landing_bomb_wall_ridge")
                    else:
                        _step(session, "LEFT", "B", reason="landing_bomb_wall_runway")
                st = session.state
                if (
                    st.room_id != _ROOM_LANDING_SITE or st.health <= 0
                    or st.samus_x > 864 or st.samus_y < 1100 or _deadline_exceeded(deadline)
                ):
                    _restore_snapshot(session, snapshot, frame)
                    return 0
            elif int(session.state.samus_x) >= 1600 and int(session.state.samus_y) >= 900:
                # Entering from n4 (lower east): cross the east bomb tunnel to the open floor first.
                from super_metroid.maprando import reactive_nav

                r_n4 = reactive_nav.run_reactive_nav(
                    session, (840, 1210), goal_kind="region", goal_radius_px=24.0,
                    max_frames=1600, stall_frames=360, restore_on_fail=False,
                    capture_best_snapshot=False, deadline=deadline,
                )
                if not r_n4.reached or int(session.state.room_id) != _ROOM_LANDING_SITE:
                    _restore_snapshot(session, snapshot, frame)
                    return 0
            try:
                play_landing_to_gauntlet(session, stop_at="wall")
            except PhaseStop as stop:
                if stop.phase != "wall":
                    raise
        else:
            bomb_gauntlet_wall(session, eastbound=True)
            unmorph(session)
            hold(session, 45, "RIGHT", reason="landing_clear_cliff_edge")
            wait_until(session, lambda st: st.samus_y >= 1060, timeout=55, reason="landing_descend_to_ship")
    except (RuntimeError, TimeoutError):
        pass
    else:
        st = session.state
        if st.room_id == _ROOM_LANDING_SITE and st.health > 0 and (
            eastbound or (st.samus_x <= 450 and 580 <= st.samus_y <= 740)
        ):
            return session.frame - frame
    _restore_snapshot(session, snapshot, frame)
    return 0


def _climb_crab_hole_chute(
    session: Any,
    *,
    target_px: tuple[int, int] | None = None,
    deadline: float | None = None,
) -> int:
    """Space Jump into the shaft and morph through its one-tile exit to the right."""
    from super_metroid.routes.controller_common import fly_gates, stand_fully

    snapshot, frame = session.env.em.get_state(), session.frame
    try:
        # Entering from n3 (right side): clear the floor pillar and approach from the
        # left so fly_gates enters the shaft centered facing right.
        if int(session.state.samus_x) >= 160:
            from super_metroid.maprando import reactive_nav

            r_stage = reactive_nav.run_reactive_nav(
                session, (100, 382), goal_kind="region", goal_radius_px=24.0,
                max_frames=360, stall_frames=160, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if not r_stage.reached or int(session.state.room_id) != _ROOM_CRAB_HOLE or _deadline_exceeded(deadline):
                _restore_snapshot(session, snapshot, frame)
                return 0
        # Center the spin jump before rising, then bias toward the right wall of the chute
        # (x~134) and morph in the 214<=y<=228 window so standing Samus does not head-bonk
        # the y=192 ceiling before the ball finishes forming.
        fly_gates(
            session, [(129, 322)], label="crab_hole_chute", fall_speed=1, cut_vy=2,
            timeout=190, x_tol=1, allowed_rooms=(_ROOM_CRAB_HOLE,),
            stop_when=lambda st: _deadline_exceeded(deadline),
        )
        fly_gates(
            session, [(134, 206)], label="crab_hole_chute", fall_speed=1, cut_vy=2,
            timeout=190, x_tol=1, allowed_rooms=(_ROOM_CRAB_HOLE,),
            stop_when=lambda st: (
                214 <= st.samus_y <= 228
                and st.vertical_direction == 1
                and st.velocity_y >= 2
                and st.samus_x >= 129
            ) or _deadline_exceeded(deadline),
        )
        if not _deadline_exceeded(deadline):
            _step(session, "DOWN", "A", reason="crab_hole_air_morph")
            _step(session, "A", reason="crab_hole_air_morph_release")
            _step(session, "DOWN", "A", reason="crab_hole_air_morph")
            _step_for(
                session, 24, "RIGHT", "A", reason="crab_hole_chute_turn",
                stop=lambda: session.state.samus_x >= 156 or _deadline_exceeded(deadline),
            )
            if session.state.samus_x >= 156 and not _deadline_exceeded(deadline):
                state = stand_fully(session, label="crab_hole_chute_stand", attempts=4)
                _stand_up(session, max_frames=24)
                # Hop up and clear of the y=11 chute lip into the open upper chamber so
                # reactive_nav never re-morphs on the slope and rolls back down the shaft.
                _step_for(
                    session, 24, "A", "LEFT", reason="crab_hole_chute_clear_lip",
                    stop=lambda: session.state.samus_y <= 148 or _deadline_exceeded(deadline),
                )
                state = session.state
                # Heading to top-left door n1 without Screw Attack: two 0xD77F crabs patrol
                # the n1 doorway corridor (x<=115, y=100..175) and deal lethal contact damage
                # at low HP. Hold on the safe upper-right shelf until they climb to the ceiling.
                if (
                    target_px is not None and int(target_px[0]) <= 64
                    and not (int(state.equipped_items) & ram.SCREW_ATTACK_MASK)
                    and state.room_id == _ROOM_CRAB_HOLE and state.health > 0
                ):
                    for w in range(300):
                        cur = session.state
                        if cur.room_id != _ROOM_CRAB_HOLE or cur.health <= 0 or _deadline_exceeded(deadline):
                            break
                        ram_buf = _ram_bytes(session)
                        live = [e for e in (enemies_from_ram(ram_buf) if ram_buf is not None else ()) if e.hp > 0]
                        door_busy = any(e.x <= 115 and 100 <= e.y <= 175 for e in live)
                        if not door_busy and (w == 0 or (w >= 20 and int(cur.vertical_direction) == 0)):
                            break
                        if int(cur.samus_x) < 170:
                            _step(session, "RIGHT", reason="crab_hole_wait_shelf")
                        else:
                            _step(session, reason="crab_hole_wait_crabs")
                    state = session.state
                if state.room_id == _ROOM_CRAB_HOLE and state.samus_y <= 208 and state.health > 0:
                    return session.frame - frame
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return 0


def _descend_crab_hole_chute(session: Any, *, deadline: float | None) -> int:
    """Morph under the Crab Hole upper lip, roll into the chute, and drop to the floor."""
    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))

    def _stopped() -> bool:
        st = session.state
        return st.health <= 0 or st.room_id != _ROOM_CRAB_HOLE or _deadline_exceeded(deadline)

    try:
        # 1. Walk right along the upper shelf until seated at the chute lip (x ~ 107, y ~ 187).
        for _ in range(140):
            if _stopped():
                break
            st = session.state
            if st.samus_x >= 104 and st.samus_y >= 175 and st.vertical_direction == 0:
                break
            _step(session, "RIGHT", reason="crab_hole_descend_walk")
        if _stopped():
            _restore_snapshot(session, snapshot, frame)
            return 0
        # 2. Pure DOWN morph (avoid DOWN+RIGHT diagonal aim).
        ok_m, _ = _morph_down(session, max_frames=36)
        if not ok_m or _stopped():
            _restore_snapshot(session, snapshot, frame)
            return 0
        # 3. Roll right into the vertical chute (x ~ 126..130) and drop straight down.
        for _ in range(60):
            if _stopped() or session.state.samus_y >= 220 or session.state.samus_x >= 127:
                break
            _step(session, "RIGHT", reason="crab_hole_descend_roll")
        for _ in range(180):
            if _stopped():
                break
            st = session.state
            if st.samus_y >= 315 and st.vertical_direction == 0:
                break
            nudge = ("RIGHT",) if st.samus_x < 125 else (("LEFT",) if st.samus_x > 130 else ())
            _step(session, *nudge, reason="crab_hole_descend_drop")
        if not _stopped() and session.state.samus_y >= 310:
            _stand_up(session, max_frames=24)
            return max(0, int(getattr(session, "frame", frame)) - frame)
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return 0


def _enter_main_street_item_tunnel(session: Any, *, deadline: float | None) -> int:
    """Bomb the tunnel crab from below, then Spring Ball onto the item passage."""
    env = session.env
    snapshot, frame = env.em.get_state(), session.frame

    def stopped() -> bool:
        st = session.state
        return st.health <= 0 or st.room_id != _ROOM_MAIN_STREET or _deadline_exceeded(deadline)

    for tick in range(25):
        if stopped() or session.state.movement_type in (0x11, 0x12, 0x13):
            break
        _step(session, *(("DOWN",) if tick % 4 < 2 else ()), reason="main_street_spring_morph")
    if session.state.movement_type not in (0x11, 0x12, 0x13):
        _restore_snapshot(session, snapshot, frame)
        return 0

    _step_for(session, 250, "LEFT", stop=lambda: stopped() or session.state.samus_x <= 503,
              reason="main_street_tunnel_approach")

    for tick in range(520):
        if stopped():
            break
        _step(session, *(("X",) if tick % 14 < 2 else ()), reason="main_street_tunnel_bombs")
        if tick % 4 == 0 and not any(
            enemy.enemy_id == 0xD77F and enemy.hp > 0
            and 300 < enemy.x < 490 and 575 <= enemy.y <= 710
            for enemy in enemies_from_ram(env.get_ram())
        ):
            _step_for(session, 100, "LEFT", stop=lambda: stopped() or (
                session.state.samus_x <= 469 and session.state.vertical_direction == 0
            ), reason="main_street_spring_lip")
            _step_for(session, 25, "LEFT", "A", stop=stopped, reason="main_street_spring_jump")
            _step_for(session, 160, "LEFT", stop=lambda: stopped() or session.state.samus_x <= 393,
                      reason="main_street_tunnel_roll")
            st = session.state
            if not stopped() and 375 <= st.samus_x <= 393 and 620 <= st.samus_y <= 650:
                return session.frame - frame
            break
    _restore_snapshot(session, snapshot, frame)
    return 0


def shoot_floor_hatch(session: Any, target_px: tuple[int, int], *, deadline: float | None) -> int:
    """Open a blue floor cap from the air directly above it and drop through."""
    st = session.state
    door = _find_door_plm_near(_ram_bytes(session), target_px)
    if (
        door is None or door.color != "blue" or door.direction != "up"
        or abs(st.samus_x - target_px[0]) > 24 or not 0 < door.py - st.samus_y <= 64
    ):
        return 0
    snapshot, frame = session.env.em.get_state(), session.frame
    if st.vertical_direction == 0:
        _step_for(session, 5, "A", reason="floor_hatch_jump")
    for tick in range(100):
        if _deadline_exceeded(deadline) or session.state.health <= 0:
            break
        names = ("DOWN", "X", "Y") if tick % 8 < 3 else ("DOWN",)
        state = _step(session, *names, reason="floor_hatch_shot")
        if state.room_id != st.room_id or state.phase is ram.GameplayPhase.ROOM_TRANSITION:
            ok, _ = _wait_door_transition(session, st.room_id, deadline=deadline)
            if ok:
                return session.frame - frame
            break
    _restore_snapshot(session, snapshot, frame)
    return 0


def _try_closed_loop_ceiling_hatch(
    session: Any,
    target_px: tuple[int, int],
    *,
    max_frames: int = 260,
    deadline: float | None = None,
) -> int:
    """Restore-free closed-loop ceiling-hatch ascent: align, shoot cap UP, ascend through."""
    from super_metroid.routes.controller_common import space_jump_want_a

    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return 0
    st0 = session.state
    start_room = int(st0.room_id)
    start_health = int(st0.health)
    frame0 = int(getattr(session, "frame", 0))
    tx, ty = int(target_px[0]), int(target_px[1])

    # Discover exact horizontal center of the 0x9 ceiling door tiles and cap row from live clipdata.
    hatch_cx = tx
    cap_row = 2
    door_cols: list[int] = []
    try:
        cd0 = ram.read_room_clipdata(env)
    except Exception:
        cd0 = None
    if cd0 is not None and cd0.clip.size > 0:
        tbx = max(0, min(cd0.width - 1, tx // 16))
        for bx in range(max(0, tbx - 6), min(cd0.width, tbx + 7)):
            if any(y < cd0.height and int(cd0.clip[y, bx]) == 0x9 for y in (0, 1)):
                door_cols.append(bx)
        if door_cols:
            hatch_cx = (min(door_cols) + max(door_cols) + 1) * 8
        bx_c = max(0, min(cd0.width - 1, hatch_cx // 16))
        for ry in (1, 2, 3):
            if ry < cd0.height and int(cd0.clip[ry, bx_c]) in (0xC, 0x5, 0xD):
                cap_row = ry
                break

    cap_y_px = cap_row * 16 + 8

    def _cap_is_open() -> bool:
        try:
            cd = ram.read_room_clipdata(env)
        except Exception:
            return True
        if cd.clip.size == 0:
            return True
        cols = door_cols if door_cols else [max(0, min(cd.width - 1, hatch_cx // 16))]
        if cap_row >= cd.height:
            return True
        return all(int(cd.clip[cap_row, c]) in _PASSABLE_CAP_CLIPS for c in cols)

    if not _cap_is_open() and int(session.state.selected_item) != WEAPON_BEAM:
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=24)

    prev_a = False
    relaunch_run_dir: str | None = None
    relaunch_ticks = 0
    plain_jump_started = False
    plain_jump_peak_y = 9999

    for tick in range(max_frames):
        if _deadline_exceeded(deadline):
            return 0
        st = session.state
        if int(st.room_id) != start_room or st.phase is ram.GameplayPhase.ROOM_TRANSITION:
            ok, _ = _wait_door_transition(session, start_room, deadline=deadline)
            return (int(getattr(session, "frame", frame0)) - frame0) if ok else 0
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return 0
        if int(st.health) < max(1, start_health - 12):
            return 0

        sx, sy = int(st.samus_x), int(st.samus_y)
        dx = hatch_cx - sx
        vdir = int(st.vertical_direction)
        mtype = int(st.movement_type)
        has_sj = bool(int(st.equipped_items) & ram.SPACE_JUMP_MASK)
        has_hj = bool(int(st.equipped_items) & ram.HI_JUMP_MASK)
        cap_open = _cap_is_open()

        if not cap_open:
            relaunch_run_dir = None
            relaunch_ticks = 0
            plain_jump_started = False
            if _is_low_state(st):
                _step(session, "UP", reason="skill_ceil_stand")
                prev_a = False
                continue
            if abs(dx) <= 22 and sy <= cap_y_px + 120:
                # Aligned beneath the hatch: aim straight UP and shoot the cap open!
                btns: list[str] = ["UP"]
                if tick % 4 < 2:
                    btns.append("X")
                if abs(dx) > 14 and vdir != 1:
                    btns.append("RIGHT" if dx > 0 else "LEFT")
                _step(session, *btns, reason="skill_ceil_shoot_cap")
                prev_a = False
                continue
            # Move/climb under the hatch before shooting.
            if mtype in (3, 20) and has_sj:
                want_a = space_jump_want_a(st, prev_a, fall_speed=1, cut_vy=1)
                btns = ["A"] if want_a else []
                if dx > 6:
                    btns.append("RIGHT")
                elif dx < -6:
                    btns.append("LEFT")
                _step(session, *btns, reason="skill_ceil_sj_align")
                prev_a = want_a
                continue
            if vdir == 0:
                if abs(dx) > 14:
                    _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_ceil_walk")
                elif has_sj and sy > cap_y_px + 110:
                    # Launch spin jump to climb back near the hatch.
                    rdir = "RIGHT" if dx >= 0 else "LEFT"
                    if mtype == 1:
                        _step(session, rdir, "B", "A", reason="skill_ceil_sj_launch")
                        prev_a = True
                    else:
                        _step(session, rdir, "B", reason="skill_ceil_sj_run")
                        prev_a = False
                else:
                    _step(session, "UP", "X" if tick % 4 < 2 else "UP", reason="skill_ceil_shoot_far")
                    prev_a = False
                continue
            # Airborne falling without spin: steer horizontally toward hatch_cx to land below it.
            btns = ["RIGHT"] if dx > 6 else (["LEFT"] if dx < -6 else [])
            _step(session, *btns, reason="skill_ceil_fall_align")
            prev_a = False
            continue

        # Cap is OPEN -> ascend straight through (hatch_cx, ty)!
        if mtype in (3, 20) and has_sj:
            relaunch_run_dir = None
            relaunch_ticks = 0
            want_a = space_jump_want_a(st, prev_a, fall_speed=1, cut_vy=1)
            btns = ["A"] if want_a else []
            if dx > 6:
                btns.append("RIGHT")
            elif dx < -6:
                btns.append("LEFT")
            _step(session, *btns, reason="skill_ceil_sj_up")
            prev_a = want_a
            continue

        if vdir == 1:
            # Rising in a normal jump: hold A and keep centered inside the 4-tile opening!
            plain_jump_peak_y = min(plain_jump_peak_y, sy)
            btns = ["A"]
            if dx > 6:
                btns.append("RIGHT")
            elif dx < -6:
                btns.append("LEFT")
            _step(session, *btns, reason="skill_ceil_rise")
            prev_a = True
            continue

        if vdir == 0:
            if _is_low_state(st):
                _step(session, "UP", reason="skill_ceil_stand_go")
                prev_a = False
                continue
            # Check whether a direct standing plain jump easily reaches y=0 from here.
            plain_reach = 136 if has_hj else 108
            need_sj = has_sj and ((sy - ty) > plain_reach or (plain_jump_started and plain_jump_peak_y > ty + 28))
            if not need_sj:
                if abs(dx) > 12:
                    _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_ceil_center")
                    prev_a = False
                else:
                    plain_jump_started = True
                    plain_jump_peak_y = sy
                    _step(session, *(() if prev_a else ("A",)), reason="skill_ceil_jump")
                    prev_a = not prev_a
                continue
            # Launch Space Jump from the platform: run briefly until mtype==1 then spin-jump!
            if relaunch_run_dir is None:
                # Run toward whichever side has room (prefer toward hatch_cx, or right if centered).
                relaunch_run_dir = "RIGHT" if dx >= 0 else "LEFT"
                relaunch_ticks = 0
            relaunch_ticks += 1
            if mtype == 1 or relaunch_ticks >= 5:
                _step(session, relaunch_run_dir, "B", "A", reason="skill_ceil_relaunch_sj")
                prev_a = True
                relaunch_run_dir = None
                relaunch_ticks = 0
            else:
                _step(session, relaunch_run_dir, "B", reason="skill_ceil_relaunch_run")
                prev_a = False
            continue

        # Falling (vdir == 2) without spin: steer toward hatch_cx so we land cleanly below the hatch.
        btns = ["RIGHT"] if dx > 6 else (["LEFT"] if dx < -6 else [])
        _step(session, *btns, reason="skill_ceil_land")
        prev_a = False

    return 0


def search_ceiling_hatch(
    session: Any, target_px: tuple[int, int], *, rom_path: str | None, jobs: int,
    deadline: float | None, log: Callable[[str], None] | None,
    allow_beam_fallback: bool = True,
) -> int:
    """Jump and shoot through a ceiling hatch from a settled approach leg."""
    st = session.state
    x, y = target_px
    frame = session.frame
    start = session.env.em.get_state() if allow_beam_fallback else b""

    # Fast restore-free closed-loop ceiling-hatch ascent before beam fallback.
    cl_frames = _try_closed_loop_ceiling_hatch(session, target_px, deadline=deadline)
    if cl_frames > 0 or not allow_beam_fallback:
        return cl_frames
    _restore_snapshot(session, start, frame)
    if _deadline_exceeded(deadline):
        return 0
    st = session.state

    spec = beam.BeamSpec(
        room=st.room_id, guide=((st.samus_x, st.samus_y), (x - 1, y + 88), (x - 1, y + 56), (x - 1, y)),
        chords=("-", "L", "R", "A", "R+A", "L+A", "U+A", "U+X", "U+A+X",
                "U+L+A+X", "U+R+A+X", "U+L+X", "U+R+X"),
        goal="door", goal_x=(x - 36, x + 34), goal_y=(max(0, y - 8), y + 72),
        width=140, tube=54, max_frames=240, jobs=jobs, rom_path=rom_path,
        max_damage=min(12, st.health - 1), watch=((ADDR_PROJECTILE_COUNT, 1),),
        max_drop=64, miss_cost=24, footing_quota=0.2,
    )
    eff_w = _budget_aware_beam_width(
        spec.width, jobs=jobs, n_chords=len(spec.chords),
        max_frames=spec.max_frames, chunk=spec.chunk, deadline=deadline,
    )
    if eff_w != spec.width:
        spec = beam.replace(spec, width=eff_w)
    hits = beam.beam_search(start, spec, keep=1, log=log, **_deadline_kwargs(beam.beam_search, deadline))
    if hits:
        for action in hits[0].actions:
            session.step(action, "ceiling_hatch")
        ok, _ = _wait_door_transition(session, st.room_id, deadline=deadline)
        if ok:
            return session.frame - frame
    _restore_snapshot(session, start, frame)
    return 0


def shinespark_landing_site_east_upper(
    session: Any,
    *,
    deadline: float | None = None,
    min_health: int = 95,
) -> int:
    """Charge Speed Booster along Landing Site's floor and diagonal-spark onto the n3 cliff."""
    from super_metroid.maprando import reactive_nav
    from super_metroid.routes.skills.shinespark import activate_shinespark, crouch_store

    st0 = _sync_session(session)
    if (
        int(st0.room_id) != _ROOM_LANDING_SITE
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or int(st0.health) < min_health
        or _deadline_exceeded(deadline)
    ):
        return 0
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return 0
    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    try:
        # 1. Stage at the east end of the open ground runway (x >= 1550, y >= 1160).
        if int(session.state.samus_x) < 1550 or int(session.state.samus_y) < 1150:
            if 1040 <= int(session.state.samus_x) <= 1560 and int(session.state.samus_y) >= 1040:
                _step_for(
                    session, 240, "RIGHT", "B", reason="landing_spark_stage_east",
                    stop=lambda: (
                        int(session.state.samus_x) >= 1555
                        and int(session.state.samus_y) >= 1160
                        and int(session.state.vertical_direction) == 0
                    )
                    or int(session.state.room_id) != _ROOM_LANDING_SITE
                    or int(session.state.health) < min_health
                    or _deadline_exceeded(deadline),
                )
            if int(session.state.samus_x) < 1540 or int(session.state.samus_y) < 1150:
                r_stage = reactive_nav.run_reactive_nav(
                    session, (1560, 1200), goal_kind="region", goal_radius_px=32.0,
                    max_frames=600, stall_frames=200, restore_on_fail=False,
                    capture_best_snapshot=False, deadline=deadline,
                )
                if not r_stage.reached or int(session.state.room_id) != _ROOM_LANDING_SITE:
                    _restore_snapshot(session, snap, frame0)
                    return 0
        # 2. Run LEFT+B across the flat floor under the Gunship until full Speed Booster past x <= 990.
        stored = False
        for _ in range(260):
            st = session.state
            if (
                _deadline_exceeded(deadline)
                or int(st.room_id) != _ROOM_LANDING_SITE
                or int(st.health) < min_health
                or int(st.samus_x) <= 840
            ):
                break
            if st.speed_boosting and int(st.vertical_direction) == 0 and int(st.samus_x) <= 990:
                res = crouch_store(session, max_frames=4)
                stored = bool(res.get("ok"))
                break
            _step(session, "LEFT", "B", reason="landing_spark_charge_left")
        if not stored or _deadline_exceeded(deadline):
            _restore_snapshot(session, snap, frame0)
            return 0
        # 3. Stand up, turn right, and launch diagonal up-right Shinespark ("RIGHT", "R") over the cliff.
        _step_for(session, 4, "UP", reason="landing_spark_stand")
        _step_for(session, 4, "RIGHT", reason="landing_spark_face_right")
        activate_shinespark(
            session, "RIGHT", "R", hold_frames=18, travel_budget=140, pre_stand_frames=0,
        )
        _step_for(
            session, 80, "RIGHT", "B", reason="landing_spark_land",
            stop=lambda: (
                int(session.state.samus_x) >= 1880
                and int(session.state.samus_y) <= 400
                and int(session.state.vertical_direction) == 0
            )
            or int(session.state.room_id) != _ROOM_LANDING_SITE
            or int(session.state.health) <= 0
            or _deadline_exceeded(deadline),
        )
        end = session.state
        if (
            int(end.room_id) == _ROOM_LANDING_SITE
            and int(end.health) > 0
            and int(end.samus_x) >= 1850
            and int(end.samus_y) <= 420
        ):
            return int(getattr(session, "frame", frame0)) - frame0
    except Exception:
        pass
    _restore_snapshot(session, snap, frame0)
    return 0


def shinespark_landing_site_west_upper(
    session: Any,
    *,
    deadline: float | None = None,
    min_health: int = 75,
) -> int:
    """Charge Speed Booster along Landing Site's floor and diagonal-spark onto the n1 west spire."""
    from super_metroid.maprando import reactive_nav
    from super_metroid.routes.skills.shinespark import activate_shinespark, crouch_store

    st0 = _sync_session(session)
    if (
        int(st0.room_id) != _ROOM_LANDING_SITE
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or int(st0.health) < min_health
        or _deadline_exceeded(deadline)
    ):
        return 0
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return 0
    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    try:
        # 1. Stage west of the Gunship runway (x <= 740, y >= 1150) so running RIGHT+B
        #    builds full Speed Booster by x ~= 1215..1295 with clear diagonal line to the west spire.
        if int(session.state.samus_x) > 740 or int(session.state.samus_y) < 1140:
            if int(session.state.samus_x) >= 1800 and int(session.state.samus_y) <= 500:
                # Entering from n3 (upper east): hop west over the x=1984 ridge and drop onto the floor.
                ridge_prev_x = int(session.state.samus_x)
                ridge_stuck = 0
                for _ in range(360):
                    st_r = session.state
                    if (
                        int(st_r.room_id) != _ROOM_LANDING_SITE
                        or int(st_r.health) < min_health
                        or _deadline_exceeded(deadline)
                        or (int(st_r.samus_x) <= 1560 and int(st_r.samus_y) >= 1150 and int(st_r.vertical_direction) == 0)
                    ):
                        break
                    ridge_stuck = ridge_stuck + 1 if int(st_r.samus_x) == ridge_prev_x else 0
                    ridge_prev_x = int(st_r.samus_x)
                    if (
                        (int(st_r.vertical_direction) == 0 and (ridge_stuck >= 2 or 1975 <= int(st_r.samus_x) <= 2030))
                        or (int(st_r.vertical_direction) == 1 and int(st_r.samus_x) >= 1950)
                    ):
                        _step(session, "LEFT", "B", "A", reason="landing_west_spark_ridge")
                    else:
                        _step(session, "LEFT", "B", reason="landing_west_spark_drop")
            if 740 < int(session.state.samus_x) <= 1580 and int(session.state.samus_y) >= 1040:
                _step_for(
                    session, 300, "LEFT", "B", reason="landing_west_spark_stage",
                    stop=lambda: (
                        int(session.state.samus_x) <= 730
                        and int(session.state.samus_y) >= 1160
                        and int(session.state.vertical_direction) == 0
                    )
                    or int(session.state.room_id) != _ROOM_LANDING_SITE
                    or int(session.state.health) < min_health
                    or _deadline_exceeded(deadline),
                )
            if int(session.state.samus_x) > 745 or int(session.state.samus_y) < 1140:
                r_stage = reactive_nav.run_reactive_nav(
                    session, (720, 1200), goal_kind="region", goal_radius_px=36.0,
                    max_frames=1600, stall_frames=360, restore_on_fail=False,
                    capture_best_snapshot=False, deadline=deadline,
                )
                if not r_stage.reached or int(session.state.room_id) != _ROOM_LANDING_SITE:
                    _restore_snapshot(session, snap, frame0)
                    return 0
            # Ensure Samus is grounded at x <= 725 (even if r_stage stopped at goal_radius edge x~755)
            # so running RIGHT+B always finishes charging Blue Speed by x ~= 1210 with clean spire clearance.
            if int(session.state.samus_x) > 725 and int(session.state.samus_y) >= 1140:
                _step_for(
                    session, 120, "LEFT", "B", reason="landing_west_spark_align",
                    stop=lambda: (
                        int(session.state.samus_x) <= 725
                        and int(session.state.vertical_direction) == 0
                    )
                    or int(session.state.room_id) != _ROOM_LANDING_SITE
                    or int(session.state.health) < min_health
                    or _deadline_exceeded(deadline),
                )
        # 2. Run RIGHT+B across the flat floor until full Speed Booster at x >= 1210.
        stored = False
        for _ in range(440):
            st = session.state
            if (
                _deadline_exceeded(deadline)
                or int(st.room_id) != _ROOM_LANDING_SITE
                or int(st.health) < min_health
                or int(st.samus_x) >= 1420
            ):
                break
            if st.speed_boosting and int(st.vertical_direction) == 0 and int(st.samus_x) >= 1210:
                res = crouch_store(session, max_frames=4)
                stored = bool(res.get("ok"))
                break
            _step(session, "RIGHT", "B", reason="landing_west_spark_charge")
        if not stored or _deadline_exceeded(deadline):
            _restore_snapshot(session, snap, frame0)
            return 0
        # 3. Stand up, turn left, and launch diagonal up-left Shinespark ("LEFT", "R") over the west bulge.
        _step_for(session, 4, "UP", reason="landing_west_spark_stand")
        _step_for(session, 4, "LEFT", reason="landing_west_spark_face_left")
        activate_shinespark(
            session, "LEFT", "R", hold_frames=18, travel_budget=160, pre_stand_frames=0,
        )
        _step_for(
            session, 140, "LEFT", "B", reason="landing_west_spark_land",
            stop=lambda: (
                int(session.state.samus_x) <= 610
                and int(session.state.samus_y) <= 650
                and int(session.state.vertical_direction) == 0
            )
            or int(session.state.room_id) != _ROOM_LANDING_SITE
            or int(session.state.health) <= 0
            or _deadline_exceeded(deadline),
        )
        end = session.state
        if (
            int(end.room_id) == _ROOM_LANDING_SITE
            and int(end.health) > 0
            and int(end.samus_x) <= 620
            and int(end.samus_y) <= 660
        ):
            return int(getattr(session, "frame", frame0)) - frame0
    except Exception:
        pass
    _restore_snapshot(session, snap, frame0)
    return 0


def run_waterway_speed_corridor(
    session: Any,
    *,
    deadline: float | None = None,
) -> int:
    """Clear runway enemies and Speed-Booster dash through Waterway Energy Tank Room's 0xB:0x0F walls."""
    st0 = _sync_session(session)
    if (
        int(st0.room_id) != _ROOM_WATERWAY_ETANK
        or not (int(st0.equipped_items) & ram.GRAVITY_MASK)
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or _deadline_exceeded(deadline)
    ):
        return 0
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return 0
    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    try:
        # 1. Drop off the eastern doorway ledge onto the floor (y >= 165).
        _step_for(
            session, 45, "LEFT", reason="waterway_drop",
            stop=lambda: (int(session.state.samus_y) >= 165 and int(session.state.vertical_direction) == 0)
            or int(session.state.room_id) != _ROOM_WATERWAY_ETANK
            or _deadline_exceeded(deadline),
        )
        # 2. Sweep left to x <= 960 clearing runway Puyos (avoid Ice-only freeze lock by using
        #    Missile when Ice is the only beam upgrade, otherwise Beam clears cleanly).
        eq_b = int(session.state.equipped_beams)
        ice_only = bool(eq_b & ram.ICE_BEAM_MASK) and not bool(
            eq_b & (ram.WAVE_BEAM_MASK | ram.SPAZER_BEAM_MASK | ram.PLASMA_BEAM_MASK)
        )
        if ice_only and int(session.state.missiles) >= 2:
            ensure_weapon_selected(session, WEAPON_MISSILE, max_frames=24)
        else:
            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=24)
        for tick in range(280):
            st = session.state
            if (
                int(st.samus_x) <= 960
                or int(st.room_id) != _ROOM_WATERWAY_ETANK
                or int(st.health) <= 0
                or _deadline_exceeded(deadline)
            ):
                break
            if (not ice_only or int(st.missiles) > 0) and tick % 6 < 2:
                _step(session, "LEFT", "B", "X", reason="waterway_clear_runway")
            else:
                _step(session, "LEFT", "B", reason="waterway_clear_runway")
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
        # 3. Return to the east wall (x >= 1725) for a full uninterrupted runway.
        _step_for(
            session, 280, "RIGHT", "B", reason="waterway_reset_wall",
            stop=lambda: int(session.state.samus_x) >= 1725
            or int(session.state.room_id) != _ROOM_WATERWAY_ETANK
            or int(session.state.health) <= 0
            or _deadline_exceeded(deadline),
        )
        # 4. Dash straight LEFT+B through every 0xB:0x0F speed-booster block wall.
        _step_for(
            session, 300, "LEFT", "B", reason="waterway_speed_dash",
            stop=lambda: int(session.state.samus_x) <= 185
            or int(session.state.room_id) != _ROOM_WATERWAY_ETANK
            or int(session.state.health) <= 0
            or _deadline_exceeded(deadline),
        )
        end = session.state
        if int(end.room_id) == _ROOM_WATERWAY_ETANK and int(end.health) > 0 and int(end.samus_x) <= 220:
            return int(getattr(session, "frame", frame0)) - frame0
    except Exception:
        pass
    _restore_snapshot(session, snap, frame0)
    return 0


def spark_up_runway(
    session: Any,
    *,
    store_x: tuple[int, int],
    top_y: int,
    deadline: float | None,
    live_mode: bool = False,
    min_health: int | None = None,
    steer_after: str | None = None,
) -> int:
    """Commit a vertical shinespark from a rightward Speed Booster runway."""
    from super_metroid.routes.skills.shinespark import activate_shinespark, crouch_store

    env = session.env
    st0 = session.state
    # Shinesparks stop draining at 29 main HP and never trigger Auto-Reserve.
    dy_px = max(0, int(st0.samus_y) - int(top_y))
    req_hp = (
        int(min_health)
        if min_health is not None
        else 29 + max(1, (dy_px + 15) // 14)
    )
    if int(st0.health) < req_hp:
        return 0
    travel_budget = max(54, int((dy_px + 15) // 10) + 45)
    entry_frame, room_id = int(session.frame), int(st0.room_id)
    entry = None if live_mode else env.em.get_state()
    for _ in range(240):
        st = session.state
        if _deadline_exceeded(deadline) or st.room_id != room_id or st.health <= 0 or st.samus_x > store_x[1]:
            break
        if st.speed_boosting and st.vertical_direction == 0 and st.samus_x >= store_x[0]:
            candidate = None if live_mode else env.em.get_state()
            candidate_frame = int(session.frame)
            if crouch_store(session, max_frames=4)["ok"]:
                activate_shinespark(
                    session, "UP", hold_frames=18, travel_budget=travel_budget
                )
                leave = session.state
                if leave.room_id == room_id and leave.health > 0 and leave.samus_y <= top_y:
                    if steer_after in ("LEFT", "RIGHT"):
                        # Steer off the broken speed-block shaft onto the adjacent upper
                        # ledge so Samus lands cleanly even without Space Jump.
                        for _ in range(28):
                            if _deadline_exceeded(deadline):
                                break
                            st_land = _step(session, steer_after, "B", reason="spark_ledge_land")
                            if st_land.room_id != room_id or st_land.health <= 0:
                                break
                            if st_land.vertical_direction == 0 and st_land.samus_y <= top_y + 48:
                                break
                    return int(session.frame) - entry_frame
            if live_mode:
                return 0
            assert candidate is not None
            _restore_snapshot(session, candidate, candidate_frame)
        _step(session, "RIGHT", "B", reason="spark_runway")
    if not live_mode and entry is not None:
        _restore_snapshot(session, entry, entry_frame)
    return 0


def spark_up_speed_ceiling(
    session: Any,
    target_px: tuple[int, int],
    caps: InventoryCaps,
    *,
    deadline: float | None = None,
    live_mode: bool = False,
) -> int:
    """General upward vertical Shinespark through intact ``0xB:0x84`` speed-booster ceiling blocks.

    Triggers when intact ``0xB:0x84`` tiles cap a vertical shaft above Samus's horizontal
    runway (e.g. Dachora Room ``0x9CB3`` ``n2 -> n3/n1``) and Samus has enough rightward
    runway and HP to store and spark cleanly through the ceiling.
    """
    if not caps.speed_booster or _deadline_exceeded(deadline):
        return 0
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return 0
    st = _sync_session(session)
    if int(target_px[1]) >= int(st.samus_y) - 120:
        return 0
    try:
        cd = ram.read_room_clipdata(env)
    except Exception:
        return 0
    if cd.clip.size == 0 or getattr(cd, "bts", None) is None:
        return 0
    sb_ys, sb_xs = np.where((cd.clip == 0xB) & (cd.bts == 0x84))
    if sb_ys.size < 2:
        return 0
    sx_t = int(st.samus_x) // 16
    sy_t = int(st.samus_y) // 16
    cand_mask = sb_ys <= sy_t - 6
    if not bool(np.any(cand_mask)):
        return 0
    ceil_y = int(np.max(sb_ys[cand_mask]))
    row_xs = np.sort(sb_xs[cand_mask & (sb_ys == ceil_y)])
    if row_xs.size < 2:
        return 0
    min_x, max_x = int(row_xs[0]), int(row_xs[-1])
    if min_x - sx_t < 18:
        return 0
    mid_x = (min_x + max_x) // 2
    # Confirm the vertical shaft below mid_x is open air from ceil_y + 1 down to sy_t.
    if np.any(np.isin(cd.clip[ceil_y + 1 : sy_t + 1, mid_x], (0x8, 0xA))):
        return 0
    store_lo = min_x * 16 + 6
    store_hi = max(store_lo + 16, max_x * 16 - 16)
    top_y = max(32, (ceil_y - 2) * 16)
    steer_after = "RIGHT" if int(target_px[0]) >= mid_x * 16 else "LEFT"
    return spark_up_runway(
        session,
        store_x=(store_lo, store_hi),
        top_y=top_y,
        deadline=deadline,
        live_mode=live_mode,
        steer_after=steer_after,
    )


def boosted_run_to(
    session: Any,
    target_x: int,
    *,
    short_charge: bool,
    cross_door: bool,
    deadline: float | None,
    live_mode: bool = False,
) -> int:
    """Commit a Speed Booster dash across a runway (restore-free when ``live_mode=True``)."""
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    env = session.env
    frame, room_id = int(session.frame), int(session.state.room_id)
    snapshot = None if live_mode else env.em.get_state()
    direction = "RIGHT" if target_x > session.state.samus_x else "LEFT"
    rightward = direction == "RIGHT"
    if live_mode:
        plans = (short_charge_plan(direction=direction, stutter=False),) if short_charge else ((),)
        runups: tuple[int, ...] = (0,)
    else:
        plans = (
            tuple(short_charge_plan(direction=direction, stutter=stutter) for stutter in (False, True))
            if short_charge else ((),)
        )
        runups = tuple(range(0, 23, 2))
    budget = 350 if cross_door else 155
    for runup in runups:
        for plan in plans:
            if _deadline_exceeded(deadline):
                return 0
            _step_for(session, runup, direction, reason="boosted_runup")
            for names in plan:
                _step(session, *names, reason="boosted_short_charge")
            for tick in range(budget):
                st = session.state
                if st.health <= 0 or _deadline_exceeded(deadline):
                    break
                if st.room_id != room_id or st.phase is ram.GameplayPhase.ROOM_TRANSITION:
                    if cross_door:
                        ok, _ = _wait_door_transition(session, room_id, deadline=deadline)
                        if ok:
                            return int(session.frame) - frame
                    break
                reached = st.samus_x >= target_x if rightward else st.samus_x <= target_x
                if not cross_door and reached and st.speed_boosting:
                    return int(session.frame) - frame
                # Avoid firing X mid-runway (Ice Beam freezes runway enemies into solid walls
                # that cancel Speed Booster!); only shoot once near the destination door.
                near_exit = abs(int(st.samus_x) - int(target_x)) <= 220
                keys = (direction, "B", "X") if (cross_door and near_exit and tick % 10 < 4) else (direction, "B")
                _step(session, *keys, reason="boosted_dash")
            if not live_mode and snapshot is not None:
                _restore_snapshot(session, snapshot, frame)
    return 0


def _chimney_blocks_lower_path(clip: np.ndarray, cx: int, cy: int, exit_dir: int, target_bx: int) -> bool:
    """Return True if a chimney's lower row hits a wall that its upper row clears."""
    w = clip.shape[1]
    nx = cx + exit_dir
    if not (0 <= nx < w):
        return False
    if int(clip[cy + 1, nx]) not in _PASSABLE_CAP_CLIPS:
        return True
    # Also accept a chimney whose lower corridor hits a wall before target_bx while
    # the upper exit corridor stays open past that wall (e.g. a 1-tile drop gap before a ledge).
    x = nx
    while 0 <= x < w and abs(x - cx) <= 6:
        if int(clip[cy - 1, x]) not in _PASSABLE_CAP_CLIPS:
            return False
        if int(clip[cy + 1, x]) not in _PASSABLE_CAP_CLIPS:
            return True
        if x == target_bx:
            return False
        x += exit_dir
    return False


def _find_pb_morph_chimney(
    clipdata: Any,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    *,
    exclude: set[tuple[int, int]] | frozenset[tuple[int, int]] = frozenset(),
) -> tuple[int, int, int] | None:
    """Locate a 1-tile-wide vertical morph chimney climbed with a Power Bomb boost.

    Returns ``(cx, cy, exit_dir)`` where ``(cx, cy)`` is the pinched 1-tile neck
    (``cx-1`` and ``cx+1`` solid, ``cy-1`` open with a horizontal exit toward
    ``exit_dir``, ``cy+1`` open above a solid floor at ``cy+2`` and blocked on
    the lower corridor toward ``exit_dir`` so climbing is actually required).
    """
    h, w = clipdata.height, clipdata.width
    if h < 5 or w < 4:
        return None
    sx, sy = int(start_px[0]), int(start_px[1])
    tx = int(target_px[0])
    target_bx = tx // 16
    best: tuple[float, int, int, int] | None = None
    for cy in range(1, h - 2):
        for cx in range(1, w - 1):
            if (cx, cy) in exclude:
                continue
            if int(clipdata.clip[cy, cx]) not in _PASSABLE_CAP_CLIPS:
                continue
            if int(clipdata.clip[cy, cx - 1]) != 0x8 or int(clipdata.clip[cy, cx + 1]) != 0x8:
                continue
            if int(clipdata.clip[cy - 1, cx]) not in _PASSABLE_CAP_CLIPS:
                continue
            if int(clipdata.clip[cy + 1, cx]) not in _PASSABLE_CAP_CLIPS:
                continue
            if int(clipdata.clip[cy + 2, cx]) in _PASSABLE_CAP_CLIPS:
                continue
            # Prefer a top exit pointing horizontally toward target_px where the
            # lower floor (cy + 1) hits a wall cleared by the upper row (cy - 1).
            pref_dirs = (1, -1) if tx >= cx * 16 + 8 else (-1, 1)
            exit_dir = next(
                (
                    d
                    for d in pref_dirs
                    if 0 <= cx + d < w
                    and int(clipdata.clip[cy - 1, cx + d]) in _PASSABLE_CAP_CLIPS
                    and _chimney_blocks_lower_path(clipdata.clip, cx, cy, d, target_bx)
                ),
                None,
            )
            if exit_dir is None:
                continue
            # Only pick chimneys roughly between start and target horizontally (or within 2 tiles).
            cpx = cx * 16 + 8
            if abs(tx - sx) > 32:
                if tx < sx and not (tx - 32 <= cpx <= sx + 32):
                    continue
                if tx > sx and not (sx - 32 <= cpx <= tx + 32):
                    continue
            cpy = (cy + 1) * 16 + 8
            dist = math.hypot(cpx - sx, cpy - sy)
            if (tx - cpx) * exit_dir < 0:
                dist += 160.0
            cand = (dist, cx, cy, exit_dir)
            if best is None or cand[0] < best[0]:
                best = cand
    return None if best is None else (best[1], best[2], best[3])


def climb_pb_morph_chimney(
    session: Any,
    neck_blk: tuple[int, int],
    exit_dir: int,
    *,
    max_frames: int = 700,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Approach a 1-tile morph chimney, drop 1 Power Bomb, and ride the lift out the top."""
    from super_metroid.maprando import reactive_nav

    st = session.state
    use_spring_ball = bool(int(st.equipped_items) & ram.SPRING_BALL_MASK)
    use_regular_bombs = (not use_spring_ball) and bool(int(st.equipped_items) & ram.BOMBS_MASK)
    if not (bool(st.morph_ball) and (use_spring_ball or use_regular_bombs or int(st.power_bombs) >= 1)):
        return False, 0, "missing_morph_or_pb"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    cx, cy = int(neck_blk[0]), int(neck_blk[1])
    edir = 1 if exit_dir >= 0 else -1
    push = "RIGHT" if edir > 0 else "LEFT"
    floor_px = (cx * 16 + 8, (cy + 1) * 16 + 11)
    top_y = (cy - 1) * 16 + 12
    exit_x = (cx + edir) * 16 + 8
    start_room = int(st.room_id)
    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        cur = session.state
        return (
            _deadline_exceeded(deadline)
            or int(cur.health) <= 0
            or bool(getattr(cur, "dead", False))
            or int(cur.room_id) != start_room
        )

    try:
        # 1. Navigate to the floor beneath the chimney column.
        r_app = reactive_nav.run_reactive_nav(
            session, floor_px, goal_kind="region", goal_radius_px=20.0,
            max_frames=min(480, max_frames), stall_frames=160, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if not r_app.reached or _aborted():
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "approach_failed"

        # 2. Morph, center under the chimney column, and select Power Bomb.
        ok_m, _ = _morph_down(session, max_frames=36)
        if not ok_m or _aborted():
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "morph_failed"
        for _ in range(48):
            if _aborted():
                break
            cur = session.state
            dx = floor_px[0] - int(cur.samus_x)
            if abs(dx) <= 3 and int(cur.vertical_direction) == 0 and int(cur.velocity_y) == 0:
                break
            if abs(dx) > 3:
                _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_pbc_center")
            else:
                _step(session, reason="skill_pbc_settle")
        # 3. Spring Ball jump, regular Bomb lift, or Power Bomb lift (waiting for active blast).
        if use_regular_bombs:
            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
            _step(session, "X", reason="skill_pbc_lay_bomb")
            _step(session, "X", reason="skill_pbc_lay_bomb2")
        elif not use_spring_ball:
            ok_sel, _ = ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=32)
            if not ok_sel or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return False, 0, "pb_select_failed"
            pb_before = int(session.state.power_bombs)
            laid = False
            for k in range(180):
                if _aborted():
                    break
                cur = session.state
                dx = floor_px[0] - int(cur.samus_x)
                if k % 10 == 0:
                    _step(session, "X", reason="skill_pbc_lay_pb")
                elif abs(dx) > 2:
                    _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_pbc_recenter")
                else:
                    _step(session, reason="skill_pbc_pb_wait")
                if int(session.state.power_bombs) < pb_before:
                    laid = True
                    break
            if not laid or _aborted():
                _restore_snapshot(session, snapshot, frame)
                return False, 0, "pb_not_laid"

        for t in range(180):
            if _aborted():
                break
            cur = session.state
            if int(cur.samus_y) <= top_y:
                if (edir > 0 and int(cur.samus_x) >= exit_x) or (edir < 0 and int(cur.samus_x) <= exit_x):
                    used = max(0, int(getattr(session, "frame", frame)) - frame)
                    return True, used, "ok"
                _step(session, *((push, "A") if use_spring_ball else (push,)), reason="skill_pbc_exit")
            elif int(cur.samus_y) <= cy * 16 + 4:
                _step(session, *((push, "A") if use_spring_ball else (push,)), reason="skill_pbc_steer_top")
            else:
                dx = floor_px[0] - int(cur.samus_x)
                btns: list[str] = []
                if dx > 2:
                    btns.append("RIGHT")
                elif dx < -2:
                    btns.append("LEFT")
                if use_spring_ball and (int(cur.vertical_direction) != 0 or t % 4 < 2):
                    btns.append("A")
                elif use_regular_bombs and t in (64, 65, 118, 119):
                    btns.append("X")
                _step(session, *btns, reason="skill_pbc_wait_lift")
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return False, 0, "chimney_missed"


def _find_green_gate_switch(
    clipdata: Any,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    *,
    allow_wave_far_side: bool = False,
) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Locate a ceiling gate switch (``0xC/0x46..0x4B``) guarding a ``0xC/0x10`` wall.

    Returns ``((sw_x, sw_y), (gate_x, gate_y))`` when ``start_px`` and ``target_px`` lie on
    opposite sides of the gate and either ``start_px`` is on the switch side or
    ``allow_wave_far_side`` is True for a blue Wave-shootable switch (``0x46``/``0x47``).
    ``0x46``/``0x47`` open with free Beam; ``0x48..0x4B`` require a Super Missile.
    """
    bts = getattr(clipdata, "bts", None)
    if bts is None:
        return None
    h, w = clipdata.height, clipdata.width
    sx_px, tx_px = int(start_px[0]), int(target_px[0])
    for sy in range(h - 2):
        for sx in range(w):
            sbts = int(bts[sy, sx])
            if int(clipdata.clip[sy, sx]) != 0xC or sbts not in (0x46, 0x47, 0x48, 0x49, 0x4A, 0x4B):
                continue
            for gx in (sx - 1, sx + 1):
                if not (0 <= gx < w):
                    continue
                gy = sy + 1
                if int(clipdata.clip[gy, gx]) != 0xC or int(bts[gy, gx]) != 0x10:
                    continue
                gate_px = gx * 16 + 8
                sw_side = sx - gx
                # Same side: start is on switch side and target is across the gate.
                if (sx_px - gate_px) * sw_side >= 0 and (tx_px - gate_px) * sw_side < 0:
                    return (sx, sy), (gx, gy)
                # Far side with Wave Beam: blue switch (0x46/0x47) shootable through the gate.
                if (
                    allow_wave_far_side
                    and sbts in (0x46, 0x47)
                    and (sx_px - gate_px) * sw_side < 0
                    and (tx_px - gate_px) * sw_side > 0
                ):
                    return (sx, sy), (gx, gy)
    return None


def open_green_gate_switch(
    session: Any,
    switch_blk: tuple[int, int],
    gate_blk: tuple[int, int],
    *,
    max_frames: int = 720,
    deadline: float | None = None,
    live_mode: bool = False,
) -> tuple[bool, int, str]:
    """Approach a ceiling gate switch, aim ``UP`` (or 45° up with Wave from far side), and open it."""
    from super_metroid.maprando import reactive_nav

    st = session.state
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    sx, sy = int(switch_blk[0]), int(switch_blk[1])
    gx, gy = int(gate_blk[0]), int(gate_blk[1])
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"
    cd = ram.read_room_clipdata(env)
    sw_bts = int(cd.bts[sy, sx]) if getattr(cd, "bts", None) is not None else 0x4B
    use_beam = sw_bts in (0x46, 0x47)
    if not use_beam and int(st.super_missiles) < 1:
        return False, 0, "missing_super"
    sw_side = 1 if sx > gx else -1
    gate_px = gx * 16 + 8
    far_side_wave = use_beam and ((int(st.samus_x) - gate_px) * sw_side < 0)
    app_col = max(1, min(cd.width - 2, gx - sw_side * 2)) if far_side_wave else sx
    gy_bot = gy
    while gy_bot + 1 < cd.height and int(cd.clip[gy_bot + 1, gx]) == 0xC and (
        getattr(cd, "bts", None) is None or int(cd.bts[gy_bot + 1, gx]) == 0x10
    ):
        gy_bot += 1
    has_floor = False
    dx_sw_app = abs((sx * 16 + 8) - (app_col * 16 + 8))
    aerial_aim_y = (sy * 16 + 8) + 26 + int(0.75 * max(0, dx_sw_app - 14)) - 22
    floor_y = aerial_aim_y if far_side_wave else (sy + 3) * 16 + 11
    for fy in range(sy + 1, min(cd.height, sy + 10)):
        if int(cd.clip[fy, app_col]) not in _PASSABLE_CAP_CLIPS:
            floor_y = fy * 16 - 21
            has_floor = True
            break
    sw_px = (app_col * 16 + 8, floor_y)
    start_room = int(st.room_id)
    frame = int(getattr(session, "frame", 0))
    snapshot = None if live_mode else env.em.get_state()

    def _aborted() -> bool:
        cur = session.state
        return (
            _deadline_exceeded(deadline)
            or int(cur.health) <= 0
            or bool(getattr(cur, "dead", False))
            or int(cur.room_id) != start_room
        )

    def _fail(reason: str) -> tuple[bool, int, str]:
        if not live_mode and snapshot is not None:
            _restore_snapshot(session, snapshot, frame)
            return False, 0, reason
        return False, max(0, int(getattr(session, "frame", frame)) - frame), reason

    try:
        # 1. Navigate to the shooting position beneath (or 2 tiles in front of) the gate switch.
        r_app = reactive_nav.run_reactive_nav(
            session, sw_px, goal_kind="region",
            goal_radius_px=16.0 if (far_side_wave and not has_floor) else 24.0,
            max_frames=min(560, max_frames), stall_frames=200, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if not r_app.reached or _aborted():
            return _fail("approach_failed")
        # 2. Unmorph/center on the shooting column and wait until grounded (skip grounded
        #    settle on aerial far-side Wave gates where there is no floor below the gate).
        if has_floor or not far_side_wave:
            _stand_up(session, max_frames=24)
            for _ in range(40):
                if _aborted():
                    break
                cur = session.state
                dx = sw_px[0] - int(cur.samus_x)
                if abs(dx) <= 6 and int(cur.vertical_direction) == 0:
                    break
                if abs(dx) > 6:
                    _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_gate_center")
                else:
                    _step(session, reason="skill_gate_settle")
        # 3. Select Beam (0x46/0x47) or Super Missile (0x48..0x4B), aim, and fire.
        want_w = WEAPON_BEAM if use_beam else WEAPON_SUPER
        ok_sel, _ = ensure_weapon_selected(session, want_w, max_frames=32)
        if not ok_sel or _aborted():
            return _fail("super_select_failed")
        if far_side_wave:
            # Face the gate, aim 45° up with R shoulder, and fire Wave Beam through the gate.
            # Gate lifts bottom-to-top (~23f for bottom tile gy_bot, ~75f for top tile gy).
            face_btn = "RIGHT" if sw_side > 0 else "LEFT"
            want_fac = ram.FACING_RIGHT if sw_side > 0 else ram.FACING_LEFT
            for attempt in range(3):
                if _aborted():
                    break
                if attempt > 0:
                    if has_floor:
                        _step_for(session, 6, "R", "A", reason="skill_gate_wave_hop")
                    else:
                        r_re = reactive_nav.run_reactive_nav(
                            session, sw_px, goal_kind="region", goal_radius_px=20.0,
                            max_frames=200, stall_frames=100, restore_on_fail=False,
                            capture_best_snapshot=False, deadline=deadline,
                        )
                        if not r_re.reached or _aborted():
                            break
                for _ in range(6):
                    if _aborted() or int(session.state.facing) == want_fac:
                        break
                    _step(session, face_btn, reason="skill_gate_face")
                _step_for(session, 4 if has_floor else 2, face_btn, "R", reason="skill_gate_aim_diag")
                for _ in range(6):
                    if _aborted():
                        break
                    _step(session, face_btn, "R", "X", reason="skill_gate_wave_fire")
                    _step(session, face_btn, "R", reason="skill_gate_wave_gap")
                lifting = False
                for _ in range(36):
                    if _aborted():
                        break
                    c_bot = _read_cap_clip(session, (gx * 16 + 8, gy_bot * 16 + 8))
                    if c_bot in _PASSABLE_CAP_CLIPS:
                        lifting = True
                        break
                    _step(session, reason="skill_gate_wait")
                if lifting:
                    if not has_floor:
                        used = max(0, int(getattr(session, "frame", frame)) - frame)
                        return True, used, "ok"
                    for _ in range(64):
                        if _aborted():
                            break
                        c_gate = _read_cap_clip(session, (gx * 16 + 8, gy * 16 + 8))
                        if c_gate in _PASSABLE_CAP_CLIPS:
                            used = max(0, int(getattr(session, "frame", frame)) - frame)
                            return True, used, "ok"
                        _step(session, reason="skill_gate_wait_open")
                    used = max(0, int(getattr(session, "frame", frame)) - frame)
                    return True, used, "ok"
        else:
            s_before = int(session.state.super_missiles)
            _step_for(session, 4, "UP", reason="skill_gate_aim_up")
            for _ in range(6):
                if _aborted() or (not use_beam and int(session.state.super_missiles) < s_before):
                    break
                _step(session, "UP", "X", reason="skill_gate_fire")
                if not use_beam and int(session.state.super_missiles) < s_before:
                    break
                _step(session, "UP", reason="skill_gate_fire_gap")
            for _ in range(80):
                if _aborted():
                    break
                c_gate = _read_cap_clip(session, (gx * 16 + 8, gy * 16 + 8))
                if c_gate in _PASSABLE_CAP_CLIPS:
                    ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
                    used = max(0, int(getattr(session, "frame", frame)) - frame)
                    return True, used, "ok"
                _step(session, reason="skill_gate_wait")
    except (RuntimeError, TimeoutError):
        pass
    return _fail("gate_not_opened")


def cross_big_boy_room(
    session: Any,
    *,
    max_frames: int = 3600,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Cross ``Big Boy Room`` (``0xDCB1``) ``n2 -> n1`` through the Baby Metroid drain cutscene.

    Waits briefly at ``x <= 650`` when low-HP or while the Sidehopper (``0xED7F``) is being
    dragged through ``x=480..640`` so Samus never dies to Sidehopper contact before the Baby
    cutscene, waits patiently through the drain to ``1 HP``, hops over the ``x=437`` lip,
    and hands off at ``x <= 120`` to ``reactive_nav`` for the left door.
    """
    from super_metroid.maprando import reactive_nav

    st = session.state
    if int(st.room_id) != _ROOM_BIG_BOY or _deadline_exceeded(deadline):
        return False, 0, "wrong_room_or_deadline"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"
    snapshot, frame = env.em.get_state(), int(getattr(session, "frame", 0))
    need_sidehopper_wait = int(st.health) <= 30
    sidehopper_waited = 0
    try:
        prev_x, still_f = -1, 0
        for t in range(max_frames):
            if _deadline_exceeded(deadline):
                break
            cur = session.state
            if int(cur.room_id) != _ROOM_BIG_BOY:
                used = max(0, int(getattr(session, "frame", frame)) - frame)
                return True, used, "door_entered"
            if bool(getattr(cur, "dead", False)) or int(cur.health) <= 0:
                break
            cx = int(cur.samus_x)
            if need_sidehopper_wait and cx <= 650 and sidehopper_waited < 320:
                rbuf = _ram_bytes(session)
                hopper_clear = False
                if rbuf is not None:
                    hoppers = [
                        e for e in enemies_from_ram(rbuf)
                        if int(e.enemy_id) == 0xED7F and int(e.hp) > 0 and 440 <= int(e.x) <= 680
                    ]
                    if not hoppers and sidehopper_waited >= 120:
                        hopper_clear = True
                if not hopper_clear:
                    _step(session, reason="skill_big_boy_wait_hopper")
                    sidehopper_waited += 1
                    continue
            still_f = still_f + 1 if cx == prev_x else 0
            prev_x = cx
            if cx <= 120:
                r_out = reactive_nav.run_reactive_nav(
                    session, (8, 136), goal_kind="door", lock_color="blue",
                    max_frames=320, stall_frames=160, restore_on_fail=False,
                    capture_best_snapshot=False, deadline=deadline,
                )
                if r_out.reached or int(session.state.room_id) != _ROOM_BIG_BOY:
                    used = max(0, int(getattr(session, "frame", frame)) - frame)
                    return True, used, "ok"
                used = max(0, int(getattr(session, "frame", frame)) - frame)
                return True, used, "staged_left"
            hop = (cx < 480 or still_f >= 8) and (t % 20 < 4)
            _step(session, *(("LEFT", "A") if hop else ("LEFT",)), reason="skill_big_boy_cross")
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return False, 0, "big_boy_failed"


def _climb_red_tower_top_ceiling(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Break Red Tower's y=10 ceiling shot block and Space-Jump through from the y=38 ledge."""
    from super_metroid.maprando import reactive_nav
    from super_metroid.routes.controller_common import space_jump_want_a

    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = session.state
    if int(st0.room_id) != _ROOM_RED_TOWER or int(st0.samus_y) < 176:
        return False, 0, "not_below_ceiling"
    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        st_c = session.state
        return (
            _deadline_exceeded(deadline)
            or int(st_c.room_id) != _ROOM_RED_TOWER
            or int(st_c.health) <= 0
            or st_c.dead
        )

    def _ceiling_open() -> bool:
        cd_c = ram.read_room_clipdata(env)
        return cd_c.height > 10 and cd_c.width > 8 and int(cd_c.clip[10, 7]) == 0

    def _land_y38_ledge() -> bool:
        # Solid grapple/ledge platform sits at tile y=38 (x=80..111, standing y=587).
        for _ in range(180):
            if _aborted():
                return False
            st_c = session.state
            sx_c, sy_c = int(st_c.samus_x), int(st_c.samus_y)
            if int(st_c.vertical_direction) == 0 and 560 <= sy_c <= 608 and 76 <= sx_c <= 116:
                return True
            if sy_c > 612:
                break
            steer = "LEFT" if sx_c > 96 else ("RIGHT" if sx_c < 90 else None)
            _step(session, *((steer,) if steer else ()), reason="skill_rt_land_ledge")
        if _aborted():
            return False
        r_ledge = reactive_nav.run_reactive_nav(
            session, (96, 587), goal_kind="region", goal_radius_px=24.0,
            max_frames=480, stall_frames=140, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if not r_ledge.reached or _aborted():
            return False
        for _ in range(36):
            if _aborted():
                return False
            st_c = session.state
            if int(st_c.vertical_direction) == 0 and 560 <= int(st_c.samus_y) <= 608:
                return True
            steer = "LEFT" if int(st_c.samus_x) > 96 else ("RIGHT" if int(st_c.samus_x) < 88 else None)
            _step(session, *((steer,) if steer else ()), reason="skill_rt_settle_ledge")
        return int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 612

    def _launch_sj_from_y38() -> None:
        # Step slightly away from the right edge so the launch run starts on solid footing.
        for _ in range(12):
            if _aborted() or int(session.state.samus_x) <= 98:
                break
            _step(session, "LEFT", reason="skill_rt_align_ledge")
        for _ in range(8):
            if _aborted():
                break
            _step(session, "RIGHT", "B", reason="skill_rt_run")
            if int(session.state.movement_type) == 1:
                break
        _step(session, "RIGHT", "B", "A", reason="skill_rt_launch")

    try:
        # 1. If already above y=10, return immediately.
        if int(session.state.samus_y) <= 156:
            used = max(0, int(getattr(session, "frame", frame0)) - frame0)
            return True, used, "ok"

        # 2. Break the 2x1 shot block at (7, 10) unless already open.
        broke = _ceiling_open()
        if not broke:
            if int(session.state.samus_y) > 280:
                r1 = reactive_nav.run_reactive_nav(
                    session, (128, 208), goal_kind="region", goal_radius_px=44.0,
                    max_frames=2200, stall_frames=450, restore_on_fail=False,
                    capture_best_snapshot=False, deadline=deadline,
                )
                if _aborted():
                    _restore_snapshot(session, snap, frame0)
                    return False, 0, "climb_below_failed"
                if int(session.state.samus_y) <= 156:
                    used = max(0, int(getattr(session, "frame", frame0)) - frame0)
                    return True, used, "ok"
                if not r1.reached and int(session.state.samus_y) > 640:
                    _restore_snapshot(session, snap, frame0)
                    return False, 0, "climb_below_failed"

            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
            for _attempt in range(2):
                if _aborted() or _ceiling_open():
                    broke = _ceiling_open()
                    break
                # Hover/Space-Jump into alignment directly under x=7..8 (px 112..143) at y<=245.
                st_c = session.state
                if int(st_c.samus_y) > 255 or not (120 <= int(st_c.samus_x) <= 136):
                    if int(st_c.samus_y) > 380:
                        if not _land_y38_ledge():
                            break
                        _launch_sj_from_y38()
                    prev_a = False
                    for _ in range(240):
                        if _aborted():
                            break
                        st_c = session.state
                        sx_c, sy_c = int(st_c.samus_x), int(st_c.samus_y)
                        if sy_c <= 245 and 120 <= sx_c <= 136:
                            break
                        if sy_c > 560 and int(st_c.vertical_direction) == 0:
                            break
                        want_a = space_jump_want_a(st_c, prev_a, fall_speed=1, cut_vy=1)
                        btns = ["A"] if want_a else []
                        if sx_c < 126:
                            btns.append("RIGHT")
                        elif sx_c > 130:
                            btns.append("LEFT")
                        _step(session, *btns, reason="skill_rt_align_c10")
                        prev_a = want_a
                # Break spin and fire straight UP into (7, 10) while centered under px 122..134.
                for f in range(44):
                    if _aborted():
                        break
                    if _ceiling_open():
                        broke = True
                        break
                    st_c = session.state
                    if int(st_c.samus_y) > 380:
                        break
                    steer = "RIGHT" if int(st_c.samus_x) < 124 else ("LEFT" if int(st_c.samus_x) > 132 else None)
                    btns = ["UP", "X"] if f % 4 < 2 else ["UP"]
                    if steer:
                        btns.append(steer)
                    _step(session, *btns, reason="skill_rt_break_c10")
                if broke or _ceiling_open():
                    broke = True
                    break

        if not broke or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "ceiling_break_failed"

        # 3. Land cleanly on the solid left ledge at y=38 (x=80..112, standing y=587).
        if not _land_y38_ledge() or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "ledge_land_failed"

        # 4. Launch spin jump off the y=38 ledge and Space-Jump straight through the open hole.
        _launch_sj_from_y38()
        prev_a = True
        for _ in range(380):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_y) <= 148 and int(st_c.samus_x) >= 144:
                # Settle onto the top floor in front of n5.
                for _ in range(30):
                    if int(session.state.vertical_direction) == 0:
                        break
                    _step(session, "RIGHT", reason="skill_rt_settle_top")
                used = max(0, int(getattr(session, "frame", frame0)) - frame0)
                return True, used, "ok"
            want_a = space_jump_want_a(st_c, prev_a, fall_speed=1, cut_vy=1)
            btns = ["A"] if want_a else []
            tx = 128 if int(st_c.samus_y) > 158 else 192
            if int(st_c.samus_x) < tx - 4:
                btns.append("RIGHT")
            elif int(st_c.samus_x) > tx + 4:
                btns.append("LEFT")
            _step(session, *btns, reason="skill_rt_sj_up")
            prev_a = want_a
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snap, frame0)
    return False, 0, "top_climb_timeout"


def _breach_overhead_bomb_ceiling(
    session: Any,
    target_px: tuple[int, int],
    caps: InventoryCaps,
    *,
    deadline: float | None = None,
) -> int:
    """Room-agnostic mid-air Space-Jump + morph + Bomb/PB breach for open-shaft ``0xF`` ceilings.

    Triggers when an ascending goal lies above a horizontal ``0xF`` bomb-block ceiling that has
    no solid standing floor within 4 tiles underneath (e.g. Worst Room In The Game ``y=58..59``).
    Restores the pre-skill snapshot bit-exact on miss and returns frames used (0 on miss).
    """
    from super_metroid.routes.controller_common import space_jump_want_a

    env = getattr(session, "env", None)
    if (
        env is None
        or not hasattr(env, "em")
        or _deadline_exceeded(deadline)
        or not (caps.space_jump and caps.morph and (caps.bombs or caps.power_bombs))
    ):
        return 0
    st0 = _sync_session(session)
    if int(target_px[1]) >= int(st0.samus_y) - 120:
        return 0
    try:
        cd0 = ram.read_room_clipdata(env)
    except Exception:
        return 0
    if cd0.clip.size == 0 or cd0.width > 32:
        return 0

    sx_t, sy_t = int(st0.samus_x) // 16, int(st0.samus_y) // 16
    tgt_y_t = max(0, int(target_px[1]) // 16)
    ceil_row: int | None = None
    ceil_xs: list[int] = []
    # Find the lowest horizontal 0xF bomb-block barrier between target_y and Samus that has open
    # air underneath (cannot simply stand on a floor below it to lay a bomb).
    for by in range(min(cd0.height - 5, sy_t - 4), max(1, tgt_y_t + 1), -1):
        row = cd0.clip[by]
        xs = [int(x) for x in range(1, cd0.width - 1) if int(row[x]) == 0xF]
        if len(xs) < 2:
            continue
        x_lo, x_hi = min(xs), max(xs)
        # Ensure the barrier actually spans across Samus's shaft and has no standing floor directly below.
        if not (x_lo - 6 <= sx_t <= x_hi + 6):
            continue
        mid_x = int(round((x_lo + x_hi) * 0.5))
        below_solid = any(
            int(cd0.clip[min(cd0.height - 1, by + dy), mid_x]) in (0x8, 0xA, 0xB)
            for dy in (2, 3, 4)
        )
        if below_solid:
            continue
        ceil_row = by
        ceil_xs = xs
        break
    if ceil_row is None or not ceil_xs:
        return 0

    # Check if there is a 2nd 0xF layer directly above ceil_row (e.g. y=58..59).
    top_row = ceil_row - 1 if (ceil_row > 0 and bool(np.any(cd0.clip[ceil_row - 1] == 0xF))) else ceil_row
    x_min_c, x_max_c = min(ceil_xs), max(ceil_xs)
    center_x = int(round((x_min_c + x_max_c) * 0.5)) * 16 + 8
    ceil_y_px = ceil_row * 16
    clear_y_px = max(32, (top_row - 2) * 16)
    start_room = int(st0.room_id)
    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    hp_floor = max(25, int(st0.health) // 4) if int(st0.health) > 60 else max(1, int(st0.health) - 25)

    def _aborted() -> bool:
        st_c = session.state
        return (
            _deadline_exceeded(deadline)
            or int(st_c.room_id) != start_room
            or int(st_c.health) <= hp_floor
            or bool(getattr(st_c, "dead", False))
        )

    def _hole_open() -> int | None:
        cd_c = ram.read_room_clipdata(env)
        open_xs = [
            tx
            for tx in range(max(1, x_min_c), min(cd_c.width - 1, x_max_c + 1))
            if all(int(cd_c.clip[ry, tx]) == 0x0 for ry in range(top_row, ceil_row + 1))
        ]
        if not open_xs:
            return None
        return open_xs[len(open_xs) // 2] * 16 + 8

    def _sj_climb_to(tx: int, ty: int, max_f: int, *, want_item: int | None = None) -> bool:
        from super_metroid.maprando import reactive_nav

        if _is_low_state(session.state):
            _stand_up(session, max_frames=20)
        # If any solid platform/ceiling separates Samus from the open shaft below the 0xF row,
        # navigate into the open shaft first with reactive_nav so Space Jump has clear sky.
        st_l = session.state
        cd_l = ram.read_room_clipdata(env)
        cur_y_t = max(0, min(cd_l.height - 1, int(st_l.samus_y) // 16))
        cur_x_t = max(0, min(cd_l.width - 1, int(st_l.samus_x) // 16))
        tgt_y_t_l = max(0, min(cd_l.height - 1, ty // 16))
        blocked_above = any(
            int(cd_l.clip[ry, cur_x_t]) in (0x8, 0xA, 0xB)
            for ry in range(max(0, tgt_y_t_l + 1), cur_y_t)
        )
        if blocked_above or abs(int(st_l.samus_x) - tx) > 48:
            # Find the lowest unobstructed Y in the center column below the ceiling to stage on.
            stage_y = max(ty + 48, min(int(st_l.samus_y) - 64, ceil_y_px + 280))
            for ry in range(min(cd_l.height - 2, cur_y_t), max(0, tgt_y_t_l + 2), -1):
                if int(cd_l.clip[ry, max(0, min(cd_l.width - 1, tx // 16))]) in (0x8, 0xA, 0xB):
                    stage_y = max(ty + 32, (ry - 2) * 16)
                    break
            reactive_nav.run_reactive_nav(
                session, (tx, stage_y), goal_kind="region", goal_radius_px=44.0,
                max_frames=360, stall_frames=120, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if _aborted():
                return False
            if int(session.state.samus_y) <= ty:
                return True
        # Launch a full spin jump if grounded (hold B+A long enough to enter spin-jump rise).
        st_l = session.state
        if int(st_l.vertical_direction) == 0:
            dir_b = "RIGHT" if int(st_l.samus_x) < tx else "LEFT"
            for _ in range(8):
                if _aborted():
                    return False
                _step(session, dir_b, "B", reason="skill_obc_run")
                if int(session.state.movement_type) == 1:
                    break
            _step_for(session, 10, dir_b, "B", "A", reason="skill_obc_launch")
        prev_a = True
        sel_cd = 0
        for _ in range(max_f):
            if _aborted():
                return False
            st_c = session.state
            if int(st_c.samus_y) <= ty:
                return True
            if int(st_c.vertical_direction) == 0:
                dir_b = "RIGHT" if int(st_c.samus_x) < tx else "LEFT"
                for _ in range(6):
                    if _aborted():
                        return False
                    _step(session, dir_b, "B", reason="skill_obc_rerun")
                    if int(session.state.movement_type) == 1:
                        break
                _step_for(session, 10, dir_b, "B", "A", reason="skill_obc_relaunch")
                prev_a = True
                continue
            if int(st_c.pose) not in (0x1B, 0x1C, 0x81, 0x82):
                steer_f = "RIGHT" if int(st_c.samus_x) < tx - 4 else ("LEFT" if int(st_c.samus_x) > tx + 4 else None)
                _step(session, *((steer_f,) if steer_f else ()), reason="skill_obc_fall")
                prev_a = False
                continue
            want_a = space_jump_want_a(st_c, prev_a, fall_speed=2, cut_vy=1)
            btns = ["A"] if want_a else []
            if int(st_c.samus_x) < tx - 6:
                btns.append("RIGHT")
            elif int(st_c.samus_x) > tx + 6:
                btns.append("LEFT")
            if want_item is not None and int(st_c.selected_item) != want_item and sel_cd == 0:
                btns.append("SELECT")
                sel_cd = 3
            elif sel_cd > 0:
                sel_cd -= 1
            _step(session, *btns, reason="skill_obc_sj")
            prev_a = want_a
        return int(session.state.samus_y) <= ty

    try:
        use_pb = bool(caps.power_bombs and int(st0.power_bombs) >= 1)
        # If multiple high-HP shaft enemies occupy the vertical shaft below the 0xF ceiling
        # and Samus lacks Screw Attack, soften them with staged Power Bombs before climbing.
        has_screw = bool(int(st0.equipped_items) & ram.SCREW_ATTACK_MASK)
        if use_pb and not has_screw and int(st0.power_bombs) >= 3:
            rb_init = _ram_bytes(session)
            shaft_threats = [
                e for e in (enemies_from_ram(rb_init) if rb_init is not None else ())
                if int(e.hp) >= 300 and ceil_y_px + 32 <= int(e.y) <= int(st0.samus_y)
            ]
            if len(shaft_threats) >= 2:
                # Stage cleanly onto the open-shaft floor below the ceiling, then clear threats.
                if _sj_climb_to(center_x, max(ceil_y_px + 220, int(st0.samus_y) - 120), max_f=220, want_item=WEAPON_POWER_BOMB):
                    if _morph_down(session, max_frames=36)[0]:
                        ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=24)
                        for _ in range(2):
                            if _aborted() or int(session.state.power_bombs) <= 2:
                                break
                            pb_pre = int(session.state.power_bombs)
                            for t in range(100):
                                if _aborted() or int(session.state.power_bombs) < pb_pre:
                                    break
                                _step(session, *(("X",) if t % 4 == 0 else ()), reason="skill_obc_clear_pb")
                            _step_for(session, 170, stop=_aborted, reason="skill_obc_clear_wait")
                        _stand_up(session, max_frames=24)
                    # Follow up with a mid-shaft PB so higher wall enemies don't knock Samus down.
                    if not _aborted() and int(session.state.power_bombs) >= 2:
                        mid_y = max(ceil_y_px + 120, (ceil_y_px + int(session.state.samus_y)) // 2)
                        if _sj_climb_to(center_x, mid_y, max_f=300, want_item=WEAPON_POWER_BOMB):
                            for _ in range(5):
                                if _aborted() or _is_morphed_state(session.state):
                                    break
                                _step_for(session, 2, "DOWN", reason="skill_obc_mid_morph")
                                _step_for(session, 2, reason="skill_obc_mid_mgap")
                            if _is_morphed_state(session.state):
                                pb_pre = int(session.state.power_bombs)
                                for t in range(30):
                                    if _aborted() or int(session.state.power_bombs) < pb_pre:
                                        break
                                    _step(session, *(("X",) if t % 3 == 0 else ()), reason="skill_obc_mid_pb")
                                _step_for(session, 170, stop=_aborted, reason="skill_obc_mid_wait")
                                _stand_up(session, max_frames=24)
        hole_x = _hole_open()
        for attempt_i in range(3):
            if hole_x is not None or _aborted():
                break
            # Climb right up underneath the lowest intact bomb row, selecting PB in mid-air.
            # Standing/spinning Samus hits a solid ceiling at ceil_y_px + ~40px, so +48 is reliably reachable.
            target_y_lay = ceil_y_px + 48 if attempt_i == 0 else (top_row * 16 + 48)
            if not _sj_climb_to(
                center_x, target_y_lay, max_f=380,
                want_item=WEAPON_POWER_BOMB if use_pb else WEAPON_BEAM,
            ):
                break
            # Mid-air morph (tap DOWN until morphed: spin -> aim-down -> crouch -> morph).
            for _ in range(5):
                if _aborted() or _is_morphed_state(session.state):
                    break
                _step_for(session, 2, "DOWN", reason="skill_obc_morph")
                _step_for(session, 2, reason="skill_obc_mgap")
            if not _is_morphed_state(session.state):
                break
            _step_for(session, 3, "X", reason="skill_obc_bomb")
            if not use_pb:
                # Lay a quick 2nd bomb 12f later to increase vertical blast reach.
                _step_for(session, 10, reason="skill_obc_bwait")
                _step_for(session, 3, "X", reason="skill_obc_bomb2")
            # Wait for the PB (~95f) or Bomb (~65f) blast while unmorphing & steering center.
            wait_f = 105 if use_pb else 75
            for wf in range(wait_f):
                if _aborted():
                    break
                hole_x = _hole_open()
                if hole_x is not None:
                    break
                if wf in (16, 24):
                    _step_for(session, 3, "UP", reason="skill_obc_unmorph")
                else:
                    st_c = session.state
                    steer = "RIGHT" if int(st_c.samus_x) < center_x - 8 else ("LEFT" if int(st_c.samus_x) > center_x + 8 else None)
                    _step(session, *((steer,) if steer else ()), reason="skill_obc_wait_blast")
            hole_x = _hole_open()
            if use_pb and hole_x is None and int(session.state.power_bombs) == 0 and caps.bombs:
                use_pb = False
                ensure_weapon_selected(session, WEAPON_BEAM, max_frames=24)

        if hole_x is None or _aborted():
            _restore_snapshot(session, snap, frame0)
            return 0

        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
        if _sj_climb_to(hole_x, clear_y_px, max_f=320) and not _aborted():
            return max(0, int(getattr(session, "frame", frame0)) - frame0)
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snap, frame0)
    return 0


def _cross_spring_ball_maze_pb(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Cross Lower Norfair Spring Ball Maze (0xB510) east via PB + rising mid-air morph.

    Works without Bombs and without Spring Ball (requires Morph + Power Bombs, using 2 PBs
    without Bombs or 1 PB when Bombs can clear the final ``(64, 10)`` block; skips PB #1
    if ``(45, 3)`` and ``(50, 3)`` are already cleared).
    """
    from super_metroid.maprando import reactive_nav
    from super_metroid.routes.controller_common import space_jump_want_a

    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = session.state
    if int(st0.room_id) != _ROOM_SPRING_BALL_MAZE or int(st0.samus_x) >= 1040:
        return False, 0, "not_west_of_maze"
    if not bool(st0.morph_ball):
        return False, 0, "no_morph"
    has_bombs = bool(int(st0.equipped_items) & ram.BOMBS_MASK)
    cd0 = ram.read_room_clipdata(env)
    need_pb1 = not (int(cd0.clip[3, 45]) == 0 and int(cd0.clip[3, 50]) == 0)
    need_pb2 = (not has_bombs) and (int(cd0.clip[10, 64]) != 0)
    req_pb = (1 if need_pb1 else 0) + (1 if need_pb2 else 0)
    if int(st0.power_bombs) < req_pb:
        return False, 0, "insufficient_pb"

    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        st_c = session.state
        return (
            _deadline_exceeded(deadline)
            or int(st_c.room_id) != _ROOM_SPRING_BALL_MAZE
            or int(st_c.health) <= 0
            or bool(getattr(st_c, "dead", False))
        )

    def _stand_upright(max_frames: int = 48) -> bool:
        for f in range(max_frames):
            if _aborted():
                return False
            st_c = session.state
            if not _is_low_state(st_c) and int(st_c.pose) not in (0x37, 0x38, 0x3D, 0x3E):
                return True
            _step(session, *(["UP"] if f % 3 < 2 else []), reason="skill_sbm_stand")
        return not _is_low_state(session.state)

    def _lay_pb_and_wait(check_fn: Any, max_wait: int = 130) -> bool:
        if not _morph_down(session, max_frames=40)[0] or _aborted():
            return False
        ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=32)
        pb0 = int(session.state.power_bombs)
        for t in range(32):
            if _aborted():
                return False
            if int(session.state.power_bombs) < pb0:
                break
            _step(session, *(["X"] if t % 3 == 0 else []), reason="skill_sbm_lay_pb")
        for _ in range(max_wait):
            if _aborted():
                return False
            if check_fn():
                return True
            _step(session, reason="skill_sbm_wait_pb")
        return bool(check_fn())

    def _jump_and_morph_right(
        stand_x_px: int,
        wall_col: int,
        gap_by: int,
        *,
        max_tries: int = 5,
        stand_y_max: int | None = None,
    ) -> bool:
        gap_y = gap_by * 16 + 8
        wall_hug_x = wall_col * 16 - 5
        has_sj = bool(int(session.state.equipped_items) & ram.SPACE_JUMP_MASK)
        for attempt in range(max_tries):
            if _aborted():
                return False
            # Roll left out of any side alcove (e.g. (45, 5)) before standing up.
            for _ in range(40):
                if _aborted():
                    return False
                if int(session.state.samus_x) <= stand_x_px + 12:
                    break
                _step(session, "LEFT", reason="skill_sbm_escape_pocket")
            _stand_upright()
            a_held = False
            still_frames = 0
            for _ in range(140):
                if _aborted():
                    return False
                st_c = session.state
                sx, sy = int(st_c.samus_x), int(st_c.samus_y)
                y_ok = (stand_y_max is None) or (sy <= stand_y_max)
                if (
                    int(st_c.vertical_direction) == 0
                    and int(st_c.velocity_y) == 0
                    and (stand_x_px - 3 <= sx <= stand_x_px + 3)
                    and y_ok
                    and not _is_low_state(st_c)
                ):
                    want_sj_here = has_sj and (sy - gap_y) > 74
                    if not want_sj_here and int(st_c.facing) != ram.FACING_RIGHT:
                        # Back up 2px left only if near the right lip so turning RIGHT never steps off;
                        # in a 1-tile shaft (sx == stand_x_px) tap RIGHT directly against the right wall.
                        _step(
                            session,
                            "LEFT" if sx >= stand_x_px + 2 else "RIGHT",
                            reason="skill_sbm_face_right",
                        )
                        still_frames = 0
                        a_held = False
                        continue
                    if int(st_c.movement_type) == 0 and not a_held:
                        still_frames += 1
                        if still_frames >= 2:
                            break
                    _step(session, reason="skill_sbm_settle_still")
                    a_held = False
                    continue
                still_frames = 0
                if _is_low_state(st_c):
                    _step(session, "UP", reason="skill_sbm_jmr_stand")
                    a_held = False
                elif not y_ok:
                    steer = "RIGHT" if sx < stand_x_px - 2 else ("LEFT" if sx > stand_x_px + 2 else None)
                    if int(st_c.vertical_direction) == 0:
                        btns_h = ([steer] if steer else []) if a_held else ([steer, "A"] if steer else ["A"])
                        _step(session, *btns_h, reason="skill_sbm_jmr_hop")
                        a_held = not a_held
                    elif int(st_c.vertical_direction) == 1:
                        _step(session, *([steer, "A"] if steer else ["A"]), reason="skill_sbm_jmr_hop_r")
                        a_held = True
                    else:
                        _step(session, *([steer] if steer else []), reason="skill_sbm_jmr_hop_f")
                        a_held = False
                elif sx < stand_x_px - 2:
                    _step(session, "RIGHT", reason="skill_sbm_jmr_align_r")
                    a_held = False
                elif sx > stand_x_px + 2:
                    _step(session, "LEFT", reason="skill_sbm_jmr_align_l")
                    a_held = False
                else:
                    _step(session, reason="skill_sbm_jmr_settle")
                    a_held = False

            trigger_off = (28, 24, 32, 20, 36)[attempt % 5]
            trigger_y = gap_y + trigger_off
            morph_t = 0
            need_sj = has_sj and (int(session.state.samus_y) - gap_y) > 74
            if need_sj:
                _step(session, "LEFT", "B", reason="skill_sbm_sj_l")
                _step(session, "RIGHT", "B", "A", reason="skill_sbm_sj_launch")
                prev_a = True
                for _ in range(160):
                    if _aborted():
                        return False
                    st_c = session.state
                    if int(st_c.samus_y) <= trigger_y + 8 and int(st_c.vertical_direction) == 1:
                        break
                    want_a = space_jump_want_a(st_c, prev_a, fall_speed=1, cut_vy=1)
                    btns_s: list[str] = ["A"] if want_a else []
                    if int(st_c.samus_x) < stand_x_px - 3:
                        btns_s.append("RIGHT")
                    elif int(st_c.samus_x) > stand_x_px + 3:
                        btns_s.append("LEFT")
                    _step(session, *btns_s, reason="skill_sbm_sj_climb")
                    prev_a = want_a
                for _ in range(4):
                    if _aborted() or int(session.state.movement_type) != 3:
                        break
                    _step(session, "UP", "A", reason="skill_sbm_break_spin")
            else:
                _step(session, "A", reason="skill_sbm_jump0")
                for _ in range(55):
                    if _aborted():
                        return False
                    st_c = session.state
                    if int(st_c.samus_y) <= trigger_y and int(st_c.vertical_direction) == 1:
                        break
                    if int(st_c.vertical_direction) == 2 and int(st_c.samus_y) > gap_y + 12:
                        break
                    btns_r = ("A", "RIGHT") if int(st_c.samus_x) < wall_hug_x else ("A",)
                    _step(session, *btns_r, reason="skill_sbm_rise")

            for _ in range(60):
                if _aborted():
                    return False
                st_c = session.state
                sx, sy = int(st_c.samus_x), int(st_c.samus_y)
                if sx >= wall_col * 16 + 4 and (gap_by * 16 - 4) <= sy <= ((gap_by + 1) * 16 + 6):
                    return True
                if _is_morphed_state(st_c) or int(st_c.pose) in (0x37, 0x38):
                    btns_p: list[str] = []
                    if sy <= gap_y + 14 or int(st_c.vertical_direction) != 1:
                        btns_p.append("RIGHT")
                    if int(st_c.vertical_direction) == 1:
                        btns_p.append("A")
                    _step(session, *btns_p, reason="skill_sbm_push")
                else:
                    if morph_t % 2 == 0:
                        _step(session, "DOWN", "A", reason="skill_sbm_down")
                    else:
                        _step(session, "A", reason="skill_sbm_gap")
                    morph_t += 1
                if int(session.state.vertical_direction) == 0 and int(session.state.samus_y) > gap_y + 24:
                    break
        return False

    try:
        # 1. Bring Samus to the (43..44, 8) staging ledge on the west side of the maze.
        if int(session.state.samus_x) < 660 or int(session.state.samus_y) > 160:
            r_app = reactive_nav.run_reactive_nav(
                session, (704, 120), goal_kind="region", goal_radius_px=40.0,
                max_frames=1400, stall_frames=350, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if not r_app.reached or _aborted():
                _restore_snapshot(session, snap, frame0)
                return False, 0, "pb_approach_failed"

        # 2. Hop onto (44, 8) (x >= 708) and lay PB #1 to clear (45, 3) & (50, 3..9).
        if need_pb1:
            _stand_upright()
            a_held = False
            for _ in range(100):
                if _aborted():
                    break
                st_c = session.state
                if int(st_c.samus_x) >= 708 and int(st_c.vertical_direction) == 0:
                    break
                if int(st_c.samus_x) < 708:
                    if int(st_c.vertical_direction) == 0:
                        _step(session, *(["RIGHT"] if a_held else ["RIGHT", "A"]), reason="skill_sbm_to_44_8")
                        a_held = not a_held
                    elif int(st_c.vertical_direction) == 1:
                        _step(session, "RIGHT", "A", reason="skill_sbm_to_44_8_r")
                        a_held = True
                    else:
                        _step(session, "RIGHT", reason="skill_sbm_to_44_8_f")
                        a_held = False
                else:
                    _step(session, reason="skill_sbm_settle_44_8")
                    a_held = False
            ok_pb1 = _lay_pb_and_wait(
                lambda: (lambda cd: int(cd.clip[3, 45]) == 0 and int(cd.clip[3, 50]) == 0)(
                    ram.read_room_clipdata(env)
                ),
            )
            if not ok_pb1 or _aborted():
                _restore_snapshot(session, snap, frame0)
                return False, 0, "pb1_failed"

        # 3. Enter (45, 3) from the (43, 8) pedestal via rising mid-air morph.
        if not _jump_and_morph_right(701, 45, 3, stand_y_max=110) or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "enter_45_3_failed"

        # 4. Roll along y=3; if Samus drops down the opened x=50 chimney, climb col 50 -> (51, 3).
        for _ in range(180):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) // 16 >= 52 and int(st_c.samus_y) <= 80:
                break
            if int(st_c.samus_y) >= 150 and int(st_c.vertical_direction) == 0:
                break
            if int(st_c.samus_y) >= 80:
                cx50 = 50 * 16 + 8
                btns_50 = ["LEFT"] if int(st_c.samus_x) > cx50 + 2 else (["RIGHT"] if int(st_c.samus_x) < cx50 - 2 else [])
                _step(session, *btns_50, reason="skill_sbm_drop_col50")
            else:
                _step(session, "RIGHT", reason="skill_sbm_roll_y3")
        if _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "aborted_col50"
        if int(session.state.samus_y) >= 100 or int(session.state.samus_x) // 16 < 52:
            for _ in range(80):
                if _aborted():
                    break
                st_c = session.state
                if abs(int(st_c.samus_x) - (50 * 16 + 8)) <= 2 and int(st_c.vertical_direction) == 0:
                    break
                _step(session, "LEFT" if int(st_c.samus_x) > 50 * 16 + 8 else "RIGHT", reason="skill_sbm_center_50")
            if not _jump_and_morph_right(50 * 16 + 8, 51, 3) or _aborted():
                _restore_snapshot(session, snap, frame0)
                return False, 0, "col50_climb_failed"
            for _ in range(80):
                if _aborted() or int(session.state.samus_x) // 16 >= 52:
                    break
                _step(session, "RIGHT", reason="skill_sbm_roll_52")

        # 5. Drop col 52 hugging left, stand upright, and spin-hop across (53, 9) crumble onto (54, 9).
        for _ in range(120):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_y) >= 130 and int(st_c.vertical_direction) == 0:
                break
            btns_52 = ["LEFT"] if int(st_c.samus_x) > 52 * 16 + 8 else (["RIGHT"] if int(st_c.samus_x) < 52 * 16 + 5 else [])
            _step(session, *btns_52, reason="skill_sbm_drop_52")
        _stand_upright()
        for t in range(45):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) >= 54 * 16 + 4 and int(st_c.vertical_direction) == 0:
                break
            if t < 4:
                _step(session, "RIGHT", "B", reason="skill_sbm_spin53_run")
            elif t < 11:
                _step(session, "RIGHT", "B", "A", reason="skill_sbm_spin53_jump")
            else:
                _step(session, "RIGHT", "B", reason="skill_sbm_spin53_carry")
        if _aborted() or int(session.state.samus_y) >= 150:
            _restore_snapshot(session, snap, frame0)
            return False, 0, "col53_crumble_failed"

        # 6. Cross maze columns 54 -> 55(4), 56 -> 57(6) -> 58 -> 59(5) -> 60 -> 61(4).
        if not _jump_and_morph_right(54 * 16 + 8, 55, 4) or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "col54_failed"
        for _ in range(140):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) // 16 >= 58 and int(st_c.vertical_direction) == 0:
                break
            _step(session, "RIGHT", reason="skill_sbm_roll_56_58")
        if _aborted() or int(session.state.samus_x) // 16 < 58:
            _restore_snapshot(session, snap, frame0)
            return False, 0, "col56_drop_failed"
        if not _jump_and_morph_right(58 * 16 + 8, 59, 5) or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "col58_failed"
        for _ in range(120):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) // 16 >= 60 and int(st_c.samus_y) >= 130 and int(st_c.vertical_direction) == 0:
                break
            _step(session, "RIGHT" if int(st_c.samus_x) < 60 * 16 + 8 else "LEFT", reason="skill_sbm_drop_60")
        if not _jump_and_morph_right(60 * 16 + 8, 61, 4) or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "col60_failed"

        # 7. Drop through col 62 crumble blocks into y=10, roll to (63, 10), break (64, 10) C:00.
        for _ in range(180):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_y) // 16 == 10 and int(st_c.samus_x) >= 62 * 16 + 4:
                break
            cx = 62 * 16 + 8
            if int(st_c.samus_x) < cx - 2:
                _step(session, "RIGHT", reason="skill_sbm_to_62")
            elif int(st_c.samus_x) > cx + 2:
                _step(session, "LEFT", reason="skill_sbm_center_62")
            else:
                _step(session, reason="skill_sbm_crumble_62_pb")
        for _ in range(60):
            if _aborted() or int(session.state.samus_x) >= 63 * 16 + 6:
                break
            _step(session, "RIGHT", reason="skill_sbm_to_63_10")
        if int(ram.read_room_clipdata(env).clip[10, 64]) != 0:
            if has_bombs:
                ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
                for f in range(160):
                    if _aborted():
                        break
                    if int(ram.read_room_clipdata(env).clip[10, 64]) == 0:
                        break
                    _step(session, *(() if f % 16 >= 2 else ("X",)), reason="skill_sbm_bomb_c00_pb")
            else:
                _lay_pb_and_wait(lambda: int(ram.read_room_clipdata(env).clip[10, 64]) == 0)
        if _aborted() or int(ram.read_room_clipdata(env).clip[10, 64]) != 0:
            _restore_snapshot(session, snap, frame0)
            return False, 0, "pb2_failed"

        # 8. Roll out into the open east n2 shaft (bx >= 66), stand upright, restore Beam.
        for _ in range(120):
            if _aborted() or int(session.state.samus_x) // 16 >= 66:
                break
            _step(session, "RIGHT", reason="skill_sbm_exit_66")
        if _aborted() or int(session.state.samus_x) // 16 < 65:
            _restore_snapshot(session, snap, frame0)
            return False, 0, "exit_66_failed"
        _stand_upright()
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
        used = max(0, int(getattr(session, "frame", frame0)) - frame0)
        return True, used, "ok_pb"
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snap, frame0)
    return False, 0, "pb_maze_timeout"


def _cross_spring_ball_maze(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Cross Lower Norfair Spring Ball Maze (0xB510) east into the n2 shaft.

    Uses EBT + p=26 IBJ when regular Bombs are equipped, and automatically uses/falls back
    to PB + rising mid-air morph (``_cross_spring_ball_maze_pb``) when Bombs are absent or
    EBT fails and Power Bombs are available.
    """
    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = session.state
    if int(st0.room_id) != _ROOM_SPRING_BALL_MAZE or int(st0.samus_x) >= 1040:
        return False, 0, "not_west_of_maze"
    has_bombs = bool(int(st0.equipped_items) & ram.BOMBS_MASK)
    if not has_bombs:
        return _cross_spring_ball_maze_pb(session, deadline=deadline)
    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        st_c = session.state
        return (
            _deadline_exceeded(deadline)
            or int(st_c.room_id) != _ROOM_SPRING_BALL_MAZE
            or int(st_c.health) <= 0
            or st_c.dead
        )

    try:
        # 1. Enter the elevated 1-tile bomb tunnel at (45, 3).
        ok_ebt, _used_ebt, det_ebt = enter_elevated_bomb_tunnel(
            session, (45, 3), 1, deadline=deadline,
        )
        if not ok_ebt or _aborted():
            _restore_snapshot(session, snap, frame0)
            if not _aborted() and int(session.state.power_bombs) >= 1:
                ok_pb, used_pb, det_pb = _cross_spring_ball_maze_pb(session, deadline=deadline)
                if ok_pb:
                    return True, used_pb, det_pb
            return False, 0, f"ebt_failed:{det_ebt}"

        # 2. Roll to x=49, bomb (50, 3) F06, and enter the maze chamber at x>=50.
        entered_maze = False
        for f in range(220):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) >= 50 * 16 + 4:
                entered_maze = True
                break
            cd = ram.read_room_clipdata(env)
            if int(cd.clip[3, 50]) == 0:
                _step(session, "RIGHT", reason="skill_sbm_roll_in")
            elif int(st_c.samus_x) < 49 * 16 + 4:
                _step(session, "RIGHT", reason="skill_sbm_to_f06")
            elif int(st_c.samus_x) > 49 * 16 + 12:
                _step(session, "LEFT", reason="skill_sbm_align_f06")
            else:
                _step(session, *(() if f % 20 >= 2 else ("X",)), reason="skill_sbm_bomb_f06")
        if not entered_maze or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "f06_failed"

        # 3. Traverse columns 52..62 using exact NTSC p=26 IBJ across each wall gap,
        # drop through (62, 9) B04 crumble into y=10, and bomb (64, 10) C00 to exit.
        cd = ram.read_room_clipdata(env)
        ibj_t = 0
        last_col = -1
        for f in range(2000):
            if _aborted():
                break
            st_c = session.state
            bx, by = int(st_c.samus_x) // 16, int(st_c.samus_y) // 16
            if bx >= 65:
                _stand_up(session, max_frames=24)
                used = max(0, int(getattr(session, "frame", frame0)) - frame0)
                return True, used, "ok"
            if by == 10 and bx >= 58:
                cd_live = ram.read_room_clipdata(env)
                if int(cd_live.clip[10, 64]) == 0:
                    _step(session, "RIGHT", reason="skill_sbm_exit_roll")
                elif int(st_c.samus_x) < 63 * 16 + 6:
                    _step(session, "RIGHT", reason="skill_sbm_to_c00")
                else:
                    _step(session, *(() if f % 16 >= 2 else ("X",)), reason="skill_sbm_bomb_c00")
                continue
            if bx == 62:
                cx = 62 * 16 + 8
                steer = "RIGHT" if int(st_c.samus_x) < cx - 3 else ("LEFT" if int(st_c.samus_x) > cx + 3 else None)
                _step(session, *((steer,) if steer else ()), reason="skill_sbm_crumble_62")
                continue
            if by == 10 and bx <= 56:
                break
            if bx % 2 == 1:
                ibj_t = 0
                _step(session, "RIGHT", reason="skill_sbm_cross_wall")
                continue
            wall_col = bx + 1
            gaps = [gy for gy in range(3, 9) if wall_col < cd.width and int(cd.clip[gy, wall_col]) == 0]
            target_gy = max(gaps) if gaps else 4
            target_y = target_gy * 16 + 8
            if abs(int(st_c.samus_y) - target_y) <= 8:
                _step(session, "RIGHT", reason="skill_sbm_through_gap")
                ibj_t = 0
            elif int(st_c.samus_y) < target_y - 8:
                _step(session, "RIGHT", reason="skill_sbm_drop_gap")
                ibj_t = 0
            else:
                if bx != last_col:
                    last_col = bx
                    ibj_t = 0
                cx = bx * 16 + 8
                btns: list[str] = []
                if int(st_c.samus_x) < cx - 1:
                    btns.append("RIGHT")
                elif int(st_c.samus_x) > cx + 1:
                    btns.append("LEFT")
                if ibj_t % 26 == 0:
                    btns.append("X")
                ibj_t += 1
                _step(session, *btns, reason="skill_sbm_ibj")
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snap, frame0)
    return False, 0, "maze_timeout"


def _cross_botwoon_hallway_speed(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Cross Botwoon Hallway (0xD617) ``n1 -> n2`` via the lower ``y=11..13`` Speed Booster runway.

    Navigates into the ``x=16..47, y=11..13`` flat corridor, clears respawning shot blocks at
    ``x=25`` and ``x=36``, backs flush against ``(15, 11..13)``, and dashes ``RIGHT+B`` with
    Gravity + Speed Booster through both ``0xB:0x0F`` Speed Booster walls (``x=48`` & ``x=53``).
    """
    from super_metroid.maprando import reactive_nav

    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = session.state
    if int(st0.room_id) != _ROOM_BOTWOON_HALLWAY or int(st0.samus_x) >= 860:
        return False, 0, "not_west_of_speed_walls"
    if not (
        bool(int(st0.equipped_items) & ram.GRAVITY_MASK)
        and bool(int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
    ):
        return False, 0, "missing_gravity_or_speed"
    cd0 = ram.read_room_clipdata(env)
    if int(cd0.clip[13, 48]) != 0xB and int(cd0.clip[13, 53]) != 0xB:
        return False, 0, "already_open"

    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        st_c = session.state
        return (
            _deadline_exceeded(deadline)
            or int(st_c.room_id) != _ROOM_BOTWOON_HALLWAY
            or int(st_c.health) <= 0
            or bool(getattr(st_c, "dead", False))
        )

    try:
        # 1. Reach the lower y=11..13 runway via the open x=26..30 shaft.
        if int(session.state.samus_y) < 176 or int(session.state.samus_x) < 16 * 16:
            r1 = reactive_nav.run_reactive_nav(
                session, (28 * 16 + 8, 12 * 16 + 8), goal_kind="region", goal_radius_px=40.0,
                max_frames=1400, stall_frames=350, restore_on_fail=False,
                capture_best_snapshot=False, deadline=deadline,
            )
            if not r1.reached or _aborted():
                _restore_snapshot(session, snap, frame0)
                return False, 0, "runway_approach_failed"

        # 2. Clear the shot-block barriers at x=36 and x=25 and stage at the west end (x=16).
        r2 = reactive_nav.run_reactive_nav(
            session, (42 * 16 + 8, 13 * 16), goal_kind="region", goal_radius_px=40.0,
            max_frames=600, stall_frames=200, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if not r2.reached or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "clear_east_barrier_failed"
        r3 = reactive_nav.run_reactive_nav(
            session, (17 * 16 + 8, 13 * 16), goal_kind="region", goal_radius_px=32.0,
            max_frames=800, stall_frames=240, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if not r3.reached or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "stage_west_failed"

        # 3. Stand flush left against (15, 11..13), select Beam, and dash RIGHT+B through x=48 & x=53!
        _stand_up(session, max_frames=24)
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=16)
        for _ in range(45):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) <= 16 * 16 + 10 and int(st_c.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="skill_bw_back")
        for f in range(260):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) >= 55 * 16:
                used = max(0, int(getattr(session, "frame", frame0)) - frame0)
                return True, used, "ok"
            btns: list[str] = ["RIGHT", "B"]
            if not st_c.speed_boosting and int(st_c.samus_x) < 36 * 16 and f % 8 < 2:
                btns.append("X")
            _step(session, *btns, reason="skill_bw_speed_dash")
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snap, frame0)
    return False, 0, "botwoon_speed_failed"


def _cross_shaktool_room(
    session: Any,
    target_px: tuple[int, int],
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Cross Shaktool Room (0xD8C5) through the ``0xA:0x0F`` diggable sand wall in either direction.

    - Forward (``n1 -> n2``): walks calmly without Screw-Attacking Shaktool (``0xF07F``), blasts
      ``(15, 5..10) C:09`` with 1 PB, and waits safely left of the wall while Shaktool digs right.
    - Reverse (``n2 -> n1``): lets the bottom Yard (``0xDBBF``) dig the ``y=10`` morph tunnel
      right-to-left while Samus follows morphed and facing ``RIGHT`` (away from the Yard), then
      blasts ``(15, 5..10) C:09`` with 1 PB and exits into the west chamber.
    """
    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = session.state
    if int(st0.room_id) != _ROOM_SHAKTOOL or not bool(st0.morph_ball):
        return False, 0, "wrong_room_or_no_morph"
    cd0 = ram.read_room_clipdata(env)
    has_sand = any(
        int(cd0.clip[10, x]) == 0xA and int(cd0.bts[10, x]) == 0x0F
        for x in range(16, 52)
    )
    if not has_sand:
        return False, 0, "already_dug"
    need_pb = int(cd0.clip[10, 15]) != 0
    if need_pb and int(st0.power_bombs) < 1:
        return False, 0, "no_pb"

    going_left = int(target_px[0]) <= 200 and int(st0.samus_x) >= 820
    going_right = int(target_px[0]) >= 850 and int(st0.samus_x) <= 260
    if not (going_left or going_right):
        return False, 0, "not_at_shaktool_entry"

    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))

    def _aborted() -> bool:
        st_c = session.state
        return (
            _deadline_exceeded(deadline)
            or int(st_c.room_id) != _ROOM_SHAKTOOL
            or int(st_c.health) <= 0
            or bool(getattr(st_c, "dead", False))
        )

    def _lay_pb_clear_c09() -> bool:
        if int(ram.read_room_clipdata(env).clip[10, 15]) == 0:
            return True
        if not _is_morphed_state(session.state):
            if not _morph_down(session, max_frames=40)[0] or _aborted():
                return False
        ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=32)
        pb0 = int(session.state.power_bombs)
        for t in range(32):
            if _aborted():
                return False
            if int(session.state.power_bombs) < pb0:
                break
            _step(session, *(["X"] if t % 3 == 0 else []), reason="skill_shak_pb")
        for _ in range(135):
            if _aborted():
                return False
            if int(ram.read_room_clipdata(env).clip[10, 15]) == 0:
                return True
            _step(session, reason="skill_shak_pb_wait")
        return int(ram.read_room_clipdata(env).clip[10, 15]) == 0

    try:
        if going_left:
            def _bot_yard_xs() -> list[int]:
                rb = _ram_bytes(session)
                if rb is None:
                    return []
                return [
                    e.x
                    for e in enemies_from_ram(rb)
                    if e.enemy_id == 0xDBBF and e.hp > 0 and e.y >= 120
                ]

            # 1. Drop onto the east floor (x~955), face RIGHT, wait for bottom Yard to enter the sand.
            for _ in range(50):
                if _aborted():
                    break
                if int(session.state.samus_x) <= 955 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="skill_shak_rev_drop")
            for _ in range(12):
                if _aborted() or int(session.state.facing) == ram.FACING_RIGHT:
                    break
                _step(session, "RIGHT", reason="skill_shak_rev_face0")
            for _ in range(380):
                if _aborted():
                    break
                bys = _bot_yard_xs()
                if bys and min(bys) <= 820:
                    break
                _step(session, reason="skill_shak_rev_wait_yard")

            # 2. Walk flush to (53, 11) step, plain-hop (NO B/spin) onto (53, 10), morph & face RIGHT.
            for _ in range(180):
                if _aborted():
                    break
                st_c = session.state
                if int(st_c.samus_x) <= 858 and int(st_c.samus_y) <= 158 and int(st_c.vertical_direction) == 0:
                    break
                if int(st_c.samus_x) <= 876 and (int(st_c.samus_y) > 142 or int(st_c.samus_x) > 858):
                    if int(st_c.vertical_direction) == 0 and int(st_c.movement_type) in (0, 21):
                        _step(session, "A", reason="skill_shak_rev_j0")
                    elif int(st_c.vertical_direction) == 0:
                        _step(session, reason="skill_shak_rev_stop")
                    elif int(st_c.vertical_direction) == 1:
                        _step(session, "LEFT", "A", reason="skill_shak_rev_jrise")
                    else:
                        _step(session, "LEFT", reason="skill_shak_rev_jfall")
                else:
                    _step(session, "LEFT", reason="skill_shak_rev_walk")
            if _aborted() or not _morph_down(session, max_frames=40)[0]:
                _restore_snapshot(session, snap, frame0)
                return False, 0, "rev_stage_failed"
            for _ in range(12):
                if _aborted() or int(session.state.facing) == ram.FACING_RIGHT:
                    break
                _step(session, "RIGHT", reason="skill_shak_rev_face1")

            # 3. Follow the bottom Yard through the y=10 morph tunnel, always facing RIGHT while waiting!
            cleared = False
            max_f = 4400
            while not _aborted() and (int(getattr(session, "frame", frame0)) - frame0) < max_f:
                st_c = session.state
                cd_c = ram.read_room_clipdata(env)
                rem_cols = [
                    x for x in range(16, 52)
                    if int(cd_c.clip[10, x]) == 0xA and int(cd_c.bts[10, x]) == 0x0F
                ]
                if not rem_cols:
                    cleared = True
                    break
                wall_x = max(rem_cols) * 16 + 16
                bys = _bot_yard_xs()
                lead_x = min(bys) if bys else wall_x
                want_x = max(wall_x + 24, lead_x + 36)
                if int(st_c.samus_x) > want_x + 32:
                    for _ in range(36):
                        if (
                            _aborted()
                            or int(session.state.samus_x) <= want_x
                            or (int(getattr(session, "frame", frame0)) - frame0) >= max_f
                        ):
                            break
                        _step(session, "LEFT", reason="skill_shak_rev_roll")
                    for _ in range(8):
                        if _aborted() or int(session.state.facing) == ram.FACING_RIGHT:
                            break
                        _step(session, "RIGHT", reason="skill_shak_rev_face2")
                elif int(st_c.facing) != ram.FACING_RIGHT:
                    _step(session, "RIGHT", reason="skill_shak_rev_turn")
                else:
                    _step(session, reason="skill_shak_rev_wait")
            if not cleared or _aborted():
                _restore_snapshot(session, snap, frame0)
                return False, 0, "rev_dig_timeout"

            # 4. Roll to (16, 10), PB (15, 5..10) C:09, exit tunnel, stand upright, restore Beam.
            for _ in range(180):
                if _aborted() or int(session.state.samus_x) <= 17 * 16 + 4:
                    break
                _step(session, "LEFT", reason="skill_shak_rev_to_c09")
            if not _lay_pb_clear_c09() or _aborted():
                _restore_snapshot(session, snap, frame0)
                return False, 0, "rev_pb_failed"
            for _ in range(120):
                if _aborted() or int(session.state.samus_x) <= 13 * 16:
                    break
                _step(session, "LEFT", reason="skill_shak_rev_out")
            _stand_up(session, max_frames=40)
            ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
            used = max(0, int(getattr(session, "frame", frame0)) - frame0)
            return True, used, "ok_reverse"

        # Forward (n1 -> n2): walk calmly (no spin/Screw Attack), PB (15, 5..10), let Shaktool dig!
        for _ in range(220):
            if _aborted():
                break
            st_c = session.state
            if int(st_c.samus_x) >= 216 and int(st_c.vertical_direction) == 0:
                break
            _step(session, "RIGHT", reason="skill_shak_fwd_walk")
        if not _lay_pb_clear_c09() or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "fwd_pb_failed"
        _stand_up(session, max_frames=40)
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
        cleared_fwd = False
        while not _aborted() and (int(getattr(session, "frame", frame0)) - frame0) < 4200:
            st_c = session.state
            cd_c = ram.read_room_clipdata(env)
            rem_cols = [
                x for x in range(16, 52)
                if any(int(cd_c.clip[y, x]) == 0xA and int(cd_c.bts[y, x]) == 0x0F for y in (8, 9, 10))
            ]
            if not rem_cols:
                cleared_fwd = True
                break
            wall_x = min(rem_cols) * 16
            if int(st_c.samus_x) < wall_x - 42:
                _step(session, "RIGHT", reason="skill_shak_fwd_follow")
            elif int(st_c.samus_x) > wall_x - 24:
                _step(session, "LEFT", reason="skill_shak_fwd_back")
            else:
                _step(session, reason="skill_shak_fwd_wait")
        if not cleared_fwd or _aborted():
            _restore_snapshot(session, snap, frame0)
            return False, 0, "fwd_dig_timeout"
        used = max(0, int(getattr(session, "frame", frame0)) - frame0)
        return True, used, "ok_forward"
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snap, frame0)
    return False, 0, "shaktool_timeout"


def cross_mission_impossible_lower(
    session: Any,
    *,
    max_frames: int = 1200,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Cross ``Mission Impossible Room`` (``0x9E11``) ``n3 -> n2`` lower bomb/crumble tunnel & chimney.

    Lifts the left bomb-activated shutter (``0xD53F`` at ``(56, 400)``), bombs ``(2, 26) F04``,
    drops through ``(2, 27) B00`` and ``(2, 28) B04`` into the ``y=28`` morph tunnel, rolls to
    the ``x=25`` chimney, lifts/IBJs up to ``y=24``, and stages standing upright in front of ``n2``.
    """
    st0 = session.state
    if int(st0.room_id) != _ROOM_MISSION_IMPOSSIBLE or _deadline_exceeded(deadline):
        return False, 0, "wrong_room_or_deadline"
    has_bombs = bool(int(st0.equipped_items) & ram.BOMBS_MASK)
    has_pb = int(st0.power_bombs) > 0
    if not (bool(st0.morph_ball) and (has_bombs or has_pb)):
        return False, 0, "missing_morph_or_explosives"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"

    snapshot, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    use_pb = not has_bombs
    has_spring_ball = bool(int(st0.equipped_items) & ram.SPRING_BALL_MASK)

    def _aborted() -> bool:
        cur = session.state
        return (
            _deadline_exceeded(deadline)
            or int(cur.room_id) != _ROOM_MISSION_IMPOSSIBLE
            or int(cur.health) <= 0
            or bool(getattr(cur, "dead", False))
        )

    try:
        # 1. Walk/drop left from the n3 alcove to the shutter lip at x ~ 69, y ~ 395.
        for _ in range(120):
            if _aborted():
                break
            cur = session.state
            if int(cur.samus_y) >= 448:
                break
            if int(cur.samus_x) <= 72 and int(cur.samus_y) >= 385 and int(cur.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="skill_mi_approach_left")
        if _aborted():
            _restore_snapshot(session, snapshot, frame0)
            return False, 0, "aborted_approach"

        # 2. Morph and ensure Beam (for regular Bombs) or Power Bomb is selected.
        if int(session.state.samus_y) < 448:
            ok_m, _ = _morph_down(session, max_frames=36)
            if not ok_m or _aborted():
                _restore_snapshot(session, snapshot, frame0)
                return False, 0, "morph_failed"
        ensure_weapon_selected(session, WEAPON_POWER_BOMB if use_pb else WEAPON_BEAM, max_frames=32)

        # 3. Lift the left 0xD53F shutter, enter (3, 26), bomb (2, 26) F04, and drop through B00/B04 to y=28.
        dropped = int(session.state.samus_y) >= 448
        pb_cd = 0
        for f in range(460):
            if _aborted():
                break
            cur = session.state
            if int(cur.samus_y) >= 448:
                dropped = True
                break
            if pb_cd > 0:
                pb_cd -= 1
            cd = ram.read_room_clipdata(env)
            c26 = int(cd.clip[26, 2]) if (cd.height > 26 and cd.width > 2) else 0
            rbuf = _ram_bytes(session)
            e0_y = next(
                (e.y for e in (enemies_from_ram(rbuf) if rbuf is not None else ())
                 if e.enemy_id == _ENEMY_RISING_SHUTTER and e.x < 100 and e.y > 260),
                0,
            )
            if int(cur.samus_x) <= 60 and int(cur.samus_y) >= 416:
                if c26 in _PASSABLE_CAP_CLIPS:
                    _step(session, "LEFT", reason="skill_mi_roll_f04")
                elif use_pb:
                    if pb_cd == 0 and int(cur.power_bombs) > 0:
                        _step(session, "X", reason="skill_mi_pb_f04")
                        pb_cd = 150
                    else:
                        _step(session, reason="skill_mi_pb_f04_wait")
                else:
                    _step(session, *(("X",) if f % 20 < 2 else ()), reason="skill_mi_bomb_f04")
            elif e0_y == 0 or e0_y <= 386:
                _step(session, "LEFT", reason="skill_mi_under_shutter")
            elif use_pb:
                if pb_cd == 0 and int(cur.power_bombs) > 0:
                    _step(session, "LEFT", "X", reason="skill_mi_pb_shutter")
                    pb_cd = 150
                else:
                    _step(session, "LEFT", reason="skill_mi_pb_shutter_wait")
            else:
                _step(session, *(("LEFT", "X") if f % 22 < 2 else ("LEFT",)), reason="skill_mi_bomb_shutter")

        if not dropped or _aborted():
            _restore_snapshot(session, snapshot, frame0)
            return False, 0, "drop_failed"

        # 4. Roll right along y=28 to the x=25 chimney (px=408), climb to y=24, and stage standing at n2!
        ibj_t = 0
        rem_frames = max(400, max_frames - max(0, int(getattr(session, "frame", frame0)) - frame0))
        for f in range(rem_frames):
            if _aborted():
                break
            cur = session.state
            sx, sy = int(cur.samus_x), int(cur.samus_y)
            if sx >= 448 and sy <= 406 and not _is_low_state(cur) and int(cur.vertical_direction) == 0:
                ensure_weapon_selected(session, WEAPON_BEAM, max_frames=16)
                used = max(0, int(getattr(session, "frame", frame0)) - frame0)
                return True, used, "ok"
            if sx < 406 and sy >= 440:
                ibj_t = 0
                _step(session, "RIGHT", reason="skill_mi_tunnel_right")
            elif sy > 396 and sx < 424:
                dx = 408 - sx
                btns: list[str] = []
                if dx > 1:
                    btns.append("RIGHT")
                elif dx < -1:
                    btns.append("LEFT")
                if has_spring_ball:
                    if int(cur.vertical_direction) != 0 or f % 4 < 2:
                        btns.append("A")
                elif use_pb:
                    if pb_cd > 0:
                        pb_cd -= 1
                    elif int(cur.power_bombs) > 0:
                        btns.append("X")
                        pb_cd = 150
                else:
                    if ibj_t % 26 == 0:
                        btns.append("X")
                    ibj_t += 1
                _step(session, *btns, reason="skill_mi_chimney_up")
            else:
                # At y <= 396 (row 24): roll past the 1-tile neck (x=26) into x >= 452, then stand!
                if sx < 452:
                    _step(session, "RIGHT", reason="skill_mi_exit_neck")
                elif _is_low_state(cur):
                    _step(session, *(("UP",) if f % 4 < 2 else ()), reason="skill_mi_unmorph_n2")
                else:
                    _step(session, reason="skill_mi_settle_n2")
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame0)
    return False, 0, "mission_impossible_failed"


def break_grapple_block_overhead(
    session: Any,
    target_px: tuple[int, int],
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Restore-free skill: shatter an overhead ``0xE`` (BTS ``0x01``/``0x02``) grapple block.

    Used in rooms like Pants Room (``0xD646``) where a breakable grapple block seals
    a vertical shaft above Samus. Moves onto the nearest grounded ledge within diagonal
    grapple range, selects Grapple Beam, fires diagonal-up ``R+X``/``L+X`` until the
    block breaks (``clip == 0`` or ``bts == 0``), and cancels back to Beam.
    """
    env = getattr(session, "env", None)
    if env is None:
        return False, 0, "no_env"
    st0 = session.state
    if not (int(st0.equipped_items) & ram.GRAPPLE_MASK):
        return False, 0, "no_grapple"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    cd = ram.read_room_clipdata(env)
    sy = int(st0.samus_y)
    if target_px[1] >= sy - 32:
        return False, 0, "not_ascending"
    # Find nearest unbroken overhead 0xE BTS 0x01/0x02 block between Samus and target_px.
    ys, xs = np.where((cd.clip == 0xE) & ((cd.bts == 0x01) | (cd.bts == 0x02)))
    if len(xs) == 0:
        return False, 0, "no_grapple_block"
    best: tuple[float, int, int] | None = None
    for gy, gx in zip(ys.tolist(), xs.tolist()):
        gpx, gpy = gx * 16 + 8, gy * 16 + 8
        if not (target_px[1] - 32 <= gpy < sy - 16):
            continue
        d = math.hypot(gpx - int(st0.samus_x), gpy - sy)
        if d <= 240.0 and (best is None or d < best[0]):
            best = (d, gx, gy)
    if best is None:
        return False, 0, "no_nearby_grapple_block"
    _d, gx, gy = best
    gpx, gpy = gx * 16 + 8, gy * 16 + 8

    # Stand on a grounded ledge ~48..76px left or right of the block (e.g. Pants Room n1/n3 ledges).
    sx0 = int(st0.samus_x)
    aim_dir = 1 if sx0 <= gpx else -1
    stand_x = gpx - aim_dir * 68
    stand_x = max(24, min(cd.width * 16 - 24, stand_x))

    # 1. Select Grapple Beam (slot 4) while walking into diagonal firing position.
    for f in range(45):
        if _deadline_exceeded(deadline) or int(session.state.room_id) != start_room or int(session.state.health) <= 0:
            break
        cur = session.state
        if int(cur.selected_item) == 4 and abs(int(cur.samus_x) - stand_x) <= 14 and int(cur.vertical_direction) == 0:
            break
        btns: list[str] = []
        if int(cur.samus_x) < stand_x - 8:
            btns.append("RIGHT")
        elif int(cur.samus_x) > stand_x + 8:
            btns.append("LEFT")
        if int(cur.selected_item) != 4 and f % 3 == 0:
            btns.append("SELECT")
        _step(session, *btns, reason="skill_grapple_stage")

    # 2. Face block and fire diagonal-up Grapple (R+X when facing right, L+X when facing left).
    cur = session.state
    aim_dir = 1 if int(cur.samus_x) <= gpx else -1
    want_face = ram.FACING_RIGHT if aim_dir > 0 else ram.FACING_LEFT
    if int(cur.facing) != want_face:
        _step(session, "RIGHT" if aim_dir > 0 else "LEFT", reason="skill_grapple_face")
    diag_btn = "R" if aim_dir > 0 else "L"
    broke = False
    for _ in range(36):
        if _deadline_exceeded(deadline) or int(session.state.room_id) != start_room or int(session.state.health) <= 0:
            break
        _step(session, diag_btn, "X", reason="skill_grapple_fire")
        cd_now = ram.read_room_clipdata(env)
        if int(cd_now.clip[gy, gx]) == 0 or int(cd_now.bts[gy, gx]) == 0:
            broke = True
            break
    # Release Grapple & cancel back to Beam (Y).
    for _ in range(6):
        if int(session.state.room_id) != start_room or int(session.state.selected_item) == 0:
            break
        _step(session, "Y", reason="skill_grapple_cancel")
    used = max(0, int(getattr(session, "frame", f0)) - f0)
    return broke, used, ("ok" if broke else "grapple_block_unbroken")


def _point_to_segment_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-6:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _find_corridor_blocker_enemy(
    session: Any,
    legs: Sequence[Any],
    target_px: tuple[int, int],
) -> tuple[int, int] | None:
    """Locate a live stationary corridor-blocking enemy (Fune/Namihe) lying on ``legs``."""
    ram_buf = _ram_bytes(session)
    if ram_buf is None or not legs:
        return None
    st = session.state
    sx, sy = int(st.samus_x), int(st.samus_y)
    tx, ty = int(target_px[0]), int(target_px[1])
    blockers = [
        e for e in enemies_from_ram(ram_buf)
        if int(e.enemy_id) in _CORRIDOR_BLOCKER_ENEMY_IDS and int(e.hp) > 0
    ]
    if not blockers:
        return None
    best: tuple[float, int, int] | None = None
    for e in blockers:
        ex, ey = int(e.x), int(e.y)
        if math.hypot(ex - tx, ey - ty) <= 24.0:
            continue
        on_leg = False
        for leg in legs:
            pts = getattr(leg, "guide", ())
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                if _point_to_segment_dist(ex, ey, ax, ay, bx, by) <= 32.0:
                    on_leg = True
                    break
            if on_leg:
                break
        if not on_leg:
            continue
        dist_start = math.hypot(ex - sx, ey - sy)
        if best is None or dist_start < best[0]:
            best = (dist_start, ex, ey)
    return None if best is None else (best[1], best[2])


def clear_corridor_blocker_enemy(
    session: Any,
    enemy_px: tuple[int, int],
    *,
    caps: InventoryCaps,
    max_frames: int = 720,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Approach and destroy a stationary corridor blocker (Fune/Namihe) with Supers or Power Bomb."""
    from super_metroid.maprando import reactive_nav

    st = session.state
    can_super = bool(caps.supers) and int(st.super_missiles) >= 2
    can_pb = bool(caps.morph) and bool(caps.power_bombs) and int(st.power_bombs) >= 1
    if not (can_super or can_pb) or _deadline_exceeded(deadline):
        return False, 0, "no_blocker_weapon"

    ex, ey = int(enemy_px[0]), int(enemy_px[1])
    start_room = int(st.room_id)
    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))

    def _blocker_alive() -> bool:
        buf = _ram_bytes(session)
        if buf is None:
            return False
        return any(
            int(e.enemy_id) in _CORRIDOR_BLOCKER_ENEMY_IDS
            and int(e.hp) > 0
            and math.hypot(int(e.x) - ex, int(e.y) - ey) <= 28.0
            for e in enemies_from_ram(buf)
        )

    def _aborted() -> bool:
        cur = session.state
        return (
            _deadline_exceeded(deadline)
            or int(cur.room_id) != start_room
            or int(cur.health) <= 0
            or bool(getattr(cur, "dead", False))
        )

    if not _blocker_alive():
        return True, 0, "already_clear"

    approach_x = (ex - 48) if int(st.samus_x) < ex else (ex + 48)
    approach_px = (max(16, approach_x), ey)
    try:
        r_app = reactive_nav.run_reactive_nav(
            session, approach_px, goal_kind="region", goal_radius_px=36.0,
            max_frames=min(max_frames, 480), stall_frames=160, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        if _aborted():
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "aborted"
        if not r_app.reached and math.hypot(int(session.state.samus_x) - ex, int(session.state.samus_y) - ey) > 96.0:
            _restore_snapshot(session, snapshot, frame)
            return False, 0, "approach_failed"

        if can_super and int(session.state.super_missiles) >= 2:
            _stand_up(session, max_frames=20)
            ok_sel, _ = ensure_weapon_selected(session, WEAPON_SUPER, max_frames=40)
            if ok_sel and not _aborted():
                face = "RIGHT" if ex >= int(session.state.samus_x) else "LEFT"
                for _shot in range(3):
                    if not _blocker_alive() or _aborted() or int(session.state.super_missiles) <= 0:
                        break
                    _step_for(session, 3, face, "X", stop=lambda: not _blocker_alive() or _aborted(), reason="skill_blocker_super")
                    _step_for(session, 24, face, stop=lambda: not _blocker_alive() or _aborted(), reason="skill_blocker_super_wait")
                ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
                if not _blocker_alive() and not _aborted():
                    used = max(0, int(getattr(session, "frame", frame)) - frame)
                    return True, used, "cleared_super"

        if can_pb and int(session.state.power_bombs) >= 1 and not _aborted():
            ok_sel, _ = ensure_weapon_selected(session, WEAPON_POWER_BOMB, max_frames=40)
            ok_m, _ = _morph_down(session, max_frames=36) if ok_sel else (False, 0)
            if ok_sel and ok_m and not _aborted():
                pb0 = int(session.state.power_bombs)
                for t in range(8):
                    if int(session.state.power_bombs) < pb0 or _aborted():
                        break
                    _step(session, *(() if t % 2 else ("X",)), reason="skill_blocker_pb")
                if int(session.state.power_bombs) < pb0:
                    for _ in range(150):
                        if not _blocker_alive() or _aborted():
                            break
                        _step(session, reason="skill_blocker_pb_wait")
                    ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
                    _stand_up(session, max_frames=24)
                    if not _blocker_alive() and not _aborted():
                        used = max(0, int(getattr(session, "frame", frame)) - frame)
                        return True, used, "cleared_pb"
    except (RuntimeError, TimeoutError):
        pass
    _restore_snapshot(session, snapshot, frame)
    return False, 0, "blocker_not_cleared"


def _needs_wrecked_ship_basement_climb(st: Any, target_px: tuple[int, int]) -> bool:
    spring_bombs = ram.SPRING_BALL_MASK | ram.BOMBS_MASK
    return (
        int(st.room_id) == _ROOM_WRECKED_SHIP_SHAFT
        and int(st.samus_y) >= 1760
        and target_px[1] < 1720
        and (int(st.equipped_items) & spring_bombs) == spring_bombs
    )


def climb_wrecked_ship_basement(session: Any, *, deadline: float | None = None) -> tuple[bool, int, str]:
    """Climb out of the Wrecked Ship Main Shaft basement hatch (vanilla shot-block maze).

    The way up leaves the shot-block pocket through a one-tile morph tunnel to the
    left, bombs out the 2x2 block above its end, and shoots the last block overhead.
    """
    snapshot, frame = session.env.em.get_state(), int(getattr(session, "frame", 0))

    def _fail(detail: str) -> tuple[bool, int, str]:
        _restore_snapshot(session, snapshot, frame)
        return False, 0, detail

    def _at(x0: int, x1: int, y0: int, y1: int) -> bool:
        st = _sync_session(session)
        return x0 <= int(st.samus_x) <= x1 and y0 <= int(st.samus_y) <= y1

    if not _at(1180, 1216, 1764, 1792):
        from super_metroid.maprando import reactive_nav

        reactive_nav.run_reactive_nav(
            session, (1189, 1776), goal_kind="region", goal_radius_px=14.0, max_frames=900,
            stall_frames=240, restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
        )
    if _deadline_exceeded(deadline) or not _at(1180, 1216, 1748, 1792):
        return _fail("no_ledge")
    _step_for(session, 20, reason="skill_ws_basement")
    if not _morph_down(session, max_frames=36)[0]:
        return _fail("no_morph")
    _step_for(session, 20, reason="skill_ws_basement")
    _step_for(session, 22, "LEFT", "A", reason="skill_ws_basement_tunnel")
    _step_for(session, 36, "LEFT", reason="skill_ws_basement_tunnel")
    if not _at(1100, 1120, 1744, 1762):
        return _fail("missed_tunnel")
    for hold_left in (24, 0):
        _step_for(session, 3, "X", reason="skill_ws_basement_bomb")
        _step_for(session, 70, reason="skill_ws_basement_bomb")
        if hold_left:
            _step_for(session, hold_left, "LEFT", reason="skill_ws_basement_tunnel")
            _step_for(session, 4, reason="skill_ws_basement_tunnel")
    for buttons_held, count in (
        (("LEFT",), 4), ((), 6), (("UP",), 4), ((), 8), (("UP",), 4), ((), 20),
        (("UP",), 4), (("UP", "X"), 4), (("UP",), 30), ((), 6),
        (("A",), 30), (("A", "RIGHT"), 40), ((), 20),
    ):
        _step_for(session, count, *buttons_held, reason="skill_ws_basement_climb")
    st = _sync_session(session)
    if int(st.room_id) != _ROOM_WRECKED_SHIP_SHAFT or int(st.samus_y) > 1700 or int(st.health) <= 0:
        return _fail("climb_failed")
    return True, int(getattr(session, "frame", frame)) - frame, "climbed"


def _find_chozo_statue_hand_tile(session: Any) -> tuple[int, int] | None:
    """Locate a live Chozo statue transport hand tile (clip 0xB, BTS 0x80) paired with enemy 0xF0FF."""
    env = getattr(session, "env", None)
    if env is None:
        return None
    rbuf = np.asarray(env.get_ram(), dtype=np.uint8)
    has_statue = False
    for slot in range(16):
        eb = 0x0F78 + slot * 0x40
        if eb + 2 > rbuf.size:
            break
        if (int(rbuf[eb]) | (int(rbuf[eb + 1]) << 8)) == 0xF0FF:
            has_statue = True
            break
    if not has_statue:
        return None
    cd = ram.read_room_clipdata(env)
    ys, xs = np.nonzero((cd.clip == 0xB) & (cd.bts == 0x80))
    if ys.size == 0:
        return None
    return int(xs[0]), int(ys[0])


def ride_bowling_chozo_statue(
    session: Any,
    target_px: tuple[int, int],
    *,
    caps: InventoryCaps,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Morph into a Chozo statue's hands (0xB/0x80 + enemy 0xF0FF) to unlock disconnected room areas."""
    hand_tile = _find_chozo_statue_hand_tile(session)
    if hand_tile is None or not caps.morph:
        return False, 0, "no_statue"
    env = session.env
    snapshot, frame = env.em.get_state(), int(getattr(session, "frame", 0))
    start_room = int(session.state.room_id)
    hand_x = hand_tile[0] * 16 + 8
    hand_y = hand_tile[1] * 16

    def _fail(detail: str) -> tuple[bool, int, str]:
        _restore_snapshot(session, snapshot, frame)
        return False, 0, detail

    from super_metroid.maprando import reactive_nav

    nav = reactive_nav.run_reactive_nav(
        session,
        (hand_x, max(16, hand_y - 24)),
        goal_kind="region",
        goal_radius_px=14.0,
        max_frames=1200,
        stall_frames=240,
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    if not nav.reached or _deadline_exceeded(deadline):
        return _fail("no_statue_approach")
    # Break spin jump and settle standing directly on top of the statue hands tile.
    landed = False
    for f_i in range(60):
        st = _sync_session(session)
        if int(st.room_id) != start_room or int(st.health) <= 0:
            return _fail("statue_aborted")
        if (
            int(st.vertical_direction) == 0
            and abs(int(st.samus_x) - hand_x) <= 8
            and hand_y - 36 <= int(st.samus_y) <= hand_y - 8
        ):
            landed = True
            break
        btns: list[str] = []
        if f_i == 0:
            btns.append("X")
        elif int(st.samus_x) < hand_x - 1:
            btns.append("RIGHT")
        elif int(st.samus_x) > hand_x + 1:
            btns.append("LEFT")
        _step(session, *btns, reason="skill_statue_settle")
    if not landed or _deadline_exceeded(deadline):
        return _fail("missed_statue_hands")
    if not _morph_down(session, max_frames=36)[0]:
        return _fail("no_statue_morph")
    # Wait out the statue wakeup + walk across the room (~2,000f) until Samus reaches a tile
    # with a connected path to target_px and normal control resumes.
    tgt_tile = (int(target_px[0]) // 16, int(target_px[1]) // 16)
    moved = False
    for chunk in range(45):
        if _deadline_exceeded(deadline):
            return _fail("deadline_exceeded")
        _step_for(session, 60, reason="skill_statue_ride")
        st = _sync_session(session)
        if int(st.room_id) != start_room or int(st.health) <= 0:
            return _fail("statue_aborted")
        if abs(int(st.samus_x) - hand_x) >= 64 or int(st.samus_y) >= hand_y + 120:
            moved = True
        if moved and int(st.samus_y) >= hand_y + 240 and int(st.vertical_direction) == 0:
            cd = ram.read_room_clipdata(env)
            p_chk = pathfind.grid_path_inventory(
                cd.clip,
                (int(st.samus_x) // 16, int(st.samus_y) // 16),
                tgt_tile,
                bts=cd.bts,
                caps=caps,
                allow_spikes=True,
            )
            if p_chk is not None:
                x0 = int(st.samus_x)
                _step_for(session, 6, "RIGHT", reason="skill_statue_release")
                st2 = _sync_session(session)
                if int(st2.samus_x) != x0:
                    return True, int(getattr(session, "frame", frame)) - frame, "statue_ride"
    return _fail("statue_timeout")


def leave_door_with_runway(
    session: Any,
    target_px: tuple[int, int],
    *,
    deadline: float | None = None,
) -> int:
    """Exit a horizontal door at full running speed (``leaveWithRunway -> comeInRunning``)."""
    from super_metroid.maprando import reactive_nav

    st0 = _sync_session(session)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return 0
    try:
        cd = ram.read_room_clipdata(env)
    except Exception:
        return 0
    room_w_px = cd.width * 16
    start_room = int(st0.room_id)
    tx, ty = int(target_px[0]), int(target_px[1])
    if tx <= 32:
        run_dir, back_dir, stage_x = "LEFT", "RIGHT", min(room_w_px - 32, tx + 96)
    elif tx >= room_w_px - 32:
        run_dir, back_dir, stage_x = "RIGHT", "LEFT", max(32, tx - 96)
    else:
        return 0

    snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    try:
        # 1. Stage ~6 tiles back from the exit door at door height.
        # If reactive_nav stalls before a tall cliff/shaft (e.g. Landing Site n5->n4 Over the Top),
        # hand off to closed-loop wall-jump climb and finish staging with reactive_nav.
        if abs(int(session.state.samus_x) - stage_x) > 36 or abs(int(session.state.samus_y) - ty) > 40:
            stage_f0 = int(getattr(session, "frame", 0))
            r_stage = reactive_nav.run_reactive_nav(
                session, (stage_x, ty), goal_kind="region", goal_radius_px=28.0,
                max_frames=900, stall_frames=220, restore_on_fail=False,
                capture_best_snapshot=True, deadline=deadline,
            )
            if not r_stage.reached and int(session.state.room_id) == start_room and not _deadline_exceeded(deadline):
                if r_stage.best_snapshot is not None:
                    _restore_snapshot(
                        session,
                        r_stage.best_snapshot,
                        stage_f0 + int(r_stage.best_actions_prefix_len),
                    )
                from super_metroid.rooms import pathfind as _pf

                cd_st = ram.read_room_clipdata(env)
                st_cur = session.state
                caps_st = _pf.inventory_caps_from_state(st_cur)
                g_tiles = _pf.grid_path_inventory(
                    cd_st.clip,
                    (max(0, min(cd_st.width - 1, int(st_cur.samus_x) // 16)), max(0, min(cd_st.height - 1, int(st_cur.samus_y) // 16))),
                    (max(0, min(cd_st.width - 1, stage_x // 16)), max(0, min(cd_st.height - 1, ty // 16))),
                    bts=cd_st.bts,
                    caps=caps_st,
                )
                guide_st = (
                    [(gx * 16 + 8, gy * 16 + 8) for gx, gy in g_tiles]
                    if g_tiles
                    else [(int(st_cur.samus_x), int(st_cur.samus_y)), (stage_x, ty)]
                )
                # Climb up to the guide's peak (e.g. Landing Site central cliff crest) if higher than start.
                min_gy = min((int(py) for _, py in guide_st), default=ty)
                if min_gy < int(st_cur.samus_y) - 48:
                    peak_pt = min(guide_st, key=lambda p: p[1])
                    _try_closed_loop_walljump_climb(
                        session, guide_st, (int(peak_pt[0]), int(peak_pt[1])),
                        goal_kind="region", clipdata=cd_st, max_frames=720, deadline=deadline,
                    )
                if int(session.state.room_id) == start_room and (
                    abs(int(session.state.samus_x) - stage_x) > 36
                    or abs(int(session.state.samus_y) - ty) > 40
                ):
                    r_stage = reactive_nav.run_reactive_nav(
                        session, (stage_x, ty), goal_kind="region", goal_radius_px=28.0,
                        max_frames=1200, stall_frames=220, restore_on_fail=False,
                        capture_best_snapshot=False, deadline=deadline,
                    )
            if (
                int(session.state.room_id) != start_room
                or abs(int(session.state.samus_x) - stage_x) > 56
                or abs(int(session.state.samus_y) - ty) > 48
            ):
                _restore_snapshot(session, snap, frame0)
                return 0
        _stand_up(session, max_frames=20)
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)
        # 2. Face the door and shoot open any closed blue cap while keeping runway behind us.
        _step_for(session, 3, run_dir, reason="runway_face_door")
        for _ in range(3):
            _step_for(session, 2, run_dir, "X", reason="runway_open_cap")
            _step_for(session, 4, reason="runway_open_gap")
        # 3. Back up ~4 tiles to get a clean run-up, then dash straight through the door holding B.
        _step_for(
            session, 42, back_dir, "B", reason="runway_back_up",
            stop=lambda: abs(int(session.state.samus_x) - tx) >= 120
            or int(session.state.room_id) != start_room
            or _deadline_exceeded(deadline),
        )
        for tick in range(95):
            st = session.state
            if _deadline_exceeded(deadline) or int(st.health) <= 0:
                break
            if int(st.room_id) != start_room or int(st.door_transition) != 0:
                # Hold (run_dir, "B") through the scroll and settle_frames=0 so Samus enters
                # the next room on frame 0 with full running momentum intact (comeInRunning).
                ok_tr, _ = _wait_door_transition(
                    session,
                    start_room,
                    settle_frames=0,
                    hold_buttons=(run_dir, "B"),
                    deadline=deadline,
                )
                if ok_tr:
                    return int(getattr(session, "frame", frame0)) - frame0
                break
            keys = (run_dir, "B", "X") if (tick < 18 and tick % 6 < 2) else (run_dir, "B")
            _step(session, *keys, reason="runway_dash_door")
    except Exception:
        pass
    _restore_snapshot(session, snap, frame0)
    return 0


def stage_and_spark_aqueduct_item(
    session: Any,
    *,
    deadline: float | None = None,
    live_mode: bool = False,
) -> int:
    """Stage onto Aqueduct's lower left runway if needed and Shinespark up to the top item chamber."""
    from super_metroid.maprando import reactive_nav

    env = getattr(session, "env", None)
    st = _sync_session(session)
    if (
        int(st.room_id) != _ROOM_AQUEDUCT
        or _deadline_exceeded(deadline)
        or not (int(st.equipped_items) & ram.GRAVITY_MASK)
        or not (int(st.equipped_items) & ram.SPEED_BOOSTER_MASK)
    ):
        return 0
    snap = None if (live_mode or env is None or not hasattr(env, "em")) else env.em.get_state()
    f0 = int(getattr(session, "frame", 0))
    on_runway = int(st.samus_x) < 300 and 600 <= int(st.samus_y) <= 675
    if not on_runway:
        r_stage = reactive_nav.run_reactive_nav(
            session, (180, 650), goal_kind="region", goal_radius_px=64.0,
            max_frames=1400, stall_frames=240, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        st = _sync_session(session)
        on_runway = (
            int(st.room_id) == _ROOM_AQUEDUCT
            and int(st.health) > 0
            and (r_stage.reached or (int(st.samus_x) < 300 and 590 <= int(st.samus_y) <= 675))
        )
    if not on_runway or _deadline_exceeded(deadline):
        if snap is not None:
            _restore_snapshot(session, snap, f0)
            return 0
        return max(0, int(getattr(session, "frame", f0)) - f0)
    used_sp = spark_up_runway(
        session, store_x=(1105, 1145), top_y=112, deadline=deadline, live_mode=live_mode,
    )
    if used_sp <= 0:
        if snap is not None:
            _restore_snapshot(session, snap, f0)
            return 0
        return max(0, int(getattr(session, "frame", f0)) - f0)
    return max(used_sp, max(0, int(getattr(session, "frame", f0)) - f0))


def prepare_room_approach(
    session: Any, target_px: tuple[int, int], *, goal_kind: str,
    caps: InventoryCaps, needs_bomb: bool, deadline: float | None,
    legs: Sequence[Any] = (),
    leave_with_runway: bool = False,
) -> tuple[str, int]:
    """Apply proven obstacle approaches before planning from the resulting pose."""
    st = session.state
    if leave_with_runway and goal_kind == "door":
        used_rw = leave_door_with_runway(session, target_px, deadline=deadline)
        if used_rw > 0:
            return "leave_with_runway", used_rw
    if not legs and caps.morph and _find_chozo_statue_hand_tile(session) is not None:
        ok_st, used_st, _ = ride_bowling_chozo_statue(session, target_px, caps=caps, deadline=deadline)
        if ok_st:
            return "bowling_chozo_statue", used_st
    if _needs_wrecked_ship_basement_climb(st, target_px):
        ok_ws, used_ws, _ = climb_wrecked_ship_basement(session, deadline=deadline)
        if ok_ws:
            return "wrecked_ship_basement", used_ws
    if legs and (
        (caps.supers and int(st.super_missiles) >= 2)
        or (caps.morph and caps.power_bombs and int(st.power_bombs) >= 1)
    ):
        blocker_px = _find_corridor_blocker_enemy(session, legs, target_px)
        if blocker_px is not None:
            ok_cb, used_cb, _ = clear_corridor_blocker_enemy(
                session, blocker_px, caps=caps, deadline=deadline,
            )
            if ok_cb and used_cb > 0:
                return "corridor_blocker_enemy", used_cb
    if (
        st.room_id == _ROOM_MISSION_IMPOSSIBLE and goal_kind == "door"
        and target_px[0] >= 460 and target_px[1] >= 320
        and int(st.samus_x) <= 220 and int(st.samus_y) >= 300
        and caps.morph and (caps.bombs or (caps.power_bombs and int(st.power_bombs) > 0))
    ):
        ok_mi, used_mi, _ = cross_mission_impossible_lower(session, deadline=deadline)
        if ok_mi:
            return "mission_impossible_lower", used_mi
    if (
        st.room_id == _ROOM_LANDING_SITE
        and caps.morph
        and (
            (caps.bombs and needs_bomb)
            or (not caps.bombs and caps.power_bombs and int(st.power_bombs) > 0 and target_px[0] <= 32 and 624 <= target_px[1] <= 672)
        )
    ):
        used_bw = clear_landing_site_bomb_wall(session, target_px, deadline=deadline)
        if used_bw > 0:
            return "landing_site_bomb_wall", used_bw
    if (
        st.room_id == _ROOM_MAIN_STREET and goal_kind == "item" and target_px == (360, 648)
        and st.samus_x >= 700 and 630 <= st.samus_y <= 670 and caps.morph and caps.bombs
        and st.equipped_items & ram.SPRING_BALL_MASK
    ):
        return "main_street_item_tunnel", _enter_main_street_item_tunnel(session, deadline=deadline)
    if (
        st.room_id == _ROOM_BIG_BOY and goal_kind == "door"
        and target_px[0] <= 100 and int(st.samus_x) >= 400
    ):
        ok_bb, used_bb, _ = cross_big_boy_room(session, deadline=deadline)
        if ok_bb:
            return "big_boy_cutscene", used_bb
    if (
        st.room_id == _ROOM_SPRING_BALL_MAZE and goal_kind == "door"
        and target_px[0] >= 1080 and int(st.samus_x) < 1040 and caps.morph
        and (caps.bombs or (caps.power_bombs and int(st.power_bombs) >= 1))
    ):
        ok_sbm, used_sbm, _ = _cross_spring_ball_maze(session, deadline=deadline)
        if ok_sbm:
            return "spring_ball_maze", used_sbm
    if (
        st.room_id == _ROOM_BOTWOON_HALLWAY and goal_kind == "door"
        and target_px[0] >= 900 and int(st.samus_x) < 860
        and caps.gravity and caps.speed_booster
    ):
        ok_bw, used_bw, _ = _cross_botwoon_hallway_speed(session, deadline=deadline)
        if ok_bw:
            return "botwoon_hallway_speed", used_bw
    if (
        st.room_id == _ROOM_SHAKTOOL and goal_kind == "door" and caps.morph
    ):
        ok_shk, used_shk, _ = _cross_shaktool_room(session, target_px, deadline=deadline)
        if ok_shk:
            return "shaktool_room", used_shk
    if (
        st.room_id == _ROOM_RED_TOWER and goal_kind == "door"
        and target_px[1] <= 176 and int(st.samus_y) >= 192 and caps.space_jump
    ):
        ok_rt, used_rt, _ = _climb_red_tower_top_ceiling(session, deadline=deadline)
        if ok_rt:
            return "red_tower_top_ceiling", used_rt
    if caps.grapple and target_px[1] < int(st.samus_y) - 32:
        ok_gb, used_gb, _ = break_grapple_block_overhead(session, target_px, deadline=deadline)
        if ok_gb:
            return "grapple_block_overhead", used_gb
    if (
        st.room_id == _ROOM_CRAB_HOLE and goal_kind == "door" and target_px[1] <= 200
        and st.samus_y >= 325 and caps.gravity and caps.space_jump and caps.morph
    ):
        return "crab_hole_chute", _climb_crab_hole_chute(session, target_px=target_px, deadline=deadline)
    if (
        st.room_id == _ROOM_CRAB_HOLE and goal_kind == "door" and target_px[1] >= 350
        and st.samus_y <= 240 and st.samus_x <= 160 and caps.morph
    ):
        return "crab_hole_descend", _descend_crab_hole_chute(session, deadline=deadline)
    if caps.morph and caps.bombs and needs_bomb and not (st.equipped_items & ram.SPRING_BALL_MASK):
        env = getattr(session, "env", None)
        if env is not None:
            total_ebt = 0
            tried: set[tuple[int, int]] = set()
            for _ in range(3):
                if _deadline_exceeded(deadline):
                    break
                try:
                    cd = ram.read_room_clipdata(env)
                except Exception:
                    break
                cur = session.state
                ebt = _find_elevated_bomb_tunnel(cd, (int(cur.samus_x), int(cur.samus_y)), target_px)
                if ebt is None or (ebt[0], ebt[1]) in tried:
                    break
                tried.add((ebt[0], ebt[1]))
                ok_ebt, used_ebt, _ = enter_elevated_bomb_tunnel(
                    session, (ebt[0], ebt[1]), ebt[2], deadline=deadline,
                )
                if not ok_ebt:
                    break
                total_ebt += used_ebt
            if total_ebt > 0:
                return "elevated_bomb_tunnel", total_ebt
    has_spring_ball = bool(st.equipped_items & ram.SPRING_BALL_MASK)
    if (
        caps.morph
        and (
            (caps.power_bombs and not caps.bombs and int(st.power_bombs) > 0 and not has_spring_ball and target_px[1] < int(st.samus_y))
            or ((has_spring_ball or caps.bombs) and st.room_id == _ROOM_BOTWOON_ETANK and target_px[0] <= 840 and int(st.samus_x) >= 920)
        )
    ):
        env = getattr(session, "env", None)
        if env is not None:
            total_pbc = 0
            tried_pbc: set[tuple[int, int]] = set()
            for _ in range(4):
                if _deadline_exceeded(deadline) or (not has_spring_ball and not caps.bombs and int(session.state.power_bombs) <= 0):
                    break
                try:
                    cd = ram.read_room_clipdata(env)
                except Exception:
                    break
                cur = session.state
                pbc = _find_pb_morph_chimney(cd, (int(cur.samus_x), int(cur.samus_y)), target_px, exclude=tried_pbc)
                if pbc is None:
                    break
                tried_pbc.add((pbc[0], pbc[1]))
                ok_pbc, used_pbc, _ = climb_pb_morph_chimney(
                    session, (pbc[0], pbc[1]), pbc[2], deadline=deadline,
                )
                if not ok_pbc:
                    break
                total_pbc += used_pbc
            if total_pbc > 0:
                return "pb_morph_chimney", total_pbc
    env_gate = getattr(session, "env", None)
    if env_gate is not None:
        try:
            cd_gate = ram.read_room_clipdata(env_gate)
        except Exception:
            cd_gate = None
        if cd_gate is not None:
            gate_hit = _find_green_gate_switch(
                cd_gate, (int(st.samus_x), int(st.samus_y)), target_px,
                allow_wave_far_side=caps.wave,
            )
            if gate_hit is not None:
                sw_bts_p = int(cd_gate.bts[gate_hit[0][1], gate_hit[0][0]]) if getattr(cd_gate, "bts", None) is not None else 0x4B
                if sw_bts_p in (0x46, 0x47) or (caps.supers and int(st.super_missiles) >= 1):
                    ok_g, used_g, _ = open_green_gate_switch(session, gate_hit[0], gate_hit[1], deadline=deadline)
                    if ok_g:
                        return "green_gate_switch", used_g
    if (
        caps.speed_booster
        and not caps.space_jump
        and st.room_id == _ROOM_LANDING_SITE
        and goal_kind == "door"
        and target_px[0] >= 2200
        and target_px[1] <= 440
        and int(st.samus_y) >= 600
        and int(st.health) >= 95
    ):
        used_ls = shinespark_landing_site_east_upper(session, deadline=deadline)
        if used_ls > 0:
            return "landing_site_east_shinespark", used_ls
    if (
        caps.speed_booster
        and not caps.space_jump
        and st.room_id == _ROOM_LANDING_SITE
        and goal_kind == "door"
        and target_px[0] <= 120
        and target_px[1] <= 700
        and (int(st.samus_y) >= 680 or int(st.samus_x) >= 640)
        and int(st.health) >= 75
    ):
        used_lsw = shinespark_landing_site_west_upper(session, deadline=deadline)
        if used_lsw > 0:
            return "landing_site_west_shinespark", used_lsw
    if (
        caps.speed_booster
        and st.room_id == 0xA815
        and goal_kind == "door"
        and st.samus_x >= 1650
        and 600 <= st.samus_y <= 675
        and target_px[0] <= 840
        and 580 <= target_px[1] <= 680
    ):
        return "ice_gate_speed_through", boosted_run_to(
            session, 940, short_charge=False, cross_door=False, deadline=deadline, live_mode=True,
        )
    # General horizontal Speed-Booster dash through 0xB:0x84 speed-booster floor blocks
    # (e.g. Dachora Room 0x9CB3 n3->n2): when intact 0xB:0x84 floor tiles lie along a
    # horizontal runway between Samus and a deeper target below, sprint full Blue Speed
    # across them until Samus breaks through and drops below the speed-block row.
    if (
        caps.speed_booster
        and int(target_px[1]) > int(st.samus_y) + 120
        and not _deadline_exceeded(deadline)
    ):
        cd_sb = None
        try:
            cd_sb = ram.read_room_clipdata(session.env)
        except Exception:
            cd_sb = None
        if cd_sb is not None and cd_sb.clip.size > 0 and getattr(cd_sb, "bts", None) is not None:
            sb_ys, sb_xs = np.where((cd_sb.clip == 0xB) & (cd_sb.bts == 0x84))
            if sb_ys.size >= 2:
                sx_t = int(st.samus_x) // 16
                sy_t = int(st.samus_y) // 16
                # Pick intact 0xB:0x84 floor blocks within ~6 rows below Samus and >=18 tiles away
                # horizontally (enough runway to reach Speed Booster charge).
                cand_mask = (sb_ys >= sy_t) & (sb_ys <= sy_t + 6) & (np.abs(sb_xs - sx_t) >= 18)
                if bool(np.any(cand_mask)):
                    floor_y = int(np.min(sb_ys[cand_mask]))
                    row_xs = sb_xs[cand_mask & (sb_ys == floor_y)]
                    mid_x = int(np.median(row_xs))
                    dash_btn = "LEFT" if mid_x < sx_t else "RIGHT"
                    snap_sb, f0_sb = session.env.em.get_state(), int(getattr(session, "frame", 0))
                    start_room_sb = int(st.room_id)
                    drop_y_px = (floor_y + 3) * 16
                    for _ in range(260):
                        if _deadline_exceeded(deadline):
                            break
                        st_sb = _step(session, dash_btn, "B", reason="skill_speed_floor_dash")
                        if int(st_sb.room_id) != start_room_sb or int(st_sb.health) <= 0:
                            break
                        if int(st_sb.samus_y) >= drop_y_px:
                            return "speed_floor_dash", int(getattr(session, "frame", f0_sb)) - f0_sb
                    _restore_snapshot(session, snap_sb, f0_sb)
    if (
        caps.speed_booster
        and int(target_px[1]) < int(st.samus_y) - 120
        and not _deadline_exceeded(deadline)
    ):
        used_sc = spark_up_speed_ceiling(session, target_px, caps, deadline=deadline)
        if used_sc > 0:
            return "speed_ceiling_shinespark", used_sc
    if (
        caps.space_jump
        and caps.morph
        and (caps.bombs or caps.power_bombs)
        and int(target_px[1]) < int(st.samus_y) - 120
        and not _deadline_exceeded(deadline)
    ):
        used_obc = _breach_overhead_bomb_ceiling(session, target_px, caps, deadline=deadline)
        if used_obc > 0:
            return "overhead_bomb_ceiling", used_obc
    if not (caps.gravity and caps.speed_booster):
        return "", 0
    if (
        st.room_id == _ROOM_WATERWAY_ETANK
        and int(st.samus_x) >= 1650
        and target_px[0] <= 240
    ):
        used_ww = run_waterway_speed_corridor(session, deadline=deadline)
        if used_ww > 0:
            return "waterway_speed_corridor", used_ww
    if (
        goal_kind == "item"
        and st.room_id == _ROOM_AQUEDUCT
        and target_px[0] >= 1150
        and target_px[1] <= 175
    ):
        # Stage onto the lower left runway when entering from upper/east doors (n1, n5, n6),
        # then crouch-brake into the two-tile speed-block shaft (col 71..72 = 1136..1168).
        used_aq = stage_and_spark_aqueduct_item(session, deadline=deadline)
        if used_aq > 0:
            return "vertical_shinespark", used_aq
    if st.room_id == _ROOM_BOTWOON_ETANK:
        if goal_kind == "item" and st.samus_x > 1450 and 780 <= target_px[0] <= 840:
            return "short_charge_left", boosted_run_to(
                session, 570, short_charge=True, cross_door=False, deadline=deadline,
            )
        if goal_kind == "door" and st.samus_x < 150 and target_px[0] > 1750:
            return "boosted_run_right", boosted_run_to(
                session, target_px[0], short_charge=False, cross_door=True, deadline=deadline,
            )
    return "", 0


def clear_gray_door_room(
    session: Any,
    exit_x: int,
    *,
    targets: Sequence[int] | None = None,
    rom_path: str | None = None,
    width: int = 112,
    max_frames: int = 1800,
    jobs: int = 0,
    exit_reach: int = 64,
    key_shots: bool = True,
    reserve: tuple[int, int, int] = (0, 0, 0),
    keep: tuple[int, int, int] = (0, 0, 0),
    min_energy: int = 1,
    label: str = "maprando_clear",
    deadline: float | None = None,
    log: Any = None,
) -> tuple[bool, int, str]:
    """Map-Rando-safe wrapper around :func:`beam.clear_room` with snapshot recovery."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"

    st = _sync_session(session)
    start_room_id = int(st.room_id)
    need_kills = _read_u16(session, _ADDR_ROOM_KILL_TARGET, 0)
    if targets is None:
        ram_buf = _ram_bytes(session)
        target_ids = tuple(dict.fromkeys(int(e.enemy_id) for e in (enemies_from_ram(ram_buf) if ram_buf is not None else ())))
    else:
        target_ids = tuple(int(t) for t in targets)

    if not target_ids:
        return (True, 0, "already_clear") if (need_kills == 0 or int(st.enemies_killed) >= need_kills) else (False, 0, "no_target_enemies")

    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)
    pre_snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    spec = beam.ClearSpec(
        room=start_room_id,
        targets=target_ids,
        exit_x=int(exit_x),
        exit_reach=int(exit_reach),
        key_shots=bool(key_shots),
        width=int(width),
        max_frames=int(max_frames),
        reserve=reserve,
        keep=keep,
        min_energy=int(min_energy),
        jobs=int(jobs),
        rom_path=use_rom,
    )
    try:
        beam.clear_room(session, spec, label=label, rom_path=use_rom, **_deadline_kwargs(beam.clear_room, deadline))
    except Exception as exc:
        _restore_snapshot(session, pre_snap, frame0)
        if _deadline_exceeded(deadline):
            return False, 0, "deadline_exceeded"
        return False, 0, f"clear_failed:{type(exc).__name__}"

    used = max(0, int(getattr(session, "frame", frame0)) - frame0)
    if int(session.state.room_id) == start_room_id and (int(session.state.door_transition) != 0 or int(session.state.game_state) != ram.GS_ORDINARY):
        ok_door, wait_frames = _wait_door_transition(session, start_room_id, deadline=deadline)
        used += wait_frames
        if not ok_door:
            _restore_snapshot(session, pre_snap, frame0)
            return False, 0, "deadline_exceeded" if _deadline_exceeded(deadline) else "clear_door_timeout"
    return True, used, "ok"


def _resource_value(st: Any, resource: str) -> int:
    norm = (resource or "any").strip().lower()
    if norm in ("energy", "hp"):
        return int(getattr(st, "health", 0))
    if norm in ("missile", "missiles"):
        return int(getattr(st, "missiles", 0))
    if norm in ("super", "supers", "supermissile"):
        return int(getattr(st, "super_missiles", 0))
    if norm in ("powerbomb", "power_bomb", "pb"):
        return int(getattr(st, "power_bombs", 0))
    return (
        int(getattr(st, "health", 0))
        + 5 * int(getattr(st, "missiles", 0))
        + 15 * int(getattr(st, "super_missiles", 0))
        + 25 * int(getattr(st, "power_bombs", 0))
    )


def _resource_gained(before: Any, after: Any, resource: str) -> int:
    norm = (resource or "any").strip().lower()
    if norm != "any":
        return max(0, _resource_value(after, norm) - _resource_value(before, norm))
    gains = (
        max(0, int(getattr(after, "health", 0)) - int(getattr(before, "health", 0))),
        max(0, int(getattr(after, "missiles", 0)) - int(getattr(before, "missiles", 0))),
        max(0, int(getattr(after, "super_missiles", 0)) - int(getattr(before, "super_missiles", 0))),
        max(0, int(getattr(after, "power_bombs", 0)) - int(getattr(before, "power_bombs", 0))),
    )
    return sum(gains)


def _aim_shoot_chord(
    dx: int,
    dy: int,
    *,
    fire: bool,
    jump: bool = False,
    hold_dir: bool = True,
) -> np.ndarray:
    """Build a closed-loop facing + aim + shoot SNES-12 chord toward ``(dx, dy)``."""
    names: list[str] = []
    if hold_dir:
        if dx > 8:
            names.append("RIGHT")
        elif dx < -8:
            names.append("LEFT")
    if dy < -24 and abs(dx) <= 24:
        names.append("UP")
    elif dy < -18:
        names.append("R")  # diagonal aim up
    elif dy >= 8 and abs(dx) >= 12:
        names.append("L")  # diagonal aim down (hits low floor enemies like Puyo/Zoa/Choot)
    if jump:
        names.append("A")
    if fire:
        names.append("X")
    return buttons(*names) if names else idle_action()


def _live_drops_all(wram: Any) -> list[tuple[int, int, int]]:
    if wram is None:
        return []
    try:
        return beam.live_drops(wram, include_enemy_drops=True)
    except TypeError:
        return beam.live_drops(wram)


_PIPE_SPAWNER_ENEMY_IDS: frozenset[int] = frozenset({
    0xF193,  # Zeb
    0xF1D3,  # Zebbo
    0xF213,  # Gamet
    0xF253,  # Geega
})
# Enemies whose custom AI takes normal beam damage & emits drops without setting $B4 vuln[0] > 0.
_CUSTOM_BEAM_FARM_ENEMY_IDS: frozenset[int] = frozenset({
    0xE7FF,  # Kago hive (takes ~11 normal beam shots internally, emits up to 11 drops)
})
_ROM_BYTES_CACHE: dict[str, bytes | None] = {}
_ROM_ENEMY_META_CACHE: dict[tuple[str, int], tuple[tuple[int, int, int, int, int, int], tuple[int, ...]] | None] = {}


def _read_rom_enemy_meta(
    rom_path: str | None,
    enemy_id: int,
) -> tuple[tuple[int, int, int, int, int, int], tuple[int, ...]] | None:
    """Read ($B4 drop_table[6], $B4 vuln_table[22]) for ``enemy_id`` from a LoROM Super Metroid ROM.

    Drop order in bank $B4: (small_energy, big_energy, missile, no_drop, super, power_bomb).
    Pure read-only file inspection (zero RAM writes).
    """
    if not rom_path or not (0x8000 <= int(enemy_id) < 0x10000):
        return None
    key_path = str(rom_path)
    cache_key = (key_path, int(enemy_id))
    if cache_key in _ROM_ENEMY_META_CACHE:
        return _ROM_ENEMY_META_CACHE[cache_key]
    rom = _ROM_BYTES_CACHE.get(key_path)
    if key_path not in _ROM_BYTES_CACHE:
        try:
            with open(key_path, "rb") as fh:
                rom = fh.read()
        except OSError:
            rom = None
        _ROM_BYTES_CACHE[key_path] = rom
    if rom is None or len(rom) < 0x1B0000:
        _ROM_ENEMY_META_CACHE[cache_key] = None
        return None
    hdr_off = 0x100000 + (int(enemy_id) - 0x8000)
    if hdr_off + 0x40 > len(rom):
        _ROM_ENEMY_META_CACHE[cache_key] = None
        return None
    drop_ptr = int.from_bytes(rom[hdr_off + 0x3A : hdr_off + 0x3C], "little")
    vuln_ptr = int.from_bytes(rom[hdr_off + 0x3C : hdr_off + 0x3E], "little")
    if not (0x8000 <= drop_ptr < 0x10000 and 0x8000 <= vuln_ptr < 0x10000):
        _ROM_ENEMY_META_CACHE[cache_key] = None
        return None
    doff = 0x1A0000 + (drop_ptr - 0x8000)
    voff = 0x1A0000 + (vuln_ptr - 0x8000)
    if doff + 6 > len(rom) or voff + 22 > len(rom):
        _ROM_ENEMY_META_CACHE[cache_key] = None
        return None
    drops = tuple(int(b) for b in rom[doff : doff + 6])
    vuln = tuple(int(b) for b in rom[voff : voff + 22])
    res = ((drops[0], drops[1], drops[2], drops[3], drops[4], drops[5]), vuln)
    _ROM_ENEMY_META_CACHE[cache_key] = res
    return res


def _enemy_drop_weight(drops: tuple[int, int, int, int, int, int], resource: str) -> int:
    norm = (resource or "any").strip().lower()
    if norm in ("energy", "hp"):
        return int(drops[0]) + int(drops[1])
    if norm in ("missile", "missiles"):
        return int(drops[2])
    if norm in ("super", "supers", "supermissile"):
        return int(drops[4])
    if norm in ("powerbomb", "power_bomb", "pb"):
        return int(drops[5])
    return int(drops[0]) + int(drops[1]) + int(drops[2]) + int(drops[4]) + int(drops[5])


def _enemy_beam_vuln(vuln: tuple[int, ...], equipped_beams: int, enemy_id: int) -> bool:
    if int(enemy_id) in _CUSTOM_BEAM_FARM_ENEMY_IDS:
        return True
    if len(vuln) < 12:
        return True
    wave = 1 if (int(equipped_beams) & 0x0001) else 0
    ice = 2 if (int(equipped_beams) & 0x0002) else 0
    spazer = bool(int(equipped_beams) & 0x0004)
    plasma = bool(int(equipped_beams) & 0x0008)
    base = 8 if plasma else (4 if spazer else 0)
    return int(vuln[base + ice + wave]) > 0


def _enemy_bomb_vuln(vuln: tuple[int, ...], equipped_items: int) -> bool:
    has_morph_bombs = bool(int(equipped_items) & ram.MORPH_BALL_MASK) and bool(int(equipped_items) & ram.BOMBS_MASK)
    return has_morph_bombs and len(vuln) >= 15 and int(vuln[14]) > 0


def farm_kill(
    session: Any,
    *,
    resource: str = "any",
    target_gain: int = 1,
    max_cycles: int = 4,
    target_px: tuple[int, int] | None = None,
    rom_path: str | None = None,
    width: int = 96,
    max_frames_per_cycle: int = 360,
    jobs: int = 0,
    live_mode: bool = False,
    label: str = "maprando_farm_kill",
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Actively kill room enemies with beam/combat and collect their drops (T1).

    Works in both offline mode (using ``beam.sweep_drops`` for drop pickup and
    Clean RNG-delay rollouts on snapshot rollback when kills drop another item)
    and strict ``live_mode`` (zero restores, reactive drop pickup).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"

    st0 = _sync_session(session)
    start_room = int(st0.room_id)
    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)
    eq_beams = int(getattr(st0, "equipped_beams", 0))
    eq_items = int(getattr(st0, "equipped_items", 0))
    pre_snap = None if live_mode else env.em.get_state()
    frame0 = int(getattr(session, "frame", 0))
    if resource != "Energy" and int(st0.health) >= 150:
        hp_floor = max(50, int(st0.health) // 2)
    else:
        hp_floor = max(10, int(st0.health) - 45) if int(st0.health) > 25 else max(6, int(st0.health) - 12)

    def _abort(reason: str) -> tuple[bool, int, str]:
        used = max(0, int(getattr(session, "frame", frame0)) - frame0)
        if not live_mode and pre_snap is not None:
            _restore_snapshot(session, pre_snap, frame0)
            return False, 0, reason
        return False, used, reason

    try:
        farm_cd: ram.RoomClipdata | None = ram.read_room_clipdata(env)
    except Exception:
        farm_cd = None

    def _is_burrowed_tile(bx: int, by: int) -> bool:
        if farm_cd is None or farm_cd.clip.size == 0:
            return False
        if not (0 <= bx < farm_cd.width and 0 <= by < farm_cd.height):
            return False
        return int(farm_cd.clip[by, bx]) in (0x8, 0xA)

    def _enemy_stats(eid: int) -> tuple[int, bool, bool]:
        """Return ``(drop_weight, beam_vuln, bomb_vuln)`` for ``eid``."""
        meta = _read_rom_enemy_meta(use_rom, eid)
        if meta is None:
            return 20, True, False
        drops, vuln = meta
        dw = _enemy_drop_weight(drops, resource)
        bv = _enemy_beam_vuln(vuln, eq_beams, eid)
        bmv = _enemy_bomb_vuln(vuln, eq_items)
        return dw, bv, bmv

    def _reachable_foe(e: Any) -> bool:
        """Drop non-farmable/0-drop/immune/hidden slots while keeping pipe spawners & sand foes."""
        eid = int(getattr(e, "enemy_id", 0))
        hp_v = int(getattr(e, "hp", 0))
        if eid in _NON_FARMABLE_ENEMY_IDS or hp_v <= 0 or hp_v >= 10000:
            return False
        dw, bv, bmv = _enemy_stats(eid)
        if dw <= 0 or (not bv and not bmv):
            return False
        if farm_cd is None or farm_cd.clip.size == 0:
            return True
        bx, by = int(e.x) // 16, int(e.y) // 16
        if not (0 <= bx < farm_cd.width and 0 <= by < farm_cd.height):
            return False
        if int(farm_cd.clip[by, bx]) not in (0x8, 0xA):
            return True
        # Keep pipe spawners (Zeb/Zebbo/Gamet/Geega) and sand-burrowed enemies (Zoa)
        # when open air sits within 1-3 tiles above their tile.
        max_dy = 4 if eid in _PIPE_SPAWNER_ENEMY_IDS else 3
        return any(
            0 <= by - dy < farm_cd.height and int(farm_cd.clip[by - dy, bx]) not in (0x8, 0xA)
            for dy in range(1, max_dy + 1)
        )

    def _has_vertical_barrier(sx: int, sy: int, ex: int, ey: int) -> bool:
        """True when a solid floor/ceiling slab blocks the direct line between Samus and foe."""
        if farm_cd is None or farm_cd.clip.size == 0:
            return False
        sy_t, ey_t = sy // 16, ey // 16
        if abs(ey_t - sy_t) < 2:
            return False
        ex_t = max(0, min(farm_cd.width - 1, ex // 16))
        sx_t = max(0, min(farm_cd.width - 1, sx // 16))
        lo_y, hi_y = min(sy_t, ey_t), max(sy_t, ey_t)
        # Check whether the enemy's column has a solid ceiling/floor slab separating ey_t from sy_t.
        return any(
            0 <= ty < farm_cd.height
            and int(farm_cd.clip[ty, ex_t]) in (0x8, 0xA)
            and int(farm_cd.clip[ty, max(0, min(farm_cd.width - 1, (ex_t + sx_t) // 2))]) in (0x8, 0xA)
            for ty in range(lo_y + 1, hi_y)
        )

    def _live_foes(wram: Any) -> list[Any]:
        return [
            e for e in (enemies_from_ram(wram) if wram is not None else ())
            if getattr(e, "hp", 0) > 0 and _reachable_foe(e)
        ]

    def _pick_target(
        cur_st: ram.SuperMetroidState,
        enemies: Sequence[Any],
        skip_slots: set[int],
    ) -> Any:
        sx, sy = int(cur_st.samus_x), int(cur_st.samus_y)

        def _cost(e: Any) -> tuple[int, int, int, int, int, int, float]:
            eid = int(getattr(e, "enemy_id", 0))
            slot_i = int(getattr(e, "slot", -1))
            bx, by = int(e.x) // 16, int(e.y) // 16
            dw, bv, _bmv = _enemy_stats(eid)
            is_pipe = eid in _PIPE_SPAWNER_ENEMY_IDS
            is_custom = eid in _CUSTOM_BEAM_FARM_ENEMY_IDS
            burrowed = 0 if is_pipe else (1 if _is_burrowed_tile(bx, by) else 0)
            barrier = 1 if (not is_pipe and _has_vertical_barrier(sx, sy, int(e.x), int(e.y))) else 0
            skipped = 1 if slot_i in skip_slots else 0
            # Drop tier: high-PB/resource rate (e.g. Viola 99%, Sciser 60%, Puyo 24%),
            # infinite pipe spawners (Zeb/Zebbo/Gamet/Geega), or multi-drop Kago first!
            if dw >= 80 or (is_pipe and dw > 0) or (is_custom and dw > 0):
                drop_rank = 0
            elif dw >= 15:
                drop_rank = 1
            else:
                drop_rank = 2
            hp_v = int(getattr(e, "hp", 0))
            hp_bucket = 0 if (hp_v <= 60 or is_custom) else (1 if hp_v <= 240 else 2)
            d_samus = math.hypot(int(e.x) - sx, int(e.y) - sy)
            d_tgt = (
                math.hypot(int(e.x) - int(target_px[0]), int(e.y) - int(target_px[1]))
                if target_px is not None
                else 0.0
            )
            return (skipped, barrier, 0 if bv else 1, drop_rank, burrowed, hp_bucket, d_samus + 0.35 * d_tgt)

        return min(enemies, key=_cost)

    def _run_attempt(delay_frames: int) -> tuple[int, bool, bool, bool, str | None]:
        """Run kill+collect cycles after ``delay_frames`` idle wait.

        Returns ``(gained, dealt_or_killed, any_killed, saw_pipe_spawner, abort_reason)``.
        """
        if delay_frames > 0:
            idle_act = idle_action()
            for _ in range(delay_frames):
                if _deadline_exceeded(deadline):
                    return 0, False, False, False, "deadline_exceeded"
                cur_d = session.step(idle_act, "farm_kill_rng_wait")
                if int(cur_d.room_id) != start_room or int(cur_d.health) <= hp_floor:
                    return 0, False, False, False, None

        cur0 = _sync_session(session)
        # Ensure Beam is selected so farming does not burn the ammo we are trying to gain.
        if _is_low_state(cur0):
            _stand_up(session, max_frames=20)
        ensure_weapon_selected(session, WEAPON_BEAM, max_frames=20)

        attempt_gained = 0
        any_combat_progress = False
        any_killed = False
        want_idx = {"Energy": 0, "Missile": 1, "Super": 2, "PowerBomb": 3}.get(resource)
        skip_slots: set[int] = set()
        pipe_anchor: tuple[int, int] | None = None
        attempt_frame0 = int(getattr(session, "frame", 0))
        # Detect pipe spawners right away so we can scale cycles and camp respawns cleanly.
        init_foes = _live_foes(_ram_bytes(session))
        for e0 in init_foes:
            if int(getattr(e0, "enemy_id", 0)) in _PIPE_SPAWNER_ENEMY_IDS:
                pipe_anchor = (int(e0.x), int(e0.y))
                break
        has_pipe = pipe_anchor is not None
        eff_max_cycles = max(int(max_cycles), 24 if has_pipe else (6 if resource in ("PowerBomb", "Super") else int(max_cycles)))
        max_attempt_frames = 2600 if has_pipe else 1800

        for _cycle in range(max(1, eff_max_cycles)):
            if _deadline_exceeded(deadline):
                return attempt_gained, any_combat_progress, any_killed, has_pipe, "deadline_exceeded"
            if int(getattr(session, "frame", 0)) - attempt_frame0 >= max_attempt_frames:
                break
            cur_st = _sync_session(session)
            if int(cur_st.room_id) != start_room or int(cur_st.health) <= hp_floor:
                break
            if _resource_gained(st0, cur_st, resource) >= max(1, int(target_gain)):
                return _resource_gained(st0, cur_st, resource), True, True, has_pipe, None

            ram_buf = _ram_bytes(session)
            live_enemies = _live_foes(ram_buf)
            # Track pipe spawner anchor whenever visible (even seated inside pipe).
            for e_p in live_enemies:
                if int(getattr(e_p, "enemy_id", 0)) in _PIPE_SPAWNER_ENEMY_IDS:
                    if pipe_anchor is None:
                        pipe_anchor = (int(e_p.x), int(e_p.y))
                        has_pipe = True
                        eff_max_cycles = max(eff_max_cycles, 24)
                    break

            if not live_enemies and pipe_anchor is not None:
                # Wait in the pipe activation zone (~36px beside pipe, never directly on top)
                # for the next Zeb/Zebbo/Gamet/Geega to emerge.
                px_p, _py_p = pipe_anchor
                camp_x = px_p + 48 if int(cur_st.samus_x) >= px_p else px_p - 48
                for _rw in range(136):
                    if _deadline_exceeded(deadline):
                        return attempt_gained, any_combat_progress, any_killed, has_pipe, "deadline_exceeded"
                    cur_st = _sync_session(session)
                    if int(cur_st.room_id) != start_room or int(cur_st.health) <= hp_floor:
                        break
                    live_enemies = _live_foes(_ram_bytes(session))
                    if live_enemies:
                        break
                    if int(cur_st.samus_x) < camp_x - 8:
                        w_act = buttons("RIGHT")
                    elif int(cur_st.samus_x) > camp_x + 8:
                        w_act = buttons("LEFT")
                    else:
                        w_act = idle_action()
                    session.step(w_act, "farm_kill_pipe_wait")

            if not live_enemies and target_px is not None:
                if math.hypot(int(target_px[0]) - int(cur_st.samus_x), int(target_px[1]) - int(cur_st.samus_y)) > 120.0:
                    from super_metroid.maprando import reactive_nav

                    r_far = reactive_nav.run_reactive_nav(
                        session,
                        (int(target_px[0]), int(target_px[1])),
                        goal_kind="region",
                        goal_radius_px=64.0,
                        max_frames=min(360, max(160, max_frames_per_cycle)),
                        stall_frames=140,
                        restore_on_fail=False,
                        capture_best_snapshot=False,
                        deadline=deadline,
                    )
                    if getattr(r_far, "reason", None) == "deadline_exceeded":
                        return attempt_gained, any_combat_progress, any_killed, has_pipe, "deadline_exceeded"
                    cur_st = _sync_session(session)
                    if int(cur_st.room_id) != start_room or int(cur_st.health) <= hp_floor:
                        break
                    live_enemies = _live_foes(_ram_bytes(session))
            if not live_enemies:
                break

            avail_foes = [e for e in live_enemies if int(getattr(e, "slot", -1)) not in skip_slots]
            if not avail_foes:
                break
            target_e = _pick_target(cur_st, avail_foes, skip_slots)
            target_eid = int(getattr(target_e, "enemy_id", 0))
            target_slot = int(getattr(target_e, "slot", -1))
            is_pipe_target = target_eid in _PIPE_SPAWNER_ENEMY_IDS
            is_custom_target = target_eid in _CUSTOM_BEAM_FARM_ENEMY_IDS
            _dw_t, beam_ok_t, bomb_ok_t = _enemy_stats(target_eid)

            # For a pipe spawner, stand ~36px beside the pipe (not directly on top of its mouth).
            if is_pipe_target:
                side = 1 if int(cur_st.samus_x) >= int(target_e.x) else -1
                nav_goal = (max(16, int(target_e.x) + side * 48), max(16, int(target_e.y) - 24))
                need_nav = math.hypot(nav_goal[0] - int(cur_st.samus_x), nav_goal[1] - int(cur_st.samus_y)) > 64.0
            elif is_custom_target:
                side = -1 if int(cur_st.samus_x) <= int(target_e.x) else 1
                nav_goal = (max(16, int(target_e.x) + side * 44), max(16, int(target_e.y)))
                need_nav = (
                    abs(int(target_e.x) - int(cur_st.samus_x)) > 72
                    or abs(int(target_e.y) - int(cur_st.samus_y)) > 24
                )
            else:
                nav_goal = (int(target_e.x), max(16, int(target_e.y) - 16))
                dist = math.hypot(int(target_e.x) - int(cur_st.samus_x), int(target_e.y) - int(cur_st.samus_y))
                vert_sep = abs(int(target_e.y) - int(cur_st.samus_y))
                need_nav = dist > 110.0 or vert_sep > 56

            if need_nav:
                from super_metroid.maprando import reactive_nav

                r_nav = reactive_nav.run_reactive_nav(
                    session,
                    nav_goal,
                    goal_kind="region",
                    goal_radius_px=32.0 if (is_pipe_target or is_custom_target) else 48.0,
                    max_frames=min(420, max(200, max_frames_per_cycle)),
                    stall_frames=160,
                    restore_on_fail=False,
                    capture_best_snapshot=False,
                    deadline=deadline,
                )
                if getattr(r_nav, "reason", None) == "deadline_exceeded":
                    return attempt_gained, any_combat_progress, any_killed, has_pipe, "deadline_exceeded"
                cur_st = _sync_session(session)
                if int(cur_st.room_id) != start_room or int(cur_st.health) <= hp_floor:
                    break
                if _is_low_state(cur_st):
                    _stand_up(session, max_frames=20)

            # Active kill loop
            wram0 = _ram_bytes(session)
            enemies_start = _live_foes(wram0)
            if not enemies_start:
                continue
            init_count = len(enemies_start)
            init_hp_sum = sum(int(getattr(e, "hp", 0)) for e in enemies_start)
            max_foe_hp = max(int(getattr(e, "hp", 0)) for e in enemies_start)
            if is_custom_target:
                kill_budget = 260
            elif is_pipe_target:
                kill_budget = 160
            elif max_foe_hp >= 100:
                kill_budget = min(300, max(160, (int(max_frames_per_cycle) * 3) // 4))
            else:
                kill_budget = min(220, max(90, int(max_frames_per_cycle) // 2))
            killed_or_dropped = False
            repositioned = False
            last_target_pos: tuple[int, int] = (int(target_e.x), int(target_e.y))
            no_dmg_frames = 0
            for f_idx in range(kill_budget):
                if _deadline_exceeded(deadline):
                    return attempt_gained, any_combat_progress, any_killed, has_pipe, "deadline_exceeded"
                cur_st = _sync_session(session)
                if int(cur_st.room_id) != start_room or int(cur_st.health) <= hp_floor:
                    break
                if _resource_gained(st0, cur_st, resource) >= max(1, int(target_gain)):
                    return _resource_gained(st0, cur_st, resource), True, True, has_pipe, None
                wram = _ram_bytes(session)
                drops_now = _live_drops_all(wram)
                if drops_now and (
                    want_idx is None or any(int(d[0]) == want_idx for d in drops_now)
                ):
                    killed_or_dropped = True
                    any_combat_progress = True
                    any_killed = True
                    break
                cur_enemies = _live_foes(wram)
                cur_hp_sum = sum(int(getattr(e, "hp", 0)) for e in cur_enemies)
                if cur_hp_sum < init_hp_sum:
                    any_combat_progress = True
                    no_dmg_frames = 0
                else:
                    no_dmg_frames += 1
                if len(cur_enemies) < init_count or not cur_enemies:
                    killed_or_dropped = True
                    any_combat_progress = True
                    any_killed = True
                    break
                # Keep tracking the chosen slot if still alive, else pick best remaining foe.
                cur_avail = [e for e in cur_enemies if int(getattr(e, "slot", -1)) not in skip_slots]
                if not cur_avail:
                    break
                matched_slot = next((e for e in cur_avail if int(getattr(e, "slot", -1)) == target_slot), None)
                nearest = matched_slot if matched_slot is not None else _pick_target(cur_st, cur_avail, skip_slots)
                last_target_pos = (int(nearest.x), int(nearest.y))
                n_eid = int(getattr(nearest, "enemy_id", 0))
                n_slot = int(getattr(nearest, "slot", -1))
                n_is_pipe = n_eid in _PIPE_SPAWNER_ENEMY_IDS
                n_is_custom = n_eid in _CUSTOM_BEAM_FARM_ENEMY_IDS
                _ndw, n_beam_ok, n_bomb_ok = _enemy_stats(n_eid)
                n_burrowed = _is_burrowed_tile(int(nearest.x) // 16, int(nearest.y) // 16)

                # Skip non-pipe, non-custom, unburrowed targets that take 0 damage after sustained fire.
                if (
                    not n_is_pipe
                    and not n_is_custom
                    and not n_burrowed
                    and no_dmg_frames >= 96
                    and len(cur_avail) > 1
                ):
                    skip_slots.add(n_slot)
                    break

                if (
                    f_idx == 56
                    and not repositioned
                    and not n_is_custom
                    and not n_is_pipe
                    and cur_hp_sum >= init_hp_sum
                ):
                    repositioned = True
                    from super_metroid.maprando import reactive_nav

                    r_rep = reactive_nav.run_reactive_nav(
                        session,
                        (int(nearest.x), max(16, int(nearest.y) - 16)),
                        goal_kind="region",
                        goal_radius_px=36.0,
                        max_frames=160,
                        stall_frames=80,
                        restore_on_fail=False,
                        capture_best_snapshot=False,
                        deadline=deadline,
                    )
                    if getattr(r_rep, "reason", None) == "deadline_exceeded":
                        return attempt_gained, any_combat_progress, any_killed, has_pipe, "deadline_exceeded"
                    continue

                dx = int(nearest.x) - int(cur_st.samus_x)
                dy = int(nearest.y) - int(cur_st.samus_y)
                is_crouched = int(cur_st.pose) in CROUCH_POSES
                is_morphed_now = int(getattr(cur_st, "movement_type", 0)) in (4, 8)

                # Bomb-only enemies (e.g. Geemer grey 0xDD3F without Plasma): approach, morph, bomb!
                if not n_beam_ok and n_bomb_ok:
                    if abs(dx) > 22:
                        if is_morphed_now:
                            act = buttons("RIGHT" if dx > 0 else "LEFT")
                        else:
                            act = buttons("RIGHT" if dx > 0 else "LEFT")
                    elif not is_morphed_now:
                        act = buttons("DOWN") if (f_idx % 6 < 2) else idle_action()
                    else:
                        act = buttons("X") if (f_idx % 20 < 2) else idle_action()
                    session.step(act, "farm_kill_shoot")
                    continue

                # Pipe spawner seated in pipe: stand ~40-72px beside it (outside SM's ~32px
                # spawn-block radius and inside its ~112px activation zone) ready to shoot!
                if n_is_pipe and n_burrowed:
                    if is_crouched or is_morphed_now:
                        act = buttons("UP")
                    elif abs(dx) < 38:
                        move_dir = "RIGHT" if dx <= 0 else "LEFT"
                        act = buttons(move_dir)
                    elif abs(dx) > 72:
                        move_dir = "RIGHT" if dx > 0 else "LEFT"
                        act = buttons(move_dir)
                    else:
                        # Face the pipe and tap Beam ready for emergence
                        want_r = dx >= 0
                        pose_now = int(cur_st.pose)
                        facing_ok = (pose_now in (0x01, 0x09, 0x25) if want_r else pose_now in (0x02, 0x0A, 0x26))
                        if not facing_ok:
                            act = buttons("RIGHT" if want_r else "LEFT")
                        else:
                            act = buttons("X") if (f_idx % 5 < 2) else idle_action()
                    session.step(act, "farm_kill_shoot")
                    continue

                # Kago hive (0xE7FF): stand ~36-52px away on level ground and fire standing Beam continuously!
                if n_is_custom:
                    if is_crouched or is_morphed_now:
                        act = buttons("UP")
                    elif abs(dx) < 26:
                        act = buttons("LEFT" if dx >= 0 else "RIGHT")
                    elif abs(dx) > 64:
                        act = buttons("RIGHT" if dx >= 0 else "LEFT")
                    else:
                        want_r = dx >= 0
                        pose_now = int(cur_st.pose)
                        facing_ok = (
                            pose_now in (0x01, 0x09, 0x25, 0x49, 0x89)
                            if want_r
                            else pose_now in (0x02, 0x0A, 0x26, 0x4A, 0x8A)
                        )
                        if not facing_ok:
                            act = buttons("RIGHT" if want_r else "LEFT")
                        else:
                            act = buttons("X") if (f_idx % 5 < 2) else idle_action()
                    session.step(act, "farm_kill_shoot")
                    continue

                # Low floor enemies (Puyo, Sciser, Viola) sit at y = samus_y + 8..26:
                # crouching fires horizontally straight through their hitbox from any X distance.
                want_crouch_lane = (
                    not n_burrowed
                    and int(cur_st.vertical_direction) == 0
                    and 8 <= dy <= 26
                    and 22 <= abs(dx) <= 110
                )
                close_x = 32 if dy >= 8 else (24 if dy < -32 else 52)
                if n_burrowed:
                    if is_crouched or is_morphed_now:
                        act = buttons("UP")
                    else:
                        bait_dir = "RIGHT" if dx >= 0 else "LEFT"
                        act = buttons(bait_dir, "X") if (f_idx % 8 < 2) else buttons(bait_dir)
                elif abs(dx) < (30 if int(getattr(nearest, "hp", 0)) >= 150 else 20) and abs(dy) < 28:
                    move_dir = "LEFT" if dx >= 0 else "RIGHT"
                    act = buttons(move_dir, "X") if (f_idx % 4 < 2) else buttons(move_dir)
                elif want_crouch_lane:
                    want_right = dx >= 0
                    pose_now = int(cur_st.pose)
                    facing_ok = (pose_now in (0x01, 0x27, 0x3B) if want_right else pose_now in (0x02, 0x28, 0x3C))
                    if not facing_ok:
                        act = buttons("RIGHT" if want_right else "LEFT")
                    elif not is_crouched:
                        act = buttons("DOWN")
                    else:
                        act = buttons("X") if (f_idx % 4 < 2) else idle_action()
                elif abs(dx) > close_x:
                    if is_crouched or is_morphed_now:
                        act = buttons("UP")
                    else:
                        want_jump = dy < -40 and (f_idx % 24) < 10
                        want_fire = (f_idx % 4) < 2
                        act = _aim_shoot_chord(dx, dy, fire=want_fire, jump=want_jump, hold_dir=True)
                else:
                    if is_crouched or is_morphed_now:
                        act = buttons("UP")
                    else:
                        want_jump = dy < -40 and (f_idx % 24) < 10
                        want_fire = (f_idx % 4) < 2
                        act = _aim_shoot_chord(
                            dx, dy, fire=want_fire, jump=want_jump, hold_dir=(f_idx % 8 == 0),
                        )
                session.step(act, "farm_kill_shoot")

            if _is_low_state(session.state):
                _stand_up(session, max_frames=16)

            # Wait for enemy death explosion ($F345, ~35-45f; Kago multi-drop burst ~48f) to materialize.
            drops_live: list[Any] = []
            if killed_or_dropped:
                wait_limit = 72 if is_custom_target else 64
                for wait_i in range(wait_limit):
                    wram = _ram_bytes(session)
                    drops_live = _live_drops_all(wram)
                    if drops_live and (
                        not is_custom_target
                        or want_idx is None
                        or any(int(d[0]) == want_idx for d in drops_live)
                    ):
                        break
                    if (
                        not is_custom_target
                        and wait_i >= 18
                        and wram is not None
                        and not beam.has_pending_enemy_drop(wram)
                    ):
                        break
                    session.step(idle_action(), "farm_kill_drop_wait")
                # Kago explodes into multiple drops right at its position: sweep across it if none appeared yet.
                if is_custom_target and not drops_live:
                    lx_k = last_target_pos[0]
                    for _sw in range(45):
                        cur_st = _sync_session(session)
                        if _resource_gained(st0, cur_st, resource) >= max(1, int(target_gain)):
                            break
                        drops_live = _live_drops_all(_ram_bytes(session))
                        if drops_live:
                            break
                        if int(cur_st.samus_x) < lx_k - 4:
                            session.step(buttons("RIGHT"), "farm_kill_collect")
                        elif int(cur_st.samus_x) > lx_k + 4:
                            session.step(buttons("LEFT"), "farm_kill_collect")
                        else:
                            session.step(idle_action(), "farm_kill_drop_wait")

            # Collect drops: fast reactive drop-chasing first (zero beam overhead),
            # falling back to beam.sweep_drops offline only when a matching drop wasn't reached.
            if drops_live:
                matching = [d for d in drops_live if want_idx is None or int(d[0]) == want_idx]
                if matching:
                    for col_i in range(120):
                        if _deadline_exceeded(deadline):
                            break
                        cur_st = _sync_session(session)
                        if int(cur_st.room_id) != start_room or int(cur_st.health) <= 0:
                            break
                        if _resource_gained(st0, cur_st, resource) >= max(1, int(target_gain)):
                            break
                        wram = _ram_bytes(session)
                        cur_drops = _live_drops_all(wram)
                        if not cur_drops:
                            break
                        _rk, dx_p, dy_p = min(
                            cur_drops,
                            key=lambda d: (
                                0 if (want_idx is None or int(d[0]) == want_idx) else 1,
                                math.hypot(int(d[1]) - int(cur_st.samus_x), int(d[2]) - int(cur_st.samus_y)),
                            ),
                        )
                        btns: list[str] = []
                        if int(dx_p) > int(cur_st.samus_x) + 4:
                            btns.append("RIGHT")
                        elif int(dx_p) < int(cur_st.samus_x) - 4:
                            btns.append("LEFT")
                        if int(dy_p) < int(cur_st.samus_y) - 10 and (col_i % 16) < 12:
                            btns.append("A")
                        session.step(buttons(*btns) if btns else idle_action(), "farm_kill_collect")
                    cur_st = _sync_session(session)
                    if (
                        not live_mode
                        and _resource_gained(st0, cur_st, resource) < max(1, int(target_gain))
                        and _live_drops_all(_ram_bytes(session))
                    ):
                        try:
                            beam.sweep_drops(
                                session,
                                label=label,
                                exit_x=int(session.state.samus_x),
                                width=int(width),
                                spawn_wait=20,
                                max_frames=min(240, max(120, int(max_frames_per_cycle))),
                                jobs=int(jobs),
                                rom_path=use_rom,
                                include_enemy_drops=True,
                                **_deadline_kwargs(beam.sweep_drops, deadline),
                            )
                        except Exception:
                            pass

            cur_st = _sync_session(session)
            attempt_gained = _resource_gained(st0, cur_st, resource)
            if attempt_gained >= max(1, int(target_gain)):
                return attempt_gained, any_combat_progress, any_killed, has_pipe, None

        return attempt_gained, any_combat_progress, any_killed, has_pipe, None

    if live_mode:
        delay_schedule: tuple[int, ...] = (0,)
    elif resource in ("PowerBomb", "Super"):
        delay_schedule = (0, 5, 11, 17, 23, 31, 41, 53, 67, 79, 97, 113, 131, 149, 173, 199)
    else:
        delay_schedule = (0, 5, 11, 17, 23, 31, 41, 53)

    total_gained = 0
    for idx_d, delay_f in enumerate(delay_schedule):
        if idx_d > 0 and pre_snap is not None:
            _restore_snapshot(session, pre_snap, frame0)
        gained, progress, killed_any, saw_pipe, abort_reason = _run_attempt(delay_f)
        if abort_reason is not None:
            return _abort(abort_reason)
        total_gained = gained
        if total_gained >= max(1, int(target_gain)):
            used = max(0, int(getattr(session, "frame", frame0)) - frame0)
            return True, used, f"farm_kill:{resource}+{total_gained}"
        if total_gained > 0:
            used = max(0, int(getattr(session, "frame", frame0)) - frame0)
            return True, used, f"farm_kill:{resource}+{total_gained}"
        # If the first attempt had no pipe spawners and dealt zero damage / killed nothing,
        # RNG delays won't help; also stop early if enemies never die across the first 3 delays.
        if (idx_d == 0 and not progress and not saw_pipe) or (idx_d >= 2 and not killed_any and not saw_pipe):
            break

    used = max(0, int(getattr(session, "frame", frame0)) - frame0)
    if not live_mode and pre_snap is not None:
        _restore_snapshot(session, pre_snap, frame0)
        return False, 0, "no_resource_gained"
    return False, used, "no_resource_gained"


def farm_health_or_ammo(
    session: Any,
    exit_x: int | None = None,
    *,
    rom_path: str | None = None,
    width: int = 96,
    spawn_wait: int = 120,
    max_frames: int = 500,
    jobs: int = 0,
    label: str = "maprando_drops",
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Map-Rando-safe wrapper around :func:`beam.sweep_drops` with snapshot recovery."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"

    st = _sync_session(session)
    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)
    pre_snap, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    # In large rooms (e.g. Big Pink n9), approach the nearest live enemy before sweeping drops.
    nav_used = 0
    sweep_exit_x = int(st.samus_x) if exit_x is None else int(exit_x)
    if (exit_x is None or int(exit_x) == int(st.samus_x)) and not _deadline_exceeded(deadline):
        ram_buf = _ram_bytes(session)
        live_enemies = [e for e in (enemies_from_ram(ram_buf) if ram_buf is not None else ()) if e.hp > 0]
        if live_enemies:
            nearest = min(live_enemies, key=lambda e: math.hypot(e.x - st.samus_x, e.y - st.samus_y))
            if math.hypot(nearest.x - st.samus_x, nearest.y - st.samus_y) > 180.0:
                from super_metroid.maprando import reactive_nav

                r_nav = reactive_nav.run_reactive_nav(
                    session, (int(nearest.x), int(nearest.y)), goal_kind="region", goal_radius_px=96.0,
                    max_frames=min(720, max(360, max_frames)), stall_frames=240,
                    restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
                )
                if r_nav.reached and int(session.state.room_id) == int(st.room_id) and int(session.state.health) > 0:
                    nav_used = max(0, int(getattr(session, "frame", frame0)) - frame0)
                    sweep_exit_x = int(session.state.samus_x)
                else:
                    _restore_snapshot(session, pre_snap, frame0)
    try:
        used = int(
            beam.sweep_drops(
                session,
                label=label,
                exit_x=sweep_exit_x,
                width=int(width),
                spawn_wait=int(spawn_wait),
                max_frames=int(max_frames),
                jobs=int(jobs),
                rom_path=use_rom,
                include_enemy_drops=True,
                **_deadline_kwargs(beam.sweep_drops, deadline),
            )
        )
    except Exception as exc:
        _restore_snapshot(session, pre_snap, frame0)
        if _deadline_exceeded(deadline):
            return False, 0, "deadline_exceeded"
        return False, 0, f"sweep_failed:{type(exc).__name__}"

    if used <= 0:
        _restore_snapshot(session, pre_snap, frame0)
        return False, 0, "deadline_exceeded" if _deadline_exceeded(deadline) else "no_drops"
    return True, nav_used + used, "ok"


__all__ = [
    "WALL_JUMP_CHORDS", "WEAPON_BEAM", "WEAPON_GRAPPLE", "WEAPON_MISSILE", "WEAPON_POWER_BOMB",
    "WEAPON_SUPER", "WEAPON_XRAY", "board_and_ride_elevator", "boosted_run_to", "build_wall_jump_chords",
    "clear_corridor_blocker_enemy", "climb_wrecked_ship_basement", "clear_gray_door_room", "clear_landing_site_bomb_wall", "clear_pb_wall_nearby", "climb_pb_morph_chimney", "climb_wall_jump_leg", "cross_big_boy_room", "ride_bowling_chozo_statue",
    "elevator_boarding_position", "elevator_direction_for_node", "enter_elevated_bomb_tunnel",
    "ensure_weapon_selected", "farm_health_or_ammo", "farm_kill", "is_elevator_node", "is_refill_node", "leave_door_with_runway", "open_green_gate_switch",
    "open_locked_door_at_cap", "run_waterway_speed_corridor", "shinespark_landing_site_east_upper", "shinespark_landing_site_west_upper",
    "shoot_floor_hatch", "spark_up_runway", "spark_up_speed_ceiling", "use_refill_station",
]
