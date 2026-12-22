"""Parlor (0x92FD) first descent toward Climb — moonfall policy.

Public policy: https://wiki.supermetroid.run/Parlor_and_Alcatraz and
https://wiki.supermetroid.run/Moonwalk (Parlor fall ~8.10s regular →
~7.50s moonfall; listed save 0.20s). Then a double set of downbacks into
the floor Climb door.

Enter from Landing Site (Parlor node 4, top-right). Dash left across the
top corridor (jump at x≈1127 clears the first Geemer), spinning moonfall
at the left-shaft lip (x≤360), LEFT off the grass platforms, LEFT+X+L
into the floor Climb door (node 7) ~(393, 1248).

Moonwalk is a file option (``$09E4``). This hop pokes it **on** at entry
and **off** after Climb settle so the Climb seed keeps moonwalk-off inputs.

Assisted product still plays the Parlor seed. Flip
:data:`PARLOR_MOONFALL_ON_CLEAN` only after the pin dual is green and faster,
and Climb still clears from the new seat.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from retro_harness.actions import buttons, idle_action
from super_metroid.ram import FACING_RIGHT, SuperMetroidState, parse_state, set_moonwalk
from super_metroid.routes.controller_common import wait_ordinary_room
from super_metroid.routes.rooms.room_ids import ROOM_CLIMB, ROOM_FLYWAY, ROOM_PARLOR
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam, play_door_leg
from super_metroid.routes.skills.knockback import is_knockback
from super_metroid.routes.skills.moonfall import (
    WIKI_URL,
    initiate_moonfall,
    is_airborne,
    is_moonfalling,
    is_moonwalking,
    require_moonwalk_on,
    search_moonfall_start,
)

Phase = Literal[
    "plant",
    "run",
    "face",
    "moonwalk",
    "jump",
    "fall",
    "downback",
    "exit",
    "done",
]

# Parlor 5×5. Top corridor y<220. Left shaft map col 1 (x 256–512).
# Seed: dash LEFT+B from the landing door, jump at x≈1127 to clear the
# first Geemer ledge, then moonfall from the left-shaft lip ~x=360.
LEDGE_X = 390
LIP_X = 365
SHAFT_LIP_X = 360
GEEMER_JUMP_X = 1130
SHAFT_X = 425
TOP_Y_MAX = 220
AIM_Y = 1300
BOTTOM_Y = 1180
DOOR_X = 393
DOOR_X_LO = 360
DOOR_X_HI = 430
CLIMB_SETTLE = 180
JUMP_HOLD = 3
SPIN_HOLD = 4

# Default off: seed remains the assisted/clean product hop until the probe
# dual-greens from a Parlor enter pin and Climb still leaves from the seat.
PARLOR_MOONFALL_ON_CLEAN = False


@dataclass(frozen=True)
class ParlorMoonfallTrack:
    phase: Phase = "plant"
    held: int = 0


def parlor_moonfall_enabled(session: ControllerSession) -> bool:
    """Whether this session should replace the Parlor seed with moonfall."""
    override = getattr(session, "parlor_moonfall", None)
    if override is not None:
        return bool(override)
    if not PARLOR_MOONFALL_ON_CLEAN:
        return False
    assist = getattr(session, "assist", None)
    if assist is None:
        return False
    return not bool(getattr(assist, "enabled", True))


def _steer_x(x: int, target: int) -> tuple[str, ...]:
    if x < target - 12:
        return ("RIGHT",)
    if x > target + 12:
        return ("LEFT",)
    return ()


def parlor_moonfall_action(
    state,
    track: ParlorMoonfallTrack,
    *,
    fast_drop: bool = False,
) -> tuple[tuple[str, ...], ParlorMoonfallTrack]:
    """One-frame Parlor moonfall policy (ROM-free).

    Live probe: run left on the top, left-lip moonfall down the Alcatraz
    shaft, downback into the floor Climb door. First-descent planet is
    typically not awake (no Ripper/Geemer).
    """
    x = int(state.samus_x)
    y = int(state.samus_y)
    room = int(state.room_id)
    phase = track.phase
    held = track.held
    grounded = not is_airborne(state)

    if room == ROOM_CLIMB:
        return (), replace(track, phase="done", held=0)
    if room != ROOM_PARLOR and phase != "exit":
        return ("LEFT",), replace(track, phase="exit", held=0)

    if is_knockback(state) and phase not in ("done", "exit"):
        nxt: Phase = "fall" if y > TOP_Y_MAX else "run"
        names = ("LEFT", "B", "A") if held % 2 == 0 else ("LEFT", "B")
        return names, replace(track, phase=nxt, held=held + 1)

    if phase == "plant":
        if int(state.game_state) == 11:
            # Match seed: dash LEFT+B through the landing door.
            return ("LEFT", "B"), replace(track, held=held + 1)
        if y > 400:
            return ("LEFT",), replace(track, phase="fall", held=0)
        if grounded:
            return ("LEFT", "B"), replace(track, phase="run", held=0)
        return ("LEFT", "B"), replace(track, held=held + 1)

    if phase == "run":
        if y > TOP_Y_MAX + 50:
            return ("LEFT", "A"), replace(track, phase="fall", held=0)
        if x <= LEDGE_X and y < TOP_Y_MAX + 40:
            if grounded:
                return ("RIGHT",), replace(track, phase="face", held=0)
            return (), replace(track, held=held + 1)
        # Seed jump at x≈1127 y≈163 (pose 26) clears the Geemer ledge.
        jumping = is_airborne(state) and x > 900
        want_jump = (grounded and 1000 < x <= GEEMER_JUMP_X) or jumping
        if want_jump:
            return ("LEFT", "B", "A"), replace(track, held=held + 1)
        return ("LEFT", "B"), replace(track, held=held + 1)

    if phase == "face":
        if y > TOP_Y_MAX + 50:
            return ("LEFT",), replace(track, phase="fall", held=0)
        if grounded and int(state.facing) == FACING_RIGHT:
            held += 1
            if held >= 2:
                return ("LEFT", "X", "L"), replace(track, phase="moonwalk", held=0)
            return (), replace(track, held=held)
        return ("RIGHT",), replace(track, held=0)

    if phase == "moonwalk":
        if is_airborne(state):
            return ("LEFT", "A"), replace(track, phase="fall", held=0)
        moonwalking = is_moonwalking(state)
        lip = LIP_X if y < 160 else SHAFT_LIP_X
        if fast_drop and y >= 160:
            lip = 363
        if moonwalking and x <= lip:
            return ("LEFT", "X", "L", "A"), replace(track, phase="jump", held=0)
        if held > 90 and x <= lip + 12:
            return ("LEFT", "X", "L", "A"), replace(track, phase="jump", held=0)
        return ("LEFT", "X", "L"), replace(track, held=held + 1)

    if phase == "jump":
        held += 1
        if is_moonfalling(state) and held >= JUMP_HOLD:
            return ("RIGHT", "A"), replace(track, phase="fall", held=0)
        if held <= JUMP_HOLD:
            return ("LEFT", "X", "L", "A"), replace(track, held=held)
        if held <= JUMP_HOLD + SPIN_HOLD:
            return ("RIGHT", "A"), replace(track, held=held)
        return ("RIGHT",), replace(track, phase="fall", held=0)

    if phase == "fall":
        if grounded and y >= BOTTOM_Y - 80:
            return ("LEFT", "X", "L"), replace(track, phase="downback", held=0)
        if y >= BOTTOM_Y:
            return ("LEFT", "X", "L"), replace(track, phase="downback", held=0)
        if grounded and y < BOTTOM_Y - 80:
            # Seed: downback RIGHT off the y≈173 ledge, LEFT off later
            # grass platforms. Do not re-moonfall on every seat.
            if 160 <= y <= 190 and x < 420:
                return ("RIGHT", "DOWN", "B"), replace(track, held=held + 1)
            return ("LEFT",), replace(track, held=held + 1)
        if y >= AIM_Y:
            steer = _steer_x(x, DOOR_X)
            return steer + ("L", "X"), replace(track, held=held + 1)
        # Aim left of the grass platforms in the middle of the shaft.
        shaft_x = 403 if fast_drop and 480 <= y < 820 else SHAFT_X
        steer = _steer_x(x, shaft_x)
        return steer if steer else ("RIGHT",), replace(track, held=held + 1)

    if phase == "downback":
        if room == ROOM_CLIMB:
            return (), replace(track, phase="done", held=0)
        # Live pin: LEFT+X+L from the falling y≈1183 seat clips the floor door.
        if y >= 1170:
            return ("LEFT", "X", "L"), replace(track, phase="exit", held=0)
        if x < 420:
            return ("RIGHT",), replace(track, held=held + 1)
        if x > 435:
            return ("LEFT",), replace(track, held=held + 1)
        return ("LEFT",), replace(track, held=held + 1)

    if phase == "exit":
        if room == ROOM_CLIMB:
            return (), replace(track, phase="done", held=0)
        return ("LEFT", "X", "L"), replace(track, held=held + 1)

    return (), track


def play_parlor_to_climb_moonfall(
    session: ControllerSession,
    *,
    max_frames: int = 1800,
    restore_moonwalk: bool = True,
    use_menu_setting: bool = False,
) -> None:
    """Cross Parlor into Climb using spinning Moonfall."""
    env = None
    if not use_menu_setting:
        env = getattr(session, "env", None)
        if env is None:
            raise RuntimeError("parlor moonfall needs session.env for $09E4 poke")
        set_moonwalk(env, True)
        session.state = parse_state(env.get_ram(), frame=session.frame)
    require_moonwalk_on(session.state, label="parlor_moonfall")
    if session.state.room_id != ROOM_PARLOR and session.state.game_state not in (8, 11):
        raise RuntimeError(
            f"parlor moonfall: expected Parlor 0x{ROOM_PARLOR:04X}, got {session.state}"
        )

    track = ParlorMoonfallTrack()
    for _ in range(max_frames):
        names, track = parlor_moonfall_action(session.state, track, fast_drop=use_menu_setting)
        action = buttons(*names) if names else idle_action()
        session.step(action, f"parlor_moonfall_{track.phase}")
        if track.phase == "done" or session.state.room_id == ROOM_CLIMB:
            break
    else:
        raise TimeoutError(
            f"parlor moonfall missed Climb after {max_frames}f: {session.state} "
            f"phase={track.phase} ({WIKI_URL})"
        )

    if session.state.room_id != ROOM_CLIMB or session.state.game_state == 11:
        for _ in range(CLIMB_SETTLE):
            state = session.step(idle_action(), "parlor_moonfall_climb_settle")
            if state.room_id == ROOM_CLIMB and state.game_state == 8:
                break
        else:
            raise TimeoutError(f"moonfall leave did not settle: {session.state}")
    if env is not None and restore_moonwalk:
        set_moonwalk(env, False)
        session.state = parse_state(env.get_ram(), frame=session.frame)


def play_parlor_to_climb_moonfall_clean(session: ControllerSession) -> None:
    """Run the descent with Moon Walk enabled through the menu."""
    play_parlor_to_climb_moonfall(session, use_menu_setting=True)


# First visit on the WR line (Zeni 2026 and Oats 2023, youtube RV503vm1Ee4 at
# 1:24): land on the ledge's left side, moonwalk off it into a moonfall, land on
# the middle platform between the two side doors, dash off its right edge and
# shoot the block over the Climb hatch on the way down. The top run alternates
# the L shoulder frame by frame where that runs faster (the Sniq TAS does it
# throughout; 226f to the ledge against 247f without). Entry to Climb settle from
# the PRKD v3 row-13 entry: see docs/plan.md (v3 tape 868f).
_TOP_GUIDE = ((1235, 139), (1000, 100), (930, 91), (700, 187), (527, 139), (420, 171), (360, 235))
_MIDDLE_GUIDE = ((328, 254), (372, 375), (405, 539), (414, 608), (404, 731), (405, 855))
_BOTTOM_GUIDES = (
    ((441, 901), (430, 929), (425, 963), (425, 1044), (422, 1124), (421, 1164), (412, 1206), (412, 1241)),
    ((420, 930), (414, 1030), (430, 1140), (404, 1215), (384, 1250)),
    ((372, 1016), (360, 1040), (356, 1112), (344, 1136), (348, 1208), (376, 1248)),
)
# Climb's top floor is split by a post at (395, 107); landing right of it lets
# Climb fall its right wall onto the Pit door (Sniq TAS line), 36f faster than
# the left lip, so the door leg aims there.
_CLIMB_RIGHT_PIECE = (395, 425)
# Shot block over the Climb hatch (row 1232, cols 22-25): level word, type 0 once broken.
_HATCH_BLOCK = (0x1304E, 0x1000, 0)
def play_parlor_descent_searched(session: ControllerSession) -> SuperMetroidState:
    """Parlor first visit, entry to Climb settle, on the WR line. Nothing writes RAM."""
    st = session.state
    if st.room_id != ROOM_PARLOR or st.samus_y > TOP_Y_MAX:
        raise RuntimeError(f"Parlor descent needs the top corridor: {st}")
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR, guide=((st.samus_x, st.samus_y),) + _TOP_GUIDE[1:],
        chords=("L+B", "L+B/L+B+l", "L+B+l/L+B", "-", "L+B+A", "L+A"), goal_x=(340, 380), goal_y=(232, 238),
        goal_grounded=True, chunk=2, width=300, per_cell=300, tube=60.0, max_frames=320, extra_frames=4,
    ), label="parlor_top")
    search_moonfall_start(session, clear_y=262, label="parlor_moonwalk", sides=("L",))
    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR, guide=((st.samus_x, st.samus_y),) + tuple(p for p in _MIDDLE_GUIDE if p[1] > st.samus_y + 8), chords=("-", "L", "R"),
        goal_x=(380, 436), goal_y=(855, 863), goal_grounded=True, chunk=2, width=300, per_cell=300,
        tube=48.0, max_frames=170, extra_frames=4, moonfall=True,
    ), label="parlor_middle")
    # Dash off the platform's right edge: the left edge drops onto the ledges below.
    for _ in range(40):
        st = session.step(chord("R+B"), "parlor_dash_off")
        if st.samus_y > 862 and session.env.data.memory.blocks[0x7E0000][0x0A1F] in (2, 3, 6):
            break
    else:
        raise RuntimeError(f"parlor: did not leave the middle platform: {session.state}")
    pos = (session.state.samus_x, session.state.samus_y)
    specs = [BeamSpec(
        room=ROOM_PARLOR, guide=(pos,) + guide,
        chords=("-", "L", "R", "L+B", "R+B", "D+X", "L+D+X", "R+D+X", "X+l", "L+X+l", "R+X+l"),
        goal="door", goal_x=_CLIMB_RIGHT_PIECE, goal_y=(1200, 1280), chunk=2, width=300, per_cell=12,
        tube=64.0, max_frames=200, extra_frames=8, moonfall=True, reward=(_HATCH_BLOCK + (150.0,),),
    ) for guide in _BOTTOM_GUIDES]
    return play_door_leg(session, specs, ROOM_CLIMB, label="parlor_bottom", keep=4, settle_frames=400)


# Second Parlor visit: from the Climb hatch up the left shaft, over the top
# and down the right side to the Flyway door.
_RETURN_UP = (
    (410, 1209), (345, 1170), (365, 1100), (370, 1030), (415, 980), (455, 910),
    (450, 865), (400, 820), (370, 790), (410, 710), (370, 660), (420, 560),
    (380, 520), (440, 430), (430, 330), (460, 300), (415, 230), (390, 220),
    (400, 160), (446, 134), (540, 150),
)
_RETURN_DOWN = (
    (460, 140), (540, 150), (600, 185), (720, 188), (840, 190), (845, 300),
    (860, 470), (810, 475), (880, 490), (890, 630), (950, 651), (1007, 651),
)


def play_parlor_climb_to_flyway(session: ControllerSession) -> None:
    """Parlor from the lower Climb hatch into Flyway on two beam legs."""
    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and state.game_state == 8
        and state.door_transition == 0
        and state.samus_y > 1000
        and getattr(session, "env", None) is not None
    ):
        raise RuntimeError(f"Parlor return needs the seat above the Climb hatch: {state}")
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR, guide=_RETURN_UP,
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U", "X", "L+X", "R+X"),
        goal_x=(470, 600), goal_y=(80, 200), width=160, per_cell=20, tube=80.0,
        max_frames=1100, smooth=True,
    ), label="parlor_return_up")
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR, guide=_RETURN_DOWN,
        chords=("-", "L", "R", "R+B", "L+B", "R+A", "L+A", "R+A+B", "D", "X", "R+X", "D+X"),
        goal="door", goal_x=(940, 1100), goal_y=(560, 720), width=160, per_cell=24,
        tube=64.0, max_frames=700, smooth=True,
    ), label="parlor_return_door")
    wait_ordinary_room(session, ROOM_FLYWAY, settle_frames=320, label="parlor_return")


def play_parlor_climb_to_flyway_tas(session: ControllerSession) -> SuperMetroidState:
    """Parlor from the Climb hatch to Flyway (0x92FD -> 0x9879) via Sniq 3653M TAS-follow.

    Bridges the single illegal L+R frame (f74) with a short ``Follow`` step and
    replays the clean stretches verbatim, falling back to a wider follow and
    then :func:`play_parlor_climb_to_flyway` on off-TAS entries.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import Follow, Replay, TasRoom, play_tas_room

    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and state.game_state == 8
        and state.door_transition == 0
        and state.samus_y > 1000
        and getattr(session, "env", None) is not None
    ):
        raise RuntimeError(f"Parlor TAS return needs the seat above the Climb hatch: {state}")

    slice_dir = TAS_SLICE_DIR / "return_any_3653M"
    plans = (
        (
            Follow(goal=25, max_frames=60, width=64, per_cell=8, retries=((24.0, 96, 12),)),
            Replay(goal=68, near=16.0),
            Follow(goal=92, max_frames=50, width=72, per_cell=10, near=20.0, retries=((28.0, 120, 16),)),
            Replay(goal=525, near=18.0),
            Follow(max_frames=70, width=72, per_cell=10, near=20.0, retries=((28.0, 120, 16),)),
        ),
        (
            Follow(goal=345, max_frames=400, width=140, per_cell=16, retries=((26.0, 200, 20),)),
            Replay(goal=530, near=16.0),
            Follow(max_frames=120, width=140, per_cell=16),
        ),
    )
    try:
        ref = TasRoom.load(ROOM_PARLOR, slice_dir).sanitized()
    except FileNotFoundError as exc:
        print(f"[parlor_climb_to_flyway_tas] {exc}; falling back to beam", flush=True)
        play_parlor_climb_to_flyway(session)
        return session.state
    for idx, steps in enumerate(plans, start=1):
        try:
            play_tas_room(
                session,
                ref,
                steps,
                dest=ROOM_FLYWAY,
                label="parlor_climb_to_flyway_tas",
                gap_weight=2.0,
                door_limit=48,
            )
            return session.state
        except TimeoutError as exc:
            print(f"[parlor_climb_to_flyway_tas] plan {idx} failed: {exc}", flush=True)
    play_parlor_climb_to_flyway(session)
    return session.state


def play_parlor_descent_tas(session: ControllerSession) -> SuperMetroidState:
    """Parlor first visit (0x92FD -> 0x96BA) via sanitized Sniq 3653M TAS-follow.

    Falls back to :func:`play_parlor_descent_searched` if TAS-follow misses.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import (
        LEGAL_TRACK_CHORDS,
        Follow,
        Replay,
        TasRoom,
        play_tas_room,
    )

    st = session.state
    if st.room_id != ROOM_PARLOR or st.samus_y > TOP_Y_MAX:
        raise RuntimeError(f"Parlor TAS descent needs the top corridor: {st}")
    ref = TasRoom.load(ROOM_PARLOR, TAS_SLICE_DIR / "opening_any_3653M").sanitized()
    plans = (
        (
            Follow(goal=20, max_frames=45, width=96, per_cell=12, retries=((28.0, 160, 16),)),
            Replay(goal=202, near=20.0),
            Follow(goal=232, max_frames=50, width=120, per_cell=16, near=28.0, chords=LEGAL_TRACK_CHORDS),
            Replay(goal=len(ref.states) - 25, near=36.0),
            Follow(max_frames=70, width=120, per_cell=16, near=32.0, chords=LEGAL_TRACK_CHORDS),
        ),
        (
            Follow(goal=20, max_frames=50, width=120, per_cell=16, retries=((32.0, 180, 20),)),
            Replay(goal=202, near=24.0),
            Follow(max_frames=280, width=140, per_cell=18, near=32.0, chords=LEGAL_TRACK_CHORDS),
        ),
    )
    for idx, steps in enumerate(plans, start=1):
        try:
            play_tas_room(
                session, ref, steps,
                dest=ROOM_CLIMB, label="parlor_descent_tas", gap_weight=2.0, door_limit=12,
            )
            return session.state
        except TimeoutError as exc:
            print(f"[parlor_descent_tas] plan {idx} failed: {exc}", flush=True)
    return play_parlor_descent_searched(session)


def setup_then_fall(session: ControllerSession) -> None:
    """In-room initiate_moonfall then idle-steer (practice / dump)."""
    env = getattr(session, "env", None)
    if env is not None:
        set_moonwalk(env, True)
    initiate_moonfall(session, reason="parlor_setup")


__all__ = [
    "PARLOR_MOONFALL_ON_CLEAN",
    "ParlorMoonfallTrack",
    "BOTTOM_Y",
    "DOOR_X",
    "GEEMER_JUMP_X",
    "LEDGE_X",
    "LIP_X",
    "SHAFT_LIP_X",
    "SHAFT_X",
    "parlor_moonfall_action",
    "parlor_moonfall_enabled",
    "play_parlor_climb_to_flyway",
    "play_parlor_climb_to_flyway_tas",
    "play_parlor_descent_searched",
    "play_parlor_descent_tas",
    "play_parlor_to_climb_moonfall",
    "setup_then_fall",
]
