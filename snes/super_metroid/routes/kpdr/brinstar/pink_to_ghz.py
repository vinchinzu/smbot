"""Big Pink main shaft → Green Hill Zone (with Charge Beam detour)."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_morph,
    fast_select_weapon,
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.brinstar.charge_return import (
    CHARGE_BEAM_MASK,
    _descend_main_to_mass,
    play_charge_beam_collect,
    play_charge_beam_return,
)
from super_metroid.routes.kpdr.rooms import (
    ROOM_BIG_PINK,
    ROOM_GHZ,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.geometry import POSE_KNOCKBACK
from super_metroid.routes.skills.knockback import escape_knockback_spin

# Tunnel lip band for morph roll into lower corridor (human ~715,1590).
_LIP_Y_MAX = 1635
_LIP_Y_MIN = 1585
_LIP_X_MIN = 690


def _climb_charge_pit_to_mass(session: ControllerSession) -> SuperMetroidState:
    """If still deep in the Charge drop shaft, staircase up to mass band."""
    unmorph(session)
    best_y = session.state.samus_y
    for _cycle in range(30):
        if session.state.samus_y <= 1700 and session.state.samus_x >= 700:
            hold(session, 10, reason="big_pink_mass_band_settle")
            return session.state
        hold(session, 6, "RIGHT", "B", reason="big_pink_pit_runup")
        hold(session, 1, "RIGHT", "A", reason="big_pink_pit_jump")
        for _ in range(28):
            state = hold(session, 1, "RIGHT", "A", reason="big_pink_pit_air")
            if state.samus_y < best_y:
                best_y = state.samus_y
            if state.samus_y <= 1700:
                break
        for _ in range(16):
            hold(session, 1, reason="big_pink_pit_land")
    raise TimeoutError(
        f"big_pink_to_ghz: charge-pit climb stalled best_y={best_y}: {session.state}"
    )


def _on_tunnel_lip(state: SuperMetroidState) -> bool:
    return (
        state.samus_x >= _LIP_X_MIN
        and _LIP_Y_MIN <= state.samus_y <= _LIP_Y_MAX
    )


def _break_pose_lag(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Exit brief pose-137/138 lag on the mass shelf.

    Human ``charge_human`` f2003–2020: pose 138 lasts ~16f then **A** jumps
    out — idle-holding never clears it.
    """
    unmorph(session)
    if int(session.state.pose) not in POSE_KNOCKBACK:
        hold(session, 8, reason=f"{label}_stand_settle")
        return session.state
    hold(session, 12, "A", reason=f"{label}_lag_a")
    for _ in range(24):
        state = hold(session, 1, reason=f"{label}_lag_land")
        if int(state.pose) not in POSE_KNOCKBACK:
            break
    if int(session.state.pose) in POSE_KNOCKBACK:
        escape_knockback_spin(
            session,
            prefer_dir="LEFT",
            run_frames=3,
            spin_frames=12,
            label=label,
        )
        for _ in range(20):
            hold(session, 1, reason=f"{label}_kb_idle")
            if int(session.state.pose) not in POSE_KNOCKBACK:
                break
    hold(session, 10, reason=f"{label}_stand_settle")
    return session.state


def _mass_to_tunnel_lip(session: ControllerSession) -> SuperMetroidState:
    """Mass platform → morph-tunnel lip (human ``charge_human`` f1950–2155).

    From the grounded right ledge (~743,1755 pose 1):

    1. A then LEFT+A onto upper mass shelf (~709,1675).
    2. A-break pose-138 lag; crouch; walk left to ~675.
    3. UP+RIGHT aim, A vertical, RIGHT+A onto lip (~715,1590).
    """
    _break_pose_lag(session, label="big_pink_lip")

    if session.state.samus_y > 1780:
        _climb_charge_pit_to_mass(session)
        _break_pose_lag(session, label="big_pink_lip_post_pit")

    # Shelf hop (human f1950–2000).
    for _attempt in range(4):
        if session.state.samus_y <= 1690 and 690 <= session.state.samus_x <= 725:
            break
        hold(session, 12, "A", reason="big_pink_shelf_prep")
        for _ in range(45):
            state = hold(session, 1, "LEFT", "A", reason="big_pink_shelf_hop")
            if state.samus_y <= 1690 and state.samus_x <= 720:
                break
        for _ in range(20):
            hold(session, 1, reason="big_pink_shelf_land")
        _break_pose_lag(session, label="big_pink_shelf")

    # Human f2065–2105: crouch then walk left to ~675.
    hold(session, 6, "DOWN", reason="big_pink_shelf_crouch")
    hold(session, 4, reason="big_pink_shelf_crouch")
    hold(session, 6, "DOWN", reason="big_pink_shelf_crouch")
    for _ in range(50):
        if session.state.samus_x <= 680:
            break
        hold(session, 1, "LEFT", reason="big_pink_mass_left")
    hold(session, 10, reason="big_pink_mass_left_settle")

    # Human f2110–2155: UP+RIGHT aim → A → RIGHT+A to lip.
    for _attempt in range(6):
        if _on_tunnel_lip(session.state):
            hold(session, 16, reason="big_pink_tunnel_lip_settle")
            return session.state
        _break_pose_lag(session, label="big_pink_lip_try")
        hold(session, 8, "UP", "RIGHT", reason="big_pink_lip_aim")
        hold(session, 10, "A", reason="big_pink_lip_prep")
        for _ in range(40):
            state = hold(session, 1, "RIGHT", "A", reason="big_pink_lip_jump")
            if _on_tunnel_lip(state):
                hold(session, 16, reason="big_pink_tunnel_lip_settle")
                return session.state
        for _ in range(16):
            hold(session, 1, reason="big_pink_lip_land")
        if session.state.samus_x > 730:
            for _ in range(25):
                hold(session, 1, "LEFT", reason="big_pink_lip_recenter")
            hold(session, 6, "DOWN", reason="big_pink_lip_recrouch")

    # Fallback: pre-Charge mass face + continuous RIGHT+A mount.
    hold(session, 20, "RIGHT", "B", reason="big_pink_mass_run")
    hold(session, 10, reason="big_pink_mass_settle")
    hold(session, 12, "LEFT", reason="big_pink_mass_brake")
    hold(session, 8, "A", reason="big_pink_mass_vertical")
    for _ in range(200):
        state = hold(session, 1, "RIGHT", "A", reason="big_pink_tunnel_mount")
        if _on_tunnel_lip(state):
            hold(session, 40, reason="big_pink_tunnel_lip_settle")
            return session.state
    raise TimeoutError(f"big_pink_to_ghz: missed morph-tunnel lip: {session.state}")


def _mass_to_ghz(session: ControllerSession) -> SuperMetroidState:
    """Mass / post-Charge return → corridor → green Super door → GHZ.

    Geometry: mass → tunnel lip → morph bomb-roll (human drops to y≈1685 in
    the lower corridor) → Super door pocket → GHZ.
    """
    _mass_to_tunnel_lip(session)

    state = session.state
    if not (state.samus_x >= 680 and state.samus_y <= 1650):
        raise TimeoutError(
            f"big_pink_to_ghz: not on tunnel lip: {session.state}"
        )

    # Morph roll through lower corridor (human f2230–2500: x715→936).
    ensure_morph(session)
    for frame in range(600):
        buttons = ("RIGHT", "X") if frame % 45 < 3 else ("RIGHT",)
        state = hold(session, 1, *buttons, reason="big_pink_bomb_roll")
        if state.samus_x >= 900:
            break
    else:
        raise TimeoutError(
            f"big_pink_to_ghz: lower bomb-roll stalled: {session.state}"
        )

    unmorph(session)
    for _ in range(160):
        state = hold(session, 1, "RIGHT", reason="big_pink_door_approach")
        if state.samus_x >= 930 and state.samus_y >= 1660:
            break
    else:
        raise TimeoutError(
            f"big_pink_to_ghz: missed green-door pocket: {session.state}"
        )

    hold(session, 12, reason="big_pink_door_settle")
    select_weapon(session, 2)
    # Human: Super from x936, walk right into GHZ.
    hold(session, 6, reason="big_pink_super_ready")
    hold(session, 3, "RIGHT", reason="big_pink_face_door")
    hold(session, 3, reason="big_pink_face_door_release")
    hold(session, 8, "X", reason="big_pink_green_door_super")
    hold(session, 50, reason="big_pink_green_door_fuse")
    for _ in range(300):
        state = hold(session, 1, "RIGHT", "B", reason="big_pink_enter_ghz")
        if state.room_id == ROOM_GHZ:
            break
    else:
        raise TimeoutError(
            f"big_pink_to_ghz: green door did not open: {session.state}"
        )
    return wait_ordinary_room(
        session, ROOM_GHZ, settle_frames=240, label="big_pink_to_ghz"
    )


def play_big_pink_to_ghz(
    session: ControllerSession, *, take_missile: bool = False,
) -> SuperMetroidState:
    """Natural Big Pink main-shaft anchor → Charge Beam → Green Hill Zone.

    Route (human-aligned where pure-stable):

    1. Descend to mass (optional missile pack brush).
    2. Bomb-drop to Charge Chozo, **R-angle** open, collect.
    3. Ordinary jump staircase return to grounded mass ledge.
    4. Lip climb + corridor / Super into GHZ.

    If Charge is already held, skips the Chozo detour.
    """
    require_room(session, ROOM_BIG_PINK, "big_pink_to_ghz")

    if session.state.collected_beams & CHARGE_BEAM_MASK:
        _descend_main_to_mass(session, take_missile=take_missile)
        return _mass_to_ghz(session)

    play_charge_beam_collect(session, take_missile=take_missile)
    play_charge_beam_return(session)
    return _mass_to_ghz(session)


def _descend_from_dachora_entry(session: ControllerSession, label: str) -> None:
    """Drop along the east wall, alternating between the gaps in the platforms."""
    require_room(session, ROOM_BIG_PINK, label)
    if session.state.selected_item:
        select_weapon(session, 0)

    # The floor below the east door leads west to the Charge shaft.
    ledges = (
        (824, 954, 963),
        (960, 925, 933),
        (1050, 950, 954),
        (1100, 935, 945),
        (1270, 952, 970),
        (1390, 953, 970),
        (1460, 550, 568),
        (1535, 550, 568),
    )
    for depth, left, right in ledges:
        for frame in range(440):
            state = session.state
            if state.samus_y >= depth:
                break
            steer = ("RIGHT",) if state.samus_x < left else ("LEFT",) if state.samus_x > right else ()
            fire = ("X",) if frame % 8 == 0 else ()
            hold(session, 1, *steer, *fire, reason=label)
        else:
            raise TimeoutError(f"{label}: missed depth {depth} at ({state.samus_x}, {state.samus_y})")


def play_dachora_entry_charge_to_ghz(
    session: ControllerSession, *, take_missile: bool = False,
) -> SuperMetroidState:
    """Descend Big Pink from Dachora and take Charge straight to Green Hill Zone."""
    label = "dachora_entry_to_charge"
    _descend_from_dachora_entry(session, label)
    state = play_big_pink_to_ghz(session, take_missile=take_missile)
    if not state.collected_beams & CHARGE_BEAM_MASK:
        raise RuntimeError(f"{label}: reached Green Hill Zone without Charge Beam")
    return state


def play_dachora_entry_charge_fast(
    session: ControllerSession, *, take_missile: bool = False, tas_drop: bool = False,
) -> SuperMetroidState:
    """Fast Big Pink Charge Beam from Dachora entry to Green Hill Zone (``0x9D19 -> 0x9E52``).

    Replaces the 4,039f scripted descent/collect/return with:
    1. No-damage beam drop down the east wall to ``y=1451`` (~286f).
    2. No-damage beam sprint west and shaft drop to the Charge entrance (~191f),
       optionally detouring into the lower-left alcove for the Missile pack.
    3. Single-bomb open of ``r105 col 43`` + roll into open ``col 46`` chute (~80f).
    4. No-damage beam drop, mid-run Chozo shot, and Charge collect (~116f) + 399f forced box.
    5. No-damage beam pit climb, morph-under ``col 43``, and upper-tunnel roll (~320f).
    6. Single Super Missile shot + arm-pump sprint into Green Hill Zone (~195f settled).
    """
    from super_metroid.routes.controller_common import (
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
    )
    from super_metroid.routes.kpdr.wave.searched import wait_message
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "charge_missile_fast" if take_missile else "charge_fast"
    require_room(session, ROOM_BIG_PINK, label)
    env = session.env
    if session.state.selected_item:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")

    leg1 = BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (551, 651), (720, 651), (863, 637), (950, 727),
            (945, 855), (938, 939), (952, 1140), (969, 1342), (966, 1451),
        ),
        chords=("R+B", "R+B+l", "R+B+A", "A", "D+A", "D", "L", "R", "-", "L+B", "L+B+A"),
        goal_x=(930, 985),
        goal_y=(1435, 1460),
        goal_grounded=True,
        chunk=3,
        width=180,
        per_cell=16,
        tube=80.0,
        max_frames=420,
        max_damage=20,
        energy_weight=25.0,
    )
    if tas_drop:
        from dataclasses import replace

        # Track the TAS down the east platforms and land upright. A morph
        # landing rolls through the next hallway at ball speed.
        leg1 = replace(
            leg1,
            guide=(
                (551, 652), (820, 652), (920, 650), (952, 745), (942, 921),
                (950, 962), (953, 1036), (954, 1210), (953, 1375), (951, 1452),
            ),
            chords=leg1.chords + ("R+B/R+B+l", "R+A", "L+A", "R+X", "L+X", "R+B+X", "L+B+X", "R+B+r"),
            goal_y=(1451, 1453),
            goal_grounded=True,
            no_damage=True,
            width=190,
            per_cell=20,
            tube=85,
            moonfall=True,
        )
    play_beam(session, leg1, label=f"{label}_l1")

    if take_missile:
        want_missiles = int(session.state.max_missiles) + 5
        leg2_m = BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(
                (session.state.samus_x, session.state.samus_y) if tas_drop else (955, 1451),
                (780, 1451), (645, 1448), (575, 1520),
                (588, 1595), (552, 1659),
            ),
            chords=("L+B", "L+B/L+B+l", "L+B+l", "L+B+r", "L+B+A", "L+A", "L", "R", "R+B", "D", "D+A", "A", "-"),
            goal="missiles",
            goal_items=want_missiles,
            goal_x=(530, 580),
            goal_y=(1635, 1685),
            chunk=3,
            width=220,
            per_cell=20,
            tube=88.0,
            max_frames=260,
            no_damage=True,
        )
        play_beam(session, leg2_m, label=f"{label}_l2_missile")
        wait_message(session, label=f"{label}_missile_fanfare", held=("RIGHT", "B"))
        leg2_post = BeamSpec(
            room=ROOM_BIG_PINK,
            guide=((552, 1659), (605, 1665), (672, 1689)),
            chords=("R+B", "R+B/R+B+l", "R+B+A", "R+A", "R", "A", "D", "D+A", "R+D", "L", "-"),
            goal_x=(655, 686),
            goal_y=(1670, 1695),
            goal_grounded=True,
            chunk=2,
            width=180,
            per_cell=18,
            tube=72.0,
            speed_weight=6.0,
            max_frames=140,
            no_damage=True,
        )
        play_beam(session, leg2_post, label=f"{label}_l2_post")
    else:
        leg2 = BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(
                (955, 1451), (780, 1451), (645, 1448), (610, 1520),
                (628, 1640), (672, 1689),
            ),
            chords=("L+B", "L+B+l", "L+B+r", "L+B+A", "L", "R", "R+B", "D", "D+A", "R+D", "-"),
            goal_x=(655, 686),
            goal_y=(1670, 1695),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=16,
            tube=72.0,
            max_frames=220,
            no_damage=True,
        )
        play_beam(session, leg2, label=f"{label}_l2")

    # Open the non-respawning 2-tile bomb block at r105 col 43, then roll into the open col 46 chute.
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(40):
        if read_room_tile_type(env, 105, 43) != 0xF or session.state.samus_x >= 676:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_push_bomb")
    if read_room_tile_type(env, 105, 43) == 0xF:
        bx = session.state.samus_x
        hold(session, 1, "LEFT", "X", reason=f"{label}_lay_bomb")
        for t in range(1, 75):
            if read_room_tile_type(env, 105, 43) != 0xF:
                break
            if t < 44:
                if session.state.samus_x > bx - 18:
                    hold(session, 1, "LEFT", reason=f"{label}_backoff")
                else:
                    hold(session, 1, reason=f"{label}_fuse")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_approach")
    for _ in range(80):
        if session.state.samus_y >= 1702:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_chute")

    leg3 = BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (744, 1705), (720, 1780), (685, 1900), (676, 1947),
            (645, 1915), (616, 1917),
        ),
        chords=("L", "L+B", "L+B+A", "L+A", "L+B+X", "L+X", "U", "U+L", "U+L+B", "A", "-", "R"),
        goal="beam",
        goal_items=CHARGE_BEAM_MASK,
        goal_x=(585, 665),
        goal_y=(1880, 1960),
        chunk=2,
        width=240,
        per_cell=20,
        tube=96.0,
        max_frames=180,
        no_damage=True,
    )
    play_beam(session, leg3, label=f"{label}_l3")
    wait_message(session, label=f"{label}_fanfare", held=("RIGHT", "B"))

    # Fast TAS-followed pit climb + beam tunnel/Super-door exit (~497f vs 557f).
    if tas_drop and session.state.super_missiles >= 1:
        from super_metroid.paths import TAS_SLICE_DIR
        from super_metroid.routes.skills.tas_follow import (
            LEGAL_TRACK_CHORDS,
            Finish,
            Follow,
            TasRoom,
            play_tas_room,
        )

        exit_slice = TAS_SLICE_DIR / "charge_exit_3273M" / "9D19.json"
        if exit_slice.exists():
            ref_exit = TasRoom.load_file(exit_slice).sanitized()
            ghz_cap = 0x10002 + 2 * (102 * 80 + 62)
            supers_cur = int(session.state.super_missiles)
            leg_tunnel = BeamSpec(
                room=ROOM_BIG_PINK,
                guide=((703, 1690), (676, 1689), (682, 1640), (688, 1611), (725, 1607), (785, 1618), (845, 1675)),
                chords=("L", "L+B", "A", "R+A", "R+B+A", "R+B", "R", "R+D", "D", "D+A", "U", "U+R", "U+R+B", "-"),
                goal_x=(835, 895),
                goal_y=(1665, 1685),
                goal_grounded=True,
                chunk=2,
                width=220,
                per_cell=20,
                tube=80.0,
                speed_weight=8.0,
                max_frames=165,
                max_drop=80,
                miss_cost=15.0,
                footing_quota=0.25,
                no_damage=True,
            )
            leg_door = BeamSpec(
                room=ROOM_BIG_PINK,
                guide=((835, 1675), (890, 1675), (960, 1675), (1008, 1675)),
                chords=("R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+X", "R+B+SE", "R+SE", "U+R+B", "U", "R", "X", "-"),
                goal="door",
                goal_x=(990, 1024),
                goal_y=(1655, 1685),
                chunk=2,
                width=180,
                per_cell=20,
                tube=64.0,
                speed_weight=10.0,
                max_frames=110,
                extra_frames=6,
                no_damage=True,
                watch=((ghz_cap, 0x1000), (0x09D2, 1), (0x09CA, 1), (0x0B64, 8)),
                reward=((0x09D2, 1, 2, 25.0), (ghz_cap, 0x1000, 8, 80.0), (ghz_cap, 0x1000, 0, 200.0)),
                goal_words=((0x09CA, 1, supers_cur - 1),),
            )
            try:
                play_tas_room(
                    session,
                    ref_exit,
                    (
                        Follow(goal=95, max_frames=135, width=140, per_cell=18, near=40.0, chords=LEGAL_TRACK_CHORDS, retries=((56.0, 220, 24),)),
                        Finish((leg_tunnel, leg_door), seeds=3, kept=4),
                    ),
                    dest=ROOM_GHZ,
                    label=f"{label}_tas_exit",
                    gap_weight=2.0,
                    door_limit=16,
                )
                if not (session.state.collected_beams & CHARGE_BEAM_MASK):
                    raise RuntimeError(f"{label}: reached Green Hill Zone without Charge Beam")
                return session.state
            except TimeoutError as exc:
                print(f"[{label}] TAS exit fallback: {exc}", flush=True)

    leg4a = BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (615, 1916), (665, 1876), (725, 1800), (741, 1712), (710, 1689),
        ),
        chords=("R+B", "R+B+A", "R+A", "A", "L+A", "L+B+A", "L", "R", "D+A", "D", "-"),
        goal_x=(675, 735),
        goal_y=(1670, 1695),
        goal_grounded=True,
        chunk=3,
        width=220,
        per_cell=18,
        tube=80.0,
        max_frames=180,
        max_drop=90,
        miss_cost=18.0,
        footing_quota=1.0,
        no_damage=True,
    )
    play_beam(session, leg4a, label=f"{label}_l4a")

    # Roll morphed under r103-104 col 43 to the left side of the shaft (x <= 678).
    if session.state.samus_x > 680:
        if not is_morph(session.state.pose):
            morph_pose_confirmed(session, label=f"{label}_under_morph")
        for _ in range(60):
            if session.state.samus_x <= 678:
                break
            hold(session, 1, "LEFT", reason=f"{label}_under")

    leg4b = BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (676, 1689), (682, 1640), (688, 1611), (725, 1607), (785, 1618), (842, 1675),
        ),
        chords=("L", "A", "R+A", "R+B+A", "R+B", "R", "R+D", "D", "D+A", "U", "U+R", "U+R+B", "-"),
        goal_x=(835, 895),
        goal_y=(1665, 1685),
        goal_grounded=True,
        chunk=3,
        width=200,
        per_cell=16,
        tube=72.0,
        max_frames=180,
        max_drop=80,
        miss_cost=15.0,
        footing_quota=0.25,
        no_damage=True,
    )
    play_beam(session, leg4b, label=f"{label}_l4b")

    # Stand cleanly, select Super Missile, fire 1 Super at the green hatch, arm-pump sprint into GHZ.
    for _ in range(25):
        if not is_morph(session.state.pose) and session.state.samus_y <= 1676:
            break
        hold(session, 1, "UP", "RIGHT", "B", reason=f"{label}_stand")
    supers_before = int(session.state.super_missiles)
    if tas_drop:
        fast_select_weapon(session, 2, label=f"{label}_select")
    else:
        select_weapon(session, 2)
    fired = False
    for fr in range(180):
        st = session.state
        if st.room_id == ROOM_GHZ or st.game_state != 8 or st.door_transition:
            state = wait_ordinary_room(session, ROOM_GHZ, settle_frames=240, label=label)
            if not (state.collected_beams & CHARGE_BEAM_MASK):
                raise RuntimeError(f"{label}: reached Green Hill Zone without Charge Beam")
            return state
        if not fired and st.super_missiles == supers_before:
            # Fire exactly 1 Super Missile while running right.
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_super")
            if session.state.super_missiles < supers_before:
                fired = True
            continue
        pump = (fr % 3 == 1)
        hold(session, 1, "RIGHT", "B", *(("L",) if pump else ()), reason=f"{label}_ghz_sprint")
    raise TimeoutError(f"{label}: green GHZ door did not open at ({session.state.samus_x},{session.state.samus_y})")


def play_dachora_entry_missile_charge_to_ghz(session: ControllerSession) -> SuperMetroidState:
    """Collect the lower Missile pack and Charge Beam on the way to Green Hill Zone."""
    return play_dachora_entry_charge_to_ghz(session, take_missile=True)


def play_dachora_entry_missile_charge_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast Big Pink lower Missile + Charge Beam to Green Hill Zone (PRKD v2)."""
    return play_dachora_entry_charge_fast(session, take_missile=True)


def play_dachora_entry_missile_charge_v5(session: ControllerSession) -> SuperMetroidState:
    """Keep both PRKD pickups with the TAS descent and a quick Super select."""
    return play_dachora_entry_charge_fast(session, take_missile=True, tas_drop=True)
