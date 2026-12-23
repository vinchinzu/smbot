"""PRKD Lower Norfair gauntlet controllers (rows 115-121): Worst Room -> Ridley's Room.

No Space Jump, no Screw Attack, no Plasma Beam. Uses live beam searches and
single-core save/restore rollouts from each predecessor's natural leave, with
zero RAM writes and zero restores on replay.
"""

from __future__ import annotations

from retro_harness.actions import snes_action
from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.ram import ADDR_SPEED_COUNTER, SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    beam_door_exit,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    hold,
    hold_until,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    stand_fully,
    wait_ordinary_room,
)
from super_metroid.routes.economy import R118_WASTELAND_KZAN_HP, gate_cost
from super_metroid.routes.rooms.norfair import lower_norfair_gauntlet as g
from super_metroid.routes.rooms.norfair.ridley_return import _morph_bomb_through
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
from super_metroid.routes.skills.race import RecordingRolloutSession, RolloutSession, best_line, race, race_map

_BASE_MOTION = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "R+X", "L+X")
_WATCH_IFRAMES = ((0x18A8, 4), (0x18AA, 3))
_HUNTER_WATCH = tuple(
    (address + slot * 0x40, divisor)
    for slot in range(6)
    for address, divisor in ((0x0F7A, 8), (0x0F7E, 8), (0x0F8C, 1), (0x0FA8, 4))
)
_HUNTER_SHOTS = ("R+r+X", "L+r+X", "R+A+r+X", "L+A+r+X", "r+X", "R+D+X", "L+D+X")


def _worst_left_open(env, job):
    """Turn back on the first ledge, bomb vertically and kick off the broken lip."""
    run_x, turn, lip_x = job
    trial = RecordingRolloutSession(env)
    start = trial.state

    def press(n, *keys):
        hold(trial, n, *keys, reason="left_climb")

    def until(predicate, *keys):
        hold_until(trial, predicate, *keys, timeout=60, reason="left_climb")

    try:
        # Brake against the entrance wall, then clear the corner of the first ledge.
        press(3, "RIGHT")
        press(3)
        press(3, "LEFT")
        until(lambda st: st.samus_y >= 1413)
        press(3, "LEFT")
        press(3, "RIGHT", "A")
        press(3, "LEFT", "A")
        press(3, "RIGHT", "A")
        until(lambda st: st.samus_y <= 1316, "A")
        press(3, "RIGHT")
        until(lambda st: st.samus_x >= run_x, "RIGHT", "B")
        press(5, "LEFT", "A")
        until(lambda st: st.samus_y <= 1115, "A")
        for _ in range(3):
            press(1, "DOWN", *(("SELECT",) if trial.state.selected_item != 3 else ()))
            press(1)
        until(lambda st: is_morph(st.pose))
        if trial.state.selected_item != 3:
            return None
        press(1, "X")
        if trial.state.power_bombs != start.power_bombs - 1:
            return None
        press(1, "Y")
        until(lambda st: st.samus_y >= 1300)
        stand_fully(trial, label="left_unmorph")

        # Hop out of the notch onto the left pillar. The PB slows the wall kicks.
        press(8)  # Finish unmorph before jumping out of the notch.
        press(4, "LEFT", "A")
        press(4, "LEFT")
        press(4, "LEFT", "B")
        press(4, "LEFT", "B", "A")
        until(lambda st: st.samus_y <= 1174, "A")
        press(2)
        for frames in (8, turn):
            press(frames - 1, "LEFT", "A")
            press(1, "LEFT")
            press(13, "RIGHT")
            press(3, "RIGHT", "A")
        until(lambda st: st.samus_x >= lip_x, "RIGHT", "A")
        press(1, "LEFT")
        press(3, "RIGHT")
        until(lambda st: st.samus_y <= 920, "RIGHT", "A")
    except TimeoutError:
        return None
    if trial.state.health == start.health and 86 <= trial.state.samus_x <= 119:
        return trial.actions


def _worst_left(session, label):
    """ShinyZeni's left wall, short landing above the PB blocks, then the central steps."""
    jobs = [(x, turn, lip) for x in (90, 91, 92, 89, 93, 95) for turn in (35, 34, 36) for lip in range(89, 93)]
    openings = race_map(session, _worst_left_open, jobs)
    best = min(((len(a), i) for i, a in enumerate(openings) if a), default=None)
    if best is None:
        raise TimeoutError(f"{label}: no clean left kick through the ceiling")
    frames, index = best
    print(f"[{label}] left PB and wall kicks {jobs[index]} in {frames}f (8f to finish unmorph)", flush=True)
    for action in openings[index]:
        session.step(action, label)

    for name, guide, x, y, w, tube in (
        ("ledge", ((70, 913), (69, 859), (109, 835)), (103, 142), (820, 844), 95, 65),
        ("middle", ((103, 782), (52, 755), (56, 717), (108, 692)), (102, 142), (653, 700), 140, 75),
    ):
        st = session.state
        play_beam(session, BeamSpec(
            room=g.ROOM_WORST_ROOM, guide=((st.samus_x, st.samus_y), *guide),
            chords=_BASE_MOTION, goal_x=x, goal_y=y, chunk=3, width=w, jobs=12,
            tube=tube, speed_weight=12.0, watch=_WATCH_IFRAMES, no_damage=True,
            max_frames=190, max_drop=105, miss_cost=16, footing_quota=0.28,
        ), label=f"{label}_{name}")

    # Carry the spin across the top pirate. Splitting at y=445 loses the kick
    # that clears him in one arc and forces another jump on the door platform;
    # fall back to a 2-stage clean top climb before abandoning _worst_left.
    st = session.state
    top_chords = with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X", "X"))
    top = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), (87, 655), (105, 586), (112, 510),
               (79, 424), (60, 380), (110, 330), (170, 330), (228, 384)),
        chords=top_chords,
        goal="door", goal_x=(212, 250), goal_y=(352, 419), chunk=3, width=320,
        jobs=12, tube=96, speed_weight=10.0, watch=_WATCH_IFRAMES, no_damage=True,
        max_frames=320, max_drop=145, miss_cost=18, footing_quota=0.28,
    )
    try:
        return play_door_leg(session, (top,), g.ROOM_AMPHITHEATRE, label=f"{label}_top", keep=4)
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=g.ROOM_WORST_ROOM,
                guide=((st.samus_x, st.samus_y), (87, 655), (105, 586), (112, 510), (79, 438)),
                chords=_BASE_MOTION + ("R+A+X", "L+A+X"),
                goal_x=(38, 128), goal_y=(412, 456), chunk=3, width=180, jobs=12,
                tube=88, speed_weight=10.0, watch=_WATCH_IFRAMES, no_damage=True,
                max_frames=220, max_drop=145, miss_cost=18, footing_quota=0.28,
            ),
            label=f"{label}_top_a",
        )
        st2 = session.state
        top_b = BeamSpec(
            room=g.ROOM_WORST_ROOM,
            guide=((st2.samus_x, st2.samus_y), (60, 380), (110, 330), (170, 330), (228, 384)),
            chords=top_chords,
            goal="door", goal_x=(212, 250), goal_y=(352, 419), chunk=3, width=320,
            jobs=12, tube=96, speed_weight=10.0, watch=_WATCH_IFRAMES, no_damage=True,
            max_frames=260, max_drop=145, miss_cost=18, footing_quota=0.28,
        )
        return play_door_leg(session, (top_b,), g.ROOM_AMPHITHEATRE, label=f"{label}_top_b", keep=4)


def play_prkd_worst_room(session: ControllerSession) -> SuperMetroidState:
    """Row 115 (0xB4AD -> 0xB4E5): midair ceiling Power Bomb + wall-jump climb past Ninja Pirates."""
    label = "prkd_worst_room"
    require_room(session, g.ROOM_WORST_ROOM, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for ceiling r58..59")

    from super_metroid.dev.common import env_rom_path, make_search_env, state_backend

    start = session.env.em.get_state()
    env = make_search_env(backend=state_backend(start), rom_path=env_rom_path(session.env))
    candidates = []
    try:
        for name, climb in (("left", _worst_left), ("right", _worst_right)):
            if env.em.set_state(start) is False:
                raise RuntimeError(f"{label}: could not restore rollout")
            env.data.update_ram()
            trial = RecordingRolloutSession(env)
            try:
                end = climb(trial, f"{label}_{name}")
            except (TimeoutError, RuntimeError) as exc:
                print(f"[{label}] {name} unavailable: {exc}", flush=True)
                continue
            # A 50 HP pirate hit can cost Wasteland its Kzan boost.
            candidates.append((end.health < session.state.health, trial.frame, name, trial.actions))
            if name == "left" and end.health >= session.state.health and trial.frame <= 930:
                break
    finally:
        env.close()
    if not candidates:
        raise TimeoutError(f"{label}: neither climb reached Amphitheatre")
    _, frames, name, actions = min(candidates)
    print(f"[{label}] {name} {frames}f, options {[(n, f) for _, f, n, _ in candidates]}", flush=True)
    for action in actions:
        session.step(action, f"{label}_{name}")
    require_room(session, g.ROOM_AMPHITHEATRE, label)
    return session.state


def _worst_right(session, label):
    # The east launch avoids the left pirate even when the vertical bomb setup fails.
    from dataclasses import replace

    st = session.state
    env = session.env
    launch = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), (61, 1340), (133, 1300), (187, 1240), (192, 1160), (155, 1100), (125, 1050)),
        chords=_BASE_MOTION,
        goal_x=(62, 187),
        goal_y=(997, 1114),
        goal_words=((0x0B36, 1, 1),),
        chunk=3,
        width=180,
        jobs=8,
        tube=95,
        watch=_WATCH_IFRAMES,
        energy_weight=1.5,
        max_damage=55,
        max_frames=330,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    clean = replace(
        launch,
        guide=((st.samus_x, st.samus_y), (100, 1345), (160, 1300), (180, 1220), (170, 1140), (140, 1080)),
        jobs=12, width=320, tube=80, max_frames=420, no_damage=True, max_damage=None,
    )
    snap_launch = env.em.get_state()
    try:
        play_beam(session, clean, label=f"{label}_pb_launch_right")
    except TimeoutError:
        env.em.set_state(snap_launch)
        env.data.update_ram()
        play_beam(session, launch, label=f"{label}_pb_launch")

    # 2. Morph + ammo-agnostic PB select, lay PB, search damageless retreat during fuse
    hold(session, 1, "DOWN", *(("SELECT",) if session.state.selected_item != 3 else ()), reason=f"{label}_m1")
    hold(session, 1, reason=f"{label}_mrel")
    hold(session, 1, "DOWN", *(("SELECT",) if session.state.selected_item != 3 else ()), reason=f"{label}_m2")
    for _ in range(10):
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            break
        hold(session, 1, reason=f"{label}_mwait")
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            break
        if not is_morph(session.state.pose):
            hold(session, 1, "DOWN", *(("SELECT",) if session.state.selected_item != 3 else ()), reason=f"{label}_m3")
        elif session.state.selected_item != 3:
            hold(session, 1, "SELECT", reason=f"{label}_sel_pb")
    if not is_morph(session.state.pose) or session.state.selected_item != 3:
        raise RuntimeError(f"{label}: ceiling bomb not prepared (pose={session.state.pose}, sel={session.state.selected_item})")
    stock = session.state.power_bombs
    hold(session, 1, "X", reason=f"{label}_drop_pb")
    if session.state.power_bombs != stock - 1:
        raise RuntimeError(f"{label}: ceiling Power Bomb did not deploy")
    hold(session, 1, "Y", reason=f"{label}_beam")

    # Drop to floor steering east toward the climb wall (~35-42f) instead of waiting 155f on the floor:
    # the climb up the east wall overlaps the PB fuse so the ceiling opens right as Samus arrives below it.
    # From the right-side launch the east wall is already beside Samus: steering right runs into the
    # right-wall Ninja Pirate at (207,1155) (-50 HP). Falling left is clean (990f, E115->115 from the
    # p3b entry); falling straight or not falling both take the hit.
    fall = "LEFT" if session.state.samus_x >= 150 else "RIGHT"
    if env is not None:
        # Rollout-pick a clean fall direction (LEFT, RIGHT, neutral) to avoid a -50 HP Pirate hit.
        from super_metroid.routes.skills.race import RolloutSession, rollout_env

        e_before = int(session.state.health)
        best_fall: tuple[int, int, str] | None = None
        for cand_fall in (fall, "RIGHT" if fall == "LEFT" else "LEFT", ""):
            with rollout_env(RolloutSession(env)) as (trial, _):
                t_sess = RolloutSession(trial)
                for _ in range(44):
                    tst = t_sess.state
                    if tst.samus_y >= 1305 and tst.vertical_direction == 0:
                        break
                    hold(t_sess, 1, *((cand_fall,) if cand_fall else ()), reason="fall_probe")
                dmg = max(0, e_before - int(t_sess.state.health))
                score = (dmg, abs(int(t_sess.state.samus_x) - 180), cand_fall)
                if best_fall is None or score < best_fall:
                    best_fall = score
        if best_fall is not None:
            fall = best_fall[2]
    for _ in range(44):
        st = session.state
        if st.samus_y >= 1305 and st.vertical_direction == 0:
            break
        hold(session, 1, *((fall,) if fall else ()), reason=f"{label}_fall_{fall.lower() or 'none'}")
    stand_fully(session, label=f"{label}_unmorph")

    # 3. Climb through opening ceiling -> middle weave -> wide r39 left gap -> top east door
    st = session.state
    via = ((197, 1270), (212, 1180)) if st.samus_y >= 1200 else ()
    open_spec = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), *via, (205, 1080), (142, 1008), (129, 929)),
        chords=_BASE_MOTION,
        goal_x=(85, 171),
        goal_y=(885, 928),
        chunk=4,
        width=220,
        jobs=16,
        tube=95,
        watch=_WATCH_IFRAMES + ((0x10770, 0x1000),),
        reward=((0x10770, 0x1000, 0, 200.0),),
        energy_weight=2.0,
        max_damage=55,
        max_frames=320,
        max_drop=150,
        miss_cost=22,
        footing_quota=0.28,
    )
    snap_open = env.em.get_state()
    try:
        try:
            play_beam(session, replace(open_spec, no_damage=True, max_damage=0), label=f"{label}_open_right_clean")
        except TimeoutError:
            play_beam(session, open_spec, label=f"{label}_open_right")
    except TimeoutError:
        env.em.set_state(snap_open)
        env.data.update_ram()
        for _ in range(130):
            if read_room_tile_type(env, 58, 7) == 0 and read_room_tile_type(env, 59, 7) == 0:
                break
            hold(session, 1, reason=f"{label}_fuse_fb")
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=g.ROOM_WORST_ROOM,
                guide=((st.samus_x, st.samus_y), (197, 1270), (212, 1180), (205, 1080), (142, 1008), (129, 929)),
                chords=_BASE_MOTION,
                goal_x=(85, 171),
                goal_y=(885, 928),
                chunk=4,
                width=280,
                jobs=16,
                tube=95,
                watch=_WATCH_IFRAMES,
                energy_weight=2.0,
                max_damage=55,
                max_frames=460,
                max_drop=150,
                miss_cost=22,
                footing_quota=0.28,
            ),
            label=f"{label}_open_right_fb",
        )

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WORST_ROOM,
            guide=((st.samus_x, st.samus_y), (206, 869), (211, 839), (176, 799), (156, 792),
                   (103, 782), (45, 758), (53, 717), (102, 688)),
            chords=_BASE_MOTION,
            goal_x=(64, 145),
            goal_y=(665, 706),
            chunk=3,
            width=140,
            jobs=7,
            tube=65,
            watch=_WATCH_IFRAMES,
            energy_weight=0.5,
            max_frames=345,
            max_drop=144,
            miss_cost=16,
            footing_quota=0.26,
        ),
        label=f"{label}_middle_weave",
    )

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WORST_ROOM,
            guide=((st.samus_x, st.samus_y), (60, 665), (54, 608), (115, 565), (178, 520), (145, 468), (72, 438)),
            chords=_BASE_MOTION + ("R+A+X", "L+A+X"),
            goal_x=(38, 128),
            goal_y=(412, 456),
            chunk=3,
            width=160,
            jobs=8,
            tube=80,
            watch=_WATCH_IFRAMES,
            energy_weight=2.0,
            max_frames=260,
            max_drop=135,
            miss_cost=18,
            footing_quota=0.30,
        ),
        label=f"{label}_upper_a",
    )

    st = session.state
    door_spec = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), (54, 395), (66, 356), (132, 354), (196, 372), (228, 384)),
        chords=_BASE_MOTION + ("R+X", "R+A+X", "R+B+X", "L+A+X", "A+X", "X"),
        goal="door",
        goal_x=(212, 250),
        goal_y=(352, 419),
        chunk=3,
        width=180,
        jobs=8,
        tube=80,
        watch=_WATCH_IFRAMES,
        energy_weight=4.0,
        max_damage=45 if st.health > 50 else 0,
        max_frames=280,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    door_fb = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=door_spec.guide,
        chords=door_spec.chords,
        goal="door",
        goal_x=door_spec.goal_x,
        goal_y=door_spec.goal_y,
        chunk=3,
        width=180,
        jobs=8,
        tube=80,
        watch=_WATCH_IFRAMES,
        energy_weight=1.5,
        max_frames=280,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    # Clean first along the top (y~330): from v11's entry (E115, RNG 0x8D5A) door_spec found no line
    # and the fallback took 50 HP (965f, E65), which cost R118 its Kzan boost. This guide reaches the
    # door clean in 350f (room 983f, E115).
    clean_high = replace(
        door_spec,
        guide=((st.samus_x, st.samus_y), (60, 380), (110, 330), (170, 330), (228, 384)),
        no_damage=True, max_damage=None, width=360, max_frames=360,
    )
    try:
        return play_door_leg(session, (clean_high,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_clean", keep=4)
    except TimeoutError:
        pass
    try:
        return play_door_leg(session, (door_spec,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_b", keep=4)
    except TimeoutError:
        return play_door_leg(session, (door_fb,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_b_fb", keep=4)


# PRKD R117. Probe both store positions at the R116 handoff, then vary
# takeoff and turn timing in the shaft. Each tuple is shot/store/jump x and coast frames.
_ECHO_PROBES = ((52, 84, 120, 11), (56, 90, 120, 14), (56, 90, 120, 11), (56, 84, 110, 12))
_ECHO_SUPER_FRAMES = 85
_ECHO_HP_FRAMES = 3
_HUNTER_PBS = 2 + 1  # tunnel and hatch, plus Wasteland's floor


def _amphi_charge(env, job):
    """Jump the gap, then tap dash only on frames that advance the ramp charge."""

    launch, jump, walk_until = job
    trial = RecordingRolloutSession(env)
    energy = trial.state.health

    def press(*keys):
        return trial.step(snes_action(*keys), "ramp")

    for f in range(50):
        if trial.state.samus_x >= launch:
            break
        press("RIGHT", "B", *(("L",) if f % 2 == 0 else ()))
    for _ in range(jump):
        press("RIGHT", "B", "A")
    for _ in range(60):
        st = press("RIGHT")
        if st.samus_y > 210 or st.health < energy:
            return None
        if st.vertical_direction == 0 and st.samus_x > 695:
            break
    else:
        return None

    for f in range(120):
        st = trial.state
        if st.samus_x >= 1002:
            break
        if st.samus_y > 210 or st.health < energy:
            return None
        keys = ("RIGHT", "X") if st.samus_x > 825 and f % 6 == 0 else ("RIGHT",)
        dash = (*keys, "B")
        if st.speed_counter < walk_until:
            snap = env.em.get_state()
            env.step(snes_action(*keys))
            counter = read_wram_u16(env, ADDR_SPEED_COUNTER)
            env.em.set_state(snap)
            env.step(snes_action(*dash))
            if read_wram_u16(env, ADDR_SPEED_COUNTER) == counter:
                dash = keys
            env.em.set_state(snap)
            env.data.update_ram()
        press(*dash)
    else:
        return None
    door = trial.frame
    st = wait_ordinary_room(trial, g.ROOM_RED_KIHUNTER, settle_frames=320, label="ramp")
    if st.speed_counter != 4 or st.health != energy:
        return None
    # Blue alone can leave the first floor shot blocked. Check the actual
    # handoff before paying for a short charge instead of the direct door.
    entry = env.em.get_state()
    prices = []
    for probe in _ECHO_PROBES:
        env.em.set_state(entry)
        env.data.update_ram()
        echo = _echo_trial(env, probe)
        if echo is not None:
            prices.append(echo[0])
    if prices:
        return trial.frame + min(prices), trial.actions[:door], trial.frame
    return None


def _carry_charge(session, label: str) -> bool:
    # The left Worst Room exit needs the intermediate x=616 takeoff to
    # recover the Super. Price the actual drops along with ramp time.
    jobs = [(x, jump, phase) for x in range(604, 637, 4) for jump in (11, 13, 15, 17) for phase in (2, 3, 4)]
    results = race_map(session, _amphi_charge, jobs)
    best = min(((r[0], i) for i, r in enumerate(results) if r), default=None)
    if best is None:
        print(f"[{label}] no usable echo from the ramp", flush=True)
        return False
    _, i = best
    print(f"[{label}] carry blue for hunter echoes {jobs[i]} in {results[i][2]}f", flush=True)
    for action in results[i][1]:
        session.step(action, f"{label}_ramp")
    wait_ordinary_room(session, g.ROOM_RED_KIHUNTER, settle_frames=320, label=label)
    return True


def play_prkd_amphitheatre(session: ControllerSession) -> SuperMetroidState:
    """Row 116 (0xB4E5 -> 0xB585): moonfall or normal drop under hanging wall, non-stop wall-jump climb, east door."""
    from super_metroid.routes.skills.moonfall import is_moonfalling

    label = "prkd_amphitheatre"
    require_room(session, g.ROOM_AMPHITHEATRE, label)
    fast_select_weapon(session, 0, label=f"{label}_beam")
    if is_moonfalling(session.state):
        # Ride the carried door-moonfall cleanly past the bottom hazard (~104f vs 166f normal drop).
        env = session.env
        hp0 = session.state.health
        snap_mf = env.em.get_state()
        a_rb = snes_action("RIGHT", "B")
        a_rx = snes_action("RIGHT", "X")
        a_n = snes_action()
        best_mf: tuple[float, int, int, int, int] | None = None
        try:
            for unspin_f in (0, 15, 30, 45, 60, 75, 88, 999):
                for wait_f in (0, 6, 12):
                    env.em.set_state(snap_mf)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    for k in range(135):
                        st_m = p.state
                        if st_m.health < hp0:
                            break
                        if st_m.samus_y >= 1050 and st_m.vertical_direction == 0 and st_m.velocity_y == 0:
                            score = float(k) - (st_m.samus_x - 160) * 0.25
                            if best_mf is None or score < best_mf[0]:
                                best_mf = (score, k, st_m.samus_x, unspin_f, wait_f)
                            break
                        if k < wait_f:
                            p.step(a_n, "mf_w")
                        elif k == unspin_f:
                            p.step(a_rx, "mf_u")
                        else:
                            p.step(a_rb, "mf_d")
        finally:
            env.em.set_state(snap_mf)
            env.data.update_ram()
        if best_mf is not None:
            _, kf, lx, unspin_f, wait_f = best_mf
            print(f"[{label}] moonfall drop {kf}f -> x={lx} (unspin={unspin_f}, wait={wait_f})", flush=True)
            for k in range(kf + 8):
                st_m = session.state
                if st_m.samus_y >= 1050 and st_m.vertical_direction == 0 and st_m.velocity_y == 0:
                    break
                if k < wait_f:
                    session.step(a_n, f"{label}_mf_w")
                elif k == unspin_f:
                    session.step(a_rx, f"{label}_mf_u")
                else:
                    session.step(a_rb, f"{label}_mf_d")
        else:
            hold_until(
                session,
                lambda st: st.samus_y >= 1050 and st.vertical_direction == 0,
                "RIGHT",
                "B",
                timeout=210,
                reason=f"{label}_drop",
            )
    else:
        hold_until(
            session,
            lambda st: st.samus_y >= 1050 and st.vertical_direction == 0,
            "RIGHT",
            "B",
            timeout=210,
            reason=f"{label}_drop",
        )

    st = session.state
    leg1_fast = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (390, 1080), (490, 1055), (600, 1020), (690, 995), (760, 945), (810, 915)),
        chords=with_pumps(("R+B", "R+A+B", "R+A", "R", "A", "L+B", "L+A", "-")),
        goal_x=(774, 860), goal_y=(885, 935), goal_grounded=False,
        chunk=3, width=200, jobs=8, tube=125, speed_weight=22.0,
        watch=_WATCH_IFRAMES,
        no_damage=True, max_frames=240,
    )
    try:
        play_beam(session, leg1_fast, label=f"{label}_leg1")
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=g.ROOM_AMPHITHEATRE,
                guide=((st.samus_x, st.samus_y), (390, 1080), (490, 1055), (600, 1020), (690, 995), (760, 945), (800, 915)),
                chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X")),
                goal_x=(774, 860), goal_y=(895, 935), goal_grounded=True,
                chunk=3, width=160, jobs=8, tube=120, speed_weight=16.0,
                watch=_WATCH_IFRAMES,
                no_damage=True, max_frames=320,
            ),
            label=f"{label}_leg1_fb",
        )

    env = session.env
    snap_r60 = env.em.get_state()
    st = session.state
    # Non-stop climb from r60 straight past r28 up to r14 (no x=393 detour, no r28 stop).
    nonstop_l2 = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (885, 810), (825, 700),
               (745, 620), (660, 500), (575, 420),
               (505, 360), (518, 255), (565, 203)),
        chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")),
        goal_x=(535, 645), goal_y=(172, 214), goal_grounded=True,
        chunk=3, width=220, jobs=8, tube=95, speed_weight=20.0,
        watch=_WATCH_IFRAMES, no_damage=True, max_frames=340,
        max_drop=120, miss_cost=16, footing_quota=0.25,
    )
    try:
        try:
            play_beam(session, nonstop_l2, label=f"{label}_climb")
        except TimeoutError:
            from dataclasses import replace

            play_beam(
                session,
                replace(
                    nonstop_l2,
                    chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X")),
                    chunk=3, width=200, speed_weight=16.0, max_frames=460,
                ),
                label=f"{label}_climb_fb",
            )
        st = session.state
        if _carry_charge(session, label):
            return session.state
        top_door = BeamSpec(
            room=g.ROOM_AMPHITHEATRE,
            guide=((st.samus_x, st.samus_y), (685, 183), (760, 177), (861, 163), (1000, 139)),
            chords=with_pumps((
                "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
                "R+X", "R+A+X", "R+B+X", "R+A+B+X", "L+A+X",
            )),
            goal="door",
            goal_x=(974, 1023),
            goal_y=(124, 156),
            chunk=3,
            width=160,
            jobs=8,
            tube=115,
            speed_weight=18.0,
            no_damage=True,
            max_frames=210,
            extra_frames=24,
            watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
            reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 18.0)),
        )
        return play_door_leg(session, (top_door,), g.ROOM_RED_KIHUNTER, label=f"{label}_upper", keep=24)
    except TimeoutError:
        env.em.set_state(snap_r60)
        env.data.update_ram()

    # Fallback: 2-stage r28 handoff -> upper corridor
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_AMPHITHEATRE,
            guide=((st.samus_x, st.samus_y), (850, 860), (920, 795), (850, 720),
                   (768, 645), (710, 580), (640, 490), (576, 420)),
            chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X")),
            goal_x=(530, 610),
            goal_y=(400, 432),
            goal_grounded=True,
            chunk=3,
            width=180,
            jobs=8,
            tube=100,
            speed_weight=14.0,
            watch=_WATCH_IFRAMES,
            no_damage=True,
            max_frames=400,
            max_drop=130,
            miss_cost=16,
            footing_quota=0.27,
        ),
        label=f"{label}_leg2_fb",
    )
    st = session.state
    upper_fb = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (485, 360), (413, 357), (393, 302), (410, 240),
               (463, 205), (535, 190), (590, 203), (685, 183), (760, 177), (861, 163), (1000, 139)),
        chords=with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "R+X", "R+A+X", "R+B+X", "R+A+B+X", "L+A+X",
        )),
        goal="door",
        goal_x=(974, 1023),
        goal_y=(110, 160),
        chunk=3,
        width=180,
        jobs=8,
        tube=110,
        speed_weight=14.0,
        no_damage=True,
        max_frames=360,
        extra_frames=18,
        max_drop=150,
        miss_cost=16,
        footing_quota=0.25,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 18.0)),
    )
    return play_door_leg(session, (upper_fb,), g.ROOM_RED_KIHUNTER, label=f"{label}_upper_fb", keep=12)


def _echo_trial(env, job):
    """Crash facing east into the lip at x91. Both echoes must cut through the shaft."""
    from super_metroid.routes.skills.beam import live_drops

    shot_x, store_x, jump_x, coast = job
    trial = RecordingRolloutSession(env)
    start = trial.state
    fired = False
    for _ in range(28):
        x = trial.state.samus_x
        if x >= store_x:
            break
        shoot = not fired and x >= shot_x
        hold(trial, 1, "RIGHT", "B", "L", *(("X",) if shoot else ()), reason="floor")
        fired |= shoot
    hold(trial, 4, "DOWN", reason="store")
    if not trial.state.shinespark_timer or read_room_tile_type(env, 10, 6) != 0:
        return None
    _hunter_top(trial, "echo")
    for _ in range(65):
        st = trial.state
        if st.samus_y == 395 and st.samus_x <= jump_x:
            break
        trial.step(snes_action("LEFT", "B"), "lip")
    else:
        return None

    def press(frames, *keys):
        hold(trial, frames, *keys, reason="echo")

    press(1, "LEFT", "A")
    press(coast, "LEFT")
    press(4, "RIGHT")
    press(1, "RIGHT", "UP")
    press(12, "RIGHT", "A")
    if trial.state.pose != 201 or trial.state.samus_x != 91:
        return None
    crash_energy = trial.state.health
    for _ in range(125):
        keys = ("RIGHT", "B") if trial.state.pose != 201 else ()
        st = trial.step(snes_action(*keys), "echo")
        if st.health < crash_energy:
            return None
        if st.samus_y >= 450 and (st.health > start.health or st.super_missiles > start.super_missiles
                                  or st.missiles > start.missiles or st.power_bombs > start.power_bombs):
            break
    else:
        return None
    move_end = trial.frame
    st_end = st
    for _ in range(25):
        drops = live_drops(env.get_ram(), include_enemy_drops=True)
        if drops:
            break
        trial.step(snes_action(), "spawn")
    # Slots 0 and 2 are the bodies. The odd slots are wings.
    if not drops or any(read_wram_u16(env, addr) for addr in (0x0F8C, 0x100C)):
        return None
    kind, x, y = drops[0]
    if not 500 < y < 650:
        return None
    # The beam helper combines small and large energy. Read the pickup
    # animation before promising a 20 HP gain to the next leg.
    amount = (20, 2, 1, 1)[kind]
    if kind == 0:
        for slot in range(0, 36, 2):
            if (read_wram_u16(env, 0x1997 + slot) in (0xF337, 0xF345)
                    and 0xED8D <= read_wram_u16(env, 0x1B47 + slot) < 0xEDA3):
                amount = 5
                break
    # One Super and one large energy is the reference pair. Cap Super bonus at S=8
    # (R118 spends 1 -> R119 Metal Pirates enters at its S>=7 Super threshold).
    want_s = max(0, 8 - start.super_missiles)
    supers = min(want_s, st_end.super_missiles - start.super_missiles + (kind == 2))
    energy = st_end.health - start.health + amount * (kind == 0)
    price = move_end - _ECHO_SUPER_FRAMES * supers - _ECHO_HP_FRAMES * energy
    return price, trial.actions[:move_end], (kind, x, y, amount)


def _hunter_echo(session, label):
    jobs = [(shot, store, jump, coast) for shot in (52, 56, 60) for store in (84, 90, 96)
            for jump, coast in ((120, 11), (116, 10), (112, 9), (108, 8), (104, 8), (110, 12), (120, 14))]
    results = race_map(session, _echo_trial, jobs)
    if not any(results):
        print(f"[{label}] no double kill with pickups", flush=True)
        return None
    i = min((i for i, r in enumerate(results) if r), key=lambda i: results[i][0])
    _, actions, drop = results[i]
    print(f"[{label}] echo double kill {jobs[i]} in {len(actions)}f, next drop {drop}", flush=True)
    for action in actions:
        session.step(action, f"{label}_echo")
    return drop


def _drop_race_cost(frames: int, state: SuperMetroidState, _name: str = "") -> float:
    """Price R117 drop-detour frames against Wasteland HP and Ridley Super thresholds (S<=8)."""
    return (
        float(frames)
        + gate_cost(117, state)
        - (35.0 if state.health >= R118_WASTELAND_KZAN_HP + 7 else 0.0)
        - float(_ECHO_SUPER_FRAMES * min(8, state.super_missiles))
    )


def _early_hunter_bomb(session, job):
    """Lay PB while falling west of the spire, stand to jump it, remorph over the tunnel."""
    delay, bomb_y, jump, morph_y = job
    label = "spire_bomb"
    pb = session.state.power_bombs
    for f in range(55):
        st = session.state
        if st.power_bombs < pb:
            break
        keys = []
        if not delay <= f < delay + 7:
            keys.append("RIGHT")
        elif f != delay + 3:
            keys.append("DOWN")
        if f % 2 == 0:
            if st.selected_item != 3:
                keys.append("SELECT")
            elif st.samus_y >= bomb_y and is_morph(st.pose):
                keys.append("X")
        hold(session, 1, *keys, reason=label)
    else:
        raise TimeoutError("missed midair bomb")
    for f in range(60):
        st = session.state
        if st.vertical_direction == 0 and st.pose in (1, 9, 11, 15, 164, 166):
            break
        hold(session, 1, "RIGHT", *(("UP",) if f % 2 == 0 else ()), reason=label)
    else:
        raise TimeoutError("missed jump footing")
    for f in range(265):
        st = session.state
        if st.samus_x >= 200 and st.samus_y >= 1148 and is_morph(st.pose) and st.power_bombs == pb - 1:
            return
        if f > 25 and st.samus_y > morph_y:
            keys = ("RIGHT",) if is_morph(st.pose) else (("DOWN",) if f % 3 else ())
        else:
            keys = ("RIGHT",) if st.samus_x < 125 else ("LEFT",) if st.samus_x > 135 else ()
            if f < jump:
                keys += ("A",)
        hold(session, 1, *keys, reason=label)
    raise TimeoutError("missed tunnel")


def _hunter_spire(session, spec: BeamSpec, label: str) -> bool:
    """Keep the beam's descent available if no early blast opens all three blocks."""
    from super_metroid.routes.skills.beam import beam_search

    hits = beam_search(session.env.em.get_state(), spec, keep=1, rom_path=spec.rom_path,
                       log=lambda line: print(f"[{label}_spire]{line}", flush=True))
    if not hits:
        raise TimeoutError("no spire path")
    tried = False
    for action in hits[0].actions:
        st = session.step(action, f"{label}_spire")
        if not tried and st.power_bombs >= _HUNTER_PBS and 919 <= st.samus_y <= 935 and st.samus_x < 78:
            tried = True
            jobs = [(d, y, j, m) for d in (0, 2, 4, 6, 8, 10, 12) for y in (940, 960, 980, 1000)
                    for j in (8, 10) for m in (980, 1000)]
            try:
                job, frames, clears = race(session, _early_hunter_bomb, jobs, label=label)
            except TimeoutError:
                continue
            print(f"[{label}] midair PB {job} in {frames}f ({clears} clears)", flush=True)
            _early_hunter_bomb(session, job)
            return True
    return False


def _hunter_top(session, label) -> None:
    env = session.env
    # 1. Fast Wave top drop: shoot (10,6) and (16,7) on the move without stopping
    last_y, stall = -1, 0
    for f in range(260):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER,), label=label)
        y = st.samus_y
        if y >= 335:
            break
        if y < 175:
            if read_room_tile_type(env, 10, 6) == 0:
                hold(session, 1, *moonwalk_steer(st, 104, tol=3, dash=True), reason=f"{label}_drop_c6")
            elif st.samus_x < 98:
                hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_top_run")
            elif st.samus_x > 110:
                hold(session, 1, "LEFT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_top_pos")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_top_d")
            continue
        if y < 270 and read_room_tile_type(env, 16, 7) != 0:
            if st.samus_x < 118:
                hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r16_r")
            elif st.samus_x > 130:
                hold(session, 1, "LEFT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r16_l")
            elif st.vertical_direction == 0 and f % 12 == 0:
                hold(session, 1, "A", reason=f"{label}_r16_j")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r16_s")
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        keys = moonwalk_steer(st, 156, tol=5, dash=True)
        if stall >= 7:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop_top")


def play_prkd_red_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Row 117: echo through two hunters, collect the drops and bomb through to Wasteland."""

    label = "prkd_red_kihunter"
    require_room(session, g.ROOM_RED_KIHUNTER, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for yellow floor hatch")
    if session.state.selected_item != 0:
        ensure_beam_ready(session, label=label)
    env = session.env

    drop = _hunter_echo(session, label) if session.state.speed_counter == 4 else None
    if drop is None:
        _hunter_top(session, label)

    red_chords = _BASE_MOTION + ("D+X", "R+B+X", "L+B+X", "R+A+X", "L+A+X", "R+l+X", "L+l+X")
    # Standing/running chords with arm-pumps and zero Down presses so Samus stays fast
    # instead of getting trapped in morph ball across the Kihunter shelves.
    stand_chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
        "L+B+X", "R+B+X", "R+r+X", "L+r+X", "L+A+X", "R+A+X",
    ))

    from dataclasses import replace

    # Search straight down into the r26 left chute from x~156 (skipping the detour to x=192).
    # tube=54 + lookahead_segs=2 keeps standing on r26 from projecting onto seg 5 below the floor.
    st = session.state
    upper = BeamSpec(
        room=g.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (112, 390), (68, 414),
               (70, 464), (144, 472), (190, 492), (192, 524)),
        chords=stand_chords,
        goal_x=(165, 234),
        goal_y=(496, 548),
        chunk=3,
        width=155,
        jobs=8,
        tube=54,
        lookahead_segs=2,
        speed_weight=14.0,
        watch=_WATCH_IFRAMES + _HUNTER_WATCH[:8],  # first hunter and its wings
        no_damage=True,
        max_frames=220,
    )
    if drop:
        upper = replace(upper, guide=((st.samus_x, st.samus_y), (153, 477), (190, 505), (175, 539)),
                        goal_x=(155, 206), goal_y=(528, 558), width=100, tube=60)
    try:
        play_beam(session, upper, label=f"{label}_upper_hunter")
        first_turn = 2
    except TimeoutError:
        first_turn = 1

    zigs = (
        (((105, 390), (57, 418), (120, 455), (195, 475), (200, 520)), (165, 240), (505, 555), 240),
        (((124, 548), (112, 608), (94, 656), (48, 716)), (20, 105), (705, 760), 175),
        (((125, 745), (195, 770), (195, 825)), (150, 240), (805, 865), 160),
    )

    def _zig_spec(idx: int, st: SuperMetroidState) -> BeamSpec:
        guide, gx, gy, mf = zigs[idx - 1]
        return BeamSpec(
            room=g.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), *guide),
            chords=stand_chords if idx >= 2 else red_chords,
            goal_x=gx,
            goal_y=gy,
            chunk=3 if idx >= 2 else 4,
            width=150 if idx >= 2 else 110,
            jobs=8,
            tube=82 if idx >= 2 else 85,
            speed_weight=14.0 if idx >= 2 else 6.0,
            watch=_WATCH_IFRAMES + (_HUNTER_WATCH if idx >= 2 else ()),
            no_damage=True,
            max_frames=mf,
        )

    def _zig_clean(sess: ControllerSession, idx: int) -> None:
        spec = _zig_spec(idx, sess.state)
        snap_z = env.em.get_state()
        try:
            play_beam(sess, spec, label=f"{label}_zig{idx}_look")
        except TimeoutError:
            env.em.set_state(snap_z)
            env.data.update_ram()
            fb = replace(spec, chords=red_chords, chunk=4, width=120, tube=85, speed_weight=6.0,
                         watch=_WATCH_IFRAMES, max_frames=spec.max_frames + 40)
            play_beam(sess, fb, label=f"{label}_zig{idx}_look_fb")

    done_turn = 0
    for idx, (guide, gx, gy, mf) in enumerate(zigs, 1):
        if idx < first_turn or idx <= done_turn:
            continue
        st = session.state
        spec = _zig_spec(idx, st)
        snap = env.em.get_state()
        if idx == 2 and drop:
            kind, x, y, amount = drop
            addr = (0x09C2, 0x09C6, 0x09CA, 0x09CE)[kind]
            target = min(read_wram_u16(env, addr + 2), read_wram_u16(env, addr) + amount)
            pickup = replace(spec, guide=((st.samus_x, st.samus_y), (167, 539), (130, 540), (x, y)),
                             goal="pickup", goal_words=((addr, 1, target),), width=100, chunk=3,
                             speed_weight=8.0, tube=42, max_frames=95)
            skip_spec = replace(spec, guide=spec.guide + zigs[2][0], goal_x=zigs[2][1], goal_y=zigs[2][2],
                                width=260, per_cell=24, tube=95, speed_weight=18.0, max_frames=320)

            def _take_drop(s):
                play_beam(s, pickup, label=f"{label}_second_drop")
                s2 = _zig_spec(idx, s.state)
                play_beam(s, replace(s2, guide=s2.guide + zigs[2][0], goal_x=zigs[2][1], goal_y=zigs[2][2],
                                     width=260, per_cell=24, tube=95, speed_weight=18.0, max_frames=320),
                          label=f"{label}_pickup23")

            try:
                win = best_line(
                    session,
                    {"skip_drop": lambda s: play_beam(s, skip_spec, label=f"{label}_zig23"), "take_drop": _take_drop},
                    cost=_drop_race_cost,
                    label=f"{label}_drop_race",
                )
                print(f"[{label}] {win.name} {win.frames}f -> E{win.state.health} S{win.state.super_missiles}", flush=True)
                done_turn = 3
                continue
            except RuntimeError:
                pass
        if idx == 2:
            # v11 (E65, RNG 0x4DD4 at R117): zig2's fastest landing at (49,706) leaves no clean zig3 (every
            # line is hit within 12f), so zig3 took 50 HP and Wasteland lost its Kzan boost. Look ahead on a
            # rollout; when zig3 has no clean line, play zig2+zig3 as one clean leg (221f vs 194f at -50 HP).
            look = RolloutSession(env)
            try:
                _zig_clean(look, 2)
                _zig_clean(look, 3)
                zig3_clean = True
            except TimeoutError:
                zig3_clean = False
            env.em.set_state(snap)
            env.data.update_ram()
            if not zig3_clean:
                both = replace(
                    spec, guide=spec.guide + zigs[2][0], goal_x=zigs[2][1], goal_y=zigs[2][2],
                    width=500, per_cell=40, tube=95, max_frames=400,
                )
                try:
                    play_beam(session, both, label=f"{label}_zig23")
                    done_turn = 3
                    continue
                except TimeoutError:
                    env.em.set_state(snap)
                    env.data.update_ram()
        try:
            play_beam(session, spec, label=f"{label}_zig{idx}")
        except TimeoutError:
            env.em.set_state(snap)
            env.data.update_ram()
            fb_spec = replace(spec, chords=red_chords, chunk=4, width=120, tube=85, speed_weight=6.0, watch=_WATCH_IFRAMES, max_frames=mf + 40)
            try:
                play_beam(session, fb_spec, label=f"{label}_zig{idx}_fb")
            except TimeoutError:
                if st.health <= 20:
                    raise
                env.em.set_state(snap)
                env.data.update_ram()
                play_beam(
                    session,
                    replace(fb_spec, no_damage=False, max_damage=max(1, st.health - 12), energy_weight=25.0),
                    label=f"{label}_zig{idx}_dmg",
                )

    # Cross the spire with the momentum from the west drop. Aim right at (132, 1140) with high speed_weight.
    st = session.state
    spire = BeamSpec(
        room=g.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (154, 891), (88, 904), (58, 929), (63, 964), (87, 961),
               (119, 972), (145, 1009), (150, 1040), (136, 1087), (124, 1119), (119, 1140)),
        chords=with_pumps(_BASE_MOTION + ("L+D", "R+D", "A+D", "R+B+A+D", "D", "R+A+X", "L+A+X")),
        goal_x=(105, 138),
        goal_y=(1126, 1148),
        chunk=3,
        width=145,
        jobs=8,
        tube=55,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=225,
        speed_weight=3,
    )
    try:
        early = _hunter_spire(session, spire, label)
    except TimeoutError:
        early = False
        print(f"[{label}] spire search found no safe line; using the ledge hops", flush=True)

    if not early:
        _hunter_blocks(session, label)

    bomb_x, frames, clears = race(session, _hunter_tunnel, list(range(300, 441, 5)), label=label)
    print(f"[{label}] hatch PB at x{bomb_x} in {frames}f ({clears} clears)", flush=True)
    return _hunter_tunnel(session, bomb_x)


def _hunter_blocks(session, label) -> None:
    env = session.env
    last_y, stall = -1, 0
    for _ in range(600):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER,), label=label)
        y = st.samus_y
        if y >= 1125 and st.samus_x <= 140 and st.vertical_direction == 0:
            break
        if 960 <= y <= 1045 and st.samus_x < 104 and st.vertical_direction == 0:
            if st.samus_x > 72:
                hold(session, 8, "LEFT", "B", reason=f"{label}_spire_back")
            hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_spire_hop")
            stall = 0
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        gx = 40 if y < 932 else (152 if y < 1055 else 132)
        keys = moonwalk_steer(st, gx, tol=5, dash=True)
        if stall >= 8:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop_bot")
    if session.state.samus_y < 1120 or session.state.samus_x > 142:
        raise TimeoutError(f"{label}: descent did not reach r71 c6..7: ({session.state.samus_x},{session.state.samus_y})")

    # 2-PB strat (WR #2): when PB>=3 (reserving >=1 PB for Wasteland R118), lay PB #1 at (71,9) to blast
    # all three bomb blocks (71,9), (72,10), (72,12) at once (~110f faster than 3 normal bombs!).
    if session.state.power_bombs >= _HUNTER_PBS and (
        read_room_tile_type(env, 71, 9) != 0 or read_room_tile_type(env, 72, 12) != 0
    ):
        if not is_morph(session.state.pose):
            morph_pose_confirmed(session, label=f"{label}_pb1_m")
        if session.state.selected_item != 3:
            fast_select_weapon(session, 3, label=f"{label}_pb1_sel")
        for _ in range(45):
            st = session.state
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_pb1_drop")
            elif st.samus_x >= 134 and st.vertical_direction == 0:
                break
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_pb1_pos")
        pb0 = session.state.power_bombs
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_pb1_drop")
        if session.state.power_bombs == pb0:
            place_power_bomb(session, label=f"{label}_pb1_fb")
        for _ in range(150):
            st = session.state
            if read_room_tile_type(env, 72, 12) == 0 and st.samus_x >= 198 and st.samus_y >= 1148:
                break
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_pb1_redrop")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_pb1_push")
    else:
        if not is_morph(session.state.pose):
            morph_pose_confirmed(session, label=f"{label}_bm")
        if session.state.selected_item != 0:
            fast_select_weapon(session, 0, label=f"{label}_bbeam")
        for _ in range(30):
            if session.state.samus_y >= 1138 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 134 else "LEFT", reason=f"{label}_bland")

        # Tight 3-bomb chain (PB==2 budget: reserve 1 PB for R118 Wasteland).
        for _ in range(2):
            if read_room_tile_type(env, 71, 9) == 0:
                break
            for _ in range(45):
                st = session.state
                if st.samus_y < 1136:
                    hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b71_drop")
                elif st.samus_x >= 134:
                    break
                else:
                    hold(session, 1, "RIGHT", reason=f"{label}_b71_pos")
            hold(session, 1, "X", reason=f"{label}_b71_bomb")
            for k in range(65):
                if read_room_tile_type(env, 71, 9) == 0:
                    break
                if k < 6 and session.state.samus_x > 121:
                    hold(session, 1, "LEFT", reason=f"{label}_b71_dodge")
                elif k >= 48:
                    hold(session, 1, "RIGHT", reason=f"{label}_b71_push")
                else:
                    hold(session, 1, reason=f"{label}_b71_w")

        for _ in range(2):
            if session.state.samus_y >= 1156 or read_room_tile_type(env, 72, 10) == 0:
                break
            for _ in range(50):
                st = session.state
                if st.samus_y >= 1156 or read_room_tile_type(env, 72, 10) == 0:
                    break
                if st.samus_y < 1138:
                    hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b72a_rec")
                elif st.samus_x >= 166 and st.vertical_direction == 0:
                    break
                else:
                    hold(session, 1, "RIGHT", reason=f"{label}_b72a_p")
            if session.state.samus_y >= 1156 or read_room_tile_type(env, 72, 10) == 0:
                break
            hold(session, 1, "X", reason=f"{label}_b72a_b")
            for _ in range(65):
                if read_room_tile_type(env, 72, 10) == 0 or session.state.samus_y >= 1156:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_b72a_p2")

        for _ in range(2):
            if read_room_tile_type(env, 72, 12) == 0:
                break
            for _ in range(50):
                if session.state.samus_y >= 1156 and session.state.samus_x >= 183:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_b72b_p")
            hold(session, 1, "X", reason=f"{label}_b72b_b")
            for k in range(68):
                if read_room_tile_type(env, 72, 12) == 0:
                    break
                sel = ("SELECT",) if k >= 6 and session.state.selected_item != 3 and k % 2 == 0 else ()
                hold(session, 1, "RIGHT", *sel, reason=f"{label}_b72b_w")


def _hunter_tunnel(session, bomb_x: int) -> SuperMetroidState:
    label = "prkd_red_kihunter"
    env = session.env
    # Roll east and place the second PB as soon as the blast reaches both targets. It
    # opens both (71,35) and the yellow floor hatch (77,38) while Samus rolls into the shaft.
    pb_laid = read_room_tile_type(env, 77, 38) == 0
    for f in range(480):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER, g.ROOM_WASTELAND), label=label)
        if st.room_id == g.ROOM_WASTELAND or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, g.ROOM_WASTELAND, settle_frames=320, label=label)
        if not pb_laid:
            if st.selected_item != 3:
                hold(session, 1, "RIGHT", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_tun_sel")
            elif st.samus_x >= bomb_x and read_wram_u16(env, 0x0CEE) == 0:
                pb0 = st.power_bombs
                hold(session, 1, "RIGHT", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_tunnel_pb")
                if session.state.power_bombs == pb0 - 1:
                    pb_laid = True
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_roll_r72")
        else:
            keys = ("LEFT",) if st.samus_x > 644 else ("RIGHT",) if st.samus_x < 628 else ()
            hold(session, 1, *keys, reason=f"{label}_fall_hatch")
    raise TimeoutError(f"{label}: missed bottom hatch at ({session.state.samus_x},{session.state.samus_y})")


def _fast_bomb_through_left(
    session: ControllerSession,
    *,
    tile_row: int,
    tile_col: int,
    bomb_x: int,
    pass_x: int,
    label: str,
    timeout: int = 240,
) -> None:
    """Roll left morphed without stopping, drop bomb at ``bomb_x``, and push through until ``x <= pass_x``."""
    env = session.env
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_m")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_b")
    bomb_cd = 0
    for _ in range(timeout):
        st = check_alive_and_room(session, (g.ROOM_WASTELAND,), label=label)
        if st.samus_x <= pass_x:
            return
        if read_room_tile_type(env, tile_row, tile_col) == 0:
            hold(session, 1, "LEFT", reason=f"{label}_roll")
            bomb_cd = max(0, bomb_cd - 1)
            continue
        if st.samus_x > bomb_x + 4:
            hold(session, 1, "LEFT", reason=f"{label}_app")
            bomb_cd = max(0, bomb_cd - 1)
        elif bomb_cd <= 0:
            hold(session, 1, "LEFT", "X", reason=f"{label}_bomb")
            bomb_cd = 48
        else:
            hold(session, 1, "LEFT", reason=f"{label}_push")
            bomb_cd -= 1
    raise TimeoutError(f"{label}: failed bomb through ({tile_row},{tile_col}) at ({session.state.samus_x},{session.state.samus_y})")


def _wasteland_running_jump(env, job):
    """Pump west and fire through the lag frame before taking off for the PB ledge."""
    shot_x, jump_x, release_x = job
    trial = RecordingRolloutSession(env)
    hp = trial.state.health
    hold(trial, 6, reason="finish_unmorph")
    hold(trial, 3, "LEFT", "B", "X", reason="run")
    for frame in range(60):
        if trial.state.samus_x <= 729:
            break
        pump = ("L",) if frame % 3 == 1 else ()
        hold(trial, 1, "LEFT", "B", *pump, reason="pump")
    hold_until(trial, lambda st: st.samus_x <= shot_x, "LEFT", "B", timeout=12)
    hold_until(trial, lambda st: st.samus_x <= jump_x, "LEFT", "B", "X", timeout=9)
    hold_until(trial, lambda st: st.samus_x <= release_x, "A", timeout=24)
    hold_until(trial, lambda st: st.samus_x <= 477, timeout=35)
    hold(trial, 3, "LEFT", reason="land")
    for frame in range(21):
        st = trial.state
        if st.health != hp:
            return None
        if st.samus_x <= 434:
            if 430 <= st.samus_x and st.samus_y == 107 and st.vertical_direction == 0:
                return trial.actions
            return None
        pump = ("L",) if frame % 3 == 1 else ()
        hold(trial, 1, "LEFT", "B", *pump, reason="pump")


def play_prkd_wasteland(session: ControllerSession) -> SuperMetroidState:
    """Row 118 (0xB5D5 -> 0xB62B): midair-morph entry, fast bomb tunnel, arm-pumped west, 1-PB shaft, pre-selected Super exit."""
    label = "prkd_wasteland"
    require_room(session, g.ROOM_WASTELAND, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for floor r9..11 c22..25")
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for green door r38 c17")
    env = session.env
    if session.state.selected_item != 0:
        hold(session, 1, "Y", "LEFT", reason=f"{label}_cancel_beam")

    st = session.state
    entry_chords = (
        "-", "L", "R", "A", "U", "L+B", "L+A", "L+B+A",
        "L+X", "L+B+X", "L+A+X",
        "D/-/D", "L+D/L/L+D", "L+D+A/L+A/L+D+A",
    )
    entry_clean = BeamSpec(
        room=g.ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (1368, 114), (1334, 134), (1304, 152)),
        chords=entry_chords,
        goal_x=(1294, 1312),
        goal_y=(146, 158),
        goal_grounded=True,
        chunk=3,
        width=140,
        jobs=8,
        tube=95,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=160,
    )
    if st.health >= R118_WASTELAND_KZAN_HP + 7:
        from dataclasses import replace

        fire_entry = replace(
            entry_clean,
            chords=entry_chords + ("L+U", "L+B+U", "L+U+A", "L+B+U+A", "L+D"),
            width=180,
            no_damage=False,
            max_damage=7,
            energy_weight=2.0,
        )
        try:
            play_beam(session, fire_entry, label=f"{label}_entry")
        except TimeoutError:
            play_beam(session, entry_clean, label=f"{label}_entry_clean")
    else:
        play_beam(session, entry_clean, label=f"{label}_entry")

    _fast_bomb_through_left(session, tile_row=9, tile_col=80, bomb_x=1308, pass_x=1020, label=f"{label}_t80")
    _fast_bomb_through_left(session, tile_row=9, tile_col=61, bomb_x=1016, pass_x=954, label=f"{label}_t61")
    for _ in range(18):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", "B", "UP", reason=f"{label}_tstand")
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_tbeam")

    # Race direct running jump vs beam landing right over the PB shaft (x378..408).
    st_w = session.state
    west_spec = BeamSpec(
        room=g.ROOM_WASTELAND,
        guide=((st_w.samus_x, st_w.samus_y), (820, 128), (680, 132), (540, 120), (392, 122)),
        chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+B+X", "L+B+A+X")),
        goal_x=(378, 408),
        goal_y=(90, 144),
        goal_grounded=True,
        chunk=3,
        width=135,
        jobs=8,
        tube=85,
        speed_weight=12.0,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 20.0)),
        no_damage=True,
        max_frames=200,
    )
    jobs = [(x, jump, release) for x in (693, 699) for jump in (673, 667, 680) for release in (597, 592, 602)]
    runs = race_map(session, _wasteland_running_jump, jobs)
    best_rj = min(((len(a), i) for i, a in enumerate(runs) if a), default=None)
    if best_rj is not None:
        rj_actions = runs[best_rj[1]]
        win = best_line(
            session,
            {
                "west_jump": lambda s: [s.step(a, f"{label}_west") for a in rj_actions],
                "west_beam": lambda s: play_beam(s, west_spec, label=f"{label}_west"),
            },
            cost=lambda frames, st, _n: float(frames) + max(0, st.samus_x - 394) * 0.6,
            label=f"{label}_west_race",
        )
        print(f"[{label}] west winner {win.name} in {win.frames}f -> x{win.state.samus_x}", flush=True)
    else:
        try:
            play_beam(session, west_spec, label=f"{label}_west")
        except TimeoutError:
            from dataclasses import replace

            play_beam(session, replace(west_spec, goal_x=(382, 434)), label=f"{label}_west_fb")

    if read_room_tile_type(env, 9, 23) != 0 or read_room_tile_type(env, 9, 24) != 0:
        for k in range(20):
            st = session.state
            if is_morph(st.pose) and st.selected_item == 3:
                break
            btns: list[str] = []
            if not is_morph(st.pose) and k % 2 == 0:
                btns.append("DOWN")
            if st.selected_item != 3 and k % 2 == 1:
                btns.append("SELECT")
            hold(session, 1, *btns, reason=f"{label}_pb_prep")
        pb0 = session.state.power_bombs
        hold(session, 1, "X", reason=f"{label}_pb")
        if session.state.power_bombs != pb0 - 1:
            place_power_bomb(session, label=f"{label}_pb_fb")
        else:
            hold(session, 1, "Y", reason=f"{label}_pb_cancel")

        # Live damageless rollout: pick the closest zero-damage x to the shaft while the PB fuse ticks.
        snap = env.em.get_state()
        hp0 = session.state.health
        best_wait_x = None
        best_score: tuple[int, int] | None = None
        try:
            for tx in (384, 392, 400, 408, 416, 426, 438, 452):
                env.em.set_state(snap)
                env.data.update_ram()
                p = RolloutSession(env)
                for k in range(150):
                    st = p.state
                    if st.health <= 0:
                        break
                    if read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0:
                        ok = True
                        for _ in range(16):
                            st2 = p.state
                            if st2.health <= 0:
                                ok = False
                                break
                            if st2.samus_y >= 152:
                                break
                            k2 = ("LEFT",) if st2.samus_x > 388 else ("RIGHT",) if st2.samus_x < 380 else ()
                            hold(p, 1, *k2, reason="pb_verify")
                        if ok and p.state.health > 0:
                            dmg = max(0, hp0 - p.state.health)
                            score = (dmg, k + abs(st.samus_x - 384) // 2)
                            if best_score is None or score < best_score:
                                best_score = score
                                best_wait_x = tx
                        break
                    keys = ("LEFT",) if st.samus_x > tx + 2 else ("RIGHT",) if st.samus_x < tx - 2 else ()
                    hold(p, 1, *keys, reason="pb_probe")
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        wait_x = best_wait_x if best_wait_x is not None else 416
        for _ in range(160):
            st = check_alive_and_room(session, (g.ROOM_WASTELAND,), label=label)
            if read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0:
                break
            keys = ("LEFT",) if st.samus_x > wait_x + 2 else ("RIGHT",) if st.samus_x < wait_x - 2 else ()
            hold(session, 1, *keys, reason=f"{label}_pb_wait")

    def _run_shaft(sess: ControllerSession, switch_y: int, clear_y: int, e11_back_y: int) -> int | None:
        ducked = False
        for f in range(620):
            st = check_alive_and_room(sess, (g.ROOM_WASTELAND,), label=label)
            y = st.samus_y
            if y >= 616 and st.samus_x <= 368:
                return f
            if 150 <= y < 608 and not is_morph(st.pose):
                hold(sess, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_shaft_m")
                continue
            if 240 <= y <= 275 and read_room_tile_type(env, 17, 25) != 0:
                if not is_morph(st.pose):
                    morph_pose_confirmed(sess, label=f"{label}_r17_m")
                if abs(st.samus_x - 408) > 6:
                    hold(sess, 1, "RIGHT" if st.samus_x < 408 else "LEFT", reason=f"{label}_r17_p")
                else:
                    hold(sess, 1, *(("X",) if f % 38 == 0 else ()), reason=f"{label}_r17_b")
                continue
            if y < switch_y:
                gx = 384
            elif y < clear_y:
                gx = 408  # pre-align over open r17 c25 while falling with zero bounce
            elif y < 448 and not ducked:
                gx = 384
            elif y < 480:
                s11 = next((e for e in list_enemies(sess) if e.slot == 11), None)
                if not ducked and s11 is not None and s11.y >= y - 12:
                    ducked = True
                if ducked and s11 is not None and s11.y > e11_back_y:
                    gx = 414
                else:
                    gx = 384
            elif y < 608:
                gx = 384
                keys = ("LEFT",) if st.samus_x > gx + 2 else ("RIGHT",) if st.samus_x < gx - 2 else ()
                if y >= 570 and st.selected_item != 2 and (f % 2 == 0):
                    hold(sess, 1, *keys, "SELECT", reason=f"{label}_s9_sel")
                    continue
                hold(sess, 1, *keys, reason=f"{label}_shaft")
                continue
            else:
                gx = 336
                if is_morph(st.pose):
                    hold(sess, 1, "LEFT", "B", "UP", reason=f"{label}_dstand_early")
                else:
                    hold(sess, 1, "LEFT", "B", reason=f"{label}_dleft_early")
                continue
            keys = ("LEFT",) if st.samus_x > gx + 2 else ("RIGHT",) if st.samus_x < gx - 2 else ()
            hold(sess, 1, *keys, reason=f"{label}_shaft")
        return None

    hp_shaft0 = session.state.health
    fast_shaft_done = False
    if hp_shaft0 >= 45:
        from super_metroid.ram import read_wram_u16 as _ru16_wl

        st_s = session.state
        rm_w = _ru16_wl(env, 0x07A5)
        t17_25 = 0x10002 + 2 * (17 * rm_w + 25)
        shaft_chords = ("-", "L", "R", "U", "D", "L+B", "L+U", "L+B+U", "L+A", "A", "SE", "L+SE")
        # The record drops onto the upper Kzan's spikes and takes the hit (-50); the knockback carries
        # Samus past both crushers to the bottom (~150f vs a ~510f ride). Only from a healthy entry.
        healthy = hp_shaft0 >= R118_WASTELAND_KZAN_HP
        # Never roll back after a leg has played: the recorder keeps every frame stepped,
        # so a rollback would leave dead frames in the tape. A failed boost rides from where it is.
        committed = False
        if healthy:
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=g.ROOM_WASTELAND,
                        guide=((st_s.samus_x, st_s.samus_y), (384, 210), (408, 272), (384, 328)),
                        chords=shaft_chords, goal_x=(366, 396), goal_y=(318, 340),
                        chunk=3, width=160, jobs=8, tube=60, speed_weight=18.0, no_damage=True,
                        watch=_WATCH_IFRAMES + ((t17_25, 0x1000),),
                        reward=((t17_25, 0x1000, 0, 80.0),), max_frames=200,
                    ),
                    label=f"{label}_kzan_top",
                )
                committed = True
                st_k = session.state
                # Land on top of e9 (y=520..588) right after the -50 spike boost triggers e9's 112f timer,
                # then unmorph early (y < 604) and pre-select Super for free while waiting on e9.
                e9_land_spec = BeamSpec(
                    room=g.ROOM_WASTELAND,
                    guide=((st_k.samus_x, st_k.samus_y), (384, 460), (384, 560)),
                    chords=shaft_chords, goal_x=(362, 412), goal_y=(520, 588),
                    chunk=2, width=360, jobs=10, tube=46, speed_weight=18.0, energy_weight=0.4,
                    no_damage=False, max_damage=55, watch=_WATCH_IFRAMES, max_frames=120,
                )
                try:
                    play_beam(session, e9_land_spec, label=f"{label}_kzan_boost")
                    # Fastcore search over clean standing e9 stage + pre-selected Super + door exit!
                    hp_e9 = session.state.health
                    s_e9 = session.state.super_missiles
                    b9_y = 0x0F78 + 9 * 0x40 + 6
                    snap_e9 = env.em.get_state()
                    a_n, a_l, a_r, a_u = snes_action(), snes_action("LEFT"), snes_action("RIGHT"), snes_action("UP")
                    a_lb, a_lbl = snes_action("LEFT", "B"), snes_action("LEFT", "B", "L")
                    a_lbx, a_lby = snes_action("LEFT", "B", "X"), snes_action("LEFT", "B", "Y")
                    a_sel = snes_action("SELECT")
                    best_e9: tuple[int, int, int, int] | None = None
                    try:
                        for stage_x in (384, 388, 392, 396):
                            for drop_y9 in (606, 610, 616):
                                for fire_y in (614, 622, 630):
                                    env.em.set_state(snap_e9)
                                    env.data.update_ram()
                                    p = RolloutSession(env)
                                    fired = did_y = False
                                    lim = best_e9[0] if best_e9 is not None else 210
                                    for f_e in range(lim):
                                        st_e = p.state
                                        if st_e.health < hp_e9:
                                            break
                                        if st_e.game_state != 8 or st_e.room_id == g.ROOM_METAL_PIRATES:
                                            best_e9 = (f_e, stage_x, drop_y9, fire_y)
                                            break
                                        y9 = read_wram_u16(env, b9_y)
                                        if st_e.samus_y < 595:
                                            if st_e.samus_y < 555:
                                                a = a_l if st_e.samus_x > 384 else (a_r if st_e.samus_x < 382 else a_n)
                                            elif is_morph(st_e.pose) or st_e.pose in (39, 40, 61, 62):
                                                a = a_u if f_e % 2 == 0 else a_n
                                            elif st_e.selected_item != 2:
                                                a = a_sel if f_e % 2 == 0 else a_n
                                            elif y9 < drop_y9:
                                                a = a_l if st_e.samus_x > stage_x + 2 else (a_r if st_e.samus_x < stage_x - 2 else (a_l if not st_e.facing_left else a_n))
                                            else:
                                                a = a_lb
                                        else:
                                            if not fired and st_e.super_missiles == s_e9:
                                                a = a_lbx if (st_e.samus_y >= fire_y and st_e.facing_left and f_e % 2 == 0) else a_lb
                                            else:
                                                fired = True
                                                if not did_y and st_e.selected_item != 0:
                                                    did_y = True
                                                    a = a_lby
                                                else:
                                                    a = a_lbl if (st_e.vertical_direction == 0 and f_e % 2 == 0) else a_lb
                                        p.step(a, "e9_probe")
                    finally:
                        env.em.set_state(snap_e9)
                        env.data.update_ram()
                    if best_e9 is not None:
                        ef, stage_x, drop_y9, fire_y = best_e9
                        print(f"[{label}] standing e9->door in {ef}f (sx={stage_x}, y9={drop_y9}, fy={fire_y}, E={hp_e9})", flush=True)
                        fired = did_y = False
                        for f_e in range(ef + 16):
                            st_e = check_alive_and_room(session, (g.ROOM_WASTELAND, g.ROOM_METAL_PIRATES), label=label)
                            if st_e.game_state != 8 or st_e.room_id == g.ROOM_METAL_PIRATES or st_e.door_transition:
                                return wait_ordinary_room(session, g.ROOM_METAL_PIRATES, settle_frames=320, label=label)
                            y9 = read_wram_u16(env, b9_y)
                            if st_e.samus_y < 595:
                                if st_e.samus_y < 555:
                                    a = a_l if st_e.samus_x > 384 else (a_r if st_e.samus_x < 382 else a_n)
                                elif is_morph(st_e.pose) or st_e.pose in (39, 40, 61, 62):
                                    a = a_u if f_e % 2 == 0 else a_n
                                elif st_e.selected_item != 2:
                                    a = a_sel if f_e % 2 == 0 else a_n
                                elif y9 < drop_y9:
                                    a = a_l if st_e.samus_x > stage_x + 2 else (a_r if st_e.samus_x < stage_x - 2 else (a_l if not st_e.facing_left else a_n))
                                else:
                                    a = a_lb
                            else:
                                if not fired and st_e.super_missiles == s_e9:
                                    a = a_lbx if (st_e.samus_y >= fire_y and st_e.facing_left and f_e % 2 == 0) else a_lb
                                else:
                                    fired = True
                                    if not did_y and st_e.selected_item != 0:
                                        did_y = True
                                        a = a_lby
                                    else:
                                        a = a_lbl if (st_e.vertical_direction == 0 and f_e % 2 == 0) else a_lb
                            session.step(a, f"{label}_e9_door")
                except TimeoutError:
                    from dataclasses import replace

                    boost_spec = BeamSpec(
                        room=g.ROOM_WASTELAND,
                        guide=((st_k.samus_x, st_k.samus_y), (384, 460), (384, 598), (350, 620)),
                        chords=shaft_chords, goal_x=(312, 370), goal_y=(612, 658),
                        chunk=3, width=360, jobs=10, tube=95, speed_weight=18.0, energy_weight=0.4,
                        no_damage=False, max_damage=55, watch=_WATCH_IFRAMES, max_frames=300,
                    )
                    play_beam(session, boost_spec, label=f"{label}_kzan_boost_fb")
                fast_shaft_done = session.state.samus_y >= 604 and session.state.health >= 20
            except TimeoutError:
                fast_shaft_done = False
        if not fast_shaft_done and not committed:
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=g.ROOM_WASTELAND,
                        guide=(
                            (st_s.samus_x, st_s.samus_y), (384, 210), (408, 272),
                            (384, 340), (384, 460), (384, 598), (350, 620),
                        ),
                        chords=shaft_chords,
                        goal_x=(312, 392),
                        goal_y=(606, 658),
                        chunk=3,
                        width=360 if healthy else 160,
                        jobs=10 if healthy else 8,
                        tube=95 if healthy else 75,
                        speed_weight=18.0,
                        energy_weight=0.4,
                        no_damage=False,
                        max_damage=55 if healthy else min(35, hp_shaft0 - 20),
                        watch=_WATCH_IFRAMES + ((t17_25, 0x1000),),
                        reward=((t17_25, 0x1000, 0, 80.0),),
                        max_frames=360 if healthy else 220,
                    ),
                    label=f"{label}_fast_shaft",
                )
                committed = True
                fast_shaft_done = session.state.samus_y >= 604 and session.state.health >= 20
            except TimeoutError:
                fast_shaft_done = False

    if not fast_shaft_done:
        snap_ride = env.em.get_state()  # the shaft start unless a boost leg already played
        hp_ride0 = session.state.health
        best_shaft: tuple[int, tuple[int, int, int]] | None = None
        try:
            for cfg in ((200, 268, 452), (198, 268, 452), (200, 275, 452), (175, 275, 452), (204, 268, 452)):
                env.em.set_state(snap_ride)
                env.data.update_ram()
                p = RolloutSession(env)
                try:
                    rf = _run_shaft(p, *cfg)
                except Exception:
                    rf = None
                if rf is not None and p.state.health >= hp_ride0:
                    if best_shaft is None or rf < best_shaft[0]:
                        best_shaft = (rf, cfg)
        finally:
            env.em.set_state(snap_ride)
            env.data.update_ram()
        chosen_shaft = best_shaft[1] if best_shaft is not None else (200, 268, 452)
        _run_shaft(session, *chosen_shaft)
    if session.state.samus_y < 600:
        raise TimeoutError(f"{label}: shaft descent did not reach r38..41: ({session.state.samus_x},{session.state.samus_y})")

    for f in range(24):
        st = session.state
        if not is_morph(st.pose) and st.pose not in (39, 40, 61, 62):
            break
        hold(session, 1, *(("LEFT", "B") if st.samus_x > 312 else ()), *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_dstand")
    if read_room_tile_type(env, 38, 17) != 0:
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s0 = session.state.super_missiles
        for f in range(45):
            st = session.state
            if st.super_missiles < s0 and read_room_tile_type(env, 38, 17) == 0:
                break
            if st.super_missiles < s0:
                hold(session, 1, "LEFT", "B", reason=f"{label}_dsuper_wait")
                continue
            move = ("LEFT", "B") if st.samus_x > 308 else (("LEFT",) if not st.facing_left else ())
            if st.facing_left and st.samus_y >= 612:
                hold(session, 1, *move, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_dsuper")
            else:
                hold(session, 1, *move, reason=f"{label}_dland")
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_dbeam")
    for f in range(80):
        st = check_alive_and_room(session, (g.ROOM_WASTELAND, g.ROOM_METAL_PIRATES), label=label)
        if st.room_id == g.ROOM_METAL_PIRATES or st.game_state != 8 or st.door_transition:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 and st.vertical_direction == 0 else ()), reason=f"{label}_drun")
    return beam_door_exit(
        session, g.ROOM_METAL_PIRATES, "LEFT", label=label,
        shoot_y=(608, 668), keep_y=646, allowed_rooms=(g.ROOM_WASTELAND, g.ROOM_METAL_PIRATES),
    )


def _plowerhouse_bottom_sprint(
    session: ControllerSession,
    *,
    stop_x: int = 0,
    dash_drop: bool = True,
    hop_s: int = 0,
    hop_l: int = 0,
    target_x: int = 185,
    max_f: int = 175,
) -> tuple[int, int] | None:
    """Drop cleanly into Gap 1 (optionally with an early mini-hop) and arm-pump sprint along the bottom floor."""
    for f in range(max_f):
        st = session.state
        if st.health <= 0:
            return None
        if st.samus_y >= 218 and st.samus_x <= target_x:
            return (f, st.health)
        if hop_l > 0 and hop_s <= f < hop_s + hop_l:
            hold(session, 1, "LEFT", "B", "A", reason="prkd_plowerhouse_drop_hop")
        elif st.samus_y < 178 and stop_x > 0 and st.samus_x <= stop_x:
            hold(session, 1, reason="prkd_plowerhouse_drop_gap1")
        elif st.vertical_direction == 0 and f % 2 == 0 and (dash_drop or st.samus_y >= 218):
            hold(session, 1, "LEFT", "B", "L", reason="prkd_plowerhouse_sprint_pump")
        elif dash_drop or st.samus_y >= 178:
            hold(session, 1, "LEFT", "B", reason="prkd_plowerhouse_sprint")
        else:
            hold(session, 1, "LEFT", reason="prkd_plowerhouse_walk_drop")
    return None


def _plowerhouse_direct_run(
    session: ControllerSession,
    *,
    hop_s: int,
    hop_l: int,
    jump_x: int,
    j_len: int,
    brake_f: int = 0,
    max_f: int = 215,
) -> tuple[int, int] | None:
    """Drop into Gap 1, arm-pump sprint along the bottom floor, jump out Gap 4 and shoot straight into the door."""
    jumped = False
    j_rem = 0
    for f in range(max_f):
        st = session.state
        if st.health <= 0:
            return None
        if st.room_id == g.ROOM_LN_FARMING or st.game_state != 8 or st.door_transition:
            return (f, st.health)
        if brake_f > 0 and f < brake_f:
            hold(session, 1, "RIGHT", *(("X",) if f == 0 else ()), reason="prkd_plowerhouse_brake")
            continue
        btns = ["LEFT", "B"]
        if hop_l > 0 and hop_s <= f < hop_s + hop_l:
            btns.append("A")
        elif not jumped and st.samus_y >= 218 and st.samus_x <= jump_x:
            jumped = True
            j_rem = j_len
        if j_rem > 0:
            btns.append("A")
            j_rem -= 1
        elif st.vertical_direction == 0 and f % 2 == 0:
            btns.append("L")
        if st.samus_x < 210 and st.samus_y < 185 and f % 3 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason="prkd_plowerhouse_direct")
    return None


def play_prkd_plowerhouse(session: ControllerSession) -> SuperMetroidState:
    """Row 120 (0xB482 -> 0xB37A): bottom acid Speed-Booster sprint + gap c5..7 Hi-Jump exit (low-HP top fallback)."""
    label = "prkd_plowerhouse"
    require_room(session, g.ROOM_PLOWERHOUSE, label)
    st0 = session.state
    env = session.env

    # Fast bottom Speed-Booster route when Samus has comfortable HP (~64 HP cost; ~355-365f vs 543f top).
    if st0.health >= 90:
        snap = env.em.get_state()
        best_direct: tuple[tuple[float, int], tuple[int, int, int, int, int]] | None = None
        brake_opts = (0, 2, 4, 6, 10) if st0.vertical_direction != 0 else (0, 2)
        try:
            for brake_f in brake_opts:
                for hop_s, hop_l in ((0, 0), (6, 2), (8, 3), (10, 2), (12, 1), (14, 1), (16, 2), (18, 2)):
                    for jump_x in (156, 148, 140, 132):
                        for j_len in (12, 14, 16):
                            env.em.set_state(snap)
                            env.data.update_ram()
                            p = RolloutSession(env)
                            res = _plowerhouse_direct_run(
                                p, hop_s=hop_s, hop_l=hop_l, jump_x=jump_x, j_len=j_len, brake_f=brake_f,
                            )
                            if res is not None:
                                f_arr, hp_arr = res
                                key = (f_arr - max(0, hp_arr - 45) * 0.1, -hp_arr)
                                if best_direct is None or key < best_direct[0]:
                                    best_direct = (key, (hop_s, hop_l, jump_x, j_len, brake_f))
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_direct is not None:
            hop_s, hop_l, jump_x, j_len, brake_f = best_direct[1]
            res = _plowerhouse_direct_run(
                session, hop_s=hop_s, hop_l=hop_l, jump_x=jump_x, j_len=j_len, brake_f=brake_f, max_f=225,
            )
            if res is not None:
                return wait_ordinary_room(session, g.ROOM_LN_FARMING, settle_frames=320, label=label)
            env.em.set_state(snap)
            env.data.update_ram()

        best_key: tuple[float, int] | None = None
        best_cfg: tuple[int, bool, int, int] | None = None
        candidates = (
            (0, True, 12, 1),
            (0, True, 10, 2),
            (0, True, 14, 1),
            (0, True, 0, 0),
            (674, True, 0, 0),
            (664, True, 0, 0),
        )
        try:
            for stop_x, dash_drop, hop_s, hop_l in candidates:
                env.em.set_state(snap)
                env.data.update_ram()
                p = RolloutSession(env)
                res = _plowerhouse_bottom_sprint(p, stop_x=stop_x, dash_drop=dash_drop, hop_s=hop_s, hop_l=hop_l)
                if res is not None:
                    f_arr, hp_arr = res
                    key = (f_arr - max(0, hp_arr - 45) * 0.15, -hp_arr)
                    if best_key is None or key < best_key:
                        best_key = key
                        best_cfg = (stop_x, dash_drop, hop_s, hop_l)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_cfg is not None:
            _plowerhouse_bottom_sprint(
                session, stop_x=best_cfg[0], dash_drop=best_cfg[1], hop_s=best_cfg[2], hop_l=best_cfg[3],
            )
            st1 = session.state
            door_spec = BeamSpec(
                room=g.ROOM_PLOWERHOUSE,
                guide=((st1.samus_x, st1.samus_y), (124, 224), (102, 160), (68, 134), (23, 134)),
                chords=("L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+A", "L+X", "L", "A", "A+X", "L+B/L+B+l"),
                goal="door",
                goal_x=(12, 40),
                goal_y=(84, 160),
                chunk=2,
                width=120,
                jobs=8,
                tube=95,
                speed_weight=16.0,
                energy_weight=0.5,
                max_damage=max(15, min(35, st1.health - 10)),
                max_frames=85,
                watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
                extra_frames=8,
            )
            try:
                return play_door_leg(session, (door_spec,), g.ROOM_LN_FARMING, label=f"{label}_fast", keep=3)
            except TimeoutError:
                from dataclasses import replace as _dc_replace

                door_fb = _dc_replace(door_spec, chunk=3, width=160, max_frames=140, max_damage=max(20, st1.health - 5))
                return play_door_leg(session, (door_fb,), g.ROOM_LN_FARMING, label=f"{label}_fast_fb", keep=3)

    # Fallback: low-damage crossing over the upper platforms.
    st = session.state
    spec = BeamSpec(
        room=g.ROOM_PLOWERHOUSE,
        guide=((st.samus_x, st.samus_y), (666, 107), (575, 144), (485, 111),
               (390, 141), (295, 112), (210, 140), (108, 114), (44, 136), (23, 139)),
        chords=with_pumps(("-", "L", "R", "A", "X", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X")),
        goal="door",
        goal_x=(12, 40),
        goal_y=(84, 156),
        width=180,
        chunk=4,
        jobs=16,
        tube=68,
        energy_weight=8.0,
        max_frames=440,
        max_damage=60,
        watch=_WATCH_IFRAMES,
    )
    return play_door_leg(session, (spec,), g.ROOM_LN_FARMING, label=label, keep=3)


def play_prkd_farming_to_ridley(session: ControllerSession) -> SuperMetroidState:
    """Row 121 (0xB37A -> 0xB32E): damageless pillar crossing + 1-Super Gadora eye kill + mini-hop Ridley door exit."""
    label = "prkd_farming_to_ridley"
    require_room(session, g.ROOM_LN_FARMING, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for Ridley green eye door")
    if session.state.selected_item != 0:
        ensure_beam_ready(session, label=label)
    st = session.state
    env = session.env
    west_spec = BeamSpec(
        room=g.ROOM_LN_FARMING,
        guide=((st.samus_x, st.samus_y), (640, 118), (554, 118), (455, 118),
               (360, 118), (260, 122), (160, 126), (104, 128), (44, 134)),
        chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal_x=(34, 60),
        goal_y=(96, 162),
        chunk=3,
        width=160,
        jobs=8,
        tube=82,
        speed_weight=16.0,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 20.0)),
        no_damage=True,
        max_frames=380,
    )
    snap = env.em.get_state()
    try:
        play_beam(session, west_spec, label=f"{label}_west")
    except TimeoutError:
        env.em.set_state(snap)
        env.data.update_ram()
        from dataclasses import replace

        try:
            play_beam(session, replace(west_spec, chunk=4, tube=95, max_frames=460), label=f"{label}_west_fb")
        except TimeoutError:
            env.em.set_state(snap)
            env.data.update_ram()
            play_beam(
                session,
                replace(west_spec, chunk=4, tube=95, max_frames=460, no_damage=False, max_damage=max(0, st.health - 60), energy_weight=15.0),
                label=f"{label}_west_dmg",
            )
    for f in range(55):
        st = session.state
        if 36 <= st.samus_x <= 50 and st.vertical_direction == 0 and st.samus_y <= 156:
            break
        steer = moonwalk_steer(st, 42, tol=5, dash=False)
        sel = ("SELECT",) if st.selected_item != 2 and f % 2 == 0 else ()
        hold(session, 1, *steer, *sel, reason=f"{label}_epos")
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_eface")
    if g._plm_instr(env, g._PLM_GADORA_EYE) is not None:
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
        for _ in range(420):
            if g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                break
            check_alive_and_room(session, (g.ROOM_LN_FARMING, g.ROOM_RIDLEY), label=label)
            body_ip = g._plm_instr(env, g._PLM_GADORA_BODY)
            if body_ip in g._GADORA_OPEN_INSTRS and read_room_tile_type(env, 7, 1) == 0xC:
                snap = env.em.get_state()
                best_jf = None
                try:
                    for jf in (0, 2, 3, 4, 5, 6):
                        env.em.set_state(snap)
                        p = RolloutSession(env)
                        s0 = p.state.super_missiles
                        for k in range(14):
                            if p.state.super_missiles < s0:
                                break
                            hold(p, 1, *(("A",) if k < jf else ()), *(("X",) if k >= max(0, jf - 1) else ()), reason="probe_eye")
                        for _ in range(25):
                            if g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                                best_jf = jf
                                break
                            hold(p, 1, reason="probe_hit")
                        if best_jf is not None:
                            break
                finally:
                    env.em.set_state(snap)
                if best_jf is not None:
                    s0 = session.state.super_missiles
                    for k in range(14):
                        if session.state.super_missiles < s0 or g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                            break
                        hold(session, 1, *(("A",) if k < best_jf else ()), *(("X",) if k >= max(0, best_jf - 1) else ()), reason=f"{label}_eye")
                    for _ in range(30):
                        if g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                            break
                        hold(session, 1, reason=f"{label}_eye_confirm")
                    break
            hold(session, 1, reason=f"{label}_ewait")
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
    # Wait for Gadora death animation while facing left at x~37, then live-race a tight mini-hop into the blue door.
    for _ in range(160):
        body_ip = g._plm_instr(env, g._PLM_GADORA_BODY)
        if body_ip is None or body_ip == 0xC4E9:
            break
        hold(session, 1, "LEFT", reason=f"{label}_eye_die")
    print(f"[{label}] door phase wait 3f for Ridley RNG alignment", flush=True)
    hold(session, 3, "LEFT", reason=f"{label}_door_phase_wait")
    snap_door = env.em.get_state()
    best_door: tuple[int, int, int] | None = None
    try:
        for delay in (0, 1, 2):
            for j_len in (5, 6, 7, 8):
                env.em.set_state(snap_door)
                env.data.update_ram()
                p = RolloutSession(env)
                for f in range(45):
                    st = p.state
                    if st.room_id == g.ROOM_RIDLEY or st.game_state != 8 or st.door_transition:
                        if best_door is None or f < best_door[0]:
                            best_door = (f, delay, j_len)
                        break
                    btns = ["LEFT", "B"]
                    if delay <= f < delay + j_len:
                        btns.append("A")
                    if f >= delay and (f - delay) % 3 == 0:
                        btns.append("X")
                    hold(p, 1, *btns, reason="probe_door")
    finally:
        env.em.set_state(snap_door)
        env.data.update_ram()
    if best_door is not None:
        _, delay, j_len = best_door
        for f in range(55):
            st = check_alive_and_room(session, (g.ROOM_LN_FARMING, g.ROOM_RIDLEY), label=label)
            if st.room_id == g.ROOM_RIDLEY or st.game_state != 8 or st.door_transition:
                return wait_ordinary_room(session, g.ROOM_RIDLEY, settle_frames=320, label=label)
            btns = ["LEFT", "B"]
            if delay <= f < delay + j_len:
                btns.append("A")
            if f >= delay and (f - delay) % 3 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_fast_door")
    return beam_door_exit(
        session, g.ROOM_RIDLEY, "LEFT", label=label,
        shoot_y=(96, 152), hop=True, allowed_rooms=(g.ROOM_LN_FARMING, g.ROOM_RIDLEY),
    )


__all__ = [
    "play_prkd_amphitheatre",
    "play_prkd_farming_to_ridley",
    "play_prkd_plowerhouse",
    "play_prkd_red_kihunter",
    "play_prkd_wasteland",
    "play_prkd_worst_room",
]
