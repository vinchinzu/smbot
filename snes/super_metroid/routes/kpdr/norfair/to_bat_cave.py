"""Bubble Mountain climb: mid-left entry → top-right Super door → Bat Cave.

Phase ladder (docs/tasks/SM-K4.4-PHASE-LADDER.md / HARD_ROOM_SPLITS):
  A lower-left multi-hop → mid pin · A.5 mid re-pin · B+C+D mid loop
  (lip launch + right-structure climb) · E Super door.

Product path is :func:`play_bubble_to_bat_cave` (session only). Dev handoffs
and Phase-C capture live on separate helpers — never on the product API.

Layering (bottom → top)::

  skills.policies.bubble_to_bat
        ↑
  skills.geometry / walljump / runway / door
        ↑
  _to_bat_cave_mid (mid loop)
        ↑
  this product hop module
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from super_metroid.ram import (
    BOMBS_MASK,
    MORPH_BALL_MASK,
    GameplayPhase,
    SuperMetroidState,
    read_bank7e_wram,
)
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    fast_select_weapon,
    hold,
    is_morph,
    morph_pose_confirmed,
    require_room,
    select_weapon,
    signed_vertical_velocity,
    stand_fully,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.door import top_super_door
from super_metroid.routes.skills.geometry import (
    BubblePhaseStop,
    BubbleTrack,
    ClimbTrack,
    avoid_wrong_door,
    is_stand_pin_pose,
    is_true_ground,
    new_climb_track,
    on_launch_lip,
    on_mid_iso_pin,
    on_right_shelf,
    on_save_runway,
    phase_c_usable_right_contact,
    phase_d_near_top,
    phase_d_top_band,
    track_state,
)
from super_metroid.routes.skills.policies import bubble_to_bat as P
from super_metroid.routes.runtime import ControllerSession

# Phase ladder public aliases (k4 / tests).
BUBBLE_PHASE_C_X_MIN = P.BUBBLE_PHASE_C_X_MIN
BUBBLE_PHASE_C_Y_MAX = P.BUBBLE_PHASE_C_Y_MAX
BUBBLE_PHASE_C_Y_MIN = P.BUBBLE_PHASE_C_Y_MIN
BUBBLE_PHASE_D_X = P.BUBBLE_PHASE_D_X
BUBBLE_PHASE_D_Y = P.BUBBLE_PHASE_D_Y

ROOM_BAT_CAVE = P.EXIT_ROOM_ID
ROOM_BUBBLE = P.ROOM_ID

MidStart = Literal["launch", "climb"]


def _new_track(
    session: ControllerSession,
    *,
    dump_phase_c: Path | str | None = None,
    stop_at_phase_c: bool = False,
) -> ClimbTrack:
    """Product-local alias for :func:`new_climb_track`."""
    return new_climb_track(
        session,
        label="bubble_to_bat_cave",
        dump_phase_c=dump_phase_c,
        stop_at_phase_c=stop_at_phase_c,
    )


# ---------------------------------------------------------------------------
# Thin hop-local wrappers (historical bubble_* names for tests / probes)
# ---------------------------------------------------------------------------


def bubble_is_true_ground(st: SuperMetroidState, *, max_vy: int = 1) -> bool:
    return is_true_ground(st, poses=P.TRUE_GROUND, max_vy=max_vy)


def bubble_is_stand_pin_pose(st: SuperMetroidState, *, max_vy: int = 1) -> bool:
    return is_stand_pin_pose(st, poses=P.STAND_PIN, max_vy=max_vy)


def bubble_on_mid_iso_pin(st: SuperMetroidState) -> bool:
    return on_mid_iso_pin(st, P)


def bubble_on_launch_lip(st: SuperMetroidState) -> bool:
    return on_launch_lip(st, P)


def bubble_on_right_shelf(st: SuperMetroidState) -> bool:
    return on_right_shelf(st, P)


def bubble_on_save_runway(st: SuperMetroidState) -> bool:
    return on_save_runway(st, P)


def bubble_phase_c_usable_right_contact(st: SuperMetroidState) -> bool:
    return phase_c_usable_right_contact(st, P)


def bubble_phase_d_top_band(st: SuperMetroidState) -> bool:
    return phase_d_top_band(st, P)


def bubble_phase_d_near_top(st: SuperMetroidState, slack: int = 40) -> bool:
    return phase_d_near_top(st, P, slack=slack)


def bubble_track_state(
    session: ControllerSession, track: ClimbTrack, state: SuperMetroidState
) -> None:
    track_state(session, track, state, P)


def bubble_avoid_wrong_door(
    session: ControllerSession, track: ClimbTrack, state: SuperMetroidState
) -> bool:
    return avoid_wrong_door(session, track, state, P)


# ---------------------------------------------------------------------------
# Phase helpers (lower / repin / door). Mid is one call in _to_bat_cave_mid.
# ---------------------------------------------------------------------------


def bubble_land_and_prepare(
    session: ControllerSession,
    track: ClimbTrack,
    *,
    land_frames: int = 40,
) -> None:
    """Land settle + unmorph + beam select. Shorter land for climb/door handoff."""
    label = track.label
    require_room(session, ROOM_BUBBLE, label)

    # Land: if already mid-iso pin class (isolation source), break immediately
    # with |vy|≤2 — a full 40f idle settle from vy≈1 drifts left/down off the
    # save-door platform (x~69 y~427) and forces a failed lower re-climb.
    for _ in range(land_frames):
        state = hold(session, 1, reason=f"{label}_land")
        if bubble_on_mid_iso_pin(state):
            break
        if state.velocity_y == 0 and state.pose in P.STANDING_POSES:
            break
    unmorph(session)
    select_weapon(session, 0)
    track.max_x = max(track.max_x, session.state.samus_x)
    track.min_y = min(track.min_y, session.state.samus_y)


def _bubble_fire_or_mid_pin(state: SuperMetroidState) -> bool:
    """Lower success pin: save fire solid (R16), not mid-iso float.

    Mid-iso float ~(100,365) falls onto the solid lip and steals the fire
    path. Only stop lower when grounded on the save runway (not lip).
    """
    return bubble_on_save_runway(state) and not bubble_on_launch_lip(state)


def bubble_lower_to_mid_pin(session: ControllerSession, track: ClimbTrack) -> None:
    """Phase A (R5): lower-left ledge multi-hop → save fire seat / mid pin."""
    label = track.label

    if _bubble_fire_or_mid_pin(session.state):
        track.mid_reached = True
        bubble_track_state(session, track, session.state)
        return

    # 1a: walk onto lower-left floor shelf (solid place-grid band ~y651).
    for frame in range(140):
        state = session.state
        if state.room_id != ROOM_BUBBLE:
            break
        bubble_track_state(session, track, state)
        if _bubble_fire_or_mid_pin(state):
            track.mid_reached = True
            break
        if bubble_avoid_wrong_door(session, track, state):
            continue
        if state.pose in (137, 138):
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_floor_kb")
            continue
        if state.samus_x >= P.FLOOR_SHELF_X and bubble_is_true_ground(state):
            break
        if frame % 12 < 3:
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_floor_shot")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_floor_walk")
    for _ in range(20):
        state = hold(session, 1, reason=f"{label}_floor_settle")
        bubble_track_state(session, track, state)
        if bubble_is_true_ground(state):
            break
        if state.pose in (137, 138):
            hold(session, 1, "A", reason=f"{label}_floor_kb_clear")

    # 1b: multi-hop along left-column shelves to save fire seat (R16).
    shelf_i = 0
    for frame in range(P.LOWER_FRAMES):
        state = session.state
        if state.room_id != ROOM_BUBBLE:
            break
        bubble_track_state(session, track, state)
        if _bubble_fire_or_mid_pin(state):
            track.mid_reached = True
            break
        if bubble_avoid_wrong_door(session, track, state):
            continue
        if state.pose in (137, 138):
            for _ in range(8):
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_lower_kb")
            continue
        if state.pose in (27, 28):
            hold(session, 1, "UP", reason=f"{label}_lower_unmorph")
            continue

        x = state.samus_x
        y = state.samus_y
        if x > 250 and y > P.MID_Y:
            hold(session, 1, "LEFT", "B", reason=f"{label}_lower_cavity")
            continue

        shelves = P.LOWER_SHELVES
        while (
            shelf_i < len(shelves) - 1
            and y <= shelves[shelf_i][1] + 12
            and abs(x - shelves[shelf_i][0]) < 40
        ):
            shelf_i += 1
        tx, ty = shelves[shelf_i]

        grounded = bubble_is_true_ground(state)
        if grounded and y > ty + 20:
            for _ in range(8):
                hold(session, 1, "A", reason=f"{label}_lower_charge")
            if x < tx - 10:
                dir_h = "RIGHT"
            elif x > tx + 10:
                dir_h = "LEFT"
            else:
                dir_h = "RIGHT" if x < 115 else "LEFT"
            hop = 28 if (y - ty) > 80 else 36
            for _ in range(hop):
                state = hold(
                    session, 1, dir_h, "B", "A", reason=f"{label}_lower_hop"
                )
                bubble_track_state(session, track, state)
                if state.room_id != ROOM_BUBBLE:
                    break
                if _bubble_fire_or_mid_pin(state):
                    track.mid_reached = True
                    break
            if track.mid_reached or state.room_id != ROOM_BUBBLE:
                break
            continue

        if grounded and y <= ty + 20:
            if abs(x - tx) > 8:
                dir_h = "RIGHT" if x < tx else "LEFT"
                hold(session, 1, dir_h, "B", reason=f"{label}_lower_align")
            else:
                hold(session, 1, reason=f"{label}_lower_idle")
            # R16: solid on final fire shelf counts even before pose settle.
            if _bubble_fire_or_mid_pin(state):
                track.mid_reached = True
                break
            continue

        if x < tx - 5:
            dir_h = "RIGHT"
        elif x > tx + 5:
            dir_h = "LEFT"
        else:
            dir_h = "LEFT" if x > 120 else "RIGHT"
        hold(session, 1, dir_h, "B", "A", reason=f"{label}_lower_air")


def bubble_mid_repin(session: ControllerSession, track: ClimbTrack) -> None:
    """Phase A.5 (R3): standing mid re-pin before open-loop launch.

    R16: save-runway / fire-window solid is a valid pin — do **not** walk right
    toward mid-iso and steal the max-left fire seat.
    """
    label = track.label
    stand_lo, stand_hi = P.MID_STAND_X

    for frame in range(P.MID_REPIN_FRAMES):
        state = session.state
        if state.room_id != ROOM_BUBBLE:
            break
        bubble_track_state(session, track, state)
        if bubble_phase_d_top_band(state):
            track.top_reached = True
            track.standing_mid_pinned = True
            break
        # R16: already on fire solid / save runway → hand off to mid launch.
        if bubble_on_save_runway(state) and not bubble_on_launch_lip(state):
            track.standing_mid_pinned = True
            track.mid_reached = True
            break
        if bubble_avoid_wrong_door(session, track, state):
            continue
        if state.pose in (137, 138):
            for _ in range(10):
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_repin_kb")
            continue

        x = state.samus_x
        y = state.samus_y
        if x > P.CAVITY_X_MAX and y > P.TOP_Y:
            hold(session, 1, "LEFT", "B", reason=f"{label}_repin_cap")
            continue

        if bubble_on_mid_iso_pin(state):
            for _ in range(4):
                state = hold(session, 1, reason=f"{label}_repin_settle")
                bubble_track_state(session, track, state)
            if state.room_id == ROOM_BUBBLE and bubble_on_mid_iso_pin(state):
                track.standing_mid_pinned = True
                track.mid_reached = True
                break
            continue

        if y > P.MID_Y + 10:
            if state.velocity_y == 0 and state.pose in P.TRUE_GROUND:
                dir_h = "RIGHT" if x < 140 else "LEFT"
                for _ in range(10):
                    hold(session, 1, "A", reason=f"{label}_repin_charge")
                for _ in range(36):
                    state = hold(
                        session, 1, dir_h, "B", "A", reason=f"{label}_repin_hj"
                    )
                    bubble_track_state(session, track, state)
                    if state.room_id != ROOM_BUBBLE:
                        break
                    if bubble_on_mid_iso_pin(state):
                        break
                continue
            dir_h = "RIGHT" if x < 160 else "LEFT"
            hold(session, 1, dir_h, "B", "A", reason=f"{label}_repin_low_spin")
            continue

        if state.velocity_y == 0 and state.pose in P.STAND_PIN:
            if x < stand_lo:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_repin_walk_r")
            elif x > stand_hi:
                hold(session, 1, "LEFT", "B", reason=f"{label}_repin_walk_l")
            else:
                hold(session, 1, reason=f"{label}_repin_idle")
            continue

        dir_h = "RIGHT" if x < stand_lo else ("LEFT" if x > stand_hi else "RIGHT")
        hold(session, 1, dir_h, "B", reason=f"{label}_repin_air")


def bubble_run_mid(
    session: ControllerSession,
    track: ClimbTrack,
    *,
    start: MidStart = "launch",
) -> None:
    """Phase B→D: single mid-budget loop (lip launch optional + right climb)."""
    from super_metroid.routes.kpdr.norfair._to_bat_cave_mid import run_mid_loop

    run_mid_loop(session, track, start=start, policy=P)


def bubble_top_super_door(
    session: ControllerSession, track: ClimbTrack
) -> SuperMetroidState:
    """Phase E: top-right Super door → ordinary Bat Cave."""
    return top_super_door(session, track, policy=P)


# ---------------------------------------------------------------------------
# Product + dev entry points
# ---------------------------------------------------------------------------


def _play_bubble_full(
    session: ControllerSession,
    track: ClimbTrack,
) -> SuperMetroidState:
    """Full pure path: land → lower → repin → mid (once) → Super door."""
    bubble_land_and_prepare(session, track, land_frames=40)
    bubble_lower_to_mid_pin(session, track)
    bubble_mid_repin(session, track)
    bubble_run_mid(session, track, start="launch")
    return bubble_top_super_door(session, track)


def play_bubble_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain mid-left entry → ordinary Bat Cave via top-right Super door.

    Pure source is the CATH-04 successor at node 3 (≈x39–60 / y634).  Phases:
    (1 R5) lower-left ledge multi-hop → save-door pin band, (1.5 R3) standing
    mid re-pin, (2) single mid loop: solid lip launch + right-structure climb
    to top band without leaving ``0xACB3``, (3) Super-open top-right green
    door into ordinary ``0xB07A``.

    Caps: Morph, Bombs, Missiles, Supers (≥1), Hi-Jump, Varia — **no Speed**.
    Hard-avoid wrong doors (Rising Tide / Save / Missiles Super left; Single
    Chamber right mid).

    Product API: session only. Dev handoffs use
    :func:`play_bubble_climb_from_handoff` / :func:`play_bubble_from_top_door`
    / :func:`play_bubble_to_bat_cave_with_phase_capture`.
    """
    return _play_bubble_full(session, _new_track(session))


def play_bubble_to_bat_cave_with_phase_capture(
    session: ControllerSession,
    *,
    dump_phase_c: Path | str | None = None,
    stop_at_phase_c: bool = False,
) -> SuperMetroidState:
    """Dev: full pure path with Phase-C dump/stop (probe only, not product API)."""
    return _play_bubble_full(
        session,
        _new_track(
            session, dump_phase_c=dump_phase_c, stop_at_phase_c=stop_at_phase_c
        ),
    )


def play_bubble_climb_from_handoff(
    session: ControllerSession,
    *,
    dump_phase_c: Path | str | None = None,
    stop_at_phase_c: bool = False,
) -> SuperMetroidState:
    """Dev: skip lower/repin/launch; enter right-structure climb mid loop."""
    track = _new_track(
        session, dump_phase_c=dump_phase_c, stop_at_phase_c=stop_at_phase_c
    )
    # Pin Phase-C sticky before any settle idle (dump ~(301,429) falls out
    # of y≤430 within a few frames).
    st0 = session.state
    if bubble_phase_c_usable_right_contact(st0) or (
        st0.room_id == ROOM_BUBBLE
        and st0.samus_x >= P.RIGHT_SHELF_X - 20
        and st0.samus_y <= P.PHASE_C_Y_MAX + 40
    ):
        track.phase_c_hit = True
    bubble_land_and_prepare(session, track, land_frames=2)
    track.mid_reached = True
    track.launched = True
    bubble_track_state(session, track, session.state)
    bubble_run_mid(session, track, start="climb")
    return bubble_top_super_door(session, track)


def play_bubble_to_bat_cave_clean(session: ControllerSession) -> SuperMetroidState:
    """Clean Bubble Mountain → Bat Cave conserving Supers (1 Super max on door)."""
    track = _new_track(session)
    bubble_land_and_prepare(session, track)
    bubble_lower_to_mid_pin(session, track)
    bubble_mid_repin(session, track)
    bubble_run_mid(session, track, start="launch")
    return top_super_door(session, track, policy=P, single_super=True)


def play_bubble_to_bat_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Restore-free Bubble Mountain → Bat Cave without Hi-Jump Boots.

    Climbs directly from Rising Tide entry ``(39, 651)`` onto the col-6 shelf
    ``(91, 472)``, performs a clean vertical IBJ (``t1=45, t2=26``) up open
    air to ``y <= 122``, crosses the upper ledges via reactive wall-jump onto
    the mid-top pillar, hops onto the Bat Cave door sill, and spends 1 Super
    to enter ``0xB07A`` (skipping the V5 double Save Room loop).
    """
    from super_metroid.routes.controller_common import wait_ordinary_room

    label = "bubble_no_hj"
    require_room(session, ROOM_BUBBLE, label)
    unmorph(session)
    select_weapon(session, 0)

    ground_poses = frozenset({1, 2, 9, 10, 11, 12, 37, 38, 137, 138, 165, 166})
    morph_poses = frozenset({29, 30, 31, 32, 49, 50, 51, 52})

    # 1. Hop onto col 9..12 (140, 555) then back left onto col 6 (91, 472).
    hold(session, 10, "RIGHT", "B", reason=f"{label}_j1_run")
    hold(session, 28, "RIGHT", "B", "A", reason=f"{label}_j1_jump")
    hold(session, 12, "RIGHT", "B", reason=f"{label}_j1_land")
    hold(session, 4, "LEFT", reason=f"{label}_j2_face")
    hold(session, 34, "LEFT", "B", "A", reason=f"{label}_j2_jump")
    for _ in range(25):
        st = session.state
        if st.velocity_y == 0 and st.pose in (1, 2, 9, 10, 37, 38):
            break
        hold(session, 1, "LEFT", reason=f"{label}_j2_land")

    # 2. Morph cleanly on col 6 and vertical IBJ (t1=45, t2=26) up open air.
    for _ in range(15):
        if session.state.pose in morph_poses:
            break
        hold(session, 2, "DOWN", reason=f"{label}_morph_tap")
        hold(session, 2, reason=f"{label}_morph_gap")

    for t in range(950):
        st = session.state
        if st.room_id != ROOM_BUBBLE:
            break
        if st.samus_y <= 122:
            break
        fire = (t in (0, 1, 45, 46)) or (t >= 45 and ((t - 45) % 26) in (0, 1))
        if fire:
            hold(session, 1, "X", reason=f"{label}_ibj_bomb")
        else:
            hold(session, 1, reason=f"{label}_ibj_wait")

    # 3. Roll left onto top-left ledge (col 0..3), unmorph, clear Geruta.
    for _ in range(50):
        st = session.state
        if st.samus_x <= 52 and st.velocity_y == 0 and st.samus_y <= 165:
            break
        hold(session, 1, "LEFT", reason=f"{label}_top_roll")
    for _ in range(20):
        if session.state.pose in (1, 2, 9, 10):
            break
        hold(session, 2, "UP", reason=f"{label}_unmorph_tap")
        hold(session, 2, reason=f"{label}_unmorph_gap")
    for _ in range(30):
        if session.state.samus_x <= 36:
            break
        hold(session, 1, "LEFT", reason=f"{label}_runup_back")
    for _ in range(4):
        if session.state.facing == 8:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_face_right")
    for i in range(20):
        if i % 4 == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_clear_shot")
        else:
            hold(session, 1, reason=f"{label}_clear_wait")

    def _cross_gap(launch_x: int, land_x_min: int, wall_x_min: int) -> None:
        for _ in range(30):
            st = session.state
            if st.samus_x >= launch_x or st.velocity_y != 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_gap_run")
        prev_x = -1
        same = 0
        away_t = 0
        for _ in range(220):
            st = session.state
            if (
                st.samus_x >= land_x_min
                and 130 <= st.samus_y <= 165
                and st.velocity_y == 0
                and st.pose in ground_poses
            ):
                return
            if st.samus_y > 380:
                raise RuntimeError(f"{label}: fell crossing upper gap at ({st.samus_x},{st.samus_y})")
            if away_t > 0:
                away_t -= 1
                if st.samus_y <= 125:
                    away_t = 0
                    hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_wj_top")
                else:
                    hold(session, 1, "LEFT", "A", reason=f"{label}_wj_rise")
                prev_x = st.samus_x
                same = 0
                continue
            if (
                st.samus_x == prev_x
                and st.samus_x >= wall_x_min
                and 150 < st.samus_y < 330
                and st.movement_type == 3
            ):
                same += 1
            else:
                same = 0
            prev_x = st.samus_x
            if same >= 1:
                hold(session, 2, "LEFT", reason=f"{label}_wj_latch")
                hold(session, 1, "LEFT", "A", reason=f"{label}_wj_kick")
                away_t = 16
                same = 0
                continue
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_gap_jump")
        raise TimeoutError(f"{label}: gap crossing timed out at ({session.state.samus_x},{session.state.samus_y})")

    # 4. Cross gap 1 onto mid-top pillar (col 16..19), then gap 2 onto right shelf.
    _cross_gap(68, 250, 244)
    for _ in range(12):
        if session.state.samus_x <= 290:
            break
        hold(session, 1, "LEFT", reason=f"{label}_g2_back")
    for _ in range(4):
        if session.state.facing == 8:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_g2_face")
    _cross_gap(312, 405, 385)

    # 5. Hop up the 1-tile step onto the Bat Cave door sill (x>=452, y=139),
    # fire 1 Super, cancel back to beam, and enter ordinary Bat Cave (0xB07A).
    hold(session, 2, "RIGHT", reason=f"{label}_sill_release")
    hold(session, 14, "RIGHT", "B", "A", reason=f"{label}_sill_hop")
    for _ in range(40):
        st = session.state
        if st.samus_x >= 452 and st.samus_y <= 145 and st.velocity_y == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_sill_walk")
    select_weapon(session, 2)
    hold(session, 2, "RIGHT", "X", reason=f"{label}_super_door")
    hold(session, 2, "Y", reason=f"{label}_cancel_beam")
    for _ in range(200):
        st = session.state
        if st.room_id == ROOM_BAT_CAVE:
            return wait_ordinary_room(session, ROOM_BAT_CAVE, label=label)
        hold(session, 1, "RIGHT", "B", reason=f"{label}_door_enter")
    raise TimeoutError(f"{label}: failed to enter Bat Cave from ({session.state.samus_x},{session.state.samus_y})")


ROOM_PURPLE_SHAFT = 0xAEDF
SPACE_JUMP_MASK = 0x0200
_PB_FLOOR_ROW = 42
_PB_FLOOR_COL = 4


def _bubble_tile_type(env: object, row: int, col: int) -> int:
    """Read Bank $7F tile type nibble (0=air, 0xC=PB/door special) at (row, col)."""
    wram = read_bank7e_wram(env)
    ram = env.get_ram()  # type: ignore[attr-defined]
    width = int(ram[0x07A5]) | (int(ram[0x07A6]) << 8)
    if width <= 0:
        return -1
    b7f = wram[0x10000:]
    off = 2 + 2 * (row * width + col)
    if off + 1 >= len(b7f):
        return -1
    word = int(b7f[off]) | (int(b7f[off + 1]) << 8)
    return (word >> 12) & 0xF


def check_bubble_floor_exit_entry(
    state: SuperMetroidState,
    *,
    pb_block_open: bool = False,
) -> list[str]:
    """Return entry/resource guard failure reasons for Bubble Mountain floor exit."""
    failures: list[str] = []
    if state.room_id != ROOM_BUBBLE:
        failures.append(f"expected room 0x{ROOM_BUBBLE:04X}, got 0x{state.room_id:04X}")
    if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        failures.append(f"samus not alive (E={state.health}, phase={state.phase.value})")
    if state.game_state != 8:
        failures.append(f"expected ordinary game_state=8, got {state.game_state}")
    eq = state.equipped_items
    if not (eq & MORPH_BALL_MASK):
        failures.append(f"Morph Ball required (equipped_items=0x{eq:04X})")
    if not (eq & BOMBS_MASK):
        failures.append(f"Bombs required (equipped_items=0x{eq:04X})")
    if not (eq & SPACE_JUMP_MASK) and state.samus_x > 245 and state.samus_y > 145:
        failures.append(f"Space Jump required for right-shaft ascent (equipped_items=0x{eq:04X})")
    if not pb_block_open and state.samus_y < 672 and state.power_bombs < 1:
        failures.append("need Power Bombs >= 1 while r42 c04 PB floor is intact")
    return failures


def bubble_floor_entry_phase(x: int, y: int, *, pb_block_open: bool = False) -> str:
    """Dispatch route-compatible starting phase from live Bubble Mountain (x, y)."""
    if y >= 672:
        return "lower_drop"
    if x <= 165 and y >= 620:
        return "lower_drop" if pb_block_open else "pb_place"
    if x <= 245:
        return "left_drop"
    return "top_cross" if y <= 145 else "right_shaft"


def bubble_left_shaft_target_x(y: int) -> int:
    """Open left-shaft column waypoints avoiding west doors (x<32) down to r42 PB floor."""
    return 128 if y < 515 else (122 if y < 570 else (90 if y < 605 else 80))


def bubble_lower_drop_target_x(y: int) -> int:
    """Lower-chamber drop path threading r47 c04 (x~71, 1 PB only) then clearing r52 c05."""
    return 71 if y < 765 else 122


def bubble_floor_space_jump_buttons(
    state: SuperMetroidState,
    steer: tuple[str, ...],
    want_up: bool,
    jump_held: bool,
) -> tuple[tuple[str, ...], bool, str]:
    """Compute moonwalk-safe Space Jump buttons from live pose and signed vy."""
    svy = signed_vertical_velocity(state)
    want_a = want_up and (
        state.vertical_direction == 1
        or (state.vertical_direction == 0 and not jump_held)
        or (svy >= 2 and not jump_held)
    )
    if want_a and state.vertical_direction == 0 and steer:
        want_right, want_left = "RIGHT" in steer, "LEFT" in steer
        if (want_right and not state.facing_right) or (want_left and not state.facing_left):
            return tuple(b for b in steer if b in ("LEFT", "RIGHT")), False, "turn"
        if state.movement_type != 1 and state.pose not in (137, 138):
            return (*steer, "B"), False, "runup"
    btns = list(steer)
    if steer and state.pose not in (137, 138):
        btns.append("B")
    if want_a:
        btns.append("A")
    return tuple(btns), want_a, "sj"


def play_bubble_floor_exit(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (0xACB3) reactive 1-PB floor exit to Purple Shaft (0xAEDF).

    Works without Spring Ball from Single Chamber right entry ``(472, 395)`` or
    any route-compatible mid-room state (top corridor, left shaft, PB floor, or
    lower chamber). Spends 1 verified Power Bomb on ``r42 c04`` and threads
    ``r47 c04`` (``x≈71``) before unmorphing for the floor hatch.
    """
    label = "bubble_floor_exit"
    env = session.env
    pb_open0 = _bubble_tile_type(env, _PB_FLOOR_ROW, _PB_FLOOR_COL) == 0
    failures = check_bubble_floor_exit_entry(session.state, pb_block_open=pb_open0)
    if failures:
        raise RuntimeError(f"{label}: entry guard failed: {'; '.join(failures)}")

    def _guard(phase: str) -> SuperMetroidState:
        st = session.state
        if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"{label}[{phase}]: Samus died at ({st.samus_x},{st.samus_y})")
        if st.room_id not in (ROOM_BUBBLE, ROOM_PURPLE_SHAFT):
            raise RuntimeError(
                f"{label}[{phase}]: exited to wrong room 0x{st.room_id:04X} at ({st.samus_x},{st.samus_y})"
            )
        return st

    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_init")

    phase = bubble_floor_entry_phase(
        session.state.samus_x, session.state.samus_y, pb_block_open=pb_open0
    )
    if phase in ("right_shaft", "top_cross", "left_drop") and (
        is_morph(session.state.pose) or session.state.pose in CROUCH_POSES
    ):
        stand_fully(session, label=f"{label}_entry")

    jump_held = False

    # Phase 1: Ascend clear right chimney (cols 21..24) to top corridor (y <= 132).
    if phase == "right_shaft":
        best_y, stall = session.state.samus_y, 0
        for _ in range(420):
            s = _guard("right_shaft")
            if s.samus_y <= 132 and s.samus_x <= 360:
                break
            best_y, stall = (s.samus_y, 0) if s.samus_y < best_y - 2 else (best_y, stall + 1)
            if stall >= 150:
                raise TimeoutError(
                    f"{label}[right_shaft]: stalled {stall}f at ({s.samus_x},{s.samus_y}) "
                    f"pose={s.pose} svy={signed_vertical_velocity(s)}"
                )
            if s.samus_y > 360 and s.samus_x > 390:
                steer, want_up = ("LEFT",), s.samus_x < 430
            else:
                tx = 355 if s.samus_y > 165 else 280
                steer = ("LEFT",) if s.samus_x > tx + 8 else ("RIGHT",) if s.samus_x < tx - 8 else ("LEFT",)
                want_up = s.samus_y > 118
            btns, jump_held, sub = bubble_floor_space_jump_buttons(s, steer, want_up, jump_held)
            hold(session, 1, *btns, reason=f"{label}_p1_{sub}")
        else:
            s = session.state
            raise TimeoutError(f"{label}[right_shaft]: timed out at ({s.samus_x},{s.samus_y}) pose={s.pose}")
        phase = "top_cross"

    # Phase 2: Cross top corridor west over central pillar (cols 16..19).
    if phase == "top_cross":
        best_x, stall = session.state.samus_x, 0
        for _ in range(280):
            s = _guard("top_cross")
            if s.samus_x <= 145:
                break
            best_x, stall = (s.samus_x, 0) if s.samus_x < best_x - 2 else (best_x, stall + 1)
            if stall >= 120:
                raise TimeoutError(f"{label}[top_cross]: stalled {stall}f at ({s.samus_x},{s.samus_y})")
            if s.samus_y > 170 and s.samus_x > 250:
                tx = 355 if s.samus_x > 320 else 280
                steer = ("LEFT",) if s.samus_x > tx else ("RIGHT",)
                btns, jump_held, sub = bubble_floor_space_jump_buttons(s, steer, True, jump_held)
            else:
                btns, jump_held, sub = bubble_floor_space_jump_buttons(s, ("LEFT",), s.samus_y > 125, jump_held)
            hold(session, 1, *btns, reason=f"{label}_p2_{sub}")
        else:
            s = session.state
            raise TimeoutError(f"{label}[top_cross]: timed out at ({s.samus_x},{s.samus_y}) pose={s.pose}")
        phase = "left_drop"

    # Phase 3: Descend left shaft avoiding west door (x<32) onto r42 PB floor.
    if phase == "left_drop":
        prev_y, ground_stall = session.state.samus_y, 0
        for _ in range(440):
            s = _guard("left_drop")
            if s.samus_y >= 672:
                phase = "lower_drop"
                break
            if s.samus_y >= 648 and s.vertical_direction == 0 and 66 <= s.samus_x <= 94:
                phase = "pb_place"
                break
            tx = bubble_left_shaft_target_x(s.samus_y)
            ground_stall = (
                ground_stall + 1
                if (s.vertical_direction == 0 and abs(s.samus_y - prev_y) <= 2 and s.samus_y < 645)
                else 0
            )
            prev_y = s.samus_y
            dx = tx - s.samus_x
            steer = ("RIGHT",) if dx > 4 else ("LEFT",) if dx < -4 else ()
            if ground_stall >= 12:
                btns, jump_held, sub = bubble_floor_space_jump_buttons(
                    s, steer or ("RIGHT",), ground_stall % 20 < 6, jump_held
                )
                hold(session, 1, *btns, reason=f"{label}_p3_recover_{sub}")
            else:
                jump_held = False
                hold(session, 1, *steer, reason=f"{label}_p3_drop")
        else:
            s = session.state
            raise TimeoutError(f"{label}[left_drop]: timed out at ({s.samus_x},{s.samus_y}) pose={s.pose}")

    # Phase 4: Morph on r42 c04..c05, lay 1 verified PB, cancel to beam, verify r42 c04 open.
    if phase == "pb_place":
        if _bubble_tile_type(env, _PB_FLOOR_ROW, _PB_FLOOR_COL) != 0:
            for _ in range(80):
                s = _guard("pb_align")
                if 68 <= s.samus_x <= 90 and s.vertical_direction == 0:
                    break
                steer = ("RIGHT",) if s.samus_x < 72 else ("LEFT",) if s.samus_x > 88 else ()
                hold(session, 1, *steer, reason=f"{label}_p4_align")
            morph_pose_confirmed(session, label=f"{label}_p4")
            if session.state.power_bombs < 1:
                raise RuntimeError(f"{label}[pb_place]: PB=0 before placement")
            fast_select_weapon(session, 3, label=f"{label}_p4_pb")
            pb_before = session.state.power_bombs
            for _ in range(3):
                hold(session, 2, "X", reason=f"{label}_p4_lay")
                hold(session, 2, reason=f"{label}_p4_lays")
                if session.state.power_bombs < pb_before:
                    break
            else:
                raise RuntimeError(
                    f"{label}[pb_place]: PB did not decrement ({pb_before}) at "
                    f"({session.state.samus_x},{session.state.samus_y})"
                )
            fast_select_weapon(session, 0, label=f"{label}_p4_cancel")
            for _ in range(180):
                s = _guard("pb_detonate")
                if s.samus_y >= 672 or _bubble_tile_type(env, _PB_FLOOR_ROW, _PB_FLOOR_COL) == 0:
                    break
                steer = ("LEFT",) if s.samus_x > 73 else ("RIGHT",) if s.samus_x < 69 else ()
                hold(session, 1, *steer, reason=f"{label}_p4_wait_pb")
            else:
                t42 = _bubble_tile_type(env, _PB_FLOOR_ROW, _PB_FLOOR_COL)
                raise TimeoutError(f"{label}[pb_place]: r42 c04 did not break (tile=0x{t42:X})")
        phase = "lower_drop"

    # Phase 5: Thread r47 c04 (x~71), clear r52 c05 (tx=122), unmorph cleanly, open blue floor hatch.
    hatch_cycle = 0
    for _ in range(480):
        s = _guard("lower_drop")
        if s.room_id == ROOM_PURPLE_SHAFT:
            return wait_ordinary_room(session, ROOM_PURPLE_SHAFT, settle_frames=320, label=label)
        if s.samus_y < 880:
            tx = bubble_lower_drop_target_x(s.samus_y)
            dx = tx - s.samus_x
            steer = ("LEFT",) if dx < -2 else ("RIGHT",) if dx > 2 else ()
            hold(session, 1, *steer, reason=f"{label}_p5_drop")
            continue
        # Fallback if morphed inside the closed floor-hatch recess (y>=985): bomb-bounce up to unmorph.
        if is_morph(s.pose) and s.samus_y >= 985:
            fast_select_weapon(session, 0, label=f"{label}_p5_esc")
            hold(session, 2, "X", reason=f"{label}_p5_esc_bomb")
            for _ in range(52):
                st2 = _guard("lower_drop_esc")
                if st2.room_id == ROOM_PURPLE_SHAFT:
                    return wait_ordinary_room(session, ROOM_PURPLE_SHAFT, settle_frames=320, label=label)
                if st2.samus_y < 972:
                    break
                hold(session, 1, reason=f"{label}_p5_esc_wait")
            stand_fully(session, label=f"{label}_p5_esc_stand")
            hatch_cycle = 0
            continue
        if is_morph(s.pose) or s.pose in CROUCH_POSES:
            # Unmorph once grounded (or midair above the floor hatch) so DOWN never re-morphs on ground.
            if s.vertical_direction == 0 or s.samus_y <= 960:
                stand_fully(session, label=f"{label}_p5")
                hatch_cycle = 0
                continue
            hold(session, 1, "UP", reason=f"{label}_p5_air_up")
            continue
        if s.samus_x < 106:
            hold(session, 1, "RIGHT", reason=f"{label}_p5_align_r")
            hatch_cycle = 0
        elif s.samus_x > 134:
            hold(session, 1, "LEFT", reason=f"{label}_p5_align_l")
            hatch_cycle = 0
        elif s.vertical_direction == 0:
            # Only initiate hop when grounded; NEVER press DOWN on ground (would crouch/re-morph).
            hold(session, 6, "A", reason=f"{label}_p5_hop")
            hatch_cycle = 6
        else:
            step_m = hatch_cycle % 20
            hatch_cycle += 1
            if step_m < 10:
                hold(session, 1, "DOWN", reason=f"{label}_p5_aim")
            elif step_m == 10:
                hold(session, 1, "DOWN", "X", reason=f"{label}_p5_shoot")
            else:
                hold(session, 1, reason=f"{label}_p5_fall")
    s = session.state
    raise TimeoutError(
        f"{label}[lower_drop]: timed out before 0x{ROOM_PURPLE_SHAFT:04X} at "
        f"({s.samus_x},{s.samus_y}) pose={s.pose} vd={s.vertical_direction}"
    )


def play_bubble_from_top_door(session: ControllerSession) -> SuperMetroidState:
    """Dev: skip to Super door pressure."""
    track = _new_track(session)
    bubble_land_and_prepare(session, track, land_frames=8)
    track.mid_reached = True
    track.standing_mid_pinned = True
    track.launched = True
    track.top_reached = bubble_phase_d_near_top(session.state, slack=40)
    bubble_track_state(session, track, session.state)
    return bubble_top_super_door(session, track)


def capture_bubble_phase_c(
    session: ControllerSession,
    dump_path: Path | str,
    *,
    stop: bool = True,
) -> SuperMetroidState:
    """Run full path with Phase-C dump (and optional stop)."""
    return play_bubble_to_bat_cave_with_phase_capture(
        session,
        dump_phase_c=dump_path,
        stop_at_phase_c=stop,
    )


__all__ = [
    "BUBBLE_PHASE_C_X_MIN", "BUBBLE_PHASE_C_Y_MAX", "BUBBLE_PHASE_C_Y_MIN",
    "BUBBLE_PHASE_D_X", "BUBBLE_PHASE_D_Y", "BubblePhaseStop", "BubbleTrack",
    "ClimbTrack", "ROOM_BAT_CAVE", "ROOM_BUBBLE", "ROOM_PURPLE_SHAFT",
    "bubble_avoid_wrong_door", "bubble_floor_entry_phase",
    "bubble_floor_space_jump_buttons", "bubble_is_stand_pin_pose",
    "bubble_is_true_ground", "bubble_land_and_prepare",
    "bubble_left_shaft_target_x", "bubble_lower_drop_target_x",
    "bubble_lower_to_mid_pin", "bubble_mid_repin", "bubble_on_launch_lip",
    "bubble_on_mid_iso_pin", "bubble_on_right_shelf", "bubble_on_save_runway",
    "bubble_phase_c_usable_right_contact", "bubble_phase_d_near_top",
    "bubble_phase_d_top_band", "bubble_run_mid", "bubble_top_super_door",
    "bubble_track_state", "capture_bubble_phase_c",
    "check_bubble_floor_exit_entry", "play_bubble_climb_from_handoff",
    "play_bubble_floor_exit", "play_bubble_from_top_door",
    "play_bubble_to_bat_cave", "play_bubble_to_bat_cave_with_phase_capture",
]
