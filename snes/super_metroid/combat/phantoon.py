"""Phantoon seat/window helpers, reactive fight, and lookahead search.

HP 2500 (Missile 100, Super 600 — enrages outside $D65C). Eye opens after
1 / 6 / 11 s (60 / 360 / 720f). Product spine fight is in ``phantoon_doppler``.
"""

from __future__ import annotations

import multiprocessing
import os
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

import numpy as np

from retro_harness.actions import snes_action
from super_metroid.combat.primitives import (
    ADDR_PROJ_ID, ADDR_PROJ_ILIST, ADDR_PROJ_X, ADDR_PROJ_Y,
    N_ENEMY_PROJECTILES, PICKUP_PROJ_ID, ensure_weapon, settle_standing,
)
from super_metroid.ram import GameplayPhase, SuperMetroidState, read_bank7e_wram, read_wram_u16
from super_metroid.routes.controller_common import is_morph, unmorph
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_PHANTOON = 0xCD13
WEAPON_BEAM = 0
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2
# Wrecked Ship boss bits ($7E:D82B); bit 0 = Phantoon. Low-WRAM
# env.get_ram() is 8 KiB and never contains this byte.
ADDR_WS_BOSS_BITS = 0xD82B
PHANTOON_BOSS_BIT = 0x01

# Left-corner floor seat (door-enter pin lands ~(39,124) p81 and falls in).
SEAT_X = 32
SEAT_X_MIN = 16
SEAT_X_MAX = 56
FLOOR_Y_MIN = 160
FLOOR_Y_MAX = 210

# Measured open-eye body maps (dump v3). 0xDEDD is intro/figure-8 closed.
VULNERABLE_SPRITEMAPS: frozenset[int] = frozenset({0xDEF1, 0xDEE7})

# Beam charge counter ($7E:0CD0). Full charge is 60; glow continues to 120.
ADDR_BEAM_CHARGE = 0x0CD0
CHARGE_FULL = 60

ADDR_ENEMY0_ID = 0x0F78
ADDR_ENEMY0_ILIST = 0x0F92
ADDR_ENEMY0_ITIMER = 0x0F94
ADDR_ENEMY0_PALETTE = 0x0F96
ADDR_ENEMY0_AI0 = 0x0FA8
ADDR_ENEMY0_AI1 = 0x0FAA
ADDR_ENEMY0_AI2 = 0x0FAC
ADDR_ENEMY0_FUNC = 0x0FB2
ENEMY_SLOT = 0x40
# Eye / tentacles / mouth are slots 1–3 (PJBoy bank $A7).
ADDR_EYE_ID = ADDR_ENEMY0_ID + ENEMY_SLOT
ADDR_EYE_X = 0x0F7A + ENEMY_SLOT
ADDR_EYE_Y = 0x0F7E + ENEMY_SLOT
ADDR_EYE_HP = 0x0F8C + ENEMY_SLOT
ADDR_EYE_SPRITEMAP = 0x0F8E + ENEMY_SLOT
ADDR_EYE_ILIST = 0x0F92 + ENEMY_SLOT

# Body IL ranges (current pointer walks through the list).
IL_BODY_INVULN = (0xCC41, 0xCC47)
IL_BODY_FULL = (0xCC47, 0xCC4D)
IL_BODY_EYE_HIT = (0xCC4D, 0xCC53)
# Eye slot IL: open anim + looking-around eyeball = damage window.
IL_EYE_OPEN = (0xCC53, 0xCC7B)
IL_EYE_LOOK = (0xCC9D, 0xCCD7)

FUNC_FIG8_VULN, FUNC_FIG8_SWOOP_TRIG, FUNC_SWOOP_OPAQUE = 0xD60D, 0xD65C, 0xD678
FUNC_RAIN_MAKE_VULN, FUNC_RAIN_VULN = 0xD767, 0xD788
VULNERABLE_FUNCS = frozenset({
    FUNC_FIG8_VULN, FUNC_FIG8_SWOOP_TRIG, FUNC_SWOOP_OPAQUE,
    FUNC_RAIN_MAKE_VULN, FUNC_RAIN_VULN,
})
RAIN_VULN_FUNCS = frozenset({FUNC_RAIN_MAKE_VULN, FUNC_RAIN_VULN})
FUNC_RAIN_START, FUNC_RAIN_MOVE, FUNC_RAIN_HIDE, FUNC_RAIN_NEXT = 0xD82A, 0xD73F, 0xD7D5, 0xD7F7
RAIN_PHASE_FUNCS = RAIN_VULN_FUNCS | frozenset({
    FUNC_RAIN_START, FUNC_RAIN_MOVE, FUNC_RAIN_HIDE, FUNC_RAIN_NEXT,
})

# Knockback / hit-stun only. Pose 81 is ordinary falling — keep jump held.
HURT_POSES = frozenset({83, 84, 109, 143, 158, 159, 160})


@dataclass(frozen=True)
class PhantoonStrategy:
    """Left-corner seat and open-eye geometry. Seat fields are the living ones."""

    seat_x: int = SEAT_X
    seat_x_min: int = SEAT_X_MIN
    seat_x_max: int = SEAT_X_MAX
    floor_y_min: int = FLOOR_Y_MIN
    floor_y_max: int = FLOOR_Y_MAX
    weapon: int = WEAPON_MISSILES
    shots_per_window: int = 2
    min_shots_to_fire: int = 1
    charge_full: int = CHARGE_FULL
    fire_standoff: int = 48
    fire_close_x: int = 16
    kite_x_max: int = 130
    skip_enemy_x: int = 155
    right_seat_x_min: int = 180
    right_seat_x: int = 220
    # Room wall is x≈219 — x≥230 is not reachable. Jump from the wall.
    right_jump_x: int = 216
    jump_hold_frames: int = 36
    charge_hold_frames: int = 70
    fire_release_frames: int = 2
    height_slop: int = 80
    # W1 charge chip was dy=41 (y=149 vs eye 108). W2 miss was dy=78 (y=174
    # vs eye 96) — still the floor hop. Release only in this band.
    release_dy_min: int = 28
    release_dy_max: int = 56
    max_fight_frames: int = 20_000
    boss_bit_grace_frames: int = 1_200
    window_timeout: int = 480


def _ram(env: Any) -> Any:
    if env is None:
        return None
    try:
        return env.get_ram()
    except Exception:
        return None


def _u16(ram: Any, address: int) -> int:
    if ram is None or len(ram) < address + 2:
        return 0
    return int(ram[address]) | (int(ram[address + 1]) << 8)


def _in_il(value: int, span: tuple[int, int]) -> bool:
    return span[0] <= value < span[1]


def enemy_extra(env: Any) -> dict[str, object]:
    """Phantoon body + eye-slot words (instruction list / function / AI)."""
    ram = _ram(env)
    func, body_il, eye_il = _u16(ram, ADDR_ENEMY0_FUNC), _u16(ram, ADDR_ENEMY0_ILIST), _u16(ram, ADDR_EYE_ILIST)
    return {
        "id": f"0x{_u16(ram, ADDR_ENEMY0_ID):04X}", "ilist": f"0x{body_il:04X}",
        "timer": _u16(ram, ADDR_ENEMY0_ITIMER), "palette": f"0x{_u16(ram, ADDR_ENEMY0_PALETTE):04X}",
        "ai0": f"0x{_u16(ram, ADDR_ENEMY0_AI0):04X}", "ai1": f"0x{_u16(ram, ADDR_ENEMY0_AI1):04X}",
        "ai2": f"0x{_u16(ram, ADDR_ENEMY0_AI2):04X}", "func": f"0x{func:04X}",
        "charge": _u16(ram, ADDR_BEAM_CHARGE), "eye_id": f"0x{_u16(ram, ADDR_EYE_ID):04X}",
        "eye_x": _u16(ram, ADDR_EYE_X), "eye_y": _u16(ram, ADDR_EYE_Y),
        "eye_hp": _u16(ram, ADDR_EYE_HP), "eye_spritemap": f"0x{_u16(ram, ADDR_EYE_SPRITEMAP):04X}",
        "eye_ilist": f"0x{eye_il:04X}", "func_vuln": func in VULNERABLE_FUNCS,
        "eye_il_open": _in_il(eye_il, IL_EYE_OPEN) or _in_il(eye_il, IL_EYE_LOOK),
        "body_eye_hit": _in_il(body_il, IL_BODY_EYE_HIT),
    }


def eye_open(state: SuperMetroidState, env: Any = None) -> bool:
    """True during a measured open-eye damage window."""
    if env is not None:
        extra = enemy_extra(env)
        return bool(extra["func_vuln"] or extra["eye_il_open"] or extra["body_eye_hit"])
    return int(state.enemy0_spritemap) in VULNERABLE_SPRITEMAPS


def seated(state: SuperMetroidState, strategy: PhantoonStrategy | None = None) -> bool:
    """Standing/crouching in the left-corner floor seat (not morph, not air)."""
    strat = strategy or PhantoonStrategy()
    if is_morph(int(state.pose)) or int(state.pose) in (81, 82, 164):
        return False
    return (
        strat.seat_x_min <= int(state.samus_x) <= strat.seat_x_max
        and strat.floor_y_min <= int(state.samus_y) <= strat.floor_y_max
    )


def eye_ilist_open(ilist: int) -> bool:
    """True when the eye-slot instruction list is the open/look window."""
    return _in_il(int(ilist), IL_EYE_OPEN) or _in_il(int(ilist), IL_EYE_LOOK)


def func_vulnerable(func: int) -> bool:
    """True when body function $0FB2 is a damage window."""
    return int(func) in VULNERABLE_FUNCS


def rain_vulnerable(func: int) -> bool:
    """True on flame-rain vuln ($D767 / $D788). Do not jump under the body."""
    return int(func) in RAIN_VULN_FUNCS


def rain_phase(func: int) -> bool:
    """True on the flame-rain cycle (D82A…). Morph in a corner; do not stand."""
    return int(func) in RAIN_PHASE_FUNCS


# Only rain (48, 96). (56, 113) jumped p83; (88, 64) crossed the body.
RAIN_FIRE_X_MAX = 56
RAIN_FIRE_Y_MIN = 88
RAIN_FIRE_Y_MAX = 104


def rain_charge_ok(enemy_x: int, enemy_y: int = 96, *, max_x: int = RAIN_FIRE_X_MAX) -> bool:
    """True only for rain park ≈(48, 96). Skip (56, 113) and (53, 82)."""
    return 0 < int(enemy_x) <= max_x and RAIN_FIRE_Y_MIN <= int(enemy_y) <= RAIN_FIRE_Y_MAX


def charge_window_ok(func: int, enemy_x: int, enemy_y: int = 96, *, skip_x: int = 155) -> bool:
    """W1 left fig-8 (~120) or rain (48, 96). Skip (53, 82) and x=219."""
    if right_park(enemy_x, skip_x=skip_x):
        return False
    if rain_phase(func):
        return rain_vulnerable(func) and rain_charge_ok(enemy_x, enemy_y)
    return 100 <= int(enemy_x) < skip_x


def right_park(enemy_x: int, *, skip_x: int = 155) -> bool:
    """True when the eye is on the right half (measured W2 fig-8 (203, 83))."""
    return int(enemy_x) >= skip_x


def _dead(session: ControllerSession) -> bool:
    st = session.state
    return int(st.health) == 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER


def _face_right(session: ControllerSession) -> None:
    if session.state.facing == 8:
        return
    hold(session, 1, "RIGHT", reason="phan_face")


def _flame_snipe_tap(session: ControllerSession, strategy: PhantoonStrategy) -> None:
    """Uncharged UP taps from the living seat (the policy that lived at 99)."""
    st = session.state
    if is_morph(int(st.pose)):
        try:
            unmorph(session)
        except Exception:
            hold(session, 1, reason="phan_farm_idle")
        return
    if int(st.selected_item) != WEAPON_BEAM:
        try:
            ensure_weapon(session, WEAPON_BEAM)
        except RuntimeError:
            hold(session, 1, reason="phan_farm_idle")
        return
    if int(st.samus_y) < strategy.floor_y_min:
        hold(session, 1, reason="phan_fall_in")
        return
    if int(st.pose) in HURT_POSES:
        hold(session, 1, reason="phan_hurt")
        return
    # Never A on skip — leftover jump poses idle until they land.
    if int(st.pose) in (21, 22, 25, 43, 44, 81, 82):
        hold(session, 1, reason="phan_farm_land")
        return
    if int(st.samus_x) > strategy.seat_x_max:
        hold(session, 1, "LEFT", reason="phan_farm_left")
        return
    names = ["RIGHT"] if int(st.facing) != 8 else ["UP"]
    if session.frame % 8 < 2:
        names.append("X")
    hold(session, 1, *names, reason="phan_farm_snipe")


def _rain_corner_wait(session: ControllerSession, strategy: PhantoonStrategy) -> None:
    """Skip-right / rain: pose-3 UP+tap X (living seat). Do not sit-charge."""
    _flame_snipe_tap(session, strategy)


def _go_to_seat(session: ControllerSession, strategy: PhantoonStrategy) -> None:
    """Land from the door-fall pin and park in the left-corner floor seat."""
    if session.state.samus_y < strategy.floor_y_min:
        for _ in range(180):
            if session.state.samus_y >= strategy.floor_y_min or _dead(session):
                break
            hold(session, 1, reason="phan_fall_in")
    settle_standing(
        session,
        min_y=strategy.floor_y_min,
        max_frames=80,
        reason="phan_land",
    )
    if is_morph(session.state.pose):
        try:
            unmorph(session)
        except Exception:
            return
    if seated(session.state, strategy) or _dead(session) or session.state.enemy0_hp == 0:
        if seated(session.state, strategy):
            _face_right(session)
            try:
                ensure_weapon(session, strategy.weapon)
            except RuntimeError:
                pass
        return

    for _ in range(90):
        st = session.state
        if _dead(session) or seated(st, strategy) or st.enemy0_hp == 0:
            break
        if st.samus_y < strategy.floor_y_min:
            hold(session, 1, reason="phan_fall_in")
            continue
        if is_morph(st.pose):
            try:
                unmorph(session)
            except Exception:
                return
            continue
        if st.samus_x < strategy.seat_x_min:
            hold(session, 1, "RIGHT", reason="phan_seat_right")
        elif st.samus_x > strategy.seat_x_max:
            hold(session, 1, "LEFT", reason="phan_seat_left")
        else:
            hold(session, 1, reason="phan_seat_idle")
    if not _dead(session) and session.state.enemy0_hp > 0:
        _face_right(session)
        try:
            ensure_weapon(session, strategy.weapon)
        except RuntimeError:
            pass


def _boss_bit_set(session: ControllerSession) -> bool:
    """True when Wrecked Ship ``$7E:D82B`` bit 0 (Phantoon) is set."""
    env = getattr(session, "env", None)
    if env is not None:
        try:
            ram = read_bank7e_wram(env)
            return bool(int(ram[ADDR_WS_BOSS_BITS]) & PHANTOON_BOSS_BIT)
        except Exception:
            pass
    bits = getattr(session.state, "boss_bits", ())
    return len(bits) > 3 and bool(int(bits[3]) & PHANTOON_BOSS_BIT)


# ---------------------------------------------------------------------------
# Clean reactive Phantoon fight (right-wall curtain + short-beam dash + drops)
# ---------------------------------------------------------------------------

CLEAN_RIGHT_WALL_X = 216
CLEAN_RIGHT_WALL_ANCHOR = 217
PHANTOON_IGNORED_PROJ_ID = 0xF345
QUIET_PRECHARGE_FUNCS: frozenset[int] = frozenset(
    {0xD6B9, 0xD6D4, 0xD72D, FUNC_RAIN_MOVE, FUNC_RAIN_HIDE, FUNC_RAIN_NEXT}
)


@dataclass(frozen=True)
class CleanPhantoonConfig:
    """Tuning parameters for the Clean reactive Phantoon fight."""

    dash_chg: int = 44
    dash_max_adx: int = 150
    dash_min_hp: int = 45
    missile_reserve: int = 2
    tap_mod: int = 4
    hold_charge_threshold: int = 50
    grab_max_dx: int = 52
    grab_flame_y: int = 115
    short_beam_range: int = 90
    max_fight_frames: int = 16_000
    boss_bit_grace_frames: int = 1_500


@dataclass(frozen=True)
class PhantoonCleanResult:
    """Outcome summary of :func:`play_phantoon_clean_fight`."""

    outcome: str
    frames: int
    kill_frame: int | None
    health: int
    missiles: int
    super_missiles: int
    power_bombs: int
    hits_landed: int
    damage_taken_events: int
    heal_events: int


def read_phantoon_projectiles(
    env: Any,
) -> tuple[tuple[tuple[int, int, int], ...], tuple[tuple[int, int, int], ...]]:
    """Split live enemy projectiles into ``(flames, pickups)`` from WRAM.

    Pickups use projectile header ``0xF337`` (``PICKUP_PROJ_ID``); separating
    them from active Phantoon flames (``0x9C29``, ``0x9C37``) prevents treating
    health/missile drops as hazards.
    """
    ram = _ram(env)
    need = ADDR_PROJ_ILIST + N_ENEMY_PROJECTILES * 2
    if ram is None or len(ram) < need:
        return (), ()
    flames: list[tuple[int, int, int]] = []
    pickups: list[tuple[int, int, int]] = []
    for slot in range(N_ENEMY_PROJECTILES):
        pid = _u16(ram, ADDR_PROJ_ID + slot * 2)
        if not pid or pid == PHANTOON_IGNORED_PROJ_ID:
            continue
        px = _u16(ram, ADDR_PROJ_X + slot * 2)
        py = _u16(ram, ADDR_PROJ_Y + slot * 2)
        if pid == PICKUP_PROJ_ID:
            ilist = _u16(ram, ADDR_PROJ_ILIST + slot * 2)
            pickups.append((ilist, px, py))
        else:
            flames.append((pid, px, py))
    return tuple(flames), tuple(pickups)


def clean_phantoon_step_action(
    state: SuperMetroidState,
    *,
    func: int,
    func_vuln: bool,
    charge: int,
    eye_x: int,
    eye_y: int,
    flames: tuple[tuple[int, int, int], ...],
    pickups: tuple[tuple[int, int, int], ...],
    fight_frame: int,
    last_shot_frame: int,
    a_prev: bool,
    config: CleanPhantoonConfig | None = None,
) -> tuple[tuple[str, ...], str, bool]:
    """Pure one-frame reactive decision for the Clean Phantoon fight.

    Returns ``(buttons, reason, fired_ammo_shot)``. Designed for No-Long-Beam
    Charge+Wave+Ice+Spazer + Missiles/Supers with zero state loads or assist.
    """
    cfg = config or CleanPhantoonConfig()
    tap_fire = (fight_frame % cfg.tap_mod) < 2
    sx = int(state.samus_x)
    sy = int(state.samus_y)
    sel = int(state.selected_item)
    ehp = int(state.enemy0_hp)
    ex0 = int(state.enemy0_x)
    ey0 = int(state.enemy0_y)
    vdir = int(state.vertical_direction)

    # Death explosion: keep UP+X curtain up until $D82B bit 0 sets so lingering
    # flames cannot kill Samus post-kill, and leave Beam selected for exit.
    if ehp == 0:
        if sel != WEAPON_BEAM:
            return ("Y",), "phan_clean_death_cancel", False
        if flames:
            return (("UP", "X") if tap_fire else ("UP",)), "phan_clean_death_curtain", False
        return (), "phan_clean_death_wait", False

    if not func_vuln and sel != WEAPON_BEAM:
        return ("Y",), "phan_clean_cancel_beam", False

    # === VULNERABLE OPEN-EYE WINDOW ===
    if func_vuln:
        tx_eye = int(eye_x) or ex0
        ty_eye = int(eye_y) or ey0
        adx = abs(tx_eye - sx)
        gun_y = sy - 20

        want_super = ehp <= 600 and int(state.super_missiles) > 0
        use_charged = (not want_super) and sel == WEAPON_BEAM and charge >= CHARGE_FULL
        use_msl = (
            (not want_super)
            and (not use_charged)
            and (
                int(state.missiles) > cfg.missile_reserve
                or (ehp <= 400 and int(state.missiles) > 0)
            )
        )

        # Without Long Beam, Charge+Wave+Ice+Spazer dissipates past ~90 px.
        # Safely dash into short-beam range only when floor and boss body clear.
        if (
            (not want_super)
            and (not use_msl)
            and sel == WEAPON_BEAM
            and charge >= cfg.dash_chg
            and 74 < adx <= cfg.dash_max_adx
            and int(state.health) >= cfg.dash_min_hp
        ):
            tx = max(38, min(218, tx_eye + 62 if sx > tx_eye else tx_eye - 62))
            lo, hi = min(sx, tx), max(sx, tx)
            path_blocked = any(lo - 14 <= fx <= hi + 14 and fy > 136 for _, fx, fy in flames)
            body_blocked = ty_eye > 115 and lo - 22 <= tx_eye <= hi + 22
            if not path_blocked and not body_blocked:
                direction = "RIGHT" if tx > sx else "LEFT"
                return (direction, "B", "X"), "phan_clean_dash_range", False

        if use_msl or want_super or charge < cfg.dash_chg:
            if sx < CLEAN_RIGHT_WALL_X:
                if sel != WEAPON_BEAM and not use_msl and not want_super:
                    return ("Y",), "phan_clean_vuln_cancel", False
                btns = ("RIGHT", "B", "X") if (sel == WEAPON_BEAM and charge >= 15) else ("RIGHT", "B")
                return btns, "phan_clean_vuln_wall", False

        if adx < 42:
            if want_super:
                if sel != WEAPON_SUPERS:
                    return (("UP", "SELECT") if fight_frame % 2 == 0 else ("UP",)), "phan_clean_up_sel_super", False
                if fight_frame - last_shot_frame >= 11:
                    return ("UP", "X"), "phan_clean_up_super", True
                return ("UP",), "phan_clean_up_super_wait", False
            if use_charged:
                return ("UP",), "phan_clean_up_release", False
            if use_msl:
                if sel != WEAPON_MISSILES:
                    return (("UP", "SELECT") if fight_frame % 2 == 0 else ("UP",)), "phan_clean_up_sel_msl", False
                if fight_frame - last_shot_frame >= 10:
                    return ("UP", "X"), "phan_clean_up_msl", True
                return ("UP",), "phan_clean_up_msl_wait", False
            if sel != WEAPON_BEAM:
                return ("Y",), "phan_clean_up_cancel", False
            return ("UP", "X"), "phan_clean_up_charge", False

        want_face = 8 if tx_eye > sx else 4
        if int(state.facing) != want_face:
            turn = "RIGHT" if want_face == 8 else "LEFT"
            btns = (turn, "X") if (sel == WEAPON_BEAM and charge >= 15) else (turn,)
            return btns, "phan_clean_face_eye", False

        if ty_eye < 82 and adx < 120:
            aim_r = True
            target_gun_y = ty_eye + adx
            aligned = abs(gun_y - target_gun_y) <= 18
        else:
            aim_r = False
            target_gun_y = ty_eye
            aligned = abs(gun_y - ty_eye) <= 16

        if (not want_super) and (not use_charged) and (not use_msl):
            if sel != WEAPON_BEAM:
                return ("Y",), "phan_clean_chg_cancel", False
            if charge < 52:
                flame_vc = any(abs(fx - sx) < 26 and fy > 130 for _, fx, fy in flames)
                if flame_vc and charge < 25:
                    return (("UP", "X") if tap_fire else ("UP",)), "phan_clean_chg_guard", False
                return ("X",), "phan_clean_chg_hold", False
            grounded = sy >= 186 and vdir == 0
            need_jump = (gun_y > target_gun_y + 4) and ((grounded and not a_prev) or vdir == 1)
            btns_l = ["X"]
            if need_jump:
                btns_l.append("A")
            if aim_r:
                btns_l.append("R")
            return tuple(btns_l), "phan_clean_chg_prehop", False

        flame_over_head = any(abs(fx - sx) < 26 and 120 < fy < 185 for _, fx, fy in flames)
        if flame_over_head and sy >= 186 and not use_charged:
            if sel == WEAPON_BEAM and tap_fire:
                return ("UP", "X"), "phan_clean_head_guard", False
            return (), "phan_clean_head_wait", False

        grounded = sy >= 186 and vdir == 0
        need_jump = (gun_y > target_gun_y + 4) and ((grounded and not a_prev) or vdir == 1)
        btns_l = []
        if need_jump:
            btns_l.append("A")
        if aim_r:
            btns_l.append("R")

        if want_super:
            if sel != WEAPON_SUPERS:
                if fight_frame % 2 == 0:
                    btns_l.append("SELECT")
                return tuple(btns_l), "phan_clean_sel_super", False
            if aligned and fight_frame - last_shot_frame >= 11:
                btns_l.append("X")
                return tuple(btns_l), "phan_clean_fire_super", True
            return tuple(btns_l), "phan_clean_aim_super", False

        if use_charged:
            in_range = adx <= cfg.short_beam_range
            lo_x, hi_x = min(sx, tx_eye), max(sx, tx_eye)
            flame_blocking = any(
                lo_x + 8 < fx < hi_x - 8 and abs(fy - (sy - 16)) < 22
                for _, fx, fy in flames
            )
            if aligned and in_range and not flame_blocking:
                return tuple(btns_l), "phan_clean_release_charged", False
            btns_l.append("X")
            return tuple(btns_l), "phan_clean_hold_charged", False

        if sel != WEAPON_MISSILES:
            if fight_frame % 2 == 0:
                btns_l.append("SELECT")
            return tuple(btns_l), "phan_clean_sel_msl", False
        if aligned and fight_frame - last_shot_frame >= 10:
            btns_l.append("X")
            return tuple(btns_l), "phan_clean_fire_msl", True
        return tuple(btns_l), "phan_clean_aim_msl", False

    # === EYE CLOSED: SAFE DROP HARVEST + PINNED RIGHT-WALL DEFENSE ===
    if pickups and sy >= 186:
        cand = [p for p in pickups if abs(p[1] - CLEAN_RIGHT_WALL_ANCHOR) <= cfg.grab_max_dx and p[2] >= 165]
        if cand:
            px_t = min(cand, key=lambda p: abs(p[1] - sx))[1]
            lo, hi = min(sx, px_t), max(sx, px_t)
            path_flames = any(lo - 22 <= fx <= hi + 22 and fy > cfg.grab_flame_y for _, fx, fy in flames)
            body_danger = ey0 > 120 and lo - 28 <= ex0 <= hi + 28
            if not path_flames and not body_danger and abs(px_t - sx) > 5:
                direction = "RIGHT" if px_t > sx else "LEFT"
                btns = (direction, "B", "X") if charge >= 15 else (direction, "B")
                return btns, "phan_clean_grab_drop", False

    if sx < CLEAN_RIGHT_WALL_X:
        ahead = any(sx < fx <= sx + 34 and fy >= 152 for _, fx, fy in flames)
        over = any(abs(fx - sx) < 22 and 115 < fy < 180 for _, fx, fy in flames)
        if over and charge < 40:
            return (("UP", "X") if tap_fire else ("UP",)), "phan_clean_retreat_up", False
        if ahead and charge < 40:
            return (("RIGHT", "X") if tap_fire else ("RIGHT",)), "phan_clean_retreat_shot", False
        btns = ("RIGHT", "B", "X") if charge >= 15 else ("RIGHT", "B")
        return btns, "phan_clean_retreat_wall", False

    if int(state.facing) != 4:
        btns = ("LEFT", "X") if charge >= 15 else ("LEFT",)
        return btns, "phan_clean_wall_face", False

    flame_overhead = any(abs(fx - sx) < 30 and 50 < fy < 170 for _, fx, fy in flames)
    flame_low_side = any(18 <= abs(fx - sx) <= 58 and fy >= 156 for _, fx, fy in flames)
    flame_near = any(abs(fx - sx) < 56 and fy > 50 for _, fx, fy in flames)
    flame_danger = any(abs(fx - sx) < 34 and fy > 105 for _, fx, fy in flames)
    rain_quiet = func in QUIET_PRECHARGE_FUNCS

    if flame_low_side and not flame_overhead and charge < 50:
        return (("X",) if tap_fire else ()), "phan_clean_clear_low", False
    if (not flame_near) or (
        (not flame_danger)
        and (charge >= cfg.hold_charge_threshold or (rain_quiet and not flame_overhead))
    ):
        return ("UP", "X"), "phan_clean_precharge", False
    return (("UP", "X") if tap_fire else ("UP",)), "phan_clean_curtain", False


def play_phantoon_clean_fight(
    session: ControllerSession, *, config: CleanPhantoonConfig | None = None,
) -> PhantoonCleanResult:
    """Clean reactive Phantoon fight (zero state loads, zero assist)."""
    cfg = config or CleanPhantoonConfig()
    env = getattr(session, "env", None)
    st0 = session.state
    last_hp, last_ehp = int(st0.health), int(st0.enemy0_hp)
    hits = dmgs = heals = death_frames = 0
    last_shot_frame, a_prev, kill_frame = -99, False, None

    def _res(outcome: str, frames: int, st: SuperMetroidState, hp: int | None = None) -> PhantoonCleanResult:
        return PhantoonCleanResult(
            outcome=outcome, frames=frames, kill_frame=kill_frame,
            health=int(st.health) if hp is None else hp, missiles=int(st.missiles),
            super_missiles=int(st.super_missiles), power_bombs=int(st.power_bombs),
            hits_landed=hits, damage_taken_events=dmgs, heal_events=heals,
        )

    for fight_frame in range(cfg.max_fight_frames):
        st = session.state
        if int(st.room_id) != ROOM_PHANTOON:
            return _res("left_room", fight_frame, st)
        if _dead(session):
            return _res("samus_died", fight_frame, st, hp=0)
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            a_prev = False
            hold(session, 1, reason="phan_clean_door_settle")
            continue
        if is_morph(int(st.pose)):
            a_prev = False
            try:
                unmorph(session)
            except Exception:
                hold(session, 1, reason="phan_clean_unmorph_idle")
            continue
        if int(st.health) != last_hp:
            dmgs += int(st.health) < last_hp
            heals += int(st.health) > last_hp
            last_hp = int(st.health)
        if int(st.enemy0_hp) != last_ehp:
            hits += int(st.enemy0_hp) < last_ehp
            last_ehp = int(st.enemy0_hp)
        if int(st.enemy0_hp) == 0:
            if kill_frame is None:
                kill_frame = fight_frame
            if _boss_bit_set(session):
                return _res("phantoon_defeated", fight_frame, st)
            death_frames += 1
            if death_frames > cfg.boss_bit_grace_frames:
                return _res("boss_bit_timeout", fight_frame, st)
        extra = enemy_extra(env) if env is not None else {}
        fn = int(str(extra.get("func", "0x0")), 16) if extra else 0
        fv = bool(extra.get("func_vuln", False)) if extra else eye_open(st)
        chg = int(extra.get("charge", 0)) if extra else 0
        ex_x = int(extra.get("eye_x", 0)) if extra else int(st.enemy0_x)
        ex_y = int(extra.get("eye_y", 0)) if extra else int(st.enemy0_y)
        flames, pickups = read_phantoon_projectiles(env)
        btns, reason, fired_ammo = clean_phantoon_step_action(
            st, func=fn, func_vuln=fv, charge=chg, eye_x=ex_x, eye_y=ex_y,
            flames=flames, pickups=pickups, fight_frame=fight_frame,
            last_shot_frame=last_shot_frame, a_prev=a_prev, config=cfg,
        )
        if fired_ammo:
            last_shot_frame = fight_frame
        a_prev = "A" in btns
        hold(session, 1, *btns, reason=reason)
    return _res("timeout", cfg.max_fight_frames, session.state)


# ---------------------------------------------------------------------------
# Lookahead fight: parallel beam search over button macros (the ROM is the model)
# ---------------------------------------------------------------------------
# Observed with Charge+Wave+Ice+Spazer: a 300 charged shot into a fresh eye window
# hid him at once, while smaller hits started the long swoop. The best traced cycle
# dealt 1,300 (two 100s in the window, a Super landing as the swoop triggered, then
# 500 in the swoop). Workers restore snapshots in their own emulators; the live
# session only receives the winning buttons.

ADDR_BODY_TIMER = 0x0FB0
# Eye-slot variable: frames left before the next window (rolls 60 / 360 / 720).
ADDR_FIG8_FRAMES_LEFT = 0x0FE8
FUNC_FIG8_MOVE = 0xD5E7
FUNC_FIG8_SETTLE = 0xD4A8
INTRO_FUNCS: frozenset[int] = frozenset({0xD4A9, 0xD4EE, 0xD508, 0xD54A, 0xD596})
_SEARCH_HOLDS = (
    "", "X", "X LEFT", "X RIGHT", "X UP", "X A", "X A LEFT", "X A RIGHT",
    "X R", "X A UP", "UP", "A", "A UP", "R", "A R", "LEFT", "RIGHT",
    "A LEFT", "A RIGHT", "LEFT B", "RIGHT B",
)
# (held buttons, button pressed on the second frame)
_SEARCH_TAPS = (
    ("", "X"), ("UP", "X"), ("R", "X"), ("A UP", "X"), ("A", "X"), ("A R", "X"),
    ("LEFT", "X"), ("RIGHT", "X"), ("", "SELECT"), ("", "Y"),
)
# Rapid double-tap macros (frames 1 and length//2) for tight missile doppler volleys.
_SEARCH_DOUBLE_TAPS = ("", "UP", "R")


@dataclass(frozen=True)
class PhantoonSearchConfig:
    """Beam size and scoring weights for :func:`search_phantoon_fight`."""

    # The fight swings with entry RNG and the beam is not monotone in width: from
    # v11's R053 entry (E57) width 160 killed at f=2,605 (room 4,036f), 320 at
    # f=1,346 (2,720f), 640 at f=1,311 (2,788f). The live fight races every width.
    width: int = 320
    race_widths: tuple[int, ...] = (240,)
    intro_width: int = 48
    macro_frames: int = 8
    max_frames: int = 12_000
    jobs: int = 0  # 0 = rollout_jobs default
    damage: float = 2.2
    health: float = 3.0
    low_health: int = 45
    low_health_penalty: float = 8.0
    missile: float = 22.0
    super_missile: float = 110.0
    charge: float = 2.0
    pickup: float = 0.6
    wait: float = 1.6
    fig8_open: float = 260.0  # 0xD60D
    swoop_open: float = 600.0  # 0xD65C / 0xD678
    rain_open: float = 180.0  # 0xD788
    quota_uncharged: float = 0.12
    quota_missile: float = 0.22
    quota_super: float = 0.14
    quota_min_hp: float = 0.25
    max_damage_level_share: float = 0.72
    unbiased_kill_grace: int = 45
    min_exit_energy: int = 185
    min_exit_missiles: int = 7
    boss_bit_grace_frames: int = 1_500
    # After the first clean kill, keep searching this many frames for a kill whose
    # death drops (read from the spawned pickups) meet S>=3 PB>=4 E>=165.
    drop_wait: int = 60


class PhantoonNode(NamedTuple):
    """Read-only RAM features the search ranks."""

    boss_hp: int
    health: int
    missiles: int
    supers: int
    charge: int
    x: int
    y: int
    selected: int
    func: int
    pickup_distance: int
    frames_to_window: int
    body_timer: int
    rng: int = 0


class PhantoonPlan(NamedTuple):
    """One killing button sequence and the state it reached."""

    actions: np.ndarray
    node: PhantoonNode
    rollout_restores: int


def phantoon_search_macros(length: int) -> list[np.ndarray]:
    """Fixed-length button macros: holds, single edge presses, doppler double-taps, double SELECT."""
    def action(names: str) -> np.ndarray:
        return snes_action(*names.split(), dtype=np.int8)

    macros = [np.repeat(action(held)[None, :], length, axis=0) for held in _SEARCH_HOLDS]
    for held, pressed in _SEARCH_TAPS:
        body = np.repeat(action(held)[None, :], length, axis=0)
        body[1] = action(f"{held} {pressed}")
        macros.append(body)
    mid = max(2, length // 2)
    for held in _SEARCH_DOUBLE_TAPS:
        body = np.repeat(action(held)[None, :], length, axis=0)
        body[1] = body[mid] = action(f"{held} X")
        macros.append(body)
    double = np.repeat(action("")[None, :], length, axis=0)
    double[1] = double[mid] = action("SELECT")
    macros.append(double)
    return macros


def phantoon_node(ram: Any) -> PhantoonNode:
    """Extract search features from low WRAM."""
    sx, sy = _u16(ram, 0x0AF6), _u16(ram, 0x0AFA)
    nearest = 999
    for slot in range(N_ENEMY_PROJECTILES):
        if _u16(ram, ADDR_PROJ_ID + slot * 2) != PICKUP_PROJ_ID:
            continue
        px = _u16(ram, ADDR_PROJ_X + slot * 2)
        py = _u16(ram, ADDR_PROJ_Y + slot * 2)
        if 20 < px < 236 and 40 < py < 208:
            nearest = min(nearest, abs(px - sx) + abs(py - sy) // 2)
    return PhantoonNode(
        boss_hp=_u16(ram, 0x0F8C), health=_u16(ram, 0x09C2), missiles=_u16(ram, 0x09C6),
        supers=_u16(ram, 0x09CA), charge=_u16(ram, ADDR_BEAM_CHARGE), x=sx, y=sy,
        selected=_u16(ram, 0x09D2), func=_u16(ram, ADDR_ENEMY0_FUNC), pickup_distance=nearest,
        frames_to_window=_u16(ram, ADDR_FIG8_FRAMES_LEFT), body_timer=_u16(ram, ADDR_BODY_TIMER),
        rng=_u16(ram, 0x05E5),
    )


def phantoon_search_score(node: PhantoonNode, cfg: PhantoonSearchConfig) -> float:
    """Damage dealt, stock kept, open-window potential and time to the next window."""
    value = float(2500 - node.boss_hp) * cfg.damage
    value += node.health * cfg.health
    value -= max(0, cfg.low_health - node.health) * cfg.low_health_penalty
    value += node.missiles * cfg.missile + node.supers * cfg.super_missile
    if node.selected == WEAPON_BEAM:
        value += min(node.charge, CHARGE_FULL) * cfg.charge
    value += max(0, 100 - node.pickup_distance) * cfg.pickup
    opening = {
        FUNC_FIG8_VULN: cfg.fig8_open, FUNC_FIG8_SWOOP_TRIG: cfg.swoop_open,
        FUNC_SWOOP_OPAQUE: cfg.swoop_open, FUNC_RAIN_VULN: cfg.rain_open,
    }
    value += opening.get(node.func, 0.0)
    if node.func == FUNC_FIG8_MOVE:
        value += cfg.wait * (720 - min(node.frames_to_window, 720))
    elif node.func in opening or node.func == FUNC_FIG8_SETTLE:
        value += cfg.wait * 720
    else:
        value += cfg.wait * 360
    return value


def select_phantoon_beam(
    children: list[tuple[int, int, PhantoonNode]],
    width: int,
    cfg: PhantoonSearchConfig,
    salt: int = 0,
) -> list[tuple[int, int, PhantoonNode]]:
    """Best-first with position + RNG buckets, a damage-level cap and weapon quotas."""
    def order(item: tuple[int, int, PhantoonNode]) -> float:
        parent, macro, node = item
        noise = ((node.x * 7919 + node.y * 104729 + macro * 31 + parent * 17 + salt) % 997) / 997
        return -(phantoon_search_score(node, cfg) + noise)

    ranked = sorted((c for c in children if c[2].selected <= WEAPON_SUPERS), key=order)
    buckets: Counter = Counter()
    levels: Counter = Counter()
    chosen: list[tuple[int, int, PhantoonNode]] = []
    taken: set[tuple[int, int]] = set()
    level_cap = max(1, int(width * cfg.max_damage_level_share))

    def take(item: tuple[int, int, PhantoonNode]) -> None:
        node = item[2]
        if node.func in INTRO_FUNCS:
            key: tuple[int, ...] = (node.func, node.rng & 0x1F, node.x // 32, node.selected)
        else:
            clock = (node.frames_to_window // 60 if node.func == FUNC_FIG8_MOVE
                     else node.body_timer // 4)
            key = (node.boss_hp, node.func, node.x // 24, node.y // 28, min(node.charge, 60) // 20,
                   node.selected, node.health // 20, node.missiles, node.supers, clock)
        if buckets[key] or levels[node.boss_hp] >= level_cap:
            return
        buckets[key] += 1
        levels[node.boss_hp] += 1
        chosen.append(item)
        taken.add(item[:2])

    # Reserve top-damage quota first so high-damage Round-1 bursts are never pruned by pattern wait scores.
    min_hp_limit = int(width * cfg.quota_min_hp)
    for item in sorted(ranked, key=lambda c: (c[2].boss_hp, order(c))):
        if len(chosen) >= min_hp_limit:
            break
        take(item)
    quotas = (
        (cfg.quota_uncharged, lambda n: n.selected == WEAPON_BEAM and n.charge < 40),
        (cfg.quota_missile, lambda n: n.selected == WEAPON_MISSILES),
        (cfg.quota_super, lambda n: n.selected == WEAPON_SUPERS),
    )
    for share, wanted in quotas:
        limit = len(chosen) + int(width * share)
        for item in ranked:
            if len(chosen) >= limit:
                break
            if wanted(item[2]):
                take(item)
    for item in ranked:
        if len(chosen) >= width:
            break
        if item[:2] not in taken:
            take(item)
    if len(chosen) < width:
        chosen += [c for c in ranked if c[:2] not in taken][: width - len(chosen)]
    return chosen


_SEARCH_WORKER: dict[str, Any] = {}


def _search_init(length: int, backend: str, rom_path: str | None = None) -> None:
    from super_metroid.dev.common import make_search_env

    env = make_search_env(backend=backend, **({"rom_path": rom_path} if rom_path else {}))
    env.reset()
    _SEARCH_WORKER.update(env=env, macros=phantoon_search_macros(length))


def _search_run(blob: bytes, macro: int) -> PhantoonNode | None:
    """Restore, play one macro on the worker core; None when Samus dies."""
    env = _SEARCH_WORKER["env"]
    env.em.set_state(blob)
    for buttons in _SEARCH_WORKER["macros"][macro]:
        env.em.set_button_mask(buttons, 0)
        env.em.step()
    env.data.update_ram()
    ram = env.get_ram()
    if _u16(ram, 0x09C2) == 0 or _u16(ram, 0x0998) != 8:
        return None
    return phantoon_node(ram)


def _search_expand(job: tuple[int, bytes]) -> list[tuple[int, int, PhantoonNode]]:
    parent, blob = job
    rows = []
    for macro in range(len(_SEARCH_WORKER["macros"])):
        node = _search_run(blob, macro)
        if node is not None:
            rows.append((parent, macro, node))
    return rows


def _search_materialize(job: tuple[bytes, int]) -> bytes:
    assert _search_run(*job) is not None
    return _SEARCH_WORKER["env"].em.get_state()


def search_phantoon_fight(
    start: bytes, config: PhantoonSearchConfig | None = None, *,
    keep: int = 8, log: Any = None, rom_path: str | None = None,
    out_drops: list[tuple[int, int, int, int, int]] | None = None,
) -> list[PhantoonPlan]:
    """Time-synchronous beam search from a live snapshot to a kill.

    Uses the fastcore physics-guided Doppler / ``$D65C`` / analytical-RNG search
    on ``snes9x`` (handles 1-round kills, Fast-Fast 2-round kills, PRKD/KPDR/Rando
    loadouts, and low-HP flame healing) with the legacy macro-pool fallback for
    ``lsnes`` snapshots. Deterministic for a given snapshot and config.
    """
    from super_metroid.dev.common import rollout_jobs, state_backend

    backend = state_backend(start)
    cfg = config or PhantoonSearchConfig()
    if backend == "snes9x":
        plans = _search_doppler(start, cfg, keep, log, rom_path=rom_path, out_drops=out_drops)
        if plans or cfg.max_frames < 10_000:
            if plans:
                return plans
            raise TimeoutError(f"phantoon doppler: no kill in {cfg.max_frames} frames")
    macros = phantoon_search_macros(cfg.macro_frames)
    default_jobs = rollout_jobs(backend, 0 if backend == "lsnes" else max(1, (os.cpu_count() or 4) - 2))
    jobs = cfg.jobs or default_jobs
    beam: list[tuple[bytes, Any]] = [(start, None)]  # (snapshot, linked macro path)
    restores = best = 0
    context = multiprocessing.get_context("spawn")
    initargs = (cfg.macro_frames, backend, rom_path) if rom_path else (cfg.macro_frames, backend)
    with context.Pool(jobs, initializer=_search_init, initargs=initargs) as pool:
        for layer in range(cfg.max_frames // cfg.macro_frames):
            expanded = pool.map(_search_expand, [(i, n[0]) for i, n in enumerate(beam)])
            restores += len(beam) * len(macros)
            children = [row for rows in expanded for row in rows]
            if not children:
                raise RuntimeError(f"phantoon search: every branch died at layer {layer}")
            kills = [c for c in children if c[2].boss_hp == 0]
            if kills:
                picked = sorted(kills, key=lambda c: -phantoon_search_score(c[2], cfg))[:keep]
            else:
                intro = all(c[2].func in INTRO_FUNCS for c in children)
                picked = select_phantoon_beam(
                    children, cfg.intro_width if intro else cfg.width, cfg, layer)
            states = pool.map(_search_materialize, [(beam[c[0]][0], c[1]) for c in picked])
            restores += len(picked)
            beam = [(blob, (beam[c[0]][1], c[1])) for blob, c in zip(states, picked)]
            low = min(c[2].boss_hp for c in picked)
            if log and (kills or 2500 - low > best or layer % 50 == 0):
                best = 2500 - low
                log(f"phantoon search f={(layer + 1) * cfg.macro_frames} boss={low} "
                    f"E={picked[0][2].health} M={picked[0][2].missiles} S={picked[0][2].supers}")
            if kills:
                plans = []
                for (_, path), (_, _, node) in zip(beam, picked):
                    sequence = []
                    while path is not None:
                        path, macro = path
                        sequence.append(macros[macro])
                    plans.append(PhantoonPlan(np.concatenate(sequence[::-1]), node, restores))
                return plans
    raise TimeoutError(f"phantoon search: no kill in {cfg.max_frames} frames")


def play_phantoon_search_fight(
    session: ControllerSession, *, config: PhantoonSearchConfig | None = None, rom_path: str | None = None,
) -> tuple[PhantoonCleanResult, int]:
    """Plan the kill from the live snapshot, play it, position cleanly to boss bit.

    During the ~1,015f death sequence after HP hits 0, clears any lingering flames,
    grabs any nearby flame drops (healing past 50 E if low so the 16 death drops
    are unbiased), and centers Samus at x≈116 facing left right before
    ``Phantoon_Dead`` spawns the 16 death drops and unlocks the left door.
    """
    if int(session.state.room_id) != ROOM_PHANTOON or int(session.state.enemy0_hp) <= 0:
        raise ValueError(f"phantoon search needs a live fight in 0xCD13: {session.state}")
    cfg = config or PhantoonSearchConfig()
    resolved_rom = rom_path or (str(getattr(session.env, "rom_path", "") or "") or None)
    start = session.env.em.get_state()
    plans: list[tuple[tuple[int, int, int], PhantoonPlan]] = []
    # Fast Round-2 pass first (width 240 then 320 capped to 1,480f); falls back to full budget if neither hits.
    fast_cap = min(cfg.max_frames, 1_480)
    widths = tuple(dict.fromkeys((*cfg.race_widths, cfg.width)))
    for budget in ((fast_cap, cfg.max_frames) if cfg.max_frames > fast_cap else (cfg.max_frames,)):
        cap_f = budget
        for width in widths:
            drops_out: list[tuple[int, int, int, int, int]] = []
            try:
                found = search_phantoon_fight(
                    start, replace(cfg, width=width, max_frames=cap_f), keep=1, rom_path=resolved_rom,
                    out_drops=drops_out, log=lambda line: print(line, flush=True))[0]
            except (RuntimeError, TimeoutError) as exc:
                print(f"[phantoon] width {width}: no kill ({exc})", flush=True)
                continue
            ds = drops_out[0] if drops_out else (0, 0, 0, 0, -1025)
            high_hp_ok = ds[0] >= 3 and ds[1] >= 4 and ds[2] >= 165
            stock_ok = ds[0] >= 3 and ds[1] >= 4 and ds[2] >= 120
            tier = 0 if high_hp_ok else (1 if stock_ok else 2)
            rank = (tier, len(found.actions) - ds[4], -ds[2])
            print(
                f"[phantoon] width {width}: kill plan {len(found.actions)}f "
                f"(E~={ds[2]} S={ds[0]} PB={ds[1]} high_hp={high_hp_ok} stock_ok={stock_ok})",
                flush=True,
            )
            plans.append((rank, found))
            if high_hp_ok:
                cap_f = min(cap_f, len(found.actions) + 25)
                if len(found.actions) <= 1_365 or (len(found.actions) <= 1_400 and ds[2] >= 175):
                    break
            elif stock_ok:
                cap_f = min(cap_f, len(found.actions) + 35)
        if plans:
            break
    if not plans:
        raise RuntimeError("phantoon search: no width found a kill")
    plan = min(plans, key=lambda p: p[0])[1]
    restores = sum(p[1].rollout_restores for p in plans)
    for buttons in plan.actions:
        session.step(buttons, "phantoon_search")
    if int(session.state.enemy0_hp) != 0:
        raise RuntimeError(f"phantoon search: live replay left the plan: {session.state}")
    result = _wait_death_and_position(session, cfg)
    if result.outcome != "phantoon_defeated":
        raise RuntimeError(f"phantoon search: death sequence ended {result.outcome}")
    return result, restores


__all__ = [
    "ADDR_WS_BOSS_BITS", "CHARGE_FULL", "CLEAN_RIGHT_WALL_ANCHOR", "CLEAN_RIGHT_WALL_X",
    "FLOOR_Y_MAX", "FLOOR_Y_MIN", "PHANTOON_BOSS_BIT", "PHANTOON_IGNORED_PROJ_ID",
    "QUIET_PRECHARGE_FUNCS", "ROOM_PHANTOON", "SEAT_X", "SEAT_X_MAX", "SEAT_X_MIN",
    "VULNERABLE_SPRITEMAPS", "WEAPON_BEAM", "WEAPON_MISSILES", "WEAPON_SUPERS",
    "CleanPhantoonConfig", "PhantoonCleanResult", "PhantoonNode", "PhantoonPlan",
    "PhantoonSearchConfig", "PhantoonStrategy", "charge_window_ok",
    "clean_phantoon_step_action", "enemy_extra", "eye_ilist_open", "eye_open",
    "func_vulnerable", "phantoon_node", "phantoon_search_macros", "phantoon_search_score",
    "play_phantoon_candidates", "play_phantoon_clean_fight", "play_phantoon_fast_exit", "play_phantoon_search_fight",
    "rain_charge_ok", "rain_phase", "rain_vulnerable", "read_phantoon_projectiles",
    "right_park", "search_phantoon_fight", "seated", "select_phantoon_beam",
]

# ---------------------------------------------------------------------------
# Fastcore Doppler / $D65C / analytical-RNG Phantoon search + fast drop exit
# ---------------------------------------------------------------------------
# Mechanics from sm_rev (enemy_phantoon.c, enemy_main.c, eproj_pickup.c):
# - $A7:DD9B (Phantoon_Shot) checks phant_var_F at impact. During $D65C
#   (Phantoon_BecomesSolidAndBodyVuln), even a Super skips rage & 300-cap.
# - hurt_ai_time = 8 (9f window). In $D65C or $D678 (bt==1), landing the
#   next shot within 9f defers Phantoon_Main indefinitely (Doppler stun-lock).
# - Round 2+ pattern rolls kPhantoonEyeClosedTimers[NextRandom() & 7] at $D6E2.
#   We predict the exact future wait analytically from $05E5 + $05B6 + $0FF0.
# - $0E1A (health_drop_bias_flag): <30 forces 100% energy drops until >=50.
_FADE = 0xD6B9
_HIDDEN = 0xD6D4
_RESTART = 0xD6E2
_APPEAR = 0xD72D
_CLOSED = (_FADE, _HIDDEN, _RESTART, _APPEAR, FUNC_FIG8_MOVE)
_BURST = (FUNC_FIG8_SETTLE, FUNC_FIG8_VULN, FUNC_FIG8_SWOOP_TRIG, FUNC_SWOOP_OPAQUE)
_FLAME = 0x9C29
_EYE_TIMERS = (720, 60, 360, 720, 360, 60, 360, 720)
_ADDR_HEALTH_BIAS = 0x0E1A
_ADDR_EQUIPPED_BEAMS = 0x09A6
_ADDR_FRAME_COUNTER = 0x05B6
_ADDR_FADE_STEP = 0x0FF0

# libretro SNES-12 bits.
_RUN, _CANCEL, _SELECT, _UP, _LEFT, _RIGHT, _JUMP, _FIRE, _DIAG = (
    1, 2, 4, 16, 64, 128, 256, 512, 2048
)


def _next_rng(r: int) -> int:
    """Bit-exact Super Metroid NextRandom ($80:8111) step."""
    rw = (r & 0xFF) * 5
    hi = ((r >> 8) * 5) & 0xFF
    carry = (rw >> 8) + hi + 1
    rw = ((carry & 0xFF) << 8) | (rw & 0xFF)
    return ((carry >> 8) + rw + 17) & 0xFFFF


def _predict_closed_wait(ram: Any, n: PhantoonNode) -> int:
    """Exact remaining frames to next eye-open, including analytical Round 2+ RNG roll."""
    fn = n.func
    if fn == FUNC_FIG8_MOVE:
        return n.frames_to_window
    if fn == _APPEAR:
        fade_e = _u16(ram, _ADDR_FADE_STEP)
        fc = _u16(ram, _ADDR_FRAME_COUNTER)
        return n.frames_to_window + max(0, 2 * (15 - fade_e) - (fc & 1))
    if fn not in (_FADE, _HIDDEN, _RESTART):
        return 0
    if fn == _FADE:
        fade_e = _u16(ram, _ADDR_FADE_STEP)
        fc = _u16(ram, _ADDR_FRAME_COUNTER)
        steps = max(0, 2 * (15 - fade_e) - (fc & 1)) + 120
    elif fn == _HIDDEN:
        steps = n.body_timer
    else:
        steps = 0
    r = n.rng
    for _ in range(steps + 3):
        r = _next_rng(r)
    return steps + 30 + _EYE_TIMERS[r & 7]


class _Window(NamedTuple):
    node: PhantoonNode; tx: int; ty: int; pose: int; cooldown: int; flash: int
    volley: int; cap_dmg: int; bias: int; beams: int; pending: int; loot: int
    distance: int; shots: int; aim: int; wait: int


def _window(ram: Any) -> _Window:
    n = phantoon_node(ram)
    pending = loot = 0
    distance = 140
    for i in range(0, 36, 2):
        kind = _u16(ram, ADDR_PROJ_ID + i)
        if kind not in (PICKUP_PROJ_ID, _FLAME):
            continue
        il = _u16(ram, ADDR_PROJ_ILIST + i)
        x = _u16(ram, ADDR_PROJ_X + i)
        y = _u16(ram, ADDR_PROJ_Y + i)
        if not (16 < x < 240 and 46 < y < 212):
            continue
        if kind == _FLAME:
            if not (0x97FE <= il <= 0x980A):
                continue
            pending += 1
        elif 0xED8D <= il < 0xEDC7 or 0xEDDD <= il < 0xEDEB:
            loot += 6 if il >= 0xEDDD else 2 if il >= 0xEDB9 else 1
        else:
            continue
        distance = min(distance, abs(n.x - x) + abs(n.y - y) // 2)
    tx, ty = _u16(ram, 0x0F7A), _u16(ram, 0x0F7E) + 16
    shots = aim = 0
    for i in range(0, 10, 2):
        weapon = _u16(ram, 0x0C18 + i) & 0xF00
        if weapon not in (0x100, 0x200):
            continue
        shots += 1
        dx = abs(_u16(ram, 0x0B64 + i) - tx)
        dy = abs(_u16(ram, 0x0B78 + i) - ty)
        aim = max(aim, max(0, 130 - dx - dy))
    wait = _predict_closed_wait(ram, n)
    return _Window(
        n, tx, ty, int(ram[0xA1C]), int(ram[0xCCC]), int(ram[0xF9C]),
        _u16(ram, 0x1028), _u16(ram, 0x102A), int(ram[_ADDR_HEALTH_BIAS]),
        _u16(ram, _ADDR_EQUIPPED_BEAMS), pending, loot, distance, shots, aim, wait,
    )


def _volleys(w: _Window, length: int) -> list[tuple[int, ...]]:
    n = w.node
    choices: list[tuple[int, ...]] = []
    strong_beam = bool((w.beams & 0x1000) and (w.beams & 0x000F))
    want_charge = bool(w.beams & 0x1000) and (strong_beam or n.missiles == 0)
    farm = w.wait > 36 and n.func in _CLOSED
    if farm:
        for move in (0, _LEFT, _RIGHT, _RUN | _LEFT, _RUN | _RIGHT, _JUMP, _JUMP | _LEFT, _JUMP | _RIGHT):
            choices.append((move | (_CANCEL if n.selected else 0),) + (move,) * (length - 1))
        for move in (0, _UP, _DIAG, _LEFT, _RIGHT, _RUN | _LEFT, _RUN | _RIGHT, _JUMP | _UP, _JUMP | _DIAG):
            choices.append(tuple(
                move | (_CANCEL if i == 0 and n.selected else _FIRE if i % 5 == 1 else 0)
                for i in range(length)
            ))
        if want_charge and w.wait <= 70:
            for move in (0, _LEFT, _RIGHT):
                choices.append((move | _FIRE,) * length)
        return choices

    toward = _RIGHT if w.tx >= n.x else _LEFT
    away = _LEFT if w.tx >= n.x else _RIGHT
    for move in (0, toward, _RUN | toward, away, _RUN | away, _JUMP, _JUMP | toward, _JUMP | away):
        choices.append((move,) * length)

    if n.selected == 0:
        if n.missiles > 0 or n.supers > 0:
            for move in (0, toward, _RUN | toward, _JUMP):
                choices.append((move | _SELECT,) + (move,) * (length - 1))
    elif n.selected == 1:
        if n.supers and (n.boss_hp <= 700 or n.func in (FUNC_FIG8_VULN, FUNC_FIG8_SWOOP_TRIG)):
            for move in (0, toward, _RUN | toward, _JUMP):
                choices.append((move | _SELECT,) + (move,) * (length - 1))
        if n.missiles == 0 or w.pending > 0 or w.bias != 0 or n.func == FUNC_FIG8_SETTLE or strong_beam:
            for move in (0, toward, _UP):
                choices.append((move | _CANCEL,) + (move,) * (length - 1))
            if n.missiles == 0 and n.boss_hp <= 240 and n.func in _BURST and length >= 3:
                for move in (0, toward, _UP, _DIAG):
                    choices.append((move | _CANCEL, move | _FIRE) + (move,) * (length - 2))
    elif n.selected == 2:
        for move in (0, toward, _RUN | toward):
            choices.append((move | _CANCEL,) + (move,) * (length - 1))
    else:
        choices.append((_CANCEL,) + (0,) * (length - 1))
        return choices

    if n.selected == 0 and want_charge:
        for move in (0, toward, _JUMP | toward, _UP):
            choices.append((move | _FIRE,) * length)

    first = max(0, w.cooldown - 1)
    if first < length:
        adx = abs(w.tx - n.x)
        dy = n.y - w.ty
        if n.selected == 0:
            if n.boss_hp - 600 * n.supers <= 240 and n.missiles == 0 and n.func in _BURST:
                aims = (0, toward, _UP, _DIAG, _JUMP | toward, _JUMP | _UP, _JUMP | _DIAG)
                times = (first, first + 2)
            else:
                aims = (0, _UP, _DIAG, toward, _JUMP | _UP, _JUMP | _DIAG)
                times = (first,)
        else:
            aim_list = [0, toward, _RUN | toward, _JUMP | toward]
            if dy > 16:
                aim_list.extend((_UP, _DIAG, _RUN | toward | _DIAG, _JUMP | _UP, _JUMP | _DIAG))
            elif adx < 40:
                aim_list.extend((_UP, _JUMP | _UP))
            else:
                aim_list.append(_DIAG)
            aims = tuple(aim_list)
            precise = (
                n.selected == 2
                or n.func == FUNC_FIG8_SWOOP_TRIG
                or (n.func == FUNC_SWOOP_OPAQUE and n.body_timer == 1)
            )
            if precise:
                for move in aims[:5]:
                    for t in range(first, length):
                        choices.append((move,) * t + (move | _FIRE,) + (move,) * (length - t - 1))
                for move in aims[5:]:
                    for t in (first, first + 2):
                        if t < length:
                            choices.append((move,) * t + (move | _FIRE,) + (move,) * (length - t - 1))
                return choices
            times = (first, first + 2)
        for move in aims:
            for t in times:
                if t < length:
                    choices.append((move,) * t + (move | _FIRE,) + (move,) * (length - t - 1))
    return choices


def _step_masks(env: Any, masks: tuple[int, ...]) -> None:
    em = env.em
    if hasattr(em, "step_mask"):
        for mask in masks:
            em.step_mask(mask)
    else:
        for row in _buttons(masks):
            em.set_button_mask(row, 0)
            em.step()


def _buttons(masks: tuple[int, ...]) -> np.ndarray:
    if not masks:
        return np.zeros((0, 12), dtype=np.int8)
    return ((np.asarray(masks)[:, None] >> np.arange(12)) & 1).astype(np.int8)


def _round_start(args: tuple) -> tuple[tuple[int, ...], _Window]:
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import worker_env
    from super_metroid.routes.skills.beam import _wram

    env = worker_env()
    where, limit = args
    StateSlots.attach(where).load(env, 0)
    seq: list[int] = []
    while len(seq) < limit:
        ram = _wram(env)
        if _u16(ram, ADDR_ENEMY0_FUNC) not in INTRO_FUNCS:
            break
        x = _u16(ram, 0xAF6)
        mask = (_RIGHT if x < 60 else _LEFT if x > 68 else _UP) | _CANCEL
        seq.append(mask)
        _step_masks(env, (mask,))
    return tuple(seq), _window(_wram(env))


def _fight_expand(job: tuple) -> tuple:
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import worker_env
    from super_metroid.routes.skills.beam import _wram

    where, src, last, dst, length, old_target = job
    env = worker_env()
    slots = StateSlots.attach(where)
    slots.load(env, src)
    _step_masks(env, last)
    slots.save(env, dst)
    w = _window(_wram(env))
    target = old_target
    if w.node.func in (_FADE, _HIDDEN, _RESTART):
        target = None
    elif w.node.func == FUNC_FIG8_MOVE and 0 < w.node.frames_to_window <= 75 and target is None:
        _step_masks(env, (0,) * w.node.frames_to_window)
        ram_s = _wram(env)
        target = (_u16(ram_s, 0xF7A), _u16(ram_s, 0xF7E) + 16)
    children = []
    fallback = []
    options = _volleys(w, length)
    for masks in options:
        slots.load(env, dst)
        _step_masks(env, masks)
        ram = _wram(env)
        if _u16(ram, 0x9C2) == 0 or _u16(ram, 0x998) != 8:
            continue
        fn = _u16(ram, ADDR_ENEMY0_FUNC)
        hp = _u16(ram, 0xF8C)
        child_tgt = target if fn not in (_FADE, _HIDDEN, _RESTART) else None
        entry = (masks, _window(ram), child_tgt)
        if hp and fn not in _CLOSED + _BURST:
            fallback.append(entry)
        else:
            children.append(entry)
    return children, fallback, len(options) + 1


def _rank_window(w: _Window, target: tuple[int, int] | None) -> float:
    n = w.node
    in_burst = n.func in _BURST
    urgent_vuln = n.func == FUNC_FIG8_VULN and n.body_timer <= 28
    firing_burst = n.func in (FUNC_FIG8_SWOOP_TRIG, FUNC_SWOOP_OPAQUE) or urgent_vuln
    stock = n.missiles + 6 * n.supers + (w.shots if firing_burst else 0)
    super_bonus = min(n.supers, 2) * 130 if n.boss_hp > 600 else min(n.supers, 1) * 130
    score = (2500 - n.boss_hp) * 1.35 + min(stock, (n.boss_hp + 99) // 100) * 38 + stock * 6 + super_bonus
    score += (140 if w.bias == 0 and n.health >= 30 else 0) + min(n.health, 52) * 2.1 + min(n.health, 120) * 0.60
    if n.boss_hp <= 700 and (n.health >= 50 or (n.health >= 30 and w.bias == 0)):
        score += 120
    score += w.loot * 8 + w.pending * 14 + (140 - w.distance) * 0.35
    if (w.beams & 0x1000) and (w.beams & 0x000F) and n.selected == 0:
        score += min(n.charge, CHARGE_FULL) * 1.4
    elif (w.beams & 0x1000) and n.missiles == 0 and n.selected == 0 and n.func not in (FUNC_FIG8_VULN, FUNC_FIG8_SWOOP_TRIG):
        score += min(n.charge, CHARGE_FULL) * 0.6
    if n.func in _CLOSED:
        score -= min(960, w.wait) * 2.15
        if w.wait > 55:
            return score - abs(n.x - 128) * 0.12
    if w.wait > 0 or n.func == FUNC_FIG8_SETTLE:
        tx, ty = target or (w.tx, w.ty)
        score -= abs(tx - n.x) * 1.15 + abs(n.y - ty - 66) * 0.32
        score += w.pending * 28
        if n.func == FUNC_FIG8_SETTLE and n.selected == 1 and w.bias == 0:
            score += 36
    elif in_burst:
        score += 24 * w.shots + w.aim * 0.38
        if urgent_vuln:
            score += 220 if w.volley else (65 * w.shots + (35 if n.selected == 1 else 0))
        if n.func == FUNC_FIG8_VULN and w.volley and n.supers:
            score += 110 * (n.selected == 2) + (110 * w.shots if n.selected == 2 else 0)
        if n.func == FUNC_FIG8_SWOOP_TRIG:
            score += 180 + 85 * w.shots + (95 if n.selected == 2 and n.supers else 0)
        if n.func == FUNC_SWOOP_OPAQUE:
            if n.body_timer > 1:
                elapsed = 360 - n.body_timer
                score += 120 - max(0, elapsed - 45) * 3.5
                if elapsed > 100:
                    score -= (elapsed - 100) * 6.0
                if w.cap_dmg >= 200 and n.missiles >= 4 and elapsed < 90:
                    score += min(170, abs(w.tx - n.x)) * 0.7
            else:
                score += (130 if w.flash >= 8 else 0) + min(140, abs(w.tx - n.x)) * 0.35
            if n.boss_hp <= 700 and n.supers:
                score += 90 * (n.selected == 2)
        else:
            score -= min(200, abs(w.tx - n.x) + abs(w.ty + 32 - n.y)) * 0.18
        score += 28 * (n.selected == (2 if n.boss_hp <= 600 and n.supers else 1))
    return score


def _pick_windows(candidates: list, width: int, *, low_entry_hp: bool = False) -> list:
    ranked = sorted(candidates, key=lambda c: -_rank_window(c[2], c[3]))
    chosen = []
    cells: Counter = Counter()
    seen = set()

    def _stalled(c) -> bool:
        n = c[2].node
        return n.func == FUNC_SWOOP_OPAQUE and 1 < n.body_timer < 260

    def take(c, cap_override: int | None = None):
        if len(chosen) >= width:
            return
        w = c[2]
        n = w.node
        swoop_stage = 0 if n.func != FUNC_SWOOP_OPAQUE else (1 if n.body_timer > 1 else 2)
        cell = (n.boss_hp // 100, n.func, swoop_stage, n.x // 28, n.selected)
        key = (
            n.boss_hp, n.func, swoop_stage, n.x // 8, n.y // 14, w.pose, n.missiles, n.supers,
            w.cooldown, w.shots, w.bias,
            (w.wait // 10, n.rng) if n.func in _CLOSED else (
                n.body_timer // 2 if n.body_timer > 1 else (w.flash > 8, w.shots)
            ),
        )
        cap = cap_override if cap_override is not None else max(4, width // 6)
        if key not in seen and cells[cell] < cap:
            seen.add(key)
            cells[cell] += 1
            chosen.append(c)

    non_stalled = [c for c in ranked if not _stalled(c)]

    # Quota 1: Active burst windows (Supers + Doppler stun-lock)
    burst = [c for c in non_stalled if c[2].node.func in _BURST]
    for c in burst:
        if len(chosen) >= width // 5:
            break
        if c[2].node.selected == 2:
            take(c)
    q1_end = len(chosen) + width // 5
    for c in burst:
        if len(chosen) >= q1_end:
            break
        take(c, max(5, width // 5))

    # Quota 2: Lowest boss HP (drives 1-round kill and high Round-1 damage)
    by_hp = sorted(non_stalled, key=lambda c: (c[2].node.boss_hp, -_rank_window(c[2], c[3])))
    q2_end = len(chosen) + width // 5
    for c in by_hp:
        if len(chosen) >= q2_end:
            break
        take(c, max(5, width // 5))

    # Protect unbiased (E>=30, b=0) branches after the first burst (hp<=1900; hp<=2400
    # for low-HP entries E<50) so Round-2 flame drops stay unbiased and the killing blow
    # yields full death drops.
    unb_cap = 2400 if low_entry_hp else 1900
    unb_fin = [c for c in non_stalled if c[2].node.boss_hp <= unb_cap and _unbiased_death_ok(c[2])]
    if unb_fin:
        unb_fin.sort(key=lambda c: (c[2].wait > 260, c[2].node.boss_hp // 100, -_rank_window(c[2], c[3])))
        qu_end = len(chosen) + (width // 4 if low_entry_hp else width // 8)
        for c in unb_fin:
            if len(chosen) >= qu_end:
                break
            take(c, max(5, width // 4 if low_entry_hp else width // 5))

    # Quota 3: Closed-phase Fast-wait branches (wait<=260 -> Fast 60f Round 2!)
    closed = [c for c in ranked if c[2].node.func in _CLOSED]
    closed.sort(
        key=lambda c: (
            (not _unbiased_death_ok(c[2])) if low_entry_hp else False,
            c[2].wait > 260,
            c[2].node.boss_hp - 600 * c[2].node.supers > 1500,
            c[2].wait // 20,
            c[2].node.boss_hp // 200,
            -_rank_window(c[2], c[3]),
        )
    )
    q3_end = len(chosen) + width // 5
    for c in closed:
        if len(chosen) >= q3_end:
            break
        take(c, max(6, width // 4))
    for c in non_stalled:
        if len(chosen) >= width:
            break
        take(c)
    for c in ranked:
        if len(chosen) >= width:
            break
        take(c)
    return chosen


def _unbiased_death_ok(w: _Window) -> bool:
    return w.node.health >= 50 or (w.node.health >= 30 and w.bias == 0)


def _kill_rank(c: tuple) -> tuple:
    w, n = c[2], c[2].node
    return (
        _unbiased_death_ok(w),
        n.health >= 95,
        1 if 96 <= w.tx < 160 else 0,
        n.health >= 50,
        n.health // 15,
        n.supers,
        n.missiles,
        n.health,
    )


def _drop_supply(ram: Any) -> tuple[int, int, int, int]:
    """Exact total (energy, missiles, supers, power_bombs) currently spawned on screen."""
    av = [0, 0, 0, 0]
    for i in range(0, 36, 2):
        if _u16(ram, ADDR_PROJ_ID + i) != PICKUP_PROJ_ID:
            continue
        il = _u16(ram, ADDR_PROJ_ILIST + i)
        if 0xED8D <= il < 0xEDB9:
            av[0] += 5 if il < 0xEDA3 else 20
        elif 0xEDB9 <= il < 0xEDC7:
            av[1] += 2
        elif 0xEDDD <= il < 0xEDEB:
            av[2] += 1
        elif 0xEDEB <= il < 0xEDFF:
            av[3] += 1
    return av[0], av[1], av[2], av[3]


def _death_wait_mask(ram: Any, f: int) -> int:
    """Deterministic frame mask during Phantoon's ~1,015f death sequence (shared by scout & live)."""
    if is_morph(int(ram[0x0A1C])):
        return _UP if f % 2 == 0 else 0
    if _u16(ram, 0x09D2) != 0:
        return _CANCEL
    sx, hp = _u16(ram, 0x0AF6), _u16(ram, 0x09C2)
    has_flame, near_px = False, None
    for i in range(0, 36, 2):
        pid = _u16(ram, ADDR_PROJ_ID + i)
        if pid == _FLAME:
            has_flame = True
        elif pid == PICKUP_PROJ_ID:
            px = _u16(ram, ADDR_PROJ_X + i)
            if 16 < px < 240 and (near_px is None or abs(px - sx) < abs(near_px - sx)):
                near_px = px
    if hp < 150 and near_px is not None and not has_flame and abs(near_px - sx) > 6:
        return (_RIGHT if near_px > sx else _LEFT) | _RUN
    if has_flame:
        return (_UP | _FIRE) if (f % 4) < 2 else _UP
    if sx > 122:
        return _LEFT | _RUN
    if sx < 110:
        return _RIGHT | _RUN
    return _LEFT if int(ram[0x0A1E]) != 4 else 0


def _scout_death_drops(job: tuple) -> tuple[int, int, int, int, int]:
    """Fast-forward a kill candidate with exact _death_wait_mask to score its 16 spawned drops."""
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import worker_env
    from super_metroid.routes.skills.beam import _wram

    where, src, last, masks, min_e, min_m = job
    env = worker_env()
    StateSlots.attach(where).load(env, src)
    _step_masks(env, last + masks)
    for f in range(1, 1350):
        ram = _wram(env)
        if _u16(ram, 0x09C2) == 0:
            return (-1, 0, 0, 0, -f)
        if int(read_bank7e_wram(env)[ADDR_WS_BOSS_BITS]) & PHANTOON_BOSS_BIT:
            e, m, s, pb = (_u16(ram, a) for a in (0x09C2, 0x09C6, 0x09CA, 0x09CE))
            me, mm, ms, mpb = (_u16(ram, a) for a in (0x09C4, 0x09C8, 0x09CC, 0x09D0))
            av = _drop_supply(ram)
            return (min(ms, s + av[2]), min(mpb, pb + av[3]),
                    min(me, min(min_e, e + av[0])), min(mm, min(min_m, m + av[1])), -f)
        _step_masks(env, (_death_wait_mask(ram, f),))
    return (-1, 0, 0, 0, -1350)


def _search_doppler(
    start: bytes, cfg: PhantoonSearchConfig, keep: int, log: Any, *,
    rom_path: str | None = None, out_drops: list[tuple[int, int, int, int, int]] | None = None,
) -> list[PhantoonPlan]:
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import get_pool
    from super_metroid.dev.common import SearchEnvFactory, rollout_jobs

    jobs = rollout_jobs("snes9x", cfg.jobs)
    pool_key = ("snes9x", True, rom_path) if rom_path else ("snes9x", True)
    factory = SearchEnvFactory("snes9x", skip_dsp=True, **({"rom_path": rom_path} if rom_path else {}))
    pool, owned = get_pool(pool_key, jobs, factory)
    slots = StateSlots.create(len(start), max(cfg.width, cfg.intro_width))
    try:
        slots.put(0, start)
        seq, w = pool.apply(_round_start, ((slots.path, cfg.max_frames),))
        low_entry_hp = w.node.health < 50
        beam: list[tuple] = [(0, seq, seq, w, None)]
        if log:
            log(f"phantoon doppler start f={len(seq)} fn=0x{w.node.func:04x} w={w.wait} "
                f"E={w.node.health} M={w.node.missiles} S={w.node.supers}")
        frame, bank, restores = len(seq), 1, 1
        best = 2501
        biased_fallback: list[PhantoonPlan] = []
        biased_kill_frame: int | None = None
        best_unbiased: tuple[tuple, tuple, list[PhantoonPlan], str] | None = None
        unbiased_frame: int | None = None
        while frame < cfg.max_frames:
            if best_unbiased is None and frame >= 1060:
                if all(
                    (b[3].node.func in _CLOSED and frame + b[3].wait + 35 > cfg.max_frames)
                    or (
                        frame >= 1220
                        and b[3].node.boss_hp
                        > max(0, cfg.max_frames - frame - (b[3].wait if b[3].node.func in _CLOSED else 0)) * 12
                        + 600 * (b[3].node.supers + 1)
                    )
                    for b in beam
                ):
                    break
            all_very_long = all(b[3].node.func == FUNC_FIG8_MOVE and b[3].wait > 180 for b in beam)
            all_mid = all(b[3].node.func in (_FADE, _HIDDEN, FUNC_FIG8_MOVE) and b[3].wait > 90 for b in beam)
            length = min(15 if all_very_long else (8 if all_mid else 5), cfg.max_frames - frame)
            width = max(48, cfg.intro_width) if all_very_long else cfg.width
            batch = [
                (slots.path, src, last, slots.slot(bank, i), length, tgt)
                for i, (src, last, _, _, tgt) in enumerate(beam)
            ]
            results = pool.map(_fight_expand, batch, chunksize=1)
            restores += sum(r[2] for r in results)
            frame += length
            candidates = [
                (i, masks, cw, tgt)
                for i, (children, _, _) in enumerate(results)
                for masks, cw, tgt in children
            ]
            if not candidates:
                candidates = [
                    (i, masks, cw, tgt)
                    for i, (_, fb, _) in enumerate(results)
                    for masks, cw, tgt in fb
                ]
            if not candidates:
                return best_unbiased[2] if best_unbiased is not None else biased_fallback
            kills = [c for c in candidates if c[2].node.boss_hp == 0]
            if kills:
                kills.sort(key=_kill_rank, reverse=True)
                unbiased = [c for c in kills if _unbiased_death_ok(c[2])]
                if unbiased:
                    pool_cands, seen_k = [], set()
                    for c in unbiased:
                        k_sig = (c[2].node.rng, c[2].tx // 16, c[2].node.supers, c[2].node.health // 20)
                        if k_sig not in seen_k:
                            seen_k.add(k_sig)
                            pool_cands.append(c)
                        if len(pool_cands) >= max(keep, 96):
                            break
                    sjobs = [(slots.path, beam[i][0], beam[i][1], masks, cfg.min_exit_energy, cfg.min_exit_missiles)
                             for i, masks, _, _ in pool_cands]
                    dscores = pool.map(_scout_death_drops, sjobs, chunksize=1)
                    def _dkey(ds_t: tuple[int, int, int, int, int], kf: int) -> tuple:
                        s_v, pb_v, e_v, m_v, df_v = ds_t
                        stock_ok = int(s_v >= 3 and pb_v >= 3 and e_v >= 155)
                        ok = int(stock_ok and e_v >= 165 and pb_v >= 4 and m_v >= 5 and s_v >= 4)
                        tot_f = kf - df_v
                        pen = (
                            max(0, 3 - pb_v) * 320
                            + max(0, 4 - pb_v) * 140
                            + max(0, 4 - s_v) * 90
                            + max(0, 165 - e_v) * 8
                        )
                        eff = -tot_f - pen + (20 if pb_v >= 5 else 0) + (18 if m_v >= 7 else 0)
                        return (ok, stock_ok, eff, min(pb_v, 5), min(e_v, 185), min(s_v, 4), min(m_v, 7), -tot_f)
                    ranked_kills = sorted(zip(dscores, pool_cands), key=lambda x: (_dkey(x[0], frame), _kill_rank(x[1])), reverse=True)
                    picked = [c for _, c in ranked_kills[:keep]]
                    ds, bw = ranked_kills[0][0], picked[0][2]
                    dkey = _dkey(ds, frame)
                    plans = [PhantoonPlan(_buttons(beam[i][2] + masks), cw.node, restores) for i, masks, cw, _ in picked]
                    msg = (f"phantoon doppler KILL f={frame} (first clean kill f={unbiased_frame or frame}) E={bw.node.health} bias={bw.bias} M={bw.node.missiles} "
                           f"S={bw.node.supers} px={bw.tx} drops(S={ds[0]} PB={ds[1]} E~={ds[2]} M~={ds[3]} df={-ds[4]}) ({len(unbiased)} unbiased)")
                    unbiased_frame = frame if unbiased_frame is None else unbiased_frame
                    if best_unbiased is None or dkey > best_unbiased[0]:
                        best_unbiased = (dkey, ds, plans, msg)
                    wait_lim = (15 if (best_unbiased[1][1] >= 5 and best_unbiased[1][2] >= 160) else 25) if best_unbiased[0][0] else cfg.drop_wait
                    if frame - unbiased_frame >= wait_lim:
                        if out_drops is not None:
                            out_drops.append(best_unbiased[1])
                        if log:
                            log(best_unbiased[3])
                        return best_unbiased[2]
                elif not biased_fallback and best_unbiased is None:
                    biased_kill_frame = frame
                    biased_fallback = [PhantoonPlan(_buttons(beam[i][2] + masks), cw.node, restores) for i, masks, cw, _ in kills[:keep]]
                    if log:
                        log(f"phantoon doppler biased kill f={frame} E={kills[0][2].node.health}, continuing for unbiased kill")
                if best_unbiased is not None and unbiased_frame is not None:
                    wait_lim = (15 if (best_unbiased[1][1] >= 5 and best_unbiased[1][2] >= 160) else 25) if best_unbiased[0][0] else cfg.drop_wait
                    if frame - unbiased_frame >= wait_lim:
                        if out_drops is not None:
                            out_drops.append(best_unbiased[1])
                        if log:
                            log(best_unbiased[3])
                        return best_unbiased[2]
                candidates = [c for c in candidates if c[2].node.boss_hp > 0]
                if not candidates:
                    if best_unbiased is not None:
                        if out_drops is not None:
                            out_drops.append(best_unbiased[1])
                        if log:
                            log(best_unbiased[3])
                        return best_unbiased[2]
                    return biased_fallback
            elif best_unbiased is not None and unbiased_frame is not None:
                wait_lim = (15 if (best_unbiased[1][1] >= 5 and best_unbiased[1][2] >= 160) else 25) if best_unbiased[0][0] else cfg.drop_wait
                if frame - unbiased_frame >= wait_lim:
                    if out_drops is not None:
                        out_drops.append(best_unbiased[1])
                    if log:
                        log(best_unbiased[3])
                    return best_unbiased[2]
            picked = _pick_windows(candidates, width, low_entry_hp=low_entry_hp)
            beam = [
                (slots.slot(bank, i), masks, beam[i][2] + masks, cw, tgt)
                for i, masks, cw, tgt in picked
            ]
            bank = 1 - bank
            low = min(b[3].node.boss_hp for b in beam)
            fast_b = min(beam, key=lambda b: (b[3].wait, b[3].node.boss_hp))
            n = fast_b[3].node
            if log and (low < best or frame % 75 < length):
                log(f"f{frame} low{low} {n.func:04x} hp{n.boss_hp} E{n.health} b{fast_b[3].bias} "
                    f"M{n.missiles} S{n.supers} w{fast_b[3].wait} n={len(beam)}")
            best = min(best, low)
        if best_unbiased is not None:
            if out_drops is not None:
                out_drops.append(best_unbiased[1])
            if log:
                log(best_unbiased[3])
            return best_unbiased[2]
        return biased_fallback
    finally:
        slots.close()
        if owned:
            pool.terminate()
            pool.join()


def _wait_death_and_position(
    session: ControllerSession,
    cfg: PhantoonSearchConfig,
) -> PhantoonCleanResult:
    """Wait through Phantoon's death anim using exact _death_wait_mask until $D82B bit 0."""
    from super_metroid.routes.skills.beam import _wram

    env = getattr(session, "env", None)
    last_hp = int(session.state.health)
    dmgs = heals = 0
    for f in range(1, cfg.boss_bit_grace_frames + 1):
        st = session.state
        if int(st.room_id) != ROOM_PHANTOON:
            return PhantoonCleanResult("left_room", f, 0, int(st.health), int(st.missiles),
                                       int(st.super_missiles), int(st.power_bombs), 0, dmgs, heals)
        if _dead(session):
            return PhantoonCleanResult("samus_died", f, 0, 0, int(st.missiles),
                                       int(st.super_missiles), int(st.power_bombs), 0, dmgs, heals)
        if int(st.health) < last_hp:
            dmgs += 1
        elif int(st.health) > last_hp:
            heals += 1
        last_hp = int(st.health)
        if _boss_bit_set(session):
            return PhantoonCleanResult("phantoon_defeated", f, 0, int(st.health), int(st.missiles),
                                       int(st.super_missiles), int(st.power_bombs), 0, dmgs, heals)
        mask = _death_wait_mask(_wram(env), f) if env is not None else 0
        session.step(_buttons((mask,))[0], "phan_death_wait")
    st = session.state
    return PhantoonCleanResult("boss_bit_timeout", cfg.boss_bit_grace_frames, 0, int(st.health),
                               int(st.missiles), int(st.super_missiles), int(st.power_bombs), 0, dmgs, heals)


_EXIT_CHORDS = (
    0, _LEFT, _LEFT | _RUN, _RIGHT, _RIGHT | _RUN, _JUMP,
    _LEFT | _JUMP, _LEFT | _JUMP | _RUN, _RIGHT | _JUMP, _RIGHT | _JUMP | _RUN,
    _LEFT | _FIRE, _LEFT | _RUN | _FIRE, _LEFT | _JUMP | _FIRE, _LEFT | _JUMP | _RUN | _FIRE,
)


def _exit_chunk(ci: int, chunk: int) -> tuple[int, ...]:
    m = _EXIT_CHORDS[ci]
    return (m,) + (m & ~_FIRE,) * (chunk - 1) if (m & _FIRE) else (m,) * chunk


def _exit_expand(job: tuple) -> tuple:
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import worker_env
    from super_metroid.routes.skills.beam import _wram, live_drops

    where, src, last_idx, dst, chunk = job
    env = worker_env()
    slots = StateSlots.attach(where)
    slots.load(env, src)
    if last_idx >= 0:
        _step_masks(env, _exit_chunk(last_idx, chunk))
    slots.save(env, dst)
    out = []
    for ci in range(len(_EXIT_CHORDS)):
        slots.load(env, dst)
        _step_masks(env, _exit_chunk(ci, chunk))
        ram = _wram(env)
        hp = _u16(ram, 0x09C2)
        if hp == 0:
            continue
        rm = _u16(ram, 0x079B)
        gs = _u16(ram, 0x0998)
        have = (hp, _u16(ram, 0x09C6), _u16(ram, 0x09CA), _u16(ram, 0x09CE))
        drops = () if rm != ROOM_PHANTOON else tuple(live_drops(ram))
        d_open = 1 if rm != ROOM_PHANTOON else int((read_wram_u16(env, 0x100C4) >> 12) == 0)
        d_shot = 1 if (not d_open and _u16(ram, 0x0CCE)) else 0
        out.append((ci, rm, gs, _u16(ram, 0x0AF6), _u16(ram, 0x0AFA), int(ram[0x0A1C]), have, drops, d_open, d_shot))
    return out


def play_phantoon_fast_exit(
    session: ControllerSession, *, min_energy: int = 175, min_missiles: int = 7,
    min_supers: int = 4, min_pbs: int = 5,
    width: int = 96, chunk: int = 3, max_frames: int = 320, jobs: int = 0,
    rom_path: str | None = None,
) -> SuperMetroidState | None:
    """Joint beam search after ``boss_bit``: grab needed death drops & exit left door fast."""
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import get_pool
    from super_metroid.dev.common import SearchEnvFactory, rollout_jobs, state_backend
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.rooms.room_ids import ROOM_WS_BASEMENT
    from super_metroid.routes.skills.beam import _wram

    env = getattr(session, "env", None)
    if env is None:
        return None
    start = env.em.get_state()
    if state_backend(start) != "snes9x":
        return None
    ram0 = _wram(env)
    have0 = tuple(_u16(ram0, a) for a in (0x09C2, 0x09C6, 0x09CA, 0x09CE))
    cap0 = tuple(_u16(ram0, a) for a in (0x09C4, 0x09C8, 0x09CC, 0x09D0))
    avail = _drop_supply(ram0)
    avail_e = max(0, avail[0] - (5 if avail[0] >= 20 else 0))
    target = (
        min(cap0[0], max(have0[0], min(min_energy, have0[0] + avail_e))),
        min(cap0[1], max(have0[1], min(min_missiles, have0[1] + avail[1]))),
        min(cap0[2], max(have0[2], min(min_supers, have0[2] + avail[2]))),
        min(cap0[3], max(have0[3], min(min_pbs, have0[3] + avail[3]))),
    )
    floor_t = (
        min(target[0], max(have0[0], 155)),
        target[1],
        target[2],
        min(target[3], max(have0[3], 3)),
    )
    n_jobs = rollout_jobs("snes9x", jobs)
    resolved_rom = rom_path or (str(getattr(env, "rom_path", "") or "") or None)
    pool_key = ("snes9x", True, resolved_rom) if resolved_rom else ("snes9x", True)
    factory = SearchEnvFactory("snes9x", skip_dsp=True, **({"rom_path": resolved_rom} if resolved_rom else {}))
    pool, owned = get_pool(pool_key, n_jobs, factory)
    slots = StateSlots.create(len(start), width)
    best_ok: tuple[float, int, tuple[int, ...]] | None = None
    first_ok_depth: int | None = None
    best_fallback: tuple[tuple, tuple[int, ...]] | None = None
    try:
        slots.put(0, start)
        frontier: list[tuple] = [(0, -1, ())]
        bank = 1
        for depth in range(1, max_frames // chunk + 1):
            batch = [(slots.path, src, last, slots.slot(bank, i), chunk) for i, (src, last, _) in enumerate(frontier)]
            results = pool.map(_exit_expand, batch, chunksize=1)
            cands = []
            for i, rows in enumerate(results):
                path, src_slot = frontier[i][2], slots.slot(bank, i)
                for ci, rm, gs, x, y, pose, have, drops, d_open, d_shot in rows:
                    npath = path + (ci,)
                    if rm == ROOM_WS_BASEMENT or (rm == ROOM_PHANTOON and gs != 8):
                        if all(have[k] >= floor_t[k] for k in range(4)):
                            cost = (depth * chunk + max(0, target[0] - have[0]) * 1.8
                                    + max(0, target[3] - have[3]) * 40.0 + max(0, target[1] - have[1]) * 12.0)
                            if best_ok is None or (cost, depth) < (best_ok[0], best_ok[1]):
                                best_ok = (cost, depth, npath)
                            if first_ok_depth is None:
                                first_ok_depth = depth
                            if all(have[k] >= target[k] for k in range(4)):
                                first_ok_depth = min(first_ok_depth, depth - 10)
                            continue
                        deficit = (max(0, floor_t[2] - have[2]) * 200 + max(0, floor_t[3] - have[3]) * 160
                                   + max(0, floor_t[1] - have[1]) * 25 + max(0, floor_t[0] - have[0]) * 3)
                        rank = (deficit, depth)
                        if best_fallback is None or rank < best_fallback[0]:
                            best_fallback = (rank, npath)
                        continue
                    if rm != ROOM_PHANTOON or gs != 8:
                        continue
                    need_r = {k for k in range(4) if have[k] < target[k]}
                    useful = [(dx, dy) for r, dx, dy in drops if r in need_r]
                    score = (min(have[2], target[2]) * 260 + min(have[3], target[3]) * 200
                             + min(have[1], target[1]) * 30 + min(have[0], target[0]) * 4.5
                             + (have[0] - min(have[0], target[0])) * 0.1)
                    if useful:
                        score -= min(abs(dx - x) + abs(dy - y) * 0.8 for dx, dy in useful) * 1.4
                        score += 60 * d_open
                    else:
                        score += 280 + 160 * d_open + 35 * d_shot - abs(x - 20) * 2.5 - abs(y - 132) * 1.8
                    door_d = abs(x - 20) + abs(y - 132)
                    cands.append((score, (x // 8, y // 12, pose, have, d_open, d_shot), (src_slot, ci, npath), door_d))
            if first_ok_depth is not None and depth >= first_ok_depth + 10:
                break
            cands.sort(key=lambda c: -c[0])
            nxt, seen, cells = [], set(), Counter()
            if depth * chunk >= 30:
                left = sorted(
                    cands,
                    key=lambda c: (
                        0 if all(c[1][3][k] >= floor_t[k] for k in range(4)) else 1,
                        -(c[1][3][2] * 4 + c[1][3][3] * 3 + (c[1][3][0] >= 145) * 2),
                        -c[1][4],
                        c[3],
                        -c[0],
                    ),
                )
                for _sc, key, node, _d in left:
                    if key not in seen:
                        seen.add(key)
                        nxt.append(node)
                    if len(nxt) >= width // 3:
                        break
            for _sc, key, node, _d in cands:
                cell = (key[0] // 3, key[1] // 3, key[3][2], key[3][3])
                if key in seen or cells[cell] >= max(3, width // 6):
                    continue
                seen.add(key)
                cells[cell] += 1
                nxt.append(node)
                if len(nxt) >= width:
                    break
            if not nxt:
                break
            frontier, bank = nxt, 1 - bank
    finally:
        slots.close()
        if owned:
            pool.terminate()
            pool.join()

    chosen = (best_ok[2] if best_ok is not None else None) or (best_fallback[1] if best_fallback is not None else None)
    if chosen is not None:
        masks = tuple(m for ci in chosen for m in _exit_chunk(ci, chunk))
        for row in _buttons(masks):
            session.step(row, "phantoon_fast_exit")
        if int(session.state.room_id) == ROOM_WS_BASEMENT or int(session.state.game_state) != 8:
            return wait_ordinary_room(session, ROOM_WS_BASEMENT, settle_frames=260, label="phantoon_fast_exit")
    return None


def play_phantoon_candidates(
    env: Any, *, max_candidates: int = 4, config: PhantoonSearchConfig | None = None,
) -> list[tuple[str, Any, bytes]]:
    """Multi-exit provider for R053 Phantoon: races distinct kill plans & exit HP targets."""
    from super_metroid.routes.rooms.wrecked_ship.phantoon_leave import play_phantoon_loot_exit
    from super_metroid.routes.skills.race import RecordingRolloutSession

    cfg = config or PhantoonSearchConfig()
    resolved_rom = str(getattr(env, "rom_path", "") or "") or None
    snap = env.em.get_state()
    env.data.update_ram()
    fast_cap = min(cfg.max_frames, 1_480)
    widths = tuple(dict.fromkeys((*cfg.race_widths, cfg.width)))
    raw_plans: list[tuple[str, PhantoonPlan]] = []
    seen_acts: set[bytes] = set()
    for budget in ((fast_cap, cfg.max_frames) if cfg.max_frames > fast_cap else (cfg.max_frames,)):
        for width in widths:
            try:
                found = search_phantoon_fight(
                    snap, replace(cfg, width=width, max_frames=budget),
                    keep=max(3, max_candidates), rom_path=resolved_rom,
                )
            except (RuntimeError, TimeoutError):
                continue
            for idx, plan in enumerate(found):
                sig = plan.actions.tobytes()
                if sig in seen_acts:
                    continue
                seen_acts.add(sig)
                raw_plans.append((f"w{width}_{idx}", plan))
        if raw_plans:
            break

    out: list[tuple[str, Any, bytes]] = []
    seen_ram: set[bytes] = set()
    exit_targets = (("fast", 160), ("hiE", 185))
    for ptag, plan in raw_plans[: max(3, max_candidates)]:
        for etag, min_e in exit_targets:
            env.em.set_state(snap)
            env.data.update_ram()
            rec = RecordingRolloutSession(env)
            try:
                for buttons in plan.actions:
                    rec.step(buttons, "phantoon_cands")
                if int(rec.state.enemy0_hp) != 0:
                    continue
                res = _wait_death_and_position(rec, cfg)
                if res.outcome != "phantoon_defeated":
                    continue
                st = play_phantoon_fast_exit(rec, min_energy=min_e, rom_path=resolved_rom)
                if st is None:
                    st = play_phantoon_loot_exit(rec, collect=True)
            except (RuntimeError, TimeoutError):
                continue
            ram_b = np.asarray(env.get_ram()).tobytes()
            if ram_b in seen_ram:
                continue
            seen_ram.add(ram_b)
            acts = rec.actions_array()
            tag = (
                f"phantoon:{ptag}_{etag}({len(acts)}f,"
                f"E{st.health}/M{st.missiles}/S{st.super_missiles}/PB{st.power_bombs})"
            )
            out.append((tag, acts, env.em.get_state()))
    out.sort(key=lambda item: len(item[1]))
    # Keep fastest plus best distinct (E//15, PB, S) tiers up to max_candidates.
    if len(out) > max_candidates:
        kept: list[tuple[str, Any, bytes]] = [out[0]]
        seen_tags = {out[0][0]}
        for item in out[1:]:
            if len(kept) >= max_candidates:
                break
            if item[0] not in seen_tags:
                seen_tags.add(item[0])
                kept.append(item)
        out = kept
    if not out:
        env.em.set_state(snap)
        env.data.update_ram()
        rec_fb = RecordingRolloutSession(env)
        play_phantoon_search_fight(rec_fb, config=cfg, rom_path=resolved_rom)
        st = play_phantoon_fast_exit(rec_fb, rom_path=resolved_rom)
        if st is None:
            st = play_phantoon_loot_exit(rec_fb, collect=True)
        acts_fb = rec_fb.actions_array()
        out.append((f"phantoon:default({len(acts_fb)}f)", acts_fb, env.em.get_state()))
    env.em.set_state(snap)
    env.data.update_ram()
    return out
