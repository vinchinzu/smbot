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
_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_NORMAL = 0xE695
_SAMUS_INPUT_CARRIED = 0xE713
_ADDR_MESSAGE_BOX_INDEX = 0x1C1F
_ADDR_ROOM_KILL_TARGET = 0x0E52
_ENEMY_ELEVATOR = 0xD73F

_ROOM_LANDING_SITE = 0x91F8
_ROOM_CRAB_HOLE = 0xD21C
_ROOM_MAIN_STREET = 0xCFC9
_ROOM_AQUEDUCT = 0xD5A7
_ROOM_BOTWOON_ETANK = 0xD7E4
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


def _is_standing_pose(pose: int) -> bool:
    return not is_morph(pose) and pose not in CROUCH_POSES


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
    while frames < max_frames and not _is_standing_pose(int(session.state.pose)):
        _step(session, "UP", reason="skill_stand_up")
        frames += 1
        if frames < max_frames and not _is_standing_pose(int(session.state.pose)):
            _step(session, reason="skill_stand_gap")
            frames += 1
    return _is_standing_pose(int(session.state.pose)), frames


def _morph_down(session: Any, max_frames: int = 36) -> tuple[bool, int]:
    frames = 0
    while frames < max_frames and not is_morph(int(session.state.pose)):
        for btn, n in ((("DOWN",), 2), ((), 2), (("DOWN",), 3), ((), 5)):
            used = _step_for(
                session,
                min(n, max_frames - frames),
                *btn,
                stop=lambda: is_morph(int(session.state.pose)),
                reason="skill_morph",
            )
            frames += used
            if frames >= max_frames or is_morph(int(session.state.pose)):
                break
    return is_morph(int(session.state.pose)), frames


def _wait_door_transition(
    session: Any,
    start_room_id: int,
    *,
    max_frames: int = 320,
    settle_frames: int = 2,
    deadline: float | None = None,
) -> tuple[bool, int]:
    frames = 0
    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, frames
        st = session.state
        if int(st.room_id) != start_room_id and int(st.game_state) == ram.GS_ORDINARY and int(st.door_transition) == 0:
            frames += _step_for(session, settle_frames, reason="skill_door_settle")
            return True, frames
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames
        _step(session, reason="skill_door_wait")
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

    gap = 32 if target_weapon == WEAPON_SUPER else (10 if target_weapon == WEAPON_MISSILE else 12)
    max_shots = 2 if target_weapon == WEAPON_SUPER else (6 if target_weapon == WEAPON_MISSILE else 8)
    shots = 0
    while frames < max_frames and not _opened() and shots < max_shots and not _deadline_exceeded(deadline):
        if not _has_weapon_item(session.state, target_weapon):
            break
        if int(session.state.selected_item) != target_weapon:
            ok_s, u = ensure_weapon_selected(session, target_weapon, max_frames=min(20, max_frames - frames))
            frames += u
            if not ok_s:
                break
        _, aim_btns = _aim_buttons_for_cap(session.state, cap_px, door_direction)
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


def _elevator_started(st: ram.SuperMetroidState, start_room_id: int) -> bool:
    return (
        int(st.room_id) != start_room_id
        or int(st.pose) == POSE_ELEVATOR
        or int(st.door_transition) != 0
        or int(st.game_state) != ram.GS_ORDINARY
    )


def board_and_ride_elevator(
    session: Any,
    pad_px: tuple[int, int],
    start_room_id: int,
    *,
    direction: str | None = None,
    max_align_frames: int = 120,
    max_ride_frames: int = 640,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Align onto an elevator pad, press DOWN/UP from full rest, and ride to the destination room."""
    frames = align_used = 0
    pad_x, tol, triggered = int(pad_px[0]), 4, False
    try_order = ("UP", "DOWN") if (direction or "").strip().upper() == "UP" else ("DOWN", "UP")

    while align_used < max_align_frames and not triggered:
        if _deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        st = session.state
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames, "dead"
        if _elevator_started(st, start_room_id):
            triggered = True
            break
        if not _is_standing_pose(int(st.pose)):
            _, u = _stand_up(session, max_frames=min(16, max_align_frames - align_used))
            frames += u
            align_used += u
            continue
        dx = pad_x - int(st.samus_x)
        if abs(dx) > tol:
            _step(session, "RIGHT" if dx > 0 else "LEFT", reason="skill_elev_align")
            frames += 1
            align_used += 1
            if abs(dx) <= 14 and align_used < max_align_frames:
                _step(session, reason="skill_elev_brake")
                frames += 1
                align_used += 1
            continue
        if not _is_standing_at_rest(st):
            _step(session, reason="skill_elev_rest")
            frames += 1
            align_used += 1
            continue

        for trig in try_order:
            if align_used >= max_align_frames or _deadline_exceeded(deadline):
                break
            if not _is_standing_at_rest(session.state):
                _, u = _stand_up(session, max_frames=min(12, max_align_frames - align_used))
                frames += u
                align_used += u
                u2 = _step_for(
                    session, max_align_frames - align_used, stop=lambda: _is_standing_at_rest(session.state), reason="skill_elev_rest2"
                )
                frames += u2
                align_used += u2
            if align_used >= max_align_frames:
                break
            # The elevator sees the standing pose on the next frame.
            _step(session, reason="skill_elev_register_rest")
            frames += 1
            align_used += 1
            u3 = _step_for(
                session,
                min(10, max_align_frames - align_used),
                trig,
                stop=lambda: _elevator_started(session.state, start_room_id),
                reason=f"skill_elev_{trig.lower()}",
            )
            frames += u3
            align_used += u3
            if _elevator_started(session.state, start_room_id):
                triggered = True
                break
            u4 = _step_for(
                session,
                min(4, max_align_frames - align_used),
                stop=lambda: _elevator_started(session.state, start_room_id),
                reason="skill_elev_check",
            )
            frames += u4
            align_used += u4
            if _elevator_started(session.state, start_room_id):
                triggered = True
                break

        if not triggered and abs(pad_x - int(session.state.samus_x)) <= tol:
            break

    if _deadline_exceeded(deadline):
        return False, frames, "deadline_exceeded"
    if not triggered:
        return False, frames, "elevator_not_triggered"

    stable_y, last_y = 0, -1
    for _ in range(max_ride_frames):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        st = session.state
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, frames, "dead"
        # A descending arrival can have ordinary game state and pose 0 while
        # the platform is still carrying Samus through the destination shaft.
        if (
            int(st.room_id) != start_room_id and int(st.game_state) == ram.GS_ORDINARY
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

    return False, frames, "elevator_ride_timeout"


# ---------------------------------------------------------------------------
# 3. Single-wall / spire wall-jump climbing skill
# ---------------------------------------------------------------------------


def build_wall_jump_chords(*, include_shoot: bool = False, include_morph: bool = False) -> tuple[str, ...]:
    """Return a wall-jump-friendly chord palette for :class:`beam.BeamSpec`."""
    chords = list(WALL_JUMP_CHORDS)
    if include_shoot:
        chords.extend(("L+X", "R+X", "L+B+X", "R+B+X"))
    if include_morph:
        chords.extend(("D/-/-", "D+A", "U/-/-"))
    return tuple(dict.fromkeys(chords))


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
    pre_snap = env.em.get_state()
    pre_frame = int(getattr(session, "frame", 0))

    wall_cap = time.monotonic() + 1.0
    if deadline is not None:
        wall_cap = min(wall_cap, deadline)
    max_frames_trial = min(max_frames, 420)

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
        for d in (16, 32, 48, 64)
    )
    wall_right = any(
        0 <= (probe_x + d) // 16 < clipdata.width
        and int(clipdata.clip[min(clipdata.height - 1, probe_y // 16), (probe_x + d) // 16]) not in (0x0, 0x9)
        for d in (16, 32, 48, 64)
    )
    if wall_left and wall_right:
        trials: tuple[tuple[str, str, int], ...] = (
            ("chimney", "LEFT", 0),
            ("chimney", "RIGHT", 0),
            ("single", "RIGHT", 8),
            ("single", "LEFT", 8),
            ("single", "RIGHT", 5),
            ("single", "LEFT", 5),
        )
    elif wall_right:
        trials = (
            ("single", "RIGHT", 8),
            ("single", "RIGHT", 5),
            ("single", "RIGHT", 11),
            ("chimney", "RIGHT", 0),
            ("chimney", "LEFT", 0),
            ("single", "LEFT", 8),
        )
    else:
        trials = (
            ("single", "LEFT", 8),
            ("single", "LEFT", 5),
            ("single", "LEFT", 11),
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
            return (
                bool(getattr(st_cur, "dead", False))
                or int(st_cur.health) <= 0
                or int(st_cur.health) < start_health - 30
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
        reached_top = False
        best_y = int(session.state.samus_y)
        no_climb_frames = 0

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
                if no_climb_frames >= 110 and cur_y > tgt_y + 28:
                    break
            if cur_y <= tgt_y + 28:
                if goal_kind == "region" and abs(cur_x - tgt_x) <= 44 and abs(cur_y - tgt_y) <= 44:
                    if nav_meta is not None and last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(last_in_room_px)
                        nav_meta["wj_tier"] = "closed_loop"
                    return True, frames, "ok"
                if goal_kind == "door" and cur_y <= tgt_y + 4:
                    reached_top = True
                    break

            same_x_count = same_x_count + 1 if cur_x == prev_x else 0
            prev_x = cur_x
            if kick_cooldown > 0:
                kick_cooldown -= 1

            pose = int(st.pose)
            vdir = int(st.vertical_direction)
            yspd = int(st.velocity_y)

            # Once above the top lip on a region leg, steer/run straight onto the top platform.
            if cur_y <= tgt_y + 28 and goal_kind == "region":
                steer = "RIGHT" if tgt_x >= cur_x else "LEFT"
                if vdir == 0 and yspd == 0:
                    _emit(steer, "B", reason="skill_wj_cl_top_run")
                    prev_a_held = False
                else:
                    _emit(steer, "B", "A", reason="skill_wj_cl_top")
                    prev_a_held = True
                continue

            # Wall-jump latch poses: 0x83 faces RIGHT (kicks RIGHT off left wall),
            # 0x84 faces LEFT (kicks LEFT off right wall). Respect kick_cooldown so we
            # never spam kicks while falling in mid-air.
            if pose in (0x83, 0x84) and kick_cooldown == 0:
                away = "RIGHT" if pose == 0x83 else "LEFT"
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
                        turn_rem = 7
                else:
                    turn_dir = away
                    turn_rem = max(0, single_turn_f - 1)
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
                        turn_rem = 7
                else:
                    turn_dir = release_dir
                    turn_rem = max(0, single_turn_f - 1)
                _emit(release_dir, "A", reason="skill_wj_cl_kick2")
                prev_a_held = True
                continue

            if vdir == 0 and yspd == 0:
                turn_rem = 0
                kick_cooldown = 0
                if not _is_standing_pose(pose):
                    _emit("UP", reason="skill_wj_cl_stand")
                    prev_a_held = False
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

            if (
                pose in (0x19, 0x1A)
                and same_x_count >= 1
                and kick_cooldown == 0
                and _has_wall_adjacent(clipdata, cur_x, cur_y, push_dir)
            ):
                away = "LEFT" if push_dir == "RIGHT" else "RIGHT"
                release_dir = away
                release_rem = 1
                _emit(away, reason="skill_wj_cl_rel0")
                prev_a_held = False
                continue

            if cur_y <= tgt_y + 28 and goal_kind == "region":
                steer = "RIGHT" if tgt_x >= cur_x else "LEFT"
                _emit(steer, "A", reason="skill_wj_cl_top")
                prev_a_held = True
            else:
                _emit(push_dir, "A", reason="skill_wj_cl_air")
                prev_a_held = True

        if reached_top and goal_kind == "door":
            door_a_held = prev_a_held
            for d_i in range(140):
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

    _restore_snapshot(session, pre_snap, pre_frame)
    return False, 0, "closed_loop_no_hit"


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

    narrow_tall_shaft = (
        clipdata is not None
        and clipdata.width <= 24
        and (int(st.samus_y) - int(tgt_px[1])) >= 400
    )
    eff_simplify_eps = min(simplify_eps, 20.0) if narrow_tall_shaft else simplify_eps
    use_obs_clip = clipdata is not None and narrow_tall_shaft
    anchored = _anchor_guide(
        guide,
        (int(st.samus_x), int(st.samus_y)),
        tgt_px,
        simplify_eps=eff_simplify_eps,
        clip=clipdata.clip if use_obs_clip else None,
        bts=clipdata.bts if use_obs_clip else None,
    )

    if (
        clipdata is not None
        and not overhead_blocks
        and goal_kind in ("door", "region")
        and goal is None
        and not include_shoot
        and int(st.samus_y) - int(tgt_px[1]) >= 48
    ):
        cl_ok, cl_frames, cl_detail = _try_closed_loop_walljump_climb(
            session,
            anchored,
            tgt_px,
            goal_kind=goal_kind,
            clipdata=clipdata,
            max_frames=max_frames,
            deadline=deadline,
            nav_meta=nav_meta,
        )
        if cl_ok:
            return True, cl_frames, cl_detail
        if _deadline_exceeded(deadline):
            return False, 0, "deadline_exceeded"
        st = _sync_session(session)

    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)

    if include_shoot:
        chords = build_wall_jump_chords(include_shoot=True)
    elif goal_kind == "door":
        chords = build_wall_jump_chords(include_shoot=False)
        ref_x = anchored[-2][0] if len(anchored) >= 2 else int(st.samus_x)
        if tgt_px[0] > ref_x + 16:
            door_shoots: tuple[str, ...] = ("R+X",)
        elif tgt_px[0] < ref_x - 16:
            door_shoots = ("L+X",)
        else:
            door_shoots = ("L+X", "R+X")
        chords = tuple(dict.fromkeys((*chords, *door_shoots)))
    else:
        chords = build_wall_jump_chords(include_shoot=False)
    if include_shoot and goal_kind == "item" and "X" not in chords:
        chords += ("X",)
    if overhead_blocks and "U+X" not in chords:
        chords += ("U+X",)

    complex_shaft = len(anchored) >= 7 and (
        clipdata is None
        or (clipdata.width <= 24 and (int(st.samus_y) - int(tgt_px[1])) >= 400)
    )
    eff_max_drop = max(max_drop, 152) if complex_shaft else max_drop
    eff_miss_cost = 12.0 if complex_shaft else 25.0
    eff_footing_quota = 0.45 if complex_shaft else 0.25
    eff_tube = max(tube, 112.0) if complex_shaft else tube
    eff_stall_depths = max(stall_depths, 65) if complex_shaft else stall_depths

    pad = 56 if goal_kind == "door" else (48 if goal_kind == "item" else 40)
    spec_goal = goal if goal is not None else ("door" if goal_kind == "door" else "region")
    watch = ((ADDR_PROJECTILE_COUNT, 1),) if (overhead_blocks or (include_shoot and goal_kind == "item")) else ()
    spec = beam.BeamSpec(
        room=start_room_id,
        guide=anchored,
        chords=chords,
        watch=watch,
        reward=tuple((addr, 4096, 0, 120.0) for addr in overhead_blocks),
        goal_x=(tgt_px[0] - pad, tgt_px[0] + pad),
        goal_y=(tgt_px[1] - pad, tgt_px[1] + pad),
        goal=spec_goal,
        goal_items=goal_items,
        goal_words=goal_words,
        chunk=3,
        width=width,
        tube=eff_tube,
        max_damage=max(1, int(st.health) - 20) if int(st.health) > 20 else max(1, int(st.health) - 1),
        max_frames=max_frames,
        extra_frames=0,
        jobs=jobs,
        max_drop=eff_max_drop,
        miss_cost=eff_miss_cost,
        footing_quota=eff_footing_quota,
        segment_climbing=True,
        lookahead_segs=6,
        rom_path=use_rom,
        stall_depths=eff_stall_depths,
    )

    pre_snap = env.em.get_state()
    pre_frame = int(getattr(session, "frame", 0))
    hits = beam.beam_search(
        pre_snap, spec, keep=1, rom_path=use_rom, log=log, **_deadline_kwargs(beam.beam_search, deadline)
    )
    if not hits:
        _restore_snapshot(session, pre_snap, pre_frame)
        return False, 0, "deadline_exceeded" if _deadline_exceeded(deadline) else "wall_jump_no_hit"

    total_frames = 0
    last_px: tuple[int, int] | None = None
    for row in hits[0].actions:
        st_cur = session.step(row, "skill_wall_jump")
        total_frames += 1
        if int(st_cur.room_id) == start_room_id and int(st_cur.game_state) == ram.GS_ORDINARY:
            last_px = (int(st_cur.samus_x), int(st_cur.samus_y))
    if nav_meta is not None and last_px is not None:
        nav_meta["last_in_room_px"] = list(last_px)

    if goal_kind == "door":
        ok_door, wait_frames = _wait_door_transition(session, start_room_id, deadline=deadline)
        total_frames += wait_frames
        if not ok_door:
            _restore_snapshot(session, pre_snap, pre_frame)
            return False, 0, "deadline_exceeded" if _deadline_exceeded(deadline) else "wall_jump_door_timeout"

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

    frames, pad_x, pad_y, docked = 0, int(pad_px[0]), int(pad_px[1]), False
    last_x = int(st.samus_x)
    stuck_x_frames = 0
    dock_wait_frames = 0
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
        if not _is_standing_pose(int(st.pose)):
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
            _step(session, *(("RIGHT" if dx > 0 else "LEFT",) if abs(dx) > 2 else ()), reason="skill_station")
            frames += 1

    if controllable() and _refill_satisfied(session.state, kind):
        return True, frames, "ok"
    return False, frames, "refill_timeout"


# ---------------------------------------------------------------------------
# 5. Room obstacle and gray-door wrappers
# ---------------------------------------------------------------------------


def clear_landing_site_bomb_wall(
    session: Any, target_px: tuple[int, int], *, deadline: float | None = None,
) -> int:
    """Cross the Gauntlet wall and hand off to navigation in the same room."""
    from super_metroid.routes.controller_common import hold, unmorph, wait_until
    from super_metroid.routes.kpdr.gauntlet.landing_to_gauntlet import (
        bomb_gauntlet_wall, play_landing_to_gauntlet,
    )
    from super_metroid.routes.skills.geometry import PhaseStop

    state = session.state
    upper_east = state.samus_x >= 1900 and state.samus_y < 510
    westbound = target_px[0] <= 32 and 624 <= target_px[1] <= 672 and (
        upper_east or state.samus_y >= 1100
    )
    eastbound = state.samus_x <= 100 and 600 <= state.samus_y <= 700 and target_px[0] > 657
    if state.room_id != _ROOM_LANDING_SITE or not (westbound or eastbound):
        return 0
    snapshot, frame = session.env.em.get_state(), session.frame
    try:
        if westbound:
            if upper_east:
                # Drop from the east runway to the open floor. The cliff face
                # has no footing at bomb height, so arrive on a bomb-hop cycle.
                _step_for(
                    session, 600, "LEFT", "B", reason="landing_bomb_wall_runway",
                    stop=lambda: session.state.samus_x <= 864
                    or session.state.room_id != _ROOM_LANDING_SITE
                    or session.state.health <= 0 or _deadline_exceeded(deadline),
                )
                st = session.state
                if (
                    st.room_id != _ROOM_LANDING_SITE or st.health <= 0
                    or st.samus_x > 864 or st.samus_y < 1100 or _deadline_exceeded(deadline)
                ):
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


def _climb_crab_hole_chute(session: Any, *, deadline: float | None) -> int:
    """Space Jump into the shaft and morph through its one-tile exit to the right."""
    from super_metroid.routes.controller_common import fly_gates, stand_fully

    snapshot, frame = session.env.em.get_state(), session.frame
    try:
        # Center the spin jump before rising. Start the morph while still
        # ascending so the ball fits between the roof and the right ledge.
        fly_gates(
            session, [(127, 322)], label="crab_hole_chute", fall_speed=1, cut_vy=2,
            timeout=190, x_tol=1, allowed_rooms=(_ROOM_CRAB_HOLE,),
            stop_when=lambda st: _deadline_exceeded(deadline),
        )
        fly_gates(
            session, [(127, 206)], label="crab_hole_chute", fall_speed=1, cut_vy=2,
            timeout=190, x_tol=1, allowed_rooms=(_ROOM_CRAB_HOLE,),
            stop_when=lambda st: st.samus_y <= 223 or _deadline_exceeded(deadline),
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
                if state.room_id == _ROOM_CRAB_HOLE and state.samus_y <= 208 and state.health > 0:
                    return session.frame - frame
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


def search_ceiling_hatch(
    session: Any, target_px: tuple[int, int], *, rom_path: str | None, jobs: int,
    deadline: float | None, log: Callable[[str], None] | None,
) -> int:
    """Jump and shoot through a ceiling hatch from a settled approach leg."""
    st = session.state
    x, y = target_px
    frame, start = session.frame, session.env.em.get_state()
    spec = beam.BeamSpec(
        room=st.room_id, guide=((st.samus_x, st.samus_y), (x - 1, y + 88), (x - 1, y + 56), (x - 1, y)),
        chords=("-", "L", "R", "A", "R+A", "L+A", "U+A", "U+X", "U+A+X",
                "U+L+A+X", "U+R+A+X", "U+L+X", "U+R+X"),
        goal="door", goal_x=(x - 36, x + 34), goal_y=(max(0, y - 8), y + 72),
        width=140, tube=54, max_frames=240, jobs=jobs, rom_path=rom_path,
        max_damage=min(12, st.health - 1), watch=((ADDR_PROJECTILE_COUNT, 1),),
        max_drop=64, miss_cost=24, footing_quota=0.2,
    )
    hits = beam.beam_search(start, spec, keep=1, log=log, **_deadline_kwargs(beam.beam_search, deadline))
    if hits:
        for action in hits[0].actions:
            session.step(action, "ceiling_hatch")
        ok, _ = _wait_door_transition(session, st.room_id, deadline=deadline)
        if ok:
            return session.frame - frame
    _restore_snapshot(session, start, frame)
    return 0


def spark_up_runway(
    session: Any, *, store_x: tuple[int, int], top_y: int, deadline: float | None,
) -> int:
    """Search crouch timing on a rightward runway and commit a vertical shinespark."""
    from super_metroid.routes.skills.shinespark import activate_shinespark, crouch_store

    env = session.env
    entry, entry_frame, room_id = env.em.get_state(), session.frame, session.state.room_id
    for _ in range(240):
        st = session.state
        if _deadline_exceeded(deadline) or st.room_id != room_id or st.health <= 0 or st.samus_x > store_x[1]:
            break
        if st.speed_boosting and st.vertical_direction == 0 and st.samus_x >= store_x[0]:
            candidate, candidate_frame = env.em.get_state(), session.frame
            if crouch_store(session, max_frames=4)["ok"]:
                activate_shinespark(session, "UP", hold_frames=18, travel_budget=54)
                leave = session.state
                if leave.room_id == room_id and leave.health > 0 and leave.samus_y <= top_y:
                    return session.frame - entry_frame
            _restore_snapshot(session, candidate, candidate_frame)
        _step(session, "RIGHT", "B", reason="spark_runway")
    _restore_snapshot(session, entry, entry_frame)
    return 0


def boosted_run_to(
    session: Any, target_x: int, *, short_charge: bool, cross_door: bool, deadline: float | None,
) -> int:
    """Search run-up lengths and bank the dash that reaches the far side."""
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    env = session.env
    snapshot, frame, room_id = env.em.get_state(), session.frame, session.state.room_id
    direction = "RIGHT" if target_x > session.state.samus_x else "LEFT"
    rightward = direction == "RIGHT"
    plans = (
        tuple(short_charge_plan(direction=direction, stutter=stutter) for stutter in (False, True))
        if short_charge else ((),)
    )
    budget = 350 if cross_door else 155
    for runup in range(0, 23, 2):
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
                            return session.frame - frame
                    break
                reached = st.samus_x >= target_x if rightward else st.samus_x <= target_x
                if not cross_door and reached and st.speed_boosting:
                    return session.frame - frame
                keys = (direction, "B", "X") if cross_door and tick % 10 < 4 else (direction, "B")
                _step(session, *keys, reason="boosted_dash")
            _restore_snapshot(session, snapshot, frame)
    return 0


def prepare_room_approach(
    session: Any, target_px: tuple[int, int], *, goal_kind: str,
    caps: InventoryCaps, needs_bomb: bool, deadline: float | None,
) -> tuple[str, int]:
    """Apply proven obstacle approaches before planning from the resulting pose."""
    st = session.state
    if st.room_id == _ROOM_LANDING_SITE and caps.morph and caps.bombs and needs_bomb:
        return "landing_site_bomb_wall", clear_landing_site_bomb_wall(session, target_px, deadline=deadline)
    if (
        st.room_id == _ROOM_MAIN_STREET and goal_kind == "item" and target_px == (360, 648)
        and st.samus_x >= 700 and 630 <= st.samus_y <= 670 and caps.morph and caps.bombs
        and st.equipped_items & ram.SPRING_BALL_MASK
    ):
        return "main_street_item_tunnel", _enter_main_street_item_tunnel(session, deadline=deadline)
    if (
        st.room_id == _ROOM_CRAB_HOLE and goal_kind == "door" and target_px == (248, 136)
        and st.samus_y >= 325 and caps.gravity and caps.space_jump and caps.morph
    ):
        return "crab_hole_chute", _climb_crab_hole_chute(session, deadline=deadline)
    if not (caps.gravity and caps.speed_booster):
        return "", 0
    if (
        goal_kind == "item" and st.room_id == _ROOM_AQUEDUCT and st.samus_x < 300 and 600 <= st.samus_y <= 675
        and target_px[0] >= 1150 and target_px[1] <= 175
    ):
        # Crouch braking carries Samus into the two-tile speed-block shaft.
        return "vertical_shinespark", spark_up_runway(session, store_x=(1090, 1140), top_y=112, deadline=deadline)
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
    try:
        used = int(
            beam.sweep_drops(
                session,
                label=label,
                exit_x=int(st.samus_x) if exit_x is None else int(exit_x),
                width=int(width),
                spawn_wait=int(spawn_wait),
                max_frames=int(max_frames),
                jobs=int(jobs),
                rom_path=use_rom,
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
    return True, used, "ok"


__all__ = [
    "WALL_JUMP_CHORDS", "WEAPON_BEAM", "WEAPON_GRAPPLE", "WEAPON_MISSILE", "WEAPON_POWER_BOMB",
    "WEAPON_SUPER", "WEAPON_XRAY", "board_and_ride_elevator", "boosted_run_to", "build_wall_jump_chords",
    "clear_gray_door_room", "clear_landing_site_bomb_wall", "climb_wall_jump_leg",
    "elevator_boarding_position", "elevator_direction_for_node",
    "ensure_weapon_selected", "farm_health_or_ammo", "is_elevator_node", "is_refill_node",
    "open_locked_door_at_cap", "shoot_floor_hatch", "spark_up_runway", "use_refill_station",
]
