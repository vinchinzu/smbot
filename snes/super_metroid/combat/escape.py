"""Tourian escape, ship launch, and post-launch credits."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from math import hypot
from types import SimpleNamespace
from typing import Any

import numpy as np

from retro_harness.actions import idle_action, snes_action
from super_metroid.combat.mother_brain import ROOM_MOTHER_BRAIN, play_mother_brain_closeout
from super_metroid.ram import (
    ADDR_GAME_STATE,
    GameplayPhase,
    SuperMetroidState,
    credits_complete,
    read_wram_u16,
)
from super_metroid.routes.rooms.room_ids import ROOM_CLIMB, ROOM_LANDING_SITE, ROOM_PARLOR
from super_metroid.routes.runtime import ControllerSession


ROOM_ESCAPE_1 = 0xDE4D
ROOM_ESCAPE_2 = 0xDE7A
ROOM_ESCAPE_3 = 0xDEA7
ROOM_ESCAPE_4 = 0xDEDE
# Timer states from initialization through the countdown.
ACTIVE_ESCAPE_TIMER_STATES = frozenset({3, 4, 5, 6})

ESCAPE_ROOM_IDS = (
    ROOM_ESCAPE_1,
    ROOM_ESCAPE_2,
    ROOM_ESCAPE_3,
    ROOM_ESCAPE_4,
)
ESCAPE_CHAIN_ROOM_IDS = ESCAPE_ROOM_IDS + (ROOM_LANDING_SITE,)


def _space_jump(state: SuperMetroidState, frame: int) -> bool:
    # Keep A through the rise. Re-press it once Samus is falling fast enough.
    return state.vertical_direction == 1 or (
        frame % 2 == 0 and (state.vertical_direction == 0 or state.velocity_y >= 2)
    )


def _shaft_x(y: int, waypoints: tuple[tuple[int, int], ...], top_x: int) -> int:
    return next((x for min_y, x in waypoints if y >= min_y), top_x)


CLIMB_WAYPOINTS = (
    (2120, 362), (2070, 395), (2005, 322), (1865, 373),
    # The platforms repeat up the central shaft.
    (1740, 322), (1610, 373), (1485, 322), (1360, 373),
    (1230, 322), (1105, 373), (975, 322), (850, 373),
    (720, 322), (595, 373), (460, 322), (335, 373),
    (200, 322), (108, 343),
)
PARLOR_WAYPOINTS = (
    (994, 435), (928, 402), (856, 435), (795, 406), (710, 395),
    (585, 405), (505, 430), (429, 407), (325, 373), (236, 424),
)
ESCAPE_FOUR_WAYPOINTS = ((875, 400), (806, 433), (690, 405), (498, 430), (455, 369))


def _play_exit(
    session: ControllerSession,
    room: int,
    destination: int,
    choose: Callable[[SuperMetroidState, int], tuple[str, ...]],
    *,
    timeout_frames: int,
) -> None:
    """Drive one escape room up to the next settled door entry."""
    if session.state.room_id != room or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"escape controller requires room 0x{room:04X} with the timer running")
    for elapsed in range(timeout_frames + 1):
        state = session.state
        if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"escape failed in room 0x{state.room_id:04X} at frame {elapsed}")
        ordinary = state.phase is GameplayPhase.ORDINARY_GAMEPLAY
        if ordinary and state.room_id == destination:
            return
        if ordinary and state.room_id != room:
            raise RuntimeError(f"escape reached unexpected room 0x{state.room_id:04X}")
        if elapsed == timeout_frames:
            break
        names = choose(state, elapsed) if ordinary else ()
        session.step(snes_action(*names, dtype=np.int8), "tourian_escape")
    raise TimeoutError(
        f"escape from 0x{room:04X} timed out at ({state.samus_x}, {state.samus_y})"
    )


def _escape_one_buttons(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
    x, y = state.samus_x, state.samus_y
    jump = ("A",) if _space_jump(state, frame) else ()
    fire = ("X",) if frame % 2 == 0 else ()
    if x > 220:
        return ("LEFT", "B") + fire + (jump if x >= 440 else ())
    if x > 145 and y < 158:
        return ("LEFT",) + (jump if x < 200 else ())
    # Aim down through the shot block, then center on the floor hatch.
    target = 108 if y < 204 else 119
    steer = ("RIGHT",) if x < target - 2 else ("LEFT",) if x > target + 2 else ()
    return steer + (jump if state.vertical_direction == 0 else ("DOWN",)) + fire


def play_tourian_escape_one(session: ControllerSession) -> None:
    _play_exit(session, ROOM_ESCAPE_1, ROOM_ESCAPE_2, _escape_one_buttons, timeout_frames=1000)


def _escape_two_buttons(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
    x, y = state.samus_x, state.samus_y
    fire = ("X",) if frame % 2 == 0 else ()
    if y >= 320:
        # Jump back to hatch height if the initial drop passed below it.
        jump = _space_jump(state, frame) and (y >= 383 or state.vertical_direction == 1)
        return ("RIGHT",) + fire + (("A",) if jump else ())
    if x < 211:
        return ("RIGHT",)
    if x > 218:
        return ("LEFT",)
    return ("DOWN",) + fire


def play_tourian_escape_two(session: ControllerSession) -> None:
    _play_exit(session, ROOM_ESCAPE_2, ROOM_ESCAPE_3, _escape_two_buttons, timeout_frames=900)


def play_tourian_escape_three(session: ControllerSession) -> None:
    section = "entrance"

    def choose(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
        nonlocal section
        x, y = state.samus_x, state.samus_y
        jump = ("A",) if _space_jump(state, frame) else ()
        fire = ("X",) if frame % 2 == 0 else ()
        if section == "entrance" and y < 350 and x > 75:
            section = "lower corridor"
        if section == "lower corridor" and x > 1345:
            section = "right shaft"
        if section == "right shaft" and y < 280 and x < 1330:
            section = "middle corridor"
        if section == "middle corridor" and x < 548:
            section = "upper shaft"
        if section == "upper shaft" and y < 132 and x >= 530:
            section = "exit corridor"

        # The lower and middle corridors connect on the right. The opening
        # from the middle corridor to the exit is back on the left.
        if section == "entrance":
            steer = ("RIGHT",) if x < 88 else ("LEFT",) if x > 95 else ()
            return steer + (jump if y >= 399 or state.vertical_direction == 1 else ())
        if section == "lower corridor":
            return ("RIGHT", "B") + fire
        if section == "right shaft":
            target = 1300 if y < 290 else 1370
            return (("RIGHT",) if x <= target else ("LEFT",)) + jump
        if section == "middle corridor":
            return ("LEFT", "B") if x > 605 else ("LEFT",)
        if section == "upper shaft":
            return (("RIGHT",) if x <= 543 else ("LEFT",)) + jump
        return (
            ("RIGHT", "B") + (fire if x >= 580 else ())
            + (jump if x < 630 or 864 <= x < 1000 else ())
        )

    _play_exit(session, ROOM_ESCAPE_3, ROOM_ESCAPE_4, choose, timeout_frames=1750)


def play_tourian_escape_four(session: ControllerSession) -> None:
    section = "west approach"

    def choose(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
        nonlocal section
        x, y = state.samus_x, state.samus_y
        jump = ("A",) if _space_jump(state, frame) else ()
        if section == "west approach" and x >= 126:
            section = "west shaft"
        if section == "west shaft" and y < 130:
            section = "upper ledge"
        if section == "upper ledge" and y > 208 and x > 550:
            section = "shaft entrance"
        if section == "shaft entrance" and y > 300:
            section = "drop"
        if section == "drop" and y > 1360:
            section = "shaft exit"
        if section == "shaft exit" and x > 385:
            section = "east shaft"
        if section == "east shaft" and y < 395 and state.vertical_direction == 1:
            section = "exit ledge"
        if section == "exit ledge" and y > 420:
            section = "east shaft"

        # The narrow center shaft connects the upper ledge to the base of
        # the east shaft. Head right only once below the dividing wall.
        if section == "west approach":
            # Walk under the entrance overhang before jumping up the shaft.
            return ("RIGHT",)
        if section == "west shaft":
            return (("RIGHT",) if x <= 157 else ("LEFT",)) + jump
        if section == "upper ledge":
            return ("RIGHT", "B") + (jump if 174 <= x < 270 else ()) if x < 617 else ()
        if section == "shaft entrance":
            if x > 278:
                return ("LEFT", "B")
            return ("LEFT",) if x > 227 else ("RIGHT",) if x < 216 else ()
        if section == "drop":
            return ("LEFT",) if x > 226 else ("RIGHT",) if x < 218 else ()
        if section == "shaft exit":
            return ("RIGHT",)
        if section == "east shaft":
            target = _shaft_x(y, ESCAPE_FOUR_WAYPOINTS, 310)
            return (("RIGHT",) if x <= target else ("LEFT",)) + jump
        fire = ("X",) if frame % 2 == 0 else ()
        return ("RIGHT", "B") + (jump if x < 345 else fire)

    _play_exit(session, ROOM_ESCAPE_4, ROOM_CLIMB, choose, timeout_frames=3400)


def _climb_buttons(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
    x, y = state.samus_x, state.samus_y
    jump = ("A",) if _space_jump(state, frame) else ()
    if x < 260 and y > 2130:
        # Dash across the flat bottom corridor, then walk into the first jump
        # so momentum does not carry Samus into the right wall below the lip.
        return ("RIGHT", "B")
    if x < 305 and y > 2130:
        return ("RIGHT",)
    if y < 104:
        # Open the ceiling hatch with Hyper and go straight up through it.
        steer = ("RIGHT",) if x < 365 else ("LEFT",) if x > 369 else ()
        shot = ("X",) if frame % 2 == 0 else ()
        return ("UP",) + steer + shot + jump
    target = _shaft_x(y, CLIMB_WAYPOINTS, 367)
    return (("RIGHT",) if x <= target else ("LEFT",)) + jump


def play_escape_climb(session: ControllerSession) -> None:
    _play_exit(session, ROOM_CLIMB, ROOM_PARLOR, _climb_buttons, timeout_frames=2200)


SPEED_BOOSTER_ITEM = 0x2000
SPACE_JUMP_ITEM = 0x0200
SPARK_TRAVEL_POSES = frozenset(range(199, 207))
# The only floor x range whose vertical spark reaches the top of the Climb.
CLIMB_SPARK_COLUMN = (293, 299)
# Storing here lets the crouch slide end close to that column.
CLIMB_SPARK_STORE_X = 258
# A full-height spark drains about 145 energy. Without Space Jump there is no
# climb to fall back on, so the spark is taken with a smaller margin.
CLIMB_SPARK_MIN_ENERGY = 250
CLIMB_SPARK_MIN_ENERGY_NO_SJ = 175
ADDR_ANIMATION_TIMER = 0x0A94
ADDR_ANIMATION_FRAME = 0x0A96


def _play_escape_climb_spark_reactive(session: ControllerSession) -> None:
    """Short-charge at the bottom of the Climb and shinespark up the shaft.

    Carried door speed is kept when present. Otherwise dash is pressed only as
    the live run animation wraps, which charges inside the floor runway. Any
    missed charge, launch or low energy falls back to the Space Jump climb.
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
            floor = CLIMB_SPARK_MIN_ENERGY if state.equipped_items & SPACE_JUMP_ITEM else CLIMB_SPARK_MIN_ENERGY_NO_SJ
            if not state.equipped_items & SPEED_BOOSTER_ITEM or state.health < floor:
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
            # One Hyper shot first kills the two floor enemies in the runway.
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
            # One-frame taps, each followed by a settle frame.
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


def play_escape_climb_spark(session: ControllerSession) -> object:
    """Short-charge vertical shinespark up Climb; uses clean any% follow without Space Jump."""
    state = session.state
    if (
        getattr(session, "env", None) is not None
        and not (state.equipped_items & SPACE_JUMP_ITEM)
        and (state.equipped_items & SPEED_BOOSTER_ITEM)
        and state.health >= CLIMB_SPARK_MIN_ENERGY_NO_SJ
    ):
        return play_escape_climb_any(session)
    _play_escape_climb_spark_reactive(session)
    return None


def play_escape_parlor(session: ControllerSession) -> None:
    across = False

    def choose(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
        nonlocal across
        x, y = state.samus_x, state.samus_y
        across |= y < 164
        if not across and y <= 176 and state.vertical_direction == 1:
            return ("RIGHT", "A")
        if not across and 260 < x < 475:
            target = _shaft_x(y, PARLOR_WAYPOINTS, 382)
            jump = ("A",) if _space_jump(state, frame) else ()
            return (("RIGHT",) if x <= target else ("LEFT",)) + jump
        # Sprint across the upper corridor and jump at the step before the exit.
        jump = ("A",) if 657 <= x < 850 else ()
        return ("B", "RIGHT", "X") + jump

    _play_exit(session, ROOM_PARLOR, ROOM_LANDING_SITE, choose, timeout_frames=2200)


# Coarse room paths used only to rank search nodes, in room pixels.
PARLOR_GUIDE = (
    (366, 1209), (425, 1090), (430, 1000), (400, 930), (405, 820), (405, 700),
    (425, 560), (405, 420), (385, 340), (420, 230), (390, 195), (415, 160),
    (500, 139), (700, 130), (900, 100), (1050, 110), (1150, 145), (1300, 139),
)
ESCAPE_ONE_GUIDE = (
    (472, 139), (300, 139), (150, 135), (108, 142), (108, 200), (112, 240),
)
ESCAPE_TWO_GUIDE = (
    (112, 85), (190, 120), (212, 200), (214, 330), (220, 385), (262, 392),
)
ESCAPE_THREE_GUIDE = (
    (39, 374), (70, 400), (95, 390), (125, 363), (700, 363), (1360, 363),
    (1395, 300), (1400, 185), (1360, 150), (1305, 170), (1285, 265), (1240, 283),
    (900, 283), (600, 283), (495, 278), (465, 262), (475, 225), (525, 155),
    (565, 115), (600, 128), (660, 139), (750, 139), (870, 110), (1000, 91),
    (1300, 91), (1450, 105), (1500, 139), (1560, 139),
)
# Thinned from a searched route (loops removed), so it follows the real gaps.
ESCAPE_FOUR_GUIDE = (
    (39, 907), (92, 942), (144, 951), (164, 866), (169, 799), (152, 724), (159, 666),
    (159, 603), (154, 529), (146, 490), (154, 429), (158, 358), (159, 302), (153, 225),
    (173, 164), (221, 116), (283, 123), (353, 123), (440, 123), (542, 123), (597, 145),
    (590, 201), (579, 235), (481, 235), (399, 235), (300, 235), (222, 245), (224, 321),
    # The drop is drawn right of centre so the pocket beside it falls outside the tube.
    (222, 437), (222, 558), (222, 683), (222, 804), (222, 924), (222, 1045), (222, 1166),
    (222, 1287), (230, 1355), (276, 1387), (315, 1381), (330, 1296), (370, 1227),
    (392, 1165), (420, 1097), (399, 1031), (399, 954), (402, 891), (433, 829), (421, 727),
    (430, 657), (433, 585), (411, 525), (367, 532), (354, 459), (326, 471), (309, 478),
    (316, 408), (324, 374), (354, 383), (407, 387), (471, 395), (581, 395), (675, 395),
    (800, 395),
)
# A door touched this close to the guide's end is the exit, not the way back.
SEARCH_EXIT_SLACK = 260


def _guide_progress(
    guide: tuple[tuple[int, int], ...], x: int, y: int
) -> tuple[float, float, int, float, float]:
    """Return (distance along, distance off, segment, tangent x, tangent y)."""
    best: tuple[float, float, int, float, float] | None = None
    travelled = 0.0
    for i, ((ax, ay), (bx, by)) in enumerate(zip(guide, guide[1:])):
        dx, dy = bx - ax, by - ay
        size = hypot(dx, dy)
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (size * size)))
        off = hypot(x - ax - t * dx, y - ay - t * dy)
        if best is None or off < best[1]:
            best = (travelled + t * size, off, i, dx / size, dy / size)
        travelled += size
    assert best is not None
    return best


def _search_buttons(length: int, dashing: bool) -> list[list[np.ndarray]]:
    """Macro inputs: steer crossed with released, held or re-pressed jump."""
    out = []
    for steer in ((), ("LEFT",), ("RIGHT",)):
        for jump in ("off", "hold", "tap"):
            frames = []
            for i in range(length):
                names = steer + (("B",) if dashing else ())
                if jump == "hold" or (jump == "tap" and i > 0):
                    names += ("A",)
                # Hyper shots clear enemies and open the hatches ahead.
                if dashing and i % 2 == 0:
                    names += ("X",)
                frames.append(snes_action(*names, dtype=np.int8))
            out.append(frames)
    if not dashing:
        # Fire downward through a floor shot block.
        out.append([snes_action("DOWN", *(("X",) if i % 2 == 0 else ()), dtype=np.int8) for i in range(length)])
    return out


def _search_exit_path(
    env: Any,
    room: int,
    guide: tuple[tuple[int, int], ...],
    *,
    width: int,
    length: int,
    lead: float,
    max_frames: int,
    tube: float | None = None,
    per_region: int = 3,
) -> tuple[list[np.ndarray], int]:
    """Beam search from the live state to the exit door, then restore it.

    ``tube`` drops nodes further than that from the guide: a dead-end pocket
    beside the path projects as progress and can otherwise fill the beam.
    """

    def signed(value: int) -> int:
        return value - 0x10000 if value > 0x7FFF else value

    root = env.em.get_state()
    macro_sets = {flag: _search_buttons(length, flag) for flag in (False, True)}
    total = sum(hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(guide, guide[1:]))
    ram = env.get_ram()

    def word(address: int) -> int:
        return int(ram[address]) | int(ram[address + 1]) << 8

    along, _, _, tx, ty = _guide_progress(guide, word(0x0AF6), word(0x0AFA))
    start_health = word(0x09C2)
    # A node: score, snapshot, parent chain, dashing, along.
    beam: list[tuple[float, bytes, Any, bool, float]] = [(0.0, root, None, abs(tx) > 2 * abs(ty), along)]
    restores = 0
    try:
        for _ in range(max_frames // length):
            seen: dict[tuple[int, ...], tuple[Any, ...]] = {}
            for _, snapshot, chain, dashing, parent_along in beam:
                for buttons in macro_sets[dashing]:
                    env.em.set_state(snapshot)
                    restores += 1
                    for action in buttons:
                        env.step(action)
                    ram = env.get_ram()
                    link = (buttons, chain)
                    if word(ADDR_GAME_STATE) != 8:
                        if parent_along >= total - SEARCH_EXIT_SLACK and word(0x09C2) > 0:
                            path: list[np.ndarray] = []
                            while link is not None:
                                path[:0] = link[0]
                                link = link[1]
                            return path, restores
                        continue
                    x, y, health = word(0x0AF6), word(0x0AFA), word(0x09C2)
                    if word(0x079B) != room or health == 0 or x > 0x7FFF or y > 0x7FFF:
                        continue
                    along, off, segment, tx, ty = _guide_progress(guide, x, y)
                    if tube is not None and off > tube:
                        continue
                    vy, vertical = signed(word(0x0B2E)), word(0x0B36)
                    speed = signed(word(0x0B42)) + signed(word(0x0B46))
                    vel_x = -speed if int(ram[0x0A1E]) == 4 else speed
                    vel_y = -vy if vertical == 1 else vy if vertical == 2 else 0
                    score = along - 0.5 * off + lead * (vel_x * tx + vel_y * ty) - 2 * (start_health - health)
                    key = (x // 4, y // 4, vertical, vy, word(0x0A1C), segment)
                    if key not in seen or score > seen[key][0]:
                        seen[key] = (score, env.em.get_state(), link, abs(tx) > 2 * abs(ty), along, x // 24, y // 24)
            if not seen:
                break
            # Spread the beam so one dead-end pocket cannot take every slot.
            used: dict[tuple[int, int], int] = {}
            keep: list[tuple[Any, ...]] = []
            spare: list[tuple[Any, ...]] = []
            for node in sorted(seen.values(), key=lambda n: -n[0]):
                region = (node[5], node[6])
                if used.get(region, 0) < per_region and len(keep) < width:
                    used[region] = used.get(region, 0) + 1
                    keep.append(node)
                else:
                    spare.append(node)
            beam = [node[:5] for node in keep + spare[: width - len(keep)]]
        raise TimeoutError(f"search did not reach the exit of 0x{room:04X}")
    finally:
        env.em.set_state(root)


def _play_search_exit(
    session: ControllerSession,
    room: int,
    destination: int,
    guide: tuple[tuple[int, int], ...],
    *,
    width: int = 32,
    length: int = 6,
    lead: float = 5.0,
    max_frames: int = 1800,
    tube: float | None = None,
    fallback: Callable[[ControllerSession], None] | None = None,
) -> SimpleNamespace | None:
    """Search the live room for a fast route to its exit and play it.

    When the search finds no route, ``fallback`` clears the room from the
    untouched live state; without one the search error is raised.
    """
    if session.state.room_id != room or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"escape search requires room 0x{room:04X} with the timer running")
    try:
        path, restores = _search_exit_path(
            session.env, room, guide, width=width, length=length, lead=lead,
            max_frames=max_frames, tube=tube,
        )
    except TimeoutError:
        if fallback is None:
            raise
        return fallback(session)
    actions = iter(path)
    idle = idle_action(dtype=np.int8)
    for _ in range(len(path) + 500):
        state = session.state
        if state.room_id == destination and state.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            return SimpleNamespace(fight=SimpleNamespace(rollout_restores=restores))
        if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"escape search playback died in room 0x{state.room_id:04X}")
        session.step(next(actions, idle), "escape_search")
    raise TimeoutError(f"escape search playback did not settle in 0x{destination:04X}")


def play_escape_parlor_search(session: ControllerSession) -> SimpleNamespace | None:
    """Climb and cross the escape Parlor along a searched route from the live entry."""
    return _play_search_exit(
        session, ROOM_PARLOR, ROOM_LANDING_SITE, PARLOR_GUIDE, fallback=play_escape_parlor
    )


def play_tourian_escape_three_search(session: ControllerSession) -> SimpleNamespace | None:
    """Cross Tourian Escape Room 3 along a searched route from the live entry."""
    return _play_search_exit(
        session, ROOM_ESCAPE_3, ROOM_ESCAPE_4, ESCAPE_THREE_GUIDE, fallback=play_tourian_escape_three
    )


def play_tourian_escape_four_search(session: ControllerSession) -> SimpleNamespace | None:
    """Cross Tourian Escape Room 4 along a searched route from the live entry."""
    return _play_search_exit(
        session, ROOM_ESCAPE_4, ROOM_CLIMB, ESCAPE_FOUR_GUIDE, max_frames=2400, tube=34,
        fallback=play_tourian_escape_four,
    )


def _play_tas_escape(
    session: ControllerSession, room: int, dest: int, steps: tuple, label: str,
    fallback: Callable[[ControllerSession], object], gap_weight: float = 2.0,
) -> object:
    """Follow the 100% movie through one escape room; the older skill if it is lost."""
    from super_metroid.routes.skills.tas_follow import TasRoom, play_tas_room

    if session.state.room_id != room or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"{label} requires room 0x{room:04X} with the timer running")
    try:
        return play_tas_room(
            session, TasRoom.load(room), steps, dest=dest, label=label, gap_weight=gap_weight,
        )
    except TimeoutError as error:
        print(f"[{label}] {error}; falling back", flush=True)
        return fallback(session)


def _through(max_frames: int, door_y: int | None = None) -> tuple:
    from super_metroid.routes.skills.tas_follow import Follow

    return (Follow(max_frames=max_frames, per_cell=24, door_y=door_y),)


def play_tourian_escape_one_tas(session: ControllerSession) -> object:
    """Escape Room 1: arm-pumped dash and the drop through the floor hatch."""
    if not (session.state.equipped_items & SPACE_JUMP_ITEM):
        return _play_any_escape(
            session, ROOM_ESCAPE_1, ROOM_ESCAPE_2, "escape_room1_any", play_tourian_escape_one,
            max_frames=360,
        )
    return _play_tas_escape(
        session, ROOM_ESCAPE_1, ROOM_ESCAPE_2, _through(520), "escape_room1_tas",
        play_tourian_escape_one,
    )


def play_tourian_escape_two_tas(session: ControllerSession) -> object:
    """Escape Room 2: fall to the hatch with the movie's line."""
    if not (session.state.equipped_items & SPACE_JUMP_ITEM):
        return _play_any_escape(
            session, ROOM_ESCAPE_2, ROOM_ESCAPE_3, "escape_room2_any", play_tourian_escape_two,
            max_frames=360,
        )
    return _play_tas_escape(
        session, ROOM_ESCAPE_2, ROOM_ESCAPE_3, _through(520), "escape_room2_tas",
        play_tourian_escape_two,
    )


def play_tourian_escape_three_tas(session: ControllerSession) -> object:
    """Escape Room 3: full-speed corridor and the straight right shaft.

    The door must be taken in the movie's rising spin, or Room 4 opens falling.
    """
    return _play_tas_escape(
        session, ROOM_ESCAPE_3, ROOM_ESCAPE_4, _through(1050, door_y=5), "escape_room3_tas",
        play_tourian_escape_three_search,
    )


_CROUCH_POSES = (39, 40)
# The right shaft is x 1440-1503; a crouch slide carries Samus about 37 px on.
_SHAFT_STORE_X = 1416


def play_tourian_escape_three_spark(session: ControllerSession) -> object:
    """Escape Room 3 without Space Jump: blue run on the floor, spark up the shaft.

    Without Space Jump or Screw Attack the speed blocks that cap the right shaft
    only break to a shinespark. Dash along the bottom corridor, crouch as the
    slide ends inside the shaft, and press jump alone for the vertical spark.
    The crash at the ceiling freezes Samus; she drifts right into the hatch.
    """
    state = session.state
    if state.equipped_items & SPACE_JUMP_ITEM or not state.equipped_items & SPEED_BOOSTER_ITEM:
        return play_tourian_escape_three_tas(session)
    phase = "run"

    def choose(state: SuperMetroidState, frame: int) -> tuple[str, ...]:
        nonlocal phase
        grounded = state.vertical_direction == 0
        sparking = state.pose in SPARK_TRAVEL_POSES
        if phase == "run" and state.samus_x >= _SHAFT_STORE_X and state.samus_y > 400:
            if state.speed_counter >= 4 and grounded:
                phase = "store"
            elif state.samus_x > 1470:
                raise RuntimeError("escape room 3 reached the shaft without a speed charge")
        if phase == "store" and state.pose in _CROUCH_POSES and state.velocity_x == 0:
            if not state.shinespark_timer:
                raise RuntimeError("escape room 3 crouched without a stored spark")
            phase = "spark"
        if phase == "spark" and sparking:
            phase = "flight"
        if phase == "flight" and not sparking:
            phase = "drift"
        if phase == "run":
            return ("RIGHT", "B")
        if phase == "store":
            return ("DOWN",)
        if phase == "spark":
            return ("A",)
        if phase == "flight":
            return ()
        # After the crash: fire at the hatch, drift into it, then walk through.
        return ("RIGHT", "B", "X") if frame % 2 == 0 else ("RIGHT", "B")

    try:
        _play_exit(session, ROOM_ESCAPE_3, ROOM_ESCAPE_4, choose, timeout_frames=900)
    except (RuntimeError, TimeoutError) as error:
        if session.state.room_id != ROOM_ESCAPE_3 or session.state.health <= 0:
            raise
        print(f"[escape_room3_spark] {error}; searching", flush=True)
        return play_tourian_escape_three_search(session)
    return SimpleNamespace(frames=0)


_NOSJ_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "B+A", "D")


def _nosj_leg(guide: tuple, goal_x: tuple, goal_y: tuple, **spec: Any) -> Any:
    """One Room 4 chord-beam leg under the footing rule (no fall, no wasted kick)."""
    from super_metroid.routes.skills.beam import BeamSpec

    base = dict(
        room=ROOM_ESCAPE_4, chords=_NOSJ_CHORDS, chunk=3, width=300, per_cell=40, tube=72.0,
        max_frames=500, extra_frames=15, energy_weight=3.0, max_drop=90, miss_cost=40.0,
        footing_quota=0.25,
    )
    return BeamSpec(guide=guide, goal_x=goal_x, goal_y=goal_y, **(base | spec))


def _play_tourian_escape_four_nosj_beam(session: ControllerSession) -> object:
    """Escape Room 4 fallback without Space Jump: beam left shaft, corridor/drop, beam right shaft."""
    from super_metroid.routes.controller_common import hold
    from super_metroid.routes.skills.beam import BeamSpec, play_climb, play_door_leg

    state = session.state
    if state.room_id != ROOM_ESCAPE_4 or state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape room 4 requires the room with the timer running")
    left = _nosj_leg(
        ((39, 907), (117, 960), (161, 860), (170, 799), (150, 650), (170, 520), (165, 400),
         (170, 275), (192, 143), (250, 143)), (225, 310), (100, 155),
        goal_grounded=True, tube=80.0, max_frames=460, width=180,
    )
    try:
        play_climb(session, (left,), label="escape_room4_left")
        # Sprint right along upper ledge to x>=617, drop onto y~235 ledge, sprint left to x=222 shaft, fall to bottom.
        for _ in range(220):
            st = session.state
            if st.samus_x >= 590 and st.samus_y >= 230 and st.vertical_direction == 0:
                break
            hold(session, 1, *(("RIGHT", "B") if st.samus_x < 617 else ()), reason="e4_top_r")
        for _ in range(200):
            st = session.state
            if st.samus_y >= 420:
                break
            if st.samus_x > 250:
                hold(session, 1, "LEFT", "B", reason="e4_mid_l")
            elif st.samus_x > 224:
                hold(session, 1, "LEFT", reason="e4_align_l")
            elif st.samus_x < 218:
                hold(session, 1, "RIGHT", reason="e4_align_r")
            else:
                hold(session, 1, reason="e4_drop_in")
        for _ in range(200):
            st = session.state
            if st.samus_y >= 1335 and st.vertical_direction == 0:
                break
            hold(
                session, 1,
                *(("LEFT",) if st.samus_x > 224 else ("RIGHT",) if st.samus_x < 218 else ()),
                reason="e4_fall",
            )
        st = session.state
        r1 = _nosj_leg(
            ((st.samus_x, st.samus_y), (330, 1370), (370, 1300), (420, 1180), (425, 1080),
             (420, 950), (430, 830), (425, 720), (430, 620), (420, 560)),
            (380, 470), (520, 640), tube=130.0, max_frames=420, width=320,
        )
        play_climb(session, (r1,), label="escape_room4_r1")
        st = session.state
        r2 = _nosj_leg(
            ((st.samus_x, st.samus_y), (420, 520), (390, 525), (360, 475), (320, 470),
             (305, 430), (312, 400), (330, 372)),
            (300, 380), (340, 400), tube=130.0, max_frames=360, width=320,
        )
        play_climb(session, (r2,), label="escape_room4_r2")
        st = session.state
        door_chords = ("-", "L", "R", "A", "R+A", "R+B", "R+B+A", "X", "R+X", "R+B+X", "R+B+l", "R+B+r")
        r3 = BeamSpec(
            room=ROOM_ESCAPE_4, chords=door_chords, chunk=3, width=260, per_cell=35, tube=130.0,
            max_frames=280, energy_weight=3.0,
            guide=((st.samus_x, st.samus_y), (420, 390), (560, 395), (700, 395), (800, 395)),
            goal="door", goal_x=(700, 790), goal_y=(340, 420), smooth=True,
        )
        return play_door_leg(session, (r3,), ROOM_CLIMB, label="escape_room4_door", settle_frames=320)
    except (RuntimeError, TimeoutError) as error:
        if session.state.room_id != ROOM_ESCAPE_4 or session.state.health <= 0:
            raise
        print(f"[escape_room4_nosj] {error}; searching", flush=True)
    return play_tourian_escape_four_search(session)


def play_tourian_escape_four_nosj(session: ControllerSession) -> object:
    """Escape Room 4 without Space Jump: fast staged any% follow + Finish, with beam fallback."""
    state = session.state
    if state.equipped_items & SPACE_JUMP_ITEM:
        return play_tourian_escape_four_tas(session)
    if state.room_id != ROOM_ESCAPE_4 or state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape room 4 requires the room with the timer running")
    if getattr(session, "env", None) is not None:
        return play_tourian_escape_four_any(session)
    return _play_tourian_escape_four_nosj_beam(session)


def _escape_four_steps() -> tuple:
    """Room 4 up to the movie's speed run, then our own climb to the door.

    The movie ends on a Spring Ball bounce and a shinespark floor clip, which
    this route cannot reproduce; the climb after it is a chord beam.
    """
    from super_metroid.routes.skills.beam import BeamSpec
    from super_metroid.routes.skills.tas_follow import TRACK_CHORDS, Finish, Follow, Replay

    def reach(goal: int, near: float) -> Follow:
        return Follow(goal, near)

    def track(goal: int, near: float) -> Follow:
        return Follow(
            goal, near, chunk=1, per_cell=40, shifts=(-2, -1, 0, 1, 2), chords=TRACK_CHORDS,
            max_frames=260, retries=((9, 600, 60), (18, 900, 60)),
        )

    chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "B+A", "D")
    # The last leg must also shoot the exit hatch open.
    door_chords = ("-", "L", "R", "A", "R+A", "R+B", "R+B+A", "X", "R+X", "R+B+X", "R+B+l", "R+B+r")
    legs = tuple(
        BeamSpec(
            room=ROOM_ESCAPE_4, chunk=3, per_cell=40, tube=130.0, extra_frames=18,
            energy_weight=3.0, **leg,
        )
        for leg in (
            dict(chords=chords, width=500, max_frames=420,
                 guide=((222, 1388), (330, 1370), (370, 1300), (420, 1180), (425, 1080),
                        (420, 950), (430, 830), (425, 720), (430, 620), (420, 560)),
                 goal="region", goal_x=(380, 470), goal_y=(520, 640)),
            dict(chords=chords, width=500, max_frames=420,
                 guide=((425, 600), (420, 520), (390, 525), (360, 475), (320, 470),
                        (305, 430), (312, 400), (330, 372)),
                 goal="region", goal_x=(300, 380), goal_y=(340, 400)),
            dict(chords=door_chords, width=300, max_frames=300,
                 guide=((320, 385), (420, 390), (560, 395), (700, 395), (800, 395)),
                 goal="door", goal_x=(700, 790), goal_y=(340, 420)),
        )
    )
    return (
        # Left shaft and upper corridor, ending frame-tight before the first moonfall.
        reach(70, 18), reach(140, 18), reach(210, 8), reach(240, 3),
        Replay(295),
        *(track(goal, near) for goal, near in (
            (300, 5), (305, 5), (310, 5), (312, 5), (317, 5), (324, 5), (335, 5), (350, 5),
            (362, 5), (370, 4), (374, 4), (378, 4), (382, 4), (386, 4), (390, 4), (396, 4),
            (402, 6), (409, 8), (425, 12), (460, 5),
        )),
        # The charge-in-place short charge only ticks when played verbatim.
        Replay(572, offsets=(-2, -1, 0, 1, 2)),
        Finish(legs, seeds=1, kept=2),
    )


def play_tourian_escape_four_tas(session: ControllerSession) -> object:
    """Escape Room 4: both moonfalls and the short charge, then climb out."""
    # The Climb does not follow the movie, so take the fastest way out.
    return _play_tas_escape(
        session, ROOM_ESCAPE_4, ROOM_CLIMB, _escape_four_steps(), "escape_room4_tas",
        play_tourian_escape_four_search, gap_weight=0.0,
    )


def _play_escape_parlor_beam_legs(session: ControllerSession) -> object:
    """Parlor in three beam legs: up to the shelf, up to the corridor, dash to the door."""
    from super_metroid.routes.skills.beam import BeamSpec, play_climb, play_door_leg

    if session.state.room_id != ROOM_PARLOR or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape parlor beam requires the Parlor with the timer running")
    climb = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "B+A", "X", "R+X", "L+X")
    dash = ("-", "R", "R+B", "R+B+A", "R+A", "R+B+l", "R+B+r", "R+B+X", "R+X", "A", "R+B+D", "L")

    def leg(**spec) -> BeamSpec:
        return BeamSpec(
            room=ROOM_PARLOR, chunk=3, width=400, per_cell=40, max_frames=360,
            extra_frames=18, energy_weight=3.0, **spec,
        )

    lower = leg(
        chords=climb, tube=110.0, goal="region", goal_x=(350, 480), goal_y=(540, 640),
        guide=((366, 1209), (425, 1090), (430, 1000), (400, 930), (405, 820), (405, 700),
               (425, 600), (420, 560)),
    )
    upper = leg(
        chords=climb, tube=110.0, goal="region", goal_x=(390, 560), goal_y=(110, 180),
        guide=((420, 600), (425, 560), (405, 420), (385, 340), (420, 230), (390, 195),
               (415, 160), (470, 139)),
    )
    corridor = leg(
        chords=dash, tube=90.0, goal="door", goal_x=(1200, 1300), goal_y=(80, 180),
        guide=((415, 160), (500, 139), (700, 130), (900, 100), (1050, 110), (1150, 145),
               (1300, 139)),
    )
    # A search that finds nothing has pressed nothing yet only on the first leg.
    entry = session.env.em.get_state()
    try:
        play_climb(session, (lower,), label="escape_parlor_beam")
    except TimeoutError as error:
        print(f"[escape_parlor_beam] {error}; falling back", flush=True)
        session.env.em.set_state(entry)
        return play_escape_parlor_search(session)
    play_climb(session, (upper,), label="escape_parlor_beam_upper")
    return play_door_leg(session, (corridor,), ROOM_LANDING_SITE, label="escape_parlor_beam_door")


def play_escape_parlor_beam(session: ControllerSession) -> object:
    """Parlor escape: clean any% follow + corridor Finish without Space Jump, three-leg beam otherwise."""
    state = session.state
    if state.room_id != ROOM_PARLOR or state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape parlor beam requires the Parlor with the timer running")
    if getattr(session, "env", None) is not None and not (state.equipped_items & SPACE_JUMP_ITEM):
        return play_escape_parlor_any(session)
    return _play_escape_parlor_beam_legs(session)


# Clean (zero simultaneous L+R / U+D) chord sets for any% escape skills.
_ANY_SHIFTS = (-2, -1, 0, 1, 2)
_ANY_FOLLOW_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D", "D+A", "U", "X", "R+B+X", "R+B+r", "R+B+l",
)
_ANY_R199_CLIMB_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D+A", "B+A",
)
_ANY_R199_DOOR_CHORDS = (
    "-", "R", "R+B", "R+B/R+B+r", "R+B/R+B+l", "R+B+X", "R+X", "R+B+A", "R+A", "A", "X",
)
_ANY_PARLOR_CORR_CHORDS = (
    "-", "R", "R+B", "R+B/R+B+l", "R+B/R+B+r", "R+A", "R+B+A",
    "R+B+X", "R+X", "A", "U", "U+R+B", "L",
)


def _sanitize_pad(word: int) -> int:
    """Clear illegal simultaneous LEFT+RIGHT (0x0300) and UP+DOWN (0x0C00) bits."""
    if (word & 0x0300) == 0x0300:
        word &= ~0x0200
    if (word & 0x0C00) == 0x0C00:
        word &= ~0x0400
    return word


def _load_clean_any_room(room: int) -> Any:
    """Load an escape_any_3653M TasRoom with all illegal opposite-direction presses stripped."""
    from dataclasses import replace

    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import TasRoom

    ref = TasRoom.load(room, TAS_SLICE_DIR / "escape_any_3653M")
    return replace(
        ref,
        raw_pads=tuple(_sanitize_pad(p) for p in ref.raw_pads),
        pads=tuple(_sanitize_pad(p) for p in ref.pads),
        tail=tuple(_sanitize_pad(p) for p in ref.tail),
    )


def _play_any_escape(
    session: ControllerSession, room: int, dest: int, label: str,
    fallback: Callable[[ControllerSession], object], *,
    steps: tuple | None = None,
    max_frames: int = 900,
    door_y: int | None = None,
    gap_weight: float = 2.0,
    door_limit: int = 96,
    accept: Callable[[Any], bool] | None = None,
) -> object:
    """Follow the sanitized any% movie through one escape room; ``fallback`` if it is lost.

    The 3653M movie escapes with this route's movement items (Hi-Jump and Speed,
    no Space Jump), so its rising door spins, wall-jump climbs, moonfalls and
    sparks all apply. Slices: ``tas/slices/escape_any_3653M``.
    """
    from super_metroid.routes.skills.tas_follow import Follow, play_tas_room

    if session.state.room_id != room or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError(f"{label} requires room 0x{room:04X} with the timer running")
    ref = _load_clean_any_room(room)
    plan = steps if steps is not None else (
        Follow(
            max_frames=max_frames, width=96, per_cell=12, shifts=_ANY_SHIFTS,
            door_y=door_y, chords=_ANY_FOLLOW_CHORDS, retries=((18.0, 180, 20),),
        ),
    )
    try:
        return play_tas_room(
            session, ref, plan, dest=dest, label=label, gap_weight=gap_weight,
            door_limit=door_limit, accept=accept,
        )
    except TimeoutError as error:
        print(f"[{label}] {error}; falling back", flush=True)
        return fallback(session)


def play_tourian_escape_three_any(session: ControllerSession) -> object:
    """Escape Room 3: blue run, speed-block shaft and a rising spin through the hatch."""
    from super_metroid.routes.skills.tas_follow import Follow

    steps = (
        Follow(
            max_frames=600, width=160, per_cell=18, shifts=_ANY_SHIFTS,
            door_y=5, chords=_ANY_FOLLOW_CHORDS, retries=((18.0, 220, 24),),
        ),
    )
    return _play_any_escape(
        session, ROOM_ESCAPE_3, ROOM_ESCAPE_4, "escape_room3_any", play_tourian_escape_three_spark,
        steps=steps, max_frames=600, door_y=5, gap_weight=0.0,
    )


def _escape_four_any_steps(*, follow_right_shaft: bool = True) -> tuple:
    """Staged Room 4 any% follow (with Replay on corridor & moonfall) + legal Finish dash."""
    from super_metroid.routes.skills.beam import BeamSpec
    from super_metroid.routes.skills.tas_follow import Finish, Follow, Replay

    leg_d = BeamSpec(
        room=ROOM_ESCAPE_4, chords=_ANY_R199_DOOR_CHORDS, chunk=2, width=180, per_cell=22,
        tube=90.0, max_frames=130, extra_frames=12, energy_weight=3.0, speed_weight=30.0,
        guide=((340, 396), (500, 396), (640, 396), (760, 396)),
        goal="door", goal_x=(700, 790), goal_y=(360, 415),
    )
    prefix = (
        Follow(goal=215, near=16.0, max_frames=280, width=84, per_cell=12, shifts=_ANY_SHIFTS,
               chords=_ANY_FOLLOW_CHORDS, retries=((24.0, 140, 16),)),
        Replay(370, near=14.0),
        Follow(goal=425, near=12.0, max_frames=120, width=140, per_cell=16, shifts=_ANY_SHIFTS,
               chords=_ANY_FOLLOW_CHORDS, retries=((20.0, 220, 20),)),
        Replay(515, near=18.0),
        Follow(goal=630, near=20.0, max_frames=180, width=90, per_cell=12, shifts=_ANY_SHIFTS,
               chords=_ANY_FOLLOW_CHORDS, retries=((28.0, 160, 16),)),
    )
    if follow_right_shaft:
        return prefix + (
            Follow(goal=760, near=26.0, max_frames=180, width=104, per_cell=14, shifts=_ANY_SHIFTS,
                   chords=_ANY_FOLLOW_CHORDS, retries=((38.0, 160, 16),)),
            Finish((leg_d,), seeds=2, kept=2),
        )
    leg_a = BeamSpec(
        room=ROOM_ESCAPE_4, chords=_ANY_R199_CLIMB_CHORDS, chunk=2, width=240, per_cell=26,
        tube=140.0, max_frames=120, extra_frames=10, energy_weight=3.0,
        max_drop=80, miss_cost=30.0, footing_quota=0.25,
        guide=((270, 920), (264, 820), (305, 748), (295, 684)),
        goal="region", goal_x=(255, 320), goal_y=(645, 695), goal_grounded=False,
    )
    leg_b = BeamSpec(
        room=ROOM_ESCAPE_4, chords=_ANY_R199_CLIMB_CHORDS, chunk=2, width=240, per_cell=26,
        tube=150.0, max_frames=120, extra_frames=10, energy_weight=3.0,
        max_drop=80, miss_cost=30.0, footing_quota=0.25,
        guide=((305, 690), (340, 610), (320, 524), (275, 524)),
        goal="region", goal_x=(265, 355), goal_y=(510, 535), goal_grounded=True,
    )
    leg_c = BeamSpec(
        room=ROOM_ESCAPE_4, chords=_ANY_R199_CLIMB_CHORDS, chunk=2, width=220, per_cell=24,
        tube=140.0, max_frames=90, extra_frames=10, energy_weight=3.0,
        max_drop=80, miss_cost=30.0, footing_quota=0.25,
        guide=((280, 524), (295, 524), (305, 455), (330, 410), (360, 396), (430, 396)),
        goal="region", goal_x=(340, 470), goal_y=(380, 405), goal_grounded=True,
    )
    return prefix + (Finish((leg_a, leg_b, leg_c, leg_d), seeds=1, kept=2),)


def play_tourian_escape_four_any(session: ControllerSession) -> object:
    """Escape Room 4: single-wall climbs, corner cut, moonfall, and fast right-shaft follow."""
    from super_metroid.routes.skills.tas_follow import play_tas_room

    if session.state.room_id != ROOM_ESCAPE_4 or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape_room4_any requires Escape Room 4 with the timer running")
    ref = _load_clean_any_room(ROOM_ESCAPE_4)
    for follow_rs in (True, False):
        try:
            return play_tas_room(
                session, ref, _escape_four_any_steps(follow_right_shaft=follow_rs),
                dest=ROOM_CLIMB, label="escape_room4_any", gap_weight=0.5, door_limit=96,
            )
        except TimeoutError as error:
            if follow_rs:
                print(f"[escape_room4_any] {error}; retrying beam right shaft", flush=True)
                continue
            print(f"[escape_room4_any] {error}; falling back", flush=True)
    return _play_tourian_escape_four_nosj_beam(session)


def _has_parlor_left_momentum(env: Any) -> bool:
    """True when Climb enters Parlor with leftward momentum for the opening wall-jump."""
    ram = getattr(env, "wram", None)
    if ram is None:
        ram = env.data.memory.blocks[0x7E0000]
    mom = (int(ram[0x0B46]) | (int(ram[0x0B47]) << 8)) + (
        int(ram[0x0B48]) | (int(ram[0x0B49]) << 8)
    ) / 65536.0
    return mom >= 0.75


def _spark_climb_to_ceiling_exit(session: ControllerSession) -> bool:
    """Short-charge vertical shinespark up Climb until the ceiling crash finishes.

    Used when Climb is entered without carried Speed Booster (``speed_counter < 2``)
    so the TAS top-of-Climb exit can still deliver Parlor left momentum.
    Returns True if the spark reached the top of the shaft (y <= 220), False otherwise.
    """
    phase = "charge"
    local = still = 0
    previous_x: int | None = None
    queue: list[tuple[str, ...]] = []
    sparked = False

    def enter(name: str) -> None:
        nonlocal phase, local
        phase, local = name, 0

    for frame in range(420):
        state = session.state
        if state.room_id != ROOM_CLIMB or state.health <= 0 or state.phase is not GameplayPhase.ORDINARY_GAMEPLAY:
            return False
        x = state.samus_x
        grounded = state.vertical_direction == 0
        if phase == "charge":
            if state.speed_counter >= 4 and x >= CLIMB_SPARK_STORE_X and grounded:
                enter("store")
            elif x > 330 or frame > 150 or (state.samus_y < 2130 and grounded):
                return False
        if phase == "store":
            if state.shinespark_timer:
                enter("column")
            elif local > 8:
                return False
        if phase == "column":
            still = still + 1 if x == previous_x else 0
            previous_x = x
            inside = CLIMB_SPARK_COLUMN[0] <= x <= CLIMB_SPARK_COLUMN[1]
            if not queue and still >= 2 and inside and state.pose in (1, 2):
                enter("launch")
                queue.extend([("A",)] * 2 + [("UP", "A")] * 3)
            elif state.shinespark_timer < 20:
                return False
        if phase == "launch" and not queue:
            enter("flight")
        if phase == "flight":
            sparking = state.pose in SPARK_TRAVEL_POSES
            sparked |= sparking
            if sparked and not sparking:
                return state.samus_y <= 220
            if not sparked and local > 40:
                return False

        local += 1
        names: tuple[str, ...]
        if phase == "charge":
            ram = session.env.get_ram()
            wrapping = int(ram[ADDR_ANIMATION_FRAME]) >= 9 and int(ram[ADDR_ANIMATION_TIMER]) <= 1
            dash = wrapping or state.speed_counter >= 4
            names = ("RIGHT",) + (("B",) if dash else ()) + (("X",) if frame == 0 else ())
        elif phase == "store":
            names = ("RIGHT", "B", "DOWN")
        elif phase in ("column", "launch"):
            if queue:
                names = queue.pop(0)
            elif x < CLIMB_SPARK_COLUMN[0] - 8:
                names = ("RIGHT",)
            elif still < 2:
                names = ()
            elif not CLIMB_SPARK_COLUMN[0] <= x <= CLIMB_SPARK_COLUMN[1]:
                queue.append(())
                names = ("RIGHT",) if x < CLIMB_SPARK_COLUMN[0] else ("LEFT",)
            elif state.pose not in (1, 2):
                queue.append(())
                names = ("UP",)
            else:
                names = ()
        else:
            names = ()
        session.step(snes_action(*names, dtype=np.int8), "escape_climb_short_spark")
    return False


def play_escape_climb_any(session: ControllerSession) -> object:
    """Climb: carried door speed, short charge, and the spark up the west column."""
    from super_metroid.routes.skills.tas_follow import Follow, play_tas_room

    if session.state.room_id != ROOM_CLIMB or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape_climb_any requires Climb with the timer running")
    ref = _load_clean_any_room(ROOM_CLIMB)
    fast_plan = (
        Follow(
            max_frames=340, width=160, per_cell=18, shifts=_ANY_SHIFTS,
            door_y=5, chords=_ANY_FOLLOW_CHORDS, retries=((18.0, 220, 22),),
        ),
    )
    wide_plan = (
        Follow(
            max_frames=500, width=90, per_cell=12, shifts=_ANY_SHIFTS,
            door_y=5, chords=_ANY_FOLLOW_CHORDS, retries=((18.0, 180, 18),),
        ),
    )
    if session.state.speed_counter >= 2:
        for plan, accept in (
            (fast_plan, _has_parlor_left_momentum),
            (fast_plan, None),
            (wide_plan, _has_parlor_left_momentum),
            (wide_plan, None),
        ):
            try:
                return play_tas_room(
                    session, ref, plan, dest=ROOM_PARLOR, label="escape_climb_any",
                    door_limit=120, accept=accept,
                )
            except TimeoutError as error:
                if accept is not None:
                    print(f"[escape_climb_any] {error}; retrying", flush=True)
                    continue
                print(f"[escape_climb_any] {error}; trying short-charge handoff", flush=True)

    # Without carried door speed (speed_counter < 2), short-charge up the west column
    # and hand off after the ceiling crash to the TAS top exit for Parlor left momentum.
    if _spark_climb_to_ceiling_exit(session):
        top_plan = (
            Follow(
                max_frames=140, width=160, per_cell=18, shifts=_ANY_SHIFTS,
                door_y=5, chords=_ANY_FOLLOW_CHORDS, retries=((24.0, 220, 22),),
            ),
        )
        for accept in (_has_parlor_left_momentum, None):
            try:
                return play_tas_room(
                    session, ref, top_plan, dest=ROOM_PARLOR, label="escape_climb_any_top",
                    join=185, door_limit=120, accept=accept,
                )
            except TimeoutError as error:
                print(f"[escape_climb_any_top] {error}; retrying", flush=True)
    _play_escape_climb_spark_reactive(session)
    return None


def _escape_parlor_any_steps(*, split_entry: bool) -> tuple:
    from super_metroid.routes.skills.beam import BeamSpec
    from super_metroid.routes.skills.tas_follow import Finish, Follow

    corr_leg = BeamSpec(
        room=ROOM_PARLOR, chords=_ANY_PARLOR_CORR_CHORDS, chunk=2, width=280, per_cell=26,
        tube=130.0, max_frames=240, extra_frames=12, energy_weight=3.0, speed_weight=30.0,
        watch=((0x0B3F, 1), (0x18A8, 4)),
        reward=((0x0B3F, 1, 2, 80.0), (0x0B3F, 1, 3, 140.0), (0x0B3F, 1, 4, 240.0)),
        guide=(
            (400, 172), (470, 154), (575, 156), (709, 185),
            (827, 90), (925, 106), (1065, 147), (1141, 155), (1265, 140),
        ),
        goal="door", goal_x=(1220, 1300), goal_y=(90, 180),
    )
    if split_entry:
        return (
            Follow(goal=30, near=16.0, chunk=1, max_frames=55, width=96, per_cell=14,
                   shifts=_ANY_SHIFTS, chords=_ANY_FOLLOW_CHORDS, retries=((24.0, 160, 18),)),
            Follow(goal=300, near=24.0, chunk=2, max_frames=340, width=96, per_cell=14,
                   shifts=_ANY_SHIFTS, chords=_ANY_FOLLOW_CHORDS, retries=((34.0, 180, 18),)),
            # Six finish seeds: from v11's R201 entry two seeds gave 714+823f (R201+R202), six give
            # 676+836f (-25f); from v9's entry both give 639+845f.
            Finish((corr_leg,), seeds=4, kept=12),
        )
    return (
        Follow(goal=300, near=26.0, chunk=2, max_frames=400, width=120, per_cell=16,
               shifts=_ANY_SHIFTS, chords=_ANY_FOLLOW_CHORDS,
               retries=((36.0, 200, 20), (65.0, 200, 20))),
        Finish((corr_leg,), seeds=4, kept=12),
    )


_BAD_LANDING_POSES = frozenset((29, 30, 31, 32, 39, 40, 49, 50, 61, 62, 65))


def _parlor_fast_exit(env: Any) -> bool:
    """True when Parlor exits upright (not crouched/morphed) with carried speed (sc>=1) or clean ifr==0."""
    ram = getattr(env, "wram", None)
    if ram is None:
        ram = env.data.memory.blocks[0x7E0000]
    pose = int(ram[0x0A1C])
    sc = int(ram[0x0B3F])
    ifr = int(ram[0x18A8]) | (int(ram[0x18A9]) << 8)
    return pose not in _BAD_LANDING_POSES and (sc >= 1 or ifr == 0)


def _parlor_upright_exit(env: Any) -> bool:
    """True when Parlor delivers Samus upright into Landing Site (avoids crouch/morph stall)."""
    ram = getattr(env, "wram", None)
    if ram is None:
        ram = env.data.memory.blocks[0x7E0000]
    return int(ram[0x0A1C]) not in _BAD_LANDING_POSES


def play_escape_parlor_any(session: ControllerSession) -> object:
    """Parlor: clean wall-jump climb follow + fast corridor beam finish."""
    from super_metroid.routes.skills.tas_follow import play_tas_room

    if session.state.room_id != ROOM_PARLOR or session.state.timer_type not in ACTIVE_ESCAPE_TIMER_STATES:
        raise RuntimeError("escape_parlor_any requires Parlor with the timer running")
    ref = _load_clean_any_room(ROOM_PARLOR)
    modes = (True, False) if session.state.pose in (25, 26) else (False,)
    for split_entry in modes:
        for accept in (_parlor_fast_exit, _parlor_upright_exit, None):
            try:
                return play_tas_room(
                    session, ref, _escape_parlor_any_steps(split_entry=split_entry),
                    dest=ROOM_LANDING_SITE, label="escape_parlor_any", gap_weight=0.5,
                    door_limit=96, accept=accept,
                )
            except TimeoutError as error:
                if accept is not None:
                    print(f"[escape_parlor_any] {error}; retrying with looser exit filter", flush=True)
                    continue
                if split_entry:
                    print(f"[escape_parlor_any] {error}; retrying unsplit climb", flush=True)
                else:
                    print(f"[escape_parlor_any] {error}; falling back", flush=True)
    return _play_escape_parlor_beam_legs(session)


# Samus's pose once the gunship has taken her.
_SHIP_POSE = 0x9B
# From the west door along the low ground and up onto the deck: dash, fly, brake
# and press Down at the middle of the ship.
_SHIP_GUIDE = (
    (40, 1163), (180, 1210), (420, 1210), (620, 1195), (760, 1205), (900, 1070), (1050, 1040),
    (1152, 1060), (1152, 1091),
)


def _wait_ship_launch_ending(session: ControllerSession) -> SuperMetroidState:
    """Wait out the ~640f gunship takeoff cutscene until ending/credits."""
    for _ in range(1800):
        state = session.state
        if state.phase is GameplayPhase.ENDING_OR_CREDITS:
            return state
        session.step(snes_action(dtype=np.int8), "escape_ship_launch")
    raise TimeoutError(f"ship launch did not reach the ending: {session.state}")


def _play_ship_launch_beam_fallback(session: ControllerSession) -> SuperMetroidState:
    """Single-leg fallback beam from anywhere in Landing Site to gunship boarding and ending."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE, guide=_SHIP_GUIDE,
            chords=("-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D", "r+R+B", "l+R+B"),
            goal="region", goal_x=(1100, 1200), goal_y=(1070, 1110),
            goal_words=((0x0A1C, 1, _SHIP_POSE),), chunk=3, width=400, per_cell=40, tube=140.0,
            max_frames=420, energy_weight=2.0, smooth=True,
        ),
        label="escape_ship_search",
    )
    return _wait_ship_launch_ending(session)


def _board_ship_blue_hop(session: ControllerSession) -> SuperMetroidState:
    """Arm-pumped blue run with steam-dodge/i-frame hop search to x>=805, then short board beam."""
    from super_metroid.routes.skills.beam import BeamSpec, beam_search, chord, smooth_actions

    env = session.env
    # Stand up on a rising UP edge if Parlor delivered Samus crouched/morphed.
    c_u, c_r = chord("U"), chord("R")
    for k in range(20):
        st0 = session.state
        if st0.pose not in _BAD_LANDING_POSES:
            break
        session.step(c_u if (st0.pose in _BAD_LANDING_POSES and (k % 2 == 1)) else c_r, "ship_blue_stand_right")
    root = env.em.get_state()
    c_rb = chord("R+B")
    c_rbl = chord("R+B+l")
    c_rbr = chord("R+B+r")
    c_rba = chord("R+B+A")
    best: tuple[float, int, int, int, int, int, int, int, int] | None = None
    best_spd = 0
    cands = [
        (p_idx, phase, pump_min_x, s, j, -1, 0)
        for p_idx in (0, 1)
        for phase in (0, 1)
        for pump_min_x in (0, 205)
        for s, j in ([(0, 0)] + [(s, j) for s in range(0, 88, 2) for j in (1, 2, 4, 6)])
    ]
    pumps = (c_rbl, c_rbr)

    def _eval_hop(cand: tuple[int, int, int, int, int, int, int]) -> tuple[float, int, int] | None:
        p_idx, phase, pump_min_x, s1, j1, s2, j2 = cand
        c_p = pumps[p_idx]
        env.em.set_state(root)
        for frame in range(180):
            ram0 = getattr(env, "wram", None)
            if ram0 is None:
                ram0 = env.data.memory.blocks[0x7E0000]
            x0 = int(ram0[0x0AF6]) | (int(ram0[0x0AF7]) << 8)
            in_j = (s1 <= frame < s1 + j1) or (s2 >= 0 and s2 <= frame < s2 + j2)
            action = c_rba if in_j else (c_p if (x0 >= pump_min_x and (frame & 1) == phase) else c_rb)
            env.em.set_button_mask(action, 0)
            env.em.step()
            env.data.update_ram()
            ram = getattr(env, "wram", None)
            if ram is None:
                ram = env.data.memory.blocks[0x7E0000]
            hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
            gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
            if hp <= 0 or gs != 8:
                return None
            x = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
            spd = int(ram[0x0B3F])
            if x >= (805 if spd >= 4 else 885):
                vx = (int(ram[0x0B42]) | (int(ram[0x0B43]) << 8)) + (
                    int(ram[0x0B44]) | (int(ram[0x0B45]) << 8)
                ) / 65536.0
                score = frame + 1 - 12.0 * spd - 1.5 * vx - 0.12 * (x - 805) - (20.0 if hp >= 20 else 0.0)
                return (score, frame + 1, spd)
        return None

    try:
        for cand in cands:
            res = _eval_hop(cand)
            if res is not None:
                score, r_frames, spd = res
                if spd > best_spd:
                    best_spd = spd
                if best is None or score < best[0]:
                    best = (score, r_frames, *cand)
        # If 1-hop couldn't preserve Speed Booster (e.g. shifted steam jets), try 2 short hops.
        if best is None or best_spd < 4:
            for p_idx in (0, 1):
                for s1 in range(2, 44, 4):
                    for s2 in range(s1 + 24, 92, 6):
                        for j1, j2 in ((2, 2), (4, 2), (2, 4), (4, 4)):
                            cand = (p_idx, 0, 205, s1, j1, s2, j2)
                            res = _eval_hop(cand)
                            if res is not None and (best is None or res[0] < best[0]):
                                best = (res[0], res[1], *cand)
    finally:
        env.em.set_state(root)
        env.data.update_ram()
    if best is None:
        raise TimeoutError("ship blue-hop search did not reach x>=805")
    _, run_frames, p_idx, phase, pump_min_x, s1, j1, s2, j2 = best
    c_p = pumps[p_idx]
    run_actions = []
    env.em.set_state(root)
    for frame in range(run_frames):
        ram0 = getattr(env, "wram", None)
        if ram0 is None:
            ram0 = env.data.memory.blocks[0x7E0000]
        x0 = int(ram0[0x0AF6]) | (int(ram0[0x0AF7]) << 8)
        in_j = (s1 <= frame < s1 + j1) or (s2 >= 0 and s2 <= frame < s2 + j2)
        act = c_rba if in_j else (c_p if (x0 >= pump_min_x and (frame & 1) == phase) else c_rb)
        env.em.set_button_mask(act, 0)
        env.em.step()
        run_actions.append(act)
    env.em.set_state(root)
    env.data.update_ram()
    # Verify the short boarding beam succeeds from the end of the blue run before committing.
    # If the run overshot the launch ramp (e.g. spd reached 4 past x=840), retry 20f earlier.
    hits = []
    board_start = root
    board_spec = None
    for backoff in (0, 20):
        cand_run = run_actions[:-backoff] if backoff else run_actions
        if not cand_run:
            continue
        env.em.set_state(root)
        for action in cand_run:
            env.em.set_button_mask(action, 0)
            env.em.step()
        env.data.update_ram()
        board_start = env.em.get_state()
        bx = int(read_wram_u16(env, 0x0AF6))
        by = int(read_wram_u16(env, 0x0AFA))
        env.em.set_state(root)
        env.data.update_ram()

        board_spec = BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=((bx, by), (920, 1095), (1040, 1072), (1152, 1091)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "B", "L", "L+B", "L+A", "L+B+A", "D", "U"),
            goal="region", goal_x=(1100, 1200), goal_y=(1070, 1110),
            goal_words=((0x0A1C, 1, _SHIP_POSE),), chunk=2, width=220, per_cell=28,
            tube=160.0, max_frames=120 + backoff, extra_frames=8, energy_weight=2.0,
            speed_weight=0.0, smooth=True,
        )
        hits = beam_search(board_start, board_spec, keep=8)
        if hits:
            run_actions = cand_run
            break
    if not hits or board_spec is None:
        raise TimeoutError("ship boarding beam found no route from blue run")
    try:
        board_actions = smooth_actions(env, board_start, board_spec, hits[0].actions)
    finally:
        env.em.set_state(root)
        env.data.update_ram()
    for action in run_actions:
        session.step(action, "escape_ship_blue_run")
    for action in board_actions:
        session.step(action, "escape_ship_board")
    return session.state


def play_ship_launch_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 339: fast blue-hop run + boarding beam to gunship, with full-room beam fallback."""
    state = session.state
    if state.room_id != ROOM_LANDING_SITE or state.timer_type != 6:
        raise RuntimeError("ship launch requires Landing Site with the Zebes escape timer running")
    if (
        getattr(session, "env", None) is not None
        and (state.equipped_items & SPEED_BOOSTER_ITEM)
        and state.samus_x < 500
    ):
        try:
            _board_ship_blue_hop(session)
            return _wait_ship_launch_ending(session)
        except TimeoutError as error:
            print(f"[escape_ship_search] blue-hop failed ({error}); falling back", flush=True)
    return _play_ship_launch_beam_fallback(session)


# The any% movie's Landing Site, door to the gunship deck (no door, so not a TasRoom).
_SHIP_SLICE = "escape_any_3653M/91F8_ship.json"
# Hand the movie's run to the boarding search here: airborne, past the last ledge.
_SHIP_HANDOFF = 110


def _ship_approach(
    state: SuperMetroidState, *, jumped: bool, down_held: bool
) -> tuple[str, ...]:
    x, y = state.samus_x, state.samus_y
    vertical = state.vertical_direction

    # Run from the west door and jump off the last stretch of low ground.
    if y >= 1160 and x < 738:
        return ("B", "RIGHT")
    if (y >= 1160 and not jumped) or (jumped and y > 975 and vertical == 1 and x < 1040):
        return ("B", "RIGHT", "A")

    # Coast toward the ship and brake in the air before landing on its deck.
    if x < 1000:
        return ("RIGHT",)
    if vertical:
        return ("LEFT",) if 1103 <= x <= 1200 and state.pose in (0x81, 0x19) else ()

    # Walk in short pulses so a DOWN press lands inside the boarding window.
    if 1100 <= x <= 1200 and y in (1091, 1096):
        if state.pose in (39, 40):
            return ("UP",)
        if state.velocity_x_sub >= 14000 or state.momentum_x:
            return ()
        if abs(x - 1152) <= 2 and y == 1091 and not state.velocity_x and not state.velocity_x_sub:
            return () if down_held else ("DOWN",)
    if x < 1150:
        return ("RIGHT",)
    if x > 1154:
        return ("LEFT",)
    return ()


def play_ship_launch(session: ControllerSession, *, timeout_frames: int = 1800) -> None:
    """Board from the escape-side Landing Site door and wait for the ending."""
    state = session.state
    if state.room_id != ROOM_LANDING_SITE or state.timer_type != 6:
        raise RuntimeError("ship launch requires Landing Site with the Zebes escape timer running")
    jumped = down_held = False
    for elapsed in range(timeout_frames + 1):
        state = session.state
        if state.room_id != ROOM_LANDING_SITE or state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"ship approach failed at frame {elapsed}: {state}")
        if state.phase is GameplayPhase.ENDING_OR_CREDITS:
            return
        if elapsed == timeout_frames:
            break
        # The ship takes control as soon as the boarding pose is set.
        names = ()
        if state.phase is GameplayPhase.ORDINARY_GAMEPLAY and state.pose not in (0x9A, 0x9B):
            names = _ship_approach(state, jumped=jumped, down_held=down_held)
            if state.samus_y >= 1160:
                jumped = "A" in names or (jumped and state.samus_x >= 738)
        down_held = "DOWN" in names
        session.step(snes_action(*names, dtype=np.int8), "escape_ship_launch")
    raise TimeoutError(f"ship launch did not reach the ending within {timeout_frames} frames")


ESCAPE_ROW_CONTROLLERS = {
    ("0xDD58", "0xDE4D", None): play_mother_brain_closeout,
    ("0xDE4D", "0xDE7A", None): play_tourian_escape_one,
    ("0xDE7A", "0xDEA7", None): play_tourian_escape_two,
    ("0xDEA7", "0xDEDE", None): play_tourian_escape_three,
    ("0xDEDE", "0x96BA", None): play_tourian_escape_four,
    ("0x96BA", "0x92FD", None): play_escape_climb,
    ("0x92FD", "0x91F8", None): play_escape_parlor,
    ("0x91F8", None, "ending_or_credits"): play_ship_launch,
}


def finish_controller_for(
    state: SuperMetroidState, room: str, destination: str | None, goal_phase: str | None
) -> Callable[[ControllerSession], None] | None:
    """Select the late-game controller for a live escape or Mother Brain leave."""
    if state.room_id == ROOM_MOTHER_BRAIN or state.timer_type in ACTIVE_ESCAPE_TIMER_STATES:
        return ESCAPE_ROW_CONTROLLERS.get((room, destination, goal_phase))
    return None


def play_credits_tail(env: Any, *, timeout_frames: int = 24_000) -> np.ndarray:
    """Play neutral inputs from the ending until the final screen is displayed."""
    idle = idle_action(dtype=np.int8)
    for elapsed in range(timeout_frames + 1):
        if credits_complete(env):
            return np.repeat(idle[np.newaxis, :], elapsed, axis=0)
        if read_wram_u16(env, ADDR_GAME_STATE) not in (38, 39):
            raise RuntimeError("game left the ending before the final credits screen")
        if elapsed < timeout_frames:
            env.step(idle)
    raise RuntimeError(f"final credits screen did not appear within {timeout_frames} frames")

# These are planning bounds only. They do not drive emulator frames yet.
DEFAULT_ESCAPE_TIMEOUTS: dict[int, int] = {
    ROOM_ESCAPE_1: 1_800,
    ROOM_ESCAPE_2: 1_800,
    ROOM_ESCAPE_3: 1_800,
    ROOM_ESCAPE_4: 1_800,
    ROOM_LANDING_SITE: 2_400,
}


def _room_evidence(room_id: int, timeout_frames: int) -> dict[str, object]:
    """Describe one deferred room controller without touching a session."""
    return {
        "roomId": room_id,
        "roomIdHex": f"0x{room_id:04X}",
        "timeoutFrames": timeout_frames,
        "status": "stub",
        "success": False,
        "implemented": False,
    }


def play_escape_chain_scaffold(
    session: Any,
    *,
    room_timeouts: Mapping[int, int] | None = None,
) -> dict[str, object]:
    """Return bounded escape-chain evidence for future controller work.

    ``session`` is accepted to match the eventual segment surface, but is only
    inspected for an optional current state. This stub never steps, warps,
    places Samus, or writes RAM. The returned evidence is not a clear.
    """
    timeouts = dict(DEFAULT_ESCAPE_TIMEOUTS)
    if room_timeouts is not None:
        timeouts.update(room_timeouts)
    invalid = {
        room_id: timeout
        for room_id, timeout in timeouts.items()
        if room_id in ESCAPE_CHAIN_ROOM_IDS and timeout <= 0
    }
    if invalid:
        raise ValueError(f"escape room timeouts must be positive: {invalid}")

    state = getattr(session, "state", None)
    current_room = getattr(state, "room_id", None)
    return {
        "developmentOnly": True,
        "outcome": "scaffold_only",
        "success": False,
        "currentRoomId": current_room,
        "rooms": [
            _room_evidence(room_id, timeouts[room_id])
            for room_id in ESCAPE_CHAIN_ROOM_IDS
        ],
    }


def play_escape_room_1(session: Any, *, timeout_frames: int = 1_800) -> dict[str, object]:
    """Deferred bounded stub for Tourian escape room 1."""
    return _play_escape_room_stub(session, ROOM_ESCAPE_1, timeout_frames)


def _play_escape_room_stub(
    session: Any, room_id: int, timeout_frames: int
) -> dict[str, object]:
    if timeout_frames <= 0:
        raise ValueError("escape room timeout must be positive")
    state = getattr(session, "state", None)
    return {
        **_room_evidence(room_id, timeout_frames),
        "currentRoomId": getattr(state, "room_id", None),
    }
