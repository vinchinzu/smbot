"""Map Rando Hard climb, IBJ, Spring Ball, frozen-enemy, and crumble-return solvers.

Cohesive, read-only-RAM movement and notable solvers targeting MapRandomizer v123b
Hard difficulty techniques and notables:

1. Infinite Bomb Jump & Horizontal Bomb Jump (``canIBJ``, ``canLongIBJ``,
   ``canJumpIntoIBJ``, ``canPowerBombMidIBJ``, ``canBombHorizontally``),
   including Golden Torizo's Room (``0xB283``) HBJ ``n1<->n3``.
2. Mid-Air Spring Ball, Wall-Jump Instant Morph, Lateral Mid-Air Morph,
   Two-Tile Squeeze, Crouch Jump, and Down Grab (``canSpringBallJumpMidAir``,
   ``canTrickySpringBallJump``, ``canWallJumpInstantMorph``,
   ``canLateralMidAirMorph``, ``canTwoTileSqueeze``, ``canCrouchJump``,
   ``canDownGrab``).
3. Frozen-Enemy Platforming, Snail Climb, Mochtroid Ice Clip, and Kamer Climb
   (``canTrickyUseFrozenEnemies``, ``canMochtroidIceClimb``, ``canSnailClimb``):
   Crumble Shaft (``0xA8F8``), Aqueduct (``0xD5A7``), Botwoon Hallway
   (``0xD617``), and Double Chamber (``0xADAD``).
4. Hard Wall-Jump & Return-Through-Crumble-Blocks Notables
   (``canConsecutiveWallJump``, ``canPreciseWallJump``, ``canTrickyWallJump``,
   ``canSunkenTileWideWallClimb``): Parlor and Alcatraz (``0x92FD``),
   Green Hill Zone (``0x9E52``), Fish Tank (``0xD017``), Blue Brinstar E-Tank
   (``0x9F64``), Big Pink (``0x9D19``), and Hi-Jump E-Tank (``0xAA41``).
5. M9 / Gym climb walls: Screw Attack Room (``0xB6C1``), The Worst Room In The
   Game (``0xB4AD``), Climb Supers Room (``0x99F9``), Bubble Mountain
   (``0xACB3``), and Cathedral (``0xA788``).

ZERO RAM writes anywhere in this module: 100% Clean inputs, read-only WRAM
inspection, and save/restore lookahead rollouts only.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import math
import os
import time
from typing import Any

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.combat.enemies.scan import Enemy, enemies_from_ram
from super_metroid.maprando import reactive_nav, skills
from super_metroid.routes.skills import beam

# ---------------------------------------------------------------------------
# WRAM constants (read-only)
# ---------------------------------------------------------------------------

_ADDR_PROJ_X = 0x0B64
_ADDR_PROJ_Y = 0x0B78
_ADDR_PROJ_TYPE = 0x0C18
_ADDR_PROJ_TIMER = 0x0C7C
_ADDR_PROJ_COUNT = 0x0CCE
_ADDR_BOMB_COUNT = 0x0CD2
_BOMB_SLOTS = range(5, 10)
_PROJ_TYPE_MORPH_BOMB = 0x0500
_PROJ_TYPE_MORPH_BOMB_BLAST = 0x0501

_ADDR_PAUSE_INDEX = 0x0727
_ADDR_PAUSE_SCREEN_MODE = 0x0763
_ADDR_EQUIP_CATEGORY = 0x0755
_ADDR_CAMERA_Y = 0x0915
_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_NORMAL = 0xE695

_GS_PAUSE_FADEOUT = 12
_GS_PAUSE_ACTIVE = 15
_GS_UNPAUSE_FADEIN = 18

_WALL_LATCH_POSES: frozenset[int] = frozenset({0x83, 0x84})
_SOLID_CLIPS: frozenset[int] = frozenset({0x1, 0x8, 0xB, 0xC, 0xF})
_VERTICAL_WALL_CLIPS: frozenset[int] = frozenset({0x8, 0xB, 0xC, 0xE, 0xF})
_PASSABLE_CLIPS: frozenset[int] = frozenset({0x0, 0x9})

# Enemy species IDs (bank $A0)
ENEMY_SOVA = 0xDCBF
ENEMY_YARD_SNAIL = 0xDBBF
ENEMY_MOCHTROID = 0xD8FF
ENEMY_KAMER = 0xD5FF
ENEMY_FUNE = 0xE6FF
ENEMY_REO = 0xD27F
ENEMY_BOYON = 0xE4BF

# Room IDs
ROOM_LANDING_SITE = 0x91F8
ROOM_PARLOR = 0x92FD
ROOM_CLIMB_SUPERS = 0x99F9
ROOM_BIG_PINK = 0x9D19
ROOM_GREEN_HILL = 0x9E52
ROOM_BLUE_BRINSTAR_ETANK = 0x9F64
ROOM_CATHEDRAL = 0xA788
ROOM_CRUMBLE_SHAFT = 0xA8F8
ROOM_HIJUMP_ETANK = 0xAA41
ROOM_BUBBLE_MOUNTAIN = 0xACB3
ROOM_DOUBLE_CHAMBER = 0xADAD
ROOM_GOLDEN_TORIZO = 0xB283
ROOM_WORST_ROOM = 0xB4AD
ROOM_SCREW_ATTACK = 0xB6C1
ROOM_FISH_TANK = 0xD017
ROOM_AQUEDUCT = 0xD5A7
ROOM_BOTWOON_HALLWAY = 0xD617
ROOM_COLOSSEUM = 0xD72A
ROOM_HALFIE_CLIMB = 0xD913

# Equipment screen category (Misc/Suits/Boots column) for clean pause toggling.
_EQUIP_ITEM_CATEGORY: dict[int, int] = {
    ram.VARIA_MASK: 2,
    ram.GRAVITY_MASK: 2,
    ram.MORPH_BALL_MASK: 2,
    ram.BOMBS_MASK: 2,
    ram.SPRING_BALL_MASK: 2,
    ram.SCREW_ATTACK_MASK: 2,
    ram.HI_JUMP_MASK: 3,
    ram.SPACE_JUMP_MASK: 3,
    ram.SPEED_BOOSTER_MASK: 3,
}

# Strategy keywords recognized by the generalized dispatcher.
_IBJ_STRAT_KEYWORDS = ("ibj", "bomb jump", "double bomb", "powerbombmidibj", "jumpintoibj")
_HBJ_STRAT_KEYWORDS = ("horizontal bomb", "bombhorizontally", "bomb boost")
_SPRING_BALL_KEYWORDS = ("spring ball", "springball")
_FROZEN_ENEMY_KEYWORDS = ("frozen", "freeze", "ice climb", "mochtroid", "snail", "sova")
_WALLJUMP_KEYWORDS = (
    "wall jump",
    "walljump",
    "alcatraz",
    "kamer",
    "instant morph",
    "sunken",
    "two tile squeeze",
    "crouch jump",
    "down grab",
)
_CRUMBLE_RETURN_KEYWORDS = ("return through crumble", "crumble block", "crumble jump")

HARD_CLIMB_ROOMS: frozenset[int] = frozenset(
    {
        ROOM_LANDING_SITE,
        ROOM_GOLDEN_TORIZO,
        ROOM_CRUMBLE_SHAFT,
        ROOM_AQUEDUCT,
        ROOM_BOTWOON_HALLWAY,
        ROOM_COLOSSEUM,
        ROOM_DOUBLE_CHAMBER,
        ROOM_PARLOR,
        ROOM_GREEN_HILL,
        ROOM_FISH_TANK,
        ROOM_BLUE_BRINSTAR_ETANK,
        ROOM_BIG_PINK,
        ROOM_HIJUMP_ETANK,
        ROOM_SCREW_ATTACK,
        ROOM_WORST_ROOM,
        ROOM_CLIMB_SUPERS,
        ROOM_BUBBLE_MOUNTAIN,
        ROOM_CATHEDRAL,
        ROOM_HALFIE_CLIMB,
    }
)


# ---------------------------------------------------------------------------
# Read-only WRAM & session helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BombSlot:
    """One active morph bomb projectile read from low WRAM (slots 5..9)."""

    slot: int
    proj_type: int
    fuse: int
    x: int
    y: int

    @property
    def armed(self) -> bool:
        return self.proj_type == _PROJ_TYPE_MORPH_BOMB

    @property
    def exploding(self) -> bool:
        return self.proj_type == _PROJ_TYPE_MORPH_BOMB_BLAST


def bomb_slots_from_ram(ram_buf: Any) -> tuple[BombSlot, ...]:
    """Read live morph bomb slots (5..9) from a low-WRAM buffer."""
    if ram_buf is None:
        return ()
    out: list[BombSlot] = []
    for i in _BOMB_SLOTS:
        ptype = ram.ram_u16(ram_buf, _ADDR_PROJ_TYPE + 2 * i)
        if ptype not in (_PROJ_TYPE_MORPH_BOMB, _PROJ_TYPE_MORPH_BOMB_BLAST):
            continue
        out.append(
            BombSlot(
                slot=i,
                proj_type=ptype,
                fuse=ram.ram_u16(ram_buf, _ADDR_PROJ_TIMER + 2 * i),
                x=ram.ram_u16(ram_buf, _ADDR_PROJ_X + 2 * i),
                y=ram.ram_u16(ram_buf, _ADDR_PROJ_Y + 2 * i),
            )
        )
    return tuple(out)


def projectile_count_from_ram(ram_buf: Any) -> int:
    """Return active Samus beam/missile projectile count (``$0CCE``)."""
    if ram_buf is None:
        return 0
    return int(ram.ram_u16(ram_buf, _ADDR_PROJ_COUNT))


def item_bits_snapshot(env: Any) -> bytes:
    """Read the 32-byte collected-item bitfield at ``$7E:D870``."""
    if env is None:
        return b""
    try:
        w = ram.read_bank7e_wram(env)
        return bytes(w[ram.ADDR_ITEM_BITS : ram.ADDR_ITEM_BITS + 32])
    except Exception:
        return b""


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _get_ram(session: Any) -> Any:
    env = getattr(session, "env", None)
    return env.get_ram() if (env is not None and hasattr(env, "get_ram")) else None


def _get_clipdata(session: Any) -> ram.RoomClipdata | None:
    env = getattr(session, "env", None)
    if env is None:
        return None
    try:
        return ram.read_room_clipdata(env)
    except Exception:
        return None


def _step(session: Any, *names: str, reason: str = "hard_climb") -> ram.SuperMetroidState:
    return session.step(buttons(*names) if names else idle_action(), reason)


def _snapshot(session: Any) -> tuple[bytes, int]:
    return session.env.em.get_state(), int(getattr(session, "frame", 0))


def _restore(session: Any, snap: bytes, frame: int) -> None:
    session.env.em.set_state(snap)
    session.frame = frame
    rec = getattr(session, "frames", None)
    if isinstance(rec, list) and len(rec) > frame:
        del rec[frame:]
    if hasattr(session, "sync_state"):
        session.sync_state()
    else:
        session.state = ram.parse_env_state(session.env, frame=frame)


def _alive(session: Any, start_room: int | None = None, *, allow_door_exit: bool = False) -> bool:
    st = session.state
    if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
        return False
    if start_room is not None and not allow_door_exit:
        if int(st.room_id) != start_room:
            return False
    return True


def _left_room(session: Any, start_room: int) -> bool:
    st = session.state
    return int(st.room_id) != start_room or int(st.door_transition) != 0


def _has_wall_side(cd: ram.RoomClipdata | None, x: int, y: int, side: str) -> bool:
    if cd is None:
        return False
    bx = (int(x) + 11) // 16 if side == "RIGHT" else (int(x) - 11) // 16
    by = int(y) // 16
    if 0 <= bx < cd.width and 0 <= by < cd.height:
        return int(cd.clip[by, bx]) in _SOLID_CLIPS
    return False


def _has_vertical_wall_side(cd: ram.RoomClipdata | None, x: int, y: int, side: str) -> bool:
    """True if a flat vertical wall-jumpable surface (solid or grapple, NOT slope 0x1) touches Samus."""
    if cd is None:
        return False
    bx = (int(x) + 11) // 16 if side == "RIGHT" else (int(x) - 11) // 16
    if not (0 <= bx < cd.width):
        return False
    for dy in (-8, 0, 8):
        by = (int(y) + dy) // 16
        if 0 <= by < cd.height and int(cd.clip[by, bx]) in _VERTICAL_WALL_CLIPS:
            return True
    return False


def _do_wall_kick(session: Any, away_dir: str, *, reason: str = "hc_wj_kick") -> bool:
    """Trigger exact NTSC wall-latch (press away 1..4f without A) then kick (away+A)."""
    for _ in range(4):
        _step(session, away_dir, reason=f"{reason}_latch")
        if int(session.state.pose) in _WALL_LATCH_POSES:
            _step(session, away_dir, "A", reason=f"{reason}_fire")
            return True
    _step(session, away_dir, "A", reason=f"{reason}_fallback")
    return int(session.state.vertical_direction) == 1


def _env_rom_path(session: Any) -> str | None:
    env = getattr(session, "env", None)
    if env is None:
        return None
    from super_metroid.dev import common

    fn = getattr(common, "env_rom_path", None)
    if fn is not None:
        return fn(env)
    return getattr(env, "rom_path", None)


def _walk_to_x(
    session: Any,
    target_x: int,
    *,
    tol: int = 2,
    dash: bool = False,
    stop_clean: bool = True,
    max_frames: int = 240,
    deadline: float | None = None,
) -> bool:
    """Move Samus horizontally to ``target_x`` within ``tol`` px."""
    start_room = int(session.state.room_id)
    for _ in range(max_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            return False
        st = session.state
        dx = target_x - int(st.samus_x)
        if abs(dx) <= tol:
            if not stop_clean:
                return True
            mom = ram.read_wram_u16(session.env, ram.ADDR_MOMENTUM_X)
            if int(st.velocity_x) == 0 and mom == 0:
                return True
            _step(session, "L", reason="hc_stop_dime")
            continue
        d = "RIGHT" if dx > 0 else "LEFT"
        if dash and abs(dx) > 24:
            _step(session, d, "B", reason="hc_dash_x")
        else:
            _step(session, d, reason="hc_walk_x")
    return abs(int(session.state.samus_x) - target_x) <= tol + 2


def _wait_grounded(session: Any, max_frames: int = 90, *, deadline: float | None = None) -> bool:
    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            return False
        if int(session.state.vertical_direction) == 0:
            return True
        _step(session, reason="hc_wait_ground")
    return int(session.state.vertical_direction) == 0


def _beam_replay(
    session: Any,
    spec: beam.BeamSpec,
    *,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Run fastcore parallel ``beam_search`` and replay winning inputs on ``session``."""
    if _deadline_exceeded(deadline):
        return False, 0
    f0 = int(getattr(session, "frame", 0))
    max_env_jobs = int(os.environ.get("RETRO_SM_MAX_JOBS", "0") or 0)
    use_spec = spec
    if max_env_jobs > 0 and spec.jobs > max_env_jobs:
        from dataclasses import replace as _dc_replace

        use_spec = _dc_replace(spec, jobs=max_env_jobs)
    rom_path = use_spec.rom_path or _env_rom_path(session)
    hits = beam.beam_search(
        session.env.em.get_state(),
        use_spec,
        rom_path=rom_path,
        deadline=deadline,
    )
    if not hits:
        return False, 0
    hit = hits[0] if isinstance(hits, (list, tuple)) else hits
    for act in hit.actions:
        session.step(act, "hc_beam")
    return True, int(getattr(session, "frame", f0)) - f0


def _ensure_goal_door_entered(
    session: Any,
    start_room: int,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    max_frames: int = 160,
    deadline: float | None = None,
) -> bool:
    """Open any lock or blue door cap at ``target_px`` and walk into the door transition."""
    if _left_room(session, start_room):
        return True
    eff_deadline = max(deadline, time.monotonic() + 3.0) if deadline is not None else None
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)
    if lock_color and lock_color.lower() not in ("blue", "open", "none"):
        skills.open_locked_door_at_cap(session, target_px, lock_color, deadline=eff_deadline)
    else:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    if _left_room(session, start_room):
        return True
    for f in range(max_frames):
        if _deadline_exceeded(eff_deadline) or not _alive(session, start_room, allow_door_exit=True):
            return False
        if _left_room(session, start_room):
            return True
        st = session.state
        dx = target_px[0] - int(st.samus_x)
        dy = target_px[1] - int(st.samus_y)
        fire = (f % 10 == 0) and abs(dx) <= 96 and abs(dy) <= 44
        if abs(dx) > 6:
            d = "RIGHT" if dx > 0 else "LEFT"
            _step(session, *((d, "X") if fire else (d,)), reason="hc_enter_door")
        elif dy < -18:
            _step(session, *(("UP", "A", "X") if fire else ("A",)), reason="hc_enter_door_up")
        else:
            d = "RIGHT" if target_px[0] >= int(st.samus_x) else "LEFT"
            _step(session, *((d, "X") if fire else (d,)), reason="hc_push_door")
    return _left_room(session, start_room)


# ---------------------------------------------------------------------------
# Clean input-only Pause-menu equipment toggle (used by Mid-Air Spring Ball)
# ---------------------------------------------------------------------------


def set_equipment_item_enabled(
    session: Any,
    item_mask: int,
    enabled: bool,
    *,
    hold_a_fadeout: bool = False,
    gs18_a_delay: int | None = None,
    gs18_steer_x: int | None = None,
    gs18_steer_dir: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Toggle a collected equipment bit (``$09A2``) using Clean Pause-menu inputs only.

    Supports mid-air Spring Ball buffering:
    - ``hold_a_fadeout=True`` keeps ``A`` held during ``gs=12`` pause fadeout so
      Samus keeps climbing toward jump apex while pausing.
    - ``gs18_a_delay`` (frames after entering ``gs=18`` fade-in) presses a fresh
      ``A`` on unpause to trigger ``canSpringBallJumpMidAir`` /
      ``canTrickySpringBallJump`` while still rising.
    """
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    if not (int(st.collected_items) & item_mask):
        return False, 0
    if bool(int(st.equipped_items) & item_mask) == enabled:
        return True, 0
    if _deadline_exceeded(deadline):
        return False, 0

    target_cat = _EQUIP_ITEM_CATEGORY.get(item_mask, 2)

    # 1. Enter Pause screen (gs == 15), holding A during gs=12 fadeout if requested.
    _step(session, *(("START", "A") if hold_a_fadeout else ("START",)), reason="hc_pause_open")
    for _ in range(95):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0
        if int(session.state.game_state) == _GS_PAUSE_ACTIVE:
            break
        if hold_a_fadeout and int(session.state.game_state) == _GS_PAUSE_FADEOUT:
            _step(session, "A", reason="hc_pause_hold_a")
        else:
            _step(session, reason="hc_pause_wait")
    if int(session.state.game_state) != _GS_PAUSE_ACTIVE:
        return False, int(getattr(session, "frame", f0)) - f0

    # 2. Switch from Map screen ($0727 == 0) to Equipment screen ($0727 == 1) by holding R.
    # Map Rando's check_l_r_pressed reads $05E1 (6-frame held-button register).
    for _ in range(90):
        w = _get_ram(session)
        if w is None:
            break
        pidx = ram.ram_u16(w, _ADDR_PAUSE_INDEX)
        pmode = ram.ram_u16(w, _ADDR_PAUSE_SCREEN_MODE)
        if pidx == 1 and pmode == 1:
            break
        if pidx == 0:
            _step(session, "R", reason="hc_pause_to_equip")
        else:
            _step(session, reason="hc_pause_fade_equip")
    for _ in range(8):
        _step(session, reason="hc_equip_settle")

    # 3. Move cursor to the target category column (2=Suits/Misc, 3=Boots).
    for _ in range(10):
        w = _get_ram(session)
        if w is None or int(w[_ADDR_EQUIP_CATEGORY]) == target_cat:
            break
        cur_cat = int(w[_ADDR_EQUIP_CATEGORY])
        _step(session, "RIGHT" if cur_cat < target_cat else "LEFT", reason="hc_equip_cat")
        for _ in range(4):
            _step(session, reason="hc_equip_cat_wait")

    # 4. Scan rows in this column; test toggle with A and undo immediately if another item flipped.
    toggled = False
    for _ in range(10):
        before_eq = int(session.state.equipped_items)
        _step(session, "A", reason="hc_equip_probe")
        for _ in range(3):
            _step(session, reason="hc_equip_probe_wait")
        after_eq = int(session.state.equipped_items)
        diff = before_eq ^ after_eq
        if diff == item_mask and bool(after_eq & item_mask) == enabled:
            toggled = True
            break
        if diff != 0:
            # Undo accidental toggle of another row.
            _step(session, "A", reason="hc_equip_undo")
            for _ in range(3):
                _step(session, reason="hc_equip_undo_wait")
        _step(session, "DOWN", reason="hc_equip_down")
        for _ in range(4):
            _step(session, reason="hc_equip_down_wait")

    # 5. Unpause back to ordinary gameplay (gs == 8), buffering A / steering during gs=18.
    _step(session, "START", reason="hc_pause_close")
    gs18_f = 0
    for _ in range(95):
        if int(session.state.game_state) == ram.GS_ORDINARY:
            break
        if int(session.state.game_state) == _GS_UNPAUSE_FADEIN:
            btns: list[str] = []
            if gs18_a_delay is not None and gs18_f >= gs18_a_delay:
                btns.append("A")
            if gs18_steer_dir is not None:
                btns.append(gs18_steer_dir)
            elif gs18_steer_x is not None:
                if int(session.state.samus_x) < gs18_steer_x:
                    btns.append("RIGHT")
                elif int(session.state.samus_x) > gs18_steer_x:
                    btns.append("LEFT")
            _step(session, *btns, reason="hc_unpause_gs18")
            gs18_f += 1
        else:
            _step(session, reason="hc_unpause_wait")

    ok = toggled and bool(int(session.state.equipped_items) & item_mask) == enabled
    return ok, int(getattr(session, "frame", f0)) - f0


# ---------------------------------------------------------------------------
# Category 1: Generalized Vertical IBJ & Horizontal Bomb Jump
# ---------------------------------------------------------------------------


def perform_vertical_ibj(
    session: Any,
    target_y: int,
    *,
    target_x: int | None = None,
    x_tol: int = 1,
    max_frames: int = 1200,
    jump_into: bool = False,
    jump_hold_frames: int = 16,
    power_bomb_at_y: int | None = None,
    unmorph_at_y: int | None = None,
    top_steer_dir: str | None = None,
    k_low: int = 8,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Exact NTSC closed-loop Infinite Bomb Jump (``canIBJ`` / ``canLongIBJ``).

    Reads live bomb fuse timers (``$0C7C``, slots 5..9) and vertical velocity
    (``$0B2E`` / ``$0B36``) to maintain a phase-locked double-bomb cadence:
    - Lay starter bomb when no armed bomb exists.
    - Lay partner/booster bomb when ``min(armed_fuses) == k_low`` (8 frames
      before detonation).
    - Lay apex/next-rung bomb at ``vertical_direction == 1 and velocity_y == 0``.

    Supports:
    - ``jump_into=True`` (``canJumpIntoIBJ``): jump + mid-air morph straight into IBJ.
    - ``power_bomb_at_y`` (``canPowerBombMidIBJ``): switch to Power Bomb mid-IBJ,
      lay 1 Power Bomb, cancel back to Beam (``Y``), and continue IBJ.
    - ``unmorph_at_y``: unmorph near ceiling to extend standing hitbox into a recess.
    - ``top_steer_dir``: steer ``LEFT``/``RIGHT`` once ``samus_y <= target_y``.
    """
    st0 = session.state
    if not (bool(st0.morph_ball) and bool(int(st0.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))

    # Optional pre-alignment to target_x before starting IBJ.
    if target_x is not None and abs(int(session.state.samus_x) - target_x) > max(4, x_tol + 2):
        _walk_to_x(session, target_x, tol=max(1, x_tol), max_frames=180, deadline=deadline)

    # Ensure Beam is selected for regular morph bombs (unless PB requested later).
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

    if jump_into and not skills._is_morphed_state(session.state):
        # canJumpIntoIBJ: launch upward jump, mid-air morph while rising, immediately start IBJ.
        for _ in range(max(4, jump_hold_frames)):
            if _deadline_exceeded(deadline) or not _alive(session, start_room):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            _step(session, "A", reason="hc_jump_ibj_rise")
        _step(session, "DOWN", "A", reason="hc_jump_ibj_m1")
        _step(session, "A", reason="hc_jump_ibj_m2")
        _step(session, "DOWN", "A", reason="hc_jump_ibj_m3")
    elif not skills._is_morphed_state(session.state):
        skills._morph_down(session, max_frames=36)
        for _ in range(12):
            _step(session, reason="hc_ibj_settle")

    last_lay = -100
    pb_laid = False
    unmorphing = False
    prev_vdir = int(session.state.vertical_direction)
    min_y = int(session.state.samus_y)

    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            return False, int(getattr(session, "frame", f0)) - f0, "died_or_left_room"
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "stop_pred_ok"

        st = session.state
        cur_y = int(st.samus_y)
        cur_vdir = int(st.vertical_direction)
        min_y = min(min_y, cur_y)

        if cur_y <= target_y:
            if top_steer_dir is None:
                return True, int(getattr(session, "frame", f0)) - f0, "reached_target_y"
            # Steer horizontally onto target ledge while keeping momentum.
            for _ in range(45):
                if stop_pred is not None and stop_pred():
                    return True, int(getattr(session, "frame", f0)) - f0, "top_steer_stop_ok"
                _step(session, top_steer_dir, reason="hc_ibj_top_steer")
                if int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= target_y + 44:
                    return True, int(getattr(session, "frame", f0)) - f0, "top_steer_landed"
            # If top steer fell off, continue IBJ.

        w = _get_ram(session)
        slots = bomb_slots_from_ram(w)
        armed_fuses = [b.fuse for b in slots if b.armed]
        min_fuse = min(armed_fuses) if armed_fuses else 999

        # Horizontal x-lock during vertical ascent (avoid nudging right on bomb blast frames).
        dx_btns: tuple[str, ...] = ()
        if target_x is not None and (min_fuse > 10 or abs(int(st.samus_x) - target_x) > max(2, x_tol + 1)):
            if int(st.samus_x) < target_x - x_tol:
                dx_btns = ("RIGHT",)
            elif int(st.samus_x) > target_x + x_tol:
                dx_btns = ("LEFT",)

        # Power Bomb Mid-IBJ (canPowerBombMidIBJ).
        if (
            power_bomb_at_y is not None
            and not pb_laid
            and cur_y <= power_bomb_at_y
            and int(st.power_bombs) > 0
        ):
            if int(st.selected_item) != skills.WEAPON_POWER_BOMB:
                _step(session, *((*dx_btns, "SELECT") if f % 2 == 0 else dx_btns), reason="hc_pb_ibj_sel")
                prev_vdir = cur_vdir
                continue
            _step(session, *dx_btns, "X", reason="hc_pb_ibj_lay")
            pb_laid = True
            last_lay = f
            prev_vdir = cur_vdir
            continue
        if pb_laid and int(st.selected_item) == skills.WEAPON_POWER_BOMB:
            _step(session, *dx_btns, "Y", reason="hc_pb_ibj_cancel")
            prev_vdir = cur_vdir
            continue

        # Optional unmorph near ceiling recess.
        if unmorph_at_y is not None and ((cur_y <= unmorph_at_y and cur_vdir == 1) or unmorphing):
            unmorphing = True
            _step(session, *((*dx_btns, "UP") if f % 2 == 0 else dx_btns), reason="hc_ibj_unmorph")
            prev_vdir = cur_vdir
            if int(session.state.samus_y) > unmorph_at_y + 40:
                unmorphing = False
                if not skills._is_morphed_state(session.state):
                    skills._morph_down(session, max_frames=24)
            continue

        # Check if we are hovering below an overhead breakable block (e.g. canBombAboveIBJ).
        want_x = False
        if not armed_fuses and f - last_lay >= 4:
            want_x = True
        elif armed_fuses and min_fuse == k_low and f - last_lay >= 12:
            want_x = True
        elif cur_vdir == 1 and int(st.velocity_y) == 0 and f - last_lay >= 16:
            want_x = True

        prev_vdir = cur_vdir
        btns = (*dx_btns, "X") if want_x else dx_btns
        _step(session, *btns, reason="hc_ibj_step")
        if want_x:
            last_lay = f

    used = int(getattr(session, "frame", f0)) - f0
    if stop_pred is not None and stop_pred():
        return True, used, "stop_pred_ok"
    return False, used, f"ibj_timeout_min_y_{min_y}"


def perform_space_jump_climb(
    session: Any,
    target_y: int,
    *,
    target_x: int | None = None,
    x_fn: Callable[[ram.SuperMetroidState], int] | None = None,
    max_frames: int = 540,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Exact NTSC Space Jump shaft climb (starts spin-jump via 3f run, flaps on ``vd==2, vy>=1``)."""
    st0 = session.state
    if not (int(st0.equipped_items) & ram.SPACE_JUMP_MASK):
        return False, 0, "missing_space_jump"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    if skills._is_morphed_state(st0):
        skills._stand_up(session, max_frames=24)

    # 1. Exact NTSC Space Jump climb matching controller_common.fly_gates (mt==1 runup + vy>=2 flap).
    prev_a = False
    prev_x = -1
    wall_stall = 0
    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "sj_stop_pred_ok"
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if y <= target_y:
            return True, int(getattr(session, "frame", f0)) - f0, "sj_reached_y"
        tx = x_fn(st) if x_fn is not None else (target_x if target_x is not None else x)
        dx: tuple[str, ...] = ("RIGHT",) if x < tx - 10 else (("LEFT",) if x > tx + 10 else ())
        vd = int(st.vertical_direction)
        vy = int(st.velocity_y)
        mt = int(st.movement_type)
        wall_stall = wall_stall + 1 if (vd == 0 and x == prev_x) else 0
        prev_x = x
        if vd == 0:
            d = dx[0] if dx else ("RIGHT" if x < 128 else "LEFT")
            if wall_stall >= 8:
                away = "LEFT" if int(st.facing) == 8 else "RIGHT"
                for _ in range(4):
                    _step(session, away, "B", reason="hc_sj_unpin")
                _step(session, away, "B", "A", reason="hc_sj_unpin_a")
                wall_stall = 0
                prev_a = True
                continue
            want_face = 8 if d == "RIGHT" else 4
            if int(st.facing) != want_face:
                _step(session, d, reason="hc_sj_turn")
                prev_a = False
            elif mt != 1:
                _step(session, d, "B", reason="hc_sj_run")
                prev_a = False
            else:
                _step(session, d, "B", "A", reason="hc_sj_launch")
                prev_a = True
        elif mt == 3:
            if vd == 1:
                want_a = vy >= 1
            else:
                want_a = vd == 2 and vy >= 2 and not prev_a
            _step(session, *((*dx, "B", "A") if want_a else ((*dx, "B") if dx else ())), reason="hc_sj_air")
            prev_a = want_a
        else:
            _step(session, *((*dx, "B") if dx else ()), reason="hc_sj_fall")
            prev_a = False

    used = int(getattr(session, "frame", f0)) - f0
    if stop_pred is not None and stop_pred():
        return True, used, "sj_stop_pred_ok"
    return int(session.state.samus_y) <= target_y, used, "sj_timeout"


def perform_horizontal_bomb_jump(
    session: Any,
    target_x: int,
    *,
    direction: str | None = None,
    min_y: int | None = None,
    max_y: int | None = None,
    bomb_x_offsets: Sequence[int] = (0, -4, 4, -8, 8),
    nudge_fuses: Sequence[int] = (14, 12, 16, 10),
    chained: bool = True,
    max_frames: int = 360,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Exact NTSC Horizontal / Diagonal Bomb Jump (``canBombHorizontally``).

    Uses fast save/restore lookahead rollouts over ``(bomb_x, nudge_fuse)`` so
    Samus rolls across the front edge of the detonating morph bomb at the exact
    NTSC blast frame, carrying full horizontal + upward boost across crumble pits
    or wide gaps. When ``chained=True``, lays follow-up diagonal bombs mid-flight
    for gaps wider than a single bomb boost.
    """
    st0 = session.state
    if not (bool(st0.morph_ball) and bool(int(st0.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    go_dir = direction or ("RIGHT" if target_x >= int(st0.samus_x) else "LEFT")
    opp_dir = "LEFT" if go_dir == "RIGHT" else "RIGHT"
    sign = 1 if go_dir == "RIGHT" else -1
    y_floor = max_y if max_y is not None else int(st0.samus_y) + 36

    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)
    if not skills._is_morphed_state(session.state):
        skills._morph_down(session, max_frames=36)
        for _ in range(6):
            _step(session, reason="hc_hbj_settle")

    base_snap, base_frame = _snapshot(session)
    base_x = int(session.state.samus_x)

    def _reached(st: ram.SuperMetroidState) -> bool:
        if stop_pred is not None and stop_pred():
            return True
        x_ok = (int(st.samus_x) >= target_x) if sign > 0 else (int(st.samus_x) <= target_x)
        y_ok = int(st.samus_y) <= y_floor and (min_y is None or int(st.samus_y) >= min_y)
        return x_ok and y_ok

    for off in bomb_x_offsets:
        bx_want = base_x + sign * off
        for nf in nudge_fuses:
            if _deadline_exceeded(deadline):
                _restore(session, base_snap, base_frame)
                return False, 0, "deadline_exceeded"
            _restore(session, base_snap, base_frame)

            # Position at bx_want (bounded so we don't roll off a ledge).
            for _ in range(36):
                cur_x = int(session.state.samus_x)
                if abs(cur_x - bx_want) <= 1 or int(session.state.vertical_direction) != 0:
                    break
                _step(session, "RIGHT" if cur_x < bx_want else "LEFT", reason="hc_hbj_align")
            if int(session.state.vertical_direction) != 0:
                continue
            for _ in range(4):
                _step(session, reason="hc_hbj_idle")

            # Lay initial bomb and roll across its front edge at fuse <= nf!
            _step(session, "X", reason="hc_hbj_lay0")
            last_lay = 0
            for f in range(1, max_frames):
                if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
                    break
                st = session.state
                if _reached(st):
                    return True, int(getattr(session, "frame", f0)) - f0, f"hbj_ok_off{off}_nf{nf}"
                if int(st.samus_y) > y_floor + 28:
                    break

                w = _get_ram(session)
                fuses = [b.fuse for b in bomb_slots_from_ram(w) if b.armed]
                # Chained diagonal follow-up bomb if still crossing a wider gap mid-air.
                want_chain_x = (
                    chained
                    and f > 62
                    and f - last_lay >= 26
                    and int(st.vertical_direction) in (1, 2)
                    and len(fuses) < 2
                )
                if (not fuses) or min(fuses) <= nf:
                    _step(session, *(go_dir, "X") if want_chain_x else (go_dir,), reason="hc_hbj_boost")
                    if want_chain_x:
                        last_lay = f
                else:
                    # Wait calmly on the back edge before rolling over the bomb.
                    _step(session, *(opp_dir,) if abs(int(st.samus_x) - bx_want) > 3 and (sign * (int(st.samus_x) - bx_want) > 0) else (), reason="hc_hbj_wait")

    _restore(session, base_snap, base_frame)
    return False, 0, "hbj_failed"


def solve_golden_torizo_hbj(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Golden Torizo's Room (``0xB283``) Horizontal Bomb Jump (``n1->n3`` and ``n3->n1``).

    Crosses the 6-tile crumble pit (``x=80..175``) cleanly using only Morph +
    Bombs (no HiJump, SpaceJump, or SpringBall), collects ``n3`` item at
    ``(216, 136)``, or returns from ``n3`` to ``n1`` door at ``(8, 136)``.
    """
    _ = item_plm_slot
    st0 = session.state
    if int(st0.room_id) != ROOM_GOLDEN_TORIZO:
        return False, 0, "wrong_room"
    if not (bool(st0.morph_ball) and bool(int(st0.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"

    f0 = int(getattr(session, "frame", 0))
    going_right = (to_node == 3) or (target_px[0] > int(st0.samus_x))

    if going_right:
        ib0 = item_bits_snapshot(session.env)
        # Position on left ledge lip (floor ends at bx=4 -> x=79; bomb at x=72).
        if not skills._is_morphed_state(session.state):
            skills._morph_down(session, max_frames=36)
        _walk_to_x(session, 72, tol=2, stop_clean=False, max_frames=120, deadline=deadline)
        ok, _, det = perform_horizontal_bomb_jump(
            session,
            184,
            direction="RIGHT",
            max_y=165,
            bomb_x_offsets=(0, 4, -3, -6),
            nudge_fuses=(14, 12, 16),
            chained=False,
            max_frames=150,
            deadline=deadline,
        )
        if not ok:
            return False, int(getattr(session, "frame", f0)) - f0, f"gt_hbj_right_{det}"
        # Roll right to collect n3 item at (216, 136) and let pickup register.
        for _ in range(120):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_GOLDEN_TORIZO):
                break
            _step(session, "RIGHT", reason="hc_gt_collect_n3")
            if item_bits_snapshot(session.env) != ib0:
                # Wait briefly for fast item pickup / box handler to settle.
                for _ in range(420):
                    if (
                        ram.read_wram_u16(session.env, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_NORMAL
                        and int(session.state.game_state) == ram.GS_ORDINARY
                    ):
                        break
                    _step(session, "A", reason="hc_gt_item_dismiss")
                return True, int(getattr(session, "frame", f0)) - f0, "gt_hbj_n1_to_n3_ok"
        if goal_kind != "item" and int(session.state.samus_x) >= 184 and int(session.state.samus_y) <= 165:
            return True, int(getattr(session, "frame", f0)) - f0, "gt_hbj_right_region_ok"
        return False, int(getattr(session, "frame", f0)) - f0, "gt_n3_not_collected"

    # Returning n3 -> n1 (right ledge bx=11..13 -> x=176..223, bomb at x=181, HBJ LEFT to x<=72).
    if not skills._is_morphed_state(session.state):
        skills._morph_down(session, max_frames=36)
    _walk_to_x(session, 181, tol=2, stop_clean=False, max_frames=120, deadline=deadline)
    ok, _, det = perform_horizontal_bomb_jump(
        session,
        72,
        direction="LEFT",
        max_y=165,
        bomb_x_offsets=(0, 2, -2, 5),
        nudge_fuses=(14, 12, 16),
        chained=False,
        max_frames=150,
        deadline=deadline,
    )
    if not ok:
        return False, int(getattr(session, "frame", f0)) - f0, f"gt_hbj_left_{det}"
    if goal_kind == "door":
        entered = _ensure_goal_door_entered(session, ROOM_GOLDEN_TORIZO, target_px, max_frames=90, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "gt_hbj_n3_to_n1_ok" if entered else "gt_n1_door_miss"
    return True, int(getattr(session, "frame", f0)) - f0, "gt_hbj_left_region_ok"


# ---------------------------------------------------------------------------
# Category 2: Mid-Air Spring Ball, Wall-Jump Instant Morph, Squeeze, Crouch/DownGrab
# ---------------------------------------------------------------------------


def perform_midair_spring_ball_jump(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    target_y: int | None = None,
    direction: str | None = None,
    jump_hold_frames: int = 3,
    gs18_a_delay: int = 2,
    steer_x: int | None = None,
    crouch: bool = False,
    unmorph_near_target: bool = False,
    stop_pred: Callable[[], bool] | None = None,
    max_frames: int = 260,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Exact NTSC Mid-Air Spring Ball Jump (``canSpringBallJumpMidAir`` / ``canTrickySpringBallJump``).

    Clean input-only Pause-menu sequence yielding ~225 px total height (~14 tiles)
    without HiJump or SpaceJump:
    1. Unequip Spring Ball via Pause menu so mid-air morph enters standard Morph Ball.
    2. Jump (optional crouch/direction) and mid-air morph while rising (``D+A, A, D+A``).
    3. Immediately Pause with ``A`` held during ``gs=12`` fadeout so Samus rides Jump 1
       all the way to apex while pausing.
    4. Equip Spring Ball on Equipment screen, unpause, wait ``gs18_a_delay`` frames
       into ``gs=18``, then press fresh ``A`` to launch the full mid-air Spring Ball jump!
    """
    st0 = session.state
    if not (bool(st0.morph_ball) and bool(int(st0.collected_items) & ram.SPRING_BALL_MASK)):
        return False, 0, "missing_morph_or_spring_ball"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    want_y = target_y if target_y is not None else (target_px[1] if target_px is not None else int(st0.samus_y) - 160)
    want_x = steer_x if steer_x is not None else (target_px[0] if (target_px is not None and direction is None) else None)

    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)

    # 1. Unequip Spring Ball cleanly before jumping.
    ok_off, _ = set_equipment_item_enabled(session, ram.SPRING_BALL_MASK, False, deadline=deadline)
    if not ok_off:
        return False, int(getattr(session, "frame", f0)) - f0, "sb_unequip_failed"
    for _ in range(3):
        _step(session, reason="hc_sb_pre_idle")

    # 2. Optional crouch + Jump 1 + mid-air morph while rising.
    if crouch:
        _step(session, "DOWN", reason="hc_sb_crouch")
        _step(session, reason="hc_sb_crouch_gap")

    jump_btns = (direction, "A") if direction else ("A",)
    for _ in range(max(1, jump_hold_frames)):
        _step(session, *jump_btns, reason="hc_sb_jump1")
    _step(session, "DOWN", "A", reason="hc_sb_m1")
    _step(session, "A", reason="hc_sb_m2")
    _step(session, "DOWN", "A", reason="hc_sb_m3")

    # 3-4. Re-equip Spring Ball while holding A through gs=12, then trigger Spring Ball jump in gs=18!
    ok_on, _ = set_equipment_item_enabled(
        session,
        ram.SPRING_BALL_MASK,
        True,
        hold_a_fadeout=True,
        gs18_a_delay=gs18_a_delay,
        gs18_steer_x=want_x,
        gs18_steer_dir=direction,
        deadline=deadline,
    )
    if not ok_on:
        return False, int(getattr(session, "frame", f0)) - f0, "sb_reequip_failed"

    # 5. Ride Jump 2 through apex toward target!
    min_y = int(session.state.samus_y)
    for _ in range(min(90, max_frames)):
        if _deadline_exceeded(deadline):
            break
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "sb_midair_stop_ok"
        if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            break
        st = session.state
        min_y = min(min_y, int(st.samus_y))
        if int(st.samus_y) <= want_y:
            if unmorph_near_target and skills._is_morphed_state(st):
                _step(session, "UP", reason="hc_sb_unmorph")
            if stop_pred is None or stop_pred():
                return True, int(getattr(session, "frame", f0)) - f0, "sb_midair_ok"
        btns: list[str] = ["A"]
        if direction:
            btns.append(direction)
        elif want_x is not None:
            if int(st.samus_x) < want_x - 1:
                btns.append("RIGHT")
            elif int(st.samus_x) > want_x + 1:
                btns.append("LEFT")
        _step(session, *btns, reason="hc_sb_jump2")
        if int(session.state.vertical_direction) == 0 and int(session.state.samus_y) > want_y + 24:
            break

    used = int(getattr(session, "frame", f0)) - f0
    if stop_pred is not None and stop_pred():
        return True, used, "sb_midair_stop_ok"
    if min_y <= want_y:
        return True, used, "sb_midair_reached_y"
    return False, used, f"sb_midair_min_y_{min_y}"


def perform_wall_jump_instant_morph(
    session: Any,
    tunnel_block: tuple[int, int],
    *,
    wall_dir: str,
    entry_dir: str,
    max_frames: int = 320,
    jobs: int = 4,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Wall-jump into immediate single-press ``DOWN+A`` morph tunnel entry (``canWallJumpInstantMorph``).

    After wall-kicking off ``wall_dir`` while holding ``A``, Samus is in spin-jump
    so a single ``DOWN+A`` morphs her cleanly into a 1-block gap at ``tunnel_block``.
    Uses fastcore parallel beam search with exact wall-jump + instant-morph chords.
    """
    st0 = session.state
    if not bool(st0.morph_ball):
        return False, 0, "missing_morph"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    tx = int(tunnel_block[0]) * 16 + 8
    ty = int(tunnel_block[1]) * 16 + 8
    ex = tx + (28 if entry_dir == "RIGHT" else -28)
    start_x, start_y = int(st0.samus_x), int(st0.samus_y)
    wall_x = tx + (20 if wall_dir == "RIGHT" else -20)

    chords = (
        *skills.WALL_JUMP_CHORDS,
        "D+A",
        "D+L+A",
        "D+R+A",
        "L+D",
        "R+D",
        "D/-/-",
    )
    gx_lo, gx_hi = (tx - 6, ex + 24) if entry_dir == "RIGHT" else (ex - 24, tx + 6)
    spec = beam.BeamSpec(
        room=int(st0.room_id),
        guide=((start_x, start_y), (wall_x, min(start_y, ty + 32)), (tx, ty), (ex, ty)),
        chords=chords,
        goal_x=(max(0, gx_lo), gx_hi),
        goal_y=(max(0, ty - 14), ty + 14),
        goal="region",
        chunk=2,
        width=160,
        per_cell=20,
        tube=76.0,
        max_frames=min(360, max_frames),
        jobs=max(1, min(4, int(jobs))),
        rom_path=_env_rom_path(session),
    )
    ok, used = _beam_replay(session, spec, deadline=deadline)
    return ok, used, "wj_instant_morph_ok" if ok else "wj_instant_morph_no_hit"


def perform_lateral_midair_morph(
    session: Any,
    target_px: tuple[int, int],
    *,
    direction: str | None = None,
    jump_holds: Sequence[int] = (6, 10, 14, 18),
    max_frames: int = 160,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Lateral mid-air morph preserving horizontal momentum (``canLateralMidAirMorph``)."""
    st0 = session.state
    if not bool(st0.morph_ball):
        return False, 0, "missing_morph"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    go_dir = direction or ("RIGHT" if target_px[0] >= int(st0.samus_x) else "LEFT")
    snap, frame = _snapshot(session)

    for jh in jump_holds:
        if _deadline_exceeded(deadline):
            _restore(session, snap, frame)
            return False, 0, "deadline_exceeded"
        _restore(session, snap, frame)
        for _ in range(jh):
            _step(session, go_dir, "B", "A", reason="hc_lat_morph_jump")
        # Single DOWN+A while spinning keeps lateral carry into Morph Ball!
        _step(session, go_dir, "DOWN", "A", reason="hc_lat_morph_da1")
        if not skills._is_morphed_state(session.state):
            _step(session, go_dir, "A", reason="hc_lat_morph_gap")
            _step(session, go_dir, "DOWN", "A", reason="hc_lat_morph_da2")
        for _ in range(max_frames):
            if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
                break
            st = session.state
            if stop_pred is not None and stop_pred():
                return True, int(getattr(session, "frame", f0)) - f0, f"lat_morph_ok_jh{jh}"
            if math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 18.0:
                return True, int(getattr(session, "frame", f0)) - f0, f"lat_morph_ok_jh{jh}"
            _step(session, go_dir, "B", reason="hc_lat_morph_coast")

    _restore(session, snap, frame)
    return False, 0, "lat_morph_failed"


def perform_crouch_jump_down_grab(
    session: Any,
    target_px: tuple[int, int],
    *,
    direction: str | None = None,
    crouch_frames: int = 3,
    jump_frames: int = 28,
    down_grab_y: int | None = None,
    max_frames: int = 160,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crouch-jump into aim-down / down-grab ledge snap (``canCrouchJump`` / ``canDownGrab``)."""
    st0 = session.state
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    go_dir = direction or ("RIGHT" if target_px[0] >= int(st0.samus_x) else "LEFT")
    grab_y = down_grab_y if down_grab_y is not None else target_px[1] + 24

    for _ in range(max(1, crouch_frames)):
        _step(session, "DOWN", reason="hc_cj_crouch")
    for f in range(max_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            break
        st = session.state
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "crouch_down_grab_ok"
        if (
            int(st.vertical_direction) == 0
            and f >= 10
            and abs(int(st.samus_x) - target_px[0]) <= 24
            and int(st.samus_y) <= target_px[1] + 16
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "crouch_down_grab_landed"
        if f < jump_frames and int(st.samus_y) > grab_y:
            _step(session, go_dir, "A", reason="hc_cj_rise")
        elif int(st.samus_y) <= grab_y:
            # Aim-down / down-grab shrinks hitbox onto ledge lip.
            _step(session, go_dir, "L", "DOWN", reason="hc_cj_down_grab")
        else:
            _step(session, go_dir, reason="hc_cj_steer")
    return False, int(getattr(session, "frame", f0)) - f0, "crouch_down_grab_failed"


def perform_two_tile_squeeze(
    session: Any,
    target_px: tuple[int, int],
    *,
    direction: str | None = None,
    max_frames: int = 160,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Spin-jump + aim-down squeeze through a 2-tile-tall horizontal gap (``canTwoTileSqueeze``)."""
    st0 = session.state
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    go_dir = direction or ("RIGHT" if target_px[0] >= int(st0.samus_x) else "LEFT")

    for _ in range(6):
        _step(session, go_dir, "B", reason="hc_squeeze_run")
    for f in range(max_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            break
        st = session.state
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "two_tile_squeeze_ok"
        if math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 20.0:
            return True, int(getattr(session, "frame", f0)) - f0, "two_tile_squeeze_ok"
        if f < 16:
            _step(session, go_dir, "B", "A", reason="hc_squeeze_spin")
        elif abs(int(st.samus_y) - target_px[1]) <= 18:
            # Aim-down breaks spin into compact crouched/aim-down hitbox inside 2-tile gap.
            _step(session, go_dir, "L", reason="hc_squeeze_aim_down")
        else:
            _step(session, go_dir, reason="hc_squeeze_walk")
    return False, int(getattr(session, "frame", f0)) - f0, "two_tile_squeeze_failed"


# ---------------------------------------------------------------------------
# Category 3: Frozen-Enemy Climbing, Snail Climb, Mochtroid Clip, Kamer Climb
# ---------------------------------------------------------------------------


def freeze_and_step_on_enemy(
    session: Any,
    *,
    enemy_ids: frozenset[int] | None = None,
    enemy_slots: frozenset[int] | None = None,
    x_window: tuple[int, int] | None = None,
    y_window: tuple[int, int] | None = None,
    aim_mode: str = "auto",
    max_frames: int = 480,
    step_onto: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Generalized Ice-Beam freeze-and-step-on-enemy solver (``canTrickyUseFrozenEnemies``).

    Reads live enemy table ``$0F78 + slot*0x40`` (``x, y, x_radius, y_radius,
    freeze_timer``), fires strictly one Ice shot in flight at a time
    (``$0CCE == 0``) so frozen targets are never double-hit/killed, and optionally
    jumps onto the frozen enemy hitbox as a solid platform.
    """
    st0 = session.state
    if not (int(st0.equipped_beams) & ram.ICE_BEAM_MASK):
        return False, 0, "missing_ice_beam"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

    def _pick_enemy() -> Enemy | None:
        w = _get_ram(session)
        cands = []
        for e in enemies_from_ram(w):
            if enemy_ids is not None and e.enemy_id not in enemy_ids:
                continue
            if enemy_slots is not None and e.slot not in enemy_slots:
                continue
            d = math.hypot(e.x - int(session.state.samus_x), e.y - int(session.state.samus_y))
            cands.append((d, e))
        return min(cands, key=lambda pair: pair[0])[1] if cands else None

    frozen_target: Enemy | None = None
    for f in range(max_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        e = _pick_enemy()
        if e is None:
            _step(session, reason="hc_ice_wait_enemy")
            continue
        if e.freeze_timer > 0:
            frozen_target = e
            break

        in_x = x_window is None or (x_window[0] <= e.x <= x_window[1])
        in_y = y_window is None or (y_window[0] <= e.y <= y_window[1])
        st = session.state
        dx = e.x - int(st.samus_x)
        dy = e.y - int(st.samus_y)
        face = "RIGHT" if dx >= 0 else "LEFT"

        if aim_mode == "diag_down":
            aim_btns: tuple[str, ...] = ("L",)
        elif aim_mode == "diag_up":
            aim_btns = ("R",)
        elif aim_mode == "up":
            aim_btns = ("UP",)
        elif aim_mode == "both_angles":
            aim_btns = ("L", "R")
        else:
            if abs(dx) < 20 and dy < -12:
                aim_btns = ("UP",)
            elif dy > 24:
                aim_btns = (face, "L")
            elif dy < -24:
                aim_btns = (face, "R")
            else:
                aim_btns = (face,)

        can_fire = in_x and in_y and projectile_count_from_ram(_get_ram(session)) == 0
        _step(session, *((*aim_btns, "X") if can_fire else aim_btns), reason="hc_ice_freeze")

    if frozen_target is None:
        return False, int(getattr(session, "frame", f0)) - f0, "enemy_not_frozen"
    if not step_onto:
        return True, int(getattr(session, "frame", f0)) - f0, "enemy_frozen"

    # Jump/walk onto the top surface of frozen_target (top_y = e.y - e.y_radius - 21).
    top_y = frozen_target.y - max(6, frozen_target.y_radius) - 21
    for _ in range(180):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            break
        st = session.state
        if (
            int(st.vertical_direction) == 0
            and abs(int(st.samus_x) - frozen_target.x) <= max(16, frozen_target.x_radius + 8)
            and abs(int(st.samus_y) - top_y) <= 14
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "stepped_on_frozen_enemy"
        dx = frozen_target.x - int(st.samus_x)
        go = ("RIGHT",) if dx > 4 else (("LEFT",) if dx < -4 else ())
        need_jump = int(st.samus_y) > top_y + 6 and int(st.vertical_direction) != 2
        _step(session, *((*go, "A") if need_jump else go), reason="hc_ice_step_on")

    return False, int(getattr(session, "frame", f0)) - f0, "step_on_frozen_timeout"


def solve_crumble_shaft_frozen_sova(
    session: Any,
    target_px: tuple[int, int],
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crumble Shaft (``0xA8F8``) Top Item Frozen Sova (``n1->n3``).

    Exact Hard notable verified with Varia + Ice ONLY (no HiJump/SpaceJump/Morph):
    1. Stay safe on the solid right door ledge (``x~214, y=139``), jump + aim down
       (``L`` / ``DOWN``) to shift camera Y downward and wake Sova #0 on the
       middle crumble platform.
    2. Freeze Sova #0 cleanly on top of the middle platform (``y<=238, x in 108..138``)
       using single-shot-in-flight ``L+X`` (never double-killing it).
    3. Shoot straight left to reveal hidden item ``n3`` at ``(24, 136)``.
    4. Short-hop left onto frozen Sova #0 (landing at ``y=203``), then dash-jump
       left straight into ``n3``!
    """
    _ = (target_px, item_plm_slot)
    st0 = session.state
    if int(st0.room_id) != ROOM_CRUMBLE_SHAFT:
        return False, 0, "wrong_room"
    if not (int(st0.equipped_beams) & ram.ICE_BEAM_MASK):
        return False, 0, "missing_ice_beam"

    f0 = int(getattr(session, "frame", 0))
    ib0 = item_bits_snapshot(session.env)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

    # Stay on solid right ledge (x>=200), face left.
    if int(session.state.samus_x) < 200:
        _walk_to_x(session, 212, tol=4, max_frames=60, deadline=deadline)
    _step(session, "LEFT", reason="hc_cs_face_left")

    # 1-2. Camera manip + freeze Sova #0 on top of middle crumble platform.
    sova0: Enemy | None = None
    for f in range(280):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_CRUMBLE_SHAFT):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        w = _get_ram(session)
        s0_list = [e for e in enemies_from_ram(w) if e.slot == 0 and e.enemy_id == ENEMY_SOVA]
        s0 = s0_list[0] if s0_list else None
        if s0 is not None and s0.freeze_timer > 0:
            sova0 = s0
            break
        if f < 10:
            _step(session, "A", "L", reason="hc_cs_cam1")
        elif f < 40:
            _step(session, "L", reason="hc_cs_cam2")
        elif f < 50:
            _step(session, "A", "DOWN", reason="hc_cs_cam3")
        elif f < 85:
            _step(session, "DOWN", reason="hc_cs_cam4")
        else:
            if s0 is not None and s0.y <= 238 and 108 <= s0.x <= 138 and projectile_count_from_ram(w) == 0:
                _step(session, "L", "X", reason="hc_cs_freeze_sova")
            else:
                _step(session, "L", reason="hc_cs_aim_wait")

    if sova0 is None:
        return False, int(getattr(session, "frame", f0)) - f0, "sova_not_frozen"

    # 3. Release aim-down cleanly, shoot straight left to reveal (1, 8) hidden item.
    for _ in range(4):
        _step(session, reason="hc_cs_release_l")
    for f in range(50):
        cd = _get_clipdata(session)
        if cd is not None and int(cd.clip[8, 1]) != 0xC:
            break
        _step(session, *(("X",) if f % 10 == 0 else ()), reason="hc_cs_shoot_item_blk")

    # 4. Rollout-verified short-hop left onto frozen Sova -> dash-jump left into n3!
    snap_jump, frame_jump = _snapshot(session)
    for hop_f in (8, 9, 7, 6, 10):
        if _deadline_exceeded(deadline):
            _restore(session, snap_jump, frame_jump)
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        _restore(session, snap_jump, frame_jump)
        for _ in range(hop_f):
            _step(session, "LEFT", "A", reason="hc_cs_hop_sova")
        landed = False
        for _ in range(95):
            st = session.state
            if int(st.samus_y) > 250:
                break
            if int(st.samus_x) > sova0.x + 2:
                _step(session, "LEFT", reason="hc_cs_steer_l")
            elif int(st.samus_x) < sova0.x - 2:
                _step(session, "RIGHT", reason="hc_cs_steer_r")
            else:
                _step(session, reason="hc_cs_drop_sova")
            if int(st.vertical_direction) == 0 and int(st.samus_y) <= 210 and abs(int(st.samus_x) - sova0.x) <= 18:
                landed = True
                break
        if not landed:
            continue
        for _ in range(2):
            _step(session, "LEFT", "B", reason="hc_cs_sova_run")
        for f2 in range(95):
            _step(session, *(("LEFT", "B", "A") if f2 < 38 else ("LEFT",)), reason="hc_cs_jump_n3")
            if item_bits_snapshot(session.env) != ib0:
                return True, int(getattr(session, "frame", f0)) - f0, f"cs_frozen_sova_ok_hop{hop_f}"

    _restore(session, snap_jump, frame_jump)
    return False, int(getattr(session, "frame", f0)) - f0, "cs_sova_jump_failed"


def perform_mochtroid_ice_clip(
    session: Any,
    ceiling_y_px: int,
    *,
    crouch_x_range: tuple[int, int] | None = None,
    mochtroid_slots: frozenset[int] | None = None,
    max_frames: int = 720,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Freeze a Mochtroid overlapping Samus and clip upward through a crumble ceiling.

    Exact NTSC sequence (``canMochtroidIceClimb`` / Botwoon Hallway Mochtroid Ice Clip):
    1. Cleanly unequip Gravity Suit (if equipped) via Pause menu so underwater
       physics give the slow jump required to land crouched on the Mochtroid.
    2. Crouch under the crumble ceiling (``crouch_x_range``); wait for a Mochtroid
       (``0xD8FF``) to overlap Samus and fire ``DOWN+L+R+X`` to freeze it while
       remaining crouched.
    3. Press ``A`` (1f) then hold ``A+DOWN`` (15f) to perch crouched on top of the
       frozen Mochtroid, re-equip Gravity (if originally equipped), stand up
       (``UP``), release ``A`` 1f, and jump (``A``) to clip straight up through
       ``ceiling_y_px``.
    """
    st0 = session.state
    if not (int(st0.equipped_beams) & ram.ICE_BEAM_MASK):
        return False, 0, "missing_ice_beam"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    had_gravity = bool(int(st0.equipped_items) & ram.GRAVITY_MASK)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

    if had_gravity:
        set_equipment_item_enabled(session, ram.GRAVITY_MASK, False, deadline=deadline)

    def _find_moch() -> Enemy | None:
        w = _get_ram(session)
        cands = [
            e
            for e in enemies_from_ram(w)
            if e.enemy_id == ENEMY_MOCHTROID and (mochtroid_slots is None or e.slot in mochtroid_slots)
        ]
        if not cands:
            return None
        return min(cands, key=lambda e: math.hypot(e.x - int(session.state.samus_x), e.y - int(session.state.samus_y)))

    # 1-2. Crouch under ceiling, lure Mochtroid onto Samus, freeze with DOWN+L+R+X!
    frozen_m: Enemy | None = None
    for f in range(max_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            if had_gravity and _alive(session, start_room):
                set_equipment_item_enabled(session, ram.GRAVITY_MASK, True, deadline=deadline)
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        st = session.state
        m = _find_moch()
        if m is not None and m.freeze_timer > 0 and abs(m.x - int(st.samus_x)) <= 22 and abs(m.y - int(st.samus_y)) <= 26:
            frozen_m = m
            break
        if crouch_x_range is not None and int(st.samus_x) < crouch_x_range[0]:
            _step(session, "RIGHT", reason="hc_moch_pos_r")
            continue
        if crouch_x_range is not None and int(st.samus_x) > crouch_x_range[1]:
            _step(session, "LEFT", reason="hc_moch_pos_l")
            continue
        if m is not None and abs(m.x - int(st.samus_x)) <= 16 and abs(m.y - int(st.samus_y)) <= 24:
            # Pulse X on f % 4 == 0 so Charge Beam never locks up charging instead of firing!
            can_fire = (f % 4 == 0) and projectile_count_from_ram(_get_ram(session)) == 0
            if can_fire:
                _step(session, "DOWN", "L", "R", "X", reason="hc_moch_freeze")
            else:
                _step(session, "DOWN", "L", "R", reason="hc_moch_aim_up")
        else:
            _step(session, "DOWN", reason="hc_moch_crouch_wait")

    if frozen_m is None:
        if had_gravity:
            set_equipment_item_enabled(session, ram.GRAVITY_MASK, True, deadline=deadline)
        return False, int(getattr(session, "frame", f0)) - f0, "mochtroid_not_frozen"

    # 3. Perch crouched on top of frozen Mochtroid (A+DOWN ad_f frames), stand UP, fresh A clip!
    # Put a_pre=0 first when Morph is equipped so DOWN stays held continuously (no accidental morph!).
    snap_clip, frame_clip = _snapshot(session)
    a_pres = (0, 1, 2) if bool(st0.morph_ball) else (1, 2, 0, 3)
    ad_fs = (15, 13, 18, 11) if had_gravity else (22, 28, 16, 34, 12, 40)
    clip_clear = 22 if had_gravity else 14
    for a_pre in a_pres:
        for ad_f in ad_fs:
            if _deadline_exceeded(deadline):
                _restore(session, snap_clip, frame_clip)
                if had_gravity:
                    set_equipment_item_enabled(session, ram.GRAVITY_MASK, True, deadline=deadline)
                return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
            _restore(session, snap_clip, frame_clip)
            for _ in range(a_pre):
                _step(session, "A", reason="hc_moch_hop_pre")
            for _ in range(ad_f):
                _step(session, "A", "DOWN", reason="hc_moch_perch")
            if had_gravity:
                set_equipment_item_enabled(session, ram.GRAVITY_MASK, True, deadline=deadline)
            for _ in range(7):
                _step(session, "UP", reason="hc_moch_stand")
            _step(session, reason="hc_moch_stand_gap")
            for _ in range(70 if not had_gravity else 45):
                _step(session, "A", reason="hc_moch_clip_jump")
                if int(session.state.samus_y) <= ceiling_y_px - clip_clear:
                    return True, int(getattr(session, "frame", f0)) - f0, f"mochtroid_clip_ok_a{a_pre}_d{ad_f}"

    _restore(session, snap_clip, frame_clip)
    if had_gravity:
        set_equipment_item_enabled(session, ram.GRAVITY_MASK, True, deadline=deadline)
    return False, int(getattr(session, "frame", f0)) - f0, "mochtroid_clip_failed"


def _botwoon_corridor_step(session: Any, *, direction: str, f: int, backed: bool) -> bool:
    """Smart corridor traversal for Botwoon Hallway breaking 3-tile C/D walls without jumping over crumbles."""
    st = session.state
    x, y = int(st.samus_x), int(st.samus_y)
    cd = _get_clipdata(session)
    if cd is None:
        _step(session, direction, reason="hc_bh_run_nocd")
        return False
    bx = max(1, min(cd.width - 2, x // 16))
    nx = bx + 1 if direction == "RIGHT" else bx - 1
    cor_bot = 5 if y <= 90 else (9 if y <= 158 else 13)
    b_top = int(cd.clip[cor_bot - 2, nx]) in (0xC, 0xD)
    b_mid = int(cd.clip[cor_bot - 1, nx]) in (0xC, 0xD)
    b_bot = int(cd.clip[cor_bot, nx]) in (0xC, 0xD)
    opp = "LEFT" if direction == "RIGHT" else "RIGHT"

    has_grav = bool(int(st.equipped_items) & ram.GRAVITY_MASK)
    if b_bot and not b_mid:
        too_close = ((x % 16 > 4) if direction == "RIGHT" else (x % 16 < 11)) if has_grav else ((x % 16 > 10) if direction == "RIGHT" else (x % 16 < 5))
        if too_close:
            _step(session, opp, reason="hc_bh_back")
            return True
        if backed:
            _step(session, direction, "L", reason="hc_bh_turn")
            return False
        _step(session, *(("L", "X") if f % 4 == 2 else ("L",)), reason="hc_bh_shoot_bot")
        return False
    if b_top and not b_mid:
        if has_grav:
            _step(session, *(("A", "X") if f % 8 == 4 else ("A",)), reason="hc_bh_shoot_top")
            return False
        too_close = (x % 16 > 10) if direction == "RIGHT" else (x % 16 < 5)
        if too_close:
            _step(session, opp, reason="hc_bh_back_top")
            return True
        if backed:
            _step(session, direction, "R", reason="hc_bh_turn_top")
            return False
        _step(session, *(("R", "X") if f % 4 == 2 else ("R",)), reason="hc_bh_shoot_top")
        return False
    if b_mid or b_bot or b_top:
        _step(session, *((direction, "X") if f % 4 == 0 else (direction,)), reason="hc_bh_shoot_mid")
        return False
    _step(session, direction, reason="hc_bh_run")
    return False


def solve_botwoon_hallway_mochtroid_clip(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Botwoon Hallway (``0xD617``) Mochtroid Ice Clip (``n1->n2`` and ``n2->n1``).

    Navigates through the upper/middle/lower corridors breaking ``0xC/0xD`` shot
    walls, lures Mochtroid #3 into the target crumble pit, executes
    :func:`perform_mochtroid_ice_clip` through the ``y=10`` (``n1->n2``) or
    ``y=6`` (``n2->n1``) crumble ceiling, and exits through the opposite door
    without SpeedBooster.
    """
    _ = jobs
    st0 = session.state
    if int(st0.room_id) != ROOM_BOTWOON_HALLWAY:
        return False, 0, "wrong_room"
    if not (int(st0.equipped_beams) & ram.ICE_BEAM_MASK):
        return False, 0, "missing_ice_beam"

    f0 = int(getattr(session, "frame", 0))
    going_right = (to_node == 2) or (from_node == 1) or (target_px[0] > int(st0.samus_x))
    has_grav = bool(int(st0.equipped_items) & ram.GRAVITY_MASK)
    n_jobs = max(1, min(4, int(jobs)))
    rom_path = _env_rom_path(session)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

    def _suitless_climb(
        goal_x: tuple[int, int],
        goal_y: tuple[int, int],
        guide: Sequence[tuple[int, int]],
        max_frames: int = 200,
    ) -> bool:
        spec = beam.BeamSpec(
            room=ROOM_BOTWOON_HALLWAY,
            guide=tuple(guide),
            chords=skills.WALL_JUMP_CHORDS,
            goal_x=goal_x,
            goal_y=goal_y,
            goal="region",
            chunk=2,
            width=96,
            per_cell=12,
            tube=95.0,
            max_frames=max_frames,
            jobs=n_jobs,
            rom_path=rom_path,
        )
        ok_b, _ = _beam_replay(session, spec, deadline=deadline)
        return ok_b

    if going_right:
        # 1. Traverse from n1 (138, 187) -> top corridor -> crumble (16..17, 6) -> mid corridor ->
        #    shaft 2 -> top corridor -> crumble (37..38, 6) into Mochtroid #3 chamber!
        backed = False
        for f in range(1100):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_BOTWOON_HALLWAY):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if x < 166 and y > 79:
                if not has_grav:
                    if not _suitless_climb(
                        (172, 220),
                        (55, 80),
                        ((x, y), (138, 130), (138, 80), (180, 75)),
                    ):
                        return False, int(getattr(session, "frame", f0)) - f0, "bh_suitless_shaft1_failed"
                    continue
                _step(
                    session,
                    *(("RIGHT", "A") if (int(st.vertical_direction) != 2 and y <= 78) else (("A",) if int(st.vertical_direction) != 2 else ())),
                    reason="hc_bh_up1",
                )
            elif y <= 84 and 262 <= x <= 284:
                _step(session, reason="hc_bh_crum1")
            elif y > 79 and 402 <= x <= 496:
                if not has_grav:
                    if not _suitless_climb(
                        (504, 550),
                        (55, 80),
                        ((x, y), (456, 135), (456, 80), (512, 75)),
                        max_frames=240,
                    ):
                        return False, int(getattr(session, "frame", f0)) - f0, "bh_suitless_shaft2_failed"
                    continue
                if y > 158:
                    _step(session, *(("LEFT", "A") if int(st.vertical_direction) != 2 else ("LEFT",)), reason="hc_bh_back_r9")
                else:
                    _step(session, *(("RIGHT", "A") if int(st.vertical_direction) != 2 else ("RIGHT",)), reason="hc_bh_up2")
            elif y <= 84 and 596 <= x <= 618:
                _step(session, reason="hc_bh_crum2")
            elif 85 <= y <= 155 and x >= 592:
                if not has_grav and x < 636:
                    _step(session, *(("RIGHT", "A") if (y >= 134 and int(st.vertical_direction) != 2) else ("RIGHT",)), reason="hc_bh_clear_cr37_r")
                    continue
                if y >= 96:
                    break
                _step(session, "RIGHT", reason="hc_bh_fall_cr2_r")
            else:
                backed = _botwoon_corridor_step(session, direction="RIGHT", f=f, backed=backed)

        # 2. Drop down (41..42, 10) WITH Mochtroid #3 and position under (44..47, 10) crumble ceiling (x=724..740).
        for _ in range(420):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_BOTWOON_HALLWAY):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            m3s = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == 3]
            m3 = m3s[0] if m3s else None
            if sy >= 195 and sx >= 722 and (m3 is None or m3.y >= 170):
                break
            if sy < 180:
                if not has_grav and 592 <= sx <= 638:
                    _step(session, *(("RIGHT", "A") if int(st.vertical_direction) != 2 else ("RIGHT",)), reason="hc_bh_hop_cr37")
                elif m3 is not None and m3.x < 636 and sx >= 640:
                    _step(session, reason="hc_bh_wait_m3_top_r")
                else:
                    _step(session, *(("RIGHT",) if sx < 666 else ()), reason="hc_bh_crum3")
            elif m3 is not None and m3.y < 170:
                dx = ("RIGHT",) if sx < 668 else (("LEFT",) if sx > 676 else ())
                _step(session, *dx, reason="hc_bh_wait_m3_drop_r")
            else:
                _step(session, "RIGHT", reason="hc_bh_to_clip_r")

        # 3. Clip up through y=10 crumble blocks (y=160) using Mochtroid #3!
        ok_clip, _, det_clip = perform_mochtroid_ice_clip(
            session,
            ceiling_y_px=160,
            crouch_x_range=(714, 744),
            mochtroid_slots=frozenset({3}),
            max_frames=540,
            deadline=deadline,
        )
        if not ok_clip:
            return False, int(getattr(session, "frame", f0)) - f0, f"bh_r_{det_clip}"

        # 4. Mid-air shatter col 48 shot blocks BEFORE touching (44..47, 10) crumble floor,
        #    then dash over pit cols 54..57 and enter n2 (1016, 136)!
        for f in range(26):
            cd_48 = _get_clipdata(session)
            if cd_48 is not None and all(int(cd_48.clip[r, 48]) == 0 for r in (7, 8, 9)):
                break
            if f in (0, 1, 2):
                _step(session, *(("RIGHT", "R", "A", "X") if f == 1 else ("RIGHT", "R", "A")), reason="hc_bh_air_r7")
            elif f in (6, 7, 8):
                _step(session, *(("RIGHT", "A", "X") if f == 7 else ("RIGHT", "A")), reason="hc_bh_air_r8")
            elif f in (12, 13, 14):
                _step(session, *(("RIGHT", "R", "A", "X") if f == 13 else ("RIGHT", "R", "A")), reason="hc_bh_air_r7b")
            else:
                _step(session, "RIGHT", "A", reason="hc_bh_air_hold")
        for f in range(420):
            if _left_room(session, ROOM_BOTWOON_HALLWAY):
                return True, int(getattr(session, "frame", f0)) - f0, "bh_mochtroid_n1_to_n2_ok"
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_BOTWOON_HALLWAY, allow_door_exit=True):
                break
            st = session.state
            x, y = int(st.samus_x), int(st.samus_y)
            if 848 <= x <= 944:
                if y > 158:
                    if not has_grav:
                        if not _suitless_climb(
                            (936, 984),
                            (118, 146),
                            ((x, y), (890, 172), (944, 139)),
                            max_frames=180,
                        ):
                            break
                        continue
                    _step(session, *(("RIGHT", "A") if int(st.vertical_direction) != 2 else ("RIGHT",)), reason="hc_bh_pit_out_r")
                else:
                    _step(session, *(("RIGHT", "B", "A") if int(st.vertical_direction) != 2 else ("RIGHT", "B")), reason="hc_bh_pit_jump_r")
            else:
                _step(session, *(("RIGHT", "B", "X") if f % 6 == 0 else ("RIGHT", "B")), reason="hc_bh_door_n2")
        entered = _ensure_goal_door_entered(session, ROOM_BOTWOON_HALLWAY, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "bh_mochtroid_n1_to_n2_ok" if entered else "bh_n2_door_miss"

    # Reverse n2 -> n1:
    # 1. Pre-clear permanent shot walls col 25 & col 20 BEFORE fetching Mochtroid #3,
    #    climb shaft 2 -> crumble (37..38, 6) -> drop Mochtroid #3 down (41..42, 10) ->
    #    lift Mochtroid #3 up shaft 2 (m3.y <= 156) -> lead left (0 shots!) to (268, 139)!
    stage = "preclear_left"
    backed = False
    for f in range(3200):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_BOTWOON_HALLWAY):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if stage == "preclear_left":
            if x <= 296 and 112 <= y <= 156:
                stage = "back_to_shaft2"
                continue
            if 852 <= x <= 952:
                if y > 158:
                    if not has_grav:
                        if not _suitless_climb(
                            (808, 852),
                            (118, 146),
                            ((x, y), (890, 172), (836, 139)),
                            max_frames=180,
                        ):
                            return False, int(getattr(session, "frame", f0)) - f0, "bh_suitless_pit_l_failed"
                        continue
                    _step(session, *(("LEFT", "A") if int(st.vertical_direction) != 2 else ("LEFT",)), reason="hc_bh_pit_out_l")
                else:
                    _step(session, *(("LEFT", "B", "A") if int(st.vertical_direction) != 2 else ("LEFT", "B")), reason="hc_bh_pit_jump_l")
            elif 96 <= y <= 158 and 710 <= x <= 756:
                _step(session, reason="hc_bh_cr_l1")
            elif y > 148 and 416 <= x <= 496:
                if not has_grav:
                    if not _suitless_climb(
                        (372, 418),
                        (118, 152),
                        ((x, y), (456, 176), (420, 148), (392, 139)),
                        max_frames=240,
                    ):
                        return False, int(getattr(session, "frame", f0)) - f0, "bh_suitless_pre_r9_failed"
                    continue
                _step(session, *(("LEFT", "A") if int(st.vertical_direction) != 2 else ("LEFT",)), reason="hc_bh_pre_r9")
            else:
                backed = _botwoon_corridor_step(session, direction="LEFT", f=f, backed=backed)
        elif stage == "back_to_shaft2":
            if y <= 84 and x >= 500:
                stage = "to_m3"
                continue
            if 402 <= x <= 496 and y > 79:
                if not has_grav:
                    if not _suitless_climb(
                        (504, 550),
                        (55, 80),
                        ((x, y), (456, 135), (456, 80), (512, 75)),
                        max_frames=240,
                    ):
                        return False, int(getattr(session, "frame", f0)) - f0, "bh_suitless_back_s2_failed"
                    continue
                if y > 158:
                    _step(session, *(("LEFT", "A") if int(st.vertical_direction) != 2 else ("LEFT",)), reason="hc_bh_l_r9")
                else:
                    _step(session, *(("RIGHT", "A") if int(st.vertical_direction) != 2 else ("RIGHT",)), reason="hc_bh_l_r3")
            else:
                _step(session, "RIGHT", reason="hc_bh_back_r")
        elif stage == "to_m3":
            if 85 <= y <= 155 and x >= 592:
                if not has_grav and x < 636:
                    _step(session, *(("RIGHT", "A") if (y >= 134 and int(st.vertical_direction) != 2) else ("RIGHT",)), reason="hc_bh_clear_cr37_l")
                    continue
                if y >= 96:
                    stage = "drop_m3"
                    continue
                _step(session, "RIGHT", reason="hc_bh_fall_cr2_l")
                continue
            if y <= 84 and 596 <= x <= 618:
                _step(session, reason="hc_bh_l_cr2")
            else:
                backed = _botwoon_corridor_step(session, direction="RIGHT", f=f, backed=backed)
        elif stage == "drop_m3":
            m3s = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == 3]
            m3 = m3s[0] if m3s else None
            if y >= 188 and (m3 is None or m3.y >= 170):
                stage = "lead_m3_left"
                continue
            if y < 180:
                if x < 640:
                    if not has_grav and 592 <= x <= 638:
                        _step(session, *(("RIGHT", "A") if int(st.vertical_direction) != 2 else ("RIGHT",)), reason="hc_bh_hop37_l")
                    else:
                        _step(session, "RIGHT", reason="hc_bh_to640")
                elif m3 is not None and m3.x < 636:
                    _step(session, reason="hc_bh_wait_m3_top")
                elif x < 668:
                    _step(session, "RIGHT", reason="hc_bh_to668")
                else:
                    _step(session, reason="hc_bh_cr3_l")
            else:
                dx = ("RIGHT",) if x < 668 else (("LEFT",) if x > 676 else ())
                _step(session, *dx, reason="hc_bh_wait_m3_drop")
        elif stage == "lead_m3_left":
            m3s = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == 3]
            m3 = m3s[0] if m3s else None
            if 260 <= x <= 280 and 112 <= y <= 156 and (m3 is None or (abs(m3.x - x) <= 45 and m3.y <= 158)):
                break
            cd_l = _get_clipdata(session)
            if 580 <= x <= 624 and y >= 170 and cd_l is not None and any(int(cd_l.clip[r, 36]) in (0xC, 0xD) for r in (11, 12, 13)):
                backed = _botwoon_corridor_step(session, direction="LEFT", f=f, backed=backed)
                continue
            if m3 is not None and m3.x - x > 55 and not (416 <= x <= 496):
                _step(session, reason="hc_bh_wait_m3_follow")
                continue
            if 416 <= x <= 496:
                if m3 is not None and m3.x > 475:
                    dx = ("LEFT",) if x > 455 else (("RIGHT",) if x < 440 else ())
                    _step(session, *dx, reason="hc_bh_wait_m3_s2")
                elif m3 is not None and m3.y > 156:
                    dx = ("LEFT",) if x > 446 else (("RIGHT",) if x < 432 else ())
                    _step(session, *((*dx, "A") if int(st.vertical_direction) != 2 else dx), reason="hc_bh_lift_m3")
                else:
                    if not has_grav and y > 148:
                        if not _suitless_climb(
                            (372, 412),
                            (118, 146),
                            ((x, y), (456, 170), (396, 139)),
                            max_frames=180,
                        ):
                            return False, int(getattr(session, "frame", f0)) - f0, "bh_suitless_m3_r9_failed"
                        continue
                    _step(session, *(("LEFT", "A") if int(st.vertical_direction) != 2 else ("LEFT",)), reason="hc_bh_up_r9_l")
            elif x <= 274 and 112 <= y <= 156:
                _step(session, reason="hc_bh_wait_m3_end")
            else:
                _step(session, "LEFT", reason="hc_bh_walk_m3_l")

    # 2. Clip up through y=6 crumble blocks at cols 16..17 (x=256..287, y=96) using Mochtroid #3!
    ok_clip, _, det_clip = perform_mochtroid_ice_clip(
        session,
        ceiling_y_px=96,
        crouch_x_range=(260, 280),
        mochtroid_slots=frozenset({3}),
        max_frames=360,
        deadline=deadline,
    )
    if not ok_clip:
        return False, int(getattr(session, "frame", f0)) - f0, f"bh_l_{det_clip}"

    # 3. Mid-air shatter col 15 (f=0 breaks r3+r4, then after Ice cooldown breaks r5 right at f=17
    #    BEFORE (16, 6) crumbles at f=19!), then dash LEFT straight through col 15 -> drop into n1!
    for f in range(22):
        cd_15 = _get_clipdata(session)
        if cd_15 is not None and all(int(cd_15.clip[r, 15]) == 0 for r in (3, 4, 5)):
            break
        if f == 0:
            _step(session, "LEFT", "R", "A", "X", reason="hc_bh_air15_r34")
        elif f >= 10 and cd_15 is not None and int(cd_15.clip[5, 15]) != 0:
            _step(session, *(("LEFT", "L", "X") if f % 2 == 0 else ("LEFT", "L")), reason="hc_bh_air15_r5")
        else:
            _step(session, "LEFT", "L", "A", reason="hc_bh_air15_wait")
    for f in range(360):
        if _left_room(session, ROOM_BOTWOON_HALLWAY):
            return True, int(getattr(session, "frame", f0)) - f0, "bh_mochtroid_n2_to_n1_ok"
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_BOTWOON_HALLWAY, allow_door_exit=True):
            break
        st = session.state
        if int(st.samus_x) > 148:
            _step(session, "LEFT", "B", reason="hc_bh_dash_n1")
        elif int(st.samus_x) < 118:
            _step(session, "RIGHT", reason="hc_bh_to_n1_r")
        else:
            # Open n1 bottom door cap if closed (shoot DOWN), then drop through!
            _step(session, *(("DOWN", "X") if f % 6 == 0 else ("DOWN",)), reason="hc_bh_drop_n1")
    return _left_room(session, ROOM_BOTWOON_HALLWAY), int(getattr(session, "frame", f0)) - f0, "bh_n1_door_miss"


def perform_snail_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    wait_x: int | None = None,
    max_frames: int = 3600,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Generalized Yard (Snail ``0xDBBF``) step / climb primitive (``canSnailClimb``).

    Faces the approaching Snail so it retracts harmlessly into its shell (solid
    platform even without Ice Beam!), hops onto its shell (or freezes it when Ice
    Beam is equipped), and jumps/climbs toward ``target_px``.
    """
    st0 = session.state
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    has_ice = bool(int(st0.equipped_beams) & ram.ICE_BEAM_MASK)
    if has_ice:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

    hold_x = wait_x if wait_x is not None else int(st0.samus_x)
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if _left_room(session, start_room):
            return True, int(getattr(session, "frame", f0)) - f0, "snail_climb_exited"
        if not _alive(session, start_room, allow_door_exit=True):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"

        st = session.state
        if math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 28.0:
            return True, int(getattr(session, "frame", f0)) - f0, "snail_climb_reached"

        w = _get_ram(session)
        snails = [e for e in enemies_from_ram(w) if e.enemy_id == ENEMY_YARD_SNAIL]
        near = min(
            snails,
            key=lambda e: math.hypot(e.x - int(st.samus_x), e.y - int(st.samus_y)),
        ) if snails else None

        if near is not None and math.hypot(near.x - int(st.samus_x), near.y - int(st.samus_y)) <= 84.0:
            # Face the Snail so it hides in its shell (safe platform!).
            face = "RIGHT" if near.x >= int(st.samus_x) else "LEFT"
            on_snail = (
                int(st.vertical_direction) == 0
                and abs(int(st.samus_x) - near.x) <= 22
                and int(st.samus_y) < near.y - 12
            )
            if on_snail:
                # Launch toward target_px from on top of the Snail!
                tx_dir = "RIGHT" if target_px[0] > int(st.samus_x) + 6 else ("LEFT" if target_px[0] < int(st.samus_x) - 6 else None)
                for _ in range(42):
                    if _left_room(session, start_room):
                        return True, int(getattr(session, "frame", f0)) - f0, "snail_step_door_ok"
                    cur = session.state
                    if math.hypot(int(cur.samus_x) - target_px[0], int(cur.samus_y) - target_px[1]) <= 28.0:
                        return True, int(getattr(session, "frame", f0)) - f0, "snail_step_target_ok"
                    dx_b = ("RIGHT",) if target_px[0] > int(cur.samus_x) + 4 else (("LEFT",) if target_px[0] < int(cur.samus_x) - 4 else ())
                    _step(session, *dx_b, "A", reason="hc_snail_launch")
                continue

            if near.y <= int(st.samus_y) + 28 and abs(near.x - target_px[0]) <= 64:
                # Optionally freeze with Ice Beam or face it and hop onto its shell.
                if has_ice and near.freeze_timer == 0 and projectile_count_from_ram(w) == 0:
                    _step(session, face, "X", reason="hc_snail_freeze")
                else:
                    need_hop = int(st.vertical_direction) != 2 and int(st.samus_y) >= near.y - 24
                    _step(session, *((face, "A") if need_hop else (face,)), reason="hc_snail_mount")
                continue
            _step(session, face, reason="hc_snail_face")
            continue

        # Hold near waiting ledge while Snail patrols into range.
        if abs(int(st.samus_x) - hold_x) > 10 and int(st.vertical_direction) == 0:
            _step(session, "RIGHT" if int(st.samus_x) < hold_x else "LEFT", reason="hc_snail_hold")
        else:
            _step(session, reason="hc_snail_wait")

    return False, int(getattr(session, "frame", f0)) - f0, "snail_climb_timeout"


def solve_aqueduct_snail_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Aqueduct (``0xD5A7``) Top Door Snail Step / Snail Climb (``n9->n6``).

    Suitless Top Door Snailstep verified on real ROM:
    1. Hold calmly on ``n9`` (``x~165, y=155``) facing away while global Snail #0
       (``0xDBBF``) patrols around the ceiling onto the ``r8`` pedestal directly
       below ``n6`` (``124 <= s0.x <= 146, 112 <= s0.y <= 128``).
    2. Face LEFT so Snail #0 retracts harmlessly into its solid shell on ``r8``.
    3. Hop onto ``r8``, shoot UP to open the ``n6`` top door cap (``r2``), mount
       Snail #0's shell (``y <= 100``), and perform a pure vertical jump straight
       into ``n6``.
    """
    _ = (from_node, to_node)
    if int(session.state.room_id) != ROOM_AQUEDUCT:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))

    # Position on the n9 ledge directly below Top Door n6 (x~165, y=155).
    if int(session.state.samus_y) > 175 or int(session.state.samus_x) > 260:
        r_nav = reactive_nav.run_reactive_nav(
            session,
            (165, 155),
            goal_kind="region",
            goal_radius_px=32.0,
            max_frames=900,
            restore_on_fail=False,
            deadline=deadline,
        )
        if not r_nav.reached and int(session.state.samus_y) > 220:
            return False, int(getattr(session, "frame", f0)) - f0, "aqueduct_n9_approach_failed"

    _wait_grounded(session, max_frames=140, deadline=deadline)
    if int(session.state.samus_y) < 140:
        for _ in range(45):
            if int(session.state.samus_x) >= 165:
                break
            _step(session, "RIGHT", reason="hc_aq_drop_n9")
        _wait_grounded(session, max_frames=140, deadline=deadline)

    # Wait on n9 facing right until Snail #0 crawls onto the r8 pedestal (124..146, 112..128).
    s0_ready = False
    for _ in range(3200):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_AQUEDUCT):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        s0s = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == 0 and e.enemy_id == ENEMY_YARD_SNAIL]
        if s0s and 124 <= s0s[0].x <= 146 and 112 <= s0s[0].y <= 128:
            s0_ready = True
            break
        _step(session, reason="hc_aq_wait_s0")

    if not s0_ready:
        ok_gen, _, det_gen = perform_snail_climb(session, (136, 16), wait_x=165, max_frames=900, deadline=deadline)
        if not ok_gen:
            return False, int(getattr(session, "frame", f0)) - f0, f"aqueduct_{det_gen}"

    # Face LEFT so Snail #0 hides in its shell right on r8, then open n6, mount shell & enter!
    for _ in range(6):
        _step(session, "LEFT", reason="hc_aq_face_s0")
    if lock_color and lock_color.lower() not in ("blue", "open", "none"):
        skills.open_locked_door_at_cap(session, target_px, lock_color, deadline=deadline)
    else:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)

    for f in range(360):
        if _left_room(session, ROOM_AQUEDUCT):
            return True, int(getattr(session, "frame", f0)) - f0, "aqueduct_snail_n6_ok"
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_AQUEDUCT, allow_door_exit=True):
            break
        st = session.state
        s0s = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == 0 and e.enemy_id == ENEMY_YARD_SNAIL]
        s0x = s0s[0].x if s0s else 132
        cd = _get_clipdata(session)
        r2_open = cd is not None and int(cd.clip[2, 7]) == 0
        if int(st.samus_y) > 118:
            _step(session, *(("LEFT", "A") if int(st.vertical_direction) != 2 else ("LEFT",)), reason="hc_aq_hop_r8")
        elif not r2_open:
            dx = ("LEFT",) if int(st.samus_x) > 144 else (("RIGHT",) if int(st.samus_x) < 124 else ())
            _step(session, *((*dx, "UP", "A", "X") if f % 6 == 0 else (*dx, "UP", "A")), reason="hc_aq_open_r2")
        elif int(st.vertical_direction) == 0 and int(st.samus_y) <= 100:
            # Pure vertical non-spin jump from Snail #0's shell (full y_radius=21 reach!).
            _step(session, "A", reason="hc_aq_jump_n6")
        elif int(st.vertical_direction) == 1:
            dx = ("LEFT",) if int(st.samus_x) > 144 else (("RIGHT",) if int(st.samus_x) < 122 else ())
            _step(session, *dx, "A", reason="hc_aq_rise_n6")
        else:
            dx = ("LEFT",) if int(st.samus_x) > s0x + 2 else (("RIGHT",) if int(st.samus_x) < s0x - 2 else ())
            _step(session, *((*dx, "A") if int(st.vertical_direction) == 0 else dx), reason="hc_aq_mount_s0")

    entered = _ensure_goal_door_entered(session, ROOM_AQUEDUCT, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "aqueduct_snail_n6_ok" if entered else "aqueduct_n6_door_miss"


def solve_double_chamber_kamer_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Double Chamber (``0xADAD``) Walljump Climb Using the Kamer (``n2->n1``).

    Works with Varia ONLY (zero movement items, zero HiJump/SpaceJump):
    1. Walk under Kamer #2 (``x=136``) to trigger its downward descent to ``y>=224``.
    2. Run back to the left wall (``x<=72``).
    3. Fastcore parallel beam search with ``WALL_JUMP_CHORDS`` climbs the left wall,
       lands/kicks off Kamer #2 (dodging Fune fireballs), and lands on the ``n1``
       top-left door ledge (``x<=72, y<=150``), then enters ``n1``.
    """
    if int(session.state.room_id) != ROOM_DOUBLE_CHAMBER:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))

    # 1. Walk under first Kamer (slot 2, x=136) so it drops low enough to reach.
    for _ in range(180):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        k2s = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == 2 and e.enemy_id == ENEMY_KAMER]
        if k2s and k2s[0].y >= 224:
            break
        if int(session.state.samus_x) < 136:
            _step(session, "RIGHT", "B", reason="hc_dc_under_k2")
        elif int(session.state.samus_x) > 144:
            _step(session, "LEFT", reason="hc_dc_center_k2")
        else:
            _step(session, reason="hc_dc_wait_k2")

    # 2. Run back to left wall approach band.
    for _ in range(60):
        if int(session.state.samus_x) <= 72:
            break
        _step(session, "LEFT", "B", reason="hc_dc_to_wall")

    # 3. Parallel fastcore wall-jump climb up left wall -> Kamer #2 -> n1 ledge!
    spec = beam.BeamSpec(
        room=ROOM_DOUBLE_CHAMBER,
        guide=(
            (int(session.state.samus_x), int(session.state.samus_y)),
            (48, 360),
            (48, 280),
            (136, 200),
            (84, 142),
            (36, 136),
        ),
        chords=skills.WALL_JUMP_CHORDS,
        goal_x=(0, 62),
        goal_y=(108, 144),
        goal="region",
        chunk=4,
        width=96,
        per_cell=16,
        tube=100.0,
        max_frames=390,
        jobs=max(1, min(4, int(jobs))),
        rom_path=_env_rom_path(session),
    )
    ok_b, _ = _beam_replay(session, spec, deadline=deadline)
    if not ok_b:
        return False, int(getattr(session, "frame", f0)) - f0, "dc_kamer_beam_no_hit"

    entered = _ensure_goal_door_entered(session, ROOM_DOUBLE_CHAMBER, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "dc_kamer_n2_to_n1_ok" if entered else "dc_n1_door_miss"


def solve_double_chamber(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Double Chamber (``0xADAD``) full solver across ``n1/n2/n3/n4`` edges.

    With Morph + Bombs (all Hard bank loadouts ``early, ice, speed, suitless``):
    - Uses fast deterministic mid-IBJ Power Bomb (at ``y<=295`` to clear Funes
      #0/#1 and Kamers without knockback) + vertical IBJ across ``n1``, ``n2``,
      ``n4`` (Middle Ledge + ``col 26`` shot wall), and Gap 2 (jumping over
      ``cols 45..48`` crumbles to stay above ``r24`` + ``jump_into=True`` IBJ
      off ``r23`` spikes at ``x=620`` / ``x=896``).
    - Without Morph + Bombs (Varia-only), falls back to
      :func:`solve_double_chamber_kamer_climb` for ``n2->n1``.
    """
    if int(session.state.room_id) != ROOM_DOUBLE_CHAMBER:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    st0 = session.state
    has_bombs = bool(st0.morph_ball) and bool(int(st0.equipped_items) & ram.BOMBS_MASK)
    if not has_bombs:
        if (from_node == 2 and to_node == 1) or (to_node == 1 and int(st0.samus_y) > 220):
            return solve_double_chamber_kamer_climb(
                session, target_px, lock_color=lock_color, deadline=deadline, jobs=jobs,
            )
        return False, 0, "dc_missing_morph_or_bombs"

    want_node = to_node
    if want_node is None:
        if goal_kind == "item" or (416 <= target_px[0] <= 608 and target_px[1] <= 200):
            want_node = 4
        elif target_px[0] >= 800:
            want_node = 3
        elif target_px[1] <= 220:
            want_node = 1
        else:
            return False, 0, "dc_unhandled_target"

    def _pb_mid_ibj(
        target_y: int,
        target_x: int,
        *,
        pb_y: int | None = 295,
        stop_pred: Callable[[], bool] | None = None,
    ) -> tuple[bool, str]:
        if pb_y is not None and int(session.state.power_bombs) > 0 and int(session.state.samus_y) > pb_y + 16:
            ok_p, _, _ = perform_vertical_ibj(
                session,
                target_y=pb_y,
                target_x=target_x,
                x_tol=3,
                max_frames=700,
                top_steer_dir=None,
                deadline=deadline,
            )
            if ok_p:
                for _ in range(70):
                    if _deadline_exceeded(deadline) or not bomb_slots_from_ram(_get_ram(session)):
                        break
                    _step(session, reason="hc_dc_pb_drain")
                skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=20)
                pb0 = int(session.state.power_bombs)
                for f in range(18):
                    _step(session, *(("X",) if f % 2 == 0 else ()), reason="hc_dc_pb_lay")
                    if int(session.state.power_bombs) < pb0:
                        break
                skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
                for _ in range(145):
                    if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                        break
                    cx = int(session.state.samus_x)
                    dx = ("RIGHT",) if cx < target_x - 2 else (("LEFT",) if cx > target_x + 2 else ())
                    _step(session, *dx, reason="hc_dc_pb_wait")
        ok_u, _, det_u = perform_vertical_ibj(
            session,
            target_y=target_y,
            target_x=target_x,
            x_tol=1,
            max_frames=1100,
            top_steer_dir=None,
            stop_pred=stop_pred,
            deadline=deadline,
        )
        return ok_u, det_u

    def _drop_to_r29() -> bool:
        st = session.state
        x, y = int(st.samus_x), int(st.samus_y)
        if y >= 220 and x <= 430:
            _wait_grounded(session, max_frames=90, deadline=deadline)
            return True
        if skills._is_morphed_state(st):
            skills._stand_up(session, max_frames=24)
        if x <= 112 and y <= 200:
            # Drop right off n1 ledge onto main floor r29.
            for _ in range(140):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                    return False
                if int(session.state.samus_y) >= 380:
                    break
                _step(session, "RIGHT", reason="hc_dc_drop_n1")
            _wait_grounded(session, max_frames=90, deadline=deadline)
            return True
        if 410 <= x <= 616 and y <= 200:
            # Break col 26 shot wall from Middle Ledge, then drop left onto r29.
            skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
            for f in range(200):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                    return False
                cur = session.state
                if int(cur.samus_x) <= 395 and int(cur.samus_y) >= 220:
                    break
                cd = _get_clipdata(session)
                c26_any = cd is not None and any(int(cd.clip[r, 26]) in (0xC, 0xD) for r in (6, 7, 8, 9))
                if c26_any and int(cur.samus_x) <= 468:
                    if cd is not None and int(cd.clip[9, 26]) != 0 and int(cd.clip[8, 26]) == 0:
                        _step(session, *(("LEFT", "L", "X") if f % 4 == 2 else ("LEFT", "L")), reason="hc_dc_s26_bot")
                    else:
                        _step(session, *(("LEFT", "X") if f % 4 == 0 else ("LEFT",)), reason="hc_dc_s26")
                else:
                    _step(session, "LEFT", reason="hc_dc_drop_mid")
            _wait_grounded(session, max_frames=110, deadline=deadline)
            return int(session.state.samus_x) <= 430 and int(session.state.samus_y) >= 220
        return False

    def _climb_r29_to_mid() -> bool:
        _walk_to_x(session, 408, tol=2, dash=True, stop_clean=True, max_frames=240, deadline=deadline)
        # 1. Open left-facing Blue Gate at col 26 (switch at r5 col 25) if closed!
        cd0 = _get_clipdata(session)
        gate_closed = cd0 is not None and any(int(cd0.clip[r, 26]) != 0 for r in (6, 7, 8, 9))
        if gate_closed:
            ok_g, _ = _pb_mid_ibj(130, 408, pb_y=295)
            if not ok_g:
                return False
            # Mid-air unmorph (UP on f=0,2,4,6) and shoot UP+X straight into Blue Gate switch (25, 5)!
            for f in range(60):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                    return False
                if f in (0, 2, 4, 6):
                    _step(session, "UP", reason="hc_dc_gate_unm")
                elif f in (1, 3, 5, 7):
                    _step(session, reason="hc_dc_gate_rel")
                else:
                    _step(session, *(("UP", "X") if f % 4 == 0 else ("UP",)), reason="hc_dc_gate_shot")
            for _ in range(45):
                cd_g = _get_clipdata(session)
                if cd_g is not None and all(int(cd_g.clip[r, 26]) == 0 for r in (6, 7, 8, 9)):
                    break
                _step(session, reason="hc_dc_gate_anim")
            _wait_grounded(session, max_frames=90, deadline=deadline)
            _walk_to_x(session, 408, tol=2, dash=True, stop_clean=True, max_frames=120, deadline=deadline)

        # 2. IBJ straight up x=408 (Fune #1 already cleared if PB was used!) and roll RIGHT through open gate!
        ok_u, _ = _pb_mid_ibj(124, 408, pb_y=None if gate_closed else 295)
        if not ok_u:
            return False
        for _ in range(70):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                return False
            cur = session.state
            if int(cur.samus_x) >= 452 and int(cur.samus_y) <= 156 and int(cur.vertical_direction) == 0:
                return True
            if int(cur.samus_y) > 175:
                ok_r, _ = _pb_mid_ibj(120, 408, pb_y=None)
                if not ok_r:
                    return False
                continue
            _step(session, "RIGHT", reason="hc_dc_roll_mid")
        return int(session.state.samus_x) >= 432 and int(session.state.samus_y) <= 165

    def _cross_gap2_left() -> bool:
        if skills._is_morphed_state(session.state):
            skills._stand_up(session, max_frames=24)
        use_b = not bool(int(session.state.equipped_items) & ram.SPEED_BOOSTER_MASK)
        for _ in range(320):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                return False
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if x <= 628 and 320 <= y <= 380 and int(cur.vertical_direction) == 0:
                break
            if y > 385:
                return False
            jump_w = (710 <= x <= 824) and int(cur.vertical_direction) != 2
            btns = ("LEFT", "B", "A") if (use_b and jump_w) else (("LEFT", "A") if jump_w else (("LEFT", "B") if use_b else ("LEFT",)))
            _step(session, *btns, reason="hc_dc_g2_left")
        has_sb = bool(int(session.state.equipped_items) & ram.SPRING_BALL_MASK)
        has_hj = bool(int(session.state.equipped_items) & ram.HI_JUMP_MASK)
        ok_u, _, _ = perform_vertical_ibj(
            session,
            target_y=124,
            target_x=620,
            x_tol=2,
            jump_into=not has_sb,
            jump_hold_frames=6 if has_hj else 14,
            max_frames=1050,
            top_steer_dir=None,
            deadline=deadline,
        )
        if not ok_u:
            return False
        for _ in range(60):
            if int(session.state.samus_x) <= 584 and int(session.state.samus_y) <= 156 and int(session.state.vertical_direction) == 0:
                return True
            _step(session, "LEFT", reason="hc_dc_g2_land_mid")
        return int(session.state.samus_x) <= 604 and int(session.state.samus_y) <= 165

    def _cross_gap2_right() -> bool:
        if skills._is_morphed_state(session.state):
            skills._stand_up(session, max_frames=24)
        use_b = not bool(int(session.state.equipped_items) & ram.SPEED_BOOSTER_MASK)
        # Drop cleanly onto r23 left side (x~640, y>=340) first when SpeedBooster is equipped so crumbles 45..48 are jumped from ground!
        if not use_b and int(session.state.samus_y) < 300:
            for _ in range(180):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                    return False
                cur = session.state
                if int(cur.samus_y) >= 340 and int(cur.vertical_direction) == 0:
                    break
                _step(session, *(("RIGHT",) if int(cur.samus_x) < 645 else ()), reason="hc_dc_g2_drop_r23")
        for _ in range(320):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                return False
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if x >= 886 and 320 <= y <= 380 and int(cur.vertical_direction) == 0:
                break
            if y > 385:
                return False
            jump_w = (685 <= x <= 790) and int(cur.vertical_direction) != 2
            btns = ("RIGHT", "B", "A") if (use_b and jump_w) else (("RIGHT", "A") if jump_w else (("RIGHT", "B") if use_b else ("RIGHT",)))
            _step(session, *btns, reason="hc_dc_g2_right")
        has_sb = bool(int(session.state.equipped_items) & ram.SPRING_BALL_MASK)
        has_hj = bool(int(session.state.equipped_items) & ram.HI_JUMP_MASK)
        snap_g2r, frame_g2r = _snapshot(session)
        ok_u = False
        for ji, jh in ((not has_sb, 6 if has_hj else 14), (True, 10), (False, 0)):
            if _deadline_exceeded(deadline):
                break
            _restore(session, snap_g2r, frame_g2r)
            ok_u, _, _ = perform_vertical_ibj(
                session,
                target_y=124,
                target_x=896,
                x_tol=2,
                jump_into=ji,
                jump_hold_frames=jh,
                max_frames=1050,
                top_steer_dir=None,
                deadline=deadline,
            )
            if ok_u:
                break
        if not ok_u:
            _restore(session, snap_g2r, frame_g2r)
            return False
        for _ in range(60):
            if int(session.state.samus_x) >= 928 and int(session.state.samus_y) <= 156 and int(session.state.vertical_direction) == 0:
                return True
            _step(session, "RIGHT", reason="hc_dc_g2_land_n3")
        return int(session.state.samus_x) >= 916 and int(session.state.samus_y) <= 165

    # Normalize starting zone based on live position and goal node.
    if want_node == 1:
        if int(session.state.samus_x) >= 860 and int(session.state.samus_y) <= 200:
            # Cleanest n3 -> n1 route: drop through cols 45..48 crumbles to r29 -> morph left through r28 tunnel!
            if skills._is_morphed_state(session.state):
                skills._stand_up(session, max_frames=24)
            for _ in range(280):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                    return False, int(getattr(session, "frame", f0)) - f0, "aborted"
                cur = session.state
                if int(cur.samus_y) >= 440:
                    break
                if 720 <= int(cur.samus_x) <= 780 and int(cur.samus_y) >= 330:
                    _step(session, reason="hc_dc_crum_wait")
                else:
                    _step(session, "LEFT", "B", reason="hc_dc_to_crum")
            skills._morph_down(session, max_frames=36)
            for _ in range(380):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                    return False, int(getattr(session, "frame", f0)) - f0, "aborted"
                if int(session.state.samus_x) <= 104:
                    break
                _step(session, "LEFT", reason="hc_dc_r28_tun")
        elif int(session.state.samus_y) <= 200 and int(session.state.samus_x) >= 400:
            if not _drop_to_r29():
                return False, int(getattr(session, "frame", f0)) - f0, "dc_mid_drop_failed"
        _walk_to_x(session, 96, tol=2, dash=True, stop_clean=True, max_frames=240, deadline=deadline)
        ok1, det1 = _pb_mid_ibj(128, 96, pb_y=295)
        if not ok1:
            return False, int(getattr(session, "frame", f0)) - f0, f"dc_n1_ibj_{det1}"
        for _ in range(60):
            if int(session.state.samus_x) <= 64 and int(session.state.samus_y) <= 156 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="hc_dc_land_n1")
        skills._stand_up(session, max_frames=24)
        entered = _ensure_goal_door_entered(session, ROOM_DOUBLE_CHAMBER, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "dc_ibj_to_n1_ok" if entered else "dc_n1_door_miss"

    if want_node == 4:
        ib0 = item_bits_snapshot(session.env)
        x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
        if x0 >= 860 and y0 <= 200:
            if not _cross_gap2_left():
                return False, int(getattr(session, "frame", f0)) - f0, "dc_n3_to_n4_failed"
        elif x0 <= 112 and y0 <= 200:
            if not _drop_to_r29() or not _climb_r29_to_mid():
                return False, int(getattr(session, "frame", f0)) - f0, "dc_n1_to_n4_failed"
        elif y0 > 200:
            if not _climb_r29_to_mid():
                return False, int(getattr(session, "frame", f0)) - f0, "dc_n2_to_n4_failed"
        # Collect n4 item at (504, 152).
        for f in range(180):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_DOUBLE_CHAMBER):
                break
            if item_bits_snapshot(session.env) != ib0:
                return True, int(getattr(session, "frame", f0)) - f0, "dc_item_n4_ok"
            cx = int(session.state.samus_x)
            if abs(cx - 504) <= 12 and f >= 60:
                if skills._is_morphed_state(session.state):
                    skills._stand_up(session, max_frames=20)
                _step(session, *(("X",) if f % 6 == 0 else ()), reason="hc_dc_shoot_n4")
            else:
                _step(session, "RIGHT" if cx < 504 else "LEFT", reason="hc_dc_collect_n4")
        got = item_bits_snapshot(session.env) != ib0
        return got, int(getattr(session, "frame", f0)) - f0, "dc_item_n4_ok" if got else "dc_n4_miss"

    if want_node == 3:
        x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
        if x0 <= 112 and y0 <= 200:
            if not _drop_to_r29() or not _climb_r29_to_mid():
                return False, int(getattr(session, "frame", f0)) - f0, "dc_n1_to_mid_failed"
        elif y0 > 200 and x0 <= 430:
            if not _climb_r29_to_mid():
                return False, int(getattr(session, "frame", f0)) - f0, "dc_n2_to_mid_failed"
        if not _cross_gap2_right():
            return False, int(getattr(session, "frame", f0)) - f0, "dc_mid_to_n3_failed"
        skills._stand_up(session, max_frames=24)
        entered = _ensure_goal_door_entered(session, ROOM_DOUBLE_CHAMBER, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "dc_ibj_to_n3_ok" if entered else "dc_n3_door_miss"

    return False, int(getattr(session, "frame", f0)) - f0, "dc_unhandled_edge"


# ---------------------------------------------------------------------------
# Category 4: Hard Wall-Jump & Crumble-Return Notables
# ---------------------------------------------------------------------------


def perform_hard_walljump_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    guide: Sequence[tuple[int, int]] | None = None,
    goal_kind: str = "region",
    sunken_one_tile: bool = False,
    max_frames: int = 600,
    jobs: int = 4,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Generalized Hard consecutive/precise/tricky/sunken 1-tile wall-jump climb."""
    st0 = session.state
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))

    if sunken_one_tile:
        # Exact NTSC canSunkenTileWideWallClimb: turnaround spin-jump + 5f-on/2f-off A-mash against wall!
        go_dir = "RIGHT" if target_px[0] >= int(st0.samus_x) else "LEFT"
        opp_dir = "LEFT" if go_dir == "RIGHT" else "RIGHT"
        if skills._is_morphed_state(session.state):
            skills._stand_up(session, max_frames=24)
        _wait_grounded(session, max_frames=160, deadline=deadline)
        # Step 4f away from go_dir wall so Samus has clean running stride -> opp_dir+A enters spin-jump (mt=3)!
        for _ in range(4):
            _step(session, opp_dir, reason="hc_sunken_off_wall")
        _step(session, opp_dir, "A", reason="hc_sunken_spin")
        for _ in range(24):
            _step(session, opp_dir, "A", reason="hc_sunken_rise1")
        for f in range(max_frames):
            if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=goal_kind == "door"):
                break
            st = session.state
            if int(st.samus_y) <= target_px[1] + 6:
                return True, int(getattr(session, "frame", f0)) - f0, "sunken_1tile_wj_ok"
            if f % 7 < 2:
                _step(session, go_dir, reason="hc_sunken_rel")
            else:
                _step(session, go_dir, "A", reason="hc_sunken_mash")
        return False, int(getattr(session, "frame", f0)) - f0, "sunken_1tile_wj_timeout"

    pts = tuple(guide) if guide else ((int(st0.samus_x), int(st0.samus_y)), target_px)
    spec = beam.BeamSpec(
        room=start_room,
        guide=pts,
        chords=skills.WALL_JUMP_CHORDS,
        goal_x=(max(0, target_px[0] - 32), target_px[0] + 32),
        goal_y=(max(0, target_px[1] - 28), target_px[1] + 28),
        goal="door" if goal_kind == "door" else "region",
        chunk=3,
        width=140,
        per_cell=18,
        tube=96.0,
        max_frames=min(600, max_frames),
        jobs=max(1, min(4, int(jobs))),
        rom_path=_env_rom_path(session),
    )
    ok, used = _beam_replay(session, spec, deadline=deadline)
    return ok, used, "hard_wj_beam_ok" if ok else "hard_wj_beam_no_hit"


def solve_parlor_alcatraz_escape(
    session: Any,
    target_px: tuple[int, int],
    *,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Parlor and Alcatraz (``0x92FD``) Alcatraz Escape (``n5->n8``).

    Escapes Alcatraz with Morph ONLY (no Bombs/PowerBombs/HiJump/SpaceJump):
    1. Climb the Alcatraz chamber from ``n5`` (``984, 651``) up to the upper
       shaft (``x=816..870, y=220..280``).
    2. Execute Wall-Jump Instant Morph (``canWallJumpInstantMorph``) through the
       1-tile vertical morph gap at ``(52, 11..14)`` (``x=832, y=176..224``) and
       roll left out ``y=11, x=50`` into Central Junction ``n8`` (``x<=780, y<=200``).
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_PARLOR:
        return False, 0, "wrong_room"
    if not bool(session.state.morph_ball):
        return False, 0, "missing_morph"
    f0 = int(getattr(session, "frame", 0))

    # Leg 1: climb Alcatraz shaft up to (836, 255).
    if int(session.state.samus_y) > 295:
        r_rn = reactive_nav.run_reactive_nav(
            session,
            (836, 255),
            goal_kind="region",
            goal_radius_px=40.0,
            max_frames=900,
            restore_on_fail=False,
            deadline=deadline,
        )
        if not r_rn.reached and int(session.state.samus_y) > 300:
            ok1, _, _ = perform_hard_walljump_climb(
                session,
                (836, 255),
                guide=(
                    (int(session.state.samus_x), int(session.state.samus_y)),
                    (860, 620),
                    (840, 560),
                    (920, 510),
                    (920, 440),
                    (860, 360),
                    (836, 255),
                ),
                goal_kind="region",
                max_frames=540,
                jobs=jobs,
                deadline=deadline,
            )
            if not ok1 and int(session.state.samus_y) > 310:
                return False, int(getattr(session, "frame", f0)) - f0, "alcatraz_leg1_failed"

    # Leg 2: Exact NTSC Wall-Jump Instant Morph through 1-tile shaft col 52 (exact x=839, y=183)
    # -> roll LEFT out y=11 into Central Junction n8 (x<=780, y<=205)!
    cd_pa = _get_clipdata(session)
    snap_l2, frame_l2 = _snapshot(session)
    escaped = False
    for target_kicks in (2, 1, 3):
        for wait_y in (1, 0, 2, 3, 4, 5, 6):
            for pre_f in (6, 5, 7, 4, 8, 3, 9):
                for morph_btn in (("DOWN", "A"), ("LEFT", "DOWN", "A"), ("RIGHT", "DOWN", "A")):
                    if _deadline_exceeded(deadline):
                        _restore(session, snap_l2, frame_l2)
                        return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
                    _restore(session, snap_l2, frame_l2)
                    kd = "RIGHT"
                    kicks = 0
                    morphed = False
                    wait_cnt = 0
                    for _ in range(120):
                        st = session.state
                        x, y = int(st.samus_x), int(st.samus_y)
                        if x <= 808 and y <= 194:
                            escaped = True
                            break
                        if y > 350:
                            break
                        if morphed:
                            if y <= 186:
                                _step(session, "LEFT", reason="hc_alcatraz_out")
                            else:
                                dx = ("RIGHT",) if x < 839 else (("LEFT",) if x > 839 else ())
                                _step(session, *((*dx, "B", "A") if dx else ("A",)), reason="hc_alcatraz_up52")
                            continue
                        if int(st.movement_type) in (3, 20):
                            hl = _has_wall_side(cd_pa, x, y, "LEFT")
                            hr = _has_wall_side(cd_pa, x, y, "RIGHT")
                            if (hl and kd == "LEFT") or (hr and kd == "RIGHT"):
                                if kicks == target_kicks - 1 and wait_cnt < wait_y:
                                    wait_cnt += 1
                                    _step(session, kd, reason="hc_alcatraz_slide")
                                    continue
                                away = "RIGHT" if (hl and kd == "LEFT") else "LEFT"
                                _do_wall_kick(session, away, reason="hc_alcatraz_kick")
                                kd = away
                                kicks += 1
                                if kicks == target_kicks:
                                    for _ in range(pre_f):
                                        _step(session, away, "B", "A", reason="hc_alcatraz_pm")
                                    _step(session, *morph_btn, reason="hc_alcatraz_im")
                                    morphed = True
                                continue
                        _step(session, kd, "B", "A", reason="hc_alcatraz_arc")
                    if escaped:
                        break
                if escaped:
                    break
            if escaped:
                break
        if escaped:
            break

    if not escaped:
        _restore(session, snap_l2, frame_l2)
        ok2, _, det2 = perform_wall_jump_instant_morph(
            session,
            (52, 11),
            wall_dir="RIGHT",
            entry_dir="LEFT",
            max_frames=300,
            jobs=jobs,
            deadline=deadline,
        )
        if not ok2:
            return False, int(getattr(session, "frame", f0)) - f0, f"alcatraz_leg2_{det2}"
    # Roll left clear into Central Junction n8 (x <= 780).
    for _ in range(45):
        if int(session.state.samus_x) <= 776:
            break
        _step(session, "LEFT", reason="hc_alcatraz_exit_roll")
    return True, int(getattr(session, "frame", f0)) - f0, "alcatraz_escape_ok"


def solve_green_hill_top_right_walljump(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Green Hill Zone (``0x9E52``) Wall Jump to Top Right Door (``n1->n2``).

    Verified with ZERO items (bare Samus!):
    1. Drop to the ``y=21`` platform (``y=315``), walk to the right edge (``x=300..312``).
    2. Dash spin-jump right onto the top half of the Geega pipe wall (``x=352, y=262..296``),
       kick left past the overhang lip (``x<=302``), curve right onto the overhang
       (``x=320..336, y=176..210``), kick left-then-right onto the ``y=10`` top ledge
       (``x>=328, y<=145``).
    3. Walk right into Top Right Door ``n2`` (``504, 136``).
    """
    if int(session.state.room_id) != ROOM_GREEN_HILL:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    cd = _get_clipdata(session)

    # 1. Drop down to y=21 platform (standing y=315) if starting up at n1 (41, 135).
    if int(session.state.samus_y) < 280:
        for _ in range(130):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_GREEN_HILL):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            if int(session.state.samus_y) >= 310 and int(session.state.vertical_direction) == 0:
                break
            _step(session, *(("RIGHT",) if int(session.state.samus_x) < 140 else ()), reason="hc_gh_drop")
    _walk_to_x(session, 308, tol=4, stop_clean=False, max_frames=140, deadline=deadline)

    # 2. Rollout-verified two-kick Geega-pipe -> overhang wall-jump onto y=10 ledge!
    snap_gh, frame_gh = _snapshot(session)
    landed_top = False
    for start_x in (300, 294, 306, 285):
        for a_hold in (18, 16, 20, 14):
            for clear_x in (302, 296, 308):
                if _deadline_exceeded(deadline):
                    _restore(session, snap_gh, frame_gh)
                    return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
                _restore(session, snap_gh, frame_gh)
                _walk_to_x(session, start_x, tol=2, stop_clean=False, max_frames=40, deadline=deadline)
                for _ in range(4):
                    _step(session, reason="hc_gh_settle")
                k1, k2 = -1, -1
                cleared = False
                for f in range(180):
                    st = session.state
                    if int(st.samus_x) >= 328 and int(st.samus_y) <= 145 and int(st.vertical_direction) == 0:
                        landed_top = True
                        break
                    if int(st.samus_y) > 380:
                        break
                    if k1 < 0:
                        if (
                            int(st.movement_type) == 3
                            and _has_wall_side(cd, st.samus_x, st.samus_y, "RIGHT")
                            and int(st.samus_x) <= 348
                            and 262 <= int(st.samus_y) <= 298
                        ):
                            if _do_wall_kick(session, "LEFT", reason="hc_gh_k1"):
                                k1 = f
                            continue
                        if f < 6:
                            _step(session, "RIGHT", "B", reason="hc_gh_dash")
                        elif f < 6 + a_hold:
                            _step(session, "RIGHT", "B", "A", reason="hc_gh_jump")
                        else:
                            _step(session, "RIGHT", "B", reason="hc_gh_coast")
                    elif k2 < 0:
                        if int(st.samus_x) <= clear_x:
                            cleared = True
                        if (
                            cleared
                            and int(st.movement_type) == 3
                            and _has_wall_side(cd, st.samus_x, st.samus_y, "RIGHT")
                            and int(st.samus_y) <= 215
                        ):
                            if _do_wall_kick(session, "LEFT", reason="hc_gh_k2"):
                                k2 = f
                            continue
                        _step(session, "RIGHT" if cleared else "LEFT", "A", reason="hc_gh_k1_arc")
                    else:
                        if f - k2 < 5:
                            _step(session, "LEFT", "A", reason="hc_gh_k2_away")
                        else:
                            _step(session, *(("RIGHT", "A") if int(st.samus_y) > 142 else ("RIGHT",)), reason="hc_gh_top_land")
                if landed_top:
                    break
            if landed_top:
                break
        if landed_top:
            break

    if not landed_top:
        _restore(session, snap_gh, frame_gh)
        return False, int(getattr(session, "frame", f0)) - f0, "gh_walljump_failed"

    entered = _ensure_goal_door_entered(session, ROOM_GREEN_HILL, target_px, lock_color=lock_color, max_frames=140, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "gh_top_right_wj_ok" if entered else "gh_n2_door_miss"


def solve_fish_tank_top_left_jump(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Fish Tank (``0xD017``) Top Left Direct Jump (``n5->n4``).

    Supports all three Hard variants from ledge ``n5`` (``x=192..264, y=107..155``)
    into Top Left Door ``n4`` (``x=96..160, y=0..48``):
    - Gravity running direct jump
    - Suitless HiJump direct / Flatley / turnaround jump
    - Suitless Mid-Air Spring Ball jump
    """
    if int(session.state.room_id) != ROOM_FISH_TANK:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    has_grav = bool(int(st.equipped_items) & ram.GRAVITY_MASK)
    has_sb = bool(st.morph_ball) and bool(int(st.collected_items) & ram.SPRING_BALL_MASK)
    has_hj = bool(int(st.equipped_items) & ram.HI_JUMP_MASK)

    # If starting below n5, bring Samus up onto n5 ledge (216, 130) first.
    if int(st.samus_y) > 175 or int(st.samus_x) < 185:
        reactive_nav.run_reactive_nav(
            session,
            (216, 136),
            goal_kind="region",
            goal_radius_px=36.0,
            max_frames=720,
            restore_on_fail=False,
            deadline=deadline,
        )

    # Open top door cap at r2 (cols 6..9, y=32) from exact x=193 WITHOUT holding LEFT (avoids walking off col 12)!
    cd_ft = _get_clipdata(session)
    if cd_ft is not None and int(cd_ft.clip[2, 7]) != 0:
        if lock_color and lock_color.lower() not in ("blue", "open", "none"):
            skills.open_locked_door_at_cap(session, target_px, lock_color, deadline=deadline)
        else:
            skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
            _walk_to_x(session, 193, tol=1, stop_clean=True, max_frames=50, deadline=deadline)
            _step(session, "LEFT", reason="hc_ft_face_l")
            for f in range(60):
                cd_chk = _get_clipdata(session)
                if cd_chk is not None and int(cd_chk.clip[2, 7]) == 0:
                    break
                _step(session, *(("R", "X") if f % 6 == 0 else ("R",)), reason="hc_ft_open_n4")

    # Fast verified Top Left Direct Jump with Gravity: walk right onto r10 slope (x=256), dash LEFT+B
    # up cols 16..12, jump LEFT+B+A at x<=194 -> clears r3 col 10 cleanly and enters n4 in ~57f!
    if has_grav:
        snap_g, frame_g = _snapshot(session)
        for sx in (256, 248, 264):
            if _deadline_exceeded(deadline):
                break
            _restore(session, snap_g, frame_g)
            for _ in range(75):
                if int(session.state.samus_x) >= sx or int(session.state.samus_y) > 158:
                    break
                _step(session, "RIGHT", reason="hc_ft_runway_r")
            jumped = False
            for _ in range(90):
                if _left_room(session, ROOM_FISH_TANK):
                    return True, int(getattr(session, "frame", f0)) - f0, "fish_tank_gravity_direct_ok"
                cur = session.state
                if not jumped and int(cur.samus_x) <= 194 and int(cur.vertical_direction) == 0:
                    jumped = True
                    _step(session, "LEFT", "B", "A", reason="hc_ft_g_launch")
                elif not jumped:
                    _step(session, "LEFT", "B", reason="hc_ft_g_dash")
                else:
                    dx = ("LEFT",) if int(cur.samus_x) > 134 else (("RIGHT",) if int(cur.samus_x) < 118 else ())
                    _step(session, *dx, "B", "A", reason="hc_ft_g_air")
        _restore(session, snap_g, frame_g)

    # Suitless Spring Ball direct jump variant when lacking Gravity & HiJump.
    if not has_grav and not has_hj and has_sb:
        _walk_to_x(session, 198, tol=3, stop_clean=True, max_frames=80, deadline=deadline)
        ok_sb, _, _ = perform_midair_spring_ball_jump(
            session,
            (136, 16),
            direction="LEFT",
            jump_hold_frames=2,
            gs18_a_delay=4,
            unmorph_near_target=True,
            stop_pred=lambda: _left_room(session, ROOM_FISH_TANK),
            deadline=deadline,
        )
        if ok_sb or _left_room(session, ROOM_FISH_TANK):
            return True, int(getattr(session, "frame", f0)) - f0, "fish_tank_sb_ok"

    # Parallel fastcore direct-jump search fallback.
    ft_chords = (
        "-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
        "D", "D+L", "L+l", "L+A+l", "L+D+A", "U+X", "U+A+X", "L+r+X",
    )
    spec = beam.BeamSpec(
        room=ROOM_FISH_TANK,
        guide=((int(session.state.samus_x), int(session.state.samus_y)), (192, 107), (144, 68), (128, 16)),
        chords=ft_chords,
        goal_x=(96, 160),
        goal_y=(0, 48),
        goal="door",
        chunk=2,
        width=140,
        per_cell=18,
        tube=110.0,
        max_frames=180,
        jobs=max(1, min(4, int(jobs))),
        rom_path=_env_rom_path(session),
    )
    ok_b, _ = _beam_replay(session, spec, deadline=deadline)
    if ok_b or _left_room(session, ROOM_FISH_TANK):
        return True, int(getattr(session, "frame", f0)) - f0, "fish_tank_direct_jump_ok"

    entered = _ensure_goal_door_entered(session, ROOM_FISH_TANK, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "fish_tank_direct_jump_ok" if entered else "fish_tank_jump_failed"


def solve_blue_brinstar_etank(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Blue Brinstar Energy Tank Room (``0x9F64``) Hard solver.

    Handles:
    - ``n1 -> n3`` Hidden Ceiling Item ``(456, 552)`` via:
      * ``canSpringBallJumpMidAir`` (Morph+SpringBall ONLY!)
      * ``canPowerBombMidIBJ`` (Morph+Bombs+PB!)
      * ``canJumpIntoIBJ`` (Morph+Bombs ONLY!)
    - ``n4 -> n2`` **Return Through Crumble Blocks** (up 1-tile shaft ``col 39``
      from ``y=650`` to ``y=144`` without Power Bombs via Long IBJ or Wall Jump!).
    """
    _ = from_node
    if int(session.state.room_id) != ROOM_BLUE_BRINSTAR_ETANK:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    strat_blob = " ".join(str(s).lower() for s in strat_names)

    # Branch A: n4 -> n2 Return Through Crumble Blocks (climb 1-tile shaft col 39 x=631, y=650 -> 118).
    if to_node == 2 or (goal_kind == "door" and target_px[1] < 240):
        # Position under col 39 (x=631) through broken crumble (40, 41).
        _walk_to_x(session, 631, tol=2, stop_clean=True, max_frames=240, deadline=deadline)
        if bool(st.morph_ball) and bool(int(st.equipped_items) & ram.BOMBS_MASK):
            ok_ibj, _, det_ibj = perform_vertical_ibj(
                session,
                target_y=118,
                target_x=631,
                x_tol=1,
                max_frames=1450,
                top_steer_dir=None,
                deadline=deadline,
            )
            if not ok_ibj:
                return False, int(getattr(session, "frame", f0)) - f0, f"bb_crumble_ibj_{det_ibj}"
        else:
            ok_wj, _, det_wj = perform_hard_walljump_climb(
                session,
                (631, 118),
                guide=((int(session.state.samus_x), int(session.state.samus_y)), (631, 500), (631, 320), (631, 118)),
                goal_kind="region",
                max_frames=600,
                jobs=jobs,
                deadline=deadline,
            )
            if not ok_wj:
                return False, int(getattr(session, "frame", f0)) - f0, f"bb_crumble_wj_{det_wj}"
        # Roll left clear of col 39 shaft onto r10 floor (y=152), stand up, shoot open & enter n2 door!
        for _ in range(45):
            if int(session.state.samus_x) <= 604 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="hc_bb_top_left")
        skills._stand_up(session, max_frames=24)
        entered = _ensure_goal_door_entered(session, ROOM_BLUE_BRINSTAR_ETANK, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "bb_crumble_return_n2_ok" if entered else "bb_n2_door_miss"

    # Branch B: n1 -> n3 Hidden Ceiling Item (456, 552) at exact recess center x=455!
    if to_node == 3 or (goal_kind == "item" and target_px[0] < 540):
        ib0 = item_bits_snapshot(session.env)
        # Walk to x=455 and clear ALL nearby Reos so none knock Samus off alignment.
        _walk_to_x(session, 455, tol=4, stop_clean=False, max_frames=440, deadline=deadline)
        for f in range(220):
            reos = [
                e for e in enemies_from_ram(_get_ram(session))
                if e.enemy_id == ENEMY_REO and abs(e.x - int(session.state.samus_x)) < 180
            ]
            if not reos:
                break
            e = min(reos, key=lambda r: abs(r.x - int(session.state.samus_x)) + abs(r.y - int(session.state.samus_y)))
            dx = e.x - int(session.state.samus_x)
            dy = e.y - int(session.state.samus_y)
            face = "RIGHT" if dx >= 0 else "LEFT"
            aim = ("UP",) if abs(dx) < 18 and dy < -12 else ((face, "R") if dy < -16 else (face,))
            _step(session, *((*aim, "X") if f % 4 < 2 else aim), reason="hc_bb_clear_reo")
        _walk_to_x(session, 455, tol=0, stop_clean=True, max_frames=80, deadline=deadline)

        want_pb_ibj = "power bomb" in strat_blob or "powerbombmidibj" in strat_blob
        want_jump_ibj = "jump into ibj" in strat_blob or "jumpintoibj" in strat_blob
        has_sb = bool(st.morph_ball) and bool(int(st.collected_items) & ram.SPRING_BALL_MASK)
        has_bombs = bool(st.morph_ball) and bool(int(st.equipped_items) & ram.BOMBS_MASK)
        has_pb = has_bombs and int(st.power_bombs) > 0

        # Priority 1: Mid-Air Spring Ball (cleanest & fastest when Spring Ball is collected and IBJ not forced).
        if has_sb and not want_pb_ibj and not want_jump_ibj:
            set_equipment_item_enabled(session, ram.SPRING_BALL_MASK, False, deadline=deadline)
            for _ in range(4):
                _step(session, reason="hc_bb_sb_idle")
            for f in range(32):
                _step(session, *(("UP", "A", "X") if f in (4, 12, 20, 28) else ("UP", "A")), reason="hc_bb_reveal")
                cd = _get_clipdata(session)
                if cd is not None and int(cd.clip[34, 28]) != 0xC:
                    break
            _wait_grounded(session, max_frames=55, deadline=deadline)
            _walk_to_x(session, 455, tol=0, stop_clean=True, max_frames=40, deadline=deadline)
            ok_sb, _, _ = perform_midair_spring_ball_jump(
                session,
                (455, 552),
                jump_hold_frames=2,
                gs18_a_delay=4,
                steer_x=455,
                stop_pred=lambda: item_bits_snapshot(session.env) != ib0,
                deadline=deadline,
            )
            if ok_sb or item_bits_snapshot(session.env) != ib0:
                return True, int(getattr(session, "frame", f0)) - f0, "bb_n3_midair_springball_ok"

        def _hover_break_ibj(use_pb_first: bool = False) -> tuple[bool, str]:
            """Verified NTSC hover-break IBJ into (455, 565) with optional mid-IBJ Power Bomb."""
            skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
            if not skills._is_morphed_state(session.state):
                skills._morph_down(session, max_frames=36)
                for _ in range(10):
                    _step(session, reason="hc_bb_ibj_settle")
            pb_done = not use_pb_first
            pb_wait_until = -1
            last_lay = -100
            for f in range(1150 if use_pb_first else 650):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_BLUE_BRINSTAR_ETANK):
                    return False, "aborted"
                if item_bits_snapshot(session.env) != ib0:
                    return True, "ok"
                cur = session.state
                cur_y = int(cur.samus_y)
                slots = bomb_slots_from_ram(_get_ram(session))
                af = [b.fuse for b in slots if b.armed]
                mf = min(af) if af else 999
                dx_b: tuple[str, ...] = ()
                if mf > 10 or abs(int(cur.samus_x) - 455) > 1:
                    if int(cur.samus_x) < 455:
                        dx_b = ("RIGHT",)
                    elif int(cur.samus_x) > 455:
                        dx_b = ("LEFT",)

                # Wait cleanly for Power Bomb blast to finish (~140f) before resuming regular bombs.
                if pb_wait_until > f:
                    _step(session, *dx_b, reason="hc_bb_pb_blast_wait")
                    last_lay = -100
                    continue

                # Optional Power Bomb Mid-IBJ: climb to y<=620, wait for slots to clear, lay 1 PB!
                if not pb_done and cur_y <= 620 and int(cur.power_bombs) > 0:
                    if slots:
                        _step(session, *dx_b, reason="hc_bb_pb_drain")
                        continue
                    if int(cur.selected_item) != skills.WEAPON_POWER_BOMB:
                        _step(session, *((*dx_b, "SELECT") if f % 2 == 0 else dx_b), reason="hc_bb_pb_sel")
                        continue
                    pb_before = int(cur.power_bombs)
                    _step(session, *dx_b, "X", reason="hc_bb_pb_lay")
                    if int(session.state.power_bombs) < pb_before:
                        pb_done = True
                        pb_wait_until = f + 145
                        last_lay = -100
                        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
                    continue

                cd_cur = _get_clipdata(session)
                c34 = int(cd_cur.clip[34, 28]) if cd_cur is not None else 0xC
                if c34 == 0xB:
                    # Recess open! Normal fast cadence lifts straight into (455, 565).
                    want_x = (
                        (not af and f - last_lay >= 4)
                        or (af and mf == 8 and f - last_lay >= 12)
                        or (int(cur.vertical_direction) == 1 and int(cur.velocity_y) == 0 and f - last_lay >= 14)
                    )
                elif cur_y <= 635:
                    # Near ceiling: hover cadence (k_high=12, apex cap y>=572) breaks (28,34) without dropping!
                    want_x = (
                        (not af and f - last_lay >= 4)
                        or (af and mf == 12 and f - last_lay >= 12)
                        or (
                            int(cur.vertical_direction) == 1
                            and int(cur.velocity_y) == 0
                            and cur_y >= 572
                            and f - last_lay >= 16
                        )
                    )
                else:
                    want_x = (
                        (not af and f - last_lay >= 4)
                        or (af and mf == 8 and f - last_lay >= 12)
                        or (int(cur.vertical_direction) == 1 and int(cur.velocity_y) == 0 and f - last_lay >= 16)
                    )
                _step(session, *((*dx_b, "X") if want_x else dx_b), reason="hc_bb_hover_ibj")
                if want_x:
                    last_lay = f
            return item_bits_snapshot(session.env) != ib0, f"timeout_y_{session.state.samus_y}"

        # Priority 2: PowerBombMidIBJ (when Power Bombs available & requested or JumpIntoIBJ not forced).
        if has_pb and (want_pb_ibj or not want_jump_ibj):
            ok_pb, det_pb = _hover_break_ibj(use_pb_first=True)
            if ok_pb:
                return True, int(getattr(session, "frame", f0)) - f0, "bb_n3_pb_mid_ibj_ok"
            if want_pb_ibj:
                return False, int(getattr(session, "frame", f0)) - f0, f"bb_n3_pb_{det_pb}"

        # Priority 3: JumpIntoIBJ / BombAboveIBJ (Morph+Bombs ONLY!).
        if has_bombs:
            ok_j, det_j = _hover_break_ibj(use_pb_first=False)
            if ok_j:
                return True, int(getattr(session, "frame", f0)) - f0, "bb_n3_jump_into_ibj_ok"
            return False, int(getattr(session, "frame", f0)) - f0, f"bb_n3_jibj_{det_j}"

    return False, int(getattr(session, "frame", f0)) - f0, "bb_unhandled_edge"


def solve_big_pink_crumble_return(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Big Pink (``0x9D19``) Return Through Crumble Blocks (``n13->n4``).

    Returns to door ``n4`` (``520, 904``) without Power Bombs after the
    non-respawning crumble block at ``(34..35, 60)`` (``x=552..568, y=960``) has
    been broken: seats cleanly on ``r67`` floor (``x~668, y=1051``), uses
    wall-jump / mid-air morph into ``r60`` (``x<=576, y=969``), rolls to
    ``col 34 (x=552)``, stands up, and jumps straight up into ``n4``.
    """
    if int(session.state.room_id) != ROOM_BIG_PINK:
        return False, 0, "wrong_room"
    if not bool(session.state.morph_ball):
        return False, 0, "missing_morph"
    cd = _get_clipdata(session)
    if cd is not None and int(cd.clip[60, 34]) not in _PASSABLE_CLIPS and int(cd.clip[60, 35]) not in _PASSABLE_CLIPS:
        return False, 0, "crumble_block_intact"

    f0 = int(getattr(session, "frame", 0))
    # Navigate near the crumble shaft floor r67 (x=668, y=1051) if further away or still crouched under r59.
    if math.hypot(int(session.state.samus_x) - 668, int(session.state.samus_y) - 1051) > 120.0:
        reactive_nav.run_reactive_nav(
            session,
            (668, 1051),
            goal_kind="region",
            goal_radius_px=48.0,
            max_frames=720,
            restore_on_fail=False,
            deadline=deadline,
        )
    if int(session.state.samus_y) < 1040 or int(session.state.samus_x) < 658:
        for _ in range(90):
            if int(session.state.samus_y) >= 1045 and int(session.state.vertical_direction) == 0:
                break
            _step(session, *(("RIGHT",) if int(session.state.samus_x) < 668 else ()), reason="hc_bp_drop_r67")
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)

    # Fastcore wall-jump + instant-morph beam search from r67 (668, 1051) into r60 tunnel (544..576, 960..975)!
    bp_chords = (*skills.WALL_JUMP_CHORDS, "D+A", "D+L+A", "L+D", "R+D")
    spec_bp = beam.BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (int(session.state.samus_x), int(session.state.samus_y)),
            (616, 1000),
            (648, 968),
            (584, 969),
            (552, 969),
        ),
        chords=bp_chords,
        goal_x=(544, 576),
        goal_y=(960, 975),
        goal="region",
        chunk=2,
        width=160,
        per_cell=20,
        tube=110.0,
        max_frames=220,
        jobs=max(1, min(4, int(jobs))),
        rom_path=_env_rom_path(session),
    )
    in_shaft, _ = _beam_replay(session, spec_bp, deadline=deadline)
    if not in_shaft:
        return False, int(getattr(session, "frame", f0)) - f0, "bp_crumble_entry_failed"

    # Center at exact col 34 standing slot x=552 without morph-roll overshoot, stand up and settle 10f
    # so pose transitions from 0x3b/0x3c -> 0x01/0x02 before a fresh A press jumps straight onto col 33 -> n4!
    for _ in range(45):
        if int(session.state.samus_x) <= 554:
            break
        _step(session, "LEFT", reason="hc_bp_roll_552")
    for _ in range(10):
        _step(session, reason="hc_bp_coast_552")
    for _ in range(20):
        cx = int(session.state.samus_x)
        if cx == 552:
            break
        _step(session, "RIGHT" if cx < 552 else "LEFT", reason="hc_bp_tap_552")
        for _ in range(3):
            _step(session, reason="hc_bp_tap_settle")
    skills._stand_up(session, max_frames=36)
    for _ in range(10):
        _step(session, reason="hc_bp_stand_settle")
    for _ in range(120):
        if _left_room(session, ROOM_BIG_PINK):
            return True, int(getattr(session, "frame", f0)) - f0, "bp_crumble_return_n4_ok"
        st = session.state
        if int(st.samus_x) <= 544 and int(st.samus_y) <= 912:
            break
        if int(st.samus_y) <= 905:
            _step(session, "LEFT", "A", reason="hc_bp_step_col33")
        else:
            _step(session, *(("A",) if int(st.vertical_direction) != 2 else ()), reason="hc_bp_jump_shaft")

    entered = _ensure_goal_door_entered(session, ROOM_BIG_PINK, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "bp_crumble_return_n4_ok" if entered else "bp_n4_door_miss"


def solve_hijump_etank_crumble_return(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Hi-Jump Energy Tank Room (``0xAA41``) Return Through Crumble Blocks (``n5->n3/n2``).

    After dropping through non-respawning crumble block ``(19, 10)`` or ``(21, 10)``
    (``x=312`` or ``x=344, y=160``), aligns directly beneath whichever crumble
    tile is broken, jumps straight back up to ``y<=145`` without needing bombs,
    and reaches ``n3`` / ``n2``.
    """
    if int(session.state.room_id) != ROOM_HIJUMP_ETANK:
        return False, 0, "wrong_room"
    cd = _get_clipdata(session)
    if cd is None:
        return False, 0, "no_clipdata"
    f0 = int(getattr(session, "frame", 0))

    # Pick whichever non-respawning crumble column (21 or 19) is open.
    open_cols = [col for col in (21, 19) if int(cd.clip[10, col]) in _PASSABLE_CLIPS]
    if not open_cols:
        return False, 0, "crumble_blocks_intact"
    col = open_cols[0]
    hole_x = col * 16 + 8

    # Move through lower tunnel to hole_x at y=12 (187).
    if skills._is_morphed_state(session.state) and abs(int(session.state.samus_x) - hole_x) > 16:
        _walk_to_x(session, hole_x, tol=4, stop_clean=False, max_frames=200, deadline=deadline)
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)
    _walk_to_x(session, hole_x, tol=1, stop_clean=True, max_frames=180, deadline=deadline)

    # Jump straight up through broken crumble block (col, 10) to y <= 145!
    climbed = False
    for _ in range(140):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_HIJUMP_ETANK):
            break
        st = session.state
        if int(st.samus_y) <= 145 and int(st.vertical_direction) == 0:
            climbed = True
            break
        if int(st.samus_y) <= 148:
            _step(session, "RIGHT" if target_px[0] >= hole_x else "LEFT", reason="hc_hj_top_step")
        else:
            dx = ("RIGHT",) if int(st.samus_x) < hole_x - 1 else (("LEFT",) if int(st.samus_x) > hole_x + 1 else ())
            _step(session, *((*dx, "A") if int(st.vertical_direction) != 2 else dx), reason="hc_hj_jump_hole")

    if not climbed and int(session.state.samus_y) > 152:
        return False, int(getattr(session, "frame", f0)) - f0, "hj_crumble_jump_failed"

    # Hop over n3 pedestal (x=376) if heading to n2 door (504, 136).
    if target_px[0] > 420:
        for _ in range(160):
            if _left_room(session, ROOM_HIJUMP_ETANK):
                return True, int(getattr(session, "frame", f0)) - f0, "hj_crumble_return_n2_ok"
            st = session.state
            if 344 <= int(st.samus_x) <= 368 and int(st.vertical_direction) == 0:
                for _ in range(16):
                    _step(session, "RIGHT", "A", reason="hc_hj_hop_pedestal")
            else:
                _step(session, "RIGHT", reason="hc_hj_walk_n2")
        entered = _ensure_goal_door_entered(session, ROOM_HIJUMP_ETANK, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "hj_crumble_return_n2_ok" if entered else "hj_n2_door_miss"
    return True, int(getattr(session, "frame", f0)) - f0, "hj_crumble_return_n3_ok"


# ---------------------------------------------------------------------------
# Category 5: M9 Climb Walls & Space Gym Fails
# ---------------------------------------------------------------------------


def solve_screw_attack_room_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Screw Attack Room (``0xB6C1``) ``n1/n4 -> n2/n3`` Bomb-Ceiling Breach & Climb.

    Fixes the M9 ``step_time_cap`` wall when Samus has Morph+Bombs without SpaceJump:
    breaches the ``y=34`` (``544``) overhead bomb block ceiling (and ``y=10`` for
    ``n3``) using vertical IBJ (or SpaceJump/PowerBomb when available), then
    ascends cleanly to ``target_px``.
    """
    if int(session.state.room_id) != ROOM_SCREW_ATTACK:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    has_bombs = bool(st.morph_ball) and bool(int(st.equipped_items) & ram.BOMBS_MASK)
    if not has_bombs:
        return False, 0, "missing_morph_or_bombs"

    # Breach lower bomb ceiling y=34 (y=544, 2x1 bomb block cols 8..9 centered at x=144!) if starting below it.
    if int(st.samus_y) > 548:
        cd = _get_clipdata(session)
        lower_blocked = cd is not None and all(int(cd.clip[34, c]) not in _PASSABLE_CLIPS for c in range(4, 12))
        if lower_blocked:
            _walk_to_x(session, 144, tol=2, stop_clean=True, max_frames=160, deadline=deadline)
            ok_ibj, _, det = perform_vertical_ibj(
                session,
                target_y=512,
                target_x=144,
                x_tol=2,
                max_frames=650,
                deadline=deadline,
            )
            if not ok_ibj:
                return False, int(getattr(session, "frame", f0)) - f0, f"sa_lower_ibj_{det}"

    # Climb from y~512 up to n2 (248, 392) or n3 (248, 136).
    # For n3 (target_px[1] < 240): r10 bomb ceiling has F5 at cols 7..8 (x=128!), then solid ledge cols 11..14!
    if target_px[1] < 240:
        if int(session.state.samus_y) > 142:
            if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
                perform_space_jump_climb(session, target_y=134, target_x=128, max_frames=480, deadline=deadline)
            else:
                ok_up3, _, det3 = perform_vertical_ibj(
                    session,
                    target_y=134,
                    target_x=128,
                    x_tol=2,
                    max_frames=1600,
                    top_steer_dir=None,
                    deadline=deadline,
                )
                if not ok_up3:
                    return False, int(getattr(session, "frame", f0)) - f0, f"sa_n3_ibj_{det3}"
        for _ in range(70):
            if int(session.state.samus_x) >= 184 and int(session.state.samus_y) <= 156 and int(session.state.vertical_direction) == 0:
                break
            if int(session.state.samus_y) > 168:
                perform_vertical_ibj(
                    session,
                    target_y=134,
                    target_x=152,
                    x_tol=2,
                    max_frames=320,
                    top_steer_dir=None,
                    deadline=deadline,
                )
                continue
            _step(session, "RIGHT", reason="hc_sa_r10_ledge")
        skills._stand_up(session, max_frames=24)
        entered = _ensure_goal_door_entered(session, ROOM_SCREW_ATTACK, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "screw_attack_n3_ok" if entered else "screw_attack_n3_door_miss"

    # Note: n2 has NO floor ledge (r26 is empty air), so IBJ directly up x=212 -> morph-bomb cap -> roll RIGHT!
    want_y = max(128, int(target_px[1]) - 6)
    want_x = 212 if target_px[0] > 180 and want_y >= 300 else 144
    if int(session.state.samus_y) > want_y + 12:
        if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
            perform_space_jump_climb(session, target_y=want_y, target_x=want_x, max_frames=480, deadline=deadline)
        else:
            ok_up, _, _ = perform_vertical_ibj(
                session,
                target_y=want_y,
                target_x=want_x,
                x_tol=2,
                max_frames=950,
                top_steer_dir=None,
                deadline=deadline,
            )
            if not ok_up:
                perform_hard_walljump_climb(session, target_px, goal_kind="door", max_frames=480, jobs=jobs, deadline=deadline)

    # Hover-bomb open n2 blue cap (col 14, row 24) while morphed right next to the door, then roll RIGHT into n2!
    if target_px[0] > 180 and want_y >= 300 and skills._is_morphed_state(session.state) and (
        not lock_color or lock_color.lower() in ("blue", "open", "none")
    ):
        last_lay = -100
        for f in range(180):
            if _left_room(session, ROOM_SCREW_ATTACK):
                return True, int(getattr(session, "frame", f0)) - f0, "screw_attack_climb_ok"
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_SCREW_ATTACK, allow_door_exit=True):
                break
            cur = session.state
            cd_sa = _get_clipdata(session)
            cap_open = cd_sa is not None and int(cd_sa.clip[24, 14]) == 0
            if cap_open and int(cur.samus_y) <= 410:
                _step(session, "RIGHT", reason="hc_sa_roll_n2")
                continue
            af = [b.fuse for b in bomb_slots_from_ram(_get_ram(session)) if b.armed]
            mf = min(af) if af else 999
            dx_b = ("RIGHT",) if int(cur.samus_x) < 214 else (("LEFT",) if int(cur.samus_x) > 218 else ())
            want_x_b = (
                (not af and f - last_lay >= 4)
                or (af and mf == 8 and f - last_lay >= 12)
                or (int(cur.vertical_direction) == 1 and int(cur.velocity_y) == 0 and f - last_lay >= 16)
            )
            _step(session, *((*dx_b, "X") if want_x_b else dx_b), reason="hc_sa_door_ibj")
            if want_x_b:
                last_lay = f

    skills._stand_up(session, max_frames=24)
    entered = _ensure_goal_door_entered(session, ROOM_SCREW_ATTACK, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "screw_attack_climb_ok" if entered else "screw_attack_door_miss"


def solve_worst_room_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """The Worst Room In The Game (``0xB4AD``) ``n2 -> n3/n1`` climb solver.

    Addresses the ``space`` gym failures on ``n2->n3`` and ``n2->n1`` caused by
    the Gold Ninja Pirates (``0xF413`` / ``0xF713``) and the mid-shaft bomb
    ceiling (``r58..59``, ``y=928..944``):
    1. Ascends to the PB blast zone (``y <= 1114`` while rising) via fastcore
       beam search dodging Ninja Pirate lasers.
    2. Mid-air morphs and drops 1 Power Bomb (or IBJ bombs when lacking PB) to
       permanently breach ``r58..59``, then falls cleanly and overlaps the PB
       fuse while ascending through ``r58..59`` to ``y <= 928``.
    3. Weaves past the upper Ninja Pirates through ``r39`` and opens/enters
       ``n3`` (``248, 392``) or continues up to ``n1`` (``8, 136``).
    """
    if int(session.state.room_id) != ROOM_WORST_ROOM:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    rom_path = _env_rom_path(session)
    n_jobs = max(1, min(4, int(jobs)))
    base_chords = skills.WALL_JUMP_CHORDS

    # 1. Breach r58..59 bomb ceiling if still intact and starting below it.
    cd0 = _get_clipdata(session)
    r58_blocked = cd0 is not None and all(int(cd0.clip[58, c]) not in _PASSABLE_CLIPS for c in range(4, 12))
    if int(session.state.samus_y) > 950 and r58_blocked:
        if bool(session.state.morph_ball) and int(session.state.power_bombs) > 0:
            st = session.state
            spec_pb = beam.BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=(
                    (int(st.samus_x), int(st.samus_y)),
                    (61, 1340),
                    (133, 1300),
                    (187, 1240),
                    (192, 1160),
                    (155, 1100),
                    (125, 1050),
                ),
                chords=base_chords,
                goal_x=(62, 187),
                goal_y=(997, 1114),
                goal_words=((0x0B36, 1, 1),),
                chunk=3,
                width=120,
                jobs=n_jobs,
                tube=95.0,
                energy_weight=1.5,
                max_damage=105,
                max_frames=330,
                max_drop=145,
                miss_cost=18.0,
                footing_quota=0.28,
                rom_path=rom_path,
            )
            ok_pb_z, _ = _beam_replay(session, spec_pb, deadline=deadline)
            if not ok_pb_z:
                return False, int(getattr(session, "frame", f0)) - f0, "worst_room_pb_launch_failed"

            # Exact mid-air morph + Power Bomb drop at y<=1114 + beam cancel!
            _step(session, "DOWN", *(("SELECT",) if int(session.state.selected_item) != 3 else ()), reason="hc_wr_m1")
            _step(session, reason="hc_wr_mrel")
            _step(session, "DOWN", *(("SELECT",) if int(session.state.selected_item) != 3 else ()), reason="hc_wr_m2")
            for _ in range(10):
                if skills._is_morphed_state(session.state) and int(session.state.selected_item) == 3:
                    break
                _step(session, reason="hc_wr_mw")
                if skills._is_morphed_state(session.state) and int(session.state.selected_item) == 3:
                    break
                if not skills._is_morphed_state(session.state):
                    _step(session, "DOWN", *(("SELECT",) if int(session.state.selected_item) != 3 else ()), reason="hc_wr_m3")
                elif int(session.state.selected_item) != 3:
                    _step(session, "SELECT", reason="hc_wr_sel_pb")
            _step(session, "X", reason="hc_wr_drop_pb")
            _step(session, "Y", reason="hc_wr_cancel_pb")
            fall_dir = "LEFT" if int(session.state.samus_x) >= 150 else "RIGHT"
            for _ in range(44):
                if int(session.state.samus_y) >= 1305 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, fall_dir, reason="hc_wr_pb_fall")
            skills._stand_up(session, max_frames=24)
        elif bool(session.state.morph_ball) and bool(int(session.state.equipped_items) & ram.BOMBS_MASK):
            perform_vertical_ibj(session, target_y=900, target_x=144, x_tol=3, max_frames=1200, deadline=deadline)

    # 2. Climb through open/opening r58..59 ceiling to y<=928!
    if int(session.state.samus_y) > 930:
        st = session.state
        via = ((197, 1270), (212, 1180)) if int(st.samus_y) >= 1200 else ()
        spec_r58 = beam.BeamSpec(
            room=ROOM_WORST_ROOM,
            guide=((int(st.samus_x), int(st.samus_y)), *via, (205, 1080), (142, 1008), (129, 929)),
            chords=base_chords,
            goal_x=(85, 171),
            goal_y=(885, 928),
            chunk=4,
            width=140,
            jobs=n_jobs,
            tube=95.0,
            energy_weight=2.0,
            max_damage=105,
            max_frames=360,
            max_drop=150,
            miss_cost=22.0,
            footing_quota=0.28,
            rom_path=rom_path,
        )
        ok_r58, _ = _beam_replay(session, spec_r58, deadline=deadline)
        if not ok_r58:
            return False, int(getattr(session, "frame", f0)) - f0, "worst_room_r58_climb_failed"

    # 3. Middle weave -> upper weave -> n3 (248, 392) or continue up to n1 (8, 136)!
    if int(session.state.samus_y) > 710:
        st = session.state
        ok_m, _ = _beam_replay(
            session,
            beam.BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=((int(st.samus_x), int(st.samus_y)), (206, 869), (176, 799), (45, 758), (102, 688)),
                chords=base_chords,
                goal_x=(64, 145),
                goal_y=(665, 706),
                chunk=3,
                width=120,
                jobs=n_jobs,
                tube=80.0,
                energy_weight=2.0,
                max_damage=105,
                max_frames=340,
                max_drop=145,
                miss_cost=18.0,
                footing_quota=0.28,
                rom_path=rom_path,
            ),
            deadline=deadline,
        )
        if not ok_m:
            return False, int(getattr(session, "frame", f0)) - f0, "worst_room_mid_weave_failed"

    if int(session.state.samus_y) > 460:
        st = session.state
        ok_u, _ = _beam_replay(
            session,
            beam.BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=((int(st.samus_x), int(st.samus_y)), (60, 665), (54, 608), (178, 520), (72, 438)),
                chords=base_chords + ("R+A+X", "L+A+X"),
                goal_x=(38, 128),
                goal_y=(412, 456),
                chunk=3,
                width=120,
                jobs=n_jobs,
                tube=80.0,
                energy_weight=2.0,
                max_damage=105,
                max_frames=260,
                max_drop=145,
                miss_cost=18.0,
                footing_quota=0.28,
                rom_path=rom_path,
            ),
            deadline=deadline,
        )
        if not ok_u:
            return False, int(getattr(session, "frame", f0)) - f0, "worst_room_upper_failed"

    # Target n3 (east door at 248, 392)
    if target_px[1] >= 260:
        st = session.state
        door_deadline = max(deadline, time.monotonic() + 25.0) if deadline is not None else None
        ok_d, _ = _beam_replay(
            session,
            beam.BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=((int(st.samus_x), int(st.samus_y)), (54, 395), (66, 356), (196, 372), (228, 384)),
                chords=base_chords + ("R+X", "R+A+X", "R+B+X", "L+A+X", "A+X", "X"),
                goal="door",
                goal_x=(212, 250),
                goal_y=(352, 419),
                chunk=3,
                width=120,
                jobs=n_jobs,
                tube=80.0,
                energy_weight=2.0,
                max_damage=105,
                max_frames=280,
                max_drop=145,
                miss_cost=18.0,
                footing_quota=0.28,
                rom_path=rom_path,
            ),
            deadline=door_deadline,
        )
        if ok_d or _left_room(session, ROOM_WORST_ROOM) or int(session.state.game_state) in (9, 10, 11):
            return True, int(getattr(session, "frame", f0)) - f0, "worst_room_n3_ok"
        entered = _ensure_goal_door_entered(session, ROOM_WORST_ROOM, target_px, lock_color=lock_color, deadline=door_deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "worst_room_n3_ok" if entered else "worst_room_n3_door_miss"

    # Target n1 (top left door at 8, 136): breach r17..19 shot ceiling and enter n1.
    if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
        perform_space_jump_climb(session, target_y=336, target_x=128, max_frames=450, deadline=deadline)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    for f in range(45):
        cd = _get_clipdata(session)
        if cd is not None and any(int(cd.clip[17, c]) in _PASSABLE_CLIPS for c in range(4, 12)):
            break
        _step(session, *(("UP", "A", "X") if f % 6 < 2 else ("UP", "A")), reason="hc_worst_shoot_top")
    if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
        perform_space_jump_climb(
            session,
            target_y=max(64, int(target_px[1]) - 8),
            target_x=128,
            max_frames=500,
            stop_pred=lambda: _left_room(session, ROOM_WORST_ROOM),
            deadline=deadline,
        )
    entered = _ensure_goal_door_entered(session, ROOM_WORST_ROOM, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "worst_room_n1_ok" if entered else "worst_room_climb_failed"


def solve_bubble_mountain_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Bubble Mountain (``0xACB3``) ``n1..n7 -> n1/n6/n7`` deterministic IBJ solver.

    Exploits the exact Bubble Mountain vertical columns:
    - Lower ``n4/n5`` escape: hop onto ``r58 col 5 (x=86)``, ``jump_into`` IBJ
      at ``col 7 (x=112)`` up to ``y=790`` -> roll LEFT onto ``r52 col 4 (x=72)``
      -> IBJ straight up ``col 4`` breaking ``(4, 42)`` ``CC`` into ``n3``!
    - ``n3`` alcove exit: IBJ ``x=108 -> y=555`` -> roll RIGHT into open sky
      ``col 8 (x=128)``.
    - Left shaft -> ``n1``: IBJ up ``col 8 (x=128)`` to ``n2`` ledge, then IBJ
      ``x=88`` to ``n1`` ledge.
    - Left shaft -> Center Pillar -> ``n6/n7``: IBJ ``x=236 -> y=132`` -> roll
      RIGHT onto Center Pillar ``r10/r11 (x>=274)`` -> drop right chimney for
      ``n6``, or dash-jump / right-chimney IBJ ``x=368 -> y=124`` + stand-up +
      ``col 26->27`` hop for ``n7``!
    - Right chimney ``n6/n7`` -> ``n1``: IBJ ``x=416->328`` (if ``n6``), then
      ``x=368->200``, then ``x=336->124`` -> roll LEFT onto Center Pillar ->
      drop left -> ``n1``!
    """
    _ = jobs
    if int(session.state.room_id) != ROOM_BUBBLE_MOUNTAIN:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    st0 = session.state
    if not (bool(st0.morph_ball) and bool(int(st0.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "bm_missing_morph_or_bombs"

    want_node = to_node
    if want_node is None:
        if target_px[0] < 100 and target_px[1] < 240:
            want_node = 1
        elif target_px[0] > 400 and target_px[1] < 240:
            want_node = 7
        elif target_px[0] > 400 and target_px[1] >= 240:
            want_node = 6
        else:
            return False, 0, "bm_unhandled_target"

    def _enter_n7_from_ledge() -> bool:
        skills._stand_up(session, max_frames=24)
        for _ in range(6):
            _step(session, reason="hc_bm_n7_settle")
        for _ in range(80):
            if _left_room(session, ROOM_BUBBLE_MOUNTAIN):
                return True
            cur = session.state
            if int(cur.samus_x) >= 452 and int(cur.samus_y) <= 145:
                break
            if int(cur.samus_x) <= 448 and int(cur.vertical_direction) != 2:
                _step(session, "RIGHT", "A", reason="hc_bm_n7_hop27")
            else:
                _step(session, "RIGHT", reason="hc_bm_n7_walk")
        return _ensure_goal_door_entered(session, ROOM_BUBBLE_MOUNTAIN, target_px, lock_color=lock_color, deadline=deadline)

    # 1. If starting in lower n4/n5 zone (y >= 700, x < 300), climb out through (4, 42) into n3!
    if int(session.state.samus_y) >= 700 and int(session.state.samus_x) < 300:
        if skills._is_morphed_state(session.state):
            skills._stand_up(session, max_frames=24)
        # If in n5 pit (y > 910), hop LEFT onto solid r58 col 5 (x <= 86, y <= 905) without bombing r61!
        if int(session.state.samus_y) > 910 or int(session.state.samus_x) > 92:
            for _ in range(180):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_BUBBLE_MOUNTAIN):
                    return False, int(getattr(session, "frame", f0)) - f0, "aborted"
                cur = session.state
                if int(cur.samus_x) <= 86 and int(cur.samus_y) <= 908 and int(cur.vertical_direction) == 0:
                    break
                need_j = int(cur.samus_y) > 910 and int(cur.vertical_direction) != 2
                _step(session, *(("LEFT", "A") if need_j else ("LEFT",)), reason="hc_bm_n5_to_r58")
        # Walk to right lip of r58 col 5 (x=84), jump RIGHT into col 7 (x=112) and mid-air IBJ to y=790!
        _walk_to_x(session, 84, tol=2, stop_clean=True, max_frames=90, deadline=deadline)
        for _ in range(10):
            _step(session, "RIGHT", "A", reason="hc_bm_r58_jump_c7")
        _step(session, "DOWN", "A", reason="hc_bm_c7_m1")
        _step(session, "A", reason="hc_bm_c7_m2")
        _step(session, "DOWN", "A", reason="hc_bm_c7_m3")
        ok_r52, _, det_r52 = perform_vertical_ibj(
            session,
            target_y=790,
            target_x=112,
            x_tol=2,
            max_frames=520,
            top_steer_dir=None,
            deadline=deadline,
        )
        if not ok_r52:
            return False, int(getattr(session, "frame", f0)) - f0, f"bm_r52_{det_r52}"
        for _ in range(60):
            if int(session.state.samus_x) <= 74 and int(session.state.samus_y) <= 832 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="hc_bm_land_r52")
        if int(session.state.samus_y) > 840:
            return False, int(getattr(session, "frame", f0)) - f0, "bm_r52_slip"
        # (4..5, 42) are Power Bomb blocks (bts=0x09): blow them open at y<=710 when Power Bombs are available!
        cd_bm = _get_clipdata(session)
        if cd_bm is not None and int(cd_bm.clip[42, 4]) != 0:
            if int(session.state.power_bombs) <= 0:
                return False, int(getattr(session, "frame", f0)) - f0, "bm_r42_needs_pb"
            ok_p, _, det_p = perform_vertical_ibj(
                session,
                target_y=710,
                target_x=72,
                x_tol=1,
                max_frames=550,
                top_steer_dir=None,
                deadline=deadline,
            )
            if not ok_p:
                return False, int(getattr(session, "frame", f0)) - f0, f"bm_r42_pb_{det_p}"
            for _ in range(70):
                if _deadline_exceeded(deadline) or not bomb_slots_from_ram(_get_ram(session)):
                    break
                _step(session, reason="hc_bm_pb_drain")
            skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=20)
            pb0 = int(session.state.power_bombs)
            for f in range(18):
                _step(session, *(("X",) if f % 2 == 0 else ()), reason="hc_bm_pb_lay")
                if int(session.state.power_bombs) < pb0:
                    break
            skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
            for _ in range(145):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_BUBBLE_MOUNTAIN):
                    break
                cx = int(session.state.samus_x)
                dx = ("RIGHT",) if cx < 71 else (("LEFT",) if cx > 73 else ())
                _step(session, *dx, reason="hc_bm_pb_wait")
        ok_c4, _, det_c4 = perform_vertical_ibj(
            session,
            target_y=640,
            target_x=72,
            x_tol=1,
            max_frames=780,
            top_steer_dir=None,
            deadline=deadline,
        )
        if not ok_c4:
            return False, int(getattr(session, "frame", f0)) - f0, f"bm_col4_{det_c4}"

    # 2. If in n3 alcove (580 < y < 700 and x < 128), exit via x=108 -> y=555 -> roll RIGHT x=128!
    if 570 < int(session.state.samus_y) < 700 and int(session.state.samus_x) < 126:
        _walk_to_x(session, 108, tol=2, stop_clean=True, max_frames=90, deadline=deadline)
        ok_n3, _, det_n3 = perform_vertical_ibj(
            session,
            target_y=555,
            target_x=108,
            x_tol=2,
            max_frames=450,
            top_steer_dir=None,
            deadline=deadline,
        )
        if not ok_n3:
            return False, int(getattr(session, "frame", f0)) - f0, f"bm_n3_exit_{det_n3}"
        for _ in range(55):
            if int(session.state.samus_x) >= 128:
                break
            _step(session, "RIGHT", reason="hc_bm_n3_out_r")

    # 3. Handle Right Side (n6 / n7) -> n1 crossing over Center Pillar!
    if want_node == 1 and int(session.state.samus_x) >= 312:
        if int(session.state.samus_y) > 335:
            _walk_to_x(session, 416, tol=2, stop_clean=True, max_frames=120, deadline=deadline)
            ok_a, _, det_a = perform_vertical_ibj(
                session, target_y=328, target_x=416, x_tol=2, max_frames=450, top_steer_dir=None, deadline=deadline,
            )
            if not ok_a:
                return False, int(getattr(session, "frame", f0)) - f0, f"bm_n6_a_{det_a}"
            for _ in range(50):
                if int(session.state.samus_x) <= 368 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="hc_bm_n6_l25")
        if int(session.state.samus_y) > 205:
            ok_b, _, det_b = perform_vertical_ibj(
                session, target_y=200, target_x=368, x_tol=2, max_frames=650, top_steer_dir=None, deadline=deadline,
            )
            if not ok_b:
                return False, int(getattr(session, "frame", f0)) - f0, f"bm_rc_b_{det_b}"
        if int(session.state.samus_y) > 134 or int(session.state.samus_x) >= 324:
            ok_c, _, det_c = perform_vertical_ibj(
                session, target_y=124, target_x=336, x_tol=2, max_frames=550, top_steer_dir=None, deadline=deadline,
            )
            if not ok_c:
                return False, int(getattr(session, "frame", f0)) - f0, f"bm_rc_c_{det_c}"
            for _ in range(70):
                if int(session.state.samus_x) <= 290 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="hc_bm_rc_cp")
        # Hop LEFT over the 1-tile col 16..17 step on Center Pillar (x=293 -> 250) into left shaft!
        skills._stand_up(session, max_frames=24)
        for _ in range(8):
            _step(session, reason="hc_bm_cp_settle")
        for _ in range(130):
            cur = session.state
            if int(cur.samus_x) <= 176 and int(cur.samus_y) >= 240:
                break
            need_hop = int(cur.samus_x) >= 252 and int(cur.vertical_direction) != 2
            _step(session, *(("LEFT", "A") if need_hop else ("LEFT",)), reason="hc_bm_cp_drop_l")
        _wait_grounded(session, max_frames=110, deadline=deadline)

    # 4. Target n1 (8, 136) from left shaft!
    if want_node == 1:
        if int(session.state.samus_y) > 400:
            _walk_to_x(session, 128, tol=2, stop_clean=True, max_frames=160, deadline=deadline)
            ok_l1, _, det_l1 = perform_vertical_ibj(
                session, target_y=355, target_x=128, x_tol=2, max_frames=1300, top_steer_dir=None, deadline=deadline,
            )
            if not ok_l1:
                return False, int(getattr(session, "frame", f0)) - f0, f"bm_col8_{det_l1}"
            for _ in range(60):
                if int(session.state.samus_x) <= 72 and int(session.state.samus_y) <= 410 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="hc_bm_land_n2")
        if int(session.state.samus_y) > 160:
            _walk_to_x(session, 104, tol=2, stop_clean=True, max_frames=120, deadline=deadline)
            ok_l2, _, det_l2 = perform_vertical_ibj(
                session, target_y=132, target_x=104, x_tol=2, max_frames=1650, top_steer_dir=None, deadline=deadline,
            )
            if not ok_l2:
                return False, int(getattr(session, "frame", f0)) - f0, f"bm_n1_ibj_{det_l2}"
            for _ in range(60):
                if int(session.state.samus_x) <= 64 and int(session.state.samus_y) <= 156 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="hc_bm_land_n1")
        skills._stand_up(session, max_frames=24)
        entered = _ensure_goal_door_entered(session, ROOM_BUBBLE_MOUNTAIN, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "bm_to_n1_ok" if entered else "bm_n1_door_miss"

    # 5. Target n6 (504, 392) or n7 (504, 136): cross Center Pillar from left side!
    for _cp_try in range(2):
        if int(session.state.samus_x) >= 268 and int(session.state.samus_y) <= 185:
            break
        # Walk/drop to r36 floor x=236 (left of Center Pillar).
        if int(session.state.samus_y) < 350 and int(session.state.samus_x) < 160:
            if skills._is_morphed_state(session.state):
                skills._stand_up(session, max_frames=20)
            for _ in range(120):
                if int(session.state.samus_x) >= 216 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "RIGHT", reason="hc_bm_drop_236")
        _walk_to_x(session, 236, tol=2, dash=True, stop_clean=True, max_frames=200, deadline=deadline)
        ok_cp, _, det_cp = perform_vertical_ibj(
            session, target_y=142, target_x=236, x_tol=2, max_frames=2200, top_steer_dir=None, deadline=deadline,
        )
        if not ok_cp:
            return False, int(getattr(session, "frame", f0)) - f0, f"bm_cp_ibj_{det_cp}"
        for _ in range(70):
            if int(session.state.samus_x) >= 274 and int(session.state.samus_y) <= 176 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "RIGHT", reason="hc_bm_roll_cp")
        skills._stand_up(session, max_frames=24)

    if want_node == 6:
        for _ in range(200):
            if _left_room(session, ROOM_BUBBLE_MOUNTAIN):
                return True, int(getattr(session, "frame", f0)) - f0, "bm_to_n6_ok"
            cur = session.state
            if int(cur.samus_x) >= 420 and int(cur.samus_y) >= 380:
                break
            _step(session, "RIGHT", reason="hc_bm_drop_n6")
        entered = _ensure_goal_door_entered(session, ROOM_BUBBLE_MOUNTAIN, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "bm_to_n6_ok" if entered else "bm_n6_door_miss"

    # want_node == 7: dash-jump RIGHT from Center Pillar or IBJ up right chimney x=368 -> n7 ledge!
    if int(session.state.samus_x) <= 325 and int(session.state.samus_y) <= 176:
        for f in range(85):
            cur = session.state
            if int(cur.samus_x) >= 432 and int(cur.samus_y) <= 160 and int(cur.vertical_direction) == 0:
                break
            if int(cur.samus_y) > 220:
                break
            _step(
                session,
                *(("RIGHT", "B", "A") if (int(cur.samus_x) >= 294 and int(cur.vertical_direction) != 2) else ("RIGHT", "B")),
                reason="hc_bm_cp_jump_n7",
            )
    if int(session.state.samus_x) < 428 or int(session.state.samus_y) > 165:
        if int(session.state.samus_y) > 335:
            _walk_to_x(session, 416, tol=2, stop_clean=True, max_frames=120, deadline=deadline)
            perform_vertical_ibj(session, target_y=328, target_x=416, x_tol=2, max_frames=450, top_steer_dir=None, deadline=deadline)
            for _ in range(50):
                if int(session.state.samus_x) <= 368:
                    break
                _step(session, "LEFT", reason="hc_bm_n7_l25")
        ok_r7, _, det_r7 = perform_vertical_ibj(
            session, target_y=124, target_x=368, x_tol=2, max_frames=1100, top_steer_dir=None, deadline=deadline,
        )
        if not ok_r7:
            return False, int(getattr(session, "frame", f0)) - f0, f"bm_n7_ibj_{det_r7}"
        for _ in range(70):
            if int(session.state.samus_x) >= 432 and int(session.state.samus_y) <= 160 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "RIGHT", reason="hc_bm_roll_n7")
    entered = _enter_n7_from_ledge()
    return entered, int(getattr(session, "frame", f0)) - f0, "bm_to_n7_ok" if entered else "bm_n7_door_miss"


def solve_halfie_climb_n3(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Halfie Climb Room (``0xD913``) ``n1/n2/n4 -> n3`` suitless & Gravity solver.

    Navigates down to ``r41`` (if starting at ``n1``/``n4``), shoots ``col 11``
    shot wall, morphs through the 1-tile ``r41 cols 14..17`` tunnel into
    ``col 18``, climbs out of ``col 18`` via HiJump / Gravity jump OR exact NTSC
    ``canSunkenTileWideWallClimb`` (``on=5, off=2`` A-mash elevator for
    ``early, ice, morph``!), crosses ``cols 28..32`` crumbles, breaks
    ``col 64 r41..43`` shot wall, and enters ``n3`` (``1272, 648``).
    """
    if int(session.state.room_id) != ROOM_HALFIE_CLIMB:
        return False, 0, "wrong_room"
    if not bool(session.state.morph_ball):
        return False, 0, "halfie_missing_morph"
    f0 = int(getattr(session, "frame", 0))
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)

    # 1. If starting above r38 (n1 or n4), drop cleanly down the left shaft to y >= 600, x <= 200.
    if int(session.state.samus_y) < 580:
        for _ in range(420):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            cur = session.state
            if int(cur.samus_y) >= 600 and int(cur.samus_x) <= 210:
                break
            _step(session, "LEFT" if int(cur.samus_x) > 120 else "RIGHT", reason="hc_halfie_drop")

    # 2. Break col 11 shot wall & morph right through 1-tile r41 tunnel (cols 14..17) into col 18 (x >= 292)!
    if int(session.state.samus_x) < 292:
        for f in range(340):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            cur = session.state
            x = int(cur.samus_x)
            if x >= 292:
                break
            cd = _get_clipdata(session)
            if 76 <= x <= 192 and cd is not None and any(int(cd.clip[r, 11]) in (0xC, 0xD) for r in (38, 39, 40)):
                if skills._is_morphed_state(cur):
                    skills._stand_up(session, max_frames=20)
                _step(session, *(("RIGHT", "B", "X") if f % 4 == 0 else ("RIGHT", "B")), reason="hc_halfie_s11")
            elif x >= 200 and not skills._is_morphed_state(cur):
                skills._morph_down(session, max_frames=36)
            else:
                _step(session, "RIGHT", "B", reason="hc_halfie_mr41")

    # 3. Stand up in col 18 (x=294, y=683) and climb out onto r39 col 19 (x >= 312, y <= 604)!
    if int(session.state.samus_x) < 312:
        skills._stand_up(session, max_frames=24)
        _wait_grounded(session, max_frames=40, deadline=deadline)
        st = session.state
        has_hj_or_grav = bool(int(st.equipped_items) & (ram.HI_JUMP_MASK | ram.GRAVITY_MASK))
        if has_hj_or_grav:
            for _ in range(120):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB):
                    return False, int(getattr(session, "frame", f0)) - f0, "aborted"
                cur = session.state
                if int(cur.samus_x) >= 312 and int(cur.samus_y) <= 610:
                    break
                _step(session, *(("RIGHT", "A") if int(cur.vertical_direction) != 2 else ("RIGHT",)), reason="hc_halfie_hj18")
        else:
            ok_sk, _, det_sk = perform_hard_walljump_climb(
                session,
                (314, 594),
                sunken_one_tile=True,
                max_frames=460,
                deadline=deadline,
            )
            if not ok_sk:
                return False, int(getattr(session, "frame", f0)) - f0, f"halfie_col18_{det_sk}"
            for _ in range(30):
                if int(session.state.samus_x) >= 312:
                    break
                _step(session, "RIGHT", "A", reason="hc_halfie_exit18")

    # 4. Walk to col 27 (x=425), morph through r43 cols 28..30 into col 31 (x>=498), climb col 31 onto
    #    r39 roof (x>=520, y<=610), and sprint straight RIGHT along r38 roof directly into n3 (1272, 648)!
    if int(session.state.samus_x) < 498:
        for _ in range(320):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            cur = session.state
            if int(cur.samus_x) >= 498:
                break
            if int(cur.samus_x) >= 420 and int(cur.samus_y) >= 660 and not skills._is_morphed_state(cur):
                skills._morph_down(session, max_frames=36)
            else:
                _step(session, "RIGHT", reason="hc_halfie_mr43")

    def _climb_col31() -> bool:
        if int(session.state.samus_x) >= 520 and int(session.state.samus_y) <= 616:
            return True
        skills._stand_up(session, max_frames=24)
        _wait_grounded(session, max_frames=160, deadline=deadline)
        st = session.state
        has_grav = bool(int(st.equipped_items) & ram.GRAVITY_MASK)
        if has_grav:
            for _ in range(120):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB):
                    return False
                cur = session.state
                if int(cur.samus_x) >= 520 and int(cur.samus_y) <= 612:
                    return True
                _step(session, *(("RIGHT", "A") if int(cur.vertical_direction) != 2 else ("RIGHT",)), reason="hc_halfie_hj31")
            return int(session.state.samus_x) >= 516 and int(session.state.samus_y) <= 616
        ok_31, _, _ = perform_hard_walljump_climb(
            session,
            (520, 600),
            sunken_one_tile=True,
            max_frames=560,
            deadline=deadline,
        )
        if not ok_31 and (int(session.state.samus_x) < 516 or int(session.state.samus_y) > 616):
            return False
        for _ in range(70):
            if int(session.state.samus_x) >= 524:
                break
            _step(session, "RIGHT", "A", reason="hc_halfie_exit31")
        return int(session.state.samus_x) >= 516 and int(session.state.samus_y) <= 616

    if not _climb_col31():
        return False, int(getattr(session, "frame", f0)) - f0, "halfie_col31_failed"

    # 5. Clear the 3 Oums (0xD37F) on the r39 roof by touching each and retreating into col 31 (x<=505, y>=640)
    #    so they roll into col 30, bounce right, and drop off the east end of the roof!
    for oum_slot in (0, 1, 2):
        # Walk right until touching oum_slot (or already past it / gone from roof).
        touched = False
        for _ in range(520):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB, allow_door_exit=True):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            if _left_room(session, ROOM_HALFIE_CLIMB):
                return True, int(getattr(session, "frame", f0)) - f0, "halfie_climb_n3_ok"
            oums = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == oum_slot and e.enemy_id == 0xD37F]
            if not oums or oums[0].y > 630 or oums[0].x >= 1030:
                break
            sx = int(session.state.samus_x)
            if oums[0].x - sx <= 24:
                touched = True
                for _ in range(6):
                    _step(session, "RIGHT", reason="hc_halfie_touch_oum")
                break
            _step(session, "RIGHT", "B", reason="hc_halfie_walk_oum")
        if not touched:
            continue
        # Retreat left into col 31 (x <= 505, y >= 660) and wait for this Oum to bounce right past x >= 660!
        for _ in range(820):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            cur = session.state
            oums = [e for e in enemies_from_ram(_get_ram(session)) if e.slot == oum_slot and e.enemy_id == 0xD37F]
            if not oums or oums[0].y > 630 or (int(cur.samus_y) >= 660 and oums[0].x >= 660):
                break
            if int(cur.samus_x) > 504:
                _step(session, "LEFT", "B", reason="hc_halfie_retreat_oum")
            else:
                _step(session, reason="hc_halfie_wait_oum")
        if not _climb_col31():
            return False, int(getattr(session, "frame", f0)) - f0, f"halfie_reclimb31_oum{oum_slot}"

    # 6. Roof is clear — jump cleanly off col 64 (x=1016..1044) OVER the fallen Oums, hop onto n3 ledge, enter n3!
    for f in range(950):
        if _left_room(session, ROOM_HALFIE_CLIMB):
            return True, int(getattr(session, "frame", f0)) - f0, "halfie_climb_n3_ok"
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_HALFIE_CLIMB, allow_door_exit=True):
            break
        cur = session.state
        x, y = int(cur.samus_x), int(cur.samus_y)
        need_jump = (
            (1012 <= x <= 1048 and int(cur.vertical_direction) != 2)
            or (x >= 1048 and y > 646 and int(cur.vertical_direction) != 2)
        )
        if need_jump:
            _step(session, *(("RIGHT", "B", "A", "X") if (x >= 1150 and f % 6 == 0) else ("RIGHT", "B", "A")), reason="hc_halfie_hop_n3")
        else:
            _step(session, *(("RIGHT", "B", "X") if (x >= 1150 and f % 6 == 0) else ("RIGHT", "B")), reason="hc_halfie_roof_run")

    entered = _ensure_goal_door_entered(session, ROOM_HALFIE_CLIMB, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "halfie_climb_n3_ok" if entered else "halfie_climb_n3_miss"


def solve_green_hill_n4_to_n3(
    session: Any,
    target_px: tuple[int, int],
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Green Hill Zone (``0x9E52``) ``n4 -> n3`` Blue-Gate crossing solver.

    Exits ``n4`` alcove (``977, 393``) left down to ``r38..r43``, stands up once
    clear of the 1-tile morph alcove, shoots Sidehoppers (``0xD93F``) ahead,
    hops the ``col 91..92`` Geega pipe, opens the ``col 100`` Blue Gate via
    diagonal-up shot at switch ``(99, 55)``, hops onto the ``n3`` ledge, and
    enters ``n3`` (``2040, 904``).
    """
    if int(session.state.room_id) != ROOM_GREEN_HILL:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))

    # 1. Exit n4 upper alcove LEFT (often starts morphed inside 1-tile tunnel!) until clear below y >= 590.
    if int(session.state.samus_y) < 590 and int(session.state.samus_x) >= 700:
        for _ in range(360):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_GREEN_HILL):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            if int(session.state.samus_y) >= 590 and int(session.state.samus_x) <= 840:
                break
            _step(session, "LEFT", "B", reason="hc_gh_out_n4")

    # Stand up AFTER exiting the 1-tile n4 morph alcove!
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)

    # 2. Run right along r43->r59, clear Sidehoppers (0xD93F), hop Geega pipe (col 91..92),
    #    shoot open Blue Gate (99, 55), and enter n3!
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    held_a = False
    for f in range(960):
        if _left_room(session, ROOM_GREEN_HILL):
            return True, int(getattr(session, "frame", f0)) - f0, "gh_n4_to_n3_ok"
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_GREEN_HILL, allow_door_exit=True):
            break
        cur = session.state
        if skills._is_morphed_state(cur):
            skills._stand_up(session, max_frames=20)
            held_a = False
            continue
        x, y = int(cur.samus_x), int(cur.samus_y)
        cd = _get_clipdata(session)
        gate_closed = cd is not None and int(cd.clip[56, 100]) != 0
        # Check for Sidehoppers (0xD93F) ahead (never farm infinite Geegas 0xF253 at the col 91..92 pipe!).
        threats = [
            e
            for e in enemies_from_ram(_get_ram(session))
            if e.enemy_id == 0xD93F and -10 <= e.x - x <= 155 and abs(e.y - y) <= 95
        ]
        if gate_closed and x >= 1510:
            # Blue Gate switch is at (99, 55) (x=1592, y=888): stand ~1538..1550 facing RIGHT and fire 45° up-right!
            if x > 1550:
                _step(session, "LEFT", reason="hc_gh_gate_back")
            elif x < 1536:
                _step(session, "RIGHT", reason="hc_gh_gate_fwd")
            else:
                # Face RIGHT briefly, then aim diagonally up-right without walking past x=1550!
                if f % 8 == 0:
                    _step(session, "RIGHT", "R", "X", reason="hc_gh_gate_shot")
                elif f % 8 in (1, 2, 3):
                    _step(session, "R", "X" if f % 8 == 2 else "R", reason="hc_gh_gate_aim")
                else:
                    _step(session, "R", reason="hc_gh_gate_hold")
            held_a = False
        elif 1410 <= x <= 1495 and y >= 840 and int(cur.vertical_direction) != 2:
            if int(cur.vertical_direction) == 0 and held_a:
                _step(session, "RIGHT", "B", reason="hc_gh_hop_pipe_rel")
                held_a = False
            else:
                _step(session, "RIGHT", "B", "A", reason="hc_gh_hop_pipe")
                held_a = True
        elif threats:
            e = min(threats, key=lambda m: abs(m.x - x))
            dx, dy = e.x - x, e.y - y
            if dx < 56 and int(cur.vertical_direction) == 0 and not held_a:
                _step(session, *(("RIGHT", "A", "X") if f % 4 == 0 else ("RIGHT", "A")), reason="hc_gh_dodge_sh")
                held_a = True
            elif dy > 16:
                _step(session, *(("RIGHT", "L", "X") if f % 4 == 0 else ("RIGHT", "L")), reason="hc_gh_shoot_sh_d")
                held_a = False
            elif dy < -18:
                _step(session, *(("RIGHT", "R", "X") if f % 4 == 0 else ("RIGHT", "R")), reason="hc_gh_shoot_sh_u")
                held_a = False
            else:
                if dx <= 105 and int(cur.vertical_direction) == 0:
                    _step(session, *(("X",) if f % 4 == 0 else ()), reason="hc_gh_kill_sh")
                else:
                    _step(session, *(("RIGHT", "X") if f % 4 == 0 else ("RIGHT",)), reason="hc_gh_clear_sh")
                held_a = False
        elif x >= 1930 and y > 905 and int(cur.vertical_direction) != 2:
            if int(cur.vertical_direction) == 0 and held_a:
                _step(session, "RIGHT", "B", reason="hc_gh_hop_n3_rel")
                held_a = False
            else:
                _step(session, *(("RIGHT", "B", "A", "X") if f % 6 == 0 else ("RIGHT", "B", "A")), reason="hc_gh_hop_n3")
                held_a = True
        elif x >= 1980 and lock_color and lock_color.lower() not in ("blue", "open", "none"):
            break
        else:
            _step(session, *(("RIGHT", "B", "X") if f % 6 == 0 else ("RIGHT", "B")), reason="hc_gh_run_n3")
            held_a = False

    entered = _ensure_goal_door_entered(session, ROOM_GREEN_HILL, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "gh_n4_to_n3_ok" if entered else "gh_n4_to_n3_miss"


def solve_hijump_etank_n2_to_n4(
    session: Any,
    target_px: tuple[int, int],
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Hi-Jump Energy Tank Room (``0xAA41``) ``n2 -> n4`` Morph-only wall-jump solver.

    Drops through crumble ``(19, 10)`` to ``r12``, morphs down 1-tile shaft
    ``col 11`` to ``r28``, jumps onto ``r25``, deterministically zig-zag
    wall-jumps up left shaft ``cols 1..9`` to ``r6``, then morphs right through
    the 1-tile tunnel ``r6 cols 5..7`` to collect item ``n4`` (``152, 104``).
    """
    _ = (target_px, item_plm_slot)
    if int(session.state.room_id) != ROOM_HIJUMP_ETANK:
        return False, 0, "wrong_room"
    if not bool(session.state.morph_ball):
        return False, 0, "aa41_missing_morph"
    f0 = int(getattr(session, "frame", 0))
    ib0 = item_bits_snapshot(session.env)

    # 1. If starting on upper-right ledge (n2/n3 side, x > 220, y < 170), hop col 23 onto crumble (19, 10) -> r12.
    if int(session.state.samus_x) > 220 and int(session.state.samus_y) < 170:
        if skills._is_morphed_state(session.state):
            skills._stand_up(session, max_frames=24)
        for _ in range(260):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HIJUMP_ETANK):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if y >= 176 and int(cur.vertical_direction) == 0:
                break
            if 385 <= x <= 415 and int(cur.vertical_direction) != 2:
                _step(session, "LEFT", "A", reason="hc_aa_hop23")
            elif x > 316:
                _step(session, "LEFT", reason="hc_aa_to19")
            elif x < 308:
                _step(session, "RIGHT", reason="hc_aa_c19")
            else:
                _step(session, reason="hc_aa_w19")

    # 2. If on r12 or descending col 11 (y < 430 and x > 140), morph LEFT -> drop col 11 -> roll LEFT to x <= 52.
    if int(session.state.samus_x) > 140 or (170 <= int(session.state.samus_y) < 220):
        skills._morph_down(session, max_frames=36)
        for _ in range(440):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HIJUMP_ETANK):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if y >= 445 and x <= 52:
                break
            if y < 220:
                if x > 186:
                    _step(session, "LEFT", reason="hc_aa_r12l")
                elif x < 182:
                    _step(session, "RIGHT", reason="hc_aa_r12r")
                else:
                    _step(session, reason="hc_aa_drop11")
            elif y < 445:
                _step(session, reason="hc_aa_fall11")
            else:
                _step(session, "LEFT", reason="hc_aa_r28l")
        skills._stand_up(session, max_frames=24)

    # 3. If at bottom-left floor (y > 395), jump straight up x=44 onto r25 (y=379).
    if int(session.state.samus_y) > 395:
        if skills._is_morphed_state(session.state):
            skills._stand_up(session, max_frames=24)
        _walk_to_x(session, 44, tol=2, stop_clean=True, max_frames=70, deadline=deadline)
        for f in range(65):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_HIJUMP_ETANK):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted"
            if int(session.state.samus_y) <= 385 and int(session.state.samus_x) >= 68 and int(session.state.vertical_direction) == 0:
                break
            _step(session, *(("A",) if f < 22 else ("RIGHT", "A")), reason="hc_aa_to25")

    # 4. Deterministic zig-zag wall-jump up left shaft cols 1..9 from r25 (y=379) -> r6 (56..84, 91)!
    if int(session.state.samus_y) > 105:
        cd = _get_clipdata(session)
        snap_aa, fr_aa = _snapshot(session)
        reached_r6 = False
        for wait_g in (False, True):
            for sx in (76, 84, 96, 108):
                for init_d in ("RIGHT", "LEFT"):
                    if _deadline_exceeded(deadline):
                        _restore(session, snap_aa, fr_aa)
                        return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
                    _restore(session, snap_aa, fr_aa)
                    if wait_g:
                        _wait_grounded(session, max_frames=50, deadline=deadline)
                    _walk_to_x(session, sx, tol=2, stop_clean=True, max_frames=50, deadline=deadline)
                    kd = init_d
                    for f in range(360):
                        cur = session.state
                        x, y = int(cur.samus_x), int(cur.samus_y)
                        if y <= 98 and 56 <= x <= 84 and int(cur.vertical_direction) == 0:
                            reached_r6 = True
                            break
                        if y <= 92:
                            _step(session, "RIGHT" if x < 68 else "LEFT", reason="hc_aa_land6")
                            continue
                        if f < 4:
                            _step(session, kd, "B", reason="hc_aa_r0")
                        elif int(cur.vertical_direction) == 0:
                            if f > 25 and y > 400:
                                break
                            if y <= 260:
                                kd = "RIGHT" if x < 64 else "LEFT"
                            _step(session, kd, "B", "A", reason="hc_aa_j")
                        elif int(cur.movement_type) in (3, 20):
                            hl = _has_vertical_wall_side(cd, x, y, "LEFT")
                            hr = _has_vertical_wall_side(cd, x, y, "RIGHT")
                            if (hl and kd == "LEFT") or (hr and kd == "RIGHT"):
                                away = "RIGHT" if (hl and kd == "LEFT") else "LEFT"
                                if _do_wall_kick(session, away, reason="hc_aa_wk"):
                                    kd = away
                                    continue
                            _step(session, kd, "A", reason="hc_aa_air")
                        else:
                            _step(session, kd, "A", reason="hc_aa_fall")
                    if reached_r6:
                        break
                if reached_r6:
                    break
            if reached_r6:
                break
        if not reached_r6:
            _restore(session, snap_aa, fr_aa)
            return False, int(getattr(session, "frame", f0)) - f0, "aa41_shaft_climb_failed"

    # 5. Morph down on r6 (60..76, 91) and roll RIGHT through 1-tile tunnel r6 cols 5..7 into item n4!
    skills._morph_down(session, max_frames=36)
    for _ in range(150):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_HIJUMP_ETANK):
            break
        if item_bits_snapshot(session.env) != ib0:
            return True, int(getattr(session, "frame", f0)) - f0, "aa41_n2_to_n4_ok"
        _step(session, "RIGHT", reason="hc_aa_roll_n4")
    got = item_bits_snapshot(session.env) != ib0
    return got, int(getattr(session, "frame", f0)) - f0, "aa41_n2_to_n4_ok" if got else "aa41_n4_collect_miss"


def solve_landing_site(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Landing Site (``0x91F8``) Over-the-Top & Gauntlet Walljumps solver.

    Deterministic, zero-beam-search solver covering bare-Samus and geared
    traversals across the Crateria Landing Site mountain and Gauntlet cliff:
    - ``to_node == 4`` (``n5/n2/n1 -> n4``, *Over the Top*): climbs the 4
      west-face overhanging shelves (``r68 -> r59 -> r50 -> r42``) via self-lip
      wall-kicks (or SpaceJump), crosses ``r41`` peak, drops cleanly down the
      east shaft, and enters ``n4`` (``2296, 1160``).
    - ``to_node == 1`` (``n4/n5/n2/n3 -> n1``, *Over the Top + Gauntlet
      Walljumps*): climbs the east shaft (``r72 -> r64 -> r56 -> r48 -> r41``)
      if east of the mountain, runs left to Gauntlet base, climbs the outward-
      overhanging Gauntlet cliff (``r68 -> r65 -> r62 -> r59 -> r47 -> r41``)
      via delayed-rise overhang wall-kicks (4f ``A`` release per kick), breaches
      the ``r37..40`` bomb wall (ScrewAttack spin-blitz / PowerBomb / Bombs),
      hops the ``r44..r41`` stairs, and enters ``n1`` (``8, 648``).
    - ``to_node in (2, 5)`` from east side (``n4/n3``): climbs east shaft over
      ``r41`` peak and traverses left to ``n5`` / ``n2``.
    """
    _ = from_node
    if int(session.state.room_id) != ROOM_LANDING_SITE:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    cd = _get_clipdata(session)
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)

    want_node = to_node
    if want_node is None:
        if target_px[0] < 120 and target_px[1] < 800:
            want_node = 1
        elif target_px[0] < 120 and target_px[1] >= 800:
            want_node = 2
        elif target_px[0] > 2100 and target_px[1] >= 800:
            want_node = 4
        elif 900 <= target_px[0] <= 1400:
            want_node = 5
        else:
            return False, 0, "ls_unhandled_target"

    def _self_lip_hop_right(
        next_lip_x: int,
        top_y: int,
        land_x_min: int,
        land_x_max: int,
        *,
        sx_offsets: Sequence[int] = (22, 12, 30, 4),
        pre_choices: Sequence[int] = (3,),
        left_choices: Sequence[int] = (22, 18, 26, 14, 30),
        away_choices: Sequence[int] = (4, 6, 2, 8),
        settle_x: int | None = None,
    ) -> bool:
        if settle_x is not None:
            _walk_to_x(session, settle_x, tol=4, stop_clean=False, max_frames=60, deadline=deadline)
        snap, fr = _snapshot(session)
        base_y = max(int(session.state.samus_y), top_y + 128)
        for off in sx_offsets:
            sx = next_lip_x + off
            for pre_f in pre_choices:
                for left_f in left_choices:
                    for away_f in away_choices:
                        if _deadline_exceeded(deadline):
                            _restore(session, snap, fr)
                            return False
                        _restore(session, snap, fr)
                        _walk_to_x(session, sx, tol=3, stop_clean=False, max_frames=55, deadline=deadline)
                        if int(session.state.samus_y) > base_y + 24:
                            continue
                        for _ in range(pre_f):
                            _step(session, "LEFT", "B", reason="hc_ls_slip_pre")
                        if int(session.state.samus_y) > base_y + 24 or int(session.state.vertical_direction) != 0:
                            continue
                        kicked = 0
                        af = 0
                        for f in range(125):
                            cur = session.state
                            x, y = int(cur.samus_x), int(cur.samus_y)
                            if y <= top_y and land_x_min <= x <= land_x_max and int(cur.vertical_direction) == 0:
                                return True
                            if y > base_y + 38:
                                break
                            if kicked:
                                if af > 0:
                                    _step(session, "LEFT", "A", reason="hc_ls_slip_aw")
                                    af -= 1
                                else:
                                    if x < land_x_min + 8:
                                        _step(
                                            session,
                                            *(("RIGHT", "A") if int(cur.vertical_direction) == 1 else ("RIGHT",)),
                                            reason="hc_ls_slip_lr",
                                        )
                                    elif x > land_x_max - 6:
                                        _step(session, "LEFT", reason="hc_ls_slip_ll")
                                    else:
                                        _step(session, reason="hc_ls_slip_ld")
                                continue
                            if f == 0:
                                _step(session, "LEFT", "B", "A", reason="hc_ls_slip_j")
                            elif f < left_f:
                                if (
                                    f > 12
                                    and int(cur.movement_type) in (3, 20)
                                    and _has_vertical_wall_side(cd, x, y, "RIGHT")
                                    and y <= top_y + 68
                                ):
                                    if _do_wall_kick(session, "LEFT", reason="hc_ls_slip_k"):
                                        kicked = 1
                                        af = away_f
                                        continue
                                _step(session, "LEFT", "A", reason="hc_ls_slip_out")
                            elif (
                                int(cur.movement_type) in (3, 20)
                                and _has_vertical_wall_side(cd, x, y, "RIGHT")
                                and y <= top_y + 68
                            ):
                                if _do_wall_kick(session, "LEFT", reason="hc_ls_slip_k"):
                                    kicked = 1
                                    af = away_f
                                    continue
                                _step(session, "RIGHT", "A", reason="hc_ls_slip_hug")
                            else:
                                _step(
                                    session,
                                    *(("RIGHT", "A") if int(cur.vertical_direction) == 1 else ("RIGHT",)),
                                    reason="hc_ls_slip_in",
                                )
        _restore(session, snap, fr)
        return False

    def _climb_mountain_west_to_peak() -> bool:
        if int(session.state.samus_y) <= 665 and int(session.state.samus_x) >= 1645:
            return True
        # Walk right to mountain base (x=1545, y=1211).
        for _ in range(520):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                return False
            cur = session.state
            if int(cur.samus_x) >= 1545 and int(cur.samus_y) >= 1190 and int(cur.vertical_direction) == 0:
                break
            if 1040 <= int(cur.samus_x) <= 1220 and int(cur.samus_y) >= 1140 and int(cur.vertical_direction) == 0:
                _step(session, "RIGHT", "B", "A", reason="hc_ls_hop_ship_r")
            elif int(cur.vertical_direction) == 1:
                _step(session, "RIGHT", "B", "A", reason="hc_ls_hop_ship_ru")
            else:
                _step(session, "RIGHT", "B", reason="hc_ls_to_mtn")

        if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
            ok_sj, _, _ = perform_space_jump_climb(session, target_y=605, target_x=1545, max_frames=520, deadline=deadline)
            if ok_sj:
                return True

        # Shelf 0 (ground -> r68 col 100 x=1600): direct run-right jump into r68 lip -> kick LEFT -> land on r68!
        snap0, fr0 = _snapshot(session)
        ok0 = False
        for sx in (1532, 1544, 1556, 1520):
            for away_f in (10, 8, 12, 6):
                if _deadline_exceeded(deadline):
                    _restore(session, snap0, fr0)
                    return False
                _restore(session, snap0, fr0)
                _walk_to_x(session, sx, tol=3, stop_clean=False, max_frames=70, deadline=deadline)
                for _ in range(4):
                    _step(session, "RIGHT", "B", reason="hc_ls_r68_pre")
                kicked = 0
                af = 0
                for f in range(150):
                    cur = session.state
                    x, y = int(cur.samus_x), int(cur.samus_y)
                    if y <= 1072 and x >= 1600 and int(cur.vertical_direction) == 0:
                        ok0 = True
                        break
                    if kicked and af == 0:
                        _step(session, *(("RIGHT", "A") if int(cur.vertical_direction) == 1 else ("RIGHT",)), reason="hc_ls_r68_l")
                        continue
                    if af > 0:
                        _step(session, "LEFT", "A", reason="hc_ls_r68_aw")
                        af -= 1
                        continue
                    if int(cur.vertical_direction) == 0:
                        if f > 12:
                            break
                        _step(session, "RIGHT", "B", "A", reason="hc_ls_r68_j")
                    elif int(cur.movement_type) in (3, 20) and _has_vertical_wall_side(cd, x, y, "RIGHT") and y <= 1136:
                        if _do_wall_kick(session, "LEFT", reason="hc_ls_r68_k"):
                            kicked = 1
                            af = away_f
                            continue
                        _step(session, "RIGHT", "A", reason="hc_ls_r68_h")
                    else:
                        _step(
                            session,
                            *(("RIGHT", "B", "A") if int(cur.vertical_direction) == 1 else ("RIGHT", "B")),
                            reason="hc_ls_r68_a",
                        )
                if ok0:
                    break
            if ok0:
                break
        if not ok0:
            _restore(session, snap0, fr0)
            return False

        # Shelves 1 & 2 (r59 col 101, r50 col 102): self-lip wall-kick climbs!
        for nlx, ty, xmin, xmax in (
            (1616, 928, 1614, 1664),
            (1632, 784, 1630, 1680),
        ):
            if not _self_lip_hop_right(
                nlx,
                ty,
                xmin,
                xmax,
                sx_offsets=(16, 8, 2, 24, 12),
                pre_choices=(2, 3, 1),
                left_choices=(8, 14, 18, 22, 6, 4, 10, 26),
                away_choices=(4, 6, 2, 8),
                settle_x=nlx + 6,
            ):
                return False

        # Shelf 3 (r42 col 103 x=1648 -> r41 peak): jump RIGHT+B+A -> curve LEFT into col 103 -> kick -> clear peak!
        _walk_to_x(session, 1648, tol=3, stop_clean=False, max_frames=60, deadline=deadline)
        snap42, fr42 = _snapshot(session)
        for sx in (1648, 1642, 1654, 1636):
            for r_hold in (4, 6, 2, 8, 0):
                for away_f in (4, 6, 2, 8):
                    if _deadline_exceeded(deadline):
                        _restore(session, snap42, fr42)
                        return False
                    _restore(session, snap42, fr42)
                    _walk_to_x(session, sx, tol=2, stop_clean=False, max_frames=50, deadline=deadline)
                    for _ in range(3):
                        _step(session, "RIGHT", "B", reason="hc_ls_r42_pre")
                    if int(session.state.vertical_direction) != 0:
                        continue
                    kicked = 0
                    af = 0
                    for f in range(110):
                        cur = session.state
                        x, y = int(cur.samus_x), int(cur.samus_y)
                        if y <= 656 and 1656 <= x <= 1740:
                            return True
                        if y > 810:
                            break
                        if kicked:
                            if af > 0:
                                _step(session, "LEFT", "A", reason="hc_ls_r42_aw")
                                af -= 1
                            else:
                                _step(session, *(("RIGHT", "A") if int(cur.vertical_direction) == 1 else ("RIGHT",)), reason="hc_ls_r42_l")
                            continue
                        if f == 0:
                            _step(session, "RIGHT", "B", "A", reason="hc_ls_r42_j")
                        elif f < r_hold:
                            _step(session, "RIGHT", "A", reason="hc_ls_r42_rh")
                        elif int(cur.movement_type) in (3, 20) and _has_vertical_wall_side(cd, x, y, "RIGHT") and y <= 724:
                            if _do_wall_kick(session, "LEFT", reason="hc_ls_r42_k"):
                                kicked = 1
                                af = away_f
                                continue
                            _step(session, "RIGHT", "A", reason="hc_ls_r42_h")
                        else:
                            _step(session, "LEFT" if f < r_hold + 22 else "RIGHT", "A", reason="hc_ls_r42_c")
        _restore(session, snap42, fr42)
        return False

    def _climb_east_shaft_to_peak() -> bool:
        if int(session.state.samus_x) <= 1905 and int(session.state.samus_y) <= 670:
            return True
        if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
            for _ in range(140):
                if int(session.state.samus_x) <= 2110:
                    break
                _step(session, "LEFT", reason="hc_ls_sj_e_in")
            ok_sj, _, _ = perform_space_jump_climb(session, target_y=605, target_x=2080, max_frames=560, deadline=deadline)
            if ok_sj:
                return True

        # With Morph+Bombs + HiJump (or as clean universal east-shaft fallback), col 123 (x=1972) is 100% open sky
        # right next to r41 peak (c120=1920): IBJ straight up x=1972 -> y=605 -> roll LEFT onto r41 peak!
        def _east_ibj_to_peak() -> bool:
            st_e = session.state
            if not (bool(st_e.morph_ball) and bool(int(st_e.equipped_items) & ram.BOMBS_MASK)):
                return False
            if skills._is_morphed_state(st_e):
                skills._stand_up(session, max_frames=20)
            for _ in range(260):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                    return False
                if int(session.state.samus_x) <= 1978 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="hc_ls_e_to1972")
            _walk_to_x(session, 1972, tol=2, stop_clean=True, max_frames=80, deadline=deadline)
            ok_ibj, _, _ = perform_vertical_ibj(
                session,
                target_y=628,
                target_x=1972,
                x_tol=2,
                max_frames=2600,
                top_steer_dir=None,
                deadline=deadline,
            )
            if not ok_ibj:
                return False
            for _ in range(95):
                if int(session.state.samus_x) <= 1895 and int(session.state.samus_y) <= 685:
                    break
                _step(session, "LEFT", reason="hc_ls_e_ibj_r41")
            skills._stand_up(session, max_frames=24)
            return int(session.state.samus_x) <= 1905 and int(session.state.samus_y) <= 695

        if bool(int(session.state.equipped_items) & ram.HI_JUMP_MASK) and bool(session.state.morph_ball) and bool(
            int(session.state.equipped_items) & ram.BOMBS_MASK
        ):
            if _east_ibj_to_peak():
                return True

        # Step 1: Hop LEFT from n4 onto r72 platform (cols 126..129, x=2016..2078, y=1131).
        if int(session.state.samus_y) > 1050:
            for _ in range(190):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                    return False
                cur = session.state
                x, y = int(cur.samus_x), int(cur.samus_y)
                if 2016 <= x <= 2078 and 1120 <= y <= 1138 and int(cur.vertical_direction) == 0:
                    break
                if x <= 2128 and int(cur.vertical_direction) == 0:
                    _step(session, "LEFT", "A", reason="hc_ls_hop72")
                elif int(cur.vertical_direction) == 1:
                    _step(session, "LEFT", "A", reason="hc_ls_hop72_r")
                else:
                    _step(session, "LEFT", reason="hc_ls_to72")

        # Step 2: 3 self-lip platform hops (r72 -> r64 -> r56 -> r48).
        for nlx, ty, xmin, xmax in (
            (2000, 1008, 1996, 2064),
            (2016, 880, 2012, 2080),
            (2032, 752, 2028, 2096),
        ):
            if int(session.state.samus_y) <= ty + 8:
                continue
            if not _self_lip_hop_right(nlx, ty, xmin, xmax):
                return False

        # Step 3: r48 -> r41 peak (spin-jump LEFT off r48 -> wall-kick mountain east face col 121 -> land on r41!).
        snap48, fr48 = _snapshot(session)
        for sx in (2044, 2036, 2056, 2068):
            for away_f in (4, 6, 2, 8, 10):
                if _deadline_exceeded(deadline):
                    _restore(session, snap48, fr48)
                    return False
                _restore(session, snap48, fr48)
                _walk_to_x(session, sx, tol=3, stop_clean=False, max_frames=45, deadline=deadline)
                for _ in range(3):
                    _step(session, "LEFT", "B", reason="hc_ls_r41_pre")
                if int(session.state.vertical_direction) != 0:
                    continue
                kicked = 0
                af = 0
                for f in range(130):
                    cur = session.state
                    x, y = int(cur.samus_x), int(cur.samus_y)
                    if y <= 665 and x <= 1905 and int(cur.vertical_direction) == 0:
                        return True
                    if y > 790:
                        break
                    if kicked:
                        if af > 0:
                            _step(session, "RIGHT", "A", reason="hc_ls_r41_aw")
                            af -= 1
                        else:
                            _step(session, *(("LEFT", "A") if int(cur.vertical_direction) == 1 else ("LEFT",)), reason="hc_ls_r41_l")
                        continue
                    if f == 0:
                        _step(session, "LEFT", "B", "A", reason="hc_ls_r41_j")
                    elif int(cur.movement_type) in (3, 20) and _has_vertical_wall_side(cd, x, y, "LEFT") and x <= 1965:
                        if _do_wall_kick(session, "RIGHT", reason="hc_ls_r41_k"):
                            kicked = 1
                            af = away_f
                            continue
                        _step(session, "LEFT", "A", reason="hc_ls_r41_h")
                    else:
                        _step(session, *(("LEFT", "A") if int(cur.vertical_direction) == 1 else ("LEFT",)), reason="hc_ls_r41_f")
        _restore(session, snap48, fr48)
        return False

    def _run_west_to_gauntlet_base() -> bool:
        # If inside n2 tunnel (x < 600, y > 1000), exit RIGHT first to x >= 680.
        if int(session.state.samus_x) < 600 and int(session.state.samus_y) > 1000:
            for _ in range(260):
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                    return False
                if int(session.state.samus_x) >= 680 and int(session.state.vertical_direction) == 0:
                    return True
                _step(session, "RIGHT", "B", reason="hc_ls_out_n2")
        for _ in range(960):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                return False
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if x <= 685 and y >= 1185 and int(cur.vertical_direction) == 0:
                return True
            if 1080 <= x <= 1260 and y >= 1140 and int(cur.vertical_direction) == 0:
                _step(session, "LEFT", "B", "A", reason="hc_ls_hop_ship_l")
            elif int(cur.vertical_direction) == 1:
                _step(session, "LEFT", "B", "A", reason="hc_ls_hop_ship_lu")
            else:
                _step(session, "LEFT", "B", reason="hc_ls_run_gaunt")
        return int(session.state.samus_x) <= 710 and int(session.state.samus_y) >= 1180

    def _climb_gauntlet_cliff() -> bool:
        if int(session.state.samus_y) <= 665 and int(session.state.samus_x) <= 650:
            return True
        if int(session.state.equipped_items) & ram.SPACE_JUMP_MASK:
            # Stay at x=712 (clear of col 41 r59..60 overhang at x=672!) while SpaceJumping to y=605, then SJ-glide LEFT!
            def _sj_climb_to_col38() -> bool:
                _walk_to_x(session, 712, tol=6, stop_clean=False, max_frames=80, deadline=deadline)
                ok_sj, _, _ = perform_space_jump_climb(session, target_y=605, target_x=712, max_frames=560, deadline=deadline)
                if not ok_sj:
                    return False
                for f in range(120):
                    cur = session.state
                    if int(cur.samus_x) <= 638 and int(cur.samus_y) <= 655:
                        return True
                    need_tap = int(cur.vertical_direction) == 2 and (f % 4 == 0)
                    _step(session, *(("LEFT", "A") if need_tap else ("LEFT",)), reason="hc_ls_g_sj_l")
                return int(session.state.samus_y) <= 665 and int(session.state.samus_x) <= 655

            if _sj_climb_to_col38():
                # If lacking ScrewAttack and r37..40 bomb wall is intact, drop 1 mid-air PB flush at col 38 -> re-SJ in!
                cd_sj = _get_clipdata(session)
                if (
                    not (int(session.state.equipped_items) & ram.SCREW_ATTACK_MASK)
                    and bool(session.state.morph_ball)
                    and int(session.state.power_bombs) > 0
                    and cd_sj is not None
                    and int(cd_sj.clip[39, 37]) != 0
                ):
                    skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=16)
                    _step(session, "DOWN", reason="hc_ls_sj_m1")
                    _step(session, reason="hc_ls_sj_mr")
                    _step(session, "DOWN", reason="hc_ls_sj_m2")
                    pb0 = int(session.state.power_bombs)
                    for f in range(14):
                        _step(session, *(("LEFT", "X") if f % 2 == 0 else ("LEFT",)), reason="hc_ls_sj_pb")
                        if int(session.state.power_bombs) < pb0:
                            break
                    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
                    for _ in range(140):
                        if _deadline_exceeded(deadline):
                            break
                        if int(session.state.samus_y) >= 1185 and int(session.state.vertical_direction) == 0:
                            break
                        _step(session, "RIGHT" if int(session.state.samus_x) < 700 else "LEFT", reason="hc_ls_sj_fall")
                    skills._stand_up(session, max_frames=24)
                    if not _sj_climb_to_col38():
                        return False
                    for f in range(90):
                        if int(session.state.samus_x) <= 560:
                            break
                        need_tap = int(session.state.vertical_direction) == 2 and (f % 4 == 0)
                        _step(session, *(("LEFT", "A") if need_tap else ("LEFT",)), reason="hc_ls_sj_enter41")
                return True

        # For Morph+Bombs loadouts WITHOUT ScrewAttack, 2-stage IBJ:
        # Stage 1 climbs clear outside col 41 overhang (x=694 -> y=915);
        # Stage 2 drifts smoothly to x=634 (flush against col 38 bomb blocks) while climbing to y=624,
        # then hover-bombs / drops 1 PB to breach cols 37..38 and land directly on r41!
        st_g = session.state
        if (
            not (int(st_g.equipped_items) & ram.SCREW_ATTACK_MASK)
            and bool(st_g.morph_ball)
            and bool(int(st_g.equipped_items) & ram.BOMBS_MASK)
        ):
            _walk_to_x(session, 694, tol=2, stop_clean=True, max_frames=90, deadline=deadline)
            ok_g1, _, _ = perform_vertical_ibj(
                session,
                target_y=915,
                target_x=694,
                x_tol=2,
                max_frames=1200,
                top_steer_dir=None,
                deadline=deadline,
            )
            ok_g2 = False
            if ok_g1:
                ok_g2, _, _ = perform_vertical_ibj(
                    session,
                    target_y=624,
                    target_x=634,
                    x_tol=2,
                    max_frames=1650,
                    top_steer_dir=None,
                    deadline=deadline,
                )
            if ok_g2:
                pb_used = False
                last_lay = -100
                for f in range(420):
                    if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                        break
                    cur = session.state
                    x, y = int(cur.samus_x), int(cur.samus_y)
                    if x <= 618 and y <= 658:
                        return True
                    if y > 760:
                        break
                    cd_g = _get_clipdata(session)
                    if not pb_used and int(cur.power_bombs) > 0 and x <= 648 and y <= 645:
                        if not bomb_slots_from_ram(_get_ram(session)):
                            skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=16)
                            pb0 = int(cur.power_bombs)
                            _step(session, "LEFT", "X", reason="hc_ls_g_pb")
                            if int(session.state.power_bombs) < pb0:
                                pb_used = True
                                skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
                                for _ in range(140):
                                    if int(session.state.samus_x) <= 618:
                                        return True
                                    _step(session, "LEFT", reason="hc_ls_g_pb_wait")
                            continue
                    if cd_g is not None and int(cd_g.clip[39, 37]) == 0 and y <= 652:
                        _step(session, "LEFT", reason="hc_ls_g_ibj_in")
                        continue
                    af_b = [b.fuse for b in bomb_slots_from_ram(_get_ram(session)) if b.armed]
                    mf = min(af_b) if af_b else 999
                    dx_b: tuple[str, ...] = ("LEFT",) if x > 630 else ()
                    want_x = (
                        (not af_b and f - last_lay >= 4)
                        or (af_b and mf == 8 and f - last_lay >= 12)
                        or (int(cur.vertical_direction) == 1 and int(cur.velocity_y) == 0 and y >= 624 and f - last_lay >= 16)
                    )
                    _step(session, *((*dx_b, "X") if want_x else dx_b), reason="hc_ls_g_hover_b")
                    if want_x:
                        last_lay = f
                if int(session.state.samus_x) <= 638 and int(session.state.samus_y) <= 665:
                    return True

        snap_g, fr_g = _snapshot(session)
        for sx in (664, 672, 656):
            for rel_a_kick in (4, 3, 5):
                for away_f in (16, 12, 14):
                    if _deadline_exceeded(deadline):
                        _restore(session, snap_g, fr_g)
                        return False
                    _restore(session, snap_g, fr_g)
                    _walk_to_x(session, sx, tol=2, stop_clean=True, max_frames=55, deadline=deadline)
                    for _ in range(3):
                        _step(session, "LEFT", reason="hc_ls_g_pre")
                    if int(session.state.vertical_direction) != 0:
                        continue
                    af = 0
                    rel_f = 0
                    for f in range(460):
                        cur = session.state
                        x, y = int(cur.samus_x), int(cur.samus_y)
                        if y <= 648 and x <= 638:
                            return True
                        if y > 1208 and f > 20:
                            break
                        if y <= 648 and af == 0:
                            _step(session, *(("LEFT", "A") if int(cur.vertical_direction) == 1 else ("LEFT",)), reason="hc_ls_g_top")
                            continue
                        if af > 0:
                            if rel_f > 0:
                                _step(session, "RIGHT", "B", reason="hc_ls_g_aw_noa")
                                rel_f -= 1
                            else:
                                _step(session, "RIGHT", "B", "A", reason="hc_ls_g_aw_a")
                            af -= 1
                            continue
                        if f == 0:
                            _step(session, "LEFT", "A", reason="hc_ls_g_j0")
                        elif int(cur.vertical_direction) == 0 and f > 12:
                            break
                        elif (
                            int(cur.movement_type) in (3, 20)
                            and _has_vertical_wall_side(cd, x, y, "LEFT")
                            and 600 <= x <= 700
                            and 650 <= y <= 1142
                        ):
                            if _do_wall_kick(session, "RIGHT", reason="hc_ls_g_wk"):
                                if y >= 948 or (730 <= y <= 840):
                                    af = away_f
                                    rel_f = rel_a_kick
                                else:
                                    af = 8
                                    rel_f = 0
                                continue
                            _step(session, "LEFT", "A", reason="hc_ls_g_hug")
                        else:
                            _step(session, *(("LEFT", "A") if int(cur.vertical_direction) == 1 else ("LEFT",)), reason="hc_ls_g_l")
        _restore(session, snap_g, fr_g)
        return False

    # === Dispatch by destination node ===
    if want_node == 4:
        if int(session.state.samus_x) < 1880:
            if int(session.state.samus_x) < 600 and int(session.state.samus_y) > 1000:
                _walk_to_x(session, 680, tol=8, dash=True, stop_clean=False, max_frames=260, deadline=deadline)
            if not _climb_mountain_west_to_peak():
                return False, int(getattr(session, "frame", f0)) - f0, "ls_west_mtn_climb_failed"
        # Cross peak and drop cleanly down east shaft (stay x <= 2115 while y < 1140) -> enter n4!
        for f in range(860):
            if _left_room(session, ROOM_LANDING_SITE):
                return True, int(getattr(session, "frame", f0)) - f0, "ls_over_the_top_n4_ok"
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE, allow_door_exit=True):
                break
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if x >= 2115 and y < 1140:
                _step(session, "LEFT", reason="hc_ls_drop_east")
            elif x >= 2200 and lock_color and lock_color.lower() not in ("blue", "open", "none"):
                break
            elif x >= 2150 and y >= 1168 and int(cur.vertical_direction) == 0:
                _step(session, *(("RIGHT", "A", "X") if f % 8 == 0 else ("RIGHT", "A")), reason="hc_ls_hop_n4")
            elif x >= 2180 and f % 8 == 0:
                _step(session, "RIGHT", "X", reason="hc_ls_shoot_n4")
            elif int(cur.vertical_direction) == 1:
                _step(session, "RIGHT", "B", "A", reason="hc_ls_over_r")
            else:
                _step(session, "RIGHT", "B", reason="hc_ls_over_top")
        entered = _ensure_goal_door_entered(session, ROOM_LANDING_SITE, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "ls_over_the_top_n4_ok" if entered else "ls_n4_door_miss"

    if want_node == 1:
        if int(session.state.samus_x) >= 1880:
            if not _climb_east_shaft_to_peak():
                return False, int(getattr(session, "frame", f0)) - f0, "ls_east_shaft_failed"
        if int(session.state.samus_y) > 680 or int(session.state.samus_x) > 660:
            if not _run_west_to_gauntlet_base():
                return False, int(getattr(session, "frame", f0)) - f0, "ls_to_gauntlet_failed"
            if not _climb_gauntlet_cliff():
                return False, int(getattr(session, "frame", f0)) - f0, "ls_gauntlet_climb_failed"

        # Breach r37..40 bomb blocks (cols 31..38) and traverse r44..r41 stairs to n1 (8, 648)!
        cur0 = session.state
        has_screw = bool(int(cur0.equipped_items) & ram.SCREW_ATTACK_MASK)
        has_morph = bool(cur0.morph_ball)
        has_bombs = has_morph and bool(int(cur0.equipped_items) & ram.BOMBS_MASK)
        has_pb = has_morph and int(cur0.power_bombs) > 0

        if has_screw:
            phase_sa = 0
            for f in range(520):
                if _left_room(session, ROOM_LANDING_SITE):
                    return True, int(getattr(session, "frame", f0)) - f0, "ls_gauntlet_n1_ok"
                if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE, allow_door_exit=True):
                    break
                cur = session.state
                x, y = int(cur.samus_x), int(cur.samus_y)
                if x >= 460:
                    if int(cur.vertical_direction) == 0:
                        if phase_sa < 6:
                            _step(session, "RIGHT", reason="hc_ls_sa_back")
                            phase_sa += 1
                        elif phase_sa < 8:
                            _step(session, "LEFT", "B", reason="hc_ls_sa_run")
                            phase_sa += 1
                        else:
                            _step(session, "LEFT", "B", "A", reason="hc_ls_sa_spinj")
                            phase_sa = 0
                    elif int(cur.vertical_direction) == 1:
                        _step(session, "LEFT", "A", reason="hc_ls_sa_up")
                        phase_sa = 0
                    else:
                        _step(session, *(("LEFT", "A") if x >= 490 else ("LEFT",)), reason="hc_ls_sa_fall")
                        phase_sa = 0
                elif x <= 68 and y <= 652:
                    break
                else:
                    if y > 646 and int(cur.vertical_direction) == 0:
                        _step(session, "LEFT", "B", "A", reason="hc_ls_stair_j")
                    elif int(cur.vertical_direction) == 1:
                        _step(session, "LEFT", "B", "A", reason="hc_ls_stair_u")
                    else:
                        _step(session, "LEFT", "B", reason="hc_ls_to_n1")
        elif has_pb or has_bombs:
            # Settle onto r41 lip outside bomb wall, morph and breach with PB or regular bombs!
            for _ in range(40):
                if int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 665:
                    break
                _step(session, "LEFT", reason="hc_ls_b_land")
            skills._morph_down(session, max_frames=36)
            if has_pb:
                skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=20)
                pb0 = int(session.state.power_bombs)
                for f in range(16):
                    _step(session, *(("X",) if f % 2 == 0 else ()), reason="hc_ls_pb_lay")
                    if int(session.state.power_bombs) < pb0:
                        break
                skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
                for _ in range(145):
                    if _deadline_exceeded(deadline):
                        break
                    cd_chk = _get_clipdata(session)
                    if cd_chk is not None and int(cd_chk.clip[39, 37]) == 0:
                        break
                    _step(session, reason="hc_ls_pb_wait")
            else:
                for f in range(420):
                    if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE):
                        break
                    if int(session.state.samus_x) <= 465:
                        break
                    _step(session, *(("LEFT", "X") if f % 18 == 0 else ("LEFT",)), reason="hc_ls_bomb_left")
            skills._stand_up(session, max_frames=24)
            for _ in range(320):
                if _left_room(session, ROOM_LANDING_SITE):
                    return True, int(getattr(session, "frame", f0)) - f0, "ls_gauntlet_n1_ok"
                cur = session.state
                x, y = int(cur.samus_x), int(cur.samus_y)
                if x <= 68 and y <= 652:
                    break
                if y > 646 and int(cur.vertical_direction) == 0:
                    _step(session, "LEFT", "B", "A", reason="hc_ls_bstair_j")
                elif int(cur.vertical_direction) == 1:
                    _step(session, "LEFT", "B", "A", reason="hc_ls_bstair_u")
                else:
                    _step(session, "LEFT", "B", reason="hc_ls_b_n1")
        else:
            # Bomb blocks already cleared or non-bombable fallback.
            for _ in range(320):
                if _left_room(session, ROOM_LANDING_SITE):
                    return True, int(getattr(session, "frame", f0)) - f0, "ls_gauntlet_n1_ok"
                cur = session.state
                if int(cur.samus_x) <= 68 and int(cur.samus_y) <= 652:
                    break
                if int(cur.samus_y) > 646 and int(cur.vertical_direction) == 0:
                    _step(session, "LEFT", "B", "A", reason="hc_ls_ostair_j")
                else:
                    _step(session, "LEFT", "B", reason="hc_ls_o_n1")

        entered = _ensure_goal_door_entered(session, ROOM_LANDING_SITE, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "ls_gauntlet_n1_ok" if entered else "ls_n1_door_miss"

    # want_node in (2, 5) from east side (n4/n3): cross over mountain peak and head west!
    if want_node in (2, 5) and int(session.state.samus_x) >= 1880:
        if not _climb_east_shaft_to_peak():
            return False, int(getattr(session, "frame", f0)) - f0, "ls_east_shaft_failed"
        for _ in range(900):
            if _left_room(session, ROOM_LANDING_SITE):
                return True, int(getattr(session, "frame", f0)) - f0, f"ls_east_to_n{want_node}_ok"
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_LANDING_SITE, allow_door_exit=True):
                break
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if want_node == 5 and abs(x - target_px[0]) <= 36 and abs(y - target_px[1]) <= 64:
                return True, int(getattr(session, "frame", f0)) - f0, "ls_east_to_n5_ok"
            if want_node == 2 and x <= 70:
                break
            if want_node == 2 and 1080 <= x <= 1260 and y >= 1140 and int(cur.vertical_direction) == 0:
                _step(session, "LEFT", "B", "A", reason="hc_ls_n2_ship")
            else:
                _step(session, "LEFT", "B", reason="hc_ls_west")
        if want_node == 2:
            entered = _ensure_goal_door_entered(session, ROOM_LANDING_SITE, target_px, lock_color=lock_color, deadline=deadline)
            return entered, int(getattr(session, "frame", f0)) - f0, "ls_east_to_n2_ok" if entered else "ls_n2_door_miss"

    return False, int(getattr(session, "frame", f0)) - f0, "ls_unhandled_edge"


def solve_colosseum(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Colosseum (``0xD72A``) ``n1 -> n3/n2`` Gravity-only sand-bounce & wall-jump solver.

    Clears chasing Mochtroids (``0xD8FF``) from safe stone pads/pillars while
    crossing Colosseum west-to-east via shallow quicksand bounces (breaking spin
    with ``R`` before sand + crisp rising-edge ``A`` jump out) and grapple/solid
    pillar wall-jumps (``col 34 -> col 63 -> col 95`` with overhang clearance),
    then:
    - ``to_node == 3`` (``1784, 136``): full-speed dash-jump from ``col 93..95``
      into ``col 108`` wall + 1 wall-kick onto ``n3`` ledge.
    - ``to_node == 2`` (``1784, 392``): drops past ``col 97`` and bounces onto
      the ``r26`` ``n2`` ledge.
    """
    _ = from_node
    if int(session.state.room_id) != ROOM_COLOSSEUM:
        return False, 0, "wrong_room"
    f0 = int(getattr(session, "frame", 0))
    cd = _get_clipdata(session)
    if skills._is_morphed_state(session.state):
        skills._stand_up(session, max_frames=24)

    want_node = to_node
    if want_node is None:
        want_node = 3 if target_px[1] < 260 else 2
    if want_node not in (2, 3):
        return False, 0, "col_unhandled_target"

    def _clear_mochtroids(max_frames: int = 200, radius: int = 260, *, stand_x: int | None = None) -> None:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
        if stand_x is not None:
            _walk_to_x(session, stand_x, tol=2, stop_clean=True, max_frames=40, deadline=deadline)
        x0 = stand_x if stand_x is not None else int(session.state.samus_x)
        for f in range(max_frames):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_COLOSSEUM):
                break
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            ms = [
                e
                for e in enemies_from_ram(_get_ram(session))
                if e.enemy_id == ENEMY_MOCHTROID and abs(e.x - x) <= radius and abs(e.y - y) <= 220
            ]
            if not ms:
                break
            e = min(ms, key=lambda m: abs(m.x - x) + abs(m.y - y))
            dx, dy = e.x - x, e.y - y
            face = "RIGHT" if dx >= 0 else "LEFT"
            if abs(dx) < 16 and dy < -8:
                aim: tuple[str, ...] = ("UP",)
            elif dy < -12:
                aim = (face, "R")
            elif dy > 16:
                aim = (face, "L")
            else:
                aim = (face,)
            if f % 4 < 2:
                _step(session, *aim, "X", reason="hc_col_km")
            else:
                if x < x0 - 4:
                    _step(session, "RIGHT", reason="hc_col_kcr")
                elif x > x0 + 4:
                    _step(session, "LEFT", reason="hc_col_kcl")
                else:
                    _step(session, reason="hc_col_kw")

    def _climb_pillar_right(
        wall_x: int,
        top_y: int,
        target_x: int,
        *,
        away_f: int = 10,
        max_f: int = 680,
        stop_pad: tuple[int, int, int, int] | None = None,
        overhang_y: int | None = None,
        overhang_away_f: int = 24,
    ) -> bool:
        away_cnt = 0
        held_a = False
        pre_run = 0
        cleared_pad = False
        for _ in range(max_f):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_COLOSSEUM):
                return False
            cur = session.state
            x, y = int(cur.samus_x), int(cur.samus_y)
            if x >= target_x and y <= top_y + 24:
                return True
            if (
                stop_pad
                and not cleared_pad
                and stop_pad[0] <= x <= stop_pad[1]
                and stop_pad[2] <= y <= stop_pad[3]
                and int(cur.vertical_direction) == 0
            ):
                cleared_pad = True
                _clear_mochtroids(max_frames=200, radius=260)
                held_a = False
                pre_run = 0
                continue
            if y <= top_y and x >= wall_x - 56 and away_cnt == 0:
                if int(cur.vertical_direction) == 1:
                    _step(session, "RIGHT", "A", reason="hc_col_over_r")
                    held_a = True
                else:
                    _step(session, "RIGHT", reason="hc_col_over_f")
                    held_a = False
                continue
            if away_cnt > 0:
                _step(session, "LEFT", "A", reason="hc_col_away")
                held_a = True
                away_cnt -= 1
                continue
            if int(cur.vertical_direction) == 0:
                if held_a or (y < 416 and pre_run < 2):
                    _step(session, "RIGHT", "B", reason="hc_col_rel_a")
                    held_a = False
                    pre_run += 1
                else:
                    _step(session, "RIGHT", "B", "A", reason="hc_col_j")
                    held_a = True
                    pre_run = 0
            elif int(cur.movement_type) in (3, 20) and _has_vertical_wall_side(cd, x, y, "RIGHT") and x >= wall_x - 52:
                if _do_wall_kick(session, "LEFT", reason="hc_col_wk"):
                    away_cnt = (
                        overhang_away_f
                        if (overhang_y is not None and overhang_y - 50 <= y <= overhang_y + 90)
                        else away_f
                    )
                    held_a = True
                    continue
                _step(session, "RIGHT", "A", reason="hc_col_hug")
                held_a = True
            elif int(cur.vertical_direction) == 1:
                _step(session, "RIGHT", "B", "A", reason="hc_col_rise")
                held_a = True
            else:
                if y >= 428 and not held_a:
                    _step(session, "RIGHT", "B", "A", reason="hc_col_sand_j")
                    held_a = True
                elif y >= 428 and held_a:
                    _step(session, "RIGHT", "B", reason="hc_col_sand_rel")
                    held_a = False
                elif 408 <= y < 428 and x < wall_x - 28:
                    _step(session, "RIGHT", "R", reason="hc_col_bs")
                    held_a = False
                else:
                    _step(session, "RIGHT", "B", reason="hc_col_fall")
                    held_a = False
        return False

    # 1. Clear Mochtroid #0 at n1 (115, 122) if starting near n1.
    if int(session.state.samus_x) < 160 and int(session.state.samus_y) < 200:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)
        for f in range(80):
            ms = [
                e
                for e in enemies_from_ram(_get_ram(session))
                if e.enemy_id == ENEMY_MOCHTROID and e.x < 220 and e.y < 220
            ]
            if not ms:
                break
            _step(session, *(("RIGHT", "X") if f % 4 < 2 else ()), reason="hc_col_k0")

    # 2. Cross col 34 -> col 63 -> col 95!
    if int(session.state.samus_x) < 550:
        if not _climb_pillar_right(544, 144, 560, away_f=10, stop_pad=(278, 326, 385, 405)):
            return False, int(getattr(session, "frame", f0)) - f0, "col_pillar34_failed"
    if int(session.state.samus_x) < 1015:
        if not _climb_pillar_right(1008, 112, 1020, away_f=10, stop_pad=(738, 764, 385, 405)):
            return False, int(getattr(session, "frame", f0)) - f0, "col_pillar63_failed"
        for _ in range(35):
            if int(session.state.vertical_direction) == 0 and 1008 <= int(session.state.samus_x) <= 1054:
                break
            cx = int(session.state.samus_x)
            _step(session, *(("RIGHT",) if cx < 1044 else (("LEFT",) if cx > 1052 else ())), reason="hc_col_l63")
        _clear_mochtroids(max_frames=200, radius=260, stand_x=1050)
    if int(session.state.samus_x) < 1495:
        if not _climb_pillar_right(1520, 112, 1500, away_f=10, overhang_y=235, overhang_away_f=24):
            return False, int(getattr(session, "frame", f0)) - f0, "col_pillar95_failed"

    # 3A. Target n3 (top-right door 1784, 136): dash-jump RIGHT+B+A off col 95 -> wall-kick col 108 -> n3!
    if want_node == 3:
        snap93, fr93 = _snapshot(session)
        reached_n3 = False
        for jx in (1526, 1530, 1534, 1522):
            if _deadline_exceeded(deadline):
                _restore(session, snap93, fr93)
                return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
            _restore(session, snap93, fr93)
            _walk_to_x(session, 1492, tol=2, stop_clean=True, max_frames=35, deadline=deadline)
            jumped = False
            aw = 0
            for _ in range(220):
                cur = session.state
                x, y = int(cur.samus_x), int(cur.samus_y)
                if x >= 1732 and y <= 152:
                    reached_n3 = True
                    break
                if aw > 0:
                    _step(session, "LEFT", "A", reason="hc_col_aw108")
                    aw -= 1
                    continue
                if not jumped:
                    if x >= jx and int(cur.vertical_direction) == 0:
                        jumped = True
                        _step(session, "RIGHT", "B", "A", reason="hc_col_j95")
                    else:
                        _step(session, "RIGHT", "B", reason="hc_col_r95")
                elif int(cur.movement_type) in (3, 20) and _has_vertical_wall_side(cd, x, y, "RIGHT") and x >= 1705 and y <= 345:
                    if _do_wall_kick(session, "LEFT", reason="hc_col_wk108"):
                        aw = 10
                        continue
                    _step(session, "RIGHT", "A", reason="hc_col_h108")
                elif int(cur.vertical_direction) == 1:
                    _step(session, "RIGHT", "B", "A", reason="hc_col_u95")
                else:
                    _step(session, "RIGHT", "B", reason="hc_col_f95")
            if reached_n3:
                break
        if not reached_n3:
            _restore(session, snap93, fr93)
            return False, int(getattr(session, "frame", f0)) - f0, "col_n3_jump_failed"
        entered = _ensure_goal_door_entered(session, ROOM_COLOSSEUM, target_px, lock_color=lock_color, deadline=deadline)
        return entered, int(getattr(session, "frame", f0)) - f0, "col_n1_to_n3_ok" if entered else "col_n3_door_miss"

    # 3B. Target n2 (bottom-right door 1784, 392): drop right off col 97 and bounce onto r26 n2 ledge!
    for _ in range(140):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_COLOSSEUM):
            return False, int(getattr(session, "frame", f0)) - f0, "aborted"
        if int(session.state.samus_y) >= 340 and int(session.state.samus_x) >= 1612:
            break
        _step(session, *(("RIGHT", "B") if int(session.state.samus_x) < 1628 else ()), reason="hc_col_drop_n2")
    if not _climb_pillar_right(1712, 400, 1724, away_f=8, max_f=320):
        return False, int(getattr(session, "frame", f0)) - f0, "col_n2_ledge_failed"
    entered = _ensure_goal_door_entered(session, ROOM_COLOSSEUM, target_px, lock_color=lock_color, deadline=deadline)
    return entered, int(getattr(session, "frame", f0)) - f0, "col_n1_to_n2_ok" if entered else "col_n2_door_miss"


def solve_m9_climb_wall(
    session: Any,
    target_px: tuple[int, int],
    *,
    room_id: int,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Unified fallback climb solver for M9 climb walls (Climb Supers, Bubble Mountain, Cathedral)."""
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    has_bombs = bool(st.morph_ball) and bool(int(st.equipped_items) & ram.BOMBS_MASK)
    has_sb = bool(st.morph_ball) and bool(int(st.collected_items) & ram.SPRING_BALL_MASK)
    ib0 = item_bits_snapshot(session.env) if goal_kind == "item" else b""

    def _done() -> bool:
        if goal_kind == "item":
            return item_bits_snapshot(session.env) != ib0
        if goal_kind == "door":
            return _left_room(session, room_id)
        return math.hypot(int(session.state.samus_x) - target_px[0], int(session.state.samus_y) - target_px[1]) <= 28.0

    # Try reactive nav first with generous stall allowance, then IBJ / Mid-Air Spring Ball / WallJump beam!
    r_nav = reactive_nav.run_reactive_nav(
        session,
        target_px,
        goal_kind=goal_kind,
        lock_color=lock_color,
        max_frames=720,
        restore_on_fail=False,
        deadline=deadline,
    )
    if r_nav.reached or _done():
        return True, int(getattr(session, "frame", f0)) - f0, f"m9_{room_id:04x}_reactive_ok"

    if int(session.state.samus_y) > target_px[1] + 48:
        if has_sb and int(session.state.samus_y) - target_px[1] <= 210:
            ok_sb, _, _ = perform_midair_spring_ball_jump(
                session,
                target_px,
                stop_pred=_done,
                deadline=deadline,
            )
            if ok_sb or _done():
                return True, int(getattr(session, "frame", f0)) - f0, f"m9_{room_id:04x}_sb_ok"
        if has_bombs:
            ok_ibj, _, _ = perform_vertical_ibj(
                session,
                target_y=target_px[1],
                target_x=int(session.state.samus_x),
                x_tol=3,
                max_frames=900,
                top_steer_dir="RIGHT" if target_px[0] > int(session.state.samus_x) else "LEFT",
                stop_pred=_done,
                deadline=deadline,
            )
            if ok_ibj or _done():
                return True, int(getattr(session, "frame", f0)) - f0, f"m9_{room_id:04x}_ibj_ok"

    ok_wj, _, _ = perform_hard_walljump_climb(
        session,
        target_px,
        goal_kind=goal_kind,
        max_frames=480,
        jobs=jobs,
        deadline=deadline,
    )
    if ok_wj or _done():
        return True, int(getattr(session, "frame", f0)) - f0, f"m9_{room_id:04x}_wj_ok"
    return False, int(getattr(session, "frame", f0)) - f0, f"m9_{room_id:04x}_failed"


# ---------------------------------------------------------------------------
# Unified Wave-2 Dispatcher Interface
# ---------------------------------------------------------------------------


def can_handle_hard_climb(
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
) -> bool:
    """Return True if ``try_hard_climb_solver`` owns this room edge or Hard strategy."""
    _ = (from_node, to_node, goal_kind)
    if int(room_id) in HARD_CLIMB_ROOMS:
        return True
    blob = " ".join(str(s).lower() for s in strat_names)
    return any(
        kw in blob
        for group in (
            _IBJ_STRAT_KEYWORDS,
            _HBJ_STRAT_KEYWORDS,
            _SPRING_BALL_KEYWORDS,
            _FROZEN_ENEMY_KEYWORDS,
            _WALLJUMP_KEYWORDS,
            _CRUMBLE_RETURN_KEYWORDS,
        )
        for kw in group
    )


def try_hard_climb_solver(
    session: Any,
    target_px: tuple[int, int],
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Single Wave-2 dispatch entry point for all Map Rando Hard climb solvers.

    Dispatches room-specific Hard notables first (0 RAM writes; safe snapshot
    restore on miss so callers can seamlessly fall through to other tiers), then
    falls back to generalized Hard technique primitives driven by ``strat_names``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    rid = int(room_id)
    if int(session.state.room_id) != rid:
        return False, 0, "room_id_mismatch"

    snap, frame = _snapshot(session)
    strat_blob = " ".join(str(s).lower() for s in strat_names)

    def _finish(res: tuple[bool, int, str]) -> tuple[bool, int, str]:
        ok, used, detail = res
        if not ok:
            _restore(session, snap, frame)
            return False, 0, detail
        # If door transition just started (game_state=9 fadeout before door_transition!=0), advance until settled.
        if goal_kind == "door" and int(session.state.room_id) == rid and int(session.state.door_transition) == 0 and int(session.state.game_state) in (9, 10, 11):
            for _ in range(30):
                if int(session.state.room_id) != rid or int(session.state.door_transition) != 0:
                    break
                _step(session, reason="hc_door_fade")
                used += 1
        return True, used, detail

    # 1. Exact Hard Notables & Priority Climb Rooms
    if rid == ROOM_GOLDEN_TORIZO and (
        (from_node == 1 and to_node == 3)
        or (from_node == 3 and to_node == 1)
        or any(k in strat_blob for k in _HBJ_STRAT_KEYWORDS)
    ):
        return _finish(
            solve_golden_torizo_hbj(
                session, target_px, from_node=from_node, to_node=to_node,
                goal_kind=goal_kind, item_plm_slot=item_plm_slot, deadline=deadline,
            )
        )

    if rid == ROOM_CRUMBLE_SHAFT and (to_node == 3 or "sova" in strat_blob):
        return _finish(
            solve_crumble_shaft_frozen_sova(
                session, target_px, item_plm_slot=item_plm_slot, deadline=deadline,
            )
        )

    if rid == ROOM_AQUEDUCT and (to_node == 6 or "snail" in strat_blob):
        return _finish(
            solve_aqueduct_snail_climb(
                session, target_px, from_node=from_node, to_node=to_node,
                lock_color=lock_color, deadline=deadline,
            )
        )

    if rid == ROOM_BOTWOON_HALLWAY and (
        (from_node in (1, 2) and to_node in (1, 2) and from_node != to_node)
        or "mochtroid" in strat_blob
    ):
        return _finish(
            solve_botwoon_hallway_mochtroid_clip(
                session, target_px, from_node=from_node, to_node=to_node,
                lock_color=lock_color, deadline=deadline, jobs=jobs,
            )
        )

    if rid == ROOM_DOUBLE_CHAMBER and (to_node in (1, 3, 4) or "kamer" in strat_blob):
        return _finish(
            solve_double_chamber(
                session, target_px, from_node=from_node, to_node=to_node,
                goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=jobs,
            )
        )

    if rid == ROOM_PARLOR and (from_node == 5 or "alcatraz" in strat_blob):
        return _finish(
            solve_parlor_alcatraz_escape(session, target_px, deadline=deadline, jobs=jobs)
        )

    if rid == ROOM_LANDING_SITE and (
        to_node in (1, 2, 4, 5) or any(k in strat_blob for k in ("over the top", "gauntlet"))
    ):
        return _finish(
            solve_landing_site(
                session, target_px, from_node=from_node, to_node=to_node,
                lock_color=lock_color, deadline=deadline,
            )
        )

    if rid == ROOM_COLOSSEUM and (to_node in (2, 3) or (from_node == 1 and target_px[0] > 1600)):
        return _finish(
            solve_colosseum(
                session, target_px, from_node=from_node, to_node=to_node,
                lock_color=lock_color, deadline=deadline,
            )
        )

    if rid == ROOM_GREEN_HILL and (to_node == 3 or (from_node == 4 and target_px[0] > 1400)):
        return _finish(
            solve_green_hill_n4_to_n3(session, target_px, lock_color=lock_color, deadline=deadline)
        )

    if rid == ROOM_GREEN_HILL and ((from_node == 1 and to_node == 2) or "top right door" in strat_blob):
        return _finish(
            solve_green_hill_top_right_walljump(session, target_px, lock_color=lock_color, deadline=deadline)
        )

    if rid == ROOM_FISH_TANK and (to_node == 4 or "top left direct" in strat_blob):
        return _finish(
            solve_fish_tank_top_left_jump(session, target_px, lock_color=lock_color, deadline=deadline, jobs=jobs)
        )

    if rid == ROOM_BLUE_BRINSTAR_ETANK and (
        to_node in (2, 3)
        or any(k in strat_blob for k in (*_IBJ_STRAT_KEYWORDS, *_SPRING_BALL_KEYWORDS, *_CRUMBLE_RETURN_KEYWORDS))
    ):
        return _finish(
            solve_blue_brinstar_etank(
                session, target_px, from_node=from_node, to_node=to_node,
                goal_kind=goal_kind, strat_names=strat_names, lock_color=lock_color,
                deadline=deadline, jobs=jobs,
            )
        )

    if rid == ROOM_BIG_PINK and (to_node == 4 or any(k in strat_blob for k in _CRUMBLE_RETURN_KEYWORDS)):
        return _finish(
            solve_big_pink_crumble_return(session, target_px, lock_color=lock_color, deadline=deadline, jobs=jobs)
        )

    if rid == ROOM_HIJUMP_ETANK and (to_node == 4 or (goal_kind == "item" and target_px[0] < 220)):
        return _finish(
            solve_hijump_etank_n2_to_n4(
                session, target_px, item_plm_slot=item_plm_slot, deadline=deadline,
            )
        )

    if rid == ROOM_HIJUMP_ETANK and (to_node in (2, 3) or any(k in strat_blob for k in _CRUMBLE_RETURN_KEYWORDS)):
        return _finish(
            solve_hijump_etank_crumble_return(session, target_px, lock_color=lock_color, deadline=deadline)
        )

    if rid == ROOM_SCREW_ATTACK and to_node in (2, 3):
        return _finish(
            solve_screw_attack_room_climb(session, target_px, lock_color=lock_color, deadline=deadline, jobs=jobs)
        )

    if rid == ROOM_WORST_ROOM and to_node in (1, 3):
        return _finish(
            solve_worst_room_climb(session, target_px, lock_color=lock_color, deadline=deadline, jobs=jobs)
        )

    if rid == ROOM_BUBBLE_MOUNTAIN and to_node in (1, 6, 7):
        res_bm = solve_bubble_mountain_climb(
            session, target_px, to_node=to_node, lock_color=lock_color, deadline=deadline, jobs=jobs,
        )
        if res_bm[0] or (bool(session.state.morph_ball) and bool(int(session.state.equipped_items) & ram.BOMBS_MASK)):
            return _finish(res_bm)
        _restore(session, snap, frame)

    if rid == ROOM_HALFIE_CLIMB and to_node == 3:
        return _finish(
            solve_halfie_climb_n3(
                session, target_px, lock_color=lock_color, deadline=deadline,
            )
        )

    if rid in (ROOM_CLIMB_SUPERS, ROOM_BUBBLE_MOUNTAIN, ROOM_CATHEDRAL):
        return _finish(
            solve_m9_climb_wall(
                session, target_px, room_id=rid, goal_kind=goal_kind,
                lock_color=lock_color, deadline=deadline, jobs=jobs,
            )
        )

    # 2. Generalized Strategy-Driven Dispatch (for all other Hard rooms!)
    if any(k in strat_blob for k in _HBJ_STRAT_KEYWORDS):
        return _finish(
            perform_horizontal_bomb_jump(session, target_px[0], deadline=deadline)
        )

    if any(k in strat_blob for k in _IBJ_STRAT_KEYWORDS):
        want_jump = "jump" in strat_blob
        want_pb = "power bomb" in strat_blob or "powerbomb" in strat_blob
        return _finish(
            perform_vertical_ibj(
                session,
                target_y=target_px[1],
                target_x=target_px[0] if abs(target_px[0] - int(session.state.samus_x)) <= 48 else None,
                jump_into=want_jump,
                power_bomb_at_y=(int(session.state.samus_y) - 64) if want_pb else None,
                top_steer_dir="RIGHT" if target_px[0] > int(session.state.samus_x) else "LEFT",
                deadline=deadline,
            )
        )

    if any(k in strat_blob for k in _SPRING_BALL_KEYWORDS):
        return _finish(
            perform_midair_spring_ball_jump(session, target_px, deadline=deadline)
        )

    if "snail" in strat_blob:
        return _finish(perform_snail_climb(session, target_px, deadline=deadline))

    if "mochtroid" in strat_blob:
        return _finish(perform_mochtroid_ice_clip(session, target_px[1], deadline=deadline))

    if any(k in strat_blob for k in _FROZEN_ENEMY_KEYWORDS):
        return _finish(freeze_and_step_on_enemy(session, deadline=deadline))

    if "crouch jump" in strat_blob or "down grab" in strat_blob:
        return _finish(perform_crouch_jump_down_grab(session, target_px, deadline=deadline))

    if "two tile squeeze" in strat_blob or "two-tile squeeze" in strat_blob:
        return _finish(perform_two_tile_squeeze(session, target_px, deadline=deadline))

    if "lateral mid-air morph" in strat_blob or "lateral midair morph" in strat_blob:
        return _finish(perform_lateral_midair_morph(session, target_px, deadline=deadline))

    if any(k in strat_blob for k in _WALLJUMP_KEYWORDS):
        return _finish(
            perform_hard_walljump_climb(
                session,
                target_px,
                goal_kind=goal_kind,
                sunken_one_tile="sunken" in strat_blob,
                jobs=jobs,
                deadline=deadline,
            )
        )

    return False, 0, "not_handled"


__all__ = [
    "BombSlot",
    "HARD_CLIMB_ROOMS",
    "bomb_slots_from_ram",
    "can_handle_hard_climb",
    "freeze_and_step_on_enemy",
    "item_bits_snapshot",
    "perform_crouch_jump_down_grab",
    "perform_hard_walljump_climb",
    "perform_horizontal_bomb_jump",
    "perform_lateral_midair_morph",
    "perform_midair_spring_ball_jump",
    "perform_mochtroid_ice_clip",
    "perform_snail_climb",
    "perform_space_jump_climb",
    "perform_two_tile_squeeze",
    "perform_vertical_ibj",
    "perform_wall_jump_instant_morph",
    "projectile_count_from_ram",
    "set_equipment_item_enabled",
    "solve_aqueduct_snail_climb",
    "solve_big_pink_crumble_return",
    "solve_blue_brinstar_etank",
    "solve_botwoon_hallway_mochtroid_clip",
    "solve_bubble_mountain_climb",
    "solve_colosseum",
    "solve_crumble_shaft_frozen_sova",
    "solve_double_chamber",
    "solve_double_chamber_kamer_climb",
    "solve_fish_tank_top_left_jump",
    "solve_golden_torizo_hbj",
    "solve_green_hill_n4_to_n3",
    "solve_green_hill_top_right_walljump",
    "solve_halfie_climb_n3",
    "solve_hijump_etank_crumble_return",
    "solve_hijump_etank_n2_to_n4",
    "solve_landing_site",
    "solve_m9_climb_wall",
    "solve_parlor_alcatraz_escape",
    "solve_screw_attack_room_climb",
    "solve_worst_room_climb",
    "try_hard_climb_solver",
]
