"""West Ocean shinespark controllers (K6).

Two pure surfaces
-----------------
1. **Over-ocean → green Super WS** (:func:`play_west_ocean_over_ocean_spark`)
   Product path. From Moat handoff lower-left ``~(49,1163)``: stutter/short
   charge → crouch-store → hop → horizontal spark across the ocean floor
   runway → Super pressure into Wrecked Ship Entrance ``0xCA08``.

2. **Spit edge → Bowling** (:func:`play_west_ocean_edge_spark`)
   VOD edge-turn-hop into mid-right blue ``0xC98E``. Useful for store/hop
   practice; **not** the Phantoon entry door.

Harness: **B**=dash, **A**=jump/activate, **DOWN**=store.

Over-ocean measured green (2026-08-10)
-------------------------------------
* Source: ``scratch/post_moat_west_ocean_spark.state`` natural ``~(49,1163)``
* Charge: ``stutter`` (also ``short``) on ocean-floor runway; full fails
  (falls off before echoes=4)
* Store arms ``$0A68``≈179; hop 4f A; pre-stand UP 4f then RIGHT+A
* Spark max_x≈2011 @ y≈1163 (green Super door lip)
* Super open → settle ``0xCA08`` ~(57,139) gs=8 (~627–650f dual)

Spit-edge bowling (prior)
-------------------------
* Spit settle ≈ ``(350, 587)`` after free-place ``(350, 550)``
* Edge ≈ ``(909, 472)``; back 8 / hop 4 → ``0xC98E`` Bowling
"""

from __future__ import annotations

from typing import Sequence

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import hold, require_room, select_weapon
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills import shinespark as spark
from super_metroid.routes.skills.shinespark import ChargeMode
from super_metroid.routes.skills.shinespark_plans import short_charge_plan


ROOM_WEST_OCEAN = 0x93FE
ROOM_BOWLING = 0xC98E  # mid-right blue (edge-spark door; not product WS)
ROOM_WS_ENTRANCE = 0xCA08  # lower green Super → product Phantoon entry

# Default hop-carry knobs (green from place spit 2026-08-06).
DEFAULT_BACK_FRAMES = 8
DEFAULT_HOP_FRAMES = 4
DEFAULT_EDGE_BUDGET = 80
DEFAULT_SPARK_TRAVEL = 400
DEFAULT_DOOR_BUDGET = 200

# Over-ocean → green Super (product) knobs — dual pure 2026-08-10.
DEFAULT_OCEAN_HOP_FRAMES = 4
DEFAULT_OCEAN_PRE_STAND = 4
DEFAULT_OCEAN_SPARK_TRAVEL = 500
DEFAULT_SUPER_DOOR_BUDGET = 280
# Late-launch spin-carry over-ocean knobs (saves 31 HP vs stock 136 HP).
ADDR_SAMUS_MOVE_HANDLER = 0x0A58
MVH_SPARK_WINDUP = 0xD068
MVH_SPARK_HORIZ = 0xD106
MVH_SPARK_CRASH = 0xD346
MVH_SPARK_RECOVER_A = 0xD3F3
MVH_SPARK_RECOVER_B = 0xD40D
SPARK_RECOVERY_HANDLERS = frozenset(
    {
        MVH_SPARK_WINDUP,
        MVH_SPARK_HORIZ,
        MVH_SPARK_CRASH,
        MVH_SPARK_RECOVER_A,
        MVH_SPARK_RECOVER_B,
    }
)
DEFAULT_LATE_LIP_X = 385
DEFAULT_LATE_APEX_Y = 1095
DEFAULT_LATE_LAUNCH_MIN_X = 665
DEFAULT_LATE_CORRIDOR_Y = (1146, 1170)
# Ocean-floor free-place (optional); natural Moat handoff needs no place.
OCEAN_FLOOR_PLACE_XY = (48, 1140)

# Free-place spit used when starting from Moat handoff for edge-spark only.
SPIT_PLACE_XY = (350, 550)


def _snap(session: ControllerSession) -> dict:
    try:
        return spark.spark_snapshot(session.env, int(session.frame))
    except Exception:  # noqa: BLE001
        st = session.state
        return {
            "x": st.samus_x,
            "y": st.samus_y,
            "pose": st.pose,
            "room": st.room_id,
            "spark_timer": st.shinespark_timer,
            "speed_echoes": st.speed_counter,
        }


def run_to_water_edge(
    session: ControllerSession,
    *,
    budget: int = DEFAULT_EDGE_BUDGET,
    y_slop: int = 24,
    label: str = "wo_edge",
) -> dict:
    """Hold RIGHT+B until water lip (y drop) or x stall."""
    y0 = int(session.state.samus_y)
    edge_x = int(session.state.samus_x)
    for i in range(budget):
        prev = int(session.state.samus_x)
        hold(session, 1, "RIGHT", "B", reason=f"{label}_{i}")
        st = session.state
        if int(st.samus_y) > y0 + y_slop:
            break
        if i > 4 and int(st.samus_x) <= prev:
            edge_x = int(st.samus_x)
            break
        edge_x = int(st.samus_x)
    return {"edge_x": edge_x, "after": _snap(session)}


def open_green_super_ws(
    session: ControllerSession,
    *,
    budget: int = DEFAULT_SUPER_DOOR_BUDGET,
    settle_frames: int = 120,
    label: str = "wo_super_ws",
) -> SuperMetroidState:
    """Select Supers and pressure the lower green door into ``0xCA08``.

    Expects Samus near the door band (x≳1900, y≈1100–1180) after an
    over-ocean spark (or free-place). Settles ordinary ``game_state==8``.
    """
    require_room(session, ROOM_WEST_OCEAN, label)
    try:
        select_weapon(session, 2)
    except RuntimeError:
        pass

    for i in range(budget):
        st = session.state
        if (
            st.room_id == ROOM_WS_ENTRANCE
            and st.door_transition == 0
            and st.game_state == 8
        ):
            hold(session, 8, reason=f"{label}_settle")
            return session.state
        if st.room_id == ROOM_WS_ENTRANCE:
            hold(session, 1, reason=f"{label}_trans")
            continue
        phase = i % 24
        if phase < 8:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_sup")
        elif phase < 14:
            hold(session, 1, "RIGHT", reason=f"{label}_face")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")

    for _ in range(settle_frames):
        st = session.state
        if (
            st.room_id == ROOM_WS_ENTRANCE
            and st.door_transition == 0
            and st.game_state == 8
        ):
            return st
        hold(session, 1, reason=f"{label}_final")

    st = session.state
    if st.room_id == ROOM_WS_ENTRANCE:
        return st
    raise TimeoutError(
        f"{label}: green Super did not open into 0xCA08 "
        f"(room=0x{st.room_id:04X} xy=({st.samus_x},{st.samus_y})): {st}"
    )


def play_west_ocean_over_ocean_spark(
    session: ControllerSession,
    *,
    hop_frames: int = DEFAULT_OCEAN_HOP_FRAMES,
    pre_stand_frames: int = DEFAULT_OCEAN_PRE_STAND,
    spark_travel: int = DEFAULT_OCEAN_SPARK_TRAVEL,
    super_budget: int = DEFAULT_SUPER_DOOR_BUDGET,
    label: str = "wo_over_ocean",
    charge_mode: ChargeMode = "stutter",
) -> SuperMetroidState:
    """Ocean-floor short-charge → spark → green Super into WS ``0xCA08``.

    Expects Samus in West Ocean at the Moat handoff / ocean-floor runway
    (natural ``~(49,1163)`` after pure Moat spark). Product charge is
    ``stutter`` (``short`` also greens); continuous ``full`` usually falls
    off the runway before echoes=4.

    sm-json: *Over Ocean Spark, In-Room* (node 13 → door 5).
    """
    require_room(session, ROOM_WEST_OCEAN, label)

    charge = spark.charge_until_boost(
        session,
        "RIGHT",
        budget=300,
        label=f"{label}_charge",
        mode=charge_mode,
    )
    if not charge.get("ok"):
        raise TimeoutError(f"{label}: charge failed: {charge} state={session.state}")

    store = spark.crouch_store(session, label=f"{label}_store")
    if not store.get("ok"):
        raise TimeoutError(f"{label}: store failed: {store} state={session.state}")

    hold(session, 2, reason=f"{label}_pre_hop")
    if hop_frames > 0:
        hold(session, hop_frames, "A", reason=f"{label}_hop")

    act = spark.activate_shinespark(
        session,
        "RIGHT",
        pre_stand_frames=pre_stand_frames,
        pre_stand_buttons=("UP",),
        hold_frames=30,
        travel_budget=spark_travel,
        label=f"{label}_spark",
    )
    if not act.get("spark_pose_seen"):
        raise TimeoutError(
            f"{label}: spark did not arm/travel: {act} state={session.state}"
        )

    st = session.state
    if st.room_id == ROOM_WS_ENTRANCE:
        hold(session, 8, reason=f"{label}_spark_enter")
        return session.state

    return open_green_super_ws(
        session,
        budget=super_budget,
        label=f"{label}_super",
    )


def play_west_ocean_to_ws(
    session: ControllerSession,
    *,
    charge_mode: ChargeMode = "stutter",
    hop_frames: int = DEFAULT_OCEAN_HOP_FRAMES,
    label: str = "west_ocean_to_ws",
) -> SuperMetroidState:
    """Product alias: over-ocean spark + Super open → ``0xCA08``."""
    return play_west_ocean_over_ocean_spark(
        session,
        charge_mode=charge_mode,
        hop_frames=hop_frames,
        label=label,
    )


def _move_handler(session: ControllerSession) -> int:
    env = getattr(session, "env", None)
    if env is None:
        return 0
    try:
        return int(read_wram_u16(env, ADDR_SAMUS_MOVE_HANDLER))
    except Exception:  # noqa: BLE001
        return 0


def play_west_ocean_late_spark(
    session: ControllerSession,
    *,
    lip_x: int = DEFAULT_LATE_LIP_X,
    apex_y: int = DEFAULT_LATE_APEX_Y,
    launch_min_x: int = DEFAULT_LATE_LAUNCH_MIN_X,
    corridor_y: tuple[int, int] = DEFAULT_LATE_CORRIDOR_Y,
    cancel_to_beam: bool = True,
    label: str = "wo_late_spark",
) -> SuperMetroidState:
    """Reactive spin-carry late shinespark across West Ocean into ``0xCA08``.

    Saves 31 HP vs stock early-launch spark (105 HP cost vs 136 HP; 20 HP
    healthier than Hermes's x≈357 launch):
      1. Settle door-entry momentum on Island 1 and run a reactive NTSC
         stutter short-charge until grounded ``speed_boosting`` (echoes≥4).
      2. Crouch-store (``$0A68 > 0``), stand, run to Island 1's right lip
         (``x ≥ lip_x``), and spin-jump across the water gap with controlled
         apex ``y ≤ apex_y`` so the descent clears beneath the hanging pillar.
      3. Once ``x ≥ launch_min_x`` inside the clear air corridor ``corridor_y``,
         unspin (``UP``) and activate a horizontal shinespark (``RIGHT+A``).
      4. Pre-select Supers during horizontal flight (``$0A58 == 0xD106``) and
         crash recovery (``$0A58 ∈ SPARK_RECOVERY_HANDLERS``), fire 1 Super
         on the first actionable frame without wall-bonking, cancel to Beam,
         and settle into Wrecked Ship Entrance ``0xCA08``.
    """
    require_room(session, ROOM_WEST_OCEAN, label)

    if int(session.state.selected_item) != 0:
        hold(session, 1, "Y", reason=f"{label}_cancel_init")

    # Wait for door-entry momentum to clear so stutter-charge aligns across
    # arbitrary entry delays and incoming poses.
    for _ in range(12):
        st = session.state
        if int(st.pose) == 1 and int(st.velocity_x) == 0 and int(st.momentum_x) == 0:
            break
        hold(session, 1, reason=f"{label}_settle_entry")

    # Reactive stutter short-charge, stopping as soon as grounded speed_boosting.
    plan = short_charge_plan(
        "NTSC",
        stutter=True,
        store_on_last=False,
        direction="RIGHT",
        dash_button="B",
    )
    for i, btns in enumerate(plan):
        st = session.state
        if bool(st.speed_boosting) and int(st.velocity_y) == 0:
            break
        hold(session, 1, *btns, reason=f"{label}_stutter_{i}")
    for i in range(15):
        st = session.state
        if bool(st.speed_boosting) and int(st.velocity_y) == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_stutter_pad_{i}")
    if not bool(session.state.speed_boosting):
        raise TimeoutError(
            f"{label}: stutter charge failed (x={session.state.samus_x} "
            f"sc={session.state.speed_counter}): {session.state}"
        )

    # Crouch-store until $0A68 arms.
    for i in range(16):
        hold(session, 1, "DOWN", reason=f"{label}_store_{i}")
        if int(session.state.shinespark_timer) > 0:
            break
    if int(session.state.shinespark_timer) <= 0:
        raise TimeoutError(f"{label}: crouch-store did not arm $0A68: {session.state}")

    # Stand up and dash to Island 1's right lip.
    hold(session, 1, "UP", reason=f"{label}_stand")
    for i in range(100):
        if int(session.state.samus_x) >= lip_x:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_run_lip_{i}")

    # Spin-jump carry over water gap, releasing A at apex_y to pass cleanly
    # underneath the hanging pillar (cols 37..41, y≤1104).
    for jf in range(36):
        hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_spin_up_{jf}")
        if int(session.state.samus_y) <= apex_y:
            break

    # Coast in spin until inside the clear horizontal corridor at x ≥ launch_min_x.
    corridor_lo, corridor_hi = corridor_y
    launched = False
    for i in range(90):
        st = session.state
        if int(st.shinespark_timer) <= 4 or int(st.samus_y) > 1220:
            break
        if int(st.samus_x) >= launch_min_x and corridor_lo <= int(st.samus_y) <= corridor_hi:
            hold(session, 1, "UP", reason=f"{label}_unspin")
            for k in range(6):
                hold(session, 1, "RIGHT", "A", reason=f"{label}_activate_{k}")
                if spark.is_spark_pose(int(session.state.pose)) or _move_handler(session) in (
                    MVH_SPARK_WINDUP,
                    MVH_SPARK_HORIZ,
                ):
                    launched = True
                    break
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_coast_{i}")
    if not launched:
        st = session.state
        raise TimeoutError(
            f"{label}: late spark launch missed (xy=({st.samus_x},{st.samus_y}) "
            f"timer={st.shinespark_timer}): {st}"
        )

    return finish_ocean_spark(session, cancel_to_beam=cancel_to_beam, label=label)


def finish_ocean_spark(
    session: ControllerSession,
    *,
    cancel_to_beam: bool = True,
    label: str = "wo_spark",
) -> SuperMetroidState:
    """Ride a live eastbound West Ocean spark through the green door into ``0xCA08``.

    Selects Supers in flight, waits out the crash, fires one Super on the first
    actionable frame, cancels to beam and settles in the Wrecked Ship Entrance.
    """
    # Fly horizontally across ocean, pre-selecting Supers during flight.
    for i in range(160):
        st = session.state
        mvh = _move_handler(session)
        if mvh == MVH_SPARK_CRASH or int(st.samus_x) >= 2008:
            break
        if mvh == MVH_SPARK_HORIZ and int(st.selected_item) != 2 and i % 2 == 0:
            hold(session, 1, "RIGHT", "SELECT", reason=f"{label}_fly_sel")
        else:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_fly")

    # Crash recovery → 1 Super into green door → optional cancel to Beam → settle 0xCA08.
    supers_before = int(session.state.super_missiles)
    fired = False
    for i in range(380):
        st = session.state
        if (
            int(st.room_id) == ROOM_WS_ENTRANCE
            and int(st.game_state) == 8
            and int(st.door_transition) == 0
        ):
            return st
        if (
            int(st.room_id) == ROOM_WS_ENTRANCE
            or int(st.game_state) != 8
            or int(st.door_transition) != 0
        ):
            hold(session, 1, reason=f"{label}_trans")
            continue
        mvh = _move_handler(session)
        if mvh in SPARK_RECOVERY_HANDLERS:
            if int(st.selected_item) != 2 and i % 2 == 0:
                hold(session, 1, "SELECT", reason=f"{label}_rec_sel")
            else:
                hold(session, 1, reason=f"{label}_rec")
            continue
        if not fired and int(st.super_missiles) < supers_before:
            fired = True
        if not fired:
            if int(st.selected_item) != 2:
                if i % 2 == 0:
                    hold(session, 1, "SELECT", reason=f"{label}_sel")
                else:
                    hold(session, 1, reason=f"{label}_sel_wait")
            else:
                if i % 3 == 0:
                    hold(session, 1, "X", reason=f"{label}_fire_super")
                else:
                    hold(session, 1, reason=f"{label}_fire_wait")
        else:
            if cancel_to_beam and int(st.selected_item) != 0:
                hold(session, 1, "Y", "RIGHT", "B", reason=f"{label}_cancel_enter")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_enter")

    st = session.state
    raise TimeoutError(
        f"{label}: did not settle in 0xCA08 (room=0x{st.room_id:04X} "
        f"xy=({st.samus_x},{st.samus_y}) gs={st.game_state} dt={st.door_transition}): {st}"
    )


def play_west_ocean_edge_spark(
    session: ControllerSession,
    *,
    back_frames: int = DEFAULT_BACK_FRAMES,
    hop_frames: int = DEFAULT_HOP_FRAMES,
    aim_buttons: Sequence[str] = ("RIGHT",),
    edge_budget: int = DEFAULT_EDGE_BUDGET,
    spark_travel: int = DEFAULT_SPARK_TRAVEL,
    door_budget: int = DEFAULT_DOOR_BUDGET,
    accept_rooms: frozenset[int] | None = None,
    label: str = "wo_edge_spark",
    charge_mode: ChargeMode = "full",
) -> SuperMetroidState:
    """Charge → edge → store → turn back → hop → spark into mid-right door.

    Expects Samus already on a **dry spit** in West Ocean (not lower-left water).
    Default accept room is Bowling Alley ``0xC98E`` (practice / wrong door for
    Phantoon — use :func:`play_west_ocean_over_ocean_spark` for ``0xCA08``).

    ``charge_mode``: ``full`` (continuous dash), ``short`` (magic frames), or
    ``stutter`` (stutter-walk + short). Short modes charge near the spit start
    so the edge run can be a short walk with echoes already up — or charge
    while approaching the edge when space is tight.
    """
    require_room(session, ROOM_WEST_OCEAN, label)
    if accept_rooms is None:
        accept_rooms = frozenset({ROOM_BOWLING})

    # 1) speed charge (full continuous, or short/stutter magic-frame)
    charge = spark.charge_until_boost(
        session,
        "RIGHT",
        budget=250,
        label=f"{label}_charge",
        mode=charge_mode,
    )
    if not charge.get("ok"):
        raise TimeoutError(f"{label}: charge failed: {charge} state={session.state}")

    # 2) water edge (keep dash if full echoes so boost survives the approach)
    edge = run_to_water_edge(session, budget=edge_budget, label=f"{label}_edge")

    # 3) store AT edge (required — turning back without store wipes echoes)
    store = spark.crouch_store(session, label=f"{label}_store")
    if not store.get("ok"):
        raise TimeoutError(
            f"{label}: store failed at edge {edge}: {store} state={session.state}"
        )

    # 4) turn back a few steps
    if back_frames > 0:
        hold(session, back_frames, "LEFT", reason=f"{label}_back")

    # 5) hop up a few tiles
    hold(session, 2, reason=f"{label}_pre_hop")
    if hop_frames > 0:
        hold(session, hop_frames, "A", reason=f"{label}_hop")

    # 6) activate horizontal (or aimed) spark
    act = spark.activate_shinespark(
        session,
        *aim_buttons,
        pre_stand_frames=0 if spark.is_spark_pose(int(session.state.pose)) else 2,
        pre_stand_buttons=("UP",),
        hold_frames=20,
        travel_budget=spark_travel,
        label=f"{label}_spark",
    )

    # 7) finish door (blue: X + RIGHT)
    for i in range(door_budget):
        st = session.state
        if st.room_id in accept_rooms and st.door_transition == 0 and st.game_state == 8:
            hold(session, 8, reason=f"{label}_settle")
            return session.state
        if st.room_id in accept_rooms:
            hold(session, 1, reason=f"{label}_door_trans")
            continue
        if st.room_id != ROOM_WEST_OCEAN:
            # unexpected room — still return if left ocean
            hold(session, 8, reason=f"{label}_other_room")
            return session.state
        if i % 5 < 2:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_door_x")
        elif i < 40:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_door_a")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_door_walk")

    # settle leftover transition
    for _ in range(120):
        st = session.state
        if st.door_transition == 0 and st.game_state == 8 and st.room_id != ROOM_WEST_OCEAN:
            return st
        hold(session, 1, reason=f"{label}_final_settle")

    st = session.state
    if st.room_id in accept_rooms or st.room_id != ROOM_WEST_OCEAN:
        return st
    raise TimeoutError(
        f"{label}: no door after edge spark "
        f"(room=0x{st.room_id:04X} xy=({st.samus_x},{st.samus_y}) "
        f"act={act.get('spark_pose_seen')} max_x={act.get('max_x')} "
        f"edge={edge}): {st}"
    )


# PRKD reaches West Ocean without Speed Booster: no spark, so a beam leg runs
# the floor corridor (rows 69-73) and hops its pits to the green door seat.
_FLOOR_RUN_GUIDE = ((39, 1163), (400, 1163), (800, 1163), (1200, 1163), (1600, 1163), (1990, 1163))


def play_west_ocean_floor_run(session: ControllerSession) -> SuperMetroidState:
    """No-Speed West Ocean: searched arm-pumped floor run + early mid-air Super into ``0xCA08``.

    Pre-selects Supers on entry (0 extra frames) so the final leg fires exactly
    one Super in flight and runs straight through the open green door without
    stopping, keeping the remaining Super for the Main Shaft floor hatch.
    """
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps

    label = "west_ocean_floor_run"
    require_room(session, ROOM_WEST_OCEAN, label)
    s0 = int(session.state.super_missiles)
    if s0 < 1:
        raise RuntimeError(f"{label}: green door needs 1 Super: {session.state}")
    for i in range(8):
        if int(session.state.selected_item) == 2:
            break
        btns = ["RIGHT", "B"] + (["SELECT"] if i % 2 == 0 else [])
        hold(session, 1, *btns, reason=f"{label}_sel_super")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_WEST_OCEAN, guide=(here, *_FLOOR_RUN_GUIDE[1:]),
        chords=with_pumps(("R+B", "R+B+A", "R+A", "R", "A", "R+B+D", "-")),
        goal="region", goal_x=(1925, 2005), goal_y=(1130, 1180),
        chunk=4, width=220, per_cell=25, tube=96.0, speed_weight=6.0,
        no_damage=True, max_frames=700, extra_frames=12,
    ), label=f"{label}_run")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(session, BeamSpec(
        room=ROOM_WEST_OCEAN, guide=(here, (1995, 1163), (2036, 1163)),
        chords=with_pumps(("R+B", "R+B+A", "R+A", "R", "A", "R+B+X", "R+B+A+X", "R+A+X", "R+X", "-")),
        goal="door", goal_x=(2005, 2048), goal_y=(1120, 1185),
        goal_words=((0x09CA, 1, s0 - 1),),
        chunk=2, width=180, per_cell=32, tube=96.0, speed_weight=8.0,
        no_damage=True, max_frames=100, extra_frames=6,
        watch=((0x09CA, 1), (0x0CCE, 1)),
        reward=((0x09CA, 1, s0 - 1, 140.0),),
        need=((0x09CA, 1, s0), (0x09CA, 1, s0 - 1)),
    ), label=f"{label}_door")
    return wait_ordinary_room(session, ROOM_WS_ENTRANCE, settle_frames=260, label=label)


__all__ = [
    "DEFAULT_BACK_FRAMES",
    "DEFAULT_HOP_FRAMES",
    "DEFAULT_OCEAN_HOP_FRAMES",
    "DEFAULT_OCEAN_PRE_STAND",
    "OCEAN_FLOOR_PLACE_XY",
    "ROOM_BOWLING",
    "ROOM_WEST_OCEAN",
    "ROOM_WS_ENTRANCE",
    "SPIT_PLACE_XY",
    "finish_ocean_spark",
    "open_green_super_ws",
    "play_west_ocean_edge_spark",
    "play_west_ocean_floor_run",
    "play_west_ocean_late_spark",
    "play_west_ocean_over_ocean_spark",
    "play_west_ocean_to_ws",
    "run_to_water_edge",
]
