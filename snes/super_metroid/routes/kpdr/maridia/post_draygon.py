"""Restore-free movement from Draygon through the post-Plasma Maridia return."""

from collections.abc import Callable
from functools import partial

from super_metroid.combat.draygon import DraygonCleanConfig, play_draygon_clean_fight_and_exit, race_draygon_plan
from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    beam_door_exit,
    ensure_morph,
    fly_gates,
    hold,
    hold_until,
    read_room_tile_type,
    require_room,
    space_jump_want_a,
    stand_fully,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.maridia.halfie_climb import (
    ROOM_COLOSSEUM,
    ROOM_DRAYGON,
    ROOM_HALFIE_CLIMB,
    ROOM_PRECIOUS,
)
from super_metroid.routes.runtime import ControllerSession

ROOM_SPACE_JUMP = 0xD9AA
ROOM_EAST_CACTUS = 0xDA2B
ROOM_WEST_CACTUS = 0xD9FE
ROOM_BUTTERFLY = 0xD5EC
ROOM_PLASMA = 0xD2AA
ROOM_PLASMA_TUTORIAL = 0xD27E
ROOM_PLASMA_SPARK = 0xD340
ROOM_KASSIUZ = 0xD387
ROOM_TOILET_BOWL = 0xD408
ROOM_CRAB_TUNNEL = 0xD08A
ROOM_CRAB_HOLE = 0xD21C
ROOM_BOYON_GATE = 0xCF80
ROOM_WAREHOUSE_ENTRANCE = 0xA6A1
ROOM_RECHARGE_PASSAGE = 0xD81A
ROOM_MARIDIA_RECHARGE = 0xD9D4
ITEM_SPACE_JUMP = 0x0200
SELECTED_MISSILE = 1
SELECTED_SUPER = 2
RUNNING = 1
SPIN_JUMP = 3
FACING_RIGHT = 8
RISING = 1
FALLING = 2


def _climb(
    session: ControllerSession, *,
    shaft_x: int, ledge_y: int, label: str, fall_speed: int = 2,
) -> None:
    if not session.state.equipped_items & ITEM_SPACE_JUMP:
        raise RuntimeError(f"{label}: Space Jump is required")
    jump_held = False
    for _ in range(340):
        state = session.state
        if state.samus_y <= ledge_y:
            return
        if state.samus_x < shaft_x - 3:
            steer = ("RIGHT",)
        elif state.samus_x > shaft_x + 3:
            steer = ("LEFT",)
        else:
            steer = ()
        jump = space_jump_want_a(state, jump_held, fall_speed=fall_speed)
        if jump and state.vertical_direction == 0 and not steer:
            steer = ("RIGHT",) if state.samus_x <= shaft_x else ("LEFT",)
        keys = (*steer, "B") if steer else ()
        hold(session, 1, *keys, *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: failed to climb to y={ledge_y}: {session.state}")


def _walk_back(session: ControllerSession, x: int, y: int, *, label: str) -> None:
    """Hop back to a known floor spot (the room entry) after losing a climb."""
    jump_held = False
    held = last_x = still = 0
    for _ in range(300):
        state = session.state
        dx = x - state.samus_x
        grounded = state.vertical_direction == 0
        if grounded and abs(dx) <= 20 and abs(state.samus_y - y) <= 24:
            return
        still = still + 1 if state.samus_x == last_x else 0
        last_x = state.samus_x
        # Hop only when a ledge face blocks the walk.
        jump = (grounded and not jump_held and still >= 8) or (jump_held and held < 24)
        held = held + 1 if jump else 0
        keys = ("RIGHT", "B") if dx > 12 else ("LEFT", "B") if dx < -12 else ()
        hold(session, 1, *keys, *(("A",) if jump else ()), reason=f"{label}_walk_back")
        jump_held = jump
    raise TimeoutError(f"{label}: could not walk back to ({x},{y}): {session.state}")


def _fly(
    session: ControllerSession, gates: tuple[tuple[int, int | None], ...], *,
    label: str, fall_speed: int = 2, timeout: int = 600, recoveries: int = 0,
) -> None:
    """Pass each ``(x, y)`` gate in order: steer to ``x`` and Space Jump up to ``y``.

    ``y=None`` is a run that only needs ``x``. Gate heights belong in open
    spaces wide enough for the drift toward the next column. A small dead
    zone keeps Samus from turning around mid-spin, which kills her momentum.

    With ``recoveries``, landing well below the last passed gate (a knockback)
    or standing wedged returns to the entry spot and restarts the first gate
    still above Samus, that many times at most.
    """
    if not session.state.equipped_items & ITEM_SPACE_JUMP:
        raise RuntimeError(f"{label}: Space Jump is required")
    jump_held = False
    index = still = 0
    start = (session.state.samus_x, session.state.samus_y)
    last = start
    while index < len(gates):
        gate_x, gate_y = gates[index]
        passed_y = gates[index - 1][1] if index else None
        for _ in range(timeout):
            state = session.state
            here = (state.samus_x, state.samus_y)
            still = still + 1 if here == last else 0
            last = here
            grounded = state.vertical_direction == 0
            fell = passed_y is not None and grounded and state.samus_y > passed_y + FALL_BACK_PX
            if recoveries and (fell or still >= WEDGED_FRAMES):
                recoveries -= 1
                _walk_back(session, *start, label=label)
                floor = session.state.samus_y - 40
                index = next(i for i, (_, y) in enumerate(gates) if y is None or y < floor)
                jump_held, still = False, 0
                break
            dx = gate_x - state.samus_x
            climbing = gate_y is not None and state.samus_y > gate_y
            if not climbing and abs(dx) <= 6:
                index += 1
                break
            if dx > 6:
                steer: tuple[str, ...] = ("RIGHT",)
            elif dx < -6:
                steer = ("LEFT",)
            else:
                steer = ()
            jump = gate_y is not None and space_jump_want_a(state, jump_held, fall_speed=fall_speed)
            if jump and state.vertical_direction == 0 and not steer:
                # Take off the way Samus faces: turning on takeoff gives a
                # plain jump, which cannot chain into Space Jump.
                steer = ("RIGHT",) if state.facing == FACING_RIGHT else ("LEFT",)
            if jump and state.vertical_direction == 0 and (steer == ("RIGHT",)) != (state.facing == FACING_RIGHT):
                # Moonwalk is on: turn without B before the spin takeoff.
                hold(session, 1, *steer, reason=f"{label}_turn")
                jump_held = False
                continue
            if jump and state.vertical_direction == 0 and state.movement_type != RUNNING:
                # A jump out of a standing or landing pose is a plain jump,
                # which cannot chain into Space Jump: start the run first.
                hold(session, 1, *steer, "B", reason=f"{label}_run_up")
                jump_held = False
                continue
            keys = (*steer, "B") if steer else ()
            hold(session, 1, *keys, *(("A",) if jump else ()), reason=label)
            jump_held = jump
        else:
            raise TimeoutError(f"{label}: missed gate ({gate_x},{gate_y}): {session.state}")


def _beam_exit(
    session: ControllerSession, target_room: int, direction: str, *, label: str,
    shoot_y: tuple[int, int] = (118, 144), hop: bool = False,
) -> SuperMetroidState:
    """Run (or with ``hop``, jump from the ledge) through a hatch, shooting its cap."""
    jump_held = False
    for frame in range(120):
        state = session.state
        if state.game_state != 8 or state.door_transition:
            return wait_ordinary_room(session, target_room, settle_frames=280, label=label)
        shoot = shoot_y[0] <= state.samus_y <= shoot_y[1] and frame % 7 == 0
        # A hatch above a ledge is entered airborne: take off once the cap
        # shot is out, and hold the jump on the rise.
        jump = hop and frame >= 2 and (
            state.vertical_direction == RISING or (state.vertical_direction == 0 and not jump_held)
        )
        hold(session, 1, direction, "B", *(("X",) if shoot else ()), *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: missed the door to 0x{target_room:04X}: {session.state}")


def play_draygon_clean_room(session: ControllerSession) -> SuperMetroidState:
    """Defeat Draygon restore-free via reactive shinesparks and settle in Space Jump Room."""
    label = "draygon_clean"
    require_room(session, ROOM_DRAYGON, label)
    if session.state.equipped_beams & 0x0004:
        play_draygon_clean_fight_and_exit(session)
    else:
        # Keep the Super: the gate on row 227 takes one, and without it that row
        # farms Hirus for a drop (2,306f on one entry) against 706f here.
        # An entry without one cannot keep it: ask only for what Samus brought.
        keep = min(1, session.state.super_missiles)
        base = DraygonCleanConfig(break_br_turret=True, low_hp_fallback=60, max_fight_frames=13500, keep_supers=keep)
        play_draygon_clean_fight_and_exit(session, config=race_draygon_plan(session, base))
    if session.state.room_id != ROOM_SPACE_JUMP or session.state.game_state != 8 or session.state.door_transition:
        raise RuntimeError(f"{label}: expected settled 0xD9AA, got {session.state}")
    return session.state


def play_space_jump_pickup(session: ControllerSession) -> SuperMetroidState:
    """Crack the Chozo orb at (72,136), cross the pit, collect Space Jump, and wait fanfare."""
    label = "space_jump_pickup"
    require_room(session, ROOM_SPACE_JUMP, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Fire a beam left on entry to crack the Chozo orb (72,136) before reaching the pedestal.
    hold(session, 2, "LEFT", "X", reason=f"{label}_crack_orb")
    for k in range(240):
        state = session.state
        if state.equipped_items & ITEM_SPACE_JUMP:
            break
        shoot = k % 18 == 12
        if state.samus_x < 68:
            btns: tuple[str, ...] = ("RIGHT",)
        elif state.samus_x > 165:
            btns = ("LEFT", "B", "A") if state.samus_x <= 198 else ("LEFT", "B")
        elif state.samus_y > 142 and state.vertical_direction == 0:
            btns = ("LEFT", "B", "A")
        elif state.samus_x > 125 and state.vertical_direction == 1:
            btns = ("LEFT", "B", "A")
        else:
            btns = ("LEFT", "X") if shoot else ("LEFT",)
        hold(session, 1, *btns, reason=f"{label}_approach")
    if not (session.state.equipped_items & ITEM_SPACE_JUMP and session.state.collected_items & ITEM_SPACE_JUMP):
        raise TimeoutError(f"{label}: Space Jump bit 0x0200 not set: {session.state}")
    x0 = session.state.samus_x
    for k in range(440):
        if k >= 350:
            hold(session, 1, "RIGHT", reason=f"{label}_wait_control")
            if session.state.samus_x > x0:
                return session.state
        else:
            hold(session, 1, reason=f"{label}_fanfare")
    raise TimeoutError(f"{label}: fanfare did not return control: {session.state}")


def play_space_jump_room_exit(session: ControllerSession) -> SuperMetroidState:
    """Run off the item pedestal and jump straight to the east hatch."""
    label = "space_jump_room_exit"
    require_room(session, ROOM_SPACE_JUMP, label)
    if not session.state.equipped_items & ITEM_SPACE_JUMP:
        raise RuntimeError(f"{label}: Space Jump is required")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # The short ceiling over the pedestal cuts off a jump from the item.
    # Drop to the lower floor and take off beneath the right ledge.
    hold_until(
        session, lambda s: s.samus_x >= 168 and s.samus_y >= 187 and s.vertical_direction == 0,
        "RIGHT", "B", timeout=95, reason=f"{label}_drop",
    )
    hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_takeoff")
    hold_until(
        session, lambda s: s.samus_y <= 128 and s.samus_x >= 192,
        "RIGHT", "B", "A", timeout=45, reason=f"{label}_jump_to_hatch",
    )
    return _beam_exit(session, ROOM_DRAYGON, "RIGHT", label=label)


def play_draygon_room_exit(session: ControllerSession) -> SuperMetroidState:
    """Cross the empty boss arena and chain Space Jumps to the top hatch."""
    label = "draygon_room_exit"
    require_room(session, ROOM_DRAYGON, label)
    hold_until(
        session, lambda s: s.samus_x >= 390,
        "RIGHT", "B", timeout=145, reason=f"{label}_runway",
    )
    _climb(session, shaft_x=390, ledge_y=138, label=f"{label}_climb")
    return _beam_exit(session, ROOM_PRECIOUS, "RIGHT", label=label)


def play_precious_space_jump(session: ControllerSession) -> SuperMetroidState:
    """Climb the gap west of the middle platform and leave for Colosseum."""
    label = "precious_space_jump"
    require_room(session, ROOM_PRECIOUS, label)
    _climb(session, shaft_x=90, ledge_y=114, fall_speed=1, label=f"{label}_climb")
    return _beam_exit(session, ROOM_COLOSSEUM, "LEFT", label=label)


# Colosseum (0xD72A) east shaft, red hatch (x=1760..1791, y=96..159) and the
# two one-screen rooms behind it that hold the Maridia Energy Recharge.
COLOSSEUM_CLIMB_GATES: tuple[tuple[int, int | None], ...] = (
    (1660, 110),    # rise in the open shaft x=1568..1727
    (1748, 110),    # drift over the hatch ledge (top y=160)
)
RED_HATCH_MISSILES = 5
RED_HATCH_CAP = (6, 110)    # (row, col) of the cap's shot block
RED_HATCH_X = 1760
SHOT_BLOCK = 0xC
STATION_STAND_X = 100
PASSAGE_EAST_LIP = (52,)    # pit x=64..191
PASSAGE_WEST_LIP = (212,)   # take off before the pit
STATION_LIP = (98,)         # the station floor sits below the hatch ledge
STATION_HOP = 8             # a taller jump hits the slopes over the hatch
PASSAGE_HOP = 20
PASSAGE_FLOOR_Y = 144
COLOSSEUM_TAKEOFF_X = 1744  # east platform starts at x=1696
COLOSSEUM_CRUISE_Y = 112
COLOSSEUM_HOP = 6
COLOSSEUM_DODGE_X = 56      # look-ahead for drifting enemies (0 disables)
COLOSSEUM_DODGE_TOP = 96
COLOSSEUM_DODGE_LOW = 116
COLOSSEUM_FLOOR_Y = 220     # below the pillar caps: climb back up
ITEM_MORPH_BALL = 0x0004
# East Cactus Alley (0xDA2B), east hatch (1240,395) -> west hatch (y=96..159).
CACTUS_TOP_X = 596          # shaft x=544..639 between the first pillar and rock
CACTUS_TOP_Y = 112
CACTUS_DROP_X = 585
CACTUS_LOW_Y = 408
CACTUS_LOW_HOP = 8
CACTUS_RISE_X = 336
CACTUS_POCKET_Y = 318
CACTUS_ROLL_END_X = 190
CACTUS_WEST_GATES: tuple[tuple[int, int | None], ...] = ((110, 118),)
# Plasma Room (0xD2AA): lower floor y=651, then the pedestal at x=395.
BEAM_PLASMA = 0x0008
PLASMA_FLOOR_Y = 640
PLASMA_SHAFT_X = 256        # middle of the lower shaft, x=208..303
PLASMA_SHAFT_END_Y = 600
PLASMA_HOP_X = 352
PLASMA_HOP_FRAMES = 6
PLASMA_STEP_Y = 636
PLASMA_FANFARE_MIN = 340    # frames before the LEFT probe starts


def _select_item(session: ControllerSession, item: int, *, label: str) -> None:
    for frame in range(60):
        if session.state.selected_item == item:
            return
        hold(session, 1, *(("SELECT",) if frame % 2 == 0 else ()), reason=f"{label}_select")
    raise TimeoutError(f"{label}: could not select item {item}: {session.state}")


def _ledge_floaters(session: ControllerSession) -> list:
    x, y = session.state.samus_x, session.state.samus_y
    near = [e for e in list_enemies(session) if abs(e.x - x) < 56 and abs(e.y - y) < 28]
    return near if y <= 150 else []


def _beam_off_floaters(session: ControllerSession, *, label: str) -> None:
    """Shoot down a drifter that has reached the hatch ledge before using ammo."""
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    for frame in range(180):
        state = session.state
        near = _ledge_floaters(session)
        if not near:
            return
        dx, dy = near[0].x - state.samus_x, near[0].y - state.samus_y
        if abs(dx) <= 14 and abs(dy) <= 14:
            keys: tuple[str, ...] = ("A",) if (state.vertical_direction == 0 and frame % 20 < 8) else (("DOWN",) if state.vertical_direction != 0 else ("LEFT" if state.samus_x > 1746 else "RIGHT",))
        else:
            wants_right, right = dx > 6, state.facing == FACING_RIGHT
            keys = ("RIGHT" if wants_right else "LEFT",) if ((dx < -6 and right) or (wants_right and not right)) else ()
        hold(session, 1, *keys, *(("X",) if frame % 4 == 0 else ()), reason=f"{label}_clear_ledge")


def _open_red_hatch(session: ControllerSession, *, label: str) -> None:
    """Shoot the red hatch from its ledge until the live cap block is gone."""
    if session.state.missiles < RED_HATCH_MISSILES:
        raise RuntimeError(f"{label}: the red hatch needs {RED_HATCH_MISSILES} Missiles")
    _select_item(session, SELECTED_MISSILE, label=label)
    fire_held, ammo, quiet = False, session.state.missiles, 0
    for _ in range(300):
        state = session.state
        if read_room_tile_type(session.env, *RED_HATCH_CAP) != SHOT_BLOCK:
            break
        if _ledge_floaters(session):
            _beam_off_floaters(session, label=label)
            _select_item(session, SELECTED_MISSILE, label=label)
            fire_held = False
            continue
        # Fire level and facing the hatch; after five shots, let the last
        # ones land before spending another.
        level = 100 <= state.samus_y <= 150
        facing = state.facing == FACING_RIGHT
        spent = ammo - state.missiles
        quiet = quiet + 1 if spent >= RED_HATCH_MISSILES else 0
        ready = spent < RED_HATCH_MISSILES or quiet % 40 == 39
        # With no spare Missile, hold fire while an enemy floats in the line:
        # one stray shot would leave the hatch closed for good.
        spare = state.missiles > RED_HATCH_MISSILES - spent
        blocked = not spare and any(state.samus_x - 8 < e.x < RED_HATCH_X
                                    and abs(e.y - state.samus_y) < 28 for e in list_enemies(session))
        fire = level and facing and ready and not blocked and not fire_held and state.missiles > 0
        keys: tuple[str, ...] = () if facing and (state.samus_x >= 1735 or not level) else ("RIGHT",)
        hold(session, 1, *keys, *(("X",) if fire else ()), reason=f"{label}_hatch")
        fire_held = fire
    else:
        raise TimeoutError(f"{label}: the red hatch is still closed: {session.state}")
    hold(session, 1, "Y", reason=f"{label}_beam")


def _carry_through(
    session: ControllerSession, target_room: int, direction: str, *, label: str,
    takeoff_x: tuple[int, ...] = (), hop: int = 40, cap_x: int | None = None,
    floor_y: int = 128, timeout: int = 200,
) -> SuperMetroidState:
    """Run through a hatch without ever letting go, so run speed survives it.

    ``takeoff_x`` are pit lips: jump when running past one and hold the jump
    for at most ``hop`` frames. ``cap_x`` is where the closed blue cap comes
    into range: one shot fires there at hatch height, and again only if the
    cap stops Samus.
    """
    forward = 1 if direction == "RIGHT" else -1
    jump_held = fired = False
    last_x, stall, held = session.state.samus_x, 0, 0
    for _ in range(timeout + 260):
        state = session.state
        if state.room_id == target_room and state.game_state == 8 and not state.door_transition:
            return state
        if state.game_state != 8 or state.door_transition:
            hold(session, 1, direction, "B", reason=f"{label}_door")
            continue
        grounded = state.vertical_direction == 0
        stall = stall + 1 if state.samus_x == last_x else 0
        last_x = state.samus_x
        rising = state.vertical_direction == RISING and jump_held and held < hop
        if grounded:
            # Only a running takeoff gives the spin that can Space Jump.
            ready = state.movement_type == RUNNING and any(
                0 <= forward * (state.samus_x - lip) <= 20 for lip in takeoff_x
            )
            jump = not jump_held and (ready or stall >= 10)
        else:
            behind = any(0 <= forward * (state.samus_x - lip) <= 100 for lip in takeoff_x)
            jump = rising or (
                behind and state.movement_type == SPIN_JUMP and state.samus_y >= floor_y
                and space_jump_want_a(state, jump_held, fall_speed=1)
            )
        held = held + 1 if jump else 0
        in_range = cap_x is not None and forward * (state.samus_x - cap_x) >= 0
        level = 114 <= state.samus_y <= 150
        fire = in_range and level and (not fired or stall % 12 == 6)
        keys = (direction, "B", *(("A",) if jump else ()), *(("X",) if fire else ()))
        hold(session, 1, *keys, reason=label)
        jump_held, fired = jump, fired or fire
    raise TimeoutError(f"{label}: missed the hatch to 0x{target_room:04X}: {session.state}")


def _use_energy_station(session: ControllerSession, *, label: str) -> None:
    """Walk into the station until it fills the tank and gives control back."""
    require_room(session, ROOM_MARIDIA_RECHARGE, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    for _ in range(420):
        state = session.state
        if state.health >= state.max_health:
            return
        hold(session, 1, "RIGHT", *(("B",) if state.samus_x < STATION_STAND_X - 40 else ()), reason=f"{label}_station")
    raise TimeoutError(f"{label}: the station did not fill the tank: {session.state}")


def _leave_station(session: ControllerSession, *, label: str) -> None:
    """Hold west until the station releases Samus and she is running."""
    start = session.state.samus_x
    for _ in range(200):
        if session.state.samus_x < start - 1:
            return
        hold(session, 1, "LEFT", "B", reason=f"{label}_leave_station")
    raise TimeoutError(f"{label}: still at the station: {session.state}")


def _cross_colosseum_west(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Space Jump west above the pillars to the Halfie Climb hatch."""
    jump_held = fire_held = False
    recoveries = held = 0
    for _ in range(1500):
        state = session.state
        if state.game_state != 8 or state.door_transition or state.room_id != ROOM_COLOSSEUM:
            return wait_ordinary_room(session, ROOM_HALFIE_CLIMB, settle_frames=300, label=label)
        # Leave the east platform in a spin, then hold it in the open band
        # above the pillar tops. One shot opens the cap from close range.
        grounded = state.vertical_direction == 0
        if state.samus_y > COLOSSEUM_FLOOR_Y:
            if recoveries >= 3:
                raise RuntimeError(f"{label}: fell out of the flight band three times: {state}")
            recoveries += 1
            fly_gates(session, ((max(90, state.samus_x - 90), 118),), label=f"{label}_recover", fall_speed=1)
            jump_held = False
            continue
        # A drifting enemy ahead costs the run speed on contact: hop over one
        # level with or below Samus, sink under one above her.
        threshold = COLOSSEUM_CRUISE_Y
        ahead = [e for e in list_enemies(session)
                 if 0 < state.samus_x - e.x < COLOSSEUM_DODGE_X and abs(e.y - state.samus_y) < 28]
        if ahead:
            below = max(ahead, key=lambda e: e.x).y >= state.samus_y
            threshold = COLOSSEUM_DODGE_TOP if below else COLOSSEUM_DODGE_LOW
        if grounded and state.samus_x > COLOSSEUM_TAKEOFF_X:
            jump = False
        elif grounded:
            jump = not jump_held
        elif state.samus_y > threshold and state.vertical_direction == FALLING:
            jump = space_jump_want_a(state, jump_held, fall_speed=1)
        else:
            # Short hops: the ceiling blocks above y=80 cancel run speed.
            jump = state.vertical_direction == RISING and jump_held and held < COLOSSEUM_HOP
        held = held + 1 if jump else 0
        # Shooting ends the spin, so fire only when the fall reaches the ledge.
        fire = state.samus_x < 104 and 90 <= state.samus_y <= 150 and not fire_held
        keys = ("LEFT", "B", *(("A",) if jump else ()), *(("X",) if fire else ()))
        hold(session, 1, *keys, reason=f"{label}_cross")
        jump_held, fire_held = jump, fire
    raise TimeoutError(f"{label}: missed the Halfie hatch: {session.state}")


def play_colosseum_recharge(session: ControllerSession) -> SuperMetroidState:
    """Refill at the Maridia Energy Recharge and cross Colosseum west (row 215)."""
    play_colosseum_recharge_trip(session, label="colosseum_recharge")
    return _cross_colosseum_west(session, label="colosseum_recharge")


def play_colosseum_recharge_trip(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Red hatch, Energy Recharge and back through the passage into Colosseum's east end."""
    require_room(session, ROOM_COLOSSEUM, label)
    if not session.state.equipped_items & ITEM_SPACE_JUMP:
        raise RuntimeError(f"{label}: Space Jump is required")
    if session.state.missiles < RED_HATCH_MISSILES:
        raise RuntimeError(f"{label}: the red hatch needs {RED_HATCH_MISSILES} Missiles")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    fly_gates(session, COLOSSEUM_CLIMB_GATES, label=f"{label}_climb", fall_speed=1)
    _open_red_hatch(session, label=label)
    through = partial(_carry_through, session)
    through(ROOM_RECHARGE_PASSAGE, "RIGHT", label=f"{label}_to_passage")
    through(ROOM_MARIDIA_RECHARGE, "RIGHT", label=f"{label}_to_station", takeoff_x=PASSAGE_EAST_LIP, cap_x=60)
    _use_energy_station(session, label=label)
    _leave_station(session, label=label)
    through(ROOM_RECHARGE_PASSAGE, "LEFT", label=f"{label}_from_station",
            takeoff_x=STATION_LIP, hop=STATION_HOP, cap_x=96, floor_y=190)
    through(ROOM_COLOSSEUM, "LEFT", label=f"{label}_from_passage",
            takeoff_x=PASSAGE_WEST_LIP, hop=PASSAGE_HOP, cap_x=108, floor_y=PASSAGE_FLOOR_Y)
    return session.state


def play_halfie_return_drop(session: ControllerSession) -> SuperMetroidState:
    """Drop from Colosseum to the west hatch without landing in the pit."""
    label = "halfie_return_drop"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    for _ in range(60):  # a flying arrival settles onto the entry ledge first
        if session.state.vertical_direction == 0 or session.state.samus_y >= 139:
            break
        hold(session, 1, reason=f"{label}_land")
    for frame in range(180):
        state = session.state
        if state.game_state != 8 or state.door_transition:
            return wait_ordinary_room(session, ROOM_EAST_CACTUS, settle_frames=280, label=label)
        # Ease off near the left wall to stay outside the spike columns.
        keys = ("LEFT", "B") if state.samus_x > 77 or state.samus_y >= 310 else ()
        shoot = state.samus_x < 105 and 300 <= state.samus_y <= 400 and frame % 7 == 0
        hold(session, 1, *keys, *(("X",) if shoot else ()), reason=label)
    raise TimeoutError(f"{label}: missed the hatch: {session.state}")


def _glide(
    session: ControllerSession, target_x: int, cruise_y: int,
    done: Callable[[SuperMetroidState], bool], *, label: str,
    hop: int = 30, timeout: int = 600,
) -> SuperMetroidState:
    """Steer at ``target_x`` and Space Jump whenever falling below ``cruise_y``.

    ``hop`` caps how long each jump is held, which sets how high it carries.
    A ``cruise_y`` below the room turns the leg into a guided fall.
    """
    if not session.state.equipped_items & ITEM_SPACE_JUMP:
        raise RuntimeError(f"{label}: Space Jump is required")
    jump_held = False
    held = stall = 0
    last = (-1, -1)
    for _ in range(timeout):
        state = session.state
        if state.game_state == 8 and state.health <= 0:
            raise RuntimeError(f"{label}: Samus died: {state}")
        if done(state):
            return state
        dx = target_x - state.samus_x
        steer: tuple[str, ...] = ("RIGHT",) if dx > 6 else ("LEFT",) if dx < -6 else ()
        grounded = state.vertical_direction == 0
        stall = stall + 1 if (state.samus_x, state.samus_y) == last else 0
        last = (state.samus_x, state.samus_y)
        if grounded:
            jump = state.samus_y > cruise_y and not jump_held
            if jump:
                # Only a running takeoff gives the spin that can Space Jump.
                steer = steer or (("RIGHT",) if state.facing == FACING_RIGHT else ("LEFT",))
                if state.movement_type != RUNNING and stall < 12:
                    hold(session, 1, *steer, "B", reason=f"{label}_run_up")
                    jump_held = False
                    continue
        elif state.vertical_direction == FALLING and state.samus_y > cruise_y:
            jump = space_jump_want_a(state, jump_held, fall_speed=1)
        else:
            jump = state.vertical_direction == RISING and jump_held and held < hop
        held = held + 1 if jump else 0
        hold(session, 1, *steer, "B", *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: leg did not finish at ({target_x},{cruise_y}): {session.state}")


def play_east_cactus_direct(session: ControllerSession) -> SuperMetroidState:
    """Cross East Cactus Alley: top corridor, floor passage, morph slot, west shaft."""
    label = "east_cactus_direct"
    require_room(session, ROOM_EAST_CACTUS, label)
    if not session.state.collected_items & ITEM_MORPH_BALL:
        raise RuntimeError(f"{label}: the slot under the second pillar needs Morph Ball")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    glide = partial(_glide, session)
    # East chamber up to the top corridor, west to the shaft at x=544..639.
    glide(CACTUS_TOP_X, CACTUS_TOP_Y, lambda s: s.samus_x <= CACTUS_TOP_X + 8, label=f"{label}_top")
    glide(CACTUS_DROP_X, 2000, lambda s: s.samus_y >= CACTUS_LOW_Y - 24, label=f"{label}_shaft")
    # Skim the spike floor under both pillars (ceiling y=352, spikes y=464).
    glide(300, CACTUS_LOW_Y, lambda s: s.samus_x <= CACTUS_RISE_X, label=f"{label}_floor", hop=CACTUS_LOW_HOP)
    # Rise east of the slot and settle on its floor (x=256..319, y=352).
    glide(CACTUS_RISE_X, CACTUS_POCKET_Y, lambda s: s.samus_y <= CACTUS_POCKET_Y, label=f"{label}_rise")
    glide(298, 2000, lambda s: s.vertical_direction == 0 and 260 <= s.samus_x <= 322,
          label=f"{label}_slot_floor", timeout=150)
    ensure_morph(session)
    hold_until(session, lambda s: s.samus_x <= CACTUS_ROLL_END_X, "LEFT", timeout=150, reason=f"{label}_roll")
    stand_fully(session, label=f"{label}_stand")
    fly_gates(session, CACTUS_WEST_GATES, label=f"{label}_west_shaft", fall_speed=1)
    return beam_door_exit(session, ROOM_WEST_CACTUS, "LEFT", label=label, shoot_y=(96, 160), keep_y=128)


def play_west_cactus_drop(session: ControllerSession) -> SuperMetroidState:
    """Drop onto the middle shelf and descend to the Butterfly Room hatch."""
    label = "west_cactus_drop"
    require_room(session, ROOM_WEST_CACTUS, label)
    for frame in range(180):
        state = session.state
        if state.game_state != 8 or state.door_transition:
            return wait_ordinary_room(session, ROOM_BUTTERFLY, settle_frames=280, label=label)
        # Stay over the shelf while falling, then move left below its overhang.
        if state.samus_y == 171 and state.vertical_direction == 0 and state.samus_x <= 135:
            hold_until(
                session, lambda s: s.samus_x >= 143,
                "RIGHT", timeout=40, reason=f"{label}_clear_lip",
            )
            continue
        keys = ("LEFT", "B") if state.samus_x > 135 or state.samus_y >= 291 else ()
        shoot = state.samus_x < 110 and state.samus_y > 354 and frame % 7 == 0
        hold(session, 1, *keys, *(("X",) if shoot else ()), reason=label)
    raise TimeoutError(f"{label}: missed the hatch: {session.state}")


# Plasma Spark Room (0xD340), Butterfly hatch (984,1401) -> Kassiuz hatch (752,395):
# floor corridor west to the x=416..447 gap, then open columns up to the
# shaft x=544..591 that tops out at the y=352..415 hatch corridor.
PLASMA_SPARK_ASCENT_GATES: tuple[tuple[int, int | None], ...] = (
    (432, None),    # floor corridor to the gap under rows 80-88
    (432, 1250),    # rise to the open band rows 76-78
    (600, 1130),    # drift east above the row-75 slopes
    (760, 1085),    # row 67 band to the cols 43-52 gap
    (760, 1000),    # through rows 64-66
    (664, 985),     # west under the rows 58-60 gap (x=624..703)
    (664, 900),     # into the big chamber
    (620, 365),     # east side of shaft x=544..639, clear of the 0xD3BF at x~551
    (700, 365),     # hold altitude over the corridor floor
)

# Kassiuz Room (0xD387), west hatch (39,907) -> top east hatch (240,96..159):
# three offset open columns joined by wide bands at rows 40-44, 24-29 and 11.
KASSIUZ_CLIMB_GATES: tuple[tuple[int, int | None], ...] = (
    (160, 690),     # cols 8-11 through rows 45-48 to the rows 40-44 band
    (200, 440),     # cols 11-13 through rows 30-39 to the rows 24-29 band
    (168, 175),     # cols 9-11 through rows 12-23 to row 11
    (200, 130),     # hatch height
)
FALL_BACK_PX = 96   # landing this far under a passed gate restarts the climb
WEDGED_FRAMES = 60  # unmoved this long counts as a lost climb


# Plasma Spark Room (0xD340), Kassiuz hatch (728,395) -> bottom hatch (x=96..159, y=752):
# up the shaft, through the x=656..735 notch to the top corridor, west to
# the x=352..447 shaft. The green hatch spans the pit at y=720.
PLASMA_SPARK_RETURN_GATES: tuple[tuple[int, int | None], ...] = (
    (646, None),    # run the hatch corridor floor to the shaft lip
    (584, 225),     # east edge of shaft x=544..591 up to the band
    # East over the band floor (x=592..655, y=240). Its crawler (0xD3BF) can
    # hit Samus here, as it hit the V5 runner; knockback lands on the floor.
    (700, 205),
    (695, 120),     # notch x=656..735 up to the top corridor
    (400, 110),     # west along the corridor over the west shaft
)
# Space Jump cannot catch a terminal-speed fall, so the descent never stops
# in the air: fall clear of the x=352..367 bump at y=416, then press against
# the west wall. It ends at y=608 and Samus lands on the opening floor (y~651).
WEST_SHAFT_X = 376
WEST_WALL_FROM_Y = 470      # below the bump and the y=432..463 slopes
HATCH_PIT_X = (100, 150)    # over the hatch (x=96..159) in the pit x=64..191
HATCH_PIT_FLOOR_Y = 690


def _drop_to_plasma_hatch(session: ControllerSession, label: str) -> None:
    select_held = fire_held = False
    for _ in range(340):
        state = session.state
        x, y = state.samus_x, state.samus_y
        if (
            state.selected_item == SELECTED_SUPER and state.vertical_direction == 0
            and y >= HATCH_PIT_FLOOR_Y and HATCH_PIT_X[0] <= x <= HATCH_PIT_X[1]
        ):
            return

        target_x = WEST_SHAFT_X if y < WEST_WALL_FROM_Y else 113
        dx = target_x - x
        direction = "LEFT" if dx < 0 else "RIGHT"
        keys = (direction,) if abs(dx) > 4 else ()
        if abs(dx) > 16:
            keys += ("B",)

        # The Hiru rises into a level beam as Samus approaches. Brake east
        # of it until the second hit, then collect its drop on the way west.
        fire = False
        if state.selected_item == 0 and 625 <= y < 660 and 265 < x < 345:
            hiru = next((enemy for enemy in list_enemies(session) if enemy.slot == 4), None)
            if hiru is not None and hiru.x < x:
                if x - hiru.x <= 56:
                    keys = ("DOWN",) if state.vertical_direction == 0 else ()
                fire = state.facing_left and not fire_held
        select = x < 180 and state.selected_item != SELECTED_SUPER and not select_held
        hold(
            session, 1, *keys, *(("X",) if fire else ()), *(("SELECT",) if select else ()),
            reason=f"{label}_descend",
        )
        fire_held, select_held = fire, select
    raise TimeoutError(f"{label}: failed to settle over the hatch: {session.state}")


def play_plasma_spark_ascent(session: ControllerSession) -> SuperMetroidState:
    """Space Jump from the Butterfly hatch up to the Kassiuz hatch (row 220)."""
    label = "plasma_spark_ascent"
    require_room(session, ROOM_PLASMA_SPARK, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    _fly(session, PLASMA_SPARK_ASCENT_GATES, label=label)
    return _beam_exit(session, ROOM_KASSIUZ, "RIGHT", label=label, shoot_y=(370, 400))


def play_kassiuz_climb(session: ControllerSession) -> SuperMetroidState:
    """Space Jump up Kassiuz Room to the Plasma Tutorial hatch (row 221)."""
    label = "kassiuz_climb"
    require_room(session, ROOM_KASSIUZ, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    _fly(session, KASSIUZ_CLIMB_GATES, label=label, timeout=420, recoveries=3)
    # A 1x4 shot block (x=224..239) caps the hatch; the beam opens it.
    return _beam_exit(
        session, ROOM_PLASMA_TUTORIAL, "RIGHT", label=label, shoot_y=(100, 160), hop=True,
    )


def play_plasma_spark_return(session: ControllerSession) -> SuperMetroidState:
    """Fly the top corridor back west and Super the hatch pit open (row 227)."""
    label = "plasma_spark_return"
    require_room(session, ROOM_PLASMA_SPARK, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: the green hatch needs a Super Missile")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    _fly(session, PLASMA_SPARK_RETURN_GATES, label=label, fall_speed=1)
    _drop_to_plasma_hatch(session, label)
    # Jump above the pit, aim down on the fall and fire one Super from close
    # enough to hit the green hatch. Stay down to morph through the opening.
    hold(session, 1, "A", reason=f"{label}_pit_jump")
    hold_until(
        session, lambda s: s.vertical_direction == FALLING,
        "A", timeout=60, reason=f"{label}_pit_jump",
    )
    hold_until(
        session, lambda s: s.samus_y >= 620,
        "DOWN", timeout=60, reason=f"{label}_aim_down",
    )
    ammo = session.state.super_missiles
    hold_until(
        session, lambda s: s.super_missiles < ammo,
        "DOWN", "X", timeout=8, reason=f"{label}_open_hatch",
    )
    for _ in range(160):
        state = session.state
        if state.game_state != 8 or state.door_transition:
            return wait_ordinary_room(session, ROOM_TOILET_BOWL, settle_frames=280, label=label)
        hold(session, 1, "DOWN", reason=f"{label}_drop_through_hatch")
    raise TimeoutError(f"{label}: missed the bottom hatch: {session.state}")


def _plasma_pirate(
    session: ControllerSession, slot: int, *, label: str, diagonal: bool = False,
) -> None:
    """Freeze and kill a pirate from the floor with Plasma and Wave."""
    fire_held = False
    for _ in range(210):
        state = session.state
        pirate = next((enemy for enemy in list_enemies(session) if enemy.slot == slot), None)
        if pirate is None:
            return
        dx = pirate.x - state.samus_x
        dy = state.samus_y - pirate.y
        aim_left = dx < 0
        approach = abs(dx) > (dy + 5 if diagonal else 100)
        back_up = diagonal and abs(dx) < dy - 5
        if back_up:
            keys = ("RIGHT",) if aim_left else ("LEFT",)
        elif approach or state.facing_left != aim_left:
            keys = ("LEFT",) if aim_left else ("RIGHT",)
        else:
            keys = ()
        if diagonal and not back_up:
            keys += ("R",)
        fire = not fire_held and not back_up
        hold(session, 1, *keys, *(("X",) if fire else ()), reason=f"{label}_pirate_{slot}")
        fire_held = fire
    raise TimeoutError(f"{label}: pirate in slot {slot} still alive: {session.state}")


def play_plasma_pickup(session: ControllerSession) -> SuperMetroidState:
    """Drop to the lower floor, take Plasma and wait until Samus responds (row 223)."""
    label = "plasma_pickup"
    require_room(session, ROOM_PLASMA, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Run off the entry ledge and ride both shafts down to the lower floor.
    last_x = still = 0
    recenter = False
    for _ in range(360):
        state = session.state
        grounded = state.vertical_direction == 0
        if grounded and state.samus_y >= PLASMA_FLOOR_Y:
            break
        still = still + 1 if grounded and state.samus_x == last_x else 0
        last_x = state.samus_x
        # A late fall can catch the lower shaft's slope: go back to its middle.
        recenter = (recenter or still >= 8) and state.samus_y < PLASMA_SHAFT_END_Y
        keys: tuple[str, ...] = ("RIGHT", "B")
        if recenter:
            dx = PLASMA_SHAFT_X - state.samus_x
            keys = ("RIGHT",) if dx > 6 else ("LEFT",) if dx < -6 else ()
        hold(session, 1, *keys, reason=f"{label}_descend")
    else:
        raise TimeoutError(f"{label}: missed the lower floor: {session.state}")
    # Hop the 16 px step and stop against the orb blocks at x=400.
    jump_held, held = False, 0
    for _ in range(180):
        state = session.state
        grounded = state.vertical_direction == 0
        if grounded and state.samus_y <= PLASMA_STEP_Y and state.samus_x >= PLASMA_HOP_X:
            break
        jump = (grounded and state.samus_x >= PLASMA_HOP_X and not jump_held) or (
            jump_held and held < PLASMA_HOP_FRAMES
        )
        held = held + 1 if jump else 0
        hold(session, 1, "RIGHT", *(("A",) if jump else ()), reason=f"{label}_onto_step")
        jump_held = jump
    else:
        raise TimeoutError(f"{label}: missed the pedestal step: {session.state}")
    # Shoot the orb up and to the right, then walk into the beam.
    for frame in range(240):
        if session.state.collected_beams & BEAM_PLASMA:
            break
        keys = ("R", "X") if frame % 16 == 0 else ("R",) if frame < 24 else ("R", "RIGHT")
        hold(session, 1, *keys, reason=f"{label}_orb")
    else:
        raise TimeoutError(f"{label}: Plasma bit 0x0008 not set: {session.state}")
    x0 = session.state.samus_x
    for frame in range(460):
        # The message box ignores input; probe with LEFT once it can be gone.
        hold(session, 1, *(("LEFT",) if frame >= PLASMA_FANFARE_MIN else ()), reason=f"{label}_fanfare")
        if session.state.samus_x != x0:
            return session.state
    raise TimeoutError(f"{label}: fanfare did not return control: {session.state}")


def play_plasma_room_exit(session: ControllerSession) -> SuperMetroidState:
    """Clear the Plasma Room pirates and return to the Tutorial Room."""
    label = "plasma_room_exit"
    require_room(session, ROOM_PLASMA, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    hold_until(
        session, lambda s: s.movement_type != 21, "LEFT",
        timeout=160, reason=f"{label}_fanfare",
    )
    # Cross from the pedestal floor to the right side of the middle gallery.
    _plasma_pirate(session, 5, label=label)
    _fly(session, ((190, None), (340, 475)), label=f"{label}_lower_shaft", fall_speed=1)
    _plasma_pirate(session, 2, label=label)
    hold_until(
        session, lambda s: s.samus_x >= 413 and s.vertical_direction == 0,
        "RIGHT", "B", timeout=90, reason=f"{label}_right_wall",
    )
    for frame in range(100):
        if not any(enemy.slot == 4 for enemy in list_enemies(session)):
            break
        jump = session.state.samus_y > 380 and (
            frame == 0 or session.state.vertical_direction == RISING
        )
        hold(
            session, 1, "UP", *(("A",) if jump else ()), *(("X",) if frame % 4 == 0 else ()),
            reason=f"{label}_right_wall_pirate",
        )
    else:
        raise TimeoutError(f"{label}: right wall pirate still alive: {session.state}")
    hold_until(
        session, lambda s: s.samus_x <= 373 and s.vertical_direction == 0,
        "LEFT", "B", timeout=100, reason=f"{label}_middle_floor",
    )
    hold_until(
        session, lambda s: s.samus_x <= 176,
        "LEFT", "B", "A", timeout=90, reason=f"{label}_cross_shaft",
    )
    _plasma_pirate(session, 1, label=label)
    _plasma_pirate(session, 3, diagonal=True, label=label)
    # Climb the left chute and take off from the solid lip to cross back over it.
    _fly(session, ((136, 145), (207, 133)), label=f"{label}_upper_shaft", fall_speed=1)
    _plasma_pirate(session, 0, label=label)
    hold_until(
        session, lambda s: s.samus_x >= 262 and s.vertical_direction == 0,
        "RIGHT", "B", timeout=65, reason=f"{label}_top_runway",
    )
    hold_until(
        session, lambda s: s.samus_x <= 205,
        "LEFT", "B", timeout=65, reason=f"{label}_top_run_up",
    )
    hold_until(
        session, lambda s: s.samus_x <= 67,
        "LEFT", "B", "A", timeout=70, reason=f"{label}_cross_top_shaft",
    )
    return _beam_exit(session, ROOM_PLASMA_TUTORIAL, "LEFT", label=label, shoot_y=(96, 144))


def play_crab_tunnel_turnback(session: ControllerSession) -> SuperMetroidState:
    """Return through the entrance hatch to the Crab Hole's opposite side."""
    label = "crab_tunnel_turnback"
    require_room(session, ROOM_CRAB_TUNNEL, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Walk the turn with moonwalk enabled, then press through the hatch.
    for frame in range(120):
        state = session.state
        if state.game_state != 8 or state.door_transition:
            return wait_ordinary_room(session, ROOM_CRAB_HOLE, settle_frames=280, label=label)
        hold(session, 1, "RIGHT", *(("X",) if frame % 4 == 0 else ()), reason=label)
    raise TimeoutError(f"{label}: missed the return hatch: {session.state}")


def play_boyon_gate_with_super(session: ControllerSession) -> SuperMetroidState:
    """Cross East Tunnel, shock the gate with one Super, and drop to Warehouse."""
    label = "boyon_gate_with_super"
    require_room(session, ROOM_BOYON_GATE, label)
    ammo = session.state.super_missiles
    if ammo < 1:
        raise RuntimeError(f"{label}: enter with a Super Missile")
    # The low ceiling starts at x480. Release jump before passing under it.
    _fly(session, ((500, 125),), label=f"{label}_upper_tunnel", fall_speed=1)
    select_held = False
    for _ in range(100):
        state = session.state
        dx = 378 - state.samus_x
        seated = abs(dx) <= 3 and state.vertical_direction == 0
        if (
            seated and state.facing_right and state.movement_type == 0
            and state.selected_item == SELECTED_SUPER
        ):
            break
        if dx < -3:
            keys = ("LEFT",)
        elif dx > 3 or (seated and state.facing_left):
            keys = ("RIGHT",)
        else:
            keys = ()
        select = state.selected_item != SELECTED_SUPER and not select_held
        hold(session, 1, *keys, *(("SELECT",) if select else ()), reason=f"{label}_line_up")
        select_held = select
    else:
        raise TimeoutError(f"{label}: missed the gate shot position: {session.state}")

    # Set the standing aim pose before pressing fire.
    hold(session, 1, "UP", reason=f"{label}_aim")
    hold_until(
        session, lambda s: s.super_missiles < ammo, "UP", "X",
        timeout=10, reason=f"{label}_gate_shot",
    )
    hold_until(
        session, lambda s: s.samus_x <= 265,
        "LEFT", "B", timeout=100, reason=f"{label}_cross_gate",
    )
    _fly(session, ((92, 130),), label=f"{label}_sand_shaft", fall_speed=1, timeout=180)
    for _ in range(180):
        state = session.state
        if state.samus_y >= 350:
            break
        keys = ("RIGHT",) if state.samus_x < 86 else ("LEFT",) if state.samus_x > 90 else ()
        hold(session, 1, *keys, reason=f"{label}_drop")
    else:
        raise TimeoutError(f"{label}: missed the sand shaft: {session.state}")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    return _beam_exit(session, ROOM_WAREHOUSE_ENTRANCE, "RIGHT", label=label, shoot_y=(379, 411))
