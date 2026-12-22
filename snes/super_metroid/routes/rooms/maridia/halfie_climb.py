"""Restore-free wall jumps and Full Halfie shinespark for early Maridia.

:func:`play_etank_halfie_chain` takes the Botwoon Energy Tank on the way: a
searched mid-air morph into the item tunnel, a searched return west and a raced
short charge that runs through the speed blocks into Halfie Climb.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from super_metroid.combat.enemies import list_enemies
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    hold,
    hold_until,
    require_room,
    select_weapon,
    wait_ordinary_room,
    wait_until,
)
from super_metroid.routes.rooms.wave.searched import wait_message
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamHit, BeamSpec, beam_search, play_beam
from super_metroid.routes.skills.race import RolloutSession, race, race_map
from super_metroid.routes.skills.shinespark import SPARK_POSES
from super_metroid.routes.skills.shinespark_plans import short_charge_plan

ROOM_BOTWOON_ETANK = 0xD7E4
ROOM_HALFIE_CLIMB = 0xD913
ROOM_COLOSSEUM = 0xD72A
ROOM_PRECIOUS = 0xD78F
ROOM_DRAYGON = 0xDA60

_POSE_LATCH_RIGHT = 83
_POSE_LATCH_LEFT = 84
_PLM_HEADERS = 0x1C37
_PLM_INSTRUCTIONS = 0x1D27
_PLM_TIMERS = 0xDE1C
_DRAYGON_EYE_PLM = 0xDB48
_DRAYGON_EYE_OPEN = 0xD97D


def play_halfie_climb_walljump(session: ControllerSession) -> SuperMetroidState:
    """Climb Halfie Climb Room (0xD913) to Colosseum (0xD72A) via single-wall jumps.

    Requires Gravity + Hi-Jump (no Grapple, no Space Jump). Runs right to x=112
    (well clear of the x=219 floor spikes), spin-jumps onto the right vertical
    shaft wall (x=187 lower / x=175 upper), chains 5 single-wall kicks to the
    y=139 exit ledge, and shoots through the blue door into Colosseum.
    """
    label = "halfie_climb_wj"
    require_room(session, ROOM_HALFIE_CLIMB, label)

    # 1) Approach the vertical shaft bottom (stop left of the x=219 spike pit).
    for _ in range(70):
        s = session.state
        if s.samus_x >= 112:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_approach")

    # 2) Initial spin-jump up-right onto the right shaft wall.
    hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_init_jump")

    prev_x = -1
    wall_touch = 0
    for f in range(800):
        s = session.state
        if s.room_id == ROOM_COLOSSEUM:
            return wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=320, label=label)

        # Top-right exit ledge (y <= 155, x >= 165): dash right and shoot blue door!
        if s.samus_y <= 155 and s.samus_x >= 165:
            if f % 8 == 3:
                hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_door_shoot")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_door_run")
            continue

        # Grounded recovery if Samus lands on a ledge or bottom floor.
        if s.vertical_direction == 0 and s.velocity_y == 0:
            if s.samus_x > 160 and s.samus_y > 580:
                hold(session, 18, "LEFT", "B", "A", reason=f"{label}_escape_pit")
            else:
                hold(session, 20, "RIGHT", "B", "A", reason=f"{label}_rejump")
            wall_touch = 0
            prev_x = -1
            continue

        # Live right-wall contact detection (tracks x=187 lower wall & x=175 upper wall).
        wall_touch = wall_touch + 1 if (s.samus_x == prev_x and s.samus_x >= 165) else 0
        prev_x = s.samus_x
        if s.pose == _POSE_LATCH_RIGHT or wall_touch >= 2:
            if s.pose != _POSE_LATCH_RIGHT:
                hold(session, 2, "LEFT", reason=f"{label}_latch_r")
            hold(session, 2, "LEFT", "A", reason=f"{label}_kick_r")
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_return_r")
            wall_touch = 0
            prev_x = -1
        elif s.pose == _POSE_LATCH_LEFT:
            hold(session, 2, "RIGHT", "A", reason=f"{label}_kick_l")
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_return_l")
            wall_touch = 0
            prev_x = -1
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_steer_r")

    raise TimeoutError(f"{label}: failed to reach Colosseum 0xD72A: {session.state}")


def play_precious_room_direct(session: ControllerSession, *, keep_supers: int = 0) -> SuperMetroidState:
    """Drop straight down the west chute and open Draygon's eye door with one Super or three Missiles.

    Three Missiles pay instead while spending a Super would leave fewer than
    ``keep_supers``; the reserve is spent only when Missiles run short.
    """
    label = "precious_room_direct"
    require_room(session, ROOM_PRECIOUS, label)
    s0 = session.state
    use_super = s0.super_missiles > keep_supers or (s0.missiles < 3 and s0.super_missiles >= 1)
    if not use_super and s0.missiles < 3:
        raise RuntimeError(f"{label}: need one Super or three Missiles for the eye door")
    want_weapon = 2 if use_super else 1

    # Straight fall through the open west chute without touching any ledge:
    # - top ledge ends at x=64 (cols 0..3); release RIGHT early so Samus never overshoots onto r13 (cols 7..8)
    # - r13 (y=208) is open at cols 5..6 (x=80..111)
    # - r23 (y=368) is open at cols 3..5 (x=48..95), west of the solid middle block (cols 6..9)
    # - r32..34 (y=512..544) is open at cols 4..11 (x=64..191)
    # Select the door weapon during the fall so Samus can fire on arrival.
    # Try a fast moonfall off the top ledge when Moonwalk ($09E4) is enabled:
    # tiny read-only lookahead (~0.04s) picks the fastest uncapped drop past y=210.
    env = getattr(session, "env", None)
    did_moonfall = False
    if env is not None and hasattr(env, "em") and s0.moonwalk_enabled:
        from retro_harness.actions import buttons as _btns, idle_action as _idle

        snap_mf = env.em.get_state()
        best_mf: tuple[int, int, int, int] | None = None
        for run_r, wf in ((2, 0), (3, 0), (0, 2), (0, 1), (0, 0)):
            for mw in range(4, 15):
                env.em.set_state(snap_mf)
                env.data.update_ram()
                for _ in range(run_r):
                    env.step(_btns("RIGHT", "B"))
                for _ in range(wf):
                    env.step(_idle())
                env.step(_btns("LEFT"))
                env.step(_btns("X"))
                for _ in range(mw):
                    env.step(_btns("RIGHT", "X"))
                env.step(_btns("RIGHT", "A", "X"))
                found_mw = False
                for df in range(1, 68):
                    env.step(_idle())
                    ram = env.get_ram()
                    yy = int(ram[0x0AFA]) | (int(ram[0x0AFB]) << 8)
                    vd = int(ram[0x0B36])
                    if yy >= 210:
                        if vd == 0:
                            tot = run_r + wf + mw + 3 + df
                            if best_mf is None or tot < best_mf[0]:
                                best_mf = (tot, run_r, wf, mw)
                            found_mw = True
                        break
                    if vd == 0 and yy == 139 and df > 18:
                        break
                if found_mw:
                    break
        env.em.set_state(snap_mf)
        env.data.update_ram()
        if best_mf is not None:
            _, run_r, wf, mw = best_mf
            if run_r:
                hold(session, run_r, "RIGHT", "B", reason=f"{label}_mf_run")
            if wf:
                hold(session, wf, reason=f"{label}_mf_wait")
            hold(session, 1, "LEFT", reason=f"{label}_mf_turn")
            hold(session, 1, "X", reason=f"{label}_mf_aim")
            hold(session, mw, "RIGHT", "X", reason=f"{label}_mf_walk")
            hold(session, 1, "RIGHT", "A", "X", reason=f"{label}_mf_jump")
            for _ in range(70):
                if session.state.samus_y >= 210:
                    break
                hold(session, 1, reason=f"{label}_mf_drift")
            did_moonfall = True

    sel_cool = 0
    for _ in range(260):
        s = session.state
        if s.samus_y >= 635:
            break
        btns: list[str] = []
        if did_moonfall:
            if s.samus_y < 232:
                if s.samus_x < 84:
                    btns.append("RIGHT")
                elif s.samus_x > 100:
                    btns.append("LEFT")
            elif s.samus_y < 360:
                if s.samus_x > 82:
                    btns.append("LEFT")
                elif s.samus_x < 68:
                    btns.append("RIGHT")
            else:
                if s.samus_x < 78:
                    btns.append("RIGHT")
                elif s.samus_x > 94:
                    btns.append("LEFT")
        elif s.samus_y < 165:
            if s.samus_x < 78:
                btns.extend(("RIGHT", "B"))
            elif s.samus_x > 94:
                btns.append("LEFT")
        elif s.samus_y < 228:
            if s.samus_x < 88:
                btns.extend(("RIGHT", "B"))
            elif s.samus_x > 98:
                btns.extend(("LEFT", "B"))
        elif s.samus_y < 385:
            if s.samus_x > 82:
                btns.extend(("LEFT", "B"))
            elif s.samus_x < 64:
                btns.extend(("RIGHT", "B"))
        else:
            if s.samus_x < 68:
                btns.append("RIGHT")
            elif s.samus_x > 82:
                btns.append("LEFT")
        if s.selected_item != want_weapon and sel_cool == 0:
            btns.append("SELECT")
            sel_cool = 2
        elif sel_cool > 0:
            sel_cool -= 1
        hold(session, 1, *btns, reason=f"{label}_drop")

    if session.state.selected_item != want_weapon:
        select_weapon(session, want_weapon)
    eye_slot = next(
        (
            offset for offset in range(0, 0x50, 2)
            if read_wram_u16(session.env, _PLM_HEADERS + offset) == _DRAYGON_EYE_PLM
        ),
        None,
    )
    if eye_slot is None:
        raise RuntimeError(f"{label}: missing Draygon eye door")

    shots = 1 if use_super else 3
    for shot_idx in range(shots):
        # Approach within horizontal shot alignment while waiting for the eye to open.
        for _ in range(420):
            if read_wram_u16(session.env, _PLM_HEADERS + eye_slot) != _DRAYGON_EYE_PLM:
                break
            eye_open = (
                read_wram_u16(session.env, _PLM_INSTRUCTIONS + eye_slot) == _DRAYGON_EYE_OPEN
                and read_wram_u16(session.env, _PLM_TIMERS + eye_slot) >= 6
            )
            s = session.state
            if eye_open and 45 <= s.samus_x <= 95 and s.samus_y >= 642 and s.facing == 4:
                break
            if s.samus_x > 70:
                hold(session, 1, "LEFT", "B", reason=f"{label}_to_eye")
            elif s.samus_x < 50:
                hold(session, 1, "RIGHT", reason=f"{label}_eye_space")
            elif s.facing != 4:
                hold(session, 1, "LEFT", reason=f"{label}_face_eye")
            else:
                hold(session, 1, reason=f"{label}_eye_open")
        else:
            raise TimeoutError(f"{label}: eye did not open for shot {shot_idx + 1}: {session.state}")
        if read_wram_u16(session.env, _PLM_HEADERS + eye_slot) != _DRAYGON_EYE_PLM:
            break
        ammo_before = session.state.super_missiles if use_super else session.state.missiles
        for _ in range(12):
            hold(session, 1, "X", reason=f"{label}_shoot_eye")
            ammo_now = session.state.super_missiles if use_super else session.state.missiles
            if ammo_now < ammo_before:
                break
            hold(session, 1, reason=f"{label}_shoot_retry")
        if use_super:
            hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
            break
        hold(session, 18, reason=f"{label}_missile_cooldown")

    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    dead_frame: int | None = None
    for frame in range(260):
        s = session.state
        if s.room_id == ROOM_DRAYGON:
            return wait_ordinary_room(session, ROOM_DRAYGON, settle_frames=320, label=label)
        eye_alive = read_wram_u16(session.env, _PLM_HEADERS + eye_slot) == _DRAYGON_EYE_PLM
        if eye_alive:
            hold(session, 1, "LEFT", "B", reason=f"{label}_wait_eye_die")
        else:
            if dead_frame is None:
                dead_frame = frame
            dt_dead = frame - dead_frame
            if dt_dead in (0, 16, 32):
                hold(session, 1, "LEFT", "B", "X", reason=f"{label}_enter")
            else:
                hold(session, 1, "LEFT", "B", *(("L",) if dt_dead % 2 == 1 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: failed to enter Draygon's Room 0xDA60: {session.state}")


def play_precious_room_keep_super(session: ControllerSession) -> SuperMetroidState:
    """PRKD: open Draygon's eye door with 1 Super when at least 1 Super remains after, else 3 Missiles.

    Keeping ``>= 1`` Super preserves Draygon/R174 Caterpillar ammo while taking the
    fast 1-Super eye clear (-206f vs 3 Missiles) whenever entering with ``S >= 2``.
    """
    return play_precious_room_direct(session, keep_supers=1)


# ------------------------------------------------------- Botwoon Energy Tank
# The item ends a one-block tunnel (row 5) that starts at x=704: only a ball
# morphed in mid-air gets in. Damage costs nothing before a tank that refills.
ETANK_PICKUP = BeamSpec(
    room=ROOM_BOTWOON_ETANK,
    guide=((43, 139), (110, 154), (480, 155), (590, 150), (650, 110), (704, 88),
           (760, 88), (810, 88)),
    chords=("-", "R", "R+B", "R+B/R+B+l", "R+A", "R+B+A", "A", "D", "D+A", "D+R", "D+R+A", "L", "L+A",
            "R+X", "R+B+X"),
    goal="energy", goal_x=(0, 1791), goal_y=(0, 255),
    chunk=3, width=300, per_cell=60, tube=64.0, max_frames=600, energy_weight=1.0,
    smooth=True,
)
# Out of the tunnel and west to a standing seat on the flat floor; east of
# about x=500 the boost cannot build before the sand. The search guide is added
# per seat window (:func:`_back_spec`).
ETANK_BACK = BeamSpec(
    room=ROOM_BOTWOON_ETANK,
    guide=((798, 89), (704, 89), (640, 140), (500, 155)),
    chords=("-", "L", "L+B", "L+B/L+B+l", "A", "L+A", "L+B+A", "U", "D", "R"),
    goal_x=(456, 508), goal_y=(150, 157), goal_grounded=True,
    chunk=3, width=300, per_cell=60, tube=70.0, max_frames=600, extra_frames=45,
    energy_weight=2.0,
)
# Four Puyos hop between x=240 and 640 and any hit before the boost is on ends
# the run. The eastern windows are quickest but rarely clear; from the western
# one the boost is on before Samus reaches them (about a third of its run-ups
# clear, some 110f slower). All are raced and the fastest clear one is played.
_SEAT_TIERS = (
    ((456, 512), (380, 440)),
    ((260, 380),),
    ((60, 140),),
)
_SEAT_WINDOWS = tuple(w for tier in _SEAT_TIERS for w in tier)
_SEAT_PX = 10
_POSES_PER_SEAT = 2
_TURN_TAPS = (1, 2, 4)
_PLANT_FRAMES_FAST = tuple(range(0, 29, 4))
_PLANT_FRAMES = tuple(range(0, 15, 2))
# One shot from here: the blue door has to finish opening before a full-speed
# Samus arrives, and a shot from past about x=1220 is too late.
_DOOR_SHOT_X = 1160
_SAND_X = 740  # the boost must be on before Samus is this far onto the sand
_SAND_SUNK_Y = 200


def _run_up(session: ControllerSession, job: tuple[np.ndarray, int, int, bool]) -> None:
    """Walk to the seat, turn east, short charge and run boosted into Halfie."""
    back, tap, plant, stutter = job
    label = "full_halfie_run_up"
    for action in back:
        session.step(action, label)
    hold(session, tap, "RIGHT", reason=f"{label}_turn")
    if plant:
        hold(session, plant, reason=f"{label}_phase")
    for names in short_charge_plan(stutter=stutter):
        hold(session, 1, *names, reason=f"{label}_charge")
    boosted = fired = False
    for _ in range(600):
        state = session.state
        if state.game_state == 8 and not state.door_transition:
            if state.room_id == ROOM_HALFIE_CLIMB:
                if not state.speed_boosting:
                    raise RuntimeError(f"{label}: entered Halfie without full boost")
                return
            boosted = boosted or state.speed_boosting
            lost = boosted and not state.speed_boosting
            late = not boosted and state.samus_x > _SAND_X
            if lost or late or state.samus_y > _SAND_SUNK_Y:
                raise RuntimeError(f"{label}: lost the run: {state}")
        fire = not fired and state.samus_x >= _DOOR_SHOT_X
        fired = fired or fire
        hold(session, 1, "RIGHT", "B", *(("X",) if fire else ()), reason=label)
    raise TimeoutError(f"{label}: failed to enter Halfie Climb: {session.state}")


_ETANK_WAVE_CHORDS = ETANK_BACK.chords + ("L+B+X", "L+B+l+X")
_ETANK_PUYO_WATCH = ((0x09C6, 2),)
_ETANK_PUYO_REWARD = ((0x104C, 1, 0, 22.0), (0x100C, 1, 0, 22.0), (0x0FCC, 1, 0, 22.0), (0x0F8C, 1, 0, 22.0))


def _run_up_eval_worker(env: object, job: tuple[np.ndarray, int, int, bool]) -> tuple[int, int, int] | None:
    """Worker for ``race_map``: run ``_run_up`` and return ``(frames, missiles, health)`` or None."""
    sess = RolloutSession(env)
    try:
        _run_up(sess, job)
    except (RuntimeError, TimeoutError):
        return None
    st = sess.state
    return (sess.frame, int(st.missiles), int(st.health))


def _seats(hits: list[BeamHit]) -> list[BeamHit]:
    """Walks back to seats spread over the whole seat window (``hits`` fastest first).

    The quickest seats all sit at its east end, where a Puyo over the sand can
    reach Samus before her boost is on; the west ones boost sooner.
    """
    spots: dict[int, dict[int, BeamHit]] = {}
    for hit in hits:
        poses = spots.setdefault(int(hit.features["x"]) // _SEAT_PX, {})
        if len(poses) < _POSES_PER_SEAT:
            poses.setdefault(hit.features["pose"], hit)
    return [hit for _spot, poses in sorted(spots.items()) for hit in poses.values()]


def _back_spec(
    window: tuple[int, int],
    *,
    energy_weight: float = 2.0,
    extra_frames: int = 45,
    wave_only: bool = False,
) -> BeamSpec:
    return replace(
        ETANK_BACK,
        chords=_ETANK_WAVE_CHORDS if wave_only else ETANK_BACK.chords,
        goal_x=window,
        guide=ETANK_BACK.guide + ((window[0] - 36, 155),),
        energy_weight=energy_weight,
        extra_frames=extra_frames,
        watch=_ETANK_PUYO_WATCH if wave_only else (),
        reward=_ETANK_PUYO_REWARD if wave_only else (),
    )


def play_botwoon_etank_to_halfie(session: ControllerSession) -> SuperMetroidState:
    """Take the Energy Tank from the left door, leave boosted into Halfie Climb.

    Requires Gravity, Morph, Speed Booster and Wave Beam, and the tank not yet
    taken. The item message box is the one forced wait.
    """
    label = "full_halfie_etank"
    require_room(session, ROOM_BOTWOON_ETANK, label)
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: needs a session with an emulator (.env)")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    capacity = session.state.max_health + 100
    play_beam(session, replace(ETANK_PICKUP, goal_items=capacity), label=f"{label}_pickup")
    wait_message(session, label=label, held=("LEFT",))
    start = env.em.get_state()
    wave_only = read_wram_u16(env, 0x09A6) == 0x1001
    m0 = int(session.state.missiles)
    job = frames = clears = total_jobs = None
    for tier_idx, windows in enumerate(_SEAT_TIERS):
        # On eastern tiers, also allow energy_weight=0.0 seats (taking 15 dmg on walk-back
        # grants 60f I-frames past the Puyos while at 399 HP, saving ~140f vs western tier).
        ew_opts = (2.0,) if (wave_only and tier_idx == 0) else ((0.0, 2.0) if tier_idx == 0 else (2.0,))
        ex_f = 36 if (wave_only and tier_idx == 0) else (70 if tier_idx == 0 else 45)
        plants = _PLANT_FRAMES_FAST if tier_idx == 0 else _PLANT_FRAMES
        taps = (1, 2) if tier_idx == 0 else _TURN_TAPS
        raw_hits: list[BeamHit] = []
        for window in windows:
            for ew in ew_opts:
                raw_hits.extend(
                    beam_search(start, _back_spec(window, energy_weight=ew, extra_frames=ex_f, wave_only=wave_only), keep=3000)
                )
        raw_hits.sort(key=lambda h: len(h.actions))
        seats = _seats(raw_hits)
        if wave_only and raw_hits:
            # Blend top fastest and top full-HP/Missile-gain seats while capping total seats for fast race_map.
            by_econ = sorted(
                raw_hits,
                key=lambda h: (-h.energy, -(h.features["watch"][0] if h.features.get("watch") else 0), len(h.actions)),
            )
            merged = _seats(by_econ)[:6]
            seen_ids = {id(s) for s in merged}
            for s in seats:
                if id(s) not in seen_ids and len(merged) < 12:
                    merged.append(s)
                    seen_ids.add(id(s))
            seats = merged
        if not seats:
            continue
        jobs = [
            (seat.actions, tap, plant, stutter)
            for seat in seats
            for tap in taps
            for plant in plants
            for stutter in (False, True)
        ]
        if wave_only:
            outs = race_map(session, _run_up_eval_worker, jobs)
            scored = []
            for j, out in zip(jobs, outs):
                if out is None:
                    continue
                jf, jm, je = out
                m_gain = max(0, min(jm, 15) - m0)
                sc = jf - m_gain * 18 - (15 if je >= 399 else 0)
                scored.append((sc, jf, j))
            if scored:
                scored.sort(key=lambda x: (x[0], x[1]))
                _, frames, job = scored[0]
                clears, total_jobs = len(scored), len(jobs)
                break
        else:
            try:
                job, frames, clears = race(session, _run_up, jobs, label=label)
                total_jobs = len(jobs)
                break
            except (RuntimeError, TimeoutError):
                continue
    if job is None:
        raise TimeoutError(f"{label}: no way back to the run-up: {session.state}")
    back, tap, plant, stutter = job
    print(
        f"[{label}] {clears}/{total_jobs} run-ups reach Halfie boosted; walk back {len(back)}f, "
        f"turn {tap}f, phase wait {plant}f, {'stutter' if stutter else 'plain'} charge, {frames}f",
        flush=True,
    )
    _run_up(session, job)
    return session.state


def play_etank_halfie_chain(session: ControllerSession) -> SuperMetroidState:
    """:func:`play_full_halfie_chain` with the Botwoon Energy Tank on the way (r206–208)."""
    play_botwoon_etank_to_halfie(session)
    play_halfie_charge_to_colosseum(session)
    return play_colosseum_spark_to_precious(session)


def play_halfie_charge_to_colosseum(session: ControllerSession) -> SuperMetroidState:
    """Store the carried boost and wall-jump to Colosseum with the charge active."""
    label = "full_halfie_climb"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    if not session.state.speed_boosting:
        return play_halfie_climb_walljump(session)
    jobs = [(sx, so) for sx in _STORE_XS for so in (3, 5)]
    best, frames, clears = race(session, _carry_charge_into_colosseum, jobs, label=label)
    store_x, shoot_off = best
    print(
        f"[{label}] {clears}/{len(jobs)} crouch spots reach the Colosseum; "
        f"x={store_x} shoot_off={shoot_off}, {frames}f",
        flush=True,
    )
    _carry_charge_into_colosseum(session, best)
    return session.state


def play_full_halfie_chain(session: ControllerSession) -> SuperMetroidState:
    """Carry Speed Booster through Halfie, then spark across Colosseum (r206–208).

    Requires Gravity, Hi-Jump, Speed Booster, Wave Beam, a Super and enough
    energy for the ceiling spark. The chain uses no Grapple or Space Jump.
    """
    require_room(session, ROOM_BOTWOON_ETANK, "full_halfie")
    _carry_speed_into_halfie(session)
    _carry_charge_into_colosseum(session)
    return play_colosseum_spark_to_precious(session)


# Where the old slow entry crouches. A faster entry slides further after the
# crouch, so :func:`play_etank_halfie_chain` races this from the live entry.
_STORE_X = 145
_STORE_XS = tuple(range(100, 150, 2))


def _carry_speed_into_halfie(session: ControllerSession) -> None:
    label = "full_halfie_r206"
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Turn back from the door and settle on the last ledge, leaving enough
    # runway to get four boost ticks before crossing the open door.
    for frame in range(300):
        if session.state.samus_x >= 1740:
            break
        # Clear any patrolling enemy on the early runway so it cannot break Speed Booster before the sand.
        shoot = 20 <= frame <= 65 and frame % 12 == 0 and not (session.state.equipped_beams & 0x0004)
        hold(session, 1, "RIGHT", "B", *(("X",) if shoot else ()), reason=f"{label}_cross")
    for _ in range(90):
        if session.state.samus_x <= 1632:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_back")
    hold(session, 8, reason=f"{label}_stop")
    hold(session, 1, "RIGHT", "X", reason=f"{label}_face")
    hold(session, 6, reason=f"{label}_settle")
    for frame, names in enumerate(short_charge_plan(stutter=True)):
        # Fire early enough that Wave+Ice (no Spazer) opens the blue hatch before f=84.
        if frame == 45:
            names += ("X",)
        hold(session, 1, *names, reason=f"{label}_short_charge")
    for _ in range(274):
        state = session.state
        if state.room_id == ROOM_HALFIE_CLIMB and state.game_state == 8 and not state.door_transition:
            if not state.speed_boosting:
                raise RuntimeError(f"{label}: entered Halfie without full boost")
            return
        hold(session, 1, "RIGHT", "B", reason=f"{label}_enter")
    raise TimeoutError(f"{label}: failed to enter Halfie Climb: {session.state}")


def _carry_charge_into_colosseum(
    session: ControllerSession, spec: int | tuple[int, int] = _STORE_X,
) -> None:
    """Crouch-store the carried boost at ``store_x`` and wall-kick up to the Colosseum."""
    label = "full_halfie_r207"
    store_x, shoot_off = spec if isinstance(spec, tuple) else (spec, 3)
    for _ in range(40):
        if session.state.samus_x >= store_x:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_approach")
    state = hold(session, 1, "DOWN", reason=f"{label}_store")
    if not state.shinesparking:
        raise RuntimeError(f"{label}: crouch did not store a shinespark")
    for _ in range(12):
        hold(session, 1, "RIGHT", "B", reason=f"{label}_stand")
        if session.state.pose == 9 and session.state.samus_x >= 149:
            break
    hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_jump")
    prev_x = -1
    fired = False
    for step_idx in range(260):
        state = session.state
        if state.room_id == ROOM_COLOSSEUM:
            state = wait_ordinary_room(session, ROOM_COLOSSEUM, settle_frames=320, label=label)
            if state.shinespark_timer < 12:
                raise RuntimeError(f"{label}: only {state.shinespark_timer} charge frames left in Colosseum")
            return
        if state.door_transition:
            hold(session, 1, reason=f"{label}_door_wait")
            continue
        if state.samus_y <= 155 and state.samus_x >= 165:
            if not fired:
                hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_run_door")
                fired = True
            else:
                hold(
                    session, 1, "RIGHT", "B", *(("L",) if step_idx % 2 == 0 else ()),
                    reason=f"{label}_run_door",
                )
            continue
        at_wall = state.samus_x == prev_x and state.samus_x >= 165
        prev_x = state.samus_x
        if state.pose == _POSE_LATCH_RIGHT or at_wall:
            if state.pose != _POSE_LATCH_RIGHT:
                hold(session, 2, "LEFT", reason=f"{label}_latch")
            hold(session, 1, "LEFT", "A", reason=f"{label}_kick")
            if state.samus_y <= 205 and not fired:
                # Shoot early during the final kick so the hatch opens without bonking at x=219.
                hold(session, shoot_off, "RIGHT", "B", "A", reason=f"{label}_return")
                hold(session, 1, "RIGHT", "B", "A", "X", reason=f"{label}_shoot_door")
                hold(session, max(1, 10 - shoot_off), "RIGHT", "B", "A", reason=f"{label}_return")
                fired = True
            else:
                hold(session, 11, "RIGHT", "B", "A", reason=f"{label}_return")
            prev_x = -1
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_steer")
    raise TimeoutError(f"{label}: failed to reach Colosseum: {session.state}")


def play_colosseum_spark_to_precious(session: ControllerSession) -> SuperMetroidState:
    """Spend the carried charge across Colosseum and one Super at the east hatch."""
    label = "full_halfie_r208"
    require_room(session, ROOM_COLOSSEUM, label)
    # A full spark costs 127 energy and cuts out at 29. The corridor is at
    # y=102–109, between the ceiling overhangs and the tops of the pillars.
    if session.state.health < 157 or session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need 157 energy and one Super at Colosseum entry")
    env = getattr(session, "env", None)
    run_f, jmp_f = 3, 7
    if env is not None and hasattr(env, "em"):
        from super_metroid.routes.skills.race import RolloutSession as _RS
        snap_c = env.em.get_state()
        for rf, jf in (
            (3, 7), (5, 6), (4, 7), (4, 8), (6, 6),
            *((r, j) for r in (0, 1, 2, 3, 4, 5) for j in (7, 8, 9, 10, 11, 12)),
        ):
            env.em.set_state(snap_c)
            env.data.update_ram()
            probe = _RS(env)
            if rf:
                hold(probe, rf, "RIGHT", "B", reason="probe_r")
            hold(probe, jf, "RIGHT", "B", "A", reason="probe_j")
            st_p = hold(probe, 1, "R", reason="probe_u")
            if 102 <= st_p.samus_y <= 109 and st_p.pose in SPARK_POSES:
                run_f, jmp_f = rf, jf
                break
        env.em.set_state(snap_c)
        env.data.update_ram()
    if run_f:
        hold(session, run_f, "RIGHT", "B", reason=f"{label}_run")
    hold(session, jmp_f, "RIGHT", "B", "A", reason=f"{label}_jump")
    state = hold(session, 1, "R", reason=f"{label}_unspin")
    if not (102 <= state.samus_y <= 109 and state.pose in SPARK_POSES):
        raise RuntimeError(f"{label}: missed spark corridor: {state}")
    hold(session, 1, "A", reason=f"{label}_activate")
    for _ in range(220):
        if session.state.pose not in SPARK_POSES:
            break
        hold(session, 1, "RIGHT", "A", reason=f"{label}_spark")
    if session.state.samus_x < 1740 or session.state.pose in SPARK_POSES:
        raise RuntimeError(f"{label}: spark failed to clear the corridor: {session.state}")

    # Drop left of the y=336 overhang, clear any Sciser on the y=395 ledge, pre-select
    # Super while falling, and fire at the green hatch before reaching it (0 extra dmg!).
    sel_cool = 0
    fired = False
    for k in range(260):
        s = session.state
        if s.room_id == ROOM_PRECIOUS:
            return wait_ordinary_room(session, ROOM_PRECIOUS, settle_frames=320, label=label)
        if s.door_transition:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_enter")
            continue
        blocker = any(
            int(s.samus_x) - 10 <= int(e.x) <= 1775
            and abs(int(e.y) - 395) <= 34
            for e in list_enemies(session)
        )
        btns: list[str] = []
        if s.samus_y < 290:
            if s.samus_x > 1702:
                btns.extend(("LEFT", "B"))
            elif s.samus_x < 1694:
                btns.extend(("RIGHT", "B"))
        else:
            btns.extend(("RIGHT", "B"))
            if s.samus_y >= 402 and s.vertical_direction == 0:
                hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_hop_out")
                continue
        if blocker and s.samus_y >= 340:
            if int(s.selected_item) != 0:
                btns.append("Y")
            elif k % 3 == 0:
                btns.append("X")
        elif not fired:
            if int(s.selected_item) != 2 and sel_cool == 0:
                btns.append("SELECT")
                sel_cool = 2
            elif sel_cool > 0:
                sel_cool -= 1
            elif int(s.selected_item) == 2 and 362 <= s.samus_y <= 395 and s.samus_x >= 1700 and s.facing == 8:
                btns.append("X")
                fired = True
        elif fired and int(s.selected_item) != 0:
            btns.append("Y")
        elif fired and s.samus_y >= 390 and k % 2 == 0:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_drop_and_shoot")
    raise TimeoutError(f"{label}: failed to reach Precious Room 0xD78F: {session.state}")


__all__ = [
    "play_botwoon_etank_to_halfie",
    "play_colosseum_spark_to_precious",
    "play_etank_halfie_chain",
    "play_full_halfie_chain",
    "play_halfie_charge_to_colosseum",
    "play_halfie_climb_walljump",
    "play_precious_room_direct",
    "play_precious_room_keep_super",
]
