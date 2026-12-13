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
    beam_door_exit,
    ensure_beam_ready,
    moonwalk_steer,
    require_room,
    wait_ordinary_room,
)
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_RIDLEY = 0xB32E
ROOM_RIDLEY_TANK = 0xB698
ROOM_LN_FARMING = 0xB37A
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2

BEAM_PLASMA_BIT = 0x0008
BEAM_SPAZER_MASK = 0x1007  # Wave | Ice | Spazer | Charge
BEAM_PLASMA_MASK = 0x100B  # Wave | Ice | Plasma | Charge
_BEAM_MENU_ROWS: tuple[tuple[int, int], ...] = (
    (0, 0x1000),  # Charge
    (1, 0x0002),  # Ice
    (2, 0x0001),  # Wave
    (3, 0x0004),  # Spazer
    (4, 0x0008),  # Plasma
)
DROP_SMALL_ENERGY = 2
DROP_BIG_ENERGY = 4
DROP_POWER_BOMB = 6
DROP_MISSILE = 8
DROP_SUPER_MISSILE = 10
RIDLEY_DROP_TABLE: tuple[int, ...] = (50, 50, 50, 0, 50, 55)


@dataclass(frozen=True)
class RidleyStrategy:
    """Tunable Super/Missile spray and range-kite parameters."""

    min_range: int = 100
    max_range: int = 220
    jump_range: int = 170
    jump_hold_frames: int = 16
    jump_period: int = 48
    fire_period: int = 3
    max_fight_frames: int = 30_000
    weapon: int = WEAPON_SUPERS


@dataclass(frozen=True)
class RidleyEvidence:
    """Measured result of one development-only Ridley fight attempt."""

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
        return dict(
            start_frame=self.start_frame, body_zero_frame=self.body_zero_frame,
            boss_bit_frame=self.boss_bit_frame, end_frame=self.end_frame,
            peak_body_hp=self.peak_body_hp, min_body_hp=self.min_body_hp,
            action_frames=self.action_frames, final_body_hp=self.final_body_hp,
            boss_bit_set=self.boss_bit_set, outcome=self.outcome,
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


def play_ridley_fight(
    session: ControllerSession, *, strategy: RidleyStrategy = RidleyStrategy(),
) -> RidleyEvidence:
    """Fight Ridley until HP zero, the boss bit, or a bounded timeout."""
    catalog = ridley_catalog()
    start = session.frame
    if session.state.room_id != ROOM_RIDLEY:
        raise RuntimeError(f"Ridley fight expected room 0x{ROOM_RIDLEY:04X}, got 0x{session.state.room_id:04X}")
    ensure_weapon(session, strategy.weapon)
    initial_hp = prev_hp = peak_hp = min_hp = session.state.enemy0_hp
    body_zero_frame: int | None = start if initial_hp == 0 else None
    boss_bit_frame: int | None = None
    for index in range(strategy.max_fight_frames):
        state = session.state
        if boss_defeated_in_state(state, catalog):
            boss_bit_frame = session.frame
            break
        if body_zero_frame is not None:
            break
        names = fight_ridley_action(state, index, strategy)
        hold(session, 1, *names, reason="fight_ridley" if names else "fight_ridley_idle")
        post = session.state
        hp = post.enemy0_hp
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
    return RidleyEvidence(
        start_frame=start, body_zero_frame=body_zero_frame, boss_bit_frame=boss_bit_frame,
        end_frame=session.frame, peak_body_hp=peak_hp, min_body_hp=min_hp,
        action_frames=session.frame - start, final_body_hp=session.state.enemy0_hp,
        boss_bit_set=boss_set, outcome=outcome,
    )


def _xba16(value: int) -> int:
    return ((value & 0xFF) << 8) | ((value >> 8) & 0xFF)


def sm_rng_step(seed: int) -> int:
    """Exact 16-bit Super Metroid PRNG step (`$80:8111`, `$05E5`)."""
    lo = seed & 0xFF
    hi = (seed >> 8) & 0xFF
    p_lo = lo * 5
    p_hi = (hi * 5) & 0xFF
    s_hi = p_hi + ((p_lo >> 8) & 0xFF) + 1
    carry = 1 if s_hi > 0xFF else 0
    val = ((s_hi & 0xFF) << 8) | (p_lo & 0xFF)
    return (val + 0x0011 + carry) & 0xFFFF


def sim_c538_duration(
    rx: int, rx_sub: int, ry: int, ry_sub: int, vx_u16: int, vy_u16: int, *,
    half_x: int = 8, half_y: int = 8, flip_vy_on_grab: bool = False,
) -> int:
    """Simulate ROM `$A6:C538` carry frames to `(128, 328)` before `0xC551` begins."""
    vx = vx_u16 - 0x10000 if vx_u16 >= 0x8000 else vx_u16
    vy = vy_u16 - 0x10000 if vy_u16 >= 0x8000 else vy_u16
    if flip_vy_on_grab:
        vy = -vy
    x32, y32 = (rx << 16) | (rx_sub & 0xFFFF), (ry << 16) | (ry_sub & 0xFFFF)
    rad_x, rad_y = 5 + half_x, 5 + half_y
    for t in range(1, 260):
        ix, iy = x32 >> 16, y32 >> 16
        dx, dy = ix - 128, iy - 328
        if dx < 0:
            q = max(1, (-dx) // 16)
            vx = min(0x500, vx + (0x18 + 2 * q if vx < 0 else q))
        elif dx > 0:
            q = max(1, dx // 16)
            vx = max(-0x500, vx - (0x18 + 2 * q if vx >= 0 else q))
        if dy < 0:
            q = max(1, (-dy) // 16)
            vy = min(0x500, vy + (0x18 + 2 * q if vy < 0 else q))
        elif dy > 0:
            q = max(1, dy // 16)
            vy = max(-0x500, vy - (0x18 + 2 * q if vy >= 0 else q))
        if abs(dx) < rad_x and abs(dy) < rad_y:
            return t
        x32 += vx << 8
        y32 += vy << 8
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
        rng = sm_rng_step(rng)
        roll = rng & 0xFF
        if roll != 0:
            break
    total_e = energy + reserve
    low_e = True if total_e < 30 else (False if total_e >= 50 else low_energy_flag)
    if low_e:
        w12, mask16, rem14 = 100, 0x03, 0xFF
    else:
        w12, mask16, rem14 = 0, 0x08, 0xFF
        if not (energy == max_energy and reserve == max_reserve):
            w12, mask16 = w12 + 100, mask16 | 0x03
        if missiles != max_missiles:
            w12, mask16 = w12 + 50, mask16 | 0x04
        if supers != max_supers:
            rem14, mask16 = rem14 - 50, mask16 | 0x10
        if power_bombs != max_power_bombs:
            rem14, mask16 = rem14 - 55, mask16 | 0x20
    acc, chosen, found = 0, 3, False
    if w12 != 0:
        mt = mask16
        for idx in range(4):
            bit, mt = mt & 1, mt >> 1
            if bit:
                inc = (rem14 * RIDLEY_DROP_TABLE[idx]) // w12
                if acc + inc >= roll:
                    chosen, found = idx, True
                    break
                acc += inc
    if not found:
        mt = mask16 >> 4
        for idx in (4, 5):
            bit, mt = mt & 1, mt >> 1
            if bit:
                if acc + RIDLEY_DROP_TABLE[idx] >= roll:
                    chosen, found = idx, True
                    break
                acc += RIDLEY_DROP_TABLE[idx]
    kind_map = (DROP_SMALL_ENERGY, DROP_BIG_ENERGY, DROP_MISSILE, 0, DROP_SUPER_MISSILE, DROP_POWER_BOMB)
    return rng, kind_map[chosen]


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


def _equip_pause_rows(env: Any, step_fn: Any, desired: int) -> None:
    """Open Pause Equipment screen, enable all beam bits in ``desired``, and unpause."""
    for _ in range(90):
        if parse_env_state(env, mode="nav").game_state == 15:
            break
        step_fn("START")
    for _ in range(10):
        step_fn()
    for _ in range(80):
        if read_wram_u16(env, 0x0727) == 1:
            break
        step_fn("R")
    for _ in range(12):
        step_fn()
    for _ in range(40):
        col = read_wram_u16(env, 0x0755) & 0xFF
        if col == 1:
            break
        for _ in range(4):
            step_fn("RIGHT" if col < 1 else "LEFT")
        for _ in range(4):
            step_fn()
    for row_idx, bit in _BEAM_MENU_ROWS:
        if not (desired & bit) or (read_wram_u16(env, 0x09A6) & bit):
            continue
        for _ in range(40):
            row = read_wram_u16(env, 0x0756) & 0xFF
            if row == row_idx:
                break
            for _ in range(4):
                step_fn("DOWN" if row < row_idx else "UP")
            for _ in range(4):
                step_fn()
        for _ in range(16):
            if read_wram_u16(env, 0x09A6) & bit:
                break
            step_fn("A")
        for _ in range(6):
            step_fn()
    for _ in range(30):
        if parse_env_state(env, mode="nav").game_state != 15:
            break
        step_fn("START")
    for _ in range(120):
        if parse_env_state(env, mode="nav").game_state == 8:
            break
        step_fn()


def ensure_plasma_equipped(env: Any, actions: list[Any]) -> int:
    """Legally equip Plasma (`0x0008`) via Pause Equipment Screen if collected but unequipped."""
    collected, equipped = read_wram_u16(env, 0x09A8), read_wram_u16(env, 0x09A6)
    if not (collected & BEAM_PLASMA_BIT) or (equipped & BEAM_PLASMA_BIT):
        return 0
    start_len = len(actions)

    def _step(*btns: str) -> None:
        act = snes_action(*btns)
        env.step(act)
        actions.append(act)

    _equip_pause_rows(env, _step, BEAM_PLASMA_BIT)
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

    name: str = "safe"
    opener_supers: int = 0
    head_off: int = 40       # hover stance: head side, outside the pogo grab
    far_off: int = 64        # beyond the tail post when the head side is lava
    stance: str = "head"
    margin: int = 6          # danger-field clearance (px)
    horizon: int = 10        # linear prediction frames
    soft_lo: int = 92
    soft_hi: int = 180
    commit_frames: int = 10
    grab_half: int = 20
    cheap_turn_chg: int = 10
    intro_x: int = 168
    spin_escape: bool = False   # measured worse on the quick matrix (2026-11-24)
    escape_lead: int = 4     # spin out when the floor is unsafe within this many frames
    spin_hold: int = 6       # frames A is held (short, low arc under hover height)


PLANS: dict[str, AutopilotPlan] = {
    "ammo_rich": AutopilotPlan("ammo_rich", opener_supers=6),
    "safe": AutopilotPlan("safe"),
    "charge_only": AutopilotPlan("charge_only", opener_supers=0),
    "low_health": AutopilotPlan("low_health", margin=10, horizon=16, stance="tail", far_off=72),
}


def choose_plan(state: SuperMetroidState, *, energy_floor: int = 120, super_reserve: int = 3) -> AutopilotPlan:
    """Strategy from live resources (pure; unit-tested)."""
    if state.health < energy_floor:
        return PLANS["low_health"]
    spare = state.super_missiles - super_reserve
    if spare >= 3:
        return AutopilotPlan("ammo_rich", opener_supers=min(6, spare))
    return PLANS["charge_only"]


@dataclass
class RidleyObs:
    ai: int
    hp: int
    inv: int
    rx: int
    ry: int
    tail: list
    proj: list
    chg: int
    cd: int
    boxes: tuple


def observe_ridley(env: Any) -> RidleyObs:
    from super_metroid.ram import read_bank7e_wram

    w = read_bank7e_wram(env)
    tail = [(int(w[b]) | (int(w[b + 1]) << 8), int(w[b + 2]) | (int(w[b + 3]) << 8))
            for b in (0x202C + 0x14 * i for i in range(7))]
    proj = []
    for s in range(18):
        pid = read_wram_u16(env, 0x1997 + 2 * s)
        if pid and pid not in DROP_IDS:
            proj.append((pid, read_wram_u16(env, 0x1A4B + 2 * s), read_wram_u16(env, 0x1A93 + 2 * s)))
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
        if read_wram_u16(env, 0x1997 + 2 * s) not in DROP_IDS:
            continue
        if read_wram_u16(env, 0x1B47 + 2 * s) == DROP_SPENT_ILIST:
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
    tail_side: int = 0
    commit_x: int | None = None
    commit_t: int = 0
    pending: str | None = None
    supers_fired: int = 0
    sel_toggle: bool = False
    prev_x: bool = False
    opener_open: bool = True
    chg: int = 0
    imminent: float = 99.0
    spin_t: int = 0
    spin_dir: str = "RIGHT"
    fall: int = 0

    def hazards(self, o: RidleyObs) -> list[tuple[float, float, int, int, float, float]]:
        p = self.prev
        bvx, bvy = ((o.rx - p.rx), (o.ry - p.ry)) if p else (0, 0)
        out: list[tuple[float, float, int, int, float, float]] = []
        if o.ai not in AI_DEATH:
            for l, t, r, b in o.boxes:
                out.append((o.rx + (l + r) / 2, o.ry + (t + b) / 2, bvx, bvy, (r - l) / 2, (b - t) / 2))
        if o.ai in AI_HOVER and o.ry >= 250 and self.tail_side:
            out.append((o.rx + self.tail_side * 27, 400, bvx, 0, 10, 30))      # pogo tail post
            out.append((o.rx, 400, bvx, 0, self.plan.grab_half - 5, 30))       # pogo bottom grab
        for i, (tx, ty) in enumerate(o.tail):
            if not (0 < tx < 300 and 0 < ty < 480):
                continue
            vx = vy = 0
            if p and 0 < p.tail[i][0] < 300 and 0 < p.tail[i][1] < 480:
                vx, vy = tx - p.tail[i][0], ty - p.tail[i][1]
            half = TAIL_TIP_HALF if i == 6 else TAIL_SEG_HALF
            out.append((tx, ty, vx, vy, half, half))
        for pid, x, y in o.proj:
            if pid not in FIREBALL_IDS:
                continue
            vx = vy = 0
            for pid2, x2, y2 in (p.proj if p else ()):
                if pid2 == pid and abs(x - x2) + abs(y - y2) < 12:
                    vx, vy = x - x2, y - y2
                    break
            out.append((x, y, vx, vy, FIREBALL_HALF, FIREBALL_HALF))
        return out

    @staticmethod
    def clearance(objs, x: float, y: float, t: int, hy: int = 21) -> float:
        best = 999.0
        for ox, oy, vx, vy, hw, hh in objs:
            c = max(abs(ox + vx * t - x) - (hw + 5), abs(oy + vy * t - y) - (hh + hy))
            best = min(best, c)
        return best

    def path_worst(self, objs, sx: int, face: int, x: int) -> float:
        d = x - sx
        same = d == 0 or (face != 0 and (d > 0) == (face > 0))
        worst = 999.0
        for t in range(self.plan.horizon + 1):
            reach = RUN_V * t if same else max(0, RUN_V * (t - TURN_COST))
            worst = min(worst, self.clearance(objs, sx + max(-reach, min(reach, d)), FLOOR_Y, t))
        return worst

    def floor_choice(self, objs, st: SuperMetroidState, pref: int) -> tuple[int, float]:
        face = 0 if st.movement_type in (MV_MOONWALK, MV_TURN) else (-1 if st.facing_left else 1)
        best = None
        for x in range(FLOOR_LO, FLOOR_HI + 1, 2):
            worst = self.path_worst(objs, st.samus_x, face, x)
            safe = worst >= self.plan.margin
            key = (safe, 0 if safe else min(worst, 40), -abs(x - pref))
            if best is None or key > best[0]:
                best = (key, x, worst)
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
        if abs(sx - tx) <= 2:
            return ("X",)
        d = "LEFT" if tx < sx else "RIGHT"
        if (d == "LEFT") == bool(st.facing_left) and st.movement_type != MV_MOONWALK:
            return (d, "B", "X") if abs(sx - tx) > 24 and 96 <= sx <= 180 else (d, "X")
        if self.chg < self.plan.cheap_turn_chg or self.imminent < 2 or (abs(sx - tx) > 30 and self.chg < 40):
            return (d,)          # release (fires what is charged), turn and run
        return (d, "X")          # moonwalk keeps the charge

    def shot_aim(self, st: SuperMetroidState, o: RidleyObs, crouched: bool) -> str | None:
        sx, sy = st.samus_x, (CROUCH_Y if crouched else st.samus_y)
        face = -1 if st.facing_left else 1
        if st.movement_type == MV_MOONWALK:
            face = -face
        boxes = [(o.rx + l - 4, o.ry + t - 4, o.rx + r + 4, o.ry + b + 4) for l, t, r, b in o.boxes]

        def ray(gx: float, gy: float, dx: float, dy: float) -> bool:
            for k in range(60):
                px, py = gx + dx * 4 * k, gy + dy * 4 * k
                if px < 0 or px > 256 or py < 0:
                    return False
                if any(a <= px <= c and b <= py <= e for a, b, c, e in boxes):
                    return True
            return False

        if boxes and not crouched and ray(sx, sy - 30, 0, -1):
            return "UP"
        if boxes and ray(sx + face * 10, sy - (12 if crouched else 22), face * 0.7071, -0.7071):
            return "DIAG"
        if boxes and ray(sx + face * 12, sy - (4 if crouched else 12), face, 0):
            return "H"
        return None

    def intro(self, st: SuperMetroidState, o: RidleyObs, opener: bool) -> tuple[str, ...]:
        sx, tx = st.samus_x, self.plan.intro_x
        beam = st.selected_item == 0
        if st.vertical_direction != 0:
            d = "LEFT" if sx > tx + 2 else ("RIGHT" if sx < tx - 2 else None)
            return ((d,) if d else ()) + (("X",) if beam else ())
        vulnerable = o.ai in AI_OPENER
        if abs(sx - tx) > 3 and not vulnerable:
            return ("LEFT" if sx > tx else "RIGHT",) + (("X",) if beam else ())
        if not st.facing_left and beam and o.chg < 4:
            return ("LEFT",)
        if not vulnerable:
            return ("X",) if beam else ("Y",)
        if beam and o.chg >= 60:
            aim = self.shot_aim(st, o, False)
            if aim in ("H", "DIAG"):
                return ("R",) if aim == "DIAG" else ()
            return ("X",)
        if not opener:
            return ("X",) if beam else ("Y",)
        if st.selected_item != 2:
            self.sel_toggle = not self.sel_toggle
            return ("SELECT",) if self.sel_toggle else ()
        aim = self.shot_aim(st, o, False)
        if aim is None or o.cd != 0 or self.prev_x:
            self.prev_x = False
            return ()
        self.prev_x = True
        self.supers_fired += 1
        return {"UP": ("UP", "X"), "DIAG": ("R", "X"), "H": ("X",)}[aim]

    def decide(self, st: SuperMetroidState, o: RidleyObs, *, fire: bool = True) -> tuple[str, ...]:
        self.chg = o.chg
        sx = st.samus_x
        if st.pose in GRABBED_POSES:
            if st.selected_item != 0:
                return ("Y",)
            return ("UP",) if o.chg >= 60 and fire else ("UP", "X")
        self.fall = self.fall + 1 if st.vertical_direction == 2 else 0
        if st.samus_y > 413 or (self.fall > 0 and not FLOOR_LO - 8 <= sx <= FLOOR_HI + 8):
            # knocked or thrown into a lava pit: leave it before anything else
            d = "RIGHT" if sx < 136 else "LEFT"
            if st.vertical_direction == 0 and sx < 50:
                return ("RIGHT",)
            if st.vertical_direction == 0 and sx > 220:
                return ("LEFT",)
            return _space_jump_buttons(st, d, self.fall) if st.vertical_direction != 0 else (d, "A")
        opener = (fire and self.supers_fired < self.plan.opener_supers and st.super_missiles > 0
                  and o.ai in AI_OPENER and self.opener_open)
        if o.ai < AI_INTRO_MAX or opener:
            return self.intro(st, o, opener)
        self.opener_open = False
        if st.selected_item != 0:
            return ("Y",)
        xs = [x for x, _ in o.tail if 0 < x < 300]
        if xs:
            self.tail_side = 1 if sum(xs) / len(xs) > o.rx else -1
        hover = o.ai in AI_HOVER or o.ai in AI_DESCENT
        head_x = o.rx - self.tail_side * self.plan.head_off
        far_x = o.rx + self.tail_side * self.plan.far_off
        first, second = (head_x, far_x) if self.plan.stance == "head" else (far_x, head_x)
        lo, hi = self.plan.soft_lo, self.plan.soft_hi
        pref = first if lo <= first <= hi else (second if lo <= second <= hi else max(lo, min(hi, first)))
        objs = self.hazards(o)
        tx, worst = self.floor_choice(objs, st, pref)
        if st.vertical_direction != 0:
            if st.movement_type == MV_SPIN:
                self.spin_t += 1
                d = self.spin_dir if self.spin_t < 40 else ("LEFT" if sx > tx else "RIGHT")
                return (d, "A") if self.spin_t <= self.plan.spin_hold else (d,)
            d = "LEFT" if sx > tx + 2 else ("RIGHT" if sx < tx - 2 else None)
            return (d, "X") if d else ("X",)
        self.spin_t = 0
        if self.plan.spin_escape and worst < 0:
            soon = min(self.clearance(objs, sx, FLOOR_Y, t) for t in range(self.plan.escape_lead + 1))
            if soon < 0:
                left = min(self.clearance(objs, sx - 36, FLOOR_Y - 30, t) for t in range(8))
                right = min(self.clearance(objs, sx + 36, FLOOR_Y - 30, t) for t in range(8))
                if sx < FLOOR_LO + 30:
                    left = -99
                if sx > FLOOR_HI - 30:
                    right = -99
                self.spin_dir = "LEFT" if left > right else "RIGHT"
                return (self.spin_dir, "A")
        crouched = st.pose in CROUCH_POSES
        h = self.plan.horizon
        stand_c = min(self.clearance(objs, sx, FLOOR_Y, t) for t in range(h + 1))
        crouch_c = min(self.clearance(objs, sx, CROUCH_Y, t, hy=16) for t in range(h + 1))
        self.imminent = min(self.clearance(objs, sx, FLOOR_Y, t) for t in range(4))
        want_crouch = worst < self.plan.margin and stand_c < self.plan.margin <= crouch_c
        if fire and o.chg >= 60 and o.inv <= 4 and o.ai not in AI_DEATH:
            aim = self.shot_aim(st, o, crouched or want_crouch)
            if aim == "UP":
                if st.pose in UP_POSES:
                    return ("UP",)
                if not crouched and abs(sx - tx) <= 8:
                    self.pending = "UP"
                    return ("UP", "X")
            elif aim == "DIAG":
                if st.pose in DIAG_UP_POSES or crouched:
                    return ("R",)
                self.pending = "DIAG"
                return ("R", "X")
            elif aim == "H":
                return ("DOWN",) if want_crouch and not crouched else ()
        if self.pending == "UP" and st.pose in UP_POSES and fire:
            self.pending = None
            return ("UP",)
        if self.pending == "DIAG" and st.pose in DIAG_UP_POSES and fire:
            self.pending = None
            return ("R",)
        self.pending = None
        if want_crouch:
            return ("X",) if crouched else ("DOWN", "X")
        if abs(sx - tx) > 2:
            return self.move(st, tx)
        if o.chg < 4 and not crouched:
            want_left = (o.rx < sx) if hover else (sx > 136)
            if want_left != bool(st.facing_left) or st.movement_type == MV_MOONWALK:
                return ("LEFT",) if want_left else ("RIGHT",)
        if crouched:
            return ("X",)
        return ("R", "X") if hover else ("UP", "X")


def _space_jump_buttons(st: SuperMetroidState, direction: str, fall_frames: int) -> tuple[str, ...]:
    """Chained Space Jump toward ``direction`` (re-press A in the fall window)."""
    facing_ok = (direction == "LEFT") == bool(st.facing_left)
    if st.movement_type == MV_SPIN:
        want_a = st.vertical_direction != 2 or 3 <= fall_frames <= 15
        return (direction, "A") if want_a else (direction,)
    if st.vertical_direction == 0:
        if not facing_ok:
            return (direction, "B")
        return (direction, "A") if st.movement_type == 1 else (direction, "B")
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

    power_bombs: int = 4
    power_bombs_bonus: int = 5
    supers: int = 3
    energy_floor: int = 60
    sweep_budget: int = 420


class RidleyAutopilot:
    """Restore-free Ridley room controller from any reachable in-room state."""

    def __init__(self, session: ControllerSession, *, allow_fast_path: bool = True,
                 targets: ResourceTargets = ResourceTargets(), plan: AutopilotPlan | None = None,
                 max_frames: int = 9000) -> None:
        self.session = session
        self.env = session.env  # type: ignore[attr-defined]
        self.allow_fast_path = allow_fast_path
        self.targets = targets
        self.forced_plan = plan
        self.max_frames = max_frames
        self.log = RidleyAutopilotLog()
        self.start = session.frame
        self.fighter: ReactiveFighter | None = None

    # -- plumbing ------------------------------------------------------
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
            self.fighter.supers_fired = old.supers_fired
            self.fighter.opener_open = old.opener_open
            self.fighter.prev = old.prev
            self.fighter.tail_side = old.tail_side
        self.log.note(self.session.frame - self.start, "plan", plan=plan.name, why=why)

    # -- phases --------------------------------------------------------
    def run(self) -> SuperMetroidState:
        st = self.session.state
        if st.room_id == ROOM_RIDLEY_TANK:
            return self.settle()
        if st.room_id != ROOM_RIDLEY:
            raise RuntimeError(f"ridley_autopilot: expected 0xB32E, got 0x{st.room_id:04X}")
        if st.health <= 0 or st.game_state not in (8, 11):
            raise RuntimeError(f"ridley_autopilot: not in ordinary gameplay ({st.game_state}, E{st.health})")
        for _ in range(240):
            if self.session.state.game_state == 8 and not self.session.state.door_transition:
                break
            self.step((), "door_settle")
        if ridley_bit_set(self.env):
            self.log.note(0, "already_cleared")
            return self.exit_left()
        if self.allow_fast_path and self.fast_path():
            return self.settle()
        self.ensure_beam()
        self.fight()
        self.death_and_drops()
        return self.exit_left()

    def ensure_beam(self) -> None:
        beams_eq, beams_col = read_wram_u16(self.env, 0x09A6), read_wram_u16(self.env, 0x09A8)
        if beams_col & BEAM_PLASMA_BIT and not beams_eq & BEAM_PLASMA_BIT and read_wram_u16(self.env, 0x0F8C) > 0:
            buf: list[Any] = []
            owner = self

            class _Shim:
                """Env view whose step goes through the recording session (legal pause inputs)."""

                def __getattr__(shim, name: str) -> Any:
                    return getattr(owner.env, name)

                def step(shim, action: Any) -> None:
                    owner.session.step(action, "ridley_ap:equip_plasma")

            frames = ensure_plasma_equipped(_Shim(), buf)
            self.log.note(self.session.frame - self.start, "equip_plasma", frames=frames)
        if not read_wram_u16(self.env, 0x09A6) & BEAM_PLASMA_BIT:
            self.log.note(self.session.frame - self.start, "no_plasma",
                          beams=f"0x{read_wram_u16(self.env, 0x09A6):04X}")

    def fast_path(self) -> bool:
        """Audited benchmark tape iff the entry fingerprint matches exactly; hand off on divergence."""
        ref_path = FAST_TAPE.with_suffix(".reference.json")
        if not (FAST_TAPE.is_file() and ref_path.is_file()):
            self.log.note(0, "fast_path_unavailable", why="benchmark tape or reference missing")
            return False
        ref = json.loads(ref_path.read_text())
        tape = np.load(FAST_TAPE)["actions"]
        if hashlib.sha256(np.asarray(tape, dtype=np.int8).tobytes()).hexdigest() != ref["tape_sha256"]:
            self.log.note(0, "fast_path_unavailable", why="tape sha mismatch")
            return False
        fp = ridley_fingerprint(self.env)
        diff = {k: (v, fp.get(k)) for k, v in ref["entry_fingerprint"].items() if fp.get(k) != v}
        if diff:
            self.log.note(0, "fast_path_rejected", diff={k: list(v) for k, v in list(diff.items())[:6]})
            return False
        self.log.note(0, "fast_path_engaged", frames=len(tape))
        for i, act in enumerate(tape):
            st = self.session.step(np.asarray(act, dtype=np.int8), "ridley_ap:fast_path")
            self.log.min_energy = min(self.log.min_energy, st.health)
            room, sx, sy, rx, ai = ref["trace"][i]
            if room == ROOM_RIDLEY and (st.samus_x, st.samus_y, read_wram_u16(self.env, 0x0F7A),
                                        read_wram_u16(self.env, 0x0FA8)) != (sx, sy, rx, ai):
                self.log.note(i + 1, "fast_path_divergence", ridley_hp=read_wram_u16(self.env, 0x0F8C))
                return False
            if st.room_id == ROOM_RIDLEY_TANK:
                self.log.note(i + 1, "fast_path_done")
                return True
        return self.session.state.room_id == ROOM_RIDLEY_TANK

    def fight(self) -> None:
        st = self.session.state
        self.set_plan(self.forced_plan or choose_plan(st), "entry")
        low_switched = False
        while True:
            o = observe_ridley(self.env)
            if o.hp == 0 and o.ai >= AI_INTRO_MAX:
                self.log.note(self.session.frame - self.start, "kill", energy=st.health)
                return
            if ridley_bit_set(self.env):
                return
            if not low_switched and self.forced_plan is None and st.health < 120:
                low_switched = True
                self.set_plan(PLANS["low_health"], f"energy {st.health} < 120")
            assert self.fighter is not None
            btns = self.fighter.decide(st, o)
            self.fighter.prev = o
            st = self.step(btns, "fight")

    def death_and_drops(self) -> None:
        """Dodge until the death grab, accept 0xC538, sweep drops to targets after 0xC5DA."""
        assert self.fighter is not None
        f = self.fighter
        sweep_start = None
        fall = 0
        while True:
            st = self.session.state
            o = observe_ridley(self.env)
            fall = fall + 1 if st.vertical_direction == 2 else 0
            bit = ridley_bit_set(self.env)
            drops = ridley_drops(self.env)
            want = self.wanted_drops(st, drops)
            if bit and (not want or (sweep_start is not None
                                     and self.session.frame - sweep_start > self.targets.sweep_budget)):
                self.log.note(self.session.frame - self.start, "drops_done", E=st.health,
                              S=st.super_missiles, PB=st.power_bombs, left=len(want))
                return
            if o.ai == 0xC538:
                d = "LEFT" if st.samus_x > o.rx + 4 else ("RIGHT" if st.samus_x < o.rx - 4 else None)
                st = self.step((d,) if d and st.vertical_direction == 0 else (), "death_grab")
            elif o.ai in AI_DEATH[1:5]:
                st = self.step((), "death_wait")
            elif o.ai in AI_DEATH[5:] or bit:
                if sweep_start is None:
                    sweep_start = self.session.frame
                st = self.step(self.sweep_buttons(st, want, fall), "sweep")
            else:
                btns = f.decide(st, o, fire=False)
                f.prev = o
                st = self.step(btns, "post_kill_dodge")

    def wanted_drops(self, st: SuperMetroidState, drops: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
        t = self.targets
        need = {6: st.power_bombs < t.power_bombs_bonus, 10: st.super_missiles < t.supers,
                2: st.health < t.energy_floor, 4: st.health < t.energy_floor}
        return [d for d in drops if need.get(d[0], False)]

    def sweep_buttons(self, st: SuperMetroidState, want: list, fall: int) -> tuple[str, ...]:
        if not want:
            return ()
        prio = {6: 0, 10: 1}
        kind, tx, ty = min(want, key=lambda d: (prio.get(d[0], 2), abs(d[1] - st.samus_x) + abs(d[2] - st.samus_y) / 2))
        sx, sy, vd = st.samus_x, st.samus_y, st.vertical_direction
        if sy > 413:
            return _space_jump_buttons(st, "RIGHT" if sx < 128 else "LEFT", fall)
        tx = max(FLOOR_LO, min(FLOOR_HI, tx))
        dx = tx - sx
        if abs(dx) > 10:
            d = "RIGHT" if dx > 0 else "LEFT"
            if vd == 0:
                return (d, "B")
            return (d, "A") if ty < sy - 16 and vd == 1 else (d,)
        if ty < sy - 10:
            if vd == 0:
                return ("A",)
            d = "RIGHT" if dx > 3 else ("LEFT" if dx < -3 else None)
            return ((d,) if d else ()) + (("A",) if vd == 1 else ())
        return ("RIGHT",) if dx > 2 else (("LEFT",) if dx < -2 else ())

    def exit_left(self) -> SuperMetroidState:
        """Space-Jump high over the x48..72 pit to the dry ledge, shoot the door, walk through."""
        if self.session.state.selected_item != 0:
            self.step(("Y",), "exit_beam")
        fall = 0
        for k in range(720):
            st = self.session.state
            if st.room_id == ROOM_RIDLEY_TANK:
                return self.settle()
            if st.game_state != 8:
                self.step((), "exit_door")
                continue
            sx, sy, vd = st.samus_x, st.samus_y, st.vertical_direction
            fall = fall + 1 if vd == 2 else 0
            if sy > 412 and sx < 80 and st.movement_type != MV_SPIN:
                # in the left pit: step out from under the ledge, jump straight up, drift left high
                if vd == 0:
                    btns_pit: tuple[str, ...] = ("RIGHT",) if sx < 50 else ("A",)
                else:
                    btns_pit = ("LEFT", "A") if vd == 1 else (("LEFT",) if sy < 380 else ())
                self.step(btns_pit, "exit_pit")
                continue
            if sx <= 44 and sy <= 398:
                if st.movement_type == MV_SPIN:
                    btns: tuple[str, ...] = ("LEFT", "R")
                elif not st.facing_left:
                    btns = ("LEFT",)
                else:
                    btns = ("LEFT", "X") if k % 6 == 0 else ("LEFT", "B")
            elif sy > 412 or sx <= 82 or st.movement_type == MV_SPIN:
                if st.movement_type == MV_SPIN:
                    rise = sy > 350
                    want_a = (vd != 2 or 3 <= fall <= 15) if rise else (vd == 2 and 9 <= fall <= 16)
                    btns = ("LEFT", "A") if want_a else ("LEFT",)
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
                self.log.note(self.session.frame - self.start, "settled", E=st.health, M=st.missiles,
                              S=st.super_missiles, PB=st.power_bombs)
                t = self.targets
                if st.power_bombs < t.power_bombs or st.super_missiles < t.supers:
                    # not silent: the unchanged r278 (-1 PB, -2 S), r279 (-2 PB, Item Cancel needs S),
                    # r284 (-1 PB) joins need PB>=4 and S>=3 out of r271
                    self.log.outcome = "exit_settled_resource_deficit"
                    self.log.note(self.session.frame - self.start, "resource_deficit",
                                  PB=st.power_bombs, S=st.super_missiles, need_PB=t.power_bombs, need_S=t.supers)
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


def _sact(*btns: str) -> Any:
    if btns not in _SEARCH_ACT_CACHE:
        _SEARCH_ACT_CACHE[btns] = snes_action(*btns)
    return _SEARCH_ACT_CACHE[btns]


def _smask(*btns: str) -> int:
    m = _SEARCH_MASK_CACHE.get(btns)
    if m is None:
        row = _sact(*btns)
        bits = 0
        for i, v in enumerate(row[:12]):
            if v:
                bits |= 1 << i
        m = _SEARCH_MASK_CACHE[btns] = bits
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
    rx, ry = _ru16(r, 0x0F7A), _ru16(r, 0x0F7E)
    sup_fl = mis_fl = beam_fl = 0
    if _ru16(r, 0x0CCE) > 0:
        for i in range(5):
            dmg = _ru16(r, 0x0C2C + 2 * i)
            if dmg <= 0:
                continue
            if abs(_ru16(r, 0x0B64 + 2 * i) - rx) + abs(_ru16(r, 0x0B78 + 2 * i) - ry) > 190:
                continue
            ptype = _ru16(r, 0x0C18 + 2 * i)
            if (ptype & 0x0F00) == 0x0200:
                sup_fl = max(sup_fl, 600)
            elif (ptype & 0x0F00) == 0x0100:
                mis_fl = max(mis_fl, 100)
            elif (ptype & 0x0010) and dmg >= 150:
                # Spazer spawns 3 projectiles per volley; only one hit registers on Ridley.
                beam_fl = max(beam_fl, min(dmg, 900))
    cap = 900 if (_ru16(r, 0x09A6) & BEAM_PLASMA_BIT) else 600
    return (
        _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), _ru16(r, 0x09C2), _ru16(r, 0x09C6),
        _ru16(r, 0x09CA), _ru16(r, 0x09CE), int(r[0x09D2]), _ru16(r, 0x0A1C),
        _ru16(r, 0x0A1E), int(r[0x0B36]), _ru16(r, 0x0CD0), _ru16(r, 0x0CCC),
        _ru16(r, 0x0F8C), _ru16(r, 0x0FA8), rx, ry,
        _ru16(r, 0x0998), _ru16(r, 0x09A2), min(sup_fl + mis_fl + beam_fl, cap),
    )


def ensure_beams_equipped(session: ControllerSession, target_mask: int | None = None) -> int:
    """Cleanly equip best collected beams (Plasma 0x100B if owned, else Spazer 0x1007) via Pause."""
    env = session.env
    collected = read_wram_u16(env, 0x09A8)
    if target_mask is None:
        target_mask = BEAM_PLASMA_MASK if (collected & BEAM_PLASMA_BIT) else BEAM_SPAZER_MASK
    desired = collected & target_mask
    if (read_wram_u16(env, 0x09A6) & desired) == desired:
        return 0
    start = session.frame
    _equip_pause_rows(env, lambda *b: hold(session, 1, *b, reason="ridley_search:equip_beams"), desired)
    return session.frame - start


def _ridley_aim_dir(sx: int, sy: int, rx: int, ry: int, face: int) -> str | None:
    dx = rx - sx
    dy_diag = (sy - 20) - ry
    dy_h = (sy - 14) - ry
    if abs(dx) <= 44 and ry < sy - 4:
        return "UP"
    if dy_diag > 2 and (dx * face) > 0 and abs(abs(dx) - dy_diag) <= 50:
        return "DIAG"
    if (dx * face) > 0 and abs(dy_h) <= 42:
        return "H"
    return None


def _run_ridley_macro(
    env: Any,
    macro_id: int,
    n_frames: int,
    *,
    super_floor: int = 0,
    missile_floor: int = 0,
    pb_floor: int = 0,
) -> tuple[list[tuple[str, ...]], bool, bool]:
    """Execute one DPS-first adaptive combat macro for ``n_frames``."""
    seq: list[tuple[str, ...]] = []
    prev_x = False
    fired_chg = False
    wram = getattr(env, "wram", None)
    step_mask = getattr(env.em, "step_mask", None)
    for k in range(n_frames):
        r = wram if wram is not None else env.get_ram()
        hp = _ru16(r, 0x09C2)
        if hp <= 0 or int(r[0x0998]) in (0x13, 0x14, 0x15, 0x16):
            return seq, False, False
        rai = _ru16(r, 0x0FA8)
        if rai in AI_DEATH:
            return seq, True, True

        sx, sy = _ru16(r, 0x0AF6), _ru16(r, 0x0AFA)
        rx, ry = _ru16(r, 0x0F7A), _ru16(r, 0x0F7E)
        sel = int(r[0x09D2])
        pose = _ru16(r, 0x0A1C)
        facing_left = _ru16(r, 0x0A1E) == 4
        vd = int(r[0x0B36])
        mv = int(r[0x0A1F])
        chg, cd = _ru16(r, 0x0CD0), _ru16(r, 0x0CCC)
        supers, missiles, pbs = _ru16(r, 0x09CA), _ru16(r, 0x09C6), _ru16(r, 0x09CE)
        want_left = rx < sx
        face = -1 if facing_left else 1
        dx = rx - sx
        aim = _ridley_aim_dir(sx, sy, rx, ry, face)

        btns: tuple[str, ...]
        turn_dir = "LEFT" if want_left else "RIGHT"
        rhp = _ru16(r, 0x0F8C)
        if macro_id == 0:  # Charge + fire UP (pre-aim at chg>=58)
            if sel != 0:
                btns = ("Y",)
            elif not fired_chg and chg >= 60:
                btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
            else:
                btns = ("UP", "X")
        elif macro_id == 1:  # Stationary Best-Aim / Unconditional DIAG/H + Charge Fire (turn only when chg<=3)
            if sel != 0:
                btns = ("Y",)
            elif (want_left != facing_left or mv == MV_MOONWALK) and chg <= 3:
                btns = (turn_dir,)
            elif not fired_chg and chg >= 60:
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "H" or (want_left == facing_left and abs((sy - 14) - ry) <= 44):
                    btns, fired_chg = (), True
                elif want_left == facing_left:
                    btns, fired_chg = (("R",), True) if pose in DIAG_UP_POSES else (("R", "X"), False)
                else:
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
            elif not fired_chg and chg >= 58:
                if aim == "UP":
                    btns = ("UP", "X")
                elif want_left == facing_left and abs((sy - 14) - ry) > 44:
                    btns = ("R", "X")
                else:
                    btns = ("X",)
            else:
                btns = ("UP", "X") if (abs(dx) <= 40 and ry < sy - 4) else ("R", "X")
        elif macro_id == 2:  # Smart Line-Up + Charge Fire (or low-c538 death-grab seek when rhp==0!)
            if rhp == 0 and rai >= AI_INTRO_MAX and rai not in AI_STEER_PEN:
                # Stand on the floor near (128, 411) under Ridley so 0xBAB7 grabs near (128, 328) -> c538 ~ 10f!
                tx_g = max(104, min(152, rx))
                if abs(tx_g - sx) > 8:
                    d_g = "LEFT" if tx_g < sx else "RIGHT"
                    btns = (d_g, "B")
                else:
                    btns = ()
            elif sel != 0:
                btns = ("Y",)
            elif not fired_chg and chg >= 60 and aim is not None:
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "DIAG":
                    btns, fired_chg = (("R",), True) if pose in DIAG_UP_POSES else (("R", "X"), False)
                else:
                    btns, fired_chg = (), True
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            else:
                dy_d = max(0, (sy - 20) - ry)
                cands_x = [max(78, min(198, rx))]
                if dy_d > 10 and (want_left == facing_left or chg <= 3):
                    cands_x.extend((max(78, min(198, rx - dy_d)), max(78, min(198, rx + dy_d))))
                tx = min(cands_x, key=lambda cx: abs(cx - sx))
                if abs(tx - sx) > 10:
                    d = "LEFT" if tx < sx else "RIGHT"
                    ok_f = ((d == "LEFT") == facing_left) and mv != MV_MOONWALK
                    btns = (d, "B", "X") if ok_f else ((d, "B") if chg <= 3 else (d, "X"))
                elif abs(dx) <= 40 and ry < sy - 4:
                    btns = ("UP", "X")
                elif (want_left != facing_left or mv == MV_MOONWALK) and chg <= 3:
                    btns = (turn_dir,)
                else:
                    btns = ("R", "X")
        elif macro_id in (3, 4):  # Run LEFT/RIGHT + charge + seamless UP/DIAG/H fire!
            d = ("LEFT" if sx > 78 else "RIGHT") if macro_id == 3 else ("RIGHT" if sx < 198 else "LEFT")
            ok_face = ((d == "LEFT") == facing_left) and mv != MV_MOONWALK
            if sel != 0:
                btns = ("Y", d)
            elif not fired_chg and chg >= 60 and aim is not None:
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "DIAG":
                    if pose in DIAG_UP_POSES:
                        btns, fired_chg = ((d, "B", "R") if ok_face else ("R",)), True
                    else:
                        btns = (d, "B", "R", "X") if ok_face else ("R", "X")
                else:
                    btns, fired_chg = ((d, "B") if ok_face else ()), True
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ((d, "B", "R", "X") if ok_face else ("R", "X"))
            elif ok_face:
                btns = (d, "B", "R", "X") if (chg >= 48 and (dx * face) > 0) else (d, "B", "X")
            else:
                btns = (d, "B") if chg <= 3 else (d, "X")
        elif macro_id in (5, 6):  # Emergency sprint LEFT/RIGHT (keeps X when facing ok; fires if chg>=60 & aimed!)
            d = ("LEFT" if sx > 72 else "RIGHT") if macro_id == 5 else ("RIGHT" if sx < 204 else "LEFT")
            keep_x = sel == 0 and ((d == "LEFT") == facing_left) and mv != MV_MOONWALK
            if keep_x and not fired_chg and chg >= 60 and aim is not None:
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "DIAG":
                    btns, fired_chg = ((d, "B", "R"), True) if pose in DIAG_UP_POSES else ((d, "B", "R", "X"), False)
                else:
                    btns, fired_chg = (d, "B"), True
            else:
                btns = (d, "B", "X") if keep_x else (d, "B")
        elif macro_id in (7, 8):  # Spin jump LEFT/RIGHT (breaks spin to fire if chg>=58 & aimed!)
            d = ("LEFT" if sx > 78 else "RIGHT") if macro_id == 7 else ("RIGHT" if sx < 198 else "LEFT")
            hx = ("X",) if sel == 0 else ()
            if sel == 0 and not fired_chg and chg >= 60 and aim is not None:
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "DIAG":
                    btns, fired_chg = (("R",), True) if pose in DIAG_UP_POSES else (("R", "X"), False)
                else:
                    btns, fired_chg = (), True
            elif sel == 0 and not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            elif vd == 0 and k < 4:
                btns = (d, "B", "A") + hx
            elif vd == 1 and k < 12:
                btns = (d, "A") + hx
            else:
                btns = (d,) + hx
        elif macro_id == 9:  # Non-spin jump UP + air drift + Charge fire (or jump grab-seek when rhp==0)
            if rhp == 0 and rai >= AI_INTRO_MAX and rai not in AI_STEER_PEN:
                if abs(dx) > 16:
                    btns = (turn_dir, "A") if (vd == 0 or (vd == 1 and k < 7)) else (turn_dir,)
                elif vd == 0 or (vd == 1 and k < 8):
                    btns = ("A",)
                else:
                    btns = ()
            elif sy > 413:
                d = "RIGHT" if sx < 136 else "LEFT"
                btns = (d, "A") if (vd != 2 and k < 10) else (d,)
            elif sel != 0:
                btns = ("Y", "A") if k < 3 else ("Y",)
            elif not fired_chg and chg >= 60 and aim is not None and (vd != 0 or k >= 2):
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "DIAG":
                    btns, fired_chg = (("R",), True) if pose in DIAG_UP_POSES else (("R", "X"), False)
                else:
                    btns, fired_chg = (), True
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            elif vd == 0 and k < 2:
                btns = ("UP", "A", "X")
            elif vd == 1 and k < 7:
                # Only air-drift in facing direction (or chg<=3): mid-air turn freezes charge for 6f!
                drift = (turn_dir,) if (abs(dx) > 22 and (want_left == facing_left or chg <= 3)) else ()
                btns = drift + ("UP", "A", "X")
            else:
                drift = (turn_dir,) if (vd != 0 and abs(dx) > 22 and (want_left == facing_left or chg <= 3)) else ()
                btns = drift + ("UP", "X")
        elif macro_id == 10:  # Crouch + charge (fires H/DIAG when aimed & ready!)
            if sel != 0:
                btns = ("Y", "DOWN")
            elif not fired_chg and chg >= 60 and aim in ("H", "DIAG"):
                if aim == "DIAG":
                    btns, fired_chg = (("R",), True) if pose in DIAG_UP_POSES else (("R", "X"), False)
                else:
                    btns, fired_chg = (), True
            else:
                btns = ("DOWN", "X")
        elif macro_id == 11:  # Rapid-fire Super / Missile aim-first (dash to close!)
            want_w = 2 if supers > super_floor else (1 if missiles > missile_floor else 0)
            if want_w == 0:
                btns = ("Y",) if sel != 0 else ("UP", "X")
            elif sel != want_w:
                btns, prev_x = ((("Y",) if sel > want_w else ("SELECT",)) if k % 2 == 0 else ()), False
            elif aim == "UP":
                if pose not in UP_POSES:
                    btns, prev_x = ("UP",), False
                elif cd == 0 and not prev_x:
                    btns, prev_x = ("UP", "X"), True
                else:
                    btns, prev_x = ("UP",), False
            elif want_left != facing_left:
                btns, prev_x = (turn_dir,), False
            elif aim == "DIAG":
                if pose not in DIAG_UP_POSES:
                    btns, prev_x = ("R",), False
                elif cd == 0 and not prev_x:
                    btns, prev_x = ("R", "X"), True
                else:
                    btns, prev_x = ("R",), False
            elif aim == "H":
                btns, prev_x = (("X",), True) if (cd == 0 and not prev_x) else ((), False)
            else:
                btns, prev_x = (("LEFT", "B") if (dx < -24 and sx > 78) else (("RIGHT", "B") if (dx > 24 and sx < 198) else ("R",))), False
        elif macro_id == 12:  # Jump + Super/Missile volley (reaches high hover)
            want_w = 2 if supers > super_floor else (1 if missiles > missile_floor else 0)
            if want_w == 0:
                btns = ("Y", "A") if (sel != 0 and k < 4) else ("UP", "X")
            elif sel != want_w:
                btns, prev_x = ((("Y",) if sel > want_w else ("SELECT",)) if k % 2 == 0 else ()), False
            elif vd == 0 and k < 3:
                btns, prev_x = ((turn_dir, "A") if want_left != facing_left else ("UP", "A")), False
            elif abs(dx) > 36 and want_left != facing_left:
                btns, prev_x = ((turn_dir, "A") if (vd == 1 and k < 8) else (turn_dir,)), False
            elif cd == 0 and not prev_x:
                am = "UP" if abs(dx) <= 36 else "R"
                btns, prev_x = (am, "X"), True
            else:
                am = "UP" if abs(dx) <= 36 else "R"
                btns, prev_x = ((am, "A") if (vd == 1 and k < 8) else (am,)), False
        else:  # macro_id == 13: Point-blank PB (when stocked) or non-spin jump DIAG + Charge fire
            if pbs > pb_floor and ry > 300 and abs(dx) < 95:
                if sel != 3:
                    btns = ("SELECT",) if k % 2 == 0 else ()
                elif pose not in (0x1D, 0x41, 0x31, 0x32, 0x79, 0x7A):
                    btns = ("DOWN",) if k % 2 == 0 else ()
                else:
                    btns = ("X",) if k % 3 == 0 else ()
            elif sel != 0:
                btns = ("Y",)
            elif not fired_chg and chg >= 60 and aim is not None:
                if aim == "UP":
                    btns, fired_chg = (("UP",), True) if pose in UP_POSES else (("UP", "X"), False)
                elif aim == "DIAG":
                    btns, fired_chg = (("R",), True) if pose in DIAG_UP_POSES else (("R", "X"), False)
                else:
                    btns, fired_chg = (), True
            elif not fired_chg and chg >= 58 and aim in ("UP", "DIAG"):
                btns = ("UP", "X") if aim == "UP" else ("R", "X")
            elif vd == 0 and k < 2:
                btns = ("R", "A", "X")
            elif vd == 1 and k < 7:
                btns = ("R", "A", "X")
            else:
                btns = ("R", "X")

        if step_mask is not None:
            step_mask(_smask(*btns))
        else:
            env.em.set_button_mask(_sact(*btns), 0)
            env.em.step()
        seq.append(btns)

    r = wram if wram is not None else env.get_ram()
    hp = _ru16(r, 0x09C2)
    alive = hp > 0 and int(r[0x0998]) not in (0x13, 0x14, 0x15, 0x16)
    killed = alive and _ru16(r, 0x0FA8) in AI_DEATH
    return seq, alive, killed


def _eval_ridley_obs(obs: tuple[int, ...], *, has_plasma: bool = False) -> float:
    sx, sy, hp, _m, _s, _pb, sel, pose, _, _, chg, _, rhp, rai, rx, ry, _, _ = obs[:18]
    in_flight = obs[18] if len(obs) > 18 else 0
    if hp <= 0:
        return -1e9
    if rai in AI_DEATH:
        return 1e7 + hp * 80.0
    acid_pen = 1100.0 if sy > 415 else 0.0
    grab_pen = 1600.0 if (pose in GRABBED_POSES or (rai in AI_GRAB_CHAIN and sy < 395)) else 0.0
    edge_pen = 100.0 if (sx < 76 or sx > 200) else 0.0
    dist = abs(rx - sx) + abs(ry - sy)
    prox_pen = (72 - dist) * 2.5 if (dist < 72 and hp < 75) else 0.0
    dead_boss = rhp == 0 and rai >= AI_INTRO_MAX
    if dead_boss:
        kill_bonus = 0.0 if rai in AI_STEER_PEN else 250_000.0
    else:
        kill_bonus = 0.0
    if hp < 34:
        hp_score = hp * 130.0
    elif hp < 65:
        hp_score = 34 * 130.0 + (hp - 34) * 14.0
    else:
        hp_score = 34 * 130.0 + 31 * 14.0 + (hp - 65) * 4.0
    if dead_boss:
        if rai not in AI_STEER_PEN:
            grab_seek = -dist * 6.0 - abs(rx - 128) * 2.0 + (1200.0 if rai in (0xB321, 0xBAB7) else 0.0)
        else:
            grab_seek = 0.0
        return kill_bonus + 90_000.0 + hp_score + grab_seek - acid_pen - edge_pen
    chg_w = 57.5 if has_plasma else 23.25
    chg_bonus = min(chg, 60) * chg_w if sel == 0 else 0.0
    stall_pen = min(max(0, chg - 60), 25) * 12.5 if sel == 0 else 0.0
    return (
        kill_bonus + (18000 - rhp) * 5.0 + in_flight * 4.7 + hp_score + chg_bonus
        - stall_pen - acid_pen - grab_pen - edge_pen - prox_pen
    )


# Ridley AI the fight should not choose (sm_rev ``Ridley_Func_8..13`` swoop, ``Ridley_Func_5/6`` hover):
# a swoop costs ~250f with few hits, about 3.5 charged hits of score.
AI_STEER_PEN: dict[int, float] = {
    **dict.fromkeys((0xB441, 0xB455, 0xB493, 0xB4D1, 0xB516, 0xB554, 0xB594), 4000.0),
    **dict.fromkeys((0xB3EC, 0xB3F8), 2000.0),
}


def _measure_c538_and_drops(env: Any) -> tuple[int, int, int, int]:
    """Step live worker env from ``0xC538`` to ``0xC551`` (inputs ignored while grabbed) for exact duration and drops."""
    step_mask = getattr(env.em, "step_mask", None)
    r = _live_ram(env)
    c538 = 0
    while _ru16(r, 0x0FA8) == 0xC538 and c538 < 180:
        if step_mask is not None:
            step_mask(0)
        else:
            env.em.set_button_mask(_sact(), 0)
            env.em.step()
        c538 += 1
        r = _live_ram(env)
    cur_e = _ru16(r, 0x09C2)
    if _ru16(r, 0x0FA8) != 0xC551:
        return c538, 0, 0, cur_e
    drops = predict_c551_drops(
        _ru16(r, 0x05E5),
        energy=cur_e, max_energy=_ru16(r, 0x09C4),
        reserve=_ru16(r, 0x09D6), max_reserve=_ru16(r, 0x09D4),
        missiles=_ru16(r, 0x09C6), max_missiles=_ru16(r, 0x09C8),
        supers=_ru16(r, 0x09CA), max_supers=_ru16(r, 0x09CC),
        power_bombs=_ru16(r, 0x09CE), max_power_bombs=_ru16(r, 0x09D0),
    )
    n_pb = sum(1 for k, _, _ in drops if k == DROP_POWER_BOMB)
    n_s = sum(1 for k, _, _ in drops if k == DROP_SUPER_MISSILE)
    n_be = sum(1 for k, _, _ in drops if k == DROP_BIG_ENERGY)
    n_se = sum(1 for k, _, _ in drops if k == DROP_SMALL_ENERGY)
    pred_e = min(_ru16(r, 0x09C4), cur_e + 20 * n_be + 5 * n_se)
    return c538, n_pb, n_s, pred_e


def _ridley_slot_expand(
    task: tuple[int, Any, int | None, int | None, str | None, int, int, int, int, int],
) -> tuple[int, bytes | None, list[tuple[int, tuple[int, ...], bool, int, int, int, int, int]]]:
    node_idx, src, last_mid, dst_slot, slots_path, chunk, super_floor, missile_floor, pb_floor, n_macros = task
    env = worker_env()
    slots = None if slots_path is None else StateSlots.attach(slots_path)
    restore = (lambda b: _restore_state(env, b)) if slots is None else (lambda s: slots.load(env, s))
    restore(src)
    if last_mid is not None:
        _run_ridley_macro(env, last_mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor)
    if slots is None:
        blob: bytes | None = src if last_mid is None else env.em.get_state()
        node: Any = blob
    else:
        blob, node = None, dst_slot
        if last_mid is None and src != StateSlots.SEED:
            slots.copy(src, dst_slot)
        else:
            slots.save(env, dst_slot)
    r0 = _live_ram(env)
    has_ammo = _ru16(r0, 0x09CA) > super_floor or _ru16(r0, 0x09C6) > missile_floor
    out = []
    first_macro = True
    for mid in range(n_macros):
        if not has_ammo and mid in (11, 12):
            continue
        if not first_macro:
            restore(node)
        first_macro = False
        seq, alive, killed = _run_ridley_macro(
            env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor,
        )
        if not alive:
            continue
        obs = _read_ridley_obs(env)
        c538 = n_pb = n_s = pred_e = 0
        if killed:
            c538, n_pb, n_s, pred_e = _measure_c538_and_drops(env)
        out.append((mid, obs, killed, len(seq), c538, n_pb, n_s, pred_e))
    return node_idx, blob, out


def _plan_ridley_fight(
    env: Any,
    *,
    super_floor: int = 0,
    missile_floor: int = 0,
    pb_floor: int = 0,
    width: int = 28,
    chunk: int = 10,
    max_chunks: int = 600,
    jobs: int = 6,
    steer: bool = False,
    rom_path: str | None = None,
) -> list[tuple[str, ...]]:
    """Parallel StateSlots DPS-first macro-beam search from post-opener state to Ridley death grab."""
    t0 = time.time()
    start_state = env.em.get_state()
    has_plasma = bool(read_wram_u16(env, 0x09A6) & BEAM_PLASMA_BIT)
    backend = common.state_backend(start_state)
    skip_dsp = backend == "snes9x"
    n_jobs = max(1, min(jobs, common.rollout_jobs(backend, jobs)))
    n_macros = 14
    resolved_rom = str(Path(rom_path).resolve()) if rom_path else common.env_rom_path(env)
    pool, owned = get_pool(
        (backend, skip_dsp, resolved_rom),
        n_jobs,
        common.SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom),
    )
    slots = None
    best_win: tuple[tuple[int, int, int, int], tuple[int, ...], tuple[int, ...], int, int, int, int] | None = None
    first_kill_step: int | None = None
    last_obs: list[tuple[int, ...]] = [_read_ridley_obs(env)]
    chg_eff_w = 13.0 if has_plasma else 4.65

    def eff_rhp(obs: tuple[int, ...]) -> float:
        pen = (AI_STEER_PEN.get(obs[13], 0.0) / 4.0) if steer else 0.0
        if obs[12] == 0 and obs[13] >= AI_INTRO_MAX:
            if obs[13] in AI_STEER_PEN:
                # Never let a swoop kill outrank a live hover branch!
                return 400.0 + pen
            dist_g = abs(obs[14] - obs[0]) + abs(obs[15] - obs[1])
            grab_rdy = -200.0 if obs[13] in (0xB321, 0xBAB7) else 0.0
            return -600.0 + grab_rdy + dist_g * 1.0 + abs(obs[14] - 128) * 0.4 + pen
        if steer and obs[12] > 0 and obs[15] < 220:
            pen += (220 - obs[15]) * 1.5
        if obs[7] in GRABBED_POSES or (obs[13] in AI_GRAB_CHAIN and obs[1] < 395):
            pen += 500.0
        chg_term = (min(obs[10], 60) * chg_eff_w - min(max(0, obs[10] - 60), 25) * 2.5) if obs[6] == 0 else 0.0
        return obs[12] - obs[18] * 0.94 - chg_term + pen

    try:
        if backend == "snes9x":
            slots, root_node = make_state_slots(start_state, max(2, width), pool=pool)
        else:
            root_node = start_state
        frontier: list[tuple[Any, int | None, tuple[int, ...]]] = [(root_node, None, ())]
        for step_idx in range(1, max_chunks + 1):
            bank = step_idx % 2
            where = None if slots is None else slots.path
            tasks = [
                (idx, src_s, last_mid, None if slots is None else slots.slot(bank, idx), where, chunk, super_floor, missile_floor, pb_floor, n_macros)
                for idx, (src_s, last_mid, _) in enumerate(frontier)
            ]
            results = pool.map(_ridley_slot_expand, tasks, chunksize=1)
            cands = []
            for node_idx, blob, children in results:
                path = frontier[node_idx][2]
                cur_node: Any = blob if slots is None else slots.slot(bank, node_idx)
                for mid, obs, killed, tail_f, c538, n_pb, n_s, pred_e in children:
                    hi_pen = ((220 - obs[15]) * 7.5) if (steer and obs[12] > 0 and obs[15] < 220) else 0.0
                    sc = _eval_ridley_obs(obs, has_plasma=has_plasma) - (AI_STEER_PEN.get(obs[13], 0.0) if steer else 0.0) - hi_pen
                    new_path = path + (mid,)
                    if killed:
                        total_c551 = (len(new_path) - 1) * chunk + tail_f + c538
                        if steer:
                            if obs[2] >= 32 and n_pb >= 3 and n_s >= 1 and pred_e >= 130:
                                tier = 0
                                pb_bonus = 35 if (n_pb >= 4 and pred_e >= 135) else 0
                            elif obs[2] >= 32 and n_pb >= 2:
                                tier = 1
                                pb_bonus = 0
                            else:
                                tier = 2
                                pb_bonus = 0
                        else:
                            tier = 0 if obs[2] >= 50 else 1
                            pb_bonus = 0
                        rk = (tier, total_c551 - pb_bonus, -n_pb, -pred_e)
                        if best_win is None or rk < best_win[0]:
                            best_win = (rk, new_path, obs, c538, n_pb, n_s, pred_e)
                        if first_kill_step is None:
                            first_kill_step = step_idx
                    else:
                        cands.append((sc, cur_node, mid, new_path, obs, node_idx))
            fast_win_ready = (
                best_win is not None
                and first_kill_step is not None
                and step_idx >= first_kill_step + 5
                and best_win[0][0] == 0
                and best_win[3] <= 22
                and (not steer or best_win[4] >= 4)
            )
            if best_win is not None and (
                fast_win_ready
                or (first_kill_step is not None and step_idx >= first_kill_step + (16 if (best_win[0][0] > 0 or best_win[3] > 35) else 10))
                or not cands
            ):
                _, win_path, wobs, wc538, wpb, ws, wpe = best_win
                _restore_state(env, start_state)
                flat: list[tuple[str, ...]] = []
                for mid in win_path:
                    seq, _, _ = _run_ridley_macro(
                        env, mid, chunk, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor,
                    )
                    flat.extend(seq)
                _restore_state(env, start_state)
                print(
                    f"[ridley_search] KILL planned at chunk {step_idx} ({len(flat)}f, c538={wc538}f, "
                    f"pred_drops PB={wpb} S={ws} E~{wpe}, {time.time()-t0:.1f}s): E={wobs[2]} S={wobs[4]} M={wobs[3]} PB={wobs[5]}",
                    flush=True,
                )
                return flat
            if not cands:
                raise RuntimeError(f"ridley_search: all beam branches died at chunk {step_idx}")
            cands.sort(key=lambda x: x[0], reverse=True)
            next_f: list[tuple[Any, int | None, tuple[int, ...]]] = []
            next_obs: list[tuple[int, ...]] = []
            seen: dict[tuple[int, int, int, int, int], int] = {}
            parent_cnt: dict[int, int] = {}
            picked: set[int] = set()
            min_rhp_cur = min(c[4][12] for c in cands)
            e_cut = 32 if min_rhp_cur <= 3600 else 42
            has_safe_e = any(c[4][2] >= e_cut for c in cands)
            max_per_parent = 3 if len(frontier) >= 12 else width
            hp_quota = max(14, width // 4)
            for item in sorted(
                cands,
                key=lambda x: (0 if (steer and x[4][13] in AI_STEER_PEN) else 1, x[4][2], -eff_rhp(x[4]), x[0]),
                reverse=True,
            ):
                obs, p_idx = item[4], item[5]
                if parent_cnt.get(p_idx, 0) >= max_per_parent:
                    continue
                key = (obs[0] // 16, int(eff_rhp(obs)) // 80, obs[2] // 20, obs[1] // 32 if obs[12] == 0 else (obs[10] // 15 if obs[6] == 0 else -1), 1 if obs[18] > 0 else 0)
                if seen.get(key, 0) < 1:
                    seen[key] = seen.get(key, 0) + 1
                    parent_cnt[p_idx] = parent_cnt.get(p_idx, 0) + 1
                    next_f.append((item[1], item[2], item[3]))
                    next_obs.append(obs)
                    picked.add(id(item))
                    if len(next_f) >= hp_quota:
                        break
            dmg_quota = hp_quota + max(32, (width * 3) // 5)
            for item in sorted(cands, key=lambda x: (eff_rhp(x[4]), -x[4][2], -x[0])):
                if id(item) in picked:
                    continue
                obs, p_idx = item[4], item[5]
                if obs[2] < e_cut and has_safe_e:
                    continue
                if parent_cnt.get(p_idx, 0) >= max_per_parent:
                    continue
                key = (obs[0] // 16, int(eff_rhp(obs)) // 80, obs[2] // 20, obs[1] // 32 if obs[12] == 0 else (obs[10] // 15 if obs[6] == 0 else -1), 1 if obs[18] > 0 else 0)
                if seen.get(key, 0) < 2:
                    seen[key] = seen.get(key, 0) + 1
                    parent_cnt[p_idx] = parent_cnt.get(p_idx, 0) + 1
                    next_f.append((item[1], item[2], item[3]))
                    next_obs.append(obs)
                    picked.add(id(item))
                    if len(next_f) >= dmg_quota:
                        break
            for item in cands:
                if id(item) in picked:
                    continue
                obs = item[4]
                key = (obs[0] // 16, int(eff_rhp(obs)) // 80, obs[2] // 20, obs[1] // 32 if obs[12] == 0 else (obs[10] // 15 if obs[6] == 0 else -1), 1 if obs[18] > 0 else 0)
                if seen.get(key, 0) < 2:
                    seen[key] = seen.get(key, 0) + 1
                    next_f.append((item[1], item[2], item[3]))
                    next_obs.append(obs)
                    if len(next_f) >= width:
                        break
            frontier, last_obs = next_f, next_obs
            if step_idx % 45 == 0:
                b = min(next_obs, key=lambda o: o[12])
                hi = max(next_obs, key=lambda o: o[2])
                print(
                    f"[ridley_search] chunk {step_idx:3d} ({step_idx*chunk:4d}f, {time.time()-t0:4.1f}s): "
                    f"min_rHP={b[12]:5d}(E={b[2]:3d},chg={b[10]:2d},fl={b[18]:3d}) max_E={hi[2]:3d}(rHP={hi[12]:5d}) S={b[4]} M={b[3]}",
                    flush=True,
                )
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


def _ridley_drop_expand(
    task: tuple[int, Any, int | None, int | None, str | None, int],
) -> tuple[int, bytes | None, list[tuple[int, tuple[Any, ...]]]]:
    idx, src, last_ci, dst_slot, slots_path, chunk = task
    env = worker_env()
    slots = None if slots_path is None else StateSlots.attach(slots_path)
    restore = (lambda b: _restore_state(env, b)) if slots is None else (lambda s: slots.load(env, s))
    step_mask = getattr(env.em, "step_mask", None)
    restore(src)
    if last_ci is not None:
        if step_mask is not None:
            m = _R_DROP_MASKS[last_ci]
            for _ in range(chunk):
                step_mask(m)
        else:
            act = _R_DROP_ACTS[last_ci]
            for _ in range(chunk):
                env.em.set_button_mask(act, 0)
                env.em.step()
    if slots is None:
        blob: bytes | None = src if last_ci is None else env.em.get_state()
        node: Any = blob
    else:
        blob, node = None, dst_slot
        if last_ci is None and src != StateSlots.SEED:
            slots.copy(src, dst_slot)
        else:
            slots.save(env, dst_slot)
    out = []
    for ci, (act, m) in enumerate(zip(_R_DROP_ACTS, _R_DROP_MASKS)):
        if ci > 0:
            restore(node)
        if step_mask is not None:
            for _ in range(chunk):
                step_mask(m)
        else:
            for _ in range(chunk):
                env.em.set_button_mask(act, 0)
                env.em.step()
        r = _live_ram(env)
        if _ru16(r, 0x0998) != 8 or _ru16(r, 0x09C2) <= 0:
            continue
        out.append((ci, (
            _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), _ru16(r, 0x09C2), _ru16(r, 0x09C6),
            _ru16(r, 0x09CA), _ru16(r, 0x09CE), 1 if ridley_bit_set(env) else 0,
            int(r[0x0B36]), tuple(ridley_drops(env)),
        )))
    return idx, blob, out


def _sweep_ridley_drops_targeted(
    session: ControllerSession,
    *,
    need_e: int = 140,
    need_m: int = 0,
    need_s: int = 1,
    need_pb: int = 4,
    exit_x: int = 196,
    width: int = 84,
    chunk: int = 6,
    max_frames: int = 240,
) -> bool:
    """StateSlots beam sweep over Ridley's death burst: hits exact exit contract then leaves immediately."""
    env = session.env
    start = env.em.get_state()
    backend = common.state_backend(start)
    skip_dsp = backend == "snes9x"
    resolved_rom = common.env_rom_path(env)
    n_jobs = max(1, min(6, common.rollout_jobs(backend, 6)))
    pool, owned = get_pool(
        (backend, skip_dsp, resolved_rom),
        n_jobs,
        common.SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom),
    )
    slots = None
    best_win: tuple[tuple[int, int, int, int], tuple[int, ...]] | None = None
    best_win_depth: int | None = None
    try:
        if backend == "snes9x":
            slots, root = make_state_slots(start, max(2, width), pool=pool)
        else:
            root = start
        frontier: list[tuple[Any, int | None, tuple[int, ...]]] = [(root, None, ())]
        for depth in range(1, max_frames // chunk + 1):
            bank = depth % 2
            where = None if slots is None else slots.path
            batch = [(i, n[0], n[1], None if slots is None else slots.slot(bank, i), where, chunk) for i, n in enumerate(frontier)]
            results = pool.map(_ridley_drop_expand, batch, chunksize=1)
            cands = []
            for i, blob, children in results:
                path = frontier[i][2]
                cur_node: Any = blob if slots is None else slots.slot(bank, i)
                for ci, feat in children:
                    sx, sy, e, m, s, pb, bit, vd, drops = feat
                    new_path = path + (ci,)
                    avail = {k for k, _, _ in drops}
                    done_pb = pb >= need_pb or (DROP_POWER_BOMB not in avail)
                    done_s = s >= need_s or (DROP_SUPER_MISSILE not in avail)
                    done_e = e >= need_e or (DROP_SMALL_ENERGY not in avail and DROP_BIG_ENERGY not in avail)
                    done_m = m >= need_m or (DROP_MISSILE not in avail)
                    reachable_done = done_pb and done_s and done_e and done_m
                    if bit and sy <= 412 and (reachable_done or not drops):
                        deficit = (
                            max(0, need_pb - pb) * 200 + max(0, need_s - s) * 150
                            + max(0, need_m - m) * 20 + max(0, need_e - e) * 3
                        )
                        rk = (deficit, depth * chunk + abs(exit_x - sx), -e, -pb)
                        if best_win is None or rk < best_win[0]:
                            best_win = (rk, new_path)
                            if best_win_depth is None:
                                best_win_depth = depth
                        continue
                    sc = (
                        min(pb, need_pb) * 600.0 + pb * 15.0 + min(s, need_s) * 450.0 + s * 10.0
                        + min(e, need_e) * 10.0 + e * 0.5 + min(m, need_m) * 35.0
                        - (600.0 if sy > 413 else 0.0)
                    )
                    need_k = {k for k, ok in ((6, pb < need_pb), (10, s < need_s), (2, e < need_e), (4, e < need_e), (8, m < need_m)) if ok}
                    want = [(dx, dy) for k, dx, dy in drops if k in need_k]
                    if want:
                        # Sweep left-to-right toward east exit so we finish near x=196 instead of backtracking west!
                        tgt = min(want, key=lambda p: p[0]) if exit_x > 136 else max(want, key=lambda p: p[0])
                        sc -= (abs(tgt[0] - sx) + abs(tgt[1] - sy) * 0.5) * 1.4
                    else:
                        sc -= abs(exit_x - sx) * 5.0
                    key = (sx // 10, sy // 12, vd, min(pb, need_pb), min(s, need_s), min(m, need_m) // 2 if need_m else 0, min(e, need_e) // 20)
                    cands.append((sc, key, (cur_node, ci, new_path)))
            if best_win is not None and best_win_depth is not None and depth >= best_win_depth + (2 if best_win[0][0] == 0 else 3):
                break
            cands.sort(key=lambda c: -c[0])
            next_f, seen, cells = [], set(), {}
            for _sc, key, node in cands:
                cell = (key[0] // 3, key[3], key[4])
                if key in seen or cells.get(cell, 0) >= max(4, width // 5):
                    continue
                seen.add(key)
                cells[cell] = cells.get(cell, 0) + 1
                next_f.append(node)
                if len(next_f) >= width:
                    break
            frontier = next_f
            if not frontier:
                break
    finally:
        if slots is not None:
            slots.close()
        if owned and hasattr(pool, "close"):
            pool.close()
            pool.join()
    _restore_state(env, start)
    if best_win is None:
        return False
    for ci in best_win[1]:
        act = _R_DROP_ACTS[ci]
        for _ in range(chunk):
            session.step(act, "ridley_search:drop_sweep")
    return True


def _hi_jump_pit_escape(st: SuperMetroidState) -> tuple[str, ...]:
    sx, vd = st.samus_x, st.vertical_direction
    d = "RIGHT" if sx < 136 else "LEFT"
    if vd == 0:
        return ("RIGHT",) if sx < 52 else (("LEFT",) if sx > 220 else (d, "A"))
    return (d, "A") if vd == 1 else (d,)


def _death_and_drops_adaptive(
    session: ControllerSession,
    *,
    target_supers: int = 1,
    target_pbs: int = 4,
    target_missiles: int = 0,
    target_energy: int = 132,
    sweep_budget: int = 200,
    stage_east: bool = True,
    sweep_at_spawn: bool = False,
) -> SuperMetroidState:
    """Accept Ridley's death grab, sweep needed drops during C5DA/C600 via StateSlots, and exit."""
    env = session.env
    sweep_start: int | None = None
    stage_x = 96 if stage_east else 160
    eff_pbs, eff_supers, eff_energy = target_pbs, target_supers, target_energy
    predicted = False
    for _ in range(1800):
        st = session.state
        ai = read_wram_u16(env, 0x0FA8)
        if not predicted and ai == 0xC551:
            predicted = True
            r = _live_ram(env)
            cur_e = _ru16(r, 0x09C2)
            pdrops = predict_c551_drops(
                _ru16(r, 0x05E5),
                energy=cur_e, max_energy=_ru16(r, 0x09C4),
                reserve=_ru16(r, 0x09D6), max_reserve=_ru16(r, 0x09D4),
                missiles=_ru16(r, 0x09C6), max_missiles=_ru16(r, 0x09C8),
                supers=_ru16(r, 0x09CA), max_supers=_ru16(r, 0x09CC),
                power_bombs=_ru16(r, 0x09CE), max_power_bombs=_ru16(r, 0x09D0),
            )
            n_pb = sum(1 for k, _, _ in pdrops if k == DROP_POWER_BOMB)
            n_s = sum(1 for k, _, _ in pdrops if k == DROP_SUPER_MISSILE)
            n_be = sum(1 for k, _, _ in pdrops if k == DROP_BIG_ENERGY)
            n_se = sum(1 for k, _, _ in pdrops if k == DROP_SMALL_ENERGY)
            eff_pbs = min(target_pbs, st.power_bombs + n_pb)
            eff_supers = min(target_supers, st.super_missiles + n_s)
            eff_energy = min(target_energy, cur_e + 20 * n_be + 5 * n_se)
            want_xs = [
                dx for k, dx, _ in pdrops
                if (k == DROP_POWER_BOMB and st.power_bombs < eff_pbs)
                or (k == DROP_SUPER_MISSILE and st.super_missiles < eff_supers)
                or (k in (DROP_SMALL_ENERGY, DROP_BIG_ENERGY) and st.health < eff_energy)
            ]
            if want_xs and stage_east:
                stage_x = max(80, min(188, min(want_xs) - 12))
            elif stage_east:
                stage_x = 188
        if sweep_at_spawn and ai == 0xC5DA:
            if read_wram_u16(env, 0x0FB2) >= 42:
                hold(session, 1, *moonwalk_steer(st, stage_x, tol=2, dash=True), reason="ridley_search:stage_drops")
                continue
            if _sweep_ridley_drops_targeted(
                session, need_e=eff_energy, need_m=target_missiles, need_s=eff_supers,
                need_pb=eff_pbs, exit_x=196 if stage_east else 76,
            ):
                return session.state
            from super_metroid.routes.skills.beam import sweep_drops
            try:
                if sweep_drops(session, label="ridley_search", exit_x=196 if stage_east else 76, spawn_wait=70, max_frames=330, jobs=6):
                    return session.state
            except TimeoutError:
                pass
            sweep_at_spawn = False
        bit = ridley_bit_set(env)
        drops = ridley_drops(env)
        need = {
            6: st.power_bombs < target_pbs, 10: st.super_missiles < target_supers,
            2: st.health < target_energy, 4: st.health < target_energy, 8: st.missiles < target_missiles,
        }
        want = [d for d in drops if need.get(d[0], False)]
        stocked = (
            st.power_bombs >= target_pbs and st.super_missiles >= target_supers
            and st.health >= target_energy and st.missiles >= target_missiles
        )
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
                if stage_east and st.samus_x < 188 and st.vertical_direction == 0:
                    hold(session, 1, "RIGHT", "B", reason="ridley_search:stage_east")
                elif not stage_east and st.samus_x > 110 and st.vertical_direction == 0:
                    hold(session, 1, "LEFT", "B", reason="ridley_search:stage_west")
                else:
                    hold(session, 1, reason="ridley_search:wait_drops")
            else:
                prio = {6: 0, 10: 1, 4: 2, 2: 2, 8: 3}
                _, tx, ty = min(want, key=lambda d: (prio.get(d[0], 4), abs(d[1] - st.samus_x) + abs(d[2] - st.samus_y) * 0.5))
                tx = max(FLOOR_LO, min(FLOOR_HI, tx))
                dx = tx - st.samus_x
                if abs(dx) > 10:
                    d = "RIGHT" if dx > 0 else "LEFT"
                    want_j = ty < st.samus_y - 18
                    if st.vertical_direction == 0:
                        hold(session, 1, d, "B", *(("A",) if want_j and abs(dx) < 55 else ()), reason="ridley_search:sweep_x")
                    else:
                        hold(session, 1, d, *(("A",) if want_j and st.vertical_direction == 1 else ()), reason="ridley_search:sweep_air_x")
                elif ty < st.samus_y - 10:
                    if st.vertical_direction == 0:
                        hold(session, 1, "A", reason="ridley_search:sweep_jump")
                    else:
                        d = "RIGHT" if dx > 3 else ("LEFT" if dx < -3 else None)
                        hold(session, 1, *((d,) if d else ()), *(("A",) if st.vertical_direction == 1 else ()), reason="ridley_search:sweep_air")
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
    """Fast 2-leg wall-jump climb + east door exit from Ridley's Room (0xB32E) to 0xB37A."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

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
    if not (st.samus_y <= 146 and st.samus_x >= 216 and st.vertical_direction == 0):
        leg1 = BeamSpec(
            room=ROOM_RIDLEY,
            guide=((st.samus_x, st.samus_y), (195, 390), (235, 315), (195, 240), (235, 180), (226, 139)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+A+X", "R+B+X"),
            goal="region", goal_x=(216, 242), goal_y=(125, 145), goal_grounded=True,
            chunk=3, width=220, per_cell=24, tube=100.0,
            max_drop=120, miss_cost=16.0, footing_quota=0.25, max_frames=200,
        )
        try:
            play_beam(session, leg1, label=f"{label}_wj")
        except TimeoutError:
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_RIDLEY,
                    guide=((session.state.samus_x, session.state.samus_y), (195, 390), (235, 315), (195, 240), (235, 180), (222, 135)),
                    chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+A+X"),
                    goal="region", goal_x=(206, 244), goal_y=(105, 144), goal_grounded=False,
                    chunk=3, width=220, per_cell=24, tube=100.0,
                    max_drop=120, miss_cost=16.0, footing_quota=0.25, max_frames=220,
                ),
                label=f"{label}_wj_fb",
            )
    st1 = session.state
    leg2 = BeamSpec(
        room=ROOM_RIDLEY,
        guide=((st1.samus_x, st1.samus_y), (226, 139), (251, 139)),
        chords=("-", "R", "R+B", "R+X", "R+B+X", "R+A", "R+A+X", "R+A+B+X", "L", "L+A", "A"),
        goal="door", goal_x=(230, 265), goal_y=(90, 165),
        chunk=2, width=160, per_cell=30, tube=72.0, max_frames=160,
    )
    try:
        return play_door_leg(session, (leg2,), ROOM_LN_FARMING, label=f"{label}_door", keep=3)
    except TimeoutError:
        return beam_door_exit(
            session, ROOM_LN_FARMING, "RIGHT", label=label,
            shoot_y=(96, 152), keep_y=139, allowed_rooms=(ROOM_RIDLEY, ROOM_LN_FARMING),
        )


def play_ridley_search(
    session: ControllerSession,
    *,
    exit_room: int = ROOM_LN_FARMING,
    super_floor: int = 0,
    missile_floor: int = 0,
    pb_floor: int = 0,
    width: int = 56,
    chunk: int = 10,
    max_chunks: int = 600,
    jobs: int = 6,
    steer: bool = False,
    rom_path: str | None = None,
) -> SuperMetroidState:
    """Unified adaptive Ridley solver: equips best beams, intro volley, parallel beam fight, exit."""
    label = "ridley_search"
    env = session.env
    require_room(session, ROOM_RIDLEY, label)
    for _ in range(240):
        if session.state.game_state == 8 and not session.state.door_transition:
            break
        hold(session, 1, reason=f"{label}_settle")

    if ridley_bit_set(env):
        if exit_room == ROOM_RIDLEY_TANK:
            return RidleyAutopilot(session, allow_fast_path=False).exit_left()
        return exit_ridley_east_walljump(session)

    ensure_beams_equipped(session)
    beq = read_wram_u16(env, 0x09A6)
    # Charged Wave+Ice+Spazer (300/61f) or Plasma (900/61f) beats 100-dmg Missiles (20f + switch).
    if (beq & BEAM_SPAZER_MASK) == BEAM_SPAZER_MASK or (beq & BEAM_PLASMA_BIT):
        missile_floor = max(missile_floor, session.state.missiles)
    _intro_volley(session, super_floor=super_floor, missile_floor=missile_floor, label=label)
    resolved_rom = rom_path or (str(getattr(env, "rom_path", "") or "") or None)
    fight_actions = _plan_ridley_fight(
        env, super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor,
        width=width, chunk=chunk, max_chunks=max_chunks, jobs=jobs, steer=steer,
        rom_path=resolved_rom,
    )
    for btns in fight_actions:
        hold(session, 1, *btns, reason=f"{label}_fight")

    east = exit_room == ROOM_LN_FARMING
    _death_and_drops_adaptive(
        session, target_missiles=0 if east else 10, stage_east=east, sweep_at_spawn=(steer and east),
    )
    if exit_room == ROOM_RIDLEY_TANK:
        return RidleyAutopilot(session, allow_fast_path=False).exit_left()
    return exit_ridley_east_walljump(session)


INTRO_X = 136  # his crouched hurt boxes end at x 123; closer than ~132 he touches Samus for 40
INTRO_LOW_Y = 360  # below this he has risen out of a standing shot's line


def _shot_lands(env: Any, btns: tuple[str, ...] = ("X",), frames: int = 16) -> bool:
    """Save/restore lookahead: does pressing ``btns`` on frame 0 take Ridley's HP down within ``frames``?"""
    snap = env.em.get_state()
    hp0 = _ru16(_live_ram(env), 0x0F8C)
    step_mask = getattr(env.em, "step_mask", None)
    hit = False
    m0 = _smask(*btns)
    a0 = _sact(*btns)
    a_idle = _sact()
    for k in range(frames):
        if step_mask is not None:
            step_mask(m0 if k == 0 else 0)
        else:
            env.em.set_button_mask(a0 if k == 0 else a_idle, 0)
            env.em.step()
        if _ru16(_live_ram(env), 0x0F8C) < hp0:
            hit = True
            break
    _restore_state(env, snap)
    return hit


def _intro_volley(session: ControllerSession, *, super_floor: int, missile_floor: int, label: str) -> None:
    """Steer out of the drop onto ``INTRO_X``, pre-charge a beam hit on Ridley's first tangible frame,
    then dump Supers on cooldown while he stays low before handing off to the fight search.
    """
    env = session.env
    beq = read_wram_u16(env, 0x09A6)
    use_precharge = bool(beq & 0x1000) and ((beq & BEAM_SPAZER_MASK) == BEAM_SPAZER_MASK or (beq & BEAM_PLASMA_BIT))
    fired_pre = not use_precharge
    prev_x = placed = False
    for _ in range(480):
        r = _live_ram(env)
        rai, ry = _ru16(r, 0x0FA8), _ru16(r, 0x0F7E)
        if rai >= AI_INTRO_MAX and ry < INTRO_LOW_Y:
            break
        sx, sy, vd = _ru16(r, 0x0AF6), _ru16(r, 0x0AFA), int(r[0x0B36])
        sel, cd, chg = int(r[0x09D2]), _ru16(r, 0x0CCC), _ru16(r, 0x0CD0)
        want = 2 if _ru16(r, 0x09CA) > super_floor else (1 if _ru16(r, 0x09C6) > missile_floor else 0)
        if fired_pre and want == 0 and sel == 0:
            return
        facing_left = _ru16(r, 0x0A1E) & 0xFF == 4
        if not fired_pre:
            # Steer to INTRO_X during fall (avoiding right lava pit at x=216!), face left, and pre-charge!
            if vd != 0 or sy < 400:
                d = "LEFT" if sx > INTRO_X + 2 else ("RIGHT" if sx < INTRO_X - 2 else None)
                btns: tuple[str, ...] = (d,) if d else ()
            elif not placed and sx > INTRO_X + 2:
                btns = ("LEFT", "X") if (sel == 0 and facing_left) else ("LEFT",)
            elif not placed and sx < INTRO_X - 2:
                btns = ("RIGHT",)
            elif not facing_left:
                placed, btns = True, ("LEFT",)
            elif sel != 0:
                placed, btns = True, ("Y",)
            else:
                placed = True
                ready = rai >= 0xA455 or (rai == 0xA3DF and _ru16(r, 0x0FB0) >= 0x160 - 26)
                if chg >= 60 and ready and _shot_lands(env, (), 14):
                    fired_pre = True
                    btns = ()
                else:
                    btns = ("X",)
            hold(session, 1, *btns, reason=f"{label}_intro")
            continue

        if sel != want:  # Y drops to the beam; Select steps up one slot
            sel_btn: tuple[str, ...] = (("Y",) if sel > want or want == 0 else ("SELECT",)) if session.frame % 2 == 0 else ()
        else:
            sel_btn = ()
        fire: tuple[str, ...] = ()
        if vd != 0 or sy < 400:
            d = "LEFT" if sx > INTRO_X + 2 else ("RIGHT" if sx < INTRO_X - 2 else None)
            btns = (d,) if d else ()
        elif not placed and sx > INTRO_X + 2:
            btns = ("LEFT",)
        elif not placed and sx < INTRO_X - 2:
            btns = ("RIGHT",)
        elif not facing_left:
            placed, btns = True, ("LEFT",)
        else:
            placed = True
            btns = ()
            ready = rai >= 0xA455 or (rai == 0xA3DF and _ru16(r, 0x0FB0) >= 0x160 - 22)
            if want and sel == want and ready and cd == 0 and not prev_x:
                if _shot_lands(env, ("X",), 16):
                    fire = ("X",)
                elif rai >= 0xA455 and _shot_lands(env, ("R", "X"), 18):
                    fire = ("R", "X")
                elif rai >= 0xA455:
                    break  # he is lifting out of the line: use intangible flight for free pre-charge
        prev_x = bool(fire)
        hold(session, 1, *btns, *(sel_btn if not fire else ()), *fire, reason=f"{label}_intro")


def play_ridley_steer(session: ControllerSession, **kwargs: Any) -> SuperMetroidState:
    """``play_ridley_search`` with the AI-steered fight (PRKD v4+): no swoops or hovers."""
    return play_ridley_search(session, steer=True, **kwargs)
