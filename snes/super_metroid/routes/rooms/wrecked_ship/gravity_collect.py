"""Post-Phantoon Attic→Gravity traversal + Gravity Suit collect.

Attic has two live clears. ``play_attic_to_west_ocean`` follows the human
Gravity take: one Power Bomb at the right entry, then an aimed-beam sweep.
``play_attic_beam_harvest`` keeps the Power Bomb: rapid uncharged
Spazer+Wave+Ice shots from live enemy positions, a jump for every energy
drop, and the Covern hazard boxes kept out of Samus's path. Later transit
hops use settled human bodies and stop on dest-room gs=8.
``play_gravity_collect`` stops when ``GRAVITY_MASK`` is set (320f tape,
collect+settle at 132f; the remaining 188f are morph idle).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from super_metroid.combat.enemies import Enemy, Intent, choose, list_enemies
from super_metroid.paths import GAME_DIR, SCRATCH_STATE_DIR
from super_metroid.plm import session_ram, snapshot_plms
from super_metroid.ram import FACING_RIGHT, GRAVITY_MASK, SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_morph,
    hold,
    is_morph,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.beam import BeamSpec, play_beam
from super_metroid.routes.rooms.room_ids import (
    ROOM_BOWLING,
    ROOM_GRAVITY,
    ROOM_HOMING_GEEMER,
    ROOM_PANCAKES,
    ROOM_WEST_OCEAN,
    ROOM_WS_ATTIC,
)
from super_metroid.routes.runtime import ControllerSession, Split
from super_metroid.routes.skills.charge_shot import session_beam_charge
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

S23_HOPS = GAME_DIR / "tasks" / "full_start_v1_segments" / "s23" / "hops"
ATTIC_HOP_BODY = S23_HOPS / "hop_03_Attic.json"
ATTIC_GUIDE_BODY = (
    GAME_DIR
    / "tasks"
    / "gravity_path_v2"
    / "gravity_path_v2_take01_hops"
    / "hop_03_Attic.json"
)
WEST_OCEAN_HOP_BODY = S23_HOPS / "hop_04_West_Ocean.json"
WEST_OCEAN_GUIDE_BODY = (
    GAME_DIR
    / "tasks"
    / "gravity_path_v2"
    / "gravity_path_v2_take01_hops"
    / "hop_04_West_Ocean.json"
)
PANCAKES_HOP_BODY = S23_HOPS / "hop_05_Pancakes_and_Wavers_Room.json"
HOMING_GEEMER_HOP_BODY = S23_HOPS / "hop_06_Homing_Geemer_Room.json"
BOWLING_HOP_BODY = S23_HOPS / "hop_07_Bowling_Alley.json"
BOWLING_GUIDE_BODY = (
    GAME_DIR
    / "tasks"
    / "gravity_path_v2"
    / "gravity_path_v2_take01_hops"
    / "hop_07_Bowling_Alley.json"
)
GRAVITY_HOP_BODY = S23_HOPS / "hop_08_Gravity_Suit_Room.json"
BOWLING_DROP_JSON = SCRATCH_STATE_DIR / "bowling_drop_trigger.json"
TAPE_BODY_FRAMES = 320
COLLECT_FRAMES = 132
CANDIDATE_ID = "controller:gravity_collect"
PARENT_TAPE_ID = "tape:s23_gravity"
_SETTLE = 120

# Live IDs from gravity_path_v2 take01. Coverns (0xEA3F) and the linked
# off-map Kihunter remnant do not count toward the gray-door lock.
ATTIC_KIHUNTER_ID = 0xEB3F
ATTIC_KIHUNTER_WINGS_ID = 0xEB7F
ATTIC_ATOMIC_ID = 0xE9FF
ATTIC_REQUIRED_ENEMY_IDS = frozenset(
    {ATTIC_KIHUNTER_ID, ATTIC_KIHUNTER_WINGS_ID, ATTIC_ATOMIC_ID}
)
ATTIC_INTENT = Intent(engage=ATTIC_REQUIRED_ENEMY_IDS)
ATTIC_COMBAT_BUDGET = 4_200
ATTIC_POWER_BOMB_FUSE = 130
ATTIC_WEST_OCEAN_SETTLE = 420
WEST_OCEAN_ENTRY_RUN_FRAMES = 8
WEST_OCEAN_PANCAKES_SETTLE = 240
# s23 pancakes body crosses the right door and stops in dest gs=11.
# Human Homing Geemer settle is 122f; the 120f generic idle is RED.
PANCAKES_HOMING_GEEMER_SETTLE = 240
# s23 homing-geemer body ends in dest gs=11. Human Bowling settle is 186f;
# the 180f idle is RED at (39,395).
HOMING_GEEMER_BOWLING_SETTLE = 240
# v2 bowling dwell is 2,852f and ends in dest gs=11. Live dest settle is
# 120f at Gravity (216,130) p26. Chozo ride drops morph through the
# mid→bottom screen at y=512; the ride bot is live 0xF0FF beside Samus.
BOWLING_GRAVITY_SETTLE = 240
BOWLING_FLOOR_Y = 512
BOWLING_RIDE_BOT_ID = 0xF0FF
LAST_BOWLING_DROP: dict[str, object] | None = None

__all__ = [
    "ATTIC_HAZARDS",
    "ATTIC_HOP_BODY",
    "ATTIC_GUIDE_BODY",
    "AtticBeamParams",
    "attic_beam_action",
    "attic_drops",
    "attic_kill_targets",
    "play_attic_beam_harvest",
    "BOWLING_DROP_JSON",
    "BOWLING_FLOOR_Y",
    "BOWLING_GRAVITY_SETTLE",
    "BOWLING_GUIDE_BODY",
    "BOWLING_HOP_BODY",
    "BOWLING_RIDE_BOT_ID",
    "CANDIDATE_ID",
    "COLLECT_FRAMES",
    "GRAVITY_HOP_BODY",
    "HOMING_GEEMER_HOP_BODY",
    "LAST_BOWLING_DROP",
    "PANCAKES_HOP_BODY",
    "PARENT_TAPE_ID",
    "TAPE_BODY_FRAMES",
    "WEST_OCEAN_HOP_BODY",
    "WEST_OCEAN_GUIDE_BODY",
    "WEST_OCEAN_ENTRY_RUN_FRAMES",
    "WEST_OCEAN_PANCAKES_SETTLE",
    "PANCAKES_HOMING_GEEMER_SETTLE",
    "HOMING_GEEMER_BOWLING_SETTLE",
    "attic_required_enemies",
    "is_bowling_floor_drop",
    "load_gravity_body",
    "load_s23_body",
    "play_attic_to_west_ocean",
    "play_bowling_to_gravity",
    "play_gravity_collect",
    "play_homing_geemer_to_bowling",
    "play_pancakes_to_homing_geemer",
    "play_west_ocean_to_pancakes",
    "require_gravity_collected",
    "snapshot_bowling_drop",
]


def attic_required_enemies(enemies: Sequence[Enemy]) -> tuple[Enemy, ...]:
    """Door-counted live Attic enemies, excluding Coverns and dead links."""
    return tuple(
        enemy
        for enemy in enemies
        if int(enemy.enemy_id) in ATTIC_REQUIRED_ENEMY_IDS
        and 24 < int(enemy.x) < 1_700
        and 32 < int(enemy.y) < 260
    )


def _has_gravity(state: SuperMetroidState) -> bool:
    return bool(state.collected_items & GRAVITY_MASK)


def _arrived(state: SuperMetroidState, dest_room: int) -> bool:
    return (
        int(state.room_id) == int(dest_room)
        and int(state.game_state) == 8
        and int(state.door_transition) == 0
    )


def is_bowling_floor_drop(state: SuperMetroidState, prev_y: int) -> bool:
    """Morph crossing the mid→bottom screen while the Chozo ride lowers."""
    if int(state.room_id) != ROOM_BOWLING:
        return False
    if not is_morph(int(state.pose)):
        return False
    y = int(state.samus_y)
    return int(prev_y) < BOWLING_FLOOR_Y <= y


def snapshot_bowling_drop(
    session: ControllerSession, prev_y: int
) -> dict[str, object]:
    """Pose / kinematics + live enemies and PLMs at the floor-drop frame."""
    state = session.state
    ram = session_ram(session)
    enemies = tuple(
        {
            "slot": int(enemy.slot),
            "id": int(enemy.enemy_id),
            "id_hex": f"0x{int(enemy.enemy_id):04X}",
            "xy": [int(enemy.x), int(enemy.y)],
            "hp": int(enemy.hp),
        }
        for enemy in (list_enemies(session) if ram is not None else ())
    )
    plms = tuple(
        {
            **row,
            "id_hex": f"0x{int(row['id']):04X}",
            "inst_hex": f"0x{int(row['inst']):04X}",
        }
        for row in (snapshot_plms(ram) if ram is not None else ())
    )
    ride_bot = next(
        (row for row in enemies if int(row["id"]) == BOWLING_RIDE_BOT_ID),
        None,
    )
    return {
        "frame": int(session.frame),
        "room": f"0x{int(state.room_id):04X}",
        "xy": [int(state.samus_x), int(state.samus_y)],
        "prev_y": int(prev_y),
        "pose": int(state.pose),
        "gs": int(getattr(state, "game_state", 8)),
        "dt": int(getattr(state, "door_transition", 0)),
        "movement_type": int(getattr(state, "movement_type", 0)),
        "velocity_y": int(getattr(state, "velocity_y", 0)),
        "vertical_direction": int(getattr(state, "vertical_direction", 0)),
        "ride_bot_id": f"0x{BOWLING_RIDE_BOT_ID:04X}",
        "ride_bot": ride_bot,
        "enemies": enemies,
        "plms": plms,
    }


def _write_bowling_drop(row: dict[str, object]) -> None:
    BOWLING_DROP_JSON.parent.mkdir(parents=True, exist_ok=True)
    BOWLING_DROP_JSON.write_text(
        json.dumps(row, indent=2) + "\n", encoding="utf-8"
    )


def _settled_west_ocean_entry(state: SuperMetroidState) -> bool:
    """Human-tape entry seat: grounded after the long left-door transition."""
    return (
        _arrived(state, ROOM_WEST_OCEAN)
        and int(state.pose) in (1, 2, 9, 10)
        and abs(int(state.velocity_y)) <= 1
        and 120 <= int(state.samus_y) <= 160
    )


def load_s23_body(path: Path | str) -> tuple[tuple[int, ...], ...]:
    """SNES-12 frames from a materialized s23 hop body."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"s23 hop body missing: {source}")
    data = json.loads(source.read_text(encoding="utf-8"))
    raw = data.get("frames") or data.get("raw_buttons")
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"no frames in {source}")
    out: list[tuple[int, ...]] = []
    for index, row in enumerate(raw):
        if not isinstance(row, (list, tuple)) or len(row) != 12:
            raise ValueError(f"invalid SNES-12 frame {index} in {source}")
        out.append(tuple(int(v) for v in row))
    return tuple(out)


def load_gravity_body(path: Path | str | None = None) -> tuple[tuple[int, ...], ...]:
    """SNES-12 frames from the s23 Gravity hop body."""
    return load_s23_body(GRAVITY_HOP_BODY if path is None else path)


def _play_s23_to_room(
    session: ControllerSession,
    *,
    label: str,
    start_room: int,
    dest_room: int,
    body: Sequence[Sequence[int]],
    settle: int = _SETTLE,
) -> SuperMetroidState:
    require_room(session, start_room, label)
    if _arrived(session.state, dest_room):
        return session.state
    for row in body:
        if _arrived(session.state, dest_room):
            return session.state
        session.step(np.array(row, dtype=np.int8), f"{label}_tape")
    for _ in range(settle):
        if _arrived(session.state, dest_room):
            return session.state
        hold(session, 1, reason=f"{label}_settle")
    state = session.state
    if not _arrived(state, dest_room):
        raise TimeoutError(
            f"{label}: expected 0x{dest_room:04X} gs=8, "
            f"got 0x{int(state.room_id):04X} gs={int(state.game_state)} "
            f"dt={int(state.door_transition)} {state}"
        )
    return state


def play_attic_to_west_ocean(session: ControllerSession) -> SuperMetroidState:
    """Power Bomb, kill every gray-door enemy, then leave left to West Ocean.

    Choreography follows ``ATTIC_GUIDE_BODY`` but enemy choice is live-RAM
    reactive so natural Main Shaft entry does not inherit the tape's RNG.
    """
    label = "attic_to_west_ocean"
    require_room(session, ROOM_WS_ATTIC, label)

    hold(session, 12, reason=f"{label}_settle")
    select_weapon(session, 3)
    ensure_morph(session)
    hold(session, 8, "X", reason=f"{label}_power_bomb")
    hold(session, ATTIC_POWER_BOMB_FUSE, reason=f"{label}_power_bomb_fuse")
    unmorph(session)

    for _ in range(ATTIC_COMBAT_BUDGET):
        state = session.state
        if _settled_west_ocean_entry(state):
            return state
        if int(state.room_id) == ROOM_WEST_OCEAN:
            for _ in range(ATTIC_WEST_OCEAN_SETTLE):
                if _settled_west_ocean_entry(session.state):
                    return session.state
                hold(session, 1, reason=f"{label}_door_settle")
            state = session.state
            raise TimeoutError(
                f"{label}: West Ocean entry did not ground after the door: {state}"
            )
        if int(state.room_id) != ROOM_WS_ATTIC:
            raise RuntimeError(
                f"{label}: unexpected room 0x{int(state.room_id):04X}: {state}"
            )

        enemies = attic_required_enemies(list_enemies(session))
        if is_knockback(state):
            target = min(
                enemies,
                key=lambda enemy: abs(int(enemy.x) - int(state.samus_x)),
                default=None,
            )
            direction = (
                "LEFT"
                if target is None or int(target.x) < int(state.samus_x)
                else "RIGHT"
            )
            escape_knockback_spin(
                session,
                prefer_dir=direction,
                run_frames=4,
                spin_frames=16,
                label=label,
            )
            continue

        if not enemies:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_exit")
            continue

        choice = choose(
            int(state.samus_x),
            int(state.samus_y),
            int(state.facing),
            enemies,
            ATTIC_INTENT,
            movement_type=int(state.movement_type),
            charge=session_beam_charge(session),
            velocity_y=int(state.velocity_y),
            fire_range_px=96,
        )
        buttons = choice.buttons if choice.buttons is not None else ("LEFT", "B")
        if buttons:
            hold(session, 1, *buttons, reason=f"{label}_engage")
        else:
            hold(session, 1, reason=f"{label}_engage_wait")

    state = session.state
    raise TimeoutError(
        f"{label}: kill-all/left-door budget exhausted in "
        f"0x{int(state.room_id):04X} ({state.samus_x},{state.samus_y}) "
        f"kills={state.enemies_killed}/{state.num_enemies}"
    )


# --- Attic beam clear + drop harvest (keeps the Power Bomb) -----------------
#
# Attic is 112x16 blocks: floor stand y=203, left door ledge x<64 (stand
# y=139), floor pillars at the x spans below. Each Covern spot is a fixed
# 32x16 contact box (two type-2 tiles) that beams cannot damage; Samus must
# not stand in or arc through them. Drops are enemy projectiles 0xF345 (or
# 0xF337) and live ~400f after a 30-40f explosion list.
ATTIC_FLOOR_Y = 203
ATTIC_LEDGE_X = 64
ATTIC_PILLARS = ((288, 320), (640, 672), (1472, 1504))
ATTIC_HAZARDS = (
    (224, 88), (304, 184), (656, 184), (752, 104), (880, 216),
    (1072, 136), (1232, 136), (1488, 184), (1584, 120),
)
ATTIC_KILL_IDS = frozenset({ATTIC_KIHUNTER_ID, ATTIC_ATOMIC_ID})
DROP_PROJ_IDS = (0xF337, 0xF345)
DROP_SPENT_ILIST = 0xECA7
_GROUNDED_MOVEMENT = frozenset({0x00, 0x01, 0x05, 0x0E, 0x0F})
# Standing beam spawns 5px above samus_y (7px in a jump).
_GUN_ROW_FLOOR = 176


@dataclass(frozen=True)
class AtticBeamParams:
    """Live-tuned seats and tolerances (searched over 16 entry delays)."""

    seat_dx_low: int = 60
    straight_tol: int = 19
    diag_tol: int = 30
    up_tol: int = 12
    pickup_range: int = 157
    danger_dx: int = 28
    gun_dy: int = 5
    right_first_x: int = 1201
    jump_hold: int = 9
    drop_hold: int = 29
    pillar_dist: int = 20
    pillar_run: int = 98
    haz_rx: int = 20
    air_margin: int = 26
    air_gap: int = 40
    rise_margin: int = 24
    keep_away: int = 108
    seat_clear: int = 27
    up_seat_dy: int = 40
    drop_enemy_gap: int = 13
    min_seat_x: int = 72
    max_seat_x: int = 1690
    exit_ledge_x: int = 100
    budget: int = 4_000


@dataclass
class _AtticBeamMemory:
    t: int = 0
    prev_x: int | None = None
    prev_y: int | None = None
    last_a: bool = False
    blocked: int = 0
    jump_hold: int = 0
    long_jump: bool = False


def attic_drops(session: ControllerSession) -> tuple[tuple[int, int], ...]:
    """Live energy/ammo drop projectiles ``(x, y)`` (bank $86 table)."""
    ram = session_ram(session)
    if ram is None:
        return ()

    def u16(addr: int) -> int:
        return int(ram[addr]) | (int(ram[addr + 1]) << 8)

    out: list[tuple[int, int]] = []
    for slot in range(18):
        if u16(0x1997 + 2 * slot) not in DROP_PROJ_IDS:
            continue
        if u16(0x1B47 + 2 * slot) == DROP_SPENT_ILIST:
            continue
        x, y = u16(0x1A4B + 2 * slot), u16(0x1A93 + 2 * slot)
        if x or y:
            out.append((x, y))
    return tuple(out)


def attic_kill_targets(enemies: Sequence[Enemy]) -> tuple[Enemy, ...]:
    """Kihunters and Atomics still alive inside the room (wings die with them)."""
    return tuple(
        e for e in enemies
        if int(e.enemy_id) in ATTIC_KILL_IDS and int(e.hp) > 0
        and 8 < int(e.x) < 1_780 and 16 < int(e.y) < 250
    )


def _attic_aim(
    state: SuperMetroidState, enemy: Enemy, face: str, p: AtticBeamParams
) -> tuple[str, ...] | None:
    """Aim buttons whose shot crosses ``enemy`` when facing ``face``."""
    sx, gy = int(state.samus_x), int(state.samus_y) - p.gun_dy
    dx, dy = int(enemy.x) - sx, int(enemy.y) - gy
    under = dy < -20 and abs(dx) <= p.up_tol + int(enemy.x_radius)
    if (dx >= 0) != (face == "RIGHT") and abs(dx) > 8:
        return ("UP",) if under else None
    r = int(enemy.y_radius) // 2
    if abs(dy) <= p.straight_tol + r:
        return ()
    if dy < 0 and abs(abs(dx) + dy) <= p.diag_tol + r:
        return ("R",)
    if dy > 0 and abs(abs(dx) - dy) <= p.diag_tol:
        return ("L",)
    return ("UP",) if under else None


def _attic_target(state: SuperMetroidState, enemies: Sequence[Enemy], p: AtticBeamParams) -> Enemy:
    """Floor threats first, then the east group, then sweep west."""
    sx = int(state.samus_x)
    close = [e for e in enemies if abs(int(e.x) - sx) < 110 and int(e.y) > 150]
    if close:
        return min(close, key=lambda e: abs(int(e.x) - sx))
    east = [e for e in enemies if int(e.x) >= p.right_first_x]
    if east:
        return min(east, key=lambda e: abs(int(e.x) - sx))
    return max(enemies, key=lambda e: int(e.x))


def _floor_hazard_clear(x: int, clear: int) -> bool:
    return all(not (hy >= _GUN_ROW_FLOOR and abs(x - hx) < clear) for hx, hy in ATTIC_HAZARDS)


def _attic_seat(state: SuperMetroidState, enemy: Enemy, p: AtticBeamParams) -> int:
    """Nearest floor x with a straight, diagonal, or UP line to ``enemy``."""
    sx = int(state.samus_x)
    tx, ty = int(enemy.x), int(enemy.y)
    dy = ty - (ATTIC_FLOOR_Y - p.gun_dy)
    if dy >= -p.straight_tol:
        cands = [tx - p.seat_dx_low, tx + p.seat_dx_low]
    else:
        cands = [tx + dy, tx - dy]
        if dy < -p.up_seat_dy:
            cands.append(tx)
    good = [
        x for x in cands
        if p.min_seat_x <= x <= p.max_seat_x and _floor_hazard_clear(x, p.seat_clear)
    ] or cands
    return min(good, key=lambda x: abs(x - sx))


def _pillar_ahead(sx: int, move: str, dist: int) -> bool:
    for left, right in ATTIC_PILLARS:
        gap = left - (sx + 8) if move == "RIGHT" else (sx - 8) - right
        if -10 <= gap <= dist:
            return True
    return False


def _hazard_block(sx: int, sy: int, move: str, rx: int) -> tuple[int, int] | None:
    """Hazard box that one more step toward ``move`` would enter."""
    nx = sx + (3 if move == "RIGHT" else -3)
    for hx, hy in ATTIC_HAZARDS:
        if abs(nx - hx) < rx and abs(sy - hy) < 31 and abs(nx - hx) <= abs(sx - hx):
            return hx, hy
    return None


def _attic_exit_action(
    sx: int, grounded: bool, mem: _AtticBeamMemory, fire: tuple[str, ...], p: AtticBeamParams
) -> tuple[str, ...]:
    """Run west, jump onto the door ledge, shoot the unlocked door, keep B."""
    if sx < ATTIC_LEDGE_X:
        return ("LEFT", "B", *fire)
    if grounded:
        if sx > p.exit_ledge_x:
            return ("LEFT", "B", *fire)
        return ("LEFT",) if mem.last_a else ("LEFT", "A")
    return ("LEFT", "A", *fire)


def attic_beam_action(
    state: SuperMetroidState,
    enemies: Sequence[Enemy],
    drops: Sequence[tuple[int, int]],
    mem: _AtticBeamMemory,
    p: AtticBeamParams,
) -> tuple[tuple[str, ...], str]:
    """One frame of the Attic clear from live pose, enemies, and drops."""
    sx, sy = int(state.samus_x), int(state.samus_y)
    grounded = (int(state.movement_type) & 0xFF) in _GROUNDED_MOVEMENT
    rising = not grounded and mem.prev_y is not None and sy < mem.prev_y
    fire: tuple[str, ...] = ("X",) if mem.t % 2 == 0 else ()
    face_now = "RIGHT" if int(state.facing) == FACING_RIGHT else "LEFT"

    drop = None
    for x, y in drops:
        if any(abs(x - hx) < 20 and abs(y - hy) < 22 for hx, hy in ATTIC_HAZARDS):
            continue
        d = abs(x - sx) + max(0, sy - y - 60)
        if d < p.pickup_range and (drop is None or d < drop[0]):
            drop = (d, x, y)
    target = _attic_target(state, enemies, p) if enemies else None
    jump = False
    if drop is not None:
        _, dx_, dy_ = drop
        goal_x, why = dx_, "drop"
        crowded = any(
            abs(int(e.x) - dx_) < p.drop_enemy_gap and abs(int(e.y) - dy_) < p.drop_enemy_gap
            for e in enemies
        )
        if dy_ < sy - 28 and abs(dx_ - sx) < 22 and not crowded:
            jump, mem.long_jump = True, True
        if dy_ < sy - 12 and rising:
            jump = True
    elif target is not None:
        goal_x, why = _attic_seat(state, target, p), f"seat{target.slot}"
    else:
        return _attic_exit_action(sx, grounded, mem, fire, p), "exit"

    for hx, hy in ATTIC_HAZARDS:
        if hy >= _GUN_ROW_FLOOR and abs(goal_x - hx) < p.seat_clear:
            if why != "drop":
                goal_x = hx + p.seat_clear if sx > hx else hx - p.seat_clear
            elif abs(sx - hx) >= p.seat_clear:
                # Cross over the box; the arc passes the drop.
                goal_x = hx - p.seat_clear - 6 if sx > hx else hx + p.seat_clear + 6
    move = "RIGHT" if goal_x > sx + 3 else ("LEFT" if goal_x < sx - 3 else None)

    danger = any(
        abs(int(e.x) - sx) < p.danger_dx and abs(int(e.y) - sy) < 36 for e in enemies
    )
    brake = None
    if move and (hit := _hazard_block(sx, sy, move, p.haz_rx)) is not None:
        if grounded and hit[1] >= _GUN_ROW_FLOOR:
            jump, mem.long_jump = True, True
        if not grounded:
            brake = "LEFT" if move == "RIGHT" else "RIGHT"
        move = None
    if (
        target is not None and move and p.keep_away
        and int(target.enemy_id) == ATTIC_KIHUNTER_ID and int(target.y) < 185
        and why != "drop"
    ):
        dxk = int(target.x) - sx
        if abs(dxk) < p.keep_away and move == ("RIGHT" if dxk > 0 else "LEFT"):
            move = None
    if danger and grounded:
        jump = True
    if move and grounded and sy >= ATTIC_FLOOR_Y - 2 and _pillar_ahead(sx, move, p.pillar_dist):
        jump, mem.long_jump = True, True
    if move and rising and any(a - 30 <= sx <= b + 30 for a, b in ATTIC_PILLARS):
        jump = True

    out: list[str] = []
    if target is not None and move is None:
        face = "RIGHT" if int(target.x) > sx else "LEFT"
    else:
        face = move or face_now
    if move:
        out.append(move)
        if _pillar_ahead(sx, move, p.pillar_run):
            out.append("B")
    elif brake is not None and mem.t % 2 == 0:
        out.append(brake)
    elif face != face_now:
        out.append(face)

    aim = None
    for enemy in ([target] if target is not None else []) + sorted(
        enemies, key=lambda e: abs(int(e.x) - sx)
    ):
        aim = _attic_aim(state, enemy, face, p)
        if aim is not None:
            break
    if aim is None and target is not None:
        aim = ("R",) if int(target.y) - (sy - p.gun_dy) < -40 else ()

    mem.blocked = mem.blocked + 1 if (move and grounded and mem.prev_x == sx) else 0
    if mem.blocked >= 3:
        jump = True
    for hx, hy in ATTIC_HAZARDS:
        if hy < _GUN_ROW_FLOOR and abs(hx - sx) <= p.air_margin and hy < sy:
            if (sy - 22) - (hy + 8) < p.air_gap:
                jump, mem.jump_hold = False, 0
        if rising and abs(sx - hx) < 18 and 0 < sy - hy < 31 + p.rise_margin:
            jump, mem.jump_hold = False, 0
    if jump and grounded and not mem.last_a:
        out.append("A")
        mem.jump_hold = p.drop_hold if mem.long_jump else p.jump_hold
        mem.long_jump = False
    elif mem.jump_hold > 0 and not grounded:
        out.append("A")
        mem.jump_hold -= 1
    elif jump and rising:
        out.append("A")
    else:
        mem.jump_hold = 0
    out.extend(aim or ())
    out.extend(fire)
    return tuple(dict.fromkeys(out)), why


def play_attic_beam_harvest(
    session: ControllerSession, params: AtticBeamParams | None = None
) -> SuperMetroidState:
    """Beam-only Attic clear, drop harvest, and running exit to West Ocean.

    Restore-free: every frame comes from live pose, enemies, and drops. The
    Power Bomb stays in stock. After the gray door opens Samus runs west
    with ``B`` held through the door and returns on West Ocean gs=8.
    """
    p = params or AtticBeamParams()
    label = "attic_beam_harvest"
    require_room(session, ROOM_WS_ATTIC, label)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    mem = _AtticBeamMemory()
    for _ in range(p.budget):
        state = session.state
        if int(state.room_id) == ROOM_WEST_OCEAN:
            break
        if int(state.room_id) != ROOM_WS_ATTIC:
            raise RuntimeError(f"{label}: unexpected room 0x{int(state.room_id):04X}: {state}")
        enemies = attic_kill_targets(list_enemies(session))
        buttons, why = attic_beam_action(state, enemies, attic_drops(session), mem, p)
        mem.t += 1
        mem.last_a = "A" in buttons
        mem.prev_x, mem.prev_y = int(state.samus_x), int(state.samus_y)
        hold(session, 1, *buttons, reason=f"{label}_{why}")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: budget exhausted at ({state.samus_x},{state.samus_y}) "
            f"kills={state.enemies_killed}/{state.num_enemies}: {state}"
        )
    for _ in range(ATTIC_WEST_OCEAN_SETTLE):
        if _arrived(session.state, ROOM_WEST_OCEAN):
            return session.state
        hold(session, 1, "LEFT", "B", reason=f"{label}_door")
    raise TimeoutError(f"{label}: West Ocean did not settle: {session.state}")


def play_west_ocean_to_pancakes(session: ControllerSession) -> SuperMetroidState:
    """Restore the human entry momentum, then follow the Gravity-v2 maze body.

    The human anchor starts at the same far-right door seat with run momentum,
    while the natural Attic leave is settled and grounded.  Eight ``B+LEFT``
    frames reproduce that handoff without changing the body's total duration.
    """
    label = "west_ocean_to_pancakes"
    require_room(session, ROOM_WEST_OCEAN, label)
    if _arrived(session.state, ROOM_PANCAKES):
        return session.state
    hold(
        session,
        WEST_OCEAN_ENTRY_RUN_FRAMES,
        "LEFT",
        "B",
        reason=f"{label}_entry_run",
    )
    body = load_s23_body(WEST_OCEAN_GUIDE_BODY)
    return _play_s23_to_room(
        session,
        label=label,
        start_room=ROOM_WEST_OCEAN,
        dest_room=ROOM_PANCAKES,
        body=body[WEST_OCEAN_ENTRY_RUN_FRAMES:],
        settle=WEST_OCEAN_PANCAKES_SETTLE,
    )


def play_pancakes_to_homing_geemer(session: ControllerSession) -> SuperMetroidState:
    """s23 416f ends in dest gs=11; idle until Homing Geemer gs=8."""
    return _play_s23_to_room(
        session,
        label="pancakes_to_homing_geemer",
        start_room=ROOM_PANCAKES,
        dest_room=ROOM_HOMING_GEEMER,
        body=load_s23_body(PANCAKES_HOP_BODY),
        settle=PANCAKES_HOMING_GEEMER_SETTLE,
    )


def play_homing_geemer_to_bowling(session: ControllerSession) -> SuperMetroidState:
    """s23 98f ends in dest gs=11; idle until Bowling gs=8 at ~(39,395)."""
    return _play_s23_to_room(
        session,
        label="homing_geemer_to_bowling",
        start_room=ROOM_HOMING_GEEMER,
        dest_room=ROOM_BOWLING,
        body=load_s23_body(HOMING_GEEMER_HOP_BODY),
        settle=HOMING_GEEMER_BOWLING_SETTLE,
    )


def play_bowling_to_gravity(session: ControllerSession) -> SuperMetroidState:
    """v2 2852f ends in dest gs=11; snapshot morph crossing y=512."""
    global LAST_BOWLING_DROP
    LAST_BOWLING_DROP = None
    label = "bowling_to_gravity"
    require_room(session, ROOM_BOWLING, label)
    if _arrived(session.state, ROOM_GRAVITY):
        return session.state
    body = load_s23_body(BOWLING_GUIDE_BODY)
    prev_y = int(session.state.samus_y)
    for row in body:
        if _arrived(session.state, ROOM_GRAVITY):
            return session.state
        session.step(np.array(row, dtype=np.int8), f"{label}_tape")
        state = session.state
        if LAST_BOWLING_DROP is None and is_bowling_floor_drop(state, prev_y):
            LAST_BOWLING_DROP = snapshot_bowling_drop(session, prev_y)
            if session_ram(session) is not None:
                _write_bowling_drop(LAST_BOWLING_DROP)
        prev_y = int(state.samus_y)
    for _ in range(BOWLING_GRAVITY_SETTLE):
        if _arrived(session.state, ROOM_GRAVITY):
            return session.state
        hold(session, 1, reason=f"{label}_settle")
        state = session.state
        if LAST_BOWLING_DROP is None and is_bowling_floor_drop(state, prev_y):
            LAST_BOWLING_DROP = snapshot_bowling_drop(session, prev_y)
            if session_ram(session) is not None:
                _write_bowling_drop(LAST_BOWLING_DROP)
        prev_y = int(state.samus_y)
    state = session.state
    if not _arrived(state, ROOM_GRAVITY):
        raise TimeoutError(
            f"{label}: expected 0x{ROOM_GRAVITY:04X} gs=8, "
            f"got 0x{int(state.room_id):04X} gs={int(state.game_state)} "
            f"dt={int(state.door_transition)} {state}"
        )
    return state


def play_gravity_collect(
    session: ControllerSession,
    *,
    frames: Sequence[Sequence[int]] | None = None,
) -> SuperMetroidState:
    """Natural Gravity PLM collect. Leave as soon as the bit is set."""
    require_room(session, ROOM_GRAVITY, "gravity_collect")
    if _has_gravity(session.state):
        return session.state
    body = frames if frames is not None else load_gravity_body()
    for row in body:
        if _has_gravity(session.state):
            return session.state
        session.step(np.array(row, dtype=np.int8), "gravity_tape")
    if not _has_gravity(session.state):
        raise TimeoutError(
            f"gravity_collect: items still 0x{session.state.collected_items:04X} "
            f"after {len(body)} frames: {session.state}"
        )
    return session.state


_WO_S1_GUIDE = (
    (2008, 139), (1772, 101), (1678, 224), (1532, 443), (1282, 414),
    (1143, 443), (892, 459), (551, 522), (182, 570), (297, 587), (344, 587),
)
_WO_S1_CHORDS = ("L+B", "L+B+A", "L+A", "L", "R+B", "R+B+A", "R+A", "R", "A", "-")
_WO_S2_GUIDE = ((510, 651), (580, 651), (665, 683), (715, 645), (750, 651))
_WO_S2_CHORDS = ("R+B", "R+B+A", "R+A", "R", "L+B", "A", "R+X", "R+B+X", "X+l", "L", "-")


def play_west_ocean_to_pancakes_search(session: ControllerSession) -> SuperMetroidState:
    """Cross West Ocean to Pancakes (0x9461) via 2-stage beam search + col-21 bomb tunnel (r144)."""
    label = "west_ocean_to_pancakes_search"
    require_room(session, ROOM_WEST_OCEAN, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)
    play_beam(session, BeamSpec(
        room=ROOM_WEST_OCEAN, guide=_WO_S1_GUIDE, chords=_WO_S1_CHORDS,
        goal="region", goal_x=(320, 355), goal_y=(575, 610), goal_grounded=True,
        chunk=4, width=120, per_cell=16, tube=72.0, max_frames=650,
    ), label=f"{label}_s1")
    ensure_morph(session)
    for _ in range(3):
        if int(session.state.samus_y) >= 640:
            break
        for _ in range(24):
            x = int(session.state.samus_x)
            if 340 <= x <= 348:
                break
            hold(session, 1, "RIGHT" if x < 340 else "LEFT", reason=f"{label}_c21")
        hold(session, 2, "X", reason=f"{label}_bomb1")
        for _ in range(65):
            if int(session.state.samus_y) >= 640:
                break
            x = int(session.state.samus_x)
            hold(session, 1, *(("RIGHT",) if x < 342 else ("LEFT",) if x > 346 else ()), reason=f"{label}_drop1")
    for _ in range(90):
        if int(session.state.samus_x) >= 455:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll1")
    for _ in range(2):
        if int(session.state.samus_x) >= 510:
            break
        hold(session, 2, "X", reason=f"{label}_bomb2")
        for _ in range(85):
            if int(session.state.samus_x) >= 510:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_roll2")
    unmorph(session)
    play_beam(session, BeamSpec(
        room=ROOM_WEST_OCEAN, guide=_WO_S2_GUIDE, chords=_WO_S2_CHORDS,
        goal="region", goal_x=(725, 760), goal_y=(635, 665), goal_grounded=True,
        chunk=4, width=100, per_cell=16, tube=56.0, max_frames=350,
    ), label=f"{label}_s2")
    for frame in range(180):
        if int(session.state.room_id) == ROOM_PANCAKES:
            break
        phase = frame % 16
        if phase < 4:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shot")
        elif phase < 12:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_door_push")
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_door_spin")
    else:
        raise TimeoutError(f"{label}: Pancakes door missed: {session.state}")
    return wait_ordinary_room(session, ROOM_PANCAKES, settle_frames=280, label=label)


def require_gravity_collected(
    session: ControllerSession, splits: list[Split] | None = None, result: object = None
) -> None:
    del splits, result
    if not _has_gravity(session.state):
        raise RuntimeError(
            f"Gravity not collected: items=0x{session.state.collected_items:04X}"
        )
