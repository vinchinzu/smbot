"""Super Norfair v1.1 HELL Mode RBO Act 3B skills (Upper Norfair).

Complete Upper Norfair sweep starting from Act 3A's Warehouse-elevator return
into Business Center (``0xA7DE``, ``E~430/499, R=100/100, M>=25/30, S>=12/15,
PB>=12/15, items=0x1104, beams=0x1004``) and handing off to Act 4 settled in
Lava Dive Room (``0xAF14``, ``E>=500/599, R=200/200, M>=35/40, S=15/15,
PB>=18/20, items=0x7104, beams=0x1007, 0/4 bosses, $09EC==7``).

Route architecture (zero speed-block dead ends, zero Cathedral/Volcano backtracks):
- **Phase 3B-1:** Business Center -> Ice Beam (``0xA890``) -> Business Center ->
  Cathedral Entrance -> Cathedral -> Rising Tide -> Bubble Mountain (``0xACB3``).
- **Phase 3B-2:** Bubble Mountain -> Norfair Reserve Missile (``0xAC83``, +5M) ->
  Norfair Reserve Tank (``0xAC5A``, 200R + hidden +5M = 40M) + Crystal Flash
  (``499/499 HP + 200/200 R``) -> Speed Booster (``0xAD1B``) -> Wave Beam
  (``0xADDE``, ``beams=0x1007``).
- **Phase 3B-3:** Single Chamber -> Bubble Mountain -> Upper Norfair Farm
  (``0xAF72``, Wave opens blue gate ``(6,21)``) -> Green Bubbles Shaft (``0xB139``)
  -> Pre-Recharge Corridor (``0xAFCE``) -> UN Energy Recharge (``0xB026``).
- **Phase 3B-4:** Crocomire (``0xA98D``) + Crocomire E-Tank (``599/599 HP``) ->
  Post-Croc Power Bomb (``0xAADE``, 20 PB) -> Grapple Beam (``0xAC2B``,
  ``items=0x7104``) -> Grapple return loop -> UN Energy Recharge (``0xB026``).
- **Phase 3B-5:** Gamet top-off (``0xAFCE`` if ``S<15`` or ``M<35``) ->
  UN Energy Recharge (``0xB026``, ``599/599 HP``) -> Pre-Recharge East
  (``0xAFFB``, grapple bridge) -> Kronic Boost (``0xAE74``, 4 Violas = +8 PB
  + open bottom-west yellow door) -> Lava Dive Room (``0xAF14``).
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import ADDR_POWER_BOMBS, SuperMetroidState, read_wram_u8, read_wram_u16
from super_metroid.routes.controller_common import (
    beam_door_exit,
    ensure_beam_ready,
    ensure_morph,
    fast_select_weapon,
    hold,
    is_morph,
    moonwalk_steer,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    select_weapon,
    stand_fully,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.ice.fast_route import (
    _ADDR_POSE,
    _ADDR_PROJECTILES,
    _ADDR_VX,
    _ADDR_VY,
    _CHORDS_ICE_OUT,
    _CHORDS_SHELF,
    _CHORDS_SNAKE_DROP,
    _CHORDS_SNAKE_TO_ICE,
    _CHORDS_SNAKE_TUNNEL_BACK,
    _CHORDS_TUNNEL_UP,
    _collect_ice_orb,
    play_ice_acid_to_gate_mockball,
)
from super_metroid.routes.rooms.ice.gate_to_acid import (
    ICE_GATE_TO_ACID_NO_SPEED,
    _try_ice_gate_continuous_mockball,
)
from super_metroid.routes.rooms.norfair._to_bat_cave_mid import (
    BUBBLE_CLIMB_LEGS,
    _BAT_GAP_DOOR_CHORDS,
    _DIRECT_CLIMB_CHORDS,
    _DIRECT_CLIMB_GUIDE,
    _play_bat_gap_and_door_fast,
)
from super_metroid.routes.skills.beam import (
    BeamSpec,
    live_drops,
    play_beam,
    play_climb,
    play_door_leg,
    with_pumps,
)
from super_metroid.routes.rooms.norfair.lower_norfair_approach import (
    _descend_kronic_shaft,
    _pb_drops,
)
from super_metroid.routes.rooms.norfair.rising_tide import (
    play_cathedral_entrance_fast,
    play_cathedral_fast,
)
from super_metroid.routes.rooms.norfair.speed_return import (
    _BAT_CAVE_CLIMB_GUIDE,
    play_speed_hall_to_bat_cave,
)
from super_metroid.routes.rooms.norfair.to_speed import (
    play_speed_hall_to_speed_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_BAT_CAVE,
    ROOM_BUBBLE,
    ROOM_BUSINESS,
    ROOM_CATHEDRAL,
    ROOM_CATHEDRAL_ENTRANCE,
    ROOM_DOUBLE_CHAMBER,
    ROOM_ICE,
    ROOM_ICE_ACID,
    ROOM_ICE_GATE,
    ROOM_ICE_SNAKE,
    ROOM_RISING_TIDE,
    ROOM_SINGLE_CHAMBER,
    ROOM_SPEED,
    ROOM_SPEED_HALL,
    ROOM_UPPER_NORFAIR_FARM,
    ROOM_WAVE,
)
from super_metroid.routes.rooms.wave.searched import block_addr, cap_open
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

# Upper Norfair rooms not yet in KPDR room_ids.py.
ROOM_CRUMBLE_SHAFT = 0xA8F8
ROOM_CROC_SPEEDWAY = 0xA923
ROOM_CROCOMIRE = 0xA98D
ROOM_FROG_CONNECTOR = 0xAA0E
ROOM_POST_CROC = 0xAA82
ROOM_POST_CROC_PB = 0xAADE
ROOM_POST_CROC_SHAFT = 0xAB07
ROOM_POST_CROC_JUMP = 0xAB64
ROOM_DOUBLE_JUMP = 0xAB8F
ROOM_GRAPPLE_EXIT = 0xABD2
ROOM_GRAPPLE_TOP = 0xAC00
ROOM_GRAPPLE = 0xAC2B
ROOM_NORFAIR_RESERVE = 0xAC5A
ROOM_NORFAIR_RESERVE_MISS = 0xAC83
ROOM_KRONIC = 0xAE74
ROOM_LAVA_DIVE = 0xAF14
ROOM_PRE_RECHARGE = 0xAFCE
ROOM_PRE_RECHARGE_EAST = 0xAFFB
ROOM_UN_RECHARGE = 0xB026
ROOM_GREEN_BUBBLES_SHAFT = 0xB139

BEAM_ICE_MASK = 0x0002
BEAM_WAVE_MASK = 0x0001
ITEM_SPEED_MASK = 0x2000
ITEM_GRAPPLE_MASK = 0x4000

_ADDR_IFRAMES = 0x18A8
_ADDR_GRAPPLE_FN = 0x0D32
_ADDR_GRAPPLE_X = 0x0D08
_ADDR_GRAPPLE_ANG = 0x0CFA

_LOW_POSES = (29, 30, 31, 39, 40, 41, 42, 49, 50, 61, 62, 65, 121, 122)


def _tile_addr(row: int, col: int, width: int) -> int:
    return 0x10002 + 2 * (row * width + col)


def _in_door(st: SuperMetroidState, target_room: int) -> bool:
    """True when transitioning into target_room (ignores Reserve Auto-Refill gs=0x1B)."""
    return st.room_id == target_room or bool(st.door_transition) or st.game_state in (9, 10, 11)


def _drain_reserve_if_low(
    session: ControllerSession, *, min_hp: int = 55, label: str = "sn_res_drain"
) -> None:
    """If E <= min_hp with Auto-Reserve stocked, let Auto-Reserve trigger cleanly before beam_search."""
    st = session.state
    if st.health > min_hp or st.reserve_health <= 0:
        return
    # Wait grounded so Auto-Reserve (gs=0x1B) runs outside beam_search rather than pruning every branch.
    for _ in range(min_hp * 7 + 260):
        st = session.state
        if st.reserve_health == 0 and st.game_state == 8:
            return
        hold(session, 1, reason=f"{label}_wait_res")


def crystal_flash_upper_norfair(
    session: ControllerSession,
    *,
    label: str = "sn_cf_un",
    max_wait_frames: int = 4200,
) -> SuperMetroidState:
    """Trigger a Clean Crystal Flash under 10 E/s Upper Norfair HELL heat.

    Under 10 E/s heat, the ~160f PB fuse drains ~27 HP, and CF checks
    ``health <= 50`` and ``reserve_health == 0`` at blast end. Therefore we
    wait grounded+morphed until ``reserve_health == 0`` (letting Auto-Reserve
    transfer if non-zero) and ``health <= 70``, lay 1 PB, then hold exact
    ``L+R+DOWN+X`` (``$008B == 0x0470``) until full ``max_health`` and full
    ``max_reserve_health``.
    """
    st = session.state
    if st.missiles < 10 or st.super_missiles < 10 or st.power_bombs < 11:
        raise RuntimeError(
            f"{label}: insufficient ammo for CF (M={st.missiles} S={st.super_missiles} PB={st.power_bombs})"
        )
    # Morph and pre-select Power Bombs simultaneously (critical when entering at E=30..40 under 10 E/s heat!).
    for f in range(30):
        st = session.state
        if is_morph(st.pose) and st.selected_item == 3:
            break
        btns: list[str] = []
        if not is_morph(st.pose) and f % 2 == 0:
            btns.append("DOWN")
        if st.selected_item != 3 and f % 2 == 0:
            btns.append("SELECT")
        hold(session, 1, *btns, reason=f"{label}_morph_sel")
    if not is_morph(session.state.pose):
        ensure_morph(session)
    # Wait grounded and let Auto-Reserve drain if non-zero, then wait until E <= 62.
    for _ in range(max_wait_frames):
        st = session.state
        if st.game_state == 0x1B:  # Reserve Auto-Refill in progress
            hold(session, 1, reason=f"{label}_reserve_auto")
            continue
        if st.reserve_health == 0 and st.health <= 62 and st.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_wait_e")
    else:
        raise TimeoutError(f"{label}: never reached CF window (E={session.state.health}, R={session.state.reserve_health})")

    if session.state.selected_item != 3:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
    pb0 = int(session.state.power_bombs)
    for f in range(20):
        st = hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_lay_pb")
        if int(st.power_bombs) < pb0:
            break
    else:
        raise RuntimeError(f"{label}: failed to lay Power Bomb for CF: {session.state}")

    # Hold exact L+R+DOWN+X ONLY (zero other buttons!) from blast approach through full heal.
    # Release briefly on frame 1 so X isn't stuck from PB lay, then hold L+R+DOWN+X continuously.
    hold(session, 20, reason=f"{label}_fuse_wait")
    healed = False
    for f in range(520):
        st = hold(session, 1, "L", "R", "DOWN", "X", reason=f"{label}_cf_hold")
        if st.health >= st.max_health - 5 and st.reserve_health >= st.max_reserve_health:
            healed = True
            break
        if f > 210 and st.health < 55 and st.reserve_health == 0:
            raise RuntimeError(f"{label}: CF did not trigger by f={f} (E={st.health} R={st.reserve_health})")
    if not healed:
        raise TimeoutError(
            f"{label}: CF did not finish full heal (E={session.state.health}/{session.state.max_health}, "
            f"R={session.state.reserve_health}/{session.state.max_reserve_health})"
        )
    # Wait for the Crystal Flash end animation (movement_type==27 / pose 212..215) to finish cleanly.
    for _ in range(220):
        st = session.state
        if st.movement_type != 27 and st.pose not in (212, 213, 214, 215):
            break
        hold(session, 1, reason=f"{label}_cf_end")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    return session.state


# =============================================================================
# Phase 3B-1: Business Center -> Ice Beam -> Business -> Cathedral -> Bubble
# =============================================================================

def play_sn_business_elev_to_cathedral(session: ControllerSession) -> SuperMetroidState:
    """3B.01: Business Center (0xA7DE, Warehouse elevator) -> Cathedral Entrance (0xA7B3).

    Waits for the incoming Warehouse elevator to settle at ``y == 680``, drops
    right off the pad onto the east side of Business Center, shoots the blue
    Cathedral Entrance hatch ``(r54, c14)`` and sprints straight in (~0 Supers).
    """
    label = "sn_3b_business_elev_to_cathedral"
    require_room(session, ROOM_BUSINESS, label)
    if session.state.samus_y > 1800 or session.state.samus_y < 670:
        for _ in range(600):
            if session.state.samus_y == 680:
                break
            hold(session, 1, reason=f"{label}_elev_in")
        else:
            raise TimeoutError(f"{label}: incoming elevator never settled: {session.state}")
        hold(session, 1, "RIGHT", "B", reason=f"{label}_elev_heat")
    ensure_beam_ready(session, label=label)

    # Drop off the west edge of elevator pad (x~86) through the clean c7..c11 gap (x~136) onto east Cathedral ledge (x~196, y=907).
    for _ in range(160):
        st = session.state
        if st.samus_y >= 895 and st.samus_x >= 168 and st.vertical_direction == 0:
            break
        x, y = st.samus_x, st.samus_y
        if y < 695:
            target = 86   # walk off west edge of elevator pad (avoids r49 right overhang)
        elif y < 785:
            target = 136  # clean gap between r50 left ledge and r49 right overhang
        else:
            target = 196  # steer straight onto r58 right Cathedral floor
        d = "RIGHT" if x < target - 4 else ("LEFT" if x > target + 4 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")

    # Open blue Cathedral Entrance door (r54, c14) and enter 0xA7B3.
    cap_addr = _tile_addr(54, 14, 16)
    for f in range(140):
        st = session.state
        if _in_door(st, ROOM_CATHEDRAL_ENTRANCE):
            return wait_ordinary_room(session, ROOM_CATHEDRAL_ENTRANCE, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(session.env, cap_addr) >> 12) == 0
        if not cap_open_now:
            if st.samus_x > 206:
                hold(session, 1, "LEFT", reason=f"{label}_back")
                continue
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face")
                continue
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot")
        else:
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Cathedral Entrance door did not open: {session.state}")


def play_sn_business_to_ice_gate(session: ControllerSession) -> SuperMetroidState:
    """3B.01: Business Center (0xA7DE) -> Ice Beam Gate Room (0xA815, 1 Super).

    Handles both incoming Warehouse elevator descent (``y > 1800`` / ``y < 670``)
    and an already-settled elevator pad at ``y == 680``. Drops onto the r54/r58
    left ledge, opens the green door ``(r54, c01)`` with 1 Super, and sprints in.
    """
    label = "sn_3b_business_to_ice_gate"
    require_room(session, ROOM_BUSINESS, label)

    # 1. Wait for incoming Warehouse elevator descent if still riding.
    if session.state.samus_y > 1800 or session.state.samus_y < 670:
        for _ in range(600):
            if session.state.samus_y == 680:
                break
            hold(session, 1, reason=f"{label}_elev_in")
        else:
            raise TimeoutError(f"{label}: incoming elevator never settled: {session.state}")
        # First frame after stop applies accumulated elevator heat.
        hold(session, 1, "LEFT", "B", reason=f"{label}_elev_heat")

    # 2. Drop right of r50 platform (c7..c11, x~136), then fall left onto Ice Gate ledge (x~56, y=907).
    for t in range(180):
        st = session.state
        if st.samus_y >= 895 and st.samus_x <= 72 and st.vertical_direction == 0:
            break
        x, y = st.samus_x, st.samus_y
        if y < 695:
            target = 86   # walk off west edge of elevator pad
        elif y < 815:
            target = 136  # clean gap east of r50 c4..6 ledge
        else:
            target = 56   # drop west off r54 ledge onto r58 door floor
        d = "LEFT" if x > target + 4 else ("RIGHT" if x < target - 4 else None)
        sel = ("SELECT",) if (y >= 720 and st.selected_item != 2 and t % 2 == 0) else ()
        hold(session, 1, *((d, "B") if d else ()), *sel, reason=f"{label}_drop")

    # 3. Fire 1 Super LEFT from clear standoff (x in 48..72) at Ice Gate green door (r54, c01), then enter.
    s0 = int(session.state.super_missiles)
    if s0 < 1:
        raise RuntimeError(f"{label}: need >=1 Super for Ice Gate green door: {session.state}")
    cap_addr = _tile_addr(54, 1, 16)
    fired = False
    for f in range(160):
        st = session.state
        if _in_door(st, ROOM_ICE_GATE):
            return wait_ordinary_room(session, ROOM_ICE_GATE, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(session.env, cap_addr) >> 12) == 0
        if st.pose in _LOW_POSES:
            hold(session, 1, *(("UP",) if f % 2 == 0 else ("LEFT", "B")), reason=f"{label}_stand")
            continue
        if not cap_open_now and not fired:
            if st.samus_x > 74:
                hold(session, 1, "LEFT", "B", reason=f"{label}_to_lip")
                continue
            if st.samus_x < 46:
                hold(session, 1, "RIGHT", reason=f"{label}_step_back")
                continue
            if st.selected_item != 2:
                hold(session, 1, *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel")
                continue
            if st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face_l")
                continue
            st2 = hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_fire")
            if int(st2.super_missiles) < s0:
                fired = True
            continue
        if st.selected_item != 0:
            hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel")
            continue
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Ice Gate green door did not open: {session.state}")


def play_sn_ice_gate_to_acid(session: ControllerSession) -> SuperMetroidState:
    """3B.02: Ice Beam Gate Room (0xA815) -> Ice Beam Acid Room (0xA75D)."""
    label = "sn_3b_ice_gate_to_acid"
    require_room(session, ROOM_ICE_GATE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    if not _try_ice_gate_continuous_mockball(session, label):
        play_beam(
            session,
            replace(ICE_GATE_TO_ACID_NO_SPEED, no_damage=False, max_damage=120),
            label=label,
        )
    return wait_ordinary_room(session, ROOM_ICE_ACID, settle_frames=280, label=label)


def play_sn_ice_acid_to_snake(session: ControllerSession) -> SuperMetroidState:
    """3B.03: Ice Beam Acid Room (0xA75D) -> Ice Snake Room (0xA8B9) under 10 E/s heat."""
    label = "sn_3b_ice_acid_to_snake"
    require_room(session, ROOM_ICE_ACID, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    _drain_reserve_if_low(session, min_hp=110, label=f"{label}_res")
    st = session.state
    door_tile = _tile_addr(6, 1, 32)
    spec = BeamSpec(
        room=ROOM_ICE_ACID,
        guide=((st.samus_x, st.samus_y), (350, 125), (210, 125), (90, 130), (16, 139)),
        chords=(
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "L+B+l",
            "L+X", "L+B+X", "L+A+X", "L+A+B+X", "X",
        ),
        goal="door",
        goal_x=(0, 42),
        goal_y=(96, 168),
        watch=((door_tile, 0x1000),),
        reward=((door_tile, 0x1000, 0, 220.0),),
        chunk=3,
        width=220,
        per_cell=28,
        tube=95.0,
        max_damage=45,
        energy_weight=12.0,
        max_frames=240,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_ICE_SNAKE, label=label, settle_frames=260)


def play_sn_ice_snake_to_ice(session: ControllerSession) -> SuperMetroidState:
    """3B.04: Ice Snake (0xA8B9) -> Ice Beam Room (0xA890), collecting Ice Beam."""
    label = "sn_3b_ice_snake_to_ice"
    require_room(session, ROOM_ICE_SNAKE, label)
    unmorph(session)
    ensure_beam_ready(session, label=label)

    # Leg 1: climb right column into y=377 tunnel (HELL heat-safe).
    climb_spec = BeamSpec(
        room=ROOM_ICE_SNAKE,
        guide=(
            (int(session.state.samus_x), int(session.state.samus_y)),
            (216, 651), (201, 595), (213, 551), (204, 507),
            (197, 426), (204, 376), (240, 377),
        ),
        chords=tuple(dict.fromkeys(_CHORDS_SHELF + _CHORDS_TUNNEL_UP)),
        goal="region",
        goal_x=(220, 280),
        goal_y=(372, 382),
        chunk=2,
        width=360,
        per_cell=34,
        tube=48.0,
        max_frames=170,
        extra_frames=4,
        max_damage=45,
        energy_weight=12.0,
        max_drop=96,
        miss_cost=18.0,
        footing_quota=0.25,
        watch=((_ADDR_VY, 1),),
        reward=((_ADDR_POSE, 1, 49, 25.0), (_ADDR_POSE, 1, 29, 60.0), (_ADDR_POSE, 1, 30, 80.0)),
    )
    try:
        play_beam(session, climb_spec, label=f"{label}_climb")
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_ICE_SNAKE,
                guide=((int(session.state.samus_x), 651), (216, 651), (201, 595), (213, 551), (204, 507)),
                chords=_CHORDS_SHELF,
                goal="region",
                goal_x=(192, 216),
                goal_y=(504, 512),
                goal_grounded=True,
                chunk=2,
                width=360,
                per_cell=32,
                tube=64.0,
                max_frames=180,
                extra_frames=6,
                max_damage=45,
                energy_weight=15.0,
            ),
            label=f"{label}_midshelf_fb",
        )
        play_beam(
            session,
            BeamSpec(
                room=ROOM_ICE_SNAKE,
                guide=((204, 507), (197, 426), (204, 376), (240, 377)),
                chords=_CHORDS_TUNNEL_UP,
                goal="region",
                goal_x=(220, 280),
                goal_y=(372, 382),
                chunk=2,
                width=300,
                per_cell=30,
                tube=40.0,
                max_frames=150,
                extra_frames=6,
                max_damage=40,
                energy_weight=12.0,
                watch=((_ADDR_VY, 1),),
                reward=((_ADDR_POSE, 1, 49, 25.0), (_ADDR_POSE, 1, 29, 60.0), (_ADDR_POSE, 1, 30, 80.0)),
            ),
            label=f"{label}_tunnel_fb",
        )

    for _ in range(55):
        if int(session.state.samus_x) >= 292 or int(session.state.room_id) != ROOM_ICE_SNAKE:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_tunnel_roll")

    cap_ice_door = block_addr(480, 368, 32)
    here_x, here_y = int(session.state.samus_x), int(session.state.samus_y)
    door_guide = (
        ((here_x, here_y), (420, 385), (465, 395), (492, 395))
        if here_x >= 330
        else ((here_x, 377), (324, 377), (355, 372), (415, 380), (465, 395), (492, 395))
    )
    door_chords = tuple(dict.fromkeys(_CHORDS_SNAKE_TO_ICE + ("L", "R", "U", "U+R", "R+X", "R+B+X", "R+A+X")))
    play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_ICE_SNAKE,
                guide=door_guide,
                chords=door_chords,
                goal="door",
                goal_x=(468, 512),
                goal_y=(350, 415),
                chunk=3,
                width=180,
                per_cell=22,
                tube=100.0,
                speed_weight=14.0,
                max_frames=240,
                extra_frames=4,
                max_damage=105,
                energy_weight=10.0,
                **cap_open(cap_ice_door),
            ),
        ),
        ROOM_ICE,
        label=f"{label}_door",
        keep=6,
        settle_frames=260,
    )
    _collect_ice_orb(session, label=f"{label}_orb")
    return wait_sn_message(session, label=f"{label}_msg")


def play_sn_ice_to_snake(session: ControllerSession) -> SuperMetroidState:
    """3B.05: Ice Beam Room (0xA890) -> Ice Snake (0xA8B9)."""
    label = "sn_3b_ice_to_snake"
    require_room(session, ROOM_ICE, label)
    if not (session.state.collected_beams & BEAM_ICE_MASK):
        raise RuntimeError(f"{label}: Ice Beam not collected: {session.state}")
    ensure_beam_ready(session, label=label)
    cap_ice = block_addr(16, 112, 16)
    spec = BeamSpec(
        room=ROOM_ICE,
        guide=((int(session.state.samus_x), 139), (100, 139), (18, 139)),
        chords=_CHORDS_ICE_OUT,
        goal="door",
        goal_x=(0, 38),
        goal_y=(110, 160),
        chunk=3,
        width=120,
        per_cell=20,
        tube=48.0,
        max_frames=160,
        extra_frames=12,
        max_damage=45,
        speed_weight=20.0,
        watch=((_ADDR_PROJECTILES, 1), (_ADDR_VX, 1)),
        reward=(
            (cap_ice, 4096, 8, 120.0),
            (cap_ice, 4096, 0, 120.0),
            (_ADDR_VX, 1, 2, 60.0),
        ),
    )
    return play_door_leg(session, (spec,), ROOM_ICE_SNAKE, label=label, keep=6, settle_frames=260)


def play_sn_ice_snake_to_acid(session: ControllerSession) -> SuperMetroidState:
    """3B.06: Ice Snake (0xA8B9) -> Ice Acid (0xA75D) under 10 E/s heat."""
    label = "sn_3b_ice_snake_to_acid"
    require_room(session, ROOM_ICE_SNAKE, label)
    ensure_beam_ready(session, label=label)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ICE_SNAKE,
            guide=((int(session.state.samus_x), int(session.state.samus_y)), (380, 365), (320, 377), (206, 377)),
            chords=_CHORDS_SNAKE_TUNNEL_BACK,
            goal="region",
            goal_x=(198, 224),
            goal_y=(370, 386),
            chunk=2,
            width=220,
            per_cell=22,
            tube=88.0,
            max_frames=200,
            extra_frames=6,
            max_damage=85,
            energy_weight=12.0,
            reward=((_ADDR_POSE, 1, 31, 60.0), (_ADDR_POSE, 1, 56, 30.0)),
        ),
        label=f"{label}_tunnel",
    )
    # Reactive morph zig-zag drop down the 1-tile shaft: c12 (x=200) -> r33 c13 (x=216) -> r35 c12 (x=200) -> door (38,14)!
    cap_snake_acid = _tile_addr(38, 14, 32)
    env = session.env
    for f in range(260):
        st = session.state
        if _in_door(st, ROOM_ICE_ACID):
            return wait_ordinary_room(session, ROOM_ICE_ACID, settle_frames=260, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 605:
            if not is_morph(st.pose):
                ensure_morph(session)
                continue
            tx = 200 if y < 460 else (216 if y < 536 else 200)
            d = "LEFT" if x > tx + 2 else ("RIGHT" if x < tx - 2 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_drop")
        elif is_morph(st.pose):
            unmorph(session)
        else:
            cap_open_now = (read_wram_u16(env, cap_snake_acid) >> 12) == 0
            hold(session, 1, "RIGHT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: failed to exit Ice Snake to 0xA75D: {session.state}")


def play_sn_ice_acid_to_gate(session: ControllerSession) -> SuperMetroidState:
    """3B.07: Ice Acid (0xA75D) -> Ice Gate (0xA815, past closing shutter x>=1048)."""
    label = "sn_3b_ice_acid_to_gate"
    require_room(session, ROOM_ICE_ACID, label)
    ensure_beam_ready(session, label=label)
    try:
        return play_ice_acid_to_gate_mockball(session, label=label)
    except (RuntimeError, TimeoutError):
        # Fallback if pillar-2 no_damage spec rejected HELL heat.
        from super_metroid.routes.rooms.ice.fast_route import (
            _CHORDS_ACID_STAND,
            _race_tripper_mockball_through_gate,
        )
        play_beam(
            session,
            BeamSpec(
                room=ROOM_ICE_ACID,
                guide=((int(session.state.samus_x), 139), (150, 115), (200, 139), (260, 139), (306, 139)),
                chords=_CHORDS_ACID_STAND,
                goal="region",
                goal_x=(304, 312),
                goal_y=(135, 143),
                goal_grounded=True,
                chunk=3,
                width=220,
                per_cell=18,
                tube=84.0,
                max_frames=200,
                extra_frames=6,
                max_damage=45,
                energy_weight=10.0,
            ),
            label=f"{label}_pillar2",
        )
        return _race_tripper_mockball_through_gate(session, label=f"{label}_mockball")


def play_sn_ice_gate_to_business(session: ControllerSession) -> SuperMetroidState:
    """3B.08: Ice Gate (0xA815, x>=1048) -> Business Center (0xA7DE) under 10 E/s heat."""
    label = "sn_3b_ice_gate_to_business"
    require_room(session, ROOM_ICE_GATE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    cap_east = _tile_addr(38, 110, 112)
    st = session.state
    spec = BeamSpec(
        room=ROOM_ICE_GATE,
        guide=((st.samus_x, st.samus_y), (1320, 651), (1560, 651), (1745, 651), (1776, 651)),
        chords=with_pumps(("-", "R", "R+B", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "U", "U+R+B")),
        goal="door",
        goal_x=(1745, 1792),
        goal_y=(605, 670),
        chunk=3,
        width=220,
        per_cell=26,
        tube=96.0,
        speed_weight=16.0,
        max_frames=220,
        extra_frames=6,
        max_damage=85,
        energy_weight=12.0,
        **cap_open(cap_east),
    )
    return play_door_leg(session, (spec,), ROOM_BUSINESS, label=label, settle_frames=260)


def play_sn_business_ice_lip_to_cathedral(session: ControllerSession) -> SuperMetroidState:
    """3B.09: Business Center Ice lip (0xA7DE) -> Cathedral Entrance (0xA7B3)."""
    label = "sn_3b_business_to_cathedral"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    cap = cap_open(block_addr(232, 872, 16))
    spec = BeamSpec(
        room=ROOM_BUSINESS,
        guide=((st0.samus_x, st0.samus_y), (115, 842), (185, 882), (245, 907)),
        chords=with_pumps(("-", "R", "L", "R+B", "R+A", "R+B+A", "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(216, 255),
        goal_y=(875, 924),
        chunk=2,
        width=260,
        per_cell=26,
        tube=88.0,
        speed_weight=12.0,
        max_frames=190,
        extra_frames=6,
        max_damage=85,
        energy_weight=12.0,
        watch=cap["watch"],
        reward=cap["reward"],
    )
    return play_door_leg(session, (spec,), ROOM_CATHEDRAL_ENTRANCE, label=label, settle_frames=260)


def play_sn_cathedral_entrance_to_cathedral(session: ControllerSession) -> SuperMetroidState:
    """Loop 1.02: Cathedral Entrance (0xA7B3) -> Cathedral (0xA788) under 10 E/s HELL heat."""
    from super_metroid.tas.breakdown import guide_from_slice

    label = "sn_3b_cathent_to_cath"
    require_room(session, ROOM_CATHEDRAL_ENTRANCE, label)
    ensure_beam_ready(session, label=label)
    guide = guide_from_slice("hijump_4010M/A7B3", step_px=40.0)
    st = session.state
    rem_guide = ((st.samus_x, st.samus_y),) + tuple(
        pt for pt in guide[1:] if pt[0] >= st.samus_x - 20 and not (pt[0] >= 655 and pt[1] <= 220)
    ) + ((656, 210), (656, 139), (696, 139))
    spec = BeamSpec(
        room=ROOM_CATHEDRAL_ENTRANCE,
        guide=rem_guide if len(rem_guide) >= 2 else guide,
        chords=with_pumps((
            "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
            "U", "U+R", "R+B+X", "R+X", "X", "D",
        )),
        goal="region",
        goal_x=(674, 730),
        goal_y=(120, 148),
        goal_grounded=True,
        chunk=3,
        width=240,
        per_cell=26,
        tube=108.0,
        speed_weight=10.0,
        energy_weight=6.0,
        max_damage=120,
        max_frames=440,
        smooth=False,
    )
    try:
        play_beam(session, spec, label=label)
    except TimeoutError:
        from dataclasses import replace
        fb_guide = (
            (st.samus_x, st.samus_y),
            (120, 220), (180, 411), (360, 411), (540, 411),
            (656, 395), (656, 300), (656, 210), (656, 139), (696, 139),
        )
        play_beam(
            session,
            replace(
                spec,
                guide=fb_guide,
                width=260,
                tube=100.0,
                max_damage=180,
                max_frames=520,
                max_drop=96,
                miss_cost=14.0,
                footing_quota=0.25,
                segment_climbing=True,
            ),
            label=f"{label}_fb",
        )
    cap_red = _tile_addr(6, 46, 48)
    use_m = int(session.state.missiles) >= 5
    want_w = 1 if use_m else 2
    fast_select_weapon(session, want_w, label=f"{label}_sel")
    for f in range(180):
        st = session.state
        if _in_door(st, ROOM_CATHEDRAL):
            st_out = wait_ordinary_room(session, ROOM_CATHEDRAL, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, cap_red) >> 12) == 0
        if not cap_open_now:
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face")
                continue
            if st.selected_item != want_w:
                fast_select_weapon(session, want_w, label=f"{label}_resel")
                continue
            hold(session, 1, *(("X",) if f % 8 == 0 else ()), reason=f"{label}_shoot")
        else:
            if st.selected_item != 0:
                hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
                continue
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Cathedral red door did not open: {session.state}")


def play_sn_cathedral_to_rising_tide(session: ControllerSession) -> SuperMetroidState:
    """Loop 1.03: Cathedral (0xA788) -> Rising Tide (0xAFA3) under 10 E/s HELL heat (smooth=False)."""
    from super_metroid.routes.rooms.norfair.rising_tide import _HIGH_CATHEDRAL_GUIDE

    label = "sn_3b_cath_to_rising"
    require_room(session, ROOM_CATHEDRAL, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATHEDRAL,
            guide=((st0.samus_x, st0.samus_y),) + _HIGH_CATHEDRAL_GUIDE[1:],
            chords=with_pumps((
                "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
                "R+B+X", "R+X", "X", "D", "D+A", "R+D", "B+D+A/B+A/B+D+A", "U/-/U",
            )),
            goal="region",
            goal_x=(680, 722),
            goal_y=(170, 395),
            chunk=3,
            width=260,
            per_cell=28,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=120,
            max_frames=420,
            extra_frames=6,
            smooth=False,
        ),
        label=f"{label}_cross",
    )
    if is_morph(session.state.pose):
        unmorph(session)
    # Drop down east shaft (x~695) to bottom floor (y~395) and open green door (r22, c46) with 1 Super.
    if int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >=1 Super for Rising Tide green door: {session.state}")
    cap_green = _tile_addr(22, 46, 48)
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(200):
        st = session.state
        if _in_door(st, ROOM_RISING_TIDE):
            st_out = wait_ordinary_room(session, ROOM_RISING_TIDE, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        if st.samus_y < 365:
            tx = 708 if st.samus_y < 275 else 680
            d = "LEFT" if st.samus_x > tx + 6 else ("RIGHT" if st.samus_x < tx - 6 else None)
            btns = [d] if d else []
            if st.selected_item != 2 and f % 2 == 0:
                btns.append("SELECT")
            hold(session, 1, *btns, reason=f"{label}_drop")
            continue
        cap_open_now = (read_wram_u16(session.env, cap_green) >> 12) == 0
        if not cap_open_now and not fired:
            if st.samus_x > 725:
                hold(session, 1, "LEFT", reason=f"{label}_back")
                continue
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face")
                continue
            if st.selected_item != 2:
                hold(session, 1, *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel_s")
                continue
            st2 = hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_fire_s")
            if int(st2.super_missiles) < s0:
                fired = True
            continue
        if st.selected_item != 0:
            hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
            continue
        hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Rising Tide green door did not open: {session.state}")


def play_sn_rising_tide_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """3B.04: Rising Tide (0xAFA3) -> Bubble Mountain (0xACB3) via dry upper pillars (~65 HP saved vs lava)."""
    label = "sn_3b_rising_tide_to_bubble"
    require_room(session, ROOM_RISING_TIDE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    # If entering with low E (e.g. E~90..115) and stocked Auto-Reserve, sprint as far east as possible BEFORE
    # triggering Auto-Reserve so we don't waste 90+ HP standing still at the west door!
    if int(session.state.health) <= 135 and int(session.state.reserve_health) > 0:
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_RISING_TIDE,
                guide=(
                    (st0.samus_x, st0.samus_y),
                    (210, 128), (380, 118), (550, 126), (720, 124), (920, 116), (1050, 126),
                ),
                chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
                goal="region",
                goal_x=(660, 1180),
                goal_y=(70, 165),
                goal_grounded=True,
                chunk=4,
                width=160,
                per_cell=20,
                tube=135.0,
                speed_weight=16.0,
                energy_weight=10.0,
                max_damage=max(10, int(st0.health) - 8),
                max_frames=520,
                smooth=False,
            ),
            label=f"{label}_mid",
        )
        _drain_reserve_if_low(session, min_hp=65, label=f"{label}_res")
    st = session.state
    cap_east = _tile_addr(6, 78, 80)
    full_guide = (
        (210, 128), (380, 118), (550, 126), (720, 124),
        (920, 116), (1120, 126), (1248, 139),
    )
    rem_guide = ((st.samus_x, st.samus_y),) + tuple(pt for pt in full_guide if pt[0] > st.samus_x + 24)
    spec = BeamSpec(
        room=ROOM_RISING_TIDE,
        guide=rem_guide,
        chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(1215, 1280),
        goal_y=(96, 168),
        chunk=4,
        width=160,
        per_cell=20,
        tube=135.0,
        speed_weight=16.0,
        energy_weight=10.0,
        max_damage=160,
        max_frames=780,
        extra_frames=8,
        smooth=False,
        **cap_open(cap_east),
    )
    return play_door_leg(session, (spec,), ROOM_BUBBLE, label=label, keep=4, settle_frames=260)


# =============================================================================
# Phase 3B-2: Bubble -> Norfair Reserve (+2M + CF 499/499+200R) -> Speed Booster
# =============================================================================

def play_sn_bubble_to_norfair_reserve_miss(session: ControllerSession) -> SuperMetroidState:
    """3B.05: Bubble Mountain (0xACB3 from Rising Tide) -> CF #1 -> Climb + Cacatac (+2S) -> 0xAC83."""
    from super_metroid.combat.enemies.scan import list_enemies

    label = "sn_3b_bubble_to_norf_res_m"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)

    # 1. Only CF early if critically low with NO reserve (e.g. lean R=0 entry); otherwise save CF for 0xAC5A (fills 200/200 R!).
    if int(session.state.health) <= 65 and int(session.state.reserve_health) == 0 and int(session.state.missiles) >= 10 and int(session.state.super_missiles) >= 10 and int(session.state.power_bombs) >= 11:
        crystal_flash_upper_norfair(session, label=f"{label}_cf_lean")
    _drain_reserve_if_low(session, min_hp=55, label=f"{label}_pre_climb")

    # 2. Climb straight up the west side of Bubble Mountain to the top-left 0xAC83 ledge (56, 139).
    lower, _, _ = BUBBLE_CLIMB_LEGS
    play_climb(
        session,
        (replace(lower, goal_x=(48, 92), no_damage=False, max_damage=90),),
        label=f"{label}_leg1",
    )
    if session.state.samus_x < 46:
        hold(session, 6, "RIGHT", "B", reason=f"{label}_clear_save")
    st1 = session.state
    # Hop A: climb west ledges (y=395 -> 315 -> 240) and wall-kick off west wall (x=44) up above r10 overhang (x>=108, y<=138).
    mid_pt = ((108, 325),) if st1.samus_y > 355 else ()
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st1.samus_x, st1.samus_y), *mid_pt, (44, 255), (72, 200), (128, 118)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
            goal="region",
            goal_x=(108, 185),
            goal_y=(70, 138),
            chunk=2,
            width=220,
            per_cell=26,
            tube=120.0,
            lookahead_segs=2,
            speed_weight=8.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=220,
            smooth=False,
        ),
        label=f"{label}_west_kick",
    )
    # Hop B: drift left straight onto the 0xAC83 green door shelf (34..78, 139).
    for _ in range(90):
        st = session.state
        if st.samus_x <= 72 and st.samus_y >= 128 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_land_shelf")

    # 3. Fire 1 Super LEFT from (34..78, 139) at top-left green door (r6, c1) and enter 0xAC83!
    if int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >=1 Super for 0xAC83 green door: {session.state}")
    cap_addr = _tile_addr(6, 1, 32)
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(140):
        st = session.state
        if _in_door(st, ROOM_NORFAIR_RESERVE_MISS):
            st_out = wait_ordinary_room(session, ROOM_NORFAIR_RESERVE_MISS, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, cap_addr) >> 12) == 0
        if not cap_open_now and not fired:
            if st.samus_x < 46:
                hold(session, 1, "RIGHT", reason=f"{label}_step_r")
                continue
            if st.selected_item != 2:
                hold(session, 1, *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel_s")
                continue
            if st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face_l")
                continue
            st2 = hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_fire_s")
            if int(st2.super_missiles) < s0:
                fired = True
            continue
        if st.selected_item != 0:
            hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel")
            continue
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: 0xAC83 green door did not open: {session.state}")


def play_sn_norfair_reserve_miss_to_reserve(session: ControllerSession) -> SuperMetroidState:
    """3B.06: Norfair Reserve Missile Room (0xAC83) -> grab +5M (c20,r10) -> Norfair Reserve (0xAC5A)."""
    label = "sn_3b_norf_res_m_to_res"
    require_room(session, ROOM_NORFAIR_RESERVE_MISS, label)
    ensure_beam_ready(session, label=label)
    m_cap0 = int(session.state.max_missiles)

    # 1. Drop/walk left from right door (472, 139) to open Missile pack at (328, 171) (~49f, ~8 HP).
    _drain_reserve_if_low(session, min_hp=15, label=f"{label}_pre_miss")
    st = session.state
    if int(st.max_missiles) == m_cap0:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_NORFAIR_RESERVE_MISS,
                guide=((st.samus_x, st.samus_y), (400, 139), (355, 165), (328, 171)),
                chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A")),
                goal="region",
                goal_x=(288, 360),
                goal_y=(140, 200),
                goal_words=((0x09C8, 1, m_cap0 + 5),),
                chunk=3,
                width=140,
                per_cell=18,
                tube=88.0,
                speed_weight=12.0,
                energy_weight=8.0,
                max_damage=45,
                max_frames=140,
                smooth=False,
            ),
            label=f"{label}_miss",
        )
        wait_sn_message(session, label=f"{label}_miss_msg")
        # Settle grounded on the missile platform so the jump up to r5 c17 starts cleanly.
        for _ in range(20):
            if session.state.vertical_direction == 0:
                break
            hold(session, 1, reason=f"{label}_land")

    # 2. Shoot shot-block (r5, c17), morph/jump through upper passage (r2..5 c4..17), exit left to 0xAC5A.
    # Only drain R=100 if E <= 34 (door takes ~216f = ~36 HP; E~41 survives directly into 0xAC5A!).
    _drain_reserve_if_low(session, min_hp=34, label=f"{label}_pre_door")
    # Jump up and shoot LEFT at shot-block (5, 17) first, then morph-jump (chunk=2!) into the 1-tile tunnel r5 c17!
    shot_blk = _tile_addr(5, 17, 32)
    for f in range(120):
        if (read_wram_u16(session.env, shot_blk) >> 12) == 0:
            break
        st = session.state
        if st.samus_x > 336:
            hold(session, 1, "LEFT", "B", reason=f"{label}_pre_l")
        elif st.samus_x < 292:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_pre_r")
        elif st.facing != 4:
            hold(session, 1, "LEFT", reason=f"{label}_pre_face")
        elif st.vertical_direction == 0 and (f % 18) < 4:
            hold(session, 1, "A", reason=f"{label}_pre_jump")
        elif st.vertical_direction == 1:
            hold(session, 1, "A", *(("X",) if 72 <= st.samus_y <= 106 and f % 3 == 0 else ()), reason=f"{label}_pre_rise")
        else:
            hold(session, 1, *(("X",) if 72 <= st.samus_y <= 106 and f % 3 == 0 else ()), reason=f"{label}_pre_fall")
    # Settle grounded, then use chunk=2 beam leg to hit the exact 2-px 1-block morph gap at r5 c17 (y=89)!
    for _ in range(30):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_pre_land")
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_NORFAIR_RESERVE_MISS,
            guide=((st.samus_x, st.samus_y), (306, 92), (278, 89), (242, 89)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "D", "L+D", "D+A", "L+D+A"),
            goal="region",
            goal_x=(216, 266),
            goal_y=(76, 96),
            chunk=2,
            width=200,
            per_cell=26,
            tube=92.0,
            speed_weight=12.0,
            energy_weight=8.0,
            max_damage=45,
            max_frames=140,
            smooth=False,
        ),
        label=f"{label}_tunnel_in",
    )
    # Roll west through r5 tunnel until clear of c5 (x <= 66), drop to r9, unmorph, shoot blue door (1,6) -> 0xAC5A!
    cap_left = _tile_addr(6, 1, 32)
    for f in range(260):
        st = session.state
        if _in_door(st, ROOM_NORFAIR_RESERVE):
            return wait_ordinary_room(session, ROOM_NORFAIR_RESERVE, settle_frames=260, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        if x > 76:
            hold(session, 1, "LEFT", reason=f"{label}_roll_w")
            continue
        if is_morph(st.pose):
            if y < 130:
                hold(session, 1, "LEFT", reason=f"{label}_drop_w")
            else:
                unmorph(session)
            continue
        cap_open_now = (read_wram_u16(session.env, cap_left) >> 12) == 0
        if not cap_open_now and f % 5 == 0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_w")
        else:
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter_w")
    raise TimeoutError(f"{label}: failed to enter 0xAC5A after tunnel: {session.state}")


def play_sn_norfair_reserve_pickup_and_cf(session: ControllerSession) -> SuperMetroidState:
    """3B.07: Norfair Reserve (0xAC5A) -> Reserve Tank (200R) + Hidden +5M -> Crystal Flash -> 0xAC83."""
    label = "sn_3b_norf_res_cf"
    require_room(session, ROOM_NORFAIR_RESERVE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # 1. Cross 0xAC5A across the 4 upper stepping blocks (c23, c19, c15, c11 -> Chozo at (50,107)) dodging floor traps!
    _drain_reserve_if_low(session, min_hp=45, label=f"{label}_pre_res")
    r_cap0 = int(session.state.max_reserve_health)
    if r_cap0 < 200:
        st_in = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_NORFAIR_RESERVE,
                guide=((st_in.samus_x, st_in.samus_y), (376, 155), (312, 139), (248, 155), (184, 139), (120, 155), (56, 107)),
                chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "L+B+X", "L+B+A+X", "L+A+X")),
                goal="region",
                goal_x=(28, 72),
                goal_y=(80, 116),
                goal_grounded=True,
                chunk=3,
                width=200,
                per_cell=24,
                tube=135.0,
                speed_weight=22.0,
                energy_weight=4.0,
                max_damage=95,
                max_frames=260,
                smooth=False,
            ),
            label=f"{label}_to_chozo",
        )
        orb_blk = _tile_addr(7, 2, 32)
        for f in range(180):
            st = session.state
            if int(st.max_reserve_health) >= r_cap0 + 100:
                wait_sn_message(session, label=f"{label}_res_msg")
                break
            if st.game_state == 0x1B:
                hold(session, 1, reason=f"{label}_res_auto")
                continue
            orb_val = read_wram_u16(session.env, orb_blk)
            orb_cracked = (orb_val != 0xC073) or f >= 24
            if not orb_cracked:
                if st.facing != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_face_orb")
                elif int(st.samus_x) < 50:
                    hold(session, 1, "RIGHT", reason=f"{label}_back_orb")
                elif st.pose not in _LOW_POSES:
                    hold(session, 1, "DOWN", reason=f"{label}_crouch_orb")
                else:
                    hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_orb")
            else:
                if st.pose in _LOW_POSES:
                    hold(session, 1, "UP", reason=f"{label}_stand_orb")
                else:
                    hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_grab_res")
        else:
            raise TimeoutError(f"{label}: failed to collect Norfair Reserve: {session.state}")

    # 1b. Drop from Chozo (50, 107) straight to (120, 219) and break+grab hidden Missile (11, 7) (+5 max M).
    m_cap0 = int(session.state.max_missiles)
    hid_blk = _tile_addr(11, 7, 32)
    init_hid = read_wram_u16(session.env, hid_blk)
    a_prev = False
    for f in range(220):
        st = session.state
        if int(st.max_missiles) > m_cap0:
            wait_sn_message(session, label=f"{label}_hid_msg")
            break
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_hid_res")
            continue
        x = int(st.samus_x)
        if abs(x - 120) > 4:
            hold(session, 1, "RIGHT" if x < 120 else "LEFT", *(("B",) if abs(x - 120) > 16 else ()), reason=f"{label}_align_hid")
            a_prev = False
            continue
        if read_wram_u16(session.env, hid_blk) == init_hid:
            if int(st.samus_y) <= 175:
                # Standing right ON TOP of (11,7): hop + shoot DOWN to break it and fall right into the Missile!
                if st.vertical_direction == 0 and not a_prev:
                    hold(session, 1, "A", reason=f"{label}_hop_hid")
                    a_prev = True
                else:
                    hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_hid_d")
                    a_prev = False
            else:
                hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_hid")
                a_prev = False
        elif st.vertical_direction == 0 and not a_prev:
            hold(session, 1, "A", reason=f"{label}_jump_hid")
            a_prev = True
        elif st.vertical_direction == 1:
            hold(session, 1, "A", reason=f"{label}_rise_hid")
            a_prev = True
        else:
            hold(session, 1, reason=f"{label}_fall_hid")
            a_prev = False
    else:
        raise TimeoutError(f"{label}: failed to collect hidden missile in 0xAC5A: {session.state}")

    # 2. Trigger Crystal Flash #1 right here with max_reserve==200 -> FULL max_E + 200/200 R!!
    if (
        int(session.state.reserve_health) < int(session.state.max_reserve_health)
        and int(session.state.missiles) >= 10
        and int(session.state.super_missiles) >= 10
        and int(session.state.power_bombs) >= 11
    ):
        crystal_flash_upper_norfair(session, label=f"{label}_cf1")

    # 3. Hop east across upper stepping stones (c11, c15, c19, c23) -> exit blue door (r6, c30) to 0xAC83.
    st = session.state
    cap_right = _tile_addr(6, 30, 32)
    spec = BeamSpec(
        room=ROOM_NORFAIR_RESERVE,
        guide=((st.samus_x, st.samus_y), (184, 139), (248, 155), (312, 139), (376, 155), (484, 139)),
        chords=with_pumps(("-", "R", "L", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(462, 512),
        goal_y=(96, 168),
        chunk=3,
        width=180,
        per_cell=22,
        tube=135.0,
        speed_weight=22.0,
        energy_weight=4.0,
        max_damage=120,
        max_frames=380,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_right),
    )
    return play_door_leg(session, (spec,), ROOM_NORFAIR_RESERVE_MISS, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_norfair_reserve_miss_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """3B.08: Norfair Reserve Missile Room (0xAC83) -> Bubble Mountain top-left (0xACB3)."""
    label = "sn_3b_norf_res_m_to_bubble"
    require_room(session, ROOM_NORFAIR_RESERVE_MISS, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    shot_blk = _tile_addr(5, 17, 32)
    cap_right = _tile_addr(6, 30, 32)
    spec = BeamSpec(
        room=ROOM_NORFAIR_RESERVE_MISS,
        guide=(
            (st.samus_x, st.samus_y),
            (72, 118), (92, 76), (175, 76), (262, 82), (288, 86),
            (325, 115), (410, 139), (478, 139),
        ),
        chords=with_pumps((
            "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
            "D", "R+D", "D+A", "R+D+A", "U", "R+U", "X", "R+X", "R+B+X", "R+A+X",
        )),
        goal="door",
        goal_x=(462, 512),
        goal_y=(96, 168),
        watch=((shot_blk, 0x1000), (cap_right, 0x1000)),
        reward=((shot_blk, 0x1000, 0, 220.0), (cap_right, 0x1000, 0, 220.0)),
        chunk=3,
        width=220,
        per_cell=24,
        tube=96.0,
        speed_weight=14.0,
        energy_weight=8.0,
        max_damage=95,
        max_frames=340,
        extra_frames=6,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_BUBBLE, label=label, keep=4, settle_frames=260)


def play_sn_bubble_top_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """3B.09: Bubble Mountain top-left (0xACB3) -> Cacatac (+2S if S<2) -> Bat Cave (0xB07A, 1S)."""
    from super_metroid.combat.enemies.scan import list_enemies

    label = "sn_3b_bubble_top_to_bat_cave"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)

    # 1. Cross Gap-1 from top-left ledge (39, 139) onto central pillar top (248..322, 115..165).
    st0 = session.state
    need_s = int(st0.super_missiles) < 2
    if int(st0.samus_x) < 245:
        if st0.equipped_items & ITEM_GRAPPLE_MASK:
            # Clear the 0xCFFF Cacatac on central pillar (272, 145) with Wave+Spazer before swinging!
            for f in range(18):
                hold(session, 1, "RIGHT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_pre_shoot")
            for _ in range(14):
                if int(session.state.samus_x) <= 44:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_realign")
            # Fast reactive UP-reel Grapple Jump across r02 c9..11 straight onto central pillar top (284, 139)!
            _grapple_swing_east(
                session,
                jump_x=58,
                fire_x=72,
                jump_hold=6,
                rel_dx=24,
                max_sw=30,
                launch_f=28,
                reel_btn="UP",
                label=f"{label}_pillar_gr",
            )
            for _ in range(40):
                if session.state.vertical_direction == 0:
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_pillar_land")
            ensure_beam_ready(session, label=label)
        else:
            pillar_spec = BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st0.samus_x, st0.samus_y), (115, 118), (195, 155), (246, 220), (228, 155), (272, 145)),
                chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A")),
                goal="region",
                goal_x=(248, 322),
                goal_y=(115, 165),
                goal_grounded=need_s,
                chunk=3,
                width=200,
                per_cell=24,
                tube=120.0,
                speed_weight=10.0,
                energy_weight=6.0,
                max_damage=75,
                max_frames=220,
                smooth=False,
            )
            play_beam(session, pillar_spec, label=f"{label}_pillar")

    # 2. If S < 2 (post-CF), kill the 100%-Super-drop Cacatac (0xCFFF) right on this pillar (+2 S)!
    if int(session.state.super_missiles) < 2:
        st = session.state
        cacatac = next((e for e in list_enemies(session) if e.enemy_id == 0xCFFF and e.hp > 0), None)
        if cacatac is not None:
            hp_addr = 0x0F8C + 0x40 * cacatac.slot
            want_s = int(st.super_missiles) + 1
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_BUBBLE,
                    guide=((st.samus_x, st.samus_y), (285, 152), (268, 145)),
                    chords=("-", "L", "R", "X", "L+X", "R+X", "D+X", "L+A+X", "R+A+X", "A", "R+A", "L+A", "R+B", "R+B+X"),
                    goal_x=(240, 328),
                    goal_y=(105, 172),
                    goal_words=((0x09CA, 1, want_s),),
                    watch=((hp_addr, 1), (0x0CCE, 2)),
                    reward=((hp_addr, 1, 0, 120.0), (0x09CA, 1, want_s, 300.0)),
                    width=140,
                    per_cell=20,
                    chunk=2,
                    max_frames=190,
                    tube=64.0,
                    max_damage=75,
                    energy_weight=6.0,
                    smooth=False,
                ),
                label=f"{label}_cacatac",
            )

    # 3. Jump Gap-2 right, open top-right green door (r6, c30) with 1 Super, enter Bat Cave (0xB07A).
    if int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >=1 Super for Bat Cave door: {session.state}")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    st = session.state
    entry_s = int(st.super_missiles)
    door_tile = _tile_addr(6, 30, 32)
    run_pt = ((298, 139),) if st.samus_x < 292 else ()
    gap_spec = BeamSpec(
        room=ROOM_BUBBLE,
        guide=((st.samus_x, st.samus_y), *run_pt, (350, 110), (410, 122), (455, 139), (496, 139)),
        chords=with_pumps(_BAT_GAP_DOOR_CHORDS),
        goal="door",
        goal_x=(460, 512),
        goal_y=(96, 168),
        need=((0x09CA, 1, entry_s), (0x09CA, 1, entry_s - 1)),
        watch=((door_tile, 0x1000), (0x09CA, 1), (0x09D2, 1), (0x0CCE, 2)),
        reward=((door_tile, 0x1000, 8, 200.0), (door_tile, 0x1000, 0, 320.0)),
        chunk=2,
        width=220,
        per_cell=26,
        tube=96.0,
        speed_weight=14.0,
        energy_weight=8.0,
        max_damage=75,
        max_frames=180,
        extra_frames=6,
        smooth=False,
    )
    st_out = play_door_leg(session, (gap_spec,), ROOM_BAT_CAVE, label=f"{label}_door", keep=6, settle_frames=260)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    return st_out


def play_sn_bat_cave_to_speed_hall(session: ControllerSession) -> SuperMetroidState:
    """3B.10: Bat Cave (0xB07A) -> Speed Booster Hall (0xACF0) under 10 E/s heat."""
    label = "sn_3b_bat_cave_to_speed_hall"
    require_room(session, ROOM_BAT_CAVE, label)
    ensure_beam_ready(session, label=label)
    b1 = _tile_addr(17, 9, 16)
    b2 = _tile_addr(10, 10, 16)
    door_tile = _tile_addr(6, 14, 16)
    base_chords = with_pumps((
        "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
        "U+X", "U+A", "U+A+X", "U+R+A+X", "r+R+B+X", "r+R+A+X", "r+R+B+A+X",
        "R+X", "R+B+X", "R+A+X", "X",
    ))
    door = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=_BAT_CAVE_CLIMB_GUIDE,
        chords=base_chords,
        goal="door",
        goal_x=(195, 255),
        goal_y=(88, 170),
        watch=((b1, 0x1000), (b2, 0x1000), (door_tile, 0x1000), (0x0CCE, 16)),
        reward=((b1, 0x1000, 0, 260.0), (b2, 0x1000, 0, 260.0), (door_tile, 0x1000, 0, 220.0)),
        chunk=3,
        width=220,
        per_cell=26,
        tube=88.0,
        max_drop=72,
        miss_cost=16.0,
        speed_weight=16.0,
        energy_weight=8.0,
        max_damage=75,
        max_frames=260,
        extra_frames=9,
        smooth=False,
    )
    return play_door_leg(session, (door,), ROOM_SPEED_HALL, label=label, keep=6, settle_frames=260)


def play_sn_speed_hall_to_speed(session: ControllerSession) -> SuperMetroidState:
    """3B.11: Speed Booster Hall (0xACF0) -> Speed Booster Room (0xAD1B)."""
    return play_speed_hall_to_speed_room(session)


def play_sn_speed_pickup_to_hall(session: ControllerSession) -> SuperMetroidState:
    """3B.12: Speed Booster Room (0xAD1B) -> collect Speed Booster (0x2000) -> Speed Hall (0xACF0)."""
    label = "sn_3b_speed_pickup_to_hall"
    require_room(session, ROOM_SPEED, label)
    ensure_beam_ready(session, label=label)
    if not (session.state.collected_items & ITEM_SPEED_MASK):
        orb_tile = _tile_addr(6, 11, 16)
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_SPEED,
                guide=((st0.samus_x, st0.samus_y), (110, 128), (150, 118), (180, 118)),
                chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
                goal="item",
                goal_items=ITEM_SPEED_MASK,
                goal_x=(120, 220),
                goal_y=(60, 160),
                watch=((orb_tile, 0x1000),),
                reward=((orb_tile, 0x1000, 0, 180.0),),
                chunk=2,
                width=160,
                per_cell=22,
                tube=85.0,
                speed_weight=14.0,
                max_damage=45,
                max_frames=130,
                smooth=False,
            ),
            label=f"{label}_grab",
        )
        wait_sn_message(session, label=f"{label}_msg")

    st = session.state
    spec = BeamSpec(
        room=ROOM_SPEED,
        guide=((st.samus_x, st.samus_y), (110, 139), (56, 139), (18, 139)),
        chords=with_pumps(("-", "L", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal="door",
        goal_x=(0, 38),
        goal_y=(110, 165),
        chunk=2,
        width=160,
        per_cell=22,
        tube=95.0,
        speed_weight=16.0,
        max_damage=45,
        max_frames=160,
        extra_frames=8,
        smooth=False,
        **cap_open(_tile_addr(6, 1, 16), 200.0),
    )
    return play_door_leg(session, (spec,), ROOM_SPEED_HALL, label=f"{label}_exit", keep=6, settle_frames=260)


def play_sn_speed_hall_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """3B.13: Speed Booster Hall (0xACF0) -> Bat Cave (0xB07A) via Speed Booster dash."""
    return play_speed_hall_to_bat_cave(session)


def play_sn_bat_cave_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """3B.14: Bat Cave (0xB07A) -> Bubble Mountain (0xACB3) fast descent under 10 E/s heat."""
    label = "sn_3b_bat_cave_to_bubble"
    require_room(session, ROOM_BAT_CAVE, label)
    ensure_beam_ready(session, label=label)
    b1 = _tile_addr(10, 10, 16)
    b2 = _tile_addr(17, 9, 16)
    st = session.state
    chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
        "D", "D+X", "D+L", "D+R", "D+L+X", "D+R+X", "L+X", "R+X", "X", "U", "U+L",
    ))
    shaft_guide = (
        ((st.samus_x, st.samus_y), (136, 128), (168, 139), (168, 175), (160, 225), (152, 255), (152, 315), (144, 355))
        if (st.samus_y > 142 and st.samus_x < 132)
        else ((st.samus_x, st.samus_y), (168, 139), (168, 175), (160, 225), (152, 255), (152, 315), (144, 355))
    )
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BAT_CAVE,
            guide=shaft_guide,
            chords=chords,
            goal="region",
            goal_x=(124, 176),
            goal_y=(355, 405),
            watch=((b1, 0x1000), (b2, 0x1000), (0x0CCE, 16)),
            reward=((b1, 0x1000, 0, 240.0), (b2, 0x1000, 0, 280.0)),
            chunk=3,
            width=180,
            per_cell=22,
            tube=84.0,
            speed_weight=14.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=180,
            smooth=False,
        ),
        label=f"{label}_shaft",
    )
    st = session.state
    door_chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
        "L+X", "L+B+X", "L+A+X", "L+B+A+X", "X", "U", "U+L", "U+L+B",
    ))
    door = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=((st.samus_x, st.samus_y), (112, 376), (80, 362), (46, 392), (19, 395)),
        chords=door_chords,
        goal="door",
        goal_x=(10, 38),
        goal_y=(380, 412),
        chunk=2,
        width=160,
        per_cell=22,
        tube=76.0,
        speed_weight=16.0,
        energy_weight=10.0,
        max_damage=65,
        max_frames=140,
        smooth=False,
        **cap_open(block_addr(16, 368, 16)),
    )
    return play_door_leg(session, (door,), ROOM_BUBBLE, label=f"{label}_door", keep=6, settle_frames=260)


# =============================================================================
# Phase 3B-3 (Loop 2): Bubble -> Wave Beam (0x1007) -> 0xAF72 -> 0xB139 -> 0xB026
# =============================================================================

def play_sn_bubble_top_left_to_single_chamber(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.01: Bubble Mountain top-left (0xACB3) -> Single Chamber (0xAD5E, blue door)."""
    label = "sn_3b_bubble_tl_to_single"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)

    # 1. Cross Gap-1 from top-left sill (x~39, y~145) over central pillar top (x=270..335, y<=155).
    # Note: e6 (0xD63F) flies up-left toward (76,116) around f=31; low energy_weight lets beam
    # ride the -10 HP knockback arc straight onto the central pillar (273,139) in ~68f!
    if int(session.state.samus_x) < 260:
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st0.samus_x, st0.samus_y), (80, 96), (175, 108), (285, 139)),
                chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A")),
                goal="region",
                goal_x=(268, 335),
                goal_y=(70, 155),
                chunk=3,
                width=220,
                per_cell=28,
                tube=160.0,
                speed_weight=14.0,
                energy_weight=0.0,
                max_damage=45,
                max_frames=120,
                smooth=False,
            ),
            label=f"{label}_gap1",
        )

    # 2. Jump right off pillar top into east chute and drop straight into mid-right blue door (r22, c30 -> 0xAD5E).
    st = session.state
    cap_sc = _tile_addr(22, 30, 32)
    spec = BeamSpec(
        room=ROOM_BUBBLE,
        guide=((st.samus_x, st.samus_y), (325, 128), (370, 210), (395, 340), (425, 395), (492, 395)),
        chords=with_pumps(("-", "R", "L", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(460, 512),
        goal_y=(352, 420),
        chunk=3,
        width=180,
        per_cell=22,
        tube=125.0,
        speed_weight=14.0,
        energy_weight=8.0,
        max_damage=95,
        max_frames=200,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_sc),
    )
    return play_door_leg(session, (spec,), ROOM_SINGLE_CHAMBER, label=f"{label}_door", keep=4, settle_frames=260)


def play_sn_single_to_double_chamber(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.02: Single Chamber (0xAD5E) -> Double Chamber (0xADAD, 5M or 1S red door)."""
    from super_metroid.routes.rooms.wave.single_to_double import _SC_DROP, _SC_RED_CAP

    label = "sn_3b_single_to_double"
    require_room(session, ROOM_SINGLE_CHAMBER, label)
    if session.state.missiles < 5 and session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=5M or >=1S for Double Chamber red door: {session.state}")
    ensure_beam_ready(session, label=label)

    # 1. Drop to lower shaft (x~54, y~325).
    st0 = session.state
    play_beam(
        session,
        replace(
            _SC_DROP,
            guide=((st0.samus_x, st0.samus_y),) + _SC_DROP.guide[1:],
            no_damage=False,
            max_damage=75,
            smooth=False,
        ),
        label=f"{label}_drop",
    )

    # 2. Cross crumble bridge onto solid red-door lip (x in 192..220, y=395), open red door (r22, c14) with 1S or 5M.
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_SINGLE_CHAMBER,
            guide=((st1.samus_x, st1.samus_y), (68, 375), (135, 378), (206, 395)),
            chords=with_pumps(("-", "R", "L", "R+B", "A", "R+A", "R+B+A")),
            goal="region",
            goal_x=(194, 222),
            goal_y=(375, 406),
            goal_grounded=True,
            chunk=2,
            width=180,
            per_cell=22,
            tube=96.0,
            speed_weight=14.0,
            energy_weight=8.0,
            max_damage=65,
            max_frames=160,
            smooth=False,
        ),
        label=f"{label}_approach",
    )
    use_super = int(session.state.super_missiles) >= 1
    want_w = 2 if use_super else 1
    fast_select_weapon(session, want_w, label=f"{label}_sel_w")
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_DOUBLE_CHAMBER):
            st_out = wait_ordinary_room(session, ROOM_DOUBLE_CHAMBER, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, _SC_RED_CAP) >> 12) == 0
        if not cap_open_now:
            if st.samus_x > 214:
                hold(session, 1, "LEFT", reason=f"{label}_back")
                continue
            if st.samus_x < 194:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_fwd")
                continue
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
                continue
            if st.selected_item != want_w:
                fast_select_weapon(session, want_w, label=f"{label}_resel")
                continue
            hold(session, 1, *(("X",) if f % 8 == 0 else ()), reason=f"{label}_shoot_door")
        else:
            if st.selected_item != 0:
                hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
                continue
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Double Chamber red door did not open: {session.state}")


def play_sn_double_to_wave(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.03: Double Chamber (0xADAD) -> Wave Beam Room (0xADDE) under 10 E/s HELL heat."""
    from super_metroid.routes.rooms.wave.double_to_wave import (
        _DC_RED_CAP,
        _DC_SILL,
        _GATE_BLOCKS,
    )

    label = "sn_3b_double_to_wave"
    require_room(session, ROOM_DOUBLE_CHAMBER, label)
    if session.state.missiles < 5 and session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=5M or >=1S for Wave hatch: {session.state}")
    ensure_beam_ready(session, label=label)

    # 1. Cross floating platforms, shoot blue gate switch (r5, c25) with R+X, and grab Double Chamber Missile (+5M)!
    st0 = session.state
    m_cap0 = int(st0.max_missiles)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_DOUBLE_CHAMBER,
            guide=((st0.samus_x, st0.samus_y), (140, 139), (260, 139), (375, 139), (435, 139), (504, 155)),
            chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "R+r+X", "A+r+X", "r+X")),
            goal="region",
            goal_x=(470, 540),
            goal_y=(115, 190),
            goal_words=((0x09C8, 1, m_cap0 + 5),),
            chunk=3,
            width=220,
            per_cell=26,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=8.0,
            max_damage=95,
            max_frames=260,
            smooth=False,
            **cap_open(_GATE_BLOCKS[3]),
        ),
        label=f"{label}_miss",
    )
    wait_sn_message(session, label=f"{label}_miss_msg")

    st2 = session.state
    play_beam(
        session,
        replace(
            _DC_SILL,
            guide=((st2.samus_x, st2.samus_y),) + tuple(p for p in _DC_SILL.guide[1:] if p[0] >= st2.samus_x - 16),
            no_damage=False,
            max_damage=115,
            width=260,
            per_cell=26,
            tube=130.0,
            max_frames=320,
            need=(),
            goal_words=(),
            smooth=False,
        ),
        label=f"{label}_sill",
    )

    # 4. Open Wave red hatch (r6, c62) with 5 Missiles (prefer saving Supers!) or 1 Super and enter 0xADDE.
    want_w = 1 if int(session.state.missiles) >= 5 else 2
    fast_select_weapon(session, want_w, label=f"{label}_sel_w")
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_WAVE):
            st_out = wait_ordinary_room(session, ROOM_WAVE, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, _DC_RED_CAP) >> 12) == 0
        if not cap_open_now:
            if st.samus_x > 982:
                hold(session, 1, "LEFT", reason=f"{label}_back")
                continue
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
                continue
            if st.selected_item != want_w:
                fast_select_weapon(session, want_w, label=f"{label}_resel")
                continue
            hold(session, 1, *(("X",) if f % 8 == 0 else ()), reason=f"{label}_shoot_door")
        else:
            if st.selected_item != 0:
                hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
                continue
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Wave red door did not open: {session.state}")


def play_sn_wave_pickup_to_double(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.04: Wave Beam Room (0xADDE) -> collect Wave Beam (0x0001) -> Double Chamber (0xADAD)."""
    from super_metroid.routes.rooms.wave.wave_to_double import play_wave_to_double_chamber_searched

    label = "sn_3b_wave_pickup_to_double"
    require_room(session, ROOM_WAVE, label)
    ensure_beam_ready(session, label=label)
    if not (session.state.collected_beams & BEAM_WAVE_MASK):
        orb_tile = _tile_addr(6, 11, 16)
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_WAVE,
                guide=((st0.samus_x, st0.samus_y), (110, 128), (155, 118), (185, 118)),
                chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
                goal="region",
                goal_words=((0x09A8, 1, int(st0.collected_beams) | BEAM_WAVE_MASK),),
                goal_x=(120, 220),
                goal_y=(60, 160),
                watch=((orb_tile, 0x1000),),
                reward=((orb_tile, 0x1000, 0, 180.0),),
                chunk=2,
                width=160,
                per_cell=22,
                tube=85.0,
                speed_weight=14.0,
                max_damage=45,
                max_frames=130,
                smooth=False,
            ),
            label=f"{label}_grab",
        )
        wait_sn_message(session, label=f"{label}_msg")
    return play_wave_to_double_chamber_searched(session)


def play_sn_double_to_single_chamber(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.05: Double Chamber (0xADAD) -> Single Chamber (0xAD5E) under 10 E/s heat."""
    from super_metroid.routes.rooms.wave.double_to_single import _DOOR, _DROP, _TUNNEL

    label = "sn_3b_double_to_single"
    require_room(session, ROOM_DOUBLE_CHAMBER, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    play_beam(
        session,
        replace(_DROP, guide=((st0.samus_x, st0.samus_y),) + _DROP.guide[1:], no_damage=False, max_damage=85, smooth=False),
        label=f"{label}_drop",
    )
    st1 = session.state
    play_beam(
        session,
        replace(_TUNNEL, guide=((st1.samus_x, st1.samus_y),) + _TUNNEL.guide[1:], no_damage=False, max_damage=85, smooth=False),
        label=f"{label}_tunnel",
    )
    st2 = session.state
    door_spec = replace(_DOOR, guide=((st2.samus_x, st2.samus_y),) + _DOOR.guide[1:], no_damage=False, max_damage=85, smooth=False)
    return play_door_leg(session, (door_spec,), ROOM_SINGLE_CHAMBER, label=f"{label}_door", keep=4, settle_frames=260)


def play_sn_single_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.06: Single Chamber (0xAD5E) -> Bubble Mountain (0xACB3)."""
    from super_metroid.routes.rooms.wave.single_to_bubble import _CLIMB, _TOP_DOOR

    label = "sn_3b_single_to_bubble"
    require_room(session, ROOM_SINGLE_CHAMBER, label)
    ensure_beam_ready(session, label=label)
    for idx, leg in enumerate(_CLIMB, start=1):
        _drain_reserve_if_low(session, min_hp=28, label=f"{label}_pre_c{idx}")
        play_climb(session, (replace(leg, no_damage=False, max_damage=90, smooth=False),), label=f"{label}_c{idx}")
    _drain_reserve_if_low(session, min_hp=28, label=f"{label}_pre_door")
    play_beam(session, replace(_TOP_DOOR, no_damage=False, max_damage=90, smooth=False), label=f"{label}_door")
    return wait_ordinary_room(session, ROOM_BUBBLE, settle_frames=260, label=label)


def play_sn_bubble_to_un_farm(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.07: Bubble Mountain (0xACB3 from Single Chamber) -> Upper Norfair Farm (0xAF72).

    Hops west over the central pillar, drops straight to the west r42 c4..5
    shot-block chute (0 bombs needed — 200f faster than the 3-bomb center chute!),
    and exits bottom-left blue door (r54, c1) into 0xAF72.
    """
    label = "sn_3b_bubble_to_un_farm"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)

    # 1. Jump west over central pillar onto west shaft (225, 160) from either Bat Cave (y<=200) or Single Chamber (y~384).
    st0 = session.state
    if st0.samus_x >= 300 and st0.samus_y <= 200:
        # Fast reactive 2-hop crossing from Bat Cave (472, 140) over Gap-2 + central pillar -> west shaft (x<=235)!
        j_left = 0
        jumped = False
        hop2 = False
        for f in range(180):
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if x <= 235 and y <= 240:
                break
            btns = ["LEFT", "B"]
            if not jumped and x <= 414 and st.vertical_direction == 0:
                j_left = 34
                jumped = True
            elif jumped and not hop2 and j_left == 0 and x <= 335 and st.vertical_direction == 0:
                j_left = 18
                hop2 = True
            if j_left > 0:
                btns.append("A")
                j_left -= 1
            if f % 8 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_bat_west")
    elif st0.samus_x >= 300 and st0.samus_y <= 430:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st0.samus_x, st0.samus_y), (400, 395), (370, 310), (355, 220), (330, 155), (275, 130), (225, 160)),
                chords=("L+B", "L+B+A", "L+A", "A", "R+A", "R+B+A", "L", "R", "L+B+X", "-"),
                goal="region",
                goal_x=(170, 260),
                goal_y=(90, 220),
                chunk=3,
                width=220,
                per_cell=20,
                tube=100.0,
                max_frames=260,
                max_drop=90,
                miss_cost=18.0,
                footing_quota=1.0,
                max_damage=95,
                energy_weight=6.0,
                smooth=False,
            ),
            label=f"{label}_over_pillar",
        )

    # 2. Drop west shaft straight down to r42 c4..5 PB blocks (72, 651) — skip drop if already on r41 shelf from Rising Tide!
    st1 = session.state
    blk_c4 = _tile_addr(42, 4, 32)
    blk_c5 = _tile_addr(42, 5, 32)
    cap_sw = _tile_addr(54, 1, 32)
    if not (int(st1.samus_x) <= 130 and int(st1.samus_y) >= 600):
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st1.samus_x, st1.samus_y), (140, 320), (110, 490), (74, 651)),
                chords=("-", "L", "R", "L+B", "R+B", "D", "D+X", "L+A", "R+A"),
                goal="region",
                goal_x=(48, 108),
                goal_y=(620, 668),
                goal_grounded=True,
                chunk=3,
                width=160,
                per_cell=18,
                tube=115.0,
                speed_weight=14.0,
                energy_weight=6.0,
                max_damage=75,
                max_frames=200,
                moonfall=True,
                smooth=False,
            ),
            label=f"{label}_drop_c4",
        )
    # 3. Break r42 c4..5 (PB blocks) with 1 PB (falls straight down c4 to r54..57 door -> 0xAF72).
    from super_metroid.routes.controller_common import place_power_bomb

    if (read_wram_u16(session.env, blk_c4) >> 12) != 0 and (read_wram_u16(session.env, blk_c5) >> 12) != 0:
        if session.state.power_bombs < 1:
            raise RuntimeError(f"{label}: need >=1 PB for west c4..5 chute: {session.state}")
        for _ in range(40):
            st = session.state
            if 68 <= st.samus_x <= 86 and st.vertical_direction == 0:
                break
            hold(session, 1, "LEFT" if st.samus_x > 82 else "RIGHT", reason=f"{label}_align_pb")
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(200):
            st = session.state
            if st.samus_y >= 790:
                break
            if (read_wram_u16(session.env, blk_c4) >> 12) == 0:
                # At r43..47, steer straight into c4 (x=72) to fall through r47 c4 gap!
                d = "LEFT" if st.samus_x > 75 else ("RIGHT" if st.samus_x < 69 else None)
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall")
            else:
                hold(session, 1, reason=f"{label}_pb_wait")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    a_prev = False
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_UPPER_NORFAIR_FARM):
            return wait_ordinary_room(session, ROOM_UPPER_NORFAIR_FARM, settle_frames=260, label=label)
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        if is_morph(st.pose):
            unmorph(session)
            continue
        if st.samus_y < 855:
            tx = 112 if st.samus_y >= 790 else 72
            d = "LEFT" if st.samus_x > tx + 6 else ("RIGHT" if st.samus_x < tx - 6 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop_bot")
            a_prev = False
            continue
        cap_open_now = (read_wram_u16(session.env, cap_sw) >> 12) == 0
        need_hop = st.samus_y > 912
        if need_hop:
            if st.vertical_direction == 0:
                if a_prev:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_rel_sw")
                    a_prev = False
                else:
                    hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_hop_sw")
                    a_prev = True
            elif st.vertical_direction == 1:
                hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_rise_sw")
                a_prev = True
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_fall_sw")
                a_prev = False
        elif not cap_open_now and f % 5 == 0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_sw")
            a_prev = False
        else:
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter_sw")
            a_prev = False
    raise TimeoutError(f"{label}: failed to exit Bubble bottom-left to 0xAF72: {session.state}")


def play_sn_bubble_cf_to_un_farm(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (0xACB3 from Bat Cave) -> Crystal Flash on (41,6) -> 0-extra-PB chute -> 0xAF72.

    Triggers Crystal Flash standing on solid tile (40,7)/(42,6) directly beside the
    non-respawning PB blocks (42,4..5), simultaneously refilling E -> max_E and
    R -> 200/200 FULL while destroying (42,4..5) with the CF Power Bomb blast!
    """
    label = "sn_3b_bubble_cf_to_un_farm"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)

    # 1. Hop west from Bat Cave (472, 140) over Gap-2 + central pillar -> west shaft (x<=235).
    st0 = session.state
    if st0.samus_x >= 300 and st0.samus_y <= 200:
        j_left = 0
        jumped = False
        hop2 = False
        for f in range(180):
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if x <= 235 and y <= 240:
                break
            btns = ["LEFT", "B"]
            if not jumped and x <= 414 and st.vertical_direction == 0:
                j_left = 34
                jumped = True
            elif jumped and not hop2 and j_left == 0 and x <= 335 and st.vertical_direction == 0:
                j_left = 18
                hop2 = True
            if j_left > 0:
                btns.append("A")
                j_left -= 1
            if f % 8 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_bat_west")

    # 2. Drop west shaft onto solid floor beside (42,4..5) PB blocks (x~100..112).
    st1 = session.state
    blk_c4 = _tile_addr(42, 4, 32)
    cap_sw = _tile_addr(54, 1, 32)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st1.samus_x, st1.samus_y), (140, 320), (110, 490), (104, 651)),
            chords=("-", "L", "R", "L+B", "R+B", "D", "D+X", "L+A", "R+A"),
            goal="region",
            goal_x=(96, 114),
            goal_y=(620, 668),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=115.0,
            speed_weight=14.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=200,
            moonfall=True,
            smooth=False,
        ),
        label=f"{label}_drop_cf",
    )
    for _ in range(40):
        st = session.state
        if 100 <= st.samus_x <= 112 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT" if st.samus_x > 108 else "RIGHT", reason=f"{label}_align_cf")

    # 3. Crystal Flash: refills E -> max_E and R -> 200/200 while blasting (42,4..5) open!
    crystal_flash_upper_norfair(session, label=f"{label}_cf")
    if (read_wram_u16(session.env, blk_c4) >> 12) != 0:
        raise RuntimeError(f"{label}: CF blast did not open (42,4) chute: {session.state}")

    # 4. Morph & roll into c4 (x=72), fall cleanly through r47 c4 1-tile gap to y>=790, then exit (54,1) -> 0xAF72.
    ensure_morph(session)
    for _ in range(200):
        st = session.state
        if st.samus_y >= 790:
            break
        d = "LEFT" if st.samus_x > 75 else ("RIGHT" if st.samus_x < 69 else None)
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall_c4")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    a_prev = False
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_UPPER_NORFAIR_FARM):
            return wait_ordinary_room(session, ROOM_UPPER_NORFAIR_FARM, settle_frames=260, label=label)
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        if is_morph(st.pose):
            unmorph(session)
            continue
        if st.samus_y < 855:
            tx = 112 if st.samus_y >= 790 else 72
            d = "LEFT" if st.samus_x > tx + 6 else ("RIGHT" if st.samus_x < tx - 6 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop_bot")
            a_prev = False
            continue
        cap_open_now = (read_wram_u16(session.env, cap_sw) >> 12) == 0
        need_hop = st.samus_y > 912
        if need_hop:
            if st.vertical_direction == 0:
                if a_prev:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_rel_sw")
                    a_prev = False
                else:
                    hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_hop_sw")
                    a_prev = True
            elif st.vertical_direction == 1:
                hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_rise_sw")
                a_prev = True
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_fall_sw")
                a_prev = False
        elif not cap_open_now and f % 5 == 0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_sw")
            a_prev = False
        else:
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter_sw")
            a_prev = False
    raise TimeoutError(f"{label}: failed to exit Bubble bottom-left to 0xAF72: {session.state}")


def play_sn_un_farm_down_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.08: Upper Norfair Farm (0xAF72) -> break r18 floor, Wave through blue gate (6,21) -> 0xB139."""
    label = "sn_3b_un_farm_down_to_shaft"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    if not (session.state.collected_beams & BEAM_WAVE_MASK):
        raise RuntimeError(f"{label}: need Wave Beam to open blue gate (6,21) from east: {session.state}")
    ensure_beam_ready(session, label=label)
    _drain_reserve_if_low(session, min_hp=55, label=label)

    # 1. Run west to central pit (x~240..275), shoot down r18 shot blocks (18,14..17), drop to r25 floor (y=395).
    st0 = session.state
    blk1 = _tile_addr(18, 14, 32)
    blk2 = _tile_addr(18, 16, 32)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st0.samus_x, st0.samus_y), (350, 139), (255, 139), (255, 250), (255, 395), (150, 395)),
            chords=with_pumps((
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "D", "D+X", "D+L+X", "L+X", "X",
            )),
            goal="region",
            goal_x=(118, 178),
            goal_y=(375, 402),
            goal_grounded=True,
            watch=((blk1, 0x1000), (blk2, 0x1000)),
            reward=((blk1, 0x1000, 0, 220.0), (blk2, 0x1000, 0, 220.0)),
            chunk=3,
            width=180,
            per_cell=22,
            tube=115.0,
            speed_weight=12.0,
            energy_weight=8.0,
            max_damage=75,
            max_frames=240,
            smooth=False,
        ),
        label=f"{label}_drop",
    )
    if is_morph(session.state.pose):
        unmorph(session)

    # 2. Stand near x~145..165, shoot diagonal-up-left (R+LEFT+X) with Wave Beam to open gate (c6, r21),
    #    then sprint west through blue door (r22, c1) into 0xB139.
    gate_tile = _tile_addr(24, 6, 32)
    cap_sw = _tile_addr(22, 1, 32)
    active_f = 0
    for f in range(560):
        st = session.state
        if _in_door(st, ROOM_GREEN_BUBBLES_SHAFT):
            return wait_ordinary_room(session, ROOM_GREEN_BUBBLES_SHAFT, settle_frames=260, label=label)
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        active_f += 1
        if active_f > 220:
            break
        gate_open = st.samus_x < 104 or (read_wram_u16(session.env, gate_tile) >> 12) == 0
        if not gate_open:
            if st.samus_y > 402:
                hold(session, 1, "LEFT", "B", *(("A",) if f % 10 < 5 else ()), reason=f"{label}_hop_pit")
                continue
            if st.samus_x > 168:
                hold(session, 1, "LEFT", "B", reason=f"{label}_to_gate")
                continue
            if st.samus_x < 126:
                hold(session, 1, "RIGHT", reason=f"{label}_back_gate")
                continue
            if st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face_l")
                continue
            # Alternate aim-up-left (R+X) and short-hop left shot (A+X) so Wave hits switch at r21 (y=344).
            if (f % 20) < 10:
                hold(session, 1, "R", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_wave_diag")
            else:
                hold(session, 1, "A", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_wave_hop")
        else:
            cap_open_now = (read_wram_u16(session.env, cap_sw) >> 12) == 0
            if not cap_open_now and f % 6 == 0:
                hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door")
            else:
                hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: failed to open gate (6,21) and enter 0xB139: {session.state}")


def play_sn_b139_shaft_down_to_prerech(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.09: Green Bubbles Shaft (0xB139) -> fast zero-hit free-fall to floor door (r45 c6..9) -> 0xAFCE."""
    label = "sn_3b_b139_down_to_prerech"
    require_room(session, ROOM_GREEN_BUBBLES_SHAFT, label)
    ensure_beam_ready(session, label=label)
    _drain_reserve_if_low(session, min_hp=30, label=label)
    cap_bot = _tile_addr(45, 6, 16)
    st0 = session.state
    spec = BeamSpec(
        room=ROOM_GREEN_BUBBLES_SHAFT,
        guide=(
            (st0.samus_x, st0.samus_y),
            (144, 150),
            (172, 230),
            (153, 350),
            (153, 520),
            (150, 625),
            (128, 705),
            (128, 745),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "D", "D+X", "D+L", "D+R", "A")),
        goal="door",
        goal_x=(96, 160),
        goal_y=(700, 768),
        chunk=3,
        width=180,
        per_cell=22,
        tube=96.0,
        speed_weight=14.0,
        energy_weight=14.0,
        max_damage=40,
        max_frames=220,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_bot),
    )
    try:
        return play_door_leg(session, (spec,), ROOM_PRE_RECHARGE, label=label, keep=4, settle_frames=260)
    except TimeoutError:
        from dataclasses import replace
        fb = replace(spec, width=220, tube=130.0, max_damage=180, max_frames=320)
        return play_door_leg(session, (fb,), ROOM_PRE_RECHARGE, label=f"{label}_fb", keep=4, settle_frames=260)


def play_sn_prerech_to_un_recharge(session: ControllerSession) -> SuperMetroidState:
    """Loop 2.10: Pre-Recharge Corridor (0xAFCE, from either west or top door) -> UN Energy Recharge (0xB026)."""
    label = "sn_3b_prerech_to_un_recharge"
    require_room(session, ROOM_PRE_RECHARGE, label)
    ensure_beam_ready(session, label=label)
    cap_east = _tile_addr(6, 62, 64)
    st = session.state
    if st.samus_x >= 800:
        guide = ((st.samus_x, st.samus_y), (915, 139), (998, 139))
        max_f = 140
    else:
        guide = ((st.samus_x, st.samus_y), (260, 139), (520, 139), (780, 139), (998, 139))
        max_f = 280
    spec = BeamSpec(
        room=ROOM_PRE_RECHARGE,
        guide=guide,
        chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(965, 1024),
        goal_y=(96, 168),
        chunk=3,
        width=160,
        per_cell=20,
        tube=110.0,
        speed_weight=16.0,
        energy_weight=10.0,
        max_damage=85,
        max_frames=max_f,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_east),
    )
    return play_door_leg(session, (spec,), ROOM_UN_RECHARGE, label=label, keep=4, settle_frames=260)


def _sn_un_recharge_heal_and_exit(
    session: ControllerSession,
    *,
    target_room: int,
    exit_east: bool,
    label: str,
) -> SuperMetroidState:
    """UN Energy Recharge (0xB026) -> drop into station (x~91..120, y=171 -> pose=137) -> heal -> exit."""
    require_room(session, ROOM_UN_RECHARGE, label)
    ensure_beam_ready(session, label=label)

    # 1. Run into the Energy Recharge terminal (c6/c8, y=171) and keep pressing toward center until E==max_health.
    if int(session.state.health) < int(session.state.max_health) - 15:
        for _ in range(360):
            st = session.state
            if int(st.health) >= int(st.max_health) - 1:
                break
            d = "LEFT" if int(st.samus_x) > 120 else "RIGHT"
            hold(session, 1, d, "B", reason=f"{label}_heal")

    # 2. Hop over the c7 station pillar and onto west (c0..3) or east (c12..15) door shelf (y=139), open cap, exit.
    cap_addr = _tile_addr(6, 14 if exit_east else 1, 16)
    move_dir = "RIGHT" if exit_east else "LEFT"
    a_prev = False
    for f in range(300):
        st = session.state
        if _in_door(st, target_room):
            return wait_ordinary_room(session, target_room, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(session.env, cap_addr) >> 12) == 0
        x, y = int(st.samus_x), int(st.samus_y)
        need_hop = y > 142 or (exit_east and 82 <= x <= 140) or (not exit_east and 112 <= x <= 170)
        btns: list[str] = [move_dir, "B"]
        if need_hop:
            if st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
        else:
            a_prev = False
        if not cap_open_now and f % 5 == 0:
            btns.append("X")
        elif f % 2 == 0 and not need_hop and st.vertical_direction == 0:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: failed to exit UN Energy Recharge -> {hex(target_room)}: {session.state}")


def play_sn_un_recharge_to_prerech(session: ControllerSession) -> SuperMetroidState:
    """UN Energy Recharge (0xB026) -> full heal to max_health -> exit west to 0xAFCE."""
    return _sn_un_recharge_heal_and_exit(
        session, target_room=ROOM_PRE_RECHARGE, exit_east=False, label="sn_3b_un_recharge_to_prerech"
    )


def play_sn_un_recharge_to_prerech_east(session: ControllerSession) -> SuperMetroidState:
    """UN Energy Recharge (0xB026) -> full heal to max_health -> exit east to 0xAFFB."""
    return _sn_un_recharge_heal_and_exit(
        session, target_room=ROOM_PRE_RECHARGE_EAST, exit_east=True, label="sn_3b_un_recharge_to_prerech_east"
    )


# =============================================================================
# Phase 3B-4 (Loop 3): Gamet Farm -> Crocomire -> Post-Croc PB (20 PB) -> 0xB026
# =============================================================================

def _farm_gamets_0xafce(
    session: ControllerSession,
    *,
    want_s: int,
    want_m: int,
    want_pb: int = 0,
    max_frames: int = 600,
    label: str = "sn_gamet_farm",
) -> None:
    """Farm the 0xF213 Gamet wave at x=272 in 0xAFCE using Wave+Spazer + live_drops() scoop."""
    require_room(session, ROOM_PRE_RECHARGE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    a_prev = False
    empty_f = 0
    for f in range(max_frames):
        st = session.state
        if (
            int(st.super_missiles) >= want_s
            and int(st.missiles) >= want_m
            and int(st.power_bombs) >= want_pb
        ):
            return
        if int(st.health) <= 130:
            return
        x, y = int(st.samus_x), int(st.samus_y)
        in_pipe = (716 <= x <= 792) or (476 <= x <= 552) or (236 <= x <= 312)
        if x > 244 and empty_f == 0 and f < 260:
            btns = ["LEFT", "B"]
            if in_pipe or y > 144:
                if st.vertical_direction == 0 and not a_prev:
                    btns.append("A")
                    a_prev = True
                elif st.vertical_direction == 1:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_to_pipe")
            continue
        drops = [
            d
            for d in live_drops(env.get_ram(), include_enemy_drops=True)
            if 140 <= d[1] <= 340 and 80 <= d[2] <= 180
        ]
        if drops:
            empty_f = 0
            _, dx, dy = min(drops, key=lambda d: abs(d[1] - x) + abs(d[2] - y))
            btns = []
            if x < dx - 4:
                btns += ["RIGHT", "B"]
            elif x > dx + 4:
                btns += ["LEFT", "B"]
            need_hop = y > 141 or (238 <= x <= 306) or dy < y - 16
            if need_hop and st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif need_hop and st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_scoop")
            continue
        # Stop early once all 5 Gamets in the pipe wave are dead and drops have been picked up.
        any_gamet = any(read_wram_u16(env, 0x0F78 + i * 0x40) == 0xF213 for i in range(5))
        if not any_gamet:
            empty_f += 1
            if empty_f > 10:
                return
        if y > 141 or x > 236:
            btns = ["LEFT", "B"]
            if y > 141 and st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif y > 141 and st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_out_pipe")
            continue
        a_prev = False
        if x < 208:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_align_pipe")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_face_pipe")
        else:
            # Wait for the Gamet wave to spread vertically (min_gy <= 126) before firing for clean high-yield drops.
            min_gy = min(
                (
                    read_wram_u16(env, 0x0F78 + i * 0x40 + 6)
                    for i in range(5)
                    if read_wram_u16(env, 0x0F78 + i * 0x40) == 0xF213
                ),
                default=255,
            )
            if min_gy <= 126 and f % 5 == 0:
                hold(session, 1, "X", reason=f"{label}_shoot")
            else:
                hold(session, 1, reason=f"{label}_wait")


def play_sn_prerech_to_croc_speedway(
    session: ControllerSession,
    *,
    farm_s: int = 0,
    farm_m: int = 0,
) -> SuperMetroidState:
    """Loop 3.01: Pre-Recharge Corridor (0xAFCE) -> optional Gamet ammo farm -> Croc Speedway (0xA923)."""
    label = "sn_3b_prerech_to_croc_sw"
    require_room(session, ROOM_PRE_RECHARGE, label)
    ensure_beam_ready(session, label=label)
    croc_door_open = bool(read_wram_u8(session.env, 0xD8B0 + (0x4E >> 3)) & (1 << (0x4E & 7)))
    need_s = max(farm_s, 0 if croc_door_open else 2)
    need_m = max(farm_m, 0 if croc_door_open else 15)
    if int(session.state.super_missiles) < need_s or int(session.state.missiles) < need_m:
        _farm_gamets_0xafce(session, want_s=need_s, want_m=need_m, max_frames=900, label=f"{label}_farm")
    cap_west = _tile_addr(6, 1, 64)
    a_prev = False
    for f in range(360):
        st = session.state
        if _in_door(st, ROOM_CROC_SPEEDWAY):
            return wait_ordinary_room(session, ROOM_CROC_SPEEDWAY, settle_frames=380, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        cap_open_now = (read_wram_u16(session.env, cap_west) >> 12) == 0
        over_pipe = (716 <= x <= 792) or (476 <= x <= 552) or (236 <= x <= 312)
        btns: list[str] = ["LEFT", "B"]
        if over_pipe or y > 144:
            if st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
        else:
            a_prev = False
        if not cap_open_now and x <= 165 and f % 5 == 0:
            btns.append("X")
        elif f % 2 == 0 and st.vertical_direction == 0 and not (over_pipe or y > 144):
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_run_w")
    raise TimeoutError(f"{label}: failed to reach 0xA923 from 0xAFCE: {session.state}")


def play_sn_croc_speedway_to_crocomire(session: ControllerSession) -> SuperMetroidState:
    """Loop 3.02: Crocomire Speedway east screen (0xA923) -> floor door (198,45) -> Crocomire (0xA98D)."""
    from super_metroid.ram import read_wram_u8

    label = "sn_3b_croc_sw_to_croc"
    require_room(session, ROOM_CROC_SPEEDWAY, label)
    door_unlocked = bool(read_wram_u8(session.env, 0xD8B0 + (0x4E >> 3)) & (1 << (0x4E & 7)))
    if not door_unlocked and int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >=1 Super for Crocomire green floor door: {session.state}")
    ensure_beam_ready(session, label=label)
    cap_floor = _tile_addr(45, 198, 208)
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(260):
        st = session.state
        if _in_door(st, ROOM_CROCOMIRE):
            st_out = wait_ordinary_room(session, ROOM_CROCOMIRE, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        x, y = int(st.samus_x), int(st.samus_y)
        cap_open_now = (read_wram_u16(session.env, cap_floor) >> 12) == 0
        if cap_open_now:
            if st.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_cancel")
                continue
            d = "LEFT" if x > 3212 else ("RIGHT" if x < 3188 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_drop")
            continue
        if x > 3218:
            hold(session, 1, "LEFT", "B", reason=f"{label}_walk_l")
            continue
        if x < 3182:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_walk_r")
            continue
        if not fired:
            if not door_unlocked and st.selected_item != 2:
                hold(session, 1, *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel_s")
                continue
            if st.vertical_direction == 0:
                hold(session, 6, "A", reason=f"{label}_hop")
                hold(session, 6, "DOWN", reason=f"{label}_aim_down")
                st2 = hold(session, 2, "DOWN", "X", reason=f"{label}_fire_s")
                if door_unlocked or int(st2.super_missiles) < s0:
                    fired = True
            else:
                hold(session, 1, "DOWN", reason=f"{label}_land_s")
        else:
            if st.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_cancel_post")
            else:
                hold(session, 1, reason=f"{label}_wait_open")
    raise TimeoutError(f"{label}: failed to open Crocomire floor door: {session.state}")


def play_sn_crocomire_fight_to_speedway(session: ControllerSession) -> SuperMetroidState:
    """Loop 3.03: Crocomire (0xA98D) -> push into acid (WRAM $7E:D82A bit 1) -> ceiling door (54,2) -> 0xA923.

    Exits immediately up ceiling door ``(54,2)`` to heal at ``0xB026`` UN Energy
    Recharge (only ~60 HP away) while keeping >=5 Missiles for Post-Croc PB.
    """
    _crocomire_push_kill(session, label="sn_3b_croc_fight_to_sw")
    return play_sn_crocomire_to_speedway(session)


def play_sn_crocomire_fight_etank_to_post_croc(session: ControllerSession) -> SuperMetroidState:
    """Crocomire (0xA98D, from floor door) -> kill -> Crocomire E-Tank (125,6, full heal) -> west door -> 0xAA82."""
    _crocomire_push_kill(session, label="sn_3b_croc_fight")
    return play_sn_crocomire_etank_to_post_croc(session)


def play_sn_crocomire_etank_to_post_croc(session: ControllerSession) -> SuperMetroidState:
    """Crocomire (0xA98D, dead) -> wade the east lava pit -> E-Tank (125,6) -> west door -> 0xAA82."""
    label = "sn_3b_croc_etank"
    require_room(session, ROOM_CROCOMIRE, label)
    for _ in range(260):
        if session.state.game_state == 8:
            break
        hold(session, 1, reason=f"{label}_wait_gs8")
    ensure_beam_ready(session, label=label)
    st0 = session.state
    want_max = int(st0.max_health) + 100
    etank_bit = 0x34  # Crocomire E-Tank item bit in $7E:D870+
    have_etank = bool(read_wram_u8(session.env, 0xD870 + (etank_bit >> 3)) & (1 << (etank_bit & 7)))
    if not have_etank:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CROCOMIRE,
                guide=((st0.samus_x, st0.samus_y), (1540, 150), (1700, 215), (1940, 215), (1975, 140), (2004, 92)),
                chords=("-", "R", "L", "R+B", "A", "R+A", "L+A", "R+B+A", "L+B+A"),
                goal="energy",
                goal_items=want_max,
                goal_x=(0, 2048),
                goal_y=(0, 256),
                chunk=3,
                width=200,
                per_cell=24,
                tube=110.0,
                speed_weight=10.0,
                energy_weight=0.5,
                max_frames=900,
                extra_frames=3,
                smooth=False,
            ),
            label=f"{label}_get",
        )
        wait_sn_message(session, label=f"{label}_msg")
    # Back west across the lava pit (c97..123) and up the c92..96 steps onto the r11 floor.
    st1 = session.state
    if int(st1.samus_x) > 1450:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CROCOMIRE,
                guide=((st1.samus_x, st1.samus_y), (1900, 150), (1640, 200), (1545, 150), (1400, 153)),
                chords=("-", "L", "R", "L+B", "A", "L+A", "R+A", "L+B+A"),
                goal="region",
                goal_x=(1200, 1450),
                goal_y=(100, 175),
                chunk=3,
                width=200,
                per_cell=24,
                tube=110.0,
                speed_weight=10.0,
                energy_weight=6.0,
                max_frames=500,
                extra_frames=6,
                smooth=False,
            ),
            label=f"{label}_back",
        )
    return play_sn_crocomire_empty_to_post_croc(session)


def _crocomire_push_kill(session: ControllerSession, *, label: str) -> None:
    """Push Crocomire into the east acid pit until WRAM $7E:D82A bit 1 sets (Samus stays in 0xA98D)."""
    from super_metroid.combat.crocomire import _croc_mouth_open
    from super_metroid.ram import read_wram_u8

    require_room(session, ROOM_CROCOMIRE, label)
    ensure_beam_ready(session, label=label)

    # 1. Push Crocomire into the east acid pit until WRAM $7E:D82A bit 1 sets.
    woke = int(session.state.samus_x) >= 1052
    retreat_f = 0
    for idx in range(5600):
        st = session.state
        if bool(read_wram_u8(session.env, 0xD82A) & 0x02):
            break
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        sx, sy = int(st.samus_x), int(st.samus_y)
        cx, cy = int(st.enemy0_x), int(st.enemy0_y)
        ai = read_wram_u16(session.env, 0x0FA8)
        if not woke and sx < 1052 and 1050 <= cx <= 1220:
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_wake")
            continue
        if not woke:
            woke = True
            retreat_f = 22
        if retreat_f > 0:
            retreat_f -= 1
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_wake_back")
            continue
        # Melting / crawl-left (0x02..0x3C, 0x58) / wall-burst trigger (0x3E) / collapse (0x40..0x56).
        if ai >= 0x02 or cy > 140 or cx >= 1640 or cx < 700:
            if int(st.selected_item) != 0:
                hold(session, 1, *(("Y",) if idx % 2 == 0 else ()), reason=f"{label}_melt_beam")
            elif ai == 0x3E:
                hold(session, 1, *(("LEFT", "B") if sx > 625 else ()), reason=f"{label}_trig_skel")
            elif 0x40 <= ai <= 0x56:
                hold(session, 1, *(("RIGHT", "B") if sx < 710 else ()), reason=f"{label}_dodge_skel")
            else:
                hold(session, 1, *(("LEFT", "B") if sx > 665 else ()), reason=f"{label}_wait_melt")
            continue
        mouth = _croc_mouth_open(session.env, st)
        tx = max(810, min(1480, cx - 100))
        # Pure Charged Beam (0 ammo, fireball-safe, preserves Supers for Speed Booster + Bubble CF).
        if int(st.selected_item) != 0:
            hold(session, 1, *(("Y",) if idx % 2 == 0 else ()), reason=f"{label}_sel")
            continue
        chg = read_wram_u16(session.env, 0x0CD0)
        if mouth and chg >= 60 and st.facing_right and sx <= cx - 72:
            hold(session, 1, "R", reason=f"{label}_release")
        elif sx > tx + 6:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_back")
        elif sx < tx - 6:
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_fwd")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_face")
        else:
            hold(session, 1, "R", "X", reason=f"{label}_charge")
    else:
        raise RuntimeError(f"{label}: Crocomire boss bit $7E:D82A&2 did not set: {session.state}")


def play_sn_crocomire_empty_to_post_croc(session: ControllerSession) -> SuperMetroidState:
    """Empty Crocomire Room (0xA98D, boss dead) -> sprint west past broken wall -> Post-Croc (0xAA82)."""
    label = "sn_3b_croc_empty_to_post"
    require_room(session, ROOM_CROCOMIRE, label)
    ensure_beam_ready(session, label=label)
    # 1. Fast reactive sprint west from ceiling drop (x~908) past broken wall (x=512) to x <= 340.
    for f in range(260):
        st = session.state
        if st.samus_x <= 340 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 and st.vertical_direction == 0 else ()), reason=f"{label}_sprint")
    # 2. Hop cleanly across the 3 west pillars (c15, c12, c7) and enter west blue door (r6, c1 -> 0xAA82).
    st0 = session.state
    cap_west = _tile_addr(6, 1, 128)
    spec = BeamSpec(
        room=ROOM_CROCOMIRE,
        guide=((st0.samus_x, st0.samus_y), (255, 130), (195, 118), (120, 108), (52, 139), (16, 139)),
        chords=with_pumps(("-", "L", "R", "L+B", "A", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X")),
        goal="door",
        goal_x=(0, 44),
        goal_y=(96, 168),
        chunk=3,
        width=180,
        per_cell=22,
        tube=120.0,
        speed_weight=14.0,
        energy_weight=6.0,
        max_damage=75,
        max_frames=180,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_west),
    )
    return play_door_leg(session, (spec,), ROOM_POST_CROC, label=f"{label}_door", keep=4, settle_frames=260)


def _midair_ibj_to_y(
    session: ControllerSession,
    target_y: int,
    *,
    max_cycles: int = 10,
    label: str = "sn_mibj",
) -> None:
    """From grounded standing in open air, HiJump + midair-morph + vertical IBJ until y <= target_y."""
    hold(session, 10, "A", reason=f"{label}_j")
    hold(session, 2, "A", "DOWN", reason=f"{label}_m1")
    hold(session, 2, "A", reason=f"{label}_m2")
    hold(session, 2, "A", "DOWN", reason=f"{label}_m3")
    for _ in range(12):
        if is_morph(session.state.pose):
            break
        hold(session, 1, "A", reason=f"{label}_mw")
    hold(session, 12, "A", reason=f"{label}_bw")
    hold(session, 2, "A", "X", reason=f"{label}_b0")
    for _ in range(50):
        st = hold(
            session,
            1,
            *(("A",) if session.state.vertical_direction == 1 else ()),
            reason=f"{label}_w0",
        )
        if int(st.samus_y) <= target_y:
            return
    for _ in range(max_cycles):
        hold(session, 2, "X", reason=f"{label}_b1")
        for _ in range(16):
            st = hold(session, 1, reason=f"{label}_w1")
            if int(st.samus_y) <= target_y:
                return
        hold(session, 2, "X", reason=f"{label}_b2")
        for _ in range(36):
            st = hold(session, 1, reason=f"{label}_w2")
            if int(st.samus_y) <= target_y:
                return
    raise RuntimeError(f"{label}: IBJ did not reach y<={target_y}: {session.state}")


def _grapple_swing_east(
    session: ControllerSession,
    *,
    jump_x: int,
    fire_x: int,
    jump_hold: int = 0,
    rel_dx: int = 34,
    max_sw: int = 34,
    launch_f: int = 22,
    reel_btn: str = "DOWN",
    label: str = "sn_gr",
) -> None:
    """Select Grapple, run/jump east, fire UP-RIGHT (R+X) at x>=fire_x, swing, then Grapple Jump."""
    if session.state.selected_item != 4:
        fast_select_weapon(session, 4, label=f"{label}_sel")
    jumped = jump_hold <= 0
    attached = False
    sw_f = 0
    for f in range(160):
        st = session.state
        x = int(st.samus_x)
        gfn = read_wram_u16(session.env, _ADDR_GRAPPLE_FN)
        gx = read_wram_u16(session.env, _ADDR_GRAPPLE_X)
        if gfn not in (0xC4F0, 0xC703, 0xC856):
            attached = True
        if attached:
            sw_f += 1
            if x >= gx + rel_dx or sw_f >= max_sw:
                hold(session, 2, "RIGHT", "B", "A", "X", reason=f"{label}_gj1")
                hold(session, launch_f, "RIGHT", "B", "A", reason=f"{label}_gj2")
                return
            hold(session, 1, "RIGHT", reel_btn, "X", reason=f"{label}_sw")
        elif gfn == 0xC4F0:
            if not jumped:
                if x < jump_x:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_runj")
                else:
                    hold(session, jump_hold, "RIGHT", "B", "A", reason=f"{label}_jmp")
                    jumped = True
            elif x < fire_x:
                if jump_hold <= 0:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
                else:
                    hold(
                        session,
                        1,
                        "RIGHT",
                        "B",
                        *(("A",) if st.vertical_direction == 1 else ()),
                        reason=f"{label}_fly",
                    )
            elif st.facing != 8 and jump_hold <= 0:
                hold(session, 1, "RIGHT", "R", reason=f"{label}_face")
            else:
                btns = ["R"]
                if jump_hold > 0:
                    btns.insert(0, "RIGHT")
                if f % 2 == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_fire")
        elif gfn == 0xC703:
            hold(session, 1, "R", "X", reason=f"{label}_ext")
        else:
            hold(session, 1, "R", reason=f"{label}_ret")
    raise TimeoutError(
        f"{label}: grapple swing failed pos=({session.state.samus_x},{session.state.samus_y}) "
        f"gfn=0x{read_wram_u16(session.env, _ADDR_GRAPPLE_FN):04X}"
    )


def play_sn_post_croc_to_pb(session: ControllerSession) -> SuperMetroidState:
    """0xAA82 (from Crocomire) -> midair IBJ past r12 c8 overhang -> red door (1,6) -> 0xAADE."""
    label = "sn_gr_post_to_pb"
    require_room(session, ROOM_POST_CROC, label)
    if int(session.state.missiles) < 5 and int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >=5M or >=1S for Post-Croc PB red door: {session.state}")
    ensure_beam_ready(session, label=label)

    # 1. Drop onto bottom floor at x=156..166 (clear east of r12 c8 overhang at x=144).
    for _ in range(200):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if y >= 400 and st.vertical_direction == 0 and 154 <= x <= 168:
            break
        d = "LEFT" if x > 164 else ("RIGHT" if x < 156 else None)
        if y < 380:
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")
        else:
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_align")

    # 2. Midair HiJump + Morph + IBJ straight up past overhang to y <= 148.
    _midair_ibj_to_y(session, 148, max_cycles=12, label=f"{label}_ibj")

    # 3. Drift left onto west steps, unmorph, hop onto r10 door shelf (x <= 66, y <= 142).
    for _ in range(90):
        st = hold(session, 1, "LEFT", reason=f"{label}_drift")
        if int(st.samus_x) <= 60 and st.vertical_direction == 0 and int(st.samus_y) <= 160:
            break
    unmorph(session)
    for _ in range(90):
        st = session.state
        if int(st.samus_x) <= 66 and int(st.samus_y) <= 142 and st.vertical_direction == 0:
            break
        btns = ["LEFT", "B"]
        if int(st.samus_y) > 142 and st.vertical_direction in (0, 1):
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_step_up")

    # 4. Open red door (1, 6) with 5M (or 1S) and enter 0xAADE.
    cap_red = _tile_addr(6, 1, 32)
    want_w = 1 if int(session.state.missiles) >= 5 else 2
    fast_select_weapon(session, want_w, label=f"{label}_sel")
    for f in range(180):
        st = session.state
        if _in_door(st, ROOM_POST_CROC_PB):
            st_out = wait_ordinary_room(session, ROOM_POST_CROC_PB, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, cap_red) >> 12) == 0
        if not cap_open_now:
            if int(st.samus_x) < 42:
                hold(session, 1, "RIGHT", reason=f"{label}_step")
            elif st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face")
            elif want_w == 1 and int(st.missiles) == 0:
                hold(session, 1, reason=f"{label}_wait_hit")
            elif st.selected_item != want_w:
                fast_select_weapon(session, want_w, label=f"{label}_resel")
            else:
                hold(session, 1, *(("X",) if f % 7 == 0 else ()), reason=f"{label}_shoot")
        else:
            if st.selected_item != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel")
            else:
                hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Post-Croc PB red door timeout: {session.state}")


def play_sn_post_croc_pb_to_post_croc(session: ControllerSession) -> SuperMetroidState:
    """0xAADE -> grab +5 PB pack at (7, 8) (20 max PB) -> exit east to 0xAA82."""
    label = "sn_gr_pb_pickup"
    require_room(session, ROOM_POST_CROC_PB, label)
    ensure_beam_ready(session, label=label)
    pb_cap0 = int(session.state.max_power_bombs)
    a_prev = False
    for _ in range(180):
        st = session.state
        if int(st.max_power_bombs) > pb_cap0:
            wait_sn_message(session, label=f"{label}_msg")
            break
        x = int(st.samus_x)
        btns: list[str] = []
        if x > 124:
            btns += ["LEFT", "B"]
            if 138 <= x <= 185:
                if st.vertical_direction == 0 and not a_prev:
                    btns.append("A")
                    a_prev = True
                elif st.vertical_direction == 1 and int(st.samus_y) > 105:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
            else:
                a_prev = False
        elif x < 114:
            btns += ["RIGHT", "B"]
            a_prev = False
        else:
            a_prev = False
        hold(session, 1, *btns, reason=f"{label}_grab")
    else:
        raise TimeoutError(f"{label}: failed to collect Post-Croc PB: {session.state}")

    cap_east = _tile_addr(6, 14, 16)
    a_prev = False
    for f in range(180):
        st = session.state
        if _in_door(st, ROOM_POST_CROC):
            return wait_ordinary_room(session, ROOM_POST_CROC, settle_frames=260, label=label)
        x = int(st.samus_x)
        cap_open_now = (read_wram_u16(session.env, cap_east) >> 12) == 0
        btns = ["RIGHT", "B"]
        if 110 <= x <= 165:
            if st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
        else:
            a_prev = False
        if not cap_open_now and f % 5 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: east door timeout: {session.state}")


play_sn_post_croc_pb_pickup = play_sn_post_croc_pb_to_post_croc


def play_sn_post_croc_to_crocomire(session: ControllerSession) -> SuperMetroidState:
    """Loop 3.06: Post-Croc (0xAA82, from 0xAADE or 0xAB07) -> top-right blue door (30,6) -> Crocomire (0xA98D)."""
    label = "sn_3b_post_croc_to_croc"
    require_room(session, ROOM_POST_CROC, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    cap_tr = _tile_addr(6, 30, 32)
    spec = BeamSpec(
        room=ROOM_POST_CROC,
        guide=(
            (st0.samus_x, st0.samus_y),
            (180, 360), (280, 390), (410, 340), (390, 250), (430, 175), (410, 139), (492, 139),
        ),
        chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A", "R+X", "R+B+X")),
        goal="door",
        goal_x=(460, 512),
        goal_y=(96, 168),
        chunk=3,
        width=240,
        per_cell=26,
        tube=140.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_damage=95,
        max_frames=340,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_tr),
    )
    return play_door_leg(session, (spec,), ROOM_CROCOMIRE, label=label, keep=4, settle_frames=260)


def play_sn_crocomire_to_speedway(session: ControllerSession) -> SuperMetroidState:
    """Loop 3.07: Crocomire (0xA98D, west entry) -> ceiling door (54,2) -> Croc Speedway (0xA923)."""
    label = "sn_3b_croc_to_sw"
    require_room(session, ROOM_CROCOMIRE, label)
    ensure_beam_ready(session, label=label)
    cap_top = _tile_addr(2, 54, 128)
    a_prev = False
    for f in range(420):
        st = session.state
        if _in_door(st, ROOM_CROC_SPEEDWAY):
            return wait_ordinary_room(session, ROOM_CROC_SPEEDWAY, settle_frames=380, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        if x < 868:
            # Sprint east across broken skeleton wall (x=512) to ceiling door column c54..57 (x=864..928).
            need_hop = (x <= 280 and y > 142) or (500 <= x <= 575 and y > 158)
            btns = ["RIGHT", "B"]
            if need_hop:
                if st.vertical_direction == 0 and not a_prev:
                    btns.append("A")
                    a_prev = True
                elif st.vertical_direction == 1:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
            else:
                a_prev = False
                if f % 2 == 0 and st.vertical_direction == 0:
                    btns.append("L")
            hold(session, 1, *btns, reason=f"{label}_run_e")
            continue
        if x > 922:
            hold(session, 1, "LEFT", "B", reason=f"{label}_align_l")
            a_prev = False
            continue
        cap_open_now = (read_wram_u16(session.env, cap_top) >> 12) == 0
        if not cap_open_now:
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_top")
            a_prev = False
        else:
            if st.vertical_direction == 0 and a_prev:
                hold(session, 1, reason=f"{label}_rel_top")
                a_prev = False
            else:
                d = "LEFT" if x > 904 else ("RIGHT" if x < 888 else None)
                hold(session, 1, *((d,) if d else ()), "A", reason=f"{label}_jump_top")
                a_prev = True
    raise TimeoutError(f"{label}: failed to exit Crocomire ceiling door to 0xA923: {session.state}")


def play_sn_croc_speedway_east_to_prerech(session: ControllerSession) -> SuperMetroidState:
    """Loop 3.08: Crocomire Speedway east screen (0xA923, from 0xA98D) -> east blue door (206,38) -> 0xAFCE."""
    label = "sn_3b_croc_sw_east_to_prerech"
    require_room(session, ROOM_CROC_SPEEDWAY, label)
    ensure_beam_ready(session, label=label)
    cap_east = _tile_addr(38, 206, 208)
    a_prev = False
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_PRE_RECHARGE):
            return wait_ordinary_room(session, ROOM_PRE_RECHARGE, settle_frames=260, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        cap_open_now = (read_wram_u16(session.env, cap_east) >> 12) == 0
        need_hop = y > 654
        btns = ["RIGHT", "B"]
        if need_hop:
            if st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
        else:
            a_prev = False
        if not cap_open_now and f % 5 == 0:
            btns.append("X")
        elif f % 2 == 0 and st.vertical_direction == 0 and not need_hop:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_exit_e")
    raise TimeoutError(f"{label}: failed to exit 0xA923 east to 0xAFCE: {session.state}")


# =============================================================================
# Phase 3B-4B: Grapple Beam Loop (0xAA82 -> 0xAC2B Grapple -> 0xA98D -> 0xA923)
# =============================================================================

def play_sn_post_croc_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """0xAA82 (from 0xAADE) -> farm F213 at (304,440) for >=1 Super + E buffer -> bottom door (6,29) -> 0xAB07."""
    label = "sn_gr_post_to_shaft"
    require_room(session, ROOM_POST_CROC, label)
    ensure_beam_ready(session, label=label)
    e = session.env
    target_e = min(635, int(session.state.max_health) - 20)

    for _ in range(180):
        st = session.state
        if int(st.samus_y) >= 400 and st.vertical_direction == 0 and int(st.samus_x) >= 245:
            break
        d = "RIGHT" if int(st.samus_x) < 258 else ("LEFT" if int(st.samus_x) > 278 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")

    for f in range(1750):
        st = session.state
        if int(st.super_missiles) >= 1 and int(st.health) >= target_e:
            break
        drops = [
            d
            for d in live_drops(e.get_ram(), include_enemy_drops=True)
            if 210 <= d[1] <= 355 and 350 <= d[2] <= 460
        ]
        if drops:
            _, dx, dy = min(drops, key=lambda d: abs(d[1] - int(st.samus_x)))
            btns: list[str] = []
            if int(st.samus_x) < dx - 6:
                btns += ["RIGHT", "B"]
            elif int(st.samus_x) > dx + 6:
                btns += ["LEFT", "B"]
            if dy < int(st.samus_y) - 18 and st.vertical_direction == 0:
                btns.append("A")
            elif st.vertical_direction == 1:
                btns.append("A")
            hold(session, 1, *btns, reason=f"{label}_grab")
        else:
            btns = []
            if int(st.samus_x) > 268:
                btns += ["LEFT", "B"]
            elif int(st.samus_x) < 252:
                btns += ["RIGHT", "B"]
            elif st.facing != 8:
                btns.append("RIGHT")
            if f % 5 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_shoot")
    if int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: failed to farm >=1 Super from F213: {session.state}")

    cap_bot = _tile_addr(29, 6, 32)
    for f in range(260):
        st = session.state
        if _in_door(st, ROOM_POST_CROC_SHAFT):
            return wait_ordinary_room(session, ROOM_POST_CROC_SHAFT, settle_frames=260, label=label)
        x = int(st.samus_x)
        cap_open_now = (read_wram_u16(e, cap_bot) >> 12) == 0
        if cap_open_now:
            d = "RIGHT" if x < 118 else ("LEFT" if x > 138 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall")
        elif abs(x - 128) > 16:
            hold(session, 1, "RIGHT" if x < 128 else "LEFT", "B", reason=f"{label}_align")
        elif st.vertical_direction == 0 and (f % 14) < 4:
            hold(session, 1, "A", reason=f"{label}_hop")
        elif st.vertical_direction != 0:
            hold(session, 1, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_shd")
        else:
            hold(session, 1, reason=f"{label}_wait")
    raise TimeoutError(f"{label}: bottom door timeout: {session.state}")


def play_sn_post_croc_shaft_to_double_jump(session: ControllerSession) -> SuperMetroidState:
    """0xAB07 (top entry) -> drop shaft -> bottom door (6, 77) -> 0xAB8F."""
    label = "sn_gr_shaft_to_dj"
    require_room(session, ROOM_POST_CROC_SHAFT, label)
    ensure_beam_ready(session, label=label)
    e = session.env
    cap_bot = _tile_addr(77, 6, 16)
    for f in range(620):
        st = session.state
        if _in_door(st, ROOM_DOUBLE_JUMP):
            return wait_ordinary_room(session, ROOM_DOUBLE_JUMP, settle_frames=260, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        cap_open_now = (read_wram_u16(e, cap_bot) >> 12) == 0
        if y < 180:
            d = "RIGHT" if x < 190 else ("LEFT" if x > 202 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_top")
        elif y < 1168:
            if y < 760:
                tx = 104
            elif y < 860:
                tx = 184
            elif y < 955:
                tx = 128
            elif y < 1040:
                tx = 184
            elif y < 1115:
                tx = 128
            else:
                tx = 172
            d = "RIGHT" if x < tx - 6 else ("LEFT" if x > tx + 6 else None)
            hold(session, 1, *((d, "B") if d else ()), *(("X",) if f % 5 == 0 else ()), reason=f"{label}_drop")
        elif cap_open_now:
            d = "RIGHT" if x < 118 else ("LEFT" if x > 138 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall")
        elif abs(x - 128) > 16:
            hold(session, 1, "RIGHT" if x < 128 else "LEFT", "B", reason=f"{label}_align")
        elif st.vertical_direction == 0 and (f % 14) < 4:
            hold(session, 1, "A", reason=f"{label}_hop")
        elif st.vertical_direction != 0:
            hold(session, 1, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_shd")
        else:
            hold(session, 1, reason=f"{label}_wait")
    raise TimeoutError(f"{label}: bottom door timeout: {session.state}")


def play_sn_double_jump_to_grapple(session: ControllerSession) -> SuperMetroidState:
    """0xAB8F (from 0xAB07) -> morph tunnel -> zero-acid 9-platform hops -> midair IBJ -> 0xAC2B."""
    label = "sn_gr_dj_to_grapple"
    require_room(session, ROOM_DOUBLE_JUMP, label)
    ensure_beam_ready(session, label=label)
    e = session.env

    a_prev = False
    for f in range(240):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if x <= 1312 and st.vertical_direction == 0:
            break
        btns = ["LEFT", "B"]
        if 1585 <= x <= 1650:
            if st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif st.vertical_direction == 1 and y > 580:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
        else:
            a_prev = False
        if f % 6 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_east")

    ensure_morph(session)
    for _ in range(100):
        if int(session.state.samus_x) <= 1225:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_tunnel")
    unmorph(session)
    for _ in range(120):
        if int(session.state.samus_x) <= 1068 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_ramp")

    targets = [944, 848, 752, 656, 560, 464, 368, 272, 188]
    idx = 0
    a_prev = False
    for _ in range(900):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        while idx < len(targets) - 1 and x <= targets[idx] + 20 and st.vertical_direction == 0 and y <= 650:
            idx += 1
        if idx == len(targets) - 1 and 178 <= x <= 194 and 624 <= y <= 650 and st.vertical_direction == 0:
            break
        nxt = targets[idx]
        cur = 1068 if idx == 0 else targets[idx - 1]
        if st.vertical_direction == 0:
            if a_prev:
                hold(session, 1, "LEFT", "B", reason=f"{label}_rel")
                a_prev = False
            elif idx > 0 and x > cur - 2 and y <= 650:
                hold(session, 1, "LEFT", "B", reason=f"{label}_runc")
            else:
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_jmp")
                a_prev = True
        else:
            btns = []
            tol = 4 if idx == len(targets) - 1 else -4
            if x > nxt + tol:
                btns += ["LEFT", "B"]
            elif x < nxt - 6:
                btns += ["RIGHT"]
            if st.vertical_direction == 1 and y > 530:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_air")
    else:
        raise TimeoutError(f"{label}: missed D83F #9: {session.state}")

    _midair_ibj_to_y(session, 395, max_cycles=9, label=f"{label}_ibj")

    for _ in range(55):
        st = hold(session, 1, "LEFT", reason=f"{label}_drift")
        if int(st.samus_x) <= 145 and st.vertical_direction == 0 and int(st.samus_y) <= 415:
            break
    unmorph(session)
    cap_l = _tile_addr(22, 1, 128)
    for f in range(140):
        st = session.state
        if _in_door(st, ROOM_GRAPPLE):
            return wait_ordinary_room(session, ROOM_GRAPPLE, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(e, cap_l) >> 12) == 0
        hold(
            session,
            1,
            "LEFT",
            "B",
            *(("X",) if not cap_open_now and f % 5 == 0 else ()),
            reason=f"{label}_door",
        )
    raise TimeoutError(f"{label}: west door timeout: {session.state}")


def play_sn_grapple_to_grapple_top(session: ControllerSession) -> SuperMetroidState:
    """0xAC2B -> collect Grapple Beam (items |= 0x4000, wait_sn_message) -> 4-ledge climb -> grapple -> 0xAC00."""
    label = "sn_gr_pickup_to_top"
    require_room(session, ROOM_GRAPPLE, label)
    ensure_beam_ready(session, label=label)

    for f in range(180):
        st = session.state
        if st.collected_items & ITEM_GRAPPLE_MASK:
            wait_sn_message(session, label=f"{label}_msg")
            break
        btns = ["LEFT", "B"]
        if int(st.samus_x) < 130 and f % 5 == 0:
            btns.append("X")
        if int(st.samus_x) < 110 and st.vertical_direction == 0 and f % 14 < 5:
            btns.append("A")
        elif st.vertical_direction == 1:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_grab")
    else:
        raise TimeoutError(f"{label}: failed to collect Grapple Beam: {session.state}")

    for _ in range(90):
        st = session.state
        if int(st.samus_y) <= 544 and st.vertical_direction == 0 and int(st.samus_x) <= 56:
            break
        d = "LEFT" if int(st.samus_x) > 42 else None
        hold(
            session,
            1,
            *((d,) if d else ()),
            *(("A",) if st.vertical_direction == 1 and int(st.samus_y) > 530 else ()),
            reason=f"{label}_r35",
        )
    for ty in (411, 283, 155):
        for _ in range(130):
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if y <= ty + 4 and st.vertical_direction == 0 and x <= 56:
                break
            if st.vertical_direction == 0:
                if x < 44:
                    hold(session, 1, "RIGHT", reason=f"{label}_edge")
                else:
                    hold(session, 7, "RIGHT", "A", "B", reason=f"{label}_jout")
            elif st.vertical_direction == 1:
                if y < ty - 18:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_cut")
                elif x < 62 and y > ty + 16:
                    hold(session, 1, "RIGHT", "A", "B", reason=f"{label}_out")
                elif y < ty + 24:
                    hold(session, 1, "LEFT", "A", "B", reason=f"{label}_curl")
                else:
                    hold(session, 1, "A", reason=f"{label}_up")
            else:
                d = "LEFT" if x > 42 else None
                hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_land")
        else:
            raise TimeoutError(f"{label}: failed ledge y={ty}: {session.state}")

    _grapple_swing_east(
        session, jump_x=0, fire_x=36, jump_hold=0, rel_dx=28, max_sw=34, launch_f=16, label=f"{label}_sw"
    )
    cap_r = _tile_addr(6, 14, 16)
    for f in range(120):
        st = session.state
        if _in_door(st, ROOM_GRAPPLE_TOP):
            return wait_ordinary_room(session, ROOM_GRAPPLE_TOP, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(session.env, cap_r) >> 12) == 0
        btns = ["RIGHT", "B"]
        if st.selected_item != 0:
            btns.append("Y")
        elif not cap_open_now and f % 4 == 0:
            btns.append("X")
        if st.vertical_direction == 0 and int(st.samus_y) > 142 and f % 8 < 4:
            btns.append("A")
        elif st.vertical_direction == 1 and int(st.samus_y) > 125:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_door")
    raise TimeoutError(f"{label}: top-right door timeout: {session.state}")


def play_sn_grapple_top_to_grapple_exit(session: ControllerSession) -> SuperMetroidState:
    """0xAC00 -> midair Grapple Jump east across pit -> 0xABD2."""
    label = "sn_gr_top_to_exit"
    require_room(session, ROOM_GRAPPLE_TOP, label)
    _grapple_swing_east(
        session, jump_x=166, fire_x=180, jump_hold=8, rel_dx=34, max_sw=34, launch_f=22, label=f"{label}_sw"
    )
    cap_r = _tile_addr(6, 30, 32)
    for f in range(110):
        st = session.state
        if _in_door(st, ROOM_GRAPPLE_EXIT):
            return wait_ordinary_room(session, ROOM_GRAPPLE_EXIT, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(session.env, cap_r) >> 12) == 0
        btns = ["RIGHT", "B"]
        if st.selected_item != 0:
            btns.append("Y")
        elif not cap_open_now and f % 4 == 0:
            btns.append("X")
        if st.vertical_direction == 1 and int(st.samus_y) > 125:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_door")
    raise TimeoutError(f"{label}: east door timeout: {session.state}")


def play_sn_grapple_exit_to_post_croc_jump(session: ControllerSession) -> SuperMetroidState:
    """0xABD2 -> climb shaft to top-right door (14, 6) -> 0xAB64."""
    label = "sn_gr_exit_to_jump"
    require_room(session, ROOM_GRAPPLE_EXIT, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    cap_tr = _tile_addr(6, 14, 16)
    spec = BeamSpec(
        room=ROOM_GRAPPLE_EXIT,
        guide=(
            (st0.samus_x, st0.samus_y),
            (120, 620),
            (195, 539),
            (128, 459),
            (96, 363),
            (24, 240),
            (185, 139),
            (236, 139),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "R+B+X")),
        goal="door",
        goal_x=(205, 256),
        goal_y=(96, 168),
        chunk=3,
        width=180,
        per_cell=24,
        tube=120.0,
        speed_weight=12.0,
        energy_weight=8.0,
        max_damage=70,
        max_frames=300,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_tr),
    )
    return play_door_leg(session, (spec,), ROOM_POST_CROC_JUMP, label=label, keep=4, settle_frames=260)


def play_sn_post_croc_jump_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """0xAB64 (west entry) -> 2 Grapple Jumps -> 1 Super on Green Gate (41, 5) -> 0xAB07."""
    label = "sn_gr_jump_to_shaft"
    require_room(session, ROOM_POST_CROC_JUMP, label)
    e = session.env

    _grapple_swing_east(
        session, jump_x=70, fire_x=130, jump_hold=14, rel_dx=42, max_sw=36, launch_f=28, label=f"{label}_p1"
    )
    for _ in range(50):
        st = session.state
        if int(st.samus_x) >= 294 and st.vertical_direction == 0 and int(st.samus_y) <= 150:
            break
        hold(session, 1, "RIGHT", "B", *(("A",) if st.vertical_direction == 1 else ()), reason=f"{label}_l1")

    _grapple_swing_east(
        session, jump_x=392, fire_x=502, jump_hold=24, rel_dx=44, max_sw=36, launch_f=28, label=f"{label}_p2"
    )
    for _ in range(60):
        st = session.state
        if int(st.samus_x) >= 644 and st.vertical_direction == 0 and int(st.samus_y) <= 150:
            break
        hold(session, 1, "RIGHT", "B", *(("A",) if st.vertical_direction == 1 else ()), reason=f"{label}_l2")

    gate_tile = _tile_addr(8, 42, 48)
    cap_e = _tile_addr(6, 46, 48)
    if (read_wram_u16(e, gate_tile) >> 12) != 0:
        if int(session.state.super_missiles) < 1:
            raise RuntimeError(f"{label}: need >=1 Super for 0xAB64 Green Gate: {session.state}")
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s0 = int(session.state.super_missiles)
        fired = False
        for f in range(90):
            st = session.state
            if (read_wram_u16(e, gate_tile) >> 12) == 0:
                break
            x = int(st.samus_x)
            if x < 652:
                hold(session, 1, "RIGHT", reason=f"{label}_ga_r")
            elif x > 664:
                hold(session, 1, "LEFT", reason=f"{label}_ga_l")
            elif not fired:
                hold(session, 4, "UP", reason=f"{label}_aim_u")
                st2 = hold(session, 2, "UP", "X", reason=f"{label}_fire_s")
                if int(st2.super_missiles) < s0:
                    fired = True
            else:
                if st.selected_item != 0:
                    hold(session, 1, "Y", reason=f"{label}_cancel_s")
                else:
                    hold(session, 1, reason=f"{label}_wait_g")

    for f in range(120):
        st = session.state
        if _in_door(st, ROOM_POST_CROC_SHAFT):
            return wait_ordinary_room(session, ROOM_POST_CROC_SHAFT, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(e, cap_e) >> 12) == 0
        btns = ["RIGHT", "B"]
        if st.selected_item != 0:
            btns.append("Y")
        elif not cap_open_now and f % 4 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_door")
    raise TimeoutError(f"{label}: east door timeout: {session.state}")


def play_sn_post_croc_shaft_top_to_post_croc(session: ControllerSession) -> SuperMetroidState:
    """0xAB07 (top-left entry from 0xAB64) -> shoot ceiling door (6, 2) -> jump up into 0xAA82."""
    label = "sn_gr_shaft_top_to_post"
    require_room(session, ROOM_POST_CROC_SHAFT, label)
    ensure_beam_ready(session, label=label)
    e = session.env
    cap_top = _tile_addr(2, 6, 16)
    a_prev = False
    for f in range(200):
        st = session.state
        if _in_door(st, ROOM_POST_CROC):
            return wait_ordinary_room(session, ROOM_POST_CROC, settle_frames=260, label=label)
        x = int(st.samus_x)
        cap_open_now = (read_wram_u16(e, cap_top) >> 12) == 0
        if x < 110:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run_r")
            a_prev = False
        elif x > 144:
            hold(session, 1, "LEFT", "B", reason=f"{label}_run_l")
            a_prev = False
        elif not cap_open_now:
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_top")
            a_prev = False
        else:
            if st.vertical_direction == 0 and a_prev:
                hold(session, 1, reason=f"{label}_rel")
                a_prev = False
            else:
                d = "RIGHT" if x < 122 else ("LEFT" if x > 134 else None)
                hold(session, 1, *((d,) if d else ()), "A", reason=f"{label}_jump_top")
                a_prev = True
    raise TimeoutError(f"{label}: ceiling door timeout: {session.state}")


def play_sn_post_croc_bottom_to_crocomire(session: ControllerSession) -> SuperMetroidState:
    """0xAA82 (bottom entry from 0xAB07) -> optional F213 E-topup to >=195 -> climb to (30, 6) -> 0xA98D."""
    label = "sn_gr_post_to_croc"
    require_room(session, ROOM_POST_CROC, label)
    ensure_beam_ready(session, label=label)
    e = session.env
    if int(session.state.health) < 195:
        for _ in range(90):
            st = session.state
            if int(st.samus_x) >= 245 and st.vertical_direction == 0 and int(st.samus_y) <= 430:
                break
            btns = ["RIGHT", "B"]
            if int(st.samus_x) < 220 and (
                (st.vertical_direction == 0 and int(st.samus_y) > 420)
                or (st.vertical_direction == 1 and int(st.samus_y) > 375)
            ):
                btns.append("A")
            hold(session, 1, *btns, reason=f"{label}_chute")
        for f in range(1100):
            st = session.state
            if int(st.health) >= 195:
                break
            drops = [
                d
                for d in live_drops(e.get_ram(), include_enemy_drops=True)
                if 210 <= d[1] <= 355 and 350 <= d[2] <= 460
            ]
            if drops:
                _, dx, dy = min(drops, key=lambda d: abs(d[1] - int(st.samus_x)))
                btns: list[str] = []
                if int(st.samus_x) < dx - 6:
                    btns += ["RIGHT", "B"]
                elif int(st.samus_x) > dx + 6:
                    btns += ["LEFT", "B"]
                if dy < int(st.samus_y) - 18 and st.vertical_direction == 0:
                    btns.append("A")
                elif st.vertical_direction == 1:
                    btns.append("A")
                hold(session, 1, *btns, reason=f"{label}_grab")
            else:
                btns = []
                if int(st.samus_x) > 268:
                    btns += ["LEFT", "B"]
                elif int(st.samus_x) < 252:
                    btns += ["RIGHT", "B"]
                elif st.facing != 8:
                    btns.append("RIGHT")
                if f % 5 == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_farm")
    return play_sn_post_croc_to_crocomire(session)


def play_sn_crocomire_to_croc_speedway(session: ControllerSession) -> SuperMetroidState:
    """0xA98D (west entry from 0xAA82) -> zero-acid west pillars -> ceiling door (54, 2) -> 0xA923."""
    label = "sn_gr_croc_to_sw"
    require_room(session, ROOM_CROCOMIRE, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    if int(st0.samus_x) < 290:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CROCOMIRE,
                guide=((st0.samus_x, st0.samus_y), (120, 118), (200, 134), (255, 148), (315, 155)),
                chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A")),
                goal="region",
                goal_x=(292, 360),
                goal_y=(130, 160),
                goal_grounded=True,
                chunk=3,
                width=120,
                per_cell=18,
                tube=110.0,
                speed_weight=12.0,
                energy_weight=10.0,
                max_damage=45,
                max_frames=160,
                smooth=False,
            ),
            label=f"{label}_pillars",
        )
    cap_top = _tile_addr(2, 54, 128)
    a_prev = False
    for f in range(360):
        st = session.state
        if _in_door(st, ROOM_CROC_SPEEDWAY):
            return wait_ordinary_room(session, ROOM_CROC_SPEEDWAY, settle_frames=380, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        if x < 868:
            need_hop = 500 <= x <= 575 and y > 158
            btns = ["RIGHT", "B"]
            if need_hop:
                if st.vertical_direction == 0 and not a_prev:
                    btns.append("A")
                    a_prev = True
                elif st.vertical_direction == 1:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
            else:
                a_prev = False
                if f % 2 == 0 and st.vertical_direction == 0:
                    btns.append("L")
            hold(session, 1, *btns, reason=f"{label}_run_e")
        elif x > 922:
            hold(session, 1, "LEFT", "B", reason=f"{label}_align_l")
            a_prev = False
        else:
            cap_open_now = (read_wram_u16(session.env, cap_top) >> 12) == 0
            if not cap_open_now:
                hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_top")
                a_prev = False
            elif st.vertical_direction == 0 and a_prev:
                hold(session, 1, reason=f"{label}_rel_top")
                a_prev = False
            else:
                d = "LEFT" if x > 904 else ("RIGHT" if x < 888 else None)
                hold(session, 1, *((d,) if d else ()), "A", reason=f"{label}_jump_top")
                a_prev = True
    raise TimeoutError(f"{label}: ceiling door timeout: {session.state}")


# =============================================================================
# Phase 3B-5: Ice Beam + 50M via 0xAA0E Frog Connector (0xA923 <-> 0xAA0E <-> 0xA7DE)
# =============================================================================

def _grapple_ceiling_traverse(
    session: ControllerSession,
    *,
    go_east: bool,
    jump_x: int,
    done_x: int,
    final_gx: int = 520,
    rel_ang: int | None = None,
    gj_ang: int | None = None,
    max_frames: int = 380,
    label: str = "sn_gceil",
) -> None:
    """Fast reactive Grapple ceiling swing + Grapple Jump landing across r02 0xE blocks."""
    env = session.env
    fwd = "RIGHT" if go_east else "LEFT"
    if rel_ang is None:
        rel_ang = 0x7E00 if go_east else 0x8200
    sw_f = 0
    for f in range(max_frames):
        st = session.state
        gfn = read_wram_u16(env, _ADDR_GRAPPLE_FN)
        ang = read_wram_u16(env, _ADDR_GRAPPLE_ANG)
        gx = read_wram_u16(env, _ADDR_GRAPPLE_X)
        x, y = int(st.samus_x), int(st.samus_y)
        reached = ((x >= done_x) if go_east else (x <= done_x)) and y <= 165
        if reached and gfn == 0xC4F0:
            if st.selected_item != 0:
                hold(session, 1, fwd, "B", *(("Y",) if f % 2 == 0 else ()), reason=f"{label}_beam")
                continue
            if st.vertical_direction == 0:
                return
            hold(session, 1, fwd, "B", reason=f"{label}_land")
            continue
        if st.selected_item != 4:
            hold(session, 1, fwd, "B", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel_g")
            continue
        before_jump = (x < jump_x) if go_east else (x > jump_x)
        at_jump = (abs(x - jump_x) <= 18) and y <= 148 and st.vertical_direction == 0
        if before_jump and y <= 148 and gfn == 0xC4F0:
            hold(session, 1, fwd, "B", reason=f"{label}_run")
        elif at_jump and gfn == 0xC4F0:
            hold(session, 1, fwd, "B", "A", "R", reason=f"{label}_j0")
        elif gfn == 0xC79D:
            sw_f += 1
            in_final = (gx >= final_gx) if go_east else (gx <= final_gx)
            if in_final:
                if gj_ang is not None:
                    trig = (ang <= gj_ang and ang > 0x1000) if go_east else (ang >= gj_ang and ang < 0xF000)
                else:
                    trig = (x >= gx + 36) if go_east else (x <= gx - 36)
                if trig or sw_f >= 40:
                    hold(session, 2, fwd, "B", "A", "X", reason=f"{label}_gj1")
                    hold(session, 36, fwd, "B", "A", reason=f"{label}_gj2")
                    sw_f = 0
                elif gj_ang is not None:
                    hold(session, 1, fwd, "B", "X", "UP", reason=f"{label}_sw_f")
                else:
                    hold(session, 1, fwd, "DOWN", "X", reason=f"{label}_sw_f")
            else:
                release = (ang <= rel_ang and ang > 0x1000) if go_east else (ang >= rel_ang and ang < 0xF000)
                if release:
                    hold(session, 3, fwd, "B", "A", reason=f"{label}_rel")
                    sw_f = 0
                else:
                    hold(session, 1, fwd, "B", "X", "UP", reason=f"{label}_swing")
        elif gfn == 0xC703:
            sw_f = 0
            hold(session, 1, fwd, "R", "X", reason=f"{label}_ext")
        else:
            sw_f = 0
            if f % 2 == 0:
                hold(session, 1, fwd, "R", reason=f"{label}_prep")
            else:
                hold(session, 1, fwd, "R", "X", reason=f"{label}_fire")
    raise TimeoutError(f"{label}: failed Grapple ceiling traverse to x={done_x}: {session.state}")


def play_sn_croc_speedway_east_climb_to_frog(session: ControllerSession) -> SuperMetroidState:
    """0xA923 east screen 12 (from 0xAFCE or 0xA98D) -> climb -> top-west blue door (192,6) -> 0xAA0E."""
    label = "sn_3b_csw_climb_to_frog"
    require_room(session, ROOM_CROC_SPEEDWAY, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    # 1. Jump through r36 center gap (c199..200) onto r35/r36 right shelf (under r31 c204..205 gap!).
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CROC_SPEEDWAY,
            guide=((st0.samus_x, st0.samus_y), (3200, 620), (3200, 565), (3272, 540)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(3245, 3295),
            goal_y=(520, 565),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=20,
            tube=80.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=180,
            smooth=False,
        ),
        label=f"{label}_r36",
    )
    # 2. Hop up c204..205 past r31 platform onto r31 (3220, 475).
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CROC_SPEEDWAY,
            guide=((st1.samus_x, st1.samus_y), (3280, 500), (3220, 475)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(3140, 3260),
            goal_y=(440, 492),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=20,
            tube=80.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=180,
            smooth=False,
        ),
        label=f"{label}_r31",
    )
    # 3. Climb r31 -> r26 -> r21 -> r17 -> r12 -> top-west blue door (193,6) -> 0xAA0E.
    st2 = session.state
    cap_tl = _tile_addr(6, 193, 208)
    spec = BeamSpec(
        room=ROOM_CROC_SPEEDWAY,
        guide=(
            (st2.samus_x, st2.samus_y),
            (3200, 405),
            (3235, 345),
            (3170, 315),
            (3155, 270),
            (3225, 250),
            (3235, 175),
            (3150, 139),
            (3096, 139),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X")),
        goal="door",
        goal_x=(3072, 3120),
        goal_y=(96, 168),
        chunk=3,
        width=220,
        per_cell=26,
        tube=120.0,
        speed_weight=10.0,
        energy_weight=6.0,
        max_damage=95,
        max_frames=420,
        max_drop=96,
        miss_cost=14.0,
        footing_quota=0.25,
        segment_climbing=True,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_tl),
    )
    return play_door_leg(session, (spec,), ROOM_FROG_CONNECTOR, label=label, keep=4, settle_frames=260)


def play_sn_frog_connector_to_business(session: ControllerSession) -> SuperMetroidState:
    """0xAA0E (east entry from 0xA923) -> climb east -> Grapple west -> Missile (13,9) [50M] -> 0xA7DE."""
    label = "sn_3b_frog_to_biz"
    require_room(session, ROOM_FROG_CONNECTOR, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_FROG_CONNECTOR,
            guide=(
                (st0.samus_x, st0.samus_y),
                (964, 340),
                (964, 290),
                (912, 235),
                (968, 185),
                (968, 139),
                (860, 139),
            ),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(780, 910),
            goal_y=(108, 155),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=26,
            tube=96.0,
            speed_weight=10.0,
            energy_weight=6.0,
            max_damage=95,
            max_frames=360,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            smooth=False,
        ),
        label=f"{label}_climb_e",
    )
    # Fast reactive Grapple ceiling traverse west (c39..c22 -> west ledge x<=275, y<=165)!
    _grapple_ceiling_traverse(
        session,
        go_east=False,
        jump_x=745,
        done_x=275,
        final_gx=415,
        rel_ang=0x8100,
        gj_ang=0x8F00,
        max_frames=360,
        label=f"{label}_grapple_w",
    )
    ensure_beam_ready(session, label=label)

    # Grab Missile (13, 9) -> +5 max M (50 max M!).
    m0 = int(session.state.max_missiles)
    miss_tile = _tile_addr(9, 13, 64)
    if (read_wram_u16(env, miss_tile) >> 12) != 0:
        for _ in range(140):
            if int(session.state.max_missiles) > m0:
                wait_sn_message(session, label=f"{label}_m_msg")
                break
            d = "LEFT" if int(session.state.samus_x) > 216 else "RIGHT"
            hold(session, 1, d, "B", reason=f"{label}_grab_m")

    # Green gate (5,7) [0xC836 param=0x000A] requires 1 Super Missile from east (x~152..170, jump to y<=104, fire LEFT).
    gate_body = _tile_addr(7, 6, 64)
    if (read_wram_u16(env, gate_body) >> 12) != 0:
        fast_select_weapon(session, 2, label=f"{label}_g_sel")
        fired = False
        s0 = int(session.state.super_missiles)
        for f in range(140):
            if (read_wram_u16(env, gate_body) >> 12) == 0:
                break
            st = session.state
            x = int(st.samus_x)
            if int(st.super_missiles) < s0:
                fired = True
            if fired:
                hold(session, 1, "LEFT", "B", *(("Y",) if st.selected_item != 0 and f % 2 == 0 else ()), reason=f"{label}_g_wait")
            elif st.vertical_direction == 0 and x > 172:
                hold(session, 1, "LEFT", "B", reason=f"{label}_g_l")
            elif st.vertical_direction == 0 and x < 146:
                hold(session, 1, "RIGHT", reason=f"{label}_g_r")
            elif st.vertical_direction == 0:
                hold(session, 1, "A", reason=f"{label}_g_j")
            elif int(st.samus_y) <= 108 and f % 4 == 0:
                hold(session, 1, "LEFT", "X", reason=f"{label}_g_sh")
            elif st.vertical_direction == 1 and int(st.samus_y) > 95:
                hold(session, 1, "A", reason=f"{label}_g_r")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_g_f")
        ensure_beam_ready(session, label=label)

    cap_w = _tile_addr(6, 1, 64)
    for f in range(180):
        st = session.state
        if _in_door(st, ROOM_BUSINESS):
            return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(env, cap_w) >> 12) == 0
        hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_exit_w")
    raise TimeoutError(f"{label}: failed to exit 0xAA0E west to 0xA7DE: {session.state}")


def play_sn_business_bottom_to_ice_gate(session: ControllerSession) -> SuperMetroidState:
    """0xA7DE (bottom-right entry from 0xAA0E) -> shoot r90 -> climb -> green door (1,54) -> 0xA815."""
    label = "sn_3b_biz_bot_to_ice"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    r90_c7 = _tile_addr(90, 7, 16)
    r90_c8 = _tile_addr(90, 8, 16)

    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=((st0.samus_x, st0.samus_y), (160, 1650), (128, 1580), (128, 1498)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "A+U+X")),
            goal="region",
            goal_x=(96, 160),
            goal_y=(1456, 1524),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=22,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=240,
            smooth=False,
        ),
        label=f"{label}_to_r95",
    )
    for f in range(90):
        if (read_wram_u16(env, r90_c7) >> 12) == 0 or (read_wram_u16(env, r90_c8) >> 12) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_shoot_r90")

    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(
                (st1.samus_x, st1.samus_y),
                (128, 1410),
                (80, 1340),
                (132, 1290),
                (108, 1225),
                (64, 1160),
                (108, 1065),
                (116, 985),
                (56, 907),
            ),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(38, 76),
            goal_y=(888, 916),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=26,
            tube=130.0,
            speed_weight=10.0,
            energy_weight=6.0,
            max_damage=95,
            max_frames=460,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            smooth=False,
        ),
        label=f"{label}_climb_ice",
    )
    cap_addr = _tile_addr(54, 1, 16)
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(160):
        st = session.state
        if _in_door(st, ROOM_ICE_GATE):
            st_out = wait_ordinary_room(session, ROOM_ICE_GATE, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(env, cap_addr) >> 12) == 0
        if not cap_open_now and not fired:
            if st.samus_x < 46:
                hold(session, 1, "RIGHT", reason=f"{label}_step")
                continue
            if st.selected_item != 2:
                fast_select_weapon(session, 2, label=f"{label}_sel_s")
                continue
            if st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face")
                continue
            st2 = hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_fire")
            if int(st2.super_missiles) < s0:
                fired = True
        else:
            if st.selected_item != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel")
                continue
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: failed to enter Ice Gate: {session.state}")


def play_sn_business_ice_lip_to_crumble(session: ControllerSession) -> SuperMetroidState:
    """0xA7DE (from Ice Gate at (47,907)) -> drop 14 tiles to r70 yellow door (70,1) [1 PB] -> 0xA8F8 Crumble Shaft."""
    label = "sn_3b_biz_ice_to_crumble"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Fast drop from (47, 907) onto r74 west shelf (46..58, 1163) right beside yellow door (70, 1).
    for f in range(180):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if y >= 1148 and x <= 62 and st.vertical_direction == 0:
            break
        if y < 1130:
            tx = 122 if y < 965 else (74 if y < 1065 else 54)
            d = "RIGHT" if x < tx - 6 else ("LEFT" if x > tx + 6 else None)
            btns = [d, "B"] if d else []
            if f % 6 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_drop")
        else:
            d = "LEFT" if x > 54 else ("RIGHT" if x < 42 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_align")

    # 2. Open yellow door (70, 1) [PLM 0xC860 param=0x004C] with 1 PB if still locked, then exit west -> 0xA8F8!
    yellow_open = bool(read_wram_u8(env, 0xD8B0 + (0x4C >> 3)) & (1 << (0x4C & 7)))
    if not yellow_open:
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(180):
            if bool(read_wram_u8(env, 0xD8B0 + (0x4C >> 3)) & (1 << (0x4C & 7))) and read_room_tile_type(env, 70, 1) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        unmorph(session)
        ensure_beam_ready(session, label=label)

    cap_w = _tile_addr(70, 1, 16)
    for f in range(120):
        st = session.state
        if _in_door(st, ROOM_CRUMBLE_SHAFT):
            return wait_ordinary_room(session, ROOM_CRUMBLE_SHAFT, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(env, cap_w) >> 12) == 0
        hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: failed to exit 0xA7DE (70,1) to 0xA8F8: {session.state}")


def _farm_0xaf72_safe_scoop(
    session: ControllerSession,
    *,
    want_m: int,
    want_s: int,
    want_pb: int,
    want_r: int = 0,
    want_e: int = 0,
    max_frames: int = 12000,
    label: str = "sn_3b_unfarm_scoop",
) -> None:
    """Safe-scoop infinite (304,448) F213 Gamets in 0xAF72 from ledge x~332..342 (never dives into lava chute).

    Net-positive HP even under 10 E/s Upper Norfair HELL heat: heals E -> max_E, overflows
    into Reserve (R -> 200/200!), and tops off M, S, and PB dynamically.
    """
    env = session.env
    a_prev = False
    for f in range(max_frames):
        st = session.state
        if (
            int(st.missiles) >= min(want_m, int(st.max_missiles))
            and int(st.super_missiles) >= min(want_s, int(st.max_super_missiles))
            and int(st.power_bombs) >= min(want_pb, int(st.max_power_bombs))
            and int(st.reserve_health) >= min(want_r, int(st.max_reserve_health))
            and int(st.health) >= min(want_e, int(st.max_health) - 3)
        ):
            return
        if int(st.health) <= 160 and int(st.reserve_health) == 0:
            return
        x, y = int(st.samus_x), int(st.samus_y)
        drops = [
            d
            for d in live_drops(env.get_ram(), include_enemy_drops=True)
            if 250 <= d[1] <= 375 and 350 <= d[2] <= 415
        ]
        if drops:
            _, dx, dy = min(drops, key=lambda d: abs(d[1] - x) + abs(d[2] - y))
            btns: list[str] = []
            if x < dx - 4:
                btns += ["RIGHT", "B"]
            elif x > dx + 4:
                btns += ["LEFT", "B"]
            over_pit = (284 <= x <= 324) or y > 400 or dy < y - 16
            if over_pit and st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif over_pit and st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_grab")
        elif y > 400 or x < 326:
            btns = ["RIGHT", "B"]
            need_hop = y > 400 or (284 <= x <= 324)
            if need_hop and st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif need_hop and st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_back")
        elif x > 342:
            a_prev = False
            hold(session, 1, "LEFT", "B", reason=f"{label}_l")
        elif st.facing != 4:
            a_prev = False
            hold(session, 1, "LEFT", reason=f"{label}_face")
        else:
            a_prev = False
            gy = min(
                (
                    read_wram_u16(env, 0x0F78 + i * 0x40 + 6)
                    for i in range(1, 6)
                    if read_wram_u16(env, 0x0F78 + i * 0x40) == 0xF213
                ),
                default=999,
            )
            if gy <= 410:
                btns = ["L"] if gy > 395 else []
                if f % 4 == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_kill")
            else:
                hold(session, 1, reason=f"{label}_wait")


def _exit_0xaf72_west_to_b139(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """From 0xAF72 east/center farm floor (x~250..350, y=395), hop west, open c6 gate if closed, exit to 0xB139."""
    env = session.env
    st1 = session.state
    if int(st1.samus_x) > 175:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_UPPER_NORFAIR_FARM,
                guide=((st1.samus_x, st1.samus_y), (256, 395), (156, 395)),
                chords=with_pumps(("-", "L", "R", "L+B", "A", "L+A", "L+B+A")),
                goal="region",
                goal_x=(122, 174),
                goal_y=(374, 405),
                goal_grounded=True,
                chunk=3,
                width=160,
                per_cell=20,
                tube=115.0,
                speed_weight=14.0,
                energy_weight=6.0,
                max_damage=60,
                max_frames=160,
                smooth=False,
            ),
            label=f"{label}_to_gate",
        )
    gate_tile = _tile_addr(24, 6, 32)
    cap_sw = _tile_addr(22, 1, 32)
    for f in range(360):
        st = session.state
        if _in_door(st, ROOM_GREEN_BUBBLES_SHAFT):
            return wait_ordinary_room(session, ROOM_GREEN_BUBBLES_SHAFT, settle_frames=260, label=label)
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        gate_open = int(st.samus_x) < 104 or (read_wram_u16(env, gate_tile) >> 12) == 0
        if not gate_open:
            if int(st.samus_y) > 402:
                hold(session, 1, "LEFT", "B", *(("A",) if f % 10 < 5 else ()), reason=f"{label}_hop_pit")
            elif int(st.samus_x) > 168:
                hold(session, 1, "LEFT", "B", reason=f"{label}_g_l")
            elif int(st.samus_x) < 126:
                hold(session, 1, "RIGHT", reason=f"{label}_g_r")
            elif st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_g_f")
            elif (f % 20) < 10:
                hold(session, 1, "R", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_wave_diag")
            else:
                hold(session, 1, "A", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_wave_hop")
        else:
            cap_open_now = (read_wram_u16(env, cap_sw) >> 12) == 0
            if not cap_open_now and f % 6 == 0:
                hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door")
            else:
                hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: failed to exit 0xAF72 west door to 0xB139: {session.state}")


def play_sn_un_farm_topoff_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """0xAF72 (bottom-left entry from 0xB139) -> safe-scoop F213 full refill (R=200, M=45, S=15, PB>=9, E~full) -> 0xB139."""
    label = "sn_3b_unfarm_topoff"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Shoot west blue gate (21, 5) from west side and hop east onto r26 c20..24 ledge (x=336, y=395).
    gate_body = _tile_addr(22, 6, 32)
    for f in range(120):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 50:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_g_r")
        elif x > 76:
            hold(session, 1, "LEFT", reason=f"{label}_g_l")
        else:
            hold(session, 1, "RIGHT", "R", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_g_sh")

    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st0.samus_x, st0.samus_y), (168, 395), (256, 395), (336, 395)),
            chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "R+B+A")),
            goal="region",
            goal_x=(322, 360),
            goal_y=(376, 405),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=18,
            tube=100.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=45,
            max_frames=160,
            smooth=False,
        ),
        label=f"{label}_to_spawner",
    )

    # 2. Safe-scoop farm (304,448) F213 Gamets: fills R -> max_R (200/200), M -> 45, S -> 15, PB >= 9, E -> ~max_E!
    st_mid = session.state
    want_pb = 19 if int(st_mid.max_power_bombs) >= 20 else 9
    _farm_0xaf72_safe_scoop(
        session,
        want_m=44,
        want_s=15,
        want_pb=want_pb,
        want_r=int(st_mid.max_reserve_health),
        want_e=int(st_mid.max_health) - 3,
        max_frames=14000,
        label=f"{label}_farm",
    )

    # 3. Hop west across pits, reopen c6 blue gate with Wave if needed, exit west blue door (22, 1) -> 0xB139.
    return _exit_0xaf72_west_to_b139(session, label=label)


def play_sn_un_farm_down_and_topoff_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """0xAF72 (top-right entry from 0xACB3 after Bubble CF) -> drop r18 -> safe-scoop M=45, S=15, PB>=19, R=200 -> 0xB139."""
    label = "sn_3b_unfarm_down_topoff"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    _drain_reserve_if_low(session, min_hp=55, label=label)

    # 1. Drop down r18 shot blocks onto r25 floor (x=245..275, y=395), then hop east onto x=336 ledge.
    st0 = session.state
    blk1 = _tile_addr(18, 14, 32)
    blk2 = _tile_addr(18, 16, 32)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st0.samus_x, st0.samus_y), (350, 139), (255, 139), (255, 250), (255, 395), (336, 395)),
            chords=with_pumps((
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "R+B+A", "D", "D+X", "D+L+X", "L+X", "X",
            )),
            goal="region",
            goal_x=(322, 360),
            goal_y=(376, 405),
            goal_grounded=True,
            watch=((blk1, 0x1000), (blk2, 0x1000)),
            reward=((blk1, 0x1000, 0, 220.0), (blk2, 0x1000, 0, 220.0)),
            chunk=3,
            width=180,
            per_cell=22,
            tube=125.0,
            speed_weight=12.0,
            energy_weight=8.0,
            max_damage=75,
            max_frames=260,
            smooth=False,
        ),
        label=f"{label}_drop",
    )
    if is_morph(session.state.pose):
        unmorph(session)

    # 2. Safe-scoop farm (304,448) F213 Gamets: preserves R=200/200 & E~799 while filling M>=44, S=15, PB>=19!
    st_mid = session.state
    _farm_0xaf72_safe_scoop(
        session,
        want_m=44,
        want_s=15,
        want_pb=19,
        want_r=int(st_mid.max_reserve_health),
        want_e=int(st_mid.max_health) - 25,
        max_frames=16000,
        label=f"{label}_farm",
    )

    # 3. Exit west blue door (22, 1) -> 0xB139.
    return _exit_0xaf72_west_to_b139(session, label=label)


def play_sn_business_ice_lip_to_frog(session: ControllerSession) -> SuperMetroidState:
    """0xA7DE (from Ice Gate at (39,907)) -> drop shaft -> shoot r90 -> bottom-right door (14,102) -> 0xAA0E."""
    label = "sn_3b_biz_ice_to_frog"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    r90_c7 = _tile_addr(90, 7, 16)
    r90_c8 = _tile_addr(90, 8, 16)

    for f in range(220):
        st = session.state
        if int(st.samus_y) >= 1410 and st.vertical_direction == 0:
            break
        if int(st.samus_y) >= 1610:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        tx = 120 if y < 970 else (176 if y < 1120 else (148 if y < 1300 else 120))
        d = "RIGHT" if x < tx - 6 else ("LEFT" if x > tx + 6 else None)
        if y >= 1340 and st.vertical_direction == 2:
            hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_drop_shoot")
        else:
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop1")

    for f in range(180):
        st = session.state
        if int(st.samus_y) >= 1610:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        open_r90 = (read_wram_u16(env, r90_c7) >> 12) == 0 or (read_wram_u16(env, r90_c8) >> 12) == 0
        if open_r90:
            tx = 160 if 1460 <= y <= 1545 else 128
            d = "RIGHT" if x < tx - 6 else ("LEFT" if x > tx + 6 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_fall2")
        elif x < 112:
            hold(session, 1, "RIGHT", reason=f"{label}_al_r")
        elif x > 144:
            hold(session, 1, "LEFT", reason=f"{label}_al_l")
        elif st.vertical_direction == 0:
            hold(session, 4, "A", reason=f"{label}_hop")
        else:
            hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_d")

    cap_e = _tile_addr(102, 14, 16)
    for f in range(180):
        st = session.state
        if _in_door(st, ROOM_FROG_CONNECTOR):
            return wait_ordinary_room(session, ROOM_FROG_CONNECTOR, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(env, cap_e) >> 12) == 0
        hold(session, 1, "RIGHT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_exit_e")
    raise TimeoutError(f"{label}: failed to exit 0xA7DE bottom-right to 0xAA0E: {session.state}")


def play_sn_frog_connector_to_croc_speedway(session: ControllerSession) -> SuperMetroidState:
    """0xAA0E (west entry from 0xA7DE) -> Wave opens blue gate (7,5) -> Grapple east -> drop east -> 0xA923."""
    label = "sn_3b_frog_to_csw"
    require_room(session, ROOM_FROG_CONNECTOR, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    gate_body = _tile_addr(6, 6, 64)

    for f in range(180):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 44:
            hold(session, 1, "RIGHT", reason=f"{label}_g_r")
        elif x > 80:
            hold(session, 1, "LEFT", reason=f"{label}_g_l")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_g_f")
        else:
            hold(session, 1, "R", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_g_shoot")

    _grapple_ceiling_traverse(session, go_east=True, jump_x=262, done_x=715, final_gx=520, label=f"{label}_grapple_e")
    ensure_beam_ready(session, label=label)

    st1 = session.state
    spec = BeamSpec(
        room=ROOM_FROG_CONNECTOR,
        guide=((st1.samus_x, st1.samus_y), (964, 139), (964, 195), (912, 245), (964, 310), (964, 395), (1006, 395)),
        chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A")),
        goal="door",
        goal_x=(984, 1024),
        goal_y=(352, 424),
        chunk=3,
        width=180,
        per_cell=22,
        tube=120.0,
        speed_weight=14.0,
        energy_weight=6.0,
        max_damage=75,
        max_frames=260,
        extra_frames=6,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_CROC_SPEEDWAY, label=label, keep=4, settle_frames=260)


def play_sn_croc_speedway_top_drop_to_prerech(session: ControllerSession) -> SuperMetroidState:
    """0xA923 (top-west entry from 0xAA0E) -> drop screen 12 -> east door (206,38) -> 0xAFCE."""
    label = "sn_3b_csw_top_to_prerech"
    require_room(session, ROOM_CROC_SPEEDWAY, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    cap_e = _tile_addr(38, 206, 208)
    spec = BeamSpec(
        room=ROOM_CROC_SPEEDWAY,
        guide=(
            (st0.samus_x, st0.samus_y),
            (3225, 160),
            (3205, 300),
            (3205, 430),
            (3205, 580),
            (3260, 651),
            (3312, 651),
        ),
        chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "R+B+A", "R+X", "R+B+X")),
        goal="door",
        goal_x=(3280, 3328),
        goal_y=(608, 680),
        chunk=3,
        width=180,
        per_cell=22,
        tube=125.0,
        speed_weight=14.0,
        energy_weight=6.0,
        max_damage=75,
        max_frames=280,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_e),
    )
    try:
        return play_door_leg(session, (spec,), ROOM_PRE_RECHARGE, label=label, keep=4, settle_frames=260)
    except TimeoutError:
        from dataclasses import replace
        fb = replace(spec, width=220, tube=130.0, max_damage=180, max_frames=320)
        return play_door_leg(session, (fb,), ROOM_PRE_RECHARGE, label=f"{label}_fb", keep=4, settle_frames=260)


# =============================================================================
# Phase 3B-6: Speed Booster UP Climb (0xAFCE -> 0xB139 -> 0xAF72 -> 0xACB3 -> 0xB07A)
# =============================================================================

def play_sn_prerech_up_to_b139(session: ControllerSession) -> SuperMetroidState:
    """0xAFCE (from 0xB026 east door at x~984) -> shoot ceiling cap (2,54) -> jump/wall-kick -> 0xB139."""
    label = "sn_3b_prerech_up_to_b139"
    require_room(session, ROOM_PRE_RECHARGE, label)
    ensure_beam_ready(session, label=label)
    cap_top = _tile_addr(2, 54, 64)
    for f in range(90):
        if (read_wram_u16(session.env, cap_top) >> 12) == 0:
            break
        x = int(session.state.samus_x)
        if x > 916:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_cap")
        elif x < 876:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_cap_r")
        else:
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_open_cap")
    st0 = session.state
    spec = BeamSpec(
        room=ROOM_PRE_RECHARGE,
        guide=((st0.samus_x, st0.samus_y), (960, 120), (976, 80), (900, 48), (896, 12)),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
        goal="door",
        goal_x=(864, 928),
        goal_y=(0, 48),
        chunk=2,
        width=200,
        per_cell=26,
        tube=120.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_damage=75,
        max_frames=180,
        extra_frames=6,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_GREEN_BUBBLES_SHAFT, label=label, keep=4, settle_frames=260)


def play_sn_b139_climb_to_un_farm(session: ControllerSession) -> SuperMetroidState:
    """0xB139 (from bottom floor door) -> climb 3-screen shaft -> top-right door (15,6) -> 0xAF72."""
    label = "sn_3b_b139_climb_to_un_farm"
    require_room(session, ROOM_GREEN_BUBBLES_SHAFT, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    spec = BeamSpec(
        room=ROOM_GREEN_BUBBLES_SHAFT,
        guide=(
            (st0.samus_x, st0.samus_y),
            (128, 660),
            (128, 603),
            (72, 523),
            (128, 459),
            (184, 395),
            (128, 331),
            (72, 267),
            (128, 203),
            (192, 139),
            (244, 139),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
        goal="door",
        goal_x=(224, 256),
        goal_y=(96, 168),
        chunk=3,
        width=220,
        per_cell=26,
        tube=120.0,
        speed_weight=10.0,
        energy_weight=6.0,
        max_damage=95,
        max_frames=460,
        max_drop=96,
        miss_cost=14.0,
        footing_quota=0.25,
        segment_climbing=True,
        extra_frames=6,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_UPPER_NORFAIR_FARM, label=label, keep=4, settle_frames=260)


def play_sn_un_farm_up_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """0xAF72 (bottom-left from 0xB139) -> open blue gate (6,21) -> break r18 -> top-right (31,6) -> 0xACB3."""
    label = "sn_3b_un_farm_up_to_bubble"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    gate_body = _tile_addr(22, 6, 32)
    for f in range(180):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 50:
            hold(session, 1, "RIGHT", reason=f"{label}_g_r")
        elif x > 80:
            hold(session, 1, "LEFT", reason=f"{label}_g_l")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_g_f")
        else:
            hold(session, 1, "R", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_g_shoot")
    if (read_wram_u16(env, gate_body) >> 12) != 0:
        raise TimeoutError(f"{label}: 0xAF72 blue gate did not open from west: {session.state}")

    r18_c15 = _tile_addr(18, 15, 32)
    r18_c16 = _tile_addr(18, 16, 32)
    for f in range(160):
        st = session.state
        if (read_wram_u16(env, r18_c15) >> 12) == 0 or (read_wram_u16(env, r18_c16) >> 12) == 0:
            break
        x = int(st.samus_x)
        if x < 236:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_mid")
        elif x > 268:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_mid_l")
        else:
            hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_shoot_r18")

    st1 = session.state
    spec = BeamSpec(
        room=ROOM_UPPER_NORFAIR_FARM,
        guide=(
            (st1.samus_x, st1.samus_y),
            (248, 395),
            (256, 310),
            (248, 220),
            (270, 145),
            (360, 139),
            (496, 139),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "R+X")),
        goal="door",
        goal_x=(472, 512),
        goal_y=(96, 168),
        chunk=3,
        width=220,
        per_cell=26,
        tube=125.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_damage=95,
        max_frames=360,
        max_drop=96,
        miss_cost=14.0,
        footing_quota=0.25,
        segment_climbing=True,
        extra_frames=6,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_BUBBLE, label=label, keep=4, settle_frames=260)


def play_sn_bubble_bottom_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """0xACB3 (bottom-left from 0xAF72) -> PB r42 c4..5 -> climb to top-left -> Bat Cave (0xB07A)."""
    label = "sn_3b_bubble_bot_to_bat"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    blk_c4 = _tile_addr(42, 4, 32)
    blk_c5 = _tile_addr(42, 5, 32)

    if (read_wram_u16(env, blk_c4) >> 12) != 0 and (read_wram_u16(env, blk_c5) >> 12) != 0:
        if int(session.state.power_bombs) < 1:
            raise RuntimeError(f"{label}: need >=1 PB to shatter r42 c4..5: {session.state}")
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st0.samus_x, st0.samus_y), (112, 850), (120, 770), (88, 720)),
                chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
                goal="region",
                goal_x=(60, 128),
                goal_y=(690, 790),
                chunk=3,
                width=180,
                per_cell=22,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=6.0,
                max_damage=75,
                max_frames=220,
                smooth=False,
            ),
            label=f"{label}_to_r42",
        )
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(160):
            if (read_wram_u16(env, blk_c4) >> 12) == 0 or (read_wram_u16(env, blk_c5) >> 12) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        unmorph(session)
        ensure_beam_ready(session, label=label)

    # 2a. Climb through broken r42 c4..5 onto r38 west shelf (y <= 655).
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st1.samus_x, st1.samus_y), (105, 830), (76, 720), (76, 650), (88, 600)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(32, 140),
            goal_y=(560, 656),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=24,
            tube=130.0,
            speed_weight=10.0,
            energy_weight=6.0,
            max_damage=120,
            max_frames=320,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            smooth=False,
        ),
        label=f"{label}_climb_mid",
    )
    # 2b. Reuse proven BUBBLE_CLIMB_LEGS[0] + west_kick from r38 (66, 651) straight to top-left ledge (40, 139)!
    lower, _, _ = BUBBLE_CLIMB_LEGS
    play_climb(
        session,
        (replace(lower, goal_x=(48, 92), no_damage=False, max_damage=120),),
        label=f"{label}_leg1",
    )
    if session.state.samus_x < 46:
        hold(session, 6, "RIGHT", "B", reason=f"{label}_clear_save")
    st2 = session.state
    mid_pt = ((108, 325),) if st2.samus_y > 355 else ()
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st2.samus_x, st2.samus_y), *mid_pt, (44, 255), (72, 200), (128, 118)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
            goal="region",
            goal_x=(108, 185),
            goal_y=(70, 138),
            chunk=2,
            width=220,
            per_cell=26,
            tube=120.0,
            lookahead_segs=2,
            speed_weight=8.0,
            energy_weight=6.0,
            max_damage=95,
            max_frames=240,
            smooth=False,
        ),
        label=f"{label}_west_kick",
    )
    for _ in range(90):
        st = session.state
        if int(st.samus_x) <= 42 and int(st.samus_y) >= 128 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_drift_top")
    hold(session, 4, "RIGHT", reason=f"{label}_face_r")
    return play_sn_bubble_top_to_bat_cave(session)


# =============================================================================
# Phase 3B-7 (Tail): Reserve CF + Ammo Top-Off + Kronic Boost -> 0xAF14 Lava Dive
# =============================================================================

def play_sn_prerech_cf_to_un_recharge(session: ControllerSession) -> SuperMetroidState:
    """0xAFCE (R=0, M>=10, S>=10, PB>=11) -> drain to E<=50 -> Crystal Flash (E=797, R=200/200) -> 0xB026."""
    label = "sn_3b_prerech_cf"
    require_room(session, ROOM_PRE_RECHARGE, label)
    ensure_beam_ready(session, label=label)
    if int(session.state.reserve_health) < int(session.state.max_reserve_health):
        crystal_flash_upper_norfair(session, label=f"{label}_cf", max_wait_frames=5000)
    return play_sn_prerech_to_un_recharge(session)


def play_sn_croc_speedway_cacatac_farm_to_prerech(session: ControllerSession) -> SuperMetroidState:
    """0xA923 screen 12 (from 0xAFCE) -> climb to r31 -> kill 2 Cacatacs (+4S, 99.6%) -> exit east to 0xAFCE."""
    label = "sn_3b_csw_cac_farm"
    require_room(session, ROOM_CROC_SPEEDWAY, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CROC_SPEEDWAY,
            guide=((st0.samus_x, st0.samus_y), (3200, 620), (3200, 565), (3272, 540)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(3245, 3295),
            goal_y=(520, 565),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=20,
            tube=80.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=180,
            smooth=False,
        ),
        label=f"{label}_r36",
    )
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CROC_SPEEDWAY,
            guide=((st1.samus_x, st1.samus_y), (3280, 500), (3220, 475)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(3140, 3260),
            goal_y=(440, 492),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=20,
            tube=80.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=180,
            smooth=False,
        ),
        label=f"{label}_up",
    )
    s_start = int(session.state.super_missiles)
    s_goal = min(int(session.state.max_super_missiles), s_start + 4)
    for f in range(200):
        st = session.state
        if int(st.super_missiles) >= s_goal:
            break
        cacs = []
        for slot in (9, 10):
            b = 0x0F78 + slot * 0x40
            if read_wram_u16(env, b) == 0xCFFF and read_wram_u16(env, b + 0x14) > 0:
                cacs.append((read_wram_u16(env, b + 2), read_wram_u16(env, b + 6)))
        if cacs:
            cx, _ = min(cacs, key=lambda c: abs(c[0] - st.samus_x))
            d = "RIGHT" if cx > st.samus_x else "LEFT"
            hold(session, 1, d, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_kill")
        else:
            drops = [
                d for d in live_drops(env.get_ram(), include_enemy_drops=True)
                if 3110 <= d[1] <= 3290 and 430 <= d[2] <= 515
            ]
            if drops:
                tx = drops[0][1]
            else:
                tx = 3156 if ((f // 22) % 2 == 0) else 3244
            d = "RIGHT" if st.samus_x < tx - 4 else ("LEFT" if st.samus_x > tx + 4 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_scoop")
    return play_sn_croc_speedway_top_drop_to_prerech(session)


def _affb_grapple_reactive(session: ControllerSession, label: str) -> SuperMetroidState:
    """Fast reactive Grapple swing across 0xAFFB r2 ceiling (0 spike/lava damage)."""
    env = session.env
    cap = _tile_addr(6, 62, 64)
    launched = 0
    for f in range(420):
        st = session.state
        if _in_door(st, ROOM_KRONIC):
            return wait_ordinary_room(session, ROOM_KRONIC, settle_frames=300, label=label)
        gfn = read_wram_u16(env, _ADDR_GRAPPLE_FN)
        ang = read_wram_u16(env, _ADDR_GRAPPLE_ANG)
        x, y = int(st.samus_x), int(st.samus_y)
        cap_open_now = (read_wram_u16(env, cap) >> 12) == 0
        if x >= 885 and gfn == 0xC4F0:
            if st.selected_item != 0:
                hold(session, 1, "RIGHT", "B", *(("Y",) if f % 2 == 0 else ()), reason=f"{label}_beam")
            else:
                btns = ["RIGHT", "B"]
                if not cap_open_now and f % 5 == 0:
                    btns.append("X")
                if y > 142 and f % 10 < 5:
                    btns.append("A")
                hold(session, 1, *btns, reason=f"{label}_door")
            continue
        if st.selected_item != 4:
            hold(session, 1, "RIGHT", "B", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel_g")
            continue
        if x < 68 and y <= 145:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
        elif x <= 84 and y <= 145 and st.vertical_direction == 0:
            hold(session, 1, "RIGHT", "B", "A", "R", reason=f"{label}_j0")
        elif gfn == 0xC79D:
            if ang <= 0x7E00 and ang > 0x1000:
                launched = 2
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_rel")
            else:
                hold(session, 1, "RIGHT", "B", "X", "UP", reason=f"{label}_swing")
        elif gfn == 0xC703:
            hold(session, 1, "RIGHT", "R", "X", reason=f"{label}_ext")
        else:
            if launched > 0:
                launched -= 1
                hold(session, 1, "RIGHT", "B", "A", "R", reason=f"{label}_fly")
            elif f % 2 == 0:
                hold(session, 1, "RIGHT", "R", reason=f"{label}_prep")
            else:
                hold(session, 1, "RIGHT", "R", "X", reason=f"{label}_fire")
    raise TimeoutError(f"{label}: failed to Grapple across 0xAFFB: {session.state}")


def play_sn_affb_to_kronic(session: ControllerSession) -> SuperMetroidState:
    """Pre-Recharge East (0xAFFB, west entry) -> fast zero-damage Grapple ceiling swing -> 0xAE74 Kronic Boost."""
    label = "sn_3b_affb_to_kronic"
    require_room(session, ROOM_PRE_RECHARGE_EAST, label)
    ensure_beam_ready(session, label=label)
    cap = _tile_addr(6, 62, 64)

    if session.state.equipped_items & ITEM_GRAPPLE_MASK:
        _grapple_ceiling_traverse(
            session,
            go_east=True,
            jump_x=76,
            done_x=945,
            final_gx=800,
            rel_ang=0x7E00,
            gj_ang=0x7100,
            max_frames=380,
            label=f"{label}_gceil",
        )
        ensure_beam_ready(session, label=label)
        for f in range(140):
            st = session.state
            if _in_door(st, ROOM_KRONIC):
                return wait_ordinary_room(session, ROOM_KRONIC, settle_frames=300, label=label)
            cap_open_now = (read_wram_u16(session.env, cap) >> 12) == 0
            btns = ["RIGHT", "B"]
            if not cap_open_now and f % 5 == 0:
                btns.append("X")
            if int(st.samus_y) > 142 and f % 10 < 5:
                btns.append("A")
            hold(session, 1, *btns, reason=f"{label}_gdoor")
        raise TimeoutError(f"{label}: failed to enter 0xAE74 after Grapple: {session.state}")

    st0 = session.state
    base_kw = cap_open(cap)
    watch = (*base_kw["watch"], (_ADDR_IFRAMES, 8))
    chords = with_pumps(("-", "R", "L", "R+B", "A", "R+A", "L+A", "R+B+A", "R+X", "R+A+X"))
    guide = ((st0.samus_x, st0.samus_y), (80, 120), (300, 160), (540, 160), (780, 160), (944, 139), (1000, 139))
    spec = BeamSpec(
        room=ROOM_PRE_RECHARGE_EAST,
        guide=guide,
        chords=chords,
        goal="door",
        goal_x=(980, 1024),
        goal_y=(96, 168),
        chunk=3,
        width=200,
        per_cell=22,
        tube=130.0,
        speed_weight=10.0,
        energy_weight=16.0,
        max_damage=0,
        max_frames=850,
        extra_frames=9,
        smooth=False,
        reward=base_kw["reward"],
        watch=watch,
    )
    return play_door_leg(
        session,
        (spec,),
        ROOM_KRONIC,
        label=label,
        keep=6,
        settle_frames=300,
        exit_bonus=lambda s: float(s.health) * 3.0,
    )


def play_sn_affb_west_to_un_recharge(session: ControllerSession) -> SuperMetroidState:
    """Pre-Recharge East (0xAFFB, east entry from 0xAE74) -> zero-damage Grapple ceiling west -> 0xB026."""
    label = "sn_3b_affb_west_to_rech"
    require_room(session, ROOM_PRE_RECHARGE_EAST, label)
    ensure_beam_ready(session, label=label)
    _grapple_ceiling_traverse(
        session,
        go_east=False,
        jump_x=948,
        done_x=79,
        final_gx=224,
        rel_ang=0x8200,
        gj_ang=0x8F00,
        max_frames=380,
        label=f"{label}_gceil",
    )
    ensure_beam_ready(session, label=label)
    cap_w = _tile_addr(6, 1, 64)
    for f in range(120):
        st = session.state
        if _in_door(st, ROOM_UN_RECHARGE):
            return wait_ordinary_room(session, ROOM_UN_RECHARGE, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(session.env, cap_w) >> 12) == 0
        btns = ["LEFT", "B"]
        if not cap_open_now and f % 5 == 0:
            btns.append("X")
        if int(st.samus_y) > 142 and f % 10 < 5:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_exit_w")
    raise TimeoutError(f"{label}: failed to exit 0xAFFB west to 0xB026: {session.state}")


def _kronic_west_gate_and_tunnel(
    session: ControllerSession,
    label: str,
    *,
    preselect_pb: bool = False,
    keep_morph: bool = False,
) -> None:
    """0xAE74 west r22 entry: trigger blue gate (7,20), pass gate, morph r23 tunnel into shaft."""
    env = session.env
    gate_top = _tile_addr(20, 7, 32)
    gate_body = _tile_addr(21, 7, 32)

    a_prev = False
    for _ in range(140):
        st = session.state
        if (read_wram_u16(env, gate_top) >> 12) == 0xC or (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        cd = read_wram_u16(env, 0x0CCC)
        if st.vertical_direction == 0:
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_gate_face")
                a_prev = False
            elif x < 50:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_gate_step_r")
                a_prev = False
            elif x > 82:
                hold(session, 1, "LEFT", "B", reason=f"{label}_gate_step_l")
                a_prev = False
            elif a_prev:
                hold(session, 1, reason=f"{label}_gate_rel")
                a_prev = False
            else:
                hold(session, 1, "A", reason=f"{label}_gate_jump")
                a_prev = True
        elif y <= 354 and cd == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_gate_shoot")
            a_prev = False
        elif st.vertical_direction == 1 and y > 350:
            hold(session, 1, "A", reason=f"{label}_gate_rise")
            a_prev = True
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_gate_fall")
            a_prev = False
    if (read_wram_u16(env, gate_top) >> 12) != 0xC and (read_wram_u16(env, gate_body) >> 12) != 0:
        raise TimeoutError(f"{label}: Kronic west gate switch did not trigger: {session.state}")

    for f in range(110):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        btns: list[str] = []
        if x < 98:
            btns.extend(["RIGHT", "B"])
        elif x > 106:
            btns.extend(["LEFT", "B"])
        if preselect_pb and st.selected_item != 3 and f % 2 == 0:
            btns.append("SELECT")
        hold(session, 1, *btns, reason=f"{label}_gate_wait")
    if (read_wram_u16(env, gate_body) >> 12) != 0:
        raise TimeoutError(f"{label}: Kronic west gate did not finish opening: {session.state}")

    for _ in range(60):
        if int(session.state.samus_x) >= 142 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_thru_gate")
    ensure_morph(session)
    target_x = 334 if keep_morph else 305
    for _ in range(120):
        if int(session.state.samus_x) >= target_x:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_tunnel")
    if int(session.state.samus_x) < target_x:
        raise TimeoutError(f"{label}: stalled in Kronic r23 tunnel: {session.state}")
    if not keep_morph:
        unmorph(session)


def _alive_violas(env, slots: tuple[int, ...] = (1, 2, 3)) -> list[tuple[int, int, int]]:
    out = []
    for i in slots:
        b = 0x0F78 + 0x40 * i
        hp = read_wram_u16(env, b + 0x14)
        props = read_wram_u16(env, b + 0x0C)
        if hp > 0 and not (props & 0x0200):
            out.append((i, read_wram_u16(env, b + 2), read_wram_u16(env, b + 6)))
    return out


def _pickup_pb_drop(session: ControllerSession, label: str, *, max_frames: int = 150) -> bool:
    """Grab one live PB drop in 0xAE74 using beam search."""
    st = session.state
    drops = _pb_drops(session.env)
    if not drops or st.power_bombs >= st.max_power_bombs:
        return False
    pb0 = int(st.power_bombs)
    target = min(drops, key=lambda d: abs(st.samus_x - d[0]) + abs(st.samus_y - d[1]))
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_KRONIC,
                guide=((st.samus_x, st.samus_y), target),
                chords=("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A"),
                goal_x=(0, 512),
                goal_y=(0, 740),
                goal_words=((ADDR_POWER_BOMBS, 1, pb0 + 1),),
                width=96,
                per_cell=16,
                chunk=3,
                tube=120.0,
                max_frames=max_frames,
                extra_frames=3,
                energy_weight=8.0,
            ),
            label=label,
        )
        return int(session.state.power_bombs) > pb0
    except (RuntimeError, TimeoutError):
        return False


def _farm_one_viola_pb(session: ControllerSession, label: str) -> bool:
    """Kill a lower Kronic Viola (e1/e2/e3) with Wave beam and collect its +1 PB drop."""
    env = session.env
    pb_start = int(session.state.power_bombs)
    a_prev = False
    for f in range(260):
        st = session.state
        if int(st.power_bombs) > pb_start:
            return True
        if int(st.power_bombs) >= int(st.max_power_bombs):
            return False
        drops = _pb_drops(env)
        if drops:
            if _pickup_pb_drop(session, f"{label}_get1", max_frames=120):
                return True
            tx, ty = drops[0]
            d = "RIGHT" if tx > st.samus_x + 4 else ("LEFT" if tx < st.samus_x - 4 else None)
            btns = [d, "B"] if d else []
            if ty < st.samus_y - 12 and st.vertical_direction != 2:
                btns.append("A")
            hold(session, 1, *btns, reason=f"{label}_chase_pb")
            a_prev = False
            continue
        violas = _alive_violas(env, (1, 2, 3))
        if not violas:
            hold(session, 1, reason=f"{label}_wait_drop")
            a_prev = False
            continue
        _, vx, vy = min(violas, key=lambda v: abs(v[2] - st.samus_y))
        d = "RIGHT" if vx > st.samus_x else "LEFT"
        btns = []
        if abs(vy - st.samus_y) <= 24:
            btns.append(d)
            if f % 4 == 0:
                btns.append("X")
            a_prev = False
        elif st.samus_y < vy - 24:
            gx = min(440, max(310, vx - 24))
            btns.extend(moonwalk_steer(st, gx, tol=10, dash=True))
            if st.vertical_direction != 0 and abs(vx - st.samus_x) < 40:
                btns.append("DOWN")
            if f % 5 == 0:
                btns.append("X")
            a_prev = False
        else:
            # Viola is above Samus: steer onto r38/r33 platforms while hopping & shooting UP/sideways!
            gx = 392 if st.samus_y > 540 else 356
            if abs(int(st.samus_x) - gx) > 16:
                btns.append("RIGHT" if int(st.samus_x) < gx else "LEFT")
                btns.append("B")
            elif abs(int(st.samus_x) - vx) <= 24:
                btns.append("UP")
            else:
                btns.append(d)
            if st.vertical_direction == 0:
                if not a_prev:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
            elif st.vertical_direction == 1:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            if f % 4 == 0:
                btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_hunt")
    return int(session.state.power_bombs) > pb_start


def _farm_lower_violas_0xae74(session: ControllerSession, label: str) -> None:
    """Harvest up to 3 lower Violas (e1, e2, e3) in 0xAE74 for +3 PB (0 PB spent)."""
    for k in range(3):
        if int(session.state.power_bombs) >= int(session.state.max_power_bombs):
            break
        if not _alive_violas(session.env, (1, 2, 3)) and not _pb_drops(session.env):
            break
        _farm_one_viola_pb(session, f"{label}_v{k}")


def _kronic_yellow_door_open(env) -> bool:
    """True when 0xAE74 yellow door (38,17) [PLM 0xC860 param=0x0058] has been permanently opened."""
    return bool(read_wram_u8(env, 0xD8B0 + (0x58 >> 3)) & (1 << (0x58 & 7)))


def play_sn_kronic_pb_farm_to_lava_dive(session: ControllerSession) -> SuperMetroidState:
    """0xAE74 (west r22 or bottom r38 entry) -> kill e1..e3 (+3 PB, 0 PB spent) -> open (17,38) -> 0xAF14."""
    label = "sn_3b_kronic_farm_ld"
    require_room(session, ROOM_KRONIC, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    if int(session.state.samus_x) < 250:
        _kronic_west_gate_and_tunnel(session, label)

    _farm_lower_violas_0xae74(session, label)

    # Drop to bottom-left (295, 651), open yellow door (17, 38) ONCE if still locked, and exit into 0xAF14!
    for _ in range(200):
        st = session.state
        if int(st.samus_y) >= 640 and int(st.samus_x) <= 305 and st.vertical_direction == 0:
            break
        tx = 294 if int(st.samus_y) >= 580 else 320
        d = "LEFT" if int(st.samus_x) > tx + 6 else ("RIGHT" if int(st.samus_x) < tx - 6 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_bot")

    if not _kronic_yellow_door_open(env):
        place_power_bomb(session, label=f"{label}_yd")
        for _ in range(180):
            if _kronic_yellow_door_open(env) and read_room_tile_type(env, 38, 17) == 0:
                break
            hold(session, 1, reason=f"{label}_yd_wait")
        unmorph(session)
        ensure_beam_ready(session, label=label)

    for f in range(120):
        st = session.state
        if _in_door(st, ROOM_LAVA_DIVE):
            return wait_ordinary_room(session, ROOM_LAVA_DIVE, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_exit_ld")
    raise TimeoutError(f"{label}: failed to exit 0xAE74 to 0xAF14: {session.state}")


def play_sn_lava_dive_uturn_to_kronic(session: ControllerSession) -> SuperMetroidState:
    """0xAF14 Lava Dive east shelf (984, 139) -> immediate RIGHT+X U-turn back to 0xAE74 (-7 E, respawns Violas!)."""
    label = "sn_3b_ld_uturn"
    require_room(session, ROOM_LAVA_DIVE, label)
    ensure_beam_ready(session, label=label)
    for f in range(120):
        st = session.state
        if _in_door(st, ROOM_KRONIC):
            return wait_ordinary_room(session, ROOM_KRONIC, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_back")
    raise TimeoutError(f"{label}: failed 0xAF14 -> 0xAE74 U-turn: {session.state}")


def play_sn_kronic_viola_farm_to_affb(session: ControllerSession) -> SuperMetroidState:
    """0xAE74 (west r22 or bottom r38 entry) -> harvest e1..e3 (+3 PB) -> climb r23 tunnel -> Wave east gate -> 0xAFFB."""
    label = "sn_3b_kronic_pb_farm"
    require_room(session, ROOM_KRONIC, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    if int(session.state.samus_x) < 250:
        _kronic_west_gate_and_tunnel(session, label)

    _farm_lower_violas_0xae74(session, label)

    # Climb back up to r23 tunnel mouth (310, 363), morph west through tunnel, open blue gate from east, exit -> 0xAFFB.
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_KRONIC,
            guide=((st1.samus_x, st1.samus_y), (320, 560), (320, 460), (310, 363)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(286, 355),
            goal_y=(352, 396),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=22,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=320,
            smooth=False,
        ),
        label=f"{label}_up_tunnel",
    )
    ensure_morph(session)
    for _ in range(140):
        if int(session.state.samus_x) <= 165:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_tunnel_w")
    unmorph(session)
    ensure_beam_ready(session, label=label)

    # Open west blue gate (20, 6) from the east with Wave Beam if it reset closed on room re-entry.
    gate_body = _tile_addr(21, 7, 32)
    if (read_wram_u16(env, gate_body) >> 12) != 0:
        a_prev = False
        for f in range(180):
            if (read_wram_u16(env, gate_body) >> 12) == 0:
                break
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if st.vertical_direction == 0:
                if x > 152:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_gl")
                    a_prev = False
                elif x < 138:
                    hold(session, 1, "RIGHT", reason=f"{label}_gr")
                    a_prev = False
                elif a_prev:
                    hold(session, 1, reason=f"{label}_grel")
                    a_prev = False
                else:
                    hold(session, 1, "A", reason=f"{label}_gj")
                    a_prev = True
            elif y <= 354 and f % 4 == 0:
                hold(session, 1, "LEFT", "X", reason=f"{label}_gsh")
                a_prev = False
            elif st.vertical_direction == 1 and y > 346:
                hold(session, 1, "A", reason=f"{label}_grise")
                a_prev = True
            else:
                hold(session, 1, "LEFT", reason=f"{label}_gfall")
                a_prev = False

    cap_w = _tile_addr(22, 1, 32)
    for f in range(160):
        st = session.state
        if _in_door(st, ROOM_PRE_RECHARGE_EAST):
            return wait_ordinary_room(session, ROOM_PRE_RECHARGE_EAST, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(env, cap_w) >> 12) == 0
        hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_exit_w")
    raise TimeoutError(f"{label}: failed to exit 0xAE74 west to 0xAFFB: {session.state}")


def play_sn_kronic_to_lava_dive(session: ControllerSession) -> SuperMetroidState:
    """Kronic Boost (0xAE74) -> minimal-HP fast exit (if door open or PB>=19) or Viola PB farm -> 0xAF14."""
    label = "sn_3b_kronic_to_lava"
    require_room(session, ROOM_KRONIC, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    door_closed = not _kronic_yellow_door_open(env)
    fast_pb = door_closed and int(session.state.power_bombs) >= 19

    if int(session.state.samus_x) < 250:
        _kronic_west_gate_and_tunnel(session, label, preselect_pb=fast_pb, keep_morph=(fast_pb or not door_closed))

    if not door_closed:
        for f in range(180):
            st = session.state
            if _in_door(st, ROOM_LAVA_DIVE):
                return wait_ordinary_room(session, ROOM_LAVA_DIVE, settle_frames=320, label=label)
            y = int(st.samus_y)
            if y < 642:
                gx = 352 if y < 415 else (315 if y < 485 else (352 if y < 575 else 292))
                d = "RIGHT" if int(st.samus_x) < gx - 4 else ("LEFT" if int(st.samus_x) > gx + 4 else None)
                hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_open_drop")
            elif is_morph(st.pose):
                hold(session, 1, "LEFT", "B", *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_open_unm")
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_open_exit")
        raise TimeoutError(f"{label}: open-door exit failed: {session.state}")

    if fast_pb:
        if not is_morph(session.state.pose):
            ensure_morph(session)
        pb0 = int(session.state.power_bombs)
        for f in range(120):
            st = session.state
            if int(st.power_bombs) < pb0:
                break
            if int(st.samus_y) < 350:
                unmorph(session)
                _descend_kronic_shaft(session, high_blast=True, label=f"{label}_topdrop")
                ensure_morph(session)
                continue
            gx = 342 if int(st.samus_y) < 410 else 310
            d = "RIGHT" if int(st.samus_x) < gx - 4 else ("LEFT" if int(st.samus_x) > gx + 4 else None)
            btns = [d, "B"] if d else []
            if st.selected_item != 3 and f % 2 == 0:
                btns.append("SELECT")
            elif int(st.samus_y) >= 455 and st.selected_item == 3 and f % 2 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_midair_pb")
        if int(session.state.power_bombs) >= pb0:
            place_power_bomb(session, label=f"{label}_pb_fb")
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_cancel_pb")
        unmorph(session)
        for f in range(260):
            st = session.state
            if _in_door(st, ROOM_LAVA_DIVE):
                return wait_ordinary_room(session, ROOM_LAVA_DIVE, settle_frames=320, label=label)
            tt = read_room_tile_type(env, 38, 17)
            y = int(st.samus_y)
            if y < 642:
                gx = 315 if y < 485 else (356 if y < 575 else 292)
                hold(session, 1, *moonwalk_steer(st, gx, tol=6, dash=True), reason=f"{label}_fast_drop")
            elif tt != 0:
                d = "LEFT" if int(st.samus_x) > 294 else ("RIGHT" if int(st.samus_x) < 284 else None)
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_wait_open")
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_fast_exit")
        raise TimeoutError(f"{label}: fast PB exit failed: {session.state}")

    if read_room_tile_type(env, 38, 17) != 0:
        if int(session.state.power_bombs) < 1:
            _farm_one_viola_pb(session, f"{label}_farm")
        last_y, stall = -1, 0
        for _ in range(360):
            st = session.state
            y = int(st.samus_y)
            if y >= 530 and int(st.samus_x) <= 325 and st.vertical_direction == 0:
                break
            if y < 350:
                _descend_kronic_shaft(session, high_blast=True, label=f"{label}_topdrop")
                break
            stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
            last_y = y
            gx = 318 if y < 485 else 296
            keys = moonwalk_steer(st, gx, tol=8, dash=True)
            if stall >= 8:
                hold(session, 5, *(keys or ("RIGHT",)), "A", reason=f"{label}_hop")
                stall = 0
                continue
            hold(session, 1, *keys, reason=f"{label}_descend")
        place_power_bomb(session, label=f"{label}_pb")

        for f in range(160):
            door_open = read_room_tile_type(env, 38, 17) == 0
            drops = _pb_drops(env)
            alive_low = _alive_violas(env, (1, 2, 3))
            if door_open and (len(drops) >= 2 or (drops and not alive_low and f >= 145) or (not alive_low and f >= 155)):
                break
            hold(session, 1, reason=f"{label}_blast")

        unmorph(session)
        for idx in range(3):
            if not _pb_drops(env) or int(session.state.power_bombs) >= int(session.state.max_power_bombs):
                break
            if not _pickup_pb_drop(session, f"{label}_pbdrop{idx}", max_frames=160):
                break

        for _ in range(120):
            if read_room_tile_type(env, 38, 17) == 0:
                break
            hold(session, 1, reason=f"{label}_wait_door")
        else:
            raise TimeoutError(f"{label}: yellow door (17,38) did not open: {session.state}")

    stand_fully(session, label=f"{label}_stand")
    for _ in range(180):
        st = session.state
        y = int(st.samus_y)
        if y >= 642 and st.vertical_direction == 0:
            break
        gx = 356 if y < 415 else (315 if y < 485 else (356 if y < 575 else 296))
        hold(session, 1, *moonwalk_steer(st, gx, tol=8, dash=True), reason=f"{label}_floor")
    return beam_door_exit(
        session,
        ROOM_LAVA_DIVE,
        "LEFT",
        label=f"{label}_exit",
        shoot_y=(608, 668),
        settle_frames=320,
        allowed_rooms=(ROOM_KRONIC, ROOM_LAVA_DIVE),
    )


# =============================================================================
# Canonical Act 3B Row-Spec Table (R123..R213: 0xA7DE Business -> 0xAF14 Lava Dive)
# =============================================================================

_ACT3B_MOD = "super_metroid.routes.super_norfair_rbo.norfair_upper"

ACT3B_ROOM_NAMES: dict[str, str] = {
    "0xA7DE": "Business Center",
    "0xA815": "Ice Beam Gate Room",
    "0xA75D": "Ice Beam Acid Room",
    "0xA8B9": "Ice Beam Snake Room",
    "0xA890": "Ice Beam Room",
    "0xA7B3": "Cathedral Entrance",
    "0xA788": "Cathedral",
    "0xAFA3": "Rising Tide",
    "0xACB3": "Bubble Mountain",
    "0xAC83": "Norfair Reserve Missile Room",
    "0xAC5A": "Norfair Reserve Tank Room",
    "0xAD5E": "Single Chamber",
    "0xADAD": "Double Chamber",
    "0xADDE": "Wave Beam Room",
    "0xAF72": "Upper Norfair Farming Room",
    "0xB139": "Green Bubbles Shaft",
    "0xAFCE": "Pre-Recharge Hall",
    "0xB026": "Upper Norfair Energy Recharge",
    "0xA923": "Crocomire Speedway",
    "0xA98D": "Crocomire's Room",
    "0xAA82": "Post-Crocomire Farming Room",
    "0xAADE": "Post-Crocomire Power Bomb Room",
    "0xAB07": "Post-Crocomire Shaft",
    "0xAB8F": "Double Jump Room",
    "0xAC2B": "Grapple Beam Room",
    "0xAC00": "Grapple Top Room",
    "0xABD2": "Grapple Exit Room",
    "0xAB64": "Post-Crocomire Jump Room",
    "0xB07A": "Bat Cave",
    "0xACF0": "Speed Booster Hall",
    "0xAD1B": "Speed Booster Room",
    "0xAFFB": "Pre-Recharge East",
    "0xAE74": "Kronic Boost Room",
    "0xAF14": "Lava Dive Room",
}

# Ordered (rule_id, name, from_room, to_room, target, meta) specs for live splicing onto R123+.
ACT3B_ROW_SPECS: tuple[tuple[str, str, str, str, str, dict[str, str]], ...] = (
    # Phase 3B-1: Ice Beam (0x1006) right from Business Center (0xA7DE)
    ("sn_rbo_3b_biz_to_ice_gate", "Business Center -> Ice Gate (Act 3B)", "0xA7DE", "0xA815", f"{_ACT3B_MOD}:play_sn_business_to_ice_gate", {"phase": "ice"}),
    ("sn_rbo_3b_ice_gate_to_acid", "Ice Gate -> Ice Acid (Act 3B)", "0xA815", "0xA75D", f"{_ACT3B_MOD}:play_sn_ice_gate_to_acid", {"phase": "ice"}),
    ("sn_rbo_3b_ice_acid_to_snake", "Ice Acid -> Ice Snake (Act 3B)", "0xA75D", "0xA8B9", f"{_ACT3B_MOD}:play_sn_ice_acid_to_snake", {"phase": "ice"}),
    ("sn_rbo_3b_ice_snake_to_ice", "Ice Snake -> Ice Beam Pickup (0x1006)", "0xA8B9", "0xA890", f"{_ACT3B_MOD}:play_sn_ice_snake_to_ice", {"phase": "ice", "item": "ice_beam"}),
    ("sn_rbo_3b_ice_to_snake", "Ice Beam Room -> Ice Snake (Act 3B)", "0xA890", "0xA8B9", f"{_ACT3B_MOD}:play_sn_ice_to_snake", {"phase": "ice"}),
    ("sn_rbo_3b_ice_snake_to_acid", "Ice Snake -> Ice Acid Return (Act 3B)", "0xA8B9", "0xA75D", f"{_ACT3B_MOD}:play_sn_ice_snake_to_acid", {"phase": "ice"}),
    ("sn_rbo_3b_ice_acid_to_gate", "Ice Acid -> Ice Gate Mockball (Act 3B)", "0xA75D", "0xA815", f"{_ACT3B_MOD}:play_sn_ice_acid_to_gate", {"phase": "ice"}),
    ("sn_rbo_3b_ice_gate_to_biz", "Ice Gate -> Business Center (Act 3B)", "0xA815", "0xA7DE", f"{_ACT3B_MOD}:play_sn_ice_gate_to_business", {"phase": "ice"}),
    # Phase 3B-2: Cathedral -> Bubble -> Norfair Reserve (+100R, +10M) + CF (699/699 + 200/200 R)
    ("sn_rbo_3b_biz_to_cathent", "Business Center -> Cathedral Entrance (Act 3B)", "0xA7DE", "0xA7B3", f"{_ACT3B_MOD}:play_sn_business_ice_lip_to_cathedral", {"phase": "reserve"}),
    ("sn_rbo_3b_cathent_to_cath", "Cathedral Entrance -> Cathedral (Act 3B)", "0xA7B3", "0xA788", f"{_ACT3B_MOD}:play_sn_cathedral_entrance_to_cathedral", {"phase": "reserve"}),
    ("sn_rbo_3b_cath_to_rising", "Cathedral -> Rising Tide (Act 3B)", "0xA788", "0xAFA3", f"{_ACT3B_MOD}:play_sn_cathedral_to_rising_tide", {"phase": "reserve"}),
    ("sn_rbo_3b_rising_to_bubble", "Rising Tide -> Bubble Mountain (Act 3B)", "0xAFA3", "0xACB3", f"{_ACT3B_MOD}:play_sn_rising_tide_to_bubble", {"phase": "reserve"}),
    ("sn_rbo_3b_bubble_to_resm", "Bubble -> Norfair Reserve Missiles (+5M)", "0xACB3", "0xAC83", f"{_ACT3B_MOD}:play_sn_bubble_to_norfair_reserve_miss", {"phase": "reserve"}),
    ("sn_rbo_3b_resm_to_res", "Norfair Reserve Missiles -> Reserve Tank", "0xAC83", "0xAC5A", f"{_ACT3B_MOD}:play_sn_norfair_reserve_miss_to_reserve", {"phase": "reserve", "item": "missile_35"}),
    ("sn_rbo_3b_res_cf_to_resm", "Norfair Reserve (+100R, +5M) + CF -> Reserve Missiles", "0xAC5A", "0xAC83", f"{_ACT3B_MOD}:play_sn_norfair_reserve_pickup_and_cf", {"phase": "reserve", "item": "norfair_reserve"}),
    ("sn_rbo_3b_resm_to_bubble", "Norfair Reserve Missiles -> Bubble (Act 3B)", "0xAC83", "0xACB3", f"{_ACT3B_MOD}:play_sn_norfair_reserve_miss_to_bubble", {"phase": "reserve"}),
    # Phase 3B-3: Wave Beam (0x1007 full beams!) + Double Chamber (+5M -> 45M) -> UN Recharge
    ("sn_rbo_3b_bubble_to_single", "Bubble -> Single Chamber (Act 3B)", "0xACB3", "0xAD5E", f"{_ACT3B_MOD}:play_sn_bubble_top_left_to_single_chamber", {"phase": "wave"}),
    ("sn_rbo_3b_single_to_double", "Single Chamber -> Double Chamber (Act 3B)", "0xAD5E", "0xADAD", f"{_ACT3B_MOD}:play_sn_single_to_double_chamber", {"phase": "wave"}),
    ("sn_rbo_3b_double_to_wave", "Double Chamber (+5M -> 45M) -> Wave Room", "0xADAD", "0xADDE", f"{_ACT3B_MOD}:play_sn_double_to_wave", {"phase": "wave", "item": "missile_45"}),
    ("sn_rbo_3b_wave_to_double", "Wave Beam Pickup (0x1007) -> Double Chamber", "0xADDE", "0xADAD", f"{_ACT3B_MOD}:play_sn_wave_pickup_to_double", {"phase": "wave", "item": "wave_beam"}),
    ("sn_rbo_3b_double_to_single", "Double Chamber -> Single Chamber Return", "0xADAD", "0xAD5E", f"{_ACT3B_MOD}:play_sn_double_to_single_chamber", {"phase": "wave"}),
    ("sn_rbo_3b_single_to_bubble", "Single Chamber -> Bubble Mountain Return", "0xAD5E", "0xACB3", f"{_ACT3B_MOD}:play_sn_single_to_bubble", {"phase": "wave"}),
    ("sn_rbo_3b_bubble_to_unfarm", "Bubble Mountain -> UN Farm (Act 3B)", "0xACB3", "0xAF72", f"{_ACT3B_MOD}:play_sn_bubble_to_un_farm", {"phase": "wave"}),
    ("sn_rbo_3b_unfarm_to_b139_1", "UN Farm -> Green Bubbles Shaft (1)", "0xAF72", "0xB139", f"{_ACT3B_MOD}:play_sn_un_farm_down_to_shaft", {"phase": "wave"}),
    ("sn_rbo_3b_b139_to_prerech_1", "Green Bubbles Shaft -> Pre-Recharge (1)", "0xB139", "0xAFCE", f"{_ACT3B_MOD}:play_sn_b139_shaft_down_to_prerech", {"phase": "wave"}),
    ("sn_rbo_3b_prerech_to_rech_1", "Pre-Recharge -> UN Energy Recharge (1)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "wave"}),
    ("sn_rbo_3b_rech_to_prerech_1", "UN Energy Recharge -> Pre-Recharge (1)", "0xB026", "0xAFCE", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech", {"phase": "wave"}),
    # Phase 3B-4: UN Farm Safe-Scoop Full Refill (E~699, R=200/200, M=45, S=15, PB>=9) -> Pre-Recharge
    ("sn_rbo_3b_prerech_up_b139_1", "Pre-Recharge -> Green Bubbles Shaft Up (1)", "0xAFCE", "0xB139", f"{_ACT3B_MOD}:play_sn_prerech_up_to_b139", {"phase": "refill"}),
    ("sn_rbo_3b_b139_up_unfarm_1", "Green Bubbles Shaft -> UN Farm Up (1)", "0xB139", "0xAF72", f"{_ACT3B_MOD}:play_sn_b139_climb_to_un_farm", {"phase": "refill"}),
    ("sn_rbo_3b_unfarm_full_refill", "UN Farm F213 Safe-Scoop Full Refill (R=200, M=45, S=15, PB>=9) -> B139", "0xAF72", "0xB139", f"{_ACT3B_MOD}:play_sn_un_farm_topoff_to_shaft", {"phase": "refill"}),
    ("sn_rbo_3b_b139_to_prerech_2", "Green Bubbles Shaft -> Pre-Recharge (2)", "0xB139", "0xAFCE", f"{_ACT3B_MOD}:play_sn_b139_shaft_down_to_prerech", {"phase": "refill"}),
    ("sn_rbo_3b_prerech_to_rech_precroc", "Pre-Recharge -> UN Energy Recharge (Pre-Croc Top-Off)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "refill"}),
    ("sn_rbo_3b_rech_to_prerech_precroc", "UN Energy Recharge -> Pre-Recharge (Pre-Croc Top-Off)", "0xB026", "0xAFCE", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech", {"phase": "refill"}),
    # Phase 3B-5: Crocomire Kill (E~605 + R=200 = 805 HP!) -> UN Recharge -> Crocomire E-Tank (799 max_E) -> Post-Croc
    ("sn_rbo_3b_prerech_to_csw_1", "Pre-Recharge -> Crocomire Speedway (1)", "0xAFCE", "0xA923", f"{_ACT3B_MOD}:play_sn_prerech_to_croc_speedway", {"phase": "croc"}),
    ("sn_rbo_3b_csw_to_croc_1", "Crocomire Speedway -> Crocomire (1)", "0xA923", "0xA98D", f"{_ACT3B_MOD}:play_sn_croc_speedway_to_crocomire", {"phase": "croc"}),
    ("sn_rbo_3b_croc_fight_to_sw", "Crocomire Kill -> Crocomire Speedway", "0xA98D", "0xA923", f"{_ACT3B_MOD}:play_sn_crocomire_fight_to_speedway", {"phase": "croc", "boss": "crocomire"}),
    ("sn_rbo_3b_csw_to_prerech_1", "Crocomire Speedway -> Pre-Recharge (1)", "0xA923", "0xAFCE", f"{_ACT3B_MOD}:play_sn_croc_speedway_east_to_prerech", {"phase": "croc"}),
    ("sn_rbo_3b_prerech_to_rech_2", "Pre-Recharge -> UN Energy Recharge (2)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "croc"}),
    ("sn_rbo_3b_rech_to_prerech_2", "UN Energy Recharge -> Pre-Recharge (2)", "0xB026", "0xAFCE", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech", {"phase": "croc"}),
    ("sn_rbo_3b_prerech_to_csw_2", "Pre-Recharge -> Crocomire Speedway (2)", "0xAFCE", "0xA923", f"{_ACT3B_MOD}:play_sn_prerech_to_croc_speedway", {"phase": "croc"}),
    ("sn_rbo_3b_csw_to_croc_2", "Crocomire Speedway -> Crocomire (2)", "0xA923", "0xA98D", f"{_ACT3B_MOD}:play_sn_croc_speedway_to_crocomire", {"phase": "croc"}),
    ("sn_rbo_3b_croc_etank_to_post", "Crocomire E-Tank (799 max_E) -> Post-Croc", "0xA98D", "0xAA82", f"{_ACT3B_MOD}:play_sn_crocomire_etank_to_post_croc", {"phase": "croc", "item": "crocomire_etank"}),
    # Phase 3B-6: Post-Croc PB (20 PB) + Grapple Beam (0x5104) -> UN Recharge
    ("sn_rbo_3b_post_to_pb", "Post-Croc -> Post-Croc PB Room", "0xAA82", "0xAADE", f"{_ACT3B_MOD}:play_sn_post_croc_to_pb", {"phase": "grapple"}),
    ("sn_rbo_3b_pb_to_post", "Post-Croc PB (+5 PB -> 20) -> Post-Croc", "0xAADE", "0xAA82", f"{_ACT3B_MOD}:play_sn_post_croc_pb_to_post_croc", {"phase": "grapple", "item": "post_croc_pb"}),
    ("sn_rbo_3b_post_to_shaft", "Post-Croc -> Post-Croc Shaft", "0xAA82", "0xAB07", f"{_ACT3B_MOD}:play_sn_post_croc_to_shaft", {"phase": "grapple"}),
    ("sn_rbo_3b_shaft_to_dj", "Post-Croc Shaft -> Double Jump", "0xAB07", "0xAB8F", f"{_ACT3B_MOD}:play_sn_post_croc_shaft_to_double_jump", {"phase": "grapple"}),
    ("sn_rbo_3b_dj_to_grapple", "Double Jump -> Grapple Room", "0xAB8F", "0xAC2B", f"{_ACT3B_MOD}:play_sn_double_jump_to_grapple", {"phase": "grapple"}),
    ("sn_rbo_3b_grapple_to_top", "Grapple Beam Pickup (0x5104) -> Grapple Top", "0xAC2B", "0xAC00", f"{_ACT3B_MOD}:play_sn_grapple_to_grapple_top", {"phase": "grapple", "item": "grapple"}),
    ("sn_rbo_3b_top_to_exit", "Grapple Top -> Grapple Exit", "0xAC00", "0xABD2", f"{_ACT3B_MOD}:play_sn_grapple_top_to_grapple_exit", {"phase": "grapple"}),
    ("sn_rbo_3b_exit_to_jump", "Grapple Exit -> Post-Croc Jump", "0xABD2", "0xAB64", f"{_ACT3B_MOD}:play_sn_grapple_exit_to_post_croc_jump", {"phase": "grapple"}),
    ("sn_rbo_3b_jump_to_shaft", "Post-Croc Jump -> Post-Croc Shaft Top", "0xAB64", "0xAB07", f"{_ACT3B_MOD}:play_sn_post_croc_jump_to_shaft", {"phase": "grapple"}),
    ("sn_rbo_3b_shaft_top_to_post", "Post-Croc Shaft Top -> Post-Croc Bottom", "0xAB07", "0xAA82", f"{_ACT3B_MOD}:play_sn_post_croc_shaft_top_to_post_croc", {"phase": "grapple"}),
    ("sn_rbo_3b_post_bot_to_croc", "Post-Croc Bottom -> Crocomire Return", "0xAA82", "0xA98D", f"{_ACT3B_MOD}:play_sn_post_croc_bottom_to_crocomire", {"phase": "grapple"}),
    ("sn_rbo_3b_croc_to_csw_gr", "Crocomire -> Crocomire Speedway Return", "0xA98D", "0xA923", f"{_ACT3B_MOD}:play_sn_crocomire_to_croc_speedway", {"phase": "grapple"}),
    ("sn_rbo_3b_csw_to_prerech_2", "Crocomire Speedway -> Pre-Recharge (2)", "0xA923", "0xAFCE", f"{_ACT3B_MOD}:play_sn_croc_speedway_east_to_prerech", {"phase": "grapple"}),
    ("sn_rbo_3b_prerech_to_rech_3", "Pre-Recharge -> UN Energy Recharge (3)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "grapple"}),
    ("sn_rbo_3b_rech_to_prerech_3", "UN Energy Recharge -> Pre-Recharge (3)", "0xB026", "0xAFCE", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech", {"phase": "grapple"}),
    # Phase 3B-7: Speed Booster (0x7104!) + Bubble CF (797/799 + 200/200 R) + UN Farm Safe-Scoop Top-Off -> UN Recharge
    ("sn_rbo_3b_prerech_up_b139_2", "Pre-Recharge -> Green Bubbles Shaft Up (2)", "0xAFCE", "0xB139", f"{_ACT3B_MOD}:play_sn_prerech_up_to_b139", {"phase": "speed"}),
    ("sn_rbo_3b_b139_up_unfarm_2", "Green Bubbles Shaft -> UN Farm Up (2)", "0xB139", "0xAF72", f"{_ACT3B_MOD}:play_sn_b139_climb_to_un_farm", {"phase": "speed"}),
    ("sn_rbo_3b_unfarm_up_bubble", "UN Farm -> Bubble Mountain Up", "0xAF72", "0xACB3", f"{_ACT3B_MOD}:play_sn_un_farm_up_to_bubble", {"phase": "speed"}),
    ("sn_rbo_3b_bubble_bot_to_bat", "Bubble Bottom -> Bat Cave", "0xACB3", "0xB07A", f"{_ACT3B_MOD}:play_sn_bubble_bottom_to_bat_cave", {"phase": "speed"}),
    ("sn_rbo_3b_bat_to_speed_hall", "Bat Cave -> Speed Booster Hall", "0xB07A", "0xACF0", f"{_ACT3B_MOD}:play_sn_bat_cave_to_speed_hall", {"phase": "speed"}),
    ("sn_rbo_3b_speed_hall_to_speed", "Speed Hall -> Speed Booster Room", "0xACF0", "0xAD1B", f"{_ACT3B_MOD}:play_sn_speed_hall_to_speed", {"phase": "speed"}),
    ("sn_rbo_3b_speed_to_hall", "Speed Booster Pickup (0x7104) -> Speed Hall", "0xAD1B", "0xACF0", f"{_ACT3B_MOD}:play_sn_speed_pickup_to_hall", {"phase": "speed", "item": "speed_booster"}),
    ("sn_rbo_3b_hall_to_bat", "Speed Hall -> Bat Cave Return", "0xACF0", "0xB07A", f"{_ACT3B_MOD}:play_sn_speed_hall_to_bat_cave", {"phase": "speed"}),
    ("sn_rbo_3b_bat_to_bubble", "Bat Cave -> Bubble Mountain Return", "0xB07A", "0xACB3", f"{_ACT3B_MOD}:play_sn_bat_cave_to_bubble", {"phase": "speed"}),
    ("sn_rbo_3b_bubble_cf_to_unfarm", "Bubble CF (797/799 + 200/200 R) -> UN Farm", "0xACB3", "0xAF72", f"{_ACT3B_MOD}:play_sn_bubble_cf_to_un_farm", {"phase": "speed", "cf": "reserve_full"}),
    ("sn_rbo_3b_unfarm_down_topoff", "UN Farm Drop + Safe-Scoop Top-Off (M>=44, S=15, PB>=19, R=200) -> B139", "0xAF72", "0xB139", f"{_ACT3B_MOD}:play_sn_un_farm_down_and_topoff_to_shaft", {"phase": "ammo_topoff"}),
    ("sn_rbo_3b_b139_to_prerech_3", "Green Bubbles Shaft -> Pre-Recharge (3)", "0xB139", "0xAFCE", f"{_ACT3B_MOD}:play_sn_b139_shaft_down_to_prerech", {"phase": "ammo_topoff"}),
    ("sn_rbo_3b_prerech_to_rech_4", "Pre-Recharge -> UN Energy Recharge (4)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "ammo_topoff"}),
    # Phase 3B-8: Final Zero-Damage Exit -> 0xAF14 Lava Dive (Act 3B -> Act 4 Handoff!)
    ("sn_rbo_3b_rech_to_affb_final", "UN Recharge Full Heal -> Pre-Recharge East (Final)", "0xB026", "0xAFFB", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech_east", {"phase": "exit"}),
    ("sn_rbo_3b_affb_to_kronic_final", "Pre-Recharge East Grapple -> Kronic Boost (Final)", "0xAFFB", "0xAE74", f"{_ACT3B_MOD}:play_sn_affb_to_kronic", {"phase": "exit"}),
    ("sn_rbo_3b_kronic_to_lava_dive", "Kronic Boost -> Lava Dive Room (Act 3B FINAL EXIT!)", "0xAE74", "0xAF14", f"{_ACT3B_MOD}:play_sn_kronic_to_lava_dive", {"phase": "exit"}),
)


# =============================================================================
# Act 3B v2 Speed-Shave Skills (strictly additive; v1 functions untouched!)
# =============================================================================

def _score_f213_drops_v2(
    ram: object,
    st: SuperMetroidState,
    *,
    want_m: int,
    want_s: int,
    want_pb: int,
    want_r: int,
    want_e: int,
    pb_w: float = 160.0,
    s_w: float = 42.0,
    m_w: float = 12.0,
    bonus_pb_cap: int = 0,
    bonus_pb_w: float = 0.0,
) -> float:
    """Score active 0xF213 enemy drops using exact beam.py _DROP_KINDS ilist ranges."""
    cur_pb = int(st.power_bombs)
    max_pb = int(st.max_power_bombs)
    req_pb = max(0, min(want_pb, max_pb) - cur_pb)
    tot_pb = max(req_pb, min(bonus_pb_cap, max_pb) - cur_pb) if bonus_pb_cap > 0 else req_pb
    need_s = max(0, min(want_s, int(st.max_super_missiles)) - int(st.super_missiles))
    need_m = max(0, min(want_m, int(st.max_missiles)) - int(st.missiles))
    need_er = max(0, min(want_r, int(st.max_reserve_health)) - int(st.reserve_health)) + max(
        0, min(want_e, int(st.max_health) - 1) - int(st.health)
    )
    sc = 0.0
    pb_c = s_c = m_c = e_c = 0
    for slot in range(18):
        pid = int(ram[0x1997 + 2 * slot]) | (int(ram[0x1998 + 2 * slot]) << 8)
        if pid not in (0xF337, 0xF345):
            continue
        il = int(ram[0x1B47 + 2 * slot]) | (int(ram[0x1B48 + 2 * slot]) << 8)
        if 0xED8D <= il < 0xEDB9:
            val = 20 if il >= 0xEDA3 else 5
            if need_er > e_c:
                if bonus_pb_cap > 0:
                    ew = 3.4 if (req_pb == 0 and need_s == 0) else 2.8
                else:
                    ew = 3.2 if (req_pb == 0 and need_s == 0) else (2.6 if req_pb == 0 else 1.5)
                sc += min(val, need_er - e_c) * ew
            else:
                sc += val * 0.1
            e_c += val
        elif 0xEDB9 <= il < 0xEDC7:
            if need_m > m_c:
                sc += min(2, need_m - m_c) * m_w
            m_c += 2
        elif 0xEDDD <= il < 0xEDEB:
            if need_s > s_c:
                sc += s_w
            s_c += 1
        elif 0xEDEB <= il < 0xEDFF:
            if req_pb > pb_c:
                sc += pb_w
            elif tot_pb > pb_c and bonus_pb_w > 0.0:
                sc += bonus_pb_w
            pb_c += 1
    return sc


def _farm_0xaf72_dt_v2(
    session: ControllerSession,
    *,
    want_m: int,
    want_s: int,
    want_pb: int,
    want_r: int = 0,
    want_e: int = 0,
    dt_max: int = 44,
    pb_w: float = 160.0,
    s_w: float = 42.0,
    dt_pen: float = 0.45,
    low_hp_e: int = 0,
    gmax_y: int = 420,
    bonus_pb_cap: int = 0,
    bonus_pb_w: float = 0.0,
    min_abort_e: int = 160,
    max_frames: int = 8000,
    label: str = "sn_3b_unfarm_dt_v2",
) -> None:
    """Clean dt RNG drop-controlled safe-scoop farm on 0xAF72 (304,448) F213 Gamets.

    Uses a separate read-only ``make_search_env`` lookahead (zero ``set_state`` on
    ``session.env``, zero RAM writes) to pick the optimal 0..dt_max kill frame per
    synced 5-Gamet wave, cutting farm time by ~3-5x while keeping net-positive HP.
    """
    import numpy as np
    from super_metroid.dev.common import env_rom_path, make_search_env, state_backend

    env = session.env
    snap0 = env.em.get_state()
    backend = state_backend(snap0)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=env_rom_path(env))
    noop = np.zeros(12, dtype=np.int8)
    lx = np.zeros(12, dtype=np.int8)
    lx[10] = 1  # L (aim down-left)
    lx[9] = 1   # X (fire)

    a_prev = False
    try:
        for _ in range(max_frames):
            st = session.state
            if (
                int(st.missiles) >= min(want_m, int(st.max_missiles))
                and int(st.super_missiles) >= min(want_s, int(st.max_super_missiles))
                and int(st.power_bombs) >= min(want_pb, int(st.max_power_bombs))
                and int(st.reserve_health) >= min(want_r, int(st.max_reserve_health))
                and int(st.health) >= min(want_e, int(st.max_health) - 3)
            ):
                return
            if int(st.health) <= min_abort_e and int(st.reserve_health) == 0:
                return
            x, y = int(st.samus_x), int(st.samus_y)
            drops = [
                d
                for d in live_drops(env.get_ram(), include_enemy_drops=True)
                if 250 <= d[1] <= 375 and 350 <= d[2] <= 415
            ]
            if drops:
                _, dx, dy = min(drops, key=lambda d: abs(d[1] - x) + abs(d[2] - y))
                btns: list[str] = []
                if x < dx - 4:
                    btns += ["RIGHT", "B"]
                elif x > dx + 4:
                    btns += ["LEFT", "B"]
                over_pit = (284 <= x <= 324) or y > 400 or dy < y - 16
                if over_pit and st.vertical_direction == 0 and not a_prev:
                    btns.append("A")
                    a_prev = True
                elif over_pit and st.vertical_direction == 1:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
                hold(session, 1, *btns, reason=f"{label}_grab")
            elif y > 400 or x < 326:
                btns = ["RIGHT", "B"]
                need_hop = y > 400 or (284 <= x <= 324)
                if need_hop and st.vertical_direction == 0 and not a_prev:
                    btns.append("A")
                    a_prev = True
                elif need_hop and st.vertical_direction == 1:
                    btns.append("A")
                    a_prev = True
                else:
                    a_prev = False
                hold(session, 1, *btns, reason=f"{label}_back")
            elif x > 334:
                a_prev = False
                hold(session, 1, "LEFT", "B", reason=f"{label}_l")
            elif st.facing != 4:
                a_prev = False
                hold(session, 1, "LEFT", reason=f"{label}_face")
            else:
                a_prev = False
                alive = [
                    i for i in range(1, 6) if read_wram_u16(env, 0x0F78 + i * 0x40) == 0xF213
                ]
                frz = [
                    i for i in alive if read_wram_u16(env, 0x0F78 + i * 0x40 + 0x26) > 0
                ]
                gys = [read_wram_u16(env, 0x0F78 + i * 0x40 + 6) for i in alive]
                if len(frz) >= 4 or (len(frz) > 0 and len(frz) == len(alive)):
                    hold(session, 10, reason=f"{label}_cd")
                    snap = env.em.get_state()
                    best_dt, best_sc = 0, -1e9
                    low_hp = low_hp_e > 0 and int(st.health) < low_hp_e
                    for dt in range(dt_max):
                        look.em.set_state(snap)
                        for _ in range(dt):
                            look.step(noop)
                        look.step(lx)
                        for _ in range(36):
                            look.step(noop)
                        sc = (
                            _score_f213_drops_v2(
                                look.get_ram(),
                                st,
                                want_m=(0 if low_hp else want_m),
                                want_s=(0 if low_hp else want_s),
                                want_pb=(0 if low_hp else want_pb),
                                want_r=want_r,
                                want_e=want_e,
                                pb_w=pb_w,
                                s_w=s_w,
                                bonus_pb_cap=(0 if low_hp else bonus_pb_cap),
                                bonus_pb_w=(0.0 if low_hp else bonus_pb_w),
                            )
                            - dt * dt_pen
                        )
                        if sc > best_sc:
                            best_sc = sc
                            best_dt = dt
                    if best_dt > 0:
                        hold(session, best_dt, reason=f"{label}_dt")
                    hold(session, 1, "L", "X", reason=f"{label}_kill")
                    hold(session, 13, reason=f"{label}_wdrop")
                elif len(alive) == 5 and max(gys) <= gmax_y:
                    hold(session, 1, "L", "X", reason=f"{label}_freeze")
                    hold(session, 4, reason=f"{label}_fly")
                elif len(alive) > 0 and min(gys) <= 402:
                    hold(session, 1, "L", "X", reason=f"{label}_freeze2")
                    hold(session, 4, reason=f"{label}_fly2")
                else:
                    hold(session, 1, reason=f"{label}_wait")
    finally:
        look.close()


def play_sn_un_farm_direct_refill_to_shaft_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Direct 0xAF72 (top-right from Bubble after Wave!) -> scripted zero-freeze drop -> dt full refill -> 0xB139.

    Replaces 7 rows (v1 R146..R152 = 0xAF72 -> 0xB026 Recharge #1 -> climb back -> 0xAF72 farm) with ONE room!
    """
    label = "sn_3b_unfarm_direct_v2"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    blk14 = _tile_addr(18, 14, 32)
    for f in range(360):
        st = session.state
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        x, y = int(st.samus_x), int(st.samus_y)
        if y >= 370 and x >= 324 and st.vertical_direction == 0:
            break
        if y < 270:
            if x > 236:
                hold(session, 1, "LEFT", "B", reason=f"{label}_ul")
            elif x < 220:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_ur")
            elif (read_wram_u16(env, blk14) >> 12) != 0:
                if st.vertical_direction == 0:
                    hold(session, 1, "A", reason=f"{label}_uj")
                else:
                    hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_udx")
            else:
                hold(session, 1, reason=f"{label}_ufall")
        else:
            btns = ["RIGHT", "B"]
            if 265 <= x <= 322 and (st.vertical_direction == 0 or st.vertical_direction == 1):
                btns.append("A")
            hold(session, 1, *btns, reason=f"{label}_lr")

    st_mid = session.state
    _farm_0xaf72_dt_v2(
        session,
        want_m=20,
        want_s=14,
        want_pb=7,
        want_r=int(st_mid.max_reserve_health),
        want_e=int(st_mid.max_health) - 4,
        dt_max=60,
        pb_w=160.0,
        s_w=42.0,
        dt_pen=0.40,
        low_hp_e=160,
        gmax_y=420,
        bonus_pb_cap=0,
        bonus_pb_w=0.0,
        min_abort_e=12,
        max_frames=7000,
        label=f"{label}_farm",
    )
    return _exit_0xaf72_west_to_b139(session, label=label)


def play_sn_rising_tide_to_bubble_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Rising Tide (0xAFA3) -> Bubble (0xACB3): push far east before quick lava-assisted Auto-Reserve."""
    label = "sn_3b_rising_v2"
    require_room(session, ROOM_RISING_TIDE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    if int(session.state.health) <= 135 and int(session.state.reserve_health) > 0:
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_RISING_TIDE,
                guide=(
                    (st0.samus_x, st0.samus_y),
                    (210, 128), (380, 118), (550, 126), (720, 124), (920, 116), (1080, 126),
                ),
                chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
                goal="region",
                goal_x=(820, 1210),
                goal_y=(70, 165),
                goal_grounded=True,
                chunk=4,
                width=180,
                per_cell=22,
                tube=140.0,
                speed_weight=18.0,
                energy_weight=8.0,
                max_damage=max(10, int(st0.health) - 5),
                max_frames=460,
                smooth=False,
            ),
            label=f"{label}_mid",
        )
        # Drain remaining small E quickly (walk slightly right if still on rock; gs=0x1B runs Auto-Reserve).
        for _ in range(360):
            st = session.state
            if st.reserve_health == 0 and st.game_state == 8:
                break
            if st.game_state == 0x1B:
                hold(session, 1, reason=f"{label}_res")
            elif int(st.samus_x) < 1180:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_drain_run")
            else:
                hold(session, 1, reason=f"{label}_drain_w")
    st = session.state
    cap_east = _tile_addr(6, 78, 80)
    full_guide = (
        (210, 128), (380, 118), (550, 126), (720, 124),
        (920, 116), (1120, 126), (1248, 139),
    )
    rem_guide = ((st.samus_x, st.samus_y),) + tuple(pt for pt in full_guide if pt[0] > st.samus_x + 24)
    spec = BeamSpec(
        room=ROOM_RISING_TIDE,
        guide=rem_guide,
        chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(1215, 1280),
        goal_y=(96, 168),
        chunk=4,
        width=160,
        per_cell=20,
        tube=135.0,
        speed_weight=18.0,
        energy_weight=8.0,
        max_damage=160,
        max_frames=600,
        extra_frames=8,
        smooth=False,
        **cap_open(cap_east),
    )
    return play_door_leg(session, (spec,), ROOM_BUBBLE, label=label, keep=4, settle_frames=260)


def play_sn_un_farm_topoff_to_shaft_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAF72 (from 0xB139) -> Clean dt F213 full refill (R=200, S>=14, PB>=7, M>=20, E~696) -> 0xB139."""
    label = "sn_3b_unfarm_refill_v2"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    gate_body = _tile_addr(22, 6, 32)
    for f in range(120):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 50:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_g_r")
        elif x > 76:
            hold(session, 1, "LEFT", reason=f"{label}_g_l")
        else:
            hold(session, 1, "RIGHT", "R", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_g_sh")

    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st0.samus_x, st0.samus_y), (168, 395), (256, 395), (336, 395)),
            chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "R+B+A")),
            goal="region",
            goal_x=(322, 360),
            goal_y=(376, 405),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=18,
            tube=100.0,
            speed_weight=14.0,
            energy_weight=6.0,
            max_damage=45,
            max_frames=160,
            smooth=False,
        ),
        label=f"{label}_to_spawner",
    )

    st_mid = session.state
    _farm_0xaf72_dt_v2(
        session,
        want_m=20,
        want_s=14,
        want_pb=7,
        want_r=int(st_mid.max_reserve_health),
        want_e=int(st_mid.max_health) - 3,
        dt_max=40,
        pb_w=160.0,
        s_w=42.0,
        max_frames=7000,
        label=f"{label}_farm",
    )
    return _exit_0xaf72_west_to_b139(session, label=label)


def play_sn_crocomire_fight_etank_to_post_croc_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Direct Crocomire Super-Push Kill -> Immediate Crocomire E-Tank (799 FULL HEAL!) -> 0xAA82.

    Eliminates 5 full UN Recharge detour rooms (~2,580f saved!) by pushing Crocomire into the
    acid at ~1,602f with zero hits (leaving E~134/699 after skeleton burst) and wading directly
    to Crocomire E-Tank (2004, 92) for an immediate 799/799 full heal before exiting west.
    """
    from super_metroid.combat.crocomire import _croc_mouth_open

    label = "sn_3b_croc_direct_etank_v2"
    require_room(session, ROOM_CROCOMIRE, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Fast zero-hit Super Missile push (all_supers_100: acid_f~1602, CROC DEAD at E~134/699!).
    woke = int(session.state.samus_x) >= 1052
    retreat_f = 0
    for idx in range(4800):
        st = session.state
        if bool(read_wram_u8(env, 0xD82A) & 0x02):
            break
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        sx, cx, cy = int(st.samus_x), int(st.enemy0_x), int(st.enemy0_y)
        ai = read_wram_u16(env, 0x0FA8)
        if not woke and sx < 1052 and 1050 <= cx <= 1220:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_wake")
            continue
        if not woke:
            woke = True
            retreat_f = 20
        if retreat_f > 0:
            retreat_f -= 1
            hold(session, 1, "LEFT", "B", reason=f"{label}_wake_back")
            continue
        if ai >= 0x02 or cy > 140 or cx >= 1640 or cx < 700:
            if int(st.selected_item) != 0:
                hold(session, 1, *(("Y",) if idx % 2 == 0 else ()), reason=f"{label}_melt_beam")
            elif ai == 0x3E:
                hold(session, 1, *(("LEFT", "B") if sx > 625 else ()), reason=f"{label}_trig_skel")
            elif 0x40 <= ai <= 0x56:
                hold(session, 1, *(("RIGHT", "B", *(("L",) if idx % 2 == 0 else ())) if sx < 1520 else ()), reason=f"{label}_dodge_skel")
            else:
                hold(session, 1, *(("LEFT", "B") if sx > 665 else ()), reason=f"{label}_wait_melt")
            continue
        mouth = _croc_mouth_open(env, st)
        tx = max(810, min(1480, cx - 100))
        if int(st.super_missiles) > 0:
            if int(st.selected_item) != 2:
                btn = "Y" if int(st.selected_item) > 2 else "SELECT"
                hold(session, 1, *((btn,) if idx % 2 == 0 else ()), reason=f"{label}_sel_s")
                continue
            if mouth and st.facing_right and sx <= cx - 70:
                hold(session, 1, "R", *(("X",) if idx % 6 == 0 else ()), reason=f"{label}_fire_s")
            elif sx > tx + 6:
                hold(session, 1, "LEFT", "B", reason=f"{label}_s_back")
            elif sx < tx - 6:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_s_fwd")
            elif not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_s_face")
            else:
                hold(session, 1, "R", reason=f"{label}_s_wait")
        else:
            if int(st.selected_item) != 0:
                hold(session, 1, *(("Y",) if idx % 2 == 0 else ()), reason=f"{label}_sel_b")
                continue
            chg = read_wram_u16(env, 0x0CD0)
            if mouth and chg >= 60 and st.facing_right and sx <= cx - 70:
                hold(session, 1, "R", reason=f"{label}_rel")
            elif sx > tx + 6:
                hold(session, 1, "LEFT", "B", "X", reason=f"{label}_b_back")
            elif sx < tx - 6:
                hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_b_fwd")
            elif not st.facing_right:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_b_face")
            else:
                hold(session, 1, "R", "X", reason=f"{label}_b_chg")
    else:
        raise RuntimeError(f"{label}: Crocomire boss bit did not set: {session.state}")

    # 2. Immediately wade east lava pit to Crocomire E-Tank (2004, 92) for 799/799 FULL HEAL!
    ensure_beam_ready(session, label=label)
    st0 = session.state
    want_max = int(st0.max_health) + 100
    etank_bit = 0x34
    if not bool(read_wram_u8(env, 0xD870 + (etank_bit >> 3)) & (1 << (etank_bit & 7))):
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CROCOMIRE,
                guide=((st0.samus_x, st0.samus_y), (1200, 153), (1540, 150), (1680, 165), (1830, 175), (1955, 140), (2004, 92)),
                chords=with_pumps(("-", "R", "L", "R+B", "A", "R+A", "L+A", "R+B+A", "L+B+A")),
                goal="energy",
                goal_items=want_max,
                goal_x=(0, 2048),
                goal_y=(0, 256),
                chunk=3,
                width=280,
                per_cell=30,
                tube=160.0,
                speed_weight=16.0,
                energy_weight=32.0,
                max_frames=500,
                extra_frames=3,
                smooth=False,
            ),
            label=f"{label}_etank",
        )
        wait_sn_message(session, label=f"{label}_msg")

    # 3. Fast sprint back west across pit onto dry floor (x <= 1520) -> west door -> 0xAA82!
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CROCOMIRE,
            guide=((st1.samus_x, st1.samus_y), (1860, 205), (1680, 205), (1500, 150)),
            chords=with_pumps(("-", "L", "R", "L+B", "A", "L+A", "L+B+A")),
            goal="region",
            goal_x=(1440, 1535),
            goal_y=(110, 165),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=24,
            tube=120.0,
            speed_weight=24.0,
            energy_weight=2.0,
            max_frames=420,
            smooth=False,
        ),
        label=f"{label}_back",
    )
    # Fast L-pumped sprint west across dry floor (x~1500 -> x<=185) before west door leg!
    for f in range(360):
        st = session.state
        if int(st.samus_x) <= 185:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if (f % 2 == 0 and st.vertical_direction == 0) else ()), reason=f"{label}_sprint_w")
    return play_sn_crocomire_empty_to_post_croc(session)


def play_sn_post_croc_to_pb_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAA82 -> faster drop + IBJ + 1-Super red door (1,6) -> 0xAADE."""
    label = "sn_gr_post_to_pb_v2"
    require_room(session, ROOM_POST_CROC, label)
    if int(session.state.missiles) < 5 and int(session.state.super_missiles) < 1:
        raise RuntimeError(f"{label}: need >=5M or >=1S for Post-Croc PB red door: {session.state}")
    ensure_beam_ready(session, label=label)

    for _ in range(180):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if y >= 400 and st.vertical_direction == 0 and 144 <= x <= 162:
            break
        d = "LEFT" if x > 156 else ("RIGHT" if x < 148 else None)
        if y < 380:
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")
        else:
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_align")

    _midair_ibj_to_y(session, 174, max_cycles=10, label=f"{label}_ibj")

    for _ in range(45):
        st = hold(session, 1, "LEFT", "B", reason=f"{label}_drift")
        if int(st.samus_x) <= 122 and st.vertical_direction == 0 and int(st.samus_y) <= 195:
            break
    unmorph(session)
    for _ in range(90):
        st = session.state
        if int(st.samus_x) <= 66 and int(st.samus_y) <= 142 and st.vertical_direction == 0:
            break
        btns = ["LEFT", "B"]
        if int(st.samus_y) > 142 and st.vertical_direction in (0, 1):
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_step_up")

    # Open red door with 1 Super (5f instead of 35f for 5M) since R167_v2 refills S->15 right after!
    cap_red = _tile_addr(6, 1, 32)
    want_w = 2 if int(session.state.super_missiles) >= 1 else 1
    fast_select_weapon(session, want_w, label=f"{label}_sel")
    for f in range(180):
        st = session.state
        if _in_door(st, ROOM_POST_CROC_PB):
            st_out = wait_ordinary_room(session, ROOM_POST_CROC_PB, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, cap_red) >> 12) == 0
        if not cap_open_now:
            if int(st.samus_x) < 42:
                hold(session, 1, "RIGHT", reason=f"{label}_step")
            elif st.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face")
            elif st.selected_item != want_w:
                fast_select_weapon(session, want_w, label=f"{label}_resel")
            else:
                # Fire 1 Super every 16f (never double-fire on a 1-Super red door!)
                fmod_r = 16 if want_w == 2 else 7
                hold(session, 1, *(("X",) if f % fmod_r == 0 else ()), reason=f"{label}_shoot")
        else:
            if st.selected_item != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel")
            else:
                hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Post-Croc PB red door timeout: {session.state}")


def play_sn_post_croc_to_shaft_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAA82 (from 0xAADE) -> Clean dt F213 farm at (304,456) to S>=14, PB>=13, E>=740 -> 0xAB07.

    Fast dt BigE+Super refill (~4-5 waves) cuts ~900f here AND leaves enough HP for the entire
    Grapple loop to skip farming in R175_v2 (~815f saved there too!).
    """
    import numpy as np
    from super_metroid.dev.common import env_rom_path, make_search_env, state_backend

    label = "sn_gr_post_to_shaft_v2"
    require_room(session, ROOM_POST_CROC, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    target_e = min(660, int(session.state.max_health) - 18)
    want_s = 13
    want_pb = 12
    want_m = 21

    for _ in range(180):
        st = session.state
        if int(st.samus_y) >= 400 and st.vertical_direction == 0 and int(st.samus_x) >= 245:
            break
        d = "RIGHT" if int(st.samus_x) < 258 else ("LEFT" if int(st.samus_x) > 278 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")

    snap0 = env.em.get_state()
    backend = state_backend(snap0)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=env_rom_path(env))
    noop = np.zeros(12, dtype=np.int8)
    rx = np.zeros(12, dtype=np.int8)
    rx[9] = 1  # straight RIGHT X shot into (304, 435) pipe!
    try:
        for _ in range(2600):
            st = session.state
            if (
                int(st.super_missiles) >= want_s
                and int(st.power_bombs) >= want_pb
                and int(st.missiles) >= want_m
                and int(st.health) >= target_e
            ):
                break
            x, y = int(st.samus_x), int(st.samus_y)
            drops = [
                d
                for d in live_drops(env.get_ram(), include_enemy_drops=True)
                if 210 <= d[1] <= 355 and 350 <= d[2] <= 460
            ]
            if drops:
                _, dx, dy = min(drops, key=lambda d: abs(d[1] - x))
                btns: list[str] = []
                if x < dx - 6:
                    btns += ["RIGHT", "B"]
                elif x > dx + 6:
                    btns += ["LEFT", "B"]
                if dy < y - 18 and st.vertical_direction == 0:
                    btns.append("A")
                elif st.vertical_direction == 1:
                    btns.append("A")
                hold(session, 1, *btns, reason=f"{label}_grab")
            elif x > 268:
                hold(session, 1, "LEFT", "B", reason=f"{label}_al_l")
            elif x < 252:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_al_r")
            elif st.facing != 8:
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
            else:
                alive = [
                    i for i in range(5) if read_wram_u16(env, 0x0F78 + i * 0x40) == 0xF213
                ]
                frz = [
                    i for i in alive if read_wram_u16(env, 0x0F78 + i * 0x40 + 0x26) > 0
                ]
                gys = [read_wram_u16(env, 0x0F78 + i * 0x40 + 6) for i in alive]
                if len(frz) >= 4 or (len(frz) > 0 and len(frz) == len(alive)):
                    hold(session, 10, reason=f"{label}_cd")
                    snap = env.em.get_state()
                    best_dt, best_sc = 0, -1e9
                    for dt in range(56):
                        look.em.set_state(snap)
                        for _ in range(dt):
                            look.step(noop)
                        look.step(rx)
                        for _ in range(38):
                            look.step(noop)
                        sc = (
                            _score_f213_drops_v2(
                                look.get_ram(),
                                st,
                                want_m=want_m,
                                want_s=want_s,
                                want_pb=want_pb,
                                want_r=0,
                                want_e=target_e,
                                pb_w=0.0,
                                s_w=55.0,
                                m_w=0.0,
                            )
                            - dt * 0.40
                        )
                        if sc > best_sc:
                            best_sc = sc
                            best_dt = dt
                    if best_dt > 0:
                        hold(session, best_dt, reason=f"{label}_dt")
                    hold(session, 1, "X", reason=f"{label}_kill")
                    hold(session, 14, reason=f"{label}_wdrop")
                elif len(alive) == 5 and max(gys) <= 438:
                    hold(session, 1, "X", reason=f"{label}_freeze")
                    hold(session, 4, reason=f"{label}_fly")
                elif alive and min(gys) <= 426:
                    hold(session, 1, "X", reason=f"{label}_freeze2")
                    hold(session, 4, reason=f"{label}_fly2")
                else:
                    hold(session, 1, reason=f"{label}_wait")
    finally:
        look.close()

    cap_bot = _tile_addr(29, 6, 32)
    for f in range(260):
        st = session.state
        if _in_door(st, ROOM_POST_CROC_SHAFT):
            return wait_ordinary_room(session, ROOM_POST_CROC_SHAFT, settle_frames=260, label=label)
        x = int(st.samus_x)
        cap_open_now = (read_wram_u16(env, cap_bot) >> 12) == 0
        if cap_open_now:
            d = "RIGHT" if x < 118 else ("LEFT" if x > 138 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall")
        elif abs(x - 128) > 16:
            hold(session, 1, "RIGHT" if x < 128 else "LEFT", "B", reason=f"{label}_align")
        elif st.vertical_direction == 0 and (f % 14) < 4:
            hold(session, 1, "A", reason=f"{label}_hop")
        elif st.vertical_direction != 0:
            hold(session, 1, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_shd")
        else:
            hold(session, 1, reason=f"{label}_wait")
    raise TimeoutError(f"{label}: bottom door timeout: {session.state}")


def play_sn_double_jump_to_grapple_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAB8F -> arm-pumped approach + crisp low-arc 9-platform hops + midair IBJ -> 0xAC2B."""
    label = "sn_gr_dj_to_grapple_v2"
    require_room(session, ROOM_DOUBLE_JUMP, label)
    ensure_beam_ready(session, label=label)
    e = session.env

    a_prev = False
    for f in range(240):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if x <= 1312 and st.vertical_direction == 0:
            break
        btns = ["LEFT", "B"]
        if 1585 <= x <= 1650:
            if st.vertical_direction == 0 and not a_prev:
                btns.append("A")
                a_prev = True
            elif st.vertical_direction == 1 and y > 580:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
        else:
            a_prev = False
        if f % 6 == 0:
            btns.append("X")
        elif f % 2 == 0 and st.vertical_direction == 0:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_east")

    ensure_morph(session)
    for _ in range(100):
        if int(session.state.samus_x) <= 1225:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_tunnel")
    unmorph(session)
    for f in range(120):
        if int(session.state.samus_x) <= 1068 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if (f % 2 == 0 and session.state.vertical_direction == 0) else ()), reason=f"{label}_ramp")

    targets = [944, 848, 752, 656, 560, 464, 368, 272, 188]
    idx = 0
    a_prev = False
    for _ in range(750):
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        while idx < len(targets) - 1 and x <= targets[idx] + 20 and st.vertical_direction == 0 and y <= 650:
            idx += 1
        if idx == len(targets) - 1 and 178 <= x <= 194 and 624 <= y <= 650 and st.vertical_direction == 0:
            break
        nxt = targets[idx]
        cur = 1068 if idx == 0 else targets[idx - 1]
        if st.vertical_direction == 0:
            if a_prev:
                hold(session, 1, "LEFT", "B", reason=f"{label}_rel")
                a_prev = False
            elif idx > 0 and x > cur - 10 and y <= 650:
                hold(session, 1, "LEFT", "B", reason=f"{label}_runc")
            else:
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_jmp")
                a_prev = True
        else:
            btns = []
            tol = 4 if idx == len(targets) - 1 else -4
            if x > nxt + tol:
                btns += ["LEFT", "B"]
            elif x < nxt - 6:
                btns += ["RIGHT"]
            if st.vertical_direction == 1 and y > 545:
                btns.append("A")
                a_prev = True
            else:
                a_prev = False
            hold(session, 1, *btns, reason=f"{label}_air")
    else:
        raise TimeoutError(f"{label}: missed D83F #9: {session.state}")

    _midair_ibj_to_y(session, 408, max_cycles=9, label=f"{label}_ibj")

    for _ in range(40):
        st = hold(session, 1, "LEFT", "B", reason=f"{label}_drift")
        if int(st.samus_x) <= 145 and st.vertical_direction == 0 and int(st.samus_y) <= 415:
            break
    unmorph(session)
    cap_l = _tile_addr(22, 1, 128)
    for f in range(140):
        st = session.state
        if _in_door(st, ROOM_GRAPPLE):
            return wait_ordinary_room(session, ROOM_GRAPPLE, settle_frames=260, label=label)
        cap_open_now = (read_wram_u16(e, cap_l) >> 12) == 0
        hold(
            session,
            1,
            "LEFT",
            "B",
            *(("X",) if not cap_open_now and f % 5 == 0 else (("L",) if f % 2 == 0 else ())),
            reason=f"{label}_door",
        )
    raise TimeoutError(f"{label}: west door timeout: {session.state}")


def play_sn_post_croc_bottom_to_crocomire_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAA82 (bottom entry) -> skip F213 farm whenever E>=155 (R167_v2 provides ample E!) -> 0xA98D."""
    if int(session.state.health) >= 155:
        return play_sn_post_croc_to_crocomire(session)
    return play_sn_post_croc_bottom_to_crocomire(session)


def play_sn_bubble_cf_to_un_farm_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Bubble Mountain (from Bat Cave) -> bump e7 Cacatac to drain excess E -> instant CF on (41,6) -> 0xAF72."""
    label = "sn_3b_bubble_cf_v2"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Hop west from Bat Cave (472, 140) onto central pillar (x~268, y=139); if E > 105, take quick
    #    Cacatac (e7 at x~268) hits so we reach (104,651) near E<=65 with minimal idle CF heat-wait!
    st0 = session.state
    if st0.samus_x >= 300 and st0.samus_y <= 200:
        j_left = 0
        jumped = False
        hop2 = False
        for f in range(180):
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if x <= 300 and y <= 165 and st.vertical_direction == 0:
                break
            if x <= 235 and y <= 240:
                break
            btns = ["LEFT", "B"]
            if not jumped and x <= 414 and st.vertical_direction == 0:
                j_left = 34
                jumped = True
            elif jumped and not hop2 and j_left == 0 and x <= 335 and st.vertical_direction == 0:
                j_left = 18
                hop2 = True
            if j_left > 0:
                btns.append("A")
                j_left -= 1
            # Do NOT shoot e7 so we can intentionally bump it for fast HP drain!
            hold(session, 1, *btns, reason=f"{label}_bat_west")

        # If E > 155 on the central pillar, take 1 quick e7 bump so CF triggers with minimal idle heat-wait!
        for _ in range(120):
            st = session.state
            if int(st.health) <= 135 or int(st.samus_x) <= 235 or int(st.samus_y) > 200:
                break
            ex = read_wram_u16(env, 0x0F78 + 7 * 0x40 + 2)
            ehp = read_wram_u16(env, 0x0F78 + 7 * 0x40 + 0x14)
            if ehp == 0 or ex == 0 or ex < 245 or ex > 335:
                break
            d = "LEFT" if int(st.samus_x) > ex else "RIGHT"
            hold(session, 1, d, "B", reason=f"{label}_bump_e7")

        # Step off central pillar west into west shaft (x<=235).
        for _ in range(60):
            if int(session.state.samus_x) <= 235:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_off_pil")

    # 2. Drop west shaft onto solid floor beside (42,4..5) PB blocks (x~100..112).
    st1 = session.state
    blk_c4 = _tile_addr(42, 4, 32)
    cap_sw = _tile_addr(54, 1, 32)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st1.samus_x, st1.samus_y), (140, 320), (110, 490), (104, 651)),
            chords=("-", "L", "R", "L+B", "R+B", "D", "D+X", "L+A", "R+A"),
            goal="region",
            goal_x=(96, 114),
            goal_y=(620, 668),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=115.0,
            speed_weight=14.0,
            energy_weight=0.0,
            max_damage=120,
            max_frames=200,
            moonfall=True,
            smooth=False,
        ),
        label=f"{label}_drop_cf",
    )
    for _ in range(40):
        st = session.state
        if 100 <= st.samus_x <= 112 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT" if st.samus_x > 108 else "RIGHT", reason=f"{label}_align_cf")

    # 3. Crystal Flash: refills E -> 797/799 and R -> 200/200 while blasting (42,4..5) open!
    crystal_flash_upper_norfair(session, label=f"{label}_cf")
    if (read_wram_u16(env, blk_c4) >> 12) != 0:
        raise RuntimeError(f"{label}: CF blast did not open (42,4) chute: {session.state}")

    # 4. Morph & fall through r47 c4 gap -> exit (54,1) -> 0xAF72.
    ensure_morph(session)
    for _ in range(200):
        st = session.state
        if st.samus_y >= 790:
            break
        d = "LEFT" if st.samus_x > 75 else ("RIGHT" if st.samus_x < 69 else None)
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall_c4")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    a_prev = False
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_UPPER_NORFAIR_FARM):
            return wait_ordinary_room(session, ROOM_UPPER_NORFAIR_FARM, settle_frames=260, label=label)
        if st.game_state == 0x1B:
            hold(session, 1, reason=f"{label}_res")
            continue
        if is_morph(st.pose):
            unmorph(session)
            continue
        if st.samus_y < 855:
            tx = 112 if st.samus_y >= 790 else 72
            d = "LEFT" if st.samus_x > tx + 6 else ("RIGHT" if st.samus_x < tx - 6 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop_bot")
            a_prev = False
            continue
        cap_open_now = (read_wram_u16(env, cap_sw) >> 12) == 0
        need_hop = st.samus_y > 912
        if need_hop:
            if st.vertical_direction == 0:
                if a_prev:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_rel_sw")
                    a_prev = False
                else:
                    hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_hop_sw")
                    a_prev = True
            elif st.vertical_direction == 1:
                hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_rise_sw")
                a_prev = True
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_fall_sw")
                a_prev = False
        elif not cap_open_now and f % 5 == 0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_sw")
        else:
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter_sw")
            a_prev = False
    raise TimeoutError(f"{label}: failed to exit Bubble bottom-left to 0xAF72: {session.state}")


def play_sn_un_farm_down_and_topoff_to_shaft_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAF72 (top-right from 0xACB3) -> drop r18 -> Clean dt top-off (M=45, S=15, PB=19, R=200, E~795) -> 0xB139."""
    label = "sn_3b_unfarm_down_topoff_v2"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    _drain_reserve_if_low(session, min_hp=55, label=label)

    st0 = session.state
    blk1 = _tile_addr(18, 14, 32)
    blk2 = _tile_addr(18, 16, 32)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st0.samus_x, st0.samus_y), (350, 139), (255, 139), (255, 250), (255, 395), (336, 395)),
            chords=with_pumps((
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "R+B+A", "D", "D+X", "D+L+X", "L+X", "X",
            )),
            goal="region",
            goal_x=(322, 360),
            goal_y=(376, 405),
            goal_grounded=True,
            watch=((blk1, 0x1000), (blk2, 0x1000)),
            reward=((blk1, 0x1000, 0, 220.0), (blk2, 0x1000, 0, 220.0)),
            chunk=3,
            width=180,
            per_cell=22,
            tube=125.0,
            speed_weight=14.0,
            energy_weight=8.0,
            max_damage=75,
            max_frames=260,
            smooth=False,
        ),
        label=f"{label}_drop",
    )
    if is_morph(session.state.pose):
        unmorph(session)

    st_mid = session.state
    _farm_0xaf72_dt_v2(
        session,
        want_m=45,
        want_s=15,
        want_pb=19,
        want_r=int(st_mid.max_reserve_health),
        want_e=250,  # UN Recharge (0xB026) immediately follows -> zero need to farm E->799!
        dt_max=80,
        pb_w=380.0,
        s_w=55.0,
        dt_pen=0.25,
        gmax_y=420,
        max_frames=7000,
        label=f"{label}_farm",
    )
    return _exit_0xaf72_west_to_b139(session, label=label)


def play_sn_post_croc_shaft_to_double_jump_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAB07 (top entry) -> fast moonfall beam drop + bottom door (6,77) -> 0xAB8F."""
    label = "sn_gr_shaft_to_dj_v2"
    require_room(session, ROOM_POST_CROC_SHAFT, label)
    ensure_beam_ready(session, label=label)
    cap_bot = _tile_addr(77, 6, 16)
    st0 = session.state
    spec = BeamSpec(
        room=ROOM_POST_CROC_SHAFT,
        guide=(
            (st0.samus_x, st0.samus_y),
            (196, 160), (112, 420), (112, 740), (176, 860), (128, 960), (176, 1060), (128, 1210), (128, 1265),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "D", "D+X", "D+L+X", "D+R+X", "X")),
        goal="door",
        goal_x=(96, 160),
        goal_y=(1210, 1280),
        chunk=3,
        width=200,
        per_cell=22,
        tube=125.0,
        speed_weight=16.0,
        energy_weight=4.0,
        max_damage=90,
        max_frames=460,
        moonfall=True,
        extra_frames=6,
        smooth=False,
        **cap_open(cap_bot),
    )
    return play_door_leg(session, (spec,), ROOM_DOUBLE_JUMP, label=label, keep=4, settle_frames=260)


def play_sn_un_farm_up_to_bubble_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xAF72 (bottom-left from 0xB139) -> fast gate + jump over pit + r18 -> 0xACB3 (no pit fall!)."""
    label = "sn_3b_un_farm_up_to_bubble_v2"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    gate_body = _tile_addr(22, 6, 32)
    for f in range(140):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 52:
            hold(session, 1, "RIGHT", "B", *(("R", "X") if f % 5 == 0 else ()), reason=f"{label}_g_r")
        elif x > 82:
            hold(session, 1, "LEFT", "B", reason=f"{label}_g_l")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_g_f")
        else:
            hold(session, 1, "R", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_g_shoot")
    if (read_wram_u16(env, gate_body) >> 12) != 0:
        raise TimeoutError(f"{label}: 0xAF72 blue gate did not open from west: {session.state}")

    r18_c15 = _tile_addr(18, 15, 32)
    r18_c16 = _tile_addr(18, 16, 32)
    st1 = session.state
    spec = BeamSpec(
        room=ROOM_UPPER_NORFAIR_FARM,
        guide=(
            (st1.samus_x, st1.samus_y),
            (165, 395), (252, 370), (252, 260), (256, 155), (360, 139), (496, 139),
        ),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "U+R+X", "U+A+X", "R+X")),
        goal="door",
        goal_x=(472, 512),
        goal_y=(96, 168),
        watch=((r18_c15, 0x1000), (r18_c16, 0x1000)),
        reward=((r18_c15, 0x1000, 0, 260.0), (r18_c16, 0x1000, 0, 260.0)),
        chunk=3,
        width=220,
        per_cell=26,
        tube=120.0,
        speed_weight=16.0,
        energy_weight=6.0,
        max_damage=75,
        max_frames=320,
        max_drop=80,
        miss_cost=14.0,
        footing_quota=0.25,
        segment_climbing=True,
        extra_frames=6,
        smooth=False,
    )
    return play_door_leg(session, (spec,), ROOM_BUBBLE, label=label, keep=4, settle_frames=260)


def play_sn_bubble_bottom_to_bat_cave_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 0xACB3 (bottom-left from 0xAF72) -> PB r42 -> climb -> direct east from (128,118) to Bat Cave (no x=42 backtrack!)."""
    label = "sn_3b_bubble_bot_to_bat_v2"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    blk_c4 = _tile_addr(42, 4, 32)
    blk_c5 = _tile_addr(42, 5, 32)

    if (read_wram_u16(env, blk_c4) >> 12) != 0 and (read_wram_u16(env, blk_c5) >> 12) != 0:
        if int(session.state.power_bombs) < 1:
            raise RuntimeError(f"{label}: need >=1 PB to shatter r42 c4..5: {session.state}")
        st0 = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st0.samus_x, st0.samus_y), (112, 850), (120, 770), (88, 720)),
                chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
                goal="region",
                goal_x=(60, 128),
                goal_y=(690, 790),
                chunk=3,
                width=180,
                per_cell=22,
                tube=120.0,
                speed_weight=14.0,
                energy_weight=6.0,
                max_damage=75,
                max_frames=200,
                smooth=False,
            ),
            label=f"{label}_to_r42",
        )
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(160):
            if (read_wram_u16(env, blk_c4) >> 12) == 0 or (read_wram_u16(env, blk_c5) >> 12) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        unmorph(session)
        ensure_beam_ready(session, label=label)

    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st1.samus_x, st1.samus_y), (105, 830), (76, 720), (76, 650), (88, 600)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(32, 140),
            goal_y=(560, 656),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=24,
            tube=130.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=120,
            max_frames=300,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            smooth=False,
        ),
        label=f"{label}_climb_mid",
    )
    lower, _, _ = BUBBLE_CLIMB_LEGS
    play_climb(
        session,
        (replace(lower, goal_x=(48, 92), no_damage=False, max_damage=120),),
        label=f"{label}_leg1",
    )
    if session.state.samus_x < 46:
        hold(session, 6, "RIGHT", "B", reason=f"{label}_clear_save")
    st2 = session.state
    mid_pt = ((108, 325),) if st2.samus_y > 355 else ()
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st2.samus_x, st2.samus_y), *mid_pt, (44, 255), (72, 200), (128, 118)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
            goal="region",
            goal_x=(108, 185),
            goal_y=(70, 138),
            chunk=2,
            width=220,
            per_cell=26,
            tube=120.0,
            lookahead_segs=2,
            speed_weight=8.0,
            energy_weight=6.0,
            max_damage=95,
            max_frames=240,
            smooth=False,
        ),
        label=f"{label}_west_kick",
    )
    for _ in range(90):
        st = session.state
        if int(st.samus_x) <= 54 and int(st.samus_y) >= 128 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_drift_top")
    for f in range(14):
        hold(session, 1, "RIGHT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_pre_shoot")
    for _ in range(10):
        if int(session.state.samus_x) <= 48:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_realign")
    _grapple_swing_east(
        session,
        jump_x=58,
        fire_x=72,
        jump_hold=6,
        rel_dx=24,
        max_sw=30,
        launch_f=28,
        reel_btn="UP",
        label=f"{label}_pillar_gr",
    )
    for _ in range(45):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_pillar_land")
    ensure_beam_ready(session, label=label)
    for _ in range(30):
        if int(session.state.samus_x) >= 292:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_step_e")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    st = session.state
    entry_s = int(st.super_missiles)
    door_tile = _tile_addr(6, 30, 32)
    gap_spec = BeamSpec(
        room=ROOM_BUBBLE,
        guide=((st.samus_x, st.samus_y), (350, 110), (410, 122), (455, 139), (496, 139)),
        chords=with_pumps(_BAT_GAP_DOOR_CHORDS),
        goal="door",
        goal_x=(460, 512),
        goal_y=(96, 168),
        need=((0x09CA, 1, entry_s), (0x09CA, 1, entry_s - 1)),
        watch=((door_tile, 0x1000), (0x09CA, 1), (0x09D2, 1), (0x0CCE, 2)),
        reward=((door_tile, 0x1000, 8, 200.0), (door_tile, 0x1000, 0, 320.0)),
        chunk=2,
        width=220,
        per_cell=26,
        tube=96.0,
        speed_weight=16.0,
        energy_weight=8.0,
        max_damage=75,
        max_frames=220,
        extra_frames=6,
        smooth=False,
    )
    st_out = play_door_leg(session, (gap_spec,), ROOM_BAT_CAVE, label=f"{label}_door", keep=6, settle_frames=260)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    return st_out


def play_sn_kronic_to_lava_dive_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Kronic Boost (0xAE74) -> faster west gate + tunnel + midair PB -> 0xAF14 (boosts final E >= 650/799!)."""
    label = "sn_3b_kronic_to_lava_v2"
    require_room(session, ROOM_KRONIC, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    door_closed = not _kronic_yellow_door_open(env)
    fast_pb = door_closed and int(session.state.power_bombs) >= 19
    if not fast_pb:
        return play_sn_kronic_to_lava_dive(session)

    # Faster west gate trigger: sprint right to x>=60, immediate low hop + R+X / RIGHT+X!
    gate_top = _tile_addr(20, 7, 32)
    gate_body = _tile_addr(21, 7, 32)
    a_prev = False
    for f in range(110):
        st = session.state
        if (read_wram_u16(env, gate_top) >> 12) == 0xC or (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        cd = read_wram_u16(env, 0x0CCC)
        if st.vertical_direction == 0:
            if x < 54:
                hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_gr")
                a_prev = False
            elif x > 84:
                hold(session, 1, "LEFT", "B", reason=f"{label}_gl")
                a_prev = False
            elif not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_gf")
                a_prev = False
            elif a_prev:
                hold(session, 1, reason=f"{label}_grel")
                a_prev = False
            else:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_gj")
                a_prev = True
        elif y <= 356 and cd == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_gsh")
            a_prev = False
        elif st.vertical_direction == 1 and y > 352:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_grise")
            a_prev = True
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_gfall")
            a_prev = False

    # Dash into gate while pre-selecting PB, morph as soon as past gate!
    for f in range(100):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        btns: list[str] = ["RIGHT", "B"] if x < 104 else (["LEFT", "B"] if x > 108 else [])
        if st.selected_item != 3 and f % 2 == 0:
            btns.append("SELECT")
        hold(session, 1, *btns, reason=f"{label}_gw")

    # Fast roll through r23 tunnel into shaft (x >= 260)!
    for f in range(110):
        st = session.state
        if int(st.samus_x) >= 260:
            break
        if int(st.samus_x) < 138:
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_pass")
        elif not is_morph(st.pose):
            hold(session, 1, "RIGHT", "B", "DOWN", reason=f"{label}_morph")
        else:
            hold(session, 1, "RIGHT", "B", *(("SELECT",) if (st.selected_item != 3 and f % 2 == 0) else ()), reason=f"{label}_roll")

    # Midair PB + immediate drop to door (38, 17)!
    if not is_morph(session.state.pose):
        ensure_morph(session)
    pb0 = int(session.state.power_bombs)
    for f in range(120):
        st = session.state
        if int(st.power_bombs) < pb0:
            break
        gx = 342 if int(st.samus_y) < 410 else 310
        d = "RIGHT" if int(st.samus_x) < gx - 4 else ("LEFT" if int(st.samus_x) > gx + 4 else None)
        btns = [d, "B"] if d else []
        if st.selected_item != 3 and f % 2 == 0:
            btns.append("SELECT")
        elif int(st.samus_y) >= 455 and st.selected_item == 3 and f % 2 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_midpb")
    if int(session.state.power_bombs) >= pb0:
        place_power_bomb(session, label=f"{label}_pbfb")
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_cpb")
    unmorph(session)
    for f in range(260):
        st = session.state
        if _in_door(st, ROOM_LAVA_DIVE):
            return wait_ordinary_room(session, ROOM_LAVA_DIVE, settle_frames=320, label=label)
        tt = read_room_tile_type(env, 38, 17)
        y = int(st.samus_y)
        if y < 642:
            gx = 315 if y < 485 else (356 if y < 575 else 292)
            hold(session, 1, *moonwalk_steer(st, gx, tol=6, dash=True), reason=f"{label}_drop")
        elif tt != 0:
            d = "LEFT" if int(st.samus_x) > 294 else ("RIGHT" if int(st.samus_x) < 284 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_waitpb")
        else:
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Kronic v2 fast exit failed: {session.state}")


def play_sn_bat_cave_to_speed_hall_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Bat Cave (0xB07A) -> Speed Booster Hall (0xACF0): wider budget for any door-entry y."""
    label = "sn_3b_bat_cave_to_speed_hall_v2"
    require_room(session, ROOM_BAT_CAVE, label)
    ensure_beam_ready(session, label=label)
    b1 = _tile_addr(17, 9, 16)
    b2 = _tile_addr(10, 10, 16)
    door_tile = _tile_addr(6, 14, 16)
    base_chords = with_pumps((
        "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
        "U+X", "U+A", "U+A+X", "U+R+A+X", "r+R+B+X", "r+R+A+X", "r+R+B+A+X",
        "R+X", "R+B+X", "R+A+X", "X",
    ))
    door = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=_BAT_CAVE_CLIMB_GUIDE,
        chords=base_chords,
        goal="door",
        goal_x=(195, 255),
        goal_y=(88, 170),
        watch=((b1, 0x1000), (b2, 0x1000), (door_tile, 0x1000), (0x0CCE, 16)),
        reward=((b1, 0x1000, 0, 260.0), (b2, 0x1000, 0, 260.0), (door_tile, 0x1000, 0, 220.0)),
        chunk=3,
        width=260,
        per_cell=26,
        tube=88.0,
        max_drop=72,
        miss_cost=16.0,
        speed_weight=20.0,
        energy_weight=8.0,
        max_damage=85,
        max_frames=320,
        extra_frames=9,
        smooth=False,
    )
    return play_door_leg(session, (door,), ROOM_SPEED_HALL, label=label, keep=6, settle_frames=260)


def play_sn_double_to_wave_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Double Chamber (0xADAD) -> Wave Beam Room (0xADDE): tighter high-speed sill crossing."""
    from super_metroid.routes.rooms.wave.double_to_wave import (
        _DC_RED_CAP,
        _DC_SILL,
        _GATE_BLOCKS,
    )

    label = "sn_3b_double_to_wave_v2"
    require_room(session, ROOM_DOUBLE_CHAMBER, label)
    if session.state.missiles < 5 and session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=5M or >=1S for Wave hatch: {session.state}")
    ensure_beam_ready(session, label=label)

    st0 = session.state
    m_cap0 = int(st0.max_missiles)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_DOUBLE_CHAMBER,
            guide=((st0.samus_x, st0.samus_y), (140, 139), (260, 139), (375, 139), (435, 139), (504, 155)),
            chords=with_pumps(("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "R+r+X", "A+r+X", "r+X")),
            goal="region",
            goal_x=(470, 540),
            goal_y=(115, 190),
            goal_words=((0x09C8, 1, m_cap0 + 5),),
            chunk=3,
            width=220,
            per_cell=26,
            tube=110.0,
            speed_weight=16.0,
            energy_weight=8.0,
            max_damage=95,
            max_frames=240,
            smooth=False,
            **cap_open(_GATE_BLOCKS[3]),
        ),
        label=f"{label}_miss",
    )
    wait_sn_message(session, label=f"{label}_miss_msg")

    st2 = session.state
    play_beam(
        session,
        replace(
            _DC_SILL,
            guide=((st2.samus_x, st2.samus_y), (620, 139), (740, 145), (840, 140), (955, 139)),
            no_damage=False,
            max_damage=115,
            width=260,
            per_cell=26,
            tube=115.0,
            speed_weight=18.0,
            max_frames=260,
            need=(),
            goal_words=(),
            smooth=False,
        ),
        label=f"{label}_sill",
    )

    want_w = 1 if int(session.state.missiles) >= 5 else 2
    fast_select_weapon(session, want_w, label=f"{label}_sel_w")
    for f in range(220):
        st = session.state
        if _in_door(st, ROOM_WAVE):
            st_out = wait_ordinary_room(session, ROOM_WAVE, settle_frames=260, label=label)
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return st_out
        cap_open_now = (read_wram_u16(session.env, _DC_RED_CAP) >> 12) == 0
        if not cap_open_now:
            if st.samus_x > 982:
                hold(session, 1, "LEFT", "B", reason=f"{label}_back")
                continue
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
                continue
            if st.selected_item != want_w:
                fast_select_weapon(session, want_w, label=f"{label}_resel")
                continue
            hold(session, 1, *(("X",) if f % 7 == 0 else ()), reason=f"{label}_shoot_door")
        else:
            if st.selected_item != 0:
                hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
                continue
            hold(session, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Wave red door did not open: {session.state}")


# Canonical Act 3B v2 Shaved Row-Spec Table (59 rows, 0xA7DE -> 0xAF14; deletes 14 rooms vs v1!)
ACT3B_V2_ROW_SPECS: tuple[tuple[str, str, str, str, str, dict[str, str]], ...] = (
    # Phase 3B-1: Ice Beam (0x1006)
    ("sn_rbo_3b_biz_to_ice_gate", "Business Center -> Ice Gate (Act 3B)", "0xA7DE", "0xA815", f"{_ACT3B_MOD}:play_sn_business_to_ice_gate", {"phase": "ice"}),
    ("sn_rbo_3b_ice_gate_to_acid", "Ice Gate -> Ice Acid (Act 3B)", "0xA815", "0xA75D", f"{_ACT3B_MOD}:play_sn_ice_gate_to_acid", {"phase": "ice"}),
    ("sn_rbo_3b_ice_acid_to_snake", "Ice Acid -> Ice Snake (Act 3B)", "0xA75D", "0xA8B9", f"{_ACT3B_MOD}:play_sn_ice_acid_to_snake", {"phase": "ice"}),
    ("sn_rbo_3b_ice_snake_to_ice", "Ice Snake -> Ice Beam Pickup (0x1006)", "0xA8B9", "0xA890", f"{_ACT3B_MOD}:play_sn_ice_snake_to_ice", {"phase": "ice", "item": "ice_beam"}),
    ("sn_rbo_3b_ice_to_snake", "Ice Beam Room -> Ice Snake (Act 3B)", "0xA890", "0xA8B9", f"{_ACT3B_MOD}:play_sn_ice_to_snake", {"phase": "ice"}),
    ("sn_rbo_3b_ice_snake_to_acid", "Ice Snake -> Ice Acid Return (Act 3B)", "0xA8B9", "0xA75D", f"{_ACT3B_MOD}:play_sn_ice_snake_to_acid", {"phase": "ice"}),
    ("sn_rbo_3b_ice_acid_to_gate", "Ice Acid -> Ice Gate Mockball (Act 3B)", "0xA75D", "0xA815", f"{_ACT3B_MOD}:play_sn_ice_acid_to_gate", {"phase": "ice"}),
    ("sn_rbo_3b_ice_gate_to_biz", "Ice Gate -> Business Center (Act 3B)", "0xA815", "0xA7DE", f"{_ACT3B_MOD}:play_sn_ice_gate_to_business", {"phase": "ice"}),
    # Phase 3B-2: Cathedral -> Rising Tide -> Bubble -> Norfair Reserve
    ("sn_rbo_3b_biz_to_cathent", "Business Center -> Cathedral Entrance (Act 3B)", "0xA7DE", "0xA7B3", f"{_ACT3B_MOD}:play_sn_business_ice_lip_to_cathedral", {"phase": "reserve"}),
    ("sn_rbo_3b_cathent_to_cath", "Cathedral Entrance -> Cathedral (Act 3B)", "0xA7B3", "0xA788", f"{_ACT3B_MOD}:play_sn_cathedral_entrance_to_cathedral", {"phase": "reserve"}),
    ("sn_rbo_3b_cath_to_rising", "Cathedral -> Rising Tide (Act 3B)", "0xA788", "0xAFA3", f"{_ACT3B_MOD}:play_sn_cathedral_to_rising_tide", {"phase": "reserve"}),
    ("sn_rbo_3b_rising_to_bubble", "Rising Tide -> Bubble Mountain (Act 3B)", "0xAFA3", "0xACB3", f"{_ACT3B_MOD}:play_sn_rising_tide_to_bubble", {"phase": "reserve"}),
    ("sn_rbo_3b_bubble_to_resm", "Bubble -> Norfair Reserve Missiles (+5M)", "0xACB3", "0xAC83", f"{_ACT3B_MOD}:play_sn_bubble_to_norfair_reserve_miss", {"phase": "reserve"}),
    ("sn_rbo_3b_resm_to_res", "Norfair Reserve Missiles -> Reserve Tank", "0xAC83", "0xAC5A", f"{_ACT3B_MOD}:play_sn_norfair_reserve_miss_to_reserve", {"phase": "reserve", "item": "missile_35"}),
    ("sn_rbo_3b_res_cf_to_resm", "Norfair Reserve (+100R, +5M) -> Reserve Missiles", "0xAC5A", "0xAC83", f"{_ACT3B_MOD}:play_sn_norfair_reserve_pickup_and_cf", {"phase": "reserve", "item": "norfair_reserve"}),
    ("sn_rbo_3b_resm_to_bubble", "Norfair Reserve Missiles -> Bubble (Act 3B)", "0xAC83", "0xACB3", f"{_ACT3B_MOD}:play_sn_norfair_reserve_miss_to_bubble", {"phase": "reserve"}),
    # Phase 3B-3: Wave Beam (0x1007) -> Direct UN Farm dt Full Refill (deletes 8 rooms: Recharge #1 round-trip + Recharge #2!)
    ("sn_rbo_3b_bubble_to_single", "Bubble -> Single Chamber (Act 3B)", "0xACB3", "0xAD5E", f"{_ACT3B_MOD}:play_sn_bubble_top_left_to_single_chamber", {"phase": "wave"}),
    ("sn_rbo_3b_single_to_double", "Single Chamber -> Double Chamber (Act 3B)", "0xAD5E", "0xADAD", f"{_ACT3B_MOD}:play_sn_single_to_double_chamber", {"phase": "wave"}),
    ("sn_rbo_3b_double_to_wave", "Double Chamber (+5M -> 45M) -> Wave Room", "0xADAD", "0xADDE", f"{_ACT3B_MOD}:play_sn_double_to_wave", {"phase": "wave", "item": "missile_45"}),
    ("sn_rbo_3b_wave_to_double", "Wave Beam Pickup (0x1007) -> Double Chamber", "0xADDE", "0xADAD", f"{_ACT3B_MOD}:play_sn_wave_pickup_to_double", {"phase": "wave", "item": "wave_beam"}),
    ("sn_rbo_3b_double_to_single", "Double Chamber -> Single Chamber Return", "0xADAD", "0xAD5E", f"{_ACT3B_MOD}:play_sn_double_to_single_chamber", {"phase": "wave"}),
    ("sn_rbo_3b_single_to_bubble", "Single Chamber -> Bubble Mountain Return", "0xAD5E", "0xACB3", f"{_ACT3B_MOD}:play_sn_single_to_bubble", {"phase": "wave"}),
    ("sn_rbo_3b_bubble_to_unfarm", "Bubble Mountain -> UN Farm (Act 3B)", "0xACB3", "0xAF72", f"{_ACT3B_MOD}:play_sn_bubble_to_un_farm", {"phase": "wave"}),
    ("sn_rbo_3b_unfarm_full_refill", "Direct UN Farm dt Full Refill (v2: R=200, S>=14, PB>=7) -> B139", "0xAF72", "0xB139", f"{_ACT3B_MOD}:play_sn_un_farm_direct_refill_to_shaft_v2", {"phase": "refill"}),
    ("sn_rbo_3b_b139_to_prerech_2", "Green Bubbles Shaft -> Pre-Recharge (2)", "0xB139", "0xAFCE", f"{_ACT3B_MOD}:play_sn_b139_shaft_down_to_prerech", {"phase": "refill"}),
    # Phase 3B-4: Direct Crocomire + E-Tank (v2, deletes 5 rooms!)
    ("sn_rbo_3b_prerech_to_csw_1", "Pre-Recharge -> Crocomire Speedway (1)", "0xAFCE", "0xA923", f"{_ACT3B_MOD}:play_sn_prerech_to_croc_speedway", {"phase": "croc"}),
    ("sn_rbo_3b_csw_to_croc_1", "Crocomire Speedway -> Crocomire (1)", "0xA923", "0xA98D", f"{_ACT3B_MOD}:play_sn_croc_speedway_to_crocomire", {"phase": "croc"}),
    ("sn_rbo_3b_croc_direct_etank", "Crocomire Super Kill + Direct E-Tank (799 FULL!) -> Post-Croc", "0xA98D", "0xAA82", f"{_ACT3B_MOD}:play_sn_crocomire_fight_etank_to_post_croc_v2", {"phase": "croc", "boss": "crocomire", "item": "crocomire_etank"}),
    # Phase 3B-5: Post-Croc PB (20 PB) + Grapple Beam (0x5104, v2 shaved!) -> UN Recharge
    ("sn_rbo_3b_post_to_pb", "Post-Croc -> Post-Croc PB Room (v2)", "0xAA82", "0xAADE", f"{_ACT3B_MOD}:play_sn_post_croc_to_pb_v2", {"phase": "grapple"}),
    ("sn_rbo_3b_pb_to_post", "Post-Croc PB (+5 PB -> 20) -> Post-Croc", "0xAADE", "0xAA82", f"{_ACT3B_MOD}:play_sn_post_croc_pb_to_post_croc", {"phase": "grapple", "item": "post_croc_pb"}),
    ("sn_rbo_3b_post_to_shaft", "Post-Croc dt Heal/S-Refill (v2) -> Post-Croc Shaft", "0xAA82", "0xAB07", f"{_ACT3B_MOD}:play_sn_post_croc_to_shaft_v2", {"phase": "grapple"}),
    ("sn_rbo_3b_shaft_to_dj", "Post-Croc Shaft (v2 fast drop) -> Double Jump", "0xAB07", "0xAB8F", f"{_ACT3B_MOD}:play_sn_post_croc_shaft_to_double_jump_v2", {"phase": "grapple"}),
    ("sn_rbo_3b_dj_to_grapple", "Double Jump (v2) -> Grapple Room", "0xAB8F", "0xAC2B", f"{_ACT3B_MOD}:play_sn_double_jump_to_grapple_v2", {"phase": "grapple"}),
    ("sn_rbo_3b_grapple_to_top", "Grapple Beam Pickup (0x5104) -> Grapple Top", "0xAC2B", "0xAC00", f"{_ACT3B_MOD}:play_sn_grapple_to_grapple_top", {"phase": "grapple", "item": "grapple"}),
    ("sn_rbo_3b_top_to_exit", "Grapple Top -> Grapple Exit", "0xAC00", "0xABD2", f"{_ACT3B_MOD}:play_sn_grapple_top_to_grapple_exit", {"phase": "grapple"}),
    ("sn_rbo_3b_exit_to_jump", "Grapple Exit -> Post-Croc Jump", "0xABD2", "0xAB64", f"{_ACT3B_MOD}:play_sn_grapple_exit_to_post_croc_jump", {"phase": "grapple"}),
    ("sn_rbo_3b_jump_to_shaft", "Post-Croc Jump -> Post-Croc Shaft Top", "0xAB64", "0xAB07", f"{_ACT3B_MOD}:play_sn_post_croc_jump_to_shaft", {"phase": "grapple"}),
    ("sn_rbo_3b_shaft_top_to_post", "Post-Croc Shaft Top -> Post-Croc Bottom", "0xAB07", "0xAA82", f"{_ACT3B_MOD}:play_sn_post_croc_shaft_top_to_post_croc", {"phase": "grapple"}),
    ("sn_rbo_3b_post_bot_to_croc", "Post-Croc Bottom (v2 skip farm) -> Crocomire Return", "0xAA82", "0xA98D", f"{_ACT3B_MOD}:play_sn_post_croc_bottom_to_crocomire_v2", {"phase": "grapple"}),
    ("sn_rbo_3b_croc_to_csw_gr", "Crocomire -> Crocomire Speedway Return", "0xA98D", "0xA923", f"{_ACT3B_MOD}:play_sn_crocomire_to_croc_speedway", {"phase": "grapple"}),
    ("sn_rbo_3b_csw_to_prerech_2", "Crocomire Speedway -> Pre-Recharge (2)", "0xA923", "0xAFCE", f"{_ACT3B_MOD}:play_sn_croc_speedway_east_to_prerech", {"phase": "grapple"}),
    ("sn_rbo_3b_prerech_to_rech_3", "Pre-Recharge -> UN Energy Recharge (3)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "grapple"}),
    ("sn_rbo_3b_rech_to_prerech_3", "UN Energy Recharge -> Pre-Recharge (3)", "0xB026", "0xAFCE", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech", {"phase": "grapple"}),
    # Phase 3B-6: Speed Booster (0x7104!) + Fast-Drain Bubble CF (v2) + Clean dt UN Farm Top-Off (v2) -> UN Recharge
    ("sn_rbo_3b_prerech_up_b139_2", "Pre-Recharge -> Green Bubbles Shaft Up (2)", "0xAFCE", "0xB139", f"{_ACT3B_MOD}:play_sn_prerech_up_to_b139", {"phase": "speed"}),
    ("sn_rbo_3b_b139_up_unfarm_2", "Green Bubbles Shaft -> UN Farm Up (2)", "0xB139", "0xAF72", f"{_ACT3B_MOD}:play_sn_b139_climb_to_un_farm", {"phase": "speed"}),
    ("sn_rbo_3b_unfarm_up_bubble", "UN Farm -> Bubble Mountain Up (v2)", "0xAF72", "0xACB3", f"{_ACT3B_MOD}:play_sn_un_farm_up_to_bubble_v2", {"phase": "speed"}),
    ("sn_rbo_3b_bubble_bot_to_bat", "Bubble Bottom -> Bat Cave (v2)", "0xACB3", "0xB07A", f"{_ACT3B_MOD}:play_sn_bubble_bottom_to_bat_cave_v2", {"phase": "speed"}),
    ("sn_rbo_3b_bat_to_speed_hall", "Bat Cave -> Speed Booster Hall (v2)", "0xB07A", "0xACF0", f"{_ACT3B_MOD}:play_sn_bat_cave_to_speed_hall_v2", {"phase": "speed"}),
    ("sn_rbo_3b_speed_hall_to_speed", "Speed Hall -> Speed Booster Room", "0xACF0", "0xAD1B", f"{_ACT3B_MOD}:play_sn_speed_hall_to_speed", {"phase": "speed"}),
    ("sn_rbo_3b_speed_to_hall", "Speed Booster Pickup (0x7104) -> Speed Hall", "0xAD1B", "0xACF0", f"{_ACT3B_MOD}:play_sn_speed_pickup_to_hall", {"phase": "speed", "item": "speed_booster"}),
    ("sn_rbo_3b_hall_to_bat", "Speed Hall -> Bat Cave Return", "0xACF0", "0xB07A", f"{_ACT3B_MOD}:play_sn_speed_hall_to_bat_cave", {"phase": "speed"}),
    ("sn_rbo_3b_bat_to_bubble", "Bat Cave -> Bubble Mountain Return", "0xB07A", "0xACB3", f"{_ACT3B_MOD}:play_sn_bat_cave_to_bubble", {"phase": "speed"}),
    ("sn_rbo_3b_bubble_cf_to_unfarm", "Bubble Fast-Drain CF (v2: 797/799 + 200 R) -> UN Farm", "0xACB3", "0xAF72", f"{_ACT3B_MOD}:play_sn_bubble_cf_to_un_farm_v2", {"phase": "speed", "cf": "reserve_full"}),
    ("sn_rbo_3b_unfarm_down_topoff", "UN Farm Drop + Clean dt Top-Off (v2: M=45, S=15, PB=19, R=200) -> B139", "0xAF72", "0xB139", f"{_ACT3B_MOD}:play_sn_un_farm_down_and_topoff_to_shaft_v2", {"phase": "ammo_topoff"}),
    ("sn_rbo_3b_b139_to_prerech_3", "Green Bubbles Shaft -> Pre-Recharge (3)", "0xB139", "0xAFCE", f"{_ACT3B_MOD}:play_sn_b139_shaft_down_to_prerech", {"phase": "ammo_topoff"}),
    ("sn_rbo_3b_prerech_to_rech_4", "Pre-Recharge -> UN Energy Recharge (4)", "0xAFCE", "0xB026", f"{_ACT3B_MOD}:play_sn_prerech_to_un_recharge", {"phase": "ammo_topoff"}),
    # Phase 3B-7: Final Zero-Damage Exit -> 0xAF14 Lava Dive
    ("sn_rbo_3b_rech_to_affb_final", "UN Recharge Full Heal -> Pre-Recharge East (Final)", "0xB026", "0xAFFB", f"{_ACT3B_MOD}:play_sn_un_recharge_to_prerech_east", {"phase": "exit"}),
    ("sn_rbo_3b_affb_to_kronic_final", "Pre-Recharge East Grapple -> Kronic Boost (Final)", "0xAFFB", "0xAE74", f"{_ACT3B_MOD}:play_sn_affb_to_kronic", {"phase": "exit"}),
    ("sn_rbo_3b_kronic_to_lava_dive", "Kronic Boost -> Lava Dive Room (Act 3B FINAL EXIT!)", "0xAE74", "0xAF14", f"{_ACT3B_MOD}:play_sn_kronic_to_lava_dive", {"phase": "exit"}),
)
