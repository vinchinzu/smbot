"""Development-only full-knowledge Draygon fight strategy.

This is a bounded strategy scaffold for the Maridia boss room. It is
explicitly developmentOnly: natural entry, continuous integration, and the
Space Jump collect/closeout are deferred. The controller does not warp,
place Samus, or write boss, event, item, or progression RAM.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from types import SimpleNamespace

from retro_harness.actions import snes_action
from super_metroid.combat.features import (
    boss_defeated_in_state,
    draygon_catalog,
    features_from_state,
)
from super_metroid.combat.primitives import ensure_weapon, range_kite_action
from super_metroid.plm import snapshot_plms
from super_metroid.ram import SuperMetroidState, read_bank7e_wram
from retro_harness.actions import buttons, idle_action
from super_metroid.routes.runtime import ControllerSession, hold
from super_metroid.routes.skills.race import race
from super_metroid.routes.skills.shinespark import SPARK_POSES
from super_metroid.routes.skills.shinespark_plans import short_charge_plan

ROOM_DRAYGON = 0xDA60
ROOM_SPACE_JUMP = 0xD9AA
ROOM_PRECIOUS = 0xD78F
TOP_RIGHT_LEDGE_Y = 139
TOP_RIGHT_OVERHANG_X = 400
WEAPON_SUPERS = 2
WEAPON_GRAPPLE = 4
_GRAB_LEFT_POSES = range(186, 192)


@dataclass(frozen=True)
class DraygonStrategy:
    """Tunable naive Super spray parameters for Draygon's body phase."""

    min_range: int = 90
    max_range: int = 220
    jump_range: int = 170
    jump_hold_frames: int = 16
    jump_period: int | None = 48
    fire_period: int = 3
    max_fight_frames: int = 15_000
    weapon: int = WEAPON_SUPERS


@dataclass(frozen=True)
class DraygonEvidence:
    """Measured result of one development-only Draygon fight attempt."""

    start_frame: int
    body_zero_frame: int | None
    boss_bit_frame: int | None
    end_frame: int
    peak_body_hp: int
    min_body_hp: int
    action_frames: int
    final_body_hp: int
    boss_bit_set: bool
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {
            "start_frame": self.start_frame,
            "body_zero_frame": self.body_zero_frame,
            "boss_bit_frame": self.boss_bit_frame,
            "end_frame": self.end_frame,
            "peak_body_hp": self.peak_body_hp,
            "min_body_hp": self.min_body_hp,
            "action_frames": self.action_frames,
            "final_body_hp": self.final_body_hp,
            "boss_bit_set": self.boss_bit_set,
            "outcome": self.outcome,
        }


def fight_draygon_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: DraygonStrategy = DraygonStrategy(),
) -> tuple[str, ...]:
    """Return one pure, RAM-driven Super spray action for Draygon.

    This intentionally models only a bounded, naive body spray. The selected
    weapon is controlled by the caller, so ``X`` does not grant Supers or
    change inventory state.
    """
    catalog = draygon_catalog()
    features = features_from_state(state, catalog)
    if features.enemy_defeated or state.enemy0_hp == 0:
        return ()
    gunk_action = draygon_gunk_clear_action(state, frame_index, strategy)
    if gunk_action:
        return gunk_action
    return range_kite_action(
        state.samus_x,
        features.enemy_x,
        min_range=strategy.min_range,
        max_range=strategy.max_range,
        jump_range=strategy.jump_range,
        frame_index=frame_index,
        jump_period=strategy.jump_period or 0,
        jump_hold_frames=strategy.jump_hold_frames,
        fire_period=strategy.fire_period,
        fire_button="X",
    )


def draygon_gunk_clear_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: DraygonStrategy = DraygonStrategy(),
) -> tuple[str, ...]:
    """Escape a contact-overlap gunk/grab window for one bounded frame.

    Contact overlap is the available structured-state signal for the dangerous
    close phase. Jumping away immediately prevents the normal kite action from
    spending another frame inside Draygon's large body hitbox; firing remains
    cadence-controlled so this helper does not change weapon throughput.
    """
    catalog = draygon_catalog()
    features = features_from_state(state, catalog)
    if features.enemy_defeated or state.enemy0_hp == 0 or not features.contact_overlap:
        return ()

    away = "LEFT" if features.dx >= 0 else "RIGHT"
    names = [away, "A"]
    if strategy.fire_period > 0 and frame_index % strategy.fire_period == 0:
        names.append("X")
    return tuple(names)


def play_draygon_fight(
    session: ControllerSession,
    *,
    strategy: DraygonStrategy = DraygonStrategy(),
) -> DraygonEvidence:
    """Fight Draygon until HP zero, the boss bit, or a bounded timeout.

    The session must already be in room ``0xDA60``. This is developmentOnly
    evidence; it makes no Space Jump collect and has no continuous claim.
    """
    catalog = draygon_catalog()
    start = session.frame
    if session.state.room_id != ROOM_DRAYGON:
        raise RuntimeError(
            f"Draygon fight expected room 0x{ROOM_DRAYGON:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    ensure_weapon(session, strategy.weapon)
    initial_hp = session.state.enemy0_hp
    peak_hp = initial_hp
    min_hp = initial_hp
    body_zero_frame: int | None = None
    boss_bit_frame: int | None = None
    prev_hp = initial_hp
    if initial_hp == 0:
        body_zero_frame = start

    for index in range(strategy.max_fight_frames):
        state = session.state
        if boss_defeated_in_state(state, catalog):
            boss_bit_frame = session.frame
            break
        if body_zero_frame is not None:
            break

        names = fight_draygon_action(state, index, strategy)
        if names:
            hold(session, 1, *names, reason="fight_draygon")
        else:
            hold(session, 1, reason="fight_draygon_idle")

        post = session.state
        hp = post.enemy0_hp
        if 0 <= hp <= catalog.max_hp:
            peak_hp = max(peak_hp, hp)
            min_hp = min(min_hp, hp)
        if body_zero_frame is None and hp == 0 and prev_hp > 0:
            body_zero_frame = session.frame
            min_hp = 0
        if boss_bit_frame is None and boss_defeated_in_state(post, catalog):
            boss_bit_frame = session.frame
        if boss_bit_frame is not None or body_zero_frame is not None:
            break
        prev_hp = hp

    final_hp = session.state.enemy0_hp
    boss_set = boss_defeated_in_state(session.state, catalog)
    if boss_set:
        outcome = "draygon_defeated"
    elif body_zero_frame is not None:
        outcome = "draygon_body_zero_no_boss_bit"
    else:
        outcome = "timeout"

    return DraygonEvidence(
        start_frame=start,
        body_zero_frame=body_zero_frame,
        boss_bit_frame=boss_bit_frame,
        end_frame=session.frame,
        peak_body_hp=peak_hp,
        min_body_hp=min_hp,
        action_frames=session.frame - start,
        final_body_hp=final_hp,
        boss_bit_set=boss_set,
        outcome=outcome,
    )


def _draygon_defeated(env: object) -> bool:
    return bool(read_bank7e_wram(env)[0xD82C] & 1)


def _enemy0_hp(env: object) -> int:
    ram = env.get_ram()
    return int(ram[0x0F8C]) | (int(ram[0x0F8D]) << 8)


def play_clean_draygon_leave(session: ControllerSession) -> SimpleNamespace:
    """Defeat Draygon cleanly via shinesparks and settle in Space Jump Room (0xD9AA)."""
    res = play_draygon_clean_fight_and_exit(session)
    st = session.state
    return SimpleNamespace(
        fight=SimpleNamespace(rollout_restores=res.rollout_restores),
        room_id=st.room_id,
        health=st.health,
    )


def has_blue_suit(env: object) -> bool:
    """Return True when permanent/active Blue Suit speed counter ($7E:0B3F) == 4."""
    return int(env.get_ram()[0x0B3F]) == 4  # type: ignore[attr-defined]


def blue_suit_store_spark(session: ControllerSession) -> bool:
    """Instant zero-runway ``blueSuitShinecharge`` when ``$0B3F == 4``."""
    env = session.env
    if not has_blue_suit(env):
        return False
    _unmorph_upright(session)
    for _ in range(45):
        st = session.state
        if st.samus_y == DRAYGON_FLOOR_Y and st.vertical_direction == 0:
            break
        hold(session, 1, reason="draygon_bs_land")
    hold(session, 2, "DOWN", reason="draygon_bs_crouch")
    hold(session, 2, "UP", reason="draygon_bs_stand")
    return _u16(env.get_ram(), 0x0A68) > 0


# ---------------------------------------------------------------------------
# Restore-free reactive Clean Draygon Shinespark + Blue Suit + Multi-Exit skill
# ---------------------------------------------------------------------------

DRAYGON_FLOOR_Y = 443
DRAYGON_TURRET_SHOT_ID = 0x8E5E
DRAYGON_GOOP_PROJ_ID = 0x8E50
DRAYGON_PICKUP_PROJ_ID = 0xF337
DRAYGON_PICKUP_SPENT_ILIST = 0xECA7

BROKEN_LEFT_TURRET_INSTS = frozenset({0xDD17, 0xDD1B, 0xDD1F, 0xDD23})
BROKEN_RIGHT_TURRET_INSTS = frozenset({0xDDF2, 0xDDF6, 0xDDFA, 0xDDFE})
DRAYGON_TURRET_PLMS: dict[str, tuple[tuple[int, int], frozenset[int]]] = {
    "TR": ((472, 248), BROKEN_RIGHT_TURRET_INSTS),
    "BR": ((472, 344), BROKEN_RIGHT_TURRET_INSTS),
    "BL": ((40, 296), BROKEN_LEFT_TURRET_INSTS),
}

INTRO_AI_FUNCS = frozenset({0x871B, 0x878B})
SWOOP_LR_DESC_FUNCS = frozenset({0x87F4, 0x88B1, 0x8922})
SWOOP_LR_ASC_FUNCS = frozenset({0x8951})
SWOOP_RL_DESC_FUNCS = frozenset({0x89B3, 0x8A00, 0x8A50})
SWOOP_RL_ASC_FUNCS = frozenset({0x8A90})
GOOP_L_FUNCS = frozenset({0x8B0A, 0x8B52, 0x8BAE})
GOOP_R_FUNCS = frozenset({0x8C8E, 0x8CD4, 0x8D30})
GOOP_LEAVE_FUNCS = frozenset({0x8C33, 0x8DB2})
CHASE_AI_FUNCS = frozenset({0x8E19})
GRAB_AI_FUNCS = frozenset({0x8F10, 0x8F1E, 0x8FD6, 0x90D4, 0x9105, 0x9124, 0x9128})
POST_GRAB_AI_FUNCS = frozenset({0x9154})
DYING_AI_FUNCS = frozenset({0x9185, 0x9294, 0x92AB})
_PHASE_BY_AI: dict[int, str] = {
    **{fn: "intro" for fn in INTRO_AI_FUNCS},
    **{fn: "swoop_lr_desc" for fn in SWOOP_LR_DESC_FUNCS},
    **{fn: "swoop_lr_asc" for fn in SWOOP_LR_ASC_FUNCS},
    **{fn: "swoop_rl_desc" for fn in SWOOP_RL_DESC_FUNCS},
    **{fn: "swoop_rl_asc" for fn in SWOOP_RL_ASC_FUNCS},
    **{fn: "goop_l" for fn in GOOP_L_FUNCS},
    **{fn: "goop_r" for fn in GOOP_R_FUNCS},
    **{fn: "goop_leave" for fn in GOOP_LEAVE_FUNCS},
    **{fn: "chase" for fn in CHASE_AI_FUNCS},
    **{fn: "grab" for fn in GRAB_AI_FUNCS},
    **{fn: "post_grab" for fn in POST_GRAB_AI_FUNCS},
    **{fn: "dying" for fn in DYING_AI_FUNCS},
}
_GRAB_ALL_POSES = frozenset({186, 187, 188, 189, 190, 191, 236, 237, 238, 239, 240})
_MORPH_POSES = frozenset({0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x37, 0x38, 0x41, 0x42, 0x43, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80})
_CROUCH_POSES = frozenset({39, 40, 53, 54, 61, 62, 113, 114, 115, 116})
_HURT_POSES = frozenset({83, 84})


@dataclass(frozen=True)
class DraygonCleanConfig:
    """Parameters for the unified restore-free reactive Draygon shinespark skill."""
    break_br_turret: bool = False
    min_exit_missiles: int = 5
    low_hp_fallback: int = 75
    swoop_target_y: int = 345
    intro_spark_frame: int = 1365
    max_fight_frames: int = 8500
    # Per spark, in launch order: (target_y offset, frames to hold an open window
    # before launching). The room skill races these from the live entry; unlisted
    # sparks use (0, 0).
    spark_plan: tuple[tuple[int, int], ...] = ()
    keep_supers: int = 0  # Supers the intro may not spend on turrets (a later gate needs one)
    min_exit_supers: int = 0  # a raced plan must leave this many, picked up from goop drops or kept
    exit_room: int = ROOM_SPACE_JUMP  # ROOM_SPACE_JUMP (0xD9AA) or ROOM_PRECIOUS (0xD78F)
    seek_bluesuit: bool = False
    bluesuit_trigger_dist: float = 38.0
    exit_spark_min_hp: int = 58
    finish_hp_threshold: int = 600  # finish low HP with Charge/Super instead of a 4th spark
    min_exit_hp: int = 45
    allow_beam_exit: bool = True
    skip_intro: bool = False
    max_goop_bx: int = 425
    fast_stand_s3: bool = False
    intro_sba_fa4: int = 0
    intro_sba_x: int = 0
    mid_sba: bool = False
    fast_mid_sba: bool = False


@dataclass(frozen=True)
class DraygonCleanResult:
    """Measured outcome of the unified reactive Draygon fight and exit."""
    start_frame: int
    kill_frame: int | None
    boss_bit_frame: int | None
    exit_frame: int
    sparks: int
    spark_damages: tuple[int, ...]
    final_health: int
    min_health: int
    missiles: int
    supers: int
    power_bombs: int
    rollout_restores: int = 0
    blue_suit_acquired: bool = False
    exit_blue_suit: bool = False
    exit_method: str = "left_door"


from super_metroid.ram import ram_u16 as _u16


def _s16(ram: object, addr: int) -> int:
    val = _u16(ram, addr)
    return val - 0x10000 if val & 0x8000 else val


def classify_draygon_phase(ai_ptr: int) -> str:
    """Classify Bank $A5 Draygon AI pointer ($0FA8) into a semantic fight phase."""
    return _PHASE_BY_AI.get(ai_ptr, "other")


def turrets_intact(ram: object) -> dict[str, bool]:
    """Return intact status for TR, BR, and BL turrets using PLM sparking loops."""
    plms = {(p["px"], p["py"]): p["inst"] for p in snapshot_plms(ram)}
    return {name: (pos in plms and plms[pos] not in broken) for name, (pos, broken) in DRAYGON_TURRET_PLMS.items()}


def predict_goop_y(phase_counter: int, lead_frames: int = 28) -> int:
    """Predict Draygon vertical center during goop via Bank $A0:B0B2 cosine oscillation."""
    ph = (phase_counter + lead_frames) & 0xFF
    return int(round(384.0 + 32.0 * math.cos(ph * 2.0 * math.pi / 256.0)))


def choose_short_charge_direction(phase: str, samus_x: int) -> str:
    """Pick runway direction AWAY from the next incoming phase (never run into a swoop)."""
    if phase == "swoop_lr_asc":
        return "LEFT" if samus_x >= 236 else "RIGHT"
    if phase == "swoop_rl_asc":
        return "RIGHT" if samus_x <= 244 else "LEFT"
    return "RIGHT" if samus_x <= 240 else "LEFT"


def select_shinespark_window(
    phase: str, samus_x: int, boss_x: int, boss_y: int, spark_timer: int,
    goop_phase: int, has_near_goop: bool, *, swoop_target_y: int = 345, max_goop_bx: int = 425,
) -> tuple[str, int] | None:
    """Return ``(spark_dir, target_y)`` when horizontal shinespark geometry is open."""
    if spark_timer <= 28:
        return None
    if phase == "swoop_lr_desc" and samus_x >= 325 and 35 <= boss_x <= 185 and boss_y >= 245 and (samus_x - boss_x) >= 210:
        return ("LEFT", swoop_target_y)
    if phase == "swoop_rl_desc" and samus_x <= 265 and 290 <= boss_x <= 485 and boss_y >= 220 and (boss_x - samus_x) >= 140:
        return ("RIGHT", swoop_target_y)
    if phase == "goop_r" and spark_timer >= 28 and not has_near_goop:
        if samus_x <= 285 and 195 <= boss_x <= max_goop_bx and (boss_x - samus_x) >= (110 if max_goop_bx >= 450 else 130):
            return ("RIGHT", max(335, min(385, predict_goop_y(goop_phase) - 24)))
        if samus_x >= 180 and 20 <= boss_x <= 325 and (samus_x - boss_x) >= 55:
            return ("LEFT", max(335, min(392, predict_goop_y(goop_phase) - 24)))
    if phase == "goop_l" and spark_timer >= 28 and not has_near_goop:
        if samus_x >= 195 and (480 - max_goop_bx) <= boss_x <= 285 and (samus_x - boss_x) >= 130:
            return ("LEFT", max(335, min(385, predict_goop_y(goop_phase) - 24)))
        if samus_x <= 300 and 155 <= boss_x <= 460 and (boss_x - samus_x) >= 55:
            return ("RIGHT", max(335, min(392, predict_goop_y(goop_phase) - 24)))
    if phase == "goop_leave" and spark_timer >= 26 and not has_near_goop and boss_y >= 335:
        if 20 <= boss_x <= 340 and samus_x >= 170 and (samus_x - boss_x) >= 45:
            return ("LEFT", max(335, min(396, boss_y - 20)))
        if 140 <= boss_x <= 460 and samus_x <= 310 and (boss_x - samus_x) >= 45:
            return ("RIGHT", max(335, min(396, boss_y - 20)))
    return None


def _count_goop_projs(ram: object) -> int:
    return sum(1 for i in range(18) if _u16(ram, 0x1997 + 2 * i) == DRAYGON_GOOP_PROJ_ID)


def _goop_near(ram: object, sx: int, sy: int, dx_lim: int = 85, dy_lim: int = 120) -> bool:
    return any(
        _u16(ram, 0x1997 + 2 * i) == DRAYGON_GOOP_PROJ_ID
        and abs(_u16(ram, 0x1A4B + 2 * i) - sx) < dx_lim
        and abs(_u16(ram, 0x1A93 + 2 * i) - sy) < dy_lim
        for i in range(18)
    )


def _turret_shot_near(ram: object, sx: int, sy: int, dist: int = 90) -> bool:
    return any(
        _u16(ram, 0x1997 + 2 * i) == DRAYGON_TURRET_SHOT_ID
        and abs(_u16(ram, 0x1A4B + 2 * i) - sx) < dist
        and abs(_u16(ram, 0x1A93 + 2 * i) - (sy - 12)) < 85
        for i in range(18)
    )


# Moves tried, in order, when the planned one would take a turret shot: (buttons, frames).
_SHOT_DODGES: tuple[tuple[tuple[str, ...], int], ...] = (
    (("A",), 14), ((), 12), (("A",), 6), (("LEFT", "B"), 12), (("RIGHT", "B"), 12),
    (("LEFT", "A", "B"), 14), (("RIGHT", "A", "B"), 14), (("DOWN",), 10),
)


def _guard_turret_shot(session: ControllerSession, names: tuple[str, ...], frames: int, reason: str,
                       horizon: int = 30) -> None:
    """Play ``names`` for ``frames`` unless lookahead shows a turret shot lands; then the first safe dodge.

    Save/restore only (no RAM writes). The planned hop into a shot cost PRKD v3 r163 three
    32 HP hits during the intro, enough that every spark plan died before the kill.
    """
    env = session.env
    if not hasattr(env, "em") or not _turret_shot_near(env.get_ram(), session.state.samus_x,
                                                       session.state.samus_y, dist=130):
        hold(session, frames, *names, reason=reason)
        return
    snap, hp0 = env.em.get_state(), session.state.health
    pick, best_hp = (names, frames), -1
    for cand in ((names, frames),) + tuple(m for m in _SHOT_DODGES if m != (names, frames)):
        env.em.set_state(snap)
        env.data.update_ram()
        act = buttons(*cand[0]) if cand[0] else idle_action()
        for _ in range(cand[1]):
            env.step(act)
        for _ in range(horizon):
            env.step(idle_action())
        hp = _u16(env.get_ram(), 0x09C2)
        if hp > best_hp:
            pick, best_hp = cand, hp
        if hp >= hp0:
            break
    env.em.set_state(snap)
    env.data.update_ram()
    hold(session, pick[1], *pick[0], reason=reason if pick == (names, frames) else f"{reason}_dodge")


def _nearest_safe_drop(ram: object, sx: int, sy: int, dx: int, dy: int = 384) -> tuple[int, int] | None:
    best: tuple[int, int, int] | None = None
    for i in range(18):
        if _u16(ram, 0x1997 + 2 * i) == DRAYGON_PICKUP_PROJ_ID and _u16(ram, 0x1B47 + 2 * i) != DRAYGON_PICKUP_SPENT_ILIST:
            px, py = _u16(ram, 0x1A4B + 2 * i), _u16(ram, 0x1A93 + 2 * i)
            if 72 <= px <= 408 and 285 <= py <= 460 and (dy < 270 or abs(px - dx) >= 92):
                dist = abs(px - sx) + abs(py - sy)
                if best is None or dist < best[0]:
                    best = (dist, px, py)
    return None if best is None else (best[1], best[2])


def _select_item(session: ControllerSession, want: int) -> None:
    if want == 0:
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason="draygon_beam"); hold(session, 1, reason="draygon_beam")
        return
    for _ in range(12):
        if session.state.selected_item == want: return
        hold(session, 1, "SELECT", reason="draygon_sel"); hold(session, 1, reason="draygon_sel")


def _handle_grab(session: ControllerSession) -> None:
    for mash in range(1, 301):
        if (_u16(session.env.get_ram(), 0x0FA8) not in GRAB_AI_FUNCS and session.state.pose not in _GRAB_ALL_POSES) or session.state.health == 0: return
        hold(session, 1, "LEFT" if mash % 2 else "RIGHT", reason="draygon_grab_mash")


def _unmorph_upright(session: ControllerSession) -> None:
    for _ in range(10):
        if session.state.pose not in _MORPH_POSES and session.state.pose not in _CROUCH_POSES and session.state.samus_y <= DRAYGON_FLOOR_Y: return
        hold(session, 2, "UP", reason="draygon_unmorph")
        if session.state.pose not in _MORPH_POSES and session.state.pose not in _CROUCH_POSES and session.state.samus_y <= DRAYGON_FLOOR_Y: return
        hold(session, 2, reason="draygon_unmorph")


def _fast_stand(session: ControllerSession) -> None:
    """Stand from crouch in 1-2 frames instead of 6-8 frames (unmorph only if morphed)."""
    for _ in range(8):
        st = session.state
        if st.pose not in _MORPH_POSES and st.pose not in _CROUCH_POSES and st.samus_y <= DRAYGON_FLOOR_Y:
            return
        hold(session, 1, "UP", reason="draygon_fstand")
        st = session.state
        if st.pose not in _MORPH_POSES and st.pose not in _CROUCH_POSES and st.samus_y <= DRAYGON_FLOOR_Y:
            return
        if st.pose in _MORPH_POSES:
            hold(session, 1, reason="draygon_fstand")


def _morph_dodge_swoop(session: ControllerSession) -> None:
    env = session.env
    for _ in range(8):
        if session.state.pose in _MORPH_POSES and session.state.samus_y >= 453: break
        hold(session, 2, "DOWN", reason="draygon_morph")
        if session.state.pose in _MORPH_POSES and session.state.samus_y >= 453: break
        hold(session, 2, reason="draygon_morph")
    for _ in range(160):
        ram = env.get_ram()
        ai, dx, dy = _u16(ram, 0x0FA8), _s16(ram, 0x0F7A), _s16(ram, 0x0F7E)
        if ai in GRAB_AI_FUNCS or session.state.pose in _GRAB_ALL_POSES:
            _handle_grab(session); return
        if ai not in (SWOOP_LR_DESC_FUNCS | SWOOP_RL_DESC_FUNCS | SWOOP_LR_ASC_FUNCS | SWOOP_RL_ASC_FUNCS | GOOP_LEAVE_FUNCS) or dy < 290: break
        if (ai in (SWOOP_LR_ASC_FUNCS | {0x8C33}) and dx > session.state.samus_x + 95) or (ai in (SWOOP_RL_ASC_FUNCS | {0x8DB2}) and dx < session.state.samus_x - 95): break
        hold(session, 1, reason="draygon_morph_wait")
    _unmorph_upright(session)


def _brake_and_face(session: ControllerSession, direction: str, *, max_wait: int = 25) -> None:
    env = session.env
    _fast_stand(session)
    want_right = direction == "RIGHT"
    want_pose = 1 if want_right else 2
    def _still() -> bool:
        r = env.get_ram()
        return _u16(r, 0x0B42) == 0 and _u16(r, 0x0B44) == 0 and _u16(r, 0x0B46) == 0 and _u16(r, 0x0B48) == 0
    for _ in range(max_wait):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y == DRAYGON_FLOOR_Y and _still():
            break
        btns = ("UP",) if st.samus_y > DRAYGON_FLOOR_Y else (("LEFT", "B") if st.samus_x > 406 else (("RIGHT", "B") if st.samus_x < 71 else ()))
        hold(session, 1, *btns, reason="draygon_brake")
    # Only press direction when facing differs; pressing direction while already facing it re-accelerates.
    if bool(_u16(env.get_ram(), 0x0A1E) & 0x08) != want_right:
        for _ in range(4):
            if bool(_u16(env.get_ram(), 0x0A1E) & 0x08) == want_right:
                break
            hold(session, 1, direction, reason="draygon_face")
    for _ in range(12):
        if session.state.pose == want_pose and _still():
            break
        hold(session, 1, reason="draygon_face_settle")


def _move_for_drop(session: ControllerSession, px: int, py: int, *, shoot: bool) -> None:
    sx, sy = session.state.samus_x, session.state.samus_y
    btns = ["RIGHT", "B"] if px > sx + 6 else (["LEFT", "B"] if px < sx - 6 else [])
    if py < sy - 22 and _u16(session.env.get_ram(), 0x0A68) == 0 and (session.state.vertical_direction == 0 or (session.state.vertical_direction == 1 and sy > py + 10)):
        btns.append("A")
    if shoot:
        btns.append("X")
    hold(session, 1, *btns, reason="draygon_drop_harvest")


def _pop_goop_step(session: ControllerSession, tick: int, *, collect_drops: bool = True) -> None:
    ram = session.env.get_ram()
    sx, sy, dx, dy = session.state.samus_x, session.state.samus_y, _s16(ram, 0x0F7A), _s16(ram, 0x0F7E)
    if abs(dx - sx) < 95 and dy > 310:
        away = "LEFT" if sx < dx else "RIGHT"
        if (away == "LEFT" and sx > 80) or (away == "RIGHT" and sx < 400):
            hold(session, 1, away, "B", reason="draygon_goop_backoff")
            return
    nearest = min(
        ((abs(_u16(ram, 0x1A4B + 2 * i) - sx) + abs(_u16(ram, 0x1A93 + 2 * i) - sy), _u16(ram, 0x1A4B + 2 * i), _u16(ram, 0x1A93 + 2 * i))
         for i in range(18) if _u16(ram, 0x1997 + 2 * i) == DRAYGON_GOOP_PROJ_ID),
        default=None,
    )
    if collect_drops and (nearest is None or nearest[0] > 75):
        drop = _nearest_safe_drop(ram, sx, sy, dx, dy)
        if drop is not None:
            _move_for_drop(session, drop[0], drop[1], shoot=(tick % 2 == 0))
            return
    if _u16(ram, 0x0A68) == 0 and _turret_shot_near(ram, sx, sy, dist=55) and session.state.vertical_direction == 0 and not _goop_near(ram, sx, sy - 38, 42, 42):
        hold(session, 10, "A", "X", reason="draygon_goop_turret_hop")
        return
    face = "RIGHT" if (nearest[1] if nearest else dx) >= sx else "LEFT"
    btns: list[str] = []
    if (face == "RIGHT") != bool(_u16(ram, 0x0A1E) & 0x08):
        btns.append(face)
    elif nearest is not None:
        if nearest[2] < sy - 26 and abs(nearest[1] - sx) < 42:
            btns.append("UP")
        elif nearest[2] < sy - 16:
            btns.append("R")
    elif tick % 4 == 2:
        btns.append("R")
    if tick % 2 == 0:
        btns.append("X")
    hold(session, 1, *btns, reason="draygon_pop_goop")


def _charge_beam_fallback_step(session: ControllerSession, tick: int, *, hold_kill: bool = False) -> None:
    ram = session.env.get_ram()
    ai, dx, dy = _u16(ram, 0x0FA8), _s16(ram, 0x0F7A), _s16(ram, 0x0F7E)
    sx, sy = session.state.samus_x, session.state.samus_y
    if ai in GRAB_AI_FUNCS or session.state.pose in _GRAB_ALL_POSES:
        _handle_grab(session)
        return
    danger = ai in (SWOOP_LR_DESC_FUNCS | SWOOP_RL_DESC_FUNCS | GOOP_LEAVE_FUNCS) or (ai in (SWOOP_LR_ASC_FUNCS | SWOOP_RL_ASC_FUNCS) and dy >= 310)
    if danger and dy >= 300 and abs(dx - sx) < 110:
        _morph_dodge_swoop(session)
        return
    if session.state.pose in _MORPH_POSES or session.state.pose in _CROUCH_POSES:
        _unmorph_upright(session)
        return
    if ai in (GOOP_L_FUNCS | GOOP_R_FUNCS | CHASE_AI_FUNCS):
        if hold_kill or _goop_near(ram, sx, sy, 95, 105) or ai in CHASE_AI_FUNCS:
            _pop_goop_step(session, tick, collect_drops=True)
            return
        face, fr, chg = ("RIGHT" if dx >= sx else "LEFT"), bool(_u16(ram, 0x0A1E) & 0x08), _u16(ram, 0x0CD0)
        if chg >= 60 and (face == "RIGHT") == fr and 110 <= abs(dx - sx) <= 270:
            if dy < sy - 32:
                hold(session, 2, "R", "X", reason="draygon_charge_aim")
                hold(session, 2, "R", reason="draygon_charge_fire")
            else:
                hold(session, 2, reason="draygon_charge_fire")
            return
        btns = [face] if ((face == "RIGHT") != fr and chg < 20) else (["X", "R"] if dy < sy - 32 else ["X"])
        hold(session, 1, *btns, reason="draygon_charge_goop")
        return
    if hold_kill:
        drop = _nearest_safe_drop(ram, sx, sy, dx, dy)
        if drop is not None:
            _move_for_drop(session, drop[0], drop[1], shoot=False)
        elif abs(sx - 240) > 25:
            hold(session, 1, "RIGHT" if sx < 240 else "LEFT", "B", reason="draygon_ammo_center")
        else:
            hold(session, 1, reason="draygon_ammo_wait")
        return
    if not hold_kill and session.state.health < 160 and not danger and _count_goop_projs(ram) == 0:
        drop = _nearest_safe_drop(ram, sx, sy, dx, dy)
        if drop is not None:
            _move_for_drop(session, drop[0], drop[1], shoot=False)
            return
    if not danger and _turret_shot_near(ram, sx, sy, dist=65) and session.state.vertical_direction == 0:
        hold(session, 12, "A", "X", reason="draygon_charge_dodge")
        return
    chg, fr, face = _u16(ram, 0x0CD0), bool(_u16(ram, 0x0A1E) & 0x08), ("RIGHT" if dx >= sx else "LEFT")
    ddx, ddy = dx - sx, dy - (sy - 12)
    on_screen = 16 <= dx <= 496 and 110 <= dy <= 430
    belly_open = (sx >= dx - 70) if ai in (SWOOP_LR_DESC_FUNCS | SWOOP_LR_ASC_FUNCS | {0x8C33}) else ((sx <= dx + 70) if ai in (SWOOP_RL_DESC_FUNCS | SWOOP_RL_ASC_FUNCS | {0x8DB2}) else True)
    if chg >= 60 and (face == "RIGHT") == fr and on_screen and belly_open:
        if ddy < -10 and abs(ddx) <= 55:
            hold(session, 2, "UP", "X", reason="draygon_charge_up")
            hold(session, 2, "UP", reason="draygon_charge_fire")
            return
        if ddy < -16 and abs(abs(ddx) + ddy) <= 65 and abs(ddx) <= 260:
            hold(session, 2, "R", "X", reason="draygon_charge_diag")
            hold(session, 2, "R", reason="draygon_charge_fire")
            return
        if abs(ddy) <= 34 and abs(ddx) <= 260:
            hold(session, 2, reason="draygon_charge_fire")
            return
    btns = ["X"]
    if abs(sx - 240) > 35 and (not on_screen or abs(dx - sx) > 190):
        want_dir = "RIGHT" if sx < 240 else "LEFT"
        if (want_dir == "RIGHT") != fr and chg < 20:
            hold(session, 1, want_dir, "B", reason="draygon_charge_recenter")
            return
        btns.append(want_dir)
    elif on_screen:
        if (face == "RIGHT") != fr:
            btns = [face, "A", "X"] if chg >= 55 else [face]
        elif abs(ddx) <= 55 and ddy < -10:
            btns.append("UP")
        elif ddy < -16:
            btns.append("R")
    hold(session, 1, *btns, reason="draygon_charge_hold")


def _fire_wave_sba(session: ControllerSession, *, max_frames: int = 140) -> bool:
    """Fire 1-PB Wave SBA when Charge+Wave only (0x1001) is equipped and cooldown is clear."""
    env = session.env
    if _u16(env.get_ram(), 0x09A6) != 0x1001 or session.state.power_bombs < 1 or _u16(env.get_ram(), 0x0CCC) != 0:
        return False
    _select_item(session, 3)
    if session.state.selected_item != 3:
        _select_item(session, 0)
        return False
    pb0 = session.state.power_bombs
    fired = False
    for _ in range(max_frames):
        ram = env.get_ram()
        if session.state.power_bombs < pb0:
            fired = True
            break
        ai = _u16(ram, 0x0FA8)
        if ai in GRAB_AI_FUNCS or session.state.pose in _GRAB_ALL_POSES or _u16(ram, 0x0F8C) == 0:
            break
        if _goop_near(ram, session.state.samus_x, DRAYGON_FLOOR_Y, 34, 40):
            break
        hold(session, 1, "X", reason="draygon_wave_sba")
    _select_item(session, 0)
    return fired


def _clear_intro_turrets(session: ControllerSession, *, break_br: bool, min_missiles_keep: int, keep_supers: int = 0) -> None:
    env, use_super_br = session.env, False
    if session.state.super_missiles > keep_supers:
        _select_item(session, WEAPON_SUPERS)
        while session.state.samus_x > 395: hold(session, 1, "LEFT", reason="draygon_intro_tr")
        if session.state.super_missiles >= keep_supers + 2 or session.state.missiles >= min_missiles_keep + 6:
            while session.state.samus_y < 246: hold(session, 1, "RIGHT", reason="draygon_intro_tr")
            hold(session, 1, "RIGHT", "X", reason="draygon_intro_tr")
        if session.state.super_missiles > keep_supers:
            use_super_br = True
            while session.state.samus_y < 342: hold(session, 1, "RIGHT", reason="draygon_intro_br_super")
            hold(session, 1, "RIGHT", "X", reason="draygon_intro_br_super")
    else:
        while session.state.samus_x > 395: hold(session, 1, "LEFT", reason="draygon_intro_drop")
    use_br_m = break_br and not use_super_br
    while session.state.samus_y < DRAYGON_FLOOR_Y:
        hold(session, 1, *(("LEFT", "B") if session.state.samus_x > 250 else ()), reason="draygon_intro_land")
    _select_item(session, 1)

    def _walk_to(tx: int, face: str, reason: str, *, run: bool = True) -> None:
        for _ in range(180):
            sx = session.state.samus_x
            if abs(sx - tx) <= (2 if not run else 3): break
            d = "RIGHT" if sx < tx else "LEFT"
            if not run and _turret_shot_near(env.get_ram(), sx, session.state.samus_y, dist=65) and session.state.vertical_direction == 0:
                _guard_turret_shot(session, (d,), 1, reason)
            else:
                hold(session, 1, d, *(("B",) if (run and abs(sx - tx) > 22) else ()), reason=reason)
        _brake_and_face(session, face, max_wait=15)

    if use_br_m and turrets_intact(env.get_ram())["BR"] and session.state.missiles >= min_missiles_keep + 3:
        # Fast standing diagonal 3-Missile BR clear: wait out BR shot, walk without B-skid to x=368 (stops ~383).
        for _ in range(90):
            ram = env.get_ram()
            if not any(_u16(ram, 0x1997 + 2 * i) == DRAYGON_TURRET_SHOT_ID and _u16(ram, 0x1A4B + 2 * i) > 310 and 290 <= _u16(ram, 0x1A93 + 2 * i) <= 455 for i in range(18)): break
            hold(session, 1, *(("LEFT", "B") if session.state.samus_x > 310 else ()), reason="draygon_intro_br_wait")
        _walk_to(368, "RIGHT", "draygon_intro_br_m", run=False)
        hold(session, 3, "R", reason="draygon_intro_br_m")
        for _ in range(3):
            if not turrets_intact(env.get_ram())["BR"] or session.state.missiles <= min_missiles_keep: break
            hold(session, 2, "R", "X", reason="draygon_intro_br_m")
            hold(session, 16, "R", reason="draygon_intro_br_m")
        for _ in range(30):
            if not turrets_intact(env.get_ram())["BR"]: break
            hold(session, 1, "R", reason="draygon_intro_br_m")
    if use_br_m and turrets_intact(env.get_ram())["BR"]:
        for _ in range(10):
            if not turrets_intact(env.get_ram())["BR"] or session.state.missiles <= min_missiles_keep or _u16(env.get_ram(), 0x0FA4) > 976: break
            for _ in range(90):
                ram = env.get_ram()
                if not any(_u16(ram, 0x1997 + 2 * i) == DRAYGON_TURRET_SHOT_ID and _u16(ram, 0x1A4B + 2 * i) > 345 and 290 <= _u16(ram, 0x1A93 + 2 * i) <= 455 for i in range(18)): break
                hold(session, 1, *(("LEFT", "B") if session.state.samus_x > 330 else ()), reason="draygon_intro_br")
            while session.state.samus_x < 394 and _u16(env.get_ram(), 0x0FA4) < 976: hold(session, 1, "RIGHT", "B", reason="draygon_intro_br")
            while session.state.samus_x > 406 and _u16(env.get_ram(), 0x0FA4) < 976: hold(session, 1, "LEFT", reason="draygon_intro_br")
            _brake_and_face(session, "RIGHT", max_wait=8)
            fired = False
            for k in range(45):
                btns_l = ["A"] if k < 22 else []
                if not fired and 338 <= session.state.samus_y <= 354 and session.state.vertical_direction == 1:
                    btns_l.append("X"); fired = True
                hold(session, 1, *btns_l, reason="draygon_intro_br")
                if session.state.vertical_direction == 0 and k > 4: break
            for _ in range(16): hold(session, 1, *(("LEFT", "B") if session.state.samus_x > 340 else ()), reason="draygon_intro_br")
    missile_floor, bl_deadline = (min_missiles_keep, 1266) if break_br else (min_missiles_keep, 980)
    if turrets_intact(env.get_ram())["BL"] and session.state.missiles >= missile_floor + 3 and _u16(env.get_ram(), 0x0FA4) < bl_deadline:
        # Fast standing diagonal 3-Missile BL clear at x=210 (0 jumping, 0 dmg!).
        _walk_to(210, "LEFT", "draygon_intro_bl_m", run=False)
        hold(session, 3, "R", reason="draygon_intro_bl_m")
        for _ in range(3):
            if not turrets_intact(env.get_ram())["BL"] or session.state.missiles <= missile_floor: break
            hold(session, 2, "R", "X", reason="draygon_intro_bl_m")
            hold(session, 16, "R", reason="draygon_intro_bl_m")
        for _ in range(30):
            if not turrets_intact(env.get_ram())["BL"]: break
            hold(session, 1, "R", reason="draygon_intro_bl_m")
    if use_br_m and turrets_intact(env.get_ram())["TR"] and session.state.missiles >= min_missiles_keep + 3:
        # Fast standing diagonal 3-Missile TR clear at x~260 (stops ~276; 0 jumping, 0 dmg, done by fa4~525!).
        _walk_to(260, "RIGHT", "draygon_intro_tr_m", run=False)
        hold(session, 3, "R", reason="draygon_intro_tr_m")
        for _ in range(3):
            if not turrets_intact(env.get_ram())["TR"] or session.state.missiles <= min_missiles_keep: break
            hold(session, 2, "R", "X", reason="draygon_intro_tr_m")
            hold(session, 16, "R", reason="draygon_intro_tr_m")
        for _ in range(45):
            if not turrets_intact(env.get_ram())["TR"]: break
            hold(session, 1, "R", reason="draygon_intro_tr_m")
    bl_started = False
    for _ in range(10):
        if not turrets_intact(env.get_ram())["BL"] or _u16(env.get_ram(), 0x0FA4) > bl_deadline:
            break
        need_m = missile_floor + (1 if bl_started else 3)
        if session.state.missiles < need_m:
            break
        bl_started = True
        for _ in range(90):
            ram = env.get_ram()
            if not any(_u16(ram, 0x1997 + 2 * i) == DRAYGON_TURRET_SHOT_ID and _u16(ram, 0x1A4B + 2 * i) < 130 and 270 <= _u16(ram, 0x1A93 + 2 * i) <= 375 for i in range(18)): break
            hold(session, 1, *(("RIGHT", "B") if session.state.samus_x < 145 else ()), reason="draygon_intro_bl")
        while session.state.samus_x > 110 and _u16(env.get_ram(), 0x0FA4) < bl_deadline:
            if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=55) and session.state.vertical_direction == 0:
                hold(session, 12, "LEFT", "B", "A", reason="draygon_intro_bl")
            else:
                hold(session, 1, "LEFT", "B", reason="draygon_intro_bl")
        while session.state.samus_x < 96 and _u16(env.get_ram(), 0x0FA4) < bl_deadline: hold(session, 1, "RIGHT", reason="draygon_intro_bl")
        _brake_and_face(session, "LEFT", max_wait=8)
        fired = False
        for k in range(55):
            btns_l = ["A"] if k < 34 else []
            if not fired and 286 <= session.state.samus_y <= 308:
                btns_l.append("X"); fired = True
            hold(session, 1, *btns_l, reason="draygon_intro_bl")
            if session.state.vertical_direction == 0 and k > 5: break
        hold(session, 14, reason="draygon_intro_bl")
    _select_item(session, 0)
    if not break_br and turrets_intact(env.get_ram())["BR"]:
        while _u16(env.get_ram(), 0x0FA4) < 1260 and _u16(env.get_ram(), 0x0FA8) in INTRO_AI_FUNCS:
            if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=70) and session.state.vertical_direction == 0:
                _guard_turret_shot(session, ("A",), 14, "draygon_intro_wait")
            else:
                _guard_turret_shot(session, ("RIGHT", "B") if session.state.samus_x < 130 else (("LEFT", "B") if session.state.samus_x > 160 else ()), 1, "draygon_intro_wait")


def _do_short_charge(session: ControllerSession, direction: str, *, fast_stand: bool = False) -> bool:
    env = session.env
    _fast_stand(session)
    for _ in range(45):
        st, ram = session.state, env.get_ram()
        if _u16(ram, 0x0FA8) in GRAB_AI_FUNCS or st.pose in _GRAB_ALL_POSES:
            _handle_grab(session); return False
        if _goop_near(ram, st.samus_x, DRAYGON_FLOOR_Y, 30, 34):
            return False
        if st.samus_y < DRAYGON_FLOOR_Y or st.vertical_direction != 0:
            hold(session, 1, *(("LEFT", "B") if st.samus_x > 406 else (("RIGHT", "B") if st.samus_x < 71 else ())), reason="draygon_charge_land")
            continue
        if (direction == "RIGHT" and st.samus_x > 240) or (direction == "LEFT" and st.samus_x < 240):
            hold(session, 1, "LEFT" if direction == "RIGHT" else "RIGHT", "B", reason="draygon_charge_runway")
            continue
        break
    _brake_and_face(session, direction, max_wait=24)
    plan = list(short_charge_plan(stutter=True, direction=direction, store_on_last=True))
    idx = 0
    for _ in range(len(plan) + 90):
        if idx >= len(plan):
            break
        ram = env.get_ram()
        ai = _u16(ram, 0x0FA8)
        if ai in GRAB_AI_FUNCS or session.state.pose in _GRAB_ALL_POSES:
            _handle_grab(session); return False
        if _u16(ram, 0x0F8C) == 0:
            return False
        dx, dy, sx = _s16(ram, 0x0F7A), _s16(ram, 0x0F7E), session.state.samus_x
        if ai in (SWOOP_LR_DESC_FUNCS | SWOOP_RL_DESC_FUNCS) and dy >= 295 and abs(dx - sx) < 125:
            _morph_dodge_swoop(session); return False
        if ai == 0x8DB2 and dy >= 380 and 0 <= (dx - sx) < 95:
            _morph_dodge_swoop(session); return False
        if ai == 0x8C33 and dy >= 380 and 0 <= (sx - dx) < 95:
            _morph_dodge_swoop(session); return False
        # Gate plan advance on non-lag frame counter ($05B6) so active Wave SBA / goop lag cannot desync short-charge.
        prev_c = int(ram[0x05B6])
        hold(session, 1, *plan[idx], reason="draygon_short_charge")
        if int(env.get_ram()[0x05B6]) != prev_c:
            idx += 1
    timer = _u16(env.get_ram(), 0x0A68)
    (_fast_stand_now if fast_stand else _fast_stand)(session)
    return timer > 0 and _u16(env.get_ram(), 0x0A68) > 0


def _fast_stand_now(session: ControllerSession) -> None:
    """Stand from crouch/morph in 2 frames by edge-toggling UP."""
    for _ in range(6):
        st = session.state
        if st.pose not in _MORPH_POSES and st.pose not in _CROUCH_POSES and st.samus_y <= DRAYGON_FLOOR_Y:
            return
        hold(session, 1, "UP", reason="draygon_fstand")
        st = session.state
        if st.pose not in _MORPH_POSES and st.pose not in _CROUCH_POSES and st.samus_y <= DRAYGON_FLOOR_Y:
            return
        hold(session, 1, reason="draygon_fstand")


def _launch_horizontal_spark(
    session: ControllerSession,
    spark_dir: str,
    target_y: int,
    *,
    fast_stand: bool = False,
    blue_suit_kill: bool = False,
    precharge_sba: bool = False,
) -> int:
    env, hp0, want_right = session.env, _u16(session.env.get_ram(), 0x0F8C), (spark_dir == "RIGHT")
    (_fast_stand_now if fast_stand else _fast_stand)(session)
    for _ in range(8):
        if bool(_u16(env.get_ram(), 0x0A1E) & 0x08) == want_right: break
        hold(session, 1, spark_dir, reason="draygon_spark_turn")
    if blue_suit_kill:
        for _ in range(10):
            if _u16(env.get_ram(), 0x0B3C) == 0: break
            hold(session, 1, reason="draygon_spark_bs_clr")
    run_btns: tuple[str, ...] = (spark_dir,) if blue_suit_kill else (spark_dir, "B")
    jmp_btns: tuple[str, ...] = (spark_dir, "A") if blue_suit_kill else (spark_dir, "B", "A")
    for _ in range(12):
        hold(session, 1, *run_btns, reason="draygon_spark_run")
        if session.state.movement_type == 1 and bool(_u16(env.get_ram(), 0x0A1E) & 0x08) == want_right: break
    for _ in range(45):
        if session.state.pose in _HURT_POSES or _u16(env.get_ram(), 0x0A68) == 0: break
        hold(session, 1, *jmp_btns, reason="draygon_spark_jump")
        if session.state.samus_y <= target_y or session.state.pose in SPARK_POSES: break
    for _ in range(12):
        if session.state.pose in SPARK_POSES or session.state.pose in _HURT_POSES or session.state.movement_type != 3: break
        hold(session, 1, "UP", reason="draygon_spark_unspin")
    for _ in range(10):
        if session.state.pose in SPARK_POSES or session.state.pose in _HURT_POSES or _u16(env.get_ram(), 0x0A68) == 0: break
        hold(session, 1, "A", reason="draygon_spark_trigger")
    for _ in range(35):
        if session.state.pose in (201, 202) or session.state.pose not in SPARK_POSES or session.state.pose in _HURT_POSES: break
        hold(session, 1, spark_dir, "A", reason="draygon_spark_lock_dir")
    for _ in range(110):
        if session.state.pose not in SPARK_POSES: break
        hold(session, 1, reason="draygon_spark_cruise")
    if _u16(env.get_ram(), 0x0F8C) == 0 and has_blue_suit(env):
        return hp0
    if (
        precharge_sba and _u16(env.get_ram(), 0x0F8C) > 0
        and _u16(env.get_ram(), 0x09A6) == 0x1001 and session.state.power_bombs >= 1
    ):
        sel_prev, pb0, holding_x = False, session.state.power_bombs, False
        for _ in range(190):
            st, ram = session.state, env.get_ram()
            if st.power_bombs < pb0 or _u16(ram, 0x0F8C) == 0 or st.health <= 0:
                break
            if _u16(ram, 0x0FA8) in GRAB_AI_FUNCS or st.pose in _GRAB_ALL_POSES:
                break
            pbtns: list[str] = []
            if not holding_x:
                if st.samus_x < 68:
                    pbtns.append("RIGHT")
                elif st.samus_x > 410:
                    pbtns.append("LEFT")
                if st.selected_item != 3:
                    if not sel_prev:
                        pbtns.append("SELECT")
                        sel_prev = True
                    else:
                        sel_prev = False
                else:
                    sel_prev = False
                    if _u16(ram, 0x0CCC) == 0:
                        holding_x = True
                        pbtns.append("X")
            else:
                pbtns.append("X")
            if pbtns:
                hold(session, 1, *pbtns, reason="draygon_spark_land_sba")
            else:
                hold(session, 1, reason="draygon_spark_land_sba")
        _select_item(session, 0)
        return hp0 - _u16(env.get_ram(), 0x0F8C)
    for _ in range(95):
        st = session.state
        if st.samus_y == DRAYGON_FLOOR_Y and st.vertical_direction == 0 and 72 <= st.samus_x <= 406: break
        if st.samus_x > 406:
            btns: tuple[str, ...] = ("LEFT", "B") if st.samus_x > 416 else ("LEFT",)
        elif st.samus_x < 74:
            btns = ("RIGHT", "B") if st.samus_x < 64 else ("RIGHT",)
        else:
            btns = ()
        hold(session, 1, *btns, reason="draygon_spark_land")
    return hp0 - _u16(env.get_ram(), 0x0F8C)


def _try_bluesuit_grab_step(session: ControllerSession, *, trigger_dist: float = 38.0) -> bool:
    """Trigger shinespark windup right before Draygon's grab to lock Blue Suit ($0B3F == 4)."""
    ram = session.env.get_ram()
    dx, dy = _s16(ram, 0x0F7A), _s16(ram, 0x0F7E)
    sx, sy = session.state.samus_x, session.state.samus_y
    sp = _u16(ram, 0x0A68)
    dist = math.hypot(dx - sx, dy - sy)
    if sp > 0 and dist <= trigger_dist and session.state.pose not in SPARK_POSES:
        if session.state.pose in (9, 10, 11, 12):
            hold(session, 1, reason="draygon_bs_brake")
        else:
            hold(session, 1, "A", reason="draygon_bs_windup")
        return True
    if sp > 0 and session.state.pose in SPARK_POSES:
        hold(session, 1, reason="draygon_bs_hold_windup")
        return True
    hold(session, 1, *(("RIGHT" if dx > sx else "LEFT",) if dist > 60 else ()), reason="draygon_bs_wait")
    return False


def _short_charge_floor_post_kill(session: ControllerSession, direction: str = "RIGHT") -> bool:
    """Short-charge on the empty arena floor after Draygon's HP hits 0."""
    env = session.env
    _unmorph_upright(session)
    for _ in range(120):
        st = session.state
        if st.samus_y == DRAYGON_FLOOR_Y and st.vertical_direction == 0:
            break
        hold(session, 1, *(("LEFT", "B") if st.samus_x > 406 else (("RIGHT", "B") if st.samus_x < 78 else ())),
             reason="draygon_exit_land")
    target_x = 215 if direction == "RIGHT" else 265
    for _ in range(120):
        if (direction == "RIGHT" and session.state.samus_x <= target_x) or (
            direction == "LEFT" and session.state.samus_x >= target_x
        ):
            break
        hold(session, 1, "LEFT" if direction == "RIGHT" else "RIGHT", "B", reason="draygon_exit_runway")
    _brake_and_face(session, direction, max_wait=24)
    for btns in short_charge_plan(stutter=True, direction=direction, store_on_last=True):
        hold(session, 1, *btns, reason="draygon_exit_short_charge")
    timer = _u16(env.get_ram(), 0x0A68)
    hold(session, 4, "UP", reason="draygon_exit_store_stand")
    return timer > 0 and _u16(env.get_ram(), 0x0A68) > 0


def _launch_vertical_spark_to_top_right(session: ControllerSession) -> bool:
    """Position strictly left of the x=400 overhang, vertical spark UP, land on y=139 ledge."""
    env = session.env
    for _ in range(140):
        sx = session.state.samus_x
        if 340 <= sx <= 362:
            break
        hold(session, 1, "RIGHT" if sx < 340 else "LEFT", reason="draygon_vspark_pos")
    _brake_and_face(session, "RIGHT", max_wait=16)
    if session.state.samus_x >= TOP_RIGHT_OVERHANG_X - 10:
        for _ in range(60):
            if session.state.samus_x <= 372:
                break
            hold(session, 1, "LEFT", reason="draygon_vspark_backup")
        _brake_and_face(session, "RIGHT", max_wait=12)
    if _u16(env.get_ram(), 0x0A68) == 0:
        return False
    hold(session, 2, "A", reason="draygon_vspark_trigger")
    for _ in range(25):
        if session.state.pose in (203, 204):
            break
        hold(session, 1, "UP", reason="draygon_vspark_up")
    for _ in range(120):
        if session.state.pose not in SPARK_POSES:
            break
        hold(session, 1, reason="draygon_vspark_cruise")
    for _ in range(140):
        st = session.state
        if st.samus_x >= 445 and st.samus_y == TOP_RIGHT_LEDGE_Y and st.vertical_direction == 0:
            return True
        hold(session, 1, "RIGHT", reason="draygon_vspark_drift_ledge")
    return session.state.samus_x >= 400 and session.state.samus_y <= 155


def _climb_to_top_right_walljump(session: ControllerSession, *, allow_beam: bool = True) -> bool:
    """Zero-HP Hi-Jump single wall-kick climb onto the top-right ledge (0xD78F door)."""
    _unmorph_upright(session)
    for _ in range(90):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason="draygon_wj_land")
    for takeoff_x in (322, 316, 328):
        for _ in range(140):
            if session.state.samus_x <= 205 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason="draygon_wj_setup")
        _brake_and_face(session, "RIGHT")
        for _ in range(60):
            if session.state.samus_x >= takeoff_x:
                break
            hold(session, 1, "RIGHT", "B", reason="draygon_wj_runup")
        # Full-speed Hi-Jump spin: clear overhang corner (x<=385 while y>245), then meet wall at x~395, y~221.
        hold(session, 2, "RIGHT", "B", "A", reason="draygon_wj_takeoff")
        kicked = False
        for _ in range(65):
            st = session.state
            if st.vertical_direction == 0 and st.samus_y > 200:
                break
            if st.samus_x >= 392 and 175 <= st.samus_y <= 232 and st.movement_type == 3:
                hold(session, 2, "LEFT", reason="draygon_wj_pre")
                hold(session, 4, "LEFT", "A", reason="draygon_wj_kick")
                kicked = True
                break
            if st.samus_y > 265 and st.samus_x > 378:
                hold(session, 1, "LEFT", "A", reason="draygon_wj_clear_lip")
            elif st.samus_y <= 290 and st.samus_x < 394:
                hold(session, 1, "RIGHT", "A", reason="draygon_wj_to_wall")
            else:
                hold(session, 1, "A", reason="draygon_wj_rise")
        if kicked:
            for _ in range(50):
                st = session.state
                if st.samus_x >= 405 and st.samus_y <= 155 and st.vertical_direction == 0:
                    return True
                if st.vertical_direction == 0 and st.samus_y > 200:
                    break
                if st.vertical_direction == 1 and st.samus_y > 142:
                    hold(session, 1, "RIGHT", "A", reason="draygon_wj_arc")
                else:
                    hold(session, 1, "RIGHT", reason="draygon_wj_land_ledge")
        if session.state.samus_x >= 400 and session.state.samus_y <= 155:
            return True
    if not allow_beam:
        return False
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    for _ in range(140):
        if session.state.samus_x <= 225 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason="draygon_wj_beam_setup")
    _brake_and_face(session, "RIGHT")
    for _ in range(24):
        if session.state.samus_x >= 256:
            break
        hold(session, 1, "RIGHT", "B", reason="draygon_wj_beam_runup")
    st = session.state
    spec = BeamSpec(
        room=ROOM_DRAYGON,
        guide=((st.samus_x, st.samus_y), (329, 272), (387, 224), (387, 175), (409, 139), (448, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
        goal_x=(410, 475), goal_y=(115, 155), goal_grounded=True,
        chunk=3, width=220, per_cell=35, tube=120.0, max_frames=240,
        max_drop=80, miss_cost=25.0, footing_quota=0.25, no_damage=True, smooth=True,
    )
    play_beam(session, spec, label="draygon_wj_climb")
    return session.state.samus_x >= 400 and session.state.samus_y <= 155


def _climb_to_top_right_bluesuit(session: ControllerSession) -> bool:
    """Zero-B L-pump walk + Hi-Jump mid-air morph bomb-catch + IBJ onto top-right ledge, preserving Blue Suit."""
    env = session.env
    _select_item(session, 0)
    # 1. Immediately steer RIGHT and L-pump walk upright to x=376..382 (~132f vs ~260f morph-rolling, keeping Blue Suit!).
    if session.state.pose in _MORPH_POSES or session.state.pose in _CROUCH_POSES:
        _fast_stand_now(session)
    for f_w in range(215):
        st = session.state
        if st.health <= 0 or st.game_state != 8:
            return False
        if st.vertical_direction == 0 and 372 <= st.samus_x <= 384 and st.samus_y >= 440:
            break
        if st.samus_x < 378:
            hold(session, 1, "RIGHT", *(("L",) if f_w % 2 == 0 and st.vertical_direction == 0 else ()), reason="draygon_bs_walk")
        else:
            hold(session, 1, "LEFT", *(("L",) if f_w % 2 == 0 and st.vertical_direction == 0 else ()), reason="draygon_bs_walk")
    for _ in range(24):
        ram = env.get_ram()
        if _u16(ram, 0x0B42) == 0 and _u16(ram, 0x0B44) == 0 and _u16(ram, 0x0B46) == 0 and _u16(ram, 0x0B48) == 0:
            break
        hold(session, 1, reason="draygon_bs_brake")
    # If Wave SBA orbs are still orbiting after a 2-spark kill ($0CCC==2 blocks Morph Bombs), wait for them to clear.
    for _ in range(360):
        if _u16(env.get_ram(), 0x0CCC) == 0 or session.state.health <= 0 or not has_blue_suit(env):
            break
        hold(session, 1, reason="draygon_bs_sba_clear")
    if not has_blue_suit(env):
        return False

    def _active_bombs() -> list[int]:
        ram = env.get_ram()
        return [
            _u16(ram, 0x0C7C + 2 * i)
            for i in range(5, 10)
            if (_u16(ram, 0x0C18 + 2 * i) & 0x0F00) == 0x0500 and _u16(ram, 0x0C7C + 2 * i) > 0
        ]

    # 2a. Zero-B Hi-Jump mid-air morph bomb-catch skips ~157px (443->286) in ~100f (~260f faster than floor IBJ!).
    if (_u16(env.get_ram(), 0x09A2) & 0x0100) and session.state.vertical_direction == 0:
        t_j = 0
        for _ in range(10):
            hold(session, 1, "A", reason="draygon_bs_hj")
            t_j += 1
        for m in range(8):
            if session.state.pose in _MORPH_POSES:
                break
            hold(session, 1, *(("DOWN", "A") if m % 2 == 0 else ("A",)), reason="draygon_bs_hj_morph")
            t_j += 1
        while t_j < 31:
            hold(session, 1, "A", reason="draygon_bs_hj_rise")
            t_j += 1
        bt0 = _active_bombs()
        for _ in range(4):
            hold(session, 1, "A", "X", reason="draygon_bs_hj_bomb")
            t_j += 1
            if len(_active_bombs()) > len(bt0):
                break
        while session.state.vertical_direction == 1 and t_j < 70:
            hold(session, 1, "A", reason="draygon_bs_hj_apex")
            t_j += 1
    for _ in range(12):
        if session.state.pose in _MORPH_POSES:
            break
        hold(session, 2, "DOWN", reason="draygon_bs_morph")
        if session.state.pose in _MORPH_POSES:
            break
        hold(session, 2, reason="draygon_bs_morph")
    if not has_blue_suit(env):
        return False

    # 2b. Lag-proof RAM-timer IBJ (bomb timer thresh=34) straight up to y<=158 at x~380.

    def _drop_bomb() -> None:
        bt0 = _active_bombs()
        for _ in range(4):
            hold(session, 1, "X", reason="draygon_bs_ibj")
            bt1 = _active_bombs()
            if len(bt1) > len(bt0) or (bt1 and max(bt1) > 54):
                break
        hold(session, 1, reason="draygon_bs_ibj_r")

    for _ in range(720):
        if session.state.samus_y <= 158:
            break
        if session.state.health <= 0 or not has_blue_suit(env):
            return False
        bt = _active_bombs()
        if (not bt) or (len(bt) < 3 and max(bt) <= 34):
            _drop_bomb()
        else:
            hold(session, 1, reason="draygon_bs_ibj_w")
    if session.state.samus_y > 165:
        return False

    # 3. Roll right onto ledge (x>=406) and unmorph cleanly without pressing B; L-pump walk to door & shoot early if unlocked!
    for k in range(95):
        st = session.state
        if st.samus_x >= 468 and st.samus_y <= 145 and st.pose not in _MORPH_POSES and st.pose not in _CROUCH_POSES:
            return has_blue_suit(env)
        if st.samus_x < 406:
            hold(session, 1, "RIGHT", reason="draygon_bs_ledge")
        elif st.pose in _MORPH_POSES or st.pose in _CROUCH_POSES:
            hold(session, 1, "UP", reason="draygon_bs_unmorph")
            if session.state.pose in _MORPH_POSES or session.state.pose in _CROUCH_POSES:
                hold(session, 1, "RIGHT", reason="draygon_bs_unmorph")
        else:
            shoot = _draygon_defeated(env) and (k % 5 == 0)
            hold(session, 1, "RIGHT", *(("X",) if shoot else ("L",) if k % 2 == 0 else ()), reason="draygon_bs_ledge")
    return session.state.samus_x >= 400 and session.state.samus_y <= 145 and st.pose not in _MORPH_POSES and has_blue_suit(env)


def exit_draygon_to_precious(
    session: ControllerSession,
    *,
    spark_min_hp: int = 58,
    allow_beam: bool = True,
) -> tuple[int, str, int]:
    """Climb to the top-right door during Draygon's death wait and settle in 0xD78F."""
    env = session.env
    min_health = session.state.health
    exit_method = "none"
    on_ledge = session.state.samus_x >= 400 and session.state.samus_y <= 155
    if on_ledge:
        exit_method = "already_on_ledge"
    else:
        if has_blue_suit(env) and _climb_to_top_right_bluesuit(session):
            on_ledge, exit_method = True, "bluesuit_ibj"
        if not on_ledge and _climb_to_top_right_walljump(session, allow_beam=False):
            on_ledge, exit_method = True, "walljump_fast"
        if not on_ledge and session.state.health >= spark_min_hp:
            if _u16(env.get_ram(), 0x0A68) > 45 or _short_charge_floor_post_kill(session, "RIGHT"):
                if _launch_vertical_spark_to_top_right(session):
                    on_ledge, exit_method = True, "vertical_shinespark"
        if not on_ledge and allow_beam and _climb_to_top_right_walljump(session, allow_beam=True):
            on_ledge, exit_method = True, "walljump_beam"
    min_health = min(min_health, session.state.health)
    if not on_ledge and (session.state.health <= 0 or session.state.game_state != 8):
        raise RuntimeError(f"draygon died before reaching top-right ledge: {session.state}")
    if not on_ledge:
        raise RuntimeError(f"draygon failed to reach top-right ledge (x>=400, y<=155): {session.state}")

    _select_item(session, 0)
    _fast_stand(session)
    boss_bit_frame: int | None = None
    for wait_k in range(1000):
        min_health = min(min_health, session.state.health)
        if session.state.health <= 0:
            raise RuntimeError(f"draygon died during death wait at frame {session.frame}")
        if _draygon_defeated(env):
            boss_bit_frame = session.frame
            break
        if has_blue_suit(env):
            ram = env.get_ram()
            ai, dy, sx = _u16(ram, 0x0FA8), _s16(ram, 0x0F7E), session.state.samus_x
            if ai == 0x92AB and dy >= 560:
                sh = wait_k % 4 == 0
                hold(session, 1, "RIGHT", *(("X",) if sh else ("L",) if wait_k % 2 == 1 else ()), reason="draygon_pre_shoot_bs")
            elif sx < 475 or session.state.facing != 8:
                hold(session, 1, "RIGHT", *(("L",) if wait_k % 2 == 0 else ()), reason="draygon_ledge_wait")
            else:
                hold(session, 1, reason="draygon_ledge_wait")
        else:
            ram = env.get_ram()
            ai, dy, sx = _u16(ram, 0x0FA8), _s16(ram, 0x0F7E), session.state.samus_x
            if ai == 0x92AB and dy >= 568:
                hold(session, 1, "RIGHT", "B", reason="draygon_pre_run")
            elif sx < 444:
                hold(session, 1, "RIGHT", "B", reason="draygon_ledge_pos")
            elif sx > 450:
                hold(session, 1, "LEFT", reason="draygon_ledge_pos")
            elif session.state.facing != 8:
                hold(session, 1, "RIGHT", reason="draygon_ledge_face")
            else:
                hold(session, 1, reason="draygon_ledge_wait")
    if boss_bit_frame is None:
        raise RuntimeError("draygon: $7E:D82C bit 0 did not set after Draygon defeat")

    for k in range(360):
        min_health, st = min(min_health, session.state.health), session.state
        if st.room_id == ROOM_PRECIOUS and st.game_state == 8 and not st.door_transition:
            return boss_bit_frame, exit_method, min_health
        if st.room_id == ROOM_PRECIOUS:
            hold(session, 1, reason="draygon_precious_settle")
        elif has_blue_suit(env):
            sh = k % 4 == 0
            hold(session, 1, "RIGHT", *(("X",) if sh else ("L",) if k % 2 == 1 else ()), reason="draygon_precious_door_bs")
        else:
            btns = ("RIGHT", "B", "X") if k in (0, 1, 5, 6, 12, 13, 19, 20) else ("RIGHT", "B")
            hold(session, 1, *btns, reason="draygon_precious_door")
    raise TimeoutError(f"draygon failed to settle in 0xD78F: {session.state}")


def _run_draygon_intro_to_staging(
    session: ControllerSession, config: DraygonCleanConfig, *, stage_fa4: int = 1345, stage_x: int = 400,
) -> int:
    """Clear intro turrets, run to right side facing left, and wait until ``stage_fa4``."""
    env, min_health = session.env, session.state.health
    _clear_intro_turrets(
        session, break_br=config.break_br_turret,
        min_missiles_keep=config.min_exit_missiles, keep_supers=config.keep_supers,
    )
    while session.state.samus_x < stage_x and _u16(env.get_ram(), 0x0FA4) < 1470:
        if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=60) and session.state.vertical_direction == 0:
            hold(session, 12, "RIGHT", "B", "A", reason="draygon_intro_right_hop")
        else:
            hold(session, 1, "RIGHT", "B", reason="draygon_intro_right_run")
        min_health = min(min_health, session.state.health)
    _brake_and_face(session, "RIGHT" if stage_x < 360 else "LEFT")
    while _u16(env.get_ram(), 0x0FA4) < stage_fa4 and _u16(env.get_ram(), 0x0FA8) in INTRO_AI_FUNCS:
        if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=70) and session.state.vertical_direction == 0:
            _guard_turret_shot(session, ("A",), 12, "draygon_intro_spark_dodge")
        else:
            _guard_turret_shot(session, (), 1, "draygon_intro_spark_wait")
        min_health = min(min_health, session.state.health)
    return min_health


def play_draygon_clean_fight_and_exit(
    session: ControllerSession, *, config: DraygonCleanConfig = DraygonCleanConfig(),
) -> DraygonCleanResult:
    """Unified restore-free reactive Draygon shinespark fight + Space Jump / Precious exit."""
    if session.state.room_id != ROOM_DRAYGON:
        raise RuntimeError(f"draygon_clean expected room 0x{ROOM_DRAYGON:04X}, got 0x{session.state.room_id:04X}")
    env, start_frame, min_health = session.env, session.frame, session.state.health
    blue_suit_acquired = False
    if not config.skip_intro:
        stage_target = config.intro_sba_fa4 if (config.intro_sba_fa4 > 0 and _u16(env.get_ram(), 0x09A6) == 0x1001 and session.state.power_bombs >= 1) else (config.intro_spark_frame + 16)
        min_health = min(min_health, _run_draygon_intro_to_staging(session, config, stage_fa4=stage_target))
    if config.intro_sba_fa4 > 0 and _u16(env.get_ram(), 0x09A6) == 0x1001 and session.state.power_bombs >= 1:
        if config.intro_sba_x > 0 and abs(session.state.samus_x - config.intro_sba_x) > 4:
            for _ in range(120):
                sx = session.state.samus_x
                mx = session.state.momentum_x
                if abs(sx - config.intro_sba_x) <= 2 and mx == 0:
                    break
                d = "RIGHT" if sx < config.intro_sba_x else "LEFT"
                if _turret_shot_near(env.get_ram(), sx, session.state.samus_y, dist=60) and session.state.vertical_direction == 0:
                    hold(session, 12, d, "B", "A", reason="draygon_intro_sba_pos")
                elif abs(sx - config.intro_sba_x) <= 10 and mx > 0:
                    hold(session, 1, reason="draygon_intro_sba_pos")
                else:
                    hold(session, 1, d, *(("B",) if abs(sx - config.intro_sba_x) > 35 else ()), reason="draygon_intro_sba_pos")
                min_health = min(min_health, session.state.health)
            _brake_and_face(session, "RIGHT", max_wait=16)
        while _u16(env.get_ram(), 0x0FA4) < config.intro_sba_fa4 and _u16(env.get_ram(), 0x0FA8) in INTRO_AI_FUNCS:
            if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=70) and session.state.vertical_direction == 0:
                _guard_turret_shot(session, ("A",), 12, "draygon_intro_sba_dodge")
            else:
                _guard_turret_shot(session, (), 1, "draygon_intro_sba_wait")
            min_health = min(min_health, session.state.health)
        _fire_wave_sba(session)
        if config.intro_sba_x > 0:
            for _ in range(100):
                if session.state.samus_x <= 220:
                    break
                hold(session, 1, "LEFT", "B", reason="draygon_intro_sba_runway")
                min_health = min(min_health, session.state.health)
            _brake_and_face(session, "RIGHT", max_wait=20)
            while _u16(env.get_ram(), 0x0FA4) < config.intro_spark_frame and _u16(env.get_ram(), 0x0FA8) in INTRO_AI_FUNCS:
                if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=70) and session.state.vertical_direction == 0:
                    _guard_turret_shot(session, ("A",), 12, "draygon_intro_spark_dodge")
                else:
                    _guard_turret_shot(session, (), 1, "draygon_intro_spark_wait")
                min_health = min(min_health, session.state.health)
            _do_short_charge(session, "RIGHT")
    if (config.skip_intro or config.intro_sba_fa4 > 0) and config.intro_sba_x == 0:
        while _u16(env.get_ram(), 0x0FA4) < (config.intro_spark_frame + 16) and _u16(env.get_ram(), 0x0FA8) in INTRO_AI_FUNCS:
            if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=70) and session.state.vertical_direction == 0:
                _guard_turret_shot(session, ("A",), 12, "draygon_intro_spark_dodge")
            else:
                _guard_turret_shot(session, (), 1, "draygon_intro_spark_wait")
            min_health = min(min_health, session.state.health)

    spark_damages: list[int] = []
    mid_sba_done = False
    tick, kill_frame = 0, None
    while (session.frame - start_frame) < config.max_fight_frames and session.state.health > 0:
        tick += 1
        min_health = min(min_health, session.state.health)
        ram = env.get_ram()
        if has_blue_suit(env):
            blue_suit_acquired = True
        bhp, ai = _u16(ram, 0x0F8C), _u16(ram, 0x0FA8)
        phase, dx, dy, sx = classify_draygon_phase(ai), _s16(ram, 0x0F7A), _s16(ram, 0x0F7E), session.state.samus_x
        if bhp == 0 or _draygon_defeated(env):
            kill_frame = session.frame
            break
        if phase == "grab" or session.state.pose in _GRAB_ALL_POSES:
            _handle_grab(session)
            if has_blue_suit(env):
                blue_suit_acquired = True
            continue
        if config.seek_bluesuit and not blue_suit_acquired and phase == "chase" and _u16(ram, 0x0A68) > 0:
            _try_bluesuit_grab_step(session, trigger_dist=config.bluesuit_trigger_dist)
            continue
        if session.state.missiles < config.min_exit_missiles and bhp <= 2100:
            _charge_beam_fallback_step(session, tick, hold_kill=True)
            continue
        low_hp = session.state.health <= (52 if bhp <= 2000 else config.low_hp_fallback)
        low_boss_finish = (
            config.finish_hp_threshold > 0
            and len(spark_damages) >= 2
            and bhp <= config.finish_hp_threshold
            and _u16(ram, 0x0A68) == 0
        )
        if low_hp or low_boss_finish:
            _charge_beam_fallback_step(session, tick, hold_kill=False)
            continue
        if phase in ("swoop_lr_asc", "swoop_rl_asc", "swoop_rl_desc", "goop_r", "goop_l"):
            if (
                config.mid_sba and not mid_sba_done and len(spark_damages) == 1
                and bhp > 2250 and session.state.power_bombs >= 1
                and _u16(ram, 0x09A6) == 0x1001 and _u16(ram, 0x0CCC) == 0
                and session.state.samus_y == DRAYGON_FLOOR_Y and session.state.vertical_direction == 0
                and not _goop_near(ram, sx, DRAYGON_FLOOR_Y, 44, 50)
            ):
                mid_sba_done = True
                _fire_wave_sba(session)
                continue
        if phase in ("goop_l", "goop_r", "chase"):
            _fast_stand(session)
            sp_now = _u16(ram, 0x0A68)
            near_g = _goop_near(ram, sx, DRAYGON_FLOOR_Y, 30, 34)
            need_bs_charge = (
                config.seek_bluesuit and not blue_suit_acquired
                and phase in ("goop_l", "goop_r") and sp_now < 80 and not near_g
            )
            min_sep = 80 if (phase == "goop_r" and sx >= 280 and dx < sx) or (phase == "goop_l" and sx <= 200 and dx > sx) else 120
            if need_bs_charge:
                if not _do_short_charge(session, "RIGHT" if sx <= 240 else "LEFT"):
                    continue
            elif phase in ("goop_l", "goop_r") and not near_g and abs(dx - sx) >= min_sep:
                if has_blue_suit(env):
                    if not blue_suit_store_spark(session):
                        continue
                elif not _do_short_charge(
                    session, "RIGHT" if sx <= 240 else "LEFT",
                    fast_stand=(config.fast_stand_s3 and len(spark_damages) >= 2),
                ):
                    continue
            else:
                _pop_goop_step(session, tick, collect_drops=True)
                continue
        if phase == "goop_leave":
            if ai == 0x8DB2 and dy >= 380 and 0 <= (dx - sx) < 95:
                _morph_dodge_swoop(session)
                continue
            if ai == 0x8C33 and dy >= 380 and 0 <= (sx - dx) < 95:
                _morph_dodge_swoop(session)
                continue
            if _u16(env.get_ram(), 0x0A68) == 0 and not _goop_near(ram, sx, DRAYGON_FLOOR_Y, 30, 34):
                charge_dir = "LEFT" if sx >= 240 else "RIGHT"
                if has_blue_suit(env):
                    if not blue_suit_store_spark(session):
                        continue
                elif not _do_short_charge(session, charge_dir):
                    continue
        if phase in ("swoop_lr_desc", "swoop_rl_desc"):
            if dy >= 285 and abs(dx - sx) < 160:
                _morph_dodge_swoop(session)
            elif phase == "swoop_lr_desc" and sx < 240:
                hold(session, 1, "RIGHT", "B", reason="draygon_swoop_pos")
            elif phase == "swoop_rl_desc" and sx > 240:
                hold(session, 1, "LEFT", "B", reason="draygon_swoop_pos")
            else:
                hold(session, 1, reason="draygon_swoop_wait")
            continue
        if phase in ("swoop_lr_asc", "swoop_rl_asc"):
            if dy >= 300 and abs(dx - sx) < 110:
                _morph_dodge_swoop(session)
                continue
            if not (dy <= 345 and abs(dx - sx) >= 100 and not _goop_near(ram, sx, DRAYGON_FLOOR_Y, 30, 34)):
                hold(session, 1, reason="draygon_asc_wait")
                continue
        if 0 < _u16(env.get_ram(), 0x0A68) <= 28:
            hold(session, 1, reason="draygon_spark_expire")
            continue
        if _u16(env.get_ram(), 0x0A68) == 0:
            if _goop_near(env.get_ram(), sx, DRAYGON_FLOOR_Y, 30, 34):
                _pop_goop_step(session, tick, collect_drops=True)
                continue
            if has_blue_suit(env):
                if not blue_suit_store_spark(session):
                    continue
            elif not _do_short_charge(session, choose_short_charge_direction(phase, sx)):
                continue
        goop_tick, open_frames = 0, 0
        y_off, delay = config.spark_plan[len(spark_damages)] if len(spark_damages) < len(config.spark_plan) else (0, 0)
        for _ in range(170):
            min_health = min(min_health, session.state.health)
            ram = env.get_ram()
            if has_blue_suit(env):
                blue_suit_acquired = True
            if _u16(ram, 0x0F8C) == 0:
                break
            ai = _u16(ram, 0x0FA8)
            phase, timer = classify_draygon_phase(ai), _u16(ram, 0x0A68)
            if phase == "grab" or session.state.pose in _GRAB_ALL_POSES:
                _handle_grab(session)
                if has_blue_suit(env):
                    blue_suit_acquired = True
                break
            if config.seek_bluesuit and not blue_suit_acquired and phase == "chase" and timer > 0:
                _try_bluesuit_grab_step(session, trigger_dist=config.bluesuit_trigger_dist)
                continue
            if timer <= 28:
                break
            dx, dy, sx = _s16(ram, 0x0F7A), _s16(ram, 0x0F7E), session.state.samus_x
            if phase == "intro":
                hold(session, 1, *(("RIGHT", "B") if sx < 385 else ()), reason="draygon_armed_intro")
                continue
            goop_phase, near_goop = 0, False
            skip_goop_spark = config.seek_bluesuit and not blue_suit_acquired and phase in ("goop_r", "goop_l")
            if phase in ("goop_r", "goop_l", "goop_leave"):
                goop_phase = _u16(read_bank7e_wram(env), 0x781A)
                if not skip_goop_spark:
                    if phase == "goop_r" and dx < sx and (sx - dx) < 55 and sx < 395:
                        hold(session, 1, "RIGHT", "B", reason="draygon_armed_goop_pos")
                        continue
                    if phase == "goop_l" and dx > sx and (dx - sx) < 55 and sx > 85:
                        hold(session, 1, "LEFT", "B", reason="draygon_armed_goop_pos")
                        continue
                else:
                    if phase == "goop_r" and sx > 140 and dx > sx + 90 and not _goop_near(ram, sx, DRAYGON_FLOOR_Y, 40, 50):
                        hold(session, 1, "LEFT", "B", reason="draygon_armed_goop_pos")
                        continue
                    if phase == "goop_l" and sx < 340 and dx < sx - 90 and not _goop_near(ram, sx, DRAYGON_FLOOR_Y, 40, 50):
                        hold(session, 1, "RIGHT", "B", reason="draygon_armed_goop_pos")
                        continue
                near_goop = _goop_near(ram, sx, DRAYGON_FLOOR_Y - 10, 26, 30)
            window = None if skip_goop_spark else select_shinespark_window(
                phase, sx, dx, dy, timer, goop_phase, near_goop,
                swoop_target_y=config.swoop_target_y, max_goop_bx=config.max_goop_bx,
            )
            if window is not None and open_frames < delay:
                open_frames += 1
                hold(session, 1, reason="draygon_spark_hold")
                continue
            if window is not None:
                kill_bs = config.exit_room == ROOM_PRECIOUS and _u16(ram, 0x0F8C) <= (
                    3600 if _u16(ram, 0x0CCC) == 2 else 2550
                )
                pb_before = session.state.power_bombs
                want_pre_sba = (
                    config.fast_mid_sba and not mid_sba_done and len(spark_damages) == 0
                    and pb_before >= 1 and _u16(ram, 0x09A6) == 0x1001
                )
                spark_damages.append(_launch_horizontal_spark(
                    session, window[0], window[1] + y_off,
                    fast_stand=(config.fast_stand_s3 and len(spark_damages) >= 2),
                    blue_suit_kill=kill_bs,
                    precharge_sba=want_pre_sba,
                ))
                if want_pre_sba and session.state.power_bombs < pb_before:
                    mid_sba_done = True
                min_health = min(min_health, session.state.health)
                break
            if phase == "swoop_lr_desc" and sx < 375 and dx < sx - 80:
                hold(session, 1, "RIGHT", "B", reason="draygon_armed_pos")
                continue
            if phase == "swoop_rl_desc" and sx > 110 and dx > sx + 80:
                hold(session, 1, "LEFT", "B", reason="draygon_armed_pos")
                continue
            if phase in ("swoop_lr_desc", "swoop_rl_desc") and dy >= 300 and abs(dx - sx) < 135:
                _morph_dodge_swoop(session)
                break
            if phase in ("goop_r", "goop_l"):
                if config.seek_bluesuit and not blue_suit_acquired and timer < 80 and _count_goop_projs(ram) == 0:
                    break
                goop_tick += 1
                _pop_goop_step(session, goop_tick, collect_drops=True)
                continue
            if dy >= 305 and abs(dx - sx) < 125 and phase in ("swoop_lr_asc", "swoop_rl_asc"):
                _morph_dodge_swoop(session)
                break
            if ai in (SWOOP_LR_ASC_FUNCS | {0x8C33}) and sx > 115:
                hold(session, 1, "LEFT", "B", reason="draygon_armed_prepos")
            elif ai in (SWOOP_RL_ASC_FUNCS | {0x8DB2, 0x9154}) and sx < 375:
                hold(session, 1, "RIGHT", "B", reason="draygon_armed_prepos")
            elif phase == "swoop_lr_desc" and not config.fast_mid_sba and sx >= 320 and bool(_u16(ram, 0x0A1E) & 0x08):
                hold(session, 1, "LEFT", reason="draygon_armed_face")
            elif phase == "swoop_rl_desc" and sx <= 165 and not bool(_u16(ram, 0x0A1E) & 0x08):
                hold(session, 1, "RIGHT", reason="draygon_armed_face")
            else:
                hold(session, 1, reason="draygon_armed_wait")

    if session.state.health <= 0:
        raise RuntimeError(f"draygon_clean died at frame {session.frame} (boss_hp={_enemy0_hp(env)})")
    if kill_frame is None and _enemy0_hp(env) > 0 and not _draygon_defeated(env):
        raise TimeoutError(f"draygon_clean timed out at frame {session.frame} (boss_hp={_enemy0_hp(env)})")

    if config.exit_room == ROOM_PRECIOUS:
        boss_bit_frame, exit_method, exit_min_hp = exit_draygon_to_precious(
            session, spark_min_hp=config.exit_spark_min_hp, allow_beam=config.allow_beam_exit,
        )
        min_health = min(min_health, exit_min_hp)
        st = session.state
        return DraygonCleanResult(
            start_frame=start_frame, kill_frame=kill_frame, boss_bit_frame=boss_bit_frame,
            exit_frame=session.frame, sparks=len(spark_damages), spark_damages=tuple(spark_damages),
            final_health=st.health, min_health=min_health, missiles=st.missiles,
            supers=st.super_missiles, power_bombs=st.power_bombs, rollout_restores=0,
            blue_suit_acquired=blue_suit_acquired, exit_blue_suit=has_blue_suit(env), exit_method=exit_method,
        )

    boss_bit_frame = None
    for _ in range(1000):
        min_health = min(min_health, session.state.health)
        if session.state.health <= 0:
            raise RuntimeError(f"draygon_clean died during death wait at frame {session.frame}")
        if _draygon_defeated(env):
            boss_bit_frame = session.frame; break
        if _turret_shot_near(env.get_ram(), session.state.samus_x, session.state.samus_y, dist=65) and session.state.vertical_direction == 0:
            hold(session, 14, "LEFT", "B", "A", reason="draygon_death_dodge")
        else:
            hold(session, 1, *(("LEFT", "B") if (session.state.samus_y == DRAYGON_FLOOR_Y and session.state.samus_x > 115) else ()), reason="draygon_death_wait")
    if boss_bit_frame is None:
        raise RuntimeError("draygon_clean: $7E:D82C bit 0 did not set after Draygon defeat")
    _select_item(session, 0); _unmorph_upright(session)
    for k in range(450):
        min_health, st = min(min_health, session.state.health), session.state
        if st.room_id == ROOM_SPACE_JUMP and st.game_state == 8 and not st.door_transition:
            return DraygonCleanResult(
                start_frame=start_frame, kill_frame=kill_frame, boss_bit_frame=boss_bit_frame,
                exit_frame=session.frame, sparks=len(spark_damages), spark_damages=tuple(spark_damages),
                final_health=st.health, min_health=min_health, missiles=st.missiles,
                supers=st.super_missiles, power_bombs=st.power_bombs, rollout_restores=0,
                blue_suit_acquired=blue_suit_acquired, exit_blue_suit=has_blue_suit(env), exit_method="left_door",
            )
        if st.room_id == ROOM_SPACE_JUMP:
            hold(session, 1, reason="draygon_exit_settle")
        elif st.samus_x > 115 and st.samus_y >= 412:
            hold(session, 1, "LEFT", "B", reason="draygon_exit_run")
        elif st.samus_y > 412:
            if st.samus_x < 92:
                hold(session, 12, "RIGHT", "B", reason="draygon_exit_runup")
            hold(session, 22, "LEFT", "B", "A", reason="draygon_exit_ledge_jump")
            hold(session, 10, "LEFT", reason="draygon_exit_ledge_land")
        else:
            hold(session, 1, "LEFT", "X" if k % 6 == 0 else "B", reason="draygon_exit_door")
    raise TimeoutError(f"draygon_clean failed to settle in 0xD9AA: {session.state}")


# Spark plans raced per spark, in order: (aim offsets, window holds). The first
# spark sets Draygon's whole later cycle, so it gets the wide grid.
_PLAN_GRIDS = (
    (tuple(range(-24, 25, 8)), tuple(range(0, 30, 3))),
    (tuple(range(-16, 17, 4)), (0, 2, 4, 7, 11, 16)),
    (tuple(range(-16, 17, 4)), (0, 2, 4, 7, 11, 16)),
)


def _plan_trial(session: ControllerSession, config: DraygonCleanConfig) -> None:
    """Race trial: the whole fight and exit; leaving short of resource floors is a miss."""
    res = play_draygon_clean_fight_and_exit(session, config=replace(config, allow_beam_exit=False))
    if (
        res.final_health < config.min_exit_hp
        or res.missiles < config.min_exit_missiles
        or res.supers < max(config.keep_supers, config.min_exit_supers)
    ):
        raise RuntimeError(f"draygon plan left E={res.final_health} M={res.missiles} S={res.supers}")


def race_draygon_plan(session: ControllerSession, base: DraygonCleanConfig) -> DraygonCleanConfig:
    """Race spark plans from the live entry, one spark at a time, and return the fastest."""
    best, best_frames = base, None
    dest = "Precious Room" if base.exit_room == ROOM_PRECIOUS else "Space Jump Room"
    for k, (ys, ds) in enumerate(_PLAN_GRIDS):
        if k == 0 and base.exit_room == ROOM_PRECIOUS and session.state.missiles < 5:
            jobs = [
                replace(best, intro_spark_frame=isf, spark_plan=((y, d),))
                for isf in (1365, 1395) for y in ys for d in ds
            ]
        else:
            jobs = [replace(best, spark_plan=best.spark_plan + ((y, d),)) for y in ys for d in ds]
        try:
            cfg, frames, cleared = race(session, _plan_trial, jobs, label=f"draygon_spark{k + 1}")
        except (RuntimeError, TimeoutError):
            if k == 0 and best.min_exit_hp > 15:
                relaxed = [replace(j, min_exit_hp=15) for j in jobs]
                try:
                    cfg, frames, cleared = race(session, _plan_trial, relaxed, label=f"draygon_spark{k + 1}_lowhp")
                except (RuntimeError, TimeoutError):
                    # Every plan dies from some entries (PRKD v3 r163: E=257, no Missiles, the
                    # sparks drain her before the kill). Widen what the race may vary: when the
                    # intro spark goes, how deep the swoop is, and how early the beam finishes.
                    wide = [
                        replace(best, min_exit_hp=15, intro_spark_frame=isf, swoop_target_y=sy,
                                finish_hp_threshold=fh, spark_plan=((y, d),))
                        for isf in range(1335, 1440, 10) for sy in (308, 345)
                        for fh in (best.finish_hp_threshold, 1800) for y in (-16, 0, 16) for d in (0, 9, 21)
                    ]
                    cfg, frames, cleared = race(session, _plan_trial, wide, label=f"draygon_spark{k + 1}_wide")
            else:
                break
        if best_frames is not None and frames >= best_frames:
            break
        best, best_frames = cfg, frames
        y, d = cfg.spark_plan[-1]
        print(f"[draygon_clean] spark {k + 1}: {cleared}/{len(jobs)} plans clear; "
              f"holds the window {d}f, aims {y:+d}px (raced -> {dest}) -> {frames}f", flush=True)
    return replace(best, allow_beam_exit=True)


def _post_intro_eval_worker(env: object, config: DraygonCleanConfig) -> tuple[int, int, int, int, int, int] | None:
    """Worker for ``race_map``: run post-intro Draygon fight, return ``(score, frames, dmg1, hp, s, bs)`` or None."""
    from super_metroid.routes.skills.race import RolloutSession

    sess = RolloutSession(env)
    try:
        res = play_draygon_clean_fight_and_exit(sess, config=replace(config, allow_beam_exit=False))
    except (RuntimeError, TimeoutError):
        return None
    if (
        res.final_health < config.min_exit_hp
        or res.missiles < config.min_exit_missiles
        or res.supers < max(config.keep_supers, config.min_exit_supers)
    ):
        return None
    dmg1 = res.spark_damages[0] if res.spark_damages else 0
    bs = 1 if res.exit_blue_suit else 0
    # Blue Suit saves ~372f in R165-166 Colosseum when E>=152 (full spark to door); below E=152 the
    # horizontal spark runs dry mid-room (E=118 stopped at x=429, +372f in v13p3), so grant no BS bonus.
    # E>=183 preserves E>=88 for R172 430f Everest hspark (-210f); E>=202 allows immediate spark (-40f more).
    bonus = 0
    if bs:
        if res.final_health >= 248:
            # R165 (-115) -> E>=133 -> R166 skip Mochtroid + R172 crab hspark (-65E -> E>=68) + R173 0 farm!
            bonus += 960
        elif res.final_health >= 210:
            # R165 (-115) -> E>=95 -> R166 skip Mochtroid (-34f) + R169 spark (-235f) + R172 crab hspark (-107f)!
            bonus += 900
        elif res.final_health >= 183 and (res.supers < 3 or res.final_health <= 202):
            # R165 (-115) -> E=68..94 -> R166 Mochtroid (+20E -> 88..114) -> R169 spark + R172 crab hspark.
            bonus += 890
        elif res.supers >= 3 and 163 <= res.final_health <= 182:
            # R165 (-115) -> E=48..67 -> R166 Mochtroid (+20E -> 68..87 < 88) -> R173 0 farm.
            bonus += 855
        elif res.final_health >= 203:
            # Dead zone 203..209 when S>=3: R165=88..94 skips Mochtroid, then fails R172 crab hspark!
            bonus += 720
        elif res.final_health >= 152:
            bonus += 660
    bonus += min(res.supers, 4) * 60 + (220 if res.supers >= 3 else 0)
    return (sess.frame - bonus, sess.frame, dmg1, res.final_health, res.supers, bs)


def _race_post_intro_fast(
    session: ControllerSession,
    base: DraygonCleanConfig,
    *,
    return_all: bool = False,
) -> Any:
    """3-stage fast post-intro race on fastcore: Spark 1 -> Spark 2 -> Spark 3 (optimizing R163 + Blue Suit Colosseum)."""
    from super_metroid.routes.skills.race import race_map

    all_hits: list[tuple[int, int, int, int, int, int, DraygonCleanConfig]] = []

    def _run_batch(jobs: list[DraygonCleanConfig]) -> list[tuple[int, int, int, int, int, int, DraygonCleanConfig]]:
        outs = race_map(session, _post_intro_eval_worker, jobs)
        hits = [(o[0], o[1], o[2], o[3], o[4], o[5], cfg) for cfg, o in zip(jobs, outs) if o is not None]
        hits.sort(key=lambda x: x[0])
        all_hits.extend(hits)
        return hits

    # Stage 1: Spark 1 (intro_spark_frame, y1, d1) + early goop Spark 2 window (max_goop_bx).
    # Allow min_exit_hp=45 in Stage 1 seeding so immediate-goop_r 2100-dmg openers reach Stage 2 refinement!
    s1_hp_seed = min(base.min_exit_hp, 45)
    s1_jobs = [
        replace(
            base, skip_intro=True, max_fight_frames=2150, min_exit_hp=s1_hp_seed,
            intro_spark_frame=isf, max_goop_bx=bx, spark_plan=((y1, d1),),
        )
        for isf in (1340, 1348, 1356)
        for y1 in (-4, 0, 2, 5)
        for d1 in (0, 4)
        for bx in (425, 442, 458)
    ]
    if _u16(session.env.get_ram(), 0x09A6) == 0x1001 and session.state.power_bombs >= 1:
        for sba_f in (1190, 1210, 1230, 1255):
            for msba in ((False, True) if session.state.power_bombs >= 2 else (False,)):
                for isf in (1356, 1370):
                    for y1, d1 in ((-4, 0), (4, 12), (10, 14)):
                        s1_jobs.append(replace(
                            base, skip_intro=True, max_fight_frames=2150, min_exit_hp=s1_hp_seed,
                            intro_sba_fa4=sba_f, mid_sba=msba, intro_spark_frame=isf,
                            max_goop_bx=458, spark_plan=((y1, d1),),
                        ))
        if session.state.power_bombs >= 2 and not turrets_intact(session.env.get_ram())["BR"]:
            # 2-swoop 2-PB Wave SBA + fast-precharged SBA2 Blue-Suit kill (~2,909f, -255f vs 3-spark!).
            for sba_f in (1162, 1166, 1170, 1174):
                for y1 in (-8, -4):
                    for d1 in (0, 2):
                        for y2 in (-24, -18, -12, -6):
                            for d2 in (8, 12, 16, 20):
                                s1_jobs.append(replace(
                                    base, skip_intro=True, max_fight_frames=1960, min_exit_hp=s1_hp_seed,
                                    intro_sba_x=338, intro_sba_fa4=sba_f, intro_spark_frame=1340,
                                    mid_sba=True, fast_mid_sba=True, max_goop_bx=458,
                                    spark_plan=((y1, d1), (y2, d2)),
                                ))
    s1_hits = _run_batch(s1_jobs)
    if not s1_hits:
        wide_jobs = [
            replace(
                base, skip_intro=True, max_fight_frames=4600,
                min_exit_hp=min(base.min_exit_hp, 20),
                intro_spark_frame=isf, swoop_target_y=sy,
                finish_hp_threshold=fh, max_goop_bx=425, spark_plan=((y1, d1),),
            )
            for isf in (1344, 1364, 1384, 1404)
            for sy in (308, 340)
            for fh in (base.finish_hp_threshold, 1800)
            for y1 in (-12, 0, 12)
            for d1 in (0, 8, 16)
        ]
        s1_hits = _run_batch(wide_jobs)
    if not s1_hits:
        fb = replace(base, skip_intro=True, allow_beam_exit=True)
        return (fb, all_hits) if return_all else fb

    # Prefer a Stage 1 hit meeting base.min_exit_hp as baseline; otherwise take fastest overall.
    full_s1 = [h for h in s1_hits if h[3] >= base.min_exit_hp]
    best_sc, best_f, _, best_e, best_s, best_bs, best_cfg = full_s1[0] if full_s1 else s1_hits[0]
    print(f"[draygon_fast] stage1: {len(s1_hits)}/{len(s1_jobs)} clear, best post={best_f}f E={best_e} S={best_s} bs={best_bs}", flush=True)
    if best_cfg.fast_mid_sba and best_bs == 1 and best_e >= base.min_exit_hp and len(best_cfg.spark_plan) == 2:
        # Fine-tune Spark 2 (y2, d2) around the 2-swoop Blue-Suit winner and skip Stage 3!
        y1_w, d1_w = best_cfg.spark_plan[0]
        y2_w, d2_w = best_cfg.spark_plan[1]
        fine_jobs = [
            replace(best_cfg, max_fight_frames=best_f + 120, min_exit_hp=base.min_exit_hp,
                    spark_plan=((y1_w, d1_w), (y2_w + dy, max(0, d2_w + dd))))
            for dy in (-4, -2, 0, 2, 4)
            for dd in (-3, -2, -1, 0, 1, 2, 3)
        ]
        fine_hits = _run_batch(fine_jobs)
        if fine_hits and fine_hits[0][0] < best_sc:
            best_sc, best_f, _, best_e, best_s, best_bs, best_cfg = fine_hits[0]
            print(f"[draygon_fast] stage2_2swoop: {len(fine_hits)}/{len(fine_jobs)} clear, best post={best_f}f E={best_e} S={best_s} bs={best_bs}", flush=True)
        win = replace(best_cfg, max_fight_frames=max(best_cfg.max_fight_frames + 300, 4000), allow_beam_exit=True)
        return (win, all_hits) if return_all else win

    # Stage 2: refine Spark 2 (max_goop_bx, y2, d2) on top 2 scored + fastest dmg1>=2100 (immediate goop_r!).
    # Keep s1_hp_seed in Stage 2 so high-damage Spark 2 lines reach Stage 3 Spark 3 HP/BS refinement.
    top_s1: list[DraygonCleanConfig] = []
    seen_s1: set[tuple[int, int, int, bool, bool, tuple[tuple[int, int], ...]]] = set()
    for _, _, _, _, _, _, cfg in (full_s1 or s1_hits):
        key = (cfg.intro_sba_x, cfg.intro_sba_fa4, cfg.intro_spark_frame, cfg.mid_sba, cfg.fast_mid_sba, cfg.spark_plan)
        if key not in seen_s1:
            seen_s1.add(key)
            top_s1.append(replace(cfg, min_exit_hp=s1_hp_seed))
            if len(top_s1) >= 2:
                break
    for _, _, dmg1, _, _, _, cfg in sorted(s1_hits, key=lambda x: (-x[2], x[1])):
        if len(top_s1) >= 5:
            break
        key = (cfg.intro_sba_x, cfg.intro_sba_fa4, cfg.intro_spark_frame, cfg.mid_sba, cfg.fast_mid_sba, cfg.spark_plan)
        if key not in seen_s1 and (dmg1 >= 2100 or cfg.intro_sba_fa4 > 0):
            seen_s1.add(key)
            top_s1.append(replace(cfg, min_exit_hp=s1_hp_seed))
    for y1_c, d1_c in ((-4, 0), (0, 2), (5, 4)):
        if (0, 0, 1340, False, False, ((y1_c, d1_c),)) not in seen_s1:
            seen_s1.add((0, 0, 1340, False, False, ((y1_c, d1_c),)))
            top_s1.append(replace(
                base, skip_intro=True, min_exit_hp=s1_hp_seed,
                intro_spark_frame=1340, spark_plan=((y1_c, d1_c),),
            ))
    cap2 = min(best_f + 220, 2250)
    s2_jobs = [
        replace(cfg, max_fight_frames=cap2, max_goop_bx=bx, spark_plan=cfg.spark_plan + ((y2, d2),))
        for cfg in top_s1
        for bx in ((458,) if cfg.fast_mid_sba else (425, 442, 450, 458))
        for y2 in ((-12, -6, -2, 2, 6, 10) if cfg.fast_mid_sba else (-24, -18, -12, -4))
        for d2 in ((0, 4, 8, 12, 16, 20) if cfg.fast_mid_sba else (0, 4, 8, 12))
    ]
    s2_hits = _run_batch(s2_jobs)
    full_s2 = [h for h in s2_hits if h[3] >= base.min_exit_hp]
    best_s2 = full_s2[0] if full_s2 else (s2_hits[0] if s2_hits else None)
    if best_s2 is not None and (
        (best_e < base.min_exit_hp and best_s2[3] >= base.min_exit_hp)
        or (best_e >= base.min_exit_hp and best_s2[3] >= base.min_exit_hp and best_s2[0] < best_sc)
    ):
        best_sc, best_f, _, best_e, best_s, best_bs, best_cfg = best_s2
        print(f"[draygon_fast] stage2: {len(s2_hits)}/{len(s2_jobs)} clear, best post={best_f}f E={best_e} S={best_s} bs={best_bs}", flush=True)

    # Stage 3: refine Spark 3 (kill + Blue Suit + high E>=152/183/203!) on top diverse Stage 2 winners.
    top_s2: list[DraygonCleanConfig] = []
    seen_s2: set[tuple[tuple[int, int], ...]] = set()
    b_plan = best_cfg.spark_plan if len(best_cfg.spark_plan) >= 2 else (best_cfg.spark_plan + ((0, 0),))
    top_s2.append(replace(best_cfg, spark_plan=b_plan, min_exit_hp=base.min_exit_hp))
    seen_s2.add(b_plan)
    if s2_hits:
        for cand_list, cap_n in (
            (full_s2 or s2_hits, 3),
            (sorted(s2_hits, key=lambda x: (-x[5], -x[3], x[1], x[6].max_goop_bx)), 6),
        ):
            for *_, cfg in cand_list:
                if len(top_s2) >= cap_n:
                    break
                if cfg.spark_plan not in seen_s2:
                    seen_s2.add(cfg.spark_plan)
                    top_s2.append(replace(cfg, min_exit_hp=base.min_exit_hp))
    cap3 = best_f + 180
    s3_jobs = [
        replace(cfg, max_fight_frames=cap3, fast_stand_s3=fs3, spark_plan=cfg.spark_plan[:2] + ((y3, d3),))
        for cfg in top_s2
        for fs3 in (False, True)
        for y3 in (-14, -10, -6, -2, 2, 6, 10, 14)
        for d3 in (0, 2, 4, 6, 8)
    ]
    s3_hits = _run_batch(s3_jobs)
    if s3_hits and (best_e < base.min_exit_hp or s3_hits[0][0] < best_sc):
        best_sc, best_f, _, best_e, best_s, best_bs, best_cfg = s3_hits[0]
        print(f"[draygon_fast] stage3: {len(s3_hits)}/{len(s3_jobs)} clear, best post={best_f}f E={best_e} S={best_s} bs={best_bs}", flush=True)

    win = replace(best_cfg, max_fight_frames=max(best_cfg.max_fight_frames + 300, 4000), allow_beam_exit=True)
    return (win, all_hits) if return_all else win


def play_draygon_candidates(
    env: Any,
    *,
    max_candidates: int = 4,
    min_exit_hp: int = 45,
) -> list[tuple[str, Any, bytes]]:
    """Multi-exit provider for R163 Draygon: emits distinct Blue-Suit finishes (fastest, high-E, stocked)."""
    import numpy as np
    from super_metroid.routes.skills.race import RecordingRolloutSession

    snap0 = env.em.get_state()
    rec_intro = RecordingRolloutSession(env)
    st = rec_intro.state
    # Preserve S>=3 (R163_DRAYGON_EXIT_S -> avoids +450..550f R173 Red Fish Super farm) whenever
    # surplus Supers + Missiles cover >=2 turrets (BR+BL = 6 pts; TR+BR+BL = 9 pts).
    can_keep_s3 = st.super_missiles >= 3 and (3 * (st.super_missiles - 3) + st.missiles >= 6)
    can_sba = _u16(env.get_ram(), 0x09A6) == 0x1001 and st.power_bombs >= 1
    can_2swoop_clear = can_sba and st.power_bombs >= 2 and not can_keep_s3 and st.super_missiles >= 2 and st.missiles >= 3
    use_m_turrets = (st.missiles >= 12 or (st.super_missiles <= 4 and st.missiles >= 6)) and not can_2swoop_clear and not (can_keep_s3 and st.super_missiles >= 5)
    low_m = st.missiles < 5
    keep_s = (
        min(3, st.super_missiles) if can_keep_s3
        else (max(0, st.super_missiles - 2) if can_2swoop_clear else (st.super_missiles if use_m_turrets else (2 if st.super_missiles >= 4 else min(1, st.super_missiles))))
    )
    hp_floor = max(min_exit_hp, 115) if st.health >= 230 else min(min_exit_hp, max(20, st.health - 170))
    base = DraygonCleanConfig(
        exit_room=ROOM_PRECIOUS,
        seek_bluesuit=False,
        break_br_turret=use_m_turrets,
        min_exit_missiles=0 if (low_m or use_m_turrets or can_keep_s3 or can_2swoop_clear) else 5,
        keep_supers=keep_s,
        intro_spark_frame=1360,
        swoop_target_y=340,
        low_hp_fallback=52,
        finish_hp_threshold=600,
        min_exit_hp=hp_floor,
    )
    stage_fa4 = 1090 if (can_sba and st.power_bombs >= 2) else (1205 if can_sba else 1345)
    stage_x = 300 if (can_sba and st.power_bombs >= 2) else 400
    _run_draygon_intro_to_staging(rec_intro, base, stage_fa4=stage_fa4, stage_x=stage_x)
    intro_acts = list(rec_intro.actions)
    snap_post = env.em.get_state()
    best_cfg, all_hits = _race_post_intro_fast(rec_intro, base, return_all=True)

    picked_cfgs: list[tuple[str, DraygonCleanConfig]] = []
    seen: set[tuple[int, int, int, int]] = set()

    def _add(tag: str, hit: tuple[int, int, int, int, int, int, DraygonCleanConfig] | None) -> None:
        if hit is None or len(picked_cfgs) >= max_candidates:
            return
        _sc, f_post, _d1, e_out, s_out, bs, cfg = hit
        key = (f_post, e_out // 10, s_out, bs)
        if key in seen:
            return
        seen.add(key)
        picked_cfgs.append((tag, replace(cfg, max_fight_frames=max(cfg.max_fight_frames + 300, 4000), allow_beam_exit=True)))

    bs_hits = [h for h in all_hits if h[5] == 1 and h[3] >= hp_floor]
    pool = bs_hits or all_hits
    if pool:
        _add("scored", min(pool, key=lambda h: h[0]))
        high_e248 = [h for h in pool if h[3] >= 248]
        if high_e248:
            _add("e248", min(high_e248, key=lambda h: (h[1], -h[3])))
        high_e218 = [h for h in pool if h[3] >= 218]
        if high_e218:
            _add("e218", min(high_e218, key=lambda h: (h[1], -h[3])))
        _add("max_e", min(pool, key=lambda h: (-h[3], h[1])))
        _add("fastest", min(pool, key=lambda h: (h[1], -h[3])))
    else:
        picked_cfgs.append(("default", best_cfg))

    out: list[tuple[str, Any, bytes]] = []
    for tag, cfg in picked_cfgs:
        env.em.set_state(snap_post)
        env.data.update_ram()
        rec_post = RecordingRolloutSession(env)
        try:
            res = play_draygon_clean_fight_and_exit(rec_post, config=cfg)
        except (RuntimeError, TimeoutError):
            continue
        if res.boss_bit_frame is not None and rec_post.state.room_id == ROOM_PRECIOUS:
            acts = np.asarray(intro_acts + list(rec_post.actions), dtype=np.int8)
            bs_flag = int(env.get_ram()[0x0B3F])
            label = f"draygon:{tag}({len(acts)}f,E{res.final_health}/S{res.supers}/BS{bs_flag})"
            out.append((label, acts, env.em.get_state()))
    env.em.set_state(snap0)
    env.data.update_ram()
    return out


def play_draygon_to_precious(
    session: ControllerSession,
    *,
    seek_bluesuit: bool = False,
    min_exit_hp: int = 45,
) -> DraygonCleanResult:
    """Adaptive post-intro raced Draygon shinespark kill + Blue Suit top-right exit to 0xD78F."""
    st = session.state
    start_frame = session.frame
    # Preserve S>=3 (R163_DRAYGON_EXIT_S -> avoids +450..550f R173 Red Fish Super farm) whenever
    # surplus Supers + Missiles cover >=2 turrets (BR+BL = 6 pts; TR+BR+BL = 9 pts).
    can_keep_s3 = st.super_missiles >= 3 and (3 * (st.super_missiles - 3) + st.missiles >= 6)
    can_sba = _u16(session.env.get_ram(), 0x09A6) == 0x1001 and st.power_bombs >= 1
    can_2swoop_clear = can_sba and st.power_bombs >= 2 and not can_keep_s3 and st.super_missiles >= 2 and st.missiles >= 3
    use_m_turrets = (st.missiles >= 12 or (st.super_missiles <= 4 and st.missiles >= 6)) and not can_2swoop_clear and not (can_keep_s3 and st.super_missiles >= 5)
    low_m = st.missiles < 5
    keep_s = (
        min(3, st.super_missiles) if can_keep_s3
        else (max(0, st.super_missiles - 2) if can_2swoop_clear else (st.super_missiles if use_m_turrets else (2 if st.super_missiles >= 4 else min(1, st.super_missiles))))
    )
    hp_floor = max(min_exit_hp, 115) if st.health >= 230 else min(min_exit_hp, max(20, st.health - 170))
    base = DraygonCleanConfig(
        exit_room=ROOM_PRECIOUS,
        seek_bluesuit=seek_bluesuit,
        break_br_turret=use_m_turrets,
        min_exit_missiles=0 if (low_m or use_m_turrets or can_keep_s3 or can_2swoop_clear) else 5,
        keep_supers=keep_s,
        intro_spark_frame=1360,
        swoop_target_y=340,
        low_hp_fallback=52,
        finish_hp_threshold=600,
        min_exit_hp=hp_floor,
    )
    stage_fa4 = 1090 if (can_sba and st.power_bombs >= 2) else (1205 if can_sba else 1345)
    stage_x = 300 if (can_sba and st.power_bombs >= 2) else 400
    intro_min_hp = _run_draygon_intro_to_staging(session, base, stage_fa4=stage_fa4, stage_x=stage_x)
    cfg = _race_post_intro_fast(session, base)
    res = play_draygon_clean_fight_and_exit(session, config=cfg)
    return replace(res, start_frame=start_frame, min_health=min(intro_min_hp, res.min_health))


play_draygon_prkd_shinespark = play_draygon_to_precious
