"""Super Norfair v1.1 HELL Mode RBO opening skills (Crateria & Blue Brinstar).

Accounts for two Super Norfair v1.1 differences vs vanilla KPDR/PRKD:
1. Moonwalk (``$09E4``) is ON by default, so beam/moonfall skills run directly
   instead of vanilla moonwalk-off TAS replays that turn backwards on shoot+back.
2. Continuous ``1.3 E/s`` heat drain across Crateria and Blue Brinstar means
   beam searches allow heat damage (``max_damage`` sized for room duration) and
   the route detours into Blue Brinstar Energy Tank Room (``0x9F64``) right
   after First Missiles to grab Energy Tank #1 (full heal to 199 HP) and Blue
   Brinstar Missile (10M max) before climbing back to Bomb Torizo.
"""

from __future__ import annotations

from super_metroid.ram import MORPH_BALL_MASK, SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import hold, require_room
from super_metroid.routes.rooms.brinstar.morph_loop import (
    _CZ_LOWER_LEFT_CAP,
    _CZ_UPPER_LEFT_CAP,
    _ELEVATOR_WEST_CAP,
    _FIRST_MSL_DOOR,
    _FIRST_MSL_ORB,
    _MORPH_EAST_CAP,
    _MORPH_TUNNEL_BLOCK,
    _ROLL_OUT_GUIDE,
    _TO_EAST_DOOR_GUIDE,
    _TO_MORPH_GUIDE,
    _cz_block,
    play_prkd_cz_return,
    play_prkd_morph_return,
)
from super_metroid.routes.rooms.crateria.climb_descent import (
    play_climb_descent_searched,
    play_climb_return_tas,
    play_climb_to_pit_moonfall,
)
from super_metroid.routes.rooms.crateria.parlor_descent import (
    play_parlor_descent_searched,
    play_parlor_to_climb_moonfall_clean,
)
from super_metroid.routes.rooms.crateria.pit_room import (
    _EAST_DOOR_CAP as _PIT_EAST_DOOR_CAP,
    _FAST_LINE as _PIT_FAST_LINE,
    _UPPER_LINE as _PIT_UPPER_LINE,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_BLUE_BRINSTAR_ELEVATOR,
    ROOM_BLUE_BRINSTAR_ETANK,
    ROOM_CLIMB,
    ROOM_CONSTRUCTION,
    ROOM_FIRST_MISSILE,
    ROOM_FLYWAY,
    ROOM_LANDING_SITE,
    ROOM_MORPH,
    ROOM_PARLOR,
    ROOM_PIT,
    ROOM_TERMINATOR,
)
from super_metroid.routes.rooms.wave.searched import cap_open
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

# Construction Zone (0x9F11) east red door to Blue Brinstar E-Tank Room (0x9F64):
# 16 blocks wide, red cap at col 14, row 6 (top-right door, y ≈ 96..160).
_CZ_EAST_RED_CAP = _cz_block(6, 14)

_PIT_LEAN_CHORDS = ("R+B", "R+B+A", "R+A", "R+B+X", "R+X", "A", "R", "-")
_GAME_CLOCK_FRAMES = 0x09DA


def wait_sn_message(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Dismiss a Super Norfair item message box (fast fanfare; closes on B press)."""
    env = session.env
    picked = session.frame
    clock = read_wram_u16(env, _GAME_CLOCK_FRAMES)
    for tick in range(420):
        if read_wram_u16(env, _GAME_CLOCK_FRAMES) != clock:
            print(f"[{label}] message box dismissed in {session.frame - picked}f", flush=True)
            return session.state
        if tick % 2 == 0:
            hold(session, 1, "B", reason=f"{label}_dismiss")
        else:
            hold(session, 1, reason=f"{label}_wait")
    raise TimeoutError(f"{label}: message box never closed: {session.state}")


def play_sn_parlor_descent(session: ControllerSession) -> SuperMetroidState:
    """R02: Parlor (0x92FD -> 0x96BA) fast Moonwalk-ON spinning moonfall."""
    require_room(session, ROOM_PARLOR, "sn_rbo_parlor_descent")
    try:
        play_parlor_to_climb_moonfall_clean(session)
    except (RuntimeError, TimeoutError):
        play_parlor_descent_searched(session)
    return session.state


def play_sn_climb_descent(session: ControllerSession) -> SuperMetroidState:
    """R03: Climb (0x96BA -> 0x975C) Moonwalk-ON spinning moonfall descent."""
    require_room(session, ROOM_CLIMB, "sn_rbo_climb_descent")
    try:
        play_climb_to_pit_moonfall(session, use_menu_setting=True)
        return session.state
    except (RuntimeError, TimeoutError):
        return play_climb_descent_searched(session)


def play_sn_pit_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """R04: Pit Room (0x975C -> 0x97B5) heat-safe crossing to Blue Brinstar Elevator."""
    label = "sn_rbo_pit_to_elev"
    require_room(session, ROOM_PIT, label)
    st = session.state
    spec = BeamSpec(
        room=ROOM_PIT,
        guide=((st.samus_x, st.samus_y),) + _PIT_UPPER_LINE,
        chords=_PIT_LEAN_CHORDS,
        goal="door",
        goal_x=(740, 768),
        goal_y=(120, 154),
        chunk=4,
        width=96,
        per_cell=12,
        tube=72.0,
        speed_weight=5.0,
        max_frames=340,
        extra_frames=8,
        max_damage=16,
        watch=((_PIT_EAST_DOOR_CAP, 0x1000), (0x0CCE, 1)),
        reward=((_PIT_EAST_DOOR_CAP, 0x1000, 8, 40.0), (_PIT_EAST_DOOR_CAP, 0x1000, 0, 60.0)),
    )
    play_door_leg(session, [spec], ROOM_BLUE_BRINSTAR_ELEVATOR, label=label, keep=3, settle_frames=260)
    return session.state


def play_sn_morph_pickup(session: ControllerSession) -> SuperMetroidState:
    """R06: Morph Ball Room (0x9E9F -> 0x9F11) heat-safe live beam search."""
    label = "sn_rbo_morph"
    require_room(session, ROOM_MORPH, label)
    # Wait for the Blue Brinstar elevator descent to reach the floor, preloading LEFT+B.
    for _ in range(600):
        st = session.state
        if 680 <= st.samus_y < 1000 and st.pose != 0:
            break
        if 675 <= st.samus_y < 1000:
            hold(session, 1, "LEFT", "B", reason=f"{label}_elev_preload")
        else:
            hold(session, 1, reason=f"{label}_elev_ride")
    else:
        raise TimeoutError(f"{label}: elevator never arrived: {session.state}")

    st = session.state
    if not (st.collected_items & MORPH_BALL_MASK):
        play_beam(session, BeamSpec(
            room=ROOM_MORPH,
            guide=((st.samus_x, st.samus_y),) + _TO_MORPH_GUIDE[1:],
            chords=("L+B", "L+B+A", "L+A", "L", "A", "-"),
            goal="item",
            goal_items=MORPH_BALL_MASK,
            goal_x=(1100, 1145),
            goal_y=(635, 675),
            chunk=4,
            width=96,
            per_cell=12,
            tube=72.0,
            max_frames=260,
            extra_frames=4,
            max_damage=16,
        ), label=f"{label}_grab")
        wait_sn_message(session, label=f"{label}_msg")

    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_MORPH,
        guide=((st.samus_x, st.samus_y),) + _ROLL_OUT_GUIDE[1:],
        chords=("D", "R", "R+B", "D+R", "R+X", "R+B+A", "R+A", "U", "A", "-"),
        goal_x=(1340, 1385),
        goal_y=(670, 695),
        goal_grounded=True,
        chunk=2,
        width=120,
        per_cell=16,
        tube=72.0,
        max_frames=220,
        extra_frames=4,
        max_damage=14,
        watch=((_MORPH_TUNNEL_BLOCK, 0x1000), (0x0CCE, 1)),
        reward=((_MORPH_TUNNEL_BLOCK, 0x1000, 0, 80.0),),
    ), label=f"{label}_roll")

    st = session.state
    spec = BeamSpec(
        room=ROOM_MORPH,
        guide=((st.samus_x, st.samus_y),) + tuple(p for p in _TO_EAST_DOOR_GUIDE if p[0] > st.samus_x + 12),
        chords=("R+B", "R+B+A", "R+A", "A", "R", "R+B+X", "R+X", "-"),
        goal="door",
        goal_x=(1990, 2048),
        goal_y=(600, 670),
        chunk=4,
        width=96,
        per_cell=12,
        tube=72.0,
        max_frames=280,
        extra_frames=8,
        max_damage=16,
        watch=((_MORPH_EAST_CAP, 0x1000), (0x0CCE, 1)),
        reward=((_MORPH_EAST_CAP, 0x1000, 8, 60.0), (_MORPH_EAST_CAP, 0x1000, 0, 100.0)),
    )
    play_door_leg(session, [spec], ROOM_CONSTRUCTION, label=f"{label}_to_cz", keep=3, settle_frames=320)
    return session.state


def play_sn_cz_to_first_missile(session: ControllerSession) -> SuperMetroidState:
    """R07: Construction Zone (0x9F11 -> 0xA107) heat-safe live beam search."""
    label = "sn_rbo_cz_out"
    require_room(session, ROOM_CONSTRUCTION, label)
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=((st.samus_x, st.samus_y), (74, 145), (84, 175), (108, 215)),
        chords=("R+B", "R", "L", "D", "D+R", "D+X", "D+R+X", "R+X", "A", "-"),
        goal_x=(60, 145),
        goal_y=(175, 250),
        chunk=4,
        width=110,
        per_cell=14,
        tube=72.0,
        max_frames=120,
        extra_frames=4,
        max_damage=12,
        watch=(_cz_block(10, 4), _cz_block(10, 5), _cz_block(10, 6), _cz_block(8, 6), (0x0CCE, 1)),
        reward=(
            (*_cz_block(10, 4), 0, 50.0),
            (*_cz_block(10, 5), 0, 50.0),
            (*_cz_block(10, 6), 0, 45.0),
            (0x0CCE, 1, 1, 12.0),
        ),
    ), label=f"{label}_drop")

    st = session.state
    spec = BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=((st.samus_x, st.samus_y), (112, 290), (135, 355), (133, 410), (76, 410), (24, 396)),
        chords=("R", "R+B", "L", "L+B", "U", "A", "L+B+A", "D", "D+X", "L+X", "L+B+X", "-"),
        goal="door",
        goal_x=(0, 50),
        goal_y=(360, 416),
        chunk=4,
        width=140,
        per_cell=16,
        tube=80.0,
        max_frames=260,
        extra_frames=8,
        max_damage=16,
        watch=(
            _cz_block(12, 6), _cz_block(12, 7), _cz_block(16, 7), _cz_block(16, 8),
            _CZ_LOWER_LEFT_CAP, (0x0CCE, 1),
        ),
        reward=(
            (*_CZ_LOWER_LEFT_CAP, 8, 80.0),
            (*_CZ_LOWER_LEFT_CAP, 0, 120.0),
            (0x0CCE, 1, 1, 12.0),
        ),
    )
    play_door_leg(session, [spec], ROOM_FIRST_MISSILE, label=f"{label}_door", keep=3, settle_frames=320)
    return session.state


def play_sn_first_missile(session: ControllerSession) -> SuperMetroidState:
    """R08: First Missile Room (0xA107 -> 0x9F11) heat-safe live beam search."""
    label = "sn_rbo_first_msl"
    require_room(session, ROOM_FIRST_MISSILE, label)
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_FIRST_MISSILE,
        guide=((st.samus_x, st.samus_y), (160, 140), (92, 140)),
        chords=("L+B", "L+B+X", "L+B+A", "L", "-"),
        goal="missiles",
        goal_items=st.max_missiles + 5,
        goal_x=(60, 120),
        goal_y=(100, 170),
        chunk=4,
        width=80,
        per_cell=12,
        tube=64.0,
        max_frames=140,
        extra_frames=4,
        max_damage=12,
        watch=(_FIRST_MSL_ORB, (0x0CCE, 1)),
        reward=((*_FIRST_MSL_ORB, 0, 50.0),),
    ), label=f"{label}_grab")
    wait_sn_message(session, label=f"{label}_msg")

    st = session.state
    spec = BeamSpec(
        room=ROOM_FIRST_MISSILE,
        guide=((st.samus_x, st.samus_y), (160, 140), (228, 139)),
        chords=("R+B", "R+B+X", "R+X", "R+B+A", "R", "-"),
        goal="door",
        goal_x=(200, 256),
        goal_y=(110, 165),
        chunk=4,
        width=80,
        per_cell=12,
        tube=64.0,
        max_frames=160,
        extra_frames=6,
        max_damage=12,
        watch=(_FIRST_MSL_DOOR, (0x0CCE, 1)),
        reward=((*_FIRST_MSL_DOOR, 8, 60.0), (*_FIRST_MSL_DOOR, 0, 100.0)),
    )
    play_door_leg(session, [spec], ROOM_CONSTRUCTION, label=f"{label}_exit", keep=3, settle_frames=320)
    return session.state


def play_cz_to_blue_etank(session: ControllerSession) -> SuperMetroidState:
    """R09: Construction Zone (0x9F11 -> 0x9F64) climb shaft + open top-right red door (5M)."""
    label = "sn_rbo_cz_to_etank"
    require_room(session, ROOM_CONSTRUCTION, label)
    st = session.state
    if st.missiles < 5:
        raise RuntimeError(f"{label}: need 5 missiles to open red door, have {st.missiles}")

    # 1. Morph and roll right through the bottom 1-block tunnel (x=39 -> x>=127).
    for _ in range(110):
        st = session.state
        if st.samus_x >= 127:
            break
        if st.samus_y < 406:
            hold(session, 1, "DOWN", reason=f"{label}_morph")
            hold(session, 1, "RIGHT", reason=f"{label}_morph_gap")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll")

    # 2. Climb the Construction Zone shaft to the top floor (y <= 150, x >= 150) using beam.
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=(
            (st.samus_x, st.samus_y), (133, 383), (133, 316), (127, 306),
            (118, 270), (112, 236), (105, 226), (128, 173), (144, 155), (176, 140),
        ),
        chords=(
            "U", "A", "L+A", "R+A", "R+B+A", "U+A", "L", "R", "R+B",
            "A+X", "U+A+X", "R+X", "R+A+X", "L+X", "-",
        ),
        goal_x=(155, 200),
        goal_y=(105, 148),
        goal_grounded=True,
        chunk=3,
        width=110,
        per_cell=14,
        tube=80.0,
        max_frames=320,
        extra_frames=4,
        max_drop=56,
        miss_cost=20.0,
        footing_quota=0.6,
        max_damage=18,
        watch=(
            _cz_block(16, 6), _cz_block(16, 7), _cz_block(16, 8),
            _cz_block(10, 8), _cz_block(10, 9), _cz_block(10, 10),
            (0x0CCE, 1),
        ),
        reward=(
            (*_cz_block(16, 7), 0, 40.0),
            (*_cz_block(16, 8), 0, 35.0),
            (*_cz_block(10, 8), 0, 65.0),
            (*_cz_block(10, 9), 0, 75.0),
            (*_cz_block(10, 10), 0, 75.0),
            (0x0CCE, 1, 1, 10.0),
        ),
    ), label=f"{label}_climb")

    # 3. Step back to firing distance (x <= 198), face right, select Missiles,
    #    fire 5 Missiles with clean cadence, wait for cap open, and walk into 0x9F64.
    while session.state.samus_x > 198:
        hold(session, 1, "LEFT", reason=f"{label}_step_back")
    hold(session, 2, "RIGHT", reason=f"{label}_face_right")
    hold(session, 2, reason=f"{label}_settle_face")
    if session.state.selected_item != 1:
        hold(session, 1, "SELECT", reason=f"{label}_select_msl")
        hold(session, 1, reason=f"{label}_select_msl_rel")
    for shot in range(6):
        if session.state.missiles <= 0:
            break
        hold(session, 2, "X", reason=f"{label}_msl_{shot}")
        hold(session, 16, reason=f"{label}_msl_gap_{shot}")
    # Wait for the red door cap to finish opening, then run right into 0x9F64.
    for _ in range(90):
        st = session.state
        if st.room_id == ROOM_BLUE_BRINSTAR_ETANK:
            break
        cap_type = (read_wram_u16(session.env, _CZ_EAST_RED_CAP[0]) >> 12) & 0xF
        if cap_type == 0:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_enter_door")
        else:
            hold(session, 1, reason=f"{label}_wait_cap")
    # Settle inside 0x9F64.
    for _ in range(320):
        st = session.state
        if st.room_id == ROOM_BLUE_BRINSTAR_ETANK and st.game_state == 8 and not st.door_transition:
            return st
        hold(session, 1, "RIGHT" if st.room_id == ROOM_CONSTRUCTION else "", reason=f"{label}_settle")
    raise TimeoutError(f"{label}: failed to settle in 0x9F64: {session.state}")


def _blue_etank_block(row: int, col: int) -> tuple[int, int]:
    """Level word of a Blue Brinstar E-Tank Room (0x9F64, 48 wide) block."""
    return (0x10002 + 2 * (row * 48 + col), 0x1000)


_BLUE_ETANK_CEIL_BLOCK = _blue_etank_block(34, 28)
_BLUE_ETANK_WEST_CAP = _blue_etank_block(38, 1)


def play_blue_etank_and_missile(session: ControllerSession) -> SuperMetroidState:
    """R10: Blue Brinstar E-Tank Room (0x9F64 -> 0x9F11).

    1. Run right to x≈525, morph through the row 44 tunnel (y=715) under cols 35..38.
    2. Grab the visible Blue Brinstar Missile at (col 46, row 41) -> 10M max.
    3. Jump up col 46 onto Super Norfair's new Energy Recharge Station at (col 43, row 37)
       to refill back to 99/99 HP!
    4. Roll back west through row 44 and exit the west door to Construction Zone (0x9F11).
    """
    label = "sn_rbo_blue_etank"
    require_room(session, ROOM_BLUE_BRINSTAR_ETANK, label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_select_beam")
        hold(session, 1, reason=f"{label}_select_beam_rel")

    # 1. Run right to the wall, morph and roll under cols 35..38 (row 44, y=715) to x>=695.
    while session.state.samus_x < 525:
        hold(session, 1, "RIGHT", "B", reason=f"{label}_run_east")
    for _ in range(130):
        st = session.state
        if st.samus_x >= 695:
            break
        if st.samus_y < 710:
            hold(session, 1, "DOWN", reason=f"{label}_morph_in")
            hold(session, 1, "RIGHT", reason=f"{label}_morph_in_gap")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll_in")
    for _ in range(14):
        if session.state.samus_y <= 702:
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph_in")
        hold(session, 1, reason=f"{label}_unmorph_in_gap")

    # 2. Collect visible Missile pack at (col 46, row 41) -> (744, 664), avoiding Sidehopper.
    target_max_m = session.state.max_missiles + 5
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_BLUE_BRINSTAR_ETANK,
        guide=((st.samus_x, st.samus_y), (712, 664), (744, 664)),
        chords=("R+B", "R+B+A", "R+A", "L+A", "A", "R", "L", "R+X", "-"),
        goal="missiles",
        goal_items=target_max_m,
        goal_x=(720, 760),
        goal_y=(635, 685),
        chunk=3,
        width=96,
        per_cell=14,
        tube=80.0,
        max_frames=160,
        extra_frames=4,
        max_damage=16,
    ), label=f"{label}_missile")
    wait_sn_message(session, label=f"{label}_missile_msg")

    # 3. Jump up col 46 (x≈744) onto the Energy Recharge platform (row 39 y=624 ->
    #    Samus center x≈722, y≈603 right beside the station at col 43, row 37) and refill!
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_BLUE_BRINSTAR_ETANK,
        guide=((st.samus_x, st.samus_y), (744, 608), (722, 603)),
        chords=("L+A", "L+B+A", "R+A", "A", "L", "R", "L+B", "-"),
        goal_x=(710, 734),
        goal_y=(596, 608),
        goal_grounded=True,
        chunk=2,
        width=110,
        per_cell=14,
        tube=80.0,
        max_frames=160,
        extra_frames=4,
        max_damage=16,
        max_drop=80,
        miss_cost=12.0,
        footing_quota=0.4,
    ), label=f"{label}_to_recharge")
    # Walk left into the Energy Recharge Station trigger until input locks ($0A42 != 0xE695),
    # then tap B (30 Hz-safe period 5) to confirm & dismiss message box 21 until E==max & unlocked.
    docked = False
    for _ in range(35):
        hold(session, 1, "LEFT", reason=f"{label}_seat_recharge")
        if read_wram_u16(session.env, 0x0A42) != 0xE695:
            docked = True
            break
    if not docked:
        raise RuntimeError(f"{label}: Energy Recharge Station did not dock at {session.state}")
    for tick in range(360):
        st = session.state
        if st.health >= st.max_health and read_wram_u16(session.env, 0x0A42) == 0xE695:
            break
        if tick % 5 in (0, 1):
            hold(session, 1, "B", reason=f"{label}_recharge_confirm")
        else:
            hold(session, 1, reason=f"{label}_recharging")
    else:
        raise RuntimeError(f"{label}: Energy Recharge Station did not finish at {session.state}")

    # 4. Drop back down col 46 to row 44 (y=715), morph left under cols 35..38, and exit west!
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_BLUE_BRINSTAR_ETANK,
        guide=((st.samus_x, st.samus_y), (744, 603), (744, 699), (680, 699)),
        chords=("R+B", "R", "L+B", "L", "R+A", "L+A", "A", "-"),
        goal_x=(655, 725),
        goal_y=(690, 706),
        goal_grounded=True,
        chunk=3,
        width=96,
        per_cell=12,
        tube=80.0,
        max_frames=160,
        extra_frames=4,
        max_damage=24,
    ), label=f"{label}_drop_back")
    for _ in range(130):
        st = session.state
        if st.samus_x <= 540:
            break
        if st.samus_y < 710:
            hold(session, 1, "DOWN", reason=f"{label}_morph_out")
            hold(session, 1, "LEFT", reason=f"{label}_morph_out_gap")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_roll_out")
    for _ in range(14):
        if session.state.samus_y <= 702:
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph_out")
        hold(session, 1, reason=f"{label}_unmorph_out_gap")

    st = session.state
    spec = BeamSpec(
        room=ROOM_BLUE_BRINSTAR_ETANK,
        guide=((st.samus_x, st.samus_y), (360, 699), (160, 699), (80, 699), (52, 651), (22, 651)),
        chords=("L+B", "L+B+A", "L+A", "L", "L+X", "L+B+X", "A", "-"),
        goal="door",
        goal_x=(0, 52),
        goal_y=(605, 665),
        chunk=3,
        width=110,
        per_cell=14,
        tube=88.0,
        max_frames=280,
        extra_frames=8,
        max_damage=24,
        watch=(_BLUE_ETANK_WEST_CAP, (0x0CCE, 1)),
        reward=((*_BLUE_ETANK_WEST_CAP, 8, 80.0), (*_BLUE_ETANK_WEST_CAP, 0, 140.0)),
    )
    play_door_leg(session, [spec], ROOM_CONSTRUCTION, label=f"{label}_exit", keep=3, settle_frames=320)
    return session.state


def play_sn_cz_return(session: ControllerSession) -> SuperMetroidState:
    """R11: Construction Zone top crossing from Blue E-Tank (0x9F64) west to Morph (0x9E9F)."""
    label = "sn_rbo_cz_return"
    require_room(session, ROOM_CONSTRUCTION, label)
    st = session.state
    if st.samus_y > 200:
        return play_prkd_cz_return(session)
    spec = BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=((st.samus_x, st.samus_y), (160, 139), (96, 139), (22, 139)),
        chords=("L+B", "L+B+A", "L+A", "L+X", "L+B+X", "L", "A", "-"),
        goal="door",
        goal_x=(0, 50),
        goal_y=(96, 160),
        chunk=3,
        width=96,
        per_cell=14,
        tube=64.0,
        max_frames=160,
        extra_frames=6,
        max_damage=12,
        watch=(_CZ_UPPER_LEFT_CAP, (0x0CCE, 1)),
        reward=((*_CZ_UPPER_LEFT_CAP, 8, 80.0), (*_CZ_UPPER_LEFT_CAP, 0, 140.0)),
    )
    play_door_leg(session, [spec], ROOM_MORPH, label=label, keep=3, settle_frames=320)
    return session.state


def play_sn_morph_return(session: ControllerSession) -> SuperMetroidState:
    """R12: Morph Ball Room return to Blue Brinstar Elevator (0x9E9F -> 0x97B5)."""
    label = "sn_rbo_morph_ret"
    require_room(session, ROOM_MORPH, label)
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_MORPH,
        guide=(
            (st.samus_x, st.samus_y), (1950, 652), (1850, 700), (1680, 700),
            (1492, 700), (1440, 684), (1408, 684),
        ),
        chords=("L+B", "L+B+A", "L+A", "A", "L", "-"),
        goal_x=(1396, 1420),
        goal_y=(680, 688),
        goal_grounded=True,
        chunk=3,
        width=110,
        per_cell=14,
        tube=72.0,
        max_frames=220,
        extra_frames=4,
        max_damage=16,
    ), label=f"{label}_to_elev")
    for _ in range(700):
        st = session.state
        if st.room_id == ROOM_BLUE_BRINSTAR_ELEVATOR:
            if st.game_state == 8 and not st.door_transition:
                return st
            hold(session, 1, reason=f"{label}_elev_settle")
        elif st.room_id != ROOM_MORPH:
            break
        elif st.pose == 0 or st.game_state in (9, 11) or st.samus_y < 670:
            hold(session, 1, reason=f"{label}_elev_ride")
        elif read_wram_u16(session.env, 0x0E16) == 1 and not (st.velocity_x or st.momentum_x):
            hold(session, 1, "UP", reason=f"{label}_elev_board")
        elif st.samus_x > 1412:
            hold(session, 1, "LEFT", reason=f"{label}_elev_center")
        elif st.samus_x < 1404:
            hold(session, 1, "RIGHT", reason=f"{label}_elev_center")
        else:
            hold(session, 1, "L", reason=f"{label}_elev_brake")
    raise TimeoutError(f"{label}: missed the Blue Brinstar elevator: {session.state}")


def play_sn_elevator_to_pit(session: ControllerSession) -> SuperMetroidState:
    """R13: Blue Brinstar Elevator (0x97B5 -> 0x975C) ride up and dash west into Pit."""
    label = "sn_rbo_elev_to_pit"
    require_room(session, ROOM_BLUE_BRINSTAR_ELEVATOR, label)
    for _ in range(420):
        st = session.state
        if st.game_state == 8 and not st.door_transition and st.samus_y <= 140:
            break
        hold(session, 1, reason=f"{label}_ride")
    else:
        raise TimeoutError(f"{label}: elevator never reached the top: {session.state}")
    # Dash west across the flat elevator room, firing beam to open the west blue door cap.
    for tick in range(180):
        st = session.state
        if st.room_id == ROOM_PIT:
            break
        if tick % 8 in (0, 1):
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_dash_west")
    for _ in range(320):
        st = session.state
        if st.room_id == ROOM_PIT and st.game_state == 8 and not st.door_transition:
            return st
        hold(session, 1, reason=f"{label}_settle")
    raise TimeoutError(f"{label}: failed to settle in Pit Room: {session.state}")


def play_sn_pit_return(session: ControllerSession) -> SuperMetroidState:
    """R14: Pit Room return (0x975C -> 0x96BA) beam-only grey-door clear keeping M>=5."""
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.skills.beam import ClearSpec, clear_room

    require_room(session, ROOM_PIT, "sn_rbo_pit_return")
    if session.state.selected_item:
        hold(session, 1, "Y", reason="sn_pit_clear_select_beam")
    min_missiles = min(int(session.state.missiles), 5)
    spec = ClearSpec(
        room=ROOM_PIT,
        targets=(0xF653, 0xF353),
        exit_x=24,
        key_shots=True,
        exit_reach=64,
        reach=120,
        chunk=4,
        width=220,
        max_frames=540,
        reserve=(min_missiles, 0, 0),
        keep=(min_missiles, 0, 0),
        min_energy=40,
        holds=("L+B+X", "L+B+A", "L+B+A+X", "L+B+l", "L+B+l+X", "L+B+r", "R+B+A"),
    )
    clear_room(session, spec, label="sn_rbo_pit_clear")
    return wait_ordinary_room(session, ROOM_CLIMB, settle_frames=220, label="sn_rbo_pit_clear")


def play_sn_climb_return(session: ControllerSession) -> SuperMetroidState:
    """R15: Climb ascent back to Parlor (0x96BA -> 0x92FD) via Sniq 3653M TAS-follow."""
    require_room(session, ROOM_CLIMB, "sn_rbo_climb_return")
    return play_climb_return_tas(session)


def _parlor_block(row: int, col: int) -> tuple[int, int]:
    """Level word of a Parlor (0x92FD, 80 wide) block."""
    return (0x10002 + 2 * (row * 80 + col), 0x1000)


_PARLOR_EAST_TOP_CAP = _parlor_block(6, 78)
_PARLOR_FLYWAY_CAP = _parlor_block(38, 62)


def play_sn_parlor_to_landing(session: ControllerSession) -> SuperMetroidState:
    """R16: Parlor climb from Climb hatch -> top-right door to Landing Site (0x92FD -> 0x91F8)."""
    from super_metroid.routes.rooms.crateria.parlor_descent import _RETURN_UP

    label = "sn_rbo_parlor_to_landing"
    require_room(session, ROOM_PARLOR, label)
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y),) + _RETURN_UP[1:],
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U", "X", "L+X", "R+X"),
        goal_x=(470, 600),
        goal_y=(80, 200),
        chunk=3,
        width=140,
        per_cell=16,
        tube=80.0,
        max_frames=700,
        extra_frames=4,
        max_damage=24,
        max_drop=80,
        miss_cost=14.0,
        footing_quota=0.45,
    ), label=f"{label}_up")

    st = session.state
    spec_east = BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y), (660, 175), (860, 100), (1050, 145), (1180, 145), (1256, 139)),
        chords=("R+B", "R+B+A", "R+A", "R+B+X", "R+X", "A", "R", "-"),
        goal="door",
        goal_x=(1210, 1280),
        goal_y=(100, 168),
        chunk=3,
        width=120,
        per_cell=16,
        tube=80.0,
        max_frames=260,
        extra_frames=8,
        max_damage=18,
        watch=(_PARLOR_EAST_TOP_CAP, (0x0CCE, 1)),
        reward=((*_PARLOR_EAST_TOP_CAP, 8, 80.0), (*_PARLOR_EAST_TOP_CAP, 0, 140.0)),
    )
    play_door_leg(session, [spec_east], ROOM_LANDING_SITE, label=f"{label}_door", keep=3, settle_frames=320)
    return session.state


def play_sn_landing_gunship_refill(session: ControllerSession) -> SuperMetroidState:
    """R17: Landing Site Gunship pit-stop (99/99 HP + 10/10 M) and return to Parlor (0x91F8 -> 0x92FD)."""
    from super_metroid.routes.kpdr.early_spine import (
        HorizontalDoorExitConfig,
        dash_exit_horizontal,
    )

    label = "sn_rbo_gunship_refill"
    require_room(session, ROOM_LANDING_SITE, label)
    st = session.state
    # 1. Dash east across Landing Site and hop onto the Gunship hatch (x ≈ 1152, y ≈ 1088).
    play_beam(session, BeamSpec(
        room=ROOM_LANDING_SITE,
        guide=(
            (st.samus_x, st.samus_y), (180, 1210), (450, 1220), (720, 1220),
            (920, 1185), (1040, 1135), (1152, 1088),
        ),
        chords=("R+B", "R+B+A", "R+A", "A", "R", "L", "-"),
        goal_x=(1140, 1164),
        goal_y=(1080, 1094),
        goal_grounded=True,
        chunk=3,
        width=120,
        per_cell=14,
        tube=96.0,
        max_frames=360,
        extra_frames=4,
        max_damage=18,
    ), label=f"{label}_to_ship")

    # 2. Center over the Gunship hatch and press DOWN to refill Energy + Missiles.
    docked = False
    for _ in range(45):
        st = session.state
        if read_wram_u16(session.env, 0x0A42) != 0xE695:
            docked = True
            break
        if st.samus_x > 1156:
            hold(session, 1, "LEFT", reason=f"{label}_center_l")
        elif st.samus_x < 1148:
            hold(session, 1, "RIGHT", reason=f"{label}_center_r")
        else:
            hold(session, 1, "DOWN", reason=f"{label}_dock")
    if not docked:
        raise RuntimeError(f"{label}: Gunship refill did not dock at {session.state}")

    # Wait for Samus to lower into the ship (y >= 1136), decline Save (RIGHT -> A),
    # wait for full Energy+Missile refill, then dismiss the Recharge Complete box (B)
    # until Samus lifts out ($0A42 == 0xE695).
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_lower")
    hold(session, 20, reason=f"{label}_prompt_wait")
    hold(session, 2, "RIGHT", reason=f"{label}_save_no")
    hold(session, 8, reason=f"{label}_save_no_settle")
    hold(session, 2, "A", reason=f"{label}_save_confirm_no")

    refilled = False
    for tick in range(520):
        st = session.state
        if st.health >= st.max_health and st.missiles >= st.max_missiles:
            refilled = True
        if refilled and read_wram_u16(session.env, 0x0A42) == 0xE695:
            break
        if refilled and tick % 8 in (0, 1):
            hold(session, 1, "B", reason=f"{label}_dismiss_complete")
        else:
            hold(session, 1, reason=f"{label}_refilling")
    else:
        raise RuntimeError(f"{label}: Gunship refill did not finish: {session.state}")

    # 3. Dash west straight back into Parlor (0x92FD).
    cfg = HorizontalDoorExitConfig(
        direction="LEFT",
        shoot_x_range=(20, 215),
        shoot_y_range=(1135, 1220),
        shoot_aim="R",
        shoot_every=0,
        arm_pump=False,
        carry_momentum=True,
        wait_cutscene_pose0=False,
        preload_cutscene_input=False,
        timeout=600,
        allowed_rooms=(ROOM_LANDING_SITE, ROOM_PARLOR),
    )
    return dash_exit_horizontal(session, ROOM_PARLOR, cfg, label=f"{label}_to_parlor")


def play_sn_parlor_to_flyway(session: ControllerSession) -> SuperMetroidState:
    """R18: Parlor east door (from Landing Site) -> over arch -> right chute to Flyway (0x92FD -> 0x9879)."""
    from super_metroid.routes.rooms.crateria.parlor_descent import _RETURN_DOWN

    label = "sn_rbo_parlor_to_flyway"
    require_room(session, ROOM_PARLOR, label)
    st = session.state
    if st.samus_x > 800 and st.samus_y < 180:
        # Leg 1: Dash west over the upper rock mound to the tunnel mouth at (720, 188).
        play_beam(session, BeamSpec(
            room=ROOM_PARLOR,
            guide=((st.samus_x, st.samus_y), (1100, 145), (920, 96), (760, 165), (720, 188)),
            chords=("L+B", "L+B+A", "L+A", "L", "A", "-"),
            goal_x=(690, 745),
            goal_y=(170, 200),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=14,
            tube=80.0,
            max_frames=220,
            extra_frames=4,
            max_damage=16,
        ), label=f"{label}_over_arch")
    # Leg 2: Morph at the tunnel mouth (x≈720, y=171) and roll right into the col-52 chute (x>=836, y>=205).
    for _ in range(90):
        st = session.state
        if st.samus_y >= 205:
            break
        if st.samus_y < 180:
            hold(session, 1, "DOWN", reason=f"{label}_morph")
            hold(session, 1, "RIGHT", reason=f"{label}_morph_gap")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll_chute")
    # Unmorph while falling so Samus can shoot the Flyway blue door cap.
    hold(session, 2, "UP", reason=f"{label}_unmorph")

    st = session.state
    spec = BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y),) + _RETURN_DOWN[5:],
        chords=("-", "L", "R", "R+B", "L+B", "R+A", "L+A", "R+A+B", "U", "X", "R+X", "R+B+X", "D+X"),
        goal="door",
        goal_x=(960, 1040),
        goal_y=(600, 690),
        chunk=3,
        width=140,
        per_cell=16,
        tube=80.0,
        max_frames=300,
        extra_frames=8,
        max_damage=20,
        watch=(_PARLOR_FLYWAY_CAP, (0x0CCE, 1)),
        reward=((*_PARLOR_FLYWAY_CAP, 8, 80.0), (*_PARLOR_FLYWAY_CAP, 0, 140.0)),
    )
    play_door_leg(session, [spec], ROOM_FLYWAY, label=f"{label}_drop", keep=3, settle_frames=320)
    return session.state


def play_sn_bomb_torizo(session: ControllerSession) -> SuperMetroidState:
    """R20: Bomb Torizo Room (0x9804 -> 0x9879) with Super Norfair fast Bomb box dismissal."""
    from super_metroid.combat.bomb_torizo import (
        play_bomb_torizo_pickup,
        play_bomb_torizo_room,
    )
    from super_metroid.ram import BOMBS_MASK
    from super_metroid.routes.rooms.room_ids import ROOM_BOMB_TORIZO

    require_room(session, ROOM_BOMB_TORIZO, "sn_rbo_bomb_torizo")
    if not (session.state.collected_items & BOMBS_MASK):
        play_bomb_torizo_pickup(session)
        wait_sn_message(session, label="sn_rbo_bombs_msg")
    return play_bomb_torizo_room(session)


def play_sn_parlor_alcatraz(session: ControllerSession) -> SuperMetroidState:
    """R22: Post-Bombs Parlor Alcatraz exit to Terminator (0x92FD -> 0x990D), heat-safe."""
    from super_metroid.routes.rooms.crateria.alcatraz_escape import (
        ROLLOUT_MAX_X,
        ROLLOUT_MAX_Y,
        _BOMB_WATCH,
        _CHIMNEY_CHORDS,
        _CHIMNEY_GUIDE,
        _CORRIDOR_CHORDS,
        _CORRIDOR_GUIDE,
        _HOLE_CHORDS,
        _HOLE_GUIDE,
        _dash_to_terminator,
        _unmorph_in_place,
    )
    from super_metroid.routes.rooms.wave.searched import block_addr

    label = "sn_rbo_alcatraz"
    require_room(session, ROOM_PARLOR, label)
    st = session.state
    # 1. Climb the Alcatraz chimney to the upper lip.
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y),) + _CHIMNEY_GUIDE[1:],
        chords=_CHIMNEY_CHORDS,
        goal_x=(780, 880),
        goal_y=(100, 300),
        chunk=3,
        width=180,
        per_cell=18,
        tube=80.0,
        max_frames=480,
        extra_frames=4,
        max_damage=24,
        max_drop=80,
        miss_cost=14.0,
        footing_quota=0.45,
    ), label=f"{label}_chute")
    # 2. Morph into the top hole.
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y),) + _HOLE_GUIDE[1:],
        chords=_HOLE_CHORDS,
        goal_x=(600, ROLLOUT_MAX_X),
        goal_y=(100, ROLLOUT_MAX_Y),
        chunk=2,
        width=120,
        per_cell=18,
        tube=64.0,
        max_frames=140,
        extra_frames=4,
        max_damage=16,
    ), label=f"{label}_hole")
    # 3. Cross top corridor and bomb through the west bomb wall.
    wall_block = block_addr(240, 144, 80)
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y),) + tuple(p for p in _CORRIDOR_GUIDE if p[0] < st.samus_x - 8),
        chords=_CORRIDOR_CHORDS,
        goal_x=(0, 180),
        goal_y=(80, 200),
        chunk=3,
        width=240,
        per_cell=48,
        tube=72.0,
        max_frames=420,
        extra_frames=6,
        max_damage=24,
        watch=_BOMB_WATCH + ((wall_block, 0x1000),),
        reward=((wall_block, 0x1000, 0, 160.0),),
    ), label=f"{label}_wall")
    _unmorph_in_place(session)
    return _dash_to_terminator(session, label)


def play_sn_terminator_etank(session: ControllerSession) -> SuperMetroidState:
    """R23: Terminator Room (0x990D -> 0x99BD) E-Tank pickup (+100 HP full heal) + west exit."""
    from super_metroid.routes.rooms.room_ids import ROOM_GREEN_PIRATES
    from super_metroid.routes.rooms.wave.searched import block_addr

    label = "sn_rbo_terminator"
    require_room(session, ROOM_TERMINATOR, label)
    st = session.state
    target_max_e = st.max_health + 100
    # 1. Cross Terminator Room from east door (1496, 139) down to the Energy Tank at (132, 667).
    play_beam(session, BeamSpec(
        room=ROOM_TERMINATOR,
        guide=(
            (st.samus_x, st.samus_y), (1352, 171), (1208, 222), (1069, 292),
            (929, 362), (793, 429), (651, 494), (510, 571), (367, 635),
            (224, 699), (132, 667),
        ),
        chords=("L+B", "L+B+A", "L+A", "L+B+X", "L+X", "L", "A", "D", "-"),
        goal="energy",
        goal_items=target_max_e,
        goal_x=(100, 180),
        goal_y=(620, 690),
        chunk=3,
        width=120,
        per_cell=14,
        tube=96.0,
        max_frames=460,
        extra_frames=4,
        max_damage=28,
    ), label=f"{label}_etank")
    wait_sn_message(session, label=f"{label}_msg")

    # 2. Morph under the low west slope and exit into Green Pirates Shaft (0x99BD).
    west_cap = (block_addr(16, 608, 96), 0x1000)
    st = session.state
    spec = BeamSpec(
        room=ROOM_TERMINATOR,
        guide=((st.samus_x, st.samus_y), (96, 667), (80, 675), (60, 665), (20, 665)),
        chords=("L", "L+B", "L+X", "L+B+X", "L+A", "A", "D", "D+L", "D+A", "U", "-"),
        goal="door",
        goal_x=(0, 42),
        goal_y=(630, 695),
        chunk=2,
        width=160,
        per_cell=20,
        tube=64.0,
        max_frames=140,
        extra_frames=6,
        max_damage=16,
        watch=(west_cap, (0x0CCE, 1)),
        reward=((*west_cap, 8, 80.0), (*west_cap, 0, 140.0)),
    )
    play_door_leg(session, [spec], ROOM_GREEN_PIRATES, label=f"{label}_exit", keep=3, settle_frames=320)
    return session.state


def play_sn_green_pirates(session: ControllerSession) -> SuperMetroidState:
    """R24: Green Pirates Shaft (0x99BD -> 0x9969) firing 1 spare Missile on Pirate 0 (+20 HP)."""
    from super_metroid.routes.controller_common import beam_door_exit, wait_ordinary_room
    from super_metroid.routes.rooms.room_ids import ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS
    from super_metroid.routes.rooms.tourian.entry import (
        green_pirates_fast_target_x,
        green_pirates_run_buttons,
    )

    label = "sn_rbo_green_pirates"
    require_room(session, ROOM_GREEN_PIRATES, label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    used_msl = False
    for f in range(760):
        st = session.state
        if st.room_id == ROOM_LOWER_MUSHROOMS or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LOWER_MUSHROOMS, settle_frames=320, label=label)
        if st.samus_y >= 1668 and st.vertical_direction == 0 and st.samus_x <= 72:
            return beam_door_exit(
                session,
                ROOM_LOWER_MUSHROOMS,
                "LEFT",
                label=label,
                shoot_y=(1632, 1690),
                allowed_rooms=(ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS),
            )
        ram = session.env.get_ram()
        p0_hp = int(ram[0x0F78 + 0x14]) | (int(ram[0x0F78 + 0x15]) << 8)
        if 1235 <= st.samus_y <= 1250 and not used_msl and p0_hp > 0 and st.missiles > 5:
            if st.selected_item != 1:
                hold(session, 1, "RIGHT", "SELECT", reason=f"{label}_sel_m")
                continue
            hold(session, 2, "RIGHT", "X", reason=f"{label}_kill_p0")
            used_msl = True
            hold(session, 1, "RIGHT", "Y", reason=f"{label}_cancel_m")
            continue
        tx = 20 if st.samus_y >= 1600 else green_pirates_fast_target_x(st.samus_y)
        btns = list(green_pirates_run_buttons(st, tx))
        if st.samus_y >= 1650 and st.samus_x <= 150 and st.facing_left and f % 8 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_desc")
    raise TimeoutError(f"{label}: descent timed out at {session.state}")


# ---------------------------------------------------------------------------
# v2 Speed-Shave Skills (additive only — zero changes to v1 functions above)
# ---------------------------------------------------------------------------


def play_sn_landing_to_gauntlet_ibj_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R25: Landing Site (from Parlor at ~165/199 HP, NO Gunship!) -> 404f cliff wall-jump -> double midair bomb -> Gauntlet Entrance (0x92B3)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.rooms.gauntlet.geometry import is_morph_pose
    from super_metroid.routes.rooms.gauntlet.landing_to_gauntlet import (
        _enter_gauntlet_door,
        bomb_gauntlet_wall,
    )

    label = "sn_rbo_landing_to_gauntlet_ibj_v2"
    require_room(session, ROOM_LANDING_SITE, label)

    # 1. Dash straight right to cliff foot (x >= 690, ~140f, ZERO Gunship detour!).
    for _ in range(220):
        if int(session.state.samus_x) >= 690 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_cliff")

    # 2. Fast single-wall-jump straight up the cliff to just above Obstacle A (y~540..580).
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_LANDING_SITE,
        guide=(
            (st.samus_x, st.samus_y), (680, 1080), (680, 960), (665, 840),
            (640, 720), (632, 560),
        ),
        chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
        goal="region",
        goal_x=(620, 644),
        goal_y=(535, 580),
        goal_grounded=False,
        chunk=3,
        width=240,
        per_cell=24,
        tube=140.0,
        max_drop=96,
        miss_cost=25.0,
        footing_quota=0.2,
        speed_weight=10.0,
        energy_weight=10.0,
        max_damage=24,
        max_frames=500,
        jobs=4,
    ), label=f"{label}_cliff_wj")

    # 3. Break spin (pure X), morph mid-air (pure DOWN), hug wall & drop TWO spaced bombs:
    #    b1 at y~598 (blows r37..38) + 15f cooldown -> b2 at y~640 (blows r39..40) => 64px-tall doorway!
    from super_metroid.ram import read_wram_u16

    hold(session, 2, "X", reason=f"{label}_break_spin")
    for _ in range(6):
        if is_morph_pose(int(session.state.pose)):
            break
        hold(session, 2, "DOWN", reason=f"{label}_mid_morph")
        if is_morph_pose(int(session.state.pose)):
            break
        hold(session, 2, reason=f"{label}_mid_morph_rel")
    for _ in range(30):
        if int(session.state.samus_y) >= 596:
            break
        hold(session, 1, "LEFT", reason=f"{label}_fall_to_b1")
    hold(session, 2, "LEFT", "X", reason=f"{label}_mid_bomb1")
    b1_xy = (int(session.state.samus_x), int(session.state.samus_y))
    bc1 = read_wram_u16(session.env, 0x0CD2)
    for _ in range(15):
        hold(session, 1, "LEFT", reason=f"{label}_cd_b2")
    hold(session, 2, "LEFT", "X", reason=f"{label}_mid_bomb2")
    b2_xy = (int(session.state.samus_x), int(session.state.samus_y))
    bc2 = read_wram_u16(session.env, 0x0CD2)
    print(
        f"[{label}] b1={b1_xy}(cnt={bc1}) b2={b2_xy}(cnt={bc2}) "
        f"pose=0x{int(session.state.pose):02X} E={session.state.health}",
        flush=True,
    )
    # Unmorph mid-air (pure UP) so we can wall-jump right into the blown 4-tile-tall alcove!
    for _ in range(5):
        if not is_morph_pose(int(session.state.pose)):
            break
        hold(session, 2, "UP", reason=f"{label}_mid_unmorph")
        if not is_morph_pose(int(session.state.pose)):
            break
        hold(session, 2, reason=f"{label}_mid_unmorph_rel")

    # 4. Hop right into the newly opened 4-tile alcove (r37..40 c37..38, x~590..621, y~600..658) as bombs detonate!
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_LANDING_SITE,
        guide=((st.samus_x, st.samus_y), (640, 720), (632, 645), (605, 640)),
        chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "D"),
        goal="region",
        goal_x=(580, 621),
        goal_y=(592, 658),
        goal_grounded=True,
        chunk=3,
        width=240,
        per_cell=24,
        tube=200.0,
        max_drop=260,
        miss_cost=25.0,
        footing_quota=0.2,
        speed_weight=10.0,
        energy_weight=10.0,
        max_damage=24,
        max_frames=240,
        jobs=4,
    ), label=f"{label}_enter_alcove")

    # 5. Bomb through Obstacle A (regular Bombs!) and enter Gauntlet Entrance (0x92B3).
    bomb_gauntlet_wall(session)
    _enter_gauntlet_door(session)
    return session.state


def _ibj_bomb_wall_left_v2(
    session: ControllerSession,
    check_row: int,
    check_col: int,
    hug_x: int,
    *,
    target_y: int,
    label: str,
) -> None:
    """Clear a raised regular-bomb wall (0xF) to the left via fast vertical-jump + mid-air morph bomb (~80f!)."""
    from super_metroid.routes.controller_common import read_room_tile_type
    from super_metroid.routes.rooms.gauntlet.geometry import is_morph_pose
    from super_metroid.routes.super_norfair_rbo.norfair import _stand_if_low

    env = session.env
    for attempt in range(4):
        if read_room_tile_type(env, check_row, check_col) == 0:
            break
        _stand_if_low(session, label=f"{label}_stand_{attempt}")
        # Walk up against the wall on the left.
        for _ in range(35):
            if int(session.state.samus_x) <= hug_x + 4 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", reason=f"{label}_hug_{attempt}")
        # Vertical jump (pure A — non-spinning!) straight up to target_y.
        for _ in range(28):
            if int(session.state.samus_y) <= target_y - 6:
                break
            hold(session, 1, "A", reason=f"{label}_jump_{attempt}")
        # Pure DOWN mid-air morph (4-6f), then hug LEFT and drop floating bomb right on the wall!
        for _ in range(6):
            if is_morph_pose(int(session.state.pose)):
                break
            hold(session, 2, "DOWN", reason=f"{label}_mm_{attempt}")
            if is_morph_pose(int(session.state.pose)):
                break
            hold(session, 2, reason=f"{label}_mmr_{attempt}")
        for _ in range(6):
            if int(session.state.samus_x) <= hug_x:
                break
            hold(session, 1, "LEFT", reason=f"{label}_mhug_{attempt}")
        hold(session, 2, "LEFT", "X", reason=f"{label}_bomb_{attempt}")
        # Wait up to 62f for explosion to blow the wall open.
        for _ in range(62):
            if read_room_tile_type(env, check_row, check_col) == 0:
                break
            hold(session, 1, "LEFT", reason=f"{label}_wait_{attempt}")
    if read_room_tile_type(env, check_row, check_col) != 0:
        raise RuntimeError(
            f"{label}: bomb wall ({check_row},{check_col}) did not clear at {session.state}"
        )


def play_sn_gauntlet_entrance_bombs_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R24: Gauntlet Entrance (0x92B3 -> 0x965B) with regular Bombs only (0 PBs, no Hi-Jump!)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, read_room_tile_type
    from super_metroid.routes.skills.beam import with_pumps
    from super_metroid.routes.super_norfair_rbo.norfair import (
        ROOM_GAUNTLET_ENTRANCE,
        ROOM_GAUNTLET_ETANK,
        _bomb_wall_left,
        _stand_if_low,
        _tile_addr,
    )

    label = "sn_rbo_gauntlet_ent_bombs_v2"
    require_room(session, ROOM_GAUNTLET_ENTRANCE, label)
    ensure_beam_ready(session, label=label)
    gap_chords = (
        "-", "L", "R", "L+B", "L+A", "L+B+A", "A",
        "L+X", "L+B+X", "U", "U+L", "U+L+B", "D", "D+L",
    )

    def _move_to(guide_pts: tuple[tuple[int, int], ...], gx: tuple[int, int], gy: tuple[int, int], tag: str) -> None:
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(session, BeamSpec(
            room=ROOM_GAUNTLET_ENTRANCE,
            guide=(here,) + guide_pts,
            chords=gap_chords,
            goal_x=gx,
            goal_y=gy,
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=32,
            max_frames=220,
            jobs=4,
        ), label=f"{label}_{tag}")
        print(f"[{label}] after {tag}: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # Wall 1: c60..61 (r07..08) from c62 (x~1000)
    _move_to(((1140, 175), (1070, 187), (1000, 187)), (990, 1018), (168, 196), "to_w1")
    _ibj_bomb_wall_left_v2(session, 7, 60, 996, target_y=124, label=f"{label}_w1")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w1: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # Wall 2: c50..51 (r08..09) from c52 (x~840)
    _move_to(((968, 134), (900, 175), (842, 187)), (830, 858), (168, 196), "to_w2")
    _ibj_bomb_wall_left_v2(session, 8, 50, 836, target_y=138, label=f"{label}_w2")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w2: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # Wall 3: c39..42 floor wall (r10..11) from c43 (x~700)
    _move_to(((812, 145), (745, 187), (702, 187)), (690, 722), (170, 196), "to_w3")
    _bomb_wall_left(session, 11, 39, label=f"{label}_w3")
    for _ in range(110):
        if int(session.state.samus_x) <= 584:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_w3")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w3: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # Wall 4: c26..27 (r08..09) from c28 (x~456)
    _move_to(((520, 187), (456, 187)), (444, 472), (168, 196), "to_w4")
    _ibj_bomb_wall_left_v2(session, 8, 26, 452, target_y=138, label=f"{label}_w4")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w4: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # Wall 5: c19..20 (r08..09) from c21 (x~344)
    _move_to(((424, 145), (370, 175), (344, 171)), (332, 360), (150, 192), "to_w5")
    _ibj_bomb_wall_left_v2(session, 8, 19, 340, target_y=138, label=f"{label}_w5")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w5: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # Wall 6: c12..13 (r08..09) from c14 (x~234)
    _move_to(((312, 145), (265, 175), (234, 171)), (224, 248), (150, 192), "to_w6")
    _ibj_bomb_wall_left_v2(session, 8, 12, 232, target_y=138, label=f"{label}_w6")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w6: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    ensure_beam_ready(session, label=label)

    # Exit west door (6, 1) -> 0x965B!
    west_cap = _tile_addr(6, 1, 80)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_GAUNTLET_ENTRANCE,
                guide=(here, (198, 145), (120, 155), (24, 139)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X", "D", "U")),
                goal="door",
                goal_x=(0, 44),
                goal_y=(96, 165),
                chunk=3,
                width=160,
                per_cell=18,
                tube=110.0,
                speed_weight=12.0,
                energy_weight=15.0,
                max_damage=30,
                max_frames=260,
                jobs=4,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GAUNTLET_ETANK,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_gauntlet_etank_bombs_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R25: Gauntlet Energy Tank (#1 -> 199/199 HP) -> Green Pirates (0x965B -> 0x99BD) with regular Bombs only!"""
    from super_metroid.routes.controller_common import ensure_beam_ready, morph_pose_confirmed, read_room_tile_type
    from super_metroid.routes.rooms.room_ids import ROOM_GREEN_PIRATES
    from super_metroid.routes.skills.beam import with_pumps
    from super_metroid.routes.super_norfair_rbo.norfair import (
        ROOM_GAUNTLET_ETANK,
        _bomb_jump_wall_left,
        _bomb_wall_left,
        _stand_if_low,
        _tile_addr,
    )

    label = "sn_rbo_gauntlet_etank_bombs_v2"
    require_room(session, ROOM_GAUNTLET_ETANK, label)
    env = session.env
    ensure_beam_ready(session, label=label)
    max_e0 = int(session.state.max_health)

    # 1. Grab Gauntlet E-Tank (#1 -> 199/199 HP full heal!)
    for _ in range(90):
        if int(session.state.max_health) > max_e0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_etank")
    if int(session.state.max_health) <= max_e0:
        raise RuntimeError(f"{label}: Gauntlet E-Tank not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    # 2. Drop through r11 c86..87 floor bomb, bomb c84, roll west to c75.
    for _ in range(60):
        st = session.state
        if 1378 <= int(st.samus_x) <= 1400 and int(st.samus_y) >= 150 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if int(st.samus_x) < 1384 else "LEFT", reason=f"{label}_to_f5")
    morph_pose_confirmed(session, label=f"{label}_f5_morph")
    for _ in range(3):
        if int(session.state.samus_y) >= 186:
            break
        hold(session, 1, "X", reason=f"{label}_bomb_f5")
        for _ in range(70):
            if int(session.state.samus_y) >= 186:
                break
            hold(session, 1, reason=f"{label}_wait_f5")
    _bomb_wall_left(session, 12, 84, label=f"{label}_c84")
    for _ in range(160):
        if int(session.state.samus_x) <= 1214:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_tun")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 3. Climb shaft c74..77, break c73 shot blocks, reach c59 (x~952).
    c73_word = _tile_addr(7, 73, 96)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_GAUNTLET_ETANK,
        guide=(here, (1220, 140), (1188, 123), (1120, 139), (1020, 123), (952, 155)),
        chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X"),
        goal_x=(944, 968),
        goal_y=(115, 168),
        goal_grounded=True,
        chunk=3,
        width=180,
        per_cell=20,
        tube=110.0,
        max_drop=80,
        miss_cost=14.0,
        footing_quota=0.2,
        speed_weight=10.0,
        energy_weight=10.0,
        max_damage=35,
        max_frames=300,
        jobs=4,
        watch=((c73_word, 0x1000),),
        reward=((c73_word, 0x1000, 0, 140.0),),
    ), label=f"{label}_c73")

    # 4. Clear walls c57..58, c48..49, c40..41 with verified 1-bomb jumps!
    gap_chords = ("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "D", "D+L", "D+R", "D+A", "U", "U+L", "U+L+B")
    print(f"[{label}] after c73: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    _bomb_jump_wall_left(session, 8, 57, 948, label=f"{label}_w1")
    print(f"[{label}] after w1: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_GAUNTLET_ETANK,
        guide=(here, (920, 134), (860, 165), (806, 171)),
        chords=gap_chords,
        goal_x=(796, 822),
        goal_y=(155, 195),
        goal_grounded=True,
        chunk=3,
        width=160,
        per_cell=18,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=18.0,
        max_damage=16,
        max_frames=180,
        jobs=4,
    ), label=f"{label}_to_w2")
    _ibj_bomb_wall_left_v2(session, 8, 48, 804, target_y=122, label=f"{label}_w2")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w2: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_GAUNTLET_ETANK,
        guide=(here, (776, 150), (725, 165), (678, 171)),
        chords=gap_chords,
        goal_x=(668, 694),
        goal_y=(155, 195),
        goal_grounded=True,
        chunk=3,
        width=160,
        per_cell=18,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=18.0,
        max_damage=16,
        max_frames=180,
        jobs=4,
    ), label=f"{label}_to_w3")
    _ibj_bomb_wall_left_v2(session, 8, 40, 676, target_y=122, label=f"{label}_w3")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w3: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 5. Cross spike pits to c20 (x~328), jump-morph-bomb c18..19, hop onto r10 c18..19, floor-bomb c16..17!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_GAUNTLET_ETANK,
        guide=(here, (648, 150), (590, 155), (500, 155), (410, 155), (332, 187)),
        chords=gap_chords,
        goal_x=(322, 355),
        goal_y=(140, 205),
        goal_grounded=True,
        chunk=3,
        width=180,
        per_cell=20,
        tube=100.0,
        speed_weight=10.0,
        energy_weight=20.0,
        max_damage=24,
        max_frames=260,
        jobs=4,
    ), label=f"{label}_to_w4")
    print(f"[{label}] after to_w4: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    _ibj_bomb_wall_left_v2(session, 8, 18, 326, target_y=142, label=f"{label}_w4a")
    _stand_if_low(session, label=label)
    # Hop into the cleared r08..09 c18..19 pocket (floor r10 y=160) right against c16..17!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_GAUNTLET_ETANK,
        guide=(here, (315, 148), (296, 151)),
        chords=gap_chords,
        goal_x=(284, 314),
        goal_y=(128, 158),
        goal_grounded=True,
        chunk=2,
        width=120,
        per_cell=16,
        tube=80.0,
        speed_weight=12.0,
        energy_weight=12.0,
        max_damage=16,
        max_frames=120,
        jobs=4,
    ), label=f"{label}_into_c18")
    if read_room_tile_type(env, 8, 16) != 0:
        _bomb_wall_left(session, 8, 16, label=f"{label}_w4b")
    for _ in range(60):
        if int(session.state.samus_x) <= 245:
            break
        hold(session, 1, "LEFT", reason=f"{label}_past_c16")
    _stand_if_low(session, label=label)
    print(f"[{label}] after w4: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    ensure_beam_ready(session, label=label)

    # 6. Sprint out west blue door (6, 1) -> Green Pirates Shaft (0x99BD)!
    west_cap = _tile_addr(6, 1, 96)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_GAUNTLET_ETANK,
                guide=(here, (200, 139), (120, 139), (22, 139)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(0, 44),
                goal_y=(96, 165),
                chunk=3,
                width=160,
                per_cell=18,
                tube=110.0,
                speed_weight=12.0,
                energy_weight=15.0,
                max_damage=45,
                max_frames=240,
                jobs=4,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GREEN_PIRATES,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_terminator_etank_to_parlor_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R23: Terminator Room (0x990D -> 0x92FD): grab E-Tank #1 (199/199 HP!) & sprint back east to Parlor."""
    label = "sn_rbo_term_to_parlor_v2"
    require_room(session, ROOM_TERMINATOR, label)
    st = session.state
    target_max_e = int(st.max_health) + 100

    # 1. Cross Terminator Room from east door (1496, 139) down to Energy Tank #1 at (132, 667) -> 199/199 HP!
    play_beam(session, BeamSpec(
        room=ROOM_TERMINATOR,
        guide=(
            (st.samus_x, st.samus_y), (1352, 171), (1208, 222), (1069, 292),
            (929, 362), (793, 429), (651, 494), (510, 571), (367, 635),
            (224, 699), (132, 667),
        ),
        chords=("L+B", "L+B+A", "L+A", "L+B+X", "L+X", "L", "A", "D", "-"),
        goal="energy",
        goal_items=target_max_e,
        goal_x=(100, 180),
        goal_y=(620, 690),
        chunk=3,
        width=120,
        per_cell=14,
        tube=96.0,
        max_frames=460,
        extra_frames=4,
        max_damage=28,
        jobs=4,
    ), label=f"{label}_etank")
    wait_sn_message(session, label=f"{label}_msg")

    # 2. Sprint right back up the sloped ramp east to Parlor door (1496, 139) -> 0x92FD!
    st = session.state
    spec = BeamSpec(
        room=ROOM_TERMINATOR,
        guide=(
            (st.samus_x, st.samus_y), (224, 699), (367, 635), (510, 571),
            (651, 494), (793, 429), (929, 362), (1069, 292), (1208, 222),
            (1352, 171), (1512, 139),
        ),
        chords=("R+B", "R+B+A", "R+A", "R+B+X", "R+X", "R", "A", "U", "-"),
        goal="door",
        goal_x=(1480, 1536),
        goal_y=(96, 165),
        chunk=3,
        width=140,
        per_cell=16,
        tube=110.0,
        max_frames=520,
        extra_frames=8,
        max_damage=35,
        jobs=4,
    )
    play_door_leg(session, [spec], ROOM_PARLOR, label=f"{label}_exit", keep=3, settle_frames=300)
    return session.state


def play_sn_parlor_top_west_to_landing_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R24: Parlor top-west (from Terminator) -> 1 bomb through Alcatraz c15 -> straight east to Landing Site (0x91F8)."""
    from super_metroid.routes.controller_common import morph_pose_confirmed, read_room_tile_type, unmorph

    label = "sn_rbo_parlor_w_to_landing_v2"
    require_room(session, ROOM_PARLOR, label)
    env = session.env

    # 1. Sprint east to Alcatraz wall (c15..16, x~232), morph & lay 1 bomb on r09 c15 (F5), roll east past c16!
    for _ in range(90):
        st = session.state
        if int(st.samus_x) >= 224 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_alc")
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(30):
        if int(session.state.samus_x) >= 232:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_hug_alc")
    for attempt in range(3):
        if read_room_tile_type(env, 9, 15) == 0:
            break
        hold(session, 2, "RIGHT", "X", reason=f"{label}_bomb_{attempt}")
        for _ in range(65):
            if read_room_tile_type(env, 9, 15) == 0:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_wait_{attempt}")
    for _ in range(80):
        if int(session.state.samus_x) >= 292:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll_past")
    unmorph(session)

    # 2. Sprint straight east across top of Parlor (x~292 -> 1256, y~139) into Landing Site (0x91F8)!
    st = session.state
    spec_east = BeamSpec(
        room=ROOM_PARLOR,
        guide=(
            (st.samus_x, st.samus_y), (460, 145), (650, 165), (860, 100),
            (1050, 145), (1180, 145), (1256, 139),
        ),
        chords=("R+B", "R+B+A", "R+A", "R+B+X", "R+X", "A", "R", "U", "-"),
        goal="door",
        goal_x=(1210, 1280),
        goal_y=(100, 168),
        chunk=3,
        width=160,
        per_cell=18,
        tube=120.0,
        max_frames=360,
        extra_frames=8,
        max_damage=24,
        jobs=4,
        watch=(_PARLOR_EAST_TOP_CAP, (0x0CCE, 1)),
        reward=((*_PARLOR_EAST_TOP_CAP, 8, 80.0), (*_PARLOR_EAST_TOP_CAP, 0, 140.0)),
    )
    play_door_leg(session, [spec_east], ROOM_LANDING_SITE, label=f"{label}_door", keep=3, settle_frames=320)
    return session.state


def play_sn_green_pirates_from_gauntlet_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R28: Green Pirates Shaft top (Gauntlet entry) -> no-hit beam descent -> Lower Mushrooms (0x99BD -> 0x9969)."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        ensure_beam_ready,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
        unmorph,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS

    label = "sn_v2_gp_from_gauntlet"
    require_room(session, ROOM_GREEN_PIRATES, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Settle landing from mid-air Gauntlet door exit, crouch-shoot r09 shot blocks, roll onto r10 shaft.
    for _ in range(35):
        if session.state.vertical_direction == 0 and int(session.state.pose) not in (0x19, 0x1A):
            break
        hold(session, 1, "LEFT", reason=f"{label}_settle")
    hold(session, 2, "LEFT", reason=f"{label}_face_l")
    for _ in range(4):
        hold(session, 3, "DOWN", reason=f"{label}_crouch")
        hold(session, 2, "DOWN", "X", reason=f"{label}_cshot")
        hold(session, 7, "DOWN", reason=f"{label}_cwait")
    morph_pose_confirmed(session, label=f"{label}_morph_in")
    for _ in range(90):
        if int(session.state.samus_y) >= 170:
            break
        x = int(session.state.samus_x)
        hold(session, 1, *(("LEFT",) if x > 130 else (("RIGHT",) if x < 122 else ())), reason=f"{label}_roll_shaft")

    # 2. Fast upper Gauntlet chute descent (y < 1135, costs only ~16 HP).
    for f in range(950):
        st = session.state
        if int(st.samus_y) >= 1135:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 540:
            tx = 128
            btns = ["LEFT"] if x > tx + 4 else (["RIGHT"] if x < tx - 4 else [])
            if y >= 480 and is_morph(st.pose):
                btns.append("UP")
            hold(session, 1, *btns, reason=f"{label}_fall1")
        elif y < 608:
            tx = 104 if x <= 128 else 152
            btns = ["LEFT"] if x > tx + 3 else (["RIGHT"] if x < tx - 3 else [])
            hold(session, 1, *btns, reason=f"{label}_r37")
        elif y < 995:
            tx = 124 if (y < 672 or 736 <= y < 800) else (136 if (y < 736 or 800 <= y < 864) else 128)
            btns = ["LEFT"] if x > tx + 4 else (["RIGHT"] if x < tx - 4 else [])
            if st.vertical_direction == 0 and y >= 960 and abs(x - 128) <= 8 and read_room_tile_type(env, 62, 7) != 0:
                hold(session, 1, "A", reason=f"{label}_r62_hop")
                continue
            if y >= 940 and read_room_tile_type(env, 62, 7) != 0 and st.vertical_direction != 0 and f % 5 == 0:
                hold(session, 1, "DOWN", "X", reason=f"{label}_r62_shot")
                continue
            hold(session, 1, *btns, reason=f"{label}_mid")
        else:
            tx = 152 if y < 1070 else 64
            if abs(x - 64) <= 10 and y >= 1075:
                hold(session, 1, reason=f"{label}_r69_crumble")
            elif x > tx + 4:
                hold(session, 1, "LEFT", "B", reason=f"{label}_r69_l")
            elif x < tx - 4:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_r69_r")
            else:
                hold(session, 1, reason=f"{label}_r69_drop")
    if is_morph(session.state.pose):
        unmorph(session)
    print(f"[{label}] lower shaft start: xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 3. Fast Missile-kill Green Pirates descent (kills Pirates 0..2 hitlessly with spare Missiles -> E~96/299, M=5/10!).
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.rooms.tourian.entry import (
        green_pirates_fast_target_x,
        green_pirates_run_buttons,
    )

    if session.state.missiles > 5 and session.state.selected_item != 1:
        hold(session, 1, "SELECT", reason=f"{label}_sel_m")
    fired_slots: set[int] = set()
    for f in range(600):
        st = session.state
        if st.room_id == ROOM_LOWER_MUSHROOMS or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LOWER_MUSHROOMS, settle_frames=320, label=label)
        if st.samus_y >= 1668 and st.vertical_direction == 0 and st.samus_x <= 72:
            if st.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam_door")
            return beam_door_exit(
                session,
                ROOM_LOWER_MUSHROOMS,
                "LEFT",
                label=label,
                shoot_y=(1632, 1690),
                allowed_rooms=(ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS),
            )
        tx = 20 if st.samus_y >= 1600 else green_pirates_fast_target_x(st.samus_y)
        want_r = tx > st.samus_x
        if st.missiles <= 5 and st.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
            continue
        if st.missiles > 5 and st.selected_item == 1 and st.vertical_direction == 0:
            hit_slot = None
            for slot in range(5):
                if slot not in fired_slots and read_wram_u16(env, 0x0F8C + slot * 0x40) > 0:
                    ex = read_wram_u16(env, 0x0F7A + slot * 0x40)
                    ey = read_wram_u16(env, 0x0F7E + slot * 0x40)
                    dx = (ex - st.samus_x) if want_r else (st.samus_x - ex)
                    if 14 <= dx <= 125 and abs(ey - st.samus_y) <= 18:
                        hit_slot = slot
                        break
            if hit_slot is not None:
                d = "RIGHT" if want_r else "LEFT"
                hold(session, 2, d, "X", reason=f"{label}_kill_p{hit_slot}")
                fired_slots.add(hit_slot)
                for _ in range(18):
                    if read_wram_u16(env, 0x0F8C + hit_slot * 0x40) == 0:
                        break
                    hold(session, 1, reason=f"{label}_wait_p{hit_slot}")
                continue
        hold(session, 1, *green_pirates_run_buttons(st, tx), reason=f"{label}_desc")
    raise TimeoutError(f"{label}: descent timed out at {session.state}")


def play_sn_landing_east_to_parlor_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R68: Landing Site (from Crateria Tube) -> 1 PB bottom tunnel -> straight west to Parlor (0x91F8 -> 0x92FD, NO Gunship/Gauntlet!)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        place_power_bomb,
        read_room_tile_type,
    )
    from super_metroid.routes.kpdr.early_spine import (
        HorizontalDoorExitConfig,
        dash_exit_horizontal,
    )
    from super_metroid.routes.super_norfair_rbo.norfair import _gunship_refill, _stand_if_low

    label = "sn_v2_landing_east_to_parlor"
    require_room(session, ROOM_LANDING_SITE, label)
    env = session.env
    tunnel = (74, 110)

    # 1. Run west to the east-bottom bomb-block tunnel and clear it with 1 PB.
    if read_room_tile_type(env, *tunnel) != 0:
        for _ in range(160):
            if int(session.state.samus_x) <= 1960:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_tunnel")
        place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
        for _ in range(220):
            if read_room_tile_type(env, *tunnel) == 0 and read_room_tile_type(env, 74, 107) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 2. Hop onto the Gunship hatch (1152, 1088) right on the way west for full E=399/M=20/S=5/PB=5!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_LANDING_SITE,
        guide=(here, (1800, 1215), (1600, 1215), (1400, 1215), (1260, 1150), (1200, 1095), (1152, 1088)),
        chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "R+A", "D", "U"),
        goal_x=(1140, 1164),
        goal_y=(1080, 1094),
        goal_grounded=True,
        chunk=4,
        width=160,
        per_cell=18,
        tube=110.0,
        speed_weight=10.0,
        energy_weight=8.0,
        max_damage=24,
        max_frames=420,
        jobs=4,
    ), label=f"{label}_to_ship")
    _gunship_refill(session, label=label)

    # 3. Dash straight west from Gunship into Parlor west door (0x92FD) — SKIPPING ALL OF GAUNTLET!
    cfg = HorizontalDoorExitConfig(
        direction="LEFT",
        shoot_x_range=(20, 215),
        shoot_y_range=(1135, 1220),
        shoot_aim="R",
        shoot_every=0,
        arm_pump=False,
        carry_momentum=True,
        wait_cutscene_pose0=False,
        preload_cutscene_input=False,
        timeout=600,
        allowed_rooms=(ROOM_LANDING_SITE, ROOM_PARLOR),
    )
    return dash_exit_horizontal(session, ROOM_PARLOR, cfg, label=f"{label}_to_parlor")


def play_sn_parlor_landing_to_term_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R69: Parlor top-east (from Landing Site) -> 1 bomb Alcatraz c15 -> Terminator Room (0x92FD -> 0x990D)."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        ensure_beam_ready,
        morph_pose_confirmed,
        read_room_tile_type,
        unmorph,
    )

    label = "sn_v2_parlor_landing_to_term"
    require_room(session, ROOM_PARLOR, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Sprint west across top of Parlor to Alcatraz wall (c15..16, x~280).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR,
        guide=(here, (1050, 145), (860, 100), (650, 165), (460, 145), (288, 155)),
        chords=("L+B", "L+B+A", "L+A", "L+B+X", "L+X", "A", "L", "R", "-"),
        goal_x=(268, 305),
        goal_y=(130, 175),
        goal_grounded=True,
        chunk=3,
        width=160,
        per_cell=18,
        tube=120.0,
        speed_weight=12.0,
        energy_weight=10.0,
        max_damage=24,
        max_frames=320,
        jobs=4,
    ), label=f"{label}_to_alc")

    # 2. Morph against c16, drop 1 bomb on r09 c15 (F5), roll west past c14, unmorph.
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(30):
        if int(session.state.samus_x) <= 278:
            break
        hold(session, 1, "LEFT", reason=f"{label}_hug_alc")
    for attempt in range(3):
        if read_room_tile_type(env, 9, 15) == 0:
            break
        hold(session, 2, "LEFT", "X", reason=f"{label}_bomb_{attempt}")
        for _ in range(65):
            if read_room_tile_type(env, 9, 15) == 0:
                break
            hold(session, 1, "LEFT", reason=f"{label}_wait_{attempt}")
    for _ in range(80):
        if int(session.state.samus_x) <= 205:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_past")
    unmorph(session)

    # 3. Sprint straight west out Terminator top-left door (0x990D).
    return beam_door_exit(
        session,
        ROOM_TERMINATOR,
        "LEFT",
        label=label,
        shoot_y=(115, 170),
        allowed_rooms=(ROOM_PARLOR, ROOM_TERMINATOR),
    )


def play_sn_terminator_pass_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R70: Terminator Room pass-through (E-Tank already collected!) -> Green Pirates Shaft (0x990D -> 0x99BD)."""
    from super_metroid.routes.rooms.room_ids import ROOM_GREEN_PIRATES
    from super_metroid.routes.rooms.wave.searched import block_addr

    label = "sn_v2_terminator_pass"
    require_room(session, ROOM_TERMINATOR, label)
    st = session.state

    # 1. Cross Terminator Room from east door (1496, 139) straight down to west slope (132, 667).
    play_beam(session, BeamSpec(
        room=ROOM_TERMINATOR,
        guide=(
            (st.samus_x, st.samus_y), (1352, 171), (1208, 222), (1069, 292),
            (929, 362), (793, 429), (651, 494), (510, 571), (367, 635),
            (224, 699), (132, 667),
        ),
        chords=("L+B", "L+B+A", "L+A", "L+B+X", "L+X", "L", "A", "D", "-"),
        goal="region",
        goal_x=(105, 165),
        goal_y=(635, 695),
        goal_grounded=True,
        chunk=3,
        width=140,
        per_cell=16,
        tube=110.0,
        speed_weight=12.0,
        energy_weight=10.0,
        max_frames=460,
        max_damage=35,
        jobs=4,
    ), label=f"{label}_cross")

    # 2. Morph under west slope and exit into Green Pirates Shaft (0x99BD).
    west_cap = (block_addr(16, 608, 96), 0x1000)
    st = session.state
    spec = BeamSpec(
        room=ROOM_TERMINATOR,
        guide=((st.samus_x, st.samus_y), (96, 667), (80, 675), (60, 665), (20, 665)),
        chords=("L", "L+B", "L+X", "L+B+X", "L+A", "A", "D", "D+L", "D+A", "U", "-"),
        goal="door",
        goal_x=(0, 42),
        goal_y=(630, 695),
        chunk=2,
        width=160,
        per_cell=20,
        tube=64.0,
        max_frames=140,
        extra_frames=6,
        max_damage=16,
        jobs=4,
        watch=(west_cap, (0x0CCE, 1)),
        reward=((*west_cap, 8, 80.0), (*west_cap, 0, 140.0)),
    )
    play_door_leg(session, [spec], ROOM_GREEN_PIRATES, label=f"{label}_exit", keep=3, settle_frames=320)
    return session.state
