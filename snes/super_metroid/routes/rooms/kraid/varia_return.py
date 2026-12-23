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
from super_metroid.routes.rooms.rooms import (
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
    """PRKD Row 137 (0xA6A1 -> 0xA471): instant elevator exit, 1-Super crouch, beam under c20 + east door."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import fast_select_weapon
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE, ROOM_ZEELA
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_warehouse_to_zeela"
    env = session.env
    require_room(session, ROOM_WAREHOUSE, label)
    # 1. Leave the elevator pad the exact frame the elevator finishes rising (0x0E18 == 0).
    for _ in range(240):
        if read_wram_u16(env, 0x0E18) == 0 and session.state.pose != 155:
            break
        if read_wram_u16(env, 0x0E18) == 0:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_elev_leave")
        else:
            hold(session, 1, reason=f"{label}_elev_arrive")

    # 2. Sprint east while selecting Supers, crouch-fire 1 Super at r09 c15, cancel to beam immediately.
    s0 = session.state.super_missiles
    for f in range(80):
        st = session.state
        if st.super_missiles < s0:
            break
        if st.selected_item != 2:
            keys = ["RIGHT", "B"]
            if f % 2 == 0:
                keys.append("SELECT" if st.selected_item < 2 else "Y")
            hold(session, 1, *keys, reason=f"{label}_run_sel")
            continue
        if st.samus_x < 168:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
        elif st.pose not in (39, 40, 113, 114):
            hold(session, 1, "DOWN", reason=f"{label}_crouch")
        else:
            hold(session, 1, "DOWN", "X", reason=f"{label}_fire_s")
    if session.state.super_missiles >= s0:
        fast_select_weapon(session, 2, label=f"{label}_sel_fb")
        for _ in range(10):
            if session.state.super_missiles < s0:
                break
            hold(session, 1, "DOWN", "X", reason=f"{label}_fire_fb")
    if session.state.selected_item != 0:
        hold(session, 1, "DOWN", "Y", reason=f"{label}_beam")

    # 3. Morph/roll through r09 c15 as the Super lands, drop under c20 pillar.
    st = session.state
    blk = _door_tile(9, 15, 48)
    cap = _door_tile(6, 46, 48)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WAREHOUSE,
            guide=((st.samus_x, st.samus_y), (256, 153), (312, 165), (365, 225)),
            chords=("-", "R", "D", "U", "A", "R+B", "R+D", "R+U", "R+A", "R+B+A", "D+A", "R+D+A", "R+B+D+A"),
            goal="region",
            goal_x=(345, 415),
            goal_y=(195, 305),
            chunk=3,
            width=120,
            per_cell=16,
            jobs=24,
            tube=140.0,
            watch=((blk, 0x1000),),
            reward=((blk, 0x1000, 0, 180.0),),
            no_damage=True,
            max_frames=160,
        ),
        label=f"{label}_under",
    )

    # 4. Jump/wall-kick up onto the east ledge (y=155) and exit east to Zeela Room.
    st = session.state
    spec = BeamSpec(
        room=ROOM_WAREHOUSE,
        guide=((st.samus_x, st.samus_y), (425, 260), (445, 185), (495, 148), (620, 155), (745, 139)),
        chords=("-", "L", "R", "A", "U", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "R+X", "R+B+X", "R+A+X"),
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 168),
        chunk=3,
        width=140,
        per_cell=16,
        jobs=24,
        tube=130.0,
        watch=((cap, 0x1000),),
        reward=((cap, 0x1000, 0, 120.0),),
        no_damage=True,
        max_frames=260,
        max_drop=130,
        miss_cost=16.0,
        footing_quota=0.25,
    )
    return play_door_leg(session, (spec,), ROOM_ZEELA, label=f"{label}_door", keep=3)


def play_prkd_zeela_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 138 (0xA471 -> 0xA4DA): beam chute drop, 1-bomb mockball run-up, 1-jump ceiling door."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE_KIHUNTER, ROOM_ZEELA
    from super_metroid.routes.skills.beam import play_door_leg, with_pumps
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_zeela_to_kihunter"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)

    # 1. Beam-search the fastest 0-damage drop through (r10, c2) -> c6 chute -> bottom floor beside (r25, c6).
    b10 = _door_tile(10, 2, 32)
    st0 = session.state
    drop_spec = BeamSpec(
        room=ROOM_ZEELA,
        guide=((st0.samus_x, st0.samus_y), (40, 215), (105, 225), (105, 295), (84, 385), (86, 409)),
        chords=("-", "L", "R", "A", "D", "D+X", "R+B", "L+B", "R+D", "L+D", "D+A", "L+D+X", "R+D+X", "R+A", "L+A"),
        goal="region",
        goal_x=(82, 92),
        goal_y=(402, 414),
        chunk=2,
        width=180,
        per_cell=18,
        tube=96.0,
        speed_weight=8.0,
        watch=((b10, 0x1000),),
        reward=((b10, 0x1000, 0, 140.0),),
        no_damage=True,
        max_frames=165,
    )
    play_beam(session, drop_spec, label=f"{label}_drop")

    # 2. Lay 1 bomb beside (r25, c6) and unmorph/run left for the mockball runway while the fuse burns.
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_m2")
    if read_room_tile_type(env, 25, 6) != 0:
        for _ in range(15):
            if session.state.samus_x >= 85:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_to_c5")
        hold(session, 2, "RIGHT", "X", reason=f"{label}_bomb_c6")
        for f in range(45):
            st = session.state
            if not is_morph(st.pose) and st.pose not in (39, 40, 55, 56, 61, 62) and st.samus_x <= 42:
                break
            btns = ["LEFT", "B"]
            if (is_morph(st.pose) or st.pose in (39, 40, 55, 56, 61, 62)) and f % 2 == 0:
                btns.append("UP")
            hold(session, 1, *btns, reason=f"{label}_runup")

        # 3. Local lookahead for the fastest mockball/roll east through exploding (r25, c6) to x>=355.
        snap_ru = env.em.get_state()
        best_mb: tuple[int, tuple[int, int, int]] | None = None
        for wait0 in (0, 2, 4, 6, 8):
            for run_f in (14, 16, 18, 20):
                for d_hold in (2, 3, 4):
                    env.em.set_state(snap_ru)
                    env.data.update_ram()
                    probe = RolloutSession(env)
                    if wait0:
                        hold(probe, wait0, reason="p_w")
                    hold(probe, run_f, "RIGHT", "B", reason="p_r")
                    hold(probe, 1, "RIGHT", "B", "A", reason="p_j")
                    hold(probe, d_hold, "DOWN", reason="p_d")
                    hold(probe, 1, "A", reason="p_a")
                    hold(probe, 1, "DOWN", "RIGHT", reason="p_m")
                    for k in range(95):
                        pst = probe.state
                        if pst.samus_x >= 355:
                            if best_mb is None or probe.frame < best_mb[0]:
                                best_mb = (probe.frame, (wait0, run_f, d_hold))
                            break
                        if pst.vertical_direction == 0 and not is_morph(pst.pose) and k > 10:
                            break
                        hold(probe, 1, "RIGHT", reason="p_roll")
        env.em.set_state(snap_ru)
        env.data.update_ram()
        if best_mb is not None:
            wait0, run_f, d_hold = best_mb[1]
            if wait0:
                hold(session, wait0, reason=f"{label}_mb_w")
            hold(session, run_f, "RIGHT", "B", reason=f"{label}_mb_r")
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_mb_j")
            hold(session, d_hold, "DOWN", reason=f"{label}_mb_d")
            hold(session, 1, "A", reason=f"{label}_mb_a")
            hold(session, 1, "DOWN", "RIGHT", reason=f"{label}_mb_m")
            for _ in range(95):
                if session.state.samus_x >= 355:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_mb_roll")

    # 4. Fast beam climb straight up through the ceiling door (also handles fallback if mockball skipped).
    st = session.state
    b6 = _door_tile(25, 6, 32)
    cap = _door_tile(19, 23, 32)
    if st.samus_x >= 340:
        door_spec = BeamSpec(
            room=ROOM_ZEELA,
            guide=((st.samus_x, st.samus_y), (398, 405), (400, 330), (400, 275)),
            chords=(
                "-", "L", "R", "A", "U", "U+X", "U+A", "U+A+X",
                "R+U+X", "R+A", "L+A", "R+B", "R+B+A", "r+X", "r+A+X",
            ),
            goal="door",
            goal_x=(368, 432),
            goal_y=(240, 310),
            chunk=2,
            width=160,
            per_cell=20,
            tube=120.0,
            speed_weight=8.0,
            watch=((cap, 0x1000),),
            reward=((cap, 0x1000, 8, 220.0), (cap, 0x1000, 0, 380.0)),
            no_damage=True,
            max_frames=95,
        )
    else:
        door_spec = BeamSpec(
            room=ROOM_ZEELA,
            guide=((st.samus_x, st.samus_y), (120, 409), (260, 409), (394, 405), (398, 345), (400, 275)),
            chords=with_pumps((
                "-", "L", "R", "A", "U", "D", "R+B", "R+B+A",
                "D+A", "R+D+A", "R+B+D+A", "U+X", "R+U+X", "U+A", "U+A+X", "R+A", "L+A",
            )),
            goal="door",
            goal_x=(368, 432),
            goal_y=(240, 310),
            chunk=2,
            width=180,
            per_cell=18,
            tube=140.0,
            speed_weight=12.0,
            watch=((b6, 0x1000), (cap, 0x1000)),
            reward=((b6, 0x1000, 0, 140.0), (cap, 0x1000, 8, 180.0), (cap, 0x1000, 0, 320.0)),
            max_drop=64,
            miss_cost=12.0,
            footing_quota=0.2,
            no_damage=True,
            max_frames=240,
        )
    return play_door_leg(session, (door_spec,), ROOM_WAREHOUSE_KIHUNTER, label=f"{label}_door", keep=5)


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
    from super_metroid.routes.rooms.rooms import ROOM_BABY_KRAID, ROOM_WAREHOUSE_KIHUNTER
    from super_metroid.routes.rooms.tas_rooms import beam_first, without_select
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
        # Look ahead first: some entries (v10b R142) find no volley after a slow rise, and the
        # quick kill raises mid-fight. Then fight the Charge line from the entry instead.
        from super_metroid.ram import parse_env_state
        from super_metroid.routes.skills.race import RecordingRolloutSession

        # A healthy entry (E>=56) waits in the spike pit for the eye hit; that position can leave
        # no volley, or exit below E=145 (starving R154 Mt. Everest's -200f shinespark), while the
        # ledge rise (pit_eye=False) avoids spike damage and keeps E>=145.
        env = session.env
        snap_qk = env.em.get_state()
        best_qk: tuple[SuperMetroidState, list] | None = None
        for pit_eye in (True, False):
            cap = RecordingRolloutSession(env)
            try:
                qk_end = play_prkd_kraid_quick_kill(cap, label=f"{label}_look", pit_eye=pit_eye)
                qk_ok = True
            except RuntimeError:
                qk_ok = False
                qk_end = None
            env.em.set_state(snap_qk)
            env.data.update_ram()
            if qk_ok and qk_end is not None:
                cand = (qk_end, list(cap.actions))
                if best_qk is None or (qk_end.health >= 145 and best_qk[0].health < 145):
                    best_qk = cand
                if best_qk[0].health >= 145:
                    break
        if best_qk is not None:
            qk_end, qk_acts = best_qk
            if True:
                # Ensure grounded run-out into Varia Suit Room (unlocks R143 fast grounded pickup)
                # while preserving Kraid fight economy (E/M/S/PB) and frame count.
                if qk_end.vertical_direction != 0 or (qk_end.velocity_x + qk_end.momentum_x) < 1:
                    sill_idx: int | None = None
                    snap_sill = None
                    for idx, act in enumerate(qk_acts):
                        env.step(act)
                        env.data.update_ram()
                        s_cur = parse_env_state(env)
                        if (
                            idx > 900
                            and s_cur.room_id == ROOM_KRAID
                            and s_cur.game_state == 8
                            and s_cur.samus_x >= 440
                            and s_cur.samus_y <= 398
                            and s_cur.vertical_direction == 0
                            and s_cur.health >= qk_end.health
                            and s_cur.missiles >= qk_end.missiles
                            and s_cur.super_missiles >= qk_end.super_missiles
                            and s_cur.power_bombs >= qk_end.power_bombs
                        ):
                            sill_idx = idx + 1
                            snap_sill = env.em.get_state()
                            break
                    best_tail: tuple[float, list] | None = None
                    if sill_idx is not None and snap_sill is not None:
                        for sf in (0, 1, 2):
                            for bk in (0, 2, 4):
                                env.em.set_state(snap_sill)
                                env.data.update_ram()
                                tail = RecordingRolloutSession(env)
                                for k in range(60):
                                    st_t = tail.state
                                    if st_t.room_id == ROOM_VARIA or st_t.game_state != 8 or st_t.door_transition:
                                        break
                                    if k == sf:
                                        btns = ["RIGHT", "B", "X"]
                                    elif sf < k <= sf + bk:
                                        btns = ["LEFT", "B"]
                                    else:
                                        btns = ["RIGHT", "B"] + (["L"] if st_t.pose in (9, 11) else [])
                                    hold(tail, 1, *btns, reason=f"{label}_sill_out")
                                for _ in range(280):
                                    st_t = hold(tail, 1, "RIGHT", "B", reason=f"{label}_varia_carry")
                                    if st_t.room_id == ROOM_VARIA and st_t.game_state == 8 and not st_t.door_transition:
                                        break
                                st_t = tail.state
                                tot_f = sill_idx + tail.frame
                                if (
                                    st_t.room_id == ROOM_VARIA
                                    and st_t.game_state == 8
                                    and not st_t.door_transition
                                    and st_t.vertical_direction == 0
                                    and st_t.health >= qk_end.health
                                    and st_t.missiles >= qk_end.missiles
                                    and st_t.super_missiles >= qk_end.super_missiles
                                    and st_t.power_bombs >= qk_end.power_bombs
                                    and tot_f <= len(qk_acts) + 4
                                ):
                                    spd = st_t.velocity_x + st_t.momentum_x
                                    sc = float(tot_f) - 4.0 * spd
                                    if best_tail is None or sc < best_tail[0]:
                                        best_tail = (sc, list(tail.actions))
                    env.em.set_state(snap_qk)
                    env.data.update_ram()
                    if best_tail is not None and sill_idx is not None:
                        qk_acts = qk_acts[:sill_idx] + best_tail[1]
                for act in qk_acts:
                    session.step(act, label)
                return session.state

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


def play_kraid_candidates(env: Any, *, max_candidates: int = 2) -> list[tuple[str, Any, bytes]]:
    """Multi-exit provider for R142 Kraid: races ``pit_eye=True`` vs ``pit_eye=False`` quick-kills."""
    import numpy as np
    from super_metroid.combat.kraid import play_prkd_kraid_quick_kill
    from super_metroid.routes.skills.race import RecordingRolloutSession

    snap = env.em.get_state()
    out: list[tuple[str, Any, bytes]] = []
    seen_ram: set[bytes] = set()
    for tag, pit_eye in (("pit_eye", True), ("ledge_rise", False))[:max_candidates]:
        env.em.set_state(snap)
        env.data.update_ram()
        rec = RecordingRolloutSession(env)
        try:
            st = play_prkd_kraid_quick_kill(rec, label=f"prkd_kraid_{tag}", pit_eye=pit_eye)
        except (RuntimeError, TimeoutError):
            continue
        ram_b = np.asarray(env.get_ram()).tobytes()
        if ram_b in seen_ram:
            continue
        seen_ram.add(ram_b)
        acts = np.asarray(rec.actions, dtype=np.int8)
        label = f"kraid:{tag}({len(acts)}f,E{st.health}/M{st.missiles}/S{st.super_missiles}/PB{st.power_bombs})"
        out.append((label, acts, env.em.get_state()))
    if not out:
        env.em.set_state(snap)
        env.data.update_ram()
        rec = RecordingRolloutSession(env)
        play_prkd_kraid_to_varia(rec)
        out.append(("kraid:default", np.asarray(rec.actions, dtype=np.int8), env.em.get_state()))
    env.em.set_state(snap)
    env.data.update_ram()
    return out


def _wait_varia_box_held(session: ControllerSession, *, label: str) -> None:
    """Close Varia message box on first accepted frame, then hold LEFT+B through suit anim (pose=37)."""
    def _u16(addr: int) -> int:
        ram = session.env.get_ram()
        return int(ram[addr]) | (int(ram[addr + 1]) << 8)

    for _ in range(720):
        if _u16(0x0A42) != 0xE695:
            break
        hold(session, 1, "A", reason=f"{label}_box")
    else:
        raise TimeoutError(f"{label}: Varia message box never closed: {session.state}")
    for _ in range(360):
        if _u16(0x0A42) == 0xE695:
            return
        hold(session, 1, "LEFT", "B", reason=f"{label}_suit_left")
    raise TimeoutError(f"{label}: Varia suit sequence never ended: {session.state}")


def play_prkd_varia_collect_and_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 143 (0xA6E2 -> 0xA59F): fast Varia pickup, LEFT+B suit exit (pose=37), fast west door."""
    from super_metroid.routes.skills.beam import chord, play_door_leg, with_pumps

    label = "prkd_varia_collect"
    require_room(session, ROOM_VARIA, label)
    if session.state.selected_item:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")

    env = getattr(session, "env", None)
    def _u16(addr: int) -> int:
        ram = env.get_ram()
        return int(ram[addr]) | (int(ram[addr + 1]) << 8)

    # Fast grounded pickup search (22f on running-right entry); spinning entries use BeamSpec (37f).
    if env is not None and hasattr(env, "em") and session.state.vertical_direction == 0:
        a_rb, a_rbl = chord("R+B"), chord("R+B+l")
        a_rba, a_rbx, a_rbax = chord("R+B+A"), chord("R+B+X"), chord("R+B+A+X")
        snap = env.em.get_state()
        best_g: tuple[int, int, int, int, int] | None = None
        try:
            for sf in range(0, 10):
                for js in (-1, 0, 2, 4, 6, 8):
                    for jl in ((0,) if js < 0 else (4, 8)):
                        for par in (0, 1):
                            env.em.set_state(snap)
                            lim = best_g[0] if best_g is not None else 35
                            for f in range(lim):
                                jmp = js >= 0 and js <= f < js + jl
                                sht = f == sf
                                vd = _u16(0x0B36)
                                if jmp and sht:
                                    act = a_rbax
                                elif jmp:
                                    act = a_rba
                                elif sht:
                                    act = a_rbx
                                elif vd == 0 and (f & 1) == par:
                                    act = a_rbl
                                else:
                                    act = a_rb
                                env.step(act)
                                if _u16(0x09A4) & VARIA_MASK:
                                    best_g = (f + 1, sf, js, jl, par)
                                    break
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_g is not None:
            gf, sf, js, jl, par = best_g
            for f in range(gf + 3):
                if session.state.collected_items & VARIA_MASK:
                    break
                jmp = js >= 0 and js <= f < js + jl
                sht = f == sf
                if jmp and sht:
                    act = a_rbax
                elif jmp:
                    act = a_rba
                elif sht:
                    act = a_rbx
                elif session.state.vertical_direction == 0 and (f & 1) == par:
                    act = a_rbl
                else:
                    act = a_rb
                session.step(act, reason=f"{label}_fast_grab")

    if not (session.state.collected_items & VARIA_MASK):
        st = session.state
        pickup_spec = BeamSpec(
            room=ROOM_VARIA,
            guide=((st.samus_x, st.samus_y), (80, 128), (112, 140)),
            chords=with_pumps(("-", "R", "R+B", "X", "R+X", "R+B+X", "A", "R+A", "R+B+A", "R+B+A+X", "L")),
            goal="item",
            goal_items=VARIA_MASK,
            goal_x=(0, 255),
            goal_y=(0, 255),
            chunk=2,
            width=220,
            per_cell=28,
            tube=64.0,
            speed_weight=16.0,
            max_frames=120,
            extra_frames=0,
            watch=((_door_tile(9, 7, 16), 1),),
        )
        play_beam(session, pickup_spec, label=label)

    _wait_varia_box_held(session, label=label)

    # Fast pedestal exit from pose=37 facing left, carrying LEFT+B into Kraid Room.
    if env is not None and hasattr(env, "em"):
        a_lb, a_lbl = chord("L+B"), chord("L+B+l")
        a_lba, a_lbx, a_lbax = chord("L+B+A"), chord("L+B+X"), chord("L+B+A+X")
        snap_ps = env.em.get_state()
        best_ex: tuple[int, int, int, int, int] | None = None
        try:
            for j0 in range(9, 15):
                for jl in (4, 5, 6, 7, 8):
                    for sf in (5, 6, 7, 8, 10):
                        for par in (0, 1):
                            env.em.set_state(snap_ps)
                            lim = best_ex[0] if best_ex is not None else 62
                            for f in range(lim):
                                vd = _u16(0x0B36)
                                jmp = j0 <= f < j0 + jl
                                sht = f == sf
                                if jmp and sht:
                                    act = a_lbax
                                elif jmp:
                                    act = a_lba
                                elif sht:
                                    act = a_lbx
                                elif vd == 0 and (f & 1) == par:
                                    act = a_lbl
                                else:
                                    act = a_lb
                                env.step(act)
                                if _u16(0x0998) != 8:
                                    best_ex = (f + 1, j0, jl, sf, par)
                                    break
        finally:
            env.em.set_state(snap_ps)
            env.data.update_ram()
        if best_ex is not None:
            df, j0, jl, sf, par = best_ex
            for f in range(df + 4):
                st = session.state
                if st.room_id == ROOM_KRAID or st.game_state != 8 or st.door_transition:
                    break
                vd = int(st.vertical_direction)
                jmp = j0 <= f < j0 + jl
                sht = f == sf
                if jmp and sht:
                    act = a_lbax
                elif jmp:
                    act = a_lba
                elif sht:
                    act = a_lbx
                elif vd == 0 and (f & 1) == par:
                    act = a_lbl
                else:
                    act = a_lb
                session.step(act, reason="prkd_varia_fast_exit")
            for _ in range(240):
                st = session.state
                if int(st.room_id) == ROOM_KRAID and int(st.game_state) == 8:
                    return st
                hold(session, 1, "LEFT", "B", reason="prkd_varia_door_carry")

    st2 = session.state
    cap = _door_tile(6, 1, 16)
    exit_spec = BeamSpec(
        room=ROOM_VARIA,
        guide=((st2.samus_x, st2.samus_y), (88, 128), (44, 134), (8, 139)),
        chords=with_pumps(("-", "L", "L+B", "L+A", "L+B+A", "X", "L+X", "L+B+X", "L+A+X", "L+B+A+X", "A")),
        goal="door",
        goal_x=(0, 80),
        goal_y=(80, 190),
        chunk=2,
        width=200,
        per_cell=26,
        tube=64.0,
        speed_weight=16.0,
        max_frames=160,
        extra_frames=0,
        watch=((cap, 0x1000),),
        reward=((cap, 0x1000, 8, 90.0), (cap, 0x1000, 0, 160.0)),
    )
    return play_door_leg(session, (exit_spec,), ROOM_KRAID, label="prkd_varia_exit", keep=5)


def play_prkd_zeela_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 148 (0xA471 -> 0xA6A1): fast roll west to r25 c6, bomb, tight climb to Warehouse door."""
    from super_metroid.routes.controller_common import is_morph, read_room_tile_type
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_zeela_return"
    require_room(session, 0xA471, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Fast-roll west through the 1-tile tunnel (r25) to c=7 (x~120) beside bomb block (r25, c6).
    st = session.state
    west_spec = BeamSpec(
        room=0xA471,
        guide=((st.samus_x, st.samus_y), (355, 409), (240, 409), (120, 409)),
        chords=(
            "-", "L", "R", "A", "D", "U", "L+B", "L+B/L+B+l", "L+A", "L+B+A",
            "D+A", "L+D", "L+D+A", "L+B+D", "L+B+D+A",
        ),
        goal="region",
        goal_x=(114, 126),
        goal_y=(402, 414),
        watch=((0x0B42, 1), (0x0B46, 1), (0x0A1C, 1)),
        speed_weight=28.0,
        chunk=2,
        width=220,
        per_cell=24,
        tube=96.0,
        max_frames=140,
        extra_frames=0,
    )
    play_beam(session, west_spec, label=f"{label}_west")

    # 2. Lay bomb immediately on frame 0 and push left against (r25, c6) until it breaks.
    if read_room_tile_type(session.env, 25, 6) != 0:
        if not is_morph(session.state.pose):
            for f in range(16):
                if is_morph(session.state.pose):
                    break
                hold(session, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_morph")
        hold(session, 2, "LEFT", "X", reason=f"{label}_bomb0")
        for f in range(95):
            if read_room_tile_type(session.env, 25, 6) == 0:
                break
            hold(session, 1, "LEFT", *(("X",) if f == 55 else ()), reason=f"{label}_wait_bomb")

    # 3. Climb straight from c7/c6 up the shaft, breaking (r10, c2) with Wave, and out the Warehouse door.
    st = session.state
    shot_blk = _door_tile(10, 2, 32)
    door_cap = _door_tile(6, 1, 32)
    spec = BeamSpec(
        room=0xA471,
        guide=(
            (st.samus_x, st.samus_y),
            (90, 383),
            (98, 320),
            (103, 268),
            (80, 232),
            (60, 215),
            (41, 178),
            (17, 138),
        ),
        chords=(
            "-", "L", "R", "A", "U", "X", "U+L", "U+R",
            "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "U+X", "U+A", "U+A+X", "L+X", "L+B+X", "L+A+X", "L+B+A+X",
            "L+U+X", "R+U+X", "L+r+X", "L+r+A+X",
        ),
        goal="door",
        goal_x=(0, 48),
        goal_y=(90, 170),
        chunk=2,
        width=240,
        per_cell=26,
        tube=96.0,
        speed_weight=10.0,
        max_frames=185,
        extra_frames=0,
        watch=((shot_blk, 0x1000), (door_cap, 0x1000)),
        reward=((shot_blk, 0x1000, 0, 260.0), (door_cap, 0x1000, 8, 180.0), (door_cap, 0x1000, 0, 340.0)),
        max_drop=64,
        miss_cost=20.0,
        footing_quota=0.2,
    )
    return play_door_leg(session, (spec,), 0xA6A1, label=label, settle_frames=280, keep=5)


def play_prkd_warehouse_east_to_boyon(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 149 (0xA6A1 -> 0xCF80): break r9 c15 with 1 Super on the run, roll through, exit west."""
    from super_metroid.routes.controller_common import fast_select_weapon, read_room_tile_type
    from super_metroid.routes.rooms.tourian.searched import _runs_west
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_warehouse_east_to_boyon"
    require_room(session, 0xA6A1, label)
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    # Select Supers while sprinting west, fire 1 Super at x<=540, cancel back to beam immediately
    # so Samus runs west during the Super's flight instead of braking and waiting 60f idle.
    s0 = session.state.super_missiles
    for f in range(110):
        st = session.state
        if st.super_missiles < s0:
            break
        if st.selected_item != 2:
            keys = ["LEFT", "B"]
            if f % 2 == 0:
                keys.append("SELECT" if st.selected_item < 2 else "Y")
            hold(session, 1, *keys, reason=f"{label}_run_sel")
        elif st.samus_x > 540:
            hold(session, 1, "LEFT", "B", reason=f"{label}_run_west")
        elif st.vertical_direction != 0 or st.samus_y < 148:
            hold(session, 1, "LEFT", "B", reason=f"{label}_land_west")
        else:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_fire_s")
    if session.state.super_missiles >= s0:
        fast_select_weapon(session, 2, label=f"{label}_sel_fb")
        for _ in range(10):
            if session.state.super_missiles < s0:
                break
            hold(session, 1, "LEFT", "X", reason=f"{label}_fire_fb")
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_back")
    st = session.state
    blk = _door_tile(9, 15, 48)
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
            "L+B", "L+B/L+B+l", "L+A", "L+B+A", "D+A", "L+D", "L+D+A", "L+B+D+A",
            "L+X", "L+B+X", "L+A+X", "L+B+A+X",
        ),
        goal="door",
        goal_x=(0, 48),
        goal_y=(90, 170),
        chunk=3,
        width=240,
        per_cell=26,
        tube=140.0,
        max_frames=360,
        extra_frames=4,
        watch=((blk, 0x1000), (_door_tile(6, 1, 48), 0x1000)),
        reward=((blk, 0x1000, 0, 180.0), (_door_tile(6, 1, 48), 0x1000, 0, 120.0)),
    )
    return play_door_leg(session, (spec,), 0xCF80, label=label, settle_frames=280, keep=12, ready=_runs_west)
