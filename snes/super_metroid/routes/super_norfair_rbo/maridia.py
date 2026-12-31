"""Super Norfair v1.1 HELL Mode RBO Act 5 skills (Suitless Maridia + Botwoon + Draygon Boss #2 + Space Jump + Plasma Beam -> Forgotten Highway).

Covers the complete Act 5 span from settled Glass Tunnel (``0xCEFB``, entered
from East ``0xCF80`` or West ``0xCF54``) to settled Crateria East Ocean
(``0x94FD``), enforcing all Clean track & Super Norfair v1.1 HELL rules:
- ZERO RAM writes (``_guard_writes``), ZERO state loads in committed actions,
  ZERO console-illegal opposing D-pad frames (L+R, U+D).
- ``HEAT: HELL`` (``$09EC == 7``) preserved throughout (Red Brinstar 2.5 E/s,
  suitless Maridia 15.0 E/s, Crateria 1.3 E/s).
- Strict RBO boss order: Ridley already dead, Draygon Boss #2 killed here,
  Phantoon and Kraid untouched.
- Zero extra items collected (``items: 0x7104 -> 0x7304`` +Space Jump only;
  ``beams: 0x1007 -> 0x100F`` +Plasma Beam auto-stacked with Spazer;
  +Botwoon E-Tank ``0xD7E4`` for ``max_E += 100``).
- Solves the suitless ``The Precious Room (0xD78F)`` post-Draygon vertical exit
  Cleanly with zero extra items via a permanent Flash Suit (``$0A68 == 1``)
  charged by a Clean Spike Suit in low-heat ``0xA37C`` Beta Power Bomb Room
  followed by a full ``max_E/max_E`` top-off at ``0xA618`` Sloaters Energy
  Recharge, carried cleanly through Maridia/Botwoon/Draygon/Space Jump/Turret
  Grapple Jump, and spent on a 39-frame 0-energy vertical shinespark straight
  from ``(86, 651)`` to dry top ``(87, 105)`` in ``0xD78F``.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any, Sequence

from super_metroid.combat import botwoon as _botwoon
from super_metroid.combat.draygon import (
    _GRAB_ALL_POSES as _DRAY_GRAB_POSES,
    _s16 as _dray_s16,
    _turret_shot_near as _dray_turret_shot_near,
    _u16 as _dray_u16,
    classify_draygon_phase,
    has_blue_suit,
    turrets_intact,
)
from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.dev.common import env_rom_path
from super_metroid.maprando.insane_glitch_solvers import execute_crystal_spark
from super_metroid.ram import (
    ADDR_EVENT_FLAGS,
    SuperMetroidState,
    read_bank7e_wram,
    read_wram_u8,
    read_wram_u16,
)
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    POSE_ELEVATOR,
    beam_door_exit,
    ensure_morph,
    fast_select_weapon,
    fly_gates,
    hold,
    hold_until,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    read_room_tile_type,
    require_room,
    space_jump_want_a,
    stand_fully,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.maridia import post_draygon as pd
from super_metroid.routes.rooms.room_ids import (
    ROOM_BELOW_SPAZER,
    ROOM_GLASS,
    ROOM_RED_TOWER,
    ROOM_WEST_TUNNEL,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
from super_metroid.routes.super_norfair_rbo.lower_norfair import play_manual_reserve_refill
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

# ---------------------------------------------------------------------------
# Room IDs & WRAM constants (read-only)
# ---------------------------------------------------------------------------

# Segment 5-Pre (Red Brinstar + Crateria Landing Site Blue Suit Crystal Spark + Gunship/Sloaters loop)
ROOM_BAT = 0xA3DD
ROOM_HELLWAY = 0xA2F7
ROOM_CATERPILLAR = 0xA322
ROOM_BETA_PB = 0xA37C
ROOM_SLOATERS = 0xA618
ROOM_RED_ELEV = 0x962A
ROOM_KIHUNTER = 0x948C
ROOM_CRAT_TUBE = 0x95D4
ROOM_LANDING = 0x91F8

# Segment 5A / 5B (Suitless Maridia 15.0 E/s)
ROOM_MAIN_STREET = 0xCFC9
ROOM_FISH_TANK = 0xD017
ROOM_EVEREST = 0xD0B9
ROOM_CRAB_SHAFT = 0xD1A3
ROOM_AQUEDUCT = 0xD5A7
ROOM_BOTWOON_HALLWAY = 0xD617
ROOM_BOTWOON = 0xD95E
ROOM_BOTWOON_ETANK = 0xD7E4
ROOM_HALFIE_CLIMB = 0xD913
ROOM_COLOSSEUM = 0xD72A
ROOM_RECHARGE_PASSAGE = 0xD81A
ROOM_MARIDIA_RECHARGE = 0xD9D4
ROOM_PRECIOUS = 0xD78F
ROOM_DRAYGON = 0xDA60
ROOM_SPACE_JUMP = 0xD9AA

# Segment 5C / 5D (Post-Draygon Plasma Beam + Dry Forgotten Highway -> Crateria)
ROOM_EAST_CACTUS = 0xDA2B
ROOM_WEST_CACTUS = 0xD9FE
ROOM_BUTTERFLY = 0xD5EC
ROOM_PLASMA_SPARK = 0xD340
ROOM_KASSIUZ = 0xD387
ROOM_PLASMA_TUTORIAL = 0xD27E
ROOM_PLASMA = 0xD2AA
ROOM_YOINK = 0xD433
ROOM_THREAD_NEEDLE = 0xD2D9
ROOM_MARIDIA_ELEV = 0xD30B
ROOM_FH_ELEV = 0x94CC
ROOM_FH_ELBOW = 0x95A8
ROOM_CRAB_MAZE = 0x957D
ROOM_KAGO = 0x9552
ROOM_EAST_OCEAN = 0x94FD

# Item / Beam / Flag bits
ITEM_MORPH = 0x0004
ITEM_HI_JUMP = 0x0100
ITEM_SPACE_JUMP = 0x0200
ITEM_BOMBS = 0x1000
ITEM_SPEED = 0x2000
ITEM_GRAPPLE = 0x4000
BEAM_PLASMA = 0x0008

# Read-only WRAM addresses
_ADDR_FLASH_SUIT_TIMER = 0x0A68
_ADDR_SAMUS_MOVEMENT_HANDLER = 0x0A58
_ADDR_SAMUS_INVULN = 0x18A8
_ADDR_GRAPPLE_FN = 0x0D32
_ADDR_MARIDIA_BOSS_BITS = 0xD82C
_ADDR_PLM_HEADERS = 0x1C37
_ADDR_PLM_POSITIONS = 0x1C87
_ADDR_PLM_INSTRUCTIONS = 0x1D27
_ADDR_PLM_TIMERS = 0xDE1C

_TUBE_BROKEN_MASK = 0x08
_DOOR_SETTLE = 320

# Flash-Suit-safe chord palettes (NEVER neutral A, NEVER UP/R while jumping!)
_FS_MOVE_CHORDS = with_pumps((
    "-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
    "L+X", "R+X", "L+B+X", "R+B+X", "L+B+A+X", "R+B+A+X",
))
_FS_EAST_CHORDS = with_pumps((
    "-", "R", "R+B", "R+A", "R+B+A", "L", "L+A", "L+B+A",
    "R+X", "R+B+X", "R+B+A+X",
))
_FS_WEST_CHORDS = with_pumps((
    "-", "L", "L+B", "L+A", "L+B+A", "R", "R+A", "R+B+A",
    "L+X", "L+B+X", "L+B+A+X",
))
# Post-Flash-Suit Space Jump palettes (100% dry post-0xD78F)
_DRY_SJ_EAST = with_pumps((
    "-", "R", "R+B", "R+A", "R+B+A", "L", "L+A", "L+B", "L+B+A",
    "A", "D", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "U+X", "X",
))
_DRY_SJ_WEST = with_pumps((
    "-", "L", "L+B", "L+A", "L+B+A", "R", "R+A", "R+B", "R+B+A",
    "A", "D", "L+X", "L+B+X", "L+A+X", "L+B+A+X", "U+X", "X",
))


# ---------------------------------------------------------------------------
# Shared Clean helpers
# ---------------------------------------------------------------------------


def _tile_addr(row: int, col: int, width: int) -> int:
    return 0x10002 + 2 * (row * width + col)


def _has_flash_suit(env: Any) -> bool:
    return read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) == 1


def _has_blue_suit(env: Any) -> bool:
    return read_wram_u8(env, 0x0B3F) == 4


def _has_suit_any(env: Any) -> bool:
    return _has_flash_suit(env) or _has_blue_suit(env)


def _sn_spec(
    session: ControllerSession,
    spec: BeamSpec,
    *,
    keep_flash_suit: bool = False,
    keep_blue_suit: bool = False,
) -> BeamSpec:
    """Attach Super Norfair ROM path, pool-respecting ``jobs=0``, HELL ``no_damage=False``, and suit guard."""
    need = spec.need
    if keep_blue_suit and _has_blue_suit(session.env):
        need = ((0x0B3E, 256, 4),)
    elif keep_flash_suit and _has_flash_suit(session.env):
        need = ((_ADDR_FLASH_SUIT_TIMER, 1, 1),)
    return replace(
        spec,
        no_damage=False,
        smooth=False,
        extra_frames=min(spec.extra_frames, 3),
        jobs=0,
        rom_path=env_rom_path(session.env),
        need=need,
    )


def _wait_if_auto_reserve(session: ControllerSession, *, label: str) -> None:
    """Wait out Auto Reserve Tank refill (game_state == 27) before running BeamSearch."""
    for _ in range(220):
        if int(session.state.game_state) == 8:
            return
        hold(session, 1, reason=f"{label}_auto_reserve")


def _drain_low_e_to_reserve(session: ControllerSession, *, min_e: int = 85, label: str) -> None:
    """If E is too low for a BeamSearch leg while Reserve Tank is full, wait safely on sill for Auto-Reserve."""
    st = session.state
    if st.health >= min_e or st.reserve_health <= 0:
        return
    for _ in range(420):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_ar_fill")
            continue
        if st.reserve_health == 0 or st.health >= min_e:
            return
        hold(session, 1, reason=f"{label}_ar_wait")


def _sn_beam(
    session: ControllerSession,
    spec: BeamSpec,
    *,
    label: str,
    keep_flash_suit: bool = False,
    keep_blue_suit: bool = False,
) -> Any:
    _wait_if_auto_reserve(session, label=label)
    if not keep_flash_suit and not keep_blue_suit:
        _drain_low_e_to_reserve(session, min_e=85, label=label)
    return play_beam(
        session,
        _sn_spec(session, spec, keep_flash_suit=keep_flash_suit, keep_blue_suit=keep_blue_suit),
        label=label,
    )


def _sn_door_leg(
    session: ControllerSession,
    specs: Sequence[BeamSpec],
    target_room: int,
    *,
    label: str,
    keep_flash_suit: bool = False,
    keep_blue_suit: bool = False,
    keep: int = 2,
    settle_frames: int = _DOOR_SETTLE,
) -> SuperMetroidState:
    _wait_if_auto_reserve(session, label=label)
    if not keep_flash_suit and not keep_blue_suit:
        _drain_low_e_to_reserve(session, min_e=85, label=label)
    return play_door_leg(
        session,
        tuple(
            _sn_spec(session, s, keep_flash_suit=keep_flash_suit, keep_blue_suit=keep_blue_suit)
            for s in specs
        ),
        target_room,
        label=label,
        keep=keep,
        settle_frames=settle_frames,
    )


def _crystal_flash_maridia(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Clean HELL-heat Crystal Flash in Maridia (15 E/s): morphs, waits for E<=78 & R==0, lays PB, heals to max_E + max_R."""
    room0 = int(session.state.room_id)
    _wait_if_auto_reserve(session, label=f"{label}_res")
    st = session.state
    if st.missiles < 10 or st.super_missiles < 10 or st.power_bombs < 11:
        raise RuntimeError(f"{label}: insufficient CF ammo M={st.missiles} S={st.super_missiles} PB={st.power_bombs}")
    ensure_morph(session)
    # Under 15 E/s Maridia heat, the ~160f PB fuse drains ~40 HP; waiting until E <= 78 lands blast-end at E <= 45!
    for _ in range(3600):
        st = session.state
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_auto_res")
            continue
        if st.reserve_health == 0 and st.health <= 78 and st.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_wait_e")
    else:
        raise TimeoutError(f"{label}: never reached CF window (E={session.state.health}, R={session.state.reserve_health})")

    _select_item(session, 3, label=f"{label}_sel_pb")
    pb0 = int(session.state.power_bombs)
    for f in range(20):
        st = hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_lay_pb")
        if int(st.power_bombs) < pb0:
            break
    else:
        raise RuntimeError(f"{label}: failed to lay PB for Crystal Flash: {session.state}")

    # Release X briefly so PB lay doesn't stick, then hold exact L+R+DOWN+X through detonation & full heal!
    hold(session, 20, reason=f"{label}_fuse_wait")
    cf_seen = False
    healed = False
    for f in range(960):
        st = hold(session, 1, "L", "R", "DOWN", "X", reason=f"{label}_cf_hold")
        if int(st.room_id) != room0 or st.health == 0:
            raise RuntimeError(f"{label}: died during CF at f={f}: {st}")
        if st.movement_type == 27 or st.health > 200:
            cf_seen = True
        if cf_seen and (
            (st.health >= st.max_health - 5 and st.reserve_health >= st.max_reserve_health)
            or (st.health >= 900 and st.movement_type != 27)
        ):
            healed = True
            break
        if f > 240 and not cf_seen:
            raise RuntimeError(f"{label}: CF did not trigger by f={f} (E={st.health} R={st.reserve_health})")
    if not healed:
        raise TimeoutError(
            f"{label}: CF did not finish full heal: E={session.state.health}/{session.state.max_health} "
            f"R={session.state.reserve_health}/{session.state.max_reserve_health}"
        )
    # Wait for CF end animation (movement_type==27 / pose 212..215) to finish cleanly.
    for _ in range(220):
        st = session.state
        if st.movement_type != 27 and st.pose not in (212, 213, 214, 215):
            break
        hold(session, 1, reason=f"{label}_cf_end")
    unmorph(session)
    _ensure_beam(session, label=f"{label}_beam")
    return session.state


def _ensure_beam(session: ControllerSession, *, label: str) -> None:
    for f in range(24):
        if int(session.state.selected_item) == 0:
            return
        hold(session, 1, *(("Y",) if f % 2 == 0 else ()), reason=f"{label}_beam")


def _select_item(session: ControllerSession, item_id: int, *, label: str) -> None:
    if int(session.state.selected_item) == item_id:
        return
    for f in range(48):
        if int(session.state.selected_item) == item_id:
            return
        hold(session, 1, *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel_{item_id}")
    raise TimeoutError(f"{label}: could not select item {item_id}: {session.state}")


def _stand_if_low(session: ControllerSession, *, label: str) -> None:
    """Stand from morph or crouch cleanly without pressing A (Flash-Suit-safe)."""
    for f in range(32):
        st = session.state
        if not is_morph(st.pose) and st.pose not in CROUCH_POSES and st.pose not in (55, 56):
            return
        hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_stand")


def _door_plm_header_at(env: Any, row: int, col: int) -> int:
    """Return the active PLM header at tile ``(row, col)`` (0 if none / already opened)."""
    w = read_wram_u16(env, 0x07A5) or 16
    target_pos = (row * w + col) * 2
    for i in range(40):
        hdr = read_wram_u16(env, _ADDR_PLM_HEADERS + 2 * i)
        if hdr and read_wram_u16(env, _ADDR_PLM_POSITIONS + 2 * i) == target_pos:
            return hdr
    return 0


def _required_door_weapon(env: Any, row: int, col: int) -> int:
    """Infer weapon needed for door cap at ``(row, col)``: 0=Beam, 2=Super (green/red), 3=PB (yellow)."""
    hdr = _door_plm_header_at(env, row, col)
    # Vanilla/SN door cap PLMs: 0xC85A..0xC86C = Yellow (PB), 0xC872..0xC884 = Green (Super),
    # 0xC88A..0xC89C = Red (Missile/Super), 0xC8A2..0xC8C8 = Blue (Beam).
    if 0xC85A <= hdr <= 0xC86E:
        return 3
    if 0xC872 <= hdr <= 0xC89E:
        return 2
    return 0


def _manual_reserve_refill(session: ControllerSession, *, label: str = "sn_reserve_refill") -> SuperMetroidState:
    """Empty Reserve Tank into Main Energy via Pause Equipment (0 heat drain, preserves Flash/Blue Suit!)."""
    return play_manual_reserve_refill(session, label=label)


def _flat_corridor(
    session: ControllerSession,
    from_room: int,
    to_room: int,
    direction: str,
    *,
    label: str,
    shoot_x_check: Any = None,
    keep_blue_suit: bool = False,
) -> SuperMetroidState:
    """Fast sprint + beam door exit across a flat 1-screen corridor (Flash-Suit & Blue-Suit safe)."""
    require_room(session, from_room, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    want_face = 8 if direction == "RIGHT" else 4
    no_b = keep_blue_suit or _has_blue_suit(session.env)
    max_f = 360 if no_b else 220
    for f in range(max_f):
        st = session.state
        if int(st.room_id) == to_room or st.door_transition:
            return wait_ordinary_room(session, to_room, settle_frames=_DOOR_SETTLE, label=label)
        if int(st.facing) != want_face:
            hold(session, 1, direction, reason=f"{label}_turn")
            continue
        in_range = shoot_x_check(st.samus_x) if shoot_x_check is not None else (
            st.samus_x >= 110 if direction == "RIGHT" else st.samus_x <= 145
        )
        shoot = in_range and (f % (6 if no_b else 8) in ((0,) if no_b else (0, 1)))
        pump = (not no_b) and (f % 2 == 0) and not shoot
        hold(
            session,
            1,
            direction,
            *(("B",) if not no_b else ()),
            *(("X",) if shoot else ()),
            *(("L",) if pump else ()),
            reason=f"{label}_run",
        )
    raise TimeoutError(f"{label}: corridor did not reach 0x{to_room:04X}: {session.state}")


# ---------------------------------------------------------------------------
# Segment 5-Pre: Red Brinstar Flash Suit ($0A68 == 1) + Full max_E Heal Loop
# (2.50 E/s: 0xCEFB -> 0xCF54 -> 0xA408 -> 0xA3DD -> 0xA253 -> 0xA2F7 ->
#  0xA322 -> 0xA37C [SPIKE SUIT!] -> 0xA322 -> 0xA2F7 -> 0xA253 ->
#  0xA618 [FULL HEAL!] -> 0xA253 -> 0xA3DD -> 0xA408 -> 0xCF54 -> 0xCEFB)
# ---------------------------------------------------------------------------


def play_sn_tube_to_west_tunnel(session: ControllerSession) -> SuperMetroidState:
    """Glass Tunnel (0xCEFB -> 0xCF54): cross west from either East or West entry."""
    return _flat_corridor(
        session,
        ROOM_GLASS,
        ROOM_WEST_TUNNEL,
        "LEFT",
        label="sn_act5_tube_to_west",
        shoot_x_check=lambda x: x <= 148,
    )


def play_sn_west_tunnel_to_below_spazer(session: ControllerSession) -> SuperMetroidState:
    """West Tunnel (0xCF54 -> 0xA408): fast sprint west into Below Spazer."""
    return _flat_corridor(
        session,
        ROOM_WEST_TUNNEL,
        ROOM_BELOW_SPAZER,
        "LEFT",
        label="sn_act5_west_to_below",
        shoot_x_check=lambda x: x <= 148,
    )


def _reactive_hop_corridor(
    session: ControllerSession,
    from_room: int,
    to_room: int,
    direction: str,
    *,
    label: str,
    door_y: tuple[int, int] = (96, 168),
    jump_period: int = 34,
    jump_hold: int = 16,
    max_frames: int = 420,
) -> SuperMetroidState:
    """Fast Flash-Suit-safe reactive spinjump/run crossing for horizontal Red Brinstar rooms."""
    require_room(session, from_room, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    want_face = 8 if direction == "RIGHT" else 4
    w_px = (read_wram_u16(session.env, 0x07A5) or 32) * 16
    a_prev = False
    a_held = 0
    last_x = -1
    stall = 0
    backoff = 0
    opp = "LEFT" if direction == "RIGHT" else "RIGHT"
    for f in range(max_frames):
        st = session.state
        if int(st.room_id) == to_room or st.door_transition:
            return wait_ordinary_room(session, to_room, settle_frames=_DOOR_SETTLE, label=label)
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 1, "UP", reason=f"{label}_stand")
            a_prev, a_held = False, 0
            continue
        if backoff > 0:
            backoff -= 1
            hold(session, 1, opp, "B", reason=f"{label}_backoff")
            a_prev, a_held = False, 0
            continue
        if int(st.facing) != want_face:
            hold(session, 1, direction, reason=f"{label}_turn")
            a_prev, a_held = False, 0
            continue
        near_door = (st.samus_x >= w_px - 116) if direction == "RIGHT" else (st.samus_x <= 116)
        in_door_y = door_y[0] <= st.samus_y <= door_y[1]
        if near_door and in_door_y:
            shoot = (f % 6 == 0)
            hold(session, 1, direction, "B", *(("X",) if shoot else ()), reason=f"{label}_door")
            a_prev, a_held = False, 0
            continue
        grounded = st.vertical_direction == 0
        stall = stall + 1 if (grounded and abs(st.samus_x - last_x) <= 1) else 0
        last_x = st.samus_x
        if stall >= 10 and st.samus_y > door_y[1] - 4:
            backoff = 14
            stall = 0
            hold(session, 1, opp, "B", reason=f"{label}_backoff0")
            a_prev, a_held = False, 0
            continue
        need_climb = st.samus_y > door_y[1] - 4
        eff_hold = max(jump_hold, 28) if need_climb else jump_hold
        if grounded:
            want_jump = (not a_prev) and (need_climb or (f >= 4 and (f % jump_period) < jump_hold))
        else:
            want_jump = a_prev and st.vertical_direction == 1 and a_held < eff_hold
        a_held = a_held + 1 if want_jump else 0
        a_prev = want_jump
        # Never fire while spinning (breaks spin) unless grounded.
        shoot = grounded and (not want_jump) and (f % 10 == 0)
        hold(
            session,
            1,
            direction,
            "B",
            *(("A",) if want_jump else ()),
            *(("X",) if shoot else ()),
            reason=f"{label}_hop",
        )
    raise TimeoutError(f"{label}: failed to cross 0x{from_room:04X} -> 0x{to_room:04X}: {session.state}")


def play_sn_below_spazer_to_bat_room(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer (0xA408 -> 0xA3DD): compact 5-chord Flash-Suit-safe west crossing into Bat Room."""
    label = "sn_act5_below_to_bat"
    require_room(session, ROOM_BELOW_SPAZER, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    door_cap = _tile_addr(22, 1, 32)
    spec = BeamSpec(
        room=ROOM_BELOW_SPAZER,
        guide=((st.samus_x, st.samus_y), (320, 380), (200, 380), (88, 385), (18, 395)),
        chords=("L+B", "L+B+A", "L+A", "L+B+X", "R+B"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(352, 424),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=110.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=260,
        max_damage=45,
    )
    return _sn_door_leg(session, (spec,), ROOM_BAT, label=label)


def play_sn_bat_room_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """Bat Room / Skree Boost Room (0xA3DD -> 0xA253): compact 5-chord west hop across dry pipes into Red Tower."""
    label = "sn_act5_bat_to_red"
    require_room(session, ROOM_BAT, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    door_cap = _tile_addr(6, 1, 32)
    spec = BeamSpec(
        room=ROOM_BAT,
        guide=((st.samus_x, st.samus_y), (360, 120), (240, 120), (120, 120), (50, 139), (18, 139)),
        chords=("L+B", "L+B+A", "L+A", "L+B+X", "R+B"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 168),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=110.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=320,
        max_damage=60,
    )
    return _sn_door_leg(session, (spec,), ROOM_RED_TOWER, label=label)


def play_sn_red_tower_to_hellway(session: ControllerSession) -> SuperMetroidState:
    """Red Tower (0xA253 -> 0xA2F7): optional low-HP Sloaters dip, then Hi-Jump + Ice beam climb to Hellway."""
    label = "sn_act5_red_to_hellway"
    require_room(session, ROOM_RED_TOWER, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    st = session.state
    # If arriving low-HP from Act 4, dip into Sloaters Recharge (0xA618) right on the bottom floor before climbing!
    can_sloaters = (
        read_room_tile_type(env, 150, 1) == 0
        or _required_door_weapon(env, 150, 1) == 0
        or int(st.super_missiles) >= 1
    )
    if (int(st.health) + int(st.reserve_health)) < 380 and can_sloaters:
        for _ in range(180):
            if session.state.samus_x <= 64 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_sl_l")
        if read_room_tile_type(env, 150, 1) != 0:
            if _required_door_weapon(env, 150, 1) == 2:
                _select_item(session, 2, label=f"{label}_sl_s")
            for f in range(90):
                if read_room_tile_type(env, 150, 1) == 0:
                    break
                s_cur = session.state
                if s_cur.samus_x < 48:
                    hold(session, 1, "RIGHT", reason=f"{label}_sl_sp")
                elif int(s_cur.facing) != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_sl_fc")
                else:
                    rate = 45 if int(s_cur.selected_item) == 2 else 6
                    hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_sl_op")
            _ensure_beam(session, label=f"{label}_sl_b")
        for f in range(120):
            if int(session.state.room_id) == ROOM_SLOATERS or session.state.door_transition:
                wait_ordinary_room(session, ROOM_SLOATERS, settle_frames=_DOOR_SETTLE, label=f"{label}_sl_in")
                break
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_sl_en")
        play_sn_sloaters_recharge_to_red_tower(session)
        st = session.state
    if int(st.health) < 260 and int(st.reserve_health) > 0:
        play_manual_reserve_refill(session, label=f"{label}_res")
        st = session.state
    shot_blocks = ((102, 9), (104, 9), (99, 4), (10, 7), (6, 14))
    block_words = tuple(_tile_addr(r, c, 16) for r, c in shot_blocks)
    watch = tuple((0x0F78 + slot * 0x40 + 0x26, 90) for slot in (0, 1, 2, 3, 5, 6, 7, 8)) + tuple(
        (w, 0x1000) for w in block_words
    )
    opened = tuple((w, 0x1000, 0, 60.0) for w in block_words)
    chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "U+A+X", "R+X")

    path_low = (
        (st.samus_x, st.samus_y), (180, 2420), (205, 2330), (180, 2200), (120, 2100), (130, 2000),
        (152, 1925), (150, 1880), (110, 1830), (96, 1770), (110, 1720), (160, 1700),
        (160, 1620), (150, 1590), (128, 1560), (128, 1500),
    )
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_RED_TOWER,
            guide=path_low,
            chords=chords,
            goal="region",
            goal_x=(20, 240),
            goal_y=(1350, 1545),
            chunk=4,
            width=160,
            per_cell=18,
            tube=88.0,
            speed_weight=8.0,
            energy_weight=8.0,
            max_frames=600,
            max_damage=90,
            watch=watch,
            reward=opened,
            max_drop=48,
            miss_cost=40.0,
            footing_quota=0.25,
        ),
        label=f"{label}_low",
    )
    st2 = session.state
    path_mid = (
        (st2.samus_x, st2.samus_y), (90, 1460), (60, 1420),
        (80, 1350), (130, 1300), (200, 1230), (215, 1180), (190, 1110), (150, 1040),
        (160, 960), (160, 890), (130, 830), (96, 770), (96, 720), (130, 650), (150, 560),
    )
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_RED_TOWER,
            guide=path_mid,
            chords=chords,
            goal="region",
            goal_x=(20, 240),
            goal_y=(500, 640),
            chunk=4,
            width=160,
            per_cell=18,
            tube=92.0,
            speed_weight=8.0,
            energy_weight=8.0,
            max_frames=650,
            max_damage=100,
            watch=watch,
            reward=opened,
            max_drop=48,
            miss_cost=40.0,
            footing_quota=0.25,
        ),
        label=f"{label}_mid",
    )
    st3 = session.state
    path_top = (
        (st3.samus_x, st3.samus_y), (110, 520), (95, 450), (120, 380),
        (130, 290), (130, 200), (128, 150), (150, 120), (200, 130), (242, 139),
    )
    return _sn_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_RED_TOWER,
                guide=path_top,
                chords=chords + ("L+B", "R+B", "X"),
                goal="door",
                goal_x=(216, 260),
                goal_y=(88, 180),
                chunk=3,
                width=180,
                per_cell=20,
                tube=120.0,
                speed_weight=8.0,
                energy_weight=6.0,
                max_frames=650,
                max_damage=120,
                watch=watch,
                reward=opened,
            ),
        ),
        ROOM_HELLWAY,
        label=f"{label}_top",
    )


def play_sn_hellway_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Hellway (0xA2F7 -> 0xA322): compact 5-chord east crossing into Caterpillar."""
    label = "sn_act5_hellway_to_cat"
    require_room(session, ROOM_HELLWAY, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    door_cap = _tile_addr(6, 46, 48)
    spec = BeamSpec(
        room=ROOM_HELLWAY,
        guide=((st.samus_x, st.samus_y), (180, 128), (380, 128), (580, 128), (720, 139), (754, 139)),
        chords=("R+B", "R+B+A", "R+A", "R+B+X", "L+A"),
        goal="door",
        goal_x=(700, 776),
        goal_y=(96, 168),
        watch=((door_cap, 0x1000), (0x18A8, 8)),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=128.0,
        speed_weight=12.0,
        energy_weight=4.0,
        max_frames=360,
        max_damage=80,
    )
    return _sn_door_leg(session, (spec,), ROOM_CATERPILLAR, label=label)


def _sn_cat_gunship_refill(session: ControllerSession, *, label: str) -> None:
    """Fast 3-room Gunship 100% refill loop (0xA322 -> 0x962A -> 0x948C -> 0x95D4 -> 0x91F8 -> back to 0xA322 r44).

    Refills E=999/999, R=200/200, M=40/40, S=15/15, PB=25/25 deterministically with ZERO RNG, ZERO Space Jump,
    and ZERO Flash Suit risk (runs right before Beta PB while fs == 0!).
    """
    from super_metroid.routes.controller_common import POSE_ELEVATOR
    from super_metroid.routes.rooms.tourian.entry import play_crateria_tube_return

    ROOM_RED_ELEV = 0x962A
    ROOM_KIHUNTER = 0x948C
    ROOM_CRAT_TUBE = 0x95D4
    ROOM_LANDING = 0x91F8
    env = session.env

    # 1. Climb 0xA322 straight up to r44 Red Brinstar Elevator pad (128, 683) and ride UP to 0x962A.
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=(
                (st.samus_x, st.samus_y),
                (112, 1340), (112, 1240), (144, 1140), (112, 1040),
                (128, 940), (128, 820), (80, 740), (128, 683),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(112, 144),
            goal_y=(670, 695),
            goal_grounded=True,
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=8.0,
            energy_weight=8.0,
            max_frames=650,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_to_elev",
    )
    for _ in range(45):
        s = session.state
        if 124 <= s.samus_x <= 132 and s.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if s.samus_x < 126 else ("LEFT" if s.samus_x > 130 else ""), reason=f"{label}_ce")
    for f in range(600):
        s = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_elev_up")
        if int(s.room_id) == ROOM_RED_ELEV:
            wait_ordinary_room(session, ROOM_RED_ELEV, settle_frames=360, label=f"{label}_el")
            break
    else:
        raise TimeoutError(f"{label}: Red Elevator did not reach 0x962A: {session.state}")
    for _ in range(300):
        if read_wram_u16(env, 0x0E18) == 0 and session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_el_arr")

    # 2. Hi-Jump around r07 c6..9 onto (128, 91), open yellow/blue ceiling cap (2, 6), Hi-Jump UP into 0x948C!
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_RED_ELEV,
            guide=((st.samus_x, st.samus_y), (188, 130), (188, 90), (128, 91)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(114, 142),
            goal_y=(80, 98),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=96.0,
            max_frames=200,
            max_damage=20,
        ),
        label=f"{label}_el_top",
    )
    if read_room_tile_type(env, 2, 6) != 0:
        for f in range(18):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_bcap")
    if read_room_tile_type(env, 2, 6) != 0:
        ensure_morph(session)
        _select_item(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 2, "X", reason=f"{label}_lay_pb")
            hold(session, 2, reason=f"{label}_lay_w")
        _ensure_beam(session, label=f"{label}_rebeam")
        for _ in range(190):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        _stand_if_low(session, label=f"{label}_st_el")
    hold(session, 2, reason=f"{label}_rel_a")
    for f in range(100):
        s = session.state
        if int(s.room_id) == ROOM_KIHUNTER or int(s.game_state) != 8 or s.door_transition:
            wait_ordinary_room(session, ROOM_KIHUNTER, settle_frames=_DOOR_SETTLE, label=f"{label}_kh")
            break
        dx = 128 - s.samus_x
        st_h = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        hold(session, 1, *st_h, *(("A",) if f % 48 < 44 else ()), reason=f"{label}_up_kh")
    else:
        raise TimeoutError(f"{label}: missed 0x948C ceiling hatch: {session.state}")

    # 3. Climb 0x948C Crateria Kihunter -> 0x95D4 Crateria Tube -> 0x91F8 Landing Site!
    w_kh = read_wram_u16(env, 0x07A5)
    b13 = _tile_addr(13, 23, w_kh)
    dcap_kh = _tile_addr(6, 1, w_kh)
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_KIHUNTER,
            guide=(
                (st.samus_x, st.samus_y),
                (415, 610), (368, 530), (415, 460), (355, 395),
                (395, 300), (376, 248), (376, 170), (240, 170), (110, 139),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U+X", "U+A+X"),
            goal="region",
            goal_x=(60, 220),
            goal_y=(100, 190),
            watch=((b13, 0x1000),),
            reward=((b13, 0x1000, 0, 200.0),),
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=10.0,
            energy_weight=8.0,
            max_frames=650,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_kh_up",
    )
    st = session.state
    _sn_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (48, 139), (18, 139)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "L+B+X", "L+X"),
                goal="door",
                goal_x=(0, 38),
                goal_y=(96, 172),
                watch=((dcap_kh, 0x1000),),
                reward=((dcap_kh, 0x1000, 8, 80.0), (dcap_kh, 0x1000, 0, 160.0)),
                chunk=3,
                width=96,
                per_cell=16,
                tube=96.0,
                max_frames=220,
                max_damage=40,
            ),
        ),
        ROOM_CRAT_TUBE,
        label=f"{label}_kh_west",
    )
    play_crateria_tube_return(session)

    # 4. Dock at Gunship in 0x91F8 Landing Site -> 100% E=999/999, R=200/200, M=40/40, S=15/15, PB=25/25!
    for _ in range(360):
        if session.state.samus_x <= 1300:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_ls_app")
    hold(session, 22, "LEFT", "B", "A", reason=f"{label}_j_roof")
    for _ in range(45):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 1110:
            break
        d = "LEFT" if session.state.samus_x > 1165 else ("RIGHT" if session.state.samus_x < 1140 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_land_roof")
    docked = False
    down_cd = 0
    for _ in range(260):
        st = session.state
        if st.pose == POSE_ELEVATOR or read_wram_u16(env, 0x0A42) != 0xE695:
            docked = True
            break
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_dw")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_up_st")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=abs(dx) > 16), reason=f"{label}_al")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_dock")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_ld")
    if not docked:
        raise TimeoutError(f"{label}: Gunship dock failed: {session.state}")
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_lower")
    hold(session, 22, reason=f"{label}_pw")
    hold(session, 2, "RIGHT", reason=f"{label}_no")
    hold(session, 8, reason=f"{label}_ns")
    hold(session, 2, "A", reason=f"{label}_ac")
    refilled = False
    for tick in range(1800):
        st = session.state
        if (
            st.health >= st.max_health
            and st.reserve_health >= st.max_reserve_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        ):
            refilled = True
        unlocked = read_wram_u16(env, 0x0A42) == 0xE695 and st.pose != POSE_ELEVATOR
        if refilled and unlocked:
            break
        if refilled:
            ph = tick % 24
            if ph in (0, 1):
                hold(session, 1, "RIGHT", reason=f"{label}_n2")
            elif ph in (8, 9):
                hold(session, 1, "A", reason=f"{label}_a2")
            elif ph in (16, 17):
                hold(session, 1, "B", reason=f"{label}_b2")
            else:
                hold(session, 1, reason=f"{label}_s2")
        else:
            hold(session, 1, reason=f"{label}_rw")
    else:
        raise TimeoutError(f"{label}: Gunship refill timed out: {session.state}")

    # 5. Return EAST: 0x91F8 (1 Super on green r70 c142 if closed) -> 0x95D4 -> 0x948C -> drop -> 0x962A -> 0xA322 r44!
    for _ in range(360):
        if session.state.samus_x >= 2224:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_ls_e")
    if read_room_tile_type(env, 70, 142) != 0:
        wep = _required_door_weapon(env, 70, 142)
        if wep == 2:
            _select_item(session, 2, label=f"{label}_sel_s")
        for f in range(90):
            if read_room_tile_type(env, 70, 142) == 0:
                break
            if session.state.samus_x > 2248:
                hold(session, 1, "LEFT", reason=f"{label}_bk_d")
            elif int(session.state.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_fr_d")
            else:
                rate = 28 if int(session.state.selected_item) == 2 else 6
                hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_op_d")
        _ensure_beam(session, label=f"{label}_b_d")
    for f in range(120):
        if int(session.state.room_id) == ROOM_CRAT_TUBE or session.state.door_transition:
            wait_ordinary_room(session, ROOM_CRAT_TUBE, settle_frames=_DOOR_SETTLE, label=f"{label}_t2")
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_in_t2")
    for f in range(200):
        if int(session.state.room_id) == ROOM_KIHUNTER or session.state.door_transition:
            wait_ordinary_room(session, ROOM_KIHUNTER, settle_frames=_DOOR_SETTLE, label=f"{label}_kh2")
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if session.state.samus_x >= 160 and f % 5 == 0 else ()), reason=f"{label}_in_kh2")
    for f in range(220):
        st = session.state
        if st.samus_x >= 370 and st.samus_y <= 210:
            break
        want_a = (st.vertical_direction == 0 and 175 <= st.samus_x <= 225 and f % 20 < 8)
        hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), *(("X",) if f % 6 == 0 else ()), reason=f"{label}_to_sh")
    ensure_morph(session)
    for f in range(460):
        st = session.state
        if int(st.room_id) == ROOM_RED_ELEV or int(st.game_state) != 8 or st.door_transition:
            wait_ordinary_room(session, ROOM_RED_ELEV, settle_frames=_DOOR_SETTLE, label=f"{label}_el2")
            break
        if st.samus_y < 230:
            tx = 376
            if st.samus_x < tx - 4:
                hold(session, 1, "RIGHT", reason=f"{label}_sr")
            elif st.samus_x > tx + 4:
                hold(session, 1, "LEFT", reason=f"{label}_sl")
            else:
                hold(session, 1, *(("X",) if f % 20 == 0 else ()), reason=f"{label}_sb")
        else:
            if is_morph(st.pose):
                hold(session, 1, "UP", reason=f"{label}_unm")
            else:
                # Steer cleanly around r20 (c22..25), r30 (c24..26), r34 (c21..23), r40 (c24..26) -> r46 open hatch!
                y = int(st.samus_y)
                if y >= 688 and st.vertical_direction == 0 and 350 <= st.samus_x <= 416:
                    # Standing right on the 0x948C r45 floor hatch cap: shoot DOWN+X if blue, else 1 PB if yellow!
                    hold(session, 2, "DOWN", reason=f"{label}_hatch_c")
                    hold(session, 2, "DOWN", "X", reason=f"{label}_hatch_sh")
                    hold(session, 8, reason=f"{label}_hatch_w")
                    if int(session.state.room_id) == ROOM_KIHUNTER and session.state.samus_y >= 688 and session.state.vertical_direction == 0:
                        ensure_morph(session)
                        _select_item(session, 3, label=f"{label}_hatch_pb")
                        pb0 = int(session.state.power_bombs)
                        for _ in range(12):
                            if int(session.state.power_bombs) < pb0:
                                break
                            hold(session, 2, "X", reason=f"{label}_hatch_lay")
                            hold(session, 2, reason=f"{label}_hatch_lw")
                        _ensure_beam(session, label=f"{label}_hatch_b")
                        for _ in range(210):
                            s2 = session.state
                            if int(s2.room_id) == ROOM_RED_ELEV or int(s2.game_state) != 8 or s2.door_transition:
                                break
                            hold(session, 1, reason=f"{label}_hatch_pw")
                    continue
                if y < 340:
                    tx = 428
                elif y < 500:
                    tx = 354
                elif y < 565:
                    tx = 412
                elif y < 660:
                    tx = 354
                else:
                    tx = 384
                d = "RIGHT" if st.samus_x < tx - 6 else ("LEFT" if st.samus_x > tx + 6 else "")
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_dr")
    else:
        raise TimeoutError(f"{label}: missed 0x962A return floor hatch: {session.state}")
    from super_metroid.routes.rooms.wrecked_ship.ocean_return import _ride_down

    _stand_if_low(session, label=f"{label}_stand_el2")
    for _ in range(180):
        st = session.state
        if st.samus_y >= 160 and 124 <= st.samus_x <= 132 and st.vertical_direction == 0:
            break
        tx = 188 if st.samus_y < 125 else 128
        d = "RIGHT" if st.samus_x < tx - 2 else ("LEFT" if st.samus_x > tx + 2 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_pad2")
    _ride_down(session, ROOM_CATERPILLAR, f"{label}_dn_el")
    for _ in range(900):
        st_el = session.state
        if 645 <= st_el.samus_y <= 710 and st_el.pose != 0 and st_el.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_cat_arr")
    # Drop 10 tiles from r44 elevator pad (128, 683) straight down to r54 Beta PB door ledge (62, 907)!
    st_dn = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=((st_dn.samus_x, st_dn.samus_y), (80, 740), (62, 907)),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(36, 92),
            goal_y=(888, 916),
            goal_grounded=True,
            chunk=4,
            width=120,
            per_cell=16,
            tube=110.0,
            max_frames=220,
            max_damage=40,
        ),
        label=f"{label}_drop_beta",
    )


def play_sn_caterpillar_to_beta_pb(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar (0xA322 -> 0xA37C): optional 3-room Gunship 100% E/R/M/S/PB refill, then climb to Beta PB door (r54)."""
    label = "sn_act5_cat_to_beta_pb"
    require_room(session, ROOM_CATERPILLAR, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state

    # 1. If ammo/reserve is below full Act 5 budget (e.g., Act 4 delivered PB=6, M=20, S=10, R=0), take the fast
    #    deterministic 3-room Gunship detour (0xA322 -> 0x962A -> 0x948C -> 0x95D4 -> 0x91F8 -> back to r54!) for
    #    100% E=999/999 + R=200/200 + M=40/40 + S=14/15 + PB=25/25 before Beta PB (zero Flash Suit risk!).
    if (
        int(st.power_bombs) < 22
        or int(st.missiles) < 32
        or int(st.super_missiles) < 13
        or int(st.reserve_health) < 150
    ):
        _sn_cat_gunship_refill(session, label=f"{label}_gs")
    else:
        climb = BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=(
                (st.samus_x, st.samus_y),
                (112, 1340), (112, 1240), (144, 1140), (112, 1040), (128, 950), (62, 907),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(36, 92),
            goal_y=(888, 916),
            goal_grounded=True,
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=8.0,
            energy_weight=8.0,
            max_frames=520,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        )
        _sn_beam(session, climb, label=f"{label}_climb")

    # 2. Open r54 c1 door dynamically (Green Super in fresh state, Blue if already opened in Act 3A).
    env = session.env
    cap_open_now = read_room_tile_type(env, 54, 1) == 0
    if not cap_open_now:
        weapon = _required_door_weapon(env, 54, 1)
        if weapon == 3:
            _select_item(session, 3, label=label)
            morph_pose_confirmed(session, label=f"{label}_pb_morph")
            pb0 = int(session.state.power_bombs)
            for _ in range(16):
                hold(session, 1, "X", reason=f"{label}_pb_lay")
                if int(session.state.power_bombs) < pb0:
                    break
            for _ in range(210):
                if read_room_tile_type(env, 54, 1) == 0:
                    break
                hold(session, 1, reason=f"{label}_pb_wait")
            _stand_if_low(session, label=label)
            _ensure_beam(session, label=label)
        else:
            if weapon == 2:
                _select_item(session, 2, label=label)
            else:
                _ensure_beam(session, label=label)
            for f in range(90):
                if read_room_tile_type(env, 54, 1) == 0:
                    break
                s = session.state
                if s.samus_x < 48:
                    hold(session, 1, "RIGHT", reason=f"{label}_space")
                elif int(s.facing) != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_face")
                else:
                    rate = 30 if int(s.selected_item) == 2 else 6
                    hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_open_cap")
            _ensure_beam(session, label=label)

    # 3. Walk straight left into Beta Power Bomb Room (0xA37C).
    for f in range(120):
        s = session.state
        if int(s.room_id) == ROOM_BETA_PB or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_BETA_PB, settle_frames=_DOOR_SETTLE, label=label)
        shoot = read_room_tile_type(env, 54, 1) != 0 and f % 6 == 0
        hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Beta PB door: {session.state}")


def play_sn_beta_pb_flash_suit(session: ControllerSession) -> SuperMetroidState:
    """Beta Power Bomb Room (0xA37C -> 0xA322): 100% Clean Spike Suit -> Permanent Flash Suit ($0A68 == 1)!

    Live-proved self-synchronizing sequence (ZERO RAM writes, ZERO state loads):
    1. Clear the 3 upper Red Pirates with Supers/Missiles while positioning at right wall (x>=460).
    2. NTSC magic-window shortcharge LEFT -> crouch-store spark right around x~200 (2 tiles from col 10!).
    3. Select PB + morph simultaneously -> lay 1 PB immediately -> roll onto solid r13 col 10 (x=164..168)
       and wait grounded until $0A68 <= 24 (self-synchronizes exact tmr=14 on thorn contact across ALL offsets!).
    4. Roll RIGHT into col 11 thorn -> exact hardware invuln-timer Spike Suit ($18A8 == 59 -> UP,
       $18A8 == 51 -> A) -> wait pose 0xC7/0xC8 & $0A68 == 0 -> UP+A 8f launch -> permanent Flash Suit ($0A68 == 1)!
    5. Spinjump right across floor and exit to Caterpillar (0xA322) preserving $0A68 == 1.
    """
    label = "sn_act5_beta_pb_flash_suit"
    require_room(session, ROOM_BETA_PB, label)
    env = session.env

    # 1. Kill the 3 upper pirates (0xD9BF, 320 HP) using 0-ammo Beam (Charge+Ice+Wave+Spazer = 100 dmg/shot,
    #    0 Missiles and 0 Supers spent! Keeps M=40/40, S=13/15, PB=24/25 heading into Act 5!).
    _stand_if_low(session, label=label)
    _ensure_beam(session, label=label)
    last_shot = -12
    for f in range(650):
        st = session.state
        pirates = [e for e in list_enemies(session) if e.hp > 0 and e.y <= 165]
        if not pirates and st.samus_x >= 460 and st.vertical_direction == 0:
            break
        if pirates:
            target = min(pirates, key=lambda e: abs(e.x - st.samus_x))
            dx = target.x - st.samus_x
            dy_up = st.samus_y - target.y
            if dy_up >= 24:
                if abs(dx) > 14:
                    hold(session, 1, "LEFT" if dx < 0 else "RIGHT", "B", reason=f"{label}_under_p")
                elif f - last_shot >= 6:
                    hold(session, 1, "UP", "X", reason=f"{label}_up_p")
                    last_shot = f
                else:
                    hold(session, 1, "UP", reason=f"{label}_aim_up_p")
            else:
                want_left = dx < 0
                want_face = 4 if want_left else 8
                if int(st.facing) != want_face:
                    hold(session, 1, "LEFT" if want_left else "RIGHT", reason=f"{label}_turn_p")
                elif abs(dx) > 130:
                    hold(session, 1, "LEFT" if want_left else "RIGHT", "B", reason=f"{label}_close_p")
                elif f - last_shot >= 6:
                    hold(session, 1, "X", reason=f"{label}_horiz_p")
                    last_shot = f
                else:
                    hold(session, 1, reason=f"{label}_wait_p")
        elif st.samus_x < 460:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_walk_r")
        else:
            hold(session, 1, reason=f"{label}_land_r")

    # 2. Ensure settled grounded facing LEFT at x>=460, then run exact NTSC magic-window shortcharge LEFT.
    _ensure_beam(session, label=label)
    for _ in range(180):
        st = session.state
        if st.samus_x >= 460 and st.vertical_direction == 0 and int(st.facing) == 4 and st.pose in (2, 10):
            break
        if st.samus_x < 460:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_pos_r")
        elif int(st.facing) != 4:
            hold(session, 1, "LEFT", reason=f"{label}_face_l")
        else:
            hold(session, 1, reason=f"{label}_settle_l")
    for _ in range(20):
        st = session.state
        if st.velocity_x == 0 and st.momentum_x == 0 and st.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_zero_mx")

    b_set = {f + d for f in (25, 50, 70, 85) for d in range(-3, 4)}
    charged = False
    for t in range(125):
        if int(session.state.speed_counter) >= 4 or session.state.speed_boosting:
            charged = True
            break
        if t in b_set:
            hold(session, 1, "LEFT", "B", reason=f"{label}_sc_b")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_sc_l")
    if not charged:
        raise RuntimeError(f"{label}: shortcharge LEFT did not reach speed boost: {session.state}")

    # Store spark (DOWN), then immediately select PB (3) + morph simultaneously right near x~200!
    hold(session, 1, "DOWN", reason=f"{label}_store")
    hold(session, 1, reason=f"{label}_store_g")
    if read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) < 100:
        for _ in range(3):
            hold(session, 1, "DOWN", reason=f"{label}_store2")
            if read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) >= 100:
                break
    if read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) < 100:
        raise RuntimeError(f"{label}: failed to store spark: tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)}")

    for k in range(30):
        st = session.state
        if is_morph(st.pose) and int(st.selected_item) == 3:
            break
        btns: list[str] = []
        if int(st.selected_item) != 3 and k % 2 == 0:
            btns.append("SELECT")
        if not is_morph(st.pose) and k % 2 == 0:
            btns.append("DOWN")
        hold(session, 1, *btns, reason=f"{label}_prep_pb")

    # 3. Lay 1 PB right at x~200, roll onto solid r13 col 10 (x=164..168) until GROUNDED, then wait until tmr<=24!
    pb0 = int(session.state.power_bombs)
    for k in range(14):
        if int(session.state.power_bombs) < pb0:
            break
        hold(session, 1, *(("X",) if k % 2 == 0 else ()), reason=f"{label}_lay_pb")
    if int(session.state.power_bombs) >= pb0:
        raise RuntimeError(f"{label}: PB was not laid: {session.state}")

    for _ in range(210):
        st = session.state
        if st.samus_y >= 200 and st.vertical_direction == 0:
            break
        if st.samus_x > 168:
            hold(session, 1, "LEFT", reason=f"{label}_to_col10")
        elif st.samus_x < 164:
            hold(session, 1, "RIGHT", reason=f"{label}_align_col10")
        else:
            hold(session, 1, reason=f"{label}_wait_drop")
    if session.state.samus_y < 195:
        raise RuntimeError(f"{label}: did not land grounded on r13 col 10: {session.state}")

    # Self-synchronizing wait: hold grounded on r13 col 10 until spark timer <= 24 -> guarantees tmr=14 at thorn hit!
    for _ in range(180):
        if read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) <= 24:
            break
        hold(session, 1, reason=f"{label}_sync_tmr")

    # 4. Roll RIGHT into col 11 thorn and execute hardware-exact Spike Suit via $18A8:
    #    inv == 59 -> UP, inv == 51 -> A, wait pose 0xC7/0xC8 & $0A68 == 0 -> UP+A 8f -> $0A68 == 1!
    hit = False
    for _ in range(50):
        hold(session, 1, "RIGHT", reason=f"{label}_into_thorn")
        inv = read_wram_u16(env, _ADDR_SAMUS_INVULN)
        if inv >= 55 and read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) > 0:
            hit = True
            break
    if not hit:
        raise RuntimeError(
            f"{label}: thorn hit did not trigger with spark stored: "
            f"tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)} inv={read_wram_u16(env, _ADDR_SAMUS_INVULN)} {session.state}"
        )

    stalled = False
    for _ in range(120):
        inv = read_wram_u16(env, _ADDR_SAMUS_INVULN)
        if inv == 59:
            hold(session, 1, "UP", reason=f"{label}_ss_up")
        elif inv == 51:
            hold(session, 1, "A", reason=f"{label}_ss_a")
        else:
            hold(session, 1, reason=f"{label}_ss_wait")
        st = session.state
        tmr = read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)
        if inv <= 50 and int(st.pose) in (0xC7, 0xC8) and tmr == 0:
            stalled = True
            break
    if not stalled:
        raise RuntimeError(
            f"{label}: Spike Suit stall (pose=0xC7/0xC8, tmr=0) did not trigger: "
            f"pose=0x{session.state.pose:02X} tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)} {session.state}"
        )

    # Launch UP+A for 8f to enter permanent Flash Suit ($0A68 == 1) and rise out of pit!
    for f in range(1, 140):
        hold(session, 1, *(("UP", "A") if f <= 8 else ()), reason=f"{label}_ss_launch")
        if f >= 40 and session.state.pose not in (0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0):
            break
    # Settle grounded and verify permanent Flash Suit ($0A68 == 1)!
    _ensure_beam(session, label=label)
    for _ in range(60):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_ss_land")
    if not _has_flash_suit(env):
        raise RuntimeError(
            f"{label}: expected Flash Suit $0A68==1, got {read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)}"
        )

    # 5. Exit right to Caterpillar (0xA322) using compact Flash-Suit-safe beam (hops cleanly over the PB hole!).
    st_ex = session.state
    door_cap = _tile_addr(6, 30, 32)
    spec_ex = BeamSpec(
        room=ROOM_BETA_PB,
        guide=((st_ex.samus_x, st_ex.samus_y), (235, 110), (315, 120), (400, 128), (492, 139)),
        chords=("R+B", "R+B+A", "R+A", "R+B+X", "L+A"),
        goal="door",
        goal_x=(472, 512),
        goal_y=(96, 168),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=128.0,
        speed_weight=12.0,
        energy_weight=4.0,
        max_frames=320,
        max_damage=120,
    )
    out = _sn_door_leg(session, (spec_ex,), ROOM_CATERPILLAR, label=f"{label}_exit", keep_flash_suit=True)
    if not _has_flash_suit(env):
        raise RuntimeError(f"{label}: lost Flash Suit exiting Beta PB: tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)}")
    return out


def _dock_gunship(session: ControllerSession, *, allow_b: bool, label: str) -> SuperMetroidState:
    """Dock at the Landing Site Gunship (0x91F8) for 100% E/R/M/S/PB refill (allow_b=False keeps bs == 4!)."""
    env = session.env
    b = ("B",) if allow_b else ()
    target_x = 1300 if allow_b else 1315
    for _ in range(720):
        st = session.state
        if st.samus_x <= target_x and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", *b, reason=f"{label}_gs_app")
    hold(session, 22 if allow_b else 32, "LEFT", *b, "A", reason=f"{label}_gs_roof")
    for _ in range(65):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 1110:
            break
        d = "LEFT" if session.state.samus_x > 1162 else ("RIGHT" if session.state.samus_x < 1142 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_gs_land")
    if session.state.samus_y > 1110:
        raise RuntimeError(f"{label}: failed to land on Gunship roof: {session.state}")
    docked = False
    down_cd = 0
    for _ in range(260):
        st = session.state
        if st.pose == POSE_ELEVATOR or read_wram_u16(env, 0x0A42) != 0xE695:
            docked = True
            break
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_gs_dw")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_gs_up")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=(allow_b and abs(dx) > 16)), reason=f"{label}_gs_al")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_gs_dock")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_gs_ld")
    if not docked:
        raise TimeoutError(f"{label}: Gunship dock failed: {session.state}")
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_gs_lower")
    hold(session, 22, reason=f"{label}_gs_pw")
    hold(session, 2, "RIGHT", reason=f"{label}_gs_no")
    hold(session, 8, reason=f"{label}_gs_ns")
    hold(session, 2, "A", reason=f"{label}_gs_ac")
    refilled = False
    for tick in range(1800):
        st = session.state
        if (
            st.health >= st.max_health
            and st.reserve_health >= st.max_reserve_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        ):
            refilled = True
        unlocked = read_wram_u16(env, 0x0A42) == 0xE695 and st.pose != POSE_ELEVATOR
        if refilled and unlocked:
            return session.state
        if refilled:
            ph = tick % 24
            if ph in (0, 1):
                hold(session, 1, "RIGHT", reason=f"{label}_gs_n2")
            elif ph in (8, 9):
                hold(session, 1, "A", reason=f"{label}_gs_a2")
            elif allow_b and ph in (16, 17):
                hold(session, 1, "B", reason=f"{label}_gs_b2")
            else:
                hold(session, 1, reason=f"{label}_gs_s2")
        else:
            hold(session, 1, reason=f"{label}_gs_rw")
    raise TimeoutError(f"{label}: Gunship refill timed out: {session.state}")


def play_sn_caterpillar_to_red_elev(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar (0xA322 -> 0x962A): climb straight to r44 Red Brinstar Elevator pad and ride UP."""
    label = "sn_act5_cat_to_red_elev"
    require_room(session, ROOM_CATERPILLAR, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=(
                (st.samus_x, st.samus_y),
                (112, 1340), (112, 1240), (144, 1140), (112, 1040),
                (128, 940), (128, 820), (80, 740), (128, 683),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(112, 144),
            goal_y=(670, 695),
            goal_grounded=True,
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=8.0,
            energy_weight=8.0,
            max_frames=650,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_to_elev",
    )
    for _ in range(45):
        s = session.state
        if 124 <= s.samus_x <= 132 and s.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if s.samus_x < 126 else ("LEFT" if s.samus_x > 130 else ""), reason=f"{label}_ce")
    for f in range(600):
        s = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_elev_up")
        if int(s.room_id) == ROOM_RED_ELEV:
            wait_ordinary_room(session, ROOM_RED_ELEV, settle_frames=360, label=f"{label}_el")
            break
    else:
        raise TimeoutError(f"{label}: Red Elevator did not reach 0x962A: {session.state}")
    for _ in range(300):
        if read_wram_u16(env, 0x0E18) == 0 and session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_el_arr")
    return session.state


def play_sn_red_elev_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator (0x962A -> 0x948C): Hi-Jump to r07, open ceiling cap (blue/yellow), exit UP."""
    label = "sn_act5_red_elev_to_kh"
    require_room(session, ROOM_RED_ELEV, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_RED_ELEV,
            guide=((st.samus_x, st.samus_y), (188, 130), (188, 90), (128, 91)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(114, 142),
            goal_y=(80, 98),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=96.0,
            max_frames=200,
            max_damage=20,
        ),
        label=f"{label}_el_top",
    )
    if read_room_tile_type(env, 2, 6) != 0:
        for f in range(18):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_bcap")
    if read_room_tile_type(env, 2, 6) != 0:
        ensure_morph(session)
        _select_item(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 2, "X", reason=f"{label}_lay_pb")
            hold(session, 2, reason=f"{label}_lay_w")
        _ensure_beam(session, label=f"{label}_rebeam")
        for _ in range(190):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        _stand_if_low(session, label=f"{label}_st_el")
    hold(session, 2, reason=f"{label}_rel_a")
    for f in range(100):
        s = session.state
        if int(s.room_id) == ROOM_KIHUNTER or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_KIHUNTER, settle_frames=_DOOR_SETTLE, label=f"{label}_kh")
        dx = 128 - s.samus_x
        st_h = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        hold(session, 1, *st_h, *(("A",) if f % 48 < 44 else ()), reason=f"{label}_up_kh")
    raise TimeoutError(f"{label}: missed 0x948C ceiling hatch: {session.state}")


def play_sn_kihunter_to_landing_site(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter -> Crateria Tube -> Landing Site (0x948C -> 0x95D4 -> 0x91F8)."""
    from super_metroid.routes.rooms.tourian.entry import play_crateria_tube_return

    label = "sn_act5_kh_to_landing"
    require_room(session, ROOM_KIHUNTER, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    w_kh = read_wram_u16(env, 0x07A5)
    b13 = _tile_addr(13, 23, w_kh)
    dcap_kh = _tile_addr(6, 1, w_kh)
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_KIHUNTER,
            guide=(
                (st.samus_x, st.samus_y),
                (415, 610), (368, 530), (415, 460), (355, 395),
                (395, 300), (376, 248), (376, 170), (240, 170), (110, 139),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U+X", "U+A+X"),
            goal="region",
            goal_x=(60, 220),
            goal_y=(100, 190),
            watch=((b13, 0x1000),),
            reward=((b13, 0x1000, 0, 200.0),),
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=10.0,
            energy_weight=8.0,
            max_frames=650,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_kh_up",
    )
    st = session.state
    _sn_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (48, 139), (18, 139)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "L+B+X", "L+X"),
                goal="door",
                goal_x=(0, 38),
                goal_y=(96, 172),
                watch=((dcap_kh, 0x1000),),
                reward=((dcap_kh, 0x1000, 8, 80.0), (dcap_kh, 0x1000, 0, 160.0)),
                chunk=3,
                width=96,
                per_cell=16,
                tube=96.0,
                max_frames=220,
                max_damage=40,
            ),
        ),
        ROOM_CRAT_TUBE,
        label=f"{label}_kh_west",
    )
    play_crateria_tube_return(session)
    require_room(session, ROOM_LANDING, label)
    return session.state


def play_sn_landing_site_crystal_spark_to_tube(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 -> 0x95D4): Crystal Spark -> permanent Blue Suit ($0B3F == 4) + 100% Gunship Refill!

    Clean zero-write sequence:
    1. If ammo < 10M/10S/11PB, dock Gunship first (B allowed) for 100% ammo.
    2. If E + R > 48, dip east to 0x948C Kihunter Room and tank Kihunters until R == 0 and E <= 48, then return.
    3. Run LEFT onto flat runway east of Gunship (x <= 1250), settle 10f, and run
       ``execute_crystal_spark(runway_dir="RIGHT", pb_hold_frame=154, spin_frames=5, float_wait=7, ignite_frames=45, demo=False)``
       -> permanent Blue Suit ($0B3F == 4) + full HP/R!
    4. Walk LEFT (NO B!) onto Gunship roof and dock for 100% full ammo + HP/R while preserving $0B3F == 4.
    5. Walk EAST (NO B!) into Crateria Tube (0x95D4) keeping $0B3F == 4.
    """
    label = "sn_act5_landing_cs"
    require_room(session, ROOM_LANDING, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env

    # 1. Pre-Gunship refill if CF ammo is short.
    st0 = session.state
    if int(st0.missiles) < 10 or int(st0.super_missiles) < 10 or int(st0.power_bombs) < 11:
        _dock_gunship(session, allow_b=True, label=f"{label}_pre_gs")

    # 2. Drain HP/Reserve to R == 0, E <= 48 on Kihunters in 0x948C if currently above Crystal Spark window.
    if int(session.state.reserve_health) > 0 or int(session.state.health) > 48:
        for _ in range(420):
            if session.state.samus_x >= 2224:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_dr_e")
        if read_room_tile_type(env, 70, 142) != 0:
            if _required_door_weapon(env, 70, 142) == 2:
                _select_item(session, 2, label=f"{label}_dr_s")
            for f in range(90):
                if read_room_tile_type(env, 70, 142) == 0:
                    break
                if session.state.samus_x > 2248:
                    hold(session, 1, "LEFT", reason=f"{label}_dr_bl")
                elif int(session.state.facing) != 8:
                    hold(session, 1, "RIGHT", reason=f"{label}_dr_fr")
                else:
                    rate = 28 if int(session.state.selected_item) == 2 else 6
                    hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_dr_op")
            _ensure_beam(session, label=f"{label}_dr_b")
        for f in range(140):
            if int(session.state.room_id) == ROOM_CRAT_TUBE or session.state.door_transition:
                wait_ordinary_room(session, ROOM_CRAT_TUBE, settle_frames=_DOOR_SETTLE, label=f"{label}_dr_t")
                break
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_dr_in_t")
        for f in range(220):
            if int(session.state.room_id) == ROOM_KIHUNTER or session.state.door_transition:
                wait_ordinary_room(session, ROOM_KIHUNTER, settle_frames=_DOOR_SETTLE, label=f"{label}_dr_kh")
                break
            hold(
                session,
                1,
                "RIGHT",
                "B",
                *(("X",) if session.state.samus_x >= 160 and f % 5 == 0 else ()),
                reason=f"{label}_dr_in_kh",
            )
        for f in range(9000):
            st = session.state
            if int(st.reserve_health) > 0 and int(st.health) <= int(st.max_health) - int(st.reserve_health):
                play_manual_reserve_refill(session, label=f"{label}_dr_res")
                st = session.state
            if int(st.reserve_health) == 0 and int(st.health) <= 48:
                break
            if int(st.game_state) == 27:
                hold(session, 1, reason=f"{label}_dr_ar")
                continue
            ens = [e for e in list_enemies(session) if e.hp > 0 and e.y <= 230]
            if ens:
                t = min(ens, key=lambda e: abs(e.x - st.samus_x))
                want_a = st.vertical_direction == 0 and t.y < st.samus_y - 20 and (f % 28 < 12)
                if st.samus_x < t.x - 4:
                    hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), reason=f"{label}_dr_tr")
                elif st.samus_x > t.x + 4:
                    hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason=f"{label}_dr_tl")
                else:
                    hold(session, 1, *(("A",) if want_a else ()), reason=f"{label}_dr_tj")
            else:
                hold(session, 1, "RIGHT" if st.samus_x < 260 else "LEFT", "B", reason=f"{label}_dr_srch")
        if int(session.state.reserve_health) > 0 or int(session.state.health) > 48:
            raise TimeoutError(f"{label}: Kihunter HP drain timed out: {session.state}")
        for f in range(260):
            st = session.state
            if int(st.room_id) == ROOM_CRAT_TUBE or st.door_transition:
                wait_ordinary_room(session, ROOM_CRAT_TUBE, settle_frames=_DOOR_SETTLE, label=f"{label}_bk_t")
                break
            if st.samus_x > 60:
                want_a = st.vertical_direction == 0 and st.samus_y > 150 and (f % 26 < 14)
                hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason=f"{label}_bk_khl")
            else:
                hold(session, 1, "LEFT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_bk_khd")
        for f in range(260):
            st = session.state
            if int(st.room_id) == ROOM_LANDING or st.door_transition:
                wait_ordinary_room(session, ROOM_LANDING, settle_frames=_DOOR_SETTLE, label=f"{label}_bk_ls")
                break
            hold(session, 1, "LEFT", "B", *(("X",) if st.samus_x <= 110 and f % 6 == 0 else ()), reason=f"{label}_bk_in_ls")

    # 3. Run onto the 600px flat Landing Site runway east of Gunship (x <= 1250), settle, execute Crystal Spark RIGHT!
    for _ in range(380):
        st = session.state
        if st.samus_x <= 1250 and st.vertical_direction == 0:
            break
        if 1875 <= st.samus_x <= 1925 and st.vertical_direction == 0:
            hold(session, 16, "LEFT", "A", reason=f"{label}_hop_rock")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_runway")
    hold(session, 10, reason=f"{label}_settle_cs")
    ok_cs, _f_cs, reason_cs = execute_crystal_spark(
        session,
        runway_dir="RIGHT",
        pb_hold_frame=154,
        spin_frames=5,
        float_wait=7,
        ignite_frames=45,
        demo=False,
    )
    if not ok_cs or not _has_blue_suit(env):
        raise RuntimeError(
            f"{label}: Landing Site Crystal Spark failed ({reason_cs}, bs={read_wram_u8(env, 0x0B3F)}): {session.state}"
        )

    # 4. Gunship refill #2 WITHOUT pressing B on dry land -> 100% max E/R/M/S/PB + Blue Suit ($0B3F == 4)!
    _dock_gunship(session, allow_b=False, label=f"{label}_post_gs")
    if not _has_blue_suit(env):
        raise RuntimeError(f"{label}: lost Blue Suit during Gunship #2: bs={read_wram_u8(env, 0x0B3F)}")

    # 5. Walk EAST (NO B!) to east door, open if needed, enter 0x95D4 preserving Blue Suit ($0B3F == 4)!
    _ensure_beam(session, label=f"{label}_beam_e")
    last_x, stall = -1, 0
    for _ in range(1400):
        st = session.state
        if st.samus_x >= 2235:
            break
        stall = stall + 1 if (st.vertical_direction == 0 and st.samus_x == last_x) else 0
        last_x = st.samus_x
        if stall >= 6:
            hold(session, 28, "RIGHT", "A", reason=f"{label}_hop_e")
            stall = 0
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_walk_e")
    if read_room_tile_type(env, 70, 142) != 0:
        if _required_door_weapon(env, 70, 142) == 2:
            _select_item(session, 2, label=f"{label}_sel_s_e")
        for f in range(90):
            if read_room_tile_type(env, 70, 142) == 0:
                break
            if session.state.samus_x > 2248:
                hold(session, 1, "LEFT", reason=f"{label}_bk_de")
            elif int(session.state.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_fr_de")
            else:
                rate = 28 if int(session.state.selected_item) == 2 else 6
                hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_op_de")
        _ensure_beam(session, label=f"{label}_rebeam_e")
    for f in range(180):
        if int(session.state.room_id) == ROOM_CRAT_TUBE or session.state.door_transition:
            out = wait_ordinary_room(session, ROOM_CRAT_TUBE, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
            if not _has_blue_suit(env):
                raise RuntimeError(f"{label}: lost Blue Suit leaving 0x91F8: bs={read_wram_u8(env, 0x0B3F)}")
            return out
        hold(session, 1, "RIGHT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_in_tube")
    raise TimeoutError(f"{label}: missed Crateria Tube door: {session.state}")


def play_sn_crateria_tube_to_red_elev_bs(session: ControllerSession) -> SuperMetroidState:
    """Crateria Tube -> Kihunter Room -> Red Brinstar Elevator (0x95D4 -> 0x948C -> 0x962A) keeping bs == 4 (NO B!)."""
    label = "sn_act5_tube_to_red_elev_bs"
    require_room(session, ROOM_CRAT_TUBE, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env

    for f in range(280):
        if int(session.state.room_id) == ROOM_KIHUNTER or session.state.door_transition:
            wait_ordinary_room(session, ROOM_KIHUNTER, settle_frames=_DOOR_SETTLE, label=f"{label}_kh")
            break
        hold(
            session,
            1,
            "RIGHT",
            *(("X",) if session.state.samus_x >= 160 and f % 5 == 0 else ()),
            reason=f"{label}_in_kh",
        )
    else:
        raise TimeoutError(f"{label}: missed Kihunter door: {session.state}")
    for f in range(420):
        st = session.state
        if st.samus_x >= 370 and st.samus_y <= 210:
            break
        want_a = st.vertical_direction == 0 and 165 <= st.samus_x <= 225 and (f % 26 < 12)
        hold(session, 1, "RIGHT", *(("A",) if want_a else ()), *(("X",) if f % 6 == 0 else ()), reason=f"{label}_to_sh")
    ensure_morph(session)
    for f in range(720):
        st = session.state
        if int(st.room_id) == ROOM_RED_ELEV or int(st.game_state) != 8 or st.door_transition:
            out = wait_ordinary_room(session, ROOM_RED_ELEV, settle_frames=_DOOR_SETTLE, label=f"{label}_el")
            if not _has_blue_suit(env):
                raise RuntimeError(f"{label}: lost Blue Suit entering 0x962A: bs={read_wram_u8(env, 0x0B3F)}")
            return out
        if st.samus_y < 230:
            tx = 376
            if st.samus_x < tx - 4:
                hold(session, 1, "RIGHT", reason=f"{label}_sr")
            elif st.samus_x > tx + 4:
                hold(session, 1, "LEFT", reason=f"{label}_sl")
            else:
                hold(session, 1, *(("X",) if f % 20 == 0 else ()), reason=f"{label}_sb")
        else:
            if is_morph(st.pose):
                hold(session, 1, "UP", reason=f"{label}_unm")
            else:
                y = int(st.samus_y)
                if y >= 688 and st.vertical_direction == 0 and 350 <= st.samus_x <= 416:
                    if st.samus_x < 378:
                        hold(session, 1, "RIGHT", reason=f"{label}_har")
                        continue
                    if st.samus_x > 390:
                        hold(session, 1, "LEFT", reason=f"{label}_hal")
                        continue
                    ensure_morph(session)
                    _ensure_beam(session, label=f"{label}_hbm")
                    hold(session, 2, "X", reason=f"{label}_hbomb")
                    for _ in range(95):
                        s2 = session.state
                        if int(s2.room_id) == ROOM_RED_ELEV or int(s2.game_state) != 8 or s2.door_transition:
                            break
                        hold(session, 1, reason=f"{label}_hbw")
                    if int(session.state.room_id) == ROOM_KIHUNTER and session.state.samus_y >= 688 and session.state.vertical_direction == 0 and int(session.state.power_bombs) > 0:
                        _select_item(session, 3, label=f"{label}_hpb")
                        pb0 = int(session.state.power_bombs)
                        for _ in range(12):
                            if int(session.state.power_bombs) < pb0:
                                break
                            hold(session, 2, "X", reason=f"{label}_hl")
                            hold(session, 2, reason=f"{label}_hlw")
                        _ensure_beam(session, label=f"{label}_hb")
                        for _ in range(210):
                            s2 = session.state
                            if int(s2.room_id) == ROOM_RED_ELEV or int(s2.game_state) != 8 or s2.door_transition:
                                break
                            hold(session, 1, reason=f"{label}_hpw")
                    continue
                tx = 428 if y < 340 else (354 if y < 500 else (412 if y < 565 else (354 if y < 660 else 384)))
                d = "RIGHT" if st.samus_x < tx - 6 else ("LEFT" if st.samus_x > tx + 6 else "")
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_dr")
    raise TimeoutError(f"{label}: missed 0x962A floor hatch: {session.state}")


def play_sn_red_elev_to_caterpillar_bs(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator (0x962A -> 0xA322): stand on pad & trigger elevator DOWN keeping bs == 4 (NO B!)."""
    label = "sn_act5_red_elev_to_cat_bs"
    require_room(session, ROOM_RED_ELEV, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env

    for _ in range(280):
        st = session.state
        if st.samus_y >= 165 and 120 <= st.samus_x <= 136 and st.vertical_direction == 0:
            break
        tx = 188 if st.samus_y < 125 else 128
        d = "RIGHT" if st.samus_x < tx - 2 else ("LEFT" if st.samus_x > tx + 2 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_pad")
    hold(session, 12, reason=f"{label}_rest")
    # With Blue Suit ($0B3F == 4), 1st DOWN stores spark -> UP stands -> 2nd DOWN boards elevator cleanly!
    for _ in range(45):
        st = session.state
        if read_wram_u16(env, 0x0E18) != 0 or st.pose == POSE_ELEVATOR:
            break
        if st.pose in (1, 2):
            hold(session, 1, "DOWN", reason=f"{label}_dn")
            hold(session, 2, reason=f"{label}_dnw")
        elif st.pose in CROUCH_POSES or is_morph(st.pose):
            hold(session, 1, "UP", reason=f"{label}_up")
            hold(session, 6, reason=f"{label}_upw")
        else:
            hold(session, 1, reason=f"{label}_st")
    else:
        raise TimeoutError(f"{label}: elevator never started: {session.state}")
    wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=900, label=f"{label}_cat")
    for _ in range(900):
        st_el = session.state
        if read_wram_u16(env, 0x0E18) == 0 and 645 <= st_el.samus_y <= 710 and st_el.pose != 0 and st_el.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_arr")
    if not _has_blue_suit(env):
        raise RuntimeError(f"{label}: lost Blue Suit on elevator: bs={read_wram_u8(env, 0x0B3F)}")
    return session.state


def play_sn_caterpillar_to_hellway(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar (0xA322 -> 0xA2F7): suit-safe drop from r44 or r54 to r86 west door (preserves bs == 4 or fs == 1)."""
    label = "sn_act5_cat_to_hellway"
    require_room(session, ROOM_CATERPILLAR, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    bs_mode = _has_blue_suit(env)
    st = session.state
    guide = (
        ((st.samus_x, st.samus_y), (80, 740), (120, 940), (160, 1060), (96, 1180), (144, 1300), (76, 1419))
        if st.samus_y < 820
        else ((st.samus_x, st.samus_y), (120, 940), (160, 1060), (96, 1180), (144, 1300), (76, 1419))
    )
    spec = BeamSpec(
        room=ROOM_CATERPILLAR,
        guide=guide,
        chords=("-", "L", "R", "L+A", "R+A") if bs_mode else ("-", "L", "L+B", "R+B", "L+A", "R+A"),
        goal="region",
        goal_x=(40, 124),
        goal_y=(1396, 1428),
        goal_grounded=True,
        chunk=4,
        width=120,
        per_cell=16,
        tube=140.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=460 if bs_mode else 320,
        max_damage=80,
    )
    _sn_beam(session, spec, label=f"{label}_drop", keep_flash_suit=not bs_mode, keep_blue_suit=bs_mode)
    # Open r86 c1 door dynamically (Yellow PB if fresh fixture, Green/Red Super, or Blue Beam if already opened)!
    b = () if bs_mode else ("B",)
    if read_room_tile_type(env, 86, 1) != 0:
        weapon = _required_door_weapon(env, 86, 1)
        if weapon == 3:
            _select_item(session, 3, label=label)
            for _ in range(80 if bs_mode else 40):
                if session.state.samus_x <= 56:
                    break
                hold(session, 1, "LEFT", *b, reason=f"{label}_pb_close")
            morph_pose_confirmed(session, label=f"{label}_pb_morph")
            pb0 = int(session.state.power_bombs)
            for k in range(14):
                if int(session.state.power_bombs) < pb0:
                    break
                hold(session, 1, *(("X",) if k % 2 == 0 else ()), reason=f"{label}_pb_lay")
            for _ in range(210):
                if read_room_tile_type(env, 86, 1) == 0:
                    break
                hold(session, 1, reason=f"{label}_pb_wait")
            _stand_if_low(session, label=label)
            _ensure_beam(session, label=label)
        else:
            if weapon == 2:
                _select_item(session, 2, label=label)
            else:
                _ensure_beam(session, label=label)
            for f in range(90):
                if read_room_tile_type(env, 86, 1) == 0:
                    break
                s = session.state
                if s.samus_x < 48:
                    hold(session, 1, "RIGHT", reason=f"{label}_space")
                elif int(s.facing) != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_turn")
                else:
                    rate = 30 if int(s.selected_item) == 2 else 6
                    hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_shoot")
            _ensure_beam(session, label=label)
    for f in range(180 if bs_mode else 120):
        s = session.state
        if int(s.room_id) == ROOM_HELLWAY or s.door_transition:
            return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=_DOOR_SETTLE, label=label)
        if int(s.facing) != 4:
            hold(session, 1, "LEFT", reason=f"{label}_turn2")
        else:
            shoot = read_room_tile_type(env, 86, 1) != 0 and f % 6 == 0
            hold(session, 1, "LEFT", *b, *(("X",) if shoot else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Hellway door: {session.state}")


def play_sn_hellway_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """Hellway (0xA2F7 -> 0xA253): compact suit-safe west crossing into Red Tower top (preserves bs == 4 or fs == 1)."""
    label = "sn_act5_hellway_to_red"
    require_room(session, ROOM_HELLWAY, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    bs_mode = _has_blue_suit(session.env)
    st = session.state
    door_cap = _tile_addr(6, 1, 48)
    spec = BeamSpec(
        room=ROOM_HELLWAY,
        guide=((st.samus_x, st.samus_y), (580, 128), (380, 128), (180, 128), (60, 139), (18, 139)),
        chords=("L", "L+A", "L+X", "L+A+X", "R+A", "-") if bs_mode else ("L+B", "L+B+A", "L+A", "L+B+X", "L+B+A+X", "R+A"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 168),
        watch=((door_cap, 0x1000), (0x18A8, 8)),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=110 if bs_mode else 96,
        per_cell=16 if bs_mode else 14,
        tube=128.0,
        speed_weight=12.0,
        energy_weight=16.0 if bs_mode else 24.0,
        max_frames=680 if bs_mode else 360,
        max_damage=120 if bs_mode else 16,
    )
    return _sn_door_leg(session, (spec,), ROOM_RED_TOWER, label=label, keep_flash_suit=not bs_mode, keep_blue_suit=bs_mode)


def play_sn_red_tower_to_sloaters(session: ControllerSession) -> SuperMetroidState:
    """Red Tower (0xA253 -> 0xA618): straight suit-safe descent to bottom-left Sloaters Recharge (preserves bs == 4 or fs == 1)."""
    label = "sn_act5_red_to_sloaters"
    require_room(session, ROOM_RED_TOWER, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    bs_mode = _has_blue_suit(env)
    b = () if bs_mode else ("B",)

    for f in range(1400 if bs_mode else 1100):
        st = session.state
        if st.samus_y >= 2410 and st.vertical_direction == 0 and st.samus_x <= 128:
            break
        if st.samus_y < 168 and read_room_tile_type(env, 10, 7) != 0:
            if st.samus_x > 112:
                hold(session, 1, "LEFT", *b, reason=f"{label}_r10_l")
            elif st.samus_x < 96:
                hold(session, 1, "RIGHT", *b, reason=f"{label}_r10_r")
            elif int(st.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_r10_face")
            else:
                hold(session, 1, "L", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_r10_shot")
            continue
        if 1580 <= st.samus_y <= 1670 and (
            read_room_tile_type(env, 102, 9) != 0 or read_room_tile_type(env, 104, 9) != 0
        ):
            if st.samus_x > 142:
                hold(session, 1, "LEFT", *b, reason=f"{label}_r102_l")
            elif st.samus_x < 120:
                hold(session, 1, "RIGHT", *b, reason=f"{label}_r102_r")
            elif int(st.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_r102_face")
            else:
                hold(session, 1, "L", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_r102_shot")
            continue
        if st.samus_y < 180:
            tx = 128
        elif st.samus_y < 616:
            tx = 144
        elif st.samus_y < 764:
            tx = 96
        elif st.samus_y < 908:
            tx = 160
        elif st.samus_y < 1052:
            tx = 112
        elif st.samus_y < 1196:
            tx = 216
        elif st.samus_y < 1428:
            tx = 88
        elif st.samus_y < 1572:
            tx = 128
        elif st.samus_y < 1700:
            tx = 156
        elif st.samus_y < 1788:
            tx = 96
        elif st.samus_y < 1920:
            tx = 152
        else:
            tx = 72
        if st.samus_x > tx + 4:
            hold(session, 1, "LEFT", *b, reason=f"{label}_ul")
        elif st.samus_x < tx - 4:
            hold(session, 1, "RIGHT", *b, reason=f"{label}_ur")
        else:
            hold(session, 1, reason=f"{label}_uf")
    else:
        raise TimeoutError(f"{label}: scripted Red Tower drop timed out: {session.state}")
    _stand_if_low(session, label=label)

    if read_room_tile_type(env, 150, 1) != 0:
        weapon = _required_door_weapon(env, 150, 1)
        if weapon == 2:
            _select_item(session, 2, label=label)
        else:
            _ensure_beam(session, label=label)
        for f in range(90):
            if read_room_tile_type(env, 150, 1) == 0:
                break
            s = session.state
            if s.samus_x < 48:
                hold(session, 1, "RIGHT", reason=f"{label}_space")
            elif int(s.facing) != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face")
            else:
                rate = 45 if int(s.selected_item) == 2 else 6
                hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_shoot_door")
        _ensure_beam(session, label=label)

    for f in range(180 if bs_mode else 120):
        s = session.state
        if int(s.room_id) == ROOM_SLOATERS or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_SLOATERS, settle_frames=_DOOR_SETTLE, label=label)
        shoot = read_room_tile_type(env, 150, 1) != 0 and f % 6 == 0
        hold(session, 1, "LEFT", *b, *(("X",) if shoot else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Sloaters door: {session.state}")


def play_sn_sloaters_recharge_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """Sloaters Energy Recharge (0xA618 -> 0xA253): full max_E/max_E heal preserving bs == 4 or fs == 1!"""
    label = "sn_act5_sloaters_heal"
    require_room(session, ROOM_SLOATERS, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    had_fs = _has_flash_suit(session.env)
    had_bs = _has_blue_suit(session.env)
    b = () if had_bs else ("B",)

    for _ in range(480):
        st = session.state
        if int(st.health) >= int(st.max_health):
            break
        hold(session, 1, "LEFT", *((b) if (not had_bs and st.samus_x > 140) else ()), reason=f"{label}_station")
    else:
        raise TimeoutError(f"{label}: Sloaters station did not fill HP: {session.state}")

    for _ in range(180 if had_bs else 140):
        if session.state.samus_x >= 146:
            break
        hold(session, 1, "RIGHT", *b, reason=f"{label}_leave_pad")
    for f in range(300 if had_bs else 240):
        st = session.state
        if int(st.room_id) == ROOM_RED_TOWER or st.door_transition:
            out = wait_ordinary_room(session, ROOM_RED_TOWER, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
            break
        if st.samus_y > 144 and st.vertical_direction == 0:
            hold(session, 16 if had_bs else 14, "RIGHT", *b, "A", reason=f"{label}_hop_ledge")
            continue
        shoot = st.samus_y <= 150 and f % 6 == 0
        hold(session, 1, "RIGHT", *b, *(("X",) if shoot else ()), reason=f"{label}_door")
    else:
        raise TimeoutError(f"{label}: failed to exit Sloaters: {session.state}")
    if had_fs and not _has_flash_suit(session.env):
        raise RuntimeError(f"{label}: lost Flash Suit at Sloaters!")
    if had_bs and not _has_blue_suit(session.env):
        raise RuntimeError(f"{label}: lost Blue Suit at Sloaters!")
    return out


def play_sn_red_tower_to_bat_room(session: ControllerSession) -> SuperMetroidState:
    """Red Tower bottom (0xA253 -> 0xA3DD): fast crossing east across bottom floor (preserves bs == 4 or fs == 1)."""
    return _flat_corridor(
        session,
        ROOM_RED_TOWER,
        ROOM_BAT,
        "RIGHT",
        label="sn_act5_red_to_bat",
        shoot_x_check=lambda x: x >= 112,
    )


def play_sn_bat_room_to_below_spazer(session: ControllerSession) -> SuperMetroidState:
    """Bat Room (0xA3DD -> 0xA408): compact suit-safe east hop across pipes into Below Spazer."""
    label = "sn_act5_bat_to_below"
    require_room(session, ROOM_BAT, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    bs_mode = _has_blue_suit(session.env)
    st = session.state
    door_cap = _tile_addr(6, 30, 32)
    spec = BeamSpec(
        room=ROOM_BAT,
        guide=((st.samus_x, st.samus_y), (140, 120), (260, 120), (380, 120), (492, 139)),
        chords=("R", "R+A", "R+X", "L", "-") if bs_mode else ("R+B", "R+B+A", "R+A", "R+B+X", "L+B"),
        goal="door",
        goal_x=(472, 512),
        goal_y=(96, 168),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=110.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=460 if bs_mode else 320,
        max_damage=60,
    )
    return _sn_door_leg(session, (spec,), ROOM_BELOW_SPAZER, label=label, keep_flash_suit=not bs_mode, keep_blue_suit=bs_mode)


def play_sn_below_spazer_to_west_tunnel(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer (0xA408 -> 0xCF54): compact suit-safe east crossing into West Tunnel."""
    label = "sn_act5_below_to_west"
    require_room(session, ROOM_BELOW_SPAZER, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    bs_mode = _has_blue_suit(session.env)
    st = session.state
    door_cap = _tile_addr(22, 30, 32)
    spec = BeamSpec(
        room=ROOM_BELOW_SPAZER,
        guide=((st.samus_x, st.samus_y), (160, 380), (300, 380), (420, 385), (492, 395)),
        chords=("R", "R+A", "R+X", "L", "-") if bs_mode else ("R+B", "R+B+A", "R+A", "R+B+X", "L+B"),
        goal="door",
        goal_x=(472, 512),
        goal_y=(352, 424),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=110.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=420 if bs_mode else 280,
        max_damage=50,
    )
    return _sn_door_leg(session, (spec,), ROOM_WEST_TUNNEL, label=label, keep_flash_suit=not bs_mode, keep_blue_suit=bs_mode)


def play_sn_west_tunnel_to_tube(session: ControllerSession) -> SuperMetroidState:
    """West Tunnel (0xCF54 -> 0xCEFB): suit-safe crossing east into Glass Tunnel (preserves bs == 4 or fs == 1)."""
    return _flat_corridor(
        session,
        ROOM_WEST_TUNNEL,
        ROOM_GLASS,
        "RIGHT",
        label="sn_act5_west_to_tube",
        shoot_x_check=lambda x: x >= 112,
    )


# ---------------------------------------------------------------------------
# Segment 5A (Suitless Maridia 15 E/s, Blue Suit $0B3F == 4):
#   Glass Tube -> Main Street -> Mt. Everest -> Crab Shaft (CF #1!) ->
#   Aqueduct -> Botwoon Hallway (Blue-Suit Bottom Smash!) -> Botwoon ->
#   Botwoon E-Tank (+100 max_E -> 1199/1199) -> 0xD913 Halfie Climb
# ---------------------------------------------------------------------------


def _assert_suit_kept(session: ControllerSession, label: str) -> None:
    if not _has_suit_any(session.env):
        raise RuntimeError(
            f"{label}: lost Blue/Flash Suit! bs={read_wram_u8(session.env, 0x0B3F)} "
            f"fs={read_wram_u16(session.env, _ADDR_FLASH_SUIT_TIMER)} {session.state}"
        )


def _uwj_kick(
    session: ControllerSession,
    wall_side: str,
    target_y: int,
    *,
    max_kicks: int = 75,
    away_frames: int = 2,
    ret_frames: int = 3,
) -> int:
    """Suitless underwater single-wall-jump chain (preserves Blue Suit $0B3F == 4 and Flash Suit $0A68 == 1)."""
    away = "LEFT" if wall_side == "R" else "RIGHT"
    towards = "RIGHT" if wall_side == "R" else "LEFT"
    kicks = 0
    for _ in range(max_kicks):
        if int(session.state.samus_y) <= target_y:
            break
        hold(session, away_frames, away, reason="uwj_lat")
        if int(session.state.samus_y) <= target_y:
            break
        hold(session, 1, away, "A", reason="uwj_kick")
        kicks += 1
        if int(session.state.samus_y) <= target_y:
            break
        hold(session, ret_frames, towards, "A", reason="uwj_ret")
    return kicks


def _fs_launch(session: ControllerSession, d: str, tag: str) -> None:
    hold(session, 2, d, "B", reason=f"{tag}_r")
    hold(session, 2, d, "B", "A", reason=f"{tag}_j")


def _uw_hop(
    session: ControllerSession,
    target_x: int,
    target_y: int,
    *,
    launch_x: int | None = None,
    hold_a: int = 74,
    tag: str = "hop",
) -> bool:
    """Suitless underwater running spinjump to (target_x, target_y) preserving bs == 4 / fs == 1."""
    if launch_x is not None:
        for _ in range(120):
            if abs(session.state.samus_x - launch_x) <= 2 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < launch_x else "LEFT", "B", reason=f"{tag}_al")
    d = "RIGHT" if target_x >= session.state.samus_x else "LEFT"
    _fs_launch(session, d, tag)
    for f in range(4, 165):
        st = session.state
        if f > 25 and st.vertical_direction == 0 and st.samus_y <= target_y + 10 and abs(st.samus_x - target_x) <= 44:
            return True
        if st.samus_x < target_x - 8:
            steer: tuple[str, ...] = ("RIGHT", "B")
        elif st.samus_x > target_x + 8:
            steer = ("LEFT", "B")
        elif st.samus_x < target_x - 2:
            steer = ("RIGHT",)
        elif st.samus_x > target_x + 2:
            steer = ("LEFT",)
        else:
            steer = ()
        want_a = (f < hold_a) and (st.vertical_direction == 1) and (int(st.pose) in (0x19, 0x1A))
        if want_a and not steer:
            steer = (d,)
        hold(session, 1, *steer, *(("A",) if want_a else ()), reason=f"{tag}_air")
    return False


def play_sn_tube_break_to_main_street(session: ControllerSession) -> SuperMetroidState:
    """Glass Tunnel (0xCEFB -> 0xCFC9): lay 1 PB (NO B while dry!), shatter glass, climb suitless into Main Street."""
    label = "sn_act5a_tube"
    require_room(session, ROOM_GLASS, label)
    env = session.env
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need >= 1 PB: {session.state}")
    bs_mode = _has_blue_suit(env)

    # 1. Select PB & walk right onto glass (x>=162) WITHOUT pressing B while dry if bs == 4!
    pb0 = int(session.state.power_bombs)
    sel_prev = False
    for _ in range(160 if bs_mode else 90):
        st = session.state
        if st.samus_x >= 162 and int(st.selected_item) == 3:
            break
        need_sel = int(st.selected_item) != 3 and not sel_prev
        sel_prev = need_sel
        btns: list[str] = []
        if st.samus_x < 162:
            btns.append("RIGHT")
            if not bs_mode:
                btns.append("B")
        if need_sel:
            btns.append("SELECT")
        hold(session, 1, *btns, reason=f"{label}_to_glass")
    _select_item(session, 3, label=label)
    morph_pose_confirmed(session, label=f"{label}_morph")
    for k in range(16):
        if int(session.state.power_bombs) < pb0:
            break
        hold(session, 1, *(("X",) if k % 2 == 0 else ()), reason=f"{label}_lay_pb")
    if int(session.state.power_bombs) >= pb0:
        raise RuntimeError(f"{label}: PB not laid: {session.state}")

    # 2. Roll onto right stone ledge (x=188..194) during fuse, unmorph, tap Y to shatter glass!
    for _ in range(105):
        sx = int(session.state.samus_x)
        if sx < 188:
            hold(session, 1, "RIGHT", reason=f"{label}_pos_r")
        elif sx > 194:
            hold(session, 1, "LEFT", reason=f"{label}_pos_l")
        else:
            hold(session, 1, reason=f"{label}_fuse")
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    for k in range(280):
        if read_wram_u8(env, ADDR_EVENT_FLAGS + 1) & _TUBE_BROKEN_MASK:
            break
        hold(session, 1, *(("Y",) if k % 4 == 0 else ()), reason=f"{label}_shatter")
    else:
        raise TimeoutError(f"{label}: glass did not shatter: {session.state}")

    for _ in range(45):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y >= 390:
            break
        hold(session, 1, reason=f"{label}_settle")
    _ensure_beam(session, label=label)
    for k in range(32):
        st = session.state
        if not is_morph(st.pose) and st.pose not in CROUCH_POSES and st.pose not in (55, 56, 61, 62):
            break
        hold(session, 1, *(("UP",) if k % 2 == 0 else ()), reason=f"{label}_unmorph")
    _assert_suit_kept(session, f"{label}_post_shatter")

    # 3. Now 100% underwater (B preserves both bs == 4 and fs == 1!): 3-jump climb to r09 top ledge!
    for _ in range(15):
        if session.state.pose in (1, 2):
            break
        hold(session, 1, reason=f"{label}_stand_ready")
    hold(session, 2, "LEFT", "B", reason=f"{label}_r_j1")
    for f in range(115):
        st = session.state
        if f > 35 and st.vertical_direction == 0 and st.samus_y <= 306:
            break
        steer: tuple[str, ...] = ("LEFT", "B") if st.samus_x > 140 else (("RIGHT",) if st.samus_x <= 136 else ())
        want_a = (st.vertical_direction == 1 and f < 74) or f < 70
        hold(session, 1, *steer, *(("A",) if want_a else ()), reason=f"{label}_j1")
    for _ in range(30):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 292 and 122 <= st.samus_x <= 136:
            break
        hold(session, 1, "RIGHT" if st.samus_x < 128 else "LEFT", reason=f"{label}_up_slope")
    hold(session, 2, "LEFT", "B", reason=f"{label}_r_j2")
    for f in range(115):
        st = session.state
        if f > 35 and st.vertical_direction == 0 and st.samus_y <= 194:
            break
        steer = ("LEFT", "B") if st.samus_x > 52 else ()
        want_a = (st.vertical_direction == 1) or f < 74
        hold(session, 1, *steer, *(("A",) if want_a else ()), reason=f"{label}_j2")
    for _ in range(25):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 194:
            break
        hold(session, 1, *(("LEFT",) if st.samus_x > 54 else ()), reason=f"{label}_land_left")
    for _ in range(30):
        if session.state.samus_x >= 56 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_edge_left")
    hold(session, 2, "RIGHT", "B", reason=f"{label}_r_j3")
    for f in range(115):
        st = session.state
        if f > 30 and st.vertical_direction == 0 and st.samus_y <= 130:
            break
        if st.samus_y > 122:
            steer = ("RIGHT", "B") if st.samus_x < 88 else (("LEFT",) if st.samus_x > 96 else ())
        else:
            steer = ("RIGHT",) if st.samus_x < 104 else (("LEFT",) if st.samus_x > 112 else ())
        want_a = (st.vertical_direction == 1 and st.samus_y > 106) or f < 46
        hold(session, 1, *steer, *(("A",) if want_a else ()), reason=f"{label}_j3")
    for _ in range(30):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 132:
            break
        steer_top = ("RIGHT",) if st.samus_x < 126 else (("LEFT",) if st.samus_x > 132 else ())
        hold(session, 1, *steer_top, reason=f"{label}_land_top")
    if session.state.samus_y > 135:
        raise RuntimeError(f"{label}: failed to reach top ledge r09: {session.state}")
    _assert_suit_kept(session, f"{label}_post_climb")

    # 4. Open ceiling cap r02 c6..9 and spinjump UP into Main Street (0xCFC9).
    for _ in range(20):
        st = session.state
        if 118 <= st.samus_x <= 138 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if st.samus_x < 128 else "LEFT", reason=f"{label}_align_cap")
    for f in range(30):
        if read_room_tile_type(env, 2, 6) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 6 == 2 else ()), reason=f"{label}_shoot_cap")
    for _ in range(25):
        if session.state.samus_x <= 116:
            break
        hold(session, 1, "LEFT", reason=f"{label}_align_j4")
    hold(session, 2, "RIGHT", "B", reason=f"{label}_r_j4")
    hold(session, 8, "RIGHT", "B", "A", reason=f"{label}_launch_j4")
    for f in range(120):
        st = session.state
        if int(st.room_id) == ROOM_MAIN_STREET or st.door_transition:
            out = wait_ordinary_room(session, ROOM_MAIN_STREET, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        if st.vertical_direction == 0:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_re_r4")
            hold(session, 8, "RIGHT", "B", "A", reason=f"{label}_re_j4")
            continue
        steer = ("RIGHT",) if st.samus_x < 126 else (("LEFT",) if st.samus_x > 130 else ("RIGHT",))
        hold(session, 1, *steer, "A", reason=f"{label}_up_door")
    raise TimeoutError(f"{label}: missed Main Street ceiling door: {session.state}")


def play_sn_main_street_to_everest(session: ControllerSession) -> SuperMetroidState:
    """Main Street (0xCFC9 -> 0xD0B9 top): suitless climb via e4 Skultera freeze + 5f c13 UWJ + Beam hops (bs == 4)."""
    from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

    label = "sn_act5a_main_street"
    require_room(session, ROOM_MAIN_STREET, label)
    env = session.env
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    bs_mode = _has_blue_suit(env)

    # Leg 1: r124 -> r122 -> c23 6f UWJ -> freeze e4 Skultera -> jump onto r108.
    for _ in range(90):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 1945 and st.samus_x >= 420:
            break
        if st.vertical_direction == 0 and st.samus_y > 1945:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_r1")
            hold(session, 40, "RIGHT", "B", "A", reason=f"{label}_j1")
            continue
        steer: tuple[str, ...] = ("RIGHT", "B") if st.samus_x < 428 else (("LEFT",) if st.samus_x > 432 else ())
        hold(session, 1, *steer, *(("A",) if st.vertical_direction == 1 else ()), reason=f"{label}_to_r122")
    for _ in range(30):
        st = session.state
        if 426 <= st.samus_x <= 429 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT" if st.samus_x > 428 else "RIGHT", reason=f"{label}_al428")
    hold(session, 2, "LEFT", "B", reason=f"{label}_rl")
    hold(session, 44, "LEFT", "B", "A", reason=f"{label}_jl")
    for k in range(95):
        hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_ar")
        st = session.state
        if k >= 20 and st.samus_x >= 360 and st.samus_y <= 1842:
            break
    _uwj_kick(session, "R", 1785, max_kicks=55, away_frames=2, ret_frames=3)
    hold(session, 2, "LEFT", reason=f"{label}_k1")
    for _ in range(4):
        hold(session, 1, "LEFT", "A", reason=f"{label}_k2")
        if int(session.state.pose) == 0x84:
            break
    for f in range(120):
        st = session.state
        ft = read_wram_u16(env, 0x0F78 + 4 * 0x40 + 0x26)
        ex = read_wram_u16(env, 0x0F78 + 4 * 0x40 + 2)
        ey = read_wram_u16(env, 0x0F78 + 4 * 0x40 + 6)
        if ft == 0:
            dx = ex - st.samus_x
            dy = ey - st.samus_y
            if f < 4:
                btns = ["LEFT", "B", "L"]
            elif abs(dx) <= 14 and dy > 10:
                btns = ["DOWN"]
            elif dx < 0:
                btns = ["LEFT", "L"] if dy > abs(dx) * 0.4 else ["LEFT"]
            else:
                btns = ["RIGHT", "L"] if dy > abs(dx) * 0.4 else ["RIGHT"]
            if f % 4 == 1:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_shoot_e4")
        else:
            steer_e4: tuple[str, ...] = ("LEFT", "B") if st.samus_x > ex + 2 else (("RIGHT", "B") if st.samus_x < ex - 2 else ())
            hold(session, 1, *steer_e4, reason=f"{label}_land_e4")
        if st.vertical_direction == 0 and st.samus_y <= 1825:
            break
    hold(session, 5, "RIGHT", reason=f"{label}_ce4")
    hold(session, 2, "LEFT", "B", reason=f"{label}_e4l")
    hold(session, 14, "LEFT", "B", "A", reason=f"{label}_e4jl")
    for f in range(130):
        st = session.state
        if f > 30 and st.vertical_direction == 0 and st.samus_y <= 1714:
            break
        if st.samus_y > 1720:
            st108: tuple[str, ...] = ("RIGHT", "B") if st.samus_x < 336 else (("LEFT", "B") if st.samus_x > 342 else ("RIGHT",))
        else:
            st108 = ("LEFT", "B") if st.samus_x > 306 else (("RIGHT", "B") if st.samus_x < 298 else ())
        want_a = st.vertical_direction == 1
        if want_a and not st108:
            st108 = ("LEFT",)
        hold(session, 1, *st108, *(("A",) if want_a else ()), reason=f"{label}_to_r108")
    _assert_suit_kept(session, f"{label}_r108")

    # Leg 2: r108 -> r90 via suit-safe Beam.
    ch = ("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "R+X", "U+X", "L+B+X", "R+B+X")
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_MAIN_STREET,
            guide=((st.samus_x, st.samus_y), (272, 1611), (164, 1547), (256, 1499), (176, 1419)),
            chords=ch,
            goal="region",
            goal_x=(164, 188),
            goal_y=(1410, 1424),
            goal_grounded=True,
            chunk=3,
            width=280,
            per_cell=32,
            tube=160.0,
            speed_weight=10.0,
            energy_weight=3.0,
            max_frames=540,
            max_damage=200,
        ),
        label=f"{label}_r108_r90",
        keep_flash_suit=not bs_mode,
        keep_blue_suit=bs_mode,
    )

    # Leg 3: r90 -> r85 -> r79 (robust suit-safe Beam, immune to enemy phase / landing x!) -> kill e7 -> r76 -> r71.
    st_r90 = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_MAIN_STREET,
            guide=((st_r90.samus_x, st_r90.samus_y), (272, 1339), (192, 1243)),
            chords=ch[:9],
            goal="region",
            goal_x=(168, 224),
            goal_y=(1228, 1252),
            goal_grounded=True,
            chunk=2,
            width=220,
            per_cell=26,
            tube=150.0,
            speed_weight=10.0,
            energy_weight=2.0,
            max_frames=320,
            max_damage=120,
        ),
        label=f"{label}_r90_r79",
        keep_flash_suit=not bs_mode,
        keep_blue_suit=bs_mode,
    )
    for _ in range(50):
        if session.state.samus_x >= 196:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_al_e7")
    for f in range(90):
        if read_wram_u16(env, 0x0F78 + 7 * 0x40 + 0x14) == 0:
            break
        hold(session, 1, "R", *(("X",) if f % 5 == 2 else ()), reason=f"{label}_kill_e7")
    st_r79 = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_MAIN_STREET,
            guide=((st_r79.samus_x, st_r79.samus_y), (348, 1195), (256, 1115)),
            chords=ch[:9],
            goal="region",
            goal_x=(240, 268),
            goal_y=(1104, 1122),
            goal_grounded=True,
            chunk=2,
            width=220,
            per_cell=26,
            tube=155.0,
            speed_weight=10.0,
            energy_weight=2.0,
            max_frames=320,
            max_damage=120,
        ),
        label=f"{label}_r79_r71",
        keep_flash_suit=not bs_mode,
        keep_blue_suit=bs_mode,
    )
    _assert_suit_kept(session, f"{label}_r71")

    # Leg 4: r71 -> r61 via phase-verified c13 LEFT-wall UWJ (checks actual r61 landing inside rollout!).
    for f in range(180):
        if read_wram_u16(env, 0x0F78 + 1 * 0x40 + 0x14) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 5 == 2 else ()), reason=f"{label}_clear_e1")
    snap_r71 = env.em.get_state()
    best_c13: tuple[int, int, int, int] | None = None
    for ret_f in (2, 3):
        for sx in (252, 248, 254, 250, 244, 258):
            for rf in (0, 2, 4, 6, 8):
                env.em.set_state(snap_r71)
                env.data.update_ram()
                p = _LiveSession(env)
                for _ in range(40):
                    if abs(p.state.samus_x - sx) <= 1 and p.state.vertical_direction == 0:
                        break
                    hold(p, 1, "RIGHT" if p.state.samus_x < sx else "LEFT", "B", reason="al")
                _fs_launch(p, "RIGHT", "g1")
                if rf:
                    hold(p, rf, "RIGHT", "B", "A", reason="r")
                hit_wall = False
                for k in range(100):
                    st_p = p.state
                    want_a = (k + rf + 4 < 74) and st_p.vertical_direction == 1 and int(st_p.pose) in (0x19, 0x1A)
                    hold(p, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="l")
                    if p.state.samus_x <= 235 and p.state.samus_y <= 1040 and p.state.vertical_direction != 0:
                        hit_wall = True
                        break
                if not hit_wall:
                    continue
                _uwj_kick(p, "L", 955, max_kicks=75, away_frames=2, ret_frames=ret_f)
                for _ in range(60):
                    hold(p, 1, "LEFT", "B", *(("A",) if p.state.vertical_direction == 1 else ()), reason="on61")
                    if p.state.vertical_direction == 0 and p.state.samus_y <= 965:
                        break
                if p.state.vertical_direction == 0 and p.state.samus_y <= 965 and _has_suit_any(env):
                    best_c13 = (p.frame, sx, rf, ret_f)
                    break
            if best_c13 is not None:
                break
        if best_c13 is not None:
            break
    env.em.set_state(snap_r71)
    env.data.update_ram()
    if best_c13 is None:
        raise RuntimeError(f"{label}: failed to reach r61 via c13 UWJ from r71: {session.state}")
    _, sx_c13, rf_c13, ret_c13 = best_c13
    for _ in range(40):
        if abs(session.state.samus_x - sx_c13) <= 1 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if session.state.samus_x < sx_c13 else "LEFT", "B", reason=f"{label}_al_c13")
    _fs_launch(session, "RIGHT", f"{label}_c13")
    if rf_c13:
        hold(session, rf_c13, "RIGHT", "B", "A", reason=f"{label}_c13_r")
    for k in range(100):
        st_c = session.state
        want_a = (k + rf_c13 + 4 < 74) and st_c.vertical_direction == 1 and int(st_c.pose) in (0x19, 0x1A)
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason=f"{label}_c13_l")
        if session.state.samus_x <= 235 and session.state.samus_y <= 1040 and session.state.vertical_direction != 0:
            break
    _uwj_kick(session, "L", 955, max_kicks=75, away_frames=2, ret_frames=ret_c13)
    for _ in range(60):
        hold(session, 1, "LEFT", "B", *(("A",) if session.state.vertical_direction == 1 else ()), reason=f"{label}_on_r61")
        if session.state.vertical_direction == 0 and session.state.samus_y <= 965:
            break
    if session.state.samus_y > 968:
        raise RuntimeError(f"{label}: missed r61 after c13 UWJ: {session.state}")
    _assert_suit_kept(session, f"{label}_r61")

    # Leg 5: r61 -> r50 -> r42 -> r38 via 3 short suit-safe Beam legs.
    for tag, guide, gx, gy, mf in (
        ("r61_r50", ((110, 860), (140, 820), (200, 779)), (175, 240), (765, 788), 320),
        ("r50_r42", ((185, 720), (198, 675), (215, 651)), (196, 260), (635, 660), 360),
        ("r42_r38", ((160, 610), (110, 587)), (65, 145), (560, 595), 220),
    ):
        st = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_MAIN_STREET,
                guide=((st.samus_x, st.samus_y),) + guide,
                chords=ch[:9],
                goal="region",
                goal_x=gx,
                goal_y=gy,
                goal_grounded=True,
                chunk=2,
                width=260,
                per_cell=30,
                tube=150.0,
                speed_weight=10.0,
                energy_weight=2.0,
                max_frames=mf,
                max_damage=120,
            ),
            label=f"{label}_{tag}",
            keep_flash_suit=not bs_mode,
            keep_blue_suit=bs_mode,
        )

    if int(session.state.health) < 220 and int(session.state.reserve_health) > 0:
        play_manual_reserve_refill(session, label=f"{label}_refill")
        _assert_suit_kept(session, f"{label}_post_refill")

    # Leg 6: r38 -> r28 -> r18 -> r10 -> Mt. Everest top door (0xD0B9)!
    ch_top = ch + ("R+B+X",)
    for tag, guide, gx, gy, chunk, use_top in (
        ("r38_r28", ((140, 500), (140, 450), (200, 430), (255, 427)), (180, 320), (380, 445), 2, False),
        ("r28_r18", ((240, 380), (224, 331), (180, 290), (145, 267)), (110, 210), (240, 275), 3, True),
        ("r18_r10", ((180, 200), (220, 150), (280, 139)), (250, 380), (115, 148), 2, True),
    ):
        st = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_MAIN_STREET,
                guide=((st.samus_x, st.samus_y),) + guide,
                chords=ch_top if use_top else ch[:9],
                goal="region",
                goal_x=gx,
                goal_y=gy,
                goal_grounded=True,
                chunk=chunk,
                width=260,
                per_cell=32,
                tube=155.0,
                speed_weight=8.0,
                energy_weight=2.0,
                max_frames=260,
                max_damage=120,
            ),
            label=f"{label}_{tag}",
            keep_flash_suit=not bs_mode,
            keep_blue_suit=bs_mode,
        )
    for f in range(280):
        st = session.state
        if int(st.room_id) == ROOM_EVEREST or st.door_transition:
            out = wait_ordinary_room(session, ROOM_EVEREST, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_door")
    raise TimeoutError(f"{label}: missed Mt. Everest top door: {session.state}")


def play_sn_everest_grapple_to_crab_shaft(session: ControllerSession) -> SuperMetroidState:
    """Mt. Everest top (0xD0B9 -> 0xD1A3): optional reserve top-off + suitless ceiling Grapple Swing chain (bs == 4)."""
    from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

    label = "sn_act5a_everest"
    require_room(session, ROOM_EVEREST, label)
    env = session.env
    _stand_if_low(session, label=label)
    if int(session.state.reserve_health) > 0 and int(session.state.health) < int(session.state.max_health) - 150:
        play_manual_reserve_refill(session, label=f"{label}_res")

    for _ in range(110):
        if int(session.state.samus_x) >= 122:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_walk_r")
    for _ in range(15):
        hold(session, 1, reason=f"{label}_stop")
    _select_item(session, 4, label=label)
    for _ in range(6):
        hold(session, 1, "R", reason=f"{label}_aim_r")
    for _ in range(28):
        hold(session, 1, "R", "X", reason=f"{label}_latch0")
        if read_wram_u16(env, _ADDR_GRAPPLE_FN) == 0xC79D:
            break
    else:
        raise RuntimeError(f"{label}: failed to latch r05 c13: {session.state}")

    def _swing_to_target(
        tgx: int, tgy: int, fire_x: int, tag: str, *,
        is_ledge: bool = False, is_r12_land: bool = False,
        gx_max: int = 9999,
        pres: tuple[int, ...] = (0, 15, 30, 45),
        reels: tuple[int, ...] = (0, 8, 16, 24),
        posts: tuple[int, ...] = (15, 28, 42, 56),
    ) -> None:
        snap = env.em.get_state()
        best: tuple[int, int, int, int] | None = None
        for pre in pres:
            for rl in reels:
                for post in posts:
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = _LiveSession(env)
                    if pre:
                        hold(p, pre, "RIGHT", "X", reason="pre")
                    if rl:
                        hold(p, rl, "UP", "X", reason="rl")
                    if post:
                        hold(p, post, "RIGHT", "X", reason="post")
                    hold(p, 1, "RIGHT", reason="rel")
                    for k in range(110):
                        st = p.state
                        if is_r12_land:
                            steer = "RIGHT" if st.samus_x < 638 else ("LEFT" if st.samus_x > 646 else "")
                            hold(p, 1, *((steer,) if steer else ()), reason="land")
                            if 620 <= st.samus_x <= 660 and 166 <= st.samus_y <= 176 and st.vertical_direction == 0 and _has_suit_any(env):
                                cand = (p.frame, pre, rl, post)
                                if best is None or cand < best:
                                    best = cand
                                break
                        elif is_ledge:
                            hold(p, 1, "RIGHT", "B", reason="fly")
                            if st.samus_x >= 1416 and st.samus_y <= 148 and st.vertical_direction == 0 and _has_suit_any(env):
                                cand = (p.frame, pre, rl, post)
                                if best is None or cand < best:
                                    best = cand
                                break
                        else:
                            in_y = (tgy - 12 <= st.samus_y <= tgy + 22) and not (st.samus_y > tgy + 12 and st.vertical_direction == 1)
                            fire = (k >= 6 and fire_x <= st.samus_x < tgx - 10 and in_y)
                            hold(p, 1, "RIGHT", *(["X"] if fire else ["B"]), reason="fly")
                            if read_wram_u16(env, _ADDR_GRAPPLE_FN) == 0xC79D:
                                gx2 = read_wram_u16(env, 0x0D08)
                                gy2 = read_wram_u16(env, 0x0D0C)
                                if tgx - 24 <= gx2 <= gx_max and gy2 <= tgy + 16 and _has_suit_any(env):
                                    cand = (p.frame, pre, rl, post)
                                    if best is None or cand < best:
                                        best = cand
                                break
                        if st.samus_y > 260:
                            break
        env.em.set_state(snap)
        env.data.update_ram()
        if best is None:
            raise RuntimeError(f"{label}_{tag}: failed to reach ({tgx},{tgy}) from gx={read_wram_u16(env, 0x0D08)}")
        _, pre, rl, post = best
        if pre:
            hold(session, pre, "RIGHT", "X", reason=f"{label}_{tag}_pre")
        if rl:
            hold(session, rl, "UP", "X", reason=f"{label}_{tag}_rl")
        if post:
            hold(session, post, "RIGHT", "X", reason=f"{label}_{tag}_post")
        hold(session, 1, "RIGHT", reason=f"{label}_{tag}_rel")
        for k in range(115):
            st = session.state
            if is_r12_land:
                steer = "RIGHT" if st.samus_x < 638 else ("LEFT" if st.samus_x > 646 else "")
                hold(session, 1, *((steer,) if steer else ()), reason=f"{label}_{tag}_land")
                if 620 <= st.samus_x <= 660 and 166 <= st.samus_y <= 176 and st.vertical_direction == 0:
                    break
            elif is_ledge:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_{tag}_fly")
                if st.samus_x >= 1416 and st.samus_y <= 148 and st.vertical_direction == 0:
                    break
            else:
                in_y = (tgy - 12 <= st.samus_y <= tgy + 22) and not (st.samus_y > tgy + 12 and st.vertical_direction == 1)
                fire = (k >= 6 and fire_x <= st.samus_x < tgx - 10 and in_y)
                hold(session, 1, "RIGHT", *(["X"] if fire else ["B"]), reason=f"{label}_{tag}_fly")
                if read_wram_u16(env, _ADDR_GRAPPLE_FN) == 0xC79D:
                    break

    _swing_to_target(343, 88, 220, "c21", gx_max=360, pres=(15, 20, 28), reels=(0, 6, 12), posts=(28, 35, 44))
    _swing_to_target(631, 200, 480, "r12", pres=(15, 25, 35), reels=(0, 8, 16), posts=(15, 20, 30))
    _swing_to_target(638, 171, 0, "r12_land", is_r12_land=True, pres=(0, 15, 30), reels=(24, 36, 48), posts=(10, 15, 25))
    hold(session, 6, reason=f"{label}_r12_settle")
    hold(session, 2, "RIGHT", reason=f"{label}_r12_fr")
    hold(session, 6, "R", reason=f"{label}_r12_ar")
    for _ in range(28):
        hold(session, 1, "R", "X", reason=f"{label}_latch_c44")
        if read_wram_u16(env, _ADDR_GRAPPLE_FN) == 0xC79D:
            break
    else:
        raise RuntimeError(f"{label}: failed to latch r05 c44 from r12 c39..40: {session.state}")
    _swing_to_target(903, 88, 775, "c56")
    _swing_to_target(1095, 104, 965, "c68")
    _swing_to_target(1271, 88, 1140, "c79")
    _swing_to_target(1420, 139, 9999, "ledge", is_ledge=True)

    _ensure_beam(session, label=label)
    for f in range(220):
        st = session.state
        if int(st.room_id) == ROOM_CRAB_SHAFT or st.door_transition:
            out = wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_door")
    raise TimeoutError(f"{label}: missed Crab Shaft door: {session.state}")


def play_sn_crab_shaft_to_aqueduct(session: ControllerSession) -> SuperMetroidState:
    """Crab Shaft (0xD1A3 -> 0xD5A7): CF #1 (keeps bs == 4 -> full 1099+200R!), drop, 1 Super green door -> Aqueduct."""
    label = "sn_act5a_crab_shaft"
    require_room(session, ROOM_CRAB_SHAFT, label)
    env = session.env
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 1. If entering low HP with Blue Suit & CF ammo, Crystal Flash right on entry ledge (preserves $0B3F == 4!).
    st0 = session.state
    if (
        _has_blue_suit(env)
        and (int(st0.health) + int(st0.reserve_health)) < 600
        and int(st0.missiles) >= 10
        and int(st0.super_missiles) >= 10
        and int(st0.power_bombs) >= 11
    ):
        _crystal_flash_maridia(session, label=f"{label}_cf1")
        _assert_suit_kept(session, f"{label}_post_cf1")
        # CF PB often opens r42 c7..8 floor hole while Samus is at x=39 — steer right into hole immediately!
        if read_room_tile_type(env, 42, 7) == 0:
            for _ in range(180):
                st_h = session.state
                if st_h.samus_y >= 680:
                    break
                d = "RIGHT" if st_h.samus_x < 120 else ("LEFT" if st_h.samus_x > 130 else "")
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_cfhole")

    if int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >= 1 Super for Aqueduct green door: {session.state}")

    # 2. Break r42 c7..8 floor if still closed.
    for f in range(140):
        st = session.state
        if st.samus_y >= 676 or read_room_tile_type(env, 42, 7) == 0:
            break
        if st.samus_x < 94:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_approach_bh")
        elif st.samus_x > 110:
            hold(session, 1, "LEFT", reason=f"{label}_back_bh")
        elif int(st.facing) != 8:
            hold(session, 1, "RIGHT", reason=f"{label}_face_bh")
        else:
            hold(session, 1, "L", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_bh")
    if session.state.samus_y < 676 and read_room_tile_type(env, 42, 7) != 0:
        for _ in range(40):
            if 122 <= session.state.samus_x <= 134:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 128 else "LEFT", reason=f"{label}_align_b")
        morph_pose_confirmed(session, label=f"{label}_m")
        hold(session, 2, "X", reason=f"{label}_bomb_bh")
        for _ in range(90):
            if session.state.samus_y >= 680:
                break
            hold(session, 1, reason=f"{label}_wait_b")
        _stand_if_low(session, label=label)

    # 3. Drop cleanly through r42 c7..8 -> r47 c8 -> r53 c7 -> bottom floor, pre-selecting Super!
    sel_prev = False
    for _ in range(280):
        st = session.state
        if st.samus_y >= 880 and st.vertical_direction == 0:
            break
        tx = 128 if st.samus_y < 690 else (136 if st.samus_y < 756 else 120)
        btns: list[str] = []
        if st.samus_x < tx - 2:
            btns.extend(("RIGHT", "B"))
        elif st.samus_x > tx + 2:
            btns.extend(("LEFT", "B"))
        if st.samus_y >= 720 and int(st.selected_item) != 2 and not sel_prev:
            btns.append("SELECT")
            sel_prev = True
        else:
            sel_prev = False
        hold(session, 1, *btns, reason=f"{label}_drop")
    _stand_if_low(session, label=label)

    # 4. Arm-pump east to r58 door ledge, open green cap r54 c30 with 1 Super, enter Aqueduct (0xD5A7)!
    _select_item(session, 2, label=label)
    last_s = -99
    for f in range(360):
        st = session.state
        if int(st.room_id) == ROOM_AQUEDUCT or st.door_transition:
            out = wait_ordinary_room(session, ROOM_AQUEDUCT, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        cap_closed = read_room_tile_type(env, 54, 30) != 0
        if st.samus_x >= 352 and st.samus_y > 912 and st.vertical_direction == 0:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_r_step")
            hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_j_step")
            continue
        if cap_closed and st.samus_x >= 420 and st.samus_y <= 912 and st.vertical_direction == 0:
            if int(st.selected_item) != 2:
                _select_item(session, 2, label=label)
                continue
            if st.samus_x > 464:
                hold(session, 1, "LEFT", reason=f"{label}_space_door")
                continue
            if int(st.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_face_door")
                continue
            if (f - last_s) >= 48:
                last_s = f
                hold(session, 1, "X", reason=f"{label}_shoot_super")
            else:
                hold(session, 1, reason=f"{label}_wait_open")
            continue
        if not cap_closed and int(st.selected_item) != 0:
            hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam_back")
            continue
        pump = (st.samus_x < 380) and (f % 2 == 0)
        hold(session, 1, "RIGHT", "B", *(("L",) if pump else ()), reason=f"{label}_east")
    raise TimeoutError(f"{label}: missed Aqueduct door: {session.state}")


def play_sn_aqueduct_to_botwoon_hallway(session: ControllerSession) -> SuperMetroidState:
    """Aqueduct (0xD5A7 -> 0xD617): 1 PB through r30/r33, arm-pump east, c33 GJ to r07, ceiling door (bs == 4)."""
    from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

    label = "sn_act5a_aqueduct"
    require_room(session, ROOM_AQUEDUCT, label)
    env = session.env
    if int(session.state.power_bombs) < 1:
        raise RuntimeError(f"{label}: need >= 1 PB for Aqueduct shaft: {session.state}")
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 1. Lay 1 PB at c7..8 (x=126), drop to r41 (y=651).
    pb0 = int(session.state.power_bombs)
    sel_prev = False
    for _ in range(95):
        st = session.state
        if st.samus_x >= 126 and int(st.selected_item) == 3:
            break
        ns = int(st.selected_item) != 3 and not sel_prev
        sel_prev = ns
        btns = (["RIGHT", "B"] if st.samus_x < 126 else []) + (["SELECT"] if ns else [])
        hold(session, 1, *btns, reason=f"{label}_to_pb")
    _select_item(session, 3, label=label)
    morph_pose_confirmed(session, label=f"{label}_m")
    for k in range(16):
        if int(session.state.power_bombs) < pb0:
            break
        hold(session, 1, *(("X",) if k % 2 == 0 else ()), reason=f"{label}_pb")
    if int(session.state.power_bombs) >= pb0:
        raise RuntimeError(f"{label}: PB not laid: {session.state}")
    for _ in range(260):
        if session.state.samus_y >= 645 and session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_drop")
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 2. Run east past c30..33 pillar to x=612..618, face LEFT, R+X latch r34 c33 G wall!
    for f in range(480):
        if session.state.samus_x >= 600 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_east_c33")
    hold(session, 24, reason=f"{label}_brake_c33")
    for _ in range(90):
        sx = int(session.state.samus_x)
        if 612 <= sx <= 618:
            break
        hold(session, 1, "RIGHT" if sx < 612 else "LEFT", reason=f"{label}_align_c33")
    hold(session, 12, reason=f"{label}_stop_c33")
    _select_item(session, 4, label=label)
    hold(session, 2, "LEFT", reason=f"{label}_face_l")
    for _ in range(15):
        if session.state.pose == 0x06:
            break
        hold(session, 1, "R", reason=f"{label}_aim_r")

    # 3. Pump 2 bounces off c33 G wall -> release into $0A58 == 0x946E GJ -> climb straight to y <= 140!
    bounced = 0
    prev_d30 = 0
    for f in range(180):
        d30 = read_wram_u16(env, 0x0D30)
        d26 = read_wram_u16(env, 0x0D26)
        if d26 >= 0x8000:
            d26 -= 0x10000
        clen = read_wram_u16(env, 0x0CFE)
        gfn = read_wram_u16(env, _ADDR_GRAPPLE_FN)
        if f < 22 and gfn != 0xC79D:
            b: tuple[str, ...] = ("R", "X")
        elif bounced == 0:
            b = ("UP", "X") if clen > 32 else ("LEFT", "X")
        else:
            h = "RIGHT" if d26 <= 0 else "LEFT"
            v = ("UP",) if clen > 26 else (("DOWN",) if clen < 14 else ())
            a = ("A",) if d30 >= 14 else ()
            b = ("X", h) + v + a
        hold(session, 1, *b, reason=f"{label}_pump")
        cur_d30 = read_wram_u16(env, 0x0D30)
        if cur_d30 > 0 and prev_d30 == 0:
            bounced += 1
            if bounced == 2:
                break
        prev_d30 = cur_d30
    if bounced < 2:
        raise RuntimeError(f"{label}: failed to reach 2 bounces on c33: {session.state}")
    snap_b2 = env.em.get_state()
    best_pk: int | None = None
    for pk in (18, 16, 20, 14, 22, 12, 24, 10, 26, 8):
        env.em.set_state(snap_b2)
        env.data.update_ram()
        p = _LiveSession(env)
        for _ in range(pk):
            d30 = read_wram_u16(env, 0x0D30)
            d26 = read_wram_u16(env, 0x0D26)
            if d26 >= 0x8000:
                d26 -= 0x10000
            hold(p, 1, "X", "RIGHT" if d26 <= 0 else "LEFT", "DOWN", *(("A",) if d30 >= 14 else ()), reason="pk")
        hold(p, 2, reason="rel")
        if read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E:
            continue
        _grapple_jump_crouch_hops(
            p, target_y_max=136, max_hops=10, hop_chord=("RIGHT", "A"), hop_hold=8, cancel_grapple=True, label="t"
        )
        if p.state.samus_y <= 145 and _has_suit_any(env):
            best_pk = pk
            break
    env.em.set_state(snap_b2)
    env.data.update_ram()
    if best_pk is None:
        raise RuntimeError(f"{label}: no GJ release climbed c33 to y<=145")
    for _ in range(best_pk):
        d30 = read_wram_u16(env, 0x0D30)
        d26 = read_wram_u16(env, 0x0D26)
        if d26 >= 0x8000:
            d26 -= 0x10000
        hold(session, 1, "X", "RIGHT" if d26 <= 0 else "LEFT", "DOWN", *(("A",) if d30 >= 14 else ()), reason=f"{label}_b2_pump")
    hold(session, 2, reason=f"{label}_rel")
    _grapple_jump_crouch_hops(
        session, target_y_max=136, max_hops=10, hop_chord=("RIGHT", "A"), hop_hold=8, cancel_grapple=True, label=f"{label}_gj"
    )
    _ensure_beam(session, label=label)
    _assert_suit_kept(session, f"{label}_post_gj")

    # 4. Swing west on r03 c23..24 across c18..29 pit -> arm-pump west to r07 -> ceiling door into 0xD617!
    for _ in range(90):
        st = session.state
        if st.vertical_direction == 0 and st.samus_x <= 540 and st.samus_y <= 165:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_land_r11")
    for f in range(110):
        if session.state.samus_x <= 488 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_edge_c30")
    _select_item(session, 4, label=label)
    hold(session, 2, "LEFT", reason=f"{label}_fl_gg")
    for _ in range(10):
        if session.state.pose == 0x06:
            break
        hold(session, 1, "R", reason=f"{label}_ar_gg")
    for _ in range(28):
        hold(session, 1, "R", "X", reason=f"{label}_latch_gg")
        if read_wram_u16(env, _ADDR_GRAPPLE_FN) == 0xC79D:
            break
    hold(session, 28, "LEFT", "X", reason=f"{label}_sw_l1")
    hold(session, 10, "UP", "X", reason=f"{label}_sw_up")
    hold(session, 30, "LEFT", "X", reason=f"{label}_sw_l2")
    hold(session, 1, "LEFT", reason=f"{label}_sw_rel")
    _ensure_beam(session, label=label)
    for _ in range(140):
        st = session.state
        if st.samus_x <= 284 and st.vertical_direction == 0 and st.samus_y <= 165:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_land_w")
    for f in range(180):
        st = session.state
        if 116 <= st.samus_x <= 138 and st.vertical_direction == 0:
            break
        d_x = "LEFT" if st.samus_x > 130 else "RIGHT"
        hold(session, 1, d_x, "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_to_door_x")
    for f in range(36):
        if read_room_tile_type(env, 2, 6) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 6 == 2 else ()), reason=f"{label}_shoot_cap")
    for _ in range(30):
        if session.state.samus_x <= 122:
            break
        hold(session, 1, "LEFT", reason=f"{label}_pre_hop")
    hold(session, 2, "LEFT", "B", reason=f"{label}_r_top")
    for f in range(105):
        st = session.state
        if f > 30 and st.vertical_direction == 0 and st.samus_y <= 112:
            break
        steer = ("LEFT", "B") if st.samus_x > 76 else (("RIGHT",) if st.samus_x < 68 else ())
        hold(session, 1, *steer, *(("A",) if (st.vertical_direction == 1 or f < 64) else ()), reason=f"{label}_to_r07")
    for _ in range(35):
        if session.state.samus_x >= 80 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_edge_r07")
    hold(session, 2, "RIGHT", "B", reason=f"{label}_r_door")
    hold(session, 8, "RIGHT", "B", "A", reason=f"{label}_j_door")
    for f in range(120):
        st = session.state
        if int(st.room_id) == ROOM_BOTWOON_HALLWAY or st.door_transition:
            out = wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        if st.vertical_direction == 0:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_re_r")
            hold(session, 8, "RIGHT", "B", "A", reason=f"{label}_re_j")
            continue
        steer = ("RIGHT",) if st.samus_x < 126 else (("LEFT",) if st.samus_x > 130 else ("RIGHT",))
        hold(session, 1, *steer, "A", reason=f"{label}_up_bh")
    raise TimeoutError(f"{label}: missed Botwoon Hallway ceiling door: {session.state}")


def play_sn_botwoon_hallway_bluesuit(session: ControllerSession) -> SuperMetroidState:
    """Botwoon Hallway (0xD617 -> 0xD95E): ultra-fast Blue-Suit bottom corridor speed-block smash (keeps bs == 4!)."""
    label = "sn_act5a_botwoon_hallway"
    require_room(session, ROOM_BOTWOON_HALLWAY, label)
    env = session.env
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    if not _has_blue_suit(env):
        raise RuntimeError(f"{label}: Blue Suit ($0B3F == 4) required: bs={read_wram_u8(env, 0x0B3F)}")

    # 1. Land in pit, step slightly left, R+X diagonal up-right to shatter r07..09 c10 shot blocks!
    for _ in range(35):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land")
    for _ in range(25):
        if session.state.samus_x <= 126:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_back")
    hold(session, 2, "RIGHT", reason=f"{label}_fr")
    for f in range(45):
        if read_room_tile_type(env, 8, 10) == 0 and read_room_tile_type(env, 9, 10) == 0:
            break
        hold(session, 1, "R", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_rx_c10")

    # 2. Jump UP-RIGHT onto r10 c11..14 crumble floor -> drop straight into r11..13 bottom corridor!
    hold(session, 2, "RIGHT", "B", reason=f"{label}_r_c10")
    hold(session, 54, "RIGHT", "B", "A", reason=f"{label}_j_c10")
    for _ in range(80):
        st = session.state
        if st.samus_x >= 176 and st.samus_y >= 175 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_crumble")

    # 3. Arm-pump sprint straight RIGHT along r11..13 smashing c15 (B), shooting c25/c36 (C/D), smashing c48 & c53 (B),
    #    hop from c54..57 pit onto c58..61 door ledge, shoot c62 -> ENTER BOTWOON (0xD95E)!
    for f in range(950):
        st = session.state
        if int(st.room_id) == ROOM_BOTWOON or st.door_transition:
            out = wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        if st.samus_x >= 870 and st.samus_y > 148 and st.vertical_direction == 0:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_up_r")
            hold(session, 48, "RIGHT", "B", "A", reason=f"{label}_up_j")
        else:
            shoot = (f % 6 == 0) and st.vertical_direction == 0
            pump = (not shoot) and (f % 2 == 0) and st.vertical_direction == 0
            hold(
                session,
                1,
                "RIGHT",
                "B",
                *(("X",) if shoot else ()),
                *(("L",) if pump else ()),
                reason=f"{label}_sprint",
            )
    raise TimeoutError(f"{label}: missed Botwoon door: {session.state}")


def play_sn_botwoon_boss_bluesuit(session: ControllerSession) -> SuperMetroidState:
    """Botwoon (0xD95E -> 0xD7E4): refill Reserve + wall_x/config pick preserving bs == 4 and E >= 115 for E-Tank!"""
    from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

    label = "sn_act5a_botwoon"
    require_room(session, ROOM_BOTWOON, label)
    env = session.env
    _stand_if_low(session, label=label)
    if int(session.state.reserve_health) > 0:
        play_manual_reserve_refill(session, label=f"{label}_res")

    # Search wall_x x super_reserve x fire cadence; prioritize E >= 120 (safe Botwoon E-Tank!) then S (up to 3).
    cands = [
        _botwoon.BotwoonCleanConfig(
            wall_x=wx,
            super_reserve=sr,
            missile_reserve=10,
            fire_cd_missile=cdm,
            fire_cd_super=cds,
            ammo_max_speed=ams,
            harvest_until_dt=320,
        )
        for wx in (228, 234, 224, 232, 220)
        for sr in (3, 2, 1, 0)
        for cdm, cds, ams in ((6, 12, 5.0), (6, 14, 5.0), (5, 10, 5.5))
    ]
    snap = env.em.get_state()
    best_cfg: _botwoon.BotwoonCleanConfig | None = None
    best_key: tuple[int, int, int] = (-1, -1, -1)
    for cfg in cands:
        env.em.set_state(snap)
        env.data.update_ram()
        p = _LiveSession(env)
        res = _botwoon.play_botwoon_clean_fight(p, config=cfg)
        if res.outcome != "botwoon_cleared" or not res.boss_bit_set or not _has_suit_any(env):
            continue
        key = (1 if res.health >= 120 else 0, min(int(res.super_missiles), 3), int(res.health))
        if key > best_key:
            best_key = key
            best_cfg = cfg
        if key[0] == 1 and key[1] >= 3:
            break
    env.em.set_state(snap)
    env.data.update_ram()
    if best_cfg is None:
        raise RuntimeError(f"{label}: no Clean Botwoon config cleared from E={session.state.health}: {session.state}")
    out = _botwoon.play_botwoon_clean_fight_and_exit(session, config=best_cfg)
    _assert_suit_kept(session, f"{label}_exit")
    return out


def play_sn_botwoon_etank_to_halfie(session: ControllerSession) -> SuperMetroidState:
    """Botwoon E-Tank (0xD7E4 -> 0xD913): arm-pump east, fastest midair morph to E-Tank (1199/1199), maze -> Halfie (bs == 4)."""
    from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

    label = "sn_act5a_etank"
    require_room(session, ROOM_BOTWOON_ETANK, label)
    env = session.env
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 1. Arm-pump sprint east shooting Puyos to x=631 (saves ~182f vs plain walk!).
    for f in range(520):
        st = session.state
        if st.samus_x >= 631 and st.vertical_direction == 0:
            break
        shoot = (f % 10 == 0) and st.vertical_direction == 0
        pump = (not shoot) and (f % 2 == 0) and st.vertical_direction == 0
        hold(
            session,
            1,
            "RIGHT",
            "B",
            *(("X",) if shoot else ()),
            *(("L",) if pump else ()),
            reason=f"{label}_run_e",
        )

    # 2. Pick FASTEST midair morph (jh, wm) cleanly into r05 tunnel (y=88) and grab Botwoon E-Tank!
    snap_j = env.em.get_state()
    best_in: tuple[int, int, int] | None = None
    for jh in (36, 38, 40, 42, 44, 46, 48, 50):
        for wm in (6, 8, 9, 10, 11, 12, 13, 14):
            env.em.set_state(snap_j)
            env.data.update_ram()
            p = _LiveSession(env)
            hold(p, 2, "RIGHT", "B", reason="r2")
            hold(p, jh, "RIGHT", "B", "A", reason="j")
            hold(p, 1, "DOWN", "A", reason="m1")
            hold(p, 1, "A", reason="m2")
            hold(p, 1, "DOWN", "A", reason="m3")
            hold(p, wm, "A", reason="wm")
            for _ in range(95):
                hold(p, 1, "RIGHT", "B", reason="roll")
                if p.state.samus_x >= 720 and 78 <= p.state.samus_y <= 98 and _has_suit_any(env):
                    cand = (p.frame, jh, wm)
                    if best_in is None or cand < best_in:
                        best_in = cand
                    break
    env.em.set_state(snap_j)
    env.data.update_ram()
    if best_in is None:
        raise RuntimeError(f"{label}: failed to find midair morph into r05 tunnel: {session.state}")
    _, jh_in, wm_in = best_in
    hold(session, 2, "RIGHT", "B", reason=f"{label}_r2")
    hold(session, jh_in, "RIGHT", "B", "A", reason=f"{label}_j_in")
    hold(session, 1, "DOWN", "A", reason=f"{label}_m1")
    hold(session, 1, "A", reason=f"{label}_m2")
    hold(session, 1, "DOWN", "A", reason=f"{label}_m3")
    hold(session, wm_in, "A", reason=f"{label}_wm")
    cap = int(session.state.max_health) + 100
    for _ in range(220):
        if int(session.state.max_health) >= cap:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_roll_etank")
    else:
        raise TimeoutError(f"{label}: did not collect Botwoon E-Tank: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")
    _assert_suit_kept(session, f"{label}_post_etank")

    # 3. Traverse upper morph maze (r05 -> r03 -> r05 -> r03 -> r05) via slots c50, (optional c54), c67.
    def _climb_slot_to_r03(slot_x: int, target_x: int, tag: str) -> None:
        for _ in range(420):
            sx = int(session.state.samus_x)
            if slot_x - 2 <= sx <= slot_x + 2 and session.state.vertical_direction == 0:
                break
            b_al = ("B",) if abs(sx - slot_x) > 14 else ()
            hold(session, 1, "RIGHT" if sx < slot_x else "LEFT", *b_al, reason=f"{label}_{tag}_al")
        for k in range(32):
            st = session.state
            if not is_morph(st.pose) and st.pose not in CROUCH_POSES and st.pose not in (55, 56, 59, 60, 61, 62):
                break
            hold(session, 1, *(("UP",) if k % 2 == 0 else ()), reason=f"{label}_{tag}_unm")
        for _ in range(12):
            if session.state.pose in (1, 2):
                break
            hold(session, 1, reason=f"{label}_{tag}_st")
        snap = env.em.get_state()
        best: tuple[int, int] | None = None
        for jh in (2, 1, 3):
            for wm in (20, 18, 22, 16, 24, 14, 26):
                env.em.set_state(snap)
                env.data.update_ram()
                p = _LiveSession(env)
                hold(p, 1, "RIGHT", "B", reason="r")
                hold(p, jh, "RIGHT", "B", "A", reason="j")
                hold(p, 1, "DOWN", "A", reason="m1")
                hold(p, 1, "A", reason="m2")
                hold(p, 1, "DOWN", "A", reason="m3")
                hold(p, wm, "A", reason="wm")
                for _ in range(60):
                    hold(p, 1, "RIGHT", "B", reason="roll")
                    if p.state.samus_x >= slot_x + 24 and p.state.samus_y <= 64 and _has_suit_any(env):
                        best = (jh, wm)
                        break
                if best is not None:
                    break
            if best is not None:
                break
        env.em.set_state(snap)
        env.data.update_ram()
        if best is None:
            raise RuntimeError(f"{label}_{tag}: failed to climb slot x={slot_x}: {session.state}")
        jh_w, wm_w = best
        hold(session, 1, "RIGHT", "B", reason=f"{label}_{tag}_r")
        hold(session, jh_w, "RIGHT", "B", "A", reason=f"{label}_{tag}_j")
        hold(session, 1, "DOWN", "A", reason=f"{label}_{tag}_m1")
        hold(session, 1, "A", reason=f"{label}_{tag}_m2")
        hold(session, 1, "DOWN", "A", reason=f"{label}_{tag}_m3")
        hold(session, wm_w, "A", reason=f"{label}_{tag}_wm")
        last_x, stall = -1, 0
        for _ in range(720):
            st_r = session.state
            sx = int(st_r.samus_x)
            if sx >= target_x:
                break
            stall = stall + 1 if (sx == last_x and st_r.vertical_direction == 0) else 0
            last_x = sx
            if stall >= 35:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_{tag}_roll")

    _climb_slot_to_r03(808, 1078, "c50")
    if int(session.state.samus_x) < 920 and int(session.state.samus_y) > 72:
        _climb_slot_to_r03(872, 1078, "c54")
    _climb_slot_to_r03(1080, 1340, "c67")
    _assert_suit_kept(session, f"{label}_post_maze")

    # 4. Unmorph in east chamber, hop over c96..99 sand pit, enter Halfie Climb (0xD913)!
    for k in range(32):
        st = session.state
        if not is_morph(st.pose) and st.pose not in CROUCH_POSES and st.pose not in (55, 56, 59, 60, 61, 62):
            break
        hold(session, 1, *(("UP",) if k % 2 == 0 else ()), reason=f"{label}_unm_e")
    for f in range(620):
        st = session.state
        if int(st.room_id) == ROOM_HALFIE_CLIMB or st.door_transition:
            out = wait_ordinary_room(session, ROOM_HALFIE_CLIMB, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        if 1500 <= st.samus_x <= 1555 and st.vertical_direction == 0:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_sand_r")
            hold(session, 30, "RIGHT", "B", "A", reason=f"{label}_sand_j")
            continue
        shoot = (f % 8 == 0) and st.vertical_direction == 0
        pump = ("L",) if (f % 2 == 0 and not shoot and st.samus_x < 1720) else ()
        hold(session, 1, "RIGHT", "B", *pump, *(("X",) if shoot else ()), reason=f"{label}_to_halfie")
    raise TimeoutError(f"{label}: missed Halfie Climb door: {session.state}")


# ---------------------------------------------------------------------------
# Segment 5B (Suitless Maridia 15 E/s, bs=4 -> Colosseum Spike Suit -> fs=1 -> bs=4):
#   Halfie Climb -> Colosseum (Spike Suit -> Permanent Flash Suit + Recharge) ->
#   Precious -> Draygon Boss #2 (Cycle-1 BL Electrocution + Blue Suit) ->
#   Space Jump -> Draygon Exit Turret GJ -> Precious Exit Blue Suit Spark -> 0xD72A
# ---------------------------------------------------------------------------

_GRAPPLE_ATTACHED_FNS = (0xC77E, 0xC79D, 0xC814, 0xC832, 0xCB8B)
_MORPH_SETTLED_POSES = (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41, 0x79, 0x7A, 0x7B)


def _dry_wj_right_no_b(
    session: ControllerSession,
    target_y: int,
    wall_x_min: int,
    *,
    label: str,
    max_frames: int = 260,
    stop_x_min: int | None = None,
) -> bool:
    """Dry single-wall-jump up a right-hand wall preserving Blue Suit ($0B3F == 4).

    Never presses ``B`` on ground or near the top ledge/floor; only uses mid-air ``B``
    while spinning well between floor and ledge for fast wall-jump speed.
    """
    spin_poses = (0x19, 0x1A, 0x83, 0x84)
    prev_x = -1
    wt = 0
    for _ in range(max_frames):
        s = session.state
        if s.samus_y <= target_y and (stop_x_min is None or s.samus_x >= stop_x_min):
            return True
        if s.vertical_direction == 0 and s.samus_y != 426:
            if stop_x_min is not None and s.samus_y <= target_y + 8:
                return True
            if int(s.facing) != 8:
                # Never turn around on ground (clears Blue Suit $0B3F!); jump first, turn mid-air!
                hold(session, 2, "A", reason=f"{label}_tfj")
                hold(session, 2, "RIGHT", "A", reason=f"{label}_tfr")
                wt = 0
                prev_x = -1
                continue
            if s.samus_x >= wall_x_min - 6:
                hold(session, 4, "A", reason=f"{label}_bkj")
                hold(session, 10, "LEFT", reason=f"{label}_bk")
                hold(session, 2, "RIGHT", reason=f"{label}_bkf")
                wt = 0
                prev_x = -1
                continue
            # Hold 1f RIGHT immediately on landing (never idle on ground & never hold A into landing -> keeps bs=4!)
            hold(session, 1, "RIGHT", reason=f"{label}_r")
            hold(session, 2, "RIGHT", "A", reason=f"{label}_j0")
            for _ in range(20):
                st2 = session.state
                if st2.vertical_direction != 1:
                    break
                b = ("B",) if (target_y + 24 < st2.samus_y < 380 and st2.pose in spin_poses) else ()
                hold(session, 1, "RIGHT", *b, "A", reason=f"{label}_j1")
            wt = 0
            prev_x = -1
            continue
        if s.pose not in spin_poses:
            if int(s.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_fcr")
            else:
                hold(session, 1, reason=f"{label}_dr")
            wt = 0
            prev_x = -1
            continue
        wt = wt + 1 if (s.samus_x == prev_x and s.samus_x >= wall_x_min) else 0
        prev_x = s.samus_x
        if s.pose == 83 or wt >= 2:
            hold(session, 2, "LEFT", reason=f"{label}_lat")
            hold(session, 2, "LEFT", "A", reason=f"{label}_kick")
            for _ in range(14):
                st2 = session.state
                if st2.vertical_direction == 0:
                    break
                b = ("B",) if (target_y + 24 < st2.samus_y < 380 and st2.pose in spin_poses) else ()
                hold(session, 1, "RIGHT", *b, "A", reason=f"{label}_ret")
            wt = 0
            prev_x = -1
        else:
            b = ("B",) if (target_y + 24 < s.samus_y < 380) else ()
            hold(
                session,
                1,
                "RIGHT",
                *b,
                *(("A",) if s.vertical_direction == 1 else ()),
                reason=f"{label}_st",
            )
    return False


def _dry_wj_right(
    session: ControllerSession,
    target_y: int,
    wall_x_min: int,
    *,
    label: str,
    max_frames: int = 260,
    stop_x_min: int | None = None,
) -> bool:
    """Dry single-wall-jump up a right-hand wall preserving Flash Suit ($0A68 == 1)."""
    prev_x = -1
    wt = 0
    for _ in range(max_frames):
        s = session.state
        if s.samus_y <= target_y and (stop_x_min is None or s.samus_x >= stop_x_min):
            return True
        if s.vertical_direction == 0 and s.samus_y != 426:
            if stop_x_min is not None and s.samus_y <= target_y + 8:
                return True
            hold(session, 4, "RIGHT", "B", reason=f"{label}_r")
            hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_j")
            wt = 0
            prev_x = -1
            continue
        wt = wt + 1 if (s.samus_x == prev_x and s.samus_x >= wall_x_min) else 0
        prev_x = s.samus_x
        if s.pose == 83 or wt >= 2:
            hold(session, 2, "LEFT", reason=f"{label}_lat")
            hold(session, 2, "LEFT", "A", reason=f"{label}_kick")
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_ret")
            wt = 0
            prev_x = -1
        else:
            hold(
                session,
                1,
                "RIGHT",
                "B",
                *(("A",) if s.vertical_direction == 1 else ()),
                reason=f"{label}_st",
            )
    return False


def _grapple_jump_crouch_hops(
    session: ControllerSession,
    *,
    target_y_max: int,
    max_hops: int = 12,
    hop_chord: tuple[str, ...] = ("A",),
    hop_hold: int = 8,
    cancel_grapple: bool = True,
    label: str = "sn_gj_hops",
) -> int:
    """Chain Grapple Jump ($0A58 == 0x946E) morph -> unmorph-to-crouch -> jump hops."""
    env = session.env
    hops = 0
    for _ in range(max_hops):
        if read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E or session.state.samus_y <= target_y_max:
            break
        hold(session, 1, "DOWN", reason=f"{label}_m1")
        hold(session, 1, reason=f"{label}_m2")
        for _ in range(20):
            if (
                session.state.pose in _MORPH_SETTLED_POSES
                or read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E
            ):
                break
            hold(session, 1, "DOWN", reason=f"{label}_m3")
        if read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E:
            break
        hold(session, 1, "UP", reason=f"{label}_u1")
        if session.state.pose not in (0x27, 0x28):
            hold(session, 1, reason=f"{label}_u2")
        for _ in range(12):
            if (
                session.state.pose in (0x27, 0x28)
                or read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E
            ):
                break
            hold(session, 1, "UP", reason=f"{label}_u3")
        for _ in range(16):
            if (
                session.state.pose in (0x27, 0x28)
                or read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E
            ):
                break
            hold(session, 1, reason=f"{label}_uw")
        if read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E:
            break
        for _ in range(hop_hold):
            if (
                read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E
                or session.state.samus_y <= target_y_max
            ):
                break
            hold(session, 1, *hop_chord, reason=f"{label}_hop")
        hops += 1
    if cancel_grapple and read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) == 0x946E:
        hold(session, 1, "X", reason=f"{label}_cancel")
    return hops


def _clear_draygon_turrets_fs_safe(session: ControllerSession, *, label: str) -> None:
    """Clear Draygon BL, TR, BR turrets preserving Flash Suit ($0A68 == 1); prefers Missiles (0 Supers!) during free intro."""
    env = session.env
    for _ in range(180):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y >= 440:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_drop")
    use_m = int(session.state.super_missiles) < 13 and int(session.state.missiles) >= 15
    _select_item(session, 1 if use_m else 2, label=f"{label}_sel_w")
    proj_mask = 0x0100 if use_m else 0x0200
    shot_cd = 12 if use_m else 28
    targets = (("BL", 190, False), ("TR", 285, True), ("BR", 380, True))
    last_shot = -99
    aim_ok = 0
    for name, tx, face_r in targets:
        for _ in range(420):
            ram = env.get_ram()
            if not turrets_intact(ram)[name]:
                break
            st = session.state
            if st.health <= 0 and st.reserve_health <= 0:
                return
            in_flight = any((_dray_u16(ram, 0x0C18 + 2 * j) & 0x0F00) == proj_mask for j in range(5))
            if (not use_m and in_flight) or (session.frame - last_shot) < shot_cd:
                aim_ok = 0
                if _dray_turret_shot_near(ram, st.samus_x, st.samus_y, dist=48):
                    d = "LEFT" if st.samus_x > 240 else "RIGHT"
                    hold(session, 1, d, "B", reason=f"{label}_dodge_{name}")
                else:
                    hold(session, 1, reason=f"{label}_wait_{name}")
                continue
            if abs(st.samus_x - tx) > 6:
                aim_ok = 0
                d = "RIGHT" if st.samus_x < tx else "LEFT"
                hold(
                    session,
                    1,
                    d,
                    *(("B",) if abs(st.samus_x - tx) > 20 else ()),
                    reason=f"{label}_move_{name}",
                )
                continue
            if int(st.velocity_x) != 0:
                aim_ok = 0
                hold(session, 1, "R", reason=f"{label}_brake_{name}")
                continue
            if (int(st.facing) == 8) != face_r:
                aim_ok = 0
                hold(session, 1, "RIGHT" if face_r else "LEFT", reason=f"{label}_face_{name}")
                continue
            want_pose = 0x05 if face_r else 0x06
            if int(st.pose) != want_pose or aim_ok < 2:
                aim_ok = (aim_ok + 1) if int(st.pose) == want_pose else 0
                hold(session, 1, "R", reason=f"{label}_aim_{name}")
                continue
            if _dray_u16(ram, 0x0CCC) == 0:
                last_shot = session.frame
                aim_ok = 0
                hold(session, 1, "R", "X", reason=f"{label}_shoot_{name}")
            else:
                hold(session, 1, "R", reason=f"{label}_cd_{name}")


def play_sn_halfie_climb_suitless(session: ControllerSession) -> SuperMetroidState:
    """Halfie Climb (0xD913 -> 0xD72A): optional S>=2 top-off on e3, freeze e3 -> c12 GJ -> dry spin WJ (bs == 4 / fs == 1)."""
    label = "sn_act5_halfie_climb"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    bs_mode = _has_blue_suit(env)

    # 0. Guarantee S >= 2 for Colosseum -> Precious green door (1S) + Gadora eye (1S) by killing e3 (0xD8FF: 23.5% S)
    #    on the flat underwater floor right next to the 0xD7E4 door (B ok underwater -> preserves bs == 4!).
    for cyc in range(18):
        if int(session.state.super_missiles) >= 2 or int(session.state.health) < 620:
            break
        for _ in range(45):
            if session.state.samus_x >= 72:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_sf_app_{cyc}")
        e3_pos = (144, 579)
        for f in range(40):
            e3 = next((e for e in list_enemies(session) if e.slot == 3 and e.hp > 0), None)
            if e3 is None:
                break
            e3_pos = (e3.x, e3.y)
            if int(session.state.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_sf_fr_{cyc}")
            else:
                hold(session, 1, "R", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sf_k_{cyc}")
        hold(session, 10, reason=f"{label}_sf_sp_{cyc}")
        s_pre = int(session.state.super_missiles)
        for f in range(95):
            st_f = session.state
            if int(st_f.super_missiles) > s_pre or st_f.samus_x >= e3_pos[0] + 10:
                break
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_sf_sc_{cyc}")
        # Exit LEFT into 0xD7E4 and re-enter 0xD913 so e3 respawns fresh (needed both to farm again & for freeze-e3!).
        for f in range(160):
            st_f = session.state
            if int(st_f.room_id) == ROOM_BOTWOON_ETANK or st_f.door_transition:
                wait_ordinary_room(session, ROOM_BOTWOON_ETANK, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_sf_out_{cyc}")
                break
            shoot = st_f.samus_x <= 72 and (f % 6 == 0)
            hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_sf_l_{cyc}")
        for f in range(120):
            st_f = session.state
            if int(st_f.room_id) == ROOM_HALFIE_CLIMB or st_f.door_transition:
                wait_ordinary_room(session, ROOM_HALFIE_CLIMB, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_sf_in_{cyc}")
                break
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_sf_r_{cyc}")

    # 1. Freeze e3 (0xD8FF at (144, 579)), climb onto frozen e3, clear e4 overhead (100% underwater -> B ok!).
    for _ in range(40):
        if session.state.samus_x >= 60:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_r0")
    hold(session, 1, "R", reason=f"{label}_a3")
    hold(session, 2, "R", "X", reason=f"{label}_s3")
    hold(session, 16, reason=f"{label}_w3")
    e3x = read_wram_u16(env, 0x0F7A + 3 * 0x40)
    e3y = read_wram_u16(env, 0x0F7E + 3 * 0x40)
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_HALFIE_CLIMB,
            guide=((session.state.samus_x, session.state.samus_y), (e3x - 20, 515), (e3x, e3y - 33)),
            chords=("-", "L", "R", "L+B", "R+B", "L+B+A", "R+B+A", "L+A", "R+A"),
            goal="region",
            goal_x=(e3x - 10, e3x + 10),
            goal_y=(e3y - 38, e3y - 28),
            goal_grounded=True,
            chunk=4,
            width=90,
            per_cell=14,
            tube=100.0,
            max_frames=120,
            max_damage=40,
        ),
        label=f"{label}_on_e3",
        keep_flash_suit=not bs_mode,
        keep_blue_suit=bs_mode,
    )
    for f in range(45):
        if read_wram_u16(env, 0x0F8C + 4 * 0x40) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 5 == 1 else ()), reason=f"{label}_ke4")

    # 2. Grounded R+X Grapple on c12 E-wall -> pump to bounce #2 -> phase-proof pk rollout pick into $0A58 == 0x946E
    #    -> pure GJ crouch-hops straight up to y <= 125 (above Colosseum ledge y=139!), cancel, drift RIGHT (NO B!).
    from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

    _select_item(session, 4, label=f"{label}_sel_g")
    hold(session, 2, "RIGHT", reason=f"{label}_fr")
    for _ in range(15):
        if session.state.pose == 0x05:
            break
        hold(session, 1, "R", reason=f"{label}_ar")
    bounced = 0
    prev_d30 = 0
    for f in range(180):
        d30 = read_wram_u16(env, 0x0D30)
        d26 = read_wram_u16(env, 0x0D26)
        if d26 >= 0x8000:
            d26 -= 0x10000
        clen = read_wram_u16(env, 0x0CFE)
        gfn = read_wram_u16(env, _ADDR_GRAPPLE_FN)
        if f < 22 and gfn != 0xC79D:
            b: tuple[str, ...] = ("R", "X")
        elif bounced == 0:
            b = ("X", "UP", "RIGHT") if clen > 32 else ("X", "RIGHT")
        else:
            h = "LEFT" if d26 >= 0 else "RIGHT"
            v = ("UP",) if clen > 26 else (("DOWN",) if clen < 14 else ())
            a = ("A",) if d30 >= 14 else ()
            b = ("X", h) + v + a
        hold(session, 1, *b, reason=f"{label}_pump")
        cur_d30 = read_wram_u16(env, 0x0D30)
        if cur_d30 > 0 and prev_d30 == 0:
            bounced += 1
            if bounced == 2:
                break
        prev_d30 = cur_d30
    if bounced < 2:
        raise RuntimeError(f"{label}: failed to reach 2 bounces on c12: {session.state}")
    snap_b2 = env.em.get_state()
    best_cfg: tuple[int, tuple[str, ...]] | None = None
    for hop_ch in (("LEFT", "A"), ("RIGHT", "A"), ("A",)):
        for pk in range(2, 42, 2):
            env.em.set_state(snap_b2)
            env.data.update_ram()
            p = _LiveSession(env)
            for _ in range(pk):
                d30 = read_wram_u16(env, 0x0D30)
                d26 = read_wram_u16(env, 0x0D26)
                if d26 >= 0x8000:
                    d26 -= 0x10000
                hold(p, 1, "X", "LEFT" if d26 >= 0 else "RIGHT", "DOWN", *(("A",) if d30 >= 14 else ()), reason="pk")
            hold(p, 2, reason="rel")
            if read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E:
                continue
            _grapple_jump_crouch_hops(
                p, target_y_max=118, max_hops=12, hop_chord=hop_ch, hop_hold=8, cancel_grapple=True, label="gj"
            )
            for _ in range(90):
                hold(p, 1, "RIGHT", reason="dr")
                if p.state.samus_y > 165:
                    break
                if p.state.vertical_direction == 0 and p.state.samus_y <= 146 and p.state.samus_x >= 170:
                    break
            if p.state.vertical_direction == 0 and p.state.samus_y <= 146 and p.state.samus_x >= 170 and _has_suit_any(env):
                best_cfg = (pk, hop_ch)
                break
        if best_cfg is not None:
            break
    env.em.set_state(snap_b2)
    env.data.update_ram()
    if best_cfg is None:
        raise RuntimeError(f"{label}: no c12 GJ release climbed to Colosseum ledge: {session.state}")
    best_pk, best_hop_ch = best_cfg
    for _ in range(best_pk):
        d30 = read_wram_u16(env, 0x0D30)
        d26 = read_wram_u16(env, 0x0D26)
        if d26 >= 0x8000:
            d26 -= 0x10000
        hold(session, 1, "X", "LEFT" if d26 >= 0 else "RIGHT", "DOWN", *(("A",) if d30 >= 14 else ()), reason=f"{label}_b2p")
    hold(session, 2, reason=f"{label}_rel")
    _grapple_jump_crouch_hops(
        session,
        target_y_max=118,
        max_hops=12,
        hop_chord=best_hop_ch,
        hop_hold=8,
        cancel_grapple=True,
        label=f"{label}_gj_climb",
    )
    for _ in range(90):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 146 and session.state.samus_x >= 170:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_ledge")
    _ensure_beam(session, label=f"{label}_beam")
    b_dry = () if bs_mode else ("B",)
    for f in range(240):
        s = session.state
        if int(s.room_id) == ROOM_COLOSSEUM or s.door_transition:
            out = wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=_DOOR_SETTLE, label=label)
            _assert_suit_kept(session, f"{label}_exit")
            return out
        hold(session, 1, "RIGHT", *b_dry, *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed Colosseum door: {session.state}")


def play_sn_colosseum_pre_draygon(session: ControllerSession) -> SuperMetroidState:
    """Colosseum (0xD72A -> 0xD81A -> 0xD9D4 [1199/1199] -> 0xD81A -> 0xD72A -> 0xD78F):
    Converts Blue Suit ($0B3F == 4) to permanent Flash Suit ($0A68 == 1) on r15 c73..74 spikes, then full Recharge -> Precious!
    """
    label = "sn_act5_colosseum_pre_draygon"
    require_room(session, ROOM_COLOSSEUM, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env
    bs_mode = _has_blue_suit(env)

    if bs_mode:
        # 1a. West crossing c0 -> g12 -> g26 -> c34 -> top34 -> g43 -> g54 -> c63 (ZERO B on ground -> keeps bs=4!).
        def _bs_latch_rrx(tag: str, start_y: int = 256, *, max_x: int | None = None, max_f: int = 125) -> None:
            ff = 0
            for _ in range(max_f):
                s = session.state
                rb = ("RIGHT",) if (max_x is None or s.samus_x < max_x) else ()
                if s.samus_y >= start_y:
                    hold(session, 1, *rb, "R", *(("X",) if ff % 10 != 9 else ()), reason=f"{label}_l_{tag}")
                    ff += 1
                else:
                    hold(session, 1, *rb, reason=f"{label}_f_{tag}")
                if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                    return
            raise TimeoutError(f"{label}: failed to latch {tag}: {session.state}")

        def _bs_swing(tag: str, target_x: int, *, clen_lo: int = 46, clen_hi: int = 54, jmp_f: int = 22) -> None:
            for f in range(100):
                clen = read_wram_u16(env, 0x0CFE)
                v = ("DOWN",) if clen < clen_lo else (("UP",) if clen > clen_hi else ())
                hold(session, 1, "RIGHT", "X", *v, reason=f"{label}_sw_{tag}")
                if session.state.samus_x >= target_x and f >= 8:
                    break
            if jmp_f > 0:
                hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_gj1_{tag}")
                hold(session, jmp_f, "RIGHT", "B", "A", reason=f"{label}_gj2_{tag}")

        from super_metroid.routes.super_norfair_rbo.runner import _LiveSession

        def _bs_swing_and_climb(
            tag: str,
            tx_list: Sequence[int],
            clens: Sequence[tuple[int, int]],
            wj_y: int,
            wall_x: int,
            gx_lo: int,
            gx_hi: int,
            gy_max: int,
            aim_x: int,
        ) -> None:
            snap = env.em.get_state()
            best: tuple[int, int, int, int] | None = None  # (health, tx, clo, chi)
            for clo, chi in clens:
                for tx in tx_list:
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = _LiveSession(env)
                    for f in range(100):
                        clen = read_wram_u16(env, 0x0CFE)
                        v = ("DOWN",) if clen < clo else (("UP",) if clen > chi else ())
                        hold(p, 1, "RIGHT", "X", *v, reason="sw")
                        if p.state.samus_x >= tx and f >= 8:
                            break
                    _dry_wj_right_no_b(p, wj_y, wall_x, label="wj", max_frames=220)
                    for _ in range(55):
                        sp = p.state
                        if sp.vertical_direction == 0 and gx_lo <= sp.samus_x <= gx_hi and sp.samus_y <= gy_max:
                            break
                        dp = ("RIGHT",) if sp.samus_x < aim_x else (("LEFT",) if sp.vertical_direction != 0 else ())
                        hold(p, 1, *dp, reason="top")
                    sp = p.state
                    if (
                        sp.vertical_direction == 0
                        and gx_lo <= sp.samus_x <= gx_hi
                        and sp.samus_y <= gy_max
                        and _has_blue_suit(env)
                        and sp.health > 0
                    ):
                        if best is None or sp.health > best[0]:
                            best = (int(sp.health), tx, clo, chi)
            env.em.set_state(snap)
            env.data.update_ram()
            if best is None:
                raise RuntimeError(f"{label}: no Blue-Suit climb succeeded for {tag}: {session.state}")
            _, tx_w, clo_w, chi_w = best
            _bs_swing(tag, target_x=tx_w, clen_lo=clo_w, clen_hi=chi_w, jmp_f=0)
            _dry_wj_right_no_b(session, wj_y, wall_x, label=f"{label}_{tag}_wj", max_frames=220)
            for _ in range(55):
                s = session.state
                if s.vertical_direction == 0 and gx_lo <= s.samus_x <= gx_hi and s.samus_y <= gy_max:
                    break
                d_top = ("RIGHT",) if s.samus_x < aim_x else (("LEFT",) if s.vertical_direction != 0 else ())
                hold(session, 1, *d_top, reason=f"{label}_{tag}_top")

        _select_item(session, 4, label=f"{label}_sel_g0")
        _bs_latch_rrx("g12", start_y=256)
        _bs_swing("g12", target_x=255, jmp_f=22)
        _bs_latch_rrx("g26", start_y=260)
        _bs_swing_and_climb(
            "c34",
            (430, 442, 455, 468, 482),
            ((56, 66), (46, 54)),
            140,
            526,
            540,
            564,
            146,
            552,
        )
        _stand_if_low(session, label=f"{label}_st34_bs")

        # 1b. top34 (550, 139) -> g43 -> g54 -> c63 (1024, 107) keeping bs=4!
        _bs_latch_rrx("g43", start_y=330, max_x=650)
        _bs_swing("g43", target_x=752, jmp_f=22)
        _bs_latch_rrx("g54", start_y=260)
        _bs_swing_and_climb(
            "c63",
            (880, 892, 905, 918, 930),
            ((56, 66), (46, 54)),
            118,
            990,
            1008,
            1056,
            114,
            1022,
        )
        _ensure_beam(session, label=f"{label}_bm63_bs")
        _stand_if_low(session, label=f"{label}_st63_bs")
        if not _has_blue_suit(env):
            raise RuntimeError(f"{label}: lost Blue Suit reaching c63: bs={read_wram_u8(env, 0x0B3F)}")

        # 1c. Recharge-FIRST with Blue Suit ($0B3F == 4) intact (+57..100 HP margin!):
        #     c63 -> g73 -> g83 -> g93 -> ld93 -> walk96 -> g102 -> open r06 c110 (1 Super) -> 0xD81A -> 0xD9D4 (1199/1199, bs=4!)
        if int(session.state.reserve_health) > 0 and int(session.state.health) < 240:
            play_manual_reserve_refill(session, label=f"{label}_pre_rchg_res")
        _select_item(session, 4, label=f"{label}_sel_g1")
        for _ in range(95):
            s = session.state
            if s.samus_y >= 268:
                break
            hold(session, 1, *(("RIGHT",) if s.samus_x < 1116 else ()), reason=f"{label}_bs_d73")
        for f in range(40):
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
            hold(session, 1, "RIGHT", *(("X",) if f % 10 != 9 else ()), reason=f"{label}_bs_g73")
        for _ in range(85):
            clen = read_wram_u16(env, 0x0CFE)
            s = session.state
            v73 = ("UP",) if (clen > 44 and s.samus_y > 270) else (("DOWN",) if clen < 40 else ())
            hold(session, 1, "RIGHT", "X", *v73, reason=f"{label}_bs_sw73")
            if s.samus_x >= 1225 and s.samus_y <= 290:
                break
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_bs_gj73_1")
        hold(session, 4, "RIGHT", "B", "A", reason=f"{label}_bs_gj73_2")
        for f in range(25):
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
            hold(session, 1, "RIGHT", *(("X",) if f % 10 != 9 else ()), reason=f"{label}_bs_g83")
        for f in range(95):
            clen = read_wram_u16(env, 0x0CFE)
            v83 = ("DOWN",) if clen < 44 else (("UP",) if clen > 52 else ())
            hold(session, 1, "RIGHT", "X", *v83, reason=f"{label}_bs_sw83")
            if session.state.samus_x >= 1405 and session.state.samus_y <= 278 and f >= 16:
                break
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_bs_gj83_1")
        for _ in range(36):
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_bs_gj83_2")
            if session.state.samus_y <= 176:
                break
        for f in range(25):
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
            hold(session, 1, "RIGHT", *(("X",) if f % 10 != 9 else ()), reason=f"{label}_bs_g93")
        bounced = 0
        prev_d30 = 0
        for _ in range(130):
            d30 = read_wram_u16(env, 0x0D30)
            d26 = read_wram_u16(env, 0x0D26)
            if d26 >= 0x8000:
                d26 -= 0x10000
            clen = read_wram_u16(env, 0x0CFE)
            if session.state.samus_x >= 1450 and session.state.samus_y <= 130 and d26 > 0:
                break
            h = "RIGHT" if bounced == 0 else ("LEFT" if d26 >= 0 else "RIGHT")
            v93 = ("UP",) if clen > 48 else (("DOWN",) if clen < 36 else ())
            a = ("A",) if d30 >= 14 else ()
            hold(session, 1, "X", h, *v93, *a, reason=f"{label}_bs_p93")
            cur_d30 = read_wram_u16(env, 0x0D30)
            if cur_d30 > 0 and prev_d30 == 0:
                bounced += 1
            prev_d30 = cur_d30
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_bs_gj93_1")
        hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_bs_gj93_2")
        for _ in range(40):
            if session.state.vertical_direction == 0 and session.state.samus_x >= 1480:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_bs_ld93")
        for _ in range(60):
            if session.state.samus_x >= 1544:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_bs_w96")
        for _ in range(30):
            if session.state.vertical_direction == 0 and session.state.samus_y >= 134:
                break
            hold(session, 1, reason=f"{label}_bs_d96")
        for _ in range(25):
            if session.state.samus_x >= 1558:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_bs_a97")
        hold(session, 2, reason=f"{label}_bs_s97")
        for _ in range(15):
            if session.state.pose == 0x05:
                break
            hold(session, 1, "R", reason=f"{label}_bs_ar102")
        for _ in range(20):
            hold(session, 1, "R", "X", reason=f"{label}_bs_g102")
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
        for _ in range(75):
            clen = read_wram_u16(env, 0x0CFE)
            hold(session, 1, "RIGHT", "X", *(("DOWN",) if clen < 80 else ()), reason=f"{label}_bs_sw102")
            if session.state.samus_x >= 1700 and clen >= 72:
                break
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_bs_gj102_1")
        hold(session, 20, "RIGHT", "B", "A", reason=f"{label}_bs_gj102_2")
        for _ in range(45):
            if session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_bs_ld_dr")
        # Open Green door r06 c110 (1 Super) and walk into 0xD81A -> 0xD9D4 Recharge (NO B on ground -> keeps bs=4!)
        if read_room_tile_type(env, 6, 110) != 0 and _required_door_weapon(env, 6, 110) == 2:
            _select_item(session, 2, label=f"{label}_bs_sel_s")
            for f in range(80):
                if read_room_tile_type(env, 6, 110) == 0 or _required_door_weapon(env, 6, 110) == 0:
                    break
                hold(session, 1, *(("X",) if f % 36 == 0 else ()), reason=f"{label}_bs_s_dr")
        _ensure_beam(session, label=f"{label}_bs_bm_dr")
        for f in range(120):
            if int(session.state.room_id) == ROOM_RECHARGE_PASSAGE or session.state.door_transition:
                wait_ordinary_room(session, ROOM_RECHARGE_PASSAGE, settle_frames=_DOOR_SETTLE, label=f"{label}_bs_pass")
                break
            hold(session, 1, "RIGHT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_bs_walk_p")
        else:
            raise TimeoutError(f"{label}: missed Recharge Passage door (bs): {session.state}")
        for f in range(260):
            if int(session.state.room_id) == ROOM_MARIDIA_RECHARGE or session.state.door_transition:
                wait_ordinary_room(session, ROOM_MARIDIA_RECHARGE, settle_frames=_DOOR_SETTLE, label=f"{label}_bs_st")
                break
            s = session.state
            if 46 <= s.samus_x <= 66 and s.vertical_direction == 0:
                hold(session, 36, "RIGHT", "A", reason=f"{label}_bs_jp1")
            elif s.samus_y > 155 and s.vertical_direction == 0:
                hold(session, 24, "RIGHT", "A", reason=f"{label}_bs_cp1")
            else:
                hold(session, 1, "RIGHT", *(("X",) if (s.samus_x >= 160 and f % 6 == 0) else ()), reason=f"{label}_bs_tost")
        else:
            raise TimeoutError(f"{label}: missed Recharge room (bs): {session.state}")
        for _ in range(420):
            if session.state.health >= session.state.max_health:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_bs_heal")
        if session.state.health < session.state.max_health or not _has_blue_suit(env):
            raise RuntimeError(f"{label}: bs Recharge failed: E={session.state.health} bs={read_wram_u8(env, 0x0B3F)}")
        start_sx = session.state.samus_x
        for _ in range(180):
            if session.state.samus_x < start_sx - 2:
                break
            hold(session, 1, "LEFT", reason=f"{label}_bs_lv")
        for f in range(240):
            if int(session.state.room_id) == ROOM_RECHARGE_PASSAGE or session.state.door_transition:
                wait_ordinary_room(session, ROOM_RECHARGE_PASSAGE, settle_frames=_DOOR_SETTLE, label=f"{label}_bs_bp")
                break
            s = session.state
            if s.samus_x <= 104 and s.vertical_direction == 0 and s.samus_y > 150:
                hold(session, 24, "LEFT", "A", reason=f"{label}_bs_hst")
            else:
                hold(session, 1, "LEFT", *(("X",) if (s.samus_x <= 80 and f % 6 == 0) else ()), reason=f"{label}_bs_top")
        for f in range(260):
            if int(session.state.room_id) == ROOM_COLOSSEUM or session.state.door_transition:
                wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=_DOOR_SETTLE, label=f"{label}_bs_bc")
                break
            s = session.state
            if 195 <= s.samus_x <= 220 and s.vertical_direction == 0:
                hold(session, 36, "LEFT", "A", reason=f"{label}_bs_jp2")
            elif s.samus_y > 155 and s.vertical_direction == 0:
                hold(session, 24, "LEFT", "A", reason=f"{label}_bs_cp2")
            else:
                hold(session, 1, "LEFT", *(("X",) if (s.samus_x <= 95 and f % 6 == 0) else ()), reason=f"{label}_bs_toc")

        # 1d. Full-HP (~1112/1199, bs=4) swing LEFT on g102 -> r08 c93..95 (1524, 107) -> mirrored r14 c83..84 Spike Suit -> fs=1!
        _select_item(session, 4, label=f"{label}_sel_gl")
        for _ in range(30):
            if session.state.samus_x <= 1732:
                break
            hold(session, 1, "LEFT", reason=f"{label}_wl102")
        hold(session, 1, "LEFT", "A", reason=f"{label}_jl102")
        for f in range(35):
            s = session.state
            if s.samus_x <= 1715:
                hold(session, 1, "LEFT", "R", *(("X",) if f % 10 != 9 else ()), reason=f"{label}_g102l")
            else:
                hold(session, 1, "LEFT", "A", reason=f"{label}_jal102")
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
        for f in range(85):
            cl = read_wram_u16(env, 0x0CFE)
            v = ("UP",) if cl > 64 else (("DOWN",) if cl < 52 else ())
            hold(session, 1, "LEFT", "X", *v, reason=f"{label}_sw102l")
            if session.state.samus_x <= 1595 and f >= 10:
                break
        hold(session, 2, "LEFT", "B", "A", "X", reason=f"{label}_gj102l_1")
        hold(session, 14, "LEFT", "B", "A", reason=f"{label}_gj102l_2")
        for _ in range(55):
            if session.state.vertical_direction == 0 and session.state.samus_y <= 114:
                break
            hold(session, 1, "LEFT", reason=f"{label}_ld93l")
        _ensure_beam(session, label=f"{label}_bm93l")
        _stand_if_low(session, label=f"{label}_st93l")
        for _ in range(25):
            s = session.state
            if 1516 <= s.samus_x <= 1528 and s.vertical_direction == 0 and s.velocity_x == 0:
                break
            if s.samus_x > 1528:
                hold(session, 1, "LEFT", reason=f"{label}_al93_l")
            else:
                hold(session, 1, reason=f"{label}_al93_w")
        hold(session, 2, "DOWN", reason=f"{label}_ss_store")
        for _ in range(14):
            if session.state.pose in (1, 2):
                break
            hold(session, 1, "UP", reason=f"{label}_ss_stand")
        if read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) < 120:
            raise RuntimeError(f"{label}: failed to store Blue-Suit spark on r08 c93: tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)}")
        for _ in range(40):
            if read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) <= 156:
                break
            hold(session, 1, reason=f"{label}_ss_sync")
        for _ in range(30):
            if session.state.samus_x <= 1496:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_ss_run1")
        hold(session, 8, "LEFT", "B", "A", reason=f"{label}_ss_jmp")
        for _ in range(60):
            if session.state.samus_x <= 1372:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_ss_air")
        hold(session, 1, "LEFT", "B", "X", reason=f"{label}_ss_unspin")
        for k in range(20):
            if is_morph(session.state.pose):
                break
            hold(session, 1, *(("DOWN",) if k % 2 == 0 else ()), reason=f"{label}_ss_morph")
        hit_ss = False
        for _ in range(70):
            s = session.state
            d_ss = ("LEFT",) if s.samus_x > 1348 else (("RIGHT",) if s.samus_x < 1336 else ())
            hold(session, 1, *d_ss, reason=f"{label}_ss_steer")
            if read_wram_u16(env, _ADDR_SAMUS_INVULN) >= 55 and read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) > 0:
                hit_ss = True
                break
        if not hit_ss:
            raise RuntimeError(
                f"{label}: r14 c83..84 spike hit missed with spark stored: tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)} "
                f"inv={read_wram_u16(env, _ADDR_SAMUS_INVULN)} {session.state}"
            )
        stalled = False
        for _ in range(120):
            inv = read_wram_u16(env, _ADDR_SAMUS_INVULN)
            if inv == 59:
                hold(session, 1, "UP", reason=f"{label}_ss_up")
            elif inv == 51:
                hold(session, 1, "A", reason=f"{label}_ss_a")
            else:
                hold(session, 1, reason=f"{label}_ss_wait")
            st_ss = session.state
            if inv <= 50 and int(st_ss.pose) in (0xC7, 0xC8) and read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER) == 0:
                stalled = True
                break
        if not stalled:
            raise RuntimeError(
                f"{label}: Colosseum r14 c83..84 Spike Suit stall failed: pose=0x{session.state.pose:02X} "
                f"tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)} {session.state}"
            )
        hold(session, 6, "UP", "A", reason=f"{label}_ss_launch")
        for f in range(90):
            hold(session, 1, reason=f"{label}_ss_rise")
            if f >= 30 and session.state.pose not in (0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0):
                break
        if not _has_flash_suit(env):
            raise RuntimeError(f"{label}: Colosseum Spike Suit did not yield $0A68 == 1: tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)}")

        # 2a. Post-Spike-Suit (1358, 65, E~890, fs=1) -> fall RIGHT+B into r10 c93 (1495, 168) -> p93 -> r08 c93..95!
        _select_item(session, 4, label=f"{label}_sel_g")
        for f in range(75):
            s = session.state
            if s.samus_y >= 200:
                hold(session, 1, "RIGHT", "R", "X", reason=f"{label}_g93")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_fr93")
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
        bounced = 0
        prev_d30 = 0
        for _ in range(130):
            d30 = read_wram_u16(env, 0x0D30)
            d26 = read_wram_u16(env, 0x0D26)
            if d26 >= 0x8000:
                d26 -= 0x10000
            clen = read_wram_u16(env, 0x0CFE)
            if session.state.samus_x >= 1472 and session.state.samus_y <= 120 and d26 > 0:
                break
            h = "RIGHT" if bounced == 0 else ("LEFT" if d26 >= 0 else "RIGHT")
            v93 = ("UP",) if clen > 48 else (("DOWN",) if clen < 36 else ())
            a = ("A",) if d30 >= 14 else ()
            hold(session, 1, "X", h, *v93, *a, reason=f"{label}_p93")
            cur_d30 = read_wram_u16(env, 0x0D30)
            if cur_d30 > 0 and prev_d30 == 0:
                bounced += 1
            prev_d30 = cur_d30
        hold(session, 2, "RIGHT", "B", "X", reason=f"{label}_gj93_1")
        for _ in range(45):
            if session.state.vertical_direction == 0 and session.state.samus_x >= 1480 and session.state.samus_y <= 116:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_ld93")
        ensure_morph(session)
        for _ in range(40):
            if session.state.samus_x >= 1504:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_roll94")
        _stand_if_low(session, label=f"{label}_st94")
    else:
        # Legacy Flash-Suit ($0A68 == 1) entry path across west pillars c0..c65 -> east grapple chain.
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((45, 139), (120, 105), (216, 139)),
                chords=_FS_EAST_CHORDS,
                goal="region",
                goal_x=(196, 236),
                goal_y=(130, 146),
                goal_grounded=True,
                chunk=3,
                width=90,
                per_cell=14,
                tube=110.0,
                max_frames=140,
                max_damage=40,
            ),
            label=f"{label}_p1",
            keep_flash_suit=True,
        )
        for _ in range(95):
            s = session.state
            if s.vertical_direction == 0 and s.samus_y >= 385 and 272 <= s.samus_x <= 335:
                break
            d = "RIGHT" if s.samus_x < 304 else ("LEFT" if s.samus_x > 316 else "")
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_d17")
        for _ in range(25):
            if session.state.samus_x >= 324:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_r20")
        hold(session, 34, "RIGHT", "B", "A", reason=f"{label}_j20")
        _dry_wj_right(session, 140, 526, label=f"{label}_c34")
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((session.state.samus_x, session.state.samus_y), (552, 139)),
                chords=_FS_MOVE_CHORDS,
                goal="region",
                goal_x=(540, 564),
                goal_y=(130, 146),
                goal_grounded=True,
                chunk=3,
                width=100,
                per_cell=14,
                tube=120.0,
                max_frames=120,
                max_damage=60,
            ),
            label=f"{label}_top34",
            keep_flash_suit=True,
        )
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((session.state.samus_x, session.state.samus_y), (630, 100), (712, 107)),
                chords=_FS_MOVE_CHORDS,
                goal="region",
                goal_x=(688, 736),
                goal_y=(98, 114),
                goal_grounded=True,
                chunk=3,
                width=110,
                per_cell=14,
                tube=120.0,
                max_frames=160,
                max_damage=80,
            ),
            label=f"{label}_to43",
            keep_flash_suit=True,
        )
        for _ in range(110):
            s = session.state
            if s.vertical_direction == 0 and s.samus_y >= 385 and 736 <= s.samus_x <= 768:
                break
            d = "RIGHT" if s.samus_x < 750 else ("LEFT" if s.samus_x > 760 else "")
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_d46")
        for _ in range(20):
            if session.state.samus_x >= 760:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_r47")
        hold(session, 34, "RIGHT", "B", "A", reason=f"{label}_j47")
        _dry_wj_right(session, 140, 990, label=f"{label}_c63")
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((session.state.samus_x, session.state.samus_y), (1024, 107)),
                chords=_FS_MOVE_CHORDS,
                goal="region",
                goal_x=(1008, 1056),
                goal_y=(98, 114),
                goal_grounded=True,
                chunk=3,
                width=120,
                per_cell=16,
                tube=130.0,
                max_frames=160,
                max_damage=80,
            ),
            label=f"{label}_on63",
            keep_flash_suit=True,
        )
        _select_item(session, 4, label=f"{label}_sel_g")
        for _ in range(80):
            if session.state.samus_x >= 1068 and session.state.samus_y >= 265:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_drop73")
        for f in range(40):
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
            hold(session, 1, "RIGHT", *(("X",) if f % 4 != 3 else ()), reason=f"{label}_g73")
        for _ in range(80):
            clen = read_wram_u16(env, 0x0CFE)
            hold(session, 1, "RIGHT", "X", *(("DOWN",) if clen < 56 else ()), reason=f"{label}_sw73")
            if session.state.samus_x >= 1225 and clen >= 48:
                break
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_gj73_1")
        hold(session, 17, "RIGHT", "B", "A", reason=f"{label}_gj73_2")
        for _ in range(15):
            hold(session, 1, "RIGHT", "X", reason=f"{label}_g83")
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
        for f in range(95):
            clen = read_wram_u16(env, 0x0CFE)
            v = ("DOWN",) if clen < 44 else (("UP",) if clen > 52 else ())
            hold(session, 1, "RIGHT", "X", *v, reason=f"{label}_sw83")
            if session.state.samus_x >= 1410 and f >= 16:
                break
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_gj83_1")
        for _ in range(36):
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_gj83_2")
            if session.state.samus_y <= 176:
                break
        for _ in range(20):
            hold(session, 1, "RIGHT", "X", reason=f"{label}_g93")
            if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
                break
        bounced = 0
        prev_d30 = 0
        for _ in range(120):
            d30 = read_wram_u16(env, 0x0D30)
            d26 = read_wram_u16(env, 0x0D26)
            if d26 >= 0x8000:
                d26 -= 0x10000
            clen = read_wram_u16(env, 0x0CFE)
            if session.state.samus_x >= 1478 and session.state.samus_y <= 120:
                break
            h = "RIGHT" if bounced == 0 else ("LEFT" if d26 >= 0 else "RIGHT")
            v = ("UP",) if clen > 36 else (("DOWN",) if clen < 24 else ())
            a = ("A",) if d30 >= 14 else ()
            hold(session, 1, "X", h, *v, *a, reason=f"{label}_p93")
            cur_d30 = read_wram_u16(env, 0x0D30)
            if cur_d30 > 0 and prev_d30 == 0:
                bounced += 1
            prev_d30 = cur_d30
        hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_gj93_1")
        hold(session, 14, "RIGHT", "B", "A", reason=f"{label}_gj93_2")
        ensure_morph(session)
        for _ in range(40):
            if session.state.samus_x >= 1504:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_roll94")
        _stand_if_low(session, label=f"{label}_st94")

    # Shared finish from r08 c93..95 (1488..1504, 107) -> g102 -> Recharge (0xD9D4) -> Precious (0xD78F)!
    for _ in range(60):
        if session.state.samus_x >= 1544:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_walk96")
    for _ in range(30):
        if session.state.vertical_direction == 0 and session.state.samus_y >= 134:
            break
        hold(session, 1, reason=f"{label}_drop96")
    for _ in range(25):
        if session.state.samus_x >= 1558:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_align97")
    hold(session, 2, reason=f"{label}_stop97")
    for _ in range(15):
        if session.state.pose == 0x05:
            break
        hold(session, 1, "R", reason=f"{label}_ar102")
    for _ in range(20):
        hold(session, 1, "R", "X", reason=f"{label}_g102")
        if read_wram_u16(env, _ADDR_GRAPPLE_FN) in _GRAPPLE_ATTACHED_FNS:
            break
    for _ in range(75):
        clen = read_wram_u16(env, 0x0CFE)
        hold(session, 1, "RIGHT", "X", *(("DOWN",) if clen < 80 else ()), reason=f"{label}_sw102")
        if session.state.samus_x >= 1700 and clen >= 72:
            break
    hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_gj102_1")
    hold(session, 20, "RIGHT", "B", "A", reason=f"{label}_gj102_2")
    for _ in range(45):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_ld_door")

    # 3. Open r06 c110 (0xC88A Red door: prefer 5 Missiles to keep S >= 2 for 0xD78F + Gadora, else 1 Super!),
    #    then walk straight RIGHT into 0xD81A -> 0xD9D4 full heal -> return to 0xD72A!
    if read_room_tile_type(env, 6, 110) != 0:
        if _required_door_weapon(env, 6, 110) != 0:
            _ensure_beam(session, label=f"{label}_clr_e4")
            for f in range(8):
                if int(session.state.facing) != 8:
                    hold(session, 1, "RIGHT", reason=f"{label}_fr_e4")
                else:
                    hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_sh_e4")
            use_m_door = _required_door_weapon(env, 6, 110) == 1
            _select_item(session, 1 if use_m_door else 2, label=f"{label}_sel_dr")
            last_sr = -99
            cd_dr = 14 if use_m_door else 48
            for f in range(160):
                if read_room_tile_type(env, 6, 110) == 0 or _required_door_weapon(env, 6, 110) == 0:
                    break
                if int(session.state.facing) != 8:
                    hold(session, 1, "RIGHT", reason=f"{label}_fr_door")
                elif (f - last_sr) >= cd_dr:
                    last_sr = f
                    hold(session, 1, "X", reason=f"{label}_open_rechg")
                else:
                    hold(session, 1, reason=f"{label}_wait_rechg")
            _ensure_beam(session, label=f"{label}_beam_rechg_w")
        for f in range(50):
            if read_room_tile_type(env, 6, 110) == 0:
                break
            hold(session, 1, *(("X",) if f % 6 == 0 else ()), reason=f"{label}_beam_open_rechg")
    _ensure_beam(session, label=f"{label}_beam_rechg")
    for f in range(120):
        if int(session.state.room_id) == ROOM_RECHARGE_PASSAGE or session.state.door_transition:
            wait_ordinary_room(session, ROOM_RECHARGE_PASSAGE, settle_frames=_DOOR_SETTLE, label=f"{label}_to_passage")
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_walk_passage")
    else:
        raise TimeoutError(f"{label}: missed Recharge Passage door: {session.state}")
    pd._carry_through(
        session, ROOM_MARIDIA_RECHARGE, "RIGHT", label=f"{label}_to_station",
        takeoff_x=pd.PASSAGE_EAST_LIP, cap_x=60,
    )
    pd._use_energy_station(session, label=label)
    pd._leave_station(session, label=label)
    pd._carry_through(
        session, ROOM_RECHARGE_PASSAGE, "LEFT", label=f"{label}_from_station",
        takeoff_x=pd.STATION_LIP, hop=pd.STATION_HOP, cap_x=96, floor_y=190,
    )
    pd._carry_through(
        session, ROOM_COLOSSEUM, "LEFT", label=f"{label}_from_passage",
        takeoff_x=pd.PASSAGE_WEST_LIP, hop=pd.PASSAGE_HOP, cap_x=108, floor_y=pd.PASSAGE_FLOOR_Y,
    )

    # 3b. Zero-risk sill farm on e4 (Mochtroid 0xD8FF flies straight to x=1735 on the dry 0xD81A sill!) so we enter
    #     Draygon with S>=13 (1S r22 c110 + 1S b03 Gadora + 3S b04 turrets + 10S b04 death-wait Crystal Flash!).
    #     Zero neutral A -> preserves Flash Suit ($0A68 == 1); tops off at 0xD9D4 whenever E < 700 and before leaving!
    if int(session.state.super_missiles) < 15:
        _ensure_beam(session, label=f"{label}_sf_bm")
        for cyc in range(110):
            if int(session.state.super_missiles) >= 15 and int(session.state.missiles) >= 25:
                break
            e4_pos = (1736, 139)
            for f in range(95):
                e4 = next((e for e in list_enemies(session) if e.slot == 4 and e.hp > 0), None)
                if e4 is None:
                    break
                e4_pos = (e4.x, e4.y)
                if int(session.state.facing) != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_sf_fl_{cyc}")
                elif e4.x >= 1724:
                    hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_sf_sh_{cyc}")
                else:
                    hold(session, 1, reason=f"{label}_sf_w_{cyc}")
            hold(session, 8, reason=f"{label}_sf_sp_{cyc}")
            tx_e4 = max(1734, min(1748, e4_pos[0]))
            for _ in range(25):
                if abs(session.state.samus_x - tx_e4) <= 3:
                    break
                hold(session, 1, "LEFT" if session.state.samus_x > tx_e4 else "RIGHT", reason=f"{label}_sf_pk_{cyc}")
            hold(session, 8, reason=f"{label}_sf_pw_{cyc}")
            for f in range(90):
                if int(session.state.room_id) == ROOM_RECHARGE_PASSAGE or session.state.door_transition:
                    wait_ordinary_room(session, ROOM_RECHARGE_PASSAGE, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_sf_p_{cyc}")
                    break
                hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_sf_r_{cyc}")
            need_top = int(session.state.health) < 700 or (
                int(session.state.super_missiles) >= 15 and int(session.state.missiles) >= 25
            )
            if need_top:
                pd._carry_through(
                    session, ROOM_MARIDIA_RECHARGE, "RIGHT", label=f"{label}_sf_st_{cyc}",
                    takeoff_x=pd.PASSAGE_EAST_LIP, cap_x=60,
                )
                pd._use_energy_station(session, label=f"{label}_sf_h_{cyc}")
                pd._leave_station(session, label=f"{label}_sf_lv_{cyc}")
                pd._carry_through(
                    session, ROOM_RECHARGE_PASSAGE, "LEFT", label=f"{label}_sf_fp_{cyc}",
                    takeoff_x=pd.STATION_LIP, hop=pd.STATION_HOP, cap_x=96, floor_y=190,
                )
                pd._carry_through(
                    session, ROOM_COLOSSEUM, "LEFT", label=f"{label}_sf_fc_{cyc}",
                    takeoff_x=pd.PASSAGE_WEST_LIP, hop=pd.PASSAGE_HOP, cap_x=108, floor_y=pd.PASSAGE_FLOOR_Y,
                )
            else:
                for f in range(90):
                    if int(session.state.room_id) == ROOM_COLOSSEUM or session.state.door_transition:
                        wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_sf_c_{cyc}")
                        break
                    hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_sf_l_{cyc}")

    # 4. Drop to r22..25 c110 green door (1 Super) -> 0xD78F Precious Room preserving Flash Suit ($0A68 == 1)!
    need_s_prec = read_room_tile_type(env, 22, 110) != 0 and _required_door_weapon(env, 22, 110) == 2
    if need_s_prec:
        _select_item(session, 2, label=f"{label}_sel_s_prec")
    last_s = -99
    for f in range(260):
        s = session.state
        if int(s.room_id) == ROOM_PRECIOUS or s.door_transition:
            out = wait_ordinary_room(session, ROOM_PRECIOUS, settle_frames=_DOOR_SETTLE, label=label)
            if not _has_flash_suit(env):
                raise RuntimeError(f"{label}: lost Flash Suit entering Precious Room: tmr={read_wram_u16(env, _ADDR_FLASH_SUIT_TIMER)}")
            return out
        if s.samus_y < 342:
            if s.samus_y >= 220 and int(s.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_face_dry")
            elif s.samus_x > 1712:
                hold(session, 1, "LEFT", reason=f"{label}_drop_l")
            elif s.samus_x < 1700:
                hold(session, 1, "RIGHT", reason=f"{label}_drop_r")
            else:
                hold(session, 1, reason=f"{label}_drop_c")
            continue
        if read_room_tile_type(env, 22, 110) != 0:
            if _required_door_weapon(env, 22, 110) == 0 and int(s.selected_item) == 2:
                _ensure_beam(session, label=f"{label}_beam_after_s")
            if int(s.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_face_prec")
            elif int(s.selected_item) == 2 and s.samus_y >= 368 and (f - last_s) >= 48:
                last_s = f
                hold(session, 1, "RIGHT", "X", reason=f"{label}_open_prec")
            elif int(s.selected_item) == 0 and f % 6 == 0:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_open_prec_b")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_run_prec")
            continue
        _ensure_beam(session, label=f"{label}_beam_prec")
        if s.vertical_direction == 0 and s.samus_x < 1766:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_run_jmp")
            hold(session, 30 if s.samus_y > 410 else 12, "RIGHT", "B", "A", reason=f"{label}_hop_prec")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_enter_prec")
    raise TimeoutError(f"{label}: missed Precious Room door: {session.state}")


def play_sn_precious_to_draygon(session: ControllerSession) -> SuperMetroidState:
    """The Precious Room (0xD78F -> 0xDA60): Flash-Suit-safe chute drop + 1-Super Gadora eye door into Draygon."""
    label = "sn_act5_precious_to_draygon"
    require_room(session, ROOM_PRECIOUS, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    env = session.env

    # 1. Run off top-left sill (x=45, y=139) into open c5 chute (x=84..90) and drop straight to floor (y=651).
    for _ in range(320):
        s = session.state
        if s.samus_y >= 640 and s.vertical_direction == 0:
            break
        if s.samus_y < 190:
            d = "RIGHT" if s.samus_x < 88 else ("LEFT" if s.samus_x > 94 else "")
        elif s.samus_y < 395:
            d = "LEFT" if s.samus_x > 88 else ("RIGHT" if s.samus_x < 78 else "")
        else:
            d = "RIGHT" if s.samus_x < 84 else ("LEFT" if s.samus_x > 110 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_drop")

    # 2. Face LEFT at x~84..96, kill Gadora (PLM 0xDB48/0xDB4C) with 1 Super (or 3 Missiles if S==0), shoot cap & enter 0xDA60!
    use_m_gad = int(session.state.super_missiles) <= 0
    _select_item(session, 1 if use_m_gad else 2, label=f"{label}_sel_s")
    hold(session, 1, "LEFT", reason=f"{label}_face_l")
    last_shot = -99
    gad_cd = 14 if use_m_gad else 32
    for f in range(420):
        s = session.state
        if int(s.room_id) == ROOM_DRAYGON or s.door_transition:
            return wait_ordinary_room(session, ROOM_DRAYGON, settle_frames=_DOOR_SETTLE, label=label)
        plm_hdrs = {
            read_wram_u16(env, _ADDR_PLM_HEADERS + 2 * i)
            for i in range(40)
            if read_wram_u16(env, _ADDR_PLM_HEADERS + 2 * i)
        }
        gadora_alive = 0xDB48 in plm_hdrs
        gadora_eye_alive = 0xDB4C in plm_hdrs
        if not gadora_alive:
            _ensure_beam(session, label=f"{label}_beam")
            hold(session, 1, "LEFT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_enter")
            continue
        if not gadora_eye_alive:
            # Gadora is already dying (takes ~50f to vanish); save ammo and wait!
            _ensure_beam(session, label=f"{label}_beam_w")
            hold(session, 1, reason=f"{label}_gadora_die")
            continue
        if int(s.facing) != 4:
            hold(session, 1, "LEFT", reason=f"{label}_face_l2")
        elif f >= 28 and (f - last_shot) >= gad_cd:
            last_shot = f
            hold(session, 1, "X", reason=f"{label}_shoot_eye")
        else:
            hold(session, 1, reason=f"{label}_wait_eye")
    raise TimeoutError(f"{label}: missed Draygon eye door: {session.state}")


def play_sn_draygon_boss2_bluesuit(session: ControllerSession) -> SuperMetroidState:
    """Draygon Boss #2 (0xDA60 -> 0xD9AA): Cycle-1 BL electrocution + Blue Suit ($0B3F == 4) -> Space Jump Room."""
    label = "sn_act5_draygon_boss2"
    require_room(session, ROOM_DRAYGON, label)
    env = session.env

    # 1. Clear BL, TR, BR turrets (3 Supers, zero neutral A, keeps fs=1!).
    _clear_draygon_turrets_fs_safe(session, label=f"{label}_tur")

    # 2. On Swoop 1, stage at x=305..325 and fire Missiles into Draygon's belly (dy>=90) -> Cycle-1 goop!
    _select_item(session, 1, label=f"{label}_sel_sw")
    goop_side = "goop_r"
    for f in range(2200):
        st = session.state
        ram = env.get_ram()
        ph = classify_draygon_phase(_dray_u16(ram, 0x0FA8))
        dx, dy = _dray_s16(ram, 0x0F7A), _dray_s16(ram, 0x0F7E)
        if ph in ("goop_r", "goop_l"):
            goop_side = ph
            break
        if ph == "intro":
            if _dray_turret_shot_near(ram, st.samus_x, st.samus_y, dist=72):
                hold(session, 1, reason=f"{label}_dodge_intro")
            elif st.samus_x < 316:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_pos_r")
            elif st.samus_x > 324:
                hold(session, 1, "LEFT", "B", reason=f"{label}_pos_l")
            elif int(st.facing) != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face_l")
            else:
                hold(session, 1, reason=f"{label}_wait_intro")
            continue
        if ph.startswith("swoop") and dy >= 350 and abs(dx - st.samus_x) < 85:
            if st.pose not in (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41) and f % 2 == 0:
                hold(session, 1, "DOWN", reason=f"{label}_duck")
            else:
                hold(session, 1, reason=f"{label}_duck_w")
            continue
        if st.pose in (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41, 0x27, 0x28):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unm")
            continue
        if ph == "swoop_lr_desc" and 10 <= dx <= 380 and 80 <= dy <= 415:
            if int(st.facing) != 4:
                hold(session, 1, "LEFT", reason=f"{label}_aim_l")
                continue
            adx, ady = abs(dx - st.samus_x), st.samus_y - dy
            aim = ("R",) if ady > adx * 0.45 else ()
            fire = _dray_u16(ram, 0x0CCC) == 0 and (f % 2 == 0)
            hold(session, 1, *aim, *(("X",) if fire else ()), reason=f"{label}_fire_sw")
        elif ph == "swoop_rl_desc" and 160 <= dx <= 520 and 80 <= dy <= 415:
            if int(st.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_aim_r")
                continue
            adx, ady = abs(dx - st.samus_x), st.samus_y - dy
            aim = ("R",) if ady > adx * 0.45 else ()
            fire = _dray_u16(ram, 0x0CCC) == 0 and (f % 2 == 0)
            hold(session, 1, *aim, *(("X",) if fire else ()), reason=f"{label}_fire_sw_r")
        else:
            hold(session, 1, reason=f"{label}_wait_sw")

    # 3. Select Grapple (4) and handle BOTH goop_r (stage x=122 under BL) AND goop_l (stage x=395 under BR)!
    _select_item(session, 4, label=f"{label}_sel_g")
    is_left = goop_side == "goop_l"
    stage_lo, stage_hi = (396, 412) if is_left else (116, 128)
    jdir = "RIGHT" if is_left else "LEFT"
    steer_lo, steer_hi = (412, 436) if is_left else (105, 118)
    for f in range(500):
        st = session.state
        ram = env.get_ram()
        ph = classify_draygon_phase(_dray_u16(ram, 0x0FA8))
        dx = _dray_s16(ram, 0x0F7A)
        if st.pose in (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41, 0x27, 0x28):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unm2")
            continue
        if st.samus_x > stage_hi:
            hold(session, 1, "LEFT", "B", reason=f"{label}_stage_l")
            continue
        if st.samus_x < stage_lo:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_stage_r")
            continue
        if ph == "goop_r" and 0 < dx <= 240:
            break
        if ph == "goop_l" and 270 <= dx < 512:
            break
        if ph in ("chase", "grab"):
            break
        hold(session, 1, reason=f"{label}_stage_w")

    jumped = False
    in_grab = 0
    chase_f = 0
    for _ in range(840):
        st = session.state
        ram = env.get_ram()
        if int(st.game_state) == 27:
            # Never hold R+X during Auto-Reserve unless already grabbed (keeps pose clean for jump!).
            if in_grab > 0:
                hold(session, 1, "R", "X", reason=f"{label}_auto_res_g")
            else:
                hold(session, 1, reason=f"{label}_auto_res")
            continue
        if st.health <= 0 and st.reserve_health <= 0:
            raise RuntimeError(f"{label}: died during turret electrocution ({goop_side}): {st}")
        bhp = _dray_u16(ram, 0x0F8C)
        if bhp == 0 or (read_wram_u8(env, _ADDR_MARIDIA_BOSS_BITS) & 1):
            break
        chase_f += 1
        ph = classify_draygon_phase(_dray_u16(ram, 0x0FA8))
        dx, dy = _dray_s16(ram, 0x0F7A), _dray_s16(ram, 0x0F7E)
        sx, sy = st.samus_x, st.samus_y
        if ph == "grab" or st.pose in _DRAY_GRAB_POSES:
            in_grab += 1
            gfunc = _dray_u16(ram, _ADDR_GRAPPLE_FN)
            # Aim reactively at the facing broken turret (BR=(472,344) when pose>=0xEC, BL=(40,296) otherwise)!
            tx_t, ty_t = (472, 344) if int(st.pose) >= 0xEC else (40, 296)
            adx_t, ady_t = abs(tx_t - sx), sy - ty_t
            if adx_t < 28 and ady_t > 24:
                aim_t: tuple[str, ...] = ("UP",)
            elif ady_t > adx_t * 0.45:
                aim_t = ("R",)
            elif ady_t < -adx_t * 0.4:
                aim_t = ("L",)
            else:
                aim_t = ()
            # Wait for grab snap (in_grab <= 2) and until Samus enters the 45° diagonal corridor (ady - adx <= 32)
            # so the very first R+X grapple hits BL(40,296) / BR(472,344) dead-center before Draygon drags out of range!
            wait_diag = (
                in_grab <= 2
                or (aim_t == ("R",) and gfunc == 0xC4F0 and ady_t - adx_t > 32 and adx_t < 115)
            )
            if wait_diag or (gfunc == 0xC4F0 and (in_grab % 2 == 0)):
                hold(session, 1, *aim_t, reason=f"{label}_elec_r")
            else:
                hold(session, 1, *aim_t, "X", reason=f"{label}_elec")
            continue
        if (
            (not jumped or (ph == "chase" and st.vertical_direction == 0))
            and (ph == "chase" or math.hypot(dx - sx, dy - sy) <= 145)
            and st.vertical_direction == 0
        ):
            hold(session, 4, jdir, "B", reason=f"{label}_jrun")
            hold(session, 2, jdir, "B", "A", reason=f"{label}_jup")
            for _ in range(55):
                st2 = session.state
                ram2 = env.get_ram()
                if int(st2.game_state) == 27:
                    hold(session, 1, reason=f"{label}_auto_res_j")
                    continue
                if classify_draygon_phase(_dray_u16(ram2, 0x0FA8)) == "grab":
                    break
                d2 = math.hypot(_dray_s16(ram2, 0x0F7A) - st2.samus_x, _dray_s16(ram2, 0x0F7E) - st2.samus_y)
                if d2 <= 52 and st2.samus_y <= 375:
                    hold(session, 1, "UP" if st2.movement_type == 3 else "A", reason=f"{label}_bs_lock")
                    continue
                steer = ("RIGHT",) if st2.samus_x < steer_lo else (("LEFT",) if st2.samus_x > steer_hi else ())
                hold(session, 1, *steer, "A", reason=f"{label}_jsteer")
            jumped = True
            continue
        dist = math.hypot(dx - sx, dy - sy)
        if jumped and _dray_u16(ram, _ADDR_FLASH_SUIT_TIMER) > 0 and dist <= 52:
            hold(session, 1, "UP" if st.movement_type == 3 else "A", reason=f"{label}_bs_lock2")
            continue
        hold(session, 1, reason=f"{label}_chase_w")

    # 4. Wait for Draygon boss bit ($D82C & 1). If HP is low right as Draygon starts sinking (490f death seq!),
    #    overlap a Clean Crystal Flash right inside the mandatory death wait (0 extra frames! preserves bs == 4!
    #    heals straight to 1099/1099 + R=200/200 so b05+b06+b07+c01 cruise effortlessly!).
    #    Pre-select PB (3) WHILE FALLING so we lay the CF PB the instant we touch ground (saves ~35f = +9 HP!).
    #    The kill can land mid auto-reserve ($0998 == 27), when item select is ignored: let the refill finish first.
    _wait_if_auto_reserve(session, label=f"{label}_kill_ar")
    need_death_cf = (
        int(session.state.health) + int(session.state.reserve_health) < 600
        and int(session.state.missiles) >= 10
        and int(session.state.super_missiles) >= 10
        and int(session.state.power_bombs) >= 11
    )
    if need_death_cf:
        _select_item(session, 3, label=f"{label}_presel_pb")
    for f in range(90):
        st_l = session.state
        if st_l.vertical_direction == 0 and (not need_death_cf or is_morph(st_l.pose)):
            break
        want_down = need_death_cf and not is_morph(st_l.pose) and (f % 2 == 0)
        hold(session, 1, *(("DOWN",) if want_down else ()), reason=f"{label}_land_kill")
    if need_death_cf:
        _crystal_flash_maridia(session, label=f"{label}_death_cf")
    _ensure_beam(session, label=f"{label}_beam")
    for f in range(840):
        st = session.state
        if int(st.game_state) == 27:
            hold(session, 1, reason=f"{label}_death_ar")
            continue
        if read_wram_u8(env, _ADDR_MARIDIA_BOSS_BITS) & 1:
            break
        hold(session, 1, reason=f"{label}_death_w")
    if not (read_wram_u8(env, _ADDR_MARIDIA_BOSS_BITS) & 1):
        raise RuntimeError(f"{label}: Draygon boss bit ($D82C & 1) not set: {session.state}")
    if not has_blue_suit(env):
        raise RuntimeError(f"{label}: lost Blue Suit ($0B3F != 4): bs={read_wram_u8(env, 0x0B3F)}")

    # 5. Walk LEFT (NO B!) hopping onto the y=411 door step at x<=84 & shooting west door into 0xD9AA keeping bs == 4!
    for f in range(420):
        st = session.state
        if int(st.room_id) == ROOM_SPACE_JUMP or st.door_transition:
            return wait_ordinary_room(session, ROOM_SPACE_JUMP, settle_frames=_DOOR_SETTLE, label=label)
        if st.samus_x <= 86 and st.samus_y > 416 and st.vertical_direction == 0:
            hold(session, 2, "LEFT", reason=f"{label}_rel_step")
            hold(session, 30, "LEFT", "A", reason=f"{label}_hop_step")
            continue
        shoot = st.samus_x <= 120 and st.samus_y <= 425 and (f % 8 == 0)
        hold(session, 1, "LEFT", *(("X",) if shoot else ()), reason=f"{label}_to_sj")
    raise TimeoutError(f"{label}: missed Space Jump door: {session.state}")


def play_sn_space_jump_pickup(session: ControllerSession) -> SuperMetroidState:
    """Space Jump Room (0xD9AA -> 0xDA60): grab Space Jump walking NO B to preserve Blue Suit ($0B3F == 4)."""
    label = "sn_act5_space_jump_pickup"
    require_room(session, ROOM_SPACE_JUMP, label)
    _ensure_beam(session, label=label)
    env = session.env

    # 1. Walk LEFT (NEVER press B!), shoot Chozo orb, hop onto Chozo pedestal (y=171 -> 140) to grab Space Jump!
    for f in range(320):
        st = session.state
        if st.equipped_items & ITEM_SPACE_JUMP:
            break
        if st.samus_x <= 122 and st.vertical_direction == 0:
            hold(session, 2, "LEFT", "X", reason=f"{label}_shoot_orb")
            hold(session, 26, "LEFT", "A", reason=f"{label}_hop_orb")
            continue
        hold(session, 1, "LEFT", *(("X",) if f % 10 == 0 else ()), reason=f"{label}_to_item")
    wait_sn_message(session, label=f"{label}_fanfare")
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump not collected: {session.state}")

    # 1b. If low HP after Draygon and CF ammo available, Crystal Flash right here (preserves Blue Suit $0B3F==4,
    #     full-heals to 1099/1099 + R=200/200 for effortless b06+b07+5CD!).
    st_cf = session.state
    if (
        int(st_cf.health) + int(st_cf.reserve_health) < 440
        and int(st_cf.missiles) >= 10
        and int(st_cf.super_missiles) >= 10
        and int(st_cf.power_bombs) >= 11
    ):
        _crystal_flash_maridia(session, label=f"{label}_cf_bs")

    # 2. Walk RIGHT (NEVER press B!), hop onto east door ledge (y=139), shoot & return to 0xDA60 keeping bs == 4!
    for f in range(420):
        st = session.state
        if int(st.room_id) == ROOM_DRAYGON or st.door_transition:
            st_out = wait_ordinary_room(session, ROOM_DRAYGON, settle_frames=_DOOR_SETTLE, label=label)
            if not has_blue_suit(env):
                raise RuntimeError(f"{label}: lost Blue Suit leaving 0xD9AA: bs={read_wram_u8(env, 0x0B3F)}")
            return st_out
        if st.samus_x >= 166 and st.samus_y > 144 and st.vertical_direction == 0:
            hold(session, 2, "RIGHT", reason=f"{label}_rel_exit")
            hold(session, 28, "RIGHT", "A", reason=f"{label}_hop_exit")
            continue
        shoot = st.samus_x >= 150 and st.samus_y <= 150 and (f % 8 == 0)
        hold(session, 1, "RIGHT", *(("X",) if shoot else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed Draygon return door: {session.state}")


def play_sn_draygon_exit_turret_gj(session: ControllerSession) -> SuperMetroidState:
    """Draygon Exit (0xDA60 -> 0xD78F): break BR -> bounce-#2 Turret Grapple Jump (y=412->85) keeping bs == 4!"""
    label = "sn_act5_draygon_exit_gj"
    require_room(session, ROOM_DRAYGON, label)
    env = session.env

    # 1. Walk RIGHT (NEVER press B!) to x=340, break BR (3 Missiles if M>=4 to save Supers, else 1 Super!), select Grapple (4).
    for _ in range(450):
        if session.state.samus_x >= 340:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_walk_br")
    hold(session, 8, reason=f"{label}_stop")
    if int(session.state.missiles) >= 4:
        _select_item(session, 1, label=f"{label}_sel_m")
        hold(session, 6, "R", reason=f"{label}_aim_br")
        for _ in range(5):
            if not turrets_intact(env.get_ram())["BR"]:
                break
            hold(session, 2, "R", "X", reason=f"{label}_fire_br_m")
            hold(session, 22, "R", reason=f"{label}_cd_br_m")
        hold(session, 20, reason=f"{label}_wait_br")
    elif int(session.state.super_missiles) >= 1:
        _select_item(session, 2, label=f"{label}_sel_s")
        hold(session, 6, "R", reason=f"{label}_aim_br")
        hold(session, 2, "R", "X", reason=f"{label}_fire_br")
        hold(session, 40, reason=f"{label}_wait_br")
    else:
        raise RuntimeError(f"{label}: insufficient ammo to break BR turret: {session.state}")
    _select_item(session, 4, label=f"{label}_sel_g")

    # 2. Pump BR swing (min_b=2, max_clen=46) -> extend DOWN+LEFT to x<=391 (clear of c25 overhang!) -> release!
    hold(session, 6, "R", reason=f"{label}_aim_g")
    bounced = 0
    prev_d30 = 0
    released = False
    for f in range(260):
        d30 = read_wram_u16(env, 0x0D30)
        d26 = read_wram_u16(env, 0x0D26)
        if d26 >= 0x8000:
            d26 -= 0x10000
        clen = read_wram_u16(env, 0x0CFE)
        if bounced >= 2 and d26 > 130 and session.state.samus_x <= 391:
            released = True
            break
        if f < 9:
            b: tuple[str, ...] = ("R", "X")
        elif bounced == 0:
            if clen < 20:
                b = ("X", "DOWN", "RIGHT")
            elif f < 16 and clen > 32:
                b = ("X", "UP", "RIGHT")
            else:
                b = ("X", "RIGHT")
        else:
            h = "LEFT" if d26 >= 0 else "RIGHT"
            if bounced >= 2 and d26 >= 0:
                v: tuple[str, ...] = ("DOWN",)
            else:
                v = ("UP",) if clen > 46 else (("DOWN",) if clen < 18 else ())
            a = ("A",) if d30 >= 14 else ()
            b = ("X", h) + v + a
        hold(session, 1, *b, reason=f"{label}_pump")
        cur_d30 = read_wram_u16(env, 0x0D30)
        if cur_d30 > 0 and prev_d30 == 0:
            bounced += 1
        prev_d30 = cur_d30
    if not released:
        raise RuntimeError(f"{label}: failed BR swing release: {session.state}")
    hold(session, 2, reason=f"{label}_rel")
    if read_wram_u16(env, _ADDR_SAMUS_MOVEMENT_HANDLER) != 0x946E:
        raise RuntimeError(f"{label}: did not enter 0x946E GJ state: {session.state}")

    # 3. Chain ~5 crouch-hops straight up to y<=115, cancel with X, select Beam Y, drift RIGHT + shoot door!
    _grapple_jump_crouch_hops(
        session,
        target_y_max=115,
        max_hops=14,
        hop_chord=("A",),
        hop_hold=8,
        cancel_grapple=True,
        label=f"{label}_climb",
    )
    hold(session, 2, "Y", reason=f"{label}_beam")
    for f in range(360):
        st = session.state
        if int(st.room_id) == ROOM_PRECIOUS or st.door_transition:
            st_out = wait_ordinary_room(session, ROOM_PRECIOUS, settle_frames=_DOOR_SETTLE, label=label)
            if not has_blue_suit(env):
                raise RuntimeError(f"{label}: lost Blue Suit entering 0xD78F: bs={read_wram_u8(env, 0x0B3F)}")
            return st_out
        shoot = st.samus_x >= 380 and st.samus_y <= 155 and (f % 8 == 0)
        hold(session, 1, "RIGHT", *(("X",) if shoot else ()), reason=f"{label}_to_prec")
    raise TimeoutError(f"{label}: missed Precious Room door: {session.state}")


def play_sn_precious_exit_bluesuit(session: ControllerSession) -> SuperMetroidState:
    """The Precious Room Exit (0xD78F -> 0xD72A): 0-energy Blue Suit vertical shinespark through c5 chute -> 0xD72A!"""
    label = "sn_act5_precious_exit_bs"
    require_room(session, ROOM_PRECIOUS, label)
    _ensure_beam(session, label=label)
    env = session.env
    if not has_blue_suit(env):
        raise RuntimeError(f"{label}: Blue Suit ($0B3F == 4) required: bs={read_wram_u8(env, 0x0B3F)}")

    # 1. Align strictly inside c5 open chute (x=84..89 clears BOTH r23 c3..5 [48..95] AND r13 c5..6 [80..111]!)
    #    Walk gently WITHOUT B so Blue Suit stays intact and Samus does not overshoot into r23 c6 (x>=96)!
    for _ in range(180):
        x = int(session.state.samus_x)
        if 85 <= x <= 88 and int(session.state.velocity_x) == 0:
            break
        if x < 84:
            hold(session, 1, "RIGHT", reason=f"{label}_align_r")
        elif x > 88:
            hold(session, 1, "LEFT", reason=f"{label}_align_l")
        else:
            hold(session, 1, reason=f"{label}_brake")
    hold(session, 2, reason=f"{label}_settle")

    # 2. Store spark (DOWN 2f -> UP to standing) and launch 0-energy vertical shinespark straight to dry top (y<=105)!
    hold(session, 2, "DOWN", reason=f"{label}_bs_store")
    for _ in range(14):
        if session.state.pose in (1, 2):
            break
        hold(session, 1, "UP", reason=f"{label}_stand")
    for _ in range(14):
        if session.state.pose in (0xC7, 0xC8):
            break
        hold(session, 1, "A", reason=f"{label}_spark_init")
    for f in range(95):
        hold(session, 1, "UP", "A", reason=f"{label}_vspark")
        if session.state.samus_y <= 105 and f >= 35:
            break
    if session.state.samus_y > 160:
        raise RuntimeError(f"{label}: vertical Blue Suit spark bonked below top: {session.state}")

    # 3. Run LEFT shooting beam into 0xD72A Colosseum (feeds straight into c01_colosseum_rechg!).
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_COLOSSEUM or st.door_transition:
            return wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=_DOOR_SETTLE, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit_col")
    raise TimeoutError(f"{label}: missed Colosseum door: {session.state}")


# ---------------------------------------------------------------------------
# Segment 5C (post-0xD78F): Colosseum Recharge -> Plasma Beam (100% DRY except 0xD5EC!)
# ---------------------------------------------------------------------------


def play_sn_colosseum_recharge_and_west(session: ControllerSession) -> SuperMetroidState:
    """Colosseum (0xD72A -> 0xD81A -> 0xD9D4 [FULL HEAL] -> 0xD81A -> 0xD72A -> 0xD913): 100% dry Space Jump."""
    label = "sn_act5_colosseum_post_recharge"
    require_room(session, ROOM_COLOSSEUM, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 1. Run clear of the r21 c108 door lintel (x<=1738 on r26 c107..109 ledge), Hi-Jump spin cleanly out of
    #    the y=279 return lava (until y<=272), then dry Space Jump up east shaft to r6 c110.
    for _ in range(40):
        if session.state.samus_x <= 1738:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_runup_l")
    for f in range(48):
        hold(session, 1, "LEFT", "B", "A", reason=f"{label}_launch_l")
        if f >= 14 and session.state.samus_y <= 272:
            break
    pd._fly(session, pd.COLOSSEUM_CLIMB_GATES, label=f"{label}_climb", fall_speed=1)

    # 2. Open r6 c110 only if still capped (it may already be blue from pre-Draygon recharge!).
    env = session.env
    if read_room_tile_type(env, 6, 110) != 0:
        weapon = _required_door_weapon(env, 6, 110)
        if weapon == 2 and int(session.state.super_missiles) >= 1:
            _select_item(session, 2, label=label)
        elif weapon == 2 and int(session.state.missiles) >= 5:
            pd._open_red_hatch(session, label=label)
        else:
            _ensure_beam(session, label=label)
        for f in range(90):
            if read_room_tile_type(env, 6, 110) == 0:
                break
            s = session.state
            if int(s.facing) != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
            else:
                rate = 45 if int(s.selected_item) == 2 else 6
                hold(session, 1, *(("X",) if f % rate == 0 else ()), reason=f"{label}_shoot_door")
        _ensure_beam(session, label=label)

    # 3. Cross Passage -> Maridia Recharge (full max_E heal!) -> Passage -> Colosseum.
    def _rechg_from_passage(tag: str) -> None:
        pd._carry_through(
            session, ROOM_MARIDIA_RECHARGE, "RIGHT", label=f"{label}_{tag}_to_st",
            takeoff_x=pd.PASSAGE_EAST_LIP, cap_x=60,
        )
        pd._use_energy_station(session, label=f"{label}_{tag}")
        pd._leave_station(session, label=f"{label}_{tag}")
        pd._carry_through(
            session, ROOM_RECHARGE_PASSAGE, "LEFT", label=f"{label}_{tag}_from_st",
            takeoff_x=pd.STATION_LIP, hop=pd.STATION_HOP, cap_x=96, floor_y=190,
        )

    def _passage_to_colosseum(tag: str) -> None:
        pd._carry_through(
            session, ROOM_COLOSSEUM, "LEFT", label=f"{label}_{tag}_to_col",
            takeoff_x=pd.PASSAGE_WEST_LIP, hop=pd.PASSAGE_HOP, cap_x=108, floor_y=pd.PASSAGE_FLOOR_Y,
        )

    pd._carry_through(session, ROOM_RECHARGE_PASSAGE, "RIGHT", label=f"{label}_to_passage")
    _rechg_from_passage("init")
    _passage_to_colosseum("init")

    # 3b. If Butterfly CF #1 ammo is short (S < 9, M < 10, or PB < 11), bounce 0xD72A <-> 0xD81A right outside
    #     0xD9D4 Infinite Free Energy Recharge killing enemy4 (0xD8FF at (1632,136): 23.5% S, 23.5% M, 47% E, 3.9% PB)!
    #     Re-taps 0xD9D4 whenever E < 420 and once more before leaving if E < 980 so we leave at full 1099/1099!
    def _need_cf1_ammo(s: SuperMetroidState) -> bool:
        return int(s.super_missiles) < 9 or int(s.missiles) < 10 or int(s.power_bombs) < 11

    farmed = False
    for cyc in range(90):
        _wait_if_auto_reserve(session, label=f"{label}_ar_{cyc}")
        if not _need_cf1_ammo(session.state):
            break
        farmed = True
        e4_pos = (1632, 136)
        for f in range(36):
            e4 = next((e for e in list_enemies(session) if e.slot == 4 and e.hp > 0), None)
            if e4 is None:
                break
            e4_pos = (e4.x, e4.y)
            if int(session.state.facing) != 4:
                hold(session, 1, "LEFT", reason=f"{label}_fl_{cyc}")
            else:
                hold(session, 1, *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sh_{cyc}")
        hold(session, 10, reason=f"{label}_sp_{cyc}")
        hold(session, 3, "LEFT", "B", reason=f"{label}_rn_{cyc}")
        jh = False
        for _ in range(55):
            s = session.state
            if s.samus_x <= e4_pos[0] + 6 and abs(s.samus_y - e4_pos[1]) <= 24:
                break
            want_a = (s.vertical_direction == 0) or (
                s.samus_y > e4_pos[1] - 4
                and (s.vertical_direction == 1 or space_jump_want_a(s, jh, fall_speed=1))
            )
            hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason=f"{label}_go_{cyc}")
            jh = want_a
        for f in range(110):
            s = session.state
            if int(s.room_id) == ROOM_RECHARGE_PASSAGE or s.door_transition:
                wait_ordinary_room(session, ROOM_RECHARGE_PASSAGE, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_in_{cyc}")
                break
            want_a = (s.samus_y > 122) and (
                s.vertical_direction == 0
                or s.vertical_direction == 1
                or space_jump_want_a(s, jh, fall_speed=1)
            )
            shoot = s.samus_x >= 1728 and s.samus_y <= 145 and (f % 5 == 0)
            hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), *(("X",) if shoot else ()), reason=f"{label}_rt_{cyc}")
            jh = want_a
        if int(session.state.room_id) != ROOM_RECHARGE_PASSAGE:
            raise TimeoutError(f"{label}: missed 0xD81A return on farm cycle {cyc}: {session.state}")
        need_more = _need_cf1_ammo(session.state)
        did_rechg = False
        if session.state.health < 420 or (not need_more and session.state.health < int(session.state.max_health) - 100):
            _rechg_from_passage(f"top{cyc}")
            did_rechg = True
        if not need_more:
            _passage_to_colosseum(f"fin{cyc}")
            break
        if did_rechg:
            _passage_to_colosseum(f"re{cyc}")
        else:
            for f in range(70):
                s = session.state
                if int(s.room_id) == ROOM_COLOSSEUM or s.door_transition:
                    wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_re_{cyc}")
                    break
                hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_re_{cyc}")
    if farmed and session.state.health < int(session.state.max_health) - 120:
        pd._carry_through(session, ROOM_RECHARGE_PASSAGE, "RIGHT", label=f"{label}_fin_p")
        _rechg_from_passage("fin")
        _passage_to_colosseum("fin")

    # 4. Compact 4-chord beam Space Jump cruise west across Colosseum (dodges floaters, zero ceiling bonks!).
    st = session.state
    door_cap = _tile_addr(6, 1, 112)
    spec = BeamSpec(
        room=ROOM_COLOSSEUM,
        guide=(
            (st.samus_x, st.samus_y), (1400, 108), (1050, 104),
            (700, 108), (350, 108), (100, 128), (18, 139),
        ),
        chords=("L+B", "L+B+A", "L+A", "L+B+X"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 172),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=6,
        width=72,
        per_cell=12,
        tube=128.0,
        speed_weight=14.0,
        energy_weight=10.0,
        max_frames=920,
        max_damage=260,
    )
    return _sn_door_leg(session, (spec,), ROOM_HALFIE_CLIMB, label=f"{label}_west")


def play_sn_halfie_top_to_east_cactus(session: ControllerSession) -> SuperMetroidState:
    """Halfie Climb top (0xD913 -> 0xDA2B): Space Jump dry to west wall (52,260), drop onto r26 ledge (y=395), exit LEFT."""
    label = "sn_act5_halfie_to_ecactus"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    # Fly dry straight to the west wall at (52, 260) so Samus drops squarely onto the r26 col 2 ledge (x<=56, y=395)!
    pd._fly(session, ((52, 260),), label=f"{label}_to_west", fall_speed=1)
    for f in range(360):
        st = session.state
        if int(st.room_id) == ROOM_EAST_CACTUS or st.door_transition:
            return wait_ordinary_room(session, ROOM_EAST_CACTUS, settle_frames=_DOOR_SETTLE, label=label)
        if st.samus_y < 340:
            hold(session, 1, "LEFT", reason=f"{label}_hug_west")
        elif st.samus_y <= 415:
            if int(st.facing) != 4:
                hold(session, 1, "LEFT", reason=f"{label}_turn")
                continue
            shoot = (f % 5 == 0)
            hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_enter")
        else:
            raise RuntimeError(f"{label}: fell past r26 ledge: {st}")
    raise TimeoutError(f"{label}: failed to reach East Cactus: {session.state}")


def play_sn_east_cactus_dry(session: ControllerSession) -> SuperMetroidState:
    """East Cactus Alley (0xDA2B -> 0xD9FE): dry top cruise (above y=309 lava) + tight lava floor hop to morph slot."""
    label = "sn_act5_east_cactus"
    require_room(session, ROOM_EAST_CACTUS, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    # 1. Hi-Jump out of y=309 lava, dry Space Jump up east chamber, cruise west to col 36 shaft (x=592, y=112).
    hold(session, 1, "LEFT", reason=f"{label}_t0")
    hold(session, 6, "LEFT", "B", reason=f"{label}_r0")
    hold(session, 45, "LEFT", "B", "A", reason=f"{label}_out_lava")
    pd._fly(session, ((1140, 112),), label=f"{label}_up", fall_speed=1)
    # Fast 4-chord dry beam across top corridor (1140 -> 585): sprints on platforms + fast Space Jumps!
    st_top = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_EAST_CACTUS,
            guide=((st_top.samus_x, st_top.samus_y), (960, 112), (780, 112), (600, 120), (585, 315)),
            chords=("L+B", "L+B+A", "L+A", "L"),
            goal="region",
            goal_x=(556, 616),
            goal_y=(296, 360),
            chunk=5,
            width=72,
            per_cell=12,
            tube=120.0,
            speed_weight=16.0,
            energy_weight=6.0,
            max_frames=360,
            max_damage=120,
        ),
        label=f"{label}_top_w",
    )
    # 2. Ensure at lava surface (y>=310) in col 36 shaft.
    for _ in range(60):
        st = session.state
        if st.samus_y >= 310:
            break
        hold(session, 1, "LEFT" if st.samus_x > 596 else ("RIGHT" if st.samus_x < 576 else ""), reason=f"{label}_drop")
    # 3. Tight-tube beam across lava floor under r22 pillar (col 23..25) into morph slot floor (294, 331).
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_EAST_CACTUS,
            guide=((st.samus_x, st.samus_y), (580, 412), (496, 420), (400, 420), (336, 412), (336, 336), (294, 331)),
            chords=("L+B", "L+B+A", "L+A", "L", "R+B+A", "-"),
            goal="region",
            goal_x=(272, 308),
            goal_y=(320, 344),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=72.0,
            speed_weight=20.0,
            energy_weight=1.0,
            max_frames=260,
            max_damage=360,
        ),
        label=f"{label}_lava",
    )
    # Kill slot-tunnel 0xCFFF crawler (60 HP: 1 Ice+Wave+Spazer freezes at 10 HP -> shoot twice to shatter!).
    for _ in range(16):
        if session.state.samus_x <= 304 and session.state.facing == 4:
            break
        hold(session, 1, "LEFT", reason=f"{label}_face_slot")
    hold(session, 2, "DOWN", reason=f"{label}_crouch_slot")
    for f in range(28):
        slot_bug = any(
            200 <= e.x <= 325 and 315 <= e.y <= 365
            for e in list_enemies(session)
        )
        if not slot_bug and f >= 6:
            break
        hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_clear_slot")
    for _ in range(10):
        if is_morph(session.state.pose):
            break
        hold(session, 1, reason=f"{label}_mr")
        hold(session, 2, "DOWN", reason=f"{label}_m2")
        for _ in range(5):
            if is_morph(session.state.pose):
                break
            hold(session, 1, reason=f"{label}_mw")
    if not is_morph(session.state.pose):
        raise TimeoutError(f"{label}_morph: failed to morph: {session.state}")
    # Roll LEFT completely clear of r20 c14 overhang (x<=198, c12!) so Space Jump climbs straight up!
    last_rx, rstall = -1, 0
    for f in range(260):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_auto_res")
            continue
        if st.samus_x <= 198:
            break
        rstall = rstall + 1 if st.samus_x == last_rx else 0
        last_rx = st.samus_x
        hold(session, 1, "LEFT", "B", *(("X",) if rstall >= 12 and f % 18 == 0 else ()), reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}_roll timed out: {session.state}")
    for _ in range(180):
        if session.state.game_state == 8:
            break
        hold(session, 1, reason=f"{label}_wait_res")
    for k in range(16):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, *(("UP",) if k % 2 == 0 else ()), reason=f"{label}_unmorph_w")
    st2 = session.state
    door_cap = _tile_addr(6, 1, 80)
    spec_west = BeamSpec(
        room=ROOM_EAST_CACTUS,
        guide=((st2.samus_x, st2.samus_y), (186, 285), (156, 200), (128, 139), (72, 139), (18, 139)),
        chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "L+B+X"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 168),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=120,
        per_cell=18,
        tube=120.0,
        speed_weight=20.0,
        energy_weight=14.0,
        max_frames=320,
        max_damage=240,
    )
    return _sn_door_leg(session, (spec_west,), ROOM_WEST_CACTUS, label=f"{label}_west_door")


def play_sn_west_cactus_drop(session: ControllerSession) -> SuperMetroidState:
    """West Cactus Alley (0xD9FE -> 0xD5EC): optional dry e3 (99.6% +1 Super) top-off for Butterfly CF #1, then drop."""
    label = "sn_act5_west_cactus"
    require_room(session, ROOM_WEST_CACTUS, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 1. If we need Supers (S < 10) for Butterfly CF #1 (and have M>=10, PB>=11), bounce 0xD9FE <-> 0xDA2B
    #    on the 100% dry r10 east door ledge killing e3 (0xCFFF at (160, 74): 99.6% +1 Super drop!).
    for cyc in range(12):
        _wait_if_auto_reserve(session, label=f"{label}_ar0")
        st = session.state
        if (
            int(st.super_missiles) >= 10
            or int(st.missiles) < 10
            or int(st.power_bombs) < 11
            or (int(st.health) + int(st.reserve_health)) < 100
        ):
            break
        for _ in range(18):
            _wait_if_auto_reserve(session, label=f"{label}_ar_ld")
            if session.state.vertical_direction == 0:
                break
            hold(session, 1, reason=f"{label}_ld_top")
        # Stay at x=212..215 facing LEFT (clear of c13 ceiling, lined up for R+X hit on e3 at (160, 74))!
        for _ in range(24):
            _wait_if_auto_reserve(session, label=f"{label}_ar_p")
            st_p = session.state
            if 212 <= st_p.samus_x <= 215 and int(st_p.facing) == 4:
                break
            if st_p.samus_x < 212:
                hold(session, 1, "RIGHT", reason=f"{label}_pos_e3_r")
            elif st_p.samus_x > 215:
                hold(session, 1, "LEFT", reason=f"{label}_pos_e3_l")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_face_e3")
        e3_pos = (160, 74)
        for f in range(36):
            _wait_if_auto_reserve(session, label=f"{label}_ar_k")
            e3 = next((e for e in list_enemies(session) if e.slot == 3), None)
            if e3 is None:
                break
            e3_pos = (e3.x, e3.y)
            hold(session, 1, "R", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_kill_e3")
        # Wait 12f for +1 Super drop to finish spawn explosion, then run clear of c13 ceiling (x<=211) + spin-jump!
        for _ in range(12):
            _wait_if_auto_reserve(session, label=f"{label}_ar_sp")
            hold(session, 1, reason=f"{label}_sp_e3")
        s0 = int(session.state.super_missiles)
        for i in range(8):
            _wait_if_auto_reserve(session, label=f"{label}_ar_r0")
            hold(session, 1, "LEFT", "B", reason=f"{label}_run_e3")
            if i >= 2 and session.state.samus_x <= 211:
                break
        jh = False
        for _ in range(55):
            _wait_if_auto_reserve(session, label=f"{label}_ar_j")
            st2 = session.state
            if int(st2.super_missiles) > s0:
                break
            dx = e3_pos[0] - st2.samus_x
            h = "LEFT" if dx < -2 else ("RIGHT" if dx > 2 else "LEFT")
            want_a = (st2.vertical_direction == 0) or (
                st2.samus_y > e3_pos[1] + 2
                and (st2.vertical_direction == 1 or space_jump_want_a(st2, jh, fall_speed=1))
            )
            hold(session, 1, h, "B", *(("A",) if want_a else ()), reason=f"{label}_scoop_e3")
            jh = want_a
        if int(session.state.super_missiles) >= 10:
            break
        # Return RIGHT onto r10 east door -> 0xDA2B -> bounce straight back into 0xD9FE to respawn e3!
        for f in range(85):
            _wait_if_auto_reserve(session, label=f"{label}_ar_r")
            st2 = session.state
            if int(st2.room_id) == ROOM_EAST_CACTUS or st2.door_transition:
                wait_ordinary_room(session, ROOM_EAST_CACTUS, settle_frames=_DOOR_SETTLE, min_settle_frame=2, label=f"{label}_ec")
                break
            want_a = (st2.samus_y > 116) and (
                st2.vertical_direction == 0
                or st2.vertical_direction == 1
                or space_jump_want_a(st2, jh, fall_speed=1)
            )
            hold(
                session,
                1,
                "RIGHT",
                "B",
                *(("A",) if want_a else ()),
                *(("X",) if st2.samus_x >= 198 and st2.samus_y <= 145 and f % 5 == 0 else ()),
                reason=f"{label}_ret_ec",
            )
            jh = want_a
        if int(session.state.room_id) == ROOM_EAST_CACTUS:
            for f in range(70):
                _wait_if_auto_reserve(session, label=f"{label}_ar_l")
                st2 = session.state
                if int(st2.room_id) == ROOM_WEST_CACTUS or st2.door_transition:
                    wait_ordinary_room(session, ROOM_WEST_CACTUS, settle_frames=_DOOR_SETTLE, min_settle_frame=2, label=f"{label}_wc")
                    break
                hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_re_wc")

    # 2. Drop cleanly through r12 c8..11 -> r20 c2..7 (steering left by y>=195 to dodge e1 at (176,308)!)
    #    onto r26 c2..3 door ledge -> 0xD5EC Butterfly.
    for f in range(420):
        st = session.state
        if int(st.room_id) == ROOM_BUTTERFLY or st.door_transition:
            return wait_ordinary_room(session, ROOM_BUTTERFLY, settle_frames=_DOOR_SETTLE, label=label)
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_auto_res")
            continue
        if st.samus_y < 195:
            # Drop through r12..14 gap cols 8..11 (x=128..191, center x=160).
            if st.samus_x > 164:
                hold(session, 1, "LEFT", "B", reason=f"{label}_gap1_l")
            elif st.samus_x < 148:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_gap1_r")
            else:
                hold(session, 1, reason=f"{label}_gap1_d")
        elif st.samus_y < 352:
            # Hug left wall (c2..3, x<=52) through r20 gap cols 2..7 to land on r26 c2..3 ledge (NOT c4..8 pit!).
            if st.samus_x > 52:
                hold(session, 1, "LEFT", "B", reason=f"{label}_gap2_l")
            else:
                hold(session, 1, reason=f"{label}_gap2_d")
        else:
            if int(st.facing) != 4:
                hold(session, 1, "LEFT", reason=f"{label}_turn_l")
            elif st.samus_y > 406:
                # Safety jump back onto r26 c2..3 ledge if bumped into pit.
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_pit_hop")
            else:
                shoot = (f % 6 == 0)
                hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Butterfly door: {session.state}")


def play_sn_butterfly_west_suitless(session: ControllerSession) -> SuperMetroidState:
    """Butterfly Room (0xD5EC -> 0xD340): optional CF #1 on entry ledge, then suitless Space Jump to Plasma Spark."""
    label = "sn_act5_butterfly_west"
    require_room(session, ROOM_BUTTERFLY, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    if (
        (int(st.health) + int(st.reserve_health)) < 920
        and st.missiles >= 10
        and st.super_missiles >= 10
        and st.power_bombs >= 11
    ):
        _crystal_flash_maridia(session, label=f"{label}_cf1")
        st = session.state
    door_cap = _tile_addr(6, 1, 16)
    spec = BeamSpec(
        room=ROOM_BUTTERFLY,
        guide=((st.samus_x, st.samus_y), (170, 128), (128, 120), (88, 128), (48, 139), (18, 139)),
        chords=("-", "L", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A/L/L"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 172),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=3,
        width=120,
        per_cell=16,
        tube=110.0,
        speed_weight=10.0,
        energy_weight=4.0,
        max_frames=320,
        max_damage=120,
    )
    return _sn_door_leg(session, (spec,), ROOM_PLASMA_SPARK, label=label)


def play_sn_plasma_spark_ascent(session: ControllerSession) -> SuperMetroidState:
    """Plasma Spark Room (0xD340 -> 0xD387): fast suitless lava climb up cols 22..27 -> 100% dry Space Jump to Kassiuz."""
    label = "sn_act5_plasma_spark_up"
    require_room(session, ROOM_PLASMA_SPARK, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    # 1. Sprint west along lava floor corridor (r89..92) to the open chimney cols 22..27 (x~415)
    #    and climb straight out of $1978=948 lava into DRY air (y<=910)!
    for _ in range(260):
        st = session.state
        if st.samus_x <= 440:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_floor_w")
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_PLASMA_SPARK,
            guide=(
                (st.samus_x, st.samus_y),
                (390, 1420), (360, 1340), (420, 1280), (410, 1180),
                (392, 1080), (392, 980), (392, 900),
            ),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(344, 448),
            goal_y=(820, 912),
            chunk=4,
            width=140,
            per_cell=18,
            tube=100.0,
            speed_weight=14.0,
            energy_weight=6.0,
            max_frames=460,
            max_damage=360,
        ),
        label=f"{label}_lava_climb",
    )
    # 2. Now 100% DRY (y < $1978=948)! Fast hitless 2-stage BeamSearch up cols 22..27 -> top corridor r07 -> Kassiuz door (736, 395)!
    st2 = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_PLASMA_SPARK,
            guide=((st2.samus_x, st2.samus_y), (396, 680), (396, 420), (396, 118), (560, 114), (696, 114)),
            chords=("L+B", "R+B", "L+B+A", "R+B+A", "L+A", "R+A", "R+B+A+X"),
            goal="region",
            goal_x=(656, 720),
            goal_y=(96, 144),
            chunk=5,
            width=96,
            per_cell=14,
            tube=110.0,
            speed_weight=16.0,
            energy_weight=16.0,
            max_frames=480,
            max_damage=120,
        ),
        label=f"{label}_dry_up",
    )
    st3 = session.state
    door_cap = _tile_addr(22, 46, 64)
    spec_kass = BeamSpec(
        room=ROOM_PLASMA_SPARK,
        guide=((st3.samus_x, st3.samus_y), (672, 216), (568, 216), (568, 376), (680, 395), (748, 395)),
        chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "R+B+X", "L+B+X"),
        goal="door",
        goal_x=(724, 768),
        goal_y=(352, 420),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=110,
        per_cell=16,
        tube=110.0,
        speed_weight=16.0,
        energy_weight=16.0,
        max_frames=360,
        max_damage=120,
    )
    return _sn_door_leg(session, (spec_kass,), ROOM_KASSIUZ, label=f"{label}_drop_kass")


def play_sn_kassiuz_climb(session: ControllerSession) -> SuperMetroidState:
    """Kassiuz Room (0xD387 -> 0xD27E): emergency CF only if E<220 & R==0, then dry Space Jump climb."""
    label = "sn_act5_kassiuz_up"
    require_room(session, ROOM_KASSIUZ, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    if (
        st.health < 220
        and st.reserve_health == 0
        and st.missiles >= 10
        and st.super_missiles >= 10
        and st.power_bombs >= 11
    ):
        _crystal_flash_maridia(session, label=f"{label}_cf")
    return pd.play_kassiuz_climb(session)


def play_sn_plasma_tutorial_east(session: ControllerSession) -> SuperMetroidState:
    """Plasma Tutorial (0xD27E -> 0xD2AA): optional CF #2 on safe dry floor, then dry sprint east into Plasma Room."""
    label = "sn_act5_plasma_tut_east"
    require_room(session, ROOM_PLASMA_TUTORIAL, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    if (
        (st.health + st.reserve_health) < 520
        and st.missiles >= 10
        and st.super_missiles >= 10
        and st.power_bombs >= 11
    ):
        _crystal_flash_maridia(session, label=f"{label}_cf2")
    # Crisp single spin-jump hop over the x=87..105 Kagos (0 Kago hits, ~110f active -> saves ~85 HP entering Plasma Room!).
    for f in range(260):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_res")
            continue
        if int(st.room_id) == ROOM_PLASMA or st.door_transition:
            return wait_ordinary_room(session, ROOM_PLASMA, settle_frames=_DOOR_SETTLE, label=label)
        want_a = (62 <= st.samus_x <= 92) and (st.vertical_direction == 0 or (st.vertical_direction == 1 and st.samus_y > 106))
        shoot = st.samus_x >= 120 and (f % 5 == 0)
        hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), *(("X",) if shoot else ()), reason=f"{label}_run")
    raise TimeoutError(f"{label}: missed Plasma Room door: {session.state}")


def play_sn_plasma_pickup_and_clear(session: ControllerSession) -> SuperMetroidState:
    """Plasma Room (0xD2AA -> 0xD27E): collect Plasma Beam (wait_sn_message, auto-stacks Spazer+Plasma!), clear 6 pirates, exit west."""
    label = "sn_act5_plasma_pickup"
    require_room(session, ROOM_PLASMA, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    # 1. Descend upper shaft (cols 4..11, x~120) -> middle floor -> lower shaft (cols 12..19, x~256) -> lower floor (y>=640).
    for _ in range(420):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y >= pd.PLASMA_FLOOR_Y:
            break
        if st.samus_y < 230:
            tx = 124
        elif st.samus_y < 560:
            tx = 256
        else:
            tx = 320
        if st.samus_x < tx - 10:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_desc_r")
        elif st.samus_x > tx + 10:
            hold(session, 1, "LEFT", "B", reason=f"{label}_desc_l")
        else:
            hold(session, 1, reason=f"{label}_desc_f")
    else:
        raise TimeoutError(f"{label}: missed lower floor: {session.state}")

    # 2. Hop onto pedestal step (x>=352, y<=636).
    jump_held, held = False, 0
    for _ in range(180):
        st = session.state
        grounded = st.vertical_direction == 0
        if grounded and st.samus_y <= pd.PLASMA_STEP_Y and st.samus_x >= pd.PLASMA_HOP_X:
            break
        jump = (grounded and st.samus_x >= pd.PLASMA_HOP_X and not jump_held) or (
            jump_held and held < pd.PLASMA_HOP_FRAMES
        )
        held = held + 1 if jump else 0
        hold(session, 1, "RIGHT", *(("A",) if jump else ()), reason=f"{label}_step")
        jump_held = jump
    else:
        raise TimeoutError(f"{label}: missed pedestal step: {session.state}")

    # 3. Crack Chozo orb, grab Plasma Beam, dismiss fast Super Norfair box (wait_sn_message!).
    for f in range(240):
        if session.state.collected_beams & BEAM_PLASMA:
            break
        keys = ("R", "X") if f % 16 == 0 else ("R",) if f < 24 else ("R", "RIGHT")
        hold(session, 1, *keys, reason=f"{label}_orb")
    else:
        raise TimeoutError(f"{label}: Plasma bit 0x0008 not set: {session.state}")
    wait_sn_message(session, label=label)
    if not (session.state.equipped_beams & BEAM_PLASMA):
        raise RuntimeError(f"{label}: Plasma not equipped after pickup: beams=0x{session.state.equipped_beams:04X}")

    # 4. Zero-hit Spazer+Plasma+Wave pirate clear (based on pd.play_plasma_room_exit, eliminating all 3 -160 hits!).
    _ensure_beam(session, label=label)
    # 4a. Pirate 5 (120, 640) from pedestal floor
    pd._plasma_pirate(session, 5, label=label)
    # 4b. Climb lower shaft to middle gallery east (340, 475), kill pirate 2 (432, 464)
    pd._fly(session, ((190, None), (340, 475)), label=f"{label}_lower_shaft", fall_speed=1, recoveries=0)
    pd._plasma_pirate(session, 2, label=label)
    # 4c. Duck cleanly under p4's opening diagonal laser at x~364 (28f), then kill p4 (464, 304) hitless from x=336..352!
    if any(e.slot == 4 for e in list_enemies(session)):
        hold(session, 28, "DOWN", reason=f"{label}_p4_duck")
        _stand_if_low(session, label=f"{label}_p4_up")
    for f in range(150):
        p4 = next((e for e in list_enemies(session) if e.slot == 4), None)
        if p4 is None:
            break
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_p4_res")
            continue
        if st.samus_x > 352:
            hold(session, 1, "LEFT", "B", reason=f"{label}_p4_l")
        elif st.samus_x < 334:
            hold(session, 1, "RIGHT", reason=f"{label}_p4_r")
        elif st.facing != 8:
            hold(session, 1, "RIGHT", reason=f"{label}_p4_face")
        else:
            want_a = (st.vertical_direction == 0 and f % 26 == 0) or (st.vertical_direction == 1 and st.samus_y > 432)
            hold(session, 1, "R", *(("A",) if want_a else ()), *(("X",) if f % 6 == 0 else ()), reason=f"{label}_p4_diag")
    # 4d. Low-altitude Space Jump LEFT across lower shaft (stays y=440..470 — never overshoots up to y=260!), lands on x~175 hitless!
    _wait_if_auto_reserve(session, label=f"{label}_c_res")
    for _ in range(30):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_cl0")
            continue
        if st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_land_p4")
    jh_c = False
    for f in range(120):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_c_ar")
            continue
        if st.samus_x <= 178 and st.samus_y <= 478:
            break
        if st.vertical_direction == 0 and st.samus_x >= 325:
            # Run straight off the east ledge at x~325 into a spin-jump!
            want_a = (st.samus_x <= 338)
        else:
            # Stay at y=405..425 across the shaft: flies cleanly OVER p1's y=464 horizontal laser (+160 HP saved!)
            want_a = (st.samus_y > 418) and (
                st.vertical_direction == 0 or space_jump_want_a(st, jh_c, fall_speed=1)
            )
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason=f"{label}_cross_shaft")
        jh_c = want_a
    # Drop straight down onto west floor x~178 (NOT x=135!) shooting LEFT+X to kill pirate 1 hitless!
    for f in range(180):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_cl_res")
            continue
        if st.vertical_direction == 0 and st.samus_y >= 460:
            break
        hold(session, 1, *(("LEFT",) if st.samus_x > 180 else ()), *(("X",) if f % 5 == 0 else ()), reason=f"{label}_cross_shoot")
    _wait_if_auto_reserve(session, label=f"{label}_p1w")
    for f in range(150):
        p1 = next((e for e in list_enemies(session) if e.slot == 1), None)
        if p1 is None:
            break
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_p1_res")
            continue
        want_dir = "LEFT" if p1.x <= st.samus_x else "RIGHT"
        want_face = 4 if want_dir == "LEFT" else 8
        if int(st.facing) != want_face:
            hold(session, 1, want_dir, reason=f"{label}_p1_f")
        else:
            hold(session, 1, *(("X",) if f % 5 == 0 else ()), reason=f"{label}_p1_s")
    _wait_if_auto_reserve(session, label=f"{label}_p3w")
    # Kill pirate 3 (if it jumped east past x>220, shoot RIGHT+R; else standard pd._plasma_pirate diagonal!)
    p3 = next((e for e in list_enemies(session) if e.slot == 3), None)
    if p3 is not None and p3.x > 220:
        for f in range(180):
            p3 = next((e for e in list_enemies(session) if e.slot == 3), None)
            if p3 is None:
                break
            st = session.state
            if st.game_state == 27:
                hold(session, 1, reason=f"{label}_p3_res")
                continue
            if st.facing != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_p3_f")
            else:
                want_a = (st.vertical_direction == 0 and f % 24 == 0) or (st.vertical_direction == 1 and st.samus_y > 436)
                hold(session, 1, "R", *(("A",) if want_a else ()), *(("X",) if f % 5 == 0 else ()), reason=f"{label}_p3_s")
    else:
        pd._plasma_pirate(session, 3, diagonal=True, label=label)
    # 4e. Climb upper shaft onto the EAST top ledge (204, 128 -> lands on c12 floor at x>=196!), 1-shot p0 RIGHT
    #     with Wave+Plasma+Spazer, then Space Jump straight LEFT to exit door (67, 130) -> 0xD27E!
    _wait_if_auto_reserve(session, label=f"{label}_upw")
    for _ in range(45):
        if session.state.samus_x <= 156:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_in_shaft")
    pd._fly(session, ((152, 205),), label=f"{label}_upper_pre", fall_speed=1)
    for f in range(30):
        if not any(e.slot == 0 for e in list_enemies(session)):
            break
        hold(session, 1, "RIGHT", "R", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_p0_diag")
    pd._fly(session, ((136, 128), (64, 128)), label=f"{label}_upper_shaft", fall_speed=1)
    _wait_if_auto_reserve(session, label=f"{label}_p0w")
    for f in range(90):
        p0 = next((e for e in list_enemies(session) if e.slot == 0), None)
        if p0 is None:
            break
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_p0_ar")
            continue
        if st.vertical_direction != 0:
            hold(session, 1, *(("LEFT",) if st.samus_x > 64 else ()), *(("X",) if f % 4 == 0 else ()), reason=f"{label}_p0_air")
        elif int(st.facing) != 8:
            hold(session, 1, "RIGHT", reason=f"{label}_p0_f")
        else:
            # Wave+Plasma+Spazer pierces walls across the shaft: snipe p0 safely from the west exit ledge!
            hold(session, 1, *(("X",) if f % 5 == 0 else ()), reason=f"{label}_p0_snipe")
    if any(e.slot == 0 for e in list_enemies(session)):
        pd._plasma_pirate(session, 0, label=label)
    if session.state.samus_y > 165:
        pd._fly(session, ((136, 128), (56, 128)), label=f"{label}_retop", fall_speed=1)
    elif session.state.samus_x > 100:
        _wait_if_auto_reserve(session, label=f"{label}_ct_res")
        pd._fly(session, ((67, 130),), label=f"{label}_cross_top", fall_speed=1, recoveries=0)
    for f in range(240):
        st = session.state
        if int(st.room_id) == ROOM_PLASMA_TUTORIAL or st.door_transition:
            return wait_ordinary_room(session, ROOM_PLASMA_TUTORIAL, settle_frames=_DOOR_SETTLE, label=label)
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_ex_ar")
            continue
        if int(st.facing) != 4:
            hold(session, 1, "LEFT", reason=f"{label}_ex_fl")
        else:
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_ex_l")
    raise TimeoutError(f"{label}: missed Plasma Tutorial exit door: {session.state}")


# ---------------------------------------------------------------------------
# Segment 5D: Forgotten Highway -> Crateria East Ocean (0xD27E -> 0x94FD, ALL DRY!)
# ---------------------------------------------------------------------------


def play_sn_plasma_tutorial_west(session: ControllerSession) -> SuperMetroidState:
    """Plasma Tutorial (0xD27E -> 0xD387): Piercing Plasma Kago Fountain (net HP+ / M / S / PB top-off) -> Kassiuz!"""
    label = "sn_act5_plasma_tut_west"
    require_room(session, ROOM_PLASMA_TUTORIAL, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)

    def _need_fountain(s: SuperMetroidState) -> bool:
        target_e = min(int(s.max_health) - 24, 1075)
        target_r = min(int(s.max_reserve_health), 150)
        return (
            int(s.health) < target_e
            or int(s.reserve_health) < target_r
            or int(s.missiles) < 30
            or int(s.super_missiles) < 10
            or int(s.power_bombs) < 12
        )

    # Fast path: already maxed on E + ammo -> Space Jump straight west over Kagos!
    if not _need_fountain(session.state):
        hold(session, 1, "LEFT", reason=f"{label}_turn")
        hold(session, 14, "LEFT", "B", "A", reason=f"{label}_j0")
        jh = True
        for f in range(360):
            st = session.state
            if st.game_state == 27:
                hold(session, 1, reason=f"{label}_res")
                continue
            if int(st.room_id) == ROOM_KASSIUZ or st.door_transition:
                return wait_ordinary_room(session, ROOM_KASSIUZ, settle_frames=_DOOR_SETTLE, label=label)
            if st.samus_x > 84:
                want_j = (st.vertical_direction == 0) or (
                    st.samus_y > 92 and space_jump_want_a(st, jh, fall_speed=1)
                )
                hold(session, 1, "LEFT", "B", *(("A",) if want_j else ()), reason=f"{label}_fly")
                jh = want_j
            else:
                shoot = (f % 5 == 0)
                hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_exit")
                jh = False
        raise TimeoutError(f"{label}: missed Kassiuz door: {session.state}")

    # Piercing Spazer+Plasma+Wave 1-shot Kago Fountain (0xD27E <-> 0xD387): strictly HP-positive (~+20..+60 HP/cycle
    # once M/PB fill!) while filling M->40, PB->25, S->8+, E->1040+/1099 so Forgotten Highway cruises straight into
    # 0x94FD East Ocean meeting the full Act 5 -> Act 6 handoff contract with ZERO extra Crystal Flashes!
    # First sweep from east side (x=216 -> 130) crouch-killing all 6 Kagos on the way out to 0xD387!
    for _ in range(45):
        if session.state.game_state == 27:
            hold(session, 1, reason=f"{label}_ar_a")
            continue
        if session.state.samus_x <= 130:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_app_w")
    hold(session, 2, "DOWN", reason=f"{label}_c0")
    for f in range(20):
        if session.state.game_state == 27:
            hold(session, 1, reason=f"{label}_ar_s0")
            continue
        if not list_enemies(session):
            break
        hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sh0")
    hold(session, 12, "LEFT", reason=f"{label}_pop0")
    for f in range(85):
        st = session.state
        if st.game_state == 27:
            hold(session, 1, reason=f"{label}_ar_e0")
            continue
        if int(st.room_id) == ROOM_KASSIUZ or st.door_transition:
            wait_ordinary_room(session, ROOM_KASSIUZ, settle_frames=_DOOR_SETTLE, label=f"{label}_k0")
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_out0")
    else:
        raise TimeoutError(f"{label}: failed initial exit to Kassiuz: {session.state}")

    # Bounce 0xD387 <-> 0xD27E until E>=1095, R>=150, M>=30, S>=10, PB>=12 (strictly net HP-positive!).
    for _ in range(80):
        _wait_if_auto_reserve(session, label=f"{label}_ar_lp")
        if not _need_fountain(session.state):
            return session.state
        # 1. Re-enter 0xD27E from 0xD387 (turn RIGHT, hop onto r10 c14 step shooting blue cap RIGHT+X).
        hold(session, 1, "RIGHT", reason=f"{label}_tr")
        prev_a = False
        for f in range(55):
            st = session.state
            if st.game_state == 27:
                hold(session, 1, reason=f"{label}_ar_in")
                continue
            if int(st.room_id) == ROOM_PLASMA_TUTORIAL or st.door_transition:
                wait_ordinary_room(session, ROOM_PLASMA_TUTORIAL, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_in")
                break
            want_a = (st.vertical_direction == 0 and not prev_a and st.samus_y >= 145) or (
                st.vertical_direction == 1 and st.samus_y > 128
            )
            want_x = int(st.facing) == 8 and (f % 5 == 0)
            hold(
                session,
                1,
                "RIGHT",
                "B",
                *(("A",) if want_a else ()),
                *(("X",) if want_x else ()),
                reason=f"{label}_in_pt",
            )
            prev_a = want_a
        # 2. Walk to x>=52, crouch 2f, 1 piercing Spazer+Plasma+Wave shot wipes all 6 Kagos simultaneously!
        for _ in range(18):
            if session.state.game_state == 27:
                hold(session, 1, reason=f"{label}_ar_ld")
                continue
            if session.state.vertical_direction == 0 and session.state.samus_x >= 52:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_ld")
        hold(session, 2, "DOWN", reason=f"{label}_c")
        for f in range(20):
            if session.state.game_state == 27:
                hold(session, 1, reason=f"{label}_ar_sh")
                continue
            if not list_enemies(session):
                break
            hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sh")
        # 3. Walk right at drop-spawn pace (10f walk + sprint to x>=106 scoops all 6 drops!), open left cap, exit to 0xD387!
        hold(session, 10, "RIGHT", reason=f"{label}_pop_r")
        for _ in range(20):
            if session.state.game_state == 27:
                hold(session, 1, reason=f"{label}_ar_sw")
                continue
            if session.state.samus_x >= 106:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_swr")
        hold(session, 1, "LEFT", "B", "X", reason=f"{label}_cap_l")
        for f in range(70):
            st = session.state
            if st.game_state == 27:
                hold(session, 1, reason=f"{label}_ar_out")
                continue
            if int(st.room_id) == ROOM_KASSIUZ or st.door_transition:
                wait_ordinary_room(session, ROOM_KASSIUZ, settle_frames=_DOOR_SETTLE, min_settle_frame=4, label=f"{label}_out")
                break
            hold(session, 1, "LEFT", "B", *(("X",) if f % 8 == 7 else ()), reason=f"{label}_out_pt")
    return session.state


def play_sn_kassiuz_drop(session: ControllerSession) -> SuperMetroidState:
    """Kassiuz Room (0xD387 -> 0xD340): fast hitless searched dry descent onto r58 Plasma Spark door ledge (-59 HP!)."""
    label = "sn_act5_kassiuz_drop"
    require_room(session, ROOM_KASSIUZ, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    door_cap = _tile_addr(54, 1, 16)
    spec = BeamSpec(
        room=ROOM_KASSIUZ,
        guide=((st.samus_x, st.samus_y), (170, 260), (170, 420), (96, 560), (52, 740), (48, 907), (18, 907)),
        chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "L+B+X"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(864, 932),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=4,
        width=96,
        per_cell=14,
        tube=110.0,
        speed_weight=14.0,
        energy_weight=16.0,
        max_frames=460,
        max_damage=120,
    )
    return _sn_door_leg(session, (spec,), ROOM_PLASMA_SPARK, label=label)


def play_sn_plasma_spark_to_yoink(session: ControllerSession) -> SuperMetroidState:
    """Plasma Spark (0xD340 -> 0xD433): dry drop from Kassiuz door (r22) to Yoink door (r54 c63)."""
    label = "sn_act5_ps_to_yoink"
    require_room(session, ROOM_PLASMA_SPARK, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    # 1. Run west off Kassiuz corridor ledge into the open shaft (x~605) and drop to y>=840.
    for _ in range(260):
        st = session.state
        if st.samus_y >= 840:
            break
        tx = 605 if st.samus_y < 680 else 640
        if st.samus_x > tx + 6:
            hold(session, 1, "LEFT", "B", reason=f"{label}_drop_l")
        elif st.samus_x < tx - 6:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_drop_r")
        else:
            hold(session, 1, reason=f"{label}_drop")
    # 2. Space Jump east to Yoink door (r54 c63, x=1008, y=907).
    pd._fly(session, ((860, 880), (960, 895)), label=f"{label}_east", fall_speed=1)
    return pd._beam_exit(session, ROOM_YOINK, "RIGHT", label=label, shoot_y=(872, 924))


def play_sn_yoink_east(session: ControllerSession) -> SuperMetroidState:
    """Yoink / Maridia Map Connector (0xD433 -> 0xD2D9): recover onto west sill if airborne, Space Jump east."""
    label = "sn_act5_yoink_east"
    require_room(session, ROOM_YOINK, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    # Entry from 0xD340 can arrive airborne past c1 (x=44, y=145); land on r10 c0..1 sill (x<=30, y=139) first!
    for _ in range(36):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 146:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_land_sill")
    st = session.state
    door_cap = _tile_addr(6, 14, 16)
    spec = BeamSpec(
        room=ROOM_YOINK,
        guide=((st.samus_x, st.samus_y), (105, 112), (176, 128), (228, 136)),
        chords=("-", "L", "R", "R+B", "R+B+A", "R+A", "R+X", "R+B+X", "L+B+A"),
        goal="door",
        goal_x=(210, 256),
        goal_y=(96, 164),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=3,
        width=120,
        per_cell=16,
        tube=128.0,
        speed_weight=14.0,
        energy_weight=8.0,
        max_frames=260,
        max_damage=120,
    )
    return _sn_door_leg(session, (spec,), ROOM_THREAD_NEEDLE, label=label)


def play_sn_thread_needle_east(session: ControllerSession) -> SuperMetroidState:
    """Thread the Needle / Forgotten Highway Corridor (0xD2D9 -> 0xD30B): 2-stage dry Space Jump (Auto-Reserve safe!)."""
    label = "sn_act5_thread_needle"
    require_room(session, ROOM_THREAD_NEEDLE, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    for _ in range(16):
        if session.state.vertical_direction == 0 and session.state.facing == 8:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_ready")
    st = session.state
    # Stage 1: west entrance -> dry central hill (x=960..1080, y<=96) so any Auto-Reserve triggers safely between legs!
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_THREAD_NEEDLE,
            guide=((st.samus_x, st.samus_y), (220, 116), (480, 116), (740, 116), (940, 74), (1040, 74)),
            chords=("R+B", "R+B+A", "R+A", "R+B+X", "R+B+A+X", "L+B+A"),
            goal="region",
            goal_x=(960, 1090),
            goal_y=(48, 108),
            chunk=5,
            width=96,
            per_cell=14,
            tube=96.0,
            speed_weight=16.0,
            energy_weight=14.0,
            max_frames=460,
            max_damage=200,
        ),
        label=f"{label}_h1",
    )
    _drain_low_e_to_reserve(session, min_e=140, label=f"{label}_h2_res")
    st2 = session.state
    door_cap = _tile_addr(6, 110, 112)
    spec2 = BeamSpec(
        room=ROOM_THREAD_NEEDLE,
        guide=((st2.samus_x, st2.samus_y), (1120, 88), (1200, 132), (1440, 118), (1680, 132), (1772, 139)),
        chords=("R+B", "R+B+A", "R+A", "R+B+X", "R+B+A+X", "L+B+A"),
        goal="door",
        goal_x=(1748, 1792),
        goal_y=(96, 172),
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 8, 80.0), (door_cap, 0x1000, 0, 160.0)),
        chunk=5,
        width=96,
        per_cell=14,
        tube=96.0,
        speed_weight=16.0,
        energy_weight=14.0,
        max_frames=520,
        max_damage=200,
    )
    return _sn_door_leg(session, (spec2,), ROOM_MARIDIA_ELEV, label=f"{label}_h2")


def play_sn_maridia_elev_ascent(session: ControllerSession) -> SuperMetroidState:
    """Maridia Elevator Room (0xD30B -> 0x94CC): fast hitless searched dry Space Jump onto elevator pad (-72 HP!)."""
    label = "sn_act5_maridia_elev"
    require_room(session, ROOM_MARIDIA_ELEV, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_MARIDIA_ELEV,
            guide=((st.samus_x, st.samus_y), (172, 1380), (172, 1145), (108, 1040), (148, 860), (186, 700), (128, 683)),
            chords=("L+B", "R+B", "L+B+A", "R+B+A", "L+A", "R+A", "-"),
            goal="region",
            goal_x=(116, 140),
            goal_y=(670, 692),
            goal_grounded=True,
            chunk=4,
            width=110,
            per_cell=16,
            tube=110.0,
            speed_weight=14.0,
            energy_weight=16.0,
            max_frames=560,
            max_damage=160,
        ),
        label=f"{label}_up_pad",
    )
    # Center on elevator pad (x=128, y=683) and press UP to ride into Crateria (0x94CC).
    for _ in range(90):
        s = session.state
        if 124 <= s.samus_x <= 132 and s.vertical_direction == 0 and s.samus_y >= 676:
            break
        hold(session, 1, "RIGHT" if s.samus_x < 126 else ("LEFT" if s.samus_x > 130 else ""), reason=f"{label}_center")
    for f in range(600):
        s = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_ride_up")
        if int(s.room_id) == ROOM_FH_ELEV:
            return wait_ordinary_room(session, ROOM_FH_ELEV, settle_frames=360, label=label)
    raise TimeoutError(f"{label}: Maridia elevator did not transition to 0x94CC: {session.state}")


def play_sn_fh_elev_to_elbow(session: ControllerSession) -> SuperMetroidState:
    """Forgotten Highway Elevator (0x94CC -> 0x95A8): dry Space Jump around r07 c6..9 platform + ceiling hatch."""
    label = "sn_act5_fh_elev_to_elbow"
    require_room(session, ROOM_FH_ELEV, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    for _ in range(220):
        if read_wram_u16(session.env, 0x0E18) == 0 and session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_elev_settle")
    # Fly around r07 c6..9 platform (x=96..159, y=112) via left side x=56, then up to center x=128!
    pd._fly(session, ((56, 148), (56, 80), (128, 76)), label=f"{label}_around", fall_speed=1, timeout=360)
    # Land on r07 c6..9 platform (x=128, y=91), shoot ceiling cap UP+X, then Hi-Jump straight up through hatch!
    for _ in range(45):
        s = session.state
        if s.vertical_direction == 0 and 112 <= s.samus_x <= 144 and s.samus_y <= 98:
            break
        hold(session, 1, "RIGHT" if s.samus_x < 124 else ("LEFT" if s.samus_x > 132 else ""), reason=f"{label}_land_plat")
    hold(session, 2, "UP", reason=f"{label}_aim_up")
    hold(session, 2, "UP", "X", reason=f"{label}_open_cap")
    hold(session, 10, "UP", reason=f"{label}_cap_wait")
    for f in range(180):
        s = session.state
        if int(s.room_id) == ROOM_FH_ELBOW or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_FH_ELBOW, settle_frames=_DOOR_SETTLE, label=label)
        dx = 128 - s.samus_x
        steer = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        # Hold A continuously while rising (straight Hi-Jump reaches ceiling hatch in 22f!).
        if s.vertical_direction == 0:
            if f % 32 < 4:
                hold(session, 1, "UP", "X", reason=f"{label}_reshoot")
            else:
                hold(session, 1, *steer, "A", reason=f"{label}_takeoff")
        elif s.vertical_direction == 1:
            hold(session, 1, *steer, "A", reason=f"{label}_rise")
        else:
            hold(session, 1, *steer, reason=f"{label}_fall")
    raise TimeoutError(f"{label}: missed ceiling hatch to 0x95A8: {session.state}")


def play_sn_fh_elbow_to_crab_maze(session: ControllerSession) -> SuperMetroidState:
    """Forgotten Highway Elbow (0x95A8 -> 0x957D): dry Space Jump up-right into Crab Maze."""
    label = "sn_act5_fh_elbow"
    require_room(session, ROOM_FH_ELBOW, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    pd._fly(session, ((152, 130), (205, 130)), label=f"{label}_up", fall_speed=1)
    return pd._beam_exit(session, ROOM_CRAB_MAZE, "RIGHT", label=label, shoot_y=(96, 156))


def play_sn_crab_maze_to_kago(session: ControllerSession) -> SuperMetroidState:
    """Crab Maze (0x957D -> 0x9552): break r20 c10 & r14 c11 -> drop c36..38 -> bottom tunnel -> east shaft -> ceiling door."""
    label = "sn_act5_crab_maze"
    require_room(session, ROOM_CRAB_MAZE, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    # 1. Walk to x=168 (col 10), jump UP+X to permanently break r20 c10, run back to dry floor (x<=96),
    #    then Space Jump dry under r21 ceiling straight up through r20 c10 onto r20 c11!
    for _ in range(120):
        s = session.state
        if 164 <= s.samus_x <= 172 and s.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if s.samus_x < 168 else "LEFT", reason=f"{label}_to_c10")
    for f in range(60):
        if read_room_tile_type(session.env, 20, 10) == 0:
            break
        hold(session, 1, "A", "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_break20")
    for _ in range(90):
        s = session.state
        if s.samus_x <= 96 and s.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_dry_back")
    pd._fly(session, ((168, 370), (168, 295)), label=f"{label}_thru20", fall_speed=1, timeout=260, recoveries=0)
    # Fly through r14 c11 -> under c23..24 -> over c29..34 -> drop c36..37 straight to floor (597, 459), 0 hits!
    st_r20 = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_CRAB_MAZE,
            guide=(
                (st_r20.samus_x, st_r20.samus_y), (184, 224), (240, 150), (340, 162),
                (424, 156), (480, 104), (588, 104), (592, 260), (592, 459),
            ),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "U+X"),
            goal="region",
            goal_x=(572, 604),
            goal_y=(454, 476),
            goal_grounded=True,
            chunk=4,
            width=120,
            per_cell=16,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=16.0,
            max_frames=540,
            max_damage=40,
        ),
        label=f"{label}_top_east",
    )
    # 4a. Jump standing onto r29 c38 step (x=614..622, y<=446, where r27 c38 is open!), THEN morph!
    for f in range(120):
        s = session.state
        if s.samus_x >= 612 and s.samus_y <= 448 and s.vertical_direction == 0:
            break
        want_a = (s.vertical_direction == 0 and f % 26 < 12) or (s.vertical_direction == 1 and s.samus_y > 436)
        hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), reason=f"{label}_onto_c38")
    ensure_morph(session)
    # 4b. Roll east through r28 c39..41 -> drop c42 -> roll r30 tunnel into open c61..62 shaft (x>=980)!
    for f in range(520):
        s = session.state
        if s.samus_x >= 980:
            break
        if not is_morph(s.pose):
            ensure_morph(session)
            continue
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 32 == 0 else ()), reason=f"{label}_roll_east")
    # 5. Stand inside c61 shaft (x=980..987, y=464 on r30 c61 slope), jump straight up out of water
    #    onto dry r26 c58..60 ledge (y=395, x<=966), morph-roll LEFT through r25 gap under r24 c56..57 to x<=886!
    for f in range(60):
        s = session.state
        if not is_morph(s.pose) and s.pose not in CROUCH_POSES and s.samus_x >= 978:
            break
        if s.samus_x < 978:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_roll_c61")
        else:
            hold(session, 1, "UP", reason=f"{label}_stand_c61")
    for f in range(220):
        s = session.state
        if s.samus_x <= 966 and s.samus_y <= 402 and s.vertical_direction == 0 and not is_morph(s.pose):
            break
        if s.samus_y <= 394:
            hold(session, 1, "LEFT", "B", *(("A",) if s.vertical_direction == 1 else ()), reason=f"{label}_onto_r26")
        elif s.vertical_direction == 0:
            # Step onto r30 c61 slope (x>=982, y<=470) then clean rising-edge Hi-Jump straight up!
            if s.samus_x < 982:
                hold(session, 1, "RIGHT", reason=f"{label}_align_c61")
            else:
                hold(session, 2, reason=f"{label}_rel_a")
                hold(session, 1, "A", reason=f"{label}_jmp_c61")
        elif s.vertical_direction == 1:
            hold(session, 1, "A", *(("RIGHT",) if s.samus_x < 980 else ()), reason=f"{label}_rise_c61")
        else:
            hold(session, 1, *(("RIGHT",) if s.samus_x < 982 else ()), reason=f"{label}_fall_c61")
    ensure_morph(session)
    for f in range(120):
        s = session.state
        if s.samus_x <= 886:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_under_c56")
    _stand_if_low(session, label=f"{label}_unm_c54")
    st_e = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_CRAB_MAZE,
            guide=((st_e.samus_x, st_e.samus_y), (848, 360), (812, 336), (818, 250), (860, 170), (896, 91)),
            chords=("-", "L+B", "R+B", "L+B+A", "R+B+A", "L+A", "R+A", "L+B+A+X", "R+B+A+X"),
            goal="region",
            goal_x=(876, 914),
            goal_y=(78, 100),
            goal_grounded=True,
            chunk=4,
            width=110,
            per_cell=16,
            tube=110.0,
            speed_weight=14.0,
            energy_weight=16.0,
            max_frames=360,
            max_damage=40,
        ),
        label=f"{label}_east_up",
    )
    # 6. Land on r07 c54..57 platform (x=896, y=91), shoot ceiling cap UP+X, hold A straight up into 0x9552 Kago!
    for _ in range(50):
        s = session.state
        if s.vertical_direction == 0 and 880 <= s.samus_x <= 912 and s.samus_y <= 100:
            break
        hold(session, 1, "RIGHT" if s.samus_x < 892 else ("LEFT" if s.samus_x > 900 else ""), reason=f"{label}_land_top")
    hold(session, 2, "UP", reason=f"{label}_aim_up")
    hold(session, 2, "UP", "X", reason=f"{label}_open_cap")
    hold(session, 10, "UP", reason=f"{label}_cap_wait")
    for f in range(180):
        s = session.state
        if int(s.room_id) == ROOM_KAGO or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_KAGO, settle_frames=_DOOR_SETTLE, label=label)
        dx = 896 - s.samus_x
        steer = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        if s.vertical_direction == 0:
            if f % 32 < 4:
                hold(session, 1, "UP", "X", reason=f"{label}_reshoot")
            else:
                hold(session, 1, *steer, "A", reason=f"{label}_takeoff")
        elif s.vertical_direction == 1:
            hold(session, 1, *steer, "A", reason=f"{label}_rise")
        else:
            hold(session, 1, *steer, reason=f"{label}_fall")
    raise TimeoutError(f"{label}: missed Kago ceiling door: {session.state}")


def play_sn_kago_to_east_ocean(session: ControllerSession) -> SuperMetroidState:
    """Kago Room (0x9552 -> 0x94FD): 100% dry S-curve Space Jump ascent to East Ocean (Act 5 -> Act 6 handoff!)."""
    label = "sn_act5_kago_to_ocean"
    require_room(session, ROOM_KAGO, label)
    _ensure_beam(session, label=label)
    _stand_if_low(session, label=label)
    pd._fly(
        session,
        (
            (192, 850),
            (72, 740),
            (192, 640),
            (56, 530),
            (176, 435),
            (40, 310),
            (212, 150),
            (212, 112),
            (88, 118),
        ),
        label=f"{label}_climb",
        fall_speed=1,
        timeout=640,
        recoveries=0,
    )
    return pd._beam_exit(session, ROOM_EAST_OCEAN, "LEFT", label=label, shoot_y=(96, 152))


# ---------------------------------------------------------------------------
# Ordered route & policy row-spec export for Act 5 (0xCEFB -> 0x94FD)
# ---------------------------------------------------------------------------
# Each tuple is (rule_id, name, from_room, to_room, target, extra_meta),
# matching endgame.py:ACT68_ROW_SPECS / build_act68_route_and_policy(start_row).

_MAR_MOD = "super_metroid.routes.super_norfair_rbo.maridia"

ACT5_PRE_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_act5_tube_to_west", "Glass Tube -> West Tunnel (Blue Suit Crystal Spark prep)", "0xCEFB", "0xCF54", f"{_MAR_MOD}:play_sn_tube_to_west_tunnel", {}),
    ("sn_rbo_act5_west_to_below", "West Tunnel -> Below Spazer", "0xCF54", "0xA408", f"{_MAR_MOD}:play_sn_west_tunnel_to_below_spazer", {}),
    ("sn_rbo_act5_below_to_bat", "Below Spazer -> Bat Room", "0xA408", "0xA3DD", f"{_MAR_MOD}:play_sn_below_spazer_to_bat_room", {}),
    ("sn_rbo_act5_bat_to_red", "Bat Room -> Red Tower", "0xA3DD", "0xA253", f"{_MAR_MOD}:play_sn_bat_room_to_red_tower", {}),
    ("sn_rbo_act5_red_to_hellway", "Red Tower climb -> Hellway", "0xA253", "0xA2F7", f"{_MAR_MOD}:play_sn_red_tower_to_hellway", {}),
    ("sn_rbo_act5_hellway_to_cat", "Hellway -> Caterpillar Room", "0xA2F7", "0xA322", f"{_MAR_MOD}:play_sn_hellway_to_caterpillar", {}),
    ("sn_rbo_act5_cat_to_red_elev", "Caterpillar -> Red Brinstar Elevator", "0xA322", "0x962A", f"{_MAR_MOD}:play_sn_caterpillar_to_red_elev", {}),
    ("sn_rbo_act5_red_elev_to_kh", "Red Brinstar Elevator -> Crateria Kihunter", "0x962A", "0x948C", f"{_MAR_MOD}:play_sn_red_elev_to_kihunter", {}),
    ("sn_rbo_act5_kh_to_landing", "Crateria Kihunter -> Landing Site", "0x948C", "0x91F8", f"{_MAR_MOD}:play_sn_kihunter_to_landing_site", {}),
    ("sn_rbo_act5_landing_cs", "Landing Site (Crystal Spark Blue Suit bs=4 + 100% Gunship Refill) -> Tube", "0x91F8", "0x95D4", f"{_MAR_MOD}:play_sn_landing_site_crystal_spark_to_tube", {}),
    ("sn_rbo_act5_tube_to_red_elev_bs", "Crateria Tube -> Red Brinstar Elevator (bs=4, NO B)", "0x95D4", "0x962A", f"{_MAR_MOD}:play_sn_crateria_tube_to_red_elev_bs", {}),
    ("sn_rbo_act5_red_elev_to_cat_bs", "Red Brinstar Elevator -> Caterpillar (bs=4, NO B)", "0x962A", "0xA322", f"{_MAR_MOD}:play_sn_red_elev_to_caterpillar_bs", {}),
    ("sn_rbo_act5_cat_to_hellway", "Caterpillar (bs=4) -> Hellway", "0xA322", "0xA2F7", f"{_MAR_MOD}:play_sn_caterpillar_to_hellway", {}),
    ("sn_rbo_act5_hellway_to_red", "Hellway (bs=4) -> Red Tower", "0xA2F7", "0xA253", f"{_MAR_MOD}:play_sn_hellway_to_red_tower", {}),
    ("sn_rbo_act5_red_to_sloaters", "Red Tower drop (bs=4) -> Sloaters Recharge", "0xA253", "0xA618", f"{_MAR_MOD}:play_sn_red_tower_to_sloaters", {}),
    ("sn_rbo_act5_sloaters_heal", "Sloaters Recharge (full E, bs=4) -> Red Tower", "0xA618", "0xA253", f"{_MAR_MOD}:play_sn_sloaters_recharge_to_red_tower", {}),
    ("sn_rbo_act5_red_to_bat", "Red Tower (bs=4) -> Bat Room", "0xA253", "0xA3DD", f"{_MAR_MOD}:play_sn_red_tower_to_bat_room", {}),
    ("sn_rbo_act5_bat_to_below", "Bat Room (bs=4) -> Below Spazer", "0xA3DD", "0xA408", f"{_MAR_MOD}:play_sn_bat_room_to_below_spazer", {}),
    ("sn_rbo_act5_below_to_west", "Below Spazer (bs=4) -> West Tunnel", "0xA408", "0xCF54", f"{_MAR_MOD}:play_sn_below_spazer_to_west_tunnel", {}),
    ("sn_rbo_act5_west_to_tube", "West Tunnel (bs=4) -> Glass Tube", "0xCF54", "0xCEFB", f"{_MAR_MOD}:play_sn_west_tunnel_to_tube", {}),
)

ACT5_A_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_act5_tube_break", "Glass Tube Break (bs=4) -> Main Street", "0xCEFB", "0xCFC9", f"{_MAR_MOD}:play_sn_tube_break_to_main_street", {}),
    ("sn_rbo_act5_main_street", "Main Street Suitless Ascent (bs=4) -> Mt. Everest", "0xCFC9", "0xD0B9", f"{_MAR_MOD}:play_sn_main_street_to_everest", {}),
    ("sn_rbo_act5_everest", "Mt. Everest Ceiling Grapple (bs=4) -> Crab Shaft", "0xD0B9", "0xD1A3", f"{_MAR_MOD}:play_sn_everest_grapple_to_crab_shaft", {}),
    ("sn_rbo_act5_crab_shaft", "Crab Shaft (CF #1 keeps bs=4 -> 1099+200R) -> Aqueduct", "0xD1A3", "0xD5A7", f"{_MAR_MOD}:play_sn_crab_shaft_to_aqueduct", {}),
    ("sn_rbo_act5_aqueduct", "Aqueduct (PB + c33 GJ, bs=4) -> Botwoon Hallway", "0xD5A7", "0xD617", f"{_MAR_MOD}:play_sn_aqueduct_to_botwoon_hallway", {}),
    ("sn_rbo_act5_botwoon_hallway", "Botwoon Hallway (Blue-Suit Bottom Smash, bs=4) -> Botwoon", "0xD617", "0xD95E", f"{_MAR_MOD}:play_sn_botwoon_hallway_bluesuit", {}),
    ("sn_rbo_act5_botwoon_boss", "Botwoon Clean Fight (bs=4, S>=2) -> Botwoon E-Tank", "0xD95E", "0xD7E4", f"{_MAR_MOD}:play_sn_botwoon_boss_bluesuit", {}),
    ("sn_rbo_act5_botwoon_etank", "Botwoon E-Tank (+100 max_E -> 1199/1199, bs=4) -> Halfie Climb", "0xD7E4", "0xD913", f"{_MAR_MOD}:play_sn_botwoon_etank_to_halfie", {}),
)

ACT5_B_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_act5_halfie_climb", "Halfie Climb (suitless, bs=4) -> Colosseum", "0xD913", "0xD72A", f"{_MAR_MOD}:play_sn_halfie_climb_suitless", {}),
    ("sn_rbo_act5_colosseum_pre", "Colosseum (bs=4 -> Spike Suit fs=1 -> Maridia Recharge) -> Precious Room", "0xD72A", "0xD78F", f"{_MAR_MOD}:play_sn_colosseum_pre_draygon", {}),
    ("sn_rbo_act5_precious_to_dray", "Precious Room (Gadora, fs=1) -> Draygon Room", "0xD78F", "0xDA60", f"{_MAR_MOD}:play_sn_precious_to_draygon", {}),
    ("sn_rbo_act5_draygon_boss2", "Draygon Boss #2 (Turret Electrocution + Blue Suit + Death-CF) -> Space Jump", "0xDA60", "0xD9AA", f"{_MAR_MOD}:play_sn_draygon_boss2_bluesuit", {}),
    ("sn_rbo_act5_space_jump", "Space Jump Pickup (bs=4) -> Draygon Room", "0xD9AA", "0xDA60", f"{_MAR_MOD}:play_sn_space_jump_pickup", {}),
    ("sn_rbo_act5_draygon_exit", "Draygon Exit (BR Turret GJ, bs=4) -> Precious Room", "0xDA60", "0xD78F", f"{_MAR_MOD}:play_sn_draygon_exit_turret_gj", {}),
    ("sn_rbo_act5_precious_exit", "Precious Room Exit (bs=4) -> Colosseum", "0xD78F", "0xD72A", f"{_MAR_MOD}:play_sn_precious_exit_bluesuit", {}),
)

ACT5_CD_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_act5_colosseum_rechg", "Colosseum (Maridia Recharge + 0xD8FF ammo top-off) -> Halfie Climb", "0xD72A", "0xD913", f"{_MAR_MOD}:play_sn_colosseum_recharge_and_west", {}),
    ("sn_rbo_act5_halfie_to_ecact", "Halfie Climb Top -> East Cactus Alley", "0xD913", "0xDA2B", f"{_MAR_MOD}:play_sn_halfie_top_to_east_cactus", {}),
    ("sn_rbo_act5_east_cactus", "East Cactus Alley (dry top + slot) -> West Cactus Alley", "0xDA2B", "0xD9FE", f"{_MAR_MOD}:play_sn_east_cactus_dry", {}),
    ("sn_rbo_act5_west_cactus", "West Cactus Alley -> Butterfly Room", "0xD9FE", "0xD5EC", f"{_MAR_MOD}:play_sn_west_cactus_drop", {}),
    ("sn_rbo_act5_butterfly", "Butterfly Room (CF #1 -> 1099+200R) -> Plasma Spark", "0xD5EC", "0xD340", f"{_MAR_MOD}:play_sn_butterfly_west_suitless", {}),
    ("sn_rbo_act5_ps_ascent", "Plasma Spark Ascent -> Kassiuz Room", "0xD340", "0xD387", f"{_MAR_MOD}:play_sn_plasma_spark_ascent", {}),
    ("sn_rbo_act5_kassiuz_up", "Kassiuz Climb -> Plasma Tutorial", "0xD387", "0xD27E", f"{_MAR_MOD}:play_sn_kassiuz_climb", {}),
    ("sn_rbo_act5_ptut_east", "Plasma Tutorial East (0 CF) -> Plasma Room", "0xD27E", "0xD2AA", f"{_MAR_MOD}:play_sn_plasma_tutorial_east", {}),
    ("sn_rbo_act5_plasma_grab", "Plasma Beam Pickup (0x100F) + Clear -> Plasma Tutorial", "0xD2AA", "0xD27E", f"{_MAR_MOD}:play_sn_plasma_pickup_and_clear", {}),
    ("sn_rbo_act5_ptut_west", "Plasma Tutorial West (Piercing Plasma Kago Fountain) -> Kassiuz", "0xD27E", "0xD387", f"{_MAR_MOD}:play_sn_plasma_tutorial_west", {}),
    ("sn_rbo_act5_kassiuz_drop", "Kassiuz Drop -> Plasma Spark", "0xD387", "0xD340", f"{_MAR_MOD}:play_sn_kassiuz_drop", {}),
    ("sn_rbo_act5_ps_to_yoink", "Plasma Spark -> Yoink Connector", "0xD340", "0xD433", f"{_MAR_MOD}:play_sn_plasma_spark_to_yoink", {}),
    ("sn_rbo_act5_yoink_east", "Yoink Connector -> Thread the Needle", "0xD433", "0xD2D9", f"{_MAR_MOD}:play_sn_yoink_east", {}),
    ("sn_rbo_act5_thread_needle", "Thread the Needle -> Maridia Elevator", "0xD2D9", "0xD30B", f"{_MAR_MOD}:play_sn_thread_needle_east", {}),
    ("sn_rbo_act5_maridia_elev", "Maridia Elevator Ascent -> Forgotten Highway Elevator", "0xD30B", "0x94CC", f"{_MAR_MOD}:play_sn_maridia_elev_ascent", {}),
    ("sn_rbo_act5_fh_elev", "Forgotten Highway Elevator -> Forgotten Highway Elbow", "0x94CC", "0x95A8", f"{_MAR_MOD}:play_sn_fh_elev_to_elbow", {}),
    ("sn_rbo_act5_fh_elbow", "Forgotten Highway Elbow -> Crab Maze", "0x95A8", "0x957D", f"{_MAR_MOD}:play_sn_fh_elbow_to_crab_maze", {}),
    ("sn_rbo_act5_crab_maze", "Crab Maze -> Kago Room", "0x957D", "0x9552", f"{_MAR_MOD}:play_sn_crab_maze_to_kago", {}),
    ("sn_rbo_act5_kago_ocean", "Kago Room -> East Ocean (Act 5 -> Act 6 Handoff)", "0x9552", "0x94FD", f"{_MAR_MOD}:play_sn_kago_to_east_ocean", {}),
)

ACT5_ROW_SPECS = ACT5_PRE_ROW_SPECS + ACT5_A_ROW_SPECS + ACT5_B_ROW_SPECS + ACT5_CD_ROW_SPECS


def build_act5_route_and_policy(start_row: int) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Build ordered (route_legs, policy_rules) for Act 5 starting at ``start_row``.

    Matches ``endgame.py:build_act68_route_and_policy(start_row)`` so splicing Act 5
    onto Act 4's settled Glass Tube (0xCEFB) state is a single command.
    """
    legs: list[dict[str, object]] = []
    rules: list[dict[str, object]] = []
    for offset, (rule_id, name, from_room, to_room, target, extra) in enumerate(ACT5_ROW_SPECS):
        row = start_row + offset
        leg: dict[str, object] = {
            "row": row,
            "from_room": from_room,
            "to_room": to_room,
            "from_name": name.split(" -> ")[0],
            "to_name": name.split(" -> ")[-1],
        }
        leg.update(extra)
        legs.append(leg)
        rules.append({
            "rule_id": rule_id,
            "name": name,
            "start_row": row,
            "end_row": row,
            "from_room": from_room,
            "to_room": to_room,
            "mode": "skill",
            "target": target,
            "enabled": True,
        })
    return legs, rules

