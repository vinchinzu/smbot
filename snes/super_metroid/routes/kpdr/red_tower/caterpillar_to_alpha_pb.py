"""Spazer-safe Caterpillar descent to the Alpha Power Bomb room (K5 hop 14)."""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_beam_ready,
    fast_select_weapon,
    hold,
    hold_until,
    read_room_tile_type,
    require_room,
    select_weapon,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.red_tower.alpha_pb import play_alpha_pb_collect
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg
from super_metroid.routes.skills.moonfall import is_moonwalking, require_moonwalk_on, uncapped_fall

ROOM_CATERPILLAR = 0xA322
ROOM_ALPHA_PB = 0xA3AE

_DESCENT_BUDGET = 1800
_ENTRY_SHAFT_MIN_X = 78
_ENTRY_SHAFT_MAX_X = 100
_ENTRY_FLOOR_Y = 1405


def _entry_shelf_dir(x: int) -> str | None:
    """Walk back to the first shaft. x>100 is the right ledge after a Cacatac hit."""
    if int(x) > _ENTRY_SHAFT_MAX_X:
        return "LEFT"
    if int(x) < _ENTRY_SHAFT_MIN_X:
        return "RIGHT"
    return None


def _downshot(session: ControllerSession, frame: int, *horizontal: str) -> None:
    """Aim down continuously and multi-tap beam for Spazer shot blocks."""
    buttons = [*horizontal, "DOWN"]
    if frame % 3 == 0:
        buttons.append("X")
    hold(session, 1, *buttons, reason="caterpillar_spazer_downshot")


def play_caterpillar_to_alpha_pb(session: ControllerSession) -> SuperMetroidState:
    """Descend Caterpillar reactively and leave through its bottom-left door."""
    require_room(session, ROOM_CATERPILLAR, "caterpillar_to_alpha_pb")
    select_weapon(session, 0)
    bottom_frames = 0

    for frame in range(_DESCENT_BUDGET):
        state = session.state
        if int(state.room_id) == ROOM_ALPHA_PB:
            wait_ordinary_room(
                session,
                ROOM_ALPHA_PB,
                settle_frames=260,
                label="caterpillar_to_alpha_pb",
            )
            return play_alpha_pb_collect(session)
        if int(state.room_id) != ROOM_CATERPILLAR:
            raise RuntimeError(
                "caterpillar_to_alpha_pb: unexpected room "
                f"0x{int(state.room_id):04X}"
            )

        x = int(state.samus_x)
        y = int(state.samus_y)

        # Entry shelf: run to the first shaft and jump in. Recenter only
        # when standing on the right ledge — not mid-jump (x can pass 100).
        if y < 1490:
            grounded = (
                int(state.velocity_y) == 0 and int(state.vertical_direction) == 0
            )
            if grounded and _entry_shelf_dir(x) == "LEFT":
                hold(session, 1, "LEFT", reason="caterpillar_entry_recenter")
            elif x < _ENTRY_SHAFT_MIN_X:
                hold(session, 1, "RIGHT", reason="caterpillar_entry_runup")
            elif y >= _ENTRY_FLOOR_Y and (
                grounded or int(state.vertical_direction) == 1
            ):
                hold(session, 1, "A", reason="caterpillar_entry_jump")
            else:
                _downshot(session, frame)
            continue

        # The narrow shelves alternate sides. Recenter before each down-shot
        # so Spazer's side pellets cannot leave the block directly below intact.
        if y < 1585:
            horizontal = ("LEFT",) if x > 70 else ()
            _downshot(session, frame, *horizontal)
            continue
        if y < 1810:
            if y >= 1660 and int(state.velocity_y) == 0:
                hold(session, 1, "LEFT", reason="caterpillar_third_shelf_left")
                continue
            horizontal = ("RIGHT",) if x < 78 else (("LEFT",) if x > 100 else ())
            _downshot(session, frame, *horizontal)
            continue
        if y < 1910:
            horizontal = ("LEFT",) if x > 72 else ()
            _downshot(session, frame, *horizontal)
            continue

        # Open the blue door from a stable stand, give its animation time to
        # clear, then walk through. Holding a charged beam while walking can
        # pin Samus in the firing pose short of the threshold.
        if y < 1928 or int(state.velocity_y) != 0:
            hold(session, 1, reason="caterpillar_bottom_land")
            continue
        if bottom_frames == 0:
            select_weapon(session, 2)
            hold(session, 1, reason="caterpillar_bottom_super_selected")
        elif bottom_frames < 3:
            hold(session, 1, "LEFT", reason="caterpillar_bottom_door_face")
        elif bottom_frames < 8:
            hold(session, 1, reason="caterpillar_bottom_door_release")
        elif bottom_frames == 8:
            hold(session, 1, "X", reason="caterpillar_bottom_door_shot")
        elif bottom_frames < 78:
            hold(session, 1, reason="caterpillar_bottom_door_open")
        else:
            hold(session, 1, "LEFT", reason="caterpillar_bottom_left_exit")
        bottom_frames += 1

    state = session.state
    raise TimeoutError(
        "caterpillar_to_alpha_pb: descent timeout: "
        f"room=0x{int(state.room_id):04X} pose={state.pose} "
        f"xy=({state.samus_x},{state.samus_y}) beams=0x{state.collected_beams:04X}"
    )


# Follow the TAS's down-shots through the paired blocks. Below them, the
# guide follows the openings around alternate sides of the shaft shelves.
_ROOM_COLUMNS = 48
_SHAFT_BLOCKS = tuple(0x10002 + 2 * (row * _ROOM_COLUMNS + 5) for row in (90, 92, 102))

_CATERPILLAR_DESCENT = BeamSpec(
    room=ROOM_CATERPILLAR,
    guide=(
        (39, 1419), (88, 1408), (88, 1500), (64, 1535), (64, 1570),
        (90, 1620), (90, 1660), (45, 1725), (45, 1795), (65, 1820), (54, 1931),
    ),
    chords=(
        "R", "R+B", "L", "L+B", "D", "D+X", "D+L", "D+L+X", "D+R",
        "D+R+X", "X", "L+X", "R+X", "R+A+X", "L+A+X", "L+A", "R+A", "A", "U", "-",
    ),
    goal_x=(40, 71),
    goal_y=(1924, 1933),
    goal_grounded=True,
    chunk=4,
    width=100,
    per_cell=20,
    tube=78,
    max_frames=420,
    no_damage=True,
    smooth=True,
)

# The lower shot block is the right edge of the last standing shelf. Keep
# the moonwalk on that shelf, then steer right through the narrow opening.
_UPPER_CHUTE = replace(
    _CATERPILLAR_DESCENT,
    guide=((39, 1419), (82, 1395), (92, 1410), (92, 1470), (88, 1505)),
    goal_x=(79, 103), goal_y=(1503, 1518), goal_grounded=False,
    chords=(*_CATERPILLAR_DESCENT.chords, "R+B+A", "R+B+A+X", "R+l+X", "R+l+X+A"),
    watch=tuple((address, 0x1000) for address in _SHAFT_BLOCKS[:2]),
    reward=tuple((address, 0x1000, 0, weight) for address, weight in zip(_SHAFT_BLOCKS, (45.0, 90.0))),
    width=115, chunk=3, max_frames=120, speed_weight=2.0,
)
_MOONFALL_SHELF = replace(
    _CATERPILLAR_DESCENT,
    guide=((90, 1505), (72, 1535), (65, 1565), (85, 1615), (88, 1650),
           (52, 1726), (52, 1795), (74, 1860), (72, 1892)),
    goal_x=(63, 78), goal_y=(1609, 1613),
    chords=(*_CATERPILLAR_DESCENT.chords, "L+l+X", "L+l+X+A", "R+l+X", "R+l+X+A", "L+l", "R+l"),
    watch=((_SHAFT_BLOCKS[2], 0x1000), (0x0B2E, 0x1000)),
    reward=((_SHAFT_BLOCKS[2], 0x1000, 0, 35.0), (0x0B2E, 0x1000, 15, 30.0)),
    width=125, max_frames=120, speed_weight=4.0,
)
_LOWER_CHUTE = replace(
    _CATERPILLAR_DESCENT,
    guide=((121, 1751), (113, 1775), (101, 1817), (92, 1847), (74, 1869), (64, 1905), (54, 1931)),
    chords=("L", "L+B", "L+X", "L+l+X", "L+B+l+X", "L+D+X", "D+X", "L+D", "D", "U",
            "L+A", "L+B+A", "R", "R+X", "R+D+X", "X", "-"),
    goal_x=(45, 73), goal_y=(1908, 1934), goal_grounded=False,
    watch=((0x0FDE, 8), (0x101E, 8)),
    per_cell=22, chunk=3, max_frames=120,
)


_ALPHA_GREEN_CAP = 0x10002 + 2 * (118 * _ROOM_COLUMNS + 1)


def play_caterpillar_descent(session: ControllerSession) -> SuperMetroidState:
    """Shoot through the shaft, spend one Super at the green door, and enter Alpha."""
    label = "caterpillar_descent"
    require_room(session, ROOM_CATERPILLAR, label)
    energy = session.state.health
    ensure_beam_ready(session, label=label)
    env = getattr(session, "env", None)
    if env is not None and session.state.super_missiles >= 1:
        snap = env.em.get_state()
        try:
            from super_metroid.routes.skills.race import RolloutSession

            class _Cap(RolloutSession):
                def __init__(self, e: object) -> None:
                    super().__init__(e)
                    self.actions: list = []

                def step(self, action, reason: str = ""):
                    import numpy as np

                    self.actions.append(np.asarray(action, dtype=np.int8).copy())
                    return super().step(action, reason)

            cap = _Cap(env)
            st0 = cap.state
            leg1 = BeamSpec(
                room=ROOM_CATERPILLAR,
                guide=((st0.samus_x, st0.samus_y), (88, 1408), (88, 1495), (56, 1552), (88, 1612), (88, 1665)),
                chords=(
                    "R+B", "R+B+A", "R+A", "R", "L", "L+B", "L+A",
                    "D", "D+X", "D+L", "D+L+X", "D+R", "D+R+X",
                    "R+l+X", "L+l+X", "A", "-",
                ),
                goal="region",
                goal_x=(55, 115),
                goal_y=(1655, 1695),
                goal_grounded=False,
                chunk=2,
                width=200,
                per_cell=20,
                tube=96.0,
                speed_weight=8.0,
                max_frames=165,
                extra_frames=4,
                no_damage=True,
                smooth=True,
                moonfall=True,
                watch=tuple((a, 0x1000) for a in _SHAFT_BLOCKS) + ((0x0B64, 8), (0x0B66, 8)),
                reward=(
                    (_SHAFT_BLOCKS[0], 0x1000, 0, 50.0),
                    (_SHAFT_BLOCKS[1], 0x1000, 0, 100.0),
                    (_SHAFT_BLOCKS[2], 0x1000, 0, 160.0),
                ),
            )
            play_beam(cap, leg1, label=f"{label}_l1")
            for _ in range(10):
                if cap.state.selected_item == 2:
                    break
                hold(cap, 1, "LEFT", "SELECT", reason=f"{label}_sel")
                if cap.state.selected_item == 2:
                    break
                hold(cap, 1, "LEFT", reason=f"{label}_sel_gap")
            st_sel = cap.state
            leg2 = BeamSpec(
                room=ROOM_CATERPILLAR,
                guide=(
                    (st_sel.samus_x, st_sel.samus_y), (46, 1744), (46, 1805),
                    (76, 1856), (76, 1905), (54, 1931),
                ),
                chords=("L", "L+B", "L+B/L+B+l", "L+A", "L+B+A", "R", "R+B", "R+A", "U+L", "U", "-"),
                goal="region",
                goal_x=(36, 72),
                goal_y=(1924, 1934),
                goal_grounded=True,
                chunk=2,
                width=220,
                per_cell=22,
                tube=96.0,
                speed_weight=10.0,
                max_frames=120,
                extra_frames=4,
                no_damage=True,
                smooth=True,
            )
            play_beam(cap, leg2, label=f"{label}_l2")
            leave = _finish_caterpillar_door(cap, label, energy)
            if leave.health >= energy:
                actions = cap.actions
                env.em.set_state(snap)
                env.data.update_ram()
                for act in actions:
                    session.step(act, label)
                return session.state
            env.em.set_state(snap)
            env.data.update_ram()
        except TimeoutError as exc:
            print(f"[{label}] fast descent fallback: {exc}", flush=True)
            env.em.set_state(snap)
            env.data.update_ram()
    play_beam(session, _CATERPILLAR_DESCENT, label=label)
    return _finish_caterpillar_door(session, label, energy)


def play_caterpillar_moonfall(session: ControllerSession) -> SuperMetroidState:
    """Drop through the shot blocks, then moonfall down the right-hand opening."""
    label = "caterpillar_moonfall"
    require_room(session, ROOM_CATERPILLAR, label)
    require_moonwalk_on(session.state, label=label)
    energy = session.state.health
    ensure_beam_ready(session, label=label)
    play_beam(session, _UPPER_CHUTE, label=f"{label}_upper")
    play_beam(session, _MOONFALL_SHELF, label=f"{label}_shelf")

    if read_room_tile_type(session.env, 102, 5):
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_face_right")
        hold(session, 1, "L", reason=f"{label}_aim")
        hold(session, 1, "L", "X", reason=f"{label}_shot_block")
        hold_until(
            session, lambda _: not read_room_tile_type(session.env, 102, 5),
            timeout=16, reason=f"{label}_beam_travel",
        )
    hold(session, 1, "LEFT", reason=f"{label}_face_left")
    hold_until(
        session, lambda state: state.samus_x >= 73 and is_moonwalking(state),
        "RIGHT", "L", "X", timeout=38, reason=f"{label}_walk",
    )
    hold(session, 1, "RIGHT", "L", "X", "A", reason=f"{label}_jump")
    hold(session, 7, "A", reason=f"{label}_spin")
    fall = hold_until(
        session, lambda state: state.samus_y >= 1751, "RIGHT",
        timeout=70, reason=f"{label}_right_opening",
    )
    if not uncapped_fall(fall):
        raise RuntimeError(f"{label}: fall lost its uncapped speed before the lower opening")
    play_beam(session, _LOWER_CHUTE, label=f"{label}_lower")
    return _finish_caterpillar_door(session, label, energy)


def _finish_caterpillar_door(
    session: ControllerSession, label: str, energy: int,
) -> SuperMetroidState:
    fast_select_weapon(session, 2, label=f"{label}_super")
    supers = session.state.super_missiles
    for frame in range(28):
        keys = ("LEFT", "X") if frame % 2 == 0 else ("LEFT",)
        hold(session, 1, *keys, reason=f"{label}_door_shot")
        if session.state.super_missiles < supers:
            break
    else:
        raise TimeoutError(f"{label}: no Super fired at the green door")
    hold_until(
        session, lambda state: state.game_state in (9, 11) or state.room_id == ROOM_ALPHA_PB,
        "LEFT", "B", timeout=90, reason=f"{label}_door",
    )
    leave = wait_ordinary_room(session, ROOM_ALPHA_PB, settle_frames=260, label=label)
    if leave.health < energy:
        raise RuntimeError(f"{label}: took damage on the way to Alpha Power Bomb Room")
    return leave


__all__ = [
    "ROOM_ALPHA_PB",
    "ROOM_CATERPILLAR",
    "_entry_shelf_dir",
    "play_caterpillar_descent",
    "play_caterpillar_moonfall",
    "play_caterpillar_to_alpha_pb",
]
