"""Mother Brain development fight and the Clean post-Rainbow closeout."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from types import SimpleNamespace

import numpy as np

from retro_harness.actions import snes_action
from super_metroid.combat.features import (
    boss_defeated_in_state,
    features_from_state,
    mother_brain_catalog,
)
from super_metroid.combat.primitives import spray_action, ensure_weapon
from super_metroid.ram import (
    ADDR_ENEMY0_HP,
    ADDR_EVENT_FLAGS,
    ADDR_HEALTH,
    ADDR_SAMUS_X,
    BOMBS_MASK,
    EVENT_MOTHER_BRAIN_DEFEATED,
    MORPH_BALL_MASK,
    VARIA_MASK,
    GameplayPhase,
    SuperMetroidState,
    read_wram_u8,
    read_wram_u16,
)
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    fast_select_weapon,
    is_morph,
    morph_pose_confirmed,
    signed_vertical_velocity as _signed_vy,
    stand_fully,
)
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_MOTHER_BRAIN = 0xDD58
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2
PHASE_MB1 = "mb1"
PHASE_MB2 = "mb2"
PHASE_MB3 = "mb3"
ROOM_FIRST_ESCAPE = 0xDE4D
HYPER_BEAM_EQUIPPED = 0x1009
ENEMY_SLOT_SIZE = 0x40
ENEMY_ID_BASE = 0x0F78
BABY_METROID_ENEMY_ID = 0xECBF
ADDR_CHARGE_COUNTER = 0x0CD0
SPACE_JUMP_MASK = 0x0200
MB_REQUIRED_BEAMS = 0x100B  # Charge + Plasma + Ice + Wave
MB_RAINBOW_KNEEL_POSE = 0x00E9  # 233
MB_MIN_SURVIVAL_HP = 340
MB_MIN_AMMO_EQ = 38
# MB2 lookahead dodge: frames rolled ahead, and the macros tried when the default
# controller would be hit within them (each keeps the beam charging).
MB2_LOOK_FRAMES = 40
MB2_DODGE_COMMIT = 4
MB2_DODGES: tuple[tuple[tuple[str, ...], ...], ...] = (
    (("LEFT", "B", "A", "X"),) * 10,
    (("RIGHT", "B", "A", "X"),) * 10,
    (("A", "X"),) * 10,
    (("A", "X"),) * 5 + (("X",),) * 3 + (("A", "X"),) * 4,
    (("DOWN", "X"),) * 10,
    (("LEFT", "B", "X"),) * 10,
    (("RIGHT", "B", "X"),) * 10,
    (("X",),) * 10,
)


class _LookaheadSession:
    """Bare session over the live emulator for save/restore lookahead (the caller restores)."""

    def __init__(self, env: object) -> None:
        from super_metroid.ram import parse_state

        self._parse = parse_state
        self.env, self.frame = env, 0
        self.state = parse_state(env.get_ram())  # type: ignore[attr-defined]

    def step(self, action: object, reason: str = "") -> SuperMetroidState:
        self.env.step(action)  # type: ignore[attr-defined]
        self.frame += 1
        self.state = self._parse(self.env.get_ram())  # type: ignore[attr-defined]
        return self.state
MB_V8_ENTRY_DELAY = 10
MB_V8_FAST_ENTRY_DELAY = 6
_RINKA_ENEMY_ID = 0xD23F
_GLASS_PLM_ID = 0xD6DE

# MB2 live enemy-projectile classification ($1997..$19B9, 18 slots).
MB2_BOMB_PIDS = frozenset({0xCB59, 0x9650, 0x966C, 0x967A, 0xA17B})
MB2_RING_PIDS = frozenset({0xCB4B})
MB2_LASER_CHARGE_PID = 0xCB67
MB2_LASER_BEAM_PID = 0xCB75
MB2_BENIGN_PIDS = frozenset({0x0000, 0xE509, 0xCB91, 0xCB2F, 0xCB3D})


@dataclass(frozen=True)
class MB2ThreatPlan:
    """Classified live projectile evasion plan for Mother Brain Phase 2."""

    want_high: bool
    want_low: bool
    has_laser_beam: bool
    has_laser_charge: bool
    bomb_threat: bool
    ring_threat: bool


def check_mother_brain_phase12_entry(state: SuperMetroidState) -> list[str]:
    """Return entry/resource guard failure reasons for Mother Brain Phase 1 & 2."""
    failures: list[str] = []
    if state.room_id != ROOM_MOTHER_BRAIN:
        failures.append(f"expected room 0x{ROOM_MOTHER_BRAIN:04X}, got 0x{state.room_id:04X}")
    if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        failures.append(f"samus not alive (E={state.health}, phase={state.phase.value})")
    if state.game_state != 8:
        failures.append(f"expected ordinary game_state=8, got {state.game_state}")
    req_items = VARIA_MASK | MORPH_BALL_MASK | BOMBS_MASK | SPACE_JUMP_MASK
    if (state.equipped_items & req_items) != req_items:
        failures.append(
            f"missing required items (need 0x{req_items:04X}, got 0x{state.equipped_items:04X})"
        )
    if (state.equipped_beams & MB_REQUIRED_BEAMS) != MB_REQUIRED_BEAMS:
        failures.append(
            f"missing required beams (need 0x{MB_REQUIRED_BEAMS:04X}, got 0x{state.equipped_beams:04X})"
        )
    ammo_eq = state.missiles + 3 * state.super_missiles
    if ammo_eq < MB_MIN_AMMO_EQ:
        failures.append(
            f"insufficient MB1 ammo: M={state.missiles}, S={state.super_missiles} "
            f"(eq={ammo_eq} < {MB_MIN_AMMO_EQ})"
        )
    total_hp = state.health + state.reserve_health
    if total_hp < MB_MIN_SURVIVAL_HP:
        failures.append(
            f"insufficient survival energy for Rainbow Beam: E={state.health}, "
            f"R={state.reserve_health} (total={total_hp} < {MB_MIN_SURVIVAL_HP})"
        )
    return failures


def choose_mb1_weapon(glass_hits: int, mb_hp: int, missiles: int, supers: int) -> int:
    """Choose Missiles (1) for glass / low-HP finish or Supers (2) for MB1 damage."""
    if glass_hits < 6 and mb_hp == 3000 and missiles > 0:
        return WEAPON_MISSILES
    if supers > 0 and mb_hp >= 250:
        return WEAPON_SUPERS
    if missiles > 0:
        return WEAPON_MISSILES
    if supers > 0:
        return WEAPON_SUPERS
    raise RuntimeError(f"Out of ammo on MB1 (glass_hits={glass_hits}, mb_hp={mb_hp})")


def classify_mb2_threats(
    projs: tuple[tuple[int, int, int], ...] | list[tuple[int, int, int]],
    samus_x: int,
    laser_chg_frames: int,
    *,
    samus_y: int = 195,
) -> MB2ThreatPlan:
    """Classify active MB2 ``(pid, px, py)`` projectiles into high/low evasion targets."""
    laser_beams = [(px, py) for pid, px, py in projs if pid == MB2_LASER_BEAM_PID]
    has_laser_chg = any(pid == MB2_LASER_CHARGE_PID for pid, _, _ in projs)
    laser_wants_low = False
    laser_wants_high = False
    if laser_beams:
        rb_x, rb_y = max(laser_beams, key=lambda t: t[0])
        lb_x, lb_y = min(laser_beams, key=lambda t: t[0])
        if rb_x > lb_x + 10:
            y_at_s = rb_y + ((rb_y - lb_y) / (rb_x - lb_x)) * max(0, samus_x - rb_x)
            if y_at_s < 145.0:
                laser_wants_low = True
            else:
                laser_wants_high = True
        else:
            # First frames of laser spawn at MB2 eye (~100,100) aimed at Samus's current y:
            # immediately jump opposite Samus's current height instead of waiting for slope!
            if samus_y >= 130:
                laser_wants_high = True
            else:
                laser_wants_low = True
    elif has_laser_chg:
        # Bait laser LOW on the floor during charge so frame-0 jump clears it by 80+ px.
        laser_wants_low = True

    bomb_threat = any(pid in MB2_BOMB_PIDS and 85 <= px <= samus_x + 42 for pid, px, _ in projs)
    rings = [(px, py) for pid, px, py in projs if pid in MB2_RING_PIDS and 95 <= px <= samus_x + 28]
    ring_high_only = bool(rings) and all(px >= 145 and py < 105 for px, py in rings)
    ring_threat = bool(rings) and not ring_high_only
    want_low = (laser_wants_low and not bomb_threat and not ring_threat) or (
        ring_high_only and not bomb_threat and not laser_wants_high
    )
    want_high = (not want_low) and (laser_wants_high or bomb_threat or ring_threat)
    return MB2ThreatPlan(
        want_high=want_high,
        want_low=want_low,
        has_laser_beam=bool(laser_beams),
        has_laser_charge=has_laser_chg,
        bomb_threat=bomb_threat,
        ring_threat=ring_threat,
    )


def choose_mb2_action(
    state: SuperMetroidState,
    *,
    head_xy: tuple[int, int],
    charge: int,
    plan: MB2ThreatPlan,
    can_fire: bool,
    jump_held: bool,
) -> tuple[tuple[str, ...], bool, str]:
    """Return ``(buttons, next_jump_held, reason)`` for one MB2 combat frame."""
    hx, hy = head_xy
    svy = _signed_vy(state)

    if plan.want_high:
        # Never break spin into a midair shot while bombs or rings are active below.
        if (
            can_fire
            and charge >= 60
            and state.facing_left
            and state.samus_y <= 84
            and not plan.bomb_threat
            and not plan.ring_threat
            and not plan.has_laser_beam
            and abs((state.samus_y - 16) - hy) <= 26
        ):
            return ("LEFT",), False, "mb2_air_fire"
        # From crouch on floor, stand 1f before spin-jumping so A initiates a real Space Jump.
        if state.vertical_direction == 0 and state.pose in CROUCH_POSES:
            return ("UP", "X"), False, "mb2_stand_jump"
        # On ground takeoff, take a 1-frame runup; jump RIGHT if drifted near MB2 (x<215).
        if state.vertical_direction == 0:
            want_r = state.samus_x < 215
            takeoff_dir = "RIGHT" if want_r else "LEFT"
            wrong_face = (want_r and not state.facing_right) or ((not want_r) and not state.facing_left)
            if wrong_face:
                return (takeoff_dir, "X"), False, "mb2_turn_jump"
            if state.movement_type != 1 or jump_held:
                return (takeoff_dir, "B", "X"), False, "mb2_runup"
            return (takeoff_dir, "B", "X", "A"), True, "mb2_dodge_high"
        # In air: keep high (y <= 68) near x=216..235; Space Jump window requires falling svy >= 2.
        steer = "RIGHT" if state.samus_x < 216 else "LEFT"
        want_up = state.samus_y > 62
        want_a = (
            (state.vertical_direction == 1 and state.samus_y > 46)
            or (svy >= 2 and not jump_held)
        ) if want_up else False
        btns = (steer, "X", "A") if want_a else (steer, "X")
        return btns, want_a, "mb2_dodge_high"

    if state.samus_x < 230:
        if state.vertical_direction == 0 and not state.facing_right:
            return ("RIGHT", "X"), False, "mb2_turn_r"
        return ("RIGHT", "X"), False, "mb2_pos_r"
    if not state.facing_left:
        return ("LEFT", "X"), False, "mb2_face_l"
    if (
        can_fire
        and charge >= 60
        and not plan.has_laser_beam
        and (state.vertical_direction == 0 or abs((state.samus_y - 16) - hy) <= 24)
    ):
        aim = "LEFT" if abs((state.samus_y - 16) - hy) <= 24 else "R"
        return (aim,), False, "mb2_fire"
    if plan.want_low and state.vertical_direction == 0:
        return ("DOWN", "X"), False, "mb2_duck_chg"
    return ("R", "X"), False, "mb2_chg"


def play_mother_brain_phase12(session: ControllerSession, *, dodge_lookahead: bool = False) -> SuperMetroidState:
    """Mother Brain (0xDD58) restore-free Phase 1 & 2 through Rainbow Kneel (pose 233).

    Uses reactive Ice Zebetite Skip (zero pause menu, Screw Attack on), two
    ``r09`` bomb-bounce morph tunnels, dry-ledge Glass + MB1 short-hop kills,
    zero-restore Charge+Plasma+Wave+Ice MB2 with live projectile/laser evasion,
    and post-MB2 lingering-threat dodge until Rainbow Kneel (``pose == 0xE9``)
    for handoff to :func:`play_mother_brain_closeout`.
    """
    label = "mother_brain_phase12"
    env = session.env
    failures = check_mother_brain_phase12_entry(session.state)
    if failures:
        raise RuntimeError(f"{label}: entry guard failed: {'; '.join(failures)}")

    def _all_rinkas() -> list[tuple[int, int, int]]:
        ram = _mb_wram7e(env)
        return [
            (_mb_u16(ram, b + 2), _mb_u16(ram, b + 6), _mb_u16(ram, b + 0x0E))
            for slot in range(16)
            for b in (ENEMY_ID_BASE + slot * ENEMY_SLOT_SIZE,)
            if _mb_u16(ram, b) == _RINKA_ENEMY_ID and _mb_u16(ram, b + 0x14) > 0
        ]

    _mb_hp = lambda: _mb_head_hp(env)  # noqa: E731
    _mb_head = lambda: _mb_head_xy(env)  # noqa: E731
    _glass_hits = lambda: _mb_glass_hits(env)  # noqa: E731
    _rinka_near_zeb1 = lambda: _mb_rinka_near_zeb1(env)  # noqa: E731
    _active_projs = lambda: _mb_active_projs(env)  # noqa: E731
    _check_alive = lambda phase: _mb_check_alive(session, phase)  # noqa: E731
    _fast_select = lambda target, tag: fast_select_weapon(session, target, label=f"{label}_{tag}")  # noqa: E731
    _morph = lambda tag: morph_pose_confirmed(session, label=f"{label}_{tag}", attempts=6)  # noqa: E731
    _unmorph = lambda tag: stand_fully(session, label=f"{label}_{tag}", attempts=12)  # noqa: E731

    _fast_select(0, "init")
    if is_morph(session.state.pose) or session.state.pose in CROUCH_POSES:
        _unmorph("init")

    # === Phase 1: Reactive Ice Zebetite Skip past Zeb1 (x=824) ===
    for attempt in range(6):
        s = _check_alive("p1_zeb_skip")
        if s.samus_x < 810:
            break
        # On retries, ensure we are standing unmorphed east of Zeb1 and reset onto ledge if low.
        if attempt > 0 and s.samus_y > 165:
            jump_h = False
            for _ in range(90):
                s = _check_alive("p1_reset")
                if s.samus_x >= 942 and s.samus_y <= 145 and s.vertical_direction == 0:
                    break
                svy = _signed_vy(s)
                want_a = (
                    (s.vertical_direction == 1 and s.samus_y > 95)
                    or (s.vertical_direction == 0 and not jump_h)
                    or (svy >= 2 and not jump_h)
                ) if s.samus_y > 130 else False
                hold(session, 1, "RIGHT", *(("A",) if want_a else ()), reason=f"{label}_p1_reset")
                jump_h = want_a
        if session.state.samus_x > 870:
            for _ in range(90):
                s = _check_alive("p1_run")
                if s.samus_x <= 942:
                    break
                if s.vertical_direction == 0 and not s.facing_left:
                    hold(session, 1, "LEFT", reason=f"{label}_p1_turn")
                else:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_p1_run")
            hold(session, 1, "LEFT", "R", "A", reason=f"{label}_p1_j1")
        for f in range(160):
            s = _check_alive("p1_bump")
            if s.invincibility_timer > 50:
                break
            want_a = (
                (s.vertical_direction == 1 and s.samus_y > 82)
                or (s.vertical_direction == 0 and f % 2 == 0)
            )
            btns = (
                ("R", "A")
                if (s.samus_x <= 840 and s.vertical_direction == 0 and want_a)
                else ("LEFT", "R", *(("A",) if want_a else ()))
            )
            hold(session, 1, *btns, reason=f"{label}_p1_bump")
        hold(session, 5, reason=f"{label}_p1_kb")
        for _ in range(28):
            if _check_alive("p1_drift").samus_x <= 837:
                break
            hold(session, 1, "LEFT", reason=f"{label}_p1_drift")
        hold(session, 1, reason=f"{label}_p1_gap")
        froze = False
        for _ in range(32):
            s = _check_alive("p1_freeze")
            r3 = _rinka_near_zeb1()
            if r3 is not None and r3[2] > 0:
                froze = True
                break
            if s.samus_y >= 145 and r3 is not None and (r3[3] & 0x0400) == 0:
                hold(session, 1, "DOWN", "RIGHT", reason=f"{label}_p1_aim")
                hold(session, 1, "DOWN", "RIGHT", "X", reason=f"{label}_p1_shoot")
                r3_now = _rinka_near_zeb1()
                if r3_now is not None and r3_now[2] > 0:
                    froze = True
                    break
            else:
                hold(session, 1, "DOWN", reason=f"{label}_p1_fall")
        if froze:
            hold(session, 2, "LEFT", reason=f"{label}_p1_stand")
            hold(session, 5, "A", reason=f"{label}_p1_hop")
            hold(session, 1, "B", "DOWN", "A", reason=f"{label}_p1_da")
            for _ in range(42):
                if _check_alive("p1_clip").samus_x < 805:
                    break
                hold(session, 1, "B", "LEFT", reason=f"{label}_p1_clip")
    if session.state.samus_x >= 810:
        s = session.state
        raise TimeoutError(
            f"{label}[p1_zeb_skip]: failed to clip past Zeb1 after 6 attempts at "
            f"({s.samus_x},{s.samus_y}) E={s.health}"
        )

    # === Phase 2: Two r09 bomb-bounce morph tunnels + dry ledge alignment ===
    def _cross_r09_tunnel(wait_x: int, exit_x: int, tag: str) -> None:
        jump_held = False
        bomb_cd = 0
        for _ in range(580):
            s = _check_alive(tag)
            if s.samus_x <= exit_x:
                _unmorph(tag)
                return
            if is_morph(s.pose):
                if s.selected_item != 0:
                    _fast_select(0, tag)
                if s.samus_y <= 156:
                    hold(session, 1, "LEFT", reason=f"{label}_{tag}_roll")
                elif s.samus_y > 176:
                    _unmorph(tag)
                else:
                    if bomb_cd <= 0 and s.vertical_direction == 0 and s.samus_x <= wait_x + 6:
                        hold(session, 2, "LEFT", "X", reason=f"{label}_{tag}_bomb")
                        bomb_cd = 52
                    else:
                        bomb_cd -= 1
                        steer = (
                            ("LEFT",) if s.samus_x > wait_x - 2
                            else ("RIGHT",) if s.samus_x < wait_x - 6
                            else ("LEFT",)
                        )
                        hold(session, 1, *steer, reason=f"{label}_{tag}_wait")
                continue
            if abs(s.samus_x - wait_x) <= 10 and 148 <= s.samus_y <= 162 and s.vertical_direction == 0:
                _morph(tag)
                bomb_cd = 0
                jump_held = False
                continue
            svy = _signed_vy(s)
            steer = ("LEFT",) if s.samus_x > wait_x + 4 else ("RIGHT",) if s.samus_x < wait_x - 4 else ()
            want_up = s.samus_y > 142 if abs(s.samus_x - wait_x) < 40 else s.samus_y > 102
            want_a = (
                (s.vertical_direction == 1)
                or (s.vertical_direction == 0 and not jump_held)
                or (svy >= 2 and not jump_held)
            ) if want_up else False
            if want_a and s.vertical_direction == 0 and steer and s.pose not in (137, 138):
                want_r = "RIGHT" in steer
                if (want_r and not s.facing_right) or ((not want_r) and not s.facing_left):
                    hold(session, 1, *steer, reason=f"{label}_{tag}_turn")
                    jump_held = False
                    continue
                if s.movement_type == 0:
                    hold(session, 1, *steer, "B", reason=f"{label}_{tag}_runup")
                    jump_held = False
                    continue
            btns = list(steer)
            if steer and abs(s.samus_x - wait_x) > 30 and s.pose not in (137, 138):
                btns.append("B")
            if want_a:
                btns.append("A")
            hold(session, 1, *btns, reason=f"{label}_{tag}_fly")
            jump_held = want_a
        s = session.state
        raise TimeoutError(f"{label}[{tag}]: timed out at ({s.samus_x},{s.samus_y}) pose={s.pose}")

    def _align_dry_ledge() -> None:
        jump_held = False
        for _ in range(260):
            s = _check_alive("p2_ledge")
            if 192 <= s.samus_x <= 204 and s.samus_y <= 159 and s.vertical_direction == 0:
                if not s.facing_left:
                    hold(session, 1, "LEFT", reason=f"{label}_ledge_fl")
                return
            svy = _signed_vy(s)
            steer = ("LEFT",) if s.samus_x > 202 else ("RIGHT",) if s.samus_x < 194 else ()
            want_up = s.samus_y > 158
            want_a = (
                (s.vertical_direction == 1)
                or (s.vertical_direction == 0 and not jump_held)
                or (svy >= 2 and not jump_held)
            ) if want_up else False
            hold(session, 1, *steer, *(("A",) if want_a else ()), reason=f"{label}_align")
            jump_held = want_a

    _cross_r09_tunnel(648, 616, "p2_tun1")
    _cross_r09_tunnel(264, 236, "p2_tun2")
    _align_dry_ledge()

    # === Phase 3: Glass (6M) + MB1 (3,000 HP) from dry ledge (195..201, 155) ===
    last_shot_f = -99
    for f in range(2600):
        s = _check_alive("p3_mb1")
        hp = _mb_hp()
        if hp == 0:
            break
        if s.samus_y > 162 or s.samus_x < 188 or s.samus_x > 210:
            _align_dry_ledge()
            continue
        want_sel = choose_mb1_weapon(_glass_hits(), hp, s.missiles, s.super_missiles)
        if s.selected_item != want_sel:
            _fast_select(want_sel, "p3_sel")
            continue
        if not s.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_p3_fl")
            continue
        blocking = any(
            125 <= rx <= s.samus_x + 8 and abs(ry - (s.samus_y - 10)) <= 20
            for rx, ry, _ in _all_rinkas()
        )
        cooldown = 10 if want_sel == WEAPON_MISSILES else 19
        if s.vertical_direction == 0:
            if f - last_shot_f >= cooldown - 6:
                hold(session, 1, "A", reason=f"{label}_p3_hop")
            else:
                steer = ("LEFT",) if s.samus_x > 201 else ("RIGHT",) if s.samus_x < 195 else ()
                hold(session, 1, *steer, reason=f"{label}_p3_wait")
        else:
            if 108 <= s.samus_y <= 132 and f - last_shot_f >= cooldown and not blocking:
                hold(session, 2, "X", reason=f"{label}_p3_fire")
                last_shot_f = f
            else:
                want_a = s.vertical_direction == 1 and s.samus_y > 116
                hold(session, 1, *(("A",) if want_a else ()), reason=f"{label}_p3_air")
    else:
        s = session.state
        raise TimeoutError(
            f"{label}[p3_mb1]: timed out (hp={_mb_hp()}, gh={_glass_hits()}, "
            f"M={s.missiles}, S={s.super_missiles}, E={s.health})"
        )

    # === Phase 4: MB2 (18,000 HP) zero-restore charged fight + Rainbow Kneel ===
    _fast_select(0, "p4_beam")
    for f in range(1800):
        s = _check_alive("p4_wait_spawn")
        if _mb_hp() > 3000:
            break
        if s.samus_y > 162:
            svy = _signed_vy(s)
            want_a = (
                s.vertical_direction == 1
                or (s.vertical_direction == 0 and f % 2 == 0)
                or (svy >= 2 and f % 2 == 0)
            )
            steer = ("LEFT",) if s.samus_x > 202 else ("RIGHT",) if s.samus_x < 194 else ()
            hold(session, 1, *steer, "X", *(("A",) if want_a else ()), reason=f"{label}_p4_up")
        else:
            steer = ("LEFT",) if s.samus_x > 203 else ("RIGHT",) if s.samus_x < 193 else ()
            hold(session, 1, *steer, "X", reason=f"{label}_p4_wait")
    else:
        raise TimeoutError(f"{label}[p4_wait_spawn]: MB2 did not spawn (hp={_mb_hp()})")

    # Drop right onto drained floor (x>=228, y=195) while pre-charging X.
    for _ in range(420):
        s = _check_alive("p4_drop")
        if s.samus_y >= 190 and s.samus_x >= 228 and s.vertical_direction == 0:
            break
        steer = ("RIGHT",) if s.samus_x < 232 else ()
        hold(session, 1, *steer, "X", reason=f"{label}_p4_drop")

    def _mb2_default(s: SuperMetroidState, mem: tuple[bool, int], f: int) -> tuple[tuple[str, ...], int, tuple[bool, int], str]:
        projs = _active_projs()
        plan = classify_mb2_threats(projs, s.samus_x, mem[1], samus_y=s.samus_y)
        chg_f = mem[1] + 1 if plan.has_laser_charge else (mem[1] if plan.has_laser_beam else 0)
        btns, held, why = choose_mb2_action(
            s,
            head_xy=_mb_head(),
            charge=read_wram_u16(env, ADDR_CHARGE_COUNTER),
            plan=plan,
            can_fire=f >= 280,
            jump_held=mem[0],
        )
        return btns, (2 if why in ("mb2_fire", "mb2_air_fire") else 1), (held, chg_f), why

    def _mb2_rollout(first: tuple[tuple[str, ...], ...], mem: tuple[bool, int], f0: int) -> tuple[int, int]:
        """Energy lost and MB2 damage dealt over the horizon: ``first`` frames, then the default."""
        probe = _LookaheadSession(env)
        e0, hp0, k = probe.state.health, _mb_hp(), 0
        for btns in first:
            hold(probe, 1, *btns, reason="mb2_look")
            mem, k = ("A" in btns, mem[1]), k + 1
        while k < MB2_LOOK_FRAMES and probe.state.health > 0 and _mb_hp() > 0:
            btns, n, mem, _why = _mb2_default(probe.state, mem, f0 + k)
            hold(probe, n, *btns, reason="mb2_look")
            k += n
        return e0 - max(0, probe.state.health), hp0 - _mb_hp()

    mem: tuple[bool, int] = (False, 0)
    dodges = 0
    for f in range(4800):
        s = _check_alive("p4_mb2")
        if _mb_hp() == 0:
            break
        if dodge_lookahead and _active_projs():
            snap = env.em.get_state()
            base_loss, _ = _mb2_rollout((), mem, f)
            env.em.set_state(snap)
            if base_loss > 0:
                best: tuple[tuple[int, int], tuple[tuple[str, ...], ...]] | None = None
                for macro in MB2_DODGES:
                    loss, dealt = _mb2_rollout(macro, mem, f)
                    env.em.set_state(snap)
                    if best is None or (loss, -dealt) < best[0]:
                        best = ((loss, -dealt), macro)
                if best is not None and best[0][0] < base_loss:
                    dodges += 1
                    for btns in best[1][:MB2_DODGE_COMMIT]:
                        hold(session, 1, *btns, reason=f"{label}_mb2_lookahead_dodge")
                        mem = ("A" in btns, mem[1])
                    continue
        btns, n, mem, why = _mb2_default(s, mem, f)
        hold(session, n, *btns, reason=f"{label}_{why}")
    else:
        s = session.state
        raise TimeoutError(f"{label}[p4_mb2]: timed out with MB2 hp={_mb_hp()}, E={s.health}")

    if dodge_lookahead:
        print(f"[{label}] MB2 down with E={session.state.health}; {dodges} lookahead dodges", flush=True)
    laser_chg_f = mem[1]
    # Post-MB2: keep dodging ANY lingering in-flight laser/bomb/ring until clear, then settle for Rainbow Kneel.
    jump_held = False
    for f in range(1800):
        s = _check_alive("p4_rainbow")
        if s.pose == MB_RAINBOW_KNEEL_POSE and s.game_state == 8:
            return s
        projs = _active_projs()
        if f < 220 and projs:
            plan = classify_mb2_threats(projs, s.samus_x, laser_chg_f, samus_y=s.samus_y)
            if plan.has_laser_charge:
                laser_chg_f += 1
            elif not plan.has_laser_beam:
                laser_chg_f = 0
            if plan.want_high:
                svy = _signed_vy(s)
                want_a = (
                    (s.vertical_direction == 1 and s.samus_y > 46)
                    or (s.vertical_direction == 0 and not jump_held)
                    or (svy >= 2 and not jump_held)
                ) if s.samus_y > 58 else False
                steer = "RIGHT" if s.samus_x < 226 else "LEFT"
                hold(session, 1, steer, *(("A",) if want_a else ()), reason=f"{label}_post_high")
                jump_held = want_a
                continue
            if plan.want_low and s.vertical_direction == 0:
                jump_held = False
                hold(session, 1, "DOWN", reason=f"{label}_post_low")
                continue
        jump_held = False
        steer = ("RIGHT",) if s.samus_x < 210 else ("LEFT",) if s.samus_x > 234 else ()
        hold(session, 1, *steer, reason=f"{label}_wait_rainbow")
    s = session.state
    raise TimeoutError(
        f"{label}[p4_rainbow]: Rainbow kneel (pose 0x{MB_RAINBOW_KNEEL_POSE:02X}) not reached: "
        f"pose={s.pose}, E={s.health}, xy=({s.samus_x},{s.samus_y})"
    )


def play_mother_brain_phase12_v8_entry(session: ControllerSession) -> SuperMetroidState:
    """:func:`play_mother_brain_phase12` after the searched V8 post-G4 entry delay.

    The fight depends on the arrival RNG: from the V8 r328 leave a save/restore
    sweep of 0..47 idle frames cleared only at 10 and 12 (10 is faster). A
    changed predecessor needs a new sweep.
    """
    hold(session, MB_V8_ENTRY_DELAY, reason="mother_brain_phase12_entry_delay")
    return play_mother_brain_phase12(session)


def play_mother_brain_phase12_v8_fast_entry(session: ControllerSession) -> SuperMetroidState:
    """Same fight, delay searched for the faster V8 Metroid-room line.

    From that line's r328 leave a 0..143 sweep cleared at 0, 1, 2, 5, 6 and 16.
    """
    hold(session, MB_V8_FAST_ENTRY_DELAY, reason="mother_brain_phase12_entry_delay")
    return play_mother_brain_phase12(session)


def _lookahead_hyper_kill(
    session: ControllerSession, hp_address: int, *,
    horizon: int = 38, home: int = 152, health_weight: float = 0.12, timeout_frames: int = 2200,
) -> int:
    """Play each Hyper shot along the soonest-hitting input; return lookahead restores."""
    from super_metroid.dev.common import make_search_env

    live_env = session.env
    search_env = None if hasattr(live_env, "wram") else make_search_env()
    env = search_env if search_env is not None else live_env
    steer_specs: tuple[tuple[tuple[str, ...], int], ...] = (
        ((), 3),
        (("LEFT",), 3),
        (("LEFT", "B"), 10),
        (("RIGHT",), 3),
        (("RIGHT", "B"), 10),
    )
    options = []
    for aim, jump, (steer, steps), phase in product(
        (("R",), ("UP",), ()), (0, 8, 22), steer_specs, (0, 1)
    ):
        options.append([_mb_act(
            *(steer if i < steps else ()), *aim, *(("A",) if i < jump else ()),
            *(("X",) if i % 2 == phase else ()),
        ) for i in range(horizon)])
    restores = spent = 0
    hp = _mb_u16(_mb_wram7e(live_env), hp_address)
    try:
        while hp:
            if spent >= timeout_frames:
                raise TimeoutError("Hyper Beam did not defeat Mother Brain")
            snapshot = live_env.em.get_state()
            if search_env is not None:
                search_env.em.set_state(snapshot)
                snapshot = search_env.em.get_state()
            health = _mb_u16(_mb_wram7e(env), ADDR_HEALTH)
            # Preserve enough energy for the Tourian escape Climb shinespark (~150 HP + safety margin).
            high_floor = 310 if health > 325 else (215 if health > 235 else (80 if health > 120 else 1))
            min_hp = 215 if health > 235 else (80 if health > 120 else 1)
            best = None  # (rank, frames to use, inputs, hit)
            for inputs in options:
                env.em.set_state(snapshot)
                restores += 1
                limit = horizon if best is None or best[0][0] or best[0][1] else min(horizon, int(best[0][2]) + 1)
                hit = 0
                for i, action in enumerate(inputs[:limit]):
                    env.em.set_button_mask(action, 0)
                    env.em.step()
                    if _mb_u16(_mb_wram7e(env), hp_address) < hp:
                        hit = i + 1
                        break
                wram = _mb_wram7e(env)
                left = _mb_u16(wram, ADDR_HEALTH)
                if left < min_hp:
                    continue
                sx_now = _mb_u16(wram, ADDR_SAMUS_X)
                used = hit or horizon
                cost = used + health_weight * (health - left) + 0.05 * abs(sx_now - home)
                rank = (0 if left >= high_floor else 1, 0 if hit else 1, cost)
                if best is None or rank < best[0]:
                    best = (rank, used, inputs, hit)
                if hit and hit <= 19 and left == health and abs(sx_now - home) <= 45:
                    break
            if search_env is None:
                live_env.em.set_state(snapshot)
                live_env.data.update_ram()
            if best is None:
                raise RuntimeError("no Mother Brain lookahead candidate survives")
            for action in best[2][: best[1] if best[3] else 5]:
                session.step(action, "mother_brain_closeout_lookahead")
                spent += 1
                if session.state.health <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                    raise RuntimeError("Samus died during Mother Brain closeout")
                if _mb_u16(_mb_wram7e(live_env), hp_address) == 0:
                    break
            hp = _mb_u16(_mb_wram7e(live_env), hp_address)
    finally:
        if search_env is not None:
            search_env.close()
    return restores


def play_mother_brain_closeout_close(session: ControllerSession) -> SimpleNamespace:
    """:func:`play_mother_brain_closeout` with the close-range lookahead MB3 kill."""
    return play_mother_brain_closeout(session, lookahead=True)


def play_mother_brain_closeout(session: ControllerSession, *, lookahead: bool = False) -> SimpleNamespace | None:
    """From the Rainbow kneel or later, defeat MB3 and enter the escape."""
    env = session.env
    restores = 0
    if session.state.room_id != ROOM_MOTHER_BRAIN:
        raise RuntimeError("Mother Brain closeout requires the Mother Brain room")

    event_byte, event_bit = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)

    def defeated() -> bool:
        return bool(read_wram_u8(env, ADDR_EVENT_FLAGS + event_byte) & (1 << event_bit))

    def step(*buttons: str) -> None:
        hold(session, 1, *buttons, reason="mother_brain_closeout")
        if session.state.health <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError("Samus died during Mother Brain closeout")

    if not defeated():
        for _ in range(8500):
            state = session.state
            if (
                state.equipped_beams == HYPER_BEAM_EQUIPPED
                and state.pose not in (0xE9, 0xEB)
                and all(
                    read_wram_u16(env, ENEMY_ID_BASE + slot * ENEMY_SLOT_SIZE)
                    != BABY_METROID_ENEMY_ID
                    for slot in range(16)
                )
            ):
                break
            step()
        else:
            raise TimeoutError("Mother Brain closeout is waiting for Hyper Beam")

        # The head is in slot 1. Aim diagonally up-left from the crater lip.
        hp_address = ADDR_ENEMY0_HP + ENEMY_SLOT_SIZE
        if lookahead:
            restores = _lookahead_hyper_kill(session, hp_address)
        for frame in range(2500):
            if read_wram_u16(env, hp_address) == 0:
                break
            state = session.state
            if state.samus_x < 231:
                step("RIGHT")
            elif not state.facing_left:
                step("LEFT")
            else:
                step("R", "X") if frame % 3 == 0 else step("R")
        else:
            raise TimeoutError("Hyper Beam did not defeat Mother Brain")

        # Pre-position Samus on the west escape hatch while MB3's death sequence plays (~1,295f)
        # so she crosses into 0xDE4D on the first possible frame when the escape unlocks.
        fall_frames, jump_held = 0, False
        for frame in range(1800):
            if defeated():
                break
            state = session.state
            if state.phase is not GameplayPhase.ORDINARY_GAMEPLAY or frame < 20:
                step()
                continue
            fall_frames, jump_held = _mb_escape_step(state, step, frame, fall_frames, jump_held, prepos=True)
        else:
            raise TimeoutError("Mother Brain defeat did not start the escape")

    fall_frames, jump_held = 0, False
    for frame in range(1200):
        state = session.state
        if state.room_id == ROOM_FIRST_ESCAPE and state.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            return SimpleNamespace(fight=SimpleNamespace(rollout_restores=restores)) if lookahead else None
        if state.phase is not GameplayPhase.ORDINARY_GAMEPLAY:
            step()
            continue
        fall_frames, jump_held = _mb_escape_step(state, step, frame, fall_frames, jump_held, prepos=False)
    raise TimeoutError("Mother Brain closeout did not reach the first escape room")


def _mb_escape_step(
    state: SuperMetroidState, step: object, frame: int, fall_frames: int, jump_held: bool, *, prepos: bool,
) -> tuple[int, bool]:
    fall_frames = fall_frames + 1 if state.vertical_direction == 2 else 0
    x, y = state.samus_x, state.samus_y
    jump = x < 95 and y > 142 and (
        (state.vertical_direction == 0 and not jump_held)
        or state.vertical_direction == 1
        or (fall_frames >= 2 and not jump_held)
    )
    fire = x < 85 and y <= 155 and frame % 4 == 0
    if prepos and x <= 24 and y <= 142:
        step("LEFT", *(("X",) if fire else ()))  # type: ignore[operator]
    else:
        step("LEFT", "B", *(("A",) if jump else ()), *(("X",) if fire else ()))  # type: ignore[operator]
    return fall_frames, jump


@dataclass(frozen=True)
class MotherBrainStrategy:
    """Tunable spray parameters for the three Mother Brain phases."""

    fire_period: int = 3
    max_fight_frames: int = 30_000
    weapon: int = WEAPON_MISSILES
    # HP values are the catalog's phase maxima; they label observed phases,
    # not progression state and are not written back to the emulator.
    phase_thresholds: tuple[int, int] = (3_000, 18_000)


@dataclass(frozen=True)
class MotherBrainEvidence:
    """Measured result of one development-only Mother Brain attempt."""

    start_frame: int
    body_zero_frame: int | None
    boss_bit_frame: int | None
    event_frame: int | None
    end_frame: int
    peak_body_hp: int
    min_body_hp: int
    action_frames: int
    final_body_hp: int
    boss_bit_set: bool
    event_set: bool
    phase_timeline: tuple[dict[str, object], ...]
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {
            k: (list(v) if k == "phase_timeline" else v)
            for k in self.__dataclass_fields__
            for v in (getattr(self, k),)
        }


def mother_brain_phase(
    state: SuperMetroidState,
    strategy: MotherBrainStrategy = MotherBrainStrategy(),
) -> str:
    """Return the phase label implied by the observed enemy HP."""
    first, second = strategy.phase_thresholds
    hp = int(state.enemy0_hp)
    if hp <= first:
        return PHASE_MB1
    if hp <= second:
        return PHASE_MB2
    return PHASE_MB3


def _boss_bit_set(state: SuperMetroidState) -> bool:
    catalog = mother_brain_catalog()
    index = catalog.boss_area_index
    return bool(
        index is not None
        and index < len(state.boss_bits)
        and state.boss_bits[index] & catalog.boss_bit_mask
    )


def _event_set(state: SuperMetroidState) -> bool:
    event_id = mother_brain_catalog().defeat_event_id
    if event_id is None:
        return False
    byte_index = event_id >> 3
    return bool(
        byte_index < len(state.event_flags)
        and state.event_flags[byte_index] & (1 << (event_id & 7))
    )


def fight_mother_brain_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: MotherBrainStrategy = MotherBrainStrategy(),
) -> tuple[str, ...]:
    """Return one pure spray action, or no action after defeat/event."""
    catalog = mother_brain_catalog()
    if boss_defeated_in_state(state, catalog) or state.enemy0_hp == 0:
        return ()
    features = features_from_state(state, catalog)
    if features.enemy_defeated:
        return ()
    # Phase classification is retained for evidence and future phase-specific
    # policies; this first scaffold uses one spray policy for all phases.
    mother_brain_phase(state, strategy)
    return spray_action(
        frame_index,
        face="RIGHT",
        fire_period=strategy.fire_period,
        fire_hold_frames=1,
        jump_period=0,
        dash_when_not_jumping=True,
        fire_button="X",
    )


def play_mother_brain_fight(
    session: ControllerSession,
    *,
    strategy: MotherBrainStrategy = MotherBrainStrategy(),
) -> MotherBrainEvidence:
    """Run a bounded fight from an already-entered Mother Brain room.

    This is developmentOnly evidence.  It does not implement rainbow-beam or
    hyper-beam special handling, and it does not initiate the escape.
    """
    catalog = mother_brain_catalog()
    start = session.frame
    if session.state.room_id != ROOM_MOTHER_BRAIN:
        raise RuntimeError(
            f"Mother Brain fight expected room 0x{ROOM_MOTHER_BRAIN:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    ensure_weapon(session, strategy.weapon)
    initial_hp = int(session.state.enemy0_hp)
    peak_hp = initial_hp
    min_hp = initial_hp
    body_zero_frame: int | None = start if initial_hp == 0 else None
    boss_bit_frame: int | None = start if _boss_bit_set(session.state) else None
    event_frame: int | None = start if _event_set(session.state) else None
    phase_timeline: list[dict[str, object]] = []
    previous_phase: str | None = None
    prev_hp = initial_hp

    for index in range(strategy.max_fight_frames):
        state = session.state
        phase = mother_brain_phase(state, strategy)
        if phase != previous_phase:
            phase_timeline.append({"phase": phase, "frame": session.frame, "hp": int(state.enemy0_hp)})
            previous_phase = phase
        if boss_defeated_in_state(state, catalog):
            boss_bit_frame = boss_bit_frame or session.frame
            if _event_set(state):
                event_frame = event_frame or session.frame
            break
        if state.enemy0_hp == 0 or body_zero_frame is not None:
            break

        names = fight_mother_brain_action(state, index, strategy)
        hold(session, 1, *names, reason="fight_mother_brain" if names else "fight_mother_brain_idle")
        post = session.state
        hp = int(post.enemy0_hp)
        if 0 <= hp <= catalog.phases[-1].max_hp:
            peak_hp = max(peak_hp, hp)
            min_hp = min(min_hp, hp)
        if body_zero_frame is None and hp == 0 and prev_hp > 0:
            body_zero_frame = session.frame
            min_hp = 0
        if boss_bit_frame is None and _boss_bit_set(post):
            boss_bit_frame = session.frame
        if event_frame is None and _event_set(post):
            event_frame = session.frame
        prev_hp = hp
        if body_zero_frame is not None or boss_bit_frame is not None:
            break

    final_hp = int(session.state.enemy0_hp)
    boss_set = _boss_bit_set(session.state)
    event_set = _event_set(session.state)
    if event_set:
        outcome = "mother_brain_defeated_event_set"
    elif boss_set:
        outcome = "mother_brain_defeated"
    elif body_zero_frame is not None:
        outcome = "mother_brain_body_zero_no_event"
    else:
        outcome = "timeout"

    return MotherBrainEvidence(
        start_frame=start,
        body_zero_frame=body_zero_frame,
        boss_bit_frame=boss_bit_frame,
        event_frame=event_frame,
        end_frame=session.frame,
        peak_body_hp=peak_hp,
        min_body_hp=min_hp,
        action_frames=session.frame - start,
        final_body_hp=final_hp,
        boss_bit_set=boss_set,
        event_set=event_set,
        phase_timeline=tuple(phase_timeline),
        outcome=outcome,
    )


# ============================================================================
# Unified adaptive Mother Brain solver (Plasma or No-Plasma, SJ or Hi-Jump):
# Ice Zeb Skip -> standing-R MB1 -> high-cadence MB2 -> MB3 Hyper closeout.
# Replaces siloed combat/prkd_mother_brain.py.
# ============================================================================

_HI_JUMP_MASK = 0x0100
_CHARGE_MASK = 0x1000
_ICE_MASK = 0x0002
_ADAPTIVE_MB_REQ_ITEMS = VARIA_MASK | MORPH_BALL_MASK | BOMBS_MASK | _HI_JUMP_MASK
_ADAPTIVE_MB_REQ_BEAMS = _CHARGE_MASK | _ICE_MASK
_MB_TARGET_X = 212
_MB2_LOOK_HORIZON = 68
_MB2_DODGE_COMMIT = 5

_MB2_DODGE_SPECS: tuple[tuple[tuple[str, ...], ...], ...] = (
    (("DOWN", "X"),) * 16, (("DOWN", "X"),) * 28, (("R", "X"),) * 14,
    (("RIGHT", "B", "X"),) * 14, (("LEFT", "B", "X"),) * 14,
    (("RIGHT", "B", "X"),) * 24, (("LEFT", "B", "X"),) * 24,
    (("A", "X"),) * 8 + (("X",),) * 10, (("A", "X"),) * 16, (("A", "X"),) * 24,
    (("UP", "X"),) * 2 + (("A", "X"),) * 20, (("UP", "X"),) * 2 + (("A", "X"),) * 28,
    (("DOWN", "X"),) * 6 + (("UP", "X"),) * 2 + (("A", "X"),) * 18,
    (("RIGHT", "A", "X"),) * 18, (("LEFT", "A", "X"),) * 18,
    (("RIGHT", "B", "A", "X"),) * 18, (("LEFT", "B", "A", "X"),) * 18,
    (("RIGHT", "B", "A", "X"),) * 26, (("LEFT", "B", "A", "X"),) * 26,
    (("UP", "X"),) * 2 + (("RIGHT", "B", "A", "X"),) * 22,
    (("UP", "X"),) * 2 + (("LEFT", "B", "A", "X"),) * 22,
)

_MB_ACT_CACHE: dict[tuple[str, ...], np.ndarray] = {}


def _mb_act(*buttons: str) -> np.ndarray:
    arr = _MB_ACT_CACHE.get(buttons)
    if arr is None:
        arr = snes_action(*buttons, dtype=np.int8)
        _MB_ACT_CACHE[buttons] = arr
    return arr


_MB2_DODGE_ACTS: tuple[tuple[np.ndarray, ...], ...] = tuple(
    tuple(_mb_act(*b) for b in macro) for macro in _MB2_DODGE_SPECS
)

_MB2_REWIND_ACTS: tuple[tuple[np.ndarray, ...], ...] = (
    (_mb_act("LEFT", "B", "X"),) * 45, (_mb_act("RIGHT", "B", "X"),) * 45, (_mb_act("DOWN", "X"),) * 55,
    (_mb_act("LEFT", "B", "A", "X"),) * 28 + (_mb_act("LEFT", "B", "X"),) * 20,
    (_mb_act("RIGHT", "B", "A", "X"),) * 28 + (_mb_act("RIGHT", "B", "X"),) * 20,
    (_mb_act("A", "X"),) * 28 + (_mb_act("LEFT", "B", "X"),) * 20,
    (_mb_act("A", "X"),) * 28 + (_mb_act("RIGHT", "B", "X"),) * 20,
    (_mb_act("LEFT", "B", "X"),) * 25 + (_mb_act("A", "X"),) * 24,
    (_mb_act("RIGHT", "B", "X"),) * 25 + (_mb_act("A", "X"),) * 24,
    (_mb_act("DOWN", "X"),) * 22 + (_mb_act("LEFT", "B", "A", "X"),) * 26,
    (_mb_act("DOWN", "X"),) * 22 + (_mb_act("RIGHT", "B", "A", "X"),) * 26,
    (_mb_act("X"),) * 14 + (_mb_act("LEFT", "B", "A", "X"),) * 30,
    (_mb_act("X"),) * 14 + (_mb_act("RIGHT", "B", "A", "X"),) * 30,
    (_mb_act("LEFT", "B", "X"),) * 22 + (_mb_act("RIGHT", "B", "X"),) * 24,
)


@dataclass(frozen=True)
class MotherBrainFullResult:
    """Per-stage verified telemetry for a unified adaptive Mother Brain clear."""

    zeb1_frames: int
    zeb1_hp: int
    stage1_frames: int
    stage1_hp: int
    mb1_frames: int
    mb1_hp: int
    mb1_missiles_left: int
    mb1_supers_left: int
    mb2_frames: int
    mb2_hp_pre_rainbow: int
    mb2_dodges: int
    mb2_shots: int
    rainbow_frames: int
    rainbow_hp: int
    mb3_frames: int
    final_hp: int
    total_frames: int

    def to_dict(self) -> dict[str, int]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def _mb_wram7e(env: object) -> object:
    w = getattr(env, "wram", None)
    return w if w is not None else env.data.memory.blocks[0x7E0000]  # type: ignore[attr-defined]


def _mb_u16(ram: object, off: int) -> int:
    return int(ram[off]) | (int(ram[off + 1]) << 8)  # type: ignore[index]


def _mb_head_hp(env: object) -> int:
    return _mb_u16(_mb_wram7e(env), ENEMY_ID_BASE + ENEMY_SLOT_SIZE + 0x14)


def _mb_head_xy(env: object) -> tuple[int, int]:
    ram = _mb_wram7e(env)
    base = ENEMY_ID_BASE + ENEMY_SLOT_SIZE
    return (_mb_u16(ram, base + 2), _mb_u16(ram, base + 6))


def _mb_missile_in_flight(env: object) -> bool:
    ram = _mb_wram7e(env)
    return any((_mb_u16(ram, 0x0C18 + 2 * j) & 0x0F00) == 0x0100 for j in range(5))


def _mb_glass_hits(env: object) -> int:
    ram = _mb_wram7e(env)
    for slot in range(39, -1, -1):
        if _mb_u16(ram, 0x1C37 + 2 * slot) == _GLASS_PLM_ID:
            return _mb_u16(ram, 0x1DC7 + 2 * slot)
    return 99


def _mb_rinka_near_zeb1(env: object) -> tuple[int, int, int, int] | None:
    ram = _mb_wram7e(env)
    best: tuple[int, int, int, int] | None = None
    for slot in range(16):
        b = ENEMY_ID_BASE + slot * ENEMY_SLOT_SIZE
        if _mb_u16(ram, b) == _RINKA_ENEMY_ID and _mb_u16(ram, b + 0x14) > 0:
            rx, ry = _mb_u16(ram, b + 2), _mb_u16(ram, b + 6)
            frz, props = _mb_u16(ram, b + 0x26), _mb_u16(ram, b + 0x0E)
            if 805 <= rx <= 845 and 145 <= ry <= 185:
                cand = (rx, ry, frz, props)
                if slot == 3:
                    return cand
                if best is None:
                    best = cand
    return best


def _mb_active_projs(env: object) -> list[tuple[int, int, int]]:
    ram = _mb_wram7e(env)
    out: list[tuple[int, int, int]] = []
    for j in range(18):
        pid = _mb_u16(ram, 0x1997 + 2 * j)
        if pid not in MB2_BENIGN_PIDS:
            out.append((pid, _mb_u16(ram, 0x1A4B + 2 * j), _mb_u16(ram, 0x1A93 + 2 * j)))
    return out


def _read_mb2_fast(env: object) -> tuple[int, int, int, int, int, int, int, int, int, int]:
    ram = _mb_wram7e(env)
    return (
        _mb_u16(ram, 0x0AF6), _mb_u16(ram, 0x0AFA), _mb_u16(ram, 0x09C2),
        _mb_u16(ram, 0x0B36), _mb_u16(ram, 0x0A1C), int(ram[0x0A1E]),  # type: ignore[index]
        _mb_u16(ram, 0x0CD0), _mb_u16(ram, 0x0FCC), _mb_u16(ram, 0x0FBA), _mb_u16(ram, 0x0FBE),
    )


def _mb_check_alive(session: ControllerSession, phase: str) -> SuperMetroidState:
    st = session.state
    if st.room_id != ROOM_MOTHER_BRAIN:
        raise RuntimeError(f"mother_brain[{phase}]: left 0xDD58 (0x{st.room_id:04X})")
    if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        raise RuntimeError(f"mother_brain[{phase}]: Samus died at ({st.samus_x},{st.samus_y})")
    return st


def _mb_align_dry_ledge(session: ControllerSession, tag: str = "ledge") -> None:
    for f in range(200):
        s = _mb_check_alive(session, tag)
        if 194 <= s.samus_x <= 198 and s.samus_y <= 159 and s.vertical_direction == 0:
            if s.samus_x <= 195 and s.facing_left:
                hold(session, 1, "RIGHT", "R", reason=f"mb_{tag}_brake")
            hold(session, 1, *(("LEFT", "R") if not session.state.facing_left else ("R",)), reason=f"mb_{tag}_aim")
            return
        steer = ("LEFT",) if s.samus_x > 197 else ("RIGHT",) if s.samus_x < 195 else ()
        want_a = (
            (s.vertical_direction == 0 and (s.samus_y > 158 or s.samus_x > 218) and f % 2 == 0)
            or (s.vertical_direction == 1 and s.samus_y > 136)
        )
        hold(session, 1, *steer, *(("A",) if want_a else ()), reason=f"mb_{tag}_align")
    s = session.state
    raise TimeoutError(f"mother_brain[{tag}]: could not reach dry ledge from ({s.samus_x},{s.samus_y})")


def _mb_run_morph_tunnel(
    session: ControllerSession, jump_x: int, a_hold: int, morph_delay: int, exit_x: int, max_roll: int, tag: str, *, check_alive: bool,
) -> bool:
    for _ in range(55):
        st = _mb_check_alive(session, tag) if check_alive else session.state
        if st.samus_x <= jump_x:
            break
        hold(session, 1, "LEFT", "B", reason=f"mb_{tag}_run")
    hold(session, a_hold, "LEFT", "A", reason=f"mb_{tag}_jump")
    if morph_delay:
        hold(session, morph_delay, "LEFT", reason=f"mb_{tag}_coast")
    hold(session, 2, "DOWN", reason=f"mb_{tag}_m1")
    hold(session, 1, reason=f"mb_{tag}_m0")
    hold(session, 2, "DOWN", reason=f"mb_{tag}_m2")
    for _ in range(max_roll):
        hold(session, 1, "LEFT", reason=f"mb_{tag}_roll")
        st = _mb_check_alive(session, tag) if check_alive else session.state
        if st.health <= 0:
            return False
        if st.samus_x <= exit_x:
            return True
    return False


def _mb_try_midair_morph_tunnel(
    session: ControllerSession, *, edge_x: int, exit_x: int, tag: str, max_roll: int = 40,
) -> bool:
    from super_metroid.routes.skills import race

    env = session.env
    snap = env.em.get_state()
    best: tuple[int, int, int, int, int] | None = None
    for jump_x in range(edge_x + 1, edge_x + 16, 3):
        for a_hold in (4, 2, 6, 8):
            for morph_delay in (8, 6, 10, 4, 12, 2):
                env.em.set_state(snap)
                probe = race.RolloutSession(env)
                e0 = probe.state.health
                if _mb_run_morph_tunnel(probe, jump_x, a_hold, morph_delay, exit_x, max_roll, "probe", check_alive=False):
                    cand = (e0 - probe.state.health, probe.frame, jump_x, a_hold, morph_delay)
                    if best is None or cand < best:
                        best = cand
                if best is not None and best[0] == 0:
                    break
            if best is not None and best[0] == 0:
                break
        if best is not None and best[0] == 0:
            break
    env.em.set_state(snap)
    if best is None:
        return False
    _, _, jump_x, a_hold, morph_delay = best
    _mb_run_morph_tunnel(session, jump_x, a_hold, morph_delay, exit_x, max_roll + 4, tag, check_alive=True)
    stand_fully(session, label=f"mb_{tag}_unm", attempts=10)
    return session.state.samus_x <= exit_x


def _mb_tunnel_bomb_fallback(session: ControllerSession, *, wait_x: int, exit_x: int, tag: str) -> None:
    bomb_cd = 0
    for _ in range(480):
        s = _mb_check_alive(session, tag)
        if s.samus_x <= exit_x:
            stand_fully(session, label=f"mb_{tag}_unm", attempts=12)
            return
        if is_morph(s.pose):
            if s.selected_item != 0:
                fast_select_weapon(session, 0, label=f"mb_{tag}_sel")
            if s.samus_y <= 156:
                hold(session, 1, "LEFT", reason=f"mb_{tag}_roll")
            elif s.samus_y > 176:
                stand_fully(session, label=f"mb_{tag}_unm_low", attempts=12)
            elif bomb_cd <= 0 and s.vertical_direction == 0 and s.samus_x <= wait_x + 6:
                hold(session, 2, "LEFT", "X", reason=f"mb_{tag}_bomb")
                bomb_cd = 52
            else:
                bomb_cd -= 1
                steer = ("LEFT",) if s.samus_x > wait_x - 2 else ("RIGHT",) if s.samus_x < wait_x - 6 else ("LEFT",)
                hold(session, 1, *steer, reason=f"mb_{tag}_wait")
            continue
        if abs(s.samus_x - wait_x) <= 10 and 148 <= s.samus_y <= 162 and s.vertical_direction == 0:
            morph_pose_confirmed(session, label=f"mb_{tag}_morph", attempts=6)
            bomb_cd = 0
            continue
        steer = ("LEFT",) if s.samus_x > wait_x + 3 else ("RIGHT",) if s.samus_x < wait_x - 3 else ()
        need_jump = (
            (s.vertical_direction == 0 and (s.samus_y > 165 or abs(s.samus_x - wait_x) > 36))
            or (s.vertical_direction == 1 and s.samus_y > 132)
        )
        btns = list(steer) + (["B"] if steer and abs(s.samus_x - wait_x) > 28 else []) + (["A"] if need_jump else [])
        hold(session, 1, *btns, reason=f"mb_{tag}_move")
    s = session.state
    raise TimeoutError(f"mother_brain[{tag}]: fallback timed out at ({s.samus_x},{s.samus_y})")


def _mb_zeb1_attempt(session: ControllerSession, *, jump_x: int, peak_y: int) -> bool:
    """Run one Ice Zeb1 Skip attempt from jump_x; return True if clipped past x < 805."""
    env = session.env
    if session.state.samus_x > 870:
        for _ in range(90):
            s = _mb_check_alive(session, "zeb1_run")
            if s.samus_x <= jump_x:
                break
            hold(session, 1, *("LEFT",) if (s.vertical_direction == 0 and not s.facing_left) else ("LEFT", "B"), reason="mb_z_run")
        hold(session, 1, "LEFT", "R", "A", reason="mb_z_j1")
    for f in range(135):
        s = _mb_check_alive(session, "zeb1_bump")
        if s.samus_x < 805:
            return True
        if s.invincibility_timer > 50 or s.samus_y > 165:
            break
        want_a = (
            (s.vertical_direction == 1 and s.samus_y > (peak_y if s.samus_x <= 840 else 82))
            or (s.vertical_direction == 0 and f % 2 == 0)
        )
        btns = ("R", "A") if (s.samus_x <= 840 and s.vertical_direction == 0 and want_a) else ("LEFT", "R", *(("A",) if want_a else ()))
        hold(session, 1, *btns, reason="mb_z_bump")
    if session.state.invincibility_timer <= 50:
        return False
    hold(session, 5, reason="mb_z_kb")
    for _ in range(28):
        if _mb_check_alive(session, "zeb1_drift").samus_x <= 837:
            break
        hold(session, 1, "LEFT", reason="mb_z_drift")
    hold(session, 1, reason="mb_z_gap")
    froze = False
    for _ in range(36):
        s = _mb_check_alive(session, "zeb1_freeze")
        r3 = _mb_rinka_near_zeb1(env)
        if r3 is not None and r3[2] > 0:
            froze = True
            break
        if s.samus_y >= 145 and r3 is not None and (r3[3] & 0x0400) == 0:
            hold(session, 1, "DOWN", "RIGHT", reason="mb_z_aim")
            hold(session, 1, "DOWN", "RIGHT", "X", reason="mb_z_shoot")
            r3_now = _mb_rinka_near_zeb1(env)
            if r3_now is not None and r3_now[2] > 0:
                froze = True
                break
        else:
            hold(session, 1, "DOWN", reason="mb_z_fall")
    if not froze:
        return False
    hold(session, 2, "LEFT", reason="mb_z_stand")
    hold(session, 5, "A", reason="mb_z_hop")
    hold(session, 1, "B", "DOWN", "A", reason="mb_z_da")
    for _ in range(42):
        if _mb_check_alive(session, "zeb1_clip").samus_x < 805:
            return True
        hold(session, 1, "B", "LEFT", reason="mb_z_clip")
    return session.state.samus_x < 805


def play_zeb1_skip(session: ControllerSession) -> SuperMetroidState:
    """Reactive Ice Zebetite Skip past Zeb1 (x < 805), 0 ammo spent."""
    from super_metroid.routes.skills import race

    env = session.env
    fast_select_weapon(session, 0, label="mb_z_init")
    if is_morph(session.state.pose) or session.state.pose in CROUCH_POSES:
        stand_fully(session, label="mb_z_stand", attempts=12)
    # Fast 3-candidate jump-x search handles every entry phase (including offset 13) in one clean pass.
    if session.state.samus_x > 870:
        snap = env.em.get_state()
        best: tuple[int, int, int] | None = None
        for jx in (952, 942, 936):
            env.em.set_state(snap)
            probe = race.RolloutSession(env)
            e0 = probe.state.health
            if _mb_zeb1_attempt(probe, jump_x=jx, peak_y=58):
                cand = (e0 - probe.state.health, probe.frame, jx)
                if best is None or cand < best:
                    best = cand
        env.em.set_state(snap)
        if best is not None and _mb_zeb1_attempt(session, jump_x=best[2], peak_y=58):
            return session.state
    for attempt in range(4):
        s = _mb_check_alive(session, "zeb1_skip")
        if s.samus_x < 805:
            return s
        if _mb_zeb1_attempt(session, jump_x=942 if attempt == 0 else 860, peak_y=58):
            return session.state
        for _ in range(40):
            s = _mb_check_alive(session, "zeb1_rec")
            if s.invincibility_timer <= 5:
                break
            hold(session, 1, *(("LEFT",) if s.samus_x > 838 else ()), reason="mb_z_rec")
    s = session.state
    raise TimeoutError(f"mother_brain[zeb1_skip]: failed at ({s.samus_x},{s.samus_y}) E={s.health}")


def play_zeb_skip_to_mb_ledge(session: ControllerSession) -> tuple[int, int]:
    """Ice Zeb1 Skip + dual mid-air morph tunnels -> MB1 dry ledge (0 ammo spent)."""
    f0 = session.frame
    play_zeb1_skip(session)
    zeb1_frames, zeb1_hp = session.frame - f0, session.state.health
    for f in range(180):
        s = _mb_check_alive(session, "to_plat1")
        if s.samus_x <= 725 and s.samus_y <= 145 and s.vertical_direction == 0:
            break
        want_a = s.samus_y > 142 and (
            (s.vertical_direction == 0 and f % 2 == 0)
            or (s.vertical_direction == 1 and s.samus_y > 105)
        )
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_to_plat1")
    if not _mb_try_midair_morph_tunnel(session, edge_x=688, exit_x=616, tag="tun1"):
        _mb_tunnel_bomb_fallback(session, wait_x=648, exit_x=616, tag="tun1_fb")
    from super_metroid.routes.skills.beam import BeamSpec, beam_search, smooth_actions, with_pumps

    env = session.env
    p3_start = env.em.get_state()
    s0 = session.state
    p3_spec = BeamSpec(
        room=ROOM_MOTHER_BRAIN,
        guide=((s0.samus_x, s0.samus_y), (580, 140), (500, 130), (420, 120), (330, 139)),
        chords=with_pumps(("L+B", "L+B+A", "L", "L+A", "A", "R+B", "R+B+A", "R", "-")),
        goal_x=(304, 345), goal_y=(125, 145), goal_grounded=True,
        chunk=2, width=220, per_cell=35, tube=95.0, max_frames=170,
        max_damage=10, energy_weight=15.0, smooth=True,
    )
    p3_hits = beam_search(p3_start, p3_spec, keep=1)
    env.em.set_state(p3_start)
    env.data.update_ram()
    if p3_hits:
        for action in smooth_actions(env, p3_start, p3_spec, p3_hits[0].actions):
            session.step(action, "mb_to_plat3_beam")
    else:
        stuck, prev_x, jump_held = 0, session.state.samus_x, False
        for _ in range(300):
            s = _mb_check_alive(session, "to_plat3")
            if s.samus_x <= 345 and s.samus_y <= 145 and s.vertical_direction == 0:
                break
            stuck = stuck + 1 if s.samus_x >= prev_x - 1 else 0
            prev_x = s.samus_x
            if stuck >= 14 and s.samus_x > 360:
                hold(session, 12, "RIGHT", "B", reason="mb_tp3_unstick_r")
                hold(session, 1, "LEFT", "B", reason="mb_tp3_unstick_t")
                hold(session, 16, "LEFT", "B", "A", reason="mb_tp3_unstick_j")
                stuck, jump_held = 0, False
                continue
            want_a = (
                (
                    s.vertical_direction == 0
                    and not jump_held
                    and (s.samus_y > 165 or (590 <= s.samus_x <= 622) or (496 <= s.samus_x <= 520) or (410 <= s.samus_x <= 435))
                )
                or (s.vertical_direction == 1 and ((385 <= s.samus_x <= 525 and s.samus_y > 96) or s.samus_y > 132))
            )
            hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_to_plat3")
            jump_held = want_a
    if not _mb_try_midair_morph_tunnel(session, edge_x=304, exit_x=214, tag="tun2", max_roll=46):
        if not _mb_try_midair_morph_tunnel(session, edge_x=304, exit_x=236, tag="tun2_short"):
            _mb_tunnel_bomb_fallback(session, wait_x=264, exit_x=236, tag="tun2_fb")
    _mb_align_dry_ledge(session, "ledge")
    return zeb1_frames, zeb1_hp


def _verify_standing_r_shot(env: object, *, expect_glass: bool, is_super: bool = False) -> bool:
    """Confirm a 1f standing-R shot lands on glass or MB1 (with-shot vs no-shot over 25f)."""
    snap = env.em.get_state()  # type: ignore[attr-defined]
    a_rx, a_r = _mb_act("R", "X"), _mb_act("R")
    for _ in range(25):
        env.em.set_button_mask(a_r, 0)  # type: ignore[attr-defined]
        env.em.step()  # type: ignore[attr-defined]
    gh_no, hp_no = _mb_glass_hits(env), _mb_head_hp(env)
    env.em.set_state(snap)  # type: ignore[attr-defined]
    for i in range(25):
        env.em.set_button_mask(a_rx if i == 0 else a_r, 0)  # type: ignore[attr-defined]
        env.em.step()  # type: ignore[attr-defined]
    gh_yes, hp_yes = _mb_glass_hits(env), _mb_head_hp(env)
    env.em.set_state(snap)  # type: ignore[attr-defined]
    if expect_glass:
        return gh_yes > gh_no
    need = 250 if (is_super and hp_no >= 250) else 50
    return (hp_no - hp_yes) >= need


def play_mb1_standing_r(session: ControllerSession) -> SuperMetroidState:
    """High-cadence standing-R Glass + MB1 kill (Missiles first, then Supers) -> MB2 drop."""
    env = session.env
    _mb_align_dry_ledge(session, "mb1_start")
    for _ in range(1800):
        s = _mb_check_alive(session, "mb1")
        hp = _mb_head_hp(env)
        if hp == 0:
            break
        if s.samus_y > 162 or s.samus_x < 189 or s.samus_x > 204:
            _mb_align_dry_ledge(session, "mb1_realign")
            continue
        gh = _mb_glass_hits(env)
        glass_up = gh < 6 and hp == 3000
        if glass_up and s.missiles > 0:
            want_sel = WEAPON_MISSILES
        elif s.super_missiles > 0 and hp <= 300 * s.super_missiles:
            want_sel = WEAPON_SUPERS
        elif s.missiles > 0:
            want_sel = WEAPON_MISSILES
        elif s.super_missiles > 0:
            want_sel = WEAPON_SUPERS
        elif any((_mb_u16(_mb_wram7e(env), 0x0C18 + 2 * j) & 0x0F00) in (0x0100, 0x0200) for j in range(5)):
            hold(session, 1, "R", reason="mb_mb1_wait_flight")
            continue
        else:
            raise RuntimeError(f"mother_brain[mb1]: out of ammo (gh={gh}, mb_hp={hp})")
        if s.selected_item != want_sel:
            if want_sel == WEAPON_SUPERS and _mb_missile_in_flight(env):
                hold(session, 1, "R", reason="mb_mb1_wait_m")
                continue
            if s.vertical_direction != 0 or s.pose in (0x1B, 0x1C):
                hold(session, 1, "R", reason="mb_mb1_wait_sel")
                continue
            try:
                fast_select_weapon(session, want_sel, label="mb_mb1_sel")
            except RuntimeError:
                hold(session, 1, "R", reason="mb_mb1_sel_retry")
                continue
            if not session.state.facing_left:
                hold(session, 1, "LEFT", "R", reason="mb_mb1_aim")
            continue
        if not s.facing_left:
            hold(session, 1, "LEFT", "R", reason="mb_mb1_fl")
            continue
        cd_wram = _mb_u16(_mb_wram7e(env), 0x0CCC)
        if (
            cd_wram == 0
            and (want_sel != WEAPON_SUPERS or not _mb_missile_in_flight(env))
            and _verify_standing_r_shot(env, expect_glass=glass_up, is_super=(want_sel == WEAPON_SUPERS))
        ):
            hold(session, 1, "R", "X", reason="mb_mb1_fire")
        else:
            hold(session, 1, "R", reason="mb_mb1_wait")
    else:
        s = session.state
        raise TimeoutError(f"mother_brain[mb1]: timed out (hp={_mb_head_hp(env)}, M={s.missiles}, S={s.super_missiles})")

    fast_select_weapon(session, 0, label="mb_mb2_beam")
    for _ in range(1800):
        s = _mb_check_alive(session, "mb2_wait_spawn")
        if _mb_head_hp(env) > 3000:
            break
        steer = ("LEFT",) if s.samus_x > 203 else ("RIGHT",) if s.samus_x < 193 else ()
        hold(session, 1, *steer, "X", reason="mb_mb2_spawn_wait")
    else:
        raise TimeoutError(f"mother_brain[mb2_wait_spawn]: MB2 did not spawn (hp={_mb_head_hp(env)})")

    for _ in range(420):
        s = _mb_check_alive(session, "mb2_drop")
        if s.samus_y >= 190 and s.samus_x >= 210 and s.vertical_direction == 0:
            break
        hold(session, 1, *(("RIGHT",) if s.samus_x < 214 else ()), "X", reason="mb_mb2_drop")
    return session.state


def _mb2_reactive_act(
    sx: int, sy: int, vdir: int, pose: int, face: int, projs: list[tuple[int, int, int]],
) -> np.ndarray:
    if projs:
        plan = classify_mb2_threats(projs, sx, 0, samus_y=sy)
        if plan.want_high:
            if vdir == 0:
                return _mb_act("UP", "X") if pose in CROUCH_POSES else _mb_act("A", "X")
            steer = ("RIGHT",) if sx < 200 else ("LEFT",) if sx > 232 else ()
            return _mb_act(*steer, "A", "X") if (vdir == 1 and sy > 80) else _mb_act(*steer, "X")
        if plan.want_low and vdir == 0:
            return _mb_act("DOWN", "X")
    if vdir == 0:
        if sx < _MB_TARGET_X - 14:
            return _mb_act("RIGHT", "B", "X")
        if sx < _MB_TARGET_X - 6:
            return _mb_act("RIGHT", "X")
        if sx > _MB_TARGET_X + 18:
            return _mb_act("LEFT", "B", "X")
        if sx > _MB_TARGET_X + 14:
            return _mb_act("LEFT", "X")
        return _mb_act("LEFT", "X") if face != 4 else _mb_act("R", "X")
    if sx < _MB_TARGET_X - 6:
        return _mb_act("RIGHT", "X")
    if sx > _MB_TARGET_X + 18:
        return _mb_act("LEFT", "X")
    return _mb_act("X")


def _mb2_rollout_fast(
    env: object, macro_acts: tuple[np.ndarray, ...], *, horizon: int = _MB2_LOOK_HORIZON, stop_on_kill: bool = True,
) -> tuple[int, int, int, int, int]:
    sx, sy, e0, vdir, pose, face, _, hp0, _, _ = _read_mb2_fast(env)
    k = air = 0
    for action in macro_acts:
        if k >= horizon:
            break
        env.em.set_button_mask(action, 0)  # type: ignore[attr-defined]
        env.em.step()  # type: ignore[attr-defined]
        sx, sy, e, vdir, pose, face, _, mhp, _, _ = _read_mb2_fast(env)
        air += 1 if vdir != 0 else 0
        k += 1
        if e <= 0 or (stop_on_kill and mhp == 0):
            break
    while k < horizon:
        sx, sy, e, vdir, pose, face, _, mhp, _, _ = _read_mb2_fast(env)
        if e <= 0 or (stop_on_kill and mhp == 0):
            break
        action = _mb2_reactive_act(sx, sy, vdir, pose, face, _mb_active_projs(env))
        env.em.set_button_mask(action, 0)  # type: ignore[attr-defined]
        env.em.step()  # type: ignore[attr-defined]
        air += 1 if vdir != 0 else 0
        k += 1
    sx, _, e, _, _, _, chg1, mhp, _, _ = _read_mb2_fast(env)
    loss = (e0 - max(0, e)) + (1000 if e <= 0 else 0)
    return loss, hp0 - mhp, air, sx, chg1


def _mb2_shot_tables() -> tuple[tuple[tuple[str, tuple[np.ndarray, ...]], ...], ...]:
    """Primary and wide (turn, B-dash, hop, spin-break, jump-hold) charged-shot release tables."""
    r1, r2 = (_mb_act("R"),), (_mb_act("R"), _mb_act("R"))
    f1, f2 = (_mb_act("LEFT"),), (_mb_act("LEFT"), _mb_act("LEFT"))
    lr1 = (_mb_act("LEFT", "R"),)
    dr1 = (_mb_act("DOWN", "R"),)
    a_ra1 = (_mb_act("A", "R"),)
    a_lra1 = (_mb_act("LEFT", "A", "R"),)
    a_la1 = (_mb_act("LEFT", "A"),)
    a_rra1 = (_mb_act("RIGHT", "A", "R"),)
    held = lambda n, *b: (_mb_act(*b, "X"),) * n  # noqa: E731
    g_fast = (
        ("R1", r1), ("LR1", lr1), ("L1", f1), ("DR1", dr1), ("R2", r2), ("L2", f2),
        ("cDR", held(1, "DOWN", "R") + dr1), ("h4_R", held(4, "A") + r2), ("h5_L", held(5, "A") + f2),
    )
    g_wide = sorted(
        [(f"t{t}_R", held(t, "LEFT") + r1) for t in (1, 2, 3)]
        + [(f"dR{k}_R", held(k, "RIGHT", "B") + held(2, "LEFT") + r1) for k in (4, 8, 14)]
        + [(f"dL{k}_R", held(k, "LEFT", "B") + r1) for k in (4, 8, 14)]
        + [(f"h{j}_R", held(j, "A") + r2) for j in (3, 7, 11, 15, 19)]
        + [(f"h{j}_F", held(j, "A") + f2) for j in (3, 7, 11, 15, 19)],
        key=lambda p: len(p[1]),
    )
    a_fast = (
        ("aRA1", a_ra1), ("aLRA1", a_lra1), ("aLA1", a_la1), ("aRRA1", a_rra1),
        ("aR1", r1), ("aF1", f1),
        ("sbR", held(1, "R") + r1), ("sbLR", held(1, "LEFT", "R") + r1), ("sbLF", held(1, "LEFT", "R") + f1),
        ("aR2", r2), ("aF2", f2),
    )
    a_wide = sorted(
        [(f"at{k}_R", held(k, "LEFT", "R") + r1) for k in (2, 4, 8)]
        + [(f"at{k}_F", held(k, "LEFT", "R") + f1) for k in (2, 4, 8)]
        + [(f"aw{k}_R", held(k, "R") + r1) for k in (3, 6, 10, 15)]
        + [(f"aw{k}_F", held(k, "R") + f1) for k in (3, 6, 10, 15)],
        key=lambda p: len(p[1]),
    )
    return g_fast, a_fast, g_fast + tuple(g_wide), a_fast + tuple(a_wide)


_MB2_FAST_GROUND, _MB2_FAST_AIR, _MB2_WIDE_GROUND, _MB2_WIDE_AIR = _mb2_shot_tables()


def _find_mb2_shot(
    env: object, vdir: int, face: int, *, wide: bool = False,
) -> tuple[str, tuple[np.ndarray, ...]] | tuple[None, None]:
    """Return the soonest shot pattern that lands a charged hit within 32f without immediate damage."""
    snap = env.em.get_state()  # type: ignore[attr-defined]
    _, _, e0, _, _, _, _, hp0, _, _ = _read_mb2_fast(env)
    need = min(250, hp0)
    pats = (_MB2_WIDE_GROUND if wide else _MB2_FAST_GROUND) if vdir == 0 else (_MB2_WIDE_AIR if wide else _MB2_FAST_AIR)
    for name, pat in pats:
        if vdir == 0 and face != 4 and name in ("R1", "DR1", "R2", "cDR"):
            continue
        env.em.set_state(snap)  # type: ignore[attr-defined]
        ok = True
        for action in pat:
            env.em.set_button_mask(action, 0)  # type: ignore[attr-defined]
            env.em.step()  # type: ignore[attr-defined]
            if _read_mb2_fast(env)[2] < e0:
                ok = False
                break
        if not ok or _read_mb2_fast(env)[6] >= 60:
            continue
        hit = False
        for k in range(32):
            sx, sy, e, vd, pose, fc, _, mhp, _, _ = _read_mb2_fast(env)
            if k < 6 and e < e0:
                break
            if hp0 - mhp >= need:
                hit = True
                break
            env.em.set_button_mask(_mb2_reactive_act(sx, sy, vd, pose, fc, _mb_active_projs(env)), 0)  # type: ignore[attr-defined]
            env.em.step()  # type: ignore[attr-defined]
        if hit:
            env.em.set_state(snap)  # type: ignore[attr-defined]
            return name, pat
    env.em.set_state(snap)  # type: ignore[attr-defined]
    return None, None


def _find_mb2_hitting_shot(env: object, vdir: int) -> tuple[str, tuple[np.ndarray, ...]] | tuple[None, None]:
    return _find_mb2_shot(env, vdir, 4, wide=False)


def _find_mb2_shot_wide(env: object, vdir: int, face: int) -> tuple[str, tuple[np.ndarray, ...]] | tuple[None, None]:
    return _find_mb2_shot(env, vdir, face, wide=True)


_MB2_AI = 0x0F78 + 0x30  # body AI pointer (bank $A9)
_MB2_AI_RAINBOW_CHARGE = 0xB91A  # MotherBomb_FiringRainbowBeam_1_StartCharge
_MB2_KILL_WAITS = (0, 3, 6, 9, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 160)


def _mb2_plan_kill(env: object) -> tuple[int, int, tuple[np.ndarray, ...]] | None:
    """Pick the kill shot that starts the Rainbow soonest: (frames to Rainbow charge, wait, shot).

    MB2 only notices head HP 0 from Thinking ($A9:B605), so a kill landed mid-attack
    waits for the attack to end (up to ~260f); after Thinking the Rainbow is a fixed
    ~534f. Each candidate plays the reactive policy for ``wait`` frames, takes the
    soonest hitting shot, and keeps playing until the Rainbow charge starts; lines that
    keep E > 305 for the 300f drain rank first.
    """
    snap = env.em.get_state()  # type: ignore[attr-defined]
    best: tuple[int, int, tuple[np.ndarray, ...]] | None = None
    for wait in _MB2_KILL_WAITS:
        if best is not None and best[0] < 1000 and wait >= best[0]:
            break
        env.em.set_state(snap)  # type: ignore[attr-defined]
        ok = True
        for _ in range(wait):
            sx, sy, e, vd, pose, fc, _, _, _, _ = _read_mb2_fast(env)
            if e <= 0:
                ok = False
                break
            env.em.set_button_mask(_mb2_reactive_act(sx, sy, vd, pose, fc, _mb_active_projs(env)), 0)  # type: ignore[attr-defined]
            env.em.step()  # type: ignore[attr-defined]
        if not ok:
            continue
        _, _, _, vd, _, fc, charge, _, _, _ = _read_mb2_fast(env)
        if charge < 60:
            continue
        _, pat = _find_mb2_shot_wide(env, vd, fc)
        if pat is None:
            continue
        for action in pat:
            env.em.set_button_mask(action, 0)  # type: ignore[attr-defined]
            env.em.step()  # type: ignore[attr-defined]
        t = wait + len(pat)
        for _ in range(700):
            sx, sy, e, vd, pose, fc, _, mhp, _, _ = _read_mb2_fast(env)
            if e <= 0:
                break
            if mhp == 0 and _mb_u16(_mb_wram7e(env), _MB2_AI) == _MB2_AI_RAINBOW_CHARGE:
                # A hit the bare reactive policy takes here is left to the post-kill
                # dodge lookahead; it only ranks below lines that stay above 305.
                score = t + (1000 if e <= 305 else 0)
                if best is None or score < best[0]:
                    best = (score, wait, pat)
                break
            env.em.set_button_mask(_mb2_reactive_act(sx, sy, vd, pose, fc, _mb_active_projs(env)), 0)  # type: ignore[attr-defined]
            env.em.step()  # type: ignore[attr-defined]
            t += 1
    env.em.set_state(snap)  # type: ignore[attr-defined]
    return best


def play_mb2_wide(session: ControllerSession) -> tuple[int, int, int, int]:
    """:func:`play_mb2_adaptive` that fires facing either way and from the air (turn/step/hop/wait shots)."""
    return play_mb2_adaptive(session, wide_shots=True)


def play_mb2_adaptive(session: ControllerSession, *, wide_shots: bool = False) -> tuple[int, int, int, int]:
    """High-cadence adaptive MB2 (works with Plasma or Spazer, Space Jump or Hi-Jump) -> Rainbow Kneel."""
    from super_metroid.dev.common import make_search_env

    live_env = session.env
    f0 = session.frame
    mb2_entry_snap = live_env.em.get_state()
    search_env = None if hasattr(live_env, "wram") else make_search_env()
    env = search_env if search_env is not None else live_env
    if search_env is not None:
        search_env.em.set_state(mb2_entry_snap)
    buf: list[np.ndarray] = []
    ckpts: list[tuple[int, bytes, int]] = []
    rewinds_at: set[int] = set()
    dodges = shots = shot_cd = check_cd = prev_n_projs = 0
    spent_opener_missiles = False
    last_e = _read_mb2_fast(env)[2]
    hp_floor = 326  # Rainbow sequence takes ~320 HP with Varia (300 beam + ~20 ketchup); keep +6 margin.

    def _step_buf(action: np.ndarray) -> None:
        env.em.set_button_mask(action, 0)
        env.em.step()
        buf.append(action)

    try:
        for _ in range(12_000):
            sx, sy, cur_e, vdir, pose, face, charge, mhp, _, _ = _read_mb2_fast(env)
            if mhp == 0:
                break
            if cur_e <= 0:
                raise RuntimeError(f"mother_brain[mb2]: Samus died at ({sx},{sy})")
            if cur_e < last_e:
                need_rewind = cur_e < hp_floor
                hit_loss = last_e - cur_e
                if need_rewind:
                    rewound = False
                    for idx_c, snap_c, e_c in reversed(ckpts):
                        age = len(buf) - idx_c
                        if not (30 <= age <= 220) or idx_c in rewinds_at or e_c < last_e:
                            continue
                        rewinds_at.add(idx_c)
                        best_ev: tuple[int, int] | None = None
                        for ev_i, ev_acts in enumerate(_MB2_REWIND_ACTS):
                            env.em.set_state(snap_c)
                            loss_ev, _, _, _, _ = _mb2_rollout_fast(env, ev_acts, horizon=len(ev_acts) + 35)
                            if best_ev is None or loss_ev < best_ev[0]:
                                best_ev = (loss_ev, ev_i)
                            if loss_ev == 0:
                                break
                        if best_ev is not None and best_ev[0] < hit_loss and (cur_e > 300 or e_c - best_ev[0] > 300):
                            env.em.set_state(snap_c)
                            buf = buf[:idx_c]
                            ckpts = [c for c in ckpts if c[0] <= idx_c]
                            for action in _MB2_REWIND_ACTS[best_ev[1]]:
                                _step_buf(action)
                                if _read_mb2_fast(env)[7] == 0:
                                    break
                            last_e = _read_mb2_fast(env)[2]
                            check_cd = 0
                            dodges += 1
                            rewound = True
                            break
                        if age <= 85 and cur_e > 300:
                            break
                    if rewound:
                        continue
                last_e = cur_e

            if not ckpts or len(buf) - ckpts[-1][0] >= 25:
                ckpts.append((len(buf), env.em.get_state(), cur_e))
                if len(ckpts) > 12:
                    ckpts.pop(0)

            ai = _mb_u16(_mb_wram7e(env), _MB2_AI)
            # Spend 3 leftover Missiles right after pre-charged shot #1 while MB2 has no projectiles
            # (300 dmg in ~25f vs 61f charge, resuming beam charge while the 3rd Missile is in flight).
            if (
                wide_shots
                and not spent_opener_missiles
                and mhp == 17700
                and _mb_u16(_mb_wram7e(env), 0x09C6) >= 3
                and not _mb_active_projs(env)
            ):
                spent_opener_missiles = True
                _step_buf(_mb_act("SELECT", "R"))
                verified = 0
                for _ in range(55):
                    if verified >= 3 or _mb_u16(_mb_wram7e(env), 0x09C6) == 0 or _mb_active_projs(env):
                        break
                    if _mb_u16(_mb_wram7e(env), 0x09D2) != WEAPON_MISSILES:
                        _step_buf(_mb_act("SELECT", "R"))
                        continue
                    if _mb_u16(_mb_wram7e(env), 0x0CCC) == 0 and _verify_standing_r_shot(
                        env, expect_glass=False, is_super=False
                    ):
                        _step_buf(_mb_act("R", "X"))
                        verified += 1
                    else:
                        _step_buf(_mb_act("R"))
                _step_buf(_mb_act("Y", "R", "X"))
                continue

            vulnerable = (len(buf) >= 580 and ai in (0x8EAA, 0x8EF5, 0x8F14, 0x8F33)) or ai >= 0xB605
            # Fire fully charged shots aggressively BEFORE falling into long dodge chains!
            if shot_cd > 0:
                shot_cd -= 1
            elif wide_shots and vulnerable and charge >= 60 and mhp <= 300:
                plan = _mb2_plan_kill(env)
                if plan is None:  # no candidate keeps E > 305: take any hitting shot
                    _, pat = _find_mb2_shot_wide(env, vdir, face)
                    plan = (0, 0, pat) if pat is not None else None
                if plan is not None:
                    to_rainbow, wait, pat = plan
                    print(f"[mb2_kill] wait {wait}f then shot; Rainbow charge in {to_rainbow}f", flush=True)
                    for _ in range(wait):
                        sx, sy, _, vdir, pose, face, _, _, _, _ = _read_mb2_fast(env)
                        _step_buf(_mb2_reactive_act(sx, sy, vdir, pose, face, _mb_active_projs(env)))
                    for action in pat:
                        _step_buf(action)
                    shots += 1
                    shot_cd = 2
                    continue
                shot_cd = 3
            elif wide_shots and vulnerable and charge >= 60:
                _, pat = _find_mb2_shot_wide(env, vdir, face)
                if pat is not None:
                    for action in pat:
                        _step_buf(action)
                    shots += 1
                    shot_cd = 2
                    continue
                shot_cd = 3
            elif vulnerable and charge >= 60 and face == 4 and (vdir == 0 or sy <= 188):
                _, pat = _find_mb2_hitting_shot(env, vdir)
                if pat is not None:
                    for action in pat:
                        _step_buf(action)
                    shots += 1
                    shot_cd = 2
                    continue
                shot_cd = 3

            projs = _mb_active_projs(env)
            has_laser = any(pid in (MB2_LASER_BEAM_PID, MB2_LASER_CHARGE_PID) for pid, _, _ in projs)
            if len(projs) != prev_n_projs or has_laser:
                check_cd = 0
            prev_n_projs = len(projs)

            if projs and check_cd <= 0:
                snap = env.em.get_state()
                base_loss, _, _, _, _ = _mb2_rollout_fast(env, ())
                env.em.set_state(snap)
                if base_loss > 0 and (cur_e - base_loss < hp_floor or base_loss >= 30):
                    best: tuple[tuple[int, int, int, int, int, int], int] | None = None
                    for idx, m_acts in enumerate(_MB2_DODGE_ACTS):
                        loss, dealt, air, fx, chg1 = _mb2_rollout_fast(env, m_acts)
                        env.em.set_state(snap)
                        key = (loss, -dealt, -(chg1 >= 60), -chg1 // 10, air // 15, abs(fx - _MB_TARGET_X))
                        if best is None or key < best[0]:
                            best = (key, idx)
                        if loss == 0 and air == 0 and chg1 >= 60 and abs(fx - _MB_TARGET_X) <= 12:
                            break
                    if best is not None and best[0][0] < base_loss:
                        dodges += 1
                        commit = 2 if charge >= 55 else (_MB2_DODGE_COMMIT if best[0][0] == 0 else 2)
                        for act in _MB2_DODGE_ACTS[best[1]][:commit]:
                            _step_buf(act)
                        check_cd = 0
                        continue
                else:
                    check_cd = 2
            else:
                check_cd = max(0, check_cd - 1)

            sx, sy, _, vdir, pose, face, _, _, _, _ = _read_mb2_fast(env)
            _step_buf(_mb2_reactive_act(sx, sy, vdir, pose, face, projs))
        else:
            if search_env is None:
                live_env.em.set_state(mb2_entry_snap)
                live_env.data.update_ram()
            raise TimeoutError(f"mother_brain[mb2]: timed out (hp={_mb_head_hp(env)})")
    finally:
        if search_env is not None:
            search_env.close()

    env = live_env
    env.em.set_state(mb2_entry_snap)
    env.data.update_ram()
    for action in buf:
        session.step(action, "mb_mb2")
    mb2_frames = session.frame - f0
    mb2_hp_pre_rainbow = session.state.health
    print(f"[mb2_adaptive] defeated in {mb2_frames}f; pre-rainbow E={mb2_hp_pre_rainbow} dodges={dodges} shots={shots}", flush=True)

    for f in range(1800):
        s = _mb_check_alive(session, "rainbow")
        if s.pose == MB_RAINBOW_KNEEL_POSE and s.game_state == 8:
            return mb2_frames, mb2_hp_pre_rainbow, dodges, shots
        if f < 240:
            projs = _mb_active_projs(env)
            if projs:
                snap = env.em.get_state()
                base_loss, _, _, _, _ = _mb2_rollout_fast(env, (), horizon=60, stop_on_kill=False)
                env.em.set_state(snap)
                if base_loss > 0:
                    best_post: tuple[tuple[int, int], int] | None = None
                    for idx, m_acts in enumerate(_MB2_DODGE_ACTS):
                        loss, _, _, fx, _ = _mb2_rollout_fast(env, m_acts, horizon=60, stop_on_kill=False)
                        env.em.set_state(snap)
                        key = (loss, abs(fx - 220))
                        if best_post is None or key < best_post[0]:
                            best_post = (key, idx)
                        if loss == 0:
                            break
                    if best_post is not None and best_post[0][0] < base_loss:
                        for btns in _MB2_DODGE_SPECS[best_post[1]][:_MB2_DODGE_COMMIT]:
                            hold(session, 1, *btns, reason="mb_post_dodge")
                        continue
            if wide_shots and projs:
                # Play the reactive policy the lookahead just simulated: a bare steer can
                # walk into a late bomb (-100 E) and the 300f Rainbow drain then kills.
                sx, sy, _, vdir, pose, face, _, _, _, _ = _read_mb2_fast(env)
                session.step(_mb2_reactive_act(sx, sy, vdir, pose, face, projs), "mb_post_react")
                continue
        steer = ("RIGHT",) if s.samus_x < 210 else ("LEFT",) if s.samus_x > 234 else ()
        hold(session, 1, *steer, reason="mb_wait_rainbow")
    s = session.state
    raise TimeoutError(f"mother_brain[rainbow]: Rainbow kneel not reached: pose={s.pose}, E={s.health}")


def play_mother_brain_full(
    session: ControllerSession,
    *,
    closeout_lookahead: bool = True,
    wide_shots: bool = False,
) -> MotherBrainFullResult:
    """Unified adaptive Mother Brain (0xDD58 -> 0xDE4D): Zeb Skip + MB1 + MB2 + MB3."""
    s = session.state
    if s.room_id != ROOM_MOTHER_BRAIN or s.health <= 0 or s.game_state != 8:
        raise RuntimeError(f"mother_brain_full: invalid entry state {s}")
    if (s.equipped_items & _ADAPTIVE_MB_REQ_ITEMS) != _ADAPTIVE_MB_REQ_ITEMS:
        raise RuntimeError(f"mother_brain_full: missing required items 0x{_ADAPTIVE_MB_REQ_ITEMS:04X}")
    if (s.equipped_beams & _ADAPTIVE_MB_REQ_BEAMS) != _ADAPTIVE_MB_REQ_BEAMS:
        raise RuntimeError(f"mother_brain_full: missing required beams 0x{_ADAPTIVE_MB_REQ_BEAMS:04X}")
    if s.health + s.reserve_health < 315:
        raise RuntimeError(f"mother_brain_full: insufficient Rainbow survival HP ({s.health}+{s.reserve_health})")

    start_f = session.frame
    zeb1_frames, zeb1_hp = play_zeb_skip_to_mb_ledge(session)
    stage1_frames, stage1_hp = session.frame - start_f, session.state.health

    mb1_f0 = session.frame
    play_mb1_standing_r(session)
    mb1_frames = session.frame - mb1_f0
    mb1_hp, mb1_m, mb1_s = session.state.health, session.state.missiles, session.state.super_missiles

    mb2_frames, mb2_hp_pre_rainbow, dodges, shots = play_mb2_adaptive(session, wide_shots=wide_shots)
    rainbow_frames, rainbow_hp = session.frame - start_f, session.state.health

    mb3_f0 = session.frame
    play_mother_brain_closeout(session, lookahead=closeout_lookahead)
    mb3_frames = session.frame - mb3_f0
    total_frames = session.frame - start_f
    print(
        f"[mb_full] stage1={stage1_frames}f mb1={mb1_frames}f mb2={mb2_frames}f "
        f"rainbow={rainbow_frames - stage1_frames - mb1_frames - mb2_frames}f "
        f"mb3={mb3_frames}f total={total_frames}f E={session.state.health}",
        flush=True,
    )

    return MotherBrainFullResult(
        zeb1_frames=zeb1_frames, zeb1_hp=zeb1_hp,
        stage1_frames=stage1_frames, stage1_hp=stage1_hp,
        mb1_frames=mb1_frames, mb1_hp=mb1_hp,
        mb1_missiles_left=mb1_m, mb1_supers_left=mb1_s,
        mb2_frames=mb2_frames, mb2_hp_pre_rainbow=mb2_hp_pre_rainbow,
        mb2_dodges=dodges, mb2_shots=shots,
        rainbow_frames=rainbow_frames, rainbow_hp=rainbow_hp,
        mb3_frames=mb3_frames, final_hp=session.state.health,
        total_frames=total_frames,
    )


play_prkd_mother_brain_full = play_mother_brain_full


def play_mother_brain_full_wide(session: ControllerSession) -> MotherBrainFullResult:
    """:func:`play_mother_brain_full` with :func:`play_mb2_wide` (turn/step/hop/air shots, safe Rainbow wait)."""
    return play_mother_brain_full(session, wide_shots=True)
