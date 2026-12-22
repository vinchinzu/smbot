"""Pure Business Center → Ice Beam Gate Room (Super green LEFT).

Tape recon: ``tasks/speed_to_wave_ice_moat_human.json`` f9988→10817 entry
Ice Gate ~(18,907). Human path had thrash (missile SELECT, floor climbs);
product re-solves from continuous Business elevator pin via door-height drop
+ Super pressure — do not clone thrash RLE.

Reusable Super-door cadence: :func:`~super_metroid.routes.skills.door.super_door_pressure_frame`
(face LEFT). Geometry: :mod:`super_metroid.routes.rooms.ice.geometry`.

PRKD reaches the floor with no Super (:func:`play_prkd_business_to_ice_gate`): it
kills a floor Zeela that rolls a Super drop, picks it up, then takes the green door.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    hold,
    is_morph,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.norfair.business_climb import (
    _business_high_jump_platforms,
    _maybe_dump_climb_state,
)
from super_metroid.routes.rooms.ice.geometry import (
    BUSINESS_ELEVATOR_Y,
    DOOR_BAND_FRAMES,
    ELEVATOR_SETTLE_FRAMES,
    ICE_GATE_SETTLE_FRAMES,
    ICE_SUPER_DOOR_X,
    ICE_SUPER_LIP_X_MAX,
    ICE_SUPER_Y_MAX,
    ICE_SUPER_Y_MIN,
    LEDGE_POSES,
    SUPER_PRESSURE_FRAMES,
    on_ice_super_lip,
)
from super_metroid.routes.rooms.rooms import ROOM_BUSINESS, ROOM_HJ_SHAFT, ROOM_ICE_GATE
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.routes.skills.door import super_door_pressure_frame
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

# Frog Save → Business pure settle is floor ~(216,1419). Ice Super lip is
# mid-shaft y∈[880,960]. Floor / below-Super pins climb to elevator then drop.
_BUSINESS_FLOOR_Y_MIN = 1350


def _settle_business_elevator(session: ControllerSession, label: str) -> None:
    """Land continuous Business elev tip (pose 155 / y drift) at platform y.

    Platform land is y≈683 (business_climb); continuous elev tip targets 680.
    Accept a small band so floor-climb and elev-ride pins both settle.
    """
    elev_lo = BUSINESS_ELEVATOR_Y - 5
    elev_hi = BUSINESS_ELEVATOR_Y + 10
    stable = 0
    for _ in range(ELEVATOR_SETTLE_FRAMES):
        state = hold(session, 1, reason=f"{label}_elevator_settle")
        y = int(state.samus_y)
        if elev_lo <= y <= elev_hi and int(state.velocity_y) == 0:
            stable += 1
            if stable >= 24:
                return
        else:
            stable = 0
    # Already past elev (e.g. mid-platform pure source) — continue.
    if int(session.state.samus_y) > BUSINESS_ELEVATOR_Y + 40:
        return
    # Top / mid pin that never rode elev: drop path handles Super band.
    if int(session.state.samus_y) < elev_lo:
        return
    raise TimeoutError(f"{label}: elevator did not settle: {session.state}")


def _anchor_business_floor_for_climb(
    session: ControllerSession, label: str
) -> None:
    """Re-pin to pure dual floor band ~(200–240,1419) before elev climb.

    Continuous frog→business often leaves floor-left (x≈20–30). Stock
    ``_business_high_jump_platforms`` setup uses long LEFT+B+A runs that exit
    into HJ shaft ``0xAA41`` from that pin (ice_r1). Pure dual frog settle
    ~(216,1419) is the proven climb start — walk there first, never LEFT
    along the floor near the HJ door.
    """
    unmorph(session)
    # Soft left bound: never hold LEFT on floor when x is already mid-low.
    for _ in range(200):
        st = session.state
        if st.room_id != ROOM_BUSINESS:
            raise TimeoutError(
                f"{label}: left Business during floor anchor: {st}"
            )
        x = int(st.samus_x)
        y = int(st.samus_y)
        if y < _BUSINESS_FLOOR_Y_MIN - 20:
            return  # no longer on floor
        grounded = int(st.velocity_y) == 0 and int(st.pose) in LEDGE_POSES
        if 200 <= x <= 240 and grounded:
            hold(session, 12, reason=f"{label}_floor_anchor_settle")
            return
        if x < 200:
            # Only RIGHT along floor — LEFT risks HJ door at x≲40.
            hold(session, 1, "RIGHT", "B", reason=f"{label}_floor_anchor_r")
        elif x > 240 and grounded:
            # Nudge left carefully; stop if door-close.
            if x > 80:
                hold(session, 1, "LEFT", reason=f"{label}_floor_anchor_l")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_floor_anchor_bounce")
        else:
            hold(session, 1, reason=f"{label}_floor_anchor_idle")
    raise TimeoutError(f"{label}: floor climb anchor missed: {session.state}")


def _drop_to_ice_super_band(session: ControllerSession, label: str) -> None:
    """Elevator / upper Business → Super-door height band (prefer left).

    Cathedral hop uses RIGHT-first shallow drop for the top-right blue door.
    Ice Super is **left** mid-shaft slightly lower (y≈900–940). Prefer LEFT
    once near door height so the first solid land is the Super lip, not the
    right Cathedral shelf.
    """
    for frame in range(DOOR_BAND_FRAMES):
        state = session.state
        if state.room_id != ROOM_BUSINESS:
            return
        if on_ice_super_lip(state):
            return
        if (
            ICE_SUPER_Y_MIN <= int(state.samus_y) <= ICE_SUPER_Y_MAX
            and int(state.velocity_y) == 0
            and int(state.pose) in LEDGE_POSES
            and int(state.samus_x) <= ICE_SUPER_LIP_X_MAX + 40
        ):
            return

        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=4,
                spin_frames=12,
                label=f"{label}_kb",
            )
            continue

        # Above door band: drop with short Hi-Jump pulses; bias LEFT near target.
        y = int(state.samus_y)
        if y < ICE_SUPER_Y_MIN - 40:
            direction = "LEFT" if (frame // 40) % 2 == 0 else "RIGHT"
            if frame % 40 < 10:
                buttons = (direction, "B", "A")
            else:
                buttons = (direction, "B")
        elif y < ICE_SUPER_Y_MIN:
            # Approaching band — LEFT walk / short hop onto left shelves.
            if frame % 28 < 8:
                buttons = ("LEFT", "B", "A")
            else:
                buttons = ("LEFT", "B")
        else:
            # In/near band but not lip: walk left toward door, light hop if stuck.
            if int(state.samus_x) > ICE_SUPER_LIP_X_MAX:
                if frame % 24 < 6 and int(state.velocity_y) == 0:
                    buttons = ("LEFT", "B", "A")
                else:
                    buttons = ("LEFT", "B")
            else:
                buttons = ("LEFT",) if int(state.velocity_y) == 0 else ("LEFT", "B")
        hold(session, 1, *buttons, reason=f"{label}_door_band")
    else:
        raise TimeoutError(
            f"{label}: Ice Super door band missed: {session.state} "
            f"(want y∈[{ICE_SUPER_Y_MIN},{ICE_SUPER_Y_MAX}] x≤{ICE_SUPER_LIP_X_MAX})"
        )


def _open_ice_super_and_enter(
    session: ControllerSession,
    label: str,
    *,
    single_super: bool = False,
) -> None:
    """Super pressure LEFT on green door + walk into Ice Gate."""
    unmorph(session)
    if int(session.state.selected_item) != 2:
        select_weapon(session, 2)
    if single_super:
        # Face LEFT, fire exactly 1 Super Missile, then push LEFT+B through the opening hatch.
        supers_before = int(session.state.super_missiles)
        fired = False
        since_fire = 0
        prev_x = False
        for f in range(SUPER_PRESSURE_FRAMES):
            state = session.state
            if state.room_id == ROOM_ICE_GATE or state.game_state != 8 or state.door_transition:
                return
            if not fired:
                if int(state.samus_x) < 56:
                    hold(session, 1, "RIGHT", reason=f"{label}_step_clear")
                    prev_x = False
                    continue
                if int(state.samus_y) > 912:
                    # On the lower y=923 lip, a horizontal shot clips the 1-tile step below the door;
                    # hop up to door height (y<=912) before firing.
                    hold(session, 1, "LEFT", "A", reason=f"{label}_hop_door_y")
                    prev_x = False
                    continue
                if int(state.facing) != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_face_left")
                    prev_x = False
                    continue
                if prev_x:
                    hold(session, 1, "LEFT", reason=f"{label}_super_rel")
                    prev_x = False
                else:
                    hold(session, 1, "LEFT", "X", reason=f"{label}_super_one")
                    prev_x = True
                if int(session.state.super_missiles) < supers_before:
                    fired = True
                    since_fire = 0
                continue
            since_fire += 1
            # Fallback retry only if the first shot somehow missed after 75f.
            if since_fire >= 75 and int(state.super_missiles) > 0:
                supers_before = int(state.super_missiles)
                fired = False
                prev_x = False
                continue
            if int(state.selected_item) != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel_beam")
                continue
            btns = ("LEFT", "B", "L") if f % 2 == 0 else ("LEFT", "B")
            hold(session, 1, *btns, reason=f"{label}_enter_left")
        return
    hold(session, 4, reason=f"{label}_super_ready")

    for frame in range(SUPER_PRESSURE_FRAMES):
        state = session.state
        if state.room_id == ROOM_ICE_GATE:
            return
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=3,
                spin_frames=10,
                label=f"{label}_door_kb",
            )
            if int(session.state.selected_item) != 2:
                select_weapon(session, 2)
            continue

        # Too far right of lip: reseat left before more Supers.
        if (
            int(state.samus_x) > ICE_SUPER_LIP_X_MAX + 20
            and ICE_SUPER_Y_MIN <= int(state.samus_y) <= ICE_SUPER_Y_MAX
        ):
            hold(session, 1, "LEFT", "B", reason=f"{label}_reseat")
            continue

        # Close enough: Super cadence + enter push.
        if int(state.samus_x) <= ICE_SUPER_DOOR_X + 30:
            state = super_door_pressure_frame(
                session,
                frame,
                label=label,
                face="LEFT",
                period=28,
                shoot_end=6,
                face_end=14,
                run_end=22,
            )
            if state.room_id == ROOM_ICE_GATE:
                return
            continue

        # Approach lip from mid-band.
        phase = frame % 24
        if phase < 6:
            hold(session, 1, "LEFT", "X", reason=f"{label}_super_plant")
        elif phase < 12:
            hold(session, 1, "LEFT", reason=f"{label}_face")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_approach")

    raise TimeoutError(f"{label}: Ice Super door did not open: {session.state}")


def _recover_hj_door_to_business(
    session: ControllerSession, label: str
) -> bool:
    """If setup kissed HJ shaft, pressure RIGHT back into Business floor."""
    if session.state.room_id == ROOM_BUSINESS:
        return True
    if session.state.room_id != ROOM_HJ_SHAFT:
        return False
    unmorph(session)
    for frame in range(320):
        st = session.state
        if st.room_id == ROOM_BUSINESS:
            wait_ordinary_room(
                session,
                ROOM_BUSINESS,
                settle_frames=40,
                label=f"{label}_hj_return",
            )
            return True
        if is_knockback(st):
            escape_knockback_spin(
                session,
                prefer_dir="RIGHT",
                run_frames=4,
                spin_frames=10,
                label=f"{label}_hj_kb",
            )
            continue
        y = int(st.samus_y)
        if y < 1200:
            if frame % 24 < 8:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_hj_drop")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_hj_drop_run")
        else:
            phase = frame % 16
            if phase < 5:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_hj_door_shot")
            elif phase < 12:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_hj_door_push")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_hj_door_walk")
    return session.state.room_id == ROOM_BUSINESS


def _right_biased_floor_recover(session: ControllerSession, label: str) -> None:
    """Drop to Business floor without kissing the left HJ door.

    Stock :func:`_fall_to_business_floor` can exit into ``0xAA41`` on continuous
    Ice natural entry (rr-kxge). Prefer RIGHT on the left half of the room.
    """
    if session.state.room_id == ROOM_HJ_SHAFT:
        if not _recover_hj_door_to_business(session, label):
            raise TimeoutError(
                f"{label}: HJ recover failed before floor recover: {session.state}"
            )
    unmorph(session)
    for frame in range(500):
        state = session.state
        if state.room_id != ROOM_BUSINESS:
            if state.room_id == ROOM_HJ_SHAFT and _recover_hj_door_to_business(
                session, label
            ):
                continue
            raise TimeoutError(
                f"{label}: left Business during floor recover: {session.state}"
            )
        if (
            int(state.pose) in LEDGE_POSES
            and int(state.velocity_y) == 0
            and int(state.samus_y) >= 1405
        ):
            break
        x = int(state.samus_x)
        if x <= 90:
            direction = "RIGHT"
        elif x >= 230:
            direction = "LEFT"
        else:
            direction = "RIGHT" if (frame % 40) < 28 else "LEFT"
        phase = frame % 70
        buttons = (direction, "B") if phase < 45 else (direction, "B", "A")
        hold(session, 1, *buttons, reason=f"{label}_rbiased_recover")
    else:
        raise TimeoutError(f"{label}: right-biased floor recover: {session.state}")
    _anchor_business_floor_for_climb(session, label)
    hold(session, 16, "RIGHT", "B", reason=f"{label}_rbiased_buf")
    hold(session, 12, reason=f"{label}_rbiased_buf_settle")


def _climb_business_floor_to_elevator(session: ControllerSession, label: str) -> None:
    """Business floor / below-Super → elevator platform (then drop to Super).

    Attempt order (rr-kxge continuous Ice stabilize, offline grid):
    1–2. Continuous-tuned 907 runup 18–20 / pos_1339=90 (wave floor pin)
    3–4. Pure dual ladder — runup 8 then 14 / pos 84 after RIGHT-biased recover
    5–6. Extra continuous 22/90 and 16/88
    Door lip always soft-bound inside business_climb setup; ``bound_floor_left``
    for earlier RIGHT bias on cont-tuned rows.
    """
    unmorph(session)
    if session.state.room_id != ROOM_BUSINESS:
        raise TimeoutError(f"{label}: not in Business for floor climb: {session.state}")
    _anchor_business_floor_for_climb(session, label)
    beams = int(session.state.collected_beams)
    # Only dump when not already a named diagnostic fail pin — avoid clobbering
    # a good continuous floor capture mid-retry (rr-kxge overnight).
    dump = (
        "business_floor_pre_ice_climb_wave"
        if beams & 0x1000
        else "business_floor_pre_ice_climb"
    )
    _maybe_dump_climb_state(session, dump)

    # (runup_907, pos_1339, bound_floor_left)
    # Charge (0x1000) marks continuous Wave+ loadout — prefer cont-tuned 907
    # runups first with classic setup (bound=False) so first-try can clear.
    # Safe re-centering setup (bound=True) only on later retries after recover.
    # Pre-Charge pure Ice pins keep the dual-green 8→14/84 classic ladder.
    has_charge = bool(beams & 0x1000)
    if has_charge:
        attempts: list[tuple[int, int, bool]] = [
            (18, 90, False),
            (20, 90, False),
            (14, 84, False),
            (22, 90, False),
            (18, 90, True),
            (20, 90, True),
            (14, 84, True),
            (16, 88, True),
        ]
    else:
        attempts = [
            (8, 84, False),
            (14, 84, False),
            (18, 90, False),
            (20, 90, False),
            (18, 90, True),
            (20, 90, True),
        ]
    last_err: TimeoutError | None = None
    for i, (runup, pos_1339, bound) in enumerate(attempts):
        try:
            if i > 0:
                if session.state.room_id == ROOM_HJ_SHAFT:
                    if not _recover_hj_door_to_business(session, label):
                        raise TimeoutError(
                            f"{label}: left Business during floor climb: "
                            f"{session.state}"
                        )
                if session.state.room_id != ROOM_BUSINESS:
                    raise TimeoutError(
                        f"{label}: left Business during floor climb: {session.state}"
                    )
                _right_biased_floor_recover(session, label)
            _business_high_jump_platforms(
                session,
                runup_907=runup,
                pos_1339=pos_1339,
                bound_floor_left=bound,
            )
            last_err = None
            break
        except TimeoutError as exc:
            last_err = exc
            _maybe_dump_climb_state(session, f"business_ice_climb_fail_{i}")
            if session.state.room_id == ROOM_HJ_SHAFT:
                if not _recover_hj_door_to_business(session, label):
                    # Stay in loop — next attempt pre-check re-tries recover.
                    continue
                continue
            if session.state.room_id != ROOM_BUSINESS:
                raise TimeoutError(
                    f"{label}: left Business during floor climb: {session.state}"
                ) from exc
            continue
    if last_err is not None:
        raise last_err
    if session.state.room_id != ROOM_BUSINESS:
        raise TimeoutError(
            f"{label}: left Business after floor climb: {session.state}"
        )
    y = int(session.state.samus_y)
    if y > BUSINESS_ELEVATOR_Y + 40:
        raise TimeoutError(
            f"{label}: floor climb missed elevator (y={y}): {session.state}"
        )


def play_business_to_ice_gate(session: ControllerSession) -> SuperMetroidState:
    """Business Center → ordinary Ice Beam Gate Room via mid-left Super green.

    Source: continuous Business elev pin (``post_business_continuous`` /
    Spazer twin), mid-platform pure sources, or Wave→Business **floor** settle
    ~(216,1419) after Frog Save (rr-vsjy / continuous ice prefix). Floor pins
    climb to elevator then drop to Super lip — drop-only cannot climb.
    Exit: Ice Gate ``0xA815`` ordinary gameplay (tape entry ~(18,907)).
    """
    label = "business_to_ice_gate"
    require_room(session, ROOM_BUSINESS, label)

    y0 = int(session.state.samus_y)
    # Floor / below Super band: climb up first (Frog door settle, mid shelves).
    climbed_from_floor = False
    if y0 >= _BUSINESS_FLOOR_Y_MIN or y0 > ICE_SUPER_Y_MAX + 40:
        if not on_ice_super_lip(session.state):
            _climb_business_floor_to_elevator(session, label)
            climbed_from_floor = True
    # Elev tip (pose 155 / y drift): settle. Floor climb lands standing y≈683
    # (business_climb platform); BUSINESS_ELEVATOR_Y is 680 — skip exact-y settle.
    y1 = int(session.state.samus_y)
    on_elev_platform = (
        BUSINESS_ELEVATOR_Y - 5 <= y1 <= BUSINESS_ELEVATOR_Y + 10
        and int(session.state.velocity_y) == 0
        and int(session.state.pose) in LEDGE_POSES
    )
    if climbed_from_floor and on_elev_platform:
        pass  # ready to drop to Super lip
    elif y1 < BUSINESS_ELEVATOR_Y + 80 or int(session.state.pose) == 155:
        if not on_elev_platform:
            _settle_business_elevator(session, label)

    if not on_ice_super_lip(session.state):
        _drop_to_ice_super_band(session, label)

    _open_ice_super_and_enter(session, label)

    state = wait_ordinary_room(
        session,
        ROOM_ICE_GATE,
        settle_frames=ICE_GATE_SETTLE_FRAMES,
        label=label,
    )
    # Human tape ordinary pin after transition: ~(1752, 651) pose 10 facing left.
    # wait_ordinary may still leave spin-air (pose 82); brief stand for next hop.
    unmorph(session)
    for _ in range(40):
        st = hold(session, 1, reason=f"{label}_stand")
        if (
            int(st.velocity_y) == 0
            and int(st.pose) in (1, 2, 9, 10)
            and int(st.door_transition) == 0
        ):
            return st
    return state


# V9 r111 (596f from the floor): hop up-left, wall-jump the left wall near
# y≈1150, land on the Super lip (68,923) at frame 324. The beam only uses this
# line to rank candidates; the ROM decides each landing.
_FLOOR_TO_LIP_GUIDE = (
    (213, 1419), (134, 1344), (100, 1291), (91, 1254), (115, 1227), (92, 1145),
    (62, 1150), (69, 1072), (88, 1050), (107, 993), (98, 916), (68, 923),
)
_FLOOR_TO_LIP_CHORDS = (
    "L+B", "L+B+A", "L+A", "L", "A", "-", "R+A", "R+B+A", "R", "R+B", "U+A", "L+U+A",
)
_ICE_GATE_DOOR_TILE = 0x10002 + 2 * (54 * 16 + 1)  # r54, c1 green Super door


def play_business_floor_to_ice_gate_search(
    session: ControllerSession,
    *,
    single_super: bool = False,
) -> SuperMetroidState:
    """Business Center floor → Ice Gate: Super pre-selected on the run, beam to door.

    When ``single_super`` is set and a Super is available, searches a single
    seamless Hi-Jump climb straight into the opening green Ice Gate door
    (firing 1 Super mid-air or on arrival and cancelling to Beam). Falls back
    to the two-stage lip + open sequence if needed, or to the elevator path
    when starting above the lip.
    """
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "business_floor_to_ice_gate_search"
    require_room(session, ROOM_BUSINESS, label)
    if int(session.state.samus_y) < ICE_SUPER_Y_MIN:
        return play_business_to_ice_gate(session)
    if not on_ice_super_lip(session.state):
        if is_morph(session.state.pose):
            unmorph(session)
        # SELECT is edge-triggered: tap while moving into the shaft (RIGHT if at left door).
        run_dir = "RIGHT" if int(session.state.samus_x) < 96 else "LEFT"
        for frame in range(12):
            if int(session.state.selected_item) == 2:
                break
            extra = ("SELECT",) if frame % 2 == 0 else ()
            hold(session, 1, run_dir, "B", *extra, reason=f"{label}_preselect")

        if single_super and int(session.state.super_missiles) >= 1 and int(session.state.selected_item) == 2:
            here = (int(session.state.samus_x), int(session.state.samus_y))
            direct_guide = (
                (here, (96, 1340), (112, 1255), (72, 1165), (78, 1075), (104, 980), (72, 905))
                if here[0] < 120
                else (here, *_FLOOR_TO_LIP_GUIDE[1:])
            )
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=ROOM_BUSINESS,
                        guide=direct_guide,
                        chords=(
                            "L+B", "L+B+A", "L+A", "L", "A", "-", "R+A", "R+B+A", "R", "R+B",
                        ),
                        goal="region",
                        goal_x=(56, 104),
                        goal_y=(882, 912),
                        goal_grounded=False,
                        chunk=2,
                        width=240,
                        per_cell=30,
                        tube=72.0,
                        max_drop=64,
                        miss_cost=10.0,
                        footing_quota=0.25,
                        segment_climbing=True,
                        speed_weight=14.0,
                        energy_weight=6.0,
                        max_frames=190,
                        smooth=False,
                    ),
                    label=f"{label}_climb",
                )
                s0 = int(session.state.super_missiles)
                here2 = (int(session.state.samus_x), int(session.state.samus_y))
                try:
                    out = play_door_leg(
                        session,
                        (
                            BeamSpec(
                                room=ROOM_BUSINESS,
                                guide=(here2, (56, 906), (22, 907)),
                                chords=with_pumps((
                                    "-", "L", "L+B", "L+A", "L+B+A", "L+X", "L+B+X",
                                    "L+A+X", "L+r", "L+B+r", "L+B+Y", "L+Y", "R",
                                )),
                                goal="door",
                                goal_x=(0, 50),
                                goal_y=(865, 922),
                                need=((0x09CA, 1, s0), (0x09CA, 1, s0 - 1)),
                                watch=((_ICE_GATE_DOOR_TILE, 0x1000), (0x09CA, 1), (0x0CCE, 1)),
                                reward=(
                                    (_ICE_GATE_DOOR_TILE, 0x1000, 8, 220.0),
                                    (_ICE_GATE_DOOR_TILE, 0x1000, 0, 420.0),
                                ),
                                chunk=2,
                                width=180,
                                per_cell=28,
                                tube=72.0,
                                speed_weight=14.0,
                                energy_weight=4.0,
                                max_frames=70,
                                extra_frames=4,
                                smooth=False,
                            ),
                        ),
                        ROOM_ICE_GATE,
                        label=f"{label}_door",
                        keep=3,
                        settle_frames=ICE_GATE_SETTLE_FRAMES,
                    )
                    if int(out.selected_item) != 0:
                        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_reset")
                    return session.state
                except TimeoutError:
                    _open_ice_super_and_enter(session, label, single_super=True)
                    return wait_ordinary_room(
                        session, ROOM_ICE_GATE, settle_frames=ICE_GATE_SETTLE_FRAMES, label=label
                    )
            except TimeoutError:
                pass

        here = (int(session.state.samus_x), int(session.state.samus_y))
        guide = (here, *_FLOOR_TO_LIP_GUIDE[1:]) if here[0] >= 120 else (
            here, (96, 1340), (112, 1255), (72, 1165), (78, 1075), (104, 980), (68, 923),
        )
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUSINESS,
                guide=guide,
                chords=_FLOOR_TO_LIP_CHORDS,
                goal="region",
                goal_x=(ICE_SUPER_DOOR_X, ICE_SUPER_LIP_X_MAX),
                goal_y=(ICE_SUPER_Y_MIN, 935),
                goal_grounded=True,
                max_frames=600,
            ),
            label=label,
        )
    _open_ice_super_and_enter(session, label, single_super=single_super)
    state = wait_ordinary_room(session, ROOM_ICE_GATE, settle_frames=ICE_GATE_SETTLE_FRAMES, label=label)
    for _ in range(40):
        st = hold(session, 1, reason=f"{label}_stand")
        if int(st.velocity_y) == 0 and int(st.pose) in (1, 2, 9, 10) and int(st.door_transition) == 0:
            return st
    return state


def play_business_floor_to_ice_gate_v11(session: ControllerSession) -> SuperMetroidState:
    """V11 Business Center floor -> Ice Gate: beam to lip and spend exactly 1 Super on the green door."""
    return play_business_floor_to_ice_gate_search(session, single_super=True)


# ------------------------------------------------ PRKD: a Super from a floor Zeela
_SUPERS = 0x09CA
_SUPER_DROP_LIST = (0xEDDD, 0xEDE9)  # $86:EF04 drop type 5; type 0 ($ECA3) is nothing
_FLOOR_ZEELAS = (5, 4)  # on the two platforms over the Hi-Jump door, nearest first
_MAX_DROP_DELAY = 64
ZEELA_KILL = BeamSpec(
    room=ROOM_BUSINESS, guide=((39, 1419), (90, 1400), (97, 1330), (150, 1285)),
    chords=("-", "L", "R", "L+A", "R+A", "A", "X", "L+X", "R+X", "U+X", "D+X",
            "R+A+X", "L+A+X", "r+R+X", "r+L+X"),
    goal_x=(0, 256), goal_y=(0, 1800), chunk=3, width=120, per_cell=20, tube=90.0,
    max_frames=240, no_damage=True, smooth=True, jobs=4,
)
SUPER_PICKUP = replace(ZEELA_KILL, width=200, per_cell=30, max_frames=300, jobs=0)


class _Recorder:
    """A session that keeps every action it steps, to replay a trial on the real one."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.actions = inner, []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def step(self, action: np.ndarray, reason: str) -> SuperMetroidState:
        self.actions.append(action)
        return self.inner.step(action, reason)


def _super_drop(env: Any) -> tuple[int, int] | None:
    for slot in range(18):
        if (read_wram_u16(env, 0x1997 + 2 * slot) in (0xF337, 0xF345)
                and _SUPER_DROP_LIST[0] <= read_wram_u16(env, 0x1B47 + 2 * slot) < _SUPER_DROP_LIST[1]):
            return read_wram_u16(env, 0x1A4B + 2 * slot), read_wram_u16(env, 0x1A93 + 2 * slot)
    return None


def _zeela_trial(session: Any, delay: int, label: str) -> tuple[int, int] | None:
    """Wait ``delay`` frames (the drop roll follows the RNG), then kill alive floor Zeelas
    until one rolls a Super; the drop is decided about 20f after the kill."""
    alive = [slot for slot in _FLOOR_ZEELAS if read_wram_u16(session.env, 0x0F8C + 0x40 * slot) > 0]
    if not alive:
        return None
    if delay:
        hold(session, delay, reason=f"{label}_delay")
    for slot in alive:
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(session, replace(ZEELA_KILL, guide=(here, *ZEELA_KILL.guide[1:]),
                                   goal_words=((0x0F8C + 0x40 * slot, 1, 0),)), label=f"{label}_kill")
        for _ in range(40):
            hold(session, 1, reason=f"{label}_roll")
            drop = _super_drop(session.env)
            if drop:
                return drop
    return None


def _take_zeela_super(session: ControllerSession, label: str) -> None:
    env = session.env
    if not any(read_wram_u16(env, 0x0F8C + 0x40 * slot) > 0 for slot in _FLOOR_ZEELAS):
        raise TimeoutError(f"{label}: all floor Zeelas already dead: {session.state}")
    start = env.em.get_state()
    found = None
    for delay in range(_MAX_DROP_DELAY):
        env.em.set_state(start)
        env.data.update_ram()
        trial = _Recorder(RolloutSession(env))
        try:
            drop = _zeela_trial(trial, delay, label)
        except TimeoutError:
            continue
        if drop:
            found = trial.actions, drop
            break
    env.em.set_state(start)
    env.data.update_ram()
    if found is None:
        raise TimeoutError(f"{label}: no Zeela Super drop within {_MAX_DROP_DELAY} delays: {session.state}")
    actions, target = found
    for action in actions:
        session.step(action, f"{label}_kill")
    if _super_drop(env) != target:
        raise RuntimeError(f"{label}: the replayed kill lost its Super drop at {target}")
    print(f"[{label}] Zeela Super drop at {target} after {len(actions)}f", flush=True)
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(session, replace(SUPER_PICKUP, guide=(here, target),
                               goal_words=((_SUPERS, 1, session.state.super_missiles + 1),)),
              label=f"{label}_pickup")


def play_prkd_business_to_ice_gate(session: ControllerSession) -> SuperMetroidState:
    """PRKD row 83: Business Center floor to Ice Gate, first farming the door's Super if short."""
    label = "prkd_business_to_ice_gate"
    require_room(session, ROOM_BUSINESS, label)
    # Supers still needed before the R100 Bat Cave restock: green doors here, at
    # R93 Cathedral and R97 Speed Booster Hall, plus the R92 Cathedral Entrance
    # red door unless M>=5 carries it (R96 farms Gamets if it enters S0 M<5).
    # Farm the shortfall here, where a Zeela drop is close.
    need = 3 + (1 if session.state.missiles < 5 else 0)
    if session.state.super_missiles < need:
        print(
            f"[{label}] S={session.state.super_missiles} M={session.state.missiles}: "
            f"farming Zeela Supers up to {need} for the R83/R92/R93/R97 doors",
            flush=True,
        )
        unmorph(session)
        select_weapon(session, 0)
        for _ in range(need - session.state.super_missiles):
            try:
                _take_zeela_super(session, label)
            except TimeoutError as exc:
                # The door here needs one; past that, R96 farms Gamets if still short.
                if session.state.super_missiles < 1:
                    raise
                print(f"[{label}] stopping at S={session.state.super_missiles}: {exc}", flush=True)
                break
    return play_business_floor_to_ice_gate_v11(session)


__all__ = [
    "SUPER_PICKUP",
    "ZEELA_KILL",
    "play_prkd_business_to_ice_gate",
    "play_business_floor_to_ice_gate_search",
    "play_business_floor_to_ice_gate_v11",
    "play_business_to_ice_gate",
]
