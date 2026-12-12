"""Post-Varia return hops (K3 exit → Kraid → … → Business for K4).

First natural door after Varia PLM: Varia Suit Room left blue door back into
Kraid's Room. Continuous tip ends mid-item pose (~81); this hop recovers to
standing, opens the blue door, and spin-pushes left through the transition.
"""

from __future__ import annotations

from super_metroid.combat.kraid import VARIA_MASK
from super_metroid.policy import StateRequirement
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    require_state,
    select_weapon,
    unmorph,
    wait_item_box,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import (
    ITEM_VARIA,
    ROOM_KRAID,
    ROOM_KRAID_EYE,
    ROOM_VARIA,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam

# Samus's state handler: it leaves "normal" for the suit sequence and comes back
# on the first frame the pad is read again.
_EXIT_CHORDS = ("-", "L", "L+B", "L+A", "L+B+A", "X", "L+X", "L+B+X", "A")


def _door_tile(row: int, col: int, width: int) -> int:
    """Level-data word of a block; its top nibble reads 0 once a door cap is gone."""
    return 0x10002 + 2 * (row * width + col)


def _left_exit(room: int, guide: tuple[tuple[int, int], ...], tile: int, goal_y: tuple[int, int]) -> BeamSpec:
    """Search the shot that opens a left blue door and the run into it."""
    return BeamSpec(
        room=room, guide=guide, chords=_EXIT_CHORDS, goal="door", goal_x=(0, 80), goal_y=goal_y,
        chunk=3, width=160, per_cell=24, tube=64.0, max_frames=600,
        watch=((tile, 0x1000),), reward=((tile, 0x1000, 0, 60.0),), smooth=True,
    )


# Shoot the Chozo's orb and touch it. The block under the orb tells shot seats apart.
_VARIA_PICKUP = BeamSpec(
    room=ROOM_VARIA, guide=((40, 139), (80, 128), (112, 140)), goal="item", goal_items=VARIA_MASK,
    chords=("-", "R", "R+B", "X", "R+X", "R+B+X", "A", "R+A", "R+B+A", "L", "L+X"),
    goal_x=(0, 255), goal_y=(0, 255), chunk=3, width=200, per_cell=30, tube=80.0,
    max_frames=600, watch=((_door_tile(9, 7, 16), 1),), smooth=True,
)

_VARIA_EXIT = _left_exit(
    ROOM_VARIA, ((120, 136), (80, 128), (40, 136), (8, 139)), _door_tile(6, 1, 16), (80, 200),
)
_KRAID_EXIT = _left_exit(
    ROOM_KRAID,
    ((480, 395), (430, 395), (390, 420), (300, 427), (180, 427), (110, 415), (60, 395), (8, 395)),
    _door_tile(22, 1, 32), (300, 440),
)

_STANDING = frozenset({1, 2, 5, 6, 9, 10})
_BAD_AIR = frozenset({81, 164, 0, 155})


def _recover_standing(session: ControllerSession, *, timeout: int = 400) -> None:
    """Leave post-item / mid-air lock poses and land on the Varia floor."""
    unmorph(session)
    for index in range(timeout):
        st = session.state
        if (
            st.pose in _STANDING
            and st.velocity_y == 0
            and st.samus_y >= 130
        ):
            return
        phase = index % 24
        if st.pose in _BAD_AIR or st.pose in (137, 138):
            if phase < 4:
                hold(session, 1, "A", reason="varia_recover_jump")
            elif phase < 12:
                # Nudge right so we do not pin against the left door while locked.
                hold(session, 1, "RIGHT", reason="varia_recover_nudge")
            else:
                hold(session, 1, reason="varia_recover_idle")
            continue
        if phase < 3:
            hold(session, 1, "A", reason="varia_recover_jump")
        elif phase < 10:
            hold(session, 1, "RIGHT", reason="varia_recover_nudge")
        else:
            hold(session, 1, reason="varia_recover_idle")
    raise TimeoutError(
        f"varia_to_kraid: recover standing failed: {session.state}"
    )


def play_varia_collect_prompt(session: ControllerSession) -> SuperMetroidState:
    """Collect Varia, close its box as soon as the game allows, return with control.

    Both waits are forced: the box ignores buttons while the jingle plays, then the
    suit sequence holds Samus. Tapping A finds the first accepted frame.
    """
    label = "varia_collect_prompt"
    require_room(session, ROOM_VARIA, label)
    select_weapon(session, 0)
    play_beam(session, _VARIA_PICKUP, label=label)
    picked = session.frame
    closed = wait_item_box(session, label=label)
    print(
        f"[{label}] forced waits: message box {closed - picked}f, suit sequence {session.frame - closed}f",
        flush=True,
    )
    return session.state


def play_varia_to_kraid_searched(session: ControllerSession) -> SuperMetroidState:
    """Varia Suit Room left door by beam search from the live seat: no staging."""
    require_room(session, ROOM_VARIA, "varia_to_kraid_searched")
    select_weapon(session, 0)
    play_beam(session, _VARIA_EXIT, label="varia_to_kraid_searched")
    return wait_ordinary_room(
        session, ROOM_KRAID, settle_frames=240, label="varia_to_kraid_searched",
        x_range=(350, 560), y_range=(300, 450), min_settle_frame=12,
    )


def play_kraid_to_eye_searched(session: ControllerSession) -> SuperMetroidState:
    """Dead Kraid's room, right door to left door, by beam search: no staging."""
    require_room(session, ROOM_KRAID, "kraid_to_eye_searched")
    select_weapon(session, 0)
    play_beam(session, _KRAID_EXIT, label="kraid_to_eye_searched")
    return wait_ordinary_room(
        session, ROOM_KRAID_EYE, settle_frames=340, label="kraid_to_eye_searched",
        x_range=(300, 560), y_range=(300, 450), min_settle_frame=12,
    )


def play_varia_to_kraid(session: ControllerSession) -> SuperMetroidState:
    """Exit Varia Suit Room left into Kraid's Room (post-collect return).

    Expects ordinary gameplay in ``0xA6E2`` with Varia already collected
    (continuous tip endpoint or pure post-collect state). Controller-dev until
    composed on continuous ``--to varia`` prefix as a SpineHop.
    """
    require_state(
        session,
        StateRequirement(
            room_id=ROOM_VARIA,
            game_states=frozenset({8}),
            collected_items_mask=ITEM_VARIA,
        ),
        "varia_to_kraid",
    )
    _recover_standing(session)

    # Stay mid-room so door shots clear the left shell without pin-knockback.
    for _ in range(50):
        x = session.state.samus_x
        if 95 <= x <= 130:
            break
        hold(
            session,
            1,
            "RIGHT" if x < 95 else "LEFT",
            reason="varia_center",
        )
    hold(session, 8, reason="varia_center_settle")

    try:
        select_weapon(session, 0)
    except RuntimeError:
        pass

    # Face left, open the blue door with standing beam shots.
    hold(session, 8, "LEFT", reason="varia_face_left")
    hold(session, 6, reason="varia_face_release")
    for _ in range(4):
        hold(session, 4, "X", reason="varia_door_shot")
        hold(session, 18, reason="varia_door_fuse")

    # Spin-push through. Walk-only often pin-locks pose 138 on the door lip.
    for _ in range(360):
        state = hold(session, 1, "LEFT", "B", "A", reason="varia_exit_spin")
        if state.room_id == ROOM_KRAID:
            break
        # Knockback against the lip: brief recover then resume spin.
        if state.pose in (137, 138) and state.samus_x <= 60:
            hold(session, 4, reason="varia_lip_release")
            hold(session, 3, "RIGHT", reason="varia_lip_backoff")
            hold(session, 4, "X", reason="varia_lip_reshot")
            hold(session, 12, reason="varia_lip_fuse")
    else:
        raise TimeoutError(
            f"varia_to_kraid: did not reach 0x{ROOM_KRAID:04X}: {session.state}"
        )

    # Varia left door lands on the right side of Kraid's Room (~x 450+).
    return wait_ordinary_room(
        session,
        ROOM_KRAID,
        settle_frames=240,
        label="varia_to_kraid",
        x_range=(350, 560),
        y_range=(300, 450),
        min_settle_frame=12,
    )


def play_kraid_to_eye_return(session: ControllerSession) -> SuperMetroidState:
    """Left-door return from Kraid's Room to the Eye Door Room (post-Varia).

    Controller-dev reverse hop from a continuous-like post-Varia re-entry on
    the right side of Kraid's Room. Not continuous evidence until composed
    after pure green + planner graph promote.

    Geometry note (SM-K4-06E): this left hatch is a gray/blue shell that opens
    with standing beams, but the transition trigger does **not** fire on the
    natural floor band (y≈400–427). Prior 06B–06D pins (pose 82/138, x≈37,
    door_transition=0) were floor-lip stalls. After opening the door, the exit
    must **jump-enter** through the elevated Y band (~140–380) — floor spin
    alone never transitions.
    """
    require_state(
        session,
        StateRequirement(room_id=ROOM_KRAID, game_states=frozenset({8})),
        "kraid_to_eye_return",
    )
    # Keep both the explicit room guard and the ordinary-gameplay requirement
    # visible at this boundary for pure probes and future entry tightening.
    require_room(session, ROOM_KRAID, "kraid_to_eye_return")
    select_weapon(session, 0)

    # Stage mid-left of the arena (not on the lip) for standing door shots.
    for _ in range(150):
        state = hold(session, 1, "LEFT", reason="kraid_return_approach")
        if state.samus_x <= 160:
            break
    else:
        raise TimeoutError(
            f"kraid_to_eye_return: left door approach timed out: {session.state}"
        )
    hold(session, 12, reason="kraid_return_approach_settle")
    # Small right backoff so shots clear the shell without walking into it.
    hold(session, 10, "RIGHT", reason="kraid_return_lip_backoff")
    unmorph(session)
    hold(session, 8, "LEFT", reason="kraid_return_face_left")
    hold(session, 6, reason="kraid_return_release")
    # Standing beam only (mirror varia_to_kraid) — do not hold LEFT while
    # firing or Samus walks into the closed shell.
    for _ in range(6):
        hold(session, 4, "X", reason="kraid_return_door_shot")
        hold(session, 14, reason="kraid_return_door_fuse")

    # Jump-enter through the elevated trigger band. Floor walk/spin pins at
    # x≈37–85 with door_transition=0 even after the shell is open.
    for index in range(900):
        phase = index % 30
        if phase < 4:
            state = hold(session, 1, "LEFT", "A", reason="kraid_return_jump")
        elif phase < 10:
            state = hold(
                session, 1, "LEFT", "A", "B", reason="kraid_return_jump_spin"
            )
        elif phase < 14:
            state = hold(session, 1, "X", reason="kraid_return_reshot")
        else:
            state = hold(session, 1, "LEFT", "B", reason="kraid_return_run")
        if state.room_id == ROOM_KRAID_EYE:
            break
        if state.door_transition:
            for _ in range(80):
                state = hold(session, 1, reason="kraid_return_transition")
                if (
                    state.room_id == ROOM_KRAID_EYE
                    and state.door_transition == 0
                ):
                    break
            if state.room_id == ROOM_KRAID_EYE:
                break
        if state.pose in (137, 138) and state.samus_x <= 80:
            hold(session, 4, reason="kraid_return_lip_release")
            hold(session, 4, "RIGHT", reason="kraid_return_lip_backoff")
            hold(session, 4, "X", reason="kraid_return_lip_reshot")
            hold(session, 12, reason="kraid_return_lip_fuse")
    else:
        raise TimeoutError(
            f"kraid_to_eye_return: left eye-door exit timed out: {session.state}"
        )
    return wait_ordinary_room(
        session,
        ROOM_KRAID_EYE,
        settle_frames=340,
        label="kraid_to_eye_return",
        x_range=(300, 560),
        y_range=(300, 450),
        min_settle_frame=12,
    )


def play_prkd_warehouse_to_zeela(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 137 (0xA6A1 -> 0xA471): elevator arrive, 1-Super crouch+morph under stack, Hi-Jump east to Zeela."""
    from super_metroid.routes.controller_common import ensure_beam_ready, fast_select_weapon, hold_until, morph_pose_confirmed, stand_fully
    from super_metroid.routes.kpdr.rooms import ROOM_WAREHOUSE, ROOM_ZEELA
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_warehouse_to_zeela"
    require_room(session, ROOM_WAREHOUSE, label)
    for _ in range(300):
        if session.state.pose != 155:
            break
        hold(session, 1, reason=f"{label}_elev_arrive")

    # 1. Open only the bottom Super block (1 Super) and morph-roll under the upper two.
    ensure_beam_ready(session, label=label)
    hold_until(session, lambda s: s.samus_x >= 168, "RIGHT", "B", timeout=120, reason=f"{label}_run")
    hold(session, 10, reason=f"{label}_brake")
    hold(session, 10, "DOWN", reason=f"{label}_crouch")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s0 = session.state.super_missiles
    for _ in range(10):
        if session.state.super_missiles < s0:
            break
        hold(session, 1, "DOWN", "X", reason=f"{label}_fire_s")
    hold(session, 36, "DOWN", reason=f"{label}_open_wait")
    fast_select_weapon(session, 0, label=f"{label}_beam")
    morph_pose_confirmed(session, label=f"{label}_morph")
    hold_until(session, lambda s: s.samus_x >= 349, "RIGHT", timeout=180, reason=f"{label}_roll")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)

    # 2. Hi-Jump from the lower pit up onto the east ledge and exit east to Zeela Room.
    st = session.state
    spec = BeamSpec(
        room=ROOM_WAREHOUSE,
        guide=((st.samus_x, st.samus_y), (445, 290), (455, 195), (520, 145), (650, 139), (745, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+B+X", "R+A+X"),
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 165),
        chunk=3,
        width=160,
        jobs=24,
        tube=115,
        no_damage=True,
        max_frames=320,
        max_drop=120,
        miss_cost=16,
        footing_quota=0.25,
    )
    return play_door_leg(session, (spec,), ROOM_ZEELA, label=f"{label}_door", keep=3)


def play_prkd_zeela_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 138 (0xA471 -> 0xA4DA): morph-bomb descent (Wave+Spazer safe) + ceiling door."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        moonwalk_steer,
        morph_pose_confirmed,
        read_room_tile_type,
        stand_fully,
    )
    from super_metroid.routes.kpdr.rooms import ROOM_WAREHOUSE_KIHUNTER, ROOM_ZEELA

    label = "prkd_zeela_to_kihunter"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)
    for _ in range(40):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_land")

    # 1. Morph-bomb r10 c2 (x=40) and drop to y >= 176.
    morph_pose_confirmed(session, label=f"{label}_m1")
    for f in range(180):
        st = session.state
        if st.samus_y >= 176:
            break
        if read_room_tile_type(env, 10, 2) == 0:
            btn = ("LEFT",) if st.samus_x > 41 else (("RIGHT",) if st.samus_x < 39 else ())
            hold(session, 1, *btn, reason=f"{label}_d1")
        elif not (37 <= st.samus_x <= 43):
            hold(session, 1, "LEFT" if st.samus_x > 40 else "RIGHT", reason=f"{label}_a1")
        elif f % 52 == 0:
            hold(session, 2, "X", reason=f"{label}_b1")
        else:
            hold(session, 1, reason=f"{label}_w1")

    # 2. Roll into col 6 (x=104) chute and land on r21 c6 (y~331).
    for _ in range(220):
        st = session.state
        if st.samus_y >= 325 and st.vertical_direction == 0:
            break
        btn = ("RIGHT",) if st.samus_x < 103 else (("LEFT",) if st.samus_x > 107 else ())
        hold(session, 1, *btn, reason=f"{label}_c1")

    # 3. Drop 1 morph bomb at c5..6 (x=96..104) to break r22 and drop to bottom floor (y >= 390).
    for f in range(180):
        st = session.state
        if st.samus_y >= 390:
            break
        if st.samus_x > 102:
            hold(session, 1, "LEFT", reason=f"{label}_a2")
        elif f % 52 == 0:
            hold(session, 2, "LEFT", "X", reason=f"{label}_b2")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_w2")

    # 4. Bomb through row-25 bomb blocks and roll east to x >= 376.
    bomb_cd = 0
    for _ in range(420):
        st = session.state
        if st.samus_x >= 376:
            break
        col_ahead = min(31, (st.samus_x + 10) // 16)
        if read_room_tile_type(env, 25, col_ahead) in (0x8, 0xC, 0xF) and bomb_cd <= 0:
            hold(session, 2, "RIGHT", "X", reason=f"{label}_b3")
            bomb_cd = 52
        else:
            if bomb_cd > 0:
                bomb_cd -= 1
            hold(session, 1, "RIGHT", reason=f"{label}_r3")

    # 5. Stand under ceiling door (c23..26, r16..19), open cap and climb into 0xA4DA.
    from super_metroid.routes.skills.beam import play_door_leg

    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    st = session.state
    cap = _door_tile(19, 23, 32)
    door_spec = BeamSpec(
        room=ROOM_ZEELA,
        guide=((st.samus_x, st.samus_y), (400, 340), (400, 275)),
        chords=("-", "L", "R", "A", "U+X", "U+A", "U+A+X", "L+A", "R+A", "L+X", "R+X"),
        goal="door",
        goal_x=(368, 432),
        goal_y=(240, 310),
        chunk=3,
        width=120,
        jobs=24,
        tube=95,
        watch=((cap, 0x1000),),
        reward=((cap, 0x1000, 0, 80.0),),
        no_damage=True,
        max_frames=180,
    )
    return play_door_leg(session, (door_spec,), ROOM_WAREHOUSE_KIHUNTER, label=f"{label}_door", keep=3)


def play_prkd_kihunter_to_baby_kraid(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 139 (0xA4DA -> 0xA521): Sniq any% TAS-follow down-shot chute (409f), with low-HP farm fallback."""
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        ensure_beam_ready,
        morph_pose_confirmed,
        read_room_tile_type,
        stand_fully,
    )
    from super_metroid.routes.kpdr.rooms import ROOM_BABY_KRAID, ROOM_WAREHOUSE_KIHUNTER
    from super_metroid.routes.kpdr.tas_rooms import beam_first, without_select
    from super_metroid.routes.skills.tas_follow import Follow, TasRoom, play_tas_room

    label = "prkd_kihunter_to_baby_kraid"
    env = session.env
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, label)

    # Fast path when healthy (E >= 28): follow Sniq any% 3653M (down-shots r12 c23 shot block
    # and drops mid-air into the chute, clearing damageless in ~407-448f vs 623f old bomb path).
    tas_slice = TAS_SLICE_DIR / "prkd_auto" / "r139_A4DA_A521.json"
    if session.state.health >= 28 and tas_slice.exists():
        import json

        try:
            data = json.loads(tas_slice.read_text(encoding="utf-8"))
            rows = [dict(zip(data["fields"], row)) for row in data["frames"]]
            ref = TasRoom.from_rows(ROOM_WAREHOUSE_KIHUNTER, rows)
            ref = beam_first(without_select(ref), session.state.selected_item)
            play_tas_room(
                session,
                ref,
                (
                    Follow(
                        width=96,
                        per_cell=16,
                        max_frames=260,
                        stall=70,
                        retries=((28.0, 160, 20),),
                    ),
                ),
                dest=ROOM_BABY_KRAID,
                label=f"{label}_tas",
            )
            return session.state
        except TimeoutError as exc:
            print(f"[{label}] TAS follow failed ({exc}); falling back to beam chute", flush=True)

    ensure_beam_ready(session, label=label)
    for _ in range(60):
        if session.state.vertical_direction == 0 and session.state.samus_y >= 168:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_land")

    # 1. If E < 28, run east killing Kihunters to farm E >= 28 for Baby Kraid Room,
    # then return to the c23 chute (x=376).
    if session.state.health < 28:
        watch = (
            ((0x09C2, 4), (0x09CA, 1))
            + tuple((0x0F8C + 0x40 * s, 1) for s in (0, 2, 4, 6))
            + tuple((0x0F9E + 0x40 * s, 64) for s in (0, 2, 4, 6))
        )
        reward = (
            tuple((0x0F8C + 0x40 * s, 1, 0, 70.0) for s in (0, 2, 4, 6))
            + ((0x09C2, 20, 1, 140.0), (0x09C2, 20, 2, 300.0), (0x09C2, 20, 3, 480.0), (0x09C2, 20, 4, 640.0))
        )
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_WAREHOUSE_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (320, 171), (460, 171), (590, 171)),
                chords=("-", "L", "R", "A", "X", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "L+X", "U+X", "R+A+X", "L+A+X", "R+B+X", "L+B+X"),
                goal_x=(280, 660),
                goal_y=(100, 178),
                goal_words=((0x09C2, 28, 1),),
                chunk=4,
                width=220,
                jobs=24,
                tube=140,
                watch=watch,
                reward=reward,
                no_damage=True,
                max_frames=380,
            ),
            label=f"{label}_farm_e",
        )
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WAREHOUSE_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (376, 171)),
            chords=("-", "L", "R", "A", "X", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "L+X", "L+B+X", "R+B+X"),
            goal_x=(364, 388),
            goal_y=(158, 178),
            goal_grounded=True,
            chunk=4,
            width=140,
            jobs=24,
            tube=140,
            no_damage=True,
            max_frames=220,
        ),
        label=f"{label}_to_chute",
    )

    # 2. Morph-bomb r12 c23 (x=376) and drop down c23 -> c22 shaft to y >= 380.
    morph_pose_confirmed(session, label=f"{label}_morph")
    for f in range(220):
        st = session.state
        if st.samus_y >= 310:
            break
        if read_room_tile_type(env, 12, 23) == 0:
            btn = ("LEFT",) if st.samus_x > 378 else (("RIGHT",) if st.samus_x < 374 else ())
            hold(session, 1, *btn, reason=f"{label}_drop1")
        elif not (372 <= st.samus_x <= 380):
            hold(session, 1, "LEFT" if st.samus_x > 376 else "RIGHT", reason=f"{label}_align")
        elif f % 52 == 0:
            hold(session, 2, "X", reason=f"{label}_bomb")
        else:
            hold(session, 1, reason=f"{label}_wait")
    for _ in range(180):
        st = session.state
        if st.samus_y >= 385 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_shaft")
    for _ in range(180):
        st = session.state
        if st.samus_x >= 440:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll_e")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    return beam_door_exit(
        session, ROOM_BABY_KRAID, "RIGHT", label=label, shoot_y=(352, 412), keep_y=395,
        allowed_rooms=(ROOM_WAREHOUSE_KIHUNTER, ROOM_BABY_KRAID),
    )


def play_prkd_kraid_to_varia(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 142 (0xA59F -> 0xA6E2): lag-reduced Phase-1 quick-kill (3S+1M/4S), or Charge fallback when S<3."""
    from super_metroid.combat.kraid import (
        KRAID_EYE_HIT,
        KRAID_FUNCTION,
        KRAID_MOUTH_ATTACK,
        KRAID_PHASE_ONE_THINKING,
        KraidStrategy,
        _leave_over_rear_lip,
        body_hp,
        kraid_defeated,
        play_prkd_kraid_quick_kill,
    )
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.skills.beam import sweep_drops

    label = "prkd_kraid_to_varia"
    require_room(session, ROOM_KRAID, label)

    st0 = session.state
    if st0.super_missiles >= 4 or (st0.super_missiles >= 3 and st0.missiles >= 1):
        return play_prkd_kraid_quick_kill(session, label=label)

    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    for _ in range(60):
        if session.state.samus_x >= 63:
            break
        hold(session, 1, "RIGHT", "X", reason=f"{label}_ledge")
    for _ in range(1500):
        if read_wram_u16(session.env, KRAID_FUNCTION) == KRAID_PHASE_ONE_THINKING:
            break
        hold(session, 1, "X", reason=f"{label}_cue")
    else:
        raise RuntimeError(f"{label}: Kraid cue never came")

    if False:
        pass
    else:
        # 0-ammo Charge+Wave+Ice+Spazer kill: two 300-HP hits in Phase 1 (1000 -> 400),
        # then beam-searched Charge finish in Phase 2 (400 -> 0).
        hold(session, 16, "X", reason=f"{label}_eye_delay")
        for f in range(55):
            keys = (["A"] if f < 8 else []) + (["X"] if f < 12 or f >= 14 else [])
            hold(session, 1, *keys, reason=f"{label}_eye_shot")
        hold(session, 38, "X", reason=f"{label}_c1_wait")
        for f in range(16):
            keys = (["A"] if f < 7 else []) + (["X"] if f < 8 or f >= 10 else [])
            hold(session, 1, *keys, reason=f"{label}_c1")
        hold(session, 52, "X", reason=f"{label}_c2_wait")
        for f in range(16):
            keys = (["A"] if f < 7 else []) + (["X"] if f < 7 or f >= 9 else [])
            hold(session, 1, *keys, reason=f"{label}_c2")
        for _ in range(420):
            if read_wram_u16(session.env, KRAID_FUNCTION) == 0xAEC4:
                break
            hold(session, 1, "X", reason=f"{label}_p2_rise")
        # Phase 2a: land one 300-HP Charged Shot (400 -> 100 HP) from the belly spikes.
        st = session.state
        p2_chords = (
            "-", "L", "R", "A", "X", "r",
            "R+B", "L+B", "R+A", "L+A", "R+X", "L+X", "A+X",
            "r+X", "R+r+X", "R+A+X", "L+A+X", "r+A", "r+A+X", "R+r+A+X",
        )
        play_beam(
            session,
            BeamSpec(
                room=ROOM_KRAID,
                guide=((st.samus_x, st.samus_y), (185, 315), (230, 262)),
                chords=p2_chords,
                goal_x=(24, 480),
                goal_y=(80, 440),
                goal_words=((0x0F8C, 200, 0),),
                chunk=4,
                width=240,
                jobs=24,
                tube=260,
                watch=((0x0F8C, 100), (KRAID_FUNCTION, 1), (0x0CD0, 15), (0x18A8, 4)),
                reward=(
                    (0x0CD0, 15, 1, 25.0),
                    (0x0CD0, 15, 2, 55.0),
                    (0x0CD0, 15, 3, 90.0),
                    (0x0CD0, 15, 4, 135.0),
                    (0x0F8C, 100, 3, 280.0),
                    (0x0F8C, 100, 2, 480.0),
                    (0x0F8C, 100, 1, 780.0),
                    (0x0F8C, 100, 0, 1600.0),
                    (KRAID_FUNCTION, 1, KRAID_EYE_HIT, 140.0),
                    (KRAID_FUNCTION, 1, KRAID_MOUTH_ATTACK, 180.0),
                ),
                energy_weight=2.0,
                max_damage=95,
                max_frames=850,
            ),
            label=f"{label}_p2_hit1",
        )
        # Phase 2b: finish the last 100 HP with Charge+Wave (Wave pierces Kraid's claws to open his eye).
        if body_hp(session.state) > 0:
            st = session.state
            head_x = max(140, min(360, int(st.enemy0_x) - 75))
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_KRAID,
                    guide=((st.samus_x, st.samus_y), (head_x, 215)),
                    chords=p2_chords,
                    goal_x=(24, 480),
                    goal_y=(80, 440),
                    goal_words=((0x0F8C, 1, 0),),
                    chunk=4,
                    width=220,
                    jobs=24,
                    tube=260,
                    watch=((0x0F8C, 100), (KRAID_FUNCTION, 1), (0x0CD0, 15), (0x18A8, 4)),
                    reward=(
                        (0x0CD0, 15, 1, 25.0),
                        (0x0CD0, 15, 2, 55.0),
                        (0x0CD0, 15, 3, 90.0),
                        (0x0CD0, 15, 4, 135.0),
                        (0x0F8C, 100, 0, 1600.0),
                        (KRAID_FUNCTION, 1, KRAID_EYE_HIT, 140.0),
                        (KRAID_FUNCTION, 1, KRAID_MOUTH_ATTACK, 180.0),
                    ),
                    energy_weight=2.0,
                    max_damage=115,
                    max_frames=850,
                ),
                label=f"{label}_p2_kill",
            )

    if body_hp(session.state) != 0:
        raise RuntimeError(f"{label}: Kraid survived with HP={body_hp(session.state)}")
    sweep_drops(session, label=label, exit_x=427)
    for _ in range(KraidStrategy().boss_bit_grace_frames):
        if kraid_defeated(session.env):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_boss_bit")
    else:
        raise RuntimeError(f"{label}: Kraid boss bit did not set")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam_exit")
    return _leave_over_rear_lip(session, label)


def play_prkd_varia_collect_and_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 143 (0xA6E2 -> 0xA59F): collect Varia Suit and exit west back to Kraid's Room."""
    play_varia_collect_prompt(session)
    return play_varia_to_kraid_searched(session)


def play_prkd_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 147 (0xA4DA -> 0xA471): Hi-Jump onto IBJ ledge, IBJ up c23, roll west and bomb floor hatch."""
    from super_metroid.routes.controller_common import hold_until, morph_pose_confirmed

    label = "prkd_kihunter_return"
    require_room(session, 0xA4DA, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    hold_until(session, lambda s: s.samus_x <= 363, "LEFT", "B", timeout=90, reason=f"{label}_app")
    hold(session, 6, reason=f"{label}_brake")
    hold(session, 22, "A", reason=f"{label}_hj_up")
    hold(session, 20, "RIGHT", "A", reason=f"{label}_hj_ledge")
    for _ in range(40):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 315:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_land")
    morph_pose_confirmed(session, label=f"{label}_morph")
    hold_until(session, lambda s: s.samus_x >= 379 and s.samus_y >= 295, "RIGHT", timeout=45, reason=f"{label}_align")
    bomb_frames = {0, 1, 45, 46}
    for k in range(1, 24):
        bf = 45 + k * 26
        bomb_frames.add(bf)
        bomb_frames.add(bf + 1)
    for _ in range(3):
        hold(session, 10, reason=f"{label}_ibj_settle")
        for f in range(520):
            if session.state.samus_y <= 185:
                break
            hold(session, 1, *(("X",) if f in bomb_frames else ()), reason=f"{label}_ibj")
        if session.state.samus_y <= 185:
            break
        for _ in range(40):
            if session.state.samus_y >= 295 and session.state.vertical_direction == 0:
                break
            hold(session, 1, reason=f"{label}_ibj_fall")
        hold_until(session, lambda s: s.samus_x >= 379, "RIGHT", timeout=45, reason=f"{label}_realign")
    if session.state.samus_y > 185:
        raise TimeoutError(f"{label}: IBJ climb failed: {session.state}")

    hold_until(session, lambda s: s.samus_x <= 150 and s.samus_y >= 180, "LEFT", timeout=190, reason=f"{label}_roll")
    for f in range(360):
        st = session.state
        if st.room_id == 0xA471 and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != 0xA4DA or st.door_transition:
            hold(session, 1, reason=f"{label}_settle")
        elif st.samus_x > 148:
            hold(session, 1, "LEFT", reason=f"{label}_hl")
        elif st.samus_x < 142:
            hold(session, 1, "RIGHT", reason=f"{label}_hr")
        else:
            hold(session, 1, "X" if f % 40 < 2 else "DOWN", reason=f"{label}_hb")
    raise TimeoutError(f"{label}: Zeela room did not settle: {session.state}")


def play_prkd_zeela_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 148 (0xA471 -> 0xA6A1): roll west from Kihunter hatch, bomb r25 c6, climb to Warehouse door."""
    from super_metroid.routes.controller_common import ensure_morph, is_morph, read_room_tile_type
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_zeela_return"
    require_room(session, 0xA471, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if not is_morph(session.state.pose):
        ensure_morph(session)
    # Roll west to c=7 (x~120) beside the bomb block at (r=25, c=6).
    for _ in range(180):
        st = session.state
        if st.samus_x <= 122 and st.samus_y >= 400:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll")
    # Bomb (r=25, c=6) to open the vertical shaft at c=6.
    for f in range(160):
        if read_room_tile_type(session.env, 25, 6) == 0:
            break
        hold(session, 1, *(("X",) if f % 40 == 0 else ()), reason=f"{label}_bomb")
    # Roll into c=6 (x~104), unmorph, then beam-search up the shaft and out the top-left door.
    for _ in range(40):
        if session.state.samus_x <= 108:
            break
        hold(session, 1, "LEFT", reason=f"{label}_enter_c6")
    unmorph(session)
    st = session.state
    spec = BeamSpec(
        room=0xA471,
        guide=(
            (st.samus_x, st.samus_y),
            (104, 330),
            (104, 240),
            (88, 219),
            (40, 219),
            (40, 139),
            (8, 139),
        ),
        chords=(
            "-", "L", "R", "A", "U", "X",
            "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "U+X", "U+A+X", "L+X", "L+B+X", "L+A+X", "L+B+A+X",
        ),
        goal="door",
        goal_x=(0, 48),
        goal_y=(90, 170),
        chunk=3,
        width=220,
        per_cell=30,
        tube=96.0,
        max_frames=600,
        watch=((_door_tile(10, 2, 32), 0x1000), (_door_tile(6, 1, 32), 0x1000)),
        reward=((_door_tile(10, 2, 32), 0x1000, 0, 120.0), (_door_tile(6, 1, 32), 0x1000, 0, 80.0)),
        max_drop=48,
        miss_cost=40.0,
        footing_quota=0.25,
        smooth=True,
    )
    return play_door_leg(session, (spec,), 0xA6A1, label=label, settle_frames=280)


def play_prkd_warehouse_east_to_boyon(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 149 (0xA6A1 -> 0xCF80): break r9 c15 with 1 Super from east ledge, roll through, exit west."""
    from super_metroid.routes.controller_common import fast_select_weapon, read_room_tile_type
    from super_metroid.routes.kpdr.tourian.searched import _runs_west
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_warehouse_east_to_boyon"
    require_room(session, 0xA6A1, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    for _ in range(120):
        if session.state.samus_x <= 530:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_run_west")
    hold(session, 15, reason=f"{label}_brake")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s0 = session.state.super_missiles
    for _ in range(10):
        if session.state.super_missiles < s0:
            break
        hold(session, 1, "LEFT", "X", reason=f"{label}_fire_s")
    for _ in range(45):
        if read_room_tile_type(session.env, 9, 15) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_s")
    fast_select_weapon(session, 0, label=f"{label}_beam_back")
    st = session.state
    spec = BeamSpec(
        room=0xA6A1,
        guide=(
            (st.samus_x, st.samus_y),
            (400, 155),
            (315, 155),
            (250, 155),
            (180, 139),
            (80, 139),
            (8, 139),
        ),
        chords=(
            "-", "L", "R", "A", "D", "U", "X",
            "L+B", "L+A", "L+B+A", "D+A", "L+D", "L+D+A", "L+B+D+A",
            "L+X", "L+B+X", "L+A+X", "L+B+A+X",
        ),
        goal="door",
        goal_x=(0, 48),
        goal_y=(90, 170),
        chunk=3,
        width=240,
        per_cell=30,
        tube=140.0,
        max_frames=450,
        watch=((_door_tile(6, 1, 48), 0x1000),),
        reward=((_door_tile(6, 1, 48), 0x1000, 0, 80.0),),
        smooth=True,
    )
    return play_door_leg(session, (spec,), 0xCF80, label=label, settle_frames=280, keep=12, ready=_runs_west)
