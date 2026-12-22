"""V11 fast Ice Beam route: TAS-style right-column entry and mockball return.

Replaces the slow V10 double-ladder route (rows 114-119, 5,213f in
``v11_tas_f_clean``):

1. :func:`play_ice_snake_to_ice_fast` (rows 114-115, ``0xA8B9 -> 0xA890``):
   skips the left snake ladder entirely. Climbs straight up the right column
   onto the mid-shelf (``y=507``), wall-kicks + mid-air morphs into the
   ``y=377`` tunnel, crosses into Ice Beam Room, grabs Ice Beam, and closes the
   item message box holding ``LEFT+B``.
2. :func:`play_ice_return_mockball` (rows 116-119, ``0xA890 -> 0xA7DE``):
   exits back the way Samus came in (skips the second snake climb and Ice
   Tutorial ``0xA865``). Carries ``LEFT+B`` speed out of Ice Room into Snake,
   jumps straight into the tunnel and drops down the right shaft back to Ice
   Acid (``0xA75D``), syncs to Tripper 0 on Pillar 2 to build run speed and
   mockball through the door into Ice Gate (``0xA815``) under the closing gate,
   then unmorphs and dashes right into Business Center (``0xA7DE``).

All searches use read-only WRAM and save/restore lookahead only; nothing writes
RAM. The winning buttons are replayed live through ``session``.
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
)
from super_metroid.routes.rooms.ice.geometry import ICE_BEAM_MASK, has_ice
from super_metroid.routes.rooms.rooms import (
    ROOM_BUSINESS,
    ROOM_ICE,
    ROOM_ICE_ACID,
    ROOM_ICE_GATE,
    ROOM_ICE_SNAKE,
)
from super_metroid.routes.rooms.wave.searched import block_addr, cap_open, wait_message
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    beam_search,
    chord,
    play_beam,
    play_door_leg,
)
from super_metroid.routes.skills.race import RolloutSession

# WRAM addresses used in read-only search/scoring.
_ADDR_ROOM = 0x079B
_ADDR_GS = 0x0998
_ADDR_BEAMS = 0x09A8
_ADDR_POSE = 0x0A1C
_ADDR_X = 0x0AF6
_ADDR_Y = 0x0AFA
_ADDR_VY = 0x0B2E
_ADDR_VX = 0x0B42
_ADDR_VX_SUB = 0x0B44
_ADDR_PROJECTILES = 0x0CCE
_ADDR_TRIPPER0_X = 0x0F7A

# Chord tables per phase (D+A is required for rising mid-air morphs into 1-tile gaps).
_CHORDS_SHELF = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D", "D+A", "L+D", "R+D", "L+D+A", "R+D+A", "U", "U+L", "U+R",
)
_CHORDS_TUNNEL_UP = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D", "D+A", "R+D", "R+D+A", "L+D+A", "R+B+D",
)
_CHORDS_SNAKE_TO_ICE = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "R+B/R+B+l", "L+A+B", "R+A+B",
    "U", "U+R", "R+X", "R+B+X", "R+A+X", "R+A+B+X", "X",
)
_CHORDS_ICE_OUT = ("-", "L", "L+B", "L+B+X", "L+X", "U")
_CHORDS_SNAKE_TUNNEL_BACK = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D", "D+A", "L+D", "L+D+A", "U",
)
_CHORDS_SNAKE_DROP = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D", "U", "U+R", "R+X", "R+B+X", "R+A+X", "R+A+B+X", "X",
)
_CHORDS_ACID_STAND = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "R+B/R+B+l", "L+A+B", "R+A+B",
    "R+B+X", "U",
)
_CHORDS_GATE_RUN = (
    "-", "R", "R+B", "R+B/R+B+l", "R+B+A", "R+A", "U", "U+R", "R+X", "R+B+X", "R+A+B+X",
)


def _u16(env, addr: int) -> int:
    ram = env.data.memory.blocks[0x7E0000]
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _step_raw(env, action: np.ndarray) -> None:
    env.em.set_button_mask(action, 0)
    env.em.step()


def _wait_door_held(
    session: ControllerSession,
    dest: int,
    held: tuple[str, ...],
    *,
    settle_frames: int = 320,
    label: str,
) -> SuperMetroidState:
    """Hold ``held`` through a door transition until ``gs == 8`` in ``dest``."""
    for _ in range(settle_frames):
        st = session.state
        if int(st.room_id) == dest and int(st.game_state) == 8:
            return st
        hold(session, 1, *held, reason=f"{label}_door_carry")
    raise TimeoutError(f"{label}: did not settle in 0x{dest:04X}: {session.state}")


def _play_door_carry(
    session: ControllerSession,
    spec: BeamSpec,
    dest: int,
    held: tuple[str, ...],
    *,
    label: str,
    keep: int = 16,
    ready: Callable[[RolloutSession], bool] | None = None,
) -> SuperMetroidState:
    """Search a door leg and rank hits by settle time with ``held`` carried."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: door carry needs a session with .env")
    start = env.em.get_state()
    hits = beam_search(
        start,
        spec,
        keep=keep,
        log=lambda line: print(f"[{label}]{line}", flush=True),
    )
    best: tuple[int, int, np.ndarray] | None = None
    tried = 0
    for hit in hits:
        env.em.set_state(start)
        env.data.update_ram()
        trial = RolloutSession(env)
        for act in hit.actions:
            trial.step(act, label)
        try:
            _wait_door_held(trial, dest, held, label=label)
        except TimeoutError:
            continue
        settled = trial.frame
        if ready is not None and not ready(trial):
            continue
        tried += 1
        if best is None or settled < best[0]:
            best = (settled, len(hit.actions), hit.actions)
    env.em.set_state(start)
    env.data.update_ram()
    if best is None:
        raise TimeoutError(f"{label}: no carried door hit settled in 0x{dest:04X}: {session.state}")
    total, door, actions = best
    for act in actions:
        session.step(act, label)
    state = _wait_door_held(session, dest, held, label=label)
    print(f"[{label}] door at {door}f, settled at {total}f (best of {tried} hits)", flush=True)
    return state


def _collect_ice_orb(session: ControllerSession, *, label: str, limit: int = 90) -> int:
    """Fast floor-dash + arm-pump shot search to crack the Ice Beam Chozo orb and grab it."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: Ice orb search needs a session with .env")
    rows = {k: chord(k) for k in ("R+B", "R+B+l", "R+B+X", "R+B+A", "R+B+A+X")}
    start = env.em.get_state()

    def _collected() -> bool:
        return bool(int(env.data.memory.blocks[0x7E0000][_ADDR_BEAMS]) & ICE_BEAM_MASK)

    def _try(keys: list[str]) -> int:
        env.em.set_state(start)
        for frame, key in enumerate(keys, start=1):
            _step_raw(env, rows[key])
            if _collected():
                return frame
        return 0

    best: list[str] = []
    # Ice Beam's Chozo orb sits at floor height: try arm-pumped dash + flat dash + shots first,
    # then a small hop fallback in case Samus arrived airborne.
    for pump in (True, False):
        for jump, held in ((-1, 0), (14, 6), (22, 8)):
            for shot in range(0, 44, 2):
                cap = len(best) - 1 if best else limit
                if cap <= 0:
                    continue
                keys = []
                for f in range(cap):
                    is_j = jump >= 0 and jump <= f < jump + held
                    is_s = shot <= f < shot + 2
                    if is_j and is_s:
                        keys.append("R+B+A+X")
                    elif is_j:
                        keys.append("R+B+A")
                    elif is_s:
                        keys.append("R+B+X")
                    elif pump and (f & 1):
                        keys.append("R+B+l")
                    else:
                        keys.append("R+B")
                got = _try(keys)
                if got:
                    best = keys[:got]
    env.em.set_state(start)
    env.data.update_ram()
    if not best:
        raise TimeoutError(f"{label}: Ice Beam orb not collected within {limit}f: {session.state}")
    for key in best:
        session.step(rows[key], label)
    if not has_ice(session.state):
        raise RuntimeError(f"{label}: live replay missed Ice Beam: {session.state}")
    print(f"[{label}] Ice Beam collected in {len(best)}f", flush=True)
    return len(best)


def play_ice_snake_to_ice_fast(session: ControllerSession) -> SuperMetroidState:
    """Ice Snake (``0xA8B9``) -> Ice Beam collect (``0xA890``) via TAS-style right jumps.

    Skips the left snake ladder completely: climbs the right column directly into
    the ``y=377`` tunnel in one continuous search (with 2-leg fallback), crosses
    into Ice Beam Room carrying ``RIGHT+B``, collects Ice Beam, and closes the
    message box while holding ``LEFT+B``.
    """
    label = "ice_snake_to_ice_fast"
    require_room(session, ROOM_ICE_SNAKE, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)

    # Leg 1: continuous climb straight from floor ~(216, 651) up right column into y=377 tunnel.
    climb_spec = BeamSpec(
        room=ROOM_ICE_SNAKE,
        guide=(
            (int(session.state.samus_x), int(session.state.samus_y)),
            (216, 651), (201, 595), (213, 551), (204, 507),
            (197, 426), (204, 376), (240, 377),
        ),
        chords=tuple(dict.fromkeys(_CHORDS_SHELF + _CHORDS_TUNNEL_UP)),
        goal="region",
        goal_x=(220, 280),
        goal_y=(372, 382),
        chunk=2,
        width=360,
        per_cell=34,
        tube=44.0,
        max_frames=160,
        extra_frames=4,
        no_damage=True,
        max_drop=96,
        miss_cost=18.0,
        footing_quota=0.25,
        watch=((_ADDR_VY, 1),),
        reward=((_ADDR_POSE, 1, 49, 25.0), (_ADDR_POSE, 1, 29, 60.0), (_ADDR_POSE, 1, 30, 80.0)),
    )
    try:
        play_beam(session, climb_spec, label=f"{label}_climb")
    except TimeoutError:
        # 2-leg fallback (midshelf -> tunnel) for unusual entry positions.
        from dataclasses import replace as _dc_replace

        midshelf_spec = BeamSpec(
            room=ROOM_ICE_SNAKE,
            guide=((int(session.state.samus_x), 651), (216, 651), (201, 595), (213, 551), (213, 544), (204, 507)),
            chords=_CHORDS_SHELF,
            goal="region",
            goal_x=(192, 216),
            goal_y=(504, 512),
            goal_grounded=True,
            chunk=2,
            width=360,
            per_cell=32,
            tube=64.0,
            max_frames=180,
            extra_frames=6,
            no_damage=False,
            energy_weight=15.0,
        )
        play_beam(session, midshelf_spec, label=f"{label}_midshelf_fb")
        play_beam(
            session,
            BeamSpec(
                room=ROOM_ICE_SNAKE,
                guide=((204, 507), (197, 426), (204, 376), (240, 377)),
                chords=_CHORDS_TUNNEL_UP,
                goal="region",
                goal_x=(220, 280),
                goal_y=(372, 382),
                chunk=2,
                width=300,
                per_cell=30,
                tube=36.0,
                max_frames=140,
                extra_frames=6,
                no_damage=True,
                watch=((_ADDR_VY, 1),),
                reward=((_ADDR_POSE, 1, 49, 25.0), (_ADDR_POSE, 1, 29, 60.0), (_ADDR_POSE, 1, 30, 80.0)),
            ),
            label=f"{label}_tunnel_fb",
        )

    # Roll right through the 1-tile tunnel to x >= 292 (safe before the mouth Sova).
    for _ in range(55):
        if int(session.state.samus_x) >= 292 or int(session.state.room_id) != ROOM_ICE_SNAKE:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_tunnel_roll")

    # PRKD Super safety net: if entering with S<3 and M<5 (R92+R93+R97 need 3 Supers
    # before R100 Bat Cave), grab +1 Super from the tunnel-mouth Sovas without dropping
    # into the pit (skipped at 0f cost when R83 exits S>=3).
    if int(session.state.super_missiles) < 3 and int(session.state.missiles) < 5:
        from super_metroid.routes.skills.beam import with_pumps as _with_pumps
        want_s = int(session.state.super_missiles) + 1
        try:
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_ICE_SNAKE,
                    guide=((int(session.state.samus_x), 377), (324, 377), (344, 385), (380, 385), (420, 390)),
                    chords=_with_pumps(_CHORDS_SNAKE_TO_ICE + ("U/R", "U+R+B", "D+X", "R+l+X", "D+R+X")),
                    goal="region",
                    goal_x=(312, 470),
                    goal_y=(340, 398),
                    goal_words=((0x09CA, 1, want_s),),
                    watch=((0x0F8C, 1), (0x0F8C + 0x40, 1), (0x0F8C + 0x80, 1), (0x09CA, 1)),
                    reward=(
                        (0x0F8C, 1, 0, 140.0),
                        (0x0F8C + 0x40, 1, 0, 140.0),
                        (0x0F8C + 0x80, 1, 0, 140.0),
                        (0x09CA, 1, want_s, 600.0),
                    ),
                    chunk=2,
                    width=320,
                    per_cell=34,
                    tube=72.0,
                    max_frames=110,
                    extra_frames=2,
                    max_damage=15,
                    energy_weight=10.0,
                ),
                label=f"{label}_sova_super",
            )
            print(
                f"[{label}] grabbed mouth Sova Super -> S={session.state.super_missiles}, E={session.state.health}",
                flush=True,
            )
        except TimeoutError:
            pass

    # Leg 2: exit tunnel, cross gap, open Ice door, carrying RIGHT+B into Ice Room.
    cap_ice_door = block_addr(480, 368, 32)
    here_x, here_y = int(session.state.samus_x), int(session.state.samus_y)
    door_guide = (
        ((here_x, here_y), (420, 385), (465, 395), (492, 395))
        if here_x >= 330
        else ((here_x, 377), (324, 377), (344, 385), (410, 385), (455, 395), (492, 395))
    )
    _play_door_carry(
        session,
        BeamSpec(
            room=ROOM_ICE_SNAKE,
            guide=door_guide,
            chords=_CHORDS_SNAKE_TO_ICE,
            goal="door",
            goal_x=(468, 512),
            goal_y=(350, 415),
            chunk=2,
            width=260,
            per_cell=26,
            tube=88.0,
            speed_weight=16.0,
            max_frames=220,
            extra_frames=4,
            max_damage=30,
            energy_weight=8.0,
            **cap_open(cap_ice_door),
        ),
        ROOM_ICE,
        held=("RIGHT", "B"),
        label=f"{label}_door",
        keep=12,
    )

    # Leg 3: collect Ice Beam and close the forced message box while holding LEFT+B.
    _collect_ice_orb(session, label=f"{label}_orb")
    return wait_message(session, label=f"{label}_message", held=("LEFT", "B"))


def play_ice_to_snake_fast(session: ControllerSession) -> SuperMetroidState:
    """Ice Beam Room (``0xA890``) -> Ice Snake (``0xA8B9``), carrying ``LEFT+B`` run speed."""
    label = "ice_to_snake_fast"
    require_room(session, ROOM_ICE, label)
    if not has_ice(session.state):
        raise RuntimeError(f"{label}: Ice Beam not collected: {session.state}")
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)

    # Close item message box if caller entered right after pickup without waiting.
    env = getattr(session, "env", None)
    if env is not None:
        clk = read_wram_u16(env, 0x09DA)
        hold(session, 1, "LEFT", "B", reason=f"{label}_msg_probe")
        if read_wram_u16(env, 0x09DA) == clk:
            wait_message(session, label=f"{label}_message", held=("LEFT", "B"))

    cap_ice = block_addr(16, 112, 16)
    ice_out_spec = BeamSpec(
        room=ROOM_ICE,
        guide=((int(session.state.samus_x), 139), (100, 139), (18, 139)),
        chords=_CHORDS_ICE_OUT,
        goal="door",
        goal_x=(0, 38),
        goal_y=(110, 160),
        chunk=3,
        width=120,
        per_cell=20,
        tube=48.0,
        max_frames=160,
        extra_frames=12,
        speed_weight=20.0,
        watch=((_ADDR_PROJECTILES, 1), (_ADDR_VX, 1)),
        reward=(
            (cap_ice, 4096, 8, 120.0),
            (cap_ice, 4096, 0, 120.0),
            (_ADDR_VX, 1, 2, 60.0),
        ),
    )
    try:
        return _play_door_carry(
            session,
            ice_out_spec,
            ROOM_ICE_SNAKE,
            held=("LEFT", "B"),
            label=label,
            keep=24,
            ready=lambda trial: (
                read_wram_u16(trial.env, _ADDR_VX) >= 2
                and read_wram_u16(trial.env, _ADDR_Y) >= 390
            ),
        )
    except TimeoutError:
        return _play_door_carry(
            session,
            ice_out_spec,
            ROOM_ICE_SNAKE,
            held=("LEFT", "B"),
            label=f"{label}_fb",
            keep=24,
            ready=lambda trial: read_wram_u16(trial.env, _ADDR_VX) >= 1,
        )


def play_ice_snake_to_acid_fast(session: ControllerSession) -> SuperMetroidState:
    """Ice Snake (``0xA8B9``) -> Ice Acid (``0xA75D``) back out the right shaft."""
    label = "ice_snake_to_acid_fast"
    require_room(session, ROOM_ICE_SNAKE, label)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)

    # Jump left across gap with carried speed -> morph into tunnel -> roll to x <= 224.
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ICE_SNAKE,
            guide=((int(session.state.samus_x), int(session.state.samus_y)), (380, 365), (320, 377), (206, 377)),
            chords=_CHORDS_SNAKE_TUNNEL_BACK,
            goal="region",
            goal_x=(198, 224),
            goal_y=(370, 386),
            chunk=2,
            width=260,
            per_cell=24,
            tube=88.0,
            max_frames=200,
            extra_frames=6,
            max_damage=25,
            energy_weight=10.0,
            reward=((_ADDR_POSE, 1, 31, 60.0), (_ADDR_POSE, 1, 56, 30.0)),
        ),
        label=f"{label}_tunnel",
    )

    # Drop straight down the right shaft and exit the bottom-right blue door to Acid.
    from super_metroid.routes.skills.beam import with_pumps as _with_pumps
    cap_snake_acid = block_addr(224, 624, 32)
    return _play_door_carry(
        session,
        BeamSpec(
            room=ROOM_ICE_SNAKE,
            guide=((int(session.state.samus_x), int(session.state.samus_y)), (200, 450), (215, 528), (200, 560), (208, 651), (238, 651)),
            chords=_with_pumps(_CHORDS_SNAKE_DROP + ("U/R", "D+R", "D+L", "U+R+B")),
            goal="door",
            goal_x=(224, 256),
            goal_y=(605, 670),
            chunk=2,
            width=240,
            per_cell=26,
            tube=64.0,
            speed_weight=16.0,
            max_frames=180,
            extra_frames=4,
            moonfall=True,
            no_damage=True,
            **cap_open(cap_snake_acid),
        ),
        ROOM_ICE_ACID,
        held=("RIGHT", "B"),
        label=f"{label}_door",
    )


def _race_tripper_mockball_through_gate(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """From Pillar 2 left edge in Acid (``0xA75D``), sync to Tripper 0 and mockball under Ice Gate."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: mockball race needs a session with .env")

    # Align to Pillar 2's left edge (x=306..308, safely on col 19 x>=304) without getting
    # abducted west by Tripper 1 (slot 1 turnaround at x=286 touches x<=308).
    if int(session.state.pose) not in (1, 2, 9, 10):
        unmorph(session)
    if _u16(env, _ADDR_TRIPPER0_X + 64) > 265:
        for _ in range(20):
            if int(session.state.samus_x) >= 312:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_clear_tripper1")
        t1_wait = 0
        prev_t1 = _u16(env, _ADDR_TRIPPER0_X + 64)
        stale = 0
        while _u16(env, _ADDR_TRIPPER0_X + 64) > 265 and t1_wait < 120:
            hold(session, 1, reason=f"{label}_wait_tripper1")
            t1_wait += 1
            cur_t1 = _u16(env, _ADDR_TRIPPER0_X + 64)
            if cur_t1 == prev_t1:
                stale += 1
                if stale >= 6:
                    break
            else:
                stale = 0
                prev_t1 = cur_t1
        if t1_wait:
            print(f"[{label}] Tripper-1 clearance wait {t1_wait}f (avoiding left-edge abduction)", flush=True)
    # Tap LEFT gently so momentum never carries Samus off col 19 (x<304).
    for _ in range(40):
        if int(session.state.samus_x) <= 306:
            break
        hold(session, 1, "LEFT", reason=f"{label}_align_left")
        if int(session.state.samus_x) <= 306:
            break
        hold(session, 2, reason=f"{label}_align_brake")
    # Settle residual running momentum before turning right so face_right doesn't overshoot x>308.
    for _ in range(10):
        if int(session.state.pose) in (1, 2, 9, 10, 137, 138):
            break
        hold(session, 1, reason=f"{label}_align_settle")
    for _ in range(20):
        if int(session.state.samus_x) <= 307:
            break
        hold(session, 1, "LEFT", reason=f"{label}_align_left2")
        if int(session.state.samus_x) <= 307:
            break
        hold(session, 2, reason=f"{label}_align_brake2")
    for _ in range(12):
        if int(session.state.samus_x) >= 305 and int(session.state.pose) in (1, 9, 11) and int(session.state.facing) == 8:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_face_right")

    start = env.em.get_state()
    idle = chord("-")
    r_b = chord("R+B")
    r_b_x = chord("R+B+X")
    r_b_a = chord("R+B+A")
    r_only = chord("R")
    d_only = chord("D")
    a_only = chord("A")
    r_d = chord("R+D")

    t0 = time.monotonic()
    # Stage 1 (fast): sweep a full Tripper-0 cycle (0..260f) to find continuous
    # Pillar 2 -> Tripper 0 sprints that reach vx >= 1.65 without dropping.
    sprint_windows: list[tuple[float, int, int, int]] = []
    for wait_f in range(0, 262, 2):
        env.em.set_state(start)
        for _ in range(wait_f):
            _step_raw(env, idle)
        s0 = _u16(env, _ADDR_TRIPPER0_X)
        vx_max, f_at = 0.0, 0
        for f in range(1, 52):
            _step_raw(env, r_b)
            if _u16(env, _ADDR_Y) > 142:
                break
            vx = _u16(env, _ADDR_VX) + _u16(env, _ADDR_VX_SUB) / 65536.0
            if vx > vx_max:
                vx_max, f_at = vx, f
        if vx_max >= 1.65:
            sprint_windows.append((vx_max, wait_f, f_at, s0))

    if not sprint_windows:
        env.em.set_state(start)
        env.data.update_ram()
        raise TimeoutError(f"{label}: no Tripper-0 alignment window reached vx>=1.72 from {session.state}")

    # Prefer the earliest high-speed windows first so we minimize forced Tripper wait.
    sprint_windows.sort(key=lambda w: (w[1], -w[0]))

    # Stage 2: race mockball jump/morph timings across the candidate sync waits,
    # carrying RIGHT through the door and verifying Samus clears x >= 1048 under the closing gate.
    # Snapshot each wait_f state once and reject non-morphed door entries before stepping the 260f transition.
    best: tuple[int, list[np.ndarray], tuple] | None = None
    for vx_max, wait_f, best_rf, s0 in sprint_windows[:12]:
        if best is not None and wait_f > best[2][0] + 6:
            break
        if vx_max < 1.68 or best_rf < 24:
            continue
        env.em.set_state(start)
        for _ in range(wait_f):
            _step_raw(env, idle)
        st_w = env.em.get_state()
        for run_f in range(max(24, best_rf - 3), best_rf + 2):
            for jmp_f in (2, 3):
                for air_f in range(8, 16):
                    env.em.set_state(st_w)
                    tail: list[np.ndarray] = []
                    ok = True
                    for f in range(run_f):
                        act = r_b_x if f in (8, 9, run_f - 4, run_f - 3) else r_b
                        _step_raw(env, act)
                        tail.append(act)
                        if _u16(env, _ADDR_Y) > 144 or _u16(env, _ADDR_ROOM) != ROOM_ICE_ACID:
                            ok = False
                            break
                    if not ok:
                        continue
                    for _ in range(jmp_f):
                        _step_raw(env, r_b_a)
                        tail.append(r_b_a)
                    for _ in range(air_f):
                        _step_raw(env, r_b)
                        tail.append(r_b)
                    # Textbook mockball unspin -> release -> air-morph before landing.
                    for act in (d_only, a_only, r_d):
                        _step_raw(env, act)
                        tail.append(act)
                    door = False
                    for _ in range(36):
                        _step_raw(env, r_only)
                        tail.append(r_only)
                        if _u16(env, _ADDR_GS) in (9, 10, 11):
                            door = True
                            break
                        if _u16(env, _ADDR_Y) > 170 or _u16(env, _ADDR_ROOM) != ROOM_ICE_ACID:
                            break
                    if not door or _u16(env, _ADDR_POSE) != 30:
                        continue
                    settled = False
                    for _ in range(260):
                        _step_raw(env, r_only)
                        tail.append(r_only)
                        if _u16(env, _ADDR_ROOM) == ROOM_ICE_GATE and _u16(env, _ADDR_GS) == 8:
                            settled = True
                            break
                    if not settled:
                        continue
                    entry_vx = _u16(env, _ADDR_VX) + _u16(env, _ADDR_VX_SUB) / 65536.0
                    if _u16(env, _ADDR_POSE) != 30:
                        continue
                    for gf in range(1, 52):
                        _step_raw(env, r_only)
                        tail.append(r_only)
                        if _u16(env, _ADDR_Y) > 675:
                            break
                        if _u16(env, _ADDR_X) >= 1048:
                            total = wait_f + len(tail)
                            if best is None or total < best[0]:
                                best = (
                                    total,
                                    [idle] * wait_f + tail,
                                    (wait_f, s0, run_f, jmp_f, air_f, entry_vx, gf),
                                )
                            break
        if best is not None:
            break

    env.em.set_state(start)
    env.data.update_ram()
    if best is None:
        raise TimeoutError(
            f"{label}: no mockball cleared Ice Gate across {len(sprint_windows)} Tripper-0 windows"
        )
    total, acts, (wait_f, s0, run_f, jmp_f, air_f, entry_vx, gf) = best
    for act in acts:
        session.step(act, label)
    print(
        f"[{label}] Tripper-0 sync wait {wait_f}f (slot0={s0}, needed for continuous Pillar2->Tripper0 runway) "
        f"-> mockball run={run_f} jmp={jmp_f} air={air_f} entry_vx={entry_vx:.2f} cleared gate in {gf}f "
        f"(total {total}f, search {time.monotonic() - t0:.1f}s)",
        flush=True,
    )
    return session.state


def play_ice_acid_to_business_mockball(session: ControllerSession) -> SuperMetroidState:
    """Ice Acid (``0xA75D``) -> Ice Gate mockball (``0xA815``) -> Business Center (``0xA7DE``)."""
    label = "ice_acid_to_business_mockball"
    play_ice_acid_to_gate_mockball(session, label=label)
    return play_ice_gate_run_to_business(session, label=label)


def _fast_acid_freeze_s0_mockball_through_gate(
    session: ControllerSession, *, label: str
) -> SuperMetroidState | None:
    """Zero-wait Ice Acid -> Ice Gate mockball by freezing Tripper 0 mid-air.

    Runs right onto Tripper 2, short-hops onto Pillar 1, jumps to Pillar 2 while
    unspinning + firing diagonal-down-right Ice Beam to freeze Tripper 0 flush
    against Pillar 2's right edge (x <= 383), then sprints straight across
    Pillar 2 + frozen Tripper 0 with 0 wait, opens the right door, and mockballs
    under Ice Gate's closing shutter past x >= 1048.
    """
    from super_metroid.dev.common import make_search_env

    env = getattr(session, "env", None)
    if env is None or not has_ice(session.state):
        return None
    if int(session.state.samus_x) > 80 or int(session.state.samus_y) > 145:
        return None

    start = env.em.get_state()
    door = 0x10002 + 2 * (6 * 32 + 30)
    C = {
        k: chord(k)
        for k in ("-", "R", "R+B", "R+B+l", "R+B+A", "R+B+X", "R+B+l+X", "A", "D", "D+R")
    }
    t0 = time.monotonic()
    senv = make_search_env()
    try:
        senv.reset()

        def _su16(addr: int) -> int:
            ram = senv.data.memory.blocks[0x7E0000]
            return int(ram[addr]) | (int(ram[addr + 1]) << 8)

        def _sstep(act: np.ndarray) -> None:
            senv.em.set_button_mask(act, 0)
            senv.em.step()

        p2_frozen: list[tuple[int, int, int, bytes, list[np.ndarray]]] = []
        for r1 in (12, 13, 14, 15, 16):
            for j1 in (5, 6, 7):
                senv.em.set_state(start)
                acts1 = [C["R+B+l"] if (f & 1) else C["R+B"] for f in range(r1)] + [C["R+B+A"]] * j1
                for a in acts1:
                    _sstep(a)
                ok = False
                for f in range(55):
                    if _su16(_ADDR_Y) > 148:
                        break
                    if _su16(_ADDR_X) >= 198 and _su16(_ADDR_Y) == 139 and _su16(0x0B36) == 0:
                        ok = True
                        break
                    a = C["R+B+l"] if (f & 1) else C["R+B"]
                    _sstep(a)
                    acts1.append(a)
                if not ok:
                    continue
                snap_p1 = senv.em.get_state()
                for r2 in (0, 2, 4):
                    for j2 in (5, 6, 7, 8, 9, 10):
                        for air_shot in (8, 12, 16, 20, 24, 28, 32):
                            senv.em.set_state(snap_p1)
                            acts2 = [C["R+B+l"] if (f & 1) else C["R+B"] for f in range(r2)] + [C["R+B+A"]] * j2
                            for a in acts2:
                                _sstep(a)
                            for f in range(55):
                                if f == air_shot:
                                    a = C["R+B+l"]
                                elif f == air_shot + 1:
                                    a = C["R+B+l+X"]
                                else:
                                    a = C["R+B"]
                                _sstep(a)
                                acts2.append(a)
                                if _su16(_ADDR_Y) > 152:
                                    break
                                if _su16(_ADDR_X) >= 304 and _su16(_ADDR_Y) == 139 and _su16(0x0B36) == 0:
                                    s0x = _su16(_ADDR_TRIPPER0_X)
                                    s0f = _su16(0x0F9E)
                                    if s0f > 0 and s0x <= 383:
                                        p2_frozen.append(
                                            (
                                                len(acts1) + len(acts2),
                                                _su16(_ADDR_X),
                                                s0x,
                                                senv.em.get_state(),
                                                acts1 + acts2,
                                            )
                                        )
                                    break
        if not p2_frozen:
            return None

        p2_frozen.sort(key=lambda item: (item[0], item[1]))
        seen: set[tuple[int, int, int]] = set()
        best: tuple[int, list[np.ndarray], tuple] | None = None
        best_f0 = 9999
        for f0, x0, s0x, snap0, pre_acts in p2_frozen:
            if best is not None and f0 > best_f0 + 4:
                break
            key = (f0 // 2, x0 // 3, s0x // 3)
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > 10:
                break
            senv.em.set_state(snap0)
            run_acts: list[np.ndarray] = []
            run_snaps: list[tuple[int, int, float, bytes, list[np.ndarray]]] = []
            for f in range(1, 46):
                if (_su16(door) >> 12) != 0 and f in (6, 7, 16, 17, 24, 25):
                    a = C["R+B+X"]
                else:
                    a = C["R+B"]
                _sstep(a)
                run_acts.append(a)
                if _su16(_ADDR_Y) > 144:
                    break
                vx = _su16(_ADDR_VX) + _su16(_ADDR_VX_SUB) / 65536.0
                if _su16(_ADDR_X) >= 375 and vx >= 1.60:
                    run_snaps.append((f, _su16(_ADDR_X), vx, senv.em.get_state(), list(run_acts)))
            for rf, rx, rvx, snap_mb, r_acts in run_snaps[-8:]:
                if best is not None and len(pre_acts) + rf + 210 >= best[0]:
                    continue
                for jf in (2, 3):
                    for af in range(8, 15):
                        senv.em.set_state(snap_mb)
                        tail = [C["R+B+A"]] * jf + [C["R+B"]] * af + [C["D"], C["A"], C["D+R"]]
                        for a in tail:
                            _sstep(a)
                        dhit = False
                        for _ in range(36):
                            _sstep(C["R"])
                            tail.append(C["R"])
                            if _su16(_ADDR_GS) in (9, 10, 11):
                                dhit = True
                                break
                            if _su16(_ADDR_Y) > 170 or _su16(_ADDR_ROOM) != ROOM_ICE_ACID:
                                break
                        if not dhit or _su16(_ADDR_POSE) != 30:
                            continue
                        settled = False
                        for _ in range(260):
                            _sstep(C["R"])
                            tail.append(C["R"])
                            if _su16(_ADDR_ROOM) == ROOM_ICE_GATE and _su16(_ADDR_GS) == 8:
                                settled = True
                                break
                        if not settled or _su16(_ADDR_POSE) != 30:
                            continue
                        evx = _su16(_ADDR_VX) + _su16(_ADDR_VX_SUB) / 65536.0
                        for gf in range(1, 52):
                            _sstep(C["R"])
                            tail.append(C["R"])
                            if _su16(_ADDR_Y) > 675:
                                break
                            if _su16(_ADDR_X) >= 1048:
                                tot = len(pre_acts) + len(r_acts) + len(tail)
                                if best is None or tot < best[0]:
                                    best = (
                                        tot,
                                        pre_acts + r_acts + tail,
                                        (f0, x0, s0x, rf, rx, rvx, jf, af, evx, gf),
                                    )
                                    best_f0 = f0
                                break
        if best is None:
            return None
    finally:
        senv.close()

    tot, acts, (f0, x0, s0x, rf, rx, rvx, jf, af, evx, gf) = best
    for act in acts:
        session.step(act, label)
    print(
        f"[{label}] zero-wait frozen-Tripper0 mockball: P2@{f0}f (x={x0}, s0={s0x}) "
        f"-> run={rf}f (x={rx}, vx={rvx:.2f}) jf={jf} af={af} entry_vx={evx:.2f} "
        f"cleared gate in {gf}f (total {tot}f, search {time.monotonic() - t0:.1f}s)",
        flush=True,
    )
    return session.state


def play_ice_acid_to_gate_mockball(
    session: ControllerSession, *, label: str = "ice_acid_to_gate_mockball"
) -> SuperMetroidState:
    """Ice Acid (``0xA75D``) -> past Ice Gate's shutter (x >= 1048, ordinary): one leg."""
    require_room(session, ROOM_ICE_ACID, label)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)

    fast_state = _fast_acid_freeze_s0_mockball_through_gate(session, label=f"{label}_zero_wait")
    if fast_state is not None:
        return fast_state

    # Fallback: cross Acid standing to Pillar 2 (x=304..312, solid ground) and sync to Tripper 0.
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ICE_ACID,
            guide=((int(session.state.samus_x), 139), (150, 115), (200, 139), (260, 139), (306, 139)),
            chords=_CHORDS_ACID_STAND,
            goal="region",
            goal_x=(304, 312),
            goal_y=(135, 143),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=18,
            tube=84.0,
            max_frames=200,
            extra_frames=6,
            no_damage=True,
        ),
        label=f"{label}_pillar2",
    )

    # Sync to Tripper 0, sprint + mockball through right door and under Ice Gate's closing shutter.
    return _race_tripper_mockball_through_gate(session, label=f"{label}_mockball")


def play_ice_gate_run_to_business(
    session: ControllerSession, *, label: str = "ice_gate_run_to_business"
) -> SuperMetroidState:
    """Past the gate (x >= 1048): unmorph and dash right to Business Center.

    Prefers a Business Center entry whose subpixel/run-momentum snaps to the
    entry slope so R091 can spin-jump across on frame 0 (saves ~60f in R091).
    """
    from super_metroid.routes.controller_common import wait_ordinary_room

    require_room(session, ROOM_ICE_GATE, label)
    cap_gate_biz = block_addr(1760, 624, 112)
    spec = BeamSpec(
        room=ROOM_ICE_GATE,
        guide=((int(session.state.samus_x), int(session.state.samus_y)), (1075, 651), (1400, 651), (1774, 651)),
        chords=_CHORDS_GATE_RUN,
        goal="door",
        goal_x=(1745, 1792),
        goal_y=(610, 670),
        chunk=3,
        width=160,
        per_cell=18,
        tube=64.0,
        speed_weight=16.0,
        max_frames=240,
        extra_frames=6,
        no_damage=True,
        **cap_open(cap_gate_biz),
    )
    env = getattr(session, "env", None)
    if env is None:
        return play_door_leg(session, (spec,), ROOM_BUSINESS, label=f"{label}_gate_run")

    start = env.em.get_state()
    hits = beam_search(
        start,
        spec,
        keep=24,
        log=lambda line: print(f"[{label}_gate_run]{line}", flush=True),
    )
    c_rba = chord("R+B+A")
    tail_chords = (chord("R"), chord("R+B"), chord("R+B+l"))
    idle = chord("-")
    best: tuple[int, int, bool, list[np.ndarray]] | None = None

    def _eval_candidate(actions: list[np.ndarray]) -> None:
        nonlocal best
        env.em.set_state(start)
        env.data.update_ram()
        for act in actions:
            _step_raw(env, act)
        if _u16(env, _ADDR_GS) == 8:
            return
        settled = None
        for k in range(1, 321):
            _step_raw(env, idle)
            if _u16(env, _ADDR_ROOM) == ROOM_BUSINESS and _u16(env, _ADDR_GS) == 8:
                settled = len(actions) + k
                break
        if settled is None:
            return
        _step_raw(env, c_rba)
        jumpable = _u16(env, _ADDR_POSE) == 25
        rank = settled - (50 if jumpable else 0)
        if best is None or (rank, settled) < (best[0], best[1]):
            best = (rank, settled, jumpable, actions)

    for idx, hit in enumerate(hits):
        acts = list(hit.actions)
        _eval_candidate(acts)
        # If the raw hit didn't produce a frame-0 jumpable entry, try short pre-door tail tweaks.
        if idx < 3 and (best is None or not best[2] or best[1] > len(acts) + 174):
            cut_start = max(0, len(acts) - 10)
            env.em.set_state(start)
            for a in acts[:cut_start]:
                _step_raw(env, a)
            cut_snaps: list[tuple[int, bytes]] = []
            for cut in range(cut_start, len(acts)):
                cut_snaps.append((cut, env.em.get_state()))
                _step_raw(env, acts[cut])
            for cut, csnap in cut_snaps:
                for tc in tail_chords:
                    env.em.set_state(csnap)
                    mod = list(acts[:cut])
                    for _ in range(18):
                        _step_raw(env, tc)
                        mod.append(tc)
                        if _u16(env, _ADDR_GS) != 8:
                            _eval_candidate(mod)
                            break

    env.em.set_state(start)
    env.data.update_ram()
    if best is None:
        return play_door_leg(session, (spec,), ROOM_BUSINESS, label=f"{label}_gate_run")
    _, total, jumpable, actions = best
    for act in actions:
        session.step(act, f"{label}_gate_run")
    state = wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=320, label=f"{label}_gate_run")
    print(
        f"[{label}_gate_run] door at {len(actions)}f, settled at {total}f (f0_jump={jumpable})",
        flush=True,
    )
    return state


def play_ice_return_mockball(session: ControllerSession) -> SuperMetroidState:
    """Ice Beam Room (``0xA890``) -> Business Center (``0xA7DE``) via mockball back the way in.

    Replaces V10 rows 116-119 (``Ice -> Snake -> Tutorial -> Gate -> Business``)
    with ``Ice -> Snake -> Acid -> Gate (mockball) -> Business``.
    """
    play_ice_to_snake_fast(session)
    play_ice_snake_to_acid_fast(session)
    return play_ice_acid_to_business_mockball(session)


__all__ = [
    "play_ice_acid_to_business_mockball",
    "play_ice_acid_to_gate_mockball",
    "play_ice_gate_run_to_business",
    "play_ice_return_mockball",
    "play_ice_snake_to_acid_fast",
    "play_ice_snake_to_ice_fast",
    "play_ice_to_snake_fast",
]
