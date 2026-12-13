"""Route-agnostic, inventory-adaptive Hellway (0xA2F7) room crossings.

Adapts automatically to live suit/HP (Gravity=4 HP/spike, Varia=8, suitless=16):
uses up to ``max_dboosts`` (default 2) ceiling-spike d-boosts when HP allows, or
drops cleanly to a 0-damage crossing when low on energy. Works for PRKD, KPDR,
100%, Map Rando, and SMZ3.
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_beam_ready,
    hold,
    play_run_shoot_exit,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import ROOM_RED_TOWER
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

ROOM_HELLWAY = 0xA2F7
ROOM_CATERPILLAR = 0xA322

_DOOR_SEAT_X = 690
_DOOR_SEAT_X_MAX = 800
_TRAVERSE_BUDGET = 2200
_JUMP_PERIOD = 36
_JUMP_HOLD = 24

# Door caps in Hellway (48-wide room, row 6, cols 46 and 1): gone once shot.
_EAST_DOOR_WORD = 0x10002 + 2 * (6 * 48 + 46)
_WEST_DOOR_WORD = 0x10002 + 2 * (6 * 48 + 1)

_HELLWAY_EAST_SAFE = BeamSpec(
    room=ROOM_HELLWAY,
    guide=((40, 139), (200, 139), (340, 139), (480, 139), (620, 139), (720, 139), (790, 139)),
    chords=("R+B", "R+B+A", "R+A", "R", "R+B+X", "R+X", "R+B+A+X", "X", "A", "-"),
    goal="door",
    goal_x=(690, 800),
    goal_y=(60, 230),
    chunk=3,
    width=200,
    per_cell=30,
    tube=96.0,
    max_frames=900,
    watch=((_EAST_DOOR_WORD, 0x1000),),
    reward=((_EAST_DOOR_WORD, 0x1000, 0, 60.0),),
    smooth=True,
)

_HELLWAY_EAST_BOOST = replace(
    _HELLWAY_EAST_SAFE,
    guide=((39, 127), (119, 40), (260, 125), (420, 47), (565, 123), (715, 139), (754, 139)),
    chords=with_pumps((
        "R+B", "R+B+A", "L+A", "L", "A", "R+A", "R", "R+B+X",
        "R+B+A+X", "L+A+X", "X", "R+l", "R+r", "-",
    )),
    goal_y=(100, 160),
    goal_grounded=False,
    width=220,
    per_cell=30,
    energy_weight=0.25,
    speed_weight=4.0,
    tube=120.0,
    max_frames=360,
    extra_frames=4,
    chunk=3,
    smooth=False,
    watch=(*_HELLWAY_EAST_SAFE.watch, (0x18A8, 8), (0x18AA, 1)),
    reward=((_EAST_DOOR_WORD, 0x1000, 8, 60.0), (_EAST_DOOR_WORD, 0x1000, 0, 120.0)),
)

_HELLWAY_WEST_BOOST = BeamSpec(
    room=ROOM_HELLWAY,
    guide=((728, 131), (648, 40), (505, 125), (345, 47), (200, 125), (60, 139), (16, 139)),
    chords=with_pumps((
        "L+B", "L+B+A", "R+A", "R", "A", "L+A", "L",
        "L+B+X", "L+B+A+X", "R+A+X", "X", "L+l", "L+r", "-",
    )),
    goal="door",
    goal_x=(0, 80),
    goal_y=(100, 160),
    chunk=2,
    width=200,
    per_cell=26,
    tube=120.0,
    max_frames=360,
    extra_frames=4,
    energy_weight=0.25,
    speed_weight=4.0,
    watch=((_WEST_DOOR_WORD, 0x1000), (0x18A8, 8), (0x18AA, 1)),
    reward=((_WEST_DOOR_WORD, 0x1000, 8, 60.0), (_WEST_DOOR_WORD, 0x1000, 0, 120.0)),
    smooth=False,
)


def _in_right_door_band(x: int) -> bool:
    """True ordinary Hellway right-door band, not a Red Tower slot underflow."""
    return _DOOR_SEAT_X < int(x) < _DOOR_SEAT_X_MAX


def hellway_spike_damage(equipped_items: int) -> int:
    """Per-hit ceiling-spike damage in Hellway: 4 Gravity, 8 Varia, 16 suitless."""
    if equipped_items & 0x0020:
        return 4
    if equipped_items & 0x0001:
        return 8
    return 16


def _spec_for_inventory(
    spec: BeamSpec,
    state: SuperMetroidState,
    *,
    max_dboosts: int = 2,
    min_exit_hp: int = 16,
) -> BeamSpec:
    """Anchor guide to live entry and cap ceiling-spike damage by suit + HP."""
    spike = hellway_spike_damage(int(state.equipped_items))
    budget = min(max(0, max_dboosts) * spike, max(0, int(state.health) - min_exit_hp))
    guide = ((int(state.samus_x), int(state.samus_y)),) + spec.guide[1:]
    if budget < spike:
        return replace(spec, guide=guide, no_damage=True, max_damage=0, energy_weight=25.0)
    return replace(spec, guide=guide, no_damage=False, max_damage=budget)


def play_hellway(
    session: ControllerSession,
    to_room: int,
    *,
    max_dboosts: int = 2,
    min_exit_hp: int = 16,
) -> SuperMetroidState:
    """Inventory-adaptive Hellway (0xA2F7) crossing to Caterpillar (0xA322) or Red Tower (0xA253)."""
    if to_room == ROOM_CATERPILLAR:
        return play_hellway_east(session, max_dboosts=max_dboosts, min_exit_hp=min_exit_hp)
    if to_room == ROOM_RED_TOWER:
        return play_hellway_west(session, max_dboosts=max_dboosts, min_exit_hp=min_exit_hp)
    raise ValueError(f"hellway: unsupported destination room 0x{to_room:04X}")


def play_hellway_east(
    session: ControllerSession,
    *,
    max_dboosts: int = 2,
    min_exit_hp: int = 16,
) -> SuperMetroidState:
    """Cross Hellway east to Caterpillar (0xA322) using up to ``max_dboosts`` ceiling-spike boosts."""
    label = "hellway_east_boost"
    require_room(session, ROOM_HELLWAY, label)
    ensure_beam_ready(session, label=label)
    spec = _spec_for_inventory(
        _HELLWAY_EAST_BOOST, session.state, max_dboosts=max_dboosts, min_exit_hp=min_exit_hp,
    )
    return play_door_leg(session, (spec,), ROOM_CATERPILLAR, label=label, keep=2, settle_frames=280)


def play_hellway_west(
    session: ControllerSession,
    *,
    max_dboosts: int = 2,
    min_exit_hp: int = 16,
) -> SuperMetroidState:
    """Cross Hellway west to Red Tower (0xA253) using up to ``max_dboosts`` ceiling-spike boosts."""
    label = "hellway_west_boost"
    require_room(session, ROOM_HELLWAY, label)
    ensure_beam_ready(session, label=label)
    spec = _spec_for_inventory(
        _HELLWAY_WEST_BOOST, session.state, max_dboosts=max_dboosts, min_exit_hp=min_exit_hp,
    )
    return play_door_leg(session, (spec,), ROOM_RED_TOWER, label=label, keep=2, settle_frames=280)


def play_hellway_east_search(session: ControllerSession) -> SuperMetroidState:
    """Zero-d-boost Hellway east crossing (legacy alias)."""
    label = "hellway_east_search"
    require_room(session, ROOM_HELLWAY, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)
    play_beam(session, _HELLWAY_EAST_SAFE, label=label)
    return wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=280, label=label)


def play_hellway_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Continuous-spine Hellway east hop (no search; used by assisted Phantoon spine)."""
    require_room(session, ROOM_HELLWAY, "hellway_to_caterpillar")
    for frame in range(_TRAVERSE_BUDGET):
        state = session.state
        if int(state.room_id) != ROOM_HELLWAY:
            break
        x = int(state.samus_x)
        if x > 20000:
            hold(session, 1, "RIGHT", reason="hellway_to_caterpillar_door_remap")
            continue
        if _in_right_door_band(x):
            hold(session, 80, reason="hellway_to_caterpillar_door_land")
            return play_run_shoot_exit(
                session, from_room=ROOM_HELLWAY, to_room=ROOM_CATERPILLAR,
                direction="RIGHT", label="hellway_to_caterpillar",
                run_frames=0, shoot_frames=24, spin_frames=16, hold_frames=240, settle_frames=200,
            )
        buttons = ["RIGHT", "B", "X"]
        if frame % _JUMP_PERIOD < _JUMP_HOLD:
            buttons.append("A")
        hold(session, 1, *buttons, reason="hellway_to_caterpillar_traverse")
    raise TimeoutError(f"hellway_to_caterpillar: traverse timeout: {session.state}")


play_hellway_east_boost = play_hellway_east
play_hellway_west_boost = play_hellway_west
play_hellway_to_red_tower_search = play_hellway_west

__all__ = [
    "ROOM_CATERPILLAR",
    "ROOM_HELLWAY",
    "ROOM_RED_TOWER",
    "_in_right_door_band",
    "hellway_spike_damage",
    "play_hellway",
    "play_hellway_east",
    "play_hellway_east_boost",
    "play_hellway_east_search",
    "play_hellway_to_caterpillar",
    "play_hellway_to_red_tower_search",
    "play_hellway_west",
    "play_hellway_west_boost",
]
