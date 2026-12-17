"""Green Hill Zone → Noob Bridge → Red Tower."""

from __future__ import annotations

from dataclasses import replace

from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    ensure_morph,
    hold,
    play_run_shoot_exit,
    require_room,
    select_weapon,
    unmorph,
    vertical_hop,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import (
    ITEM_HI_JUMP,
    ROOM_BABY_KRAID,
    ROOM_BAT,
    ROOM_BELOW_SPAZER,
    ROOM_BIG_PINK,
    ROOM_BUSINESS,
    ROOM_EAST_TUNNEL,
    ROOM_GHZ,
    ROOM_GLASS,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_KRAID,
    ROOM_KRAID_EYE,
    ROOM_NOOB,
    ROOM_RED_TOWER,
    ROOM_WAREHOUSE,
    ROOM_WAREHOUSE_KIHUNTER,
    ROOM_WEST_TUNNEL,
    ROOM_ZEELA,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

def play_ghz_to_noob(session: ControllerSession) -> SuperMetroidState:
    """Green Hill Zone ``0x9E52`` → Noob Bridge ``0x9FBA``.

    Exit door is **bottom-right** block ``[127,55]`` (~x=2032, y=880) after a
    full diagonal descent.  At the bottom, a five-block pillar at x≈1456 and
    the blue gate at x≈1600 need a deliberate sequence: jump in place, shoot
    right around y≈888 to open the gate, land, then jump in place again before
    drifting right over the pillar.
    """
    require_room(session, ROOM_GHZ, "ghz_to_noob")
    try:
        select_weapon(session, 0)
    except RuntimeError:
        pass

    # Descend the diagonal room while biasing right.  Stop at the central
    # pillar instead of blindly repeating jumps against it.
    reached_pillar = False
    for _ in range(120):
        state = session.state
        if state.room_id == ROOM_NOOB:
            break
        if state.samus_x >= 1445 and state.samus_y >= 885:
            reached_pillar = True
            break
        if state.samus_y < 700:
            # Drop through platforms: walk right + occasional down-look.
            hold(session, 8, "RIGHT", "B", reason="ghz_run")
            hold(session, 4, "RIGHT", "B", "A", reason="ghz_hop")
            if state.samus_x > 200 and state.samus_y < 500:
                hold(session, 6, "RIGHT", reason="ghz_edge")
        else:
            hold(session, 10, "RIGHT", "B", reason="ghz_low_run")
            hold(session, 3, "RIGHT", "B", "X", reason="ghz_shoot")
            hold(session, 20, "RIGHT", "B", "A", reason="ghz_spin")

    if session.state.room_id != ROOM_NOOB and not reached_pillar:
        raise TimeoutError(f"ghz_to_noob: did not reach bottom pillar: {session.state}")

    if session.state.room_id != ROOM_NOOB:
        # Settle against the pillar at x≈1451, then shoot the blue-gate switch
        # while rising.  The useful beam line is only a few pixels tall.
        for _ in range(60):
            state = session.state
            if state.samus_y >= 935:
                break
            hold(session, 1, reason="ghz_pillar_settle")
        # Let the landing/spin pose finish.  Firing from the transient 0xA4
        # landing pose produces the same coordinates but does not trip the
        # gate switch.
        hold(session, 20, reason="ghz_pillar_stand")

        gate_line = False
        for _ in range(32):
            state = hold(session, 1, "A", reason="ghz_gate_jump")
            if 886 <= state.samus_y <= 889:
                gate_line = True
                break
        if not gate_line:
            raise TimeoutError(
                "ghz_to_noob: missed blue-gate shot line "
                f"at ({state.samus_x},{state.samus_y})"
            )
        hold(session, 3, "RIGHT", "X", reason="ghz_gate_shot")
        hold(session, 60, reason="ghz_gate_open")

        # Clear the pillar only after the gate has opened.  Adding RIGHT too
        # early clips the pillar face and produces the old x≈1451 loop.
        vertical_hop(session, 24, reason="ghz_pillar_vertical_jump")
        for _ in range(220):
            state = hold(session, 1, "RIGHT", "B", "A", reason="ghz_pillar_clear")
            if state.samus_x >= 1700:
                break
        if state.samus_x < 1700:
            raise TimeoutError(
                "ghz_to_noob: blue gate/pillar clear failed "
                f"at ({state.samus_x},{state.samus_y}) pose={state.pose}"
            )

        # Bottom-right corridor and blue door.
        for frame in range(500):
            if frame % 24 < 6:
                buttons = ("RIGHT", "B", "X")
            elif frame % 40 >= 28:
                buttons = ("RIGHT", "B", "A")
            else:
                buttons = ("RIGHT", "B")
            state = hold(session, 1, *buttons, reason="ghz_exit_run")
            if state.room_id == ROOM_NOOB:
                break

    if session.state.room_id != ROOM_NOOB:
        raise TimeoutError(f"ghz_to_noob: still in GHZ: {session.state}")
    return wait_ordinary_room(
        session, ROOM_NOOB, settle_frames=200, label="ghz_to_noob"
    )

def play_noob_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """Noob Bridge ``0x9FBA`` → Red Tower ``0xA253`` (green Super door).

    Layout (6 screens wide):
    - The intended route is the upper pit-block bridge.  The lower floor ends
      at a full-height wall around x=1131; it is not a scroll lock.
    - From the left door/lower floor, jump toward x≈200, brake, jump mostly
      vertically past the underside of the ledge, then hold RIGHT+B+A across
      the upper bridge.  A shallow running jump hits the ledge underside and
      leaves Samus on the dead-end lower floor.
    - Green Super door is on the far right (~x=1467–1516, floor y≈171).
      Door PLM sits near block (92, 13); docs' ``[79,7]`` was approximate.

    Door open: select Supers → run to x≳1380 →
    pulse Super (RIGHT+X) → brief fuse → spin (RIGHT+B+A) into the open door.
    Crouch-Super alone is unreliable; spin-through is what lands Red Tower.
    """
    require_room(session, ROOM_NOOB, "noob_to_red")
    try:
        select_weapon(session, 2)
    except RuntimeError:
        pass

    # Climb onto the upper pit-block bridge.  The apparent x≈1131 "barrier"
    # is simply the end of the lower chamber.  Horizontal momentum must be
    # killed before the ledge jump; otherwise Samus reaches x≈251 while still
    # too low, clips its underside, and remains trapped below.
    if session.state.samus_x < 1150:
        for frame in range(150):
            state = hold(session, 1, "RIGHT", "B", "A", reason="noob_bridge_setup_hop")
            if frame > 45 and state.samus_x >= 190 and state.samus_y >= 155:
                break
        else:
            raise TimeoutError(
                "noob_to_red: could not reach upper-bridge jump setup "
                f"from ({state.samus_x},{state.samus_y})"
            )

        hold(session, 10, "LEFT", reason="noob_bridge_brake")
        vertical_hop(session, 24, reason="noob_bridge_vertical_jump")
        for _ in range(330):
            state = hold(session, 1, "RIGHT", "B", "A", reason="noob_bridge_dash")
            if state.samus_x >= 1200:
                break
        if state.samus_x < 1200:
            raise TimeoutError(
                "noob_to_red: failed upper pit-block bridge "
                f"(samus=({state.samus_x},{state.samus_y}) pose={state.pose})"
            )

    stuck = 0
    last_x = float(session.state.samus_x)
    for i in range(1400):
        state = session.state
        if state.room_id == ROOM_RED_TOWER:
            break

        # Leave morph if a long DOWN accidentally ball'd us.
        if state.pose in (39, 40, 137, 138):
            hold(session, 2, "UP", reason="noob_unmorph")
            hold(session, 4, reason="noob_unmorph")
            hold(session, 2, "A", reason="noob_unmorph")
            hold(session, 6, reason="noob_unmorph")
            continue

        # Door zone: Super pulse + spin-through (do not crouch-hold).
        if state.samus_x >= 1380:
            hold(session, 2, "RIGHT", "X", reason="noob_super")
            hold(session, 12, reason="noob_fuse")
            hold(session, 18, "RIGHT", "B", "A", reason="noob_spin")
            for _ in range(30):
                state = hold(session, 1, "RIGHT", "B", reason="noob_push")
                if state.room_id == ROOM_RED_TOWER:
                    break
            if state.room_id == ROOM_RED_TOWER:
                break
            continue

        # Right corridor after the upper bridge: run + shoot + hop.
        phase = i % 24
        if state.samus_y > 250:
            state = hold(session, 2, "LEFT", "A", reason="noob_recover")
        elif phase < 14:
            state = hold(session, 1, "RIGHT", "B", reason="noob_run")
        elif phase < 18:
            state = hold(session, 1, "RIGHT", "B", "X", reason="noob_shoot")
        else:
            state = hold(session, 1, "RIGHT", "B", "A", reason="noob_hop")

        if state.samus_x > last_x + 0.5:
            stuck = 0
            last_x = float(state.samus_x)
        else:
            stuck += 1

        # Generic recovery for enemies / door geometry on the right side.
        if stuck > 25 and state.samus_x >= 1050:
            for _ in range(15):
                hold(session, 1, "LEFT", "B", reason="noob_backup")
            for _ in range(18):
                hold(session, 1, "RIGHT", "B", reason="noob_runup")
            for _ in range(45):
                state = hold(session, 1, "RIGHT", "B", "A", reason="noob_longjump")
                if state.samus_x >= 1150:
                    stuck = 0
                    last_x = float(state.samus_x)
                    break
            if state.samus_x < 1150 and stuck > 50:
                raise TimeoutError(
                    "noob_to_red: stalled before right corridor "
                    f"(samus=({state.samus_x},{state.samus_y}) pose={state.pose})"
                )

    if session.state.room_id != ROOM_RED_TOWER:
        raise TimeoutError(f"noob_to_red: {session.state}")
    return wait_ordinary_room(
        session, ROOM_RED_TOWER, settle_frames=220, label="noob_to_red"
    )


# Cacatacs (0xCFFF) drop a Super 254 times in 255, but the drop routine
# ($86:F106) rolls only energy while health plus reserve is under 30 and keeps
# that choice from 30 to 49. PRKD arrives with 19 energy, so the Cacatac by the
# entry and the one by the door each give 20 energy on the way. The next kill
# at 50 or more rolls the normal table. The choice lives in ``$0E1A`` (1 = energy
# only): set under 30, cleared at 50, unchanged from 30 to 49.
_CACATAC = 0xCFFF
_LOW_DROP_FLAG = 0x0E1A
_ENERGY, _SUPERS, _CHARGE, _FRAME = 0x09C2, 0x09CA, 0x0CD0, 0x05B6
_NOOB_GREEN_CAP = 0x1053E
# Samus's shots: a node with a shot in flight is not a pause.
_SHOTS = ((0x0B64, 8), (0x0B66, 8), (0x0B68, 8))


def _hp_word(slot: int) -> int:
    return 0x0F8C + 0x40 * slot


def _shot_rewards(slot: int, points: float) -> tuple[tuple[int, int, int, float], ...]:
    """Score each 20-damage hit, since three beam hits kill a Cacatac."""
    word = _hp_word(slot)
    return ((word, 20, 2, points / 3), (word, 20, 1, 2 * points / 3), (word, 1, 0, points))


# Kill the first Cacatac, take its drop, mount the bridge. The bridge
# starts at x=256 above the floor; crouch shots reach a Cacatac only once it
# is on screen.
_NOOB_ENTRY = BeamSpec(
    room=ROOM_NOOB,
    guide=((43, 144), (189, 171), (226, 171), (240, 100), (290, 75)),
    chords=("R+B", "R", "R+X", "X", "D", "D+X", "l+X", "L", "L+X", "A", "R+A", "R+B+A", "-"),
    goal="region", goal_x=(264, 330), goal_y=(60, 80), goal_grounded=True,
    chunk=3, width=300, per_cell=30, tube=96.0, max_frames=300, energy_weight=40.0,
)
# Dash the bridge and kill the Cacatac on the exit floor (x~1392). The floor
# under the bridge is walled off at x=1152, so the two Cacatacs there are out of reach.
_NOOB_EXIT_KILL = BeamSpec(
    room=ROOM_NOOB,
    guide=((265, 75), (1150, 75), (1230, 171), (1392, 171), (1462, 139)),
    chords=("R+B", "R", "R+B+X", "R+X", "X", "D", "D+X", "R+B+A", "R+A", "A", "L", "L+X", "-"),
    goal="region", goal_x=(1160, 1505), goal_y=(60, 200),
    chunk=3, width=300, per_cell=30, tube=96.0, max_frames=480, energy_weight=40.0,
)
# Wait out the 31f death blast on the drop, then hop onto the door sill. The
# frame counter in ``watch`` keeps the wait from reading as a loop.
_NOOB_EXIT_SILL = replace(
    _NOOB_EXIT_KILL, guide=((1300, 171), (1401, 171), (1462, 139)),
    goal_x=(1455, 1505), goal_y=(130, 145), goal_grounded=True, max_frames=180,
)


def play_noob_drops_search(session: ControllerSession) -> SuperMetroidState:
    """PRKD Noob Bridge to Red Tower, taking the two Cacatac drops on the path.

    Three beam legs from the live entry (kill and pick up, bridge and kill, pick
    up and sill), then the green door with one Super. From the PRKD leave
    (19 energy) it settles in Red Tower with 59.
    """
    from super_metroid.routes.kpdr.brinstar.early_brinstar import open_right_green_door

    label = "noob_drops_search"
    require_room(session, ROOM_NOOB, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)
    energy = int(session.state.health) + int(session.state.reserve_health)
    supers = int(session.state.super_missiles)
    max_supers = int(session.state.max_super_missiles)
    cacatacs = sorted((e for e in list_enemies(session) if e.enemy_id == _CACATAC), key=lambda e: e.x)
    first = next((e.slot for e in cacatacs if e.x < 256), None)
    last = next((e.slot for e in cacatacs if e.x > 1160), None)
    if first is None or last is None:
        raise RuntimeError(f"{label}: Cacatacs not where expected: {cacatacs}")
    if energy < 30:
        gained = energy // 20 + 1
        play_beam(session, replace(
            _NOOB_ENTRY, goal_words=((_ENERGY, 20, gained),),
            watch=((_CHARGE, 8), (_hp_word(first), 10), *_SHOTS),
            reward=(*_shot_rewards(first, 60.0), (_ENERGY, 20, gained, 150.0)),
        ), label=f"{label}_entry")
        kill = ((_hp_word(last), 10),)
        play_beam(session, replace(
            _NOOB_EXIT_KILL, goal_words=((0x0F78 + 0x40 * last, 1, 0),),
            watch=((_CHARGE, 8), *kill, *_SHOTS), reward=_shot_rewards(last, 60.0),
        ), label=f"{label}_kill")
        play_beam(session, replace(
            _NOOB_EXIT_SILL, goal_words=((_ENERGY, 20, gained + 1),),
            watch=((_FRAME, 6), *_SHOTS), reward=((_ENERGY, 20, gained + 1, 150.0),),
        ), label=f"{label}_sill")
    elif energy >= 50 or read_wram_u16(session.env, _LOW_DROP_FLAG) == 0:
        # At >= 50 energy, or 30..49 with the low-energy flag clear, Cacatacs
        # roll the normal drop table (254/255 Super).
        from super_metroid.routes.kpdr.brinstar.early_brinstar import fast_select_weapon

        want1 = min(max_supers, supers + 1)
        want2 = min(max_supers, supers + 2)
        if want1 > supers:
            play_beam(session, replace(
                _NOOB_ENTRY,
                guide=((43, 144), (160, 171), (200, 171)),
                chords=(
                    "R+B", "R+B/R+B+l", "R", "R+B+X", "R+X", "X",
                    "D", "D+X", "l+X", "L", "L+X", "A", "R+A", "R+B+A", "-",
                ),
                goal="region", goal_x=(80, 260), goal_y=(120, 200),
                goal_words=((0x0F78 + 0x40 * first, 1, 0),),
                chunk=2, width=260, per_cell=26, speed_weight=4.0,
                watch=((_CHARGE, 8), (_hp_word(first), 10), *_SHOTS),
                reward=_shot_rewards(first, 200.0),
                max_frames=160,
            ), label=f"{label}_entry_kill")
            env_m = getattr(session, "env", None)
            did_fast_mount = False
            if env_m is not None:
                import numpy as np
                from super_metroid.routes.skills.race import RolloutSession

                class _FastCap(RolloutSession):
                    def __init__(self, e: object) -> None:
                        super().__init__(e)
                        self.actions: list[np.ndarray] = []

                    def step(self, action: np.ndarray, reason: str = "") -> Any:
                        self.actions.append(np.asarray(action, dtype=np.int8).copy())
                        return super().step(action, reason)

                snap_k1 = env_m.em.get_state()
                e_m0 = int(session.state.health)
                best_m: tuple[int, list[np.ndarray]] | None = None
                try:
                    for back_f in (0, 2, 4, 6, 8, 10, 12, 14):
                        for j_x in (155, 165, 175, 185, 195):
                            for j_h in (26, 24):
                                env_m.em.set_state(snap_k1)
                                env_m.data.update_ram()
                                mc = _FastCap(env_m)
                                if back_f > 0:
                                    hold(mc, back_f, "LEFT", "B", reason=f"{label}_m_bk")
                                got_s, jumped = False, 0
                                for t in range(72):
                                    if best_m is not None and len(mc.actions) >= best_m[0]:
                                        break
                                    stm = mc.state
                                    if stm.health < e_m0:
                                        break
                                    if stm.super_missiles >= want1:
                                        got_s = True
                                    if got_s and stm.samus_x >= 258 and stm.samus_y <= 78 and stm.vertical_direction == 0:
                                        best_m = (len(mc.actions), mc.actions)
                                        break
                                    if jumped > 0:
                                        jumped -= 1
                                        hold(mc, 1, "RIGHT", "B", "A", reason=f"{label}_m_j")
                                    elif got_s and stm.samus_x >= j_x and stm.vertical_direction == 0:
                                        jumped = j_h - 1
                                        hold(mc, 1, "RIGHT", "B", "A", reason=f"{label}_m_j0")
                                    else:
                                        hold(
                                            mc, 1, "RIGHT", "B",
                                            *(("L",) if (t % 2 == 0 and stm.vertical_direction == 0) else ()),
                                            reason=f"{label}_m_r",
                                        )
                finally:
                    env_m.em.set_state(snap_k1)
                    env_m.data.update_ram()
                if best_m is not None:
                    for act in best_m[1]:
                        session.step(act, f"{label}_fast_mount")
                    did_fast_mount = True
            if not did_fast_mount:
                play_beam(session, replace(
                    _NOOB_ENTRY,
                    guide=((155, 171), (195, 171)),
                    goal="region", goal_x=(120, 235), goal_y=(140, 185),
                    goal_grounded=False,
                    goal_words=((_SUPERS, 1, want1),),
                    chunk=2, width=220, per_cell=22, speed_weight=0.0,
                    watch=((_FRAME, 6), (_SUPERS, 1)),
                    reward=((_SUPERS, 1, want1, 600.0),),
                    max_frames=120,
                ), label=f"{label}_entry_pickup")
                st_m = session.state
                play_beam(session, replace(
                    _NOOB_ENTRY,
                    guide=((st_m.samus_x, st_m.samus_y), (185, 162), (217, 117), (247, 87), (270, 75)),
                    chords=("R+B", "R+B/R+B+l", "R+B+l/R+B", "R", "R+B+A", "R+A", "A", "R+l", "l", "L", "L+B", "-"),
                    goal_x=(258, 335), goal_y=(62, 78), goal_grounded=False,
                    chunk=2, width=260, per_cell=26, tube=110.0, speed_weight=8.0,
                    max_frames=90,
                ), label=f"{label}_entry_mount")
        else:
            play_beam(session, _NOOB_ENTRY, label=f"{label}_entry")
        if want2 > int(session.state.super_missiles):
            kill = ((_hp_word(last), 10),)
            # Fast bridge arm-pump + Charge Beam one-shot on Cacatac #2 when Charge Beam is equipped.
            env = getattr(session, "env", None)
            did_fast_kill = False
            if env is not None and (int(session.state.equipped_beams) & 0x1000) and session.state.samus_y <= 82:
                import numpy as np
                from super_metroid.routes.skills.race import RolloutSession

                class _BrCap(RolloutSession):
                    def __init__(self, e: object) -> None:
                        super().__init__(e)
                        self.actions: list[np.ndarray] = []

                    def step(self, action: np.ndarray, reason: str = "") -> Any:
                        self.actions.append(np.asarray(action, dtype=np.int8).copy())
                        return super().step(action, reason)

                snap_br = env.em.get_state()
                e_br0 = int(session.state.health)
                best_br: tuple[int, list[np.ndarray]] | None = None
                try:
                    bcap = _BrCap(env)
                    for bf in range(245):
                        stb = bcap.state
                        if stb.samus_y > 95 and stb.samus_x < 1120:
                            break
                        if stb.samus_x >= 1170 and read_wram_u16(env, _CHARGE) >= 60:
                            break
                        if stb.samus_x >= 840:
                            hold(
                                bcap, 1, "RIGHT", "B", "X",
                                *(("L",) if (stb.vertical_direction == 0 and bf % 2 == 0) else ()),
                                reason=f"{label}_br_chg",
                            )
                        elif stb.vertical_direction == 0 and bf % 2 == 0:
                            hold(bcap, 1, "RIGHT", "B", "L", reason=f"{label}_br_pump")
                        else:
                            hold(bcap, 1, "RIGHT", "B", reason=f"{label}_br_run")
                    if bcap.state.samus_x >= 1165 and bcap.state.health >= e_br0 and read_wram_u16(env, _CHARGE) >= 60:
                        prefix_acts = list(bcap.actions)
                        snap_drop = env.em.get_state()
                        for rel_delay in range(0, 44, 2):
                            for mode in ("L", "FLAT", "DOWN"):
                                env.em.set_state(snap_drop)
                                env.data.update_ram()
                                rc = _BrCap(env)
                                if mode == "L":
                                    for _ in range(max(2, rel_delay)):
                                        hold(rc, 1, "RIGHT", "B", "X", "L", reason=f"{label}_br_hold")
                                    hold(rc, 2, "RIGHT", "B", "L", reason=f"{label}_br_rel")
                                elif mode == "FLAT":
                                    for _ in range(rel_delay):
                                        hold(rc, 1, "RIGHT", "B", "X", reason=f"{label}_br_hold")
                                    hold(rc, 1, "RIGHT", "B", reason=f"{label}_br_rel")
                                else:
                                    for _ in range(rel_delay):
                                        hold(rc, 1, "RIGHT", "B", "X", reason=f"{label}_br_hold")
                                    hold(rc, 2, "DOWN", "X", reason=f"{label}_br_cr")
                                    hold(rc, 1, "DOWN", reason=f"{label}_br_rel")
                                for tf in range(36):
                                    if best_br is not None and len(prefix_acts) + len(rc.actions) >= best_br[0]:
                                        break
                                    if rc.state.health < e_br0:
                                        break
                                    if read_wram_u16(env, 0x0F78 + 0x40 * last) == 0:
                                        best_br = (len(prefix_acts) + len(rc.actions), prefix_acts + rc.actions)
                                        break
                                    sel_b = ("SELECT",) if (tf >= 2 and tf % 2 == 0 and rc.state.selected_item != 2) else ()
                                    hold(rc, 1, "RIGHT", "B", *sel_b, reason=f"{label}_br_fly")
                finally:
                    env.em.set_state(snap_br)
                    env.data.update_ram()
                if best_br is not None:
                    for act in best_br[1]:
                        session.step(act, f"{label}_fast_kill")
                    did_fast_kill = True
            if not did_fast_kill:
                play_beam(session, replace(
                    _NOOB_EXIT_KILL,
                    guide=((session.state.samus_x, session.state.samus_y), (1150, 75), (1240, 130), (1345, 171), (1395, 171)),
                    chords=(
                        "R+B", "R+B/R+B+l", "R+B+l/R+B", "R", "R+B+X", "R+X", "X",
                        "D", "D+X", "R+B+A", "R+B+A+X", "R+A", "R+A+X", "A", "L", "L+X", "-",
                    ),
                    goal_words=((0x0F78 + 0x40 * last, 1, 0),),
                    chunk=2, width=360, per_cell=30, speed_weight=10.0, max_frames=360,
                    watch=((_CHARGE, 8), *kill, *_SHOTS), reward=_shot_rewards(last, 220.0),
                ), label=f"{label}_kill")
            env = getattr(session, "env", None)
            if env is not None and int(session.state.super_missiles) >= 1:
                snap_k2 = env.em.get_state()
                try:
                    import numpy as np
                    from super_metroid.routes.skills.race import RolloutSession

                    class _Cap(RolloutSession):
                        def __init__(self, e: object) -> None:
                            super().__init__(e)
                            self.actions: list[np.ndarray] = []

                        def step(self, action: np.ndarray, reason: str = "") -> Any:
                            self.actions.append(np.asarray(action, dtype=np.int8).copy())
                            return super().step(action, reason)

                    cap = _Cap(env)
                    kill_x = int(cap.state.samus_x)
                    s_want = int(cap.state.super_missiles)
                    for _ in range(24):
                        st_a = cap.state
                        if st_a.selected_item == 2 and (
                            (st_a.samus_x >= 1290 and 112 <= st_a.samus_y <= 148)
                            or st_a.samus_x >= 1350
                        ):
                            break
                        if st_a.selected_item != 2:
                            hold(cap, 1, "RIGHT", "B", "SELECT", reason=f"{label}_pre_sel")
                            if cap.state.selected_item != 2:
                                hold(cap, 1, "RIGHT", "B", reason=f"{label}_pre_sel_g")
                        else:
                            hold(cap, 1, "RIGHT", "B", reason=f"{label}_pre_app")
                    for f in range(36):
                        st_p = cap.state
                        if st_p.super_missiles < s_want:
                            break
                        if st_p.selected_item != 2:
                            hold(cap, 1, "RIGHT", "B", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_pre_sel2")
                        elif 112 <= st_p.samus_y <= 148:
                            hold(cap, 1, "RIGHT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_pre_super")
                        else:
                            hold(cap, 1, "RIGHT", "A", reason=f"{label}_pre_hop")
                    if cap.state.super_missiles < s_want:
                        hold(cap, 1, "RIGHT", "B", "Y", reason=f"{label}_pre_cancel")
                        st2 = cap.state
                        leg_door = BeamSpec(
                            room=ROOM_NOOB,
                            guide=((st2.samus_x, st2.samus_y), (1395, 171), (1465, 139), (1522, 139)),
                            chords=("R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+A", "R", "L+B", "L", "L+A", "A", "-"),
                            goal="door",
                            goal_x=(1495, 1536),
                            goal_y=(115, 155),
                            goal_words=((_SUPERS, 1, s_want),),
                            chunk=2,
                            width=320,
                            per_cell=30,
                            tube=125.0,
                            speed_weight=10.0,
                            energy_weight=40.0,
                            max_frames=110,
                            extra_frames=6,
                            watch=((_FRAME, 4), (_SUPERS, 1), (_NOOB_GREEN_CAP, 0x1000)),
                            reward=((_SUPERS, 1, s_want, 1200.0), (_NOOB_GREEN_CAP, 0x1000, 0, 200.0)),
                        )
                        leave = play_door_leg(cap, (leg_door,), ROOM_RED_TOWER, label=f"{label}_pre_door", keep=6, settle_frames=260)
                        if leave.super_missiles >= s_want:
                            acts = cap.actions
                            env.em.set_state(snap_k2)
                            env.data.update_ram()
                            for act in acts:
                                session.step(act, label)
                            return session.state
                    env.em.set_state(snap_k2)
                    env.data.update_ram()
                except TimeoutError as exc:
                    print(f"[{label}] pre-super door fallback: {exc}", flush=True)
                    env.em.set_state(snap_k2)
                    env.data.update_ram()
            try:
                play_beam(session, replace(
                    _NOOB_EXIT_SILL,
                    guide=((1375, 171), (1410, 171), (1468, 139)),
                    chords=("R+B", "R+B+A", "R+A", "R", "L+B", "L", "A", "-"),
                    goal_x=(1455, 1505), goal_y=(130, 145), goal_grounded=True,
                    goal_words=((_SUPERS, 1, want2),),
                    chunk=2, width=320, per_cell=30, speed_weight=0.0, max_frames=140,
                    watch=((_FRAME, 4), (_SUPERS, 1)),
                    reward=((_SUPERS, 1, want2, 900.0),),
                ), label=f"{label}_pick2_sill")
            except TimeoutError:
                play_beam(session, replace(
                    _NOOB_EXIT_SILL,
                    guide=((1300, 171), (1401, 171)),
                    goal_x=(1300, 1455), goal_y=(140, 185), goal_grounded=False,
                    goal_words=((_SUPERS, 1, want2),),
                    watch=((_FRAME, 6), (_SUPERS, 1)),
                    reward=((_SUPERS, 1, want2, 600.0),),
                    max_frames=120,
                ), label=f"{label}_exit_pickup")
                play_beam(session, replace(
                    _NOOB_EXIT_SILL,
                    guide=((1390, 171), (1462, 139)),
                    max_frames=120,
                ), label=f"{label}_sill")
        else:
            play_beam(session, replace(
                _NOOB_EXIT_KILL, goal_x=(1455, 1505), goal_y=(130, 145), goal_grounded=True,
                watch=((_CHARGE, 8), *_SHOTS),
            ), label=f"{label}_dash")
    else:
        raise RuntimeError(
            f"{label}: {energy} energy with the low-energy drop flag set: the first drop is energy, "
            f"the second a Super; no plan for that mix"
        )
    # Fast point-blank green door open on the sill: 1 verified Super, 1f Beam cancel, push through!
    from super_metroid.routes.kpdr.brinstar.early_brinstar import fast_select_weapon

    if session.state.samus_x >= 1450 and 125 <= session.state.samus_y <= 148 and session.state.super_missiles >= 1:
        if not session.state.facing_right:
            hold(session, 2, "RIGHT", reason=f"{label}_face_r")
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s_before = int(session.state.super_missiles)
        for _ in range(6):
            hold(session, 2, "RIGHT", "X", reason=f"{label}_fire_s")
            if int(session.state.super_missiles) < s_before:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_fire_wait")
        if int(session.state.super_missiles) < s_before:
            hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_s")
            for _ in range(50):
                st = hold(session, 1, "RIGHT", "B", reason=f"{label}_push_green")
                if st.room_id == ROOM_RED_TOWER or st.game_state != 8 or st.door_transition:
                    return wait_ordinary_room(session, ROOM_RED_TOWER, settle_frames=260, label=label)
    return open_right_green_door(session, ROOM_NOOB, ROOM_RED_TOWER, label=label, shoot_y=(100, 154))
