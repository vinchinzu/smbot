"""Warehouse → Business → Hi-Jump shaft → Hi-Jump collect."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_morph,
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.rooms import (
    ITEM_HI_JUMP,
    ROOM_BUSINESS,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession

from super_metroid.routes.rooms.kraid.warehouse_stack import play_warehouse_to_business

# R80 Sova skip: with PB>=1, drop straight into the chute and leave the Sova for
# R82 to blast with 1 early Power Bomb laid at r06 (~f68-85), which opens c13
# and kills the Sova simultaneously before it crawls down the chute.
R80_PB_SOVA_SKIP = True

def play_business_to_hj_shaft(session: ControllerSession) -> SuperMetroidState:
    """Descend Business Center and enter the lower-left red Hi-Jump door."""
    require_room(session, ROOM_BUSINESS, "business_to_hj_shaft")
    # The room becomes ordinary while Samus is still riding the incoming
    # elevator.  Wait for its center stop, then walk off before descending.
    for _ in range(500):
        state = hold(session, 1, reason="business_incoming_elevator")
        if state.pose == 0 and 675 <= state.samus_y <= 690:
            break
    for _ in range(120):
        state = hold(session, 1, "RIGHT", reason="business_elevator_dismount")
        if state.pose != 0 and state.samus_x >= 145:
            break
    unmorph(session)

    # Descend the lower shaft.  Run off each alternating shelf; Hi-Jump is not
    # owned yet, so do not rely on jump height here.
    direction = "LEFT"
    for frame in range(4200):
        state = session.state
        if state.samus_y >= 1390:
            break
        if state.pose in (137, 138):
            unmorph(session)
        if state.samus_x <= 45:
            direction = "RIGHT"
        elif state.samus_x >= 215:
            direction = "LEFT"
        phase = frame % 90
        if phase < 58:
            buttons = (direction, "B")
        else:
            buttons = (direction, "B", "A")
        hold(session, 1, *buttons, reason="business_descend")
    else:
        raise TimeoutError(f"business_to_hj_shaft: descent stalled: {state}")
    hold(session, 60, reason="business_bottom_settle")

    # The Sova can be tanked.  Approach from its left, then fire the red-door
    # Super explicitly facing left (direction+shot on the same first frame can
    # otherwise use the previous facing).
    for _ in range(320):
        state = session.state
        if state.samus_x <= 70:
            break
        hold(session, 1, "LEFT", "B", reason="business_red_door_approach")
    for _ in range(100):
        state = session.state
        if state.samus_x >= 92:
            break
        hold(session, 1, "RIGHT", reason="business_red_door_standoff")
    hold(session, 5, "LEFT", reason="business_red_door_brake")
    hold(session, 20, reason="business_red_door_settle")
    select_weapon(session, 2)
    hold(session, 3, "LEFT", reason="business_face_red_door")
    hold(session, 3, reason="business_face_red_door_release")
    hold(session, 2, "LEFT", "X", reason="business_red_door_super")
    hold(session, 80, reason="business_red_door_fuse")
    for _ in range(500):
        state = hold(session, 1, "LEFT", "B", "A", reason="business_enter_hj_shaft")
        if state.room_id == ROOM_HJ_SHAFT:
            break
    else:
        raise TimeoutError(f"business_to_hj_shaft: red door failed: {state}")
    return wait_ordinary_room(
        session, ROOM_HJ_SHAFT, settle_frames=280, label="business_to_hj_shaft"
    )

def play_hj_shaft_to_hj_room(session: ControllerSession) -> SuperMetroidState:
    """Hi-Jump E-Tank room right door → lower-left Hi-Jump Boots door."""
    require_room(session, ROOM_HJ_SHAFT, "hj_shaft_to_hj")
    unmorph(session)
    select_weapon(session, 0)

    # Cross the E-Tank plinth, collecting it naturally, and enter the low
    # morph tunnel.
    for _ in range(220):
        state = session.state
        if state.samus_x <= 390:
            break
        hold(session, 1, "LEFT", "B", reason="hj_shaft_etank_approach")
    # The item fanfare holds Samus against the right face of the plinth.
    # Morph back to the right after it finishes, then use that clear runway
    # for the leftward jump over the statue.
    hold(session, 480, reason="hj_shaft_etank_fanfare")
    ensure_morph(session)
    for _ in range(120):
        state = hold(session, 1, "RIGHT", reason="hj_shaft_etank_backoff")
        if state.samus_x >= 470:
            break
    unmorph(session)
    hold(session, 20, reason="hj_shaft_etank_stand")
    hold(session, 20, "LEFT", "B", reason="hj_shaft_etank_runup")
    for _ in range(140):
        state = hold(session, 1, "LEFT", "B", "A", reason="hj_shaft_etank_jump")
        if state.samus_x <= 310 and state.samus_y >= 180:
            break
    hold(session, 30, reason="hj_shaft_etank_jump_land")
    for _ in range(160):
        state = session.state
        if state.samus_x <= 310 and state.samus_y >= 180:
            break
        hold(session, 1, "LEFT", "B", reason="hj_shaft_low_tunnel")
    ensure_morph(session)
    for _ in range(700):
        state = hold(session, 1, "LEFT", reason="hj_shaft_morph_left")
        if state.samus_x <= 40 and state.samus_y >= 450:
            break
    else:
        raise TimeoutError(f"hj_shaft_to_hj: lower tunnel stalled: {state}")

    # Jump the short shaft beside the blue door and shoot it while rising.
    unmorph(session)
    select_weapon(session, 0)
    hold(session, 12, reason="hj_shaft_door_release")
    for _ in range(80):
        state = hold(session, 1, "A", reason="hj_shaft_door_jump")
        if state.samus_y <= 390:
            break
    hold(session, 2, "LEFT", "A", "X", reason="hj_shaft_blue_door_shot")
    for _ in range(420):
        state = hold(session, 1, "LEFT", "A", reason="hj_shaft_enter_hj")
        if state.room_id == ROOM_HJ:
            break
    else:
        raise TimeoutError(f"hj_shaft_to_hj: blue door failed: {state}")
    return wait_ordinary_room(
        session, ROOM_HJ, settle_frames=260, label="hj_shaft_to_hj"
    )

def _pillar_downshot_burst(
    session: ControllerSession,
    *,
    reason: str,
    frames: int = 25,
) -> None:
    """Hold DOWN and multi-tap fire over the peak/fall of a pillar jump.

    A single-frame aim+shot opens the HJ pillar under Charge/power, but Spazer
    multi-shot needs several hits at the peak — equip strip is not allowed.
    """
    for i in range(frames):
        if i % 3 == 0:
            hold(session, 1, "DOWN", "X", reason=reason)
        else:
            hold(session, 1, "DOWN", reason=f"{reason}_aim")


def play_hj_room_collect(session: ControllerSession) -> SuperMetroidState:
    """Destroy both pillar shot-block sets and collect Hi-Jump naturally."""
    require_room(session, ROOM_HJ, "hj_room_collect")
    unmorph(session)
    select_weapon(session, 0)
    hold(session, 20, reason="hj_room_entry_settle")

    # Left-facing peak: multi down-shots open the first half of the pillar.
    hold(session, 12, "LEFT", "B", reason="hj_room_first_runup")
    for _ in range(70):
        state = hold(session, 1, "LEFT", "B", "A", reason="hj_room_first_jump")
        if state.samus_y <= 52:
            break
    _pillar_downshot_burst(session, reason="hj_room_first_downshot")
    hold(session, 50, reason="hj_room_first_land")

    # Face right, jump vertically, multi down-shot the other orientation.
    hold(session, 2, "RIGHT", reason="hj_room_face_right")
    hold(session, 10, reason="hj_room_face_right_settle")
    for _ in range(80):
        state = hold(session, 1, "A", reason="hj_room_second_jump")
        if state.samus_y <= 53:
            break
    _pillar_downshot_burst(session, reason="hj_room_second_downshot")
    hold(session, 50, reason="hj_room_second_land")

    # Rebuild a leftward run and cross the now-open pillar.
    hold(session, 12, "RIGHT", "B", reason="hj_room_cross_backoff")
    hold(session, 15, "LEFT", "B", reason="hj_room_cross_runup")
    for _ in range(120):
        state = hold(session, 1, "LEFT", "B", "A", reason="hj_room_cross_pillar")
        if state.samus_x < 120:
            break
    hold(session, 80, reason="hj_room_left_land")

    # Shoot the Chozo statue from the right, then walk into the real PLM.
    for _ in range(80):
        state = session.state
        if state.samus_x >= 115:
            break
        hold(session, 1, "RIGHT", reason="hj_room_statue_approach")
    hold(session, 12, "LEFT", reason="hj_room_statue_brake")
    hold(session, 8, reason="hj_room_statue_settle")
    hold(session, 3, "LEFT", reason="hj_room_statue_face")
    hold(session, 3, reason="hj_room_statue_face_release")
    hold(session, 1, "X", reason="hj_room_statue_shot")
    hold(session, 60, reason="hj_room_statue_open")
    for _ in range(180):
        state = hold(session, 1, "LEFT", reason="hj_room_collect_item")
        if state.collected_items & ITEM_HI_JUMP:
            break
    else:
        raise TimeoutError(f"hj_room_collect: Hi-Jump PLM not collected: {state}")
    # Item-room controls remain locked substantially longer than the visible
    # pickup flash.  Let the full fanfare finish so the return composes without
    # relying on a save/load input reset.
    hold(session, 480, reason="hj_room_item_fanfare")
    return session.state

def play_warehouse_to_hijump(session: ControllerSession) -> SuperMetroidState:
    """Natural Warehouse entry → real Hi-Jump Boots collection."""
    play_warehouse_to_business(session)
    play_business_to_hj_shaft(session)
    play_hj_shaft_to_hj_room(session)
    return play_hj_room_collect(session)


def _tile_addr(row: int, col: int, width: int) -> int:
    """Level-data word address in bank $7E/$7F; top nibble reads 0 once cleared."""
    return 0x10002 + 2 * (row * width + col)


def play_business_to_hj_shaft_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast Business Center descent + red door open into Hi-Jump E-Tank room.

    Uses the straight c11 free-fall shaft from the elevator down to y=1419.
    When opening with 1 Super (PRKD: M<5, S>=1), lands near x=150..210, selects
    Super on the run, fires 1 Super from afar so the red hatch finishes opening
    as Samus arrives, and sprints straight through without stopping. When M>=5
    (KPDR), lands at the door seat and uses 5 Missiles to conserve Supers.
    """
    from super_metroid.routes.controller_common import fast_select_weapon
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.routes.skills.door import open_red_door_missiles
    from super_metroid.tas.breakdown import guide_from_slice

    label = "business_to_hj_shaft_fast"
    require_room(session, ROOM_BUSINESS, label)
    # Wait for incoming elevator to reach y=680.
    for _ in range(600):
        if session.state.samus_y == 680:
            break
        hold(session, 1, reason=f"{label}_elev_in")
    else:
        raise TimeoutError(f"{label}: incoming elevator did not settle: {session.state}")

    # Spend a Super here only with S>=4 when Missiles could open the door: R83 and
    # R93 green doors and the R92 red door still need up to 3 Supers.
    use_long_super = (
        session.state.super_missiles >= 4
        or (session.state.missiles < 5 and session.state.super_missiles >= 1)
    )
    if use_long_super:
        from super_metroid.routes.skills.beam import play_door_leg, with_pumps
        from super_metroid.routes.skills.moonfall import search_moonfall_start

        # Moonfall off the right edge of the Business Center elevator (r44) and
        # weave straight down c9/c10/c11 to the floor (y=1419), pre-selecting Super
        # during the run-up/drop so the red door opens on arrival.
        env = getattr(session, "env", None)
        snap_elev = env.em.get_state() if env is not None and hasattr(env, "em") else None
        mf_ok = False
        if env is not None and session.state.moonwalk_enabled:
            try:
                for f in range(20):
                    if session.state.samus_x >= 143:
                        break
                    extra = ("SELECT",) if (session.state.selected_item != 2 and f % 2 == 0 and f >= 4) else ()
                    hold(session, 1, "RIGHT", "B", *extra, reason=f"{label}_mf_edge")
                search_moonfall_start(
                    session, clear_y=715, label=f"{label}_mf", sides=("R",), max_frames=80,
                )
                mf_ok = True
            except (RuntimeError, TimeoutError):
                if snap_elev is not None:
                    env.em.set_state(snap_elev)
                    env.data.update_ram()

        drop_guide = (
            (session.state.samus_x, session.state.samus_y),
            (156, 745), (146, 800), (170, 868), (148, 938),
            (178, 1000), (180, 1180), (180, 1360), (168, 1419),
        )
        try:
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_BUSINESS,
                    guide=drop_guide,
                    chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "D", "L+D", "R+D"),
                    goal="region",
                    goal_x=(95, 205),
                    goal_y=(1395, 1426),
                    goal_grounded=True,
                    chunk=2,
                    width=280,
                    per_cell=32,
                    tube=92.0,
                    speed_weight=14.0,
                    energy_weight=12.0,
                    max_frames=220 if mf_ok else 250,
                    extra_frames=4,
                    moonfall=True,
                    smooth=False,
                ),
                label=f"{label}_drop",
            )
        except TimeoutError:
            if snap_elev is not None and env is not None:
                env.em.set_state(snap_elev)
                env.data.update_ram()
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_BUSINESS,
                    guide=(
                        (128, 680), (168, 745), (132, 800), (165, 865), (140, 920),
                        (178, 975), (180, 1180), (180, 1360), (168, 1419),
                    ),
                    chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "D", "L+D", "R+D"),
                    goal="region",
                    goal_x=(100, 205),
                    goal_y=(1410, 1426),
                    goal_grounded=True,
                    chunk=2,
                    width=280,
                    per_cell=32,
                    tube=88.0,
                    speed_weight=12.0,
                    energy_weight=12.0,
                    max_frames=240,
                    extra_frames=6,
                    moonfall=True,
                    smooth=False,
                ),
                label=f"{label}_drop_fb",
            )
        # Edge-triggered UP taps stand cleanly if the drop morphed at the bottom.
        _low_poses = (29, 30, 31, 39, 40, 41, 42, 44, 49, 50, 61, 62, 65, 121, 122)
        for f in range(12):
            st = session.state
            if st.pose not in _low_poses:
                break
            if f % 2 == 0:
                hold(session, 1, "UP", reason=f"{label}_stand_up")
            else:
                extra = ("SELECT",) if st.selected_item != 2 else ()
                hold(session, 1, "LEFT", "B", *extra, reason=f"{label}_stand_gap")
        for f in range(8):
            st = session.state
            if st.selected_item == 2:
                break
            extra = ("SELECT",) if (f % 2 == 0) else ()
            hold(session, 1, "LEFT", "B", *extra, reason=f"{label}_sel_s")
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s_fb")

        s0 = session.state.super_missiles
        door_tile = _tile_addr(86, 1, 16)
        st = session.state
        try:
            st_out = play_door_leg(
                session,
                (
                    BeamSpec(
                        room=ROOM_BUSINESS,
                        guide=((st.samus_x, st.samus_y), (110, 1419), (60, 1419), (24, 1419)),
                        chords=with_pumps((
                            "-", "L", "R", "L+B", "L+A", "L+B+A",
                            "L+X", "L+B+X", "L+A+X", "L+B+A+X", "X",
                            "L+B+Y", "L+Y",
                        )),
                        goal="door",
                        goal_x=(0, 44),
                        goal_y=(1376, 1428),
                        goal_grounded=True,
                        goal_words=((0x09CA, 1, s0 - 1),),
                        need=((0x09CA, 1, s0), (0x09CA, 1, s0 - 1)),
                        watch=((door_tile, 0x1000), (0x09CA, 1), (0x0CCE, 1)),
                        reward=(
                            (0x09CA, 1, s0 - 1, 80.0),
                            (door_tile, 0x1000, 8, 200.0),
                            (door_tile, 0x1000, 0, 360.0),
                        ),
                        chunk=2,
                        width=220,
                        per_cell=30,
                        tube=84.0,
                        speed_weight=14.0,
                        energy_weight=12.0,
                        max_damage=0,
                        max_frames=105,
                        extra_frames=4,
                        smooth=False,
                    ),
                ),
                ROOM_HJ_SHAFT,
                label=f"{label}_door",
                keep=4,
                settle_frames=240,
            )
            if st_out.selected_item != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_cancel")
            return session.state
        except TimeoutError:
            pass

        fired = False
        since_fire = 0

        def _door_open() -> bool:
            if env is None:
                return fired and since_fire >= 36
            ram = env.data.memory.blocks[0x7E0000]
            return ((int(ram[door_tile]) | (int(ram[door_tile + 1]) << 8)) >> 12) == 0

        for f in range(150):
            st = session.state
            if st.room_id == ROOM_HJ_SHAFT or st.door_transition:
                return wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=240, label=label)
            if st.pose in _low_poses:
                hold(session, 1, *(("UP",) if f % 2 == 0 else ("LEFT", "B")), reason=f"{label}_stand")
                continue
            if not fired:
                if st.samus_x < 56:
                    hold(session, 1, "RIGHT", reason=f"{label}_step_clear")
                    continue
                if st.facing != 4 or st.pose not in (2, 10, 12, 18, 20, 22):
                    hold(session, 1, "LEFT", "B", reason=f"{label}_face_l")
                    continue
                # X is edge-triggered: pulse on even frames so a fresh press always fires.
                st2 = hold(session, 1, "LEFT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_super_far")
                if st2.super_missiles < s0:
                    fired = True
                    since_fire = 0
                continue
            since_fire += 1
            if st.selected_item != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_cancel")
                continue
            if not _door_open() and since_fire >= 55 and st.super_missiles > 0:
                # Shot was intercepted (e.g. floor Sova); back off if wall-pinned and retry.
                if st.samus_x < 62:
                    hold(session, 10, "RIGHT", reason=f"{label}_retry_back")
                fast_select_weapon(session, 2, label=f"{label}_retry_sel")
                s0 = session.state.super_missiles
                fired = False
                continue
            if not _door_open() and st.samus_x <= 50:
                hold(session, 1, reason=f"{label}_wait_hatch")
                continue
            btns_in = ("LEFT", "B", "L") if f % 2 == 0 else ("LEFT", "B")
            hold(session, 1, *btns_in, reason=f"{label}_sprint_in")
        if session.state.samus_x < 62:
            hold(session, 10, "RIGHT", reason=f"{label}_fb_back")
        return open_red_door_missiles(
            session,
            direction="LEFT",
            dest_room=ROOM_HJ_SHAFT,
            count=5,
            cancel_beam=True,
            label=label,
            settle_frames=240,
        )

    guide = guide_from_slice("warehouse_exit_4010M/A7DE", step_px=48.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=guide,
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "D", "L+D", "R+D"),
            goal="region",
            goal_x=(40, 74),
            goal_y=(1414, 1424),
            goal_grounded=True,
            chunk=2,
            width=260,
            per_cell=28,
            tube=84.0,
            speed_weight=12.0,
            energy_weight=12.0,
            max_frames=320,
            extra_frames=6,
            moonfall=True,
            smooth=False,
        ),
        label=f"{label}_drop",
    )
    if session.state.super_missiles < 1 and session.state.missiles < 5:
        from dataclasses import replace as _replace
        from super_metroid.ram import read_wram_u16 as _ru16
        from super_metroid.routes.rooms.ice.business_to_gate import (
            SUPER_PICKUP,
            ZEELA_KILL,
            _take_zeela_super,
        )

        # Below 50 HP, the ROM repeats the prior drop (often energy); kill bottom Zeela (slot 6)
        # to heal >=50 while leaving upper floor Zeelas (slots 5, 4) alive for _take_zeela_super.
        if session.state.health < 50:
            here = (session.state.samus_x, session.state.samus_y)
            play_beam(
                session,
                _replace(ZEELA_KILL, guide=(here, (110, 1470), (129, 1512)), goal_words=((0x0F8C + 0x40 * 6, 1, 0),)),
                label=f"{label}_heal_kill",
            )
            for _ in range(36):
                hold(session, 1, reason=f"{label}_heal_roll")
            # Walk to any live pickup to get >=50 HP (or a direct Super/Missile drop).
            for slot in range(18):
                if _ru16(session.env, 0x1997 + 2 * slot) in (0xF337, 0xF345):
                    dx = _ru16(session.env, 0x1A4B + 2 * slot)
                    dy = _ru16(session.env, 0x1A93 + 2 * slot)
                    if 16 <= dx <= 240 and 1200 <= dy <= 1550:
                        here = (session.state.samus_x, session.state.samus_y)
                        try:
                            play_beam(
                                session,
                                _replace(SUPER_PICKUP, guide=(here, (dx, dy)), goal_x=(dx - 14, dx + 14), goal_y=(dy - 14, dy + 14)),
                                label=f"{label}_heal_grab",
                            )
                        except TimeoutError:
                            pass
                        break
        if session.state.super_missiles < 1 and session.state.missiles < 5:
            _take_zeela_super(session, f"{label}_farm")
        # Return to the left Hi-Jump door seat.
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BUSINESS,
                guide=(here, (60, 1419)),
                chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "A"),
                goal="region",
                goal_x=(40, 74),
                goal_y=(1414, 1424),
                goal_grounded=True,
                chunk=3,
                width=180,
                per_cell=25,
                tube=96.0,
                max_frames=240,
                smooth=True,
            ),
            label=f"{label}_reseat",
        )
    return open_red_door_missiles(
        session,
        direction="LEFT",
        dest_room=ROOM_HJ_SHAFT,
        count=5,
        cancel_beam=True,
        label=label,
        settle_frames=240,
    )


def _play_hj_shaft_to_hj_room_fast(
    session: ControllerSession,
    *,
    collect_etank_outbound: bool = False,
) -> SuperMetroidState:
    """Hi-Jump E-Tank room pass 1: kill Sova (unlocks gray door permanently), enter Boots room.

    When ``collect_etank_outbound`` is True, grabs the E-Tank immediately on the
    run in (~22f + 400f fanfare) before hopping over the plinth to kill the Sova,
    saving ~450f on R082 return (net ~220-250f faster across R080+R082 with zero
    Power Bombs spent).
    """
    from super_metroid.routes.skills.basic_moves import dismiss_item_box
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.tas.breakdown import guide_from_slice

    label = "hj_shaft_to_hj_fast"
    require_room(session, ROOM_HJ_SHAFT, label)
    entry_max_e = session.state.max_health
    # 1 Missile (100 dmg >= 40 HP) one-shots the Sova while dropping past
    # (312, 184), permanently unlocking the right gray door (bit 0x50).
    # Skip selecting Missile when taking the outbound PB Sova-skip line.
    skip_sova_pb = collect_etank_outbound and R80_PB_SOVA_SKIP and session.state.power_bombs >= 1
    if not skip_sova_pb and session.state.missiles >= 1 and session.state.selected_item != 1:
        hold(session, 1, "LEFT", "B", "SELECT", reason=f"{label}_sel_m")

    if collect_etank_outbound:
        # Arm-pump run straight LEFT+B into the E-Tank (~18f), dismiss box.
        for f in range(45):
            btns = ("LEFT", "B", "L") if (f & 1) else ("LEFT", "B")
            st = hold(session, 1, *btns, reason=f"{label}_etank_run")
            if st.max_health > entry_max_e:
                break
        if session.state.max_health > entry_max_e:
            dismiss_item_box(session, buttons=("LEFT", "B"), label=f"{label}_etank")
        entry_max_e = session.state.max_health
        # With PB>=1, skip the 90f gray-door unlock wait and drop straight into
        # the chute; kill the r12 Sova in motion with Spazer (0 dmg, 0 Missiles,
        # and roll over a free Super drop when S<4) while R82's early PB at r06
        # opens c13 and kills the respawned Sova simultaneously.
        if skip_sova_pb:
            from super_metroid.ram import read_wram_u16 as _ru16
            from super_metroid.routes.skills.beam import play_door_leg, with_pumps as _with_pumps
            from super_metroid.routes.skills.race import RolloutSession
            if session.state.selected_item != 0:
                hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_cancel")
            here = (session.state.samus_x, session.state.samus_y)
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_HJ_SHAFT,
                    guide=(here, (385, 95), (345, 95), (312, 130), (310, 198)),
                    chords=("-", "A", "L", "R", "L+B", "R+B", "L+A", "L+B+A", "R+A", "D", "D+L", "D+A", "D+L+A"),
                    goal="region",
                    goal_x=(295, 330),
                    goal_y=(170, 215),
                    chunk=2,
                    width=240,
                    per_cell=30,
                    tube=72.0,
                    lookahead_segs=2,
                    speed_weight=12.0,
                    max_frames=100,
                    extra_frames=4,
                    smooth=False,
                ),
                label=f"{label}_over_plinth",
            )
            env = getattr(session, "env", None)
            if env is not None and _ru16(env, 0x0F8C) > 0:
                # Rollout-scout a fast crouch-Spazer shot at the r12 Sova (y=200),
                # then morph-roll west to the chute (x<=186). When S<4, prefer a
                # delay d that spawns and collects a Super drop right along r12.
                start_r12 = env.em.get_state()
                s0 = session.state.super_missiles
                e0 = session.state.health
                want_super = s0 < 4
                best_super: tuple[int, list] | None = None
                best_clean: tuple[int, list] | None = None
                _morph_p = (29, 30, 31, 49, 50, 55, 56, 61, 62, 65, 121, 122)

                class _Rec:
                    def __init__(self, inner: RolloutSession) -> None:
                        self.inner, self.acts = inner, []

                    def __getattr__(self, name: str):
                        return getattr(self.inner, name)

                    def step(self, action, reason: str = ""):
                        self.acts.append(action)
                        return self.inner.step(action, reason)

                for d in range(28 if want_super else 6):
                    env.em.set_state(start_r12)
                    env.data.update_ram()
                    rec = _Rec(RolloutSession(env))
                    # Land on r12 floor (y>=200) and crouch facing LEFT (pose=40) so Spazer hits Sova.
                    for _ in range(16):
                        if rec.state.samus_y >= 200:
                            break
                        hold(rec, 1, "LEFT", reason=f"{label}_sova_fall")
                    if rec.state.pose in _morph_p:
                        hold(rec, 1, "UP", "LEFT", reason=f"{label}_sova_unm")
                    for _ in range(6):
                        if rec.state.facing == 4 and rec.state.pose not in _morph_p:
                            break
                        hold(rec, 1, "LEFT", reason=f"{label}_sova_face")
                    for _ in range(d):
                        hold(rec, 1, reason=f"{label}_sova_d")
                    # Fire 1 Spazer shot and immediately morph-roll west behind it.
                    hold(rec, 1, "LEFT", "X", reason=f"{label}_sova_shot")
                    hold(rec, 1, "DOWN", "LEFT", reason=f"{label}_sova_morph")
                    got_s = False
                    for _ in range(95):
                        if rec.state.super_missiles > s0:
                            got_s = True
                        if rec.state.samus_x <= 186 and _ru16(env, 0x0F8C) == 0 and (got_s or rec.frame >= d + 34):
                            break
                        hold(rec, 1, "LEFT", reason=f"{label}_sova_roll")
                    if _ru16(env, 0x0F8C) != 0:
                        continue
                    if rec.state.samus_x <= 192 and rec.state.health >= e0:
                        cand = (len(rec.acts), rec.acts)
                        if got_s:
                            if best_super is None or cand[0] < best_super[0]:
                                best_super = cand
                            if cand[0] <= 76:
                                break
                        elif best_clean is None or cand[0] < best_clean[0]:
                            best_clean = cand
                        # If a Super drop spawned right behind us in r12, pause briefly to grab it.
                        if want_super and not got_s:
                            drop_x = None
                            for slot in range(18):
                                if (
                                    _ru16(env, 0x1997 + 2 * slot) in (0xF337, 0xF345)
                                    and 0xEDDD <= _ru16(env, 0x1B47 + 2 * slot) < 0xEDE9
                                ):
                                    drop_x = _ru16(env, 0x1A4B + 2 * slot)
                                    break
                            if drop_x is not None and 180 <= drop_x <= 320:
                                env.em.set_state(start_r12)
                                env.data.update_ram()
                                rec2 = _Rec(RolloutSession(env))
                                for _ in range(16):
                                    if rec2.state.samus_y >= 200:
                                        break
                                    hold(rec2, 1, "LEFT", reason=f"{label}_sova_fall")
                                if rec2.state.pose in _morph_p:
                                    hold(rec2, 1, "UP", "LEFT", reason=f"{label}_sova_unm")
                                for _ in range(6):
                                    if rec2.state.facing == 4 and rec2.state.pose not in _morph_p:
                                        break
                                    hold(rec2, 1, "LEFT", reason=f"{label}_sova_face")
                                for _ in range(d):
                                    hold(rec2, 1, reason=f"{label}_sova_d")
                                hold(rec2, 1, "LEFT", "X", reason=f"{label}_sova_shot")
                                hold(rec2, 1, "DOWN", "LEFT", reason=f"{label}_sova_morph")
                                for _ in range(100):
                                    if rec2.state.super_missiles > s0 and rec2.state.samus_x <= 186:
                                        break
                                    if rec2.state.super_missiles == s0 and rec2.state.samus_x <= drop_x + 4:
                                        hold(rec2, 1, reason=f"{label}_sova_grab_wait")
                                    else:
                                        hold(rec2, 1, "LEFT", reason=f"{label}_sova_roll")
                                if rec2.state.super_missiles > s0 and rec2.state.samus_x <= 192 and rec2.state.health >= e0:
                                    cand2 = (len(rec2.acts), rec2.acts)
                                    if best_super is None or cand2[0] < best_super[0]:
                                        best_super = cand2
                                    if cand2[0] <= 80:
                                        break
                env.em.set_state(start_r12)
                env.data.update_ram()
                chosen_r12 = best_super or best_clean
                if chosen_r12 is not None:
                    for act in chosen_r12[1]:
                        session.step(act, f"{label}_r12_sova")
                    print(
                        f"[{label}] r12 Sova Spazer kill in {chosen_r12[0]}f "
                        f"(S={s0}->{session.state.super_missiles}, E={session.state.health})",
                        flush=True,
                    )
            door_tile = _tile_addr(22, 1, 32)
            chute_guide = guide_from_slice("hijump_4010M/AA41", start=54, step_px=36.0)
            here = (session.state.samus_x, session.state.samus_y)
            # Trim chute_guide to points at or past Samus's current x so beam starts cleanly.
            trimmed = tuple(pt for pt in chute_guide if pt[0] <= here[0] + 16 or pt[1] >= here[1] + 24)
            return play_door_leg(
                session,
                (
                    BeamSpec(
                        room=ROOM_HJ_SHAFT,
                        guide=(here,) + (trimmed or chute_guide),
                        chords=_with_pumps((
                            "-", "L", "R", "L+B", "L+A", "L+B+A", "D", "D+L", "D+L+B", "D+A",
                            "U", "U+L", "X", "L+X", "L+B+X", "L+A+X", "A",
                        )),
                        goal="door",
                        goal_x=(0, 60),
                        goal_y=(340, 405),
                        watch=((door_tile, 0x1000),),
                        reward=((door_tile, 0x1000, 8, 120.0), (door_tile, 0x1000, 0, 180.0)),
                        chunk=2,
                        width=260,
                        per_cell=30,
                        tube=72.0,
                        speed_weight=12.0,
                        energy_weight=8.0,
                        max_frames=260,
                        extra_frames=4,
                        moonfall=True,
                        smooth=False,
                    ),
                ),
                ROOM_HJ,
                label=f"{label}_chute_pb",
                keep=8,
                ready=lambda trial: trial.state.pose not in (42, 44, 61, 62),
            )

    # Leg 2a: Kill the Sova while staying above r10 (y<=154) so we never have to climb back up
    # or bomb c25 to unlock the right gray door. Fall back to the full-height box if needed.
    here = (session.state.samus_x, session.state.samus_y)
    sova_guide = (
        (here, (366, 115), (330, 118), (312, 145))
        if collect_etank_outbound
        else (here, (415, 139), (380, 84), (330, 115), (312, 145))
    )
    sova_spec = BeamSpec(
        room=ROOM_HJ_SHAFT,
        guide=sova_guide,
        chords=(
            "-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
            "X", "R+X", "L+X", "D+X", "D+L+X", "D+R+X", "L+l+X", "R+l+X", "D",
        ),
        goal="region",
        goal_x=(220, 385),
        goal_y=(90, 154),
        goal_words=((0x0E50, 1, 1),),
        need=((0x09C4, 1, entry_max_e),),
        watch=((0x0E50, 1), (0x0F8C, 20), (0x0CCE, 1)),
        reward=((0x0E50, 1, 1, 500.0), (0x0F8C, 20, 1, 120.0), (0x0F8C, 20, 0, 250.0)),
        chunk=3,
        width=260,
        per_cell=30,
        tube=112.0,
        energy_weight=8.0,
        max_frames=160,
        smooth=True,
    )
    try:
        play_beam(session, sova_spec, label=f"{label}_sova")
    except TimeoutError:
        # Rare offset fallback (e.g. offset=13 where Sova already crawled west of c19):
        # drop through c19 into r12 and shoot west down the r12 corridor.
        from dataclasses import replace as _replace
        play_beam(
            session,
            _replace(
                sova_spec,
                guide=(here, (415, 139), (380, 80), (312, 145), (305, 198), (240, 200)),
                goal_x=(180, 385),
                goal_y=(90, 215),
                tube=120.0,
                max_frames=180,
            ),
            label=f"{label}_sova_fb",
        )
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "Y", reason=f"{label}_beam_cancel")

    # Permanently unlock the right gray door (bit 0x50 -> $7E:D8BA & 1) by waiting
    # out its post-kill flash (~90f) and shooting it once from above r10, so pass 2
    # exits immediately without waiting ~900f for the Sova's orbit or needing PBs.
    env = getattr(session, "env", None)
    if env is not None:
        right_door = _tile_addr(6, 30, 32)
        c19_addr = _tile_addr(10, 19, 32)
        c21_addr = _tile_addr(10, 21, 32)
        kill_frame = session.frame

        def _word(addr: int) -> int:
            ram = env.data.memory.blocks[0x7E0000]
            return int(ram[addr]) | (int(ram[addr + 1]) << 8)

        def _unlocked() -> bool:
            return bool(env.data.memory.blocks[0x7E0000][0xD8BA] & 1)

        # r11..r12 is only 2 tiles tall, so Samus is forced into crouch (pose 39/40)
        # under solid r10 blocks and cannot walk horizontally without morphing.
        # Morph-roll under an open crumble column (c19/c21) — or blow open bomb
        # block c25 if both respawned — then unmorph and jump onto r09 (y<=145).
        if session.state.samus_y > 155 and not _unlocked():
            open_cols = [
                col for col, addr in ((19, c19_addr), (21, c21_addr))
                if (_word(addr) >> 12) == 0
            ]
            c25_addr = _tile_addr(10, 25, 32)
            if open_cols:
                target_col = min(open_cols, key=lambda c: abs(session.state.samus_x - (c * 16 + 8)))
                target_x = target_col * 16 + 8
                drift = "RIGHT" if target_col == 19 else "LEFT"
            else:
                # Both crumble blocks respawned: roll under bomb block c25 (x=408) and bomb it open.
                target_x = 408
                drift = "RIGHT"
            for _rise_try in range(2):
                if session.state.samus_y <= 145:
                    break
                ensure_morph(session)
                for _ in range(90):
                    sx = session.state.samus_x
                    if abs(sx - target_x) <= 3:
                        break
                    hold(session, 1, "RIGHT" if sx < target_x else "LEFT", reason=f"{label}_col_roll")
                if not open_cols and (_word(c25_addr) >> 12) != 0:
                    hold(session, 2, "X", reason=f"{label}_c25_bomb")
                    for _ in range(75):
                        if (_word(c25_addr) >> 12) == 0:
                            break
                        hold(session, 1, reason=f"{label}_c25_wait")
                unmorph(session)
                for f in range(44):
                    st = session.state
                    if st.samus_y <= 144 and st.vertical_direction == 0:
                        break
                    if st.samus_y > 144 and f < 24:
                        hold(session, 1, "A", reason=f"{label}_rise")
                    elif st.samus_y <= 148:
                        hold(session, 1, drift, reason=f"{label}_land_r09")
                    else:
                        hold(session, 1, "A", reason=f"{label}_rise")

        # Wait out the ~90f post-kill gray-door flash while standing on r09 facing RIGHT.
        # Pre-fire at >=76f when on r09 so a Spazer shot hits on the first unlocked frame;
        # always break at >=90f once dcap == 0xC00C so a lower-level jump-shot fires immediately.
        for _ in range(130):
            if _unlocked():
                break
            dcap = _word(right_door)
            elapsed = session.frame - kill_frame
            if elapsed >= 90 and dcap == 0xC00C:
                break
            sx = session.state.samus_x
            if 346 < sx < 388:
                hold(session, 1, "LEFT" if sx < 368 else "RIGHT", reason=f"{label}_safe_x")
            elif session.state.samus_y <= 155 and not session.state.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face_door")
            elif session.state.samus_y <= 155 and elapsed >= 76 and elapsed % 6 == 0:
                hold(session, 1, "X", reason=f"{label}_door_preshot")
            else:
                hold(session, 1, reason=f"{label}_unlock_wait")
        print(f"[{label}] forced gray-door unlock wait: {session.frame - kill_frame}f", flush=True)

        # Finish firing rightward Beam shots if permanent door bit 0x50 is not yet set.
        if not _unlocked() and session.state.samus_y <= 155:
            hold(session, 2, "RIGHT", reason=f"{label}_face_door")
            for f in range(56):
                if _unlocked():
                    break
                hold(session, 1, *(("X",) if f % 6 == 0 else ()), reason=f"{label}_door_shot")
        elif not _unlocked():
            for _attempt in range(3):
                if _unlocked():
                    break
                hold(session, 3, "RIGHT", reason=f"{label}_face_door")
                for f in range(42):
                    if _unlocked():
                        break
                    if f < 22:
                        hold(session, 1, "A", reason=f"{label}_door_jump")
                    elif f in (22, 26, 30):
                        hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shot")
                    else:
                        hold(session, 1, reason=f"{label}_door_fall")
        if not _unlocked():
            raise TimeoutError(f"{label}: failed to permanently unlock right gray door ($D8BA=0)")

        # Drop back into r12 (through c19 if left of E-Tank, or c25 if right) at run speed.
        if session.state.samus_y <= 155:
            drop_x = 312 if session.state.samus_x < 368 else 408
            for _ in range(90):
                if session.state.samus_y >= 175:
                    break
                sx = session.state.samus_x
                if sx > drop_x + 3:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_to_drop")
                elif sx < drop_x - 3:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_to_drop")
                else:
                    hold(session, 1, reason=f"{label}_drop")

    # Leg 2b: Morph-roll chute -> left blue door into Hi-Jump Boots Room (0xA9E5).
    door_tile = _tile_addr(22, 1, 32)
    chute_guide = guide_from_slice("hijump_4010M/AA41", start=54, step_px=36.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=chute_guide,
            chords=(
                "-", "L", "R", "L+B", "L+A", "L+B+A", "D", "D+L", "D+L+B", "D+A",
                "U", "U+L", "X", "L+X", "L+B+X", "L+A+X", "A",
            ),
            goal="door",
            goal_x=(0, 60),
            goal_y=(340, 405),
            watch=((door_tile, 0x1000),),
            reward=((door_tile, 0x1000, 0, 160.0),),
            chunk=3,
            width=240,
            per_cell=26,
            tube=72.0,
            energy_weight=8.0,
            max_frames=320,
            smooth=True,
        ),
        label=f"{label}_chute",
    )
    return wait_ordinary_room(session, ROOM_HJ, settle_frames=260, label=label)


def play_hj_shaft_to_hj_room_fast(session: ControllerSession) -> SuperMetroidState:
    """Hi-Jump E-Tank room pass 1: skip E-Tank, kill Sova (unlocks gray door permanently), enter Boots room."""
    return _play_hj_shaft_to_hj_room_fast(session, collect_etank_outbound=False)


def play_hj_shaft_to_hj_room_outbound_etank(session: ControllerSession) -> SuperMetroidState:
    """Hi-Jump E-Tank room pass 1: collect E-Tank outbound, kill Sova (permanent unlock), enter Boots room."""
    return _play_hj_shaft_to_hj_room_fast(session, collect_etank_outbound=True)


def play_hj_room_collect_fast(session: ControllerSession) -> SuperMetroidState:
    """Break the pillar + Chozo orb in one searched pass, collect Hi-Jump, and dismiss box on frame 1."""
    from super_metroid.routes.skills.basic_moves import dismiss_item_box
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.tas.breakdown import guide_from_slice

    label = "hj_room_collect_fast"
    require_room(session, ROOM_HJ, label)
    if session.state.selected_item != 0:
        select_weapon(session, 0)

    pillar_top = _tile_addr(2, 8, 16)
    pillar_bot = _tile_addr(4, 8, 16)
    orb_tile = _tile_addr(10, 3, 16)
    guide = guide_from_slice("hijump_4010M/A9E5", start=0, end=78, step_px=28.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ,
            guide=guide,
            chords=(
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
                "X", "L+X", "L+A+X", "L+B+X", "D+X", "D+A+X", "L+l+X", "L+r+X",
            ),
            goal="item",
            goal_items=ITEM_HI_JUMP,
            goal_x=(0, 255),
            goal_y=(0, 255),
            watch=((pillar_top, 0x1000), (pillar_bot, 0x1000), (orb_tile, 0x1000)),
            reward=(
                (pillar_top, 0x1000, 0, 120.0),
                (pillar_bot, 0x1000, 0, 120.0),
                (orb_tile, 0x1000, 0, 180.0),
            ),
            chunk=3,
            width=260,
            per_cell=30,
            tube=80.0,
            max_frames=300,
            smooth=True,
        ),
        label=label,
    )
    dismiss_item_box(session, buttons=("RIGHT", "B"), label=label)
    return session.state

