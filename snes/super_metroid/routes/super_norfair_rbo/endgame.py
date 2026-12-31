"""Super Norfair v1.1 HELL Mode RBO Act 8 Escape -> Gunship -> Credits & unified Acts 6-8 exports.

Handles the suitless HELL Zebes Escape (Tourian Escape 1-4 at 20.0 E/s, Crateria
Climb/Parlor/Landing Site at 1.3 E/s) exploiting Super Norfair v1.1's 0-energy
shinesparks and skipping Bomb Torizo Varia (0x9804) for fastest Clean time.

Final row contract (verified with runner.py):
- play_sn_escape_ship_credits boards the Gunship (pose == 0x9B) and steps idle
  until session.state.phase is GameplayPhase.ENDING_OR_CREDITS (gs in (38, 39)).
- runner.py build then runs play_credits_tail(env) and verifies credits_complete(env).
"""

from __future__ import annotations

from super_metroid.combat.escape import (
    ACTIVE_ESCAPE_TIMER_STATES,
    ADDR_ANIMATION_FRAME,
    ADDR_ANIMATION_TIMER,
    CLIMB_SPARK_COLUMN,
    CLIMB_SPARK_STORE_X,
    PARLOR_GUIDE,
    ROOM_ESCAPE_1,
    ROOM_ESCAPE_2,
    ROOM_ESCAPE_3,
    ROOM_ESCAPE_4,
    SPARK_TRAVEL_POSES,
    SPEED_BOOSTER_ITEM,
    _climb_buttons,
    _play_exit,
    play_escape_parlor,
    play_ship_launch,
    play_ship_launch_searched,
    play_tourian_escape_four,
    play_tourian_escape_four_tas,
    play_tourian_escape_one,
    play_tourian_escape_one_tas,
    play_tourian_escape_three,
    play_tourian_escape_three_tas,
    play_tourian_escape_two,
    play_tourian_escape_two_tas,
)
from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.rooms.room_ids import ROOM_CLIMB, ROOM_LANDING_SITE, ROOM_PARLOR
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_door_leg, with_pumps
from super_metroid.routes.super_norfair_rbo.kraid_tourian import (
    play_sn_baby_kraid_return,
    play_sn_baby_kraid_to_eye,
    play_sn_bat_to_below_spazer,
    play_sn_below_spazer_return,
    play_sn_below_spazer_to_west,
    play_sn_big_boy_freeze_skip,
    play_sn_caterpillar_to_hellway,
    play_sn_caterpillar_to_red_elevator,
    play_sn_crateria_kihunter_to_tube,
    play_sn_crateria_tube_to_landing,
    play_sn_dust_torizo,
    play_sn_dust_torizo_etank,
    play_sn_east_tunnel_return,
    play_sn_east_tunnel_to_warehouse,
    play_sn_eye_door_to_rinka,
    play_sn_eye_to_baby_kraid,
    play_sn_eye_to_kraid,
    play_sn_glass_return,
    play_sn_glass_to_east,
    play_sn_green_pirates_to_statues,
    play_sn_hellway_to_caterpillar,
    play_sn_hellway_to_red_tower,
    play_sn_hopper_room,
    play_sn_kihunter_to_baby_kraid,
    play_sn_kihunter_to_red_elevator,
    play_sn_kihunter_to_zeela,
    play_sn_kraid_boss4_left_exit,
    play_sn_landing_gunship_to_parlor,
    play_sn_metroid_room_1,
    play_sn_metroid_room_2,
    play_sn_metroid_room_3,
    play_sn_metroid_room_4,
    play_sn_mother_brain,
    play_sn_parlor_to_terminator,
    play_sn_red_elevator_to_caterpillar,
    play_sn_red_elevator_to_crateria,
    play_sn_red_tower_to_bat,
    play_sn_red_tower_to_hellway,
    play_sn_rinka_shaft_to_mb,
    play_sn_seaweed_direct_to_eye,
    play_sn_seaweed_from_recharge_to_eye,
    play_sn_seaweed_to_recharge,
    play_sn_skree_return_to_red_tower,
    play_sn_statues_hallway_to_statues,
    play_sn_statues_to_tourian,
    play_sn_terminator_to_green_pirates,
    play_sn_tourian_first_room,
    play_sn_tourian_recharge,
    play_sn_warehouse_to_east_tunnel,
    play_sn_warehouse_to_zeela,
    play_sn_west_tunnel_return,
    play_sn_west_tunnel_to_glass,
    play_sn_zeela_to_kihunter,
    play_sn_zeela_to_warehouse,
)
from super_metroid.routes.super_norfair_rbo.wrecked_ship import (
    play_sn_east_ocean_to_electric_death,
    play_sn_electric_death_to_spiky,
    play_sn_moat_to_kihunter,
    play_sn_phantoon_fight,
    play_sn_spiky_death_to_sponge,
    play_sn_sponge_bath_to_ws_main,
    play_sn_west_ocean_to_moat,
    play_sn_ws_basement_to_main,
    play_sn_ws_basement_to_phantoon,
    play_sn_ws_entrance_to_west_ocean,
    play_sn_ws_main_to_basement,
    play_sn_ws_main_to_entrance,
)


def play_sn_escape_1(session: ControllerSession) -> SuperMetroidState:
    """Tourian Escape Room 1 (0xDE4D -> 0xDE7A): fast reactive escape under 20 E/s HELL heat."""
    play_tourian_escape_one(session)
    return session.state


def play_sn_escape_2(session: ControllerSession) -> SuperMetroidState:
    """Tourian Escape Room 2 (0xDE7A -> 0xDEA7): fast reactive drop under 20 E/s HELL heat."""
    play_tourian_escape_two(session)
    return session.state


def play_sn_escape_3(session: ControllerSession) -> SuperMetroidState:
    """Tourian Escape Room 3 (0xDEA7 -> 0xDEDE): 0-energy Speed-Booster vertical shinespark up right shaft (~643f vs 1,232f!)."""
    from super_metroid.routes.controller_common import hold

    label = "sn_escape_3"
    st = session.state
    if st.room_id != ROOM_ESCAPE_3 or st.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"{label}: requires Escape 3 (0xDEA7) with escape timer running: {st}")

    # Super Norfair shinesparks cost 0 energy: blue-dash along bottom corridor, store at x>=1416,
    # vertical shinespark straight up the right speed-block shaft to the top exit (~643f, +145 HP saved!).
    phase = "run"
    for f in range(850):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died in Escape 3: {st}")
        if st.room_id == ROOM_ESCAPE_4 and st.game_state == 8 and not st.door_transition:
            return st
        if st.game_state != 8 or st.door_transition:
            hold(session, 1, reason=f"{label}_dt")
            continue
        grounded = st.vertical_direction == 0
        sparking = st.pose in SPARK_TRAVEL_POSES
        if phase == "run" and st.samus_x >= 1416 and st.samus_y > 350:
            if st.speed_counter >= 4 and grounded:
                phase = "store"
            elif st.samus_x > 1475:
                break
        if phase == "store" and st.pose in (39, 40) and st.velocity_x == 0:
            if not st.shinespark_timer:
                break
            phase = "spark"
        if phase == "spark" and sparking:
            phase = "flight"
        if phase == "flight" and not sparking:
            phase = "drift"
        if phase == "run":
            btns = ("RIGHT", "B", "L") if (f % 2 == 0 and st.samus_x < 1380) else ("RIGHT", "B")
        elif phase == "store":
            btns = ("DOWN",)
        elif phase == "spark":
            btns = ("A",)
        elif phase == "flight":
            btns = ()
        else:
            btns = ("RIGHT", "B", "X") if f % 2 == 0 else ("RIGHT", "B")
        hold(session, 1, *btns, reason=f"{label}_{phase}")

    play_tourian_escape_three(session)
    return session.state


def play_sn_escape_4(session: ControllerSession) -> SuperMetroidState:
    """Tourian Escape Room 4 (0xDEDE -> 0x96BA): fast HELL-safe 4-leg beam climb under 20 E/s heat."""
    from super_metroid.routes.controller_common import hold
    from super_metroid.routes.skills.beam import play_climb

    label = "sn_escape_4"
    st = session.state
    if st.room_id != ROOM_ESCAPE_4 or st.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"{label}: requires Escape 4 (0xDEDE) with escape timer running: {st}")
    # Escape 3 shinespark arrives at E~630+, so only manual-transfer reserve if E < 520 (~400f saved!).
    if st.health < 520 and st.reserve_health >= 50:
        from super_metroid.routes.super_norfair_rbo.wrecked_ship import _sn_manual_reserve_refill

        _sn_manual_reserve_refill(session, label)

    climb_chords = (
        "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "B+A", "D",
    )
    door_chords = (
        "-", "L", "R", "A", "R+A", "R+B", "R+B+A", "X", "R+X", "R+B+X", "R+B+l", "R+B+r",
    )

    def _leg(guide, gx, gy, *, width=220, max_frames=420, max_damage=240, tube=110.0, goal_grounded=False) -> BeamSpec:
        return BeamSpec(
            room=ROOM_ESCAPE_4,
            guide=guide,
            chords=climb_chords,
            goal="region",
            goal_x=gx,
            goal_y=gy,
            goal_grounded=goal_grounded,
            chunk=3,
            width=width,
            per_cell=30,
            tube=tube,
            speed_weight=10.0,
            energy_weight=3.0,
            max_frames=max_frames,
            max_damage=max_damage,
            smooth=False,
        )

    # 1. Fast climb up left shaft to upper corridor (y~143).
    st = session.state
    left = _leg(
        ((st.samus_x, st.samus_y), (117, 960), (161, 860), (170, 760), (155, 620), (170, 480),
         (165, 340), (175, 220), (195, 143), (255, 143)),
        (225, 320), (100, 158), width=160, max_frames=440, max_damage=240, tube=96.0, goal_grounded=True,
    )
    play_climb(session, (left,), label=f"{label}_left")

    # 2. Sprint right along upper ledge to x>=590, drop to y~235 ledge, sprint left to x=222 shaft, fall to bottom.
    for _ in range(220):
        st = session.state
        if st.samus_x >= 590 and st.samus_y >= 230 and st.vertical_direction == 0:
            break
        hold(session, 1, *(("RIGHT", "B") if st.samus_x < 617 else ()), reason=f"{label}_top_r")
    for _ in range(200):
        st = session.state
        if st.samus_y >= 420:
            break
        if st.samus_x > 250:
            hold(session, 1, "LEFT", "B", reason=f"{label}_mid_l")
        elif st.samus_x > 224:
            hold(session, 1, "LEFT", reason=f"{label}_align_l")
        elif st.samus_x < 218:
            hold(session, 1, "RIGHT", reason=f"{label}_align_r")
        else:
            hold(session, 1, reason=f"{label}_drop_in")
    for _ in range(200):
        st = session.state
        if st.samus_y >= 1335 and st.vertical_direction == 0:
            break
        hold(
            session, 1,
            *(("LEFT",) if st.samus_x > 224 else ("RIGHT",) if st.samus_x < 218 else ()),
            reason=f"{label}_fall",
        )

    # 3. Fast climb up right shaft -> mid jog -> shoot door into Climb (0x96BA)!
    st = session.state
    r1 = _leg(
        ((st.samus_x, st.samus_y), (330, 1370), (370, 1300), (420, 1180), (425, 1080),
         (420, 950), (430, 830), (425, 720), (430, 620), (420, 560)),
        (380, 470), (520, 640), width=180, max_frames=400, max_damage=240, tube=130.0,
    )
    play_climb(session, (r1,), label=f"{label}_r1")
    st = session.state
    r2 = _leg(
        ((st.samus_x, st.samus_y), (420, 520), (390, 525), (360, 475), (320, 470),
         (305, 430), (312, 400), (330, 372)),
        (300, 385), (340, 405), width=180, max_frames=320, max_damage=200, tube=130.0,
    )
    play_climb(session, (r2,), label=f"{label}_r2")
    st = session.state
    r3 = BeamSpec(
        room=ROOM_ESCAPE_4,
        chords=door_chords,
        chunk=3,
        width=160,
        per_cell=26,
        tube=130.0,
        max_frames=240,
        max_damage=160,
        energy_weight=3.0,
        guide=((st.samus_x, st.samus_y), (420, 390), (560, 395), (700, 395), (800, 395)),
        goal="door",
        goal_x=(700, 790),
        goal_y=(340, 420),
        smooth=False,
    )
    return play_door_leg(session, (r3,), ROOM_CLIMB, label=f"{label}_door", settle_frames=320)


def play_sn_escape_climb(session: ControllerSession) -> SuperMetroidState:
    """Escape Climb (0x96BA -> 0x92FD): 0-energy vertical shinespark (works at ANY HP > 0!).

    In Super Norfair v1.1 shinesparks cost 0 energy, so unlike vanilla we never
    gate the Climb vertical spark on energy >= 250. Falls back seamlessly to
    Space Jump climb if charge is missed.
    """
    phase = "charge"
    carried = False
    local = still = 0
    previous_x: int | None = None
    queue: list[tuple[str, ...]] = []
    sparked = False

    def enter(name: str) -> None:
        nonlocal phase, local
        phase, local = name, 0

    def choose(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
        nonlocal carried, local, still, previous_x, sparked
        x = state.samus_x
        grounded = state.vertical_direction == 0
        if frame == 0:
            carried = state.speed_counter >= 2 and state.velocity_x >= 3 and grounded
            if not (state.equipped_items & SPEED_BOOSTER_ITEM):
                enter("ascend")

        if phase == "charge":
            if state.speed_counter >= 4 and x >= CLIMB_SPARK_STORE_X and grounded:
                enter("store")
            elif x > 330 or frame > 180 or (state.samus_y < 2130 and grounded):
                enter("ascend")
        if phase == "store":
            if state.shinespark_timer:
                enter("column")
            elif local > 8:
                enter("ascend")
        if phase == "column":
            still = still + 1 if x == previous_x else 0
            previous_x = x
            inside = CLIMB_SPARK_COLUMN[0] <= x <= CLIMB_SPARK_COLUMN[1]
            if not queue and still >= 3 and inside and state.pose in (1, 2):
                enter("launch")
                queue.extend([("A",)] * 2 + [("UP", "A")] * 3)
            elif state.shinespark_timer < 20:
                queue.clear()
                enter("ascend")
        if phase == "launch" and not queue:
            enter("flight")
        if phase == "flight":
            sparking = state.pose in SPARK_TRAVEL_POSES
            sparked |= sparking
            if (sparked and not sparking) or (not sparked and local > 40):
                enter("ascend")

        local += 1
        if phase == "charge":
            ram = session.env.get_ram()
            wrapping = int(ram[ADDR_ANIMATION_FRAME]) >= 9 and int(ram[ADDR_ANIMATION_TIMER]) <= 1
            dash = carried or wrapping or state.speed_counter >= 4
            return ("RIGHT",) + (("B",) if dash else ()) + (("X",) if frame == 0 else ())
        if phase == "store":
            return ("RIGHT", "B", "DOWN")
        if phase in ("column", "launch"):
            if queue:
                return queue.pop(0)
            if x < CLIMB_SPARK_COLUMN[0] - 8:
                return ("RIGHT",)
            if still < 3:
                return ()
            if not CLIMB_SPARK_COLUMN[0] <= x <= CLIMB_SPARK_COLUMN[1]:
                queue.append(())
                return ("RIGHT",) if x < CLIMB_SPARK_COLUMN[0] else ("LEFT",)
            if state.pose not in (1, 2):
                queue.append(())
                return ("UP",)
            return ()
        if phase == "flight":
            return ()
        return _climb_buttons(state, local - 1)

    _play_exit(session, ROOM_CLIMB, ROOM_PARLOR, choose, timeout_frames=2200)
    return session.state


def play_sn_escape_parlor(session: ControllerSession) -> SuperMetroidState:
    """Escape Parlor (0x92FD -> 0x91F8): fast HELL-safe beam/Space-Jump climb to Landing Site."""
    label = "sn_escape_parlor"
    st = session.state
    if st.room_id != ROOM_PARLOR or st.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"{label}: requires Parlor (0x92FD) with escape timer running: {st}")
    chords = with_pumps((
        "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
        "R+B+X", "R+A+B+X", "R+X", "X",
    ))
    spec = BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y),) + PARLOR_GUIDE[1:],
        chords=chords,
        goal="door",
        goal_x=(1225, 1300),
        goal_y=(95, 175),
        chunk=3,
        width=220,
        per_cell=28,
        tube=96.0,
        speed_weight=8.0,
        energy_weight=2.0,
        max_frames=600,
        max_damage=40,
        max_drop=80,
        miss_cost=14.0,
        footing_quota=0.3,
        smooth=False,
    )
    try:
        return play_door_leg(session, (spec,), ROOM_LANDING_SITE, label=label, settle_frames=320)
    except (RuntimeError, TimeoutError):
        play_escape_parlor(session)
        return session.state


def play_sn_escape_ship_credits(session: ControllerSession) -> SuperMetroidState:
    """Landing Site Escape (0x91F8 -> ENDING_OR_CREDITS): fast blue Speed-Booster run + Gunship board -> Credits!

    Tries arm-pumped blue Speed Booster run + short rom_path-safe boarding beam
    (~850f total including 640f liftoff vs 1,261f!) with Space Jump fallback.
    """
    from super_metroid.combat.escape import _BAD_LANDING_POSES, _SHIP_POSE
    from super_metroid.dev.common import env_rom_path
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import CROUCH_POSES, fly_gates, hold
    from super_metroid.routes.skills.beam import beam_search, chord

    label = "sn_escape_ship_credits"
    st = session.state
    if st.room_id != ROOM_LANDING_SITE or st.timer_type != 6:
        raise RuntimeError(f"{label}: requires Landing Site with Zebes escape timer running: {st}")

    # Fast path: land upright, arm-pumped blue Speed Booster hop-run to x>=805, then short boarding beam!
    env = getattr(session, "env", None)
    if env is not None and (st.equipped_items & SPEED_BOOSTER_ITEM) and st.samus_x < 500:
        use_rom = env_rom_path(env)
        for _ in range(30):
            s0 = session.state
            if s0.vertical_direction == 0 and s0.pose not in _BAD_LANDING_POSES:
                break
            if s0.pose in _BAD_LANDING_POSES:
                hold(session, 1, "UP", reason=f"{label}_stand")
            elif s0.pose in (25, 26, 27, 28, 39):
                hold(session, 1, "X", reason=f"{label}_break_spin")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_land")
        root = env.em.get_state()
        c_rb, c_rbl, c_rbr, c_rba = chord("R+B"), chord("R+B+l"), chord("R+B+r"), chord("R+B+A")
        pumps = (c_rbl, c_rbr)

        def _eval_hop(cand: tuple[int, int, int, int, int, int]) -> tuple[float, int, int] | None:
            p_idx, phase, s1, j1, s2, j2 = cand
            c_p = pumps[p_idx]
            env.em.set_state(root)
            for fr in range(210):
                ram = env.data.memory.blocks[0x7E0000]
                x0 = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
                in_j = (s1 <= fr < s1 + j1) or (s2 >= 0 and s2 <= fr < s2 + j2)
                act = c_rba if in_j else (c_p if (x0 >= 205 and (fr & 1) == phase) else c_rb)
                env.em.set_button_mask(act, 0)
                env.em.step()
                env.data.update_ram()
                ram = env.data.memory.blocks[0x7E0000]
                hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
                gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
                if hp <= 0 or gs != 8:
                    return None
                x = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
                spd = int(ram[0x0B3F])
                if x >= (805 if spd >= 4 else 885):
                    return (fr + 1 - 12.0 * spd - 0.1 * (x - 805), fr + 1, spd)
            return None

        best_run: tuple[float, int, int, int, int, int, int, int] | None = None
        best_spd = 0
        try:
            for p_idx in (0, 1):
                for phase in (0, 1):
                    for s1, j1 in [(0, 0)] + [(s, j) for s in range(0, 92, 4) for j in (2, 4, 6)]:
                        res = _eval_hop((p_idx, phase, s1, j1, -1, 0))
                        if res is not None:
                            sc, rf, spd = res
                            best_spd = max(best_spd, spd)
                            if best_run is None or sc < best_run[0]:
                                best_run = (sc, rf, p_idx, phase, s1, j1, -1, 0)
            if best_run is None or best_spd < 4:
                for p_idx in (0, 1):
                    for s1 in range(2, 44, 6):
                        for s2 in range(s1 + 24, 96, 8):
                            for j1, j2 in ((2, 2), (4, 2), (2, 4), (4, 4)):
                                res = _eval_hop((p_idx, 0, s1, j1, s2, j2))
                                if res is not None and (best_run is None or res[0] < best_run[0]):
                                    best_run = (res[0], res[1], p_idx, 0, s1, j1, s2, j2)
        finally:
            env.em.set_state(root)
            env.data.update_ram()

        if best_run is not None:
            _, run_f, p_idx, phase, s1, j1, s2, j2 = best_run
            c_p = pumps[p_idx]
            run_acts = []
            env.em.set_state(root)
            for fr in range(run_f):
                ram = env.data.memory.blocks[0x7E0000]
                x0 = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
                in_j = (s1 <= fr < s1 + j1) or (s2 >= 0 and s2 <= fr < s2 + j2)
                act = c_rba if in_j else (c_p if (x0 >= 205 and (fr & 1) == phase) else c_rb)
                env.em.set_button_mask(act, 0)
                env.em.step()
                run_acts.append(act)
            env.data.update_ram()
            board_hits = []
            chosen_run = run_acts
            for backoff in (0, 20):
                cand_run = run_acts[:-backoff] if backoff else run_acts
                if not cand_run:
                    continue
                env.em.set_state(root)
                for act in cand_run:
                    env.em.set_button_mask(act, 0)
                    env.em.step()
                env.data.update_ram()
                board_start = env.em.get_state()
                bx = int(read_wram_u16(env, 0x0AF6))
                by = int(read_wram_u16(env, 0x0AFA))
                board_spec = BeamSpec(
                    room=ROOM_LANDING_SITE,
                    guide=((bx, by), (920, 1095), (1040, 1072), (1152, 1091)),
                    chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "B", "L", "L+B", "L+A", "L+B+A", "D", "U"),
                    goal="region",
                    goal_x=(1100, 1200),
                    goal_y=(1070, 1110),
                    goal_words=((0x0A1C, 1, _SHIP_POSE),),
                    chunk=2,
                    width=220,
                    per_cell=28,
                    tube=160.0,
                    max_frames=140 + backoff,
                    extra_frames=8,
                    energy_weight=2.0,
                    speed_weight=0.0,
                    smooth=False,
                    rom_path=use_rom,
                )
                board_hits = beam_search(board_start, board_spec, keep=4, rom_path=use_rom)
                if board_hits:
                    chosen_run = cand_run
                    break
            env.em.set_state(root)
            env.data.update_ram()
            if board_hits:
                for act in chosen_run:
                    session.step(act, f"{label}_blue_run")
                for act in board_hits[0].actions:
                    session.step(act, f"{label}_blue_board")
                for _ in range(2400):
                    s = session.state
                    if s.phase is GameplayPhase.ENDING_OR_CREDITS:
                        return s
                    if s.phase is GameplayPhase.DEATH_OR_GAME_OVER or (s.health <= 0 and s.reserve_health == 0):
                        raise RuntimeError(f"{label}: Samus died during liftoff: {s}")
                    hold(session, 1, reason=f"{label}_liftoff")
                raise RuntimeError(f"{label}: did not reach ENDING_OR_CREDITS: {session.state}")

    # Fallback: sprint east + Space Jump over nose onto hatch.
    prev_x = int(session.state.samus_x)
    stall = 0
    for f in range(520):
        s = session.state
        if s.phase is GameplayPhase.ENDING_OR_CREDITS or s.pose in (0x9A, 0x9B):
            break
        if s.phase is GameplayPhase.DEATH_OR_GAME_OVER or (s.health <= 0 and s.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died running to Gunship: {s}")
        if s.samus_x >= 1035:
            break
        stall = stall + 1 if abs(int(s.samus_x) - prev_x) < 2 else 0
        prev_x = int(s.samus_x)
        # Jump over terrain bumps and pits while sprinting east to x=1035 (west of Gunship hull!).
        want_jump = (
            (s.vertical_direction == 0 and (stall >= 6 or 700 <= s.samus_x <= 780))
            or (s.vertical_direction == 1 and s.samus_y > 1075)
        )
        hold(
            session,
            1,
            "RIGHT",
            "B",
            *(("A",) if want_jump else ()),
            reason=f"{label}_sprint_ship",
        )

    # 2. Fly OVER the Gunship nose (1040, 1048) -> directly above top hatch (1152, 1048), land, press DOWN!
    from super_metroid.ram import read_wram_u16

    def _boarded(s: SuperMetroidState) -> bool:
        return (
            s.phase is GameplayPhase.ENDING_OR_CREDITS
            or s.pose in (0, 0x9A, 0x9B)
            or read_wram_u16(session.env, 0x0A42) != 0xE695
        )

    if not _boarded(session.state):
        fly_gates(
            session,
            [(1040, 1048), (1152, 1048)],
            label=f"{label}_to_hatch",
            fall_speed=1,
            x_tol=14,
            timeout=260,
            allowed_rooms=(ROOM_LANDING_SITE,),
        )
    for f in range(260):
        s = session.state
        if _boarded(s):
            break
        if s.phase is GameplayPhase.DEATH_OR_GAME_OVER or (s.health <= 0 and s.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died boarding Gunship: {s}")
        if s.samus_y > 1135:
            # Fell off ship onto ground: Space Jump right back over nose onto top hatch.
            fly_gates(
                session,
                [(1040, 1048), (1152, 1048)],
                label=f"{label}_reboard",
                fall_speed=1,
                x_tol=14,
                timeout=240,
                allowed_rooms=(ROOM_LANDING_SITE,),
            )
            continue
        dx = 1152 - s.samus_x
        if abs(dx) > 8:
            d = "RIGHT" if dx > 0 else "LEFT"
            if s.pose in CROUCH_POSES:
                hold(session, 2, "UP", reason=f"{label}_uncrouch")
            else:
                hold(session, 1, d, reason=f"{label}_align_hatch")
        elif s.vertical_direction == 0:
            hold(session, 1, *(("DOWN",) if f % 4 < 2 else ()), reason=f"{label}_board_down")
        else:
            hold(session, 1, reason=f"{label}_land_hatch")

    # 3. Wait through Gunship liftoff + planet explosion cutscene -> ENDING_OR_CREDITS (gs 38/39).
    for _ in range(2400):
        s = session.state
        if s.phase is GameplayPhase.ENDING_OR_CREDITS:
            return s
        if s.phase is GameplayPhase.DEATH_OR_GAME_OVER or (s.health <= 0 and s.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died during liftoff: {s}")
        hold(session, 1, reason=f"{label}_liftoff")

    raise RuntimeError(f"{label}: did not reach ENDING_OR_CREDITS: {session.state}")


# ---------------------------------------------------------------------------
# Ordered route & policy row-spec export for Acts 6 + 7 + 8 (71 rows -> Credits)
# ---------------------------------------------------------------------------
# Each tuple is (rule_id, name, from_room, to_room, target, extra_meta).
# Splicing onto Act 5's real East Ocean (0x94FD) leave state is a single command
# via build_act68_route_and_policy(start_row).

_WS_MOD = "super_metroid.routes.super_norfair_rbo.wrecked_ship"
_KT_MOD = "super_metroid.routes.super_norfair_rbo.kraid_tourian"
_EG_MOD = "super_metroid.routes.super_norfair_rbo.endgame"

ACT6_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_east_ocean_to_ed", "East Ocean -> Electric Death", "0x94FD", "0xCBD5", f"{_WS_MOD}:play_sn_east_ocean_to_electric_death", {}),
    ("sn_rbo_ed_to_spiky", "Electric Death -> Spiky Death", "0xCBD5", "0xCB8B", f"{_WS_MOD}:play_sn_electric_death_to_spiky", {}),
    ("sn_rbo_spiky_to_sponge", "Spiky Death -> Sponge Bath", "0xCB8B", "0xCD5C", f"{_WS_MOD}:play_sn_spiky_death_to_sponge", {}),
    ("sn_rbo_sponge_to_ws_main", "Sponge Bath -> Wrecked Ship Main Shaft", "0xCD5C", "0xCAF6", f"{_WS_MOD}:play_sn_sponge_bath_to_ws_main", {}),
    ("sn_rbo_ws_main_to_basement", "WS Main Shaft -> WS Basement", "0xCAF6", "0xCC6F", f"{_WS_MOD}:play_sn_ws_main_to_basement", {}),
    ("sn_rbo_ws_basement_to_phantoon", "WS Basement -> Phantoon Room", "0xCC6F", "0xCD13", f"{_WS_MOD}:play_sn_ws_basement_to_phantoon", {}),
    ("sn_rbo_phantoon_boss3", "Phantoon Boss #3 (RBO) -> WS Basement", "0xCD13", "0xCC6F", f"{_WS_MOD}:play_sn_phantoon_fight", {}),
    ("sn_rbo_ws_basement_to_main", "WS Basement return -> WS Main Shaft", "0xCC6F", "0xCAF6", f"{_WS_MOD}:play_sn_ws_basement_to_main", {}),
    ("sn_rbo_ws_main_to_entrance", "WS Main Shaft climb -> WS Entrance", "0xCAF6", "0xCA08", f"{_WS_MOD}:play_sn_ws_main_to_entrance", {}),
    ("sn_rbo_ws_entrance_to_ocean", "WS Entrance (store spark) -> West Ocean", "0xCA08", "0x93FE", f"{_WS_MOD}:play_sn_ws_entrance_to_west_ocean", {}),
    ("sn_rbo_west_ocean_to_moat", "West Ocean (0-E horizontal spark) -> Moat", "0x93FE", "0x95FF", f"{_WS_MOD}:play_sn_west_ocean_to_moat", {}),
    ("sn_rbo_moat_to_kihunter", "Moat -> Crateria Kihunter", "0x95FF", "0x948C", f"{_WS_MOD}:play_sn_moat_to_kihunter", {}),
)

ACT7_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_act7_kihunter_to_red_elev", "Crateria Kihunter -> Red Brinstar Elevator", "0x948C", "0x962A", f"{_KT_MOD}:play_sn_kihunter_to_red_elevator", {}),
    ("sn_rbo_act7_red_elev_to_caterpillar", "Red Brinstar Elevator -> Caterpillar Room", "0x962A", "0xA322", f"{_KT_MOD}:play_sn_red_elevator_to_caterpillar", {}),
    ("sn_rbo_act7_caterpillar_to_hellway", "Caterpillar Room -> Hellway", "0xA322", "0xA2F7", f"{_KT_MOD}:play_sn_caterpillar_to_hellway", {}),
    ("sn_rbo_act7_hellway_to_red_tower", "Hellway -> Red Tower", "0xA2F7", "0xA253", f"{_KT_MOD}:play_sn_hellway_to_red_tower", {}),
    ("sn_rbo_act7_red_tower_to_bat", "Red Tower (Sloaters 100% E dip) -> Bat Room", "0xA253", "0xA3DD", f"{_KT_MOD}:play_sn_red_tower_to_bat", {}),
    ("sn_rbo_act7_bat_to_below_spazer", "Bat Room -> Below Spazer", "0xA3DD", "0xA408", f"{_KT_MOD}:play_sn_bat_to_below_spazer", {}),
    ("sn_rbo_act7_below_spazer_to_west", "Below Spazer -> West Tunnel", "0xA408", "0xCF54", f"{_KT_MOD}:play_sn_below_spazer_to_west", {}),
    ("sn_rbo_act7_west_to_glass", "West Tunnel -> Glass Tube", "0xCF54", "0xCEFB", f"{_KT_MOD}:play_sn_west_tunnel_to_glass", {}),
    ("sn_rbo_act7_glass_to_east", "Glass Tube -> East Tunnel", "0xCEFB", "0xCF80", f"{_KT_MOD}:play_sn_glass_to_east", {}),
    ("sn_rbo_act7_east_to_warehouse", "East Tunnel -> Warehouse Entrance", "0xCF80", "0xA6A1", f"{_KT_MOD}:play_sn_east_tunnel_to_warehouse", {}),
    ("sn_rbo_act7_warehouse_to_zeela", "Warehouse Entrance -> Warehouse Zeela", "0xA6A1", "0xA471", f"{_KT_MOD}:play_sn_warehouse_to_zeela", {}),
    ("sn_rbo_act7_zeela_to_kihunter", "Warehouse Zeela -> Warehouse Kihunter", "0xA471", "0xA4DA", f"{_KT_MOD}:play_sn_zeela_to_kihunter", {}),
    ("sn_rbo_act7_kihunter_to_baby_kraid", "Warehouse Kihunter -> Baby Kraid", "0xA4DA", "0xA521", f"{_KT_MOD}:play_sn_kihunter_to_baby_kraid", {}),
    ("sn_rbo_act7_baby_kraid_to_eye", "Baby Kraid -> Kraid Eye Door", "0xA521", "0xA56B", f"{_KT_MOD}:play_sn_baby_kraid_to_eye", {}),
    ("sn_rbo_act7_eye_to_kraid", "Kraid Eye Door -> Kraid Room", "0xA56B", "0xA59F", f"{_KT_MOD}:play_sn_eye_to_kraid", {}),
    ("sn_rbo_act7_kraid_boss4_left_exit", "Kraid Boss #4 (RBO, skip empty 0xA6E2) -> Kraid Eye Door", "0xA59F", "0xA56B", f"{_KT_MOD}:play_sn_kraid_boss4_left_exit", {}),
    ("sn_rbo_act7_eye_to_baby_kraid", "Kraid Eye Door return -> Baby Kraid", "0xA56B", "0xA521", f"{_KT_MOD}:play_sn_eye_to_baby_kraid", {}),
    ("sn_rbo_act7_baby_kraid_return", "Baby Kraid return -> Warehouse Kihunter", "0xA521", "0xA4DA", f"{_KT_MOD}:play_sn_baby_kraid_return", {}),
    ("sn_rbo_act7_kihunter_to_zeela", "Warehouse Kihunter return -> Warehouse Zeela", "0xA4DA", "0xA471", f"{_KT_MOD}:play_sn_kihunter_to_zeela", {}),
    ("sn_rbo_act7_zeela_to_warehouse", "Warehouse Zeela return -> Warehouse Entrance", "0xA471", "0xA6A1", f"{_KT_MOD}:play_sn_zeela_to_warehouse", {}),
    ("sn_rbo_act7_warehouse_to_east", "Warehouse Entrance return -> East Tunnel", "0xA6A1", "0xCF80", f"{_KT_MOD}:play_sn_warehouse_to_east_tunnel", {}),
    ("sn_rbo_act7_east_to_glass", "East Tunnel return -> Glass Tube", "0xCF80", "0xCEFB", f"{_KT_MOD}:play_sn_east_tunnel_return", {}),
    ("sn_rbo_act7_glass_to_west", "Glass Tube return -> West Tunnel", "0xCEFB", "0xCF54", f"{_KT_MOD}:play_sn_glass_return", {}),
    ("sn_rbo_act7_west_to_below_spazer", "West Tunnel return -> Below Spazer", "0xCF54", "0xA408", f"{_KT_MOD}:play_sn_west_tunnel_return", {}),
    ("sn_rbo_act7_below_spazer_to_bat", "Below Spazer return -> Bat Room", "0xA408", "0xA3DD", f"{_KT_MOD}:play_sn_below_spazer_return", {}),
    ("sn_rbo_act7_bat_to_red_tower", "Bat Room return -> Red Tower", "0xA3DD", "0xA253", f"{_KT_MOD}:play_sn_skree_return_to_red_tower", {}),
    ("sn_rbo_act7_red_tower_to_hellway", "Red Tower climb (no CF) -> Hellway", "0xA253", "0xA2F7", f"{_KT_MOD}:play_sn_red_tower_to_hellway", {}),
    ("sn_rbo_act7_hellway_to_caterpillar", "Hellway return -> Caterpillar Room", "0xA2F7", "0xA322", f"{_KT_MOD}:play_sn_hellway_to_caterpillar", {}),
    ("sn_rbo_act7_caterpillar_to_red_elev", "Caterpillar climb -> Red Brinstar Elevator", "0xA322", "0x962A", f"{_KT_MOD}:play_sn_caterpillar_to_red_elevator", {}),
    ("sn_rbo_act7_red_elev_to_crateria", "Red Brinstar Elevator return -> Crateria Kihunter", "0x962A", "0x948C", f"{_KT_MOD}:play_sn_red_elevator_to_crateria", {}),
    ("sn_rbo_act7_kihunter_to_tube", "Crateria Kihunter return -> Crateria Tube", "0x948C", "0x95D4", f"{_KT_MOD}:play_sn_crateria_kihunter_to_tube", {}),
    ("sn_rbo_act7_tube_to_landing", "Crateria Tube return -> Landing Site", "0x95D4", "0x91F8", f"{_KT_MOD}:play_sn_crateria_tube_to_landing", {}),
    ("sn_rbo_act7_landing_gunship_refill", "Landing Site Gunship 100% refill -> Parlor", "0x91F8", "0x92FD", f"{_KT_MOD}:play_sn_landing_gunship_to_parlor", {}),
    ("sn_rbo_act7_parlor_to_terminator", "Parlor -> Terminator", "0x92FD", "0x990D", f"{_KT_MOD}:play_sn_parlor_to_terminator", {}),
    ("sn_rbo_act7_terminator_to_gp", "Terminator -> Green Pirates Shaft", "0x990D", "0x99BD", f"{_KT_MOD}:play_sn_terminator_to_green_pirates", {}),
    ("sn_rbo_act7_gp_to_statues_hall", "Green Pirates Shaft -> Statues Hallway", "0x99BD", "0xA5ED", f"{_KT_MOD}:play_sn_green_pirates_to_statues", {}),
    ("sn_rbo_act7_statues_hall_to_statues", "Statues Hallway -> Statues Room", "0xA5ED", "0xA66A", f"{_KT_MOD}:play_sn_statues_hallway_to_statues", {}),
)

ACT8_ROW_SPECS: tuple[tuple[str, str, str, str | None, str, dict[str, object]], ...] = (
    ("sn_rbo_act8_statues_to_tourian", "Statues Room (G4 unlock) -> Tourian First Room", "0xA66A", "0xDAAE", f"{_KT_MOD}:play_sn_statues_to_tourian", {}),
    ("sn_rbo_act8_tourian_first", "Tourian First Room -> Metroid Room 1", "0xDAAE", "0xDAE1", f"{_KT_MOD}:play_sn_tourian_first_room", {}),
    ("sn_rbo_act8_metroid_1", "Metroid Room 1 -> Metroid Room 2", "0xDAE1", "0xDB31", f"{_KT_MOD}:play_sn_metroid_room_1", {}),
    ("sn_rbo_act8_metroid_2", "Metroid Room 2 -> Metroid Room 3", "0xDB31", "0xDB7D", f"{_KT_MOD}:play_sn_metroid_room_2", {}),
    ("sn_rbo_act8_metroid_3", "Metroid Room 3 -> Metroid Room 4", "0xDB7D", "0xDBCD", f"{_KT_MOD}:play_sn_metroid_room_3", {}),
    ("sn_rbo_act8_metroid_4", "Metroid Room 4 -> Hopper Room", "0xDBCD", "0xDC19", f"{_KT_MOD}:play_sn_metroid_room_4", {}),
    ("sn_rbo_act8_hopper", "Hopper Room -> Dust Torizo Room", "0xDC19", "0xDC65", f"{_KT_MOD}:play_sn_hopper_room", {}),
    ("sn_rbo_act8_dust_torizo", "Dust Torizo Room (skip Ice) -> Big Boy Room", "0xDC65", "0xDCB1", f"{_KT_MOD}:play_sn_dust_torizo", {}),
    ("sn_rbo_act8_big_boy_freeze", "Big Boy Room (Ice-Freeze Baby alive) -> Seaweed Room", "0xDCB1", "0xDCFF", f"{_KT_MOD}:play_sn_big_boy_freeze_skip", {}),
    ("sn_rbo_act8_seaweed_to_recharge", "Seaweed Room -> Tourian Recharge", "0xDCFF", "0xDD2E", f"{_KT_MOD}:play_sn_seaweed_to_recharge", {}),
    ("sn_rbo_act8_tourian_recharge", "Tourian Recharge (100% E) -> Seaweed Room", "0xDD2E", "0xDCFF", f"{_KT_MOD}:play_sn_tourian_recharge", {}),
    ("sn_rbo_act8_seaweed_to_eye", "Seaweed Room -> Tourian Eye Door", "0xDCFF", "0xDDC4", f"{_KT_MOD}:play_sn_seaweed_from_recharge_to_eye", {}),
    ("sn_rbo_act8_eye_door", "Tourian Eye Door -> Rinka Shaft", "0xDDC4", "0xDDF3", f"{_KT_MOD}:play_sn_eye_door_to_rinka", {}),
    ("sn_rbo_act8_rinka_shaft", "Rinka Shaft -> Mother Brain Room", "0xDDF3", "0xDD58", f"{_KT_MOD}:play_sn_rinka_shaft_to_mb", {}),
    ("sn_rbo_act8_mother_brain", "Mother Brain (suitless HELL Zeb Skip + MB1/2/3) -> Escape 1", "0xDD58", "0xDE4D", f"{_KT_MOD}:play_sn_mother_brain", {}),
    ("sn_rbo_act8_escape_1", "Tourian Escape Room 1 -> Escape Room 2", "0xDE4D", "0xDE7A", f"{_EG_MOD}:play_sn_escape_1", {}),
    ("sn_rbo_act8_escape_2", "Tourian Escape Room 2 -> Escape Room 3", "0xDE7A", "0xDEA7", f"{_EG_MOD}:play_sn_escape_2", {}),
    ("sn_rbo_act8_escape_3", "Tourian Escape Room 3 (0-E spark) -> Escape Room 4", "0xDEA7", "0xDEDE", f"{_EG_MOD}:play_sn_escape_3", {}),
    ("sn_rbo_act8_escape_4", "Tourian Escape Room 4 -> Climb", "0xDEDE", "0x96BA", f"{_EG_MOD}:play_sn_escape_4", {}),
    ("sn_rbo_act8_escape_climb", "Escape Climb (0-E vertical spark) -> Parlor", "0x96BA", "0x92FD", f"{_EG_MOD}:play_sn_escape_climb", {}),
    ("sn_rbo_act8_escape_parlor", "Escape Parlor -> Landing Site", "0x92FD", "0x91F8", f"{_EG_MOD}:play_sn_escape_parlor", {}),
    (
        "sn_rbo_act8_escape_ship_credits",
        "Landing Site Escape -> Gunship Liftoff -> Credits",
        "0x91F8",
        "0x91F8",
        f"{_EG_MOD}:play_sn_escape_ship_credits",
        {"goal_phase": "ending_or_credits"},
    ),
)

ACT68_ROW_SPECS = ACT6_ROW_SPECS + ACT7_ROW_SPECS + ACT8_ROW_SPECS


def build_act68_route_and_policy(start_row: int) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Build ordered (route_legs, policy_rules) for Acts 6-8 starting at ``start_row``.

    Ready to splice directly into ``super_norfair_rbo_route.json`` and
    ``super_norfair_rbo_v1.json`` once Act 5 delivers its East Ocean (0x94FD) state.
    """
    legs: list[dict[str, object]] = []
    rules: list[dict[str, object]] = []
    for offset, (rule_id, name, from_room, to_room, target, extra) in enumerate(ACT68_ROW_SPECS):
        row = start_row + offset
        leg: dict[str, object] = {
            "row": row,
            "from_room": from_room,
            "to_room": to_room,
            "from_name": name.split(" -> ")[0],
            "to_name": name.split(" -> ")[-1],
        }
        leg.update(extra)
        legs.append(leg)
        rules.append({
            "rule_id": rule_id,
            "name": name,
            "start_row": row,
            "end_row": row,
            "from_room": from_room,
            "to_room": to_room,
            "mode": "skill",
            "target": target,
            "enabled": True,
        })
    return legs, rules


__all__ = [
    "ACT6_ROW_SPECS",
    "ACT7_ROW_SPECS",
    "ACT8_ROW_SPECS",
    "ACT68_ROW_SPECS",
    "build_act68_route_and_policy",
    # Act 6: East Ocean -> Wrecked Ship -> Phantoon Boss #3 -> Crateria Kihunter
    "play_sn_east_ocean_to_electric_death",
    "play_sn_electric_death_to_spiky",
    "play_sn_spiky_death_to_sponge",
    "play_sn_sponge_bath_to_ws_main",
    "play_sn_ws_main_to_basement",
    "play_sn_ws_basement_to_phantoon",
    "play_sn_phantoon_fight",
    "play_sn_ws_basement_to_main",
    "play_sn_ws_main_to_entrance",
    "play_sn_ws_entrance_to_west_ocean",
    "play_sn_west_ocean_to_moat",
    "play_sn_moat_to_kihunter",
    # Act 7: Crateria -> Kraid Boss #4 (skip empty 0xA6E2) -> Gunship Refill -> Statues
    "play_sn_kihunter_to_red_elevator",
    "play_sn_red_elevator_to_caterpillar",
    "play_sn_caterpillar_to_hellway",
    "play_sn_hellway_to_red_tower",
    "play_sn_red_tower_to_bat",
    "play_sn_bat_to_below_spazer",
    "play_sn_below_spazer_to_west",
    "play_sn_west_tunnel_to_glass",
    "play_sn_glass_to_east",
    "play_sn_east_tunnel_to_warehouse",
    "play_sn_warehouse_to_zeela",
    "play_sn_zeela_to_kihunter",
    "play_sn_kihunter_to_baby_kraid",
    "play_sn_baby_kraid_to_eye",
    "play_sn_eye_to_kraid",
    "play_sn_kraid_boss4_left_exit",
    "play_sn_eye_to_baby_kraid",
    "play_sn_baby_kraid_return",
    "play_sn_kihunter_to_zeela",
    "play_sn_zeela_to_warehouse",
    "play_sn_warehouse_to_east_tunnel",
    "play_sn_east_tunnel_return",
    "play_sn_glass_return",
    "play_sn_west_tunnel_return",
    "play_sn_below_spazer_return",
    "play_sn_skree_return_to_red_tower",
    "play_sn_red_tower_to_hellway",
    "play_sn_hellway_to_caterpillar",
    "play_sn_caterpillar_to_red_elevator",
    "play_sn_red_elevator_to_crateria",
    "play_sn_crateria_kihunter_to_tube",
    "play_sn_crateria_tube_to_landing",
    "play_sn_landing_gunship_to_parlor",
    "play_sn_parlor_to_terminator",
    "play_sn_terminator_to_green_pirates",
    "play_sn_green_pirates_to_statues",
    "play_sn_statues_hallway_to_statues",
    # Act 8: Tourian + Mother Brain
    "play_sn_statues_to_tourian",
    "play_sn_tourian_first_room",
    "play_sn_metroid_room_1",
    "play_sn_metroid_room_2",
    "play_sn_metroid_room_3",
    "play_sn_metroid_room_4",
    "play_sn_hopper_room",
    "play_sn_dust_torizo",
    "play_sn_dust_torizo_etank",
    "play_sn_big_boy_freeze_skip",
    "play_sn_seaweed_to_recharge",
    "play_sn_tourian_recharge",
    "play_sn_seaweed_from_recharge_to_eye",
    "play_sn_seaweed_direct_to_eye",
    "play_sn_eye_door_to_rinka",
    "play_sn_rinka_shaft_to_mb",
    "play_sn_mother_brain",
    # Act 8: Escape -> Gunship -> Credits
    "play_sn_escape_1",
    "play_sn_escape_2",
    "play_sn_escape_3",
    "play_sn_escape_4",
    "play_sn_escape_climb",
    "play_sn_escape_parlor",
    "play_sn_escape_ship_credits",
]
