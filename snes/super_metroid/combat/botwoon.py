"""Botwoon boss fight controllers (development scaffold + Clean reactive skill).

The Clean reactive fight (``play_botwoon_clean_fight`` /
``play_botwoon_clean_fight_and_exit``) runs restore-free from live WRAM:
- Anchors on the right arena wall (``x ≈ 234``, facing left), where Botwoon's
  slithering body segments (projectile ``0xEBA0`` with ``il != 0xE8F7``) do
  not overlap Samus on the floor.
- Pre-charges Spazer+Wave+Ice Beam during intro and behind-wall hidden gaps
  (``$0F86 & 0x0400 != 0``), releasing aligned 300-dmg shots on emergence.
- Mixes Supers (above ``super_reserve``) and rapid-fire Missiles (above
  ``missile_reserve``) during stationary peeks (``$0FB2`` in
  ``0x9E7D/0x9EE0/0x9F7A``) and slow slithers, with velocity-led multi-angle
  aiming (``UP`` / ``R`` / horizontal / ``L``) and pose-verified firing.
- Predicts live spit trajectories (``0xEC48``) to crouch or hop cleanly while
  staying clear of overhead head/body hazards.
- After ``enemy0_hp == 0``, clears the falling dying corpse, harvests floating
  ``0xF337`` energy/ammo drops while the east wall (col 15) is still closed,
  stages at the wall, and sprints through the east steps to settled
  Botwoon Energy Tank Room (``0xD7E4``) after verifying ``$7E:D82C & 0x02``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from super_metroid.combat.features import (
    boss_defeated_in_state,
    botwoon_catalog,
    features_from_state,
)
from super_metroid.combat.primitives import (
    ADDR_PROJ_ID,
    ADDR_PROJ_ILIST,
    ADDR_PROJ_X,
    ADDR_PROJ_Y,
    N_ENEMY_PROJECTILES,
    PICKUP_PROJ_ID,
    ensure_weapon,
    range_kite_action,
)
from super_metroid.ram import (
    GameplayPhase,
    SuperMetroidState,
    read_wram_u8,
    read_wram_u16,
)
from super_metroid.routes.controller_common import equip_beams_via_pause, is_morph, require_room, unmorph
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_BOTWOON = 0xD95E
ROOM_BOTWOON_ETANK = 0xD7E4
WEAPON_BEAM = 0
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2

# Maridia boss bits ($7E:D82C); bit 1 (0x02) = Botwoon.
ADDR_MARIDIA_BOSS_BITS = 0xD82C
BOTWOON_BOSS_BIT = 0x02
# Bank $7F:0002 room tilemap (32x16 tiles in 0xD95E); col 15 is the breakable
# east arena wall, crumbling top-to-bottom from row 4 down to row 12 (16f/tile).
ADDR_BOTWOON_WALL_ROW4 = 0x10002 + (4 * 32 + 15) * 2
ADDR_BOTWOON_WALL_ROW5 = 0x10002 + (5 * 32 + 15) * 2
ADDR_BOTWOON_WALL_ROW8 = 0x10002 + (8 * 32 + 15) * 2
ADDR_BOTWOON_WALL_ROW10 = 0x10002 + (10 * 32 + 15) * 2
ADDR_BOTWOON_WALL_TILE = 0x10002 + (11 * 32 + 15) * 2

# Low-WRAM combat telemetry addresses.
ADDR_BEAM_CHARGE = 0x0CD0
ADDR_ENEMY0_X = 0x0F7A
ADDR_ENEMY0_Y = 0x0F7E
ADDR_ENEMY0_PROPS = 0x0F86
ADDR_ENEMY0_HP = 0x0F8C
ADDR_ENEMY0_AI2 = 0x0FAC
ADDR_ENEMY0_AI3 = 0x0FAE
ADDR_ENEMY0_FUNC = 0x0FB2

BOTWOON_INVULN_PROP_MASK = 0x0400
BOTWOON_MAX_HP = 3000
CHARGE_FULL = 60

# Botwoon enemy-projectile headers & instruction lists.
PROJ_BOTWOON_BODY = 0xEBA0
BODY_HIDDEN_ILIST = 0xE8F7
PROJ_BOTWOON_SPIT = 0xEC48
PICKUP_SPENT_ILIST = 0xECA7

# Stationary peek/spit AI functions ($0FB2).
BOTWOON_PEEK_FUNCS: frozenset[int] = frozenset({0x9E7D, 0x9EE0, 0x9F7A})

BOTWOON_FLOOR_Y = 187
BOTWOON_WALL_X = 234


# ---------------------------------------------------------------------------
# Legacy development scaffold (preserved for BossStrategy wrapper + tests)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BotwoonStrategy:
    """Tunable range-kite parameters for Botwoon's long body."""

    min_range: int = 110
    max_range: int = 220
    jump_range: int = 140
    fire_period: int = 3
    jump_period: int = 48
    jump_hold_frames: int = 18
    max_fight_frames: int = 12_000
    weapon: int = WEAPON_SUPERS


@dataclass(frozen=True)
class BotwoonEvidence:
    """Measured result of one development-only Botwoon fight attempt."""

    start_frame: int
    defeat_frame: int | None
    boss_bit_frame: int | None
    end_frame: int
    peak_enemy_hp: int
    min_enemy_hp: int
    action_frames: int
    final_enemy_hp: int
    boss_bit_set: bool
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def fight_botwoon_action(
    state: SuperMetroidState, frame_index: int, strategy: BotwoonStrategy = BotwoonStrategy(),
) -> tuple[str, ...]:
    """Return one pure, RAM-driven facing spray action for Botwoon."""
    features = features_from_state(state, botwoon_catalog())
    if features.enemy_defeated or state.enemy0_hp == 0:
        return ()
    return range_kite_action(
        state.samus_x, features.enemy_x, min_range=strategy.min_range, max_range=strategy.max_range,
        jump_range=strategy.jump_range, frame_index=frame_index, jump_period=strategy.jump_period,
        jump_hold_frames=strategy.jump_hold_frames, fire_period=strategy.fire_period, fire_button="X",
    )


def play_botwoon_fight(
    session: ControllerSession, *, strategy: BotwoonStrategy = BotwoonStrategy(),
) -> BotwoonEvidence:
    """Fight Botwoon until HP zero, the boss bit, or a bounded timeout."""
    catalog = botwoon_catalog()
    start = session.frame
    if session.state.room_id != ROOM_BOTWOON:
        raise RuntimeError(f"Botwoon fight expected room 0x{ROOM_BOTWOON:04X}, got 0x{session.state.room_id:04X}")
    ensure_weapon(session, strategy.weapon)
    initial_hp = session.state.enemy0_hp
    peak_hp = min_hp = prev_hp = initial_hp
    defeat_frame: int | None = start if initial_hp == 0 else None
    boss_bit_frame: int | None = None
    for index in range(strategy.max_fight_frames):
        state = session.state
        if boss_defeated_in_state(state, catalog):
            boss_bit_frame = session.frame
            break
        if defeat_frame is not None:
            break
        names = fight_botwoon_action(state, index, strategy)
        hold(session, 1, *names, reason="fight_botwoon") if names else hold(session, 1, reason="fight_botwoon_idle")
        post = session.state
        hp = post.enemy0_hp
        if 0 <= hp <= catalog.max_hp:
            peak_hp, min_hp = max(peak_hp, hp), min(min_hp, hp)
        if defeat_frame is None and hp == 0 and prev_hp > 0:
            defeat_frame, min_hp = session.frame, 0
        if boss_bit_frame is None and boss_defeated_in_state(post, catalog):
            boss_bit_frame = session.frame
        if boss_bit_frame is not None or defeat_frame is not None:
            break
        prev_hp = hp
    boss_set = boss_defeated_in_state(session.state, catalog)
    outcome = "botwoon_defeated" if boss_set else ("botwoon_body_zero_no_boss_bit" if defeat_frame is not None else "botwoon_timeout")
    return BotwoonEvidence(
        start, defeat_frame, boss_bit_frame, session.frame, peak_hp, min_hp,
        session.frame - start, session.state.enemy0_hp, boss_set, outcome,
    )


# ---------------------------------------------------------------------------
# Clean reactive Botwoon fight + post-kill drop harvest + east-door exit
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BotwoonCleanConfig:
    """Tunable parameters for the Clean reactive right-wall Botwoon skill."""

    wall_x: int = BOTWOON_WALL_X
    wall_tol: int = 3
    super_reserve: int = 2
    missile_reserve: int = 4
    fire_cd_missile: int = 9
    fire_cd_super: int = 16
    charge_full: int = CHARGE_FULL
    lead_scale_beam: float = 0.45
    lead_scale_ammo: float = 0.45
    proj_speed_beam: float = 5.5
    proj_speed_ammo: float = 6.0
    aim_tol_h: int = 16
    aim_tol_up: int = 20
    aim_tol_diag: int = 17
    ammo_max_speed: float = 3.6
    prehop_charge: int = 48
    harvest_until_dt: int = 310
    corpse_avoid_until_dt: int = 195
    max_fight_frames: int = 5_500


@dataclass(frozen=True)
class BotwoonRamSnapshot:
    """One-frame read-only WRAM snapshot for Botwoon combat and exit."""

    boss_x: int
    boss_y: int
    props: int
    vulnerable: bool
    boss_hp: int
    ai2: int
    ai3: int
    func: int
    peeking: bool
    charge: int
    body_segments: tuple[tuple[int, int], ...]
    spits: tuple[tuple[int, int, int], ...]
    pickups: tuple[tuple[int, int, int], ...]
    boss_bit: bool = False
    wall_open: bool = False
    wall_row4_open: bool = False
    wall_row5_open: bool = False
    wall_row8_open: bool = False
    wall_row10_open: bool = False


@dataclass(frozen=True)
class BotwoonCleanResult:
    """Measured outcome of :func:`play_botwoon_clean_fight`."""

    outcome: str
    frames: int
    kill_frame: int | None
    health: int
    min_health: int
    missiles: int
    super_missiles: int
    power_bombs: int
    hits_landed: int
    damage_taken_events: int
    boss_bit_set: bool


@dataclass
class _BotwoonStepMemory:
    """Mutable per-fight kinematic and input memory (no save/restore)."""

    prev_bx: int = 128
    prev_by: int = 128
    prev_spits: dict[int, tuple[int, int]] | None = None
    spit_vel: dict[int, tuple[float, float]] | None = None
    last_shot_frame: int = -99
    kill_frame: int | None = None
    a_prev: bool = False
    select_prev: bool = False
    prev_aim: tuple[str, ...] | None = None
    aim_count: int = 0

    def __post_init__(self) -> None:
        if self.prev_spits is None:
            self.prev_spits = {}
        if self.spit_vel is None:
            self.spit_vel = {}


def _u16_buf(ram: Any, address: int) -> int:
    if ram is None or len(ram) < address + 2:
        return 0
    return int(ram[address]) | (int(ram[address + 1]) << 8)


def botwoon_boss_bit_set(session: ControllerSession) -> bool:
    """True when Maridia ``$7E:D82C`` bit 1 (Botwoon) is set."""
    env = getattr(session, "env", None)
    if env is not None:
        try:
            return bool(read_wram_u8(env, ADDR_MARIDIA_BOSS_BITS) & BOTWOON_BOSS_BIT)
        except Exception:
            pass
    bits = getattr(session.state, "boss_bits", ())
    return len(bits) > 4 and bool(int(bits[4]) & BOTWOON_BOSS_BIT)


def read_botwoon_ram(env: Any, *, check_post_kill: bool = False) -> BotwoonRamSnapshot:
    """Read live Botwoon head, body, spit, and pickup WRAM (read-only).

    Reads only low 8 KiB WRAM during active combat; uses zero-copy selective
    peeks for ``$7E:D82C`` and the col-15 east wall tile only after kill.
    """
    ram = env.get_ram() if env is not None else None
    bx = _u16_buf(ram, ADDR_ENEMY0_X)
    by = _u16_buf(ram, ADDR_ENEMY0_Y)
    props = _u16_buf(ram, ADDR_ENEMY0_PROPS)
    bhp = _u16_buf(ram, ADDR_ENEMY0_HP)
    ai2 = _u16_buf(ram, ADDR_ENEMY0_AI2)
    ai3 = _u16_buf(ram, ADDR_ENEMY0_AI3)
    func = _u16_buf(ram, ADDR_ENEMY0_FUNC)
    charge = _u16_buf(ram, ADDR_BEAM_CHARGE)

    body: list[tuple[int, int]] = []
    spits: list[tuple[int, int, int]] = []
    pickups: list[tuple[int, int, int]] = []
    need = ADDR_PROJ_ILIST + N_ENEMY_PROJECTILES * 2
    if ram is not None and len(ram) >= need:
        for slot in range(N_ENEMY_PROJECTILES):
            pid = _u16_buf(ram, ADDR_PROJ_ID + slot * 2)
            if not pid:
                continue
            px = _u16_buf(ram, ADDR_PROJ_X + slot * 2)
            py = _u16_buf(ram, ADDR_PROJ_Y + slot * 2)
            if px == 0 and py == 0:
                continue
            il = _u16_buf(ram, ADDR_PROJ_ILIST + slot * 2)
            if pid == PROJ_BOTWOON_BODY:
                if il != BODY_HIDDEN_ILIST:
                    body.append((px, py))
            elif pid == PROJ_BOTWOON_SPIT:
                spits.append((slot, px, py))
            elif pid == PICKUP_PROJ_ID:
                if il != PICKUP_SPENT_ILIST and 0xED80 <= il <= 0xEE00:
                    pickups.append((il, px, py))

    boss_bit = False
    wall_open = False
    wall_row4_open = False
    wall_row5_open = False
    wall_row8_open = False
    wall_row10_open = False
    if env is not None and (check_post_kill or bhp == 0):
        try:
            boss_bit = bool(read_wram_u8(env, ADDR_MARIDIA_BOSS_BITS) & BOTWOON_BOSS_BIT)
            wall_tile = read_wram_u16(env, ADDR_BOTWOON_WALL_TILE)
            wall_open = ((wall_tile >> 12) & 0xF) == 0
            wall_row4_open = ((read_wram_u16(env, ADDR_BOTWOON_WALL_ROW4) >> 12) & 0xF) == 0
            wall_row5_open = ((read_wram_u16(env, ADDR_BOTWOON_WALL_ROW5) >> 12) & 0xF) == 0
            wall_row8_open = ((read_wram_u16(env, ADDR_BOTWOON_WALL_ROW8) >> 12) & 0xF) == 0
            wall_row10_open = ((read_wram_u16(env, ADDR_BOTWOON_WALL_ROW10) >> 12) & 0xF) == 0
        except Exception:
            pass

    return BotwoonRamSnapshot(
        boss_x=bx,
        boss_y=by,
        props=props,
        vulnerable=bhp > 0 and (props & BOTWOON_INVULN_PROP_MASK) == 0,
        boss_hp=bhp,
        ai2=ai2,
        ai3=ai3,
        func=func,
        peeking=func in BOTWOON_PEEK_FUNCS,
        charge=charge,
        body_segments=tuple(body),
        spits=tuple(spits),
        pickups=tuple(pickups),
        boss_bit=boss_bit,
        wall_open=wall_open,
        wall_row4_open=wall_row4_open,
        wall_row5_open=wall_row5_open,
        wall_row8_open=wall_row8_open,
        wall_row10_open=wall_row10_open,
    )


def _is_super_drop(il: int) -> bool:
    return 0xEDD3 <= il <= 0xEDEB


def _is_pb_drop(il: int) -> bool:
    return 0xEDEF <= il <= 0xEDFF


def _is_missile_drop(il: int) -> bool:
    return 0xEDB9 <= il <= 0xEDCF


def _is_energy_drop(il: int) -> bool:
    return 0xED8D <= il <= 0xEDB5


def _pickup_priority(
    il: int, health: int, max_health: int, missiles: int, max_missiles: int, supers: int, max_supers: int
) -> float:
    if _is_super_drop(il):
        return 5.0 if supers < max_supers else 0.05
    if 0xEDA3 <= il <= 0xEDB5:
        return 4.0 if health < max_health else 0.05
    if _is_missile_drop(il):
        return 2.5 if missiles < max_missiles else 0.05
    if 0xED8D <= il <= 0xED9F:
        return 1.5 if health < max_health else 0.05
    if _is_pb_drop(il):
        return 2.0
    return 0.5


def _pose_matches_aim(pose: int, aim_btns: tuple[str, ...]) -> bool:
    if aim_btns == ("UP",):
        return pose in (3, 4, 21, 22, 41, 42, 61, 62, 103, 104)
    if aim_btns == ("R",):
        return pose in (5, 6, 11, 12, 23, 24, 43, 44, 63, 64, 105, 106, 113, 114, 137, 138)
    if aim_btns == ("L",):
        return pose in (7, 8, 13, 14, 25, 26, 45, 46, 65, 66, 107, 108, 115, 116)
    if aim_btns == ():
        return pose in (1, 2, 9, 10, 19, 20, 27, 28, 39, 40, 49, 50, 81, 82, 135, 136)
    return False


def _aim_left_from_wall(
    sx: int, sy: int, tx: float, ty: float, grounded: bool, cfg: BotwoonCleanConfig, *, is_beam: bool
) -> tuple[str, ...] | None:
    """Return aim buttons for left-facing shots from the right wall."""
    adx = sx - tx
    if is_beam and math.hypot(adx, ty - (sy - 12)) > 218.0:
        return None
    if abs(tx - sx) <= cfg.aim_tol_up and ty < sy - 16:
        return ("UP",)
    if adx < 6:
        return None
    tol_h = cfg.aim_tol_h + (4 if is_beam else 0)
    if abs(ty - (sy - 8)) <= tol_h:
        return ()
    tol_d = cfg.aim_tol_diag + (4 if is_beam else 0)
    if ty < sy - 14 and abs(ty - ((sy - 7) - adx)) <= tol_d:
        return ("R",)
    if not grounded and ty > sy and abs(ty - ((sy - 15) + adx)) <= tol_d:
        return ("L",)
    return None


def _desired_jump_y_and_aim(sx: int, tx: float, ty: float) -> tuple[float | None, tuple[str, ...]]:
    adx = sx - tx
    if abs(tx - sx) <= 18 and ty < BOTWOON_FLOOR_Y - 16:
        return float(BOTWOON_FLOOR_Y), ("UP",)
    if adx < 8:
        return None, ()
    y_horiz, y_diag = ty + 8.0, ty + 7.0 + adx
    cands = [
        c for c in ((y_horiz, ()), (y_diag, ("R",)))
        if 78.0 <= c[0] <= float(BOTWOON_FLOOR_Y)
    ]
    return max(cands, key=lambda c: c[0]) if cands else (None, ())


def _sky_clear_at_wall(
    sx: int, sy: int, target_y: float, snap: BotwoonRamSnapshot, bvx: float, bvy: float, spit_vel: dict[int, tuple[float, float]]
) -> bool:
    """True when rising along the right wall avoids head, body, and spits."""
    y_lo, y_hi = min(sy, target_y) - 24, max(sy, target_y) + 12
    if snap.vulnerable:
        bx, by = float(snap.boss_x), float(snap.boss_y)
        for k in (0, 4, 8):
            if abs(bx + bvx * k - sx) < 34 and y_lo <= by + bvy * k <= y_hi:
                return False
    if any(abs(px - sx) < 28 and y_lo <= py <= y_hi for px, py in snap.body_segments):
        return False
    for slot, px, py in snap.spits:
        vx, vy = spit_vel.get(slot, (0.0, 0.0))
        for k in (0, 4, 8):
            if abs(px + vx * k - sx) < 22 and y_lo <= py + vy * k <= y_hi:
                return False
    return True


def _spit_threat_at(
    sx: int, sy: int, snap: BotwoonRamSnapshot, spit_vel: dict[int, tuple[float, float]]
) -> tuple[str, float] | None:
    """Predict if any live spit intersects Samus within 26 frames."""
    best_t = 999.0
    threat: tuple[float, float] | None = None
    for slot, px, py in snap.spits:
        vx, vy = spit_vel.get(slot, (0.0, 0.0))
        for t in range(0, 26):
            hx, hy = px + vx * t, py + vy * t
            if abs(hx - sx) < 18 and abs(hy - sy) < 25:
                if t < best_t:
                    best_t, threat = float(t), (vy, hy)
                break
    if threat is None:
        return None
    vy, hy = threat
    return ("crouch", best_t) if (hy <= BOTWOON_FLOOR_Y - 12 and abs(vy) < 1.2) else ("jump", best_t)


def _hop_align_buttons(
    sx: int, sy: int, lead_x: float, lead_y: float, grounded: bool, vdir: int,
    snap: BotwoonRamSnapshot, bvx: float, bvy: float, mem: _BotwoonStepMemory,
    base_btns: list[str],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    want_y, pre_aim = _desired_jump_y_and_aim(sx, lead_x, lead_y)
    btns = list(base_btns)
    if (
        want_y is not None
        and want_y < sy - 10
        and _sky_clear_at_wall(sx, sy, want_y, snap, bvx, bvy, mem.spit_vel or {})
    ):
        if (grounded and not mem.a_prev) or (vdir == 1 and sy > want_y + 4):
            btns.append("A")
        btns.extend(pre_aim)
    return tuple(dict.fromkeys(btns)), pre_aim


def _post_kill_step(
    state: SuperMetroidState, snap: BotwoonRamSnapshot, mem: _BotwoonStepMemory,
    fight_frame: int, cfg: BotwoonCleanConfig, grounded: bool,
) -> tuple[tuple[str, ...], str]:
    sx, sy = int(state.samus_x), int(state.samus_y)
    sel, facing, vdir = int(state.selected_item), int(state.facing), int(state.vertical_direction)
    if mem.kill_frame is None:
        mem.kill_frame = fight_frame
    dt = fight_frame - mem.kill_frame
    mem.select_prev = False
    if sel != WEAPON_BEAM:
        mem.a_prev = False
        return ("Y",), "botwoon_post_kill_beam"
    if snap.wall_open:
        btns: list[str] = ["RIGHT", "B"]
        need_jump = (
            grounded and (
                (256 <= sx <= 290 and sy >= 180)
                or (340 <= sx <= 375 and sy >= 164)
                or (410 <= sx <= 452 and sy >= 148)
            )
        ) or (vdir == 1 and ((sx < 370 and sy > 140) or (sx >= 370 and sy > 122)))
        if need_jump and (not grounded or not mem.a_prev):
            btns.append("A")
        if sx >= 340 and sy <= 165 and fight_frame % 7 == 0:
            btns.append("X")
        mem.a_prev = "A" in btns
        return tuple(btns), "botwoon_exit_east"
    if dt < cfg.corpse_avoid_until_dt:
        mem.a_prev = False
        if snap.boss_x >= 195 and sx > 176:
            return ("LEFT", "B"), "botwoon_avoid_corpse"
        if snap.boss_x < 195 and sx < 230:
            return ("RIGHT", "B"), "botwoon_avoid_corpse"
        return (), "botwoon_avoid_corpse"
    need_more = (
        int(state.health) < int(state.max_health)
        or int(state.super_missiles) < int(state.max_super_missiles)
        or int(state.missiles) < int(state.max_missiles)
    )
    if snap.pickups and dt < cfg.harvest_until_dt and need_more:
        _, px, py = max(
            snap.pickups,
            key=lambda p: _pickup_priority(
                p[0], int(state.health), int(state.max_health),
                int(state.missiles), int(state.max_missiles),
                int(state.super_missiles), int(state.max_super_missiles),
            ) * 100.0 - abs(p[1] - sx) - abs(p[2] - sy) * 0.5,
        )
        btns = ["RIGHT", "B"] if px > sx + 5 else (["LEFT", "B"] if px < sx - 5 else [])
        if py < sy - 18 and abs(px - sx) < 34 and ((grounded and not mem.a_prev) or (not grounded and vdir == 1 and sy > py)):
            btns.append("A")
        mem.a_prev = "A" in btns
        return tuple(btns), "botwoon_harvest_drop"
    mem.a_prev = False
    if sx < cfg.wall_x:
        return ("RIGHT", "B"), "botwoon_stage_wall"
    return (("RIGHT",) if facing != 8 else ()), "botwoon_stage_wall"


def clean_botwoon_step_action(
    state: SuperMetroidState,
    snap: BotwoonRamSnapshot,
    mem: _BotwoonStepMemory,
    fight_frame: int,
    config: BotwoonCleanConfig | None = None,
) -> tuple[tuple[str, ...], str]:
    """Pure one-frame reactive decision for Clean Botwoon fight and exit."""
    cfg = config or BotwoonCleanConfig()
    sx, sy = int(state.samus_x), int(state.samus_y)
    sel, facing, pose = int(state.selected_item), int(state.facing), int(state.pose)
    vdir = int(state.vertical_direction)
    grounded = vdir == 0 and int(state.velocity_y) == 0 and sy >= 150

    bx, by = snap.boss_x, snap.boss_y
    bvx = max(-6.0, min(6.0, float(bx - mem.prev_bx)))
    bvy = max(-6.0, min(6.0, float(by - mem.prev_by)))
    mem.prev_bx, mem.prev_by = bx, by

    assert mem.prev_spits is not None and mem.spit_vel is not None
    cur_spits: dict[int, tuple[int, int]] = {}
    for slot, px, py in snap.spits:
        cur_spits[slot] = (px, py)
        if slot in mem.prev_spits:
            svx, svy = float(px - mem.prev_spits[slot][0]), float(py - mem.prev_spits[slot][1])
            if abs(svx) < 12 and abs(svy) < 12:
                mem.spit_vel[slot] = (svx, svy)
        else:
            mem.spit_vel[slot] = (0.0, 0.0)
    mem.prev_spits = cur_spits

    if snap.boss_hp == 0:
        return _post_kill_step(state, snap, mem, fight_frame, cfg, grounded)

    chg = snap.charge
    has_charged = sel == WEAPON_BEAM and chg >= cfg.charge_full
    wall_min_x = cfg.wall_x - cfg.wall_tol

    spit_threat = _spit_threat_at(sx, sy, snap, mem.spit_vel)
    if spit_threat is not None:
        action_kind, t_hit = spit_threat
        if action_kind == "jump" and t_hit <= 18 and _sky_clear_at_wall(sx, sy, 125.0, snap, bvx, bvy, mem.spit_vel):
            btns = ["A"] if ((grounded and not mem.a_prev) or (vdir == 1 and sy > 125)) else []
            if sel == WEAPON_BEAM and chg >= 10:
                btns.append("X")
            mem.a_prev, mem.select_prev = ("A" in btns), False
            return tuple(btns), "botwoon_dodge_spit_jump"
        if action_kind == "crouch" and grounded:
            btns = ["DOWN", "X"] if (sel == WEAPON_BEAM and chg >= 10) else ["DOWN"]
            mem.a_prev, mem.select_prev = False, False
            return tuple(btns), "botwoon_dodge_spit_crouch"

    if sx < wall_min_x:
        path_blocked = (
            (snap.vulnerable and sx < bx < sx + 48 and by > 148)
            or any(sx < px < sx + 38 and py > 148 for px, py in snap.body_segments)
            or any(sx < px < sx + 38 and py > 152 for _, px, py in snap.spits)
        )
        btns = ["RIGHT", "B", "A"] if (path_blocked and grounded and not mem.a_prev) else ["RIGHT", "B"]
        mem.a_prev, mem.select_prev, mem.prev_aim, mem.aim_count = ("A" in btns), False, None, 0
        return tuple(btns), "botwoon_to_right_wall"

    if facing != 4:
        mem.select_prev, mem.prev_aim, mem.aim_count = False, None, 0
        if has_charged and sx >= cfg.wall_x - 1 and grounded and not mem.a_prev:
            mem.a_prev = True
            return ("LEFT", "A", "X"), "botwoon_wall_turn_charged"
        mem.a_prev = False
        return ("LEFT",), "botwoon_wall_face_left"

    if not snap.vulnerable:
        mem.prev_aim, mem.aim_count, mem.select_prev, mem.a_prev = None, 0, False, False
        if sel != WEAPON_BEAM:
            return ("Y",), "botwoon_hide_beam"
        pre_aim = _aim_left_from_wall(sx, sy, float(bx), float(by), grounded, cfg, is_beam=True)
        return (*(pre_aim or ()), "X"), "botwoon_hide_precharge"

    boss_speed = math.hypot(bvx, bvy)
    want_super = int(state.super_missiles) > cfg.super_reserve and snap.boss_hp >= 200 and (snap.peeking or boss_speed <= cfg.ammo_max_speed)
    want_missile = (not want_super) and int(state.missiles) > cfg.missile_reserve and (snap.peeking or boss_speed <= cfg.ammo_max_speed)
    use_beam_now = has_charged or (not want_super and not want_missile)

    if snap.peeking:
        lead_x, lead_y = float(bx), float(by)
    else:
        spd = cfg.proj_speed_beam if use_beam_now else cfg.proj_speed_ammo
        lsc = cfg.lead_scale_beam if use_beam_now else cfg.lead_scale_ammo
        t_flight = min(14.0, (math.hypot(bx - sx, by - (sy - 12)) / spd) * lsc)
        lead_x, lead_y = bx + bvx * t_flight, by + bvy * t_flight

    aim = _aim_left_from_wall(sx, sy, lead_x, lead_y, grounded, cfg, is_beam=use_beam_now)

    if has_charged:
        mem.select_prev = False
        if aim is not None:
            ready_pose = _pose_matches_aim(pose, aim) or (mem.prev_aim == aim and mem.aim_count >= 1)
            mem.a_prev = False
            if ready_pose:
                mem.prev_aim, mem.aim_count, mem.last_shot_frame = None, 0, fight_frame
                return aim, "botwoon_release_charged"
            mem.aim_count = mem.aim_count + 1 if mem.prev_aim == aim else 1
            mem.prev_aim = aim
            return (*aim, "X"), "botwoon_preaim_charged"
        out_btns, pre_aim = _hop_align_buttons(sx, sy, lead_x, lead_y, grounded, vdir, snap, bvx, bvy, mem, ["X"])
        if out_btns == ("X",) and abs(lead_x - sx) <= cfg.aim_tol_up:
            out_btns = ("X", "UP")
        mem.a_prev = "A" in out_btns
        mem.prev_aim, mem.aim_count = (pre_aim, 1) if pre_aim else (None, 0)
        return out_btns, "botwoon_hop_align_charged"

    desired_sel = WEAPON_SUPERS if want_super else (WEAPON_MISSILES if want_missile else WEAPON_BEAM)
    if sel != desired_sel:
        mem.prev_aim, mem.aim_count, mem.a_prev = None, 0, False
        if desired_sel == WEAPON_BEAM:
            mem.select_prev = False
            return ("Y",), "botwoon_sel_beam"
        btns = ["SELECT"] if not mem.select_prev else []
        mem.select_prev = not mem.select_prev
        if aim is not None:
            btns.extend(aim)
        return tuple(btns), f"botwoon_sel_w{desired_sel}"
    mem.select_prev = False

    if desired_sel in (WEAPON_MISSILES, WEAPON_SUPERS):
        cd = cfg.fire_cd_super if desired_sel == WEAPON_SUPERS else cfg.fire_cd_missile
        if aim is not None:
            ready_pose = _pose_matches_aim(pose, aim) or (mem.prev_aim == aim and mem.aim_count >= 1)
            btns = list(aim)
            if ready_pose and fight_frame - mem.last_shot_frame >= cd:
                btns.append("X")
                mem.last_shot_frame = fight_frame
            mem.aim_count = mem.aim_count + 1 if mem.prev_aim == aim else 1
            mem.prev_aim, mem.a_prev = aim, False
            return tuple(btns), f"botwoon_fire_w{desired_sel}"
        out_btns, pre_aim = _hop_align_buttons(sx, sy, lead_x, lead_y, grounded, vdir, snap, bvx, bvy, mem, [])
        mem.a_prev = "A" in out_btns
        mem.prev_aim, mem.aim_count = (pre_aim, 1) if pre_aim else (None, 0)
        return out_btns, f"botwoon_hop_align_w{desired_sel}"

    if aim is not None:
        mem.aim_count = mem.aim_count + 1 if mem.prev_aim == aim else 1
        mem.prev_aim, mem.a_prev = aim, False
        return ("X", *aim), "botwoon_charge_beam"
    mem.prev_aim, mem.aim_count = None, 0
    if chg >= cfg.prehop_charge:
        out_btns, _ = _hop_align_buttons(sx, sy, lead_x, lead_y, grounded, vdir, snap, bvx, bvy, mem, ["X"])
        mem.a_prev = "A" in out_btns
        return out_btns, "botwoon_charge_beam"
    mem.a_prev = False
    return ("X",), "botwoon_charge_beam"


def play_botwoon_clean_fight(
    session: ControllerSession,
    *,
    config: BotwoonCleanConfig | None = None,
) -> BotwoonCleanResult:
    """Run the Clean reactive Botwoon fight, drop harvest, and exit to ``0xD7E4``."""
    cfg = config or BotwoonCleanConfig()
    require_room(session, ROOM_BOTWOON, "botwoon_clean")
    env = getattr(session, "env", None)
    start_frame = session.frame
    st0 = session.state
    min_hp = int(st0.health)
    prev_hp = int(st0.health)
    prev_bhp = int(st0.enemy0_hp) or BOTWOON_MAX_HP
    hits = 0
    dmgs = 0
    snap0 = read_botwoon_ram(env) if env is not None else None
    mem = _BotwoonStepMemory(
        prev_bx=snap0.boss_x if snap0 is not None else int(st0.enemy0_x),
        prev_by=snap0.boss_y if snap0 is not None else int(st0.enemy0_y),
    )

    for fight_frame in range(cfg.max_fight_frames):
        st = session.state
        elapsed = session.frame - start_frame
        if int(st.health) <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            return BotwoonCleanResult(
                "samus_died", elapsed, mem.kill_frame, 0, 0, int(st.missiles),
                int(st.super_missiles), int(st.power_bombs), hits, dmgs, botwoon_boss_bit_set(session),
            )
        if int(st.room_id) == ROOM_BOTWOON_ETANK and int(st.game_state) == 8 and int(st.door_transition) == 0:
            bit_set = botwoon_boss_bit_set(session)
            return BotwoonCleanResult(
                "botwoon_cleared" if bit_set else "exited_without_boss_bit", elapsed, mem.kill_frame,
                int(st.health), min_hp, int(st.missiles), int(st.super_missiles), int(st.power_bombs),
                hits, dmgs, bit_set,
            )
        if (
            int(st.room_id) != ROOM_BOTWOON
            or int(st.door_transition) != 0
            or int(st.game_state) != 8
        ):
            mem.a_prev = False
            mem.select_prev = False
            hold(session, 1, "RIGHT", "B", reason="botwoon_door_wait")
            continue

        if is_morph(int(st.pose)):
            mem.a_prev = False
            mem.select_prev = False
            try:
                unmorph(session)
            except Exception:
                hold(session, 1, reason="botwoon_unmorph")
            continue

        if int(st.health) < min_hp:
            min_hp = int(st.health)
        if int(st.health) < prev_hp:
            dmgs += 1
        prev_hp = int(st.health)

        snap = read_botwoon_ram(env, check_post_kill=(mem.kill_frame is not None))
        if snap.boss_hp < prev_bhp:
            hits += 1
            prev_bhp = snap.boss_hp

        btns, reason = clean_botwoon_step_action(st, snap, mem, fight_frame, cfg)
        if btns:
            hold(session, 1, *btns, reason=reason)
        else:
            hold(session, 1, reason=reason)

    st = session.state
    return BotwoonCleanResult(
        "timeout", session.frame - start_frame, mem.kill_frame, int(st.health), min_hp,
        int(st.missiles), int(st.super_missiles), int(st.power_bombs), hits, dmgs,
        botwoon_boss_bit_set(session),
    )


def play_botwoon_clean_fight_and_exit(
    session: ControllerSession,
    *,
    config: BotwoonCleanConfig | None = None,
) -> SuperMetroidState:
    """Clean reactive Botwoon fight + drop harvest + settled exit to ``0xD7E4``."""
    result = play_botwoon_clean_fight(session, config=config)
    if result.outcome != "botwoon_cleared" or not result.boss_bit_set:
        raise RuntimeError(
            f"botwoon_clean: failed ({result.outcome}, frames={result.frames}, "
            f"hits={result.hits_landed}, boss_bit={result.boss_bit_set}): {session.state}"
        )
    return session.state


# Ammo the fight stops spending at. With the defaults (4 Missiles, 2 Supers) a
# slow-drop entry reaches Draygon too short to clear a turret, and the rooms
# after her farm for a Super.
STOCKED_MISSILE_RESERVE = 8
STOCKED_SUPER_RESERVE = 3

ADDR_SAMUS_COOLDOWN = 0x0CCC
_BOTWOON_CROUCH_POSES = frozenset({39, 40, 53, 54, 61, 62, 113, 114, 115, 116})


@dataclass(frozen=True)
class BotwoonFastConfig:
    """Parameters for the shot-verified (save/restore lookahead) Clean Botwoon skill."""

    open_x: int = 134
    wall_x: int = 218
    retreat_bx: int = 108
    reapproach_x: int | None = None
    shift_after_shots: int = 0
    skip_peek_kill: bool = False
    super_reserve: int = 0
    missile_reserve: int = 0
    c1_missile_reserve: int = 0  # hold extra Missiles in Cycle 1 so Charge #2 lands before HIDE
    retreat_on_supers_done: bool = False
    prefire_charge: bool = True
    final_delay: int = 0
    zero_waste_missiles: bool = False
    missiles_last: bool = False
    finish_ammo_first: bool = True
    horizon_ammo: int = 28
    horizon_beam: int = 26
    harvest_min_supers: int = 5
    harvest_min_missiles: int = 2
    harvest_min_health: int = 55
    harvest_min_pb: int = 2
    harvest_until_dt: int = 340
    # Keep sweeping drops after the east wall opens (until harvest_until_dt): the owner saw
    # v10 leave a Super and three Missile drops floating on the path to the wall.
    harvest_after_wall: bool = False
    max_fight_frames: int = 1_650
    use_wave_sba: bool = False
    sba_x: int = 168
    sba_start_f: int = 0
    pause_wave_only: bool = False
    pause_wait: int = 0
    fast_wall_exit: bool = False
    post_kill_pause: tuple[int, int] | None = None


def _pause_wave_only(session: ControllerSession, *, extra_wait: int = 0) -> int:
    """Cleanly unequip Ice/Spazer to 0x1001 via Pause Equipment screen (0f if already 0x1001)."""
    if (read_wram_u16(session.env, 0x09A8) & 0x1001) != 0x1001:
        return 0
    return equip_beams_via_pause(
        session, 0x1001, exact=True, extra_wait=extra_wait, label="botwoon_pause_wave",
    )


def _pose_matches_crouch(pose: int, aim: tuple[str, ...], crouched: bool) -> bool:
    if crouched:
        if aim == ():
            return pose in (39, 40)
        if aim == ("R",):
            return pose in (113, 114)
        if aim == ("L",):
            return pose in (115, 116)
        if aim == ("UP",):
            return pose in (61, 62)
        return False
    return _pose_matches_aim(pose, aim)


def _plausible_botwoon_aims(
    sx: int, sy: int, bx: int, by: int, grounded: bool, crouched: bool
) -> list[tuple[tuple[str, ...], bool]]:
    adx = sx - bx
    out: list[tuple[tuple[str, ...], bool]] = []
    if abs(bx - sx) <= 44 and by < sy - 10:
        out.append((("UP",), False))
    if adx >= 0:
        if abs(by - (sy - 8)) <= 46:
            out.append(((), False))
        if grounded and abs(by - 193) <= 44 and by >= 165:
            out.append(((), True))
        if by < sy + 8 and abs(by - ((sy - 8) - adx)) <= 50:
            out.append((("R",), False))
        if by > sy - 20 and abs(by - ((sy - 12) + adx)) <= 50:
            out.append((("L",), False))
    out.sort(key=lambda item: (item[1] != crouched, len(item[0])))
    return out


def _verify_botwoon_shot(
    env: Any,
    snap_bytes: bytes,
    base_hp: int,
    samus_hp0: int,
    aim: tuple[str, ...],
    want_crouch: bool,
    crouched: bool,
    pose: int,
    *,
    is_charge_release: bool,
    horizon: int,
) -> int | None:
    """Save/restore lookahead: return frames to clean hit on Botwoon (strictly below ``base_hp``), else None."""
    from retro_harness.actions import buttons, idle_action

    env.em.set_state(snap_bytes)
    env.data.update_ram()
    if want_crouch and not crouched:
        env.step(buttons("DOWN", "X") if is_charge_release else buttons("DOWN"))
    elif not want_crouch and crouched:
        env.step(buttons("UP", "X") if is_charge_release else buttons("UP"))
    elif not _pose_matches_crouch(pose, aim, crouched):
        pre = buttons(*aim, "X") if is_charge_release else (buttons(*aim) if aim else idle_action())
        env.step(pre)
    fire_act = (buttons(*aim) if aim else idle_action()) if is_charge_release else buttons(*aim, "X")
    env.step(fire_act)
    wait_act = buttons("X") if is_charge_release else idle_action()
    for t in range(1, horizon + 1):
        env.step(wait_act)
        r = env.get_ram()
        if _u16_buf(r, 0x09C2) < samus_hp0:
            return None
        if _u16_buf(r, ADDR_ENEMY0_HP) < base_hp:
            return t
    return None


def _verify_botwoon_hop_shot(
    env: Any,
    snap_bytes: bytes,
    base_hp: int,
    samus_hp0: int,
    jump_frames: int,
    aim: tuple[str, ...],
    *,
    is_charge_release: bool,
    horizon: int,
) -> int | None:
    """Save/restore lookahead: return frames to clean hit after a short hop, else None."""
    from retro_harness.actions import buttons, idle_action

    env.em.set_state(snap_bytes)
    env.data.update_ram()
    j_act = buttons("A", *aim, "X") if is_charge_release else buttons("A", *aim)
    for _ in range(jump_frames):
        env.step(j_act)
        if _u16_buf(env.get_ram(), 0x09C2) < samus_hp0:
            return None
    fire_act = (buttons(*aim) if aim else idle_action()) if is_charge_release else buttons(*aim, "X")
    env.step(fire_act)
    wait_act = buttons("X") if is_charge_release else idle_action()
    for t in range(1, horizon + 1):
        env.step(wait_act)
        r = env.get_ram()
        if _u16_buf(r, 0x09C2) < samus_hp0:
            return None
        if _u16_buf(r, ADDR_ENEMY0_HP) < base_hp:
            return jump_frames + t
    return None


def _no_shot_min_hp(
    env: Any, snap_bytes: bytes, horizon: int, *, is_charge_release: bool = False
) -> int:
    """Baseline enemy0 HP if no new shot is fired (filters in-flight projectile false positives)."""
    from retro_harness.actions import buttons, idle_action

    env.em.set_state(snap_bytes)
    env.data.update_ram()
    act = buttons("X") if is_charge_release else idle_action()
    min_hp = _u16_buf(env.get_ram(), ADDR_ENEMY0_HP)
    for _ in range(horizon):
        env.step(act)
        hp = _u16_buf(env.get_ram(), ADDR_ENEMY0_HP)
        if hp < min_hp:
            min_hp = hp
    return min_hp


def _fast_drop_priority(il: int, health: int, missiles: int, supers: int, pb: int, cfg: BotwoonFastConfig) -> float:
    if _is_super_drop(il):
        return 10.0 if supers < cfg.harvest_min_supers else 0.05
    if _is_energy_drop(il):
        return 6.0 if health < cfg.harvest_min_health else 0.05
    if _is_missile_drop(il):
        return 4.0 if missiles < cfg.harvest_min_missiles else 0.05
    if _is_pb_drop(il):
        return 3.0 if pb < cfg.harvest_min_pb else 0.05
    return 0.05


def play_botwoon_verified_fight(
    session: ControllerSession,
    *,
    config: BotwoonFastConfig | None = None,
) -> BotwoonCleanResult:
    """Shot-verified Clean Botwoon fight with pre-fired charge openers and wall-top east exit."""
    cfg = config or BotwoonFastConfig()
    require_room(session, ROOM_BOTWOON, "botwoon_fast")
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return play_botwoon_clean_fight(session)

    start_frame = session.frame
    if cfg.pause_wave_only:
        _pause_wave_only(session, extra_wait=cfg.pause_wait)
    st0 = session.state
    sba_pb0 = int(st0.power_bombs)
    sba_active = cfg.use_wave_sba and sba_pb0 >= 1 and _u16_buf(env.get_ram(), 0x09A6) == 0x1001
    sba_fired_f: int | None = None
    min_hp = int(st0.health)
    prev_hp = int(st0.health)
    prev_bhp = int(st0.enemy0_hp) or BOTWOON_MAX_HP
    hits = 0
    dmgs = 0
    prev_bx, prev_by = 128, 128
    prev_spits: dict[int, tuple[int, int]] = {}
    spit_vel: dict[int, tuple[float, float]] = {}
    kill_frame: int | None = None
    row4_frame: int | None = None
    exit_j_rem = 0
    exit_prev_x = 0
    exit_stuck = 0
    exit_shot_f = -99
    retreated = cfg.open_x >= cfg.wall_x - 3
    a_prev = down_prev = up_prev = sel_prev = x_prev = False
    last_fired_f = -99
    ever_vuln = False
    saw_hide = False
    prefired_intro = False
    delay_left = cfg.final_delay
    shots_fired = 0
    did_pk_pause = False
    plan: list[tuple[tuple[str, ...], str]] = []

    for f in range(cfg.max_fight_frames):
        st = session.state
        elapsed = session.frame - start_frame
        if int(st.health) <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            return BotwoonCleanResult(
                outcome="samus_died", frames=elapsed, kill_frame=kill_frame, health=0,
                min_health=0, missiles=int(st.missiles), super_missiles=int(st.super_missiles),
                power_bombs=int(st.power_bombs), hits_landed=hits, damage_taken_events=dmgs,
                boss_bit_set=botwoon_boss_bit_set(session),
            )
        if int(st.room_id) == ROOM_BOTWOON_ETANK and int(st.game_state) == 8 and int(st.door_transition) == 0:
            bit_set = botwoon_boss_bit_set(session)
            return BotwoonCleanResult(
                outcome="botwoon_cleared" if bit_set else "exited_without_boss_bit",
                frames=elapsed, kill_frame=kill_frame, health=int(st.health), min_health=min_hp,
                missiles=int(st.missiles), super_missiles=int(st.super_missiles),
                power_bombs=int(st.power_bombs), hits_landed=hits, damage_taken_events=dmgs,
                boss_bit_set=bit_set,
            )
        if int(st.room_id) != ROOM_BOTWOON or int(st.door_transition) != 0 or int(st.game_state) != 8:
            a_prev = down_prev = up_prev = sel_prev = x_prev = False
            plan.clear()
            hold(session, 1, "RIGHT", "B", reason="botwoon_door_wait")
            continue
        if is_morph(int(st.pose)):
            a_prev = down_prev = up_prev = sel_prev = x_prev = False
            plan.clear()
            try:
                unmorph(session)
            except Exception:
                hold(session, 1, reason="botwoon_unmorph")
            continue

        if int(st.health) < min_hp:
            min_hp = int(st.health)
        if int(st.health) < prev_hp:
            dmgs += 1
        prev_hp = int(st.health)

        snap = read_botwoon_ram(env, check_post_kill=(kill_frame is not None))
        cd_ram = _u16_buf(env.get_ram(), ADDR_SAMUS_COOLDOWN)
        if snap.vulnerable:
            ever_vuln = True
        if snap.boss_hp < prev_bhp:
            hits += 1
            prev_bhp = snap.boss_hp
        if snap.boss_hp == 0 and kill_frame is None:
            kill_frame = f
            plan.clear()
        if cfg.use_wave_sba and cfg.max_fight_frames <= 1450 and f >= 920 and snap.boss_hp > 0:
            break

        sx, sy = int(st.samus_x), int(st.samus_y)
        sel, facing, pose = int(st.selected_item), int(st.facing), int(st.pose)
        vdir = int(st.vertical_direction)
        grounded = vdir == 0 and int(st.velocity_y) == 0 and sy >= 150
        crouched = pose in _BOTWOON_CROUCH_POSES

        bx, by = snap.boss_x, snap.boss_y
        bvx = max(-6.0, min(6.0, float(bx - prev_bx)))
        bvy = max(-6.0, min(6.0, float(by - prev_by)))
        prev_bx, prev_by = bx, by

        cur_spits: dict[int, tuple[int, int]] = {}
        for slot, px, py in snap.spits:
            cur_spits[slot] = (px, py)
            if slot in prev_spits:
                svx, svy = float(px - prev_spits[slot][0]), float(py - prev_spits[slot][1])
                if abs(svx) < 12 and abs(svy) < 12:
                    spit_vel[slot] = (svx, svy)
            else:
                spit_vel[slot] = (0.0, 0.0)
        prev_spits = cur_spits

        if plan:
            pbtns, preason = plan.pop(0)
            a_prev, down_prev, up_prev, x_prev, sel_prev = (
                "A" in pbtns, "DOWN" in pbtns, "UP" in pbtns, "X" in pbtns, "SELECT" in pbtns
            )
            if pbtns:
                hold(session, 1, *pbtns, reason=preason)
            else:
                hold(session, 1, reason=preason)
            continue

        # Post-kill: dodge falling corpse, sweep needed drops while wall is closed,
        # leap through top of crumbling east wall (rows 4..6) once row 5 opens,
        # short-hop the three east steps, and gate door entry on boss_bit.
        if snap.boss_hp == 0:
            assert kill_frame is not None
            dt = f - kill_frame
            if cfg.post_kill_pause is not None and not did_pk_pause and dt >= cfg.post_kill_pause[0] and not snap.pickups:
                did_pk_pause = True
                ew = cfg.post_kill_pause[1]
                hold(session, 1, "START", reason="botwoon_pk_pause")
                for _ in range(100):
                    if read_wram_u16(session.env, 0x0998) == 15:
                        break
                    hold(session, 1, reason="botwoon_pk_pause_open")
                for _ in range(max(0, ew)):
                    hold(session, 1, reason="botwoon_pk_pause_rng")
                for _ in range(200):
                    if read_wram_u16(session.env, 0x0998) != 15:
                        break
                    hold(session, 1, "START", reason="botwoon_pk_pause_close")
                for _ in range(200):
                    if read_wram_u16(session.env, 0x0998) == 8:
                        break
                    hold(session, 1, reason="botwoon_pk_pause_resume")
                continue
            if sel != WEAPON_BEAM:
                a_prev = down_prev = up_prev = sel_prev = x_prev = False
                hold(session, 1, "Y", reason="botwoon_pk_beam")
                continue
            if crouched:
                up_prev = True
                hold(session, 1, "UP", reason="botwoon_pk_stand")
                continue
            super_drops = [p for p in snap.pickups if _is_super_drop(p[0])]
            late = cfg.harvest_after_wall and dt < cfg.harvest_until_dt
            need_s_drop = bool(super_drops) and int(st.super_missiles) < cfg.harvest_min_supers and (
                late or not snap.wall_row5_open or (cfg.harvest_after_wall and int(st.super_missiles) < 5 and not snap.wall_open)
            )
            need_other_drop = (late or not snap.wall_row4_open) and bool(snap.pickups) and (
                (int(st.health) < cfg.harvest_min_health and any(_is_energy_drop(p[0]) for p in snap.pickups))
                or (int(st.missiles) < cfg.harvest_min_missiles and any(_is_missile_drop(p[0]) for p in snap.pickups))
                or (int(st.power_bombs) < cfg.harvest_min_pb and any(_is_pb_drop(p[0]) for p in snap.pickups))
            )
            if snap.wall_row4_open and row4_frame is None:
                row4_frame = f
            # While the east wall is still closed, dodge any dying spits and stay clear of Botwoon's
            # corpse (which can remain active past dt=175 if killed mid-peek, or down to by=205!).
            if not snap.wall_row4_open and not snap.pickups:
                pk_spit = _spit_threat_at(sx, sy, snap, spit_vel)
                if pk_spit is not None:
                    ak, th = pk_spit
                    if ak == "jump" and th <= 18:
                        btns = ["A"] if ((grounded and not a_prev) or (vdir == 1 and sy > 125)) else []
                        a_prev = "A" in btns
                        hold(session, 1, *btns, reason="botwoon_pk_dodge_spit")
                        continue
                    if ak == "crouch" and grounded:
                        a_prev = False
                        hold(session, 1, "DOWN", reason="botwoon_pk_crouch_spit")
                        continue
                # Never cross through Botwoon's body/head; stay on our current safe side unless pinned at right hole.
                can_duck_left = bx >= 176 and by < 152 and not any(py >= 150 and px < sx for px, py in snap.body_segments)
                safe_x = 88 if (sx < bx or can_duck_left) else 235
                if abs(sx - safe_x) > 2:
                    a_prev = False
                    mv = "RIGHT" if sx < safe_x else "LEFT"
                    hold(session, 1, mv, "B", reason="botwoon_avoid_corpse")
                    continue
                a_prev = False
                hold(session, 1, *(("RIGHT",) if facing != 8 else ()), reason="botwoon_stage_wall")
                continue
            if (snap.wall_row4_open or snap.wall_row5_open) and not need_s_drop and not need_other_drop:
                if sx >= 474 and sy <= 142 and not snap.boss_bit:
                    a_prev = False
                    hold(session, 1, *(("X",) if f % 6 == 0 else ()), reason="botwoon_wait_bit")
                    continue
                if cfg.fast_wall_exit:
                    btns = ["RIGHT", "B"]
                    exit_stuck = exit_stuck + 1 if sx <= exit_prev_x else 0
                    exit_prev_x = sx
                    if exit_j_rem > 0:
                        exit_j_rem -= 1
                        btns.append("A")
                    elif grounded and sx < 252 and (sx >= 185 or exit_stuck >= 1) and (
                        snap.wall_row5_open or (row4_frame is not None and f - row4_frame >= 14)
                    ):
                        exit_j_rem = 19
                        btns.append("A")
                    elif grounded and sx >= 252 and (
                        exit_stuck >= 1
                        or (262 <= sx <= 292 and sy >= 170)
                        or (342 <= sx <= 372 and sy >= 152)
                        or (420 <= sx <= 452 and sy >= 136)
                    ):
                        exit_j_rem = 3
                        btns.append("A")
                    if sx >= 350 and sy <= 156 and f - exit_shot_f >= 8:
                        btns.append("X")
                        exit_shot_f = f
                    elif "A" not in btns and grounded and sx >= 150 and f % 2 == 0:
                        btns.append("L")
                    a_prev = "A" in btns
                    hold(session, 1, *btns, reason="botwoon_exit_east")
                    continue
                btns = ["RIGHT", "B"]
                if sx < 252:
                    r4_dt = (f - row4_frame) if row4_frame is not None else 0
                    ready_r5 = snap.wall_row5_open or r4_dt >= 10
                    if not ready_r5 and sx >= 198:
                        a_prev = False
                        st_btn = ("LEFT",) if sx > 202 else (("RIGHT",) if facing != 8 else ())
                        hold(session, 1, *st_btn, reason="botwoon_stage_r5")
                        continue
                    peak_y = 152 if snap.wall_row10_open else (126 if snap.wall_row8_open else 90)
                    if not snap.wall_open and (
                        (grounded and sx >= 178 and not a_prev and ready_r5)
                        or (vdir == 1 and sx >= 165 and sy > peak_y)
                    ):
                        btns.append("A")
                else:
                    need_jump = (
                        grounded and (
                            (252 <= sx <= 292 and sy >= 170)
                            or (330 <= sx <= 372 and sy >= 152)
                            or (412 <= sx <= 452 and sy >= 136)
                        )
                    ) or (vdir == 1 and (
                        (sx < 288 and sy > 158)
                        or (288 <= sx < 372 and sy > 142)
                        or (sx >= 372 and sy > 126)
                    ))
                    if need_jump and (not grounded or not a_prev):
                        btns.append("A")
                if sx >= 340 and sy <= 156 and f % 6 == 0:
                    btns.append("X")
                elif "A" not in btns and sx >= 150 and f % 2 == 0:
                    btns.append("L")
                a_prev = "A" in btns
                hold(session, 1, *btns, reason="botwoon_exit_east")
                continue
            if need_s_drop or need_other_drop:
                if need_s_drop:
                    # Sweep east-first when fast_wall_exit starts from the right side so Samus finishes near the wall.
                    if cfg.fast_wall_exit:
                        _, px, py = max(super_drops, key=lambda p: (p[1], -abs(p[2] - sy)))
                    else:
                        _, px, py = min(super_drops, key=lambda p: (p[1], p[2]))
                else:
                    _, px, py = max(
                        snap.pickups,
                        key=lambda p: _fast_drop_priority(
                            p[0], int(st.health), int(st.missiles), int(st.super_missiles), int(st.power_bombs), cfg,
                        ) * 100.0 - abs(p[1] - sx) - abs(p[2] - sy) * 0.5,
                    )
                btns = ["RIGHT", "B"] if px > sx + 5 else (["LEFT", "B"] if px < sx - 5 else [])
                if py < sy - 18 and abs(px - sx) < 34 and ((grounded and not a_prev) or (not grounded and vdir == 1 and sy > py)):
                    btns.append("A")
                a_prev = "A" in btns
                hold(session, 1, *btns, reason="botwoon_harvest_drop")
                continue
            # Drops already spawned; pre-stage at x=160 facing east so row-4 sprint hits row-5 at full speed.
            target_x = 160
            a_prev = False
            if sx < target_x - 4:
                hold(session, 1, "RIGHT", "B", reason="botwoon_stage_wall")
            elif sx > target_x + 4:
                hold(session, 1, "LEFT", "B", reason="botwoon_stage_wall")
            else:
                hold(session, 1, *(("RIGHT",) if facing != 8 else ()), reason="botwoon_stage_wall")
            continue

        # Intro Wave SBA (Charge+Wave only = 0x1001): fire PB+X at sba_x, then hold sba_x while pre-selecting
        # Supers until all 4 Wave orbs smash into Botwoon and unlock cd_ram == 0 (~900-1200 free dmg -> 1-cycle kill!).
        if sba_active and snap.boss_hp > 0:
            if sba_fired_f is None:
                if int(st.power_bombs) < sba_pb0 or f >= 245:
                    sba_fired_f = f
                    prefired_intro = True
                else:
                    btns = ["RIGHT", "B"] if sx < cfg.sba_x - 3 else (["LEFT", "B"] if sx > cfg.sba_x + 3 else [])
                    if sel != 3:
                        if not sel_prev:
                            btns.append("SELECT")
                            sel_prev = True
                        else:
                            sel_prev = False
                    else:
                        sel_prev = False
                        if f >= cfg.sba_start_f:
                            btns.append("X")
                    a_prev = down_prev = up_prev = False
                    x_prev = "X" in btns
                    hold(session, 1, *btns, reason="botwoon_wave_sba")
                    continue
            if (f >= sba_fired_f + 10 and cd_ram == 0) or f >= 385:
                sba_active = False
            else:
                btns = []
                if sel != WEAPON_SUPERS:
                    if sel == 3:
                        btns.append("Y")
                        sel_prev = False
                    elif not sel_prev:
                        btns.append("SELECT")
                        sel_prev = True
                    else:
                        sel_prev = False
                elif facing != 4:
                    btns.append("LEFT")
                a_prev = down_prev = up_prev = x_prev = False
                hold(session, 1, *btns, reason="botwoon_wave_sba_hold")
                continue

        # Retreat from opening spot to right wall once shot quota / Supers finish or Botwoon pushes east / hides.
        if not retreated and ever_vuln and (
            (cfg.shift_after_shots > 0 and shots_fired >= cfg.shift_after_shots)
            or (cfg.retreat_on_supers_done and int(st.super_missiles) <= cfg.super_reserve and cd_ram > 0)
            or not snap.vulnerable
            or (cfg.shift_after_shots == 0 and bx >= cfg.retreat_bx)
            or (cfg.use_wave_sba and bx >= sx - 8)
            or any(px >= sx - 42 and py >= 145 for px, py in snap.body_segments)
        ):
            retreated = True
        anchor_x = cfg.wall_x if retreated else cfg.open_x
        if (
            retreated
            and cfg.reapproach_x is not None
            and snap.vulnerable
            and bx < cfg.reapproach_x - 36
            and by < 185
            and not any(px >= cfg.reapproach_x - 28 and py >= 140 for px, py in snap.body_segments)
        ):
            anchor_x = cfg.reapproach_x

        spit_threat = _spit_threat_at(sx, sy, snap, spit_vel)
        if spit_threat is not None:
            ak, th = spit_threat
            if ak == "jump" and th <= 18 and _sky_clear_at_wall(sx, sy, 125.0, snap, bvx, bvy, spit_vel):
                btns = ["A"] if ((grounded and not a_prev) or (vdir == 1 and sy > 125)) else []
                if sel == WEAPON_BEAM and snap.charge >= 10:
                    btns.append("X")
                a_prev, x_prev = ("A" in btns), ("X" in btns)
                down_prev = up_prev = sel_prev = False
                hold(session, 1, *btns, reason="botwoon_dodge_spit_jump")
                continue
            if ak == "crouch" and grounded and not crouched and not down_prev:
                btns = ["DOWN", "X"] if (sel == WEAPON_BEAM and snap.charge >= 10) else ["DOWN"]
                down_prev, x_prev = True, ("X" in btns)
                a_prev = up_prev = sel_prev = False
                hold(session, 1, *btns, reason="botwoon_dodge_spit_crouch")
                continue

        eff_m_res = cfg.missile_reserve if saw_hide else max(cfg.missile_reserve, cfg.c1_missile_reserve)
        if sx < anchor_x - 3 or (cfg.reapproach_x is not None and anchor_x == cfg.reapproach_x and sx > anchor_x + 12):
            if crouched and not up_prev:
                up_prev = True
                hold(session, 1, "UP", *(("X",) if sel == WEAPON_BEAM and snap.charge >= 1 else ()), reason="botwoon_mv_stand")
                continue
            mv_dir = "RIGHT" if sx < anchor_x else "LEFT"
            path_blk = (
                (snap.vulnerable and ((mv_dir == "RIGHT" and sx < bx < sx + 48) or (mv_dir == "LEFT" and sx - 48 < bx < sx)) and by > 148)
                or any(((mv_dir == "RIGHT" and sx < px < sx + 38) or (mv_dir == "LEFT" and sx - 38 < px < sx)) and py > 148 for px, py in snap.body_segments)
                or any(((mv_dir == "RIGHT" and sx < px < sx + 38) or (mv_dir == "LEFT" and sx - 38 < px < sx)) and py > 152 for _, px, py in snap.spits)
            )
            btns = [mv_dir, "B"]
            if path_blk and grounded and not a_prev:
                btns.append("A")
            if (
                retreated
                and cfg.retreat_on_supers_done
                and int(st.super_missiles) <= cfg.super_reserve
                and int(st.missiles) > eff_m_res
                and sel != WEAPON_MISSILES
            ):
                if sel == WEAPON_SUPERS:
                    btns.append("Y")
                    sel_prev = False
                elif not sel_prev:
                    btns.append("SELECT")
                    sel_prev = True
                else:
                    sel_prev = False
            else:
                sel_prev = False
                if sel == WEAPON_BEAM and (snap.charge >= 1 or not ever_vuln):
                    btns.append("X")
            a_prev, x_prev = ("A" in btns), ("X" in btns)
            down_prev = up_prev = False
            hold(session, 1, *btns, reason="botwoon_to_anchor")
            continue

        if facing != 4:
            btns = ["LEFT"]
            if sel == WEAPON_BEAM and snap.charge >= CHARGE_FULL and grounded and not a_prev and snap.vulnerable:
                btns.extend(("A", "X"))
            elif sel == WEAPON_BEAM and (snap.charge >= 1 or not ever_vuln):
                btns.append("X")
            elif (
                retreated
                and cfg.retreat_on_supers_done
                and int(st.super_missiles) <= cfg.super_reserve
                and int(st.missiles) > eff_m_res
                and sel != WEAPON_MISSILES
                and not sel_prev
            ):
                btns.append("SELECT")
                sel_prev = True
            else:
                sel_prev = False
            a_prev, x_prev = ("A" in btns), ("X" in btns)
            down_prev = up_prev = False
            hold(session, 1, *btns, reason="botwoon_face_left")
            continue

        chg = snap.charge
        has_charged = sel == WEAPON_BEAM and chg >= CHARGE_FULL

        if not snap.vulnerable:
            if ever_vuln:
                saw_hide = True
            # Pre-fire a charged shot during intro or hide whenever lookahead confirms
            # it hits right as Botwoon becomes vulnerable (overlapping 20f+ of cooldown).
            # When final_delay > 0 on the killing shot, skip prefire so delay_left shifts
            # the exact kill frame (and drop RNG seed) in the vulnerable loop.
            check_pf = (f >= 180 and (f % 2 == 0 or f >= 230)) if not saw_hide else (f % 2 == 0)
            if cfg.prefire_charge and has_charged and cd_ram == 0 and check_pf and not (
                snap.boss_hp <= 300 and (delay_left > 0 or (cfg.skip_peek_kill and saw_hide))
            ):
                state_snap = env.em.get_state()
                best_plan: list[tuple[tuple[str, ...], str]] | None = None
                best_t = 999
                pf_cands = (
                    [(("R",), False), ((), False), (("UP",), False)]
                    if not saw_hide
                    else [(("R",), False), ((), False), (("UP",), False), ((), True)]
                )
                for aim, wc in pf_cands:
                    dt_hit = _verify_botwoon_shot(
                        env, state_snap, snap.boss_hp, int(st.health), aim, wc, crouched, pose,
                        is_charge_release=True, horizon=24,
                    )
                    if dt_hit is not None and dt_hit < best_t:
                        best_t = dt_hit
                        seq: list[tuple[tuple[str, ...], str]] = []
                        if wc and not crouched:
                            seq.append((("DOWN", "X"), "botwoon_pf_crouch"))
                        elif not wc and crouched:
                            seq.append((("UP", "X"), "botwoon_pf_stand"))
                        elif not _pose_matches_crouch(pose, aim, crouched):
                            seq.append(((*aim, "X"), "botwoon_pf_aim"))
                        seq.append((aim, "botwoon_pf_fire"))
                        best_plan = seq
                env.em.set_state(state_snap)
                env.data.update_ram()
                if best_plan is not None and snap.boss_hp <= 300 and delay_left > 0:
                    delay_left -= 1
                    best_plan = None
                if best_plan is not None:
                    if not saw_hide:
                        prefired_intro = True
                    shots_fired += 1
                    last_fired_f = f + len(best_plan) - 1
                    plan.extend(best_plan)
                    pbtns, preason = plan.pop(0)
                    a_prev, down_prev, up_prev, x_prev = (
                        "A" in pbtns, "DOWN" in pbtns, "UP" in pbtns, "X" in pbtns
                    )
                    if pbtns:
                        hold(session, 1, *pbtns, reason=preason)
                    else:
                        hold(session, 1, reason=preason)
                    continue

            down_prev = up_prev = a_prev = False
            if prefired_intro and not saw_hide:
                want_w = WEAPON_SUPERS if int(st.super_missiles) > cfg.super_reserve else (
                    WEAPON_MISSILES if int(st.missiles) > eff_m_res else WEAPON_BEAM
                )
                if sel != want_w and want_w != WEAPON_BEAM:
                    if sel > want_w:
                        btns = ["Y", "R"]
                        sel_prev = False
                    else:
                        btns = ["SELECT", "R"] if not sel_prev else ["R"]
                        sel_prev = not sel_prev
                    x_prev = False
                    hold(session, 1, *btns, reason="botwoon_intro_sel")
                    continue
                if sel == want_w and want_w != WEAPON_BEAM:
                    sel_prev = False
                    x_prev = False
                    hold(session, 1, "R", reason="botwoon_intro_cd_wait")
                    continue

            sel_prev = False
            # Always pre-charge beam during HIDE for a free 300-dmg opener when Botwoon emerges.
            if sel != WEAPON_BEAM:
                x_prev = True
                hold(session, 1, "Y", "X", reason="botwoon_hide_beam")
                continue
            if crouched:
                x_prev = True
                up_prev = True
                hold(session, 1, "UP", "X", reason="botwoon_hide_stand")
                continue
            pre_aim = ("R",) if not saw_hide else ()
            x_prev = True
            hold(session, 1, *pre_aim, "X", reason="botwoon_hide_precharge")
            continue

        want_super = int(st.super_missiles) > cfg.super_reserve and snap.boss_hp >= 200
        avail_m = max(0, int(st.missiles) - eff_m_res)
        if cfg.missiles_last and not want_super:
            in_flight_m = 100 if (sel == WEAPON_MISSILES and (f - last_fired_f) <= 16) else 0
            want_missile = avail_m > 0 and max(0, snap.boss_hp - in_flight_m) <= 100 * avail_m
        elif cfg.zero_waste_missiles:
            in_flight_m = 100 if (sel == WEAPON_MISSILES and (f - last_fired_f) <= 16) else 0
            eff_hp = max(0, snap.boss_hp - in_flight_m)
            rem_hp = eff_hp % 300
            need_m = 3 if rem_hp == 0 else (rem_hp + 99) // 100
            want_missile = (not want_super) and avail_m >= need_m
        else:
            want_missile = (not want_super) and avail_m > 0
        desired_sel = WEAPON_BEAM if has_charged else (
            WEAPON_SUPERS if want_super else (WEAPON_MISSILES if want_missile else WEAPON_BEAM)
        )

        if sel != desired_sel:
            a_prev = down_prev = up_prev = False
            if desired_sel == WEAPON_BEAM:
                sel_prev = False
                x_prev = True
                hold(session, 1, "Y", "X", reason="botwoon_sel_beam")
            elif desired_sel == WEAPON_MISSILES and sel == WEAPON_SUPERS:
                sel_prev = False
                x_prev = False
                hold(session, 1, "Y", reason="botwoon_sel_y2m")
            else:
                x_prev = False
                btns = ["SELECT"] if not sel_prev else []
                sel_prev = not sel_prev
                hold(session, 1, *btns, reason=f"botwoon_sel_w{desired_sel}")
            continue
        sel_prev = False

        ready_fire = (has_charged and cd_ram == 0) or (
            desired_sel in (WEAPON_SUPERS, WEAPON_MISSILES) and cd_ram == 0 and not x_prev
        )
        if ready_fire:
            is_chg = has_charged
            horizon = cfg.horizon_beam if is_chg else cfg.horizon_ammo
            cands = _plausible_botwoon_aims(sx, sy, bx, by, grounded, crouched)
            if cands or (grounded and by < sy - 18):
                state_snap = env.em.get_state()
                base_hp = (
                    _no_shot_min_hp(env, state_snap, horizon, is_charge_release=is_chg)
                    if (f - last_fired_f) <= 28
                    else snap.boss_hp
                )
                best_plan = None
                best_t = 999
                if base_hp > 0:
                    for aim, wc in cands:
                        dt_hit = _verify_botwoon_shot(
                            env, state_snap, base_hp, int(st.health), aim, wc, crouched, pose,
                            is_charge_release=is_chg, horizon=horizon,
                        )
                        if dt_hit is not None and dt_hit < best_t:
                            best_t = dt_hit
                            seq = []
                            if wc and not crouched:
                                seq.append((("DOWN", "X") if is_chg else ("DOWN",), "botwoon_v_crouch"))
                            elif not wc and crouched:
                                seq.append((("UP", "X") if is_chg else ("UP",), "botwoon_v_stand"))
                            elif not _pose_matches_crouch(pose, aim, crouched):
                                seq.append(((*aim, "X") if is_chg else aim, "botwoon_v_preaim"))
                            seq.append((aim if is_chg else (*aim, "X"), "botwoon_v_fire"))
                            best_plan = seq
                            if best_t <= 10:
                                break
                    if best_plan is None and grounded and not crouched and by < sy - 16 and bx <= sx + 28 and (
                        cfg.shift_after_shots > 0 or (f % 2 == 0 and _sky_clear_at_wall(
                            sx, sy, max(82.0, float(by)), snap, bvx, bvy, spit_vel
                        ))
                    ):
                        h_jfs = (4, 8, 12, 16, 20) if cfg.shift_after_shots > 0 else (5, 10, 16, 22)
                        h_aims = (("UP",), ("R",), ()) if cfg.shift_after_shots > 0 else ((), ("R",))
                        for jf in h_jfs:
                            for h_aim in h_aims:
                                dt_hit = _verify_botwoon_hop_shot(
                                    env, state_snap, base_hp, int(st.health), jf, h_aim,
                                    is_charge_release=is_chg, horizon=horizon,
                                )
                                if dt_hit is not None and dt_hit < best_t:
                                    best_t = dt_hit
                                    j_btns = ("A", *h_aim, "X") if is_chg else ("A", *h_aim)
                                    f_btns = h_aim if is_chg else (*h_aim, "X")
                                    best_plan = [(j_btns, "botwoon_v_hop")] * jf + [(f_btns, "botwoon_v_hop_fire")]
                                    break
                            if best_plan is not None:
                                break
                env.em.set_state(state_snap)
                env.data.update_ram()
                kill_dmg = 100 if desired_sel == WEAPON_MISSILES else 300
                if best_plan is not None and base_hp <= kill_dmg:
                    if cfg.skip_peek_kill and saw_hide and len(snap.body_segments) == 0:
                        best_plan = None
                    elif delay_left > 0:
                        delay_left -= 1
                        best_plan = None
                if best_plan is not None:
                    shots_fired += 1
                    last_fired_f = f + len(best_plan) - 1
                    plan.extend(best_plan)
                    pbtns, preason = plan.pop(0)
                    a_prev, down_prev, up_prev, x_prev = (
                        "A" in pbtns, "DOWN" in pbtns, "UP" in pbtns, "X" in pbtns
                    )
                    if pbtns:
                        hold(session, 1, *pbtns, reason=preason)
                    else:
                        hold(session, 1, reason=preason)
                    continue

        if crouched and by < 170 and not up_prev:
            up_prev = True
            x_prev = sel == WEAPON_BEAM
            hold(session, 1, "UP", *(("X",) if sel == WEAPON_BEAM else ()), reason="botwoon_uncrouch")
            continue
        down_prev = up_prev = a_prev = False
        if sel == WEAPON_BEAM:
            x_prev = True
            hold(session, 1, "X", reason="botwoon_charge_beam")
        else:
            x_prev = False
            hold(session, 1, reason="botwoon_ammo_wait")

    st = session.state
    return BotwoonCleanResult(
        outcome="timeout", frames=session.frame - start_frame, kill_frame=kill_frame,
        health=int(st.health), min_health=min_hp, missiles=int(st.missiles),
        super_missiles=int(st.super_missiles), power_bombs=int(st.power_bombs),
        hits_landed=hits, damage_taken_events=dmgs, boss_bit_set=botwoon_boss_bit_set(session),
    )


def _find_wave_sba_pause_waits(env: Any, *, max_pw: int = 18, limit: int = 4) -> list[int]:
    """Quick rollout scan: return up to ``limit`` pause_wait offsets that land all 4 Wave SBA orbs (bhp<=1800)."""
    from super_metroid.routes.skills.race import RolloutSession

    snap = env.em.get_state()
    hits: list[int] = []
    for pw in range(max_pw):
        env.em.set_state(snap)
        env.data.update_ram()
        sess = RolloutSession(env)
        _pause_wave_only(sess, extra_wait=pw)
        pb0 = int(sess.state.power_bombs)
        sba_done = False
        for f in range(315):
            st = sess.state
            if not sba_done:
                if int(st.power_bombs) < pb0:
                    sba_done = True
                else:
                    btns = ["RIGHT", "B"] if st.samus_x < 127 else (["LEFT", "B"] if st.samus_x > 133 else [])
                    if st.selected_item != 3:
                        if f % 2 == 0:
                            btns.append("SELECT")
                    elif f >= 74:
                        btns.append("X")
                    hold(sess, 1, *btns, reason="botwoon_sba_scan")
                    continue
            hold(sess, 1, reason="botwoon_sba_scan")
        if _u16_buf(env.get_ram(), ADDR_ENEMY0_HP) <= 1800:
            hits.append(pw)
            if len(hits) >= limit:
                break
    env.em.set_state(snap)
    env.data.update_ram()
    return hits or [0]


def _find_wave_sba_zero_pause_timings(env: Any, *, limit: int = 6) -> list[tuple[int, int]]:
    """Quick rollout scan when already in ``0x1001``: return up to ``limit`` ``(sba_x, sba_start_f)`` landing 4 orbs."""
    from super_metroid.routes.skills.race import RolloutSession

    snap = env.em.get_state()
    hits: list[tuple[int, int, int, int]] = []
    sfs = (*range(0, 20, 2), *range(20, 84, 4))
    for sx in (130, 140, 125, 120, 160):
        for sf in sfs:
            env.em.set_state(snap)
            env.data.update_ram()
            sess = RolloutSession(env)
            pb0 = int(sess.state.power_bombs)
            sba_done = False
            fired_f = -1
            cd0_f = 999
            min_hp = 3000
            for f in range(420):
                st = sess.state
                hp = _u16_buf(env.get_ram(), ADDR_ENEMY0_HP)
                if 0 < hp < min_hp:
                    min_hp = hp
                if not sba_done:
                    if int(st.power_bombs) < pb0:
                        sba_done = True
                        fired_f = f
                    else:
                        btns = ["RIGHT", "B"] if st.samus_x < sx - 3 else (["LEFT", "B"] if st.samus_x > sx + 3 else [])
                        if st.selected_item != 3:
                            if f % 2 == 0:
                                btns.append("SELECT")
                        elif f >= sf:
                            btns.append("X")
                        hold(sess, 1, *btns, reason="botwoon_sba_zp_scan")
                        continue
                elif cd0_f == 999 and f >= fired_f + 10 and _u16_buf(env.get_ram(), ADDR_SAMUS_COOLDOWN) == 0:
                    cd0_f = f
                hold(sess, 1, reason="botwoon_sba_zp_scan")
            if min_hp <= 1800:
                hits.append((min_hp, cd0_f, sf, sx))
    env.em.set_state(snap)
    env.data.update_ram()
    picked: list[tuple[int, int]] = []
    # Mix earliest cooldown-ready timings (fast 1-cycle kills) with lowest-HP hits.
    by_cd0 = sorted(hits, key=lambda h: (h[1], h[0], h[2], h[3]))
    by_hp = sorted(hits, key=lambda h: (h[0], h[1], h[2], h[3]))
    for cap, ordered in ((max(1, limit // 2), by_cd0), (limit, by_hp), (limit, by_cd0)):
        for _hp, _cd0, sf, sx in ordered:
            if (sx, sf) not in picked:
                picked.append((sx, sf))
                if len(picked) >= cap:
                    break
        if len(picked) >= limit:
            break
    return picked or [(130, 6), (130, 68), (140, 60), (130, 74)]


def _eval_fast_botwoon_worker(env: Any, cfg: BotwoonFastConfig) -> tuple[int, int, int, int, int] | None:
    """Module-level worker for ``race_map``: returns ``(frames, supers, missiles, health, pb)``."""
    from super_metroid.routes.skills.race import RolloutSession

    sess = RolloutSession(env)
    res = play_botwoon_verified_fight(sess, config=cfg)
    if res.outcome != "botwoon_cleared" or not res.boss_bit_set:
        return None
    return (res.frames, res.super_missiles, res.missiles, res.health, res.power_bombs)


def _botwoon_rank(cfg: BotwoonFastConfig, out: tuple[int, int, int, int, int], min_e: int) -> tuple[int, int]:
    """Rank one verified Botwoon clear ``(frames, s, m, e, pb)`` for single-exit selection."""
    frames, s_out, m_out, e_out, pb_out = out
    # Price exit stock for R161..R173: R161/R162 spend 2S, and R163 needs 6..9 turret-pts
    # (1S=3pts, 1M=1pt) while keeping S>=3 to avoid the +450..550f R173 Red Fish Super farm.
    # Exiting in 0x1001 also unlocks 0f-pause Wave SBA in R163 Draygon (~150-350f downstream).
    t_pts = 3 * (s_out - 5) + m_out if s_out >= 5 else -1
    bonus = (
        min(max(0, s_out - 3), 2) * 110
        + (120 if s_out >= 5 else 0)
        + (120 if s_out >= 6 else 0)
        + (20 if s_out >= 7 else 0)
        + (130 if t_pts >= 9 else (90 if t_pts >= 6 else (45 if t_pts >= 5 else 0)))
        + (65 if pb_out >= 2 else 0)
        + (55 if pb_out >= 3 else 0)
        + (20 if m_out >= 5 else 0)
        + (320 if (cfg.use_wave_sba and pb_out >= 1) else 0)
    )
    if s_out >= 3 and pb_out >= 1 and e_out >= min_e:
        return (0, frames - bonus)
    if s_out >= 2 and pb_out >= 1 and e_out >= min_e:
        return (1, frames - bonus)
    if s_out >= 2 and e_out >= min(30, min_e):
        return (3, frames - bonus)
    return (4, frames)


def _botwoon_search_results(
    session: ControllerSession,
) -> tuple[list[tuple[BotwoonFastConfig, tuple[int, int, int, int, int], tuple[int, int]]], int]:
    """Run the fastcore Botwoon candidate sweep once and return ranked ``(cfg, out, rank)`` hits."""
    from super_metroid.routes.skills.race import race_map

    st0 = session.state
    env = session.env
    # Fast shot-verified candidate grid (raced in parallel via fastcore).
    # Botwoon drops Supers, PBs, Missiles, and Energy when Samus stays >=30 HP, so aggressive
    # low-reserve lines (sr=0..3) with skip_peek_kill + final_delay RNG shifts clear ~300-600f
    # faster while exiting stocked (S>=5..8, PB>=3..4) for Draygon.
    # Tuple format: (ox, wx, rbx, sr, mr, sas, spk, fd, rsd)
    grid: list[tuple[int, int, int, int, int, int, bool, int, bool]] = [
        (168, 200, 150, 0, 0, 6, True, 0, False), (168, 200, 150, 0, 0, 6, True, 3, False),
        (168, 204, 150, 0, 0, 6, True, 0, False), (168, 218, 150, 0, 0, 0, True, 0, False),
        (168, 200, 150, 1, 0, 6, True, 0, False), (168, 200, 150, 1, 0, 6, True, 3, False),
        (168, 200, 150, 1, 0, 6, True, 6, False), (156, 200, 150, 1, 0, 5, True, 0, False),
        (168, 204, 150, 1, 0, 6, True, 3, False), (168, 218, 150, 1, 0, 0, True, 0, False),
        (168, 200, 150, 2, 0, 6, True, 0, False), (168, 200, 150, 2, 0, 6, True, 3, False),
        (168, 204, 150, 2, 0, 6, True, 3, False), (168, 218, 150, 2, 0, 0, True, 0, False),
        (168, 200, 150, 3, 0, 5, True, 0, True),  (168, 204, 150, 3, 0, 6, True, 0, False),
        (168, 218, 150, 3, 0, 0, True, 0, False), (156, 224, 165, 1, 0, 8, True, 0, False),
        (168, 224, 165, 2, 0, 8, True, 0, False), (168, 232, 165, 2, 0, 9, True, 0, False),
        (156, 232, 165, 3, 0, 8, True, 0, False), (168, 224, 165, 3, 0, 8, True, 3, False),
        (168, 232, 165, 4, 0, 7, True, 0, True),  (168, 200, 150, 3, 0, 6, False, 0, False),
        (168, 204, 150, 3, 0, 6, False, 0, False), (156, 200, 150, 3, 0, 6, False, 0, False),
        (168, 224, 165, 3, 0, 8, False, 0, False), (156, 224, 165, 3, 0, 8, False, 0, False),
        (168, 200, 150, 3, 0, 8, False, 0, True),  (168, 200, 150, 1, 0, 5, False, 0, True),
        (168, 200, 150, 3, 0, 5, False, 0, True),  (168, 212, 150, 5, 0, 5, True, 0, True),
        (156, 224, 146, 0, 0, 0, True, 0, False),  (218, 218, 190, 0, 0, 0, False, 0, False),
        (218, 218, 190, 4, 0, 0, False, 0, False), (218, 218, 190, 3, 6, 0, False, 3, False),
        (218, 218, 190, 3, 0, 0, False, 0, False), (218, 218, 190, 3, 6, 0, False, 0, False),
        (168, 212, 150, 2, 0, 5, True, 15, True),  (156, 200, 150, 4, 0, 5, True, 9, False),
        (168, 218, 150, 3, 6, 0, True, 0, False),
    ]
    max_ff = 2_100
    fast_jobs = [
        BotwoonFastConfig(
            open_x=ox, wall_x=wx, retreat_bx=rbx, shift_after_shots=sas, skip_peek_kill=spk,
            super_reserve=min(sr, st0.super_missiles), missile_reserve=min(mr, st0.missiles),
            c1_missile_reserve=min(mr, st0.missiles), retreat_on_supers_done=rsd, prefire_charge=True, final_delay=fd,
            zero_waste_missiles=False, finish_ammo_first=True,
            harvest_min_supers=99, harvest_min_missiles=999, harvest_min_health=999, harvest_min_pb=99,
            harvest_after_wall=haw, harvest_until_dt=420, max_fight_frames=max_ff,
        )
        for ox, wx, rbx, sr, mr, sas, spk, fd, rsd in grid
        for haw in ((False, True) if ox == 218 else (True,))
    ]
    eq_now = _u16_buf(env.get_ram(), 0x09A6)
    can_wave_only = (_u16_buf(env.get_ram(), 0x09A8) & 0x1001) == 0x1001
    if st0.power_bombs >= 1 and can_wave_only:
        need_pause = eq_now != 0x1001
        if need_pause:
            pws = _find_wave_sba_pause_waits(env, max_pw=20, limit=5)
            sba_shapes = ((130, 175), (130, 200), (130, 218), (168, 218))
            for pw in pws:
                for ox_s, wx_s in sba_shapes:
                    for sr in (0, 1, 2):
                        fds = (0, 1, 2, 3, 4, 5, 6, 8) if (ox_s == 130 and wx_s == 218 and sr in (1, 2)) else (0,)
                        for fd in fds:
                            for haw in (False, True):
                                fast_jobs.append(BotwoonFastConfig(
                                    open_x=ox_s, wall_x=wx_s, retreat_bx=170, shift_after_shots=10, skip_peek_kill=False,
                                    super_reserve=min(sr, st0.super_missiles), missile_reserve=0, c1_missile_reserve=0,
                                    retreat_on_supers_done=False, prefire_charge=False, final_delay=fd,
                                    zero_waste_missiles=False, finish_ammo_first=True,
                                    harvest_min_supers=8, harvest_min_missiles=12, harvest_min_health=90 if not haw else 200,
                                    harvest_min_pb=4, harvest_after_wall=haw, harvest_until_dt=340, max_fight_frames=1_650,
                                    use_wave_sba=True, sba_x=130, sba_start_f=74, pause_wave_only=True, pause_wait=pw,
                                ))
        else:
            # Already in 0x1001: prioritize zero-pause stay-at-SBA + compact retreat sweep (~80-110 jobs).
            zp_timings = _find_wave_sba_zero_pause_timings(env, limit=4)
            zp_jobs: list[BotwoonFastConfig] = []
            for sx_s, sf in zp_timings[:3]:
                for sr in (0, 1, 2, 3):
                    for fd in (0, 1, 2, 3, 4, 5, 6):
                        zp_jobs.append(BotwoonFastConfig(
                            open_x=sx_s, wall_x=sx_s, retreat_bx=255, shift_after_shots=20, skip_peek_kill=False,
                            super_reserve=min(sr, st0.super_missiles), missile_reserve=0, c1_missile_reserve=0,
                            retreat_on_supers_done=False, prefire_charge=False, final_delay=fd,
                            zero_waste_missiles=False, finish_ammo_first=True,
                            harvest_min_supers=6, harvest_min_missiles=0, harvest_min_health=0,
                            harvest_min_pb=0, harvest_after_wall=False, harvest_until_dt=340, max_fight_frames=1_300,
                            use_wave_sba=True, sba_x=sx_s, sba_start_f=sf, pause_wave_only=False, fast_wall_exit=True,
                        ))
            for sx_s, sf in zp_timings:
                for wx_s in (200, 218):
                    for sr in (0, 1, 2, 3):
                        for fd in (0, 2, 4):
                            for haw in (False, True):
                                zp_jobs.append(BotwoonFastConfig(
                                    open_x=130, wall_x=wx_s, retreat_bx=170, shift_after_shots=10, skip_peek_kill=False,
                                    super_reserve=min(sr, st0.super_missiles), missile_reserve=0, c1_missile_reserve=0,
                                    retreat_on_supers_done=False, prefire_charge=False, final_delay=fd,
                                    zero_waste_missiles=False, finish_ammo_first=True,
                                    harvest_min_supers=8, harvest_min_missiles=12, harvest_min_health=90 if not haw else 200,
                                    harvest_min_pb=4, harvest_after_wall=haw, harvest_until_dt=340, max_fight_frames=1_450,
                                    use_wave_sba=True, sba_x=sx_s, sba_start_f=sf, pause_wave_only=False,
                                    fast_wall_exit=(not haw),
                                ))
            zp_outs = race_map(session, _eval_fast_botwoon_worker, zp_jobs)
            min_e = min(45, max(12, int(st0.health) - 15))
            zp_hits = [
                (cfg, out, _botwoon_rank(cfg, out, min_e))
                for cfg, out in zip(zp_jobs, zp_outs)
                if out is not None
            ]
            zp_hits.sort(key=lambda item: item[2])
            if zp_hits and zp_hits[0][2][0] == 0:
                return zp_hits, min_e
            fast_jobs.extend(zp_jobs)

    outcomes = race_map(session, _eval_fast_botwoon_worker, fast_jobs)
    min_e = min(45, max(12, int(st0.health) - 15))
    hits = [
        (cfg, out, _botwoon_rank(cfg, out, min_e))
        for cfg, out in zip(fast_jobs, outcomes)
        if out is not None
    ]
    hits.sort(key=lambda item: item[2])
    return hits, min_e


def select_diverse_botwoon_configs(
    hits: list[tuple[BotwoonFastConfig, tuple[int, int, int, int, int], tuple[int, int]]],
    min_e: int,
    *,
    max_candidates: int = 4,
) -> list[tuple[str, BotwoonFastConfig, tuple[int, int, int, int, int]]]:
    """Pick up to ``max_candidates`` distinct Botwoon finishes to race downstream through Draygon/Red Fish."""
    viable = [h for h in hits if h[2][0] <= 2]
    if not viable:
        viable = hits[:max_candidates]
    if not viable:
        return []
    picked: list[tuple[str, BotwoonFastConfig, tuple[int, int, int, int, int]]] = []
    seen: set[tuple[bool, int, int, int, int, int]] = set()

    def _add(tag: str, item: tuple[BotwoonFastConfig, tuple[int, int, int, int, int], tuple[int, int]] | None) -> None:
        if item is None or len(picked) >= max_candidates:
            return
        cfg, out, _ = item
        frames, s_out, m_out, e_out, pb_out = out
        key = (bool(cfg.use_wave_sba), frames, s_out, m_out, pb_out, e_out // 25)
        if key in seen:
            return
        seen.add(key)
        picked.append((tag, cfg, out))

    # 1. Default ranked winner.
    _add("ranked", viable[0])
    # 2. Best 0x1001 Wave SBA maximizing Draygon S>=3 unlock (S>=6 or S>=5 with M>=2, PB>=2).
    sba_hits = [h for h in viable if h[0].use_wave_sba and h[1][4] >= 1]
    if sba_hits:
        sba_stocked = min(
            sba_hits,
            key=lambda h: (
                0 if (h[1][1] >= 6 and h[1][4] >= 2) else (1 if (h[1][1] >= 5 and (3 * (h[1][1] - 5) + h[1][2]) >= 2 and h[1][4] >= 2) else 2),
                -h[1][1],
                -min(h[1][4], 3),
                h[1][0],
            ),
        )
        _add("sba_stocked", sba_stocked)
        # 3. Fastest 0x1001 Wave SBA clear with S>=4, PB>=2 (supports 2-swoop Draygon while keeping Supers/PBs).
        sba_s4 = [h for h in sba_hits if h[1][1] >= 4 and h[1][4] >= 2]
        if sba_s4:
            _add("sba_s4_fast", min(sba_s4, key=lambda h: (h[1][0], -h[1][1], -h[1][4])))
        # 4. Fastest 0x1001 Wave SBA clear (even with lower stock, to test fast clear vs stock).
        sba_fast = min(sba_hits, key=lambda h: (h[1][0], -h[1][1], -h[1][4]))
        _add("sba_fast", sba_fast)
    # 4. Overall fastest clear (may be non-SBA or different drop timing).
    fastest = min(viable, key=lambda h: (h[1][0], -h[1][1], -h[1][4]))
    _add("fastest", fastest)
    # 5. Highest-stock clear overall (S>=6 / PB>=3).
    stocked = min(viable, key=lambda h: (-h[1][1], -h[1][4], -h[1][2], h[1][0]))
    _add("max_stock", stocked)
    return picked[:max_candidates]


def play_botwoon_candidates(
    env: Any, *, max_candidates: int = 4,
) -> list[tuple[str, Any, bytes]]:
    """Multi-exit provider for R158 Botwoon: returns ``[(tag, actions_npy, leave_state), ...]``."""
    import numpy as np
    from super_metroid.routes.skills.race import RecordingRolloutSession, RolloutSession

    snap = env.em.get_state()
    hits, min_e = _botwoon_search_results(RolloutSession(env))
    env.em.set_state(snap)
    env.data.update_ram()
    chosen = select_diverse_botwoon_configs(hits, min_e, max_candidates=max_candidates)
    out: list[tuple[str, Any, bytes]] = []
    for tag, cfg, pred in chosen:
        env.em.set_state(snap)
        env.data.update_ram()
        rec = RecordingRolloutSession(env)
        res = play_botwoon_verified_fight(rec, config=cfg)
        if res.outcome == "botwoon_cleared" and res.boss_bit_set:
            acts = np.asarray(rec.actions, dtype=np.int8)
            label = f"botwoon:{tag}({len(acts)}f,S{res.super_missiles}/M{res.missiles}/PB{res.power_bombs})"
            out.append((label, acts, env.em.get_state()))
    env.em.set_state(snap)
    env.data.update_ram()
    if not out:
        rec = RecordingRolloutSession(env)
        play_botwoon_stocked(rec)
        out.append(("botwoon:fallback", np.asarray(rec.actions, dtype=np.int8), env.em.get_state()))
        env.em.set_state(snap)
        env.data.update_ram()
    return out


def play_botwoon_stocked(session: ControllerSession) -> SuperMetroidState:
    """Botwoon: race shot-verified fast configs on fastcore for fastest clear meeting post-Botwoon stock."""
    st0 = session.state
    env = getattr(session, "env", None)
    base_cfg = BotwoonCleanConfig(
        missile_reserve=min(STOCKED_MISSILE_RESERVE, st0.missiles),
        super_reserve=min(STOCKED_SUPER_RESERVE, st0.super_missiles),
    )
    if env is None or not hasattr(env, "em"):
        return play_botwoon_clean_fight_and_exit(session, config=base_cfg)

    hits, _min_e = _botwoon_search_results(session)
    best_fast, _out, best_fast_rank = hits[0] if hits else (None, None, (9, 999_999))

    # Require s_out >= 3 (tier == 0) so R161 (-1S) + R162 (-1S) still enter R163 Draygon
    # with S >= 1 (avoiding the ~980f R163/R165/R172/R173 S=0 cascade).
    if best_fast is not None and best_fast_rank[0] <= 2:
        res = play_botwoon_verified_fight(session, config=best_fast)
        if res.outcome == "botwoon_cleared" and res.boss_bit_set:
            return session.state

    # Fallback: legacy clean controller + dodge search for extreme low-HP entries.
    from super_metroid.routes.skills.race import RolloutSession as _Probe

    raw_cands = [
        BotwoonCleanConfig(super_reserve=min(s, st0.super_missiles), missile_reserve=min(m, st0.missiles),
                           fire_cd_missile=cdm, fire_cd_super=cds, ammo_max_speed=ams, max_fight_frames=3600)
        for s, m, cdm, cds, ams in (
            (0, 4, 6, 12, 5.0), (0, 2, 6, 12, 5.0), (1, 4, 6, 12, 5.0), (2, 2, 6, 12, 5.0),
            (2, 0, 9, 16, 3.6), (1, 4, 9, 16, 3.6), (0, 0, 6, 12, 5.0),
        )
    ] + [base_cfg]
    snap, best_cfg, best_rank = env.em.get_state(), base_cfg, (9, 999999)

    def _eval_cands(cands: list[BotwoonCleanConfig]) -> None:
        nonlocal best_cfg, best_rank
        for cfg in cands:
            env.em.set_state(snap)
            res = play_botwoon_clean_fight(_Probe(env), config=cfg)
            if res.outcome != "botwoon_cleared" or not res.boss_bit_set:
                continue
            if res.super_missiles >= 4 and res.missiles >= 8 and res.power_bombs >= 2:
                rank = (0, res.frames)
            elif res.super_missiles >= 3 and res.missiles >= 4 and res.power_bombs >= 2:
                rank = (0, res.frames + 200)
            elif res.super_missiles >= 2 and res.missiles >= 3 and res.power_bombs >= 2:
                rank = (0, res.frames + 900)
            elif res.super_missiles >= 2 and res.power_bombs >= 2:
                rank = (1, res.frames)
            elif res.super_missiles >= 1 and res.power_bombs >= 2:
                rank = (2, res.frames)
            else:
                rank = (3, res.frames)
            if rank < best_rank:
                best_rank, best_cfg = rank, cfg

    _eval_cands(raw_cands)
    if best_rank[0] != 0:
        _eval_cands([
            BotwoonCleanConfig(wall_x=wx, super_reserve=min(s, st0.super_missiles),
                               missile_reserve=min(m, st0.missiles), max_fight_frames=3600)
            for wx in (234, 226, 224, 218) for s, m in ((5, 8), (4, 8), (3, 5), (1, 2), (2, 0), (0, 0))
        ])
    env.em.set_state(snap)
    if best_rank[0] == 9:
        over = _botwoon_dodge_search(env, snap, base_cfg, lambda: _Probe(env))
        env.em.set_state(snap)
        if over:
            print(f"[botwoon_stocked] dodge overrides on {len(over)} frames", flush=True)
            result = play_botwoon_clean_fight(_Dodged(session, over), config=base_cfg)
            if result.outcome != "botwoon_cleared" or not result.boss_bit_set:
                raise RuntimeError(f"botwoon_clean: dodge plan failed live ({result.outcome}): {session.state}")
            return session.state
    return play_botwoon_clean_fight_and_exit(session, config=best_cfg)


class _StopSim(Exception):
    pass


class _Dodged:
    """Session proxy: replaces the controller's buttons on chosen frames, notes the first hit."""

    def __init__(self, inner: Any, overrides: dict[int, Any], limit: int | None = None) -> None:
        self._inner, self._over, self._limit = inner, overrides, limit
        self.env = inner.env
        self.n = 0
        self.first_hit: int | None = None

    @property
    def frame(self) -> int:
        return self._inner.frame

    @property
    def state(self) -> SuperMetroidState:
        return self._inner.state

    def step(self, action: Any, reason: str = "") -> SuperMetroidState:
        if self._limit is not None and self.n >= self._limit:
            raise _StopSim
        hp = self._inner.state.health
        forced = self._over.get(self.n)
        self.n += 1
        st = self._inner.step(action if forced is None else forced,
                              reason if forced is None else "botwoon_dodge_search")
        if self.first_hit is None and st.health < hp:
            self.first_hit = self.n - 1
        return st


def _botwoon_dodge_search(env: Any, snap: bytes, cfg: BotwoonCleanConfig, probe_cls: Any,
                          rounds: int = 4) -> dict[int, Any]:
    """Greedy: push the first hit later with one short override per round until a clear."""
    from super_metroid.routes.skills.beam import chord

    def sim(over: dict[int, Any], limit: int | None = None) -> tuple[bool, int | None]:
        env.em.set_state(snap)
        proxy = _Dodged(probe_cls(), over, limit)
        try:
            res = play_botwoon_clean_fight(proxy, config=cfg)
        except _StopSim:
            return False, proxy.first_hit
        return res.outcome == "botwoon_cleared" and res.boss_bit_set, proxy.first_hit

    over: dict[int, Any] = {}
    for _ in range(rounds):
        ok, hit = sim(over)
        if ok:
            return over
        if hit is None:
            return {}
        best: tuple[int, dict[int, Any]] | None = None
        for t0 in range(max(0, hit - 42), hit, 6):
            for names in ("A", "L", "L+A", "D", "R+A"):
                for n in (6, 14):
                    trial = dict(over)
                    trial.update({k: chord(names) for k in range(t0, t0 + n)})
                    _, h = sim(trial, limit=hit + 150)
                    later = 10**6 if h is None else h
                    if later > hit and (best is None or later > best[0]):
                        best = (later, trial)
        if best is None:
            return {}
        over = best[1]
    ok, _ = sim(over)
    return over if ok else {}

__all__ = [
    "ADDR_BEAM_CHARGE", "ADDR_BOTWOON_WALL_TILE", "ADDR_ENEMY0_AI2", "ADDR_ENEMY0_AI3",
    "ADDR_ENEMY0_FUNC", "ADDR_ENEMY0_HP", "ADDR_ENEMY0_PROPS", "ADDR_ENEMY0_X", "ADDR_ENEMY0_Y",
    "ADDR_MARIDIA_BOSS_BITS", "BODY_HIDDEN_ILIST", "BOTWOON_BOSS_BIT", "BOTWOON_FLOOR_Y",
    "BOTWOON_INVULN_PROP_MASK", "BOTWOON_MAX_HP", "BOTWOON_PEEK_FUNCS", "BOTWOON_WALL_X",
    "CHARGE_FULL", "PICKUP_SPENT_ILIST", "PROJ_BOTWOON_BODY", "PROJ_BOTWOON_SPIT",
    "ROOM_BOTWOON", "ROOM_BOTWOON_ETANK", "WEAPON_BEAM", "WEAPON_MISSILES", "WEAPON_SUPERS",
    "BotwoonCleanConfig", "BotwoonCleanResult", "BotwoonEvidence", "BotwoonRamSnapshot",
    "BotwoonStrategy", "botwoon_boss_bit_set", "clean_botwoon_step_action", "fight_botwoon_action",
    "play_botwoon_clean_fight", "play_botwoon_clean_fight_and_exit", "play_botwoon_fight",
    "play_botwoon_stocked", "read_botwoon_ram",
]
