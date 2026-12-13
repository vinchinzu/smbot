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
from super_metroid.routes.kpdr.brinstar.morph_loop import (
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
from super_metroid.routes.kpdr.crateria.climb_descent import (
    play_climb_descent_searched,
    play_climb_return_tas,
    play_climb_to_pit_moonfall,
)
from super_metroid.routes.kpdr.crateria.parlor_descent import (
    play_parlor_descent_searched,
    play_parlor_to_climb_moonfall_clean,
)
from super_metroid.routes.kpdr.crateria.pit_room import (
    _EAST_DOOR_CAP as _PIT_EAST_DOOR_CAP,
    _FAST_LINE as _PIT_FAST_LINE,
    _UPPER_LINE as _PIT_UPPER_LINE,
)
from super_metroid.routes.kpdr.room_ids import (
    ROOM_BLUE_BRINSTAR_ELEVATOR,
    ROOM_BLUE_BRINSTAR_ETANK,
    ROOM_CLIMB,
    ROOM_CONSTRUCTION,
    ROOM_FIRST_MISSILE,
    ROOM_MORPH,
    ROOM_PARLOR,
    ROOM_PIT,
)
from super_metroid.routes.kpdr.wave.searched import cap_open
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


def play_sn_bomb_torizo(session: ControllerSession) -> SuperMetroidState:
    """R18: Bomb Torizo Room (0x9804 -> 0x9879) with Super Norfair fast Bomb box dismissal."""
    from super_metroid.combat.bomb_torizo import (
        play_bomb_torizo_pickup,
        play_bomb_torizo_room,
    )
    from super_metroid.ram import BOMBS_MASK
    from super_metroid.routes.kpdr.room_ids import ROOM_BOMB_TORIZO

    require_room(session, ROOM_BOMB_TORIZO, "sn_rbo_bomb_torizo")
    if not (session.state.collected_items & BOMBS_MASK):
        play_bomb_torizo_pickup(session)
        wait_sn_message(session, label="sn_rbo_bombs_msg")
    return play_bomb_torizo_room(session)
