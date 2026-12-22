"""PRKD Blue Brinstar loop, rows 16-22: elevator down, Morph Ball, Construction Zone,
First Missile, and back up the elevator to Pit.

Promoted from the PRKD v4 probes (``prkd_v4/probes/morph_probe.py`` and
``cz_msl_probe.py``). Every leg is a live search from Samus's state, so a change
upstream re-solves the loop instead of desyncing a replayed tape.
"""

from __future__ import annotations

from super_metroid.ram import MORPH_BALL_MASK, SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import hold, require_room
from super_metroid.routes.rooms.room_ids import (
    ROOM_BLUE_BRINSTAR_ELEVATOR,
    ROOM_CONSTRUCTION,
    ROOM_FIRST_MISSILE,
    ROOM_MORPH,
    ROOM_PIT,
)
from super_metroid.routes.rooms.wave.searched import cap_open, wait_message
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

# --- Morph Ball Room (0x9E9F) ---------------------------------------------
_MORPH_TUNNEL_BLOCK = 0x12C9A  # col 76, row 44 (x=1216, y=704)
_MORPH_EAST_CAP = 0x126FE  # col 126, row 38 (x=2016, y=608)
_TO_MORPH_GUIDE = (
    (1408, 684), (1350, 684), (1333, 665), (1281, 591), (1264, 572),
    (1226, 572), (1196, 582), (1196, 610), (1173, 667), (1151, 667), (1128, 654),
)
_ROLL_OUT_GUIDE = (
    (1132, 654), (1148, 667), (1166, 667), (1199, 688), (1216, 714),
    (1275, 714), (1333, 714), (1340, 692), (1355, 684),
)
_TO_EAST_DOOR_GUIDE = (
    (1355, 684), (1475, 684), (1535, 700), (1680, 700), (1850, 700),
    (1912, 700), (1945, 664), (2010, 648), (2026, 635),
)


def _cz_block(row: int, col: int) -> tuple[int, int]:
    """Level word of a Construction Zone block (16 wide), read as its type."""
    return (0x10002 + 2 * (row * 16 + col), 0x1000)


# --- Construction Zone (0x9F11) and First Missile Room (0xA107) -----------
_CZ_UPPER_LEFT_CAP = _cz_block(6, 1)  # door to the Morph Ball Room
_CZ_LOWER_LEFT_CAP = _cz_block(22, 1)  # door to the First Missile Room
_FIRST_MSL_ORB = (0x100EA, 0x1000)  # col 4, row 7
_FIRST_MSL_DOOR = (0x100DE, 0x1000)  # col 14, row 6
_ELEVATOR_WEST_CAP = 0x100C4  # Blue Brinstar Elevator Room, col 1, row 6: the door to Pit


def play_prkd_elevator_to_morph(session: ControllerSession) -> SuperMetroidState:
    """R16: Blue Brinstar Elevator (0x97B5) down to the Morph Ball Room, boarding on the first ready frame."""
    from super_metroid.routes.kpdr.early_spine import play_blue_brinstar_elevator_fast

    require_room(session, ROOM_BLUE_BRINSTAR_ELEVATOR, "prkd_elevator_to_morph")
    play_blue_brinstar_elevator_fast(session)
    return session.state


def _try_morph_loop_tas(
    session: ControllerSession,
    slice_rel: str,
    room: int,
    dest: int,
    steps: tuple[object, ...],
    *,
    label: str,
    gap_weight: float = 2.0,
    door_limit: int = 24,
    accept: object = None,
) -> bool:
    """Try sanitized TAS-follow for a Blue Brinstar Morph loop room; return True on success."""
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import TasRoom, play_tas_room

    path = TAS_SLICE_DIR / slice_rel
    if not path.exists() or getattr(session, "env", None) is None:
        return False
    ref = TasRoom.load_file(path, room).sanitized()
    try:
        play_tas_room(
            session, ref, steps,
            dest=dest, label=label, gap_weight=gap_weight, door_limit=door_limit, accept=accept,
        )
        return True
    except TimeoutError as exc:
        print(f"[{label}] TAS fallback: {exc}", flush=True)
        return False


def play_prkd_morph_pickup(session: ControllerSession) -> SuperMetroidState:
    """R17: Morph Ball Room (0x9E9F -> 0x9F11): TAS-follow with beam-search fallback."""
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.skills.tas_follow import LEGAL_TRACK_CHORDS, Finish, Follow, Replay

    label = "prkd_morph"
    require_room(session, ROOM_MORPH, label)
    # The movie hops at the east door and touches it rising at y=622, so Construction
    # Zone starts at y=110 on the block row (R18 drops straight through). A low, falling
    # touch (y~641) lands in the door pocket and R18 spends ~35f jumping back out.
    # The movie wall-kicks off the door frame (trace 840-844); the high door leg must
    # touch at y <= 628. The loose follow is the fallback.
    high_door = BeamSpec(
        room=ROOM_MORPH,
        guide=((1992, 645), (2010, 635), (2030, 622)),
        chords=("R", "R+A", "A", "D+A", "R+D+A", "R+B", "R+B+A", "L+A", "L", "-"),
        goal="door", goal_x=(1990, 2048), goal_y=(596, 628),
        chunk=1, width=240, per_cell=24, tube=48.0, speed_weight=8.0,
        max_frames=40, extra_frames=4,
        watch=((_MORPH_EAST_CAP, 0x1000),),
    )
    finishes = (
        (Follow(goal=836, max_frames=40, width=140, per_cell=18, near=24.0, chords=LEGAL_TRACK_CHORDS),
         Finish((high_door,), seeds=4, kept=4)),
        (Follow(max_frames=90, width=140, per_cell=18, near=32.0, chords=LEGAL_TRACK_CHORDS),),
    )
    for n, tail in enumerate(finishes):
        if _try_morph_loop_tas(
            session,
            "prkd_auto/r017_9E9F_9F11.json",
            ROOM_MORPH,
            ROOM_CONSTRUCTION,
            (
                Follow(goal=25, max_frames=60, width=96, per_cell=12, retries=((28.0, 160, 16),)),
                Replay(goal=816, near=30.0),
                *tail,
            ),
            label=f"{label}_tas" if n else f"{label}_tas_high_door",
            gap_weight=4.0,
            door_limit=32,
            accept=lambda e: bool(parse_env_state(e, mode="full").collected_items & MORPH_BALL_MASK),
        ):
            return session.state
    # The elevator is still descending: pre-load the run once it nears the floor.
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
    play_beam(session, BeamSpec(
        room=ROOM_MORPH,
        guide=((st.samus_x, st.samus_y),) + _TO_MORPH_GUIDE[1:],
        chords=("L+B", "L+B/L+B+l", "L+B+l/L+B", "L+B+A", "L+A", "A", "-", "L"),
        goal="item",
        goal_items=MORPH_BALL_MASK,
        goal_x=(1095, 1160),
        goal_y=(620, 710),
        chunk=2,
        width=300,
        per_cell=30,
        tube=48.0,
        max_frames=190,
        extra_frames=4,
    ), label=f"{label}_collect")
    wait_message(session, label=f"{label}_box", held=("RIGHT", "L"))

    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_MORPH,
        guide=((st.samus_x, st.samus_y),) + _ROLL_OUT_GUIDE[1:],
        chords=(
            "R+B", "R+B/R+B+l", "R+B+l/R+B",
            "R+B+A", "R+A", "A", "D", "D+A", "R+D", "R+D+A", "R",
            "R+X+l", "R+B+X+l", "R+X", "-",
        ),
        goal_x=(1340, 1430),
        goal_y=(676, 690),
        goal_grounded=True,
        chunk=2,
        width=320,
        per_cell=28,
        tube=64.0,
        max_frames=160,
        extra_frames=4,
        watch=((_MORPH_TUNNEL_BLOCK, 0x1000), (0x0CCE, 1)),
        reward=((_MORPH_TUNNEL_BLOCK, 0x1000, 0, 140.0), (0x0CCE, 1, 1, 20.0)),
    ), label=f"{label}_roll_out")

    st = session.state
    spec = BeamSpec(
        room=ROOM_MORPH,
        guide=((st.samus_x, st.samus_y),) + tuple(p for p in _TO_EAST_DOOR_GUIDE if p[0] > st.samus_x + 12),
        chords=(
            "R+B", "R+B/R+B+l", "R+B+l/R+B",
            "R+B+A", "R+A", "A", "R", "-", "R+B+X", "R+X", "R+B+A+X",
        ),
        goal="door",
        goal_x=(1990, 2048),
        goal_y=(600, 670),
        chunk=2,
        width=260,
        per_cell=24,
        tube=64.0,
        max_frames=260,
        extra_frames=8,
        watch=((_MORPH_EAST_CAP, 0x1000), (0x0CCE, 1)),
        reward=((_MORPH_EAST_CAP, 0x1000, 8, 60.0), (_MORPH_EAST_CAP, 0x1000, 0, 100.0)),
    )
    play_door_leg(session, [spec], ROOM_CONSTRUCTION, label=f"{label}_to_cz", keep=6, settle_frames=320)
    return session.state


def play_prkd_cz_to_first_missile(session: ControllerSession) -> SuperMetroidState:
    """R18: Construction Zone (0x9F11 -> 0xA107): TAS-follow with beam-search fallback."""
    from super_metroid.routes.skills.tas_follow import LEGAL_TRACK_CHORDS, Follow

    label = "prkd_cz_out"
    require_room(session, ROOM_CONSTRUCTION, label)
    if _try_morph_loop_tas(
        session,
        "prkd_v7/r018_9F11_A107.json",
        ROOM_CONSTRUCTION,
        ROOM_FIRST_MISSILE,
        (
            Follow(goal=20, max_frames=55, width=140, per_cell=18, near=36.0, chords=LEGAL_TRACK_CHORDS, retries=((52.0, 220, 24),)),
            Follow(max_frames=165, width=140, per_cell=18, near=36.0, chords=LEGAL_TRACK_CHORDS, retries=((52.0, 220, 24),)),
        ),
        label=f"{label}_tas",
        gap_weight=3.0,
        door_limit=24,
    ):
        return session.state
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=((st.samus_x, st.samus_y), (62, 107), (96, 108), (108, 148), (112, 200)),
        chords=(
            "R+B", "R+B+A", "R+A", "R", "L", "D", "D+R", "D+A",
            "R+X+l", "R+B+X", "R+B+A+X", "D+R+X", "D+X", "D+A+X", "R+X", "A+l", "-",
        ),
        goal_x=(80, 145),
        goal_y=(175, 250),
        chunk=2,
        width=280,
        per_cell=28,
        tube=72.0,
        max_frames=90,
        extra_frames=4,
        watch=(_cz_block(10, 4), _cz_block(10, 5), _cz_block(10, 6), _cz_block(8, 6), (0x0CCE, 1)),
        reward=(
            (*_cz_block(8, 6), 0, 60.0),
            (*_cz_block(10, 4), 0, 50.0),
            (*_cz_block(10, 5), 0, 50.0),
            (*_cz_block(10, 6), 0, 75.0),
            (0x0CCE, 1, 1, 12.0),
        ),
    ), label=f"{label}_drop")

    st = session.state
    spec = BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=((st.samus_x, st.samus_y), (112, 290), (135, 355), (133, 410), (76, 410), (24, 396)),
        chords=(
            "R", "R+B", "L", "L+B", "L+B/L+B+l", "L+B+l/L+B",
            "U", "A", "L+B+A", "L+A", "R+A", "D", "D+X", "R+X", "D+L+X", "L+X", "L+B+X", "-",
        ),
        goal="door",
        goal_x=(0, 50),
        goal_y=(360, 416),
        chunk=2,
        # 280/24 in 140f found no door from the chained R17 exit (70, 175).
        width=500,
        per_cell=40,
        tube=72.0,
        max_frames=220,
        extra_frames=8,
        watch=(_cz_block(12, 6), _cz_block(12, 7), _cz_block(16, 7), _cz_block(16, 8),
               _CZ_LOWER_LEFT_CAP, (0x0CCE, 1)),
        reward=(
            (*_CZ_LOWER_LEFT_CAP, 8, 80.0),
            (*_CZ_LOWER_LEFT_CAP, 0, 120.0),
            (0x0CCE, 1, 1, 12.0),
        ),
    )
    play_door_leg(session, [spec], ROOM_FIRST_MISSILE, label=f"{label}_door", keep=6, settle_frames=320)
    return session.state


def play_prkd_first_missile(session: ControllerSession) -> SuperMetroidState:
    """R19: First Missile Room (0xA107 -> 0x9F11): TAS-follow with beam-search fallback."""
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.skills.tas_follow import LEGAL_TRACK_CHORDS, Follow, Replay

    label = "prkd_first_msl"
    require_room(session, ROOM_FIRST_MISSILE, label)
    st = session.state
    target_max_m = st.max_missiles + 5
    if _try_morph_loop_tas(
        session,
        "prkd_v7/r019_A107_9F11.json",
        ROOM_FIRST_MISSILE,
        ROOM_CONSTRUCTION,
        (
            Follow(goal=15, max_frames=45, width=120, per_cell=16, near=32.0, chords=LEGAL_TRACK_CHORDS, retries=((48.0, 180, 20),)),
            Replay(goal=54, near=32.0),
            Follow(max_frames=70, width=120, per_cell=16, near=32.0, chords=LEGAL_TRACK_CHORDS),
        ),
        label=f"{label}_tas",
        gap_weight=3.0,
        door_limit=24,
        accept=lambda e: parse_env_state(e, mode="full").max_missiles >= target_max_m,
    ):
        return session.state
    play_beam(session, BeamSpec(
        room=ROOM_FIRST_MISSILE,
        guide=((st.samus_x, st.samus_y), (160, 140), (92, 140)),
        chords=("L+B", "L+B/L+B+l", "L+B+l/L+B", "L+B+X", "L+B+A", "L", "-"),
        goal="missiles",
        goal_items=st.max_missiles + 5,
        goal_x=(60, 120),
        goal_y=(100, 170),
        chunk=2,
        width=200,
        per_cell=30,
        tube=64.0,
        max_frames=90,
        extra_frames=4,
        watch=(_FIRST_MSL_ORB, (0x0CCE, 1)),
        reward=((*_FIRST_MSL_ORB, 0, 120.0), (0x0CCE, 1, 1, 25.0)),
    ), label=f"{label}_get")
    wait_message(session, label=f"{label}_box", held=("RIGHT",))
    st = session.state
    spec = BeamSpec(
        room=ROOM_FIRST_MISSILE,
        guide=((st.samus_x, st.samus_y), (150, 140), (208, 140), (235, 140)),
        chords=("R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+B+X", "R+X", "R+D+A", "R", "-"),
        goal="door",
        goal_x=(210, 256),
        goal_y=(115, 165),
        chunk=2,
        width=220,
        per_cell=24,
        tube=64.0,
        max_frames=100,
        extra_frames=8,
        watch=(_FIRST_MSL_DOOR, (0x0CCE, 1)),
        reward=((*_FIRST_MSL_DOOR, 8, 50.0), (*_FIRST_MSL_DOOR, 0, 90.0)),
    )
    play_door_leg(session, [spec], ROOM_CONSTRUCTION, label=f"{label}_exit", keep=6, settle_frames=320)
    return session.state


def play_prkd_cz_return(session: ControllerSession) -> SuperMetroidState:
    """R20: Construction Zone (0x9F11 -> 0x9E9F): TAS-follow with beam-search fallback."""
    from super_metroid.routes.skills.tas_follow import LEGAL_TRACK_CHORDS, Follow, Replay

    label = "prkd_cz_ret"
    require_room(session, ROOM_CONSTRUCTION, label)
    if _try_morph_loop_tas(
        session,
        "prkd_auto/r020_9F11_9E9F.json",
        ROOM_CONSTRUCTION,
        ROOM_MORPH,
        (
            Follow(goal=25, max_frames=55, width=140, per_cell=18, near=32.0, chords=LEGAL_TRACK_CHORDS, retries=((48.0, 220, 24),)),
            Replay(goal=107, near=32.0),
            Follow(max_frames=70, width=120, per_cell=16, near=32.0, chords=LEGAL_TRACK_CHORDS),
        ),
        label=f"{label}_tas",
        gap_weight=2.0,
        door_limit=24,
    ):
        return session.state
    for _ in range(90):
        st = session.state
        if st.samus_x >= 127:
            break
        if st.samus_y < 406:
            hold(session, 1, "DOWN", reason=f"{label}_morph")
            hold(session, 1, "RIGHT", reason=f"{label}_morph_gap")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll")

    st = session.state
    spec = BeamSpec(
        room=ROOM_CONSTRUCTION,
        guide=(
            (st.samus_x, st.samus_y), (133, 383), (133, 316), (127, 306),
            (118, 270), (112, 236), (105, 226), (80, 173), (70, 155), (58, 140), (22, 140),
        ),
        chords=(
            "U", "A", "L+A", "R+A", "L+B+A", "U+A", "U+L+A", "D+A", "D+L+A", "L+D",
            "L", "R", "L+B", "L+B/L+B+l", "L+B+l/L+B",
            "A+r", "A+X", "L+X", "L+A+X", "U+A+X", "D+A+X", "L+B+X", "-",
        ),
        goal="door",
        goal_x=(0, 50),
        goal_y=(100, 170),
        chunk=2,
        width=360,
        per_cell=28,
        tube=76.0,
        max_frames=360,
        extra_frames=8,
        max_drop=56,
        miss_cost=20.0,
        # 0.35 in 250f stalled under row 10 from the chained R19 exit; 0.6 clears in 375f.
        footing_quota=0.6,
        watch=(
            _cz_block(16, 6), _cz_block(16, 7), _cz_block(16, 8),
            _cz_block(10, 4), _cz_block(10, 5),
            _CZ_UPPER_LEFT_CAP, (0x0CCE, 1),
        ),
        reward=(
            (*_cz_block(16, 7), 0, 40.0),
            (*_cz_block(16, 8), 0, 30.0),
            (*_cz_block(10, 4), 0, 75.0),
            (*_cz_block(10, 5), 0, 65.0),
            (*_CZ_UPPER_LEFT_CAP, 8, 90.0),
            (*_CZ_UPPER_LEFT_CAP, 0, 130.0),
            (0x0CCE, 1, 1, 12.0),
        ),
    )
    play_door_leg(session, [spec], ROOM_MORPH, label=f"{label}_under", keep=6, settle_frames=320)
    return session.state


def play_prkd_morph_return(session: ControllerSession) -> SuperMetroidState:
    """R21: Morph Ball Room (0x9E9F -> 0x97B5): run west to the pad, brake, board and ride up."""
    label = "prkd_morph_ret"
    require_room(session, ROOM_MORPH, label)
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_MORPH,
        guide=((st.samus_x, st.samus_y), (1950, 652), (1850, 700), (1680, 700), (1492, 700),
               (1440, 684), (1408, 684)),
        chords=("L+B", "L+B/L+B+l", "L+B+l/L+B", "L+B+A", "L+A", "A", "L", "l", "-"),
        goal_x=(1396, 1420),
        goal_y=(680, 688),
        goal_grounded=True,
        chunk=2,
        width=260,
        per_cell=24,
        tube=64.0,
        max_frames=200,
        extra_frames=4,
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


def play_prkd_elevator_to_pit(session: ControllerSession) -> SuperMetroidState:
    """R22: Blue Brinstar Elevator (0x97B5 -> 0x975C): finish the ride up, then hop-cancel dash west into Pit."""
    label = "prkd_elevator_to_pit"
    require_room(session, ROOM_BLUE_BRINSTAR_ELEVATOR, label)
    # Wait for the elevator ride to release Samus at the top pad (y<=136, $0E16==0).
    for _ in range(400):
        st = session.state
        if (
            st.game_state == 8
            and not st.door_transition
            and st.samus_y <= 136
            and (int(session.env.get_ram()[0x0E16]) == 0 or st.pose != 0)
        ):
            break
        hold(session, 1, reason=f"{label}_ride")
    else:
        raise TimeoutError(f"{label}: elevator never reached the top: {session.state}")

    # 2-frame short-hop breaks out of elevator pose=0 without the 6f standing turn;
    # 1f L unspins mid-air so the horizontal cap shot fires immediately and opens the
    # door at f=140 before Samus arrives (359f vs 400f beam, -41f!).
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_select_beam")
    if session.state.pose == 0:
        hold(session, 2, "LEFT", "B", "A", reason=f"{label}_turn_cancel_hop")
        hold(session, 1, "LEFT", "B", "L", reason=f"{label}_unspin")
        hold(session, 1, "LEFT", "B", reason=f"{label}_aim_horiz")
        hold(session, 1, "LEFT", "B", "X", reason=f"{label}_preopen_shot")
    else:
        hold(session, 1, "LEFT", "B", "X", reason=f"{label}_preopen_shot")

    for tick in range(90):
        st = session.state
        if st.room_id == ROOM_PIT:
            if st.game_state == 8 and not st.door_transition:
                return st
            hold(session, 1, "LEFT", "B", reason=f"{label}_settle")
            continue
        if st.game_state != 8:
            hold(session, 1, "LEFT", "B", reason=f"{label}_door")
            continue
        cap_type = read_wram_u16(session.env, _ELEVATOR_WEST_CAP) >> 12
        if cap_type == 0xC and tick >= 14 and tick % 6 == 0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_retry_shot")
        elif tick % 2 == 0:
            hold(session, 1, "LEFT", "B", "L", reason=f"{label}_pump")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_dash")

    for _ in range(320):
        st = session.state
        if st.room_id == ROOM_PIT and st.game_state == 8 and not st.door_transition:
            return st
        hold(session, 1, "LEFT", "B", reason=f"{label}_door_settle")
    raise TimeoutError(f"{label}: missed Pit door: {session.state}")


__all__ = [
    "play_prkd_cz_return",
    "play_prkd_cz_to_first_missile",
    "play_prkd_elevator_to_morph",
    "play_prkd_elevator_to_pit",
    "play_prkd_first_missile",
    "play_prkd_morph_pickup",
    "play_prkd_morph_return",
]
