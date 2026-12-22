"""PRKD rows 30-33: Terminator, Green Pirates Shaft, Lower Mushrooms and the Green
Brinstar elevator, each a TAS-follow of the 4010M post-Torizo slices
(``tas/slices/post_torizo_4010M``), chained from R29's Alcatraz exit.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import require_room
from super_metroid.routes.rooms.room_ids import (
    ROOM_GREEN_ELEVATOR,
    ROOM_GREEN_MAIN_SHAFT,
    ROOM_GREEN_PIRATES,
    ROOM_LOWER_MUSHROOMS,
    ROOM_TERMINATOR,
)
from super_metroid.routes.runtime import ControllerSession

_SLICES = "post_torizo_4010M"
_SELECT = 1 << 13  # pad bit; the movie arms Missiles here, and R34 needs all 5 kept
_MAX_ENERGY = 0x09C4
# Terminator trace states: the first after the Energy Tank box at (132, 667), and the
# last standing run before the movie jumps, morphs and rolls under the sloped ceiling.
_TERMINATOR_TANK_STATE = 242
_TERMINATOR_RUN_END = 246
_TERMINATOR_WEST_CAP = 0x11C84  # col 1, row 38 of the 96-block-wide room


def _load_beam_only(room: int):
    """The room's movie with every Select press removed, so a follow never arms Missiles."""
    from dataclasses import replace

    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import TasRoom

    ref = TasRoom.load(room, TAS_SLICE_DIR / _SLICES).sanitized()
    return replace(
        ref,
        raw_pads=tuple(pad & ~_SELECT for pad in ref.raw_pads),
        pads=tuple(pad & ~_SELECT for pad in ref.pads),
        tail=tuple(pad & ~_SELECT for pad in ref.tail),
    )


def _follow_room(
    session: ControllerSession, room: int, dest: int, label: str, *, door_frame: int, stall: int = 160,
    pickups: tuple[tuple[int, int, int], ...] = (),
) -> SuperMetroidState:
    """Follow the movie's room through its door; ``door_frame`` is the movie's door touch.

    ``stall`` must outlast any message box on the way (an item box freezes motion ~400f).
    ``pickups`` are :class:`Follow` item checks, so a path that walks past the item loses.
    """
    from super_metroid.routes.skills.tas_follow import Follow, play_tas_room

    require_room(session, room, label)
    ref = _load_beam_only(room)
    play_tas_room(
        session,
        ref,
        (Follow(goal=None, max_frames=door_frame + 120, stall=stall, pickups=pickups, retries=((24.0, 500, 24),)),),
        dest=dest,
        label=label,
        door_limit=48,
    )
    return session.state


def play_prkd_terminator_tas(session: ControllerSession) -> SuperMetroidState:
    """R30: Terminator (0x990D -> 0x99BD): follow the movie through the Energy Tank box,
    then a one-frame beam leg for the jump, morph and roll under the slopes to the west door."""
    from super_metroid.routes.rooms.wave.searched import cap_open
    from super_metroid.routes.skills.beam import BeamSpec
    from super_metroid.routes.skills.tas_follow import Finish, Follow, play_tas_room

    label = "prkd_terminator_tas"
    require_room(session, ROOM_TERMINATOR, label)
    ref = _load_beam_only(ROOM_TERMINATOR)
    roll = BeamSpec(
        room=ROOM_TERMINATOR,
        guide=((104, 667), (93, 666), (83, 675), (73, 670), (60, 665), (35, 665), (15, 665)),
        chords=("L", "L+B", "L+X", "L+B+X", "L+A", "A", "D", "D+L", "D+A", "-"),
        goal="door",
        goal_x=(0, 40),
        goal_y=(640, 690),
        chunk=1,
        width=240,
        per_cell=24,
        tube=40.0,
        max_frames=90,
        extra_frames=4,
        **cap_open(_TERMINATOR_WEST_CAP),
    )
    play_tas_room(
        session,
        ref,
        (
            Follow(goal=_TERMINATOR_RUN_END, max_frames=760, stall=480,
                   pickups=((_TERMINATOR_TANK_STATE, _MAX_ENERGY, 100),), retries=((24.0, 500, 24),)),
            Finish((roll,), seeds=4, kept=3),
        ),
        dest=ROOM_GREEN_PIRATES,
        label=label,
        door_limit=48,
    )
    return session.state


def play_prkd_green_pirates_tas(session: ControllerSession) -> SuperMetroidState:
    """R31: Green Pirates Shaft (0x99BD -> 0x9969), movie door at 346f."""
    return _follow_room(
        session, ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS, "prkd_green_pirates_tas", door_frame=346,
    )


# Green Pirates Shaft ledge tops, top to bottom; Samus zigzags off alternate ends.
_GP_LEDGES = (1163, 1243, 1323, 1403, 1483, 1563)
_GP_FLOOR_Y = 1641  # below the last ledge band: the floor run to the west door


def _gp_zigzag(session: ControllerSession, turn_dy: int, shot_phase: int, lim: int) -> bool:
    """Run off each ledge's open end and turn back ``turn_dy`` px into the fall (the R181
    zigzag, :func:`tourian.entry.play_green_pirates_fast`), then run west along the floor
    shooting the blue door. True once the door transition starts."""
    from super_metroid.routes.controller_common import hold

    prev, stall = (session.state.samus_x, session.state.samus_y), 0
    for frame in range(lim):
        st = session.state
        if st.room_id != ROOM_GREEN_PIRATES or st.game_state != 8 or st.door_transition:
            return st.room_id in (ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS)
        if (st.samus_x, st.samus_y) == prev:
            stall += 1
            if stall >= 60:
                return False
        else:
            prev, stall = (st.samus_x, st.samus_y), 0
        y = st.samus_y
        band = next((i for i, ly in enumerate(_GP_LEDGES) if y < ly + 78), len(_GP_LEDGES))
        if band < len(_GP_LEDGES):
            going_r = band % 2 == 1
            want_r = (not going_r) if y >= _GP_LEDGES[band] + turn_dy else going_r
        else:
            want_r = False
        d = "RIGHT" if want_r else "LEFT"
        if st.vertical_direction == 0 and (st.facing_right != want_r):
            btns: tuple[str, ...] = (d,)
        else:
            sh = frame % 6 == shot_phase and (y < 1565 or (y >= _GP_FLOOR_Y and st.samus_x <= 150))
            pump = frame % 2 == 0 and st.vertical_direction == 0 and not sh
            btns = (d, "B") + (("L",) if pump else ()) + (("X",) if sh else ())
        if stall >= 16 and stall % 18 < 7:
            btns = (*btns, "A")
        hold(session, 1, *btns, reason="prkd_green_pirates_clean")
    return False


_GP_PIRATE_ID = 0xF693
_GP_MORPH_POSES = frozenset({29, 30, 31, 39, 40, 49, 50, 55, 56, 65, 121, 122, 123, 124, 125, 126, 127, 128})


def _gp_missile_zigzag(
    session: ControllerSession, turn_dy: int, sh_dx: int, lim: int, *, use_missiles: bool = True,
) -> bool:
    """Zeni-style 0-damage zigzag down Green Pirates Shaft, 1-shotting pirates with Missiles.

    Unmorphs cleanly from Terminator's roll entry, zigzags off alternate ledges, fires 1
    Missile (100 dmg vs 90 HP) at grounded pirates on the same band, and switches back to
    Beam for the bottom west door. True once the door transition starts.
    """
    from super_metroid.routes.controller_common import hold

    env = session.env
    prev, stall = (session.state.samus_x, session.state.samus_y), 0
    last_shot = -20
    for frame in range(lim):
        st = session.state
        if st.room_id != ROOM_GREEN_PIRATES or st.game_state != 8 or st.door_transition:
            return st.room_id in (ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS)
        if (st.samus_x, st.samus_y) == prev:
            stall += 1
            if stall >= 60:
                return False
        else:
            prev, stall = (st.samus_x, st.samus_y), 0
        if int(st.pose) in _GP_MORPH_POSES:
            hold(session, 1, *(("UP", "LEFT") if frame % 2 == 0 else ("LEFT",)), reason="prkd_gp_unmorph")
            continue
        y = int(st.samus_y)
        band = next((i for i, ly in enumerate(_GP_LEDGES) if y < ly + 78), len(_GP_LEDGES))
        if band < len(_GP_LEDGES):
            going_r = band % 2 == 1
            want_r = (not going_r) if y >= _GP_LEDGES[band] + turn_dy else going_r
        else:
            want_r = False
        d = "RIGHT" if want_r else "LEFT"
        pirate_ahead = False
        if use_missiles and y < 1580 and int(st.missiles) > 0:
            ram = env.get_ram()
            for slot in range(5):
                base = 0x0F78 + slot * 0x40
                if (int(ram[base]) | (int(ram[base + 1]) << 8)) == _GP_PIRATE_ID:
                    ex = int(ram[base + 2]) | (int(ram[base + 3]) << 8)
                    ey = int(ram[base + 6]) | (int(ram[base + 7]) << 8)
                    dx = (ex - int(st.samus_x)) if want_r else (int(st.samus_x) - ex)
                    if abs(ey - y) <= 16 and 4 <= dx <= sh_dx:
                        pirate_ahead = True
                        break
        if st.vertical_direction == 0 and (st.facing_right != want_r):
            btns: tuple[str, ...] = (d,)
        else:
            bl = [d, "B"]
            if use_missiles and y < 1580 and int(st.missiles) > 0:
                if int(st.selected_item) != 1 and frame % 2 == 0:
                    bl.append("SELECT")
                elif pirate_ahead and st.vertical_direction == 0 and int(st.selected_item) == 1 and frame - last_shot >= 14:
                    bl.append("X")
                    last_shot = frame
            elif y >= 1580:
                if int(st.selected_item) != 0:
                    bl.append("Y")
                elif int(st.samus_x) <= 150 and frame % 6 == 0:
                    bl.append("X")
            if st.vertical_direction == 0 and frame % 2 == 0 and "X" not in bl and "SELECT" not in bl:
                bl.append("L")
            btns = tuple(bl)
        if stall >= 16 and stall % 18 < 7:
            btns = (*btns, "A")
        hold(session, 1, *btns, reason="prkd_green_pirates_clean")
    return False


def play_prkd_green_pirates_clean(session: ControllerSession) -> SuperMetroidState:
    """R31: Green Pirates Shaft (0x99BD -> 0x9969) at zero damage (+60 HP over TAS).

    The TAS line damage-boosts through three pirates (-60 HP, 536f, keeps M=5 for R34).
    Zeni's clean line 1-shots pirates with Missiles at 0 damage (~625f, E=199, M=0..4).
    Probes beam-only and Zeni Missile-zigzag on a scratch rollout emulator (never restoring
    the recording session), prefers M>=5 clean clears when available, else the clean
    Missile line with highest surviving Missiles, else falls back to the TAS line.
    """
    from super_metroid.dev import common
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_green_pirates_clean"
    require_room(session, ROOM_GREEN_PIRATES, label)
    start = session.env.em.get_state()
    e0 = int(session.state.health)
    trial_env = common.make_search_env(skip_dsp=True)
    # Rank: (0=beam/1=missile, -(missiles>=5), -missiles, door_f, mode, turn_dy, param)
    best: tuple[int, int, int, str, int, int] | None = None
    try:
        for turn_dy in (2, 3, 4, 6, 8):
            for phase in range(6):
                trial_env.em.set_state(start)
                trial_env.data.update_ram()
                trial = RolloutSession(trial_env)
                if not _gp_zigzag(trial, turn_dy, phase, 560):
                    continue
                if int(trial.state.health) < e0:
                    continue
                m = int(trial.state.missiles)
                cand = (0 if m >= 5 else 1, -m, trial.frame, "beam", turn_dy, phase)
                if best is None or cand < best:
                    best = cand
        for turn_dy in (2, 4, 6, 8, 12):
            for sh_dx in (55, 75, 95, 125, 160):
                trial_env.em.set_state(start)
                trial_env.data.update_ram()
                trial = RolloutSession(trial_env)
                if not _gp_missile_zigzag(trial, turn_dy, sh_dx, 560, use_missiles=True):
                    continue
                if int(trial.state.health) < e0:
                    continue
                m = int(trial.state.missiles)
                cand = (0 if m >= 5 else 1, -m, trial.frame, "missile", turn_dy, sh_dx)
                if best is None or cand < best:
                    best = cand
    finally:
        trial_env.close()
    if best is None:
        print(f"[{label}] no clean zigzag; TAS line", flush=True)
        return play_prkd_green_pirates_tas(session)
    _m5, neg_m, door_f, mode, turn_dy, param = best
    print(f"[{label}] {mode} zigzag turn_dy={turn_dy} param={param}: door at {door_f}f, 0 damage, M={-neg_m}", flush=True)
    if mode == "beam":
        ok = _gp_zigzag(session, turn_dy, param, door_f + 4)
    else:
        ok = _gp_missile_zigzag(session, turn_dy, param, door_f + 4, use_missiles=True)
    if not ok:
        raise RuntimeError(f"{label}: replay of the probed {mode} zigzag missed the door at {session.state}")
    return wait_ordinary_room(session, ROOM_LOWER_MUSHROOMS, settle_frames=320, label=label)


def play_prkd_lower_mushrooms_tas(session: ControllerSession) -> SuperMetroidState:
    """R32: Lower Mushrooms (0x9969 -> 0x9938), movie door at 226f."""
    return _follow_room(
        session, ROOM_LOWER_MUSHROOMS, ROOM_GREEN_ELEVATOR, "prkd_lower_mushrooms_tas", door_frame=226,
    )


def play_prkd_green_elevator_tas(session: ControllerSession) -> SuperMetroidState:
    """R33: Green Brinstar Elevator (0x9938 -> 0x9AD9), boards at 70f and rides down."""
    return _follow_room(
        session, ROOM_GREEN_ELEVATOR, ROOM_GREEN_MAIN_SHAFT, "prkd_green_elevator_tas", door_frame=70,
    )


__all__ = [
    "play_prkd_green_elevator_tas",
    "play_prkd_green_pirates_clean",
    "play_prkd_green_pirates_tas",
    "play_prkd_lower_mushrooms_tas",
    "play_prkd_terminator_tas",
]
