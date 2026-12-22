"""Lower Norfair Ridley (``0xB32E``): fight helpers and the r271 autopilot.
Reads RAM/ROM only; no warps, placements, or RAM writes.
"""

from __future__ import annotations

import functools
import hashlib
import json
import time
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from retro_harness.actions import snes_action
from retro_harness.fastcore import StateSlots
from retro_harness.fastcore.pool import get_pool, make_state_slots, worker_env
from super_metroid.combat.features import (
    boss_defeated_in_state,
    features_from_state,
    ridley_catalog,
)
from super_metroid.combat.primitives import ensure_weapon, range_kite_action
from super_metroid.dev import common
from super_metroid.ram import SuperMetroidState, parse_env_state, read_wram_u16
from super_metroid.routes.controller_common import (
    BEAM_MENU_ROWS as _BEAM_MENU_ROWS,
    beam_door_exit,
    ensure_beam_ready,
    equip_beams_via_pause,
    moonwalk_steer,
    require_room,
    set_pause_beams as _equip_pause_rows,
    wait_ordinary_room,
)
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_RIDLEY = 0xB32E
ROOM_RIDLEY_TANK = 0xB698
ROOM_LN_FARMING = 0xB37A
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2

BEAM_PLASMA_BIT = 0x0008
BEAM_WAVE_ONLY_MASK = 0x1001  # Charge | Wave (unlocks Wave SBA & kills Puyos/Zebbos)
BEAM_SPAZER_MASK = 0x1007  # Wave | Ice | Spazer | Charge
BEAM_PLASMA_MASK = 0x100B  # Wave | Ice | Plasma | Charge
DROP_SMALL_ENERGY, DROP_BIG_ENERGY, DROP_POWER_BOMB, DROP_MISSILE, DROP_SUPER_MISSILE = 2, 4, 6, 8, 10
RIDLEY_DROP_TABLE: tuple[int, ...] = (50, 50, 50, 0, 50, 55)


@dataclass(frozen=True)
class RidleyStrategy:
    """Tunable Super/Missile spray and range-kite parameters."""
    min_range: int = 100; max_range: int = 220; jump_range: int = 170; jump_hold_frames: int = 16
    jump_period: int = 48; fire_period: int = 3; max_fight_frames: int = 30_000; weapon: int = WEAPON_SUPERS


@dataclass(frozen=True)
class RidleyEvidence:
    """Measured result of one development-only Ridley fight attempt."""
    start_frame: int; body_zero_frame: int | None; boss_bit_frame: int | None; end_frame: int
    peak_body_hp: int; min_body_hp: int; action_frames: int; final_body_hp: int; boss_bit_set: bool; outcome: str

    def to_dict(self) -> dict[str, object]:
        return dict(
            start_frame=self.start_frame, body_zero_frame=self.body_zero_frame, boss_bit_frame=self.boss_bit_frame,
            end_frame=self.end_frame, peak_body_hp=self.peak_body_hp, min_body_hp=self.min_body_hp,
            action_frames=self.action_frames, final_body_hp=self.final_body_hp, boss_bit_set=self.boss_bit_set, outcome=self.outcome,
        )


def fight_ridley_action(
    state: SuperMetroidState, frame_index: int, strategy: RidleyStrategy = RidleyStrategy(),
) -> tuple[str, ...]:
    """Return one pure, RAM-driven Super/Missile spray action for Ridley."""
    features = features_from_state(state, ridley_catalog())
    if features.enemy_defeated or state.enemy0_hp == 0:
        return ()
    return range_kite_action(
        state.samus_x, features.enemy_x, min_range=strategy.min_range, max_range=strategy.max_range,
        jump_range=strategy.jump_range, frame_index=frame_index, jump_period=strategy.jump_period,
        jump_hold_frames=strategy.jump_hold_frames, fire_period=strategy.fire_period, fire_button="X",
    )


def play_ridley_fight(session: ControllerSession, *, strategy: RidleyStrategy = RidleyStrategy()) -> RidleyEvidence:
    """Fight Ridley until HP zero, the boss bit, or a bounded timeout."""
    catalog, start = ridley_catalog(), session.frame
    if session.state.room_id != ROOM_RIDLEY:
        raise RuntimeError(f"Ridley fight expected room 0x{ROOM_RIDLEY:04X}, got 0x{session.state.room_id:04X}")
    ensure_weapon(session, strategy.weapon)
    initial_hp = prev_hp = peak_hp = min_hp = session.state.enemy0_hp
    body_zero_frame: int | None = start if initial_hp == 0 else None
    boss_bit_frame: int | None = None
    for index in range(strategy.max_fight_frames):
        state = session.state
        if boss_defeated_in_state(state, catalog):
            boss_bit_frame = session.frame; break
        if body_zero_frame is not None:
            break
        names = fight_ridley_action(state, index, strategy)
        hold(session, 1, *names, reason="fight_ridley" if names else "fight_ridley_idle")
        post = session.state; hp = post.enemy0_hp
        if 0 <= hp <= catalog.max_hp:
            peak_hp, min_hp = max(peak_hp, hp), min(min_hp, hp)
        if body_zero_frame is None and hp == 0 and prev_hp > 0:
            body_zero_frame, min_hp = session.frame, 0
        if boss_bit_frame is None and boss_defeated_in_state(post, catalog):
            boss_bit_frame = session.frame
        if boss_bit_frame is not None or body_zero_frame is not None:
            break
        prev_hp = hp
    boss_set = boss_defeated_in_state(session.state, catalog)
    outcome = "ridley_defeated" if boss_set else ("ridley_body_zero_no_boss_bit" if body_zero_frame is not None else "timeout")
    return RidleyEvidence(start, body_zero_frame, boss_bit_frame, session.frame, peak_hp, min_hp, session.frame - start, session.state.enemy0_hp, boss_set, outcome)


def _xba16(value: int) -> int:
    return ((value & 0xFF) << 8) | ((value >> 8) & 0xFF)


def sm_rng_step(seed: int) -> int:
    """Exact 16-bit Super Metroid PRNG step (`$80:8111`, `$05E5`)."""
    p_lo, p_hi = (seed & 0xFF) * 5, (((seed >> 8) & 0xFF) * 5) & 0xFF
    s_hi = p_hi + ((p_lo >> 8) & 0xFF) + 1
    return ((((s_hi & 0xFF) << 8) | (p_lo & 0xFF)) + 0x0011 + (1 if s_hi > 0xFF else 0)) & 0xFFFF


def sim_c538_duration(rx: int, rx_sub: int, ry: int, ry_sub: int, vx_u16: int, vy_u16: int, *, half_x: int = 8, half_y: int = 8, flip_vy_on_grab: bool = False) -> int:
    """Simulate ROM `$A6:C538` carry frames to `(128, 328)` before `0xC551` begins."""
    vx = vx_u16 - 0x10000 if vx_u16 >= 0x8000 else vx_u16
    vy = -(vy_u16 - 0x10000 if vy_u16 >= 0x8000 else vy_u16) if flip_vy_on_grab else (vy_u16 - 0x10000 if vy_u16 >= 0x8000 else vy_u16)
    x32, y32, rad_x, rad_y = (rx << 16) | (rx_sub & 0xFFFF), (ry << 16) | (ry_sub & 0xFFFF), 5 + half_x, 5 + half_y
    for t in range(1, 260):
        dx, dy = (x32 >> 16) - 128, (y32 >> 16) - 328
        if dx < 0: q = max(1, (-dx) // 16); vx = min(0x500, vx + (0x18 + 2 * q if vx < 0 else q))
        elif dx > 0: q = max(1, dx // 16); vx = max(-0x500, vx - (0x18 + 2 * q if vx >= 0 else q))
        if dy < 0: q = max(1, (-dy) // 16); vy = min(0x500, vy + (0x18 + 2 * q if vy < 0 else q))
        elif dy > 0: q = max(1, dy // 16); vy = max(-0x500, vy - (0x18 + 2 * q if vy >= 0 else q))
        if abs(dx) < rad_x and abs(dy) < rad_y: return t
        x32, y32 = x32 + (vx << 8), y32 + (vy << 8)
    return 115


def _advance_c551_to_drop_spawn(rng_at_c551: int) -> int:
    """Advance `$05E5` across `0xC551 -> 0xC600` (`$88:B44E` HDMA XBA + `$80:8111`)."""
    r = rng_at_c551 & 0xFFFF
    for _ in range(192):
        r = sm_rng_step(_xba16(r))
    r = _xba16(r)
    for _ in range(13):
        r = sm_rng_step(r)
    for _ in range(291):
        r = sm_rng_step(_xba16(r))
    return r


def _roll_ridley_drop_kind(
    rng: int, *, energy: int, max_energy: int, reserve: int, max_reserve: int,
    missiles: int, max_missiles: int, supers: int, max_supers: int,
    power_bombs: int, max_power_bombs: int, low_energy_flag: bool = False,
) -> tuple[int, int]:
    """Exact ROM `$86:F106` dynamic drop-weight roll for one Ridley death drop."""
    while True:
        rng = sm_rng_step(rng); roll = rng & 0xFF
        if roll != 0: break
    total_e = energy + reserve
    low_e = True if total_e < 30 else (False if total_e >= 50 else low_energy_flag)
    if low_e:
        w12, mask16, rem14 = 100, 0x03, 0xFF
    else:
        w12, mask16, rem14 = 0, 0x08, 0xFF
        if not (energy == max_energy and reserve == max_reserve): w12, mask16 = w12 + 100, mask16 | 0x03
        if missiles != max_missiles: w12, mask16 = w12 + 50, mask16 | 0x04
        if supers != max_supers: rem14, mask16 = rem14 - 50, mask16 | 0x10
        if power_bombs != max_power_bombs: rem14, mask16 = rem14 - 55, mask16 | 0x20
    acc, chosen, found = 0, 3, False
    if w12 != 0:
        mt = mask16
        for idx in range(4):
            bit, mt = mt & 1, mt >> 1
            if bit:
                inc = (rem14 * RIDLEY_DROP_TABLE[idx]) // w12
                if acc + inc >= roll: chosen, found = idx, True; break
                acc += inc
    if not found:
        mt = mask16 >> 4
        for idx in (4, 5):
            bit, mt = mt & 1, mt >> 1
            if bit:
                if acc + RIDLEY_DROP_TABLE[idx] >= roll: chosen, found = idx, True; break
                acc += RIDLEY_DROP_TABLE[idx]
    return rng, (DROP_SMALL_ENERGY, DROP_BIG_ENERGY, DROP_MISSILE, 0, DROP_SUPER_MISSILE, DROP_POWER_BOMB)[chosen]


def predict_c551_drops(
    rng_at_c551: int, *, energy: int, max_energy: int, reserve: int = 0, max_reserve: int = 0,
    missiles: int = 19, max_missiles: int = 20, supers: int = 3, max_supers: int = 10,
    power_bombs: int = 0, max_power_bombs: int = 5, low_energy_flag: bool = False,
) -> list[tuple[int, int, int]]:
    """Predict all 16 `(drop_kind, x, y)` Ridley death drops at `0xC600` (`$A0:B9A5`)."""
    r = _advance_c551_to_drop_spawn(rng_at_c551)
    drops: list[tuple[int, int, int]] = []
    for _ in range(16):
        r = sm_rng_step(r)
        dx, dy = (r & 0x7F) + 0x40, ((r & 0x3F00) >> 8) + 0x140
        r, kind = _roll_ridley_drop_kind(
            r, energy=energy, max_energy=max_energy, reserve=reserve, max_reserve=max_reserve,
            missiles=missiles, max_missiles=max_missiles, supers=supers, max_supers=max_supers,
            power_bombs=power_bombs, max_power_bombs=max_power_bombs, low_energy_flag=low_energy_flag,
        )
        drops.append((kind, dx, dy))
    return drops


def ensure_plasma_equipped(env: Any, actions: list[Any]) -> int:
    """Legally equip Plasma (`0x0008`) via Pause Equipment Screen if collected but unequipped."""
    collected, equipped = read_wram_u16(env, 0x09A8), read_wram_u16(env, 0x09A6)
    if not (collected & BEAM_PLASMA_BIT) or (equipped & BEAM_PLASMA_BIT):
        return 0
    start_len = len(actions)
    _equip_pause_rows(env, lambda *b: (actions.append(snes_action(*b)), env.step(actions[-1])), BEAM_PLASMA_BIT)
    return len(actions) - start_len


# r271 autopilot dispatcher; measured facts in docs/research/v8_plasma_ridley/HANDOFF.md.

AI_INTRO_MAX = 0xB000
AI_GRAB_CHAIN = frozenset({0xBBC4, 0xBBF1, 0xBC2E})
AI_DEATH = (0xC538, 0xC551, 0xC588, 0xC5A8, 0xC5C8, 0xC5DA, 0xC600)
AI_HOVER = frozenset({0xB70E, 0xB7B9, 0xB6A7, 0xB321})
AI_DESCENT = frozenset({0xB6DD, 0xB2F3})
AI_OPENER = frozenset({0xA455, 0xA478, 0xA354, 0xB2F3})
FIREBALL_IDS = frozenset({0x9642, 0x9650, 0x965E, 0x966C, 0x967A, 0x9688, 0x9696})
DROP_IDS = frozenset({0xF337, 0xF345})
DROP_SPENT_ILIST = 0xECA7
UP_POSES = frozenset({3, 4, 21, 22, 23, 24})
DIAG_UP_POSES = frozenset({5, 6, 11, 12, 17, 18, 29, 30, 105, 106, 117, 118, 133, 134, 141, 142})
CROUCH_POSES = frozenset({39, 40, 53, 54, 113, 114, 43, 44, 71, 72, 111, 112, 133, 134})
GRABBED_POSES = frozenset({164, 165})
MV_MOONWALK, MV_TURN, MV_SPIN = 16, 14, 3
FLOOR_Y, CROUCH_Y = 411, 416
FLOOR_LO, FLOOR_HI = 70, 206          # walkable floor is x 60..212 (lava beyond)
TAIL_TIP_HALF, TAIL_SEG_HALF, FIREBALL_HALF = 14, 9, 8
RUN_V, TURN_COST = 2.5, 3
FAST_TAPE = (
    Path(__file__).resolve().parents[1]
    / "recordings/speed_benchmarks/v8_plasma_ridley_overrides/v8_ridley_prechg_6S_pb5.npz"
)
FAST_PATH_FINGERPRINT: tuple[tuple[str, int], ...] = (
    ("samus_x", 0x0AF6), ("samus_x_sub", 0x0AF8), ("samus_y", 0x0AFA), ("samus_y_sub", 0x0AFC),
    ("pose", 0x0A1C), ("facing", 0x0A1E), ("vx", 0x0B42), ("vx_sub", 0x0B44), ("vy", 0x0B2E),
    ("vy_sub", 0x0B2C), ("energy", 0x09C2), ("missiles", 0x09C6), ("supers", 0x09CA),
    ("power_bombs", 0x09CE), ("selected", 0x09D2), ("beams", 0x09A6), ("items", 0x09A2),
    ("charge", 0x0CD0), ("rng", 0x05E5), ("ridley_x", 0x0F7A), ("ridley_y", 0x0F7E),
    ("ridley_ai", 0x0FA8), ("ridley_hp", 0x0F8C), ("ridley_timer", 0x0F90),
)


@lru_cache(maxsize=1)
def _rom() -> bytes:
    from super_metroid.paths import SHARED_ROM

    return SHARED_ROM.read_bytes()


def _rom_u16(bank: int, addr: int) -> int:
    off = ((bank & 0x7F) << 15) | (addr & 0x7FFF)
    rom = _rom()
    return rom[off] | (rom[off + 1] << 8)


def _s16(v: int) -> int:
    return v - 0x10000 if v >= 0x8000 else v


@lru_cache(maxsize=4096)
def enemy_hitboxes(bank: int, spritemap: int) -> tuple[tuple[int, int, int, int], ...]:
    """(left, top, right, bottom) hurt boxes of an extended spritemap, relative to the enemy.

    Static ROM read. Ridley's `$0F82/$0F84` radius is 8x8; his real body is these boxes.
    """
    n = _rom_u16(bank, spritemap)
    if not 0 < n <= 32:
        return ()
    out = []
    for i in range(n):
        e = spritemap + 2 + 8 * i
        ex, ey, hb = _s16(_rom_u16(bank, e)), _s16(_rom_u16(bank, e + 2)), _rom_u16(bank, e + 6)
        k = _rom_u16(bank, hb) if hb >= 0x8000 else 0
        for j in range(k if 0 < k <= 16 else 0):
            h = hb + 2 + 12 * j
            left, top, right, bot = (_s16(_rom_u16(bank, h + 2 * q)) for q in range(4))
            out.append((ex + left, ey + top, ex + right, ey + bot))
    return tuple(out)


def ridley_fingerprint(env: Any) -> dict[str, int]:
    """Exact read-only fingerprint compared before the benchmark fast path engages."""
    return {name: read_wram_u16(env, addr) for name, addr in FAST_PATH_FINGERPRINT}


def ridley_bit_set(env: Any) -> bool:
    from super_metroid.ram import read_bank7e_wram

    return bool(read_bank7e_wram(env)[0xD82A] & 1)


@dataclass(frozen=True)
class AutopilotPlan:
    """One reactive strategy. The dispatcher picks and switches these from live state."""
    name: str = "safe"; opener_supers: int = 0; head_off: int = 40; far_off: int = 64; stance: str = "head"
    margin: int = 6; horizon: int = 10; soft_lo: int = 92; soft_hi: int = 180; commit_frames: int = 10
    grab_half: int = 20; cheap_turn_chg: int = 10; intro_x: int = 168; spin_escape: bool = False
    escape_lead: int = 4; spin_hold: int = 6


PLANS: dict[str, AutopilotPlan] = {
    "ammo_rich": AutopilotPlan("ammo_rich", opener_supers=6), "safe": AutopilotPlan("safe"),
    "charge_only": AutopilotPlan("charge_only", opener_supers=0),
    "low_health": AutopilotPlan("low_health", margin=10, horizon=16, stance="tail", far_off=72),
}


def choose_plan(state: SuperMetroidState, *, energy_floor: int = 120, super_reserve: int = 3) -> AutopilotPlan:
    """Strategy from live resources (pure; unit-tested)."""
    if state.health < energy_floor:
        return PLANS["low_health"]
    spare = state.super_missiles - super_reserve
    return AutopilotPlan("ammo_rich", opener_supers=min(6, spare)) if spare >= 3 else PLANS["charge_only"]


@dataclass
class RidleyObs:
    ai: int; hp: int; inv: int; rx: int; ry: int; tail: list; proj: list; chg: int; cd: int; boxes: tuple


def observe_ridley(env: Any) -> RidleyObs:
    from super_metroid.ram import read_bank7e_wram
    w = read_bank7e_wram(env)
    tail = [(int(w[b]) | (int(w[b + 1]) << 8), int(w[b + 2]) | (int(w[b + 3]) << 8)) for b in (0x202C + 0x14 * i for i in range(7))]
    proj = [
        (pid, read_wram_u16(env, 0x1A4B + 2 * s), read_wram_u16(env, 0x1A93 + 2 * s))
        for s in range(18) if (pid := read_wram_u16(env, 0x1997 + 2 * s)) and pid not in DROP_IDS
    ]
    return RidleyObs(
        ai=read_wram_u16(env, 0x0FA8), hp=read_wram_u16(env, 0x0F8C), inv=read_wram_u16(env, 0x0FA0),
        rx=read_wram_u16(env, 0x0F7A), ry=read_wram_u16(env, 0x0F7E), tail=tail, proj=proj,
        chg=read_wram_u16(env, 0x0CD0), cd=read_wram_u16(env, 0x0CCC),
        boxes=enemy_hitboxes(read_wram_u16(env, 0x0FA6) & 0xFF, read_wram_u16(env, 0x0F8E)),
    )


def ridley_drops(env: Any) -> list[tuple[int, int, int]]:
    """Live death drops as (kind, x, y); kind 2/4 energy, 6 PB, 8 missile, 10 super."""
    out = []
    for s in range(18):
        if read_wram_u16(env, 0x1997 + 2 * s) not in DROP_IDS or read_wram_u16(env, 0x1B47 + 2 * s) == DROP_SPENT_ILIST:
            continue
        x, y = read_wram_u16(env, 0x1A4B + 2 * s), read_wram_u16(env, 0x1A93 + 2 * s)
        if x or y:
            out.append((read_wram_u16(env, 0x1AFF + 2 * s), x, y))
    return out


@dataclass
class ReactiveFighter:
    """Grounded danger-field turret: ROM hurt boxes, tail post/tip, fireballs, pogo grab."""

    plan: AutopilotPlan
    prev: RidleyObs | None = None
    tail_side: int = 0; commit_x: int | None = None; commit_t: int = 0; pending: str | None = None
    supers_fired: int = 0; sel_toggle: bool = False; prev_x: bool = False; opener_open: bool = True
    chg: int = 0; imminent: float = 99.0; spin_t: int = 0; spin_dir: str = "RIGHT"; fall: int = 0

    def hazards(self, o: RidleyObs) -> list[tuple[float, float, int, int, float, float]]:
        p = self.prev
        bvx, bvy = ((o.rx - p.rx), (o.ry - p.ry)) if p else (0, 0)
        out: list[tuple[float, float, int, int, float, float]] = [(o.rx + (l + r) / 2, o.ry + (t + b) / 2, bvx, bvy, (r - l) / 2, (b - t) / 2) for l, t, r, b in o.boxes] if o.ai not in AI_DEATH else []
        if o.ai in AI_HOVER and o.ry >= 250 and self.tail_side:
            out.extend(((o.rx + self.tail_side * 27, 400, bvx, 0, 10, 30), (o.rx, 400, bvx, 0, self.plan.grab_half - 5, 30)))
        for i, (tx, ty) in enumerate(o.tail):
            if not (0 < tx < 300 and 0 < ty < 480): continue
            vx, vy = (tx - p.tail[i][0], ty - p.tail[i][1]) if (p and 0 < p.tail[i][0] < 300 and 0 < p.tail[i][1] < 480) else (0, 0)
            h = TAIL_TIP_HALF if i == 6 else TAIL_SEG_HALF
            out.append((tx, ty, vx, vy, h, h))
        for pid, x, y in o.proj:
            if pid not in FIREBALL_IDS: continue
            vx, vy = next(((x - x2, y - y2) for pid2, x2, y2 in (p.proj if p else ()) if pid2 == pid and abs(x - x2) + abs(y - y2) < 12), (0, 0))
            out.append((x, y, vx, vy, FIREBALL_HALF, FIREBALL_HALF))
        return out

    @staticmethod
    def clearance(objs, x: float, y: float, t: int, hy: int = 21) -> float:
        return min((max(abs(ox + vx * t - x) - (hw + 5), abs(oy + vy * t - y) - (hh + hy)) for ox, oy, vx, vy, hw, hh in objs), default=999.0)

    def path_worst(self, objs, sx: int, face: int, x: int) -> float:
        d = x - sx
        same = d == 0 or (face != 0 and (d > 0) == (face > 0))
        return min(self.clearance(objs, sx + max(-(RUN_V * t if same else max(0, RUN_V * (t - TURN_COST))), min(RUN_V * t if same else max(0, RUN_V * (t - TURN_COST)), d)), FLOOR_Y, t) for t in range(self.plan.horizon + 1))

    def floor_choice(self, objs, st: SuperMetroidState, pref: int) -> tuple[int, float]:
        face = 0 if st.movement_type in (MV_MOONWALK, MV_TURN) else (-1 if st.facing_left else 1)
        best = max((((w >= self.plan.margin, 0 if w >= self.plan.margin else min(w, 40), -abs(x - pref)), x, w) for x in range(FLOOR_LO, FLOOR_HI + 1, 2) for w in (self.path_worst(objs, st.samus_x, face, x),)), key=lambda item: item[0])
        tx, worst = best[1], best[2]
        if self.commit_x is not None and self.commit_t > 0:
            self.commit_t -= 1
            old = self.path_worst(objs, st.samus_x, face, self.commit_x)
            if old >= min(worst, self.plan.margin) - 2:
                tx, worst = self.commit_x, old
        if tx != self.commit_x:
            self.commit_x, self.commit_t = tx, self.plan.commit_frames
        return tx, worst

    def move(self, st: SuperMetroidState, tx: int) -> tuple[str, ...]:
        sx = st.samus_x
        if abs(sx - tx) <= 2: return ("X",)
        d = "LEFT" if tx < sx else "RIGHT"
        if (d == "LEFT") == bool(st.facing_left) and st.movement_type != MV_MOONWALK:
            return (d, "B", "X") if abs(sx - tx) > 24 and 96 <= sx <= 180 else (d, "X")
        return (d,) if (self.chg < self.plan.cheap_turn_chg or self.imminent < 2 or (abs(sx - tx) > 30 and self.chg < 40)) else (d, "X")

    def shot_aim(self, st: SuperMetroidState, o: RidleyObs, crouched: bool) -> str | None:
        sx, sy = st.samus_x, (CROUCH_Y if crouched else st.samus_y)
        face = (-1 if st.facing_left else 1) * (-1 if st.movement_type == MV_MOONWALK else 1)
        boxes = [(o.rx + l - 4, o.ry + t - 4, o.rx + r + 4, o.ry + b + 4) for l, t, r, b in o.boxes]
        def ray(gx: float, gy: float, dx: float, dy: float) -> bool:
            for k in range(60):
                px, py = gx + dx * 4 * k, gy + dy * 4 * k
                if px < 0 or px > 256 or py < 0: return False
                if any(a <= px <= c and b <= py <= e for a, b, c, e in boxes): return True
            return False
        if boxes and not crouched and ray(sx, sy - 30, 0, -1): return "UP"
        if boxes and ray(sx + face * 10, sy - (12 if crouched else 22), face * 0.7071, -0.7071): return "DIAG"
        return "H" if (boxes and ray(sx + face * 12, sy - (4 if crouched else 12), face, 0)) else None

    def intro(self, st: SuperMetroidState, o: RidleyObs, opener: bool) -> tuple[str, ...]:
        sx, tx, beam = st.samus_x, self.plan.intro_x, st.selected_item == 0
        if st.vertical_direction != 0:
            d = "LEFT" if sx > tx + 2 else ("RIGHT" if sx < tx - 2 else None)
            return ((d,) if d else ()) + (("X",) if beam else ())
        vulnerable = o.ai in AI_OPENER
        if abs(sx - tx) > 3 and not vulnerable: return ("LEFT" if sx > tx else "RIGHT",) + (("X",) if beam else ())
        if not st.facing_left and beam and o.chg < 4: return ("LEFT",)
        if not vulnerable: return ("X",) if beam else ("Y",)
        if beam and o.chg >= 60:
            aim = self.shot_aim(st, o, False)
            return (("R",) if aim == "DIAG" else ()) if aim in ("H", "DIAG") else ("X",)
        if not opener: return ("X",) if beam else ("Y",)
        if st.selected_item != 2:
            self.sel_toggle = not self.sel_toggle
            return ("SELECT",) if self.sel_toggle else ()
        aim = self.shot_aim(st, o, False)
        if aim is None or o.cd != 0 or self.prev_x:
            self.prev_x = False; return ()
        self.prev_x, self.supers_fired = True, self.supers_fired + 1
        return {"UP": ("UP", "X"), "DIAG": ("R", "X"), "H": ("X",)}[aim]

    def decide(self, st: SuperMetroidState, o: RidleyObs, *, fire: bool = True) -> tuple[str, ...]:
        self.chg, sx = o.chg, st.samus_x
        if st.pose in GRABBED_POSES: return ("Y",) if st.selected_item != 0 else (("UP",) if o.chg >= 60 and fire else ("UP", "X"))
        self.fall = self.fall + 1 if st.vertical_direction == 2 else 0
        if st.samus_y > 413 or (self.fall > 0 and not FLOOR_LO - 8 <= sx <= FLOOR_HI + 8):
            d = "RIGHT" if sx < 136 else "LEFT"
            if st.vertical_direction == 0 and (sx < 50 or sx > 220): return ("RIGHT",) if sx < 50 else ("LEFT",)
            return _space_jump_buttons(st, d, self.fall) if st.vertical_direction != 0 else (d, "A")
        opener = fire and self.supers_fired < self.plan.opener_supers and st.super_missiles > 0 and o.ai in AI_OPENER and self.opener_open
        if o.ai < AI_INTRO_MAX or opener: return self.intro(st, o, opener)
        self.opener_open = False
        if st.selected_item != 0: return ("Y",)
        xs = [x for x, _ in o.tail if 0 < x < 300]
        if xs: self.tail_side = 1 if sum(xs) / len(xs) > o.rx else -1
        hover = o.ai in AI_HOVER or o.ai in AI_DESCENT
        head_x, far_x = o.rx - self.tail_side * self.plan.head_off, o.rx + self.tail_side * self.plan.far_off
        first, second = (head_x, far_x) if self.plan.stance == "head" else (far_x, head_x)
        lo, hi = self.plan.soft_lo, self.plan.soft_hi
        pref = first if lo <= first <= hi else (second if lo <= second <= hi else max(lo, min(hi, first)))
        objs = self.hazards(o); tx, worst = self.floor_choice(objs, st, pref)
        if st.vertical_direction != 0:
            if st.movement_type == MV_SPIN:
                self.spin_t += 1; d = self.spin_dir if self.spin_t < 40 else ("LEFT" if sx > tx else "RIGHT")
                return (d, "A") if self.spin_t <= self.plan.spin_hold else (d,)
            d = "LEFT" if sx > tx + 2 else ("RIGHT" if sx < tx - 2 else None)
            return (d, "X") if d else ("X",)
        self.spin_t = 0
        if self.plan.spin_escape and worst < 0 and min(self.clearance(objs, sx, FLOOR_Y, t) for t in range(self.plan.escape_lead + 1)) < 0:
            left = -99 if sx < FLOOR_LO + 30 else min(self.clearance(objs, sx - 36, FLOOR_Y - 30, t) for t in range(8))
            right = -99 if sx > FLOOR_HI - 30 else min(self.clearance(objs, sx + 36, FLOOR_Y - 30, t) for t in range(8))
            self.spin_dir = "LEFT" if left > right else "RIGHT"; return (self.spin_dir, "A")
        crouched, h = st.pose in CROUCH_POSES, self.plan.horizon
        stand_c = min(self.clearance(objs, sx, FLOOR_Y, t) for t in range(h + 1))
        crouch_c = min(self.clearance(objs, sx, CROUCH_Y, t, hy=16) for t in range(h + 1))
        self.imminent = min(self.clearance(objs, sx, FLOOR_Y, t) for t in range(4))
        want_crouch = worst < self.plan.margin and stand_c < self.plan.margin <= crouch_c
        if fire and o.chg >= 60 and o.inv <= 4 and o.ai not in AI_DEATH:
            aim = self.shot_aim(st, o, crouched or want_crouch)
            if aim == "UP":
                if st.pose in UP_POSES: return ("UP",)
                if not crouched and abs(sx - tx) <= 8: self.pending = "UP"; return ("UP", "X")
            elif aim == "DIAG":
                if st.pose in DIAG_UP_POSES or crouched: return ("R",)
                self.pending = "DIAG"; return ("R", "X")
            elif aim == "H": return ("DOWN",) if want_crouch and not crouched else ()
        if self.pending == "UP" and st.pose in UP_POSES and fire: self.pending = None; return ("UP",)
        if self.pending == "DIAG" and st.pose in DIAG_UP_POSES and fire: self.pending = None; return ("R",)
        self.pending = None
        if want_crouch: return ("X",) if crouched else ("DOWN", "X")
        if abs(sx - tx) > 2: return self.move(st, tx)
        if o.chg < 4 and not crouched:
            want_left = (o.rx < sx) if hover else (sx > 136)
            if want_left != bool(st.facing_left) or st.movement_type == MV_MOONWALK: return ("LEFT",) if want_left else ("RIGHT",)
        return ("X",) if crouched else (("R", "X") if hover else ("UP", "X"))


def _space_jump_buttons(st: SuperMetroidState, direction: str, fall_frames: int) -> tuple[str, ...]:
    """Chained Space Jump toward ``direction`` (re-press A in the fall window)."""
    facing_ok = (direction == "LEFT") == bool(st.facing_left)
    if st.movement_type == MV_SPIN:
        return (direction, "A") if (st.vertical_direction != 2 or 3 <= fall_frames <= 15) else (direction,)
    if st.vertical_direction == 0:
        return (direction, "B") if not facing_ok else ((direction, "A") if st.movement_type == 1 else (direction, "B"))
    return (direction,)


@dataclass
class RidleyAutopilotLog:
    """Machine-readable record of what the dispatcher did and why."""
    events: list[dict[str, Any]] = field(default_factory=list)
    counters: Counter = field(default_factory=Counter)
    min_energy: int = 9999
    outcome: str = "running"

    def note(self, frame: int, kind: str, **info: Any) -> None:
        self.events.append({"frame": frame, "kind": kind, **info})


@dataclass(frozen=True)
class ResourceTargets:
    """Downstream needs out of r271 (V7 r272..r307 audit): S>=3 for r278+r279, PB>=4."""
    power_bombs: int = 4; power_bombs_bonus: int = 5; supers: int = 3; energy_floor: int = 60; sweep_budget: int = 420


class RidleyAutopilot:
    """Restore-free Ridley room controller from any reachable in-room state."""

    def __init__(self, session: ControllerSession, *, allow_fast_path: bool = True,
                 targets: ResourceTargets = ResourceTargets(), plan: AutopilotPlan | None = None,
                 max_frames: int = 9000) -> None:
        self.session, self.env, self.allow_fast_path = session, session.env, allow_fast_path  # type: ignore[attr-defined]
        self.targets, self.forced_plan, self.max_frames = targets, plan, max_frames
        self.log, self.start, self.fighter = RidleyAutopilotLog(), session.frame, None

    def step(self, buttons: tuple[str, ...], reason: str) -> SuperMetroidState:
        if self.session.frame - self.start >= self.max_frames:
            self.log.outcome = "timeout"
            raise TimeoutError(f"ridley_autopilot: {self.max_frames}f budget spent; last {self.log.events[-3:]}")
        st = self.session.step(snes_action(*buttons), f"ridley_ap:{reason}")
        self.log.counters[reason] += 1
        self.log.min_energy = min(self.log.min_energy, st.health)
        return st

    def set_plan(self, plan: AutopilotPlan, why: str) -> None:
        old = self.fighter
        self.fighter = ReactiveFighter(plan)
        if old is not None:
            self.fighter.supers_fired, self.fighter.opener_open, self.fighter.prev, self.fighter.tail_side = old.supers_fired, old.opener_open, old.prev, old.tail_side
        self.log.note(self.session.frame - self.start, "plan", plan=plan.name, why=why)

    def run(self) -> SuperMetroidState:
        st = self.session.state
        if st.room_id == ROOM_RIDLEY_TANK: return self.settle()
        if st.room_id != ROOM_RIDLEY: raise RuntimeError(f"ridley_autopilot: expected 0xB32E, got 0x{st.room_id:04X}")
        if st.health <= 0 or st.game_state not in (8, 11): raise RuntimeError(f"ridley_autopilot: not in ordinary gameplay ({st.game_state}, E{st.health})")
        for _ in range(240):
            if self.session.state.game_state == 8 and not self.session.state.door_transition: break
            self.step((), "door_settle")
        if ridley_bit_set(self.env):
            self.log.note(0, "already_cleared"); return self.exit_left()
        if self.allow_fast_path and self.fast_path(): return self.settle()
        self.ensure_beam(); self.fight(); self.death_and_drops()
        return self.exit_left()

    def ensure_beam(self) -> None:
        beams_eq, beams_col = read_wram_u16(self.env, 0x09A6), read_wram_u16(self.env, 0x09A8)
        if beams_col & BEAM_PLASMA_BIT and not beams_eq & BEAM_PLASMA_BIT and read_wram_u16(self.env, 0x0F8C) > 0:
            buf, owner = [], self
            class _Shim:
                def __getattr__(shim, name: str) -> Any: return getattr(owner.env, name)
                def step(shim, action: Any) -> None: owner.session.step(action, "ridley_ap:equip_plasma")
            self.log.note(self.session.frame - self.start, "equip_plasma", frames=ensure_plasma_equipped(_Shim(), buf))
        if not read_wram_u16(self.env, 0x09A6) & BEAM_PLASMA_BIT:
            self.log.note(self.session.frame - self.start, "no_plasma", beams=f"0x{read_wram_u16(self.env, 0x09A6):04X}")

    def fast_path(self) -> bool:
        """Audited benchmark tape iff the entry fingerprint matches exactly; hand off on divergence."""
        ref_path = FAST_TAPE.with_suffix(".reference.json")
        if not (FAST_TAPE.is_file() and ref_path.is_file()):
            self.log.note(0, "fast_path_unavailable", why="benchmark tape or reference missing"); return False
        ref, tape = json.loads(ref_path.read_text()), np.load(FAST_TAPE)["actions"]
        if hashlib.sha256(np.asarray(tape, dtype=np.int8).tobytes()).hexdigest() != ref["tape_sha256"]:
            self.log.note(0, "fast_path_unavailable", why="tape sha mismatch"); return False
        fp = ridley_fingerprint(self.env)
        diff = {k: (v, fp.get(k)) for k, v in ref["entry_fingerprint"].items() if fp.get(k) != v}
        if diff:
            self.log.note(0, "fast_path_rejected", diff={k: list(v) for k, v in list(diff.items())[:6]}); return False
        self.log.note(0, "fast_path_engaged", frames=len(tape))
        for i, act in enumerate(tape):
            st = self.session.step(np.asarray(act, dtype=np.int8), "ridley_ap:fast_path")
            self.log.min_energy = min(self.log.min_energy, st.health)
            room, sx, sy, rx, ai = ref["trace"][i]
            if room == ROOM_RIDLEY and (st.samus_x, st.samus_y, read_wram_u16(self.env, 0x0F7A), read_wram_u16(self.env, 0x0FA8)) != (sx, sy, rx, ai):
                self.log.note(i + 1, "fast_path_divergence", ridley_hp=read_wram_u16(self.env, 0x0F8C)); return False
            if st.room_id == ROOM_RIDLEY_TANK:
                self.log.note(i + 1, "fast_path_done"); return True
        return self.session.state.room_id == ROOM_RIDLEY_TANK

    def fight(self) -> None:
        st, low_switched = self.session.state, False
        self.set_plan(self.forced_plan or choose_plan(st), "entry")
        while True:
            o = observe_ridley(self.env)
            if o.hp == 0 and o.ai >= AI_INTRO_MAX:
                self.log.note(self.session.frame - self.start, "kill", energy=st.health); return
            if ridley_bit_set(self.env): return
            if not low_switched and self.forced_plan is None and st.health < 120:
                low_switched = True; self.set_plan(PLANS["low_health"], f"energy {st.health} < 120")
            assert self.fighter is not None
            btns = self.fighter.decide(st, o); self.fighter.prev = o
            st = self.step(btns, "fight")

    def death_and_drops(self) -> None:
        """Dodge until the death grab, accept 0xC538, sweep drops to targets after 0xC5DA."""
        assert self.fighter is not None
        f, sweep_start, fall = self.fighter, None, 0
        while True:
            st, o = self.session.state, observe_ridley(self.env)
            fall = fall + 1 if st.vertical_direction == 2 else 0
            bit, want = ridley_bit_set(self.env), self.wanted_drops(st, ridley_drops(self.env))
            if bit and (not want or (sweep_start is not None and self.session.frame - sweep_start > self.targets.sweep_budget)):
                self.log.note(self.session.frame - self.start, "drops_done", E=st.health, S=st.super_missiles, PB=st.power_bombs, left=len(want))
                return
            if o.ai == 0xC538:
                d = "LEFT" if st.samus_x > o.rx + 4 else ("RIGHT" if st.samus_x < o.rx - 4 else None)
                st = self.step((d,) if d and st.vertical_direction == 0 else (), "death_grab")
            elif o.ai in AI_DEATH[1:5]:
                st = self.step((), "death_wait")
            elif o.ai in AI_DEATH[5:] or bit:
                sweep_start = self.session.frame if sweep_start is None else sweep_start
                st = self.step(self.sweep_buttons(st, want, fall), "sweep")
            else:
                btns = f.decide(st, o, fire=False)
                f.prev = o
                st = self.step(btns, "post_kill_dodge")

    def wanted_drops(self, st: SuperMetroidState, drops: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
        t = self.targets
        need = {6: st.power_bombs < t.power_bombs_bonus, 10: st.super_missiles < t.supers, 2: st.health < t.energy_floor, 4: st.health < t.energy_floor}
        return [d for d in drops if need.get(d[0], False)]

    def sweep_buttons(self, st: SuperMetroidState, want: list, fall: int) -> tuple[str, ...]:
        if not want: return ()
        _, tx, ty = min(want, key=lambda d: ({6: 0, 10: 1}.get(d[0], 2), abs(d[1] - st.samus_x) + abs(d[2] - st.samus_y) / 2))
        sx, sy, vd = st.samus_x, st.samus_y, st.vertical_direction
        if sy > 413: return _space_jump_buttons(st, "RIGHT" if sx < 128 else "LEFT", fall)
        dx = max(FLOOR_LO, min(FLOOR_HI, tx)) - sx
        if abs(dx) > 10:
            d = "RIGHT" if dx > 0 else "LEFT"
            return (d, "B") if vd == 0 else ((d, "A") if ty < sy - 16 and vd == 1 else (d,))
        if ty < sy - 10:
            if vd == 0: return ("A",)
            d = "RIGHT" if dx > 3 else ("LEFT" if dx < -3 else None)
            return ((d,) if d else ()) + (("A",) if vd == 1 else ())
        return ("RIGHT",) if dx > 2 else (("LEFT",) if dx < -2 else ())

    def exit_left(self) -> SuperMetroidState:
        """Space-Jump high over the x48..72 pit to the dry ledge, shoot the door, walk through."""
        if self.session.state.selected_item != 0: self.step(("Y",), "exit_beam")
        fall = 0
        for k in range(720):
            st = self.session.state
            if st.room_id == ROOM_RIDLEY_TANK: return self.settle()
            if st.game_state != 8: self.step((), "exit_door"); continue
            sx, sy, vd = st.samus_x, st.samus_y, st.vertical_direction
            fall = fall + 1 if vd == 2 else 0
            if sy > 412 and sx < 80 and st.movement_type != MV_SPIN:
                self.step((("RIGHT",) if sx < 50 else ("A",)) if vd == 0 else (("LEFT", "A") if vd == 1 else (("LEFT",) if sy < 380 else ())), "exit_pit"); continue
            if sx <= 44 and sy <= 398:
                btns: tuple[str, ...] = ("LEFT", "R") if st.movement_type == MV_SPIN else (("LEFT",) if not st.facing_left else (("LEFT", "X") if k % 6 == 0 else ("LEFT", "B")))
            elif sy > 412 or sx <= 82 or st.movement_type == MV_SPIN:
                if st.movement_type == MV_SPIN:
                    btns = ("LEFT", "A") if ((vd != 2 or 3 <= fall <= 15) if sy > 350 else (vd == 2 and 9 <= fall <= 16)) else ("LEFT",)
                else:
                    btns = _space_jump_buttons(st, "LEFT", fall)
            else:
                btns = ("LEFT", "B") if vd == 0 else ("LEFT",)
            self.step(btns, "exit")
        raise TimeoutError(f"ridley_autopilot: left door not reached: {self.session.state}")

    def settle(self) -> SuperMetroidState:
        for _ in range(400):
            st = self.session.state
            if st.room_id == ROOM_RIDLEY_TANK and st.game_state == 8 and not st.door_transition:
                self.log.outcome = "exit_settled"
                self.log.note(self.session.frame - self.start, "settled", E=st.health, M=st.missiles, S=st.super_missiles, PB=st.power_bombs)
                if st.power_bombs < self.targets.power_bombs or st.super_missiles < self.targets.supers:
                    self.log.outcome = "exit_settled_resource_deficit"
                    self.log.note(self.session.frame - self.start, "resource_deficit", PB=st.power_bombs, S=st.super_missiles, need_PB=self.targets.power_bombs, need_S=self.targets.supers)
                return st
            self.step((), "tank_settle")
        raise TimeoutError(f"ridley_autopilot: 0xB698 did not settle: {self.session.state}")


def play_ridley_autopilot(session: ControllerSession, **kwargs: Any) -> SuperMetroidState:
    """Skill ``norfair.ridley_autopilot``: Ridley room from any in-room state to settled 0xB698."""
    ap = RidleyAutopilot(session, **kwargs)
    session.ridley_autopilot_log = ap.log  # type: ignore[attr-defined]
    try:
        return ap.run()
    except Exception:
        ap.log.outcome = ap.log.outcome if ap.log.outcome != "running" else "failed"
        raise


def play_ridley_autopilot_reactive(session: ControllerSession) -> SuperMetroidState:
    """Same dispatcher with the benchmark fast path disabled (coverage / A-B mode)."""
    return play_ridley_autopilot(session, allow_fast_path=False)


# Unified adaptive Ridley search solver (replaces siloed prkd_ridley.py).

_SEARCH_ACT_CACHE: dict[tuple[str, ...], Any] = {}
_SEARCH_MASK_CACHE: dict[tuple[str, ...], int] = {}
_PROJ_DIR_VEC: tuple[tuple[int, int, int], ...] = (
    (0, -1, 1), (1, -1, 2), (1, 0, 1), (1, 1, 2), (0, 1, 1),
    (0, 1, 1), (-1, 1, 2), (-1, 0, 1), (-1, -1, 2), (0, -1, 1),
)


def _sact(*btns: str) -> Any:
    if btns not in _SEARCH_ACT_CACHE:
        _SEARCH_ACT_CACHE[btns] = snes_action(*btns)
    return _SEARCH_ACT_CACHE[btns]


def _smask(*btns: str) -> int:
    m = _SEARCH_MASK_CACHE.get(btns)
    if m is None:
        m = _SEARCH_MASK_CACHE[btns] = sum(1 << i for i, v in enumerate(_sact(*btns)[:12]) if v)
    return m


def _live_ram(env: Any) -> Any:
    wram = getattr(env, "wram", None)
    return wram if wram is not None else env.get_ram()


def _restore_state(env: Any, blob: bytes) -> None:
    if env.em.set_state(blob) is False:
        raise RuntimeError("ridley_search: restore failed")


def _ru16(ram: Any, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _read_ridley_obs(env: Any) -> tuple[int, ...]:
    r = _live_ram(env)
    rx, ry, ridley_flash = _ru16(r, 0x0F7A), _ru16(r, 0x0F7E), _ru16(r, 0x0F9C)
    eq, cd, pcnt = _ru16(r, 0x09A6), _ru16(r, 0x0CCC), _ru16(r, 0x0CCE)
    sup_fl = mis_fl = beam_fl = 0
    if eq == BEAM_WAVE_ONLY_MASK and cd == 2 and pcnt > 0:
        beam_fl = min(pcnt * 300, 1200)
    elif pcnt > 0:
        for i in range(5):
            dmg = _ru16(r, 0x0C2C + 2 * i)
            if dmg <= 0:
                continue
            dx, dy = rx - _ru16(r, 0x0B64 + 2 * i), ry - _ru16(r, 0x0B78 + 2 * i)
            if abs(dx) + abs(dy) > 200:
                continue
            pdir = _ru16(r, 0x0C04 + 2 * i) & 0x0F
            if pdir < 10:
                ux, uy, nsq = _PROJ_DIR_VEC[pdir]
                if dx * ux + dy * uy < -28 or abs(dx * uy - dy * ux) > (92 if nsq == 2 else 66):
                    continue
            ptype = _ru16(r, 0x0C18 + 2 * i)
            if (ptype & 0x0F00) == 0x0200:
                sup_fl = max(sup_fl, 600)
            elif (ptype & 0x0F00) == 0x0100:
                mis_fl += 100
            elif ridley_flash == 0 and (ptype & 0x0010) and dmg >= 150:
                beam_fl = max(beam_fl, min(dmg, 900))
    pb_fl = 200 if (_ru16(r, 0x0CEE) != 0 and _ru16(r, 0x0CEA) < 28000 and _ru16(r, 0x0F8C) > 0 and _ru16(r, 0x0FA8) >= AI_INTRO_MAX) else 0
    cap = 1200 if (eq == BEAM_WAVE_ONLY_MASK and cd == 2) else (1000 if (eq & BEAM_PLASMA_BIT) else 800)
    return (
        _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), _ru16(r, 0x09C2), _ru16(r, 0x09C6),
        _ru16(r, 0x09CA), _ru16(r, 0x09CE), int(r[0x09D2]), _ru16(r, 0x0A1C),
        _ru16(r, 0x0A1E), int(r[0x0B36]), _ru16(r, 0x0CD0), cd,
        _ru16(r, 0x0F8C), _ru16(r, 0x0FA8), rx, ry,
        _ru16(r, 0x0998), _ru16(r, 0x09A2), min(sup_fl + mis_fl + beam_fl + pb_fl, cap),
    )


def ensure_beams_equipped(session: ControllerSession, target_mask: int | None = None) -> int:
    """Cleanly equip best collected beams (Plasma 0x100B if owned, else Spazer 0x1007) via Pause."""
    if target_mask is None:
        collected = read_wram_u16(session.env, 0x09A8)
        target_mask = BEAM_PLASMA_MASK if (collected & BEAM_PLASMA_BIT) else BEAM_SPAZER_MASK
    return equip_beams_via_pause(session, target_mask, label="ridley_search:equip_beams")


def ensure_wave_only_beams(session: ControllerSession, label: str = "wave_only_beams") -> int:
    """Cleanly toggle Ice/Spazer off via Pause Equipment screen so equipped_beams == 0x1001 (0f no-op if already set)."""
    if (read_wram_u16(session.env, 0x09A8) & BEAM_WAVE_ONLY_MASK) != BEAM_WAVE_ONLY_MASK:
        return 0
    return equip_beams_via_pause(session, BEAM_WAVE_ONLY_MASK, exact=True, label=f"{label}:wave_only")


def _ridley_aim_dir(sx: int, sy: int, rx: int, ry: int, face: int) -> str | None:
    dx, dy_diag, dy_h = rx - sx, (sy - 20) - ry, (sy - 14) - ry
    if abs(dx) <= 48 and ry < sy - 4:
        return "UP"
    if dy_diag > 2 and (dx * face) > 0 and abs(abs(dx) - dy_diag) <= 56:
        return "DIAG"
    if (dx * face) > 0 and abs(dy_h) <= 46:
        return "H"
    return None


def _fire_charge_btns(aim: str, pose: int, *, run_prefix: tuple[str, ...] = ()) -> tuple[tuple[str, ...], bool]:
    if aim == "UP":
        return (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
    if aim == "DIAG":
        return (run_prefix + ("R",), True) if pose in DIAG_UP_POSES else (run_prefix + ("R", "X"), False)
    return (run_prefix, True)


def _run_ridley_macro(
    env: Any, macro_id: int, n_frames: int, *, super_floor: int = 0, missile_floor: int = 0,
    pb_floor: int = 0, wave_sba: bool = False,
) -> tuple[list[tuple[str, ...]], bool, bool]:
    """Execute one DPS-first adaptive combat macro (or Wave SBA Phase-1 macro) for ``n_frames``."""
    seq: list[tuple[str, ...]] = []
    prev_x = fired_chg = False
    wram, step_mask = getattr(env, "wram", None), getattr(env.em, "step_mask", None)
    for k in range(n_frames):
        r = wram if wram is not None else env.get_ram()
        if _ru16(r, 0x09C2) <= 0 or int(r[0x0998]) in (0x13, 0x14, 0x15, 0x16):
            return seq, False, False
        rai = _ru16(r, 0x0FA8)
        if rai in AI_DEATH:
            return seq, True, True
        sx, sy, rx, ry = _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), _ru16(r, 0x0F7A), _ru16(r, 0x0F7E)
        sel, pose, vd, mv = int(r[0x09D2]), _ru16(r, 0x0A1C), int(r[0x0B36]), int(r[0x0A1F])
        facing_left = (_ru16(r, 0x0A1E) & 0xFF) == 4
        chg, cd, rhp = _ru16(r, 0x0CD0), _ru16(r, 0x0CCC), _ru16(r, 0x0F8C)
        supers, missiles, pbs = _ru16(r, 0x09CA), _ru16(r, 0x09C6), _ru16(r, 0x09CE)
        if wave_sba and pbs <= pb_floor and cd == 0 and _ru16(r, 0x0CCE) == 0 and _ru16(r, 0x0CEE) == 0:
            return seq, True, True
        want_left, face, dx = rx < sx, (-1 if facing_left else 1), rx - sx
        aim = _ridley_aim_dir(sx, sy, rx, ry, face)
        turn_dir = "LEFT" if want_left else "RIGHT"
        dead_boss = rhp == 0 and rai >= AI_INTRO_MAX and rai not in AI_STEER_PEN
        morphed = pose in (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41, 0x79, 0x7A, 0x7B, 0x7C)
        sba_orbs = wave_sba and cd == 2 and _ru16(r, 0x0CCE) > 0
        btns: tuple[str, ...]

        if morphed and (macro_id != 11 or wave_sba):
            btns = ("UP", "Y") if sel != 0 else ("UP",)
        elif wave_sba and sba_orbs and macro_id in (0, 1, 2, 9, 11):
            # Home all 4 orbiting Wave SBA orbs straight into Ridley (full jump height) so cd unlocks in ~30f!
            tx_o = max(76, min(200, rx))
            d_o = ("LEFT" if tx_o < sx else "RIGHT") if abs(tx_o - sx) > 8 else None
            want_j = (ry < sy - 28) and (vd == 0 or vd == 1) and macro_id in (1, 2, 9, 11)
            btns = ((d_o, "B") if (d_o and not want_j) else ((d_o,) if d_o else ())) + (("A",) if want_j else ())
        elif wave_sba and (pbs > pb_floor or sba_orbs) and macro_id < 12:
            # Charge Wave SBA (sel=3 + hold X -> chg 0..120) when Ridley is reachable (avoid firing at ry<220 ceiling hover!).
            if sba_orbs:
                d = ("LEFT" if sx > 72 else "RIGHT") if macro_id in (3, 5, 7) else ("RIGHT" if sx < 204 else "LEFT")
                btns = (d, "B", "A") if (macro_id in (7, 8) and vd == 0) else (d, "B")
            elif sel != 3:
                sel_k: tuple[str, ...] = ((("Y",) if sel > 3 else ("SELECT",)) if k % 2 == 0 else ())
                if macro_id in (3, 4, 5, 6):
                    d = ("LEFT" if sx > 76 else "RIGHT") if macro_id in (3, 5) else ("RIGHT" if sx < 200 else "LEFT")
                    btns = (d, "B") + sel_k
                elif macro_id == 10:
                    btns = ("UP",) + sel_k
                else:
                    tx_s = max(84, min(192, rx + (28 if rx < 128 else -28)))
                    btns = ((("LEFT" if tx_s < sx else "RIGHT", "B") if abs(tx_s - sx) > 10 else ()) + sel_k)
            elif chg == 0 and (ry < 220 or rai in (0xB2F3, 0xB3EC, 0xB3F8)):
                # Wait for Ridley to descend from ceiling before starting 120f SBA charge!
                d = ("LEFT" if sx > 80 else "RIGHT") if macro_id in (3, 5, 7) else (("RIGHT" if sx < 196 else "LEFT") if macro_id in (4, 6, 8) else ("LEFT" if rx < sx - 12 else ("RIGHT" if rx > sx + 12 else None)))
                btns = (d, "B") if d else ()
            elif chg >= 116 and ry < sy - 30 and macro_id in (1, 2, 9, 11):
                d_s = ("LEFT" if rx < sx - 8 else ("RIGHT" if rx > sx + 8 else None))
                btns = ((d_s,) if d_s else ()) + ("UP",) + (("A",) if (vd == 0 or vd == 1) else ()) + ("X",)
            elif macro_id in (3, 4, 5, 6):
                d = ("LEFT" if sx > 74 else "RIGHT") if macro_id in (3, 5) else ("RIGHT" if sx < 202 else "LEFT")
                btns = (d, "B", "X") if (((d == "LEFT") == facing_left) and mv != MV_MOONWALK) else (d, "X")
            elif macro_id in (7, 8):
                d = ("LEFT" if sx > 78 else "RIGHT") if macro_id == 7 else ("RIGHT" if sx < 198 else "LEFT")
                btns = (d, "B", "A", "X") if vd == 0 else ((d, "R", "A", "X") if (vd == 1 and k < 9) else (d, "R", "X"))
            elif macro_id == 9:
                btns = ("UP", "A", "X") if (vd == 0 or (vd == 1 and k < 6)) else ("UP", "X")
            elif macro_id == 10:
                btns = ("UP", "X")
            else:
                tx_s = max(80, min(196, rx if (chg >= 96 or macro_id == 11) else rx + (32 if rx < 128 else -32)))
                if abs(tx_s - sx) > 10:
                    d = "LEFT" if tx_s < sx else "RIGHT"
                    btns = (d, "B", "X") if (((d == "LEFT") == facing_left) and mv != MV_MOONWALK) else (d, "X")
                else:
                    btns = ("X",)
        elif macro_id == 0:  # Unconditional UP charge + fire (or floor center x=128 when rhp==0)
            if dead_boss:
                btns = (("LEFT" if sx > 132 else "RIGHT", "B") if abs(sx - 128) > 6 else ())
            elif sel != 0:
                btns = ("Y",)
            elif not fired_chg and chg >= 60:
                btns, fired_chg = _fire_charge_btns("UP", pose)
            else:
                btns = ("UP", "X")
        elif macro_id == 1:  # Stationary Best-Aim + unconditional fire (or floor [106..150] grab when rhp==0)
            if dead_boss:
                tx_g = max(106, min(150, rx))
                btns = (("LEFT" if tx_g < sx else "RIGHT", "B") if abs(tx_g - sx) > 6 else ())
            elif sel != 0:
                btns = ("Y",)
            elif (want_left != facing_left or mv == MV_MOONWALK) and chg <= 2:
                btns = (turn_dir,)
            elif not fired_chg and chg >= 60:
                if aim == "UP":
                    btns, fired_chg = _fire_charge_btns("UP", pose)
                elif aim == "H" or (want_left == facing_left and abs((sy - 14) - ry) <= 44):
                    btns, fired_chg = (), True
                elif want_left == facing_left:
                    btns, fired_chg = _fire_charge_btns("DIAG", pose)
                else:
                    btns, fired_chg = _fire_charge_btns("UP", pose)
            elif not fired_chg and chg >= 58:
                btns = ("UP", "X") if aim == "UP" else (("R", "X") if (want_left == facing_left and abs((sy - 14) - ry) > 44) else ("X",))
            else:
                btns = ("UP", "X") if (abs(dx) <= 44 and ry < sy - 4) else ("R", "X")
        elif macro_id == 2:  # Smart Line-Up + Charge Fire (or direct floor rx grab when rhp==0)
            if dead_boss:
                tx_g = max(76, min(200, rx))
                btns = (("LEFT" if tx_g < sx else "RIGHT", "B") if abs(tx_g - sx) > 6 else ())
            elif sel != 0:
                btns = ("Y",)
            elif not fired_chg and chg >= 60 and aim is not None:
                btns, fired_chg = _fire_charge_btns(aim, pose)
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            else:
                dy_d = max(0, (sy - 20) - ry)
                cands_x = [max(78, min(198, rx))]
                if dy_d > 10 and (want_left == facing_left or chg <= 2):
                    cands_x.extend((max(78, min(198, rx - dy_d)), max(78, min(198, rx + dy_d))))
                tx = min(cands_x, key=lambda cx: abs(cx - sx))
                if abs(tx - sx) > 10:
                    d = "LEFT" if tx < sx else "RIGHT"
                    ok_f = ((d == "LEFT") == facing_left) and mv != MV_MOONWALK
                    btns = (d, "B", "X") if ok_f else ((d, "B") if chg <= 2 else (d, "X"))
                elif abs(dx) <= 44 and ry < sy - 4:
                    btns = ("UP", "X")
                elif (want_left != facing_left or mv == MV_MOONWALK) and chg <= 2:
                    btns = (turn_dir,)
                else:
                    btns = ("R", "X")
        elif macro_id in (3, 4):  # Run LEFT / RIGHT + charge + seamless UP/DIAG/H fire
            d = ("LEFT" if sx > 78 else "RIGHT") if macro_id == 3 else ("RIGHT" if sx < 198 else "LEFT")
            ok_f = ((d == "LEFT") == facing_left) and mv != MV_MOONWALK
            if dead_boss:
                btns = (d, "B")
            elif sel != 0:
                btns = ("Y", d)
            elif not fired_chg and chg >= 60 and aim is not None:
                btns, fired_chg = _fire_charge_btns(aim, pose, run_prefix=(d, "B") if ok_f else ())
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else (((d, "B", "R", "X") if ok_f else ("R", "X")))
            elif ok_f:
                btns = (d, "B", "R", "X") if (chg >= 48 and (dx * face) > 0) else (d, "B", "X")
            else:
                btns = (d, "B") if chg <= 2 else (d, "X")
        elif macro_id in (5, 6):  # Emergency sprint LEFT / RIGHT
            d = ("LEFT" if sx > 72 else "RIGHT") if macro_id == 5 else ("RIGHT" if sx < 204 else "LEFT")
            keep_x = sel == 0 and ((d == "LEFT") == facing_left) and mv != MV_MOONWALK
            if keep_x and not fired_chg and chg >= 60 and aim is not None:
                btns, fired_chg = _fire_charge_btns(aim, pose, run_prefix=(d, "B"))
            else:
                btns = (d, "B", "X") if keep_x else (d, "B")
        elif macro_id in (7, 8):  # Break-spin jump LEFT / RIGHT (full horizontal speed + zero charge stall)
            d = ("LEFT" if sx > 78 else "RIGHT") if macro_id == 7 else ("RIGHT" if sx < 198 else "LEFT")
            hx = ("X",) if sel == 0 else ()
            if sel == 0 and not fired_chg and chg >= 60 and aim is not None:
                btns, fired_chg = _fire_charge_btns(aim, pose)
            elif sel == 0 and not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else (d, "R", "X")
            elif vd == 0:
                btns = (d, "B", "A") + hx
            elif vd == 1 and k < 10:
                btns = ((d, "R", "A") + hx) if sel == 0 else (d, "A")
            else:
                btns = ((d, "R") + hx) if sel == 0 else (d,)
        elif macro_id == 9:  # Non-spin jump UP + air drift + Charge fire (or low-y hop grab when rhp==0)
            if dead_boss:
                if abs(dx) > 14:
                    btns = (turn_dir, "A") if (ry >= 325 and (vd == 0 or (vd == 1 and k < 5))) else (turn_dir, "B")
                elif ry >= 325 and (vd == 0 or (vd == 1 and k < 5)):
                    btns = ("A",)
                else:
                    btns = ()
            elif sy > 413:
                d = "RIGHT" if sx < 136 else "LEFT"
                btns = (d, "A") if (vd != 2 and k < 10) else (d,)
            elif sel != 0:
                btns = ("Y", "A") if k < 3 else ("Y",)
            elif not fired_chg and chg >= 60 and aim is not None and (vd != 0 or k >= 2):
                btns, fired_chg = _fire_charge_btns(aim, pose)
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            elif vd == 0 and k < 2:
                btns = ("UP", "A", "X")
            else:
                drift = (turn_dir,) if (vd != 0 and abs(dx) > 22 and (want_left == facing_left or chg <= 3)) else ()
                btns = drift + (("UP", "A", "X") if (vd == 1 and k < 7) else ("UP", "X"))
        elif macro_id == 10:  # Crouch + charge (fires H/DIAG when aimed & ready)
            if sel != 0:
                btns = ("Y", "DOWN")
            elif not fired_chg and chg >= 60 and aim in ("H", "DIAG"):
                btns, fired_chg = _fire_charge_btns(aim, pose)
            else:
                btns = ("DOWN", "X")
        elif macro_id == 11:  # Opportunistic Power Bomb (200 dmg + clears fireballs) or DIAG jump + Charge fire
            pb_active = _ru16(r, 0x0CEE) != 0
            if not pb_active and pbs > pb_floor and rhp >= 200 and rai >= AI_INTRO_MAX and not dead_boss and ry > 210 and abs(dx) < 140:
                if not morphed:
                    btns = (("DOWN",) if k % 2 == 0 else ()) + (("Y",) if (sel > 3 and k % 2 == 0) else (("SELECT",) if (sel != 3 and k % 2 == 0) else ()))
                elif sel != 3:
                    btns = (("Y",) if sel > 3 else ("SELECT",)) if k % 2 == 0 else ()
                else:
                    btns = ("X",)
            elif morphed:
                btns = ("UP", "Y") if sel != 0 else ("UP",)
            elif sel != 0:
                btns = ("Y",)
            elif not fired_chg and chg >= 60 and aim is not None:
                btns, fired_chg = _fire_charge_btns(aim, pose)
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            else:
                btns = ("R", "A", "X") if ((vd == 0 and k < 2) or (vd == 1 and k < 7)) else ("R", "X")
        elif macro_id == 12:  # Rapid-fire Super / Missile aim-first (only when has_ammo)
            want_w = 2 if supers > super_floor else (1 if missiles > missile_floor else 0)
            if want_w == 0:
                btns = ("Y",) if sel != 0 else ("UP", "X")
            elif sel != want_w:
                btns, prev_x = ((("Y",) if sel > want_w else ("SELECT",)) if k % 2 == 0 else ()), False
            elif aim == "UP":
                btns, prev_x = (("UP", "X"), True) if (pose in UP_POSES and cd == 0 and not prev_x) else (("UP",), False)
            elif want_left != facing_left:
                btns, prev_x = (turn_dir,), False
            elif aim == "DIAG":
                btns, prev_x = (("R", "X"), True) if (pose in DIAG_UP_POSES and cd == 0 and not prev_x) else (("R",), False)
            elif aim == "H":
                btns, prev_x = (("X",), True) if (cd == 0 and not prev_x) else ((), False)
            else:
                btns, prev_x = (("LEFT", "B") if (dx < -24 and sx > 78) else (("RIGHT", "B") if (dx > 24 and sx < 198) else ("R",))), False
        else:  # macro_id == 13: Jump + Super/Missile volley (only when has_ammo)
            want_w = 2 if supers > super_floor else (1 if missiles > missile_floor else 0)
            if want_w == 0:
                btns = ("Y", "A") if (sel != 0 and k < 4) else ("UP", "X")
            elif sel != want_w:
                btns, prev_x = ((("Y",) if sel > want_w else ("SELECT",)) if k % 2 == 0 else ()), False
            elif vd == 0 and k < 3:
                btns, prev_x = ((turn_dir, "A") if want_left != facing_left else ("UP", "A")), False
            elif abs(dx) > 36 and want_left != facing_left:
                btns, prev_x = ((turn_dir, "A") if (vd == 1 and k < 8) else (turn_dir,)), False
            else:
                am = "UP" if abs(dx) <= 36 else "R"
                btns, prev_x = ((am, "X"), True) if (cd == 0 and not prev_x) else (((am, "A") if (vd == 1 and k < 8) else (am,)), False)

        if step_mask is not None:
            step_mask(_smask(*btns))
        else:
            env.em.set_button_mask(_sact(*btns), 0)
            env.em.step()
        seq.append(btns)

    r = wram if wram is not None else env.get_ram()
    alive = _ru16(r, 0x09C2) > 0 and int(r[0x0998]) not in (0x13, 0x14, 0x15, 0x16)
    done = alive and (_ru16(r, 0x0FA8) in AI_DEATH or (wave_sba and _ru16(r, 0x09CE) <= pb_floor and _ru16(r, 0x0CCC) == 0 and _ru16(r, 0x0CCE) == 0 and _ru16(r, 0x0CEE) == 0))
    return seq, alive, done


def _eval_ridley_obs(obs: tuple[int, ...], *, has_plasma: bool = False, wave_sba: bool = False) -> float:
    sx, sy, hp, _m, _s, _pb, sel, pose, _, _, chg, cd, rhp, rai, rx, ry, _, _ = obs[:18]
    in_flight = obs[18] if len(obs) > 18 else 0
    if hp <= 0:
        return -1e9
    if rai in AI_DEATH:
        return 1e7 + hp * 80.0
    acid_pen = 1100.0 if sy > 415 else 0.0
    grab_pen = 1600.0 if (pose in GRABBED_POSES or (rai in AI_GRAB_CHAIN and sy < 395)) else 0.0
    edge_pen = 100.0 if (sx < 76 or sx > 200) else 0.0
    dist = abs(rx - sx) + abs(ry - sy)
    prox_pen = (72 - dist) * 2.5 if (dist < 72 and hp < 75 and not (wave_sba and cd == 2)) else 0.0
    hp_score = (hp * 130.0 - 2500.0) if hp < 31 else (hp * 130.0 if hp < 34 else (4420.0 + (hp - 34) * 14.0 if hp < 65 else 4854.0 + (hp - 65) * 4.0))
    if rhp == 0 and rai >= AI_INTRO_MAX:
        if rai in AI_STEER_PEN:
            return 90_000.0 + hp_score - acid_pen - edge_pen
        grab_rdy = 2500.0 if rai in (0xB321, 0xBAB7) else 0.0
        return 340_000.0 + hp_score + grab_rdy - dist * 6.0 - abs(rx - 128) * 2.0 - acid_pen - edge_pen
    if wave_sba:
        chg_bonus = min(chg, 120) * 30.0 if (sel == 3 and _pb > 0) else (220.0 if (sel == 2 and _s > 0) else (130.0 if (sel == 1 and _m > 0) else 0.0))
        orb_home = (-300.0 - dist * 4.5) if (cd == 2 and in_flight > 0) else 0.0
        return (18000 - rhp) * 5.0 + in_flight * (3.5 if cd == 2 else 4.7) + hp_score + chg_bonus + orb_home - acid_pen - grab_pen - edge_pen - prox_pen
    chg_bonus = min(chg, 60) * (57.5 if has_plasma else 24.25) if sel == 0 else (0.0 if has_plasma else (220.0 if (sel == 2 and _s > 0) else (130.0 if (sel == 1 and _m > 0) else 0.0)))
    stall_pen = min(max(0, chg - 60), 25) * 28.0 if sel == 0 else 0.0
    return (18000 - rhp) * 5.0 + in_flight * 4.7 + hp_score + chg_bonus - stall_pen - acid_pen - grab_pen - edge_pen - prox_pen


# Ridley AI the fight should not choose (sm_rev ``Ridley_Func_8..13`` swoop, ``Ridley_Func_5/6`` hover):
AI_STEER_PEN: dict[int, float] = {
    **dict.fromkeys((0xB441, 0xB455, 0xB493, 0xB4D1, 0xB516, 0xB554, 0xB594), 4000.0),
    **dict.fromkeys((0xB3EC, 0xB3F8), 2000.0),
}


def _step_raw(env: Any, btns: tuple[str, ...] = ()) -> None:
    step_mask = getattr(env.em, "step_mask", None)
    if step_mask is not None:
        step_mask(_smask(*btns))
    else:
        env.em.set_button_mask(_sact(*btns), 0)
        env.em.step()


def _summarize_drops(
    drops: list[tuple[int, int, int]], r: Any, *, target_pbs: int = 4, target_supers: int = 1, target_energy: int = 145,
) -> tuple[int, int, int, int]:
    """Return `(tot_pb, tot_s, pred_e, min_east_x)` for Ridley death drops against current RAM."""
    cur_e, max_e, cur_s, max_s, cur_pb, max_pb = (
        _ru16(r, 0x09C2), _ru16(r, 0x09C4), _ru16(r, 0x09CA), _ru16(r, 0x09CC), _ru16(r, 0x09CE), _ru16(r, 0x09D0),
    )
    tot_pb = min(max_pb, cur_pb + sum(1 for k, _, _ in drops if k == DROP_POWER_BOMB))
    tot_s = min(max_s, cur_s + sum(1 for k, _, _ in drops if k == DROP_SUPER_MISSILE))
    pred_e = min(max_e, cur_e + 20 * sum(1 for k, _, _ in drops if k == DROP_BIG_ENERGY) + 5 * sum(1 for k, _, _ in drops if k == DROP_SMALL_ENERGY))
    xs = (
        sorted((x for k, x, _ in drops if k == DROP_POWER_BOMB), reverse=True)[:max(0, min(target_pbs, tot_pb) - cur_pb)]
        + sorted((x for k, x, _ in drops if k == DROP_SUPER_MISSILE), reverse=True)[:max(0, min(target_supers, tot_s) - cur_s)]
        + sorted((x for k, x, _ in drops if k == DROP_BIG_ENERGY), reverse=True)[:max(0, (min(target_energy, pred_e) - cur_e + 19) // 20)]
    )
    return tot_pb, tot_s, pred_e, min(xs, default=180)


def _measure_c538_and_drops(env: Any) -> tuple[int, int, int, int, int]:
    """Step worker env from ``0xC538`` to ``0xC551`` for exact carry frames, drop counts, and east-ness."""
    r, c538 = _live_ram(env), 0
    while _ru16(r, 0x0FA8) == 0xC538 and c538 < 180:
        _step_raw(env)
        c538 += 1
        r = _live_ram(env)
    if _ru16(r, 0x0FA8) != 0xC551:
        return c538, 0, 0, _ru16(r, 0x09C2), 64
    drops = predict_c551_drops(
        _ru16(r, 0x05E5), energy=_ru16(r, 0x09C2), max_energy=_ru16(r, 0x09C4),
        reserve=_ru16(r, 0x09D6), max_reserve=_ru16(r, 0x09D4),
        missiles=_ru16(r, 0x09C6), max_missiles=_ru16(r, 0x09C8),
        supers=_ru16(r, 0x09CA), max_supers=_ru16(r, 0x09CC),
        power_bombs=_ru16(r, 0x09CE), max_power_bombs=_ru16(r, 0x09D0),
    )
    return (c538, *_summarize_drops(drops, r, target_energy=132))


def _ridley_kill_rank(
    total_c551: int, hp: int, n_pb: int, n_s: int, pred_e: int, min_x: int, *, steer: bool,
) -> tuple[int, int, int, int]:
    """Unified endgame kill ranking: fast 0xC551 arrival, safe E>=132/S>=1/PB>=4 drops, east-clustered drops."""
    if steer:
        if hp >= 32 and n_pb >= 4 and n_s >= 1 and pred_e >= 132:
            tier = 0
        elif hp >= 32 and n_pb >= 4:
            tier = 1
        elif hp >= 32 and n_pb >= 3:
            tier = 2
        else:
            tier = 3
        west_pen = max(0, 165 - min_x) // 3
    else:
        tier, west_pen = (0 if hp >= 50 else 1), 0
    return (tier, total_c551 + west_pen, -min(n_pb, 4), -pred_e)


def _ridley_slot_expand(
    task: tuple[int, Any, tuple[int, int] | None, int | None, str | None, int, int, int, int, int, bool],
) -> tuple[int, bytes | None, list[tuple[int, tuple[int, ...], bool, int, int, int, int, int, int]]]:
    node_idx, src, last_step, dst_slot, slots_path, chunk, super_floor, missile_floor, pb_floor, n_macros, wave_sba = task
    env = worker_env()
    slots = None if slots_path is None else StateSlots.attach(slots_path)
    restore = (lambda b: _restore_state(env, b)) if slots is None else (lambda s: slots.load(env, s))
    restore(src)
    if last_step is not None:
        _run_ridley_macro(env, last_step[0], last_step[1], super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=wave_sba)
    if slots is None:
        blob: bytes | None = src if last_step is None else env.em.get_state()
        node: Any = blob
    else:
        blob, node = None, dst_slot
        slots.copy(src, dst_slot) if (last_step is None and src != StateSlots.SEED) else slots.save(env, dst_slot)
    r0 = _live_ram(env)
    has_ammo = _ru16(r0, 0x09CA) > super_floor or _ru16(r0, 0x09C6) > missile_floor
    out = []
    first = True
    for mid in range(n_macros):
        if not has_ammo and mid >= 12:
            continue
        if not first:
            restore(node)
        first = False
        seq, alive, killed = _run_ridley_macro(env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=wave_sba)
        if not alive:
            continue
        obs = _read_ridley_obs(env)
        c538, n_pb, n_s, pred_e, min_x = _measure_c538_and_drops(env) if (killed and obs[13] in AI_DEATH) else (0, 0, 0, 0, 180)
        out.append((mid, obs, killed, len(seq), c538, n_pb, n_s, pred_e, min_x))
    return node_idx, blob, out


def _ridley_eff_rhp(obs: tuple[int, ...], chg_eff_w: float, steer: bool, *, hi_pen: bool = True, wave_sba: bool = False) -> float:
    pen = (AI_STEER_PEN.get(obs[13], 0.0) / 4.0) if steer else 0.0
    if obs[12] == 0 and obs[13] >= AI_INTRO_MAX:
        if obs[13] in AI_STEER_PEN:
            return 400.0 + pen
        dist_g = abs(obs[14] - obs[0]) + abs(obs[15] - obs[1])
        return (-600.0 if obs[13] in (0xB321, 0xBAB7) else -360.0) + dist_g * 1.0 + abs(obs[14] - 128) * 0.4 + pen
    if hi_pen and steer and obs[12] > 0 and obs[15] < 220:
        pen += (220 - obs[15]) * 1.5
    if obs[7] in GRABBED_POSES or (obs[13] in AI_GRAB_CHAIN and obs[1] < 395):
        pen += 500.0
    if wave_sba:
        chg_term = (min(obs[10], 120) * 6.0) if (obs[6] == 3 and obs[5] > 0) else 0.0
        cd_pen = (60.0 + (abs(obs[14] - obs[0]) + abs(obs[15] - obs[1])) * 0.6) if (obs[11] == 2 and obs[18] > 0) else 0.0
        return obs[12] - obs[18] * (0.70 if obs[11] == 2 else 0.94) - chg_term + cd_pen + pen
    chg_term = (min(obs[10], 60) * chg_eff_w - min(max(0, obs[10] - 60), 25) * 5.5) if obs[6] == 0 else 0.0
    return obs[12] - obs[18] * 0.94 - chg_term + pen


def _refine_ridley_kill(
    env: Any, pool: Any, backend: str, base_tail_rk: tuple[int, int, int, int],
    *, super_floor: int, missile_floor: int, pb_floor: int, has_plasma: bool, steer: bool,
    width: int = 72, chunk: int = 4, max_steps: int = 90, free_drops: bool = False,
) -> tuple[list[tuple[str, ...]], tuple[int, int, int, int], tuple[int, ...], int, int, int, int, int] | None:
    """Fine 4-frame endgame micro-search from ~220f before kill to cut c538, hit PB>=4, and east-cluster drops."""
    start_state, slots, best, first_kill = env.em.get_state(), None, None, None
    chg_eff_w = 13.0 if has_plasma else 4.85
    try:
        slots, root = make_state_slots(start_state, max(2, width), pool=pool) if backend == "snes9x" else (None, start_state)
        frontier: list[tuple[Any, tuple[int, int] | None, tuple[int, ...]]] = [(root, None, ())]
        for step_idx in range(1, max_steps + 1):
            bank, where = step_idx % 2, None if slots is None else slots.path
            tasks = [(i, s, lm, None if slots is None else slots.slot(bank, i), where, chunk, super_floor, missile_floor, pb_floor, 14, False) for i, (s, lm, _) in enumerate(frontier)]
            cands = []
            for node_idx, blob, children in pool.map(_ridley_slot_expand, tasks, chunksize=1):
                path, cur_node = frontier[node_idx][2], (blob if slots is None else slots.slot(bank, node_idx))
                for mid, obs, killed, tail_f, c538, n_pb, n_s, pred_e, min_x in children:
                    new_path = path + (mid,)
                    if killed:
                        rk = ((0 if obs[2] >= 48 else (1 if obs[2] >= 32 else 2)), (len(new_path) - 1) * chunk + tail_f + c538, -obs[2], 0) if free_drops else _ridley_kill_rank((len(new_path) - 1) * chunk + tail_f + c538, obs[2], n_pb, n_s, pred_e, min_x, steer=steer)
                        if best is None or rk < best[0]:
                            best = (rk, new_path, obs, c538, n_pb, n_s, pred_e, min_x)
                        first_kill = step_idx if first_kill is None else first_kill
                    else:
                        sc = _eval_ridley_obs(obs, has_plasma=has_plasma) - (AI_STEER_PEN.get(obs[13], 0.0) if steer else 0.0)
                        cands.append((sc, cur_node, (mid, chunk), new_path, obs, node_idx))
            if best is not None and first_kill is not None and (
                (best[0][0] == 0 and best[3] <= 18 and (free_drops or not steer or (best[4] >= 4 and best[7] >= 125)) and step_idx >= first_kill + 8)
                or step_idx >= first_kill + 26 or not cands
            ):
                break
            if not cands:
                break
            cands.sort(key=lambda x: x[0], reverse=True)
            next_f, seen, picked = [], {}, set()
            has_safe_e = any(c[4][2] >= 32 for c in cands)

            def _take_r(item: tuple[Any, ...], cap: int) -> bool:
                if len(next_f) >= width or id(item) in picked:
                    return False
                obs = item[4]
                k = (obs[0] // 12, int(_ridley_eff_rhp(obs, chg_eff_w, steer, hi_pen=False)) // 60, obs[2] // 20, obs[1] // 24)
                if seen.get(k, 0) >= cap:
                    return False
                seen[k] = seen.get(k, 0) + 1
                next_f.append((item[1], item[2], item[3]))
                picked.add(id(item))
                return True

            for item in sorted((c for c in cands if c[4][12] == 0 and c[4][13] not in AI_STEER_PEN),
                               key=lambda x: (abs(x[4][0] - 128) + abs(x[4][1] - FLOOR_Y) * 4.0 + abs(x[4][15] - 328) * 0.6, -x[4][2])):
                if (item[4][2] >= 32 or not has_safe_e) and _take_r(item, 2) and len(next_f) >= width // 5:
                    break
            for item in sorted((c for c in cands if c[4][12] == 0 and c[4][13] not in AI_STEER_PEN),
                               key=lambda x: (abs(x[4][0] - max(108, min(148, x[4][14]))) + abs(x[4][1] - FLOOR_Y) * 2.5 + abs(x[4][14] - 128) * 0.5, -x[4][2])):
                if (item[4][2] >= 32 or not has_safe_e) and _take_r(item, 2) and len(next_f) >= (width * 2) // 5:
                    break
            for item in sorted(cands, key=lambda x: (_ridley_eff_rhp(x[4], chg_eff_w, steer, hi_pen=False), -x[4][2], -x[0])):
                if (item[4][2] >= 32 or not has_safe_e) and _take_r(item, 2) and len(next_f) >= (width * 4) // 5:
                    break
            for item in cands:
                if _take_r(item, 2) and len(next_f) >= width:
                    break
            frontier = next_f
    finally:
        if slots is not None:
            slots.close()
    _restore_state(env, start_state)
    if best is None or not (best[0] < base_tail_rk):
        return None
    flat: list[tuple[str, ...]] = []
    for mid in best[1]:
        flat.extend(_run_ridley_macro(env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor)[0])
    _restore_state(env, start_state)
    return flat, best[0], best[2], best[3], best[4], best[5], best[6], best[7]


def _plan_ridley_fight(
    env: Any, *, super_floor: int = 0, missile_floor: int = 0, pb_floor: int = 0,
    width: int = 64, chunk: int = 10, max_chunks: int = 600, jobs: int = 6,
    steer: bool = False, rom_path: str | None = None, wave_sba: bool = False,
    free_drops: bool = False,
) -> list[tuple[str, ...]]:
    """Parallel StateSlots DPS-first macro-beam search + 4f endgame kill/drop micro-refinement."""
    t0, start_state = time.time(), env.em.get_state()
    has_plasma = bool(read_wram_u16(env, 0x09A6) & BEAM_PLASMA_BIT)
    backend = common.state_backend(start_state)
    skip_dsp, n_jobs = backend == "snes9x", max(1, min(jobs, common.rollout_jobs(backend, jobs)))
    resolved_rom = str(Path(rom_path).resolve()) if rom_path else common.env_rom_path(env)
    pool, owned = get_pool((backend, skip_dsp, resolved_rom), n_jobs, common.SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom))
    slots, best_win, first_kill_step = None, None, None
    last_obs: list[tuple[int, ...]] = [_read_ridley_obs(env)]
    chg_eff_w = 13.0 if has_plasma else 4.85
    eff_rhp = lambda obs: _ridley_eff_rhp(obs, chg_eff_w, steer, wave_sba=wave_sba)

    def _bkey(obs: tuple[int, ...]) -> tuple[int, int, int, int, int]:
        c_bin = (obs[10] // 20 if obs[6] == 3 else -1) if wave_sba else (obs[1] // 32 if obs[12] == 0 else (obs[10] // 15 if obs[6] == 0 else -1))
        return (obs[0] // 16, int(eff_rhp(obs)) // 80, obs[2] // 20, c_bin, 1 if obs[18] > 0 else 0)

    try:
        slots, root_node = make_state_slots(start_state, max(2, width), pool=pool) if backend == "snes9x" else (None, start_state)
        frontier: list[tuple[Any, tuple[int, int] | None, tuple[int, ...]]] = [(root_node, None, ())]
        for step_idx in range(1, max_chunks + 1):
            bank, where = step_idx % 2, None if slots is None else slots.path
            tasks = [(idx, src_s, last_s, None if slots is None else slots.slot(bank, idx), where, chunk, super_floor, missile_floor, pb_floor, 14, wave_sba) for idx, (src_s, last_s, _) in enumerate(frontier)]
            cands = []
            for node_idx, blob, children in pool.map(_ridley_slot_expand, tasks, chunksize=1):
                path, cur_node = frontier[node_idx][2], (blob if slots is None else slots.slot(bank, node_idx))
                for mid, obs, killed, tail_f, c538, n_pb, n_s, pred_e, min_x in children:
                    hi_pen = ((220 - obs[15]) * 7.5) if (steer and obs[12] > 0 and obs[15] < 220) else 0.0
                    sc = _eval_ridley_obs(obs, has_plasma=has_plasma, wave_sba=wave_sba) - (AI_STEER_PEN.get(obs[13], 0.0) if steer else 0.0) - hi_pen
                    new_path = path + (mid,)
                    if killed:
                        tot_f = (len(new_path) - 1) * chunk + tail_f + c538
                        if wave_sba:
                            rk = (0 if obs[2] >= 55 else 1, tot_f + obs[12] // 4, -obs[2], obs[12])
                        elif free_drops:
                            rk = (0 if obs[2] >= 48 else (1 if obs[2] >= 32 else 2), tot_f, -obs[2], 0)
                        else:
                            rk = _ridley_kill_rank(tot_f, obs[2], n_pb, n_s, pred_e, min_x, steer=steer)
                        if best_win is None or rk < best_win[0]:
                            best_win = (rk, new_path, obs, c538, n_pb, n_s, pred_e, min_x)
                        first_kill_step = step_idx if first_kill_step is None else first_kill_step
                    else:
                        cands.append((sc, cur_node, (mid, chunk), new_path, obs, node_idx))
            fast_win_ready = (
                best_win is not None and first_kill_step is not None
                and ((wave_sba and step_idx >= first_kill_step + 4) or (
                    not wave_sba and step_idx >= first_kill_step + 5 and best_win[0][0] == 0 and best_win[3] <= 20
                    and (free_drops or not steer or (best_win[4] >= 4 and best_win[7] >= 120))
                ))
            )
            max_wait = 6 if wave_sba else (20 if (best_win is not None and (best_win[0][0] > 0 or best_win[3] > 28)) else 12)
            if best_win is not None and (fast_win_ready or (first_kill_step is not None and step_idx >= first_kill_step + max_wait) or not cands):
                _wrk, win_path, wobs, wc538, wpb, ws, wpe, wmx = best_win
                _restore_state(env, start_state)
                need_ref = (not wave_sba) and steer and (wc538 > 18 or (not free_drops and (wpb < 4 or wmx < 125)))
                split_k = max(0, len(win_path) - max(18, 220 // chunk)) if need_ref else len(win_path)
                prefix_flat: list[tuple[str, ...]] = []
                for mid in win_path[:split_k]:
                    prefix_flat.extend(_run_ridley_macro(env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=wave_sba)[0])
                mid_snap, tail_flat = env.em.get_state(), []
                for mid in win_path[split_k:]:
                    tail_flat.extend(_run_ridley_macro(env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=wave_sba)[0])
                if split_k < len(win_path):
                    _restore_state(env, mid_snap)
                    base_tail_rk = ((0 if wobs[2] >= 48 else (1 if wobs[2] >= 32 else 2)), len(tail_flat) + wc538, -wobs[2], 0) if free_drops else _ridley_kill_rank(len(tail_flat) + wc538, wobs[2], wpb, ws, wpe, wmx, steer=steer)
                    if slots is not None:
                        slots.close()
                        slots = None
                    refined = _refine_ridley_kill(env, pool, backend, base_tail_rk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, has_plasma=has_plasma, steer=steer, free_drops=free_drops)
                    if refined is not None:
                        tail_flat, _rrk, wobs, wc538, wpb, ws, wpe, wmx = refined
                flat = prefix_flat + tail_flat
                _restore_state(env, start_state)
                tag = "SBA-P1" if wave_sba else "KILL"
                print(f"[ridley_search] {tag} planned at chunk {step_idx} ({len(flat)}f, rHP={wobs[12]}, c538={wc538}f, pred PB={wpb} S={ws} E~{wpe} min_x={wmx}, {time.time()-t0:.1f}s): E={wobs[2]} S={wobs[4]} M={wobs[3]} PB={wobs[5]}", flush=True)
                return flat
            if not cands:
                raise RuntimeError(f"ridley_search: all beam branches died at chunk {step_idx}")
            cands.sort(key=lambda x: x[0], reverse=True)
            next_f, next_obs, seen, parent_cnt, picked = [], [], {}, {}, set()
            min_rhp_cur = min(c[4][12] for c in cands)
            e_cut = 52 if wave_sba else (32 if min_rhp_cur <= 3600 else 42)
            has_safe_e, max_per_parent = any(c[4][2] >= e_cut for c in cands), (3 if len(frontier) >= 12 else width)

            def _take(item: tuple[Any, ...], cap: int) -> bool:
                if len(next_f) >= width or id(item) in picked:
                    return False
                obs, p_idx = item[4], item[5]
                if parent_cnt.get(p_idx, 0) >= max_per_parent:
                    return False
                k = _bkey(obs)
                if seen.get(k, 0) >= cap:
                    return False
                seen[k], parent_cnt[p_idx] = seen.get(k, 0) + 1, parent_cnt.get(p_idx, 0) + 1
                next_f.append((item[1], item[2], item[3]))
                next_obs.append(obs)
                picked.add(id(item))
                return True

            hp_quota = max(12, width // 4)
            for item in sorted(cands, key=lambda x: (0 if (steer and x[4][13] in AI_STEER_PEN) else 1, x[4][2], -eff_rhp(x[4]), x[0]), reverse=True):
                if _take(item, 1) and len(next_f) >= hp_quota:
                    break
            if min_rhp_cur == 0:
                live_cap = min(width, len(next_f) + max(4, width // 10))
                for item in sorted((c for c in cands if c[4][12] > 0), key=lambda x: (eff_rhp(x[4]), -x[4][2])):
                    if item[4][2] >= e_cut and _take(item, 1) and len(next_f) >= live_cap:
                        break
            dmg_quota = min(width, len(next_f) + max(24, (width * 3) // 5))
            for item in sorted(cands, key=lambda x: (eff_rhp(x[4]), -x[4][2], -x[0])):
                if (item[4][2] >= e_cut or not has_safe_e) and _take(item, 2) and len(next_f) >= dmg_quota:
                    break
            for item in cands:
                if _take(item, 2) and len(next_f) >= width:
                    break
            frontier, last_obs = next_f, next_obs
            if step_idx % 45 == 0:
                b, hi = min(next_obs, key=lambda o: o[12]), max(next_obs, key=lambda o: o[2])
                print(f"[ridley_search] chunk {step_idx:3d} ({step_idx*chunk:4d}f, {time.time()-t0:4.1f}s): min_rHP={b[12]:5d}(E={b[2]:3d},chg={b[10]:2d},fl={b[18]:3d}) max_E={hi[2]:3d}(rHP={hi[12]:5d}) S={b[4]} M={b[3]}", flush=True)
        if wave_sba and frontier:
            best_idx = min(range(len(last_obs)), key=lambda i: (1 if last_obs[i][11] == 2 else 0, eff_rhp(last_obs[i]), -last_obs[i][2]))
            win_path = frontier[best_idx][2]
            _restore_state(env, start_state)
            flat = [b for mid in win_path for b in _run_ridley_macro(env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=True)[0]]
            _restore_state(env, start_state)
            bo = last_obs[best_idx]
            print(f"[ridley_search] SBA-P1 partial at {max_chunks} ({len(flat)}f, rHP={bo[12]}, E={bo[2]} PB={bo[5]})", flush=True)
            return flat
    finally:
        if slots is not None:
            slots.close()
        if owned and hasattr(pool, "close"):
            pool.close()
            pool.join()
    b = min(last_obs, key=lambda o: o[12])
    raise TimeoutError(f"ridley_search: beam did not kill Ridley in {max_chunks*chunk}f (best rHP={b[12]}, E={b[2]})")


_R_DROP_BTNS = ((), ("LEFT",), ("RIGHT",), ("LEFT", "B"), ("RIGHT", "B"), ("A",), ("LEFT", "A"), ("RIGHT", "A"), ("LEFT", "B", "A"), ("RIGHT", "B", "A"))
_R_DROP_ACTS = tuple(snes_action(*b) for b in _R_DROP_BTNS)
_R_DROP_MASKS = tuple(_smask(*b) for b in _R_DROP_BTNS)


def _ridley_drop_expand(task: tuple[int, Any, int | None, int | None, str | None, int]) -> tuple[int, bytes | None, list[tuple[int, tuple[Any, ...]]]]:
    idx, src, last_ci, dst_slot, slots_path, chunk = task
    env = worker_env()
    slots = None if slots_path is None else StateSlots.attach(slots_path)
    restore = (lambda b: _restore_state(env, b)) if slots is None else (lambda s: slots.load(env, s))
    restore(src)
    if last_ci is not None:
        for _ in range(chunk):
            _step_raw(env, _R_DROP_BTNS[last_ci])
    if slots is None:
        blob: bytes | None = src if last_ci is None else env.em.get_state()
        node: Any = blob
    else:
        blob, node = None, dst_slot
        slots.copy(src, dst_slot) if (last_ci is None and src != StateSlots.SEED) else slots.save(env, dst_slot)
    out = []
    for ci, btns in enumerate(_R_DROP_BTNS):
        if ci > 0: restore(node)
        for _ in range(chunk):
            _step_raw(env, btns)
        r = _live_ram(env)
        if _ru16(r, 0x0998) != 8 or _ru16(r, 0x09C2) <= 0: continue
        out.append((ci, (_ru16(r, 0x0AF6), _ru16(r, 0x0AFA), _ru16(r, 0x09C2), _ru16(r, 0x09C6), _ru16(r, 0x09CA), _ru16(r, 0x09CE), 1 if ridley_bit_set(env) else 0, int(r[0x0B36]), tuple(ridley_drops(env)))))
    return idx, blob, out


def _sweep_ridley_drops_targeted(
    session: ControllerSession, *, need_e: int = 132, need_m: int = 0, need_s: int = 1,
    need_pb: int = 3, stage_x: int = 128, exit_x: int = 196, exit_y: int = 405,
    width: int = 72, chunk: int = 4, max_frames: int = 160,
) -> bool:
    """StateSlots beam sweep over Ridley's death burst: holds ``stage_x`` until 0xC600 then sweeps to ``exit_x``."""
    env, start = session.env, session.env.em.get_state()
    backend = common.state_backend(start)
    skip_dsp, resolved_rom = backend == "snes9x", common.env_rom_path(env)
    n_jobs = max(1, min(6, common.rollout_jobs(backend, 6)))
    pool, owned = get_pool((backend, skip_dsp, resolved_rom), n_jobs, common.SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom))
    slots, best_win, best_win_depth = None, None, None
    try:
        slots, root = make_state_slots(start, max(2, width), pool=pool) if backend == "snes9x" else (None, start)
        frontier: list[tuple[Any, int | None, tuple[int, ...], bool]] = [(root, None, (), False)]
        for depth in range(1, max_frames // chunk + 1):
            bank, where = depth % 2, None if slots is None else slots.path
            batch = [(i, n[0], n[1], None if slots is None else slots.slot(bank, i), where, chunk) for i, n in enumerate(frontier)]
            cands = []
            for i, blob, children in pool.map(_ridley_drop_expand, batch, chunksize=1):
                path, seen_d, cur_node = frontier[i][2], frontier[i][3], (blob if slots is None else slots.slot(bank, i))
                for ci, (sx, sy, e, m, s, pb, bit, vd, drops) in children:
                    new_path, now_seen, avail = path + (ci,), seen_d or bool(drops), {k for k, _, _ in drops}
                    done = (
                        (pb >= need_pb or DROP_POWER_BOMB not in avail) and (s >= need_s or DROP_SUPER_MISSILE not in avail)
                        and (e >= need_e or (DROP_SMALL_ENERGY not in avail and DROP_BIG_ENERGY not in avail)) and (m >= need_m or DROP_MISSILE not in avail)
                    )
                    if bit and sy <= 412 and (now_seen or depth * chunk >= 56) and (done or not drops):
                        deficit = max(0, need_pb - pb) * 200 + max(0, need_s - s) * 150 + max(0, need_m - m) * 20 + max(0, need_e - e) * 3
                        rk = (deficit, depth * chunk + abs(exit_x - sx) // 2, -min(pb, need_pb), -e)
                        if best_win is None or rk < best_win[0]:
                            best_win = (rk, new_path)
                            if best_win_depth is None: best_win_depth = depth
                        continue
                    sc = min(pb, need_pb) * 600.0 + pb * 15.0 + min(s, need_s) * 450.0 + s * 10.0 + min(e, need_e) * 10.0 + e * 0.5 + min(m, need_m) * 35.0 - (600.0 if sy > 413 else 0.0)
                    need_k = {k for k, ok in ((6, pb < need_pb), (10, s < need_s), (2, e < need_e), (4, e < need_e), (8, m < need_m)) if ok}
                    want = [(dx, dy) for k, dx, dy in drops if k in need_k]
                    if not bit or not now_seen:
                        sc -= (abs(stage_x - sx) + abs(370 - sy) * 0.5) * 4.0
                    elif want:
                        tgt = min(want, key=lambda p: p[0]) if exit_x > 136 else max(want, key=lambda p: p[0])
                        sc -= (abs(tgt[0] - sx) + abs(tgt[1] - sy) * 0.6) * 1.5
                    else:
                        sc -= (abs(exit_x - sx) + abs(exit_y - sy) * 0.6) * 4.0
                    key = (sx // 10, sy // 14, vd, min(pb, need_pb), min(s, need_s), min(m, need_m) // 2 if need_m else 0, min(e, need_e) // 20)
                    cands.append((sc, key, (cur_node, ci, new_path, now_seen)))
            if best_win is not None and best_win_depth is not None and depth >= best_win_depth + (1 if best_win[0][0] == 0 else 3): break
            cands.sort(key=lambda c: -c[0])
            next_f, seen, cells = [], set(), {}
            for _sc, key, node in cands:
                cell = (key[0] // 3, key[3], key[4])
                if key in seen or cells.get(cell, 0) >= max(4, width // 5): continue
                seen.add(key); cells[cell] = cells.get(cell, 0) + 1; next_f.append(node)
                if len(next_f) >= width: break
            frontier = next_f
            if not frontier: break
    finally:
        if slots is not None: slots.close()
        if owned and hasattr(pool, "close"): pool.close(); pool.join()
    _restore_state(env, start)
    if best_win is None: return False
    for ci in best_win[1]:
        for _ in range(chunk): session.step(_R_DROP_ACTS[ci], "ridley_search:drop_sweep")
    return True


def _hi_jump_pit_escape(st: SuperMetroidState) -> tuple[str, ...]:
    sx, vd, d = st.samus_x, st.vertical_direction, ("RIGHT" if st.samus_x < 136 else "LEFT")
    if vd == 0:
        return ("RIGHT",) if sx < 52 else (("LEFT",) if sx > 220 else (d, "A"))
    return (d, "A") if vd == 1 else (d,)


def _pause_c5da_wave_only(
    session: ControllerSession, *, target_pbs: int, target_supers: int, target_energy: int, stage_east: bool,
) -> tuple[int, int, int, int]:
    """Pause to ``0x1001`` inside ``0xC5DA`` (-61f fade overlap) & sweep delay ``d`` (0 extra f) for east-clustered drops."""
    env, snap = session.env, session.env.em.get_state()
    best: tuple[tuple[int, int, int, int, int], int, tuple[int, int, int, int]] | None = None
    for d in range(48):
        _restore_state(env, snap)
        for _ in range(d):
            _step_raw(env)
        _equip_pause_rows(env, lambda *b: _step_raw(env, b), BEAM_WAVE_ONLY_MASK, exact=True)
        for _ in range(240):
            if ridley_bit_set(env):
                break
            _step_raw(env)
        _step_raw(env)
        tot_pb, tot_s, pred_e, min_x = _summarize_drops(ridley_drops(env), _live_ram(env), target_pbs=target_pbs, target_supers=target_supers, target_energy=target_energy)
        rk = (int(tot_pb >= target_pbs and tot_s >= target_supers and pred_e >= target_energy), min(tot_pb, target_pbs), min(tot_s, target_supers), min_x if stage_east else -min_x, pred_e)
        if best is None or rk > best[0]:
            best = (rk, d, (tot_pb, tot_s, pred_e, min_x))
        if rk[0] == 1 and min_x >= 152 and pred_e >= target_energy + 20:
            break
    _restore_state(env, snap)
    d_win, (tot_pb, tot_s, pred_e, min_x) = (best[1], best[2]) if best is not None else (0, (target_pbs, target_supers, target_energy, 180))
    for _ in range(d_win):
        hold(session, 1, reason="ridley_search:c5da_rng")
    _equip_pause_rows(env, lambda *b: hold(session, 1, *b, reason="ridley_search:c5da_wave_only"), BEAM_WAVE_ONLY_MASK, exact=True)
    eff_pbs, eff_s, eff_e = min(target_pbs, tot_pb), min(target_supers, tot_s), min(target_energy, pred_e)
    sx_stage = max(84, min(196, min_x - 6)) if stage_east else 160
    print(f"[ridley_search] 0xC5DA wave_only pause d={d_win}f -> pred PB={eff_pbs} S={eff_s} E~{eff_e} stage_x={sx_stage}", flush=True)
    return eff_pbs, eff_s, eff_e, sx_stage


def _death_and_drops_adaptive(
    session: ControllerSession, *, target_supers: int = 1, target_pbs: int = 4, target_missiles: int = 0,
    target_energy: int = 145, sweep_budget: int = 180, stage_east: bool = True, sweep_at_spawn: bool = False,
    pause_wave_only: bool = False,
) -> SuperMetroidState:
    """Accept Ridley's death grab, optional 0xC5DA wave-only pause + drop manip, sweep at 0xC600, hand off to exit."""
    env, sweep_start, predicted, paused_wo = session.env, None, False, False
    stage_x = 112 if stage_east else 160
    eff_pbs, eff_supers, eff_energy = target_pbs, target_supers, target_energy
    for _ in range(1800):
        st, ai = session.state, read_wram_u16(env, 0x0FA8)
        if not predicted and ai == 0xC551 and not pause_wave_only:
            predicted, r = True, _live_ram(env)
            pdrops = predict_c551_drops(
                _ru16(r, 0x05E5), energy=_ru16(r, 0x09C2), max_energy=_ru16(r, 0x09C4),
                reserve=_ru16(r, 0x09D6), max_reserve=_ru16(r, 0x09D4),
                missiles=_ru16(r, 0x09C6), max_missiles=_ru16(r, 0x09C8),
                supers=_ru16(r, 0x09CA), max_supers=_ru16(r, 0x09CC),
                power_bombs=_ru16(r, 0x09CE), max_power_bombs=_ru16(r, 0x09D0),
            )
            tot_pb, tot_s, pred_e, min_x = _summarize_drops(pdrops, r, target_pbs=target_pbs, target_supers=target_supers, target_energy=target_energy)
            eff_pbs, eff_supers, eff_energy = min(target_pbs, tot_pb), min(target_supers, tot_s), min(target_energy, pred_e)
            if stage_east:
                stage_x = max(84, min(196, min_x - 6))
        if pause_wave_only and not paused_wo and ai == 0xC5DA:
            if st.samus_y > 412 or st.vertical_direction != 0 or not (FLOOR_LO + 8 <= st.samus_x <= FLOOR_HI - 8):
                hold(session, 1, *(_hi_jump_pit_escape(st) if st.samus_y > 412 else moonwalk_steer(st, 136, tol=4, dash=True)), reason="ridley_search:c5da_safe")
                continue
            paused_wo = True
            if read_wram_u16(env, 0x09A6) != BEAM_WAVE_ONLY_MASK:
                eff_pbs, eff_supers, eff_energy, stage_x = _pause_c5da_wave_only(
                    session, target_pbs=target_pbs, target_supers=target_supers, target_energy=target_energy, stage_east=stage_east,
                )
                continue
        if sweep_at_spawn and ai == 0xC5DA:
            if read_wram_u16(env, 0x0FB2) >= 12:
                hold(session, 1, *moonwalk_steer(st, stage_x, tol=2, dash=True), reason="ridley_search:stage_drops")
                continue
            if _sweep_ridley_drops_targeted(
                session, need_e=eff_energy, need_m=target_missiles, need_s=eff_supers,
                need_pb=eff_pbs, stage_x=stage_x, exit_x=204 if stage_east else 84, exit_y=405,
            ) and (session.state.power_bombs >= eff_pbs or not ridley_drops(env)):
                return session.state
            sweep_at_spawn = False
        bit, drops = ridley_bit_set(env), ridley_drops(env)
        need = {6: st.power_bombs < target_pbs, 10: st.super_missiles < target_supers, 2: st.health < target_energy, 4: st.health < target_energy, 8: st.missiles < target_missiles}
        want = [d for d in drops if need.get(d[0], False)]
        stocked = st.power_bombs >= target_pbs and st.super_missiles >= target_supers and st.health >= target_energy and st.missiles >= target_missiles
        if bit and (stocked or not want or (sweep_start is not None and session.frame - sweep_start > sweep_budget)):
            return st
        if st.samus_y > 413:
            hold(session, 1, *_hi_jump_pit_escape(st), reason="ridley_search:pit_out")
            continue
        if ai == 0xC538:
            rx = read_wram_u16(env, 0x0F7A)
            d = "LEFT" if st.samus_x > rx + 4 else ("RIGHT" if st.samus_x < rx - 4 else None)
            hold(session, 1, *((d,) if d and st.vertical_direction == 0 else ()), reason="ridley_search:death_grab")
        elif ai in AI_DEATH[1:5]:
            hold(session, 1, reason="ridley_search:death_wait")
        elif ai in AI_DEATH[5:] or bit:
            if bit and sweep_start is None:
                sweep_start = session.frame
            if not want:
                if stage_east and st.samus_x < 196 and st.vertical_direction == 0:
                    hold(session, 1, "RIGHT", "B", reason="ridley_search:stage_east")
                elif not stage_east and st.samus_x > 110 and st.vertical_direction == 0:
                    hold(session, 1, "LEFT", "B", reason="ridley_search:stage_west")
                else:
                    hold(session, 1, reason="ridley_search:wait_drops")
            else:
                prio = {6: 0, 10: 1, 4: 2, 2: 2, 8: 3}
                _, tx, ty = min(want, key=lambda d: (prio.get(d[0], 4), abs(d[1] - st.samus_x) + abs(d[2] - st.samus_y) * 0.5))
                dx = max(FLOOR_LO, min(FLOOR_HI, tx)) - st.samus_x
                if abs(dx) > 10:
                    d, want_j = ("RIGHT" if dx > 0 else "LEFT"), ty < st.samus_y - 18
                    if st.vertical_direction == 0:
                        hold(session, 1, d, "B", *(("A",) if want_j and abs(dx) < 55 else ()), reason="ridley_search:sweep_x")
                    else:
                        hold(session, 1, d, *(("A",) if want_j and st.vertical_direction == 1 else ()), reason="ridley_search:sweep_air_x")
                elif ty < st.samus_y - 10:
                    d = "RIGHT" if dx > 3 else ("LEFT" if dx < -3 else None)
                    hold(session, 1, *(("A",) if st.vertical_direction == 0 else ((*((d,) if d else ()), *(("A",) if st.vertical_direction == 1 else ())))), reason="ridley_search:sweep_jump")
                else:
                    d = "RIGHT" if dx > 2 else ("LEFT" if dx < -2 else None)
                    hold(session, 1, *((d,) if d else ()), reason="ridley_search:sweep_fine")
        else:
            sx = st.samus_x
            if abs(sx - read_wram_u16(env, 0x0F7A)) < 40:
                d = "RIGHT" if sx < 84 else ("LEFT" if sx > 192 else ("LEFT" if sx < 136 else "RIGHT"))
                hold(session, 1, d, "B", reason="ridley_search:post_kill_dodge")
            else:
                hold(session, 1, reason="ridley_search:post_kill_wait")
    raise TimeoutError(f"ridley_search: death/drops timed out at {session.state}")


def exit_ridley_east_walljump(session: ControllerSession) -> SuperMetroidState:
    """Fused 1-leg wall-jump climb + early-shot east door exit from Ridley's Room (0xB32E) to 0xB37A."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "ridley_exit_east"
    require_room(session, ROOM_RIDLEY, label)
    ensure_beam_ready(session, label=label)
    for _ in range(120):
        st = session.state
        if st.room_id == ROOM_LN_FARMING or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LN_FARMING, settle_frames=300, label=label)
        if st.samus_y <= 412:
            break
        hold(session, 1, *_hi_jump_pit_escape(st), reason=f"{label}_pit")
    st = session.state
    cap122 = 0x10002 + 2 * (6 * 16 + 14)
    if not (st.samus_y <= 146 and st.samus_x >= 214 and st.vertical_direction == 0):
        fused = BeamSpec(
            room=ROOM_RIDLEY,
            guide=((st.samus_x, st.samus_y), (195, 390), (235, 315), (195, 240), (235, 180), (218, 139), (251, 139)),
            chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+A+X", "R+B+X", "R+A+B+X", "R+r+X")),
            goal="door", goal_x=(230, 265), goal_y=(90, 165),
            chunk=3, width=260, per_cell=28, tube=110.0, speed_weight=12.0,
            max_drop=120, miss_cost=16.0, footing_quota=0.25, max_frames=180, extra_frames=12,
            watch=((cap122, 0x1000), (0x0CCE, 1)),
            reward=((cap122, 0x1000, 8, 160.0), (cap122, 0x1000, 0, 260.0)),
        )
        try:
            return play_door_leg(session, (fused,), ROOM_LN_FARMING, label=f"{label}_fused", keep=10)
        except TimeoutError:
            leg1 = BeamSpec(
                room=ROOM_RIDLEY, guide=((st.samus_x, st.samus_y), (195, 390), (235, 315), (195, 240), (235, 180), (224, 135)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+A+X", "R+B+X"),
                goal="region", goal_x=(208, 244), goal_y=(108, 145), goal_grounded=False,
                chunk=3, width=220, per_cell=24, tube=105.0, max_drop=120, miss_cost=16.0, footing_quota=0.25, max_frames=220,
            )
            play_beam(session, leg1, label=f"{label}_wj")
    st1 = session.state
    leg2 = BeamSpec(
        room=ROOM_RIDLEY, guide=((st1.samus_x, st1.samus_y), (226, 139), (251, 139)),
        chords=("-", "R", "R+B", "R+X", "R+B+X", "R+A", "R+A+X", "R+A+B+X", "L", "L+A", "A"),
        goal="door", goal_x=(230, 265), goal_y=(90, 165), chunk=2, width=120, per_cell=24, tube=72.0, max_frames=140,
    )
    try:
        return play_door_leg(session, (leg2,), ROOM_LN_FARMING, label=f"{label}_door", keep=6)
    except TimeoutError:
        return beam_door_exit(session, ROOM_LN_FARMING, "RIGHT", label=label, shoot_y=(96, 152), keep_y=139, allowed_rooms=(ROOM_RIDLEY, ROOM_LN_FARMING))


def _intro_wave_sba(session: ControllerSession, *, pb_floor: int, label: str, intro_paused: bool = False) -> None:
    """Cast opening 4-orb Wave SBA (1,200 dmg) at x=104 on Ridley's first tangible frame in 0x1001."""
    env, pb0 = session.env, session.state.power_bombs
    if pb0 <= pb_floor or read_wram_u16(env, 0x09A6) != BEAM_WAVE_ONLY_MASK:
        return
    fired_f: int | None = None
    chg_start = 72 if intro_paused else 134
    for k in range(320):
        r = _live_ram(env)
        rai, sx, sy, vd = _ru16(r, 0x0FA8), _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), int(r[0x0B36])
        sel, pb, cd, pcnt = int(r[0x09D2]), _ru16(r, 0x09CE), _ru16(r, 0x0CCC), _ru16(r, 0x0CCE)
        if pb < pb0 and fired_f is None:
            fired_f = k
        if (fired_f is not None and ((cd == 0 and pcnt == 0 and k >= fired_f + 10) or k >= fired_f + 65 or rai >= AI_INTRO_MAX)) or (fired_f is None and rai >= AI_INTRO_MAX):
            return
        tx = 104 if (fired_f is None or k < fired_f + 36) else 136
        tol = 2 if (sy < 405 or vd != 0) else 3
        btns = ["LEFT"] if sx > tx + tol else (["RIGHT"] if sx < tx - tol else [])
        if fired_f is None:
            if sel != 3:
                if k % 2 == 0: btns.append("Y" if sel > 3 else "SELECT")
            elif k >= chg_start or rai >= 0xA389:
                btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_intro_sba")


def play_ridley_search(
    session: ControllerSession, *, exit_room: int = ROOM_LN_FARMING, super_floor: int = 0,
    missile_floor: int = 0, pb_floor: int = 0, width: int = 64, chunk: int = 10,
    max_chunks: int = 600, jobs: int = 6, steer: bool = False, rom_path: str | None = None,
    wave_only: bool = False,
) -> SuperMetroidState:
    """Unified adaptive Ridley solver: Wave SBA Phase-1 (0x1001) + 0x1007 beam fight + 0xC5DA death-pause exit."""
    label, env = "ridley_search", session.env
    require_room(session, ROOM_RIDLEY, label)
    for _ in range(240):
        if session.state.game_state == 8 and not session.state.door_transition:
            break
        hold(session, 1, reason=f"{label}_settle")
    if ridley_bit_set(env):
        return RidleyAutopilot(session, allow_fast_path=False).exit_left() if exit_room == ROOM_RIDLEY_TANK else exit_ridley_east_walljump(session)
    collected, beq = read_wram_u16(env, 0x09A8), read_wram_u16(env, 0x09A6)
    has_plasma = bool(collected & BEAM_PLASMA_BIT)
    can_sba = not has_plasma and (collected & BEAM_WAVE_ONLY_MASK) == BEAM_WAVE_ONLY_MASK
    pbs = session.state.power_bombs
    use_sba = can_sba and beq == BEAM_WAVE_ONLY_MASK and pbs > pb_floor
    resolved_rom = rom_path or (str(getattr(env, "rom_path", "") or "") or None)
    if use_sba:
        intro_paused = False
        if beq != BEAM_WAVE_ONLY_MASK:
            ensure_wave_only_beams(session, label=label)
            intro_paused = True
        _intro_wave_sba(session, pb_floor=pb_floor, label=label, intro_paused=intro_paused)
        _intro_volley(session, super_floor=super_floor, missile_floor=missile_floor, label=label)
        if session.state.power_bombs > pb_floor and read_wram_u16(env, 0x0FA8) not in AI_DEATH:
            # Chain remaining Wave SBAs while Ridley is low/reachable (allow Missiles/Supers while Ridley is at ceiling!).
            for btns in _plan_ridley_fight(
                env, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor,
                width=width, chunk=chunk, max_chunks=max(150, (340 * (session.state.power_bombs - pb_floor)) // max(1, chunk)),
                jobs=jobs, steer=steer, rom_path=resolved_rom, wave_sba=True,
            ):
                hold(session, 1, *btns, reason=f"{label}_sba")
        if read_wram_u16(env, 0x0FA8) not in AI_DEATH and read_wram_u16(env, 0x0F8C) > 0:
            ensure_beams_equipped(session, BEAM_SPAZER_MASK)
    else:
        ensure_beams_equipped(session)
        beq = read_wram_u16(env, 0x09A6)
        if beq & BEAM_PLASMA_BIT:
            missile_floor = max(missile_floor, session.state.missiles)
        _intro_volley(session, super_floor=super_floor, missile_floor=missile_floor, label=label)
    east = exit_room == ROOM_LN_FARMING
    c5da_wave = wave_only and east and not has_plasma and (collected & BEAM_WAVE_ONLY_MASK) == BEAM_WAVE_ONLY_MASK
    if read_wram_u16(env, 0x0FA8) not in AI_DEATH:
        for btns in _plan_ridley_fight(
            env, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor,
            width=width, chunk=chunk, max_chunks=max_chunks, jobs=jobs, steer=steer, rom_path=resolved_rom,
            free_drops=c5da_wave,
        ):
            hold(session, 1, *btns, reason=f"{label}_fight")
    _death_and_drops_adaptive(
        session, target_supers=3 if (east and c5da_wave) else 1, target_pbs=4, target_energy=145,
        target_missiles=0 if east else 10,
        stage_east=east, sweep_at_spawn=(steer and east), pause_wave_only=c5da_wave,
    )
    if c5da_wave and read_wram_u16(env, 0x09A6) != BEAM_WAVE_ONLY_MASK:
        ensure_wave_only_beams(session, label=label)
    return RidleyAutopilot(session, allow_fast_path=False).exit_left() if exit_room == ROOM_RIDLEY_TANK else exit_ridley_east_walljump(session)


INTRO_X, INTRO_LOW_Y = 136, 360


def _shot_lands(env: Any, btns: tuple[str, ...] = ("X",), frames: int = 16, *, hold_btns: tuple[str, ...] = ()) -> bool:
    """Save/restore lookahead: does pressing ``btns`` on frame 0 drop Ridley's HP within ``frames``?"""
    snap, hp0, hit = env.em.get_state(), _ru16(_live_ram(env), 0x0F8C), False
    for k in range(frames):
        _step_raw(env, btns if k == 0 else hold_btns)
        if _ru16(_live_ram(env), 0x0F8C) < hp0:
            hit = True; break
    _restore_state(env, snap)
    return hit


def _intro_volley(session: ControllerSession, *, super_floor: int, missile_floor: int, label: str) -> None:
    """Pre-charge hit #1 on Ridley's first tangible frame, then dump Supers (straight-up Hi-Jump + DIAG-UP chase)."""
    env, beq = session.env, read_wram_u16(session.env, 0x09A6)
    use_precharge = bool(beq & 0x1000) and ((beq & BEAM_SPAZER_MASK) == BEAM_SPAZER_MASK or (beq & BEAM_PLASMA_BIT))
    has_hijump = bool(read_wram_u16(env, 0x09A2) & 0x0100)
    fired_pre, prev_x, placed, chasing_up = not use_precharge, False, False, False
    for _ in range(480):
        r = _live_ram(env)
        rai, ry = _ru16(r, 0x0FA8), _ru16(r, 0x0F7E)
        sx, sy, vd = _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), int(r[0x0B36])
        sel, cd, chg = int(r[0x09D2]), _ru16(r, 0x0CCC), _ru16(r, 0x0CD0)
        want = 2 if _ru16(r, 0x09CA) > super_floor else (1 if _ru16(r, 0x09C6) > missile_floor else 0)
        if fired_pre and want == 0:
            if sel != 0:
                hold(session, 1, "Y", reason=f"{label}_intro")
            return
        if rai >= AI_INTRO_MAX and ry < INTRO_LOW_Y and not chasing_up:
            if has_hijump and want == 2 and ry >= 240:
                chasing_up = True
            else:
                break
        if rai >= AI_INTRO_MAX and (ry < 130 or (chasing_up and vd == 2 and ry < 230)):
            break
        facing_left = (_ru16(r, 0x0A1E) & 0xFF) == 4
        if not fired_pre:
            if vd != 0 or sy < 400:
                d = "LEFT" if sx > INTRO_X + 2 else ("RIGHT" if sx < INTRO_X - 2 else None)
                btns: tuple[str, ...] = (d,) if d else ()
            elif not placed and sx > INTRO_X + 2:
                btns = ("LEFT", "X") if (sel == 0 and facing_left) else ("LEFT",)
            elif not placed and sx < INTRO_X - 2:
                btns = ("RIGHT",)
            elif not facing_left or sel != 0:
                placed, btns = True, (("LEFT",) if not facing_left else ("Y",))
            else:
                placed = True
                ready = rai >= 0xA455 or (rai == 0xA3DF and _ru16(r, 0x0FB0) >= 0x160 - 26)
                if chg >= 60 and ready and _shot_lands(env, (), 14):
                    fired_pre, btns = True, ()
                else:
                    btns = ("X",)
            hold(session, 1, *btns, reason=f"{label}_intro")
            continue
        if chasing_up:
            want_j = (vd == 0 and sy >= 405) or vd == 1
            base = ("R", "A") if want_j else ("R",)
            if sel != want:
                hold(session, 1, *base, *((("Y",) if sel > want else ("SELECT",)) if session.frame % 2 == 0 else ()), reason=f"{label}_intro")
                prev_x = False
            elif cd == 0 and not prev_x and _shot_lands(env, base + ("X",), 22, hold_btns=base):
                hold(session, 1, *base, "X", reason=f"{label}_intro")
                prev_x = True
            elif vd == 2 and sy > 350 and ry < 180:
                break
            else:
                hold(session, 1, *base, reason=f"{label}_intro")
                prev_x = False
            continue
        sel_btn: tuple[str, ...] = ((("Y",) if sel > want else ("SELECT",)) if session.frame % 2 == 0 else ()) if sel != want else ()
        fire: tuple[str, ...] = ()
        if vd != 0 or sy < 400:
            d = "LEFT" if sx > INTRO_X + 2 else ("RIGHT" if sx < INTRO_X - 2 else None)
            btns = (d,) if d else ()
        elif not placed and (sx > INTRO_X + 2 or sx < INTRO_X - 2):
            btns = ("LEFT",) if sx > INTRO_X + 2 else ("RIGHT",)
        elif not facing_left:
            placed, btns = True, ("LEFT",)
        else:
            placed, btns = True, ()
            ready = rai in AI_OPENER or (rai == 0xA3DF and _ru16(r, 0x0FB0) >= 0x160 - 22)
            if want and sel == want and ready and cd == 0 and not prev_x:
                if _shot_lands(env, ("X",), 16):
                    fire = ("X",)
                elif rai in (0xA354, 0xA455, 0xA478) or rai >= AI_INTRO_MAX:
                    if _shot_lands(env, ("R", "X"), 18):
                        fire = ("R", "X")
                        chasing_up = chasing_up or (has_hijump and want == 2 and _ru16(r, 0x09CA) > super_floor + 1)
                    elif has_hijump and want == 2 and ry >= 240:
                        chasing_up = True
                    else:
                        break
        prev_x = bool(fire)
        hold(session, 1, *btns, *(sel_btn if not fire else ()), *fire, reason=f"{label}_intro")


def play_ridley_steer(session: ControllerSession, *, wave_only: bool = False, width: int = 80, **kwargs: Any) -> SuperMetroidState:
    """``play_ridley_search`` with AI-steered fight (opt-in ``wave_only=True`` for 0xC5DA 0x1001 pause)."""
    return play_ridley_search(session, steer=True, wave_only=wave_only, width=width, **kwargs)


def play_ridley_candidates(env: Any, *, max_candidates: int = 2) -> list[tuple[str, Any, bytes]]:
    """Multi-exit provider for R122 Ridley: compares normal 0x1007 exit vs 0xC5DA 0x1001 death-pause."""
    import numpy as np
    from super_metroid.routes.skills.race import RecordingRolloutSession

    snap = env.em.get_state()
    out: list[tuple[str, Any, bytes]] = []
    for tag, wo in (("0x1007", False), ("0x1001_c5da", True))[:max_candidates]:
        env.em.set_state(snap)
        env.data.update_ram()
        rec = RecordingRolloutSession(env)
        try:
            st = play_ridley_steer(rec, wave_only=wo)
        except (RuntimeError, TimeoutError):
            continue
        acts = np.asarray(rec.actions, dtype=np.int8)
        label = f"ridley:{tag}({len(acts)}f,E{st.health}/S{st.super_missiles}/PB{st.power_bombs}/0x{st.equipped_beams:04X})"
        out.append((label, acts, env.em.get_state()))
    env.em.set_state(snap)
    env.data.update_ram()
    return out
