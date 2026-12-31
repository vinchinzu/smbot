"""Map Rando Insane+ acrobatic movement, jump, and bomb-jump solvers.

Cohesive, 100% Clean (read-only WRAM + real SNES-12 controller inputs only)
solvers targeting genuinely NEW MapRandomizer v123b **Insane+** movement
techniques with zero overlap with :mod:`super_metroid.maprando.hard_climb_solvers`:

1. **Spring Fling & Chained Mid-Air Spring Ball** (``canSpringFling``,
   ``canSpringBallJumpMidAir``): The Moat (``0x95FF`` ``n1 -> n2/n3``) — crosses
   the entire Moat with ``Morph + SpringBall`` ONLY (NO Gravity, NO Hi-Jump, NO
   Space Jump, NO Speed Booster, NO Grapple, NO Bombs), grabbing the Moat item
   mid-flight, landing on the 1-tile pillar, and flinging at ``mx = 3.25 px/f``
   onto the right door ledge.
2. **Gravity Jump** (``canGravityJump``): Mt. Everest (``0xD0B9`` ``n2 -> peak / n5``)
   and Fish Tank (``0xD017``) — initiates an underwater jump with Gravity Suit
   equipped, pauses and unequips Gravity Suit mid-ascent to retain full dry-air
   launch velocity under 1/4 underwater gravity, rocketing **380–397 px (25 tiles,
   3.6x normal jump height)** straight up through deep Maridia water.
3. **Bootless 2-Wide Underwater Wall Jump** (``canBootless2WideUWJ``,
   ``canSuitlessMaridia``): Crab Shaft (``0xD1A3`` ``n1 -> n4``) — **ZERO ITEMS**
   (Power Beam only; no Gravity, no Hi-Jump, no Space Jump, no Morph): clears
   blocking Sciser damageless and chains 400+ consecutive 2-wide underwater wall
   jumps from the bottom floor (``y = 651``) out onto the top platform (``y <= 172``).
4. **Ceiling Bomb Jump** (``canCeilingBombJump``): Acid Statue Room (``0xB1E5``
   ``n1 -> n3``) — ``Varia + Morph + Bombs`` ONLY: ascends to the flat ceiling
   and phase-locks a 3-bomb 20-frame cadence to glide 241 px damageless across
   Lower Norfair's acid pool directly onto the Acid Chozo Statue floor.
5. **Bomb Jump Water Escape into IBJ** (``canBombJumpWaterEscape``,
   ``canJumpIntoIBJ``): Blue Brinstar Boulder Room (``0xA1AD`` ``n3/n2 -> n2``)
   — ``Morph + Bombs`` ONLY: opens the right blue door from underwater, times the
   receding high tide via read-only ``$195E``, drops a dry-air mid-air morph bomb
   on descent, catches the dry-air blast above the water line, chains staggered
   IBJ to ``y <= 108``, and rolls straight through the open right door.
6. **Consecutive Crumble Jump Climb** (``canCrumbleJump``): Crumble Shaft
   (``0xA8F8`` ``n2 -> n1``) — ``Varia`` ONLY (no Hi-Jump, no Space Jump, no
   Morph, no wall jumps): climbs all 10 disappearing crumble platforms via
   rollout-selected consecutive jumps and leaps off the top crumble block through
   door ``n1``.
7. **Open-Air Diagonal Bomb Jump** (``canDiagonalBombJump``): Climb Supers Room
   (``0x99F9``) — ``Morph + Bombs`` ONLY: extends exact NTSC double-bomb cadence
   with a coupled horizontal ramp to soar diagonally across open air above the
   34-tile spike chasm.

ZERO RAM writes anywhere in this module: 100% Clean SNES-12 inputs, read-only
WRAM inspection, and save/restore lookahead rollouts only (strictly skipped under
``LiveGuardEnv``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import time
from typing import Any

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.combat.enemies.scan import enemies_from_ram
from super_metroid.maprando import hard_climb_solvers as hcs
from super_metroid.maprando import reactive_nav
from super_metroid.maprando import skills
from super_metroid.maprando.live import is_live_guarded_env
from super_metroid.routes.skills import beam

# ---------------------------------------------------------------------------
# Read-only WRAM addresses & constants
# ---------------------------------------------------------------------------

_ADDR_PAUSE_INDEX = 0x0727
_ADDR_PAUSE_SCREEN_MODE = 0x0763
_ADDR_EQUIP_CATEGORY = 0x0755
_ADDR_RESERVE_MODE = 0x09C0
_ADDR_RESERVE_ENERGY = 0x09D6
_ADDR_FX_Y = 0x195E

_GS_PAUSE_FADEOUT = 12
_GS_PAUSE_ACTIVE = 15
_GS_UNPAUSE_FADEIN = 18
_GS_AUTO_RESERVE = 27

_SETTLED_MORPH_POSES: frozenset[int] = frozenset(
    {
        0x1D,
        0x1E,
        0x1F,
        0x20,
        0x31,
        0x32,
        0x41,
        0x42,
        0x43,
        0x7B,
        0x7C,
        0x7D,
        0x7E,
        0x7F,
        0x80,
    }
)

_MORPH_POSES: frozenset[int] = frozenset(
    {
        0x1D,
        0x1E,
        0x1F,
        0x31,
        0x32,
        0x37,
        0x38,
        0x41,
        0x42,
        0x43,
        0x79,
        0x7A,
        0x7B,
        0x7C,
        0x7D,
        0x7E,
        0x7F,
        0x80,
    }
)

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

# Room IDs owned by Insane+ movement solvers
ROOM_THE_MOAT = 0x95FF
ROOM_CLIMB = 0x96BA
ROOM_CLIMB_SUPERS = 0x99F9
ROOM_BOULDER_ROOM = 0xA1AD
ROOM_ICE_BEAM_SNAKE = 0xA8B9
ROOM_CRUMBLE_SHAFT = 0xA8F8
ROOM_ACID_STATUE = 0xB1E5
ROOM_FISH_TANK = 0xD017
ROOM_MT_EVEREST = 0xD0B9
ROOM_RED_FISH_ROOM = 0xD104
ROOM_CRAB_SHAFT = 0xD1A3

INSANE_MOVEMENT_ROOMS: frozenset[int] = frozenset(
    {
        ROOM_THE_MOAT,
        ROOM_CLIMB,
        ROOM_CLIMB_SUPERS,
        ROOM_BOULDER_ROOM,
        ROOM_ICE_BEAM_SNAKE,
        ROOM_CRUMBLE_SHAFT,
        ROOM_ACID_STATUE,
        ROOM_FISH_TANK,
        ROOM_MT_EVEREST,
        ROOM_RED_FISH_ROOM,
        ROOM_CRAB_SHAFT,
    }
)

_SPRING_FLING_KEYWORDS = ("spring fling", "springfling")
_GRAVITY_JUMP_KEYWORDS = ("gravity jump", "gravityjump")
_BOOTLESS_UWJ_KEYWORDS = (
    "bootless 2-wide",
    "bootless uwj",
    "underwater wall jump",
    "underwater walljump",
    "2wideuwj",
    "uwj",
)
_CEILING_BJ_KEYWORDS = ("ceiling bomb jump", "ceilingbombjump", "ceiling bj")
_WATER_ESCAPE_KEYWORDS = (
    "bomb jump water escape",
    "bombjumpwaterescape",
    "water escape",
)
_CRUMBLE_JUMP_KEYWORDS = ("crumble jump", "crumblejump", "consecutive crumble")
_DIAGONAL_BJ_KEYWORDS = ("diagonal bomb jump", "diagonalbombjump", "dbj")

_ALL_MOVEMENT_KEYWORDS = (
    _SPRING_FLING_KEYWORDS
    + _GRAVITY_JUMP_KEYWORDS
    + _BOOTLESS_UWJ_KEYWORDS
    + _CEILING_BJ_KEYWORDS
    + _WATER_ESCAPE_KEYWORDS
    + _CRUMBLE_JUMP_KEYWORDS
    + _DIAGONAL_BJ_KEYWORDS
)


# ---------------------------------------------------------------------------
# Clean read-only WRAM & session helpers (ZERO RAM writes, ZERO opposing D-pad)
# ---------------------------------------------------------------------------


def _clamp_jobs(jobs: int) -> int:
    return max(1, min(4, int(jobs) if jobs else 4))


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= float(deadline)


def _get_ram(session: Any) -> Any:
    env = getattr(session, "env", None)
    return env.get_ram() if (env is not None and hasattr(env, "get_ram")) else None


def _step(session: Any, *names: str, reason: str = "insane_move") -> ram.SuperMetroidState:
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


def _alive(session: Any, start_room: int, *, allow_door_exit: bool = False) -> bool:
    st = session.state
    if int(st.game_state) in ram.GS_DEAD or int(st.health) <= 0:
        return False
    if not allow_door_exit and int(st.room_id) != start_room:
        return False
    return True


def _left_room(session: Any, start_room: int) -> bool:
    st = session.state
    return int(st.room_id) != start_room or int(st.game_state) in (9, 10, 11)


def _morph_in_place(session: Any, *, max_frames: int = 24) -> bool:
    for i in range(max_frames):
        if int(session.state.pose) in _MORPH_POSES:
            return True
        _step(session, "DOWN", reason="im_morph") if (i % 2 == 0) else _step(session, reason="im_morph_w")
    return int(session.state.pose) in _MORPH_POSES


def _unmorph_in_place(session: Any, *, max_frames: int = 40) -> bool:
    for i in range(max_frames):
        st = session.state
        if int(st.pose) in (0x01, 0x02) and int(st.vertical_direction) == 0:
            return True
        _step(session, "UP", reason="im_unmorph") if (i % 2 == 0) else _step(session, reason="im_unmorph_w")
    return int(session.state.pose) not in _MORPH_POSES


def _walk_to_x(
    session: Any,
    target_x: int,
    *,
    tol: int = 1,
    dash: bool = False,
    settle_frames: int = 8,
    max_frames: int = 240,
    deadline: float | None = None,
) -> bool:
    start_room = int(session.state.room_id)
    for _ in range(max_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            return False
        dx = target_x - int(session.state.samus_x)
        if abs(dx) <= tol:
            break
        d = "RIGHT" if dx > 0 else "LEFT"
        if dash and abs(dx) > 24:
            _step(session, d, "B", reason="im_dash_x")
        else:
            _step(session, d, reason="im_walk_x")
    for _ in range(settle_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            return False
        _step(session, reason="im_settle_x")
    return abs(int(session.state.samus_x) - target_x) <= tol + 2


def _read_fx_y(session: Any) -> int:
    w = _get_ram(session)
    return int(ram.ram_u16(w, _ADDR_FX_Y)) if w is not None else 0xFFFF


# ---------------------------------------------------------------------------
# Primitive 1: Clean Pause-Menu Equipment Toggle with gs=12 / gs=18 Buffering
# ---------------------------------------------------------------------------


def pause_toggle_equipment_buffered(
    session: Any,
    item_mask: int,
    enabled: bool,
    *,
    gs12_dir: str | None = None,
    gs12_dir_from: int = 0,
    gs12_a_from: int | None = None,
    gs18_dir: str | None = None,
    gs18_a_from: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Toggle a collected equipment bit (``$09A2``) via Clean Pause-menu inputs.

    Supports exact NTSC fade-out (``gs=12``) and fade-in (``gs=18``) buffering
    required by both **Spring Fling** (``canSpringFling``) and **Gravity Jump**
    (``canGravityJump``):

    - During ``gs=12`` (~28 frames before ``gs=15`` freezes gameplay), Samus
      remains active; pressing ``gs12_dir`` / ``A`` at ``f >= gs12_a_from``
      initiates a Spring Ball jump or underwater Gravity jump immediately before
      the equipment screen opens.
    - During ``gs=18`` unpause fade-in, holding ``gs18_dir`` and/or ``A`` from
      ``gs18_a_from`` preserves full fling velocity (``mx = 3.25``) or dry-air
      Gravity Jump upward velocity under underwater gravity.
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

    # 1. Press START and buffer gs=12 fadeout inputs until Pause screen (gs=15).
    _step(session, "START", reason="im_pause_open")
    f12 = 0
    for _ in range(75):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0
        gs = int(session.state.game_state)
        if gs == _GS_PAUSE_ACTIVE:
            break
        if gs == _GS_PAUSE_FADEOUT:
            btns: list[str] = []
            if gs12_dir is not None and f12 >= gs12_dir_from:
                btns.append(gs12_dir)
            if gs12_a_from is not None and f12 >= gs12_a_from:
                btns.append("A")
            _step(session, *btns, reason="im_pause_gs12")
            f12 += 1
        else:
            _step(session, reason="im_pause_wait")
    if int(session.state.game_state) != _GS_PAUSE_ACTIVE:
        return False, int(getattr(session, "frame", f0)) - f0

    # 2. Switch from Map screen ($0727 == 0) to Equipment screen ($0727 == 1).
    for _ in range(90):
        w = _get_ram(session)
        if w is None:
            break
        pidx = ram.ram_u16(w, _ADDR_PAUSE_INDEX)
        pmode = ram.ram_u16(w, _ADDR_PAUSE_SCREEN_MODE)
        if pidx == 1 and pmode == 1:
            break
        _step(session, "R", reason="im_pause_r") if pidx == 0 else _step(session, reason="im_pause_fade")
    for _ in range(8):
        _step(session, reason="im_equip_settle")

    # 3. Move cursor to target equipment category column (2=Suits/Misc, 3=Boots).
    for _ in range(10):
        w = _get_ram(session)
        if w is None or int(w[_ADDR_EQUIP_CATEGORY]) == target_cat:
            break
        cur_cat = int(w[_ADDR_EQUIP_CATEGORY])
        _step(session, "RIGHT" if cur_cat < target_cat else "LEFT", reason="im_equip_cat")
        for _ in range(4):
            _step(session, reason="im_equip_cat_w")

    # 4. Scan rows in column and toggle the exact target mask bit (undo any miss).
    toggled = False
    for _ in range(10):
        before_eq = int(session.state.equipped_items)
        _step(session, "A", reason="im_equip_probe")
        for _ in range(3):
            _step(session, reason="im_equip_probe_w")
        after_eq = int(session.state.equipped_items)
        diff = before_eq ^ after_eq
        if diff == item_mask and bool(after_eq & item_mask) == enabled:
            toggled = True
            break
        if diff != 0:
            _step(session, "A", reason="im_equip_undo")
            for _ in range(3):
                _step(session, reason="im_equip_undo_w")
        _step(session, "DOWN", reason="im_equip_down")
        for _ in range(4):
            _step(session, reason="im_equip_down_w")

    # 5. Unpause back to ordinary gameplay (gs=8), buffering gs=18 fade-in inputs.
    _step(session, "START", reason="im_pause_close")
    f18 = 0
    for _ in range(95):
        gs = int(session.state.game_state)
        if gs == ram.GS_ORDINARY:
            break
        if gs == _GS_UNPAUSE_FADEIN:
            btns18: list[str] = []
            if gs18_dir is not None:
                btns18.append(gs18_dir)
            if gs18_a_from is not None and f18 >= gs18_a_from:
                btns18.append("A")
            _step(session, *btns18, reason="im_unpause_gs18")
            f18 += 1
        else:
            _step(session, reason="im_unpause_w")

    ok = toggled and bool(int(session.state.equipped_items) & item_mask) == enabled
    return ok, int(getattr(session, "frame", f0)) - f0


# ---------------------------------------------------------------------------
# Primitive 2: Spring Fling (canSpringFling + canSpringBallJumpMidAir)
# ---------------------------------------------------------------------------


def perform_spring_fling(
    session: Any,
    direction: str = "RIGHT",
    *,
    gs12_dir_from: int = 20,
    gs12_a_from: int = 25,
    flight_frames: int = 140,
    chain_midair_sb_at: int | None = None,
    stop_pred: Callable[[], bool] | None = None,
    brake_x: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Execute a Clean **Spring Fling** (``canSpringFling``) in Morph Ball.

    Launches a Spring Ball jump at the end of ``gs=12`` pause fade-out, unequips
    Spring Ball on the Equipment screen, and unpauses with ``direction`` held so
    Samus flings horizontally at ``mx = 3.25 px/f`` (>2x normal Morph Ball roll
    speed). Optionally chains a mid-air Spring Ball re-equip + jump
    (``canSpringBallJumpMidAir``) after ``chain_midair_sb_at`` flight frames.
    """
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    start_room = int(st.room_id)
    if not (bool(st.morph_ball) and (int(st.collected_items) & ram.SPRING_BALL_MASK)):
        return False, 0, "missing_morph_or_springball"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    if int(st.pose) not in _MORPH_POSES:
        if not _morph_in_place(session):
            return False, int(getattr(session, "frame", f0)) - f0, "morph_failed"
        for _ in range(8):
            _step(session, reason="im_sf_settle")

    if not (int(session.state.equipped_items) & ram.SPRING_BALL_MASK):
        ok_eq, _ = pause_toggle_equipment_buffered(
            session, ram.SPRING_BALL_MASK, True, deadline=deadline
        )
        if not ok_eq:
            return False, int(getattr(session, "frame", f0)) - f0, "enable_sb_failed"

    ok_fl, _ = pause_toggle_equipment_buffered(
        session,
        ram.SPRING_BALL_MASK,
        False,
        gs12_dir=direction,
        gs12_dir_from=gs12_dir_from,
        gs12_a_from=gs12_a_from,
        gs18_dir=direction,
        deadline=deadline,
    )
    if not ok_fl:
        return False, int(getattr(session, "frame", f0)) - f0, "fling_toggle_failed"

    if chain_midair_sb_at is not None:
        for _ in range(max(0, chain_midair_sb_at)):
            if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=True):
                return False, int(getattr(session, "frame", f0)) - f0, "aborted_pre_chain"
            _step(session, direction, reason="im_sf_pre_chain")
        ok_mid, _ = pause_toggle_equipment_buffered(
            session,
            ram.SPRING_BALL_MASK,
            True,
            gs12_dir=direction,
            gs12_dir_from=0,
            gs12_a_from=None,
            gs18_dir=direction,
            gs18_a_from=0,
            deadline=deadline,
        )
        if not ok_mid:
            return False, int(getattr(session, "frame", f0)) - f0, "midair_sb_chain_failed"

    for _ in range(flight_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=True):
            return False, int(getattr(session, "frame", f0)) - f0, "died_in_fling"
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "spring_fling_ok"
        cur_x = int(session.state.samus_x)
        if brake_x is not None and ((direction == "RIGHT" and cur_x >= brake_x) or (direction == "LEFT" and cur_x <= brake_x)):
            _step(session, reason="im_sf_brake")
        elif chain_midair_sb_at is not None and int(session.state.vertical_direction) == 1:
            _step(session, direction, "A", reason="im_sf_chain_rise")
        else:
            _step(session, direction, reason="im_sf_fly")

    ok_end = True if stop_pred is None else bool(stop_pred())
    return ok_end, int(getattr(session, "frame", f0)) - f0, ("spring_fling_ok" if ok_end else "spring_fling_miss")


def solve_moat_double_spring_fling(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """The Moat (``0x95FF`` ``n1 -> n2/n3``) Double Spring Fling + Mid-Air Spring Ball.

    Crosses the entire Moat with ``Morph + SpringBall`` ONLY (NO Gravity, NO
    Hi-Jump, NO Space Jump, NO Speed Booster, NO Grapple, NO Bombs):
    1. Fling #1 launches at ``mx = 3.25``, grabs the Moat item mid-flight, and
       settles cleanly on top of the 1-tile center pillar (``x ~ 231, y = 153``).
    2. Re-equips Spring Ball on the pillar and executes Fling #2 chained with a
       mid-air Spring Ball re-equip to land cleanly on the right Moat door ledge
       (``x >= 412, y = 153``), unmorphs, and exits right door ``n2``.
    """
    if int(session.state.room_id) != ROOM_THE_MOAT:
        return False, 0, "wrong_room"
    st = session.state
    if not (bool(st.morph_ball) and (int(st.collected_items) & ram.SPRING_BALL_MASK)):
        return False, 0, "missing_morph_or_springball"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    f0 = int(getattr(session, "frame", 0))
    for _ in range(10):
        _step(session, reason="im_moat_settle")

    # Ensure starting near left dry ledge (x ~ 49, y ~ 139..155)
    if int(session.state.samus_x) > 64:
        _walk_to_x(session, 49, tol=2, max_frames=90, deadline=deadline)
    if not _morph_in_place(session):
        return False, int(getattr(session, "frame", f0)) - f0, "moat_morph_fail"
    for _ in range(10):
        _step(session, reason="im_moat_m_settle")

    # Fling #1: Left dry ledge -> grabs Moat item mid-flight -> lands on 1-tile pillar!
    def _on_pillar() -> bool:
        s = session.state
        return (
            int(s.vertical_direction) == 0
            and 220 <= int(s.samus_x) <= 242
            and 145 <= int(s.samus_y) <= 160
        )

    ok1, _, det1 = perform_spring_fling(
        session,
        "RIGHT",
        gs12_dir_from=20,
        gs12_a_from=25,
        flight_frames=185,
        stop_pred=_on_pillar,
        brake_x=231,
        deadline=deadline,
    )
    if not ok1:
        return False, int(getattr(session, "frame", f0)) - f0, f"moat_fling1_{det1}"

    if goal_kind == "item" or to_node == 3:
        return True, int(getattr(session, "frame", f0)) - f0, "moat_spring_fling_pillar_item"

    # Re-enable Spring Ball on pillar and execute Fling #2 + Mid-Air Spring Ball -> right ledge!
    ok_re, _ = pause_toggle_equipment_buffered(
        session, ram.SPRING_BALL_MASK, True, deadline=deadline
    )
    if not ok_re:
        return False, int(getattr(session, "frame", f0)) - f0, "moat_reequip_fail"

    def _on_right_ledge() -> bool:
        s = session.state
        return (
            int(s.vertical_direction) == 0
            and int(s.samus_x) >= 412
            and int(s.samus_y) <= 160
        )

    ok2, _, det2 = perform_spring_fling(
        session,
        "RIGHT",
        gs12_dir_from=24,
        gs12_a_from=29,
        flight_frames=150,
        chain_midair_sb_at=0,
        stop_pred=_on_right_ledge,
        deadline=deadline,
    )
    if not ok2:
        return False, int(getattr(session, "frame", f0)) - f0, f"moat_fling2_{det2}"

    # Unmorph cleanly on the right ledge and walk straight through right door n2!
    _unmorph_in_place(session, max_frames=36)
    if lock_color is not None and lock_color.lower() not in ("blue", "open", "gray", "grey"):
        goal_px = target_px if target_px is not None else (496, 139)
        hcs._ensure_goal_door_entered(
            session,
            ROOM_THE_MOAT,
            goal_px,
            lock_color=lock_color,
            max_frames=160,
            deadline=deadline,
        )
    if not _left_room(session, ROOM_THE_MOAT):
        for f in range(110):
            if _deadline_exceeded(deadline) or _left_room(session, ROOM_THE_MOAT):
                break
            if not _alive(session, ROOM_THE_MOAT, allow_door_exit=True):
                break
            if f % 8 == 0 and int(session.state.samus_x) <= 476:
                _step(session, "RIGHT", "X", reason="im_moat_door_shoot")
            else:
                _step(session, "RIGHT", reason="im_moat_door_walk")
    used = int(getattr(session, "frame", f0)) - f0
    if _left_room(session, ROOM_THE_MOAT):
        return True, used, "moat_double_spring_fling_door_ok"
    return (int(session.state.samus_x) >= 416), used, "moat_double_spring_fling_ledge_ok"


# ---------------------------------------------------------------------------
# Primitive 3: Gravity Jump (canGravityJump)
# ---------------------------------------------------------------------------


def perform_gravity_jump(
    session: Any,
    *,
    direction_12: str | None = "RIGHT",
    direction_18: str | None = "RIGHT",
    gs12_a_from: int = 28,
    flight_frames: int = 210,
    steer_fn: Callable[[ram.SuperMetroidState, int], str | None] | None = None,
    stop_pred: Callable[[], bool] | None = None,
    reequip_after: bool = False,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Execute a Clean **Gravity Jump** (``canGravityJump``) underwater.

    Ensures Gravity Suit is equipped before launching, presses ``START``,
    buffers the jump on ``gs=12`` (full dry-air upward launch velocity),
    unequips Gravity Suit on the Equipment screen, and unpauses holding ``A`` so
    Samus rockets **380–397 px (25 tiles, 3.6x normal jump height)** upward
    under underwater gravity.
    """
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    start_room = int(st.room_id)
    if not (int(st.collected_items) & ram.GRAVITY_MASK):
        return False, 0, "missing_gravity"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    if int(st.pose) in _MORPH_POSES:
        _unmorph_in_place(session)

    if not (int(session.state.equipped_items) & ram.GRAVITY_MASK):
        ok_on, _ = pause_toggle_equipment_buffered(
            session, ram.GRAVITY_MASK, True, deadline=deadline
        )
        if not ok_on:
            return False, int(getattr(session, "frame", f0)) - f0, "enable_gravity_failed"

    ok_gj, _ = pause_toggle_equipment_buffered(
        session,
        ram.GRAVITY_MASK,
        False,
        gs12_dir=direction_12,
        gs12_dir_from=gs12_a_from,
        gs12_a_from=gs12_a_from,
        gs18_dir=direction_18,
        gs18_a_from=0,
        deadline=deadline,
    )
    if not ok_gj:
        return False, int(getattr(session, "frame", f0)) - f0, "gravity_jump_toggle_failed"

    hit = False
    for f in range(flight_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=True):
            return False, int(getattr(session, "frame", f0)) - f0, "died_in_gravity_jump"
        if stop_pred is not None and stop_pred():
            hit = True
            break
        cur_st = session.state
        d = steer_fn(cur_st, f) if steer_fn is not None else direction_18
        btns: list[str] = []
        if d is not None:
            btns.append(d)
        if int(cur_st.vertical_direction) == 1:
            btns.append("A")
        _step(session, *btns, reason="im_gj_fly")

    if reequip_after and _alive(session, start_room):
        pause_toggle_equipment_buffered(session, ram.GRAVITY_MASK, True, deadline=deadline)

    ok_end = True if stop_pred is None else (hit or bool(stop_pred()))
    return ok_end, int(getattr(session, "frame", f0)) - f0, ("gravity_jump_ok" if ok_end else "gravity_jump_miss")


def solve_mt_everest_gravity_jump(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    to_node: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mt. Everest (``0xD0B9`` ``n2 -> central peak / upper shaft``) Gravity Jump.

    Launches a 397 px (25-tile, 3.6x normal) single underwater Gravity Jump from
    the bottom floor (``394, 955``) directly onto the high central peak
    (``493, 558``) with ``Gravity`` ONLY (zero Hi-Jump, zero Space Jump, zero
    Grapple, zero Bombs, zero damage).
    """
    _ = (target_px, to_node)
    if int(session.state.room_id) != ROOM_MT_EVEREST:
        return False, 0, "wrong_room"
    if not (int(session.state.collected_items) & ram.GRAVITY_MASK):
        return False, 0, "missing_gravity"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    f0 = int(getattr(session, "frame", 0))
    for _ in range(20):
        _step(session, reason="im_mte_settle")

    if abs(int(session.state.samus_x) - 394) > 8 and int(session.state.samus_y) >= 920:
        _walk_to_x(session, 394, tol=3, max_frames=160, deadline=deadline)

    y0 = int(session.state.samus_y)

    def _on_central_peak() -> bool:
        s = session.state
        return int(s.vertical_direction) == 0 and int(s.samus_y) <= y0 - 350

    ok, _, det = perform_gravity_jump(
        session,
        direction_12="RIGHT",
        direction_18="RIGHT",
        gs12_a_from=28,
        flight_frames=220,
        stop_pred=_on_central_peak,
        reequip_after=False,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    if ok:
        return True, used, "mt_everest_gravity_jump_peak_ok"
    return False, used, f"mt_everest_gj_{det}"


# ---------------------------------------------------------------------------
# Primitive 4: Bootless 2-Wide Underwater Wall Jump (canBootless2WideUWJ)
# ---------------------------------------------------------------------------


def perform_bootless_2wide_uwj(
    session: Any,
    *,
    left_kick_x: int = 78,
    right_kick_x: int = 81,
    target_y: int = 172,
    exit_dir: str = "RIGHT",
    max_frames: int = 6200,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Closed-loop **Bootless 2-Wide Underwater Wall Jump** climber.

    Works with **ZERO items** (no Gravity, no Hi-Jump, no Space Jump, no Morph).
    Approaches each wall in spin-jump, executes a 2-frame direction flip
    (``0x19 <-> 0x1A``) right at wall contact, alternates kick frames until
    ``pose == 0x84`` / ``0x83`` fires, and switches target wall to climb
    monotonically out of narrow 2-tile-wide underwater shafts.
    """
    f0 = int(getattr(session, "frame", 0))
    start_room = int(session.state.room_id)
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    # Launch spin-jump into the right wall if currently grounded.
    if int(session.state.vertical_direction) == 0:
        _step(session, "RIGHT", reason="im_uwj_init1")
        _step(session, "RIGHT", reason="im_uwj_init2")
        _step(session, "RIGHT", "A", reason="im_uwj_launch")

    target_wall = "RIGHT" if int(session.state.samus_x) <= (left_kick_x + right_kick_x) // 2 else "LEFT"
    phase = "approach"
    flip_f = 0
    kicks = 0

    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            return False, int(getattr(session, "frame", f0)) - f0, "died_in_uwj"
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, f"uwj_stop_ok_k{kicks}"

        st = session.state
        if int(st.vertical_direction) == 0 and int(st.samus_y) <= target_y:
            # Landed cleanly on one of the upper shelves flanking the 2-wide shaft!
            landed_x = int(st.samus_x)
            if exit_dir == "RIGHT" and landed_x <= right_kick_x:
                # Safely step onto left shelf, then hop right across the 2-tile shaft onto right shelf.
                for _ in range(15):
                    _step(session, "LEFT", reason="im_uwj_shelf_back")
                for _ in range(15):
                    _step(session, "RIGHT", reason="im_uwj_shelf_run")
                for j in range(160):
                    if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=stop_pred is not None):
                        break
                    cur = session.state
                    if j == 0 or int(cur.vertical_direction) == 1:
                        _step(session, "RIGHT", "A", reason="im_uwj_cross_rise")
                    elif int(cur.samus_x) < right_kick_x + 42:
                        _step(session, "RIGHT", reason="im_uwj_cross_land")
                    else:
                        _step(session, reason="im_uwj_cross_settle")
                    if stop_pred is not None and stop_pred():
                        return True, int(getattr(session, "frame", f0)) - f0, f"uwj_top_ok_k{kicks}"
                    cur = session.state
                    if int(cur.vertical_direction) == 0 and int(cur.samus_x) >= right_kick_x + 22 and int(cur.samus_y) <= target_y + 4:
                        return True, int(getattr(session, "frame", f0)) - f0, f"uwj_top_ok_k{kicks}"
            elif exit_dir == "LEFT" and landed_x >= left_kick_x:
                for _ in range(15):
                    _step(session, "RIGHT", reason="im_uwj_shelf_back")
                for _ in range(15):
                    _step(session, "LEFT", reason="im_uwj_shelf_run")
                for j in range(160):
                    if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=stop_pred is not None):
                        break
                    cur = session.state
                    if j == 0 or int(cur.vertical_direction) == 1:
                        _step(session, "LEFT", "A", reason="im_uwj_cross_rise")
                    elif int(cur.samus_x) > left_kick_x - 42:
                        _step(session, "LEFT", reason="im_uwj_cross_land")
                    else:
                        _step(session, reason="im_uwj_cross_settle")
                    if stop_pred is not None and stop_pred():
                        return True, int(getattr(session, "frame", f0)) - f0, f"uwj_top_ok_k{kicks}"
                    cur = session.state
                    if int(cur.vertical_direction) == 0 and int(cur.samus_x) <= left_kick_x - 22 and int(cur.samus_y) <= target_y + 4:
                        return True, int(getattr(session, "frame", f0)) - f0, f"uwj_top_ok_k{kicks}"
            else:
                for _ in range(12):
                    _step(session, exit_dir, reason="im_uwj_shelf_settle")
            return True, int(getattr(session, "frame", f0)) - f0, f"uwj_top_ok_k{kicks}"

        # Recover automatically if Samus ever touched down on floor.
        if int(st.vertical_direction) == 0 and f > 8:
            _step(session, "RIGHT", reason="im_uwj_re1")
            _step(session, "RIGHT", "A", reason="im_uwj_re2")
            target_wall = "RIGHT"
            phase = "approach"
            flip_f = 0
            continue

        cur_x = int(st.samus_x)
        cur_pose = int(st.pose)
        if target_wall == "RIGHT":
            if phase == "approach":
                if cur_x >= right_kick_x:
                    phase = "flip"
                    flip_f = 0
                    _step(session, "LEFT", reason="im_uwj_r_flip0")
                else:
                    _step(session, "RIGHT", "A", reason="im_uwj_r_app")
            elif phase == "flip":
                flip_f += 1
                if flip_f < 2:
                    _step(session, "LEFT", reason="im_uwj_r_flip1")
                else:
                    phase = "kick"
                    _step(session, "LEFT", "A", reason="im_uwj_r_kick0")
            else:
                if cur_pose == 0x84:
                    _step(session, "LEFT", "A", reason="im_uwj_r_fire")
                    kicks += 1
                    target_wall = "LEFT"
                    phase = "approach"
                else:
                    _step(session, "LEFT", "A", reason="im_uwj_r_k") if (f % 2 == 0) else _step(
                        session, "LEFT", reason="im_uwj_r_kl"
                    )
        else:
            if phase == "approach":
                if cur_x <= left_kick_x:
                    phase = "flip"
                    flip_f = 0
                    _step(session, "RIGHT", reason="im_uwj_l_flip0")
                else:
                    _step(session, "LEFT", "A", reason="im_uwj_l_app")
            elif phase == "flip":
                flip_f += 1
                if flip_f < 2:
                    _step(session, "RIGHT", reason="im_uwj_l_flip1")
                else:
                    phase = "kick"
                    _step(session, "RIGHT", "A", reason="im_uwj_l_kick0")
            else:
                if cur_pose == 0x83:
                    _step(session, "RIGHT", "A", reason="im_uwj_l_fire")
                    kicks += 1
                    target_wall = "RIGHT"
                    phase = "approach"
                else:
                    _step(session, "RIGHT", "A", reason="im_uwj_l_k") if (f % 2 == 0) else _step(
                        session, "RIGHT", reason="im_uwj_l_kl"
                    )

    return False, int(getattr(session, "frame", f0)) - f0, f"uwj_timeout_k{kicks}"


def solve_crab_shaft_bootless_uwj(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crab Shaft (``0xD1A3`` ``n1 -> n4``) Zero-Item Bootless 2-Wide UWJ Climb.

    Drops to the underwater floor (``y = 651``), shoots straight upward to clear
    blocking Sciser slot 3 damageless using Power Beam, aligns to ``x = 68``,
    and climbs the entire 2-wide underwater shaft (``y = 651 -> y <= 172``) onto
    top platform ``n4`` with **ZERO items** and **zero damage**.
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_CRAB_SHAFT:
        return False, 0, "wrong_room"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    f0 = int(getattr(session, "frame", 0))
    for _ in range(15):
        _step(session, reason="im_crab_settle")

    # Drop down to bottom floor under the 2-wide shaft (x ~ 86, y ~ 651).
    if int(session.state.samus_y) < 620:
        _walk_to_x(session, 86, tol=3, settle_frames=0, max_frames=90, deadline=deadline)
        for _ in range(160):
            if _deadline_exceeded(deadline) or not _alive(session, ROOM_CRAB_SHAFT):
                return False, int(getattr(session, "frame", f0)) - f0, "crab_drop_abort"
            if int(session.state.samus_y) >= 645 and int(session.state.vertical_direction) == 0:
                break
            _step(session, reason="im_crab_drop")

    # Clear Sciser slot 3 damageless by tracking its x and firing straight UP+X.
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    for f in range(420):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_CRAB_SHAFT):
            return False, int(getattr(session, "frame", f0)) - f0, "crab_clear_abort"
        w = _get_ram(session)
        scisers = [e for e in enemies_from_ram(w) if e.slot == 3 and e.hp > 0] if w is not None else []
        if not scisers:
            break
        sc = scisers[0]
        cur_x = int(session.state.samus_x)
        if sc.x < cur_x - 4 and cur_x > 70:
            _step(session, "LEFT", reason="im_crab_track_l")
        elif sc.x > cur_x + 4 and cur_x < 104:
            _step(session, "RIGHT", reason="im_crab_track_r")
        else:
            _step(session, "UP", "X", reason="im_crab_shoot") if (f % 4 == 0) else _step(
                session, "UP", reason="im_crab_aim"
            )

    # Align to x = 68 and climb the entire 2-wide underwater shaft!
    _walk_to_x(session, 68, tol=1, settle_frames=4, max_frames=80, deadline=deadline)
    ok, _, det = perform_bootless_2wide_uwj(
        session,
        left_kick_x=78,
        right_kick_x=81,
        target_y=172,
        exit_dir="RIGHT",
        max_frames=6200,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    return ok, used, f"crab_shaft_{det}"


# ---------------------------------------------------------------------------
# Primitive 5: Ceiling Bomb Jump (canCeilingBombJump)
# ---------------------------------------------------------------------------


def perform_ceiling_bomb_jump(
    session: Any,
    *,
    direction: str = "LEFT",
    target_x: int = 167,
    ceiling_y: int = 96,
    move_period: int = 14,
    warmup_frames: int = 50,
    max_frames: int = 2400,
    drop_hold_frames: int = 120,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Phase-locked 3-bomb 20-frame **Ceiling Bomb Jump** (``canCeilingBombJump``).

    Ascends via vertical IBJ to ``ceiling_y`` if below it, then maintains a
    3-bomb staggered ceiling lock (laying whenever no armed bomb has ``fuse > 40``,
    producing an explosion every 20 frames) while pulsing ``direction`` every
    ``move_period`` frames to glide horizontally across acid/spike rooms with
    zero damage.
    """
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    start_room = int(st.room_id)
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    if int(st.samus_y) > ceiling_y:
        ok_ibj, _, det_ibj = hcs.perform_vertical_ibj(
            session,
            target_y=ceiling_y,
            target_x=int(st.samus_x),
            x_tol=1,
            max_frames=900,
            deadline=deadline,
        )
        if not ok_ibj:
            return False, int(getattr(session, "frame", f0)) - f0, f"cbj_ascent_{det_ibj}"

    reached_x = False
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            return False, int(getattr(session, "frame", f0)) - f0, "died_in_cbj"
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "cbj_stop_ok"

        cur_x = int(session.state.samus_x)
        if (direction == "LEFT" and cur_x <= target_x) or (direction == "RIGHT" and cur_x >= target_x):
            reached_x = True
            break

        w = _get_ram(session)
        armed = [b for b in hcs.bomb_slots_from_ram(w) if b.armed]
        lay = (not armed) or (max(b.fuse for b in armed) <= 40)
        move = f >= warmup_frames and (f - warmup_frames) % move_period == 0
        btns: list[str] = []
        if move:
            btns.append(direction)
        if lay:
            btns.append("X")
        _step(session, *btns, reason="im_cbj_glide")

    if not reached_x:
        return False, int(getattr(session, "frame", f0)) - f0, "cbj_timeout"

    # Drop cleanly onto destination floor while holding direction.
    for _ in range(drop_hold_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=True):
            break
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, "cbj_drop_stop_ok"
        _step(session, direction, reason="im_cbj_drop")
        if int(session.state.vertical_direction) == 0:
            break

    return True, int(getattr(session, "frame", f0)) - f0, "ceiling_bomb_jump_ok"


def solve_acid_statue_ceiling_bj(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Acid Statue Room (``0xB1E5`` ``n1 -> n3``) Damageless Ceiling Bomb Jump.

    With ``Varia + Morph + Bombs`` ONLY (NO Gravity, NO Hi-Jump, NO Space Jump,
    NO Grapple), ascends at ``x = 408`` to the flat ceiling and glides 241 px
    horizontally across Lower Norfair's acid pool directly onto the Acid Chozo
    Statue floor (``x <= 135, y ~ 185``) with zero damage.
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_ACID_STATUE:
        return False, 0, "wrong_room"
    st = session.state
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    f0 = int(getattr(session, "frame", 0))
    for _ in range(12):
        _step(session, reason="im_acid_settle")
    if int(session.state.samus_x) > 416:
        _walk_to_x(session, 408, tol=2, settle_frames=8, max_frames=120, deadline=deadline)

    def _on_statue_floor() -> bool:
        s = session.state
        return int(s.vertical_direction) == 0 and int(s.samus_x) <= 140 and int(s.samus_y) <= 215

    ok, _, det = perform_ceiling_bomb_jump(
        session,
        direction="LEFT",
        target_x=167,
        ceiling_y=96,
        move_period=14,
        warmup_frames=50,
        max_frames=2400,
        drop_hold_frames=140,
        stop_pred=_on_statue_floor,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    return ok, used, f"acid_statue_{det}"


# ---------------------------------------------------------------------------
# Primitive 6: Bomb Jump Water Escape into IBJ (canBombJumpWaterEscape)
# ---------------------------------------------------------------------------


def perform_bomb_jump_water_escape(
    session: Any,
    *,
    high_tide_y: int = 170,
    j1_frames: int = 30,
    desc_frames: int = 4,
    j2_frames: int = 23,
    b2_frame: int = 12,
    b3_gap: int = 24,
    target_y: int = 108,
    ibj_frames: int = 240,
    exit_dir: str | None = "RIGHT",
    exit_frames: int = 90,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Execute a Clean **Bomb Jump Water Escape** into **IBJ** (``Morph + Bombs``).

    Waits for receding high tide (read-only ``$195E``), jumps and mid-air morphs
    on the descent to place Bomb #1 in dry air above the receding water line,
    unmorphs cleanly on the floor, jumps and mid-air morphs to catch Bomb #1's
    dry-air explosion (blasting Samus out of water to ``y ~ 139``), and chains
    staggered IBJ bombs up to ``target_y``.
    """
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    start_room = int(st.room_id)
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    if int(st.pose) in _MORPH_POSES:
        _unmorph_in_place(session)

    # 1. Wait for high tide starting to recede (fx_y <= high_tide_y then increasing).
    prev_fx = _read_fx_y(session)
    saw_high = prev_fx <= high_tide_y
    for _ in range(600):
        if _deadline_exceeded(deadline) or not _alive(session, start_room):
            return False, int(getattr(session, "frame", f0)) - f0, "water_escape_tide_abort"
        _step(session, reason="im_we_tide")
        fx = _read_fx_y(session)
        if fx <= high_tide_y:
            saw_high = True
        if saw_high and fx > prev_fx:
            break
        prev_fx = fx

    # 2. Jump #1, mid-air morph, wait desc_frames on descent, lay Bomb #1 in dry air.
    for _ in range(j1_frames):
        _step(session, "A", reason="im_we_j1")
    for i in range(12):
        if int(session.state.pose) in (0x31, 0x32):
            break
        _step(session, "DOWN", reason="im_we_m1") if (i % 2 == 0) else _step(session, reason="im_we_m1w")
    for _ in range(desc_frames):
        _step(session, reason="im_we_desc")
    _step(session, "X", reason="im_we_b1")

    # 3. Unmorph cleanly until standing grounded on floor.
    for i in range(42):
        s = session.state
        if int(s.pose) in (0x01, 0x02) and int(s.vertical_direction) == 0:
            break
        _step(session, "UP", reason="im_we_um") if (i % 2 == 0) else _step(session, reason="im_we_umw")

    # 4. Jump #2 + mid-air morph -> catches Bomb #1 dry-air blast -> chains staggered IBJ!
    for _ in range(j2_frames):
        _step(session, "A", reason="im_we_j2")

    climbed = False
    for f in range(ibj_frames):
        if _deadline_exceeded(deadline) or not _alive(session, start_room, allow_door_exit=True):
            return False, int(getattr(session, "frame", f0)) - f0, "water_escape_ibj_abort"
        s = session.state
        cur_p = int(s.pose)
        cur_y = int(s.samus_y)
        if cur_y <= target_y:
            climbed = True
            break
        if cur_y > 196 and f > 35:
            break
        if f < 10 and cur_p not in (0x31, 0x32, 0x41):
            _step(session, "DOWN", reason="im_we_m2") if (f % 2 == 0) else _step(session, reason="im_we_m2w")
        elif f == b2_frame:
            _step(session, "X", reason="im_we_b2")
        elif f > b2_frame:
            w = _get_ram(session)
            bs = [b for b in hcs.bomb_slots_from_ram(w) if b.armed]
            lay = (not bs) or (len(bs) < 3 and max(b.fuse for b in bs) <= 60 - b3_gap)
            _step(session, "X", reason="im_we_ibj_x") if lay else _step(session, reason="im_we_ibj")
        else:
            _step(session, reason="im_we_wait")

    if not climbed:
        return False, int(getattr(session, "frame", f0)) - f0, "water_escape_ibj_miss"

    if exit_dir is not None:
        for _ in range(exit_frames):
            if _deadline_exceeded(deadline):
                break
            _step(session, exit_dir, reason="im_we_exit")
            if stop_pred is not None and stop_pred():
                return True, int(getattr(session, "frame", f0)) - f0, "water_escape_exit_ok"
            if _left_room(session, start_room):
                return True, int(getattr(session, "frame", f0)) - f0, "water_escape_door_ok"

    ok_end = True if stop_pred is None else bool(stop_pred())
    return ok_end, int(getattr(session, "frame", f0)) - f0, ("water_escape_ok" if ok_end else "water_escape_exit_miss")


def solve_boulder_room_water_escape(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Blue Brinstar Boulder Room (``0xA1AD``) Bomb Jump Water Escape -> Door ``n2``.

    From the submerged floor (``y = 187``) with ``Morph + Bombs`` ONLY (NO
    Gravity, NO Hi-Jump, NO Space Jump, NO Spring Ball), shoots the right blue
    door open via diagonal aim ``R+X`` from ``x = 432``, settles at ``x = 440``,
    executes the receding-tide Bomb Jump Water Escape + IBJ to ``y <= 108``, and
    rolls directly through the open right door ``n2``.
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_BOULDER_ROOM:
        return False, 0, "wrong_room"
    st = session.state
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    f0 = int(getattr(session, "frame", 0))
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    if int(session.state.pose) in _MORPH_POSES:
        _unmorph_in_place(session)

    # Drop into water and stand at x = 432 to shoot right blue door cap open via R+X.
    for _ in range(110):
        if _deadline_exceeded(deadline) or not _alive(session, ROOM_BOULDER_ROOM):
            return False, int(getattr(session, "frame", f0)) - f0, "boulder_drop_abort"
        if int(session.state.samus_x) <= 432 and int(session.state.samus_y) >= 185:
            break
        if int(session.state.samus_x) > 432:
            _step(session, "LEFT", reason="im_boulder_drop")
        else:
            _step(session, reason="im_boulder_drop_w")
    for _ in range(12):
        _step(session, reason="im_boulder_s1")
    _step(session, "RIGHT", reason="im_boulder_face_r")
    for _ in range(4):
        _step(session, reason="im_boulder_face_w")
    for f in range(30):
        _step(session, "R", "X", reason="im_boulder_open") if (f % 5 == 0) else _step(
            session, "R", reason="im_boulder_aim"
        )
    for _ in range(12):
        _step(session, reason="im_boulder_open_w")

    # Step right to x = 440 and settle completely before waiting for receding tide.
    for _ in range(30):
        if int(session.state.samus_x) >= 440:
            break
        _step(session, "RIGHT", reason="im_boulder_pos440")
    for _ in range(25):
        _step(session, reason="im_boulder_s2")

    def _escaped_or_exited() -> bool:
        return _left_room(session, ROOM_BOULDER_ROOM)

    ok, _, det = perform_bomb_jump_water_escape(
        session,
        high_tide_y=170,
        j1_frames=30,
        desc_frames=4,
        j2_frames=23,
        b2_frame=12,
        b3_gap=24,
        target_y=108,
        exit_dir="RIGHT",
        exit_frames=90,
        stop_pred=_escaped_or_exited,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    return ok, used, f"boulder_{det}"


# ---------------------------------------------------------------------------
# Primitive 7: Consecutive Crumble Jump Climb (canCrumbleJump)
# ---------------------------------------------------------------------------


def perform_crumble_jump_climb(
    session: Any,
    *,
    exit_dir: str | None = "RIGHT",
    shoot_exit_door: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Auto-detect and climb consecutive disappearing crumble platforms (``clip == 0xB``).

    Uses Clean read-only clipdata inspection and snapshot/restore rollouts
    (strictly disabled under ``LiveGuardEnv``) to climb an entire vertical shaft
    of 1- and 2-tile crumble blocks with **no Hi-Jump, no Space Jump, no Morph,
    and no wall jumps**.
    """
    f0 = int(getattr(session, "frame", 0))
    start_room = int(session.state.room_id)
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    if is_live_guarded_env(getattr(session, "env", None)):
        return False, 0, "live_guard_no_rollout"

    cd = hcs._get_clipdata(session)
    if cd is None:
        return False, 0, "no_clipdata"

    # Discover crumble platforms bottom-to-top from read-only clipdata.
    plats: list[tuple[int, int, int, int, int]] = []
    for r in range(cd.height):
        cols = [c for c in range(cd.width) if int(cd.clip[r, c]) == 0xB]
        if cols:
            c0 = min(cols)
            c1 = c0 + 1 if (c0 + 1 < cd.width and int(cd.clip[r, c0 + 1]) == 5) else max(cols)
            cx = (c0 * 16 + (c1 + 1) * 16) // 2
            plats.append((r, c0, c1, cx, r * 16 - 21))
    if not plats:
        return False, 0, "no_crumble_platforms"
    plats_up = list(reversed(plats))

    for i, (_r, c0, c1, cx, sy) in enumerate(plats_up):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if int(session.state.samus_y) <= sy + 4:
            continue
        next_cx = plats_up[i + 1][3] if i + 1 < len(plats_up) else (230 if exit_dir == "RIGHT" else 30)
        snap, snap_f = _snapshot(session)
        x0 = int(session.state.samus_x)
        go_dir = "RIGHT" if cx >= x0 else "LEFT"
        aim_xs = [cx, cx + (10 if next_cx > cx else -10), cx + (-8 if cx > x0 else 8)]
        landed = False
        for pre_run in (0, 1, 2, 3, 4, 5, 6):
            for spin in (True, False):
                for aim_x in aim_xs:
                    for a_cap in (100, 32, 24, 18):
                        if _deadline_exceeded(deadline):
                            _restore(session, snap, snap_f)
                            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
                        _restore(session, snap, snap_f)
                        for _ in range(pre_run):
                            _step(session, go_dir, "B", reason="im_crumble_pre")
                        if int(session.state.vertical_direction) != 0:
                            continue
                        _step(session, *((go_dir, "B", "A") if spin else (go_dir, "A")), reason="im_crumble_j")
                        for hop_f in range(95):
                            s = session.state
                            x, y = int(s.samus_x), int(s.samus_y)
                            if (
                                int(s.vertical_direction) == 0
                                and hop_f >= 8
                                and abs(y - sy) <= 4
                                and (c0 * 16 - 7) <= x <= ((c1 + 1) * 16 + 7)
                            ):
                                landed = True
                                break
                            if y > sy + 130 and int(s.vertical_direction) == 2:
                                break
                            dx = aim_x - x
                            d_t = ("RIGHT",) if dx > 2 else (("LEFT",) if dx < -2 else ())
                            if int(s.vertical_direction) == 1 and hop_f < a_cap:
                                _step(session, *((*d_t, "B", "A") if spin else (*d_t, "A")), reason="im_crumble_up")
                            else:
                                _step(session, *d_t, reason="im_crumble_dn")
                        if landed:
                            break
                    if landed:
                        break
                if landed:
                    break
            if landed:
                break
        if not landed:
            _restore(session, snap, snap_f)
            return False, int(getattr(session, "frame", f0)) - f0, f"crumble_plat_{i}_failed"

    if exit_dir is not None:
        for f in range(110):
            if _left_room(session, start_room):
                return True, int(getattr(session, "frame", f0)) - f0, "crumble_climb_door_ok"
            btns: list[str] = [exit_dir]
            if f < 16:
                btns.append("A")
            if shoot_exit_door and f % 5 == 0:
                btns.append("X")
            _step(session, *btns, reason="im_crumble_exit")

    return True, int(getattr(session, "frame", f0)) - f0, "crumble_climb_top_ok"


def solve_crumble_shaft_consecutive_jumps(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crumble Shaft (``0xA8F8`` ``n2 -> n1``) Consecutive Crumble Jump Climb.

    With ``Varia`` ONLY (no Hi-Jump, no Space Jump, no Morph, no wall jumps),
    settles on the bottom floor, climbs all 10 disappearing crumble platforms
    (``r = 56 -> r = 10``), and leaps off the final crumble block straight
    through top-right door ``n1``.
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_CRUMBLE_SHAFT:
        return False, 0, "wrong_room"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    if is_live_guarded_env(getattr(session, "env", None)):
        return False, 0, "live_guard_no_rollout"

    f0 = int(getattr(session, "frame", 0))
    # Settle onto bottom floor row 60 (x ~ 172, y ~ 939) before starting climb.
    for _ in range(45):
        if int(session.state.vertical_direction) == 0 and int(session.state.samus_y) >= 930:
            break
        _step(session, "LEFT", reason="im_cs_floor") if int(session.state.samus_x) > 180 else _step(
            session, reason="im_cs_floor_w"
        )
    for _ in range(50):
        s = session.state
        if int(s.vertical_direction) == 0 and 150 <= int(s.samus_x) <= 185 and int(s.samus_y) <= 940:
            break
        _step(session, "LEFT" if int(s.samus_x) > 172 else "RIGHT", reason="im_cs_pos")

    ok, _, det = perform_crumble_jump_climb(
        session, exit_dir="RIGHT", shoot_exit_door=True, deadline=deadline
    )
    used = int(getattr(session, "frame", f0)) - f0
    return ok, used, f"crumble_shaft_{det}"


# ---------------------------------------------------------------------------
# Primitive 8: Open-Air Diagonal Bomb Jump (canDiagonalBombJump)
# ---------------------------------------------------------------------------


def perform_diagonal_bomb_jump(
    session: Any,
    *,
    direction: str = "RIGHT",
    target_x: int,
    target_y: int,
    ramp: float = 14.0,
    airborne_y_thresh: int | None = None,
    k_low: int = 8,
    max_frames: int = 1200,
    stop_pred: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Pure open-air **Diagonal Bomb Jump** (``canDiagonalBombJump``).

    Extends the exact NTSC double-bomb cadence (starter + partner at
    ``min_fuse == k_low`` + apex at ``vd == 1 and velocity_y == 0``) with a
    smooth coupled horizontal target ramp ``tx(f) = tx0 +/- (f - f_air) / ramp``,
    climbing diagonally in open air across spike or acid chasms.
    """
    f0 = int(getattr(session, "frame", 0))
    st = session.state
    start_room = int(st.room_id)
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    if int(st.pose) not in _MORPH_POSES:
        if not _morph_in_place(session):
            return False, int(getattr(session, "frame", f0)) - f0, "dbj_morph_fail"
        for _ in range(10):
            _step(session, reason="im_dbj_settle")

    tx0 = int(session.state.samus_x)
    y0 = int(session.state.samus_y)
    air_y = airborne_y_thresh if airborne_y_thresh is not None else (y0 - 20)
    sign = 1 if direction == "RIGHT" else -1
    last_lay = -100
    f_air: int | None = None
    bombs = 0

    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "deadline_exceeded"
        if not _alive(session, start_room, allow_door_exit=stop_pred is not None):
            return False, int(getattr(session, "frame", f0)) - f0, "died_in_dbj"
        if stop_pred is not None and stop_pred():
            return True, int(getattr(session, "frame", f0)) - f0, f"dbj_stop_ok_b{bombs}"

        s = session.state
        cur_x, cur_y, cur_vdir = int(s.samus_x), int(s.samus_y), int(s.vertical_direction)
        reached_x = (cur_x >= target_x) if sign > 0 else (cur_x <= target_x)
        if cur_y <= target_y and reached_x:
            return True, int(getattr(session, "frame", f0)) - f0, f"dbj_reached_b{bombs}"

        if cur_y <= air_y and f_air is None:
            f_air = f
        if f_air is None:
            tx = tx0
        else:
            raw_tx = int(round(tx0 + sign * (f - f_air) / float(ramp)))
            tx = min(target_x, raw_tx) if sign > 0 else max(target_x, raw_tx)

        w = _get_ram(session)
        armed_fuses = [b.fuse for b in hcs.bomb_slots_from_ram(w) if b.armed]
        min_fuse = min(armed_fuses) if armed_fuses else 999

        dx_btns: tuple[str, ...] = ()
        if min_fuse > 10 or abs(cur_x - tx) > 2:
            if cur_x < tx - 1:
                dx_btns = ("RIGHT",)
            elif cur_x > tx + 1:
                dx_btns = ("LEFT",)

        want_x = (
            (not armed_fuses and f - last_lay >= 4)
            or (bool(armed_fuses) and min_fuse == k_low and f - last_lay >= 12)
            or (cur_vdir == 1 and int(s.velocity_y) == 0 and f - last_lay >= 16)
        )
        _step(session, *((*dx_btns, "X") if want_x else dx_btns), reason="im_dbj")
        if want_x:
            last_lay = f
            bombs += 1

    return False, int(getattr(session, "frame", f0)) - f0, f"dbj_timeout_b{bombs}"


def solve_climb_supers_diagonal_bj(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Climb Supers Room (``0x99F9``) Open-Air Diagonal Bomb Jump over spike hall.

    From the left ledge (``x = 96, y = 153``) with ``Morph + Bombs`` ONLY,
    executes a pure open-air Diagonal Bomb Jump soaring diagonally UP-AND-RIGHT
    above the 34-tile spike floor to ``x >= 195, y <= 78`` (``+96 px`` right,
    ``-75 px`` up, zero damage).
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_CLIMB_SUPERS:
        return False, 0, "wrong_room"
    st = session.state
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.BOMBS_MASK)):
        return False, 0, "missing_morph_or_bombs"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"

    f0 = int(getattr(session, "frame", 0))
    for _ in range(12):
        _step(session, reason="im_csdbj_s")
    if int(session.state.samus_x) < 94:
        _walk_to_x(session, 96, tol=2, settle_frames=4, max_frames=80, deadline=deadline)

    ok, _, det = perform_diagonal_bomb_jump(
        session,
        direction="RIGHT",
        target_x=192,
        target_y=80,
        ramp=14.0,
        airborne_y_thresh=155,
        max_frames=360,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    return ok, used, f"climb_supers_{det}"


# ---------------------------------------------------------------------------
# Phase 2 Clean Helpers & Wall-Breaker Solvers (0xD104, 0x96BA, 0xA8B9)
# ---------------------------------------------------------------------------


def _is_dead(session: Any) -> bool:
    st = session.state
    gs = int(st.game_state)
    return gs in ram.GS_DEAD or (int(st.health) <= 0 and gs != _GS_AUTO_RESERVE)


def _wait_if_auto_refilling(
    session: Any,
    *,
    max_frames: int = 240,
    deadline: float | None = None,
) -> None:
    for _ in range(max_frames):
        if int(session.state.game_state) != _GS_AUTO_RESERVE or _deadline_exceeded(deadline):
            break
        _step(session, reason="im_wait_auto_res")


def pause_refill_reserve_if_low(
    session: Any,
    *,
    threshold: int = 20,
    min_hp: int = 4,
    deadline: float | None = None,
) -> bool:
    """Drain Reserve Tank into Energy via Clean Equipment-screen Manual Reserve.

    Needed in heated rooms where Auto-Reserve (``gs=27``) does not trigger on
    heat ticks. Restores ``AUTO`` mode if it was active and reliably unpauses
    back to ordinary gameplay (``gs=8``).
    """
    if _deadline_exceeded(deadline) or _is_dead(session):
        return False
    w = _get_ram(session)
    if w is None:
        return False
    res = int(ram.ram_u16(w, _ADDR_RESERVE_ENERGY))
    hp = int(session.state.health)
    if hp >= threshold or res <= 0 or hp < min_hp:
        return False

    _step(session, "START", reason="im_res_open")
    for _ in range(80):
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False
        if int(session.state.game_state) == _GS_PAUSE_ACTIVE:
            break
        _step(session, reason="im_res_fade")
    if int(session.state.game_state) != _GS_PAUSE_ACTIVE:
        return False

    for _ in range(90):
        w = _get_ram(session)
        if w is None:
            break
        pidx = int(ram.ram_u16(w, _ADDR_PAUSE_INDEX))
        pmode = int(ram.ram_u16(w, _ADDR_PAUSE_SCREEN_MODE))
        if pidx == 1 and pmode == 1:
            break
        _step(session, "R", reason="im_res_r") if pidx == 0 else _step(session, reason="im_res_sw")
    for _ in range(6):
        _step(session, reason="im_res_s1")

    for _ in range(6):
        w = _get_ram(session)
        if w is None or int(w[_ADDR_EQUIP_CATEGORY]) == 0:
            break
        _step(session, "LEFT", reason="im_res_col0")
        for _ in range(4):
            _step(session, reason="im_res_col0_w")

    w = _get_ram(session)
    was_auto = w is not None and int(ram.ram_u16(w, _ADDR_RESERVE_MODE)) == 1
    if was_auto:
        _step(session, "A", reason="im_res_manual")
        for _ in range(6):
            _step(session, reason="im_res_manual_w")

    _step(session, "DOWN", reason="im_res_row")
    for _ in range(5):
        _step(session, reason="im_res_row_w")
    _step(session, "A", reason="im_res_drain")
    for _ in range(260):
        w = _get_ram(session)
        if w is None:
            break
        if int(ram.ram_u16(w, _ADDR_RESERVE_ENERGY)) == 0 or int(session.state.health) >= int(session.state.max_health):
            break
        _step(session, reason="im_res_draining")

    if was_auto:
        _step(session, "UP", reason="im_res_up")
        for _ in range(5):
            _step(session, reason="im_res_up_w")
        _step(session, "A", reason="im_res_auto")
        for _ in range(6):
            _step(session, reason="im_res_auto_w")

    for _ in range(4):
        _step(session, "START", reason="im_res_close")
        for _ in range(95):
            if int(session.state.game_state) == ram.GS_ORDINARY:
                return True
            _step(session, reason="im_res_unpause")
    return int(session.state.game_state) == ram.GS_ORDINARY


def _lay_power_bomb_clean(
    session: Any,
    *,
    wait_frames: int = 75,
    heat: bool = False,
    deadline: float | None = None,
) -> bool:
    for i in range(32):
        _wait_if_auto_refilling(session, deadline=deadline)
        if heat:
            pause_refill_reserve_if_low(session, threshold=18, min_hp=4, deadline=deadline)
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False
        if int(session.state.pose) in _SETTLED_MORPH_POSES:
            break
        _step(session, "DOWN", reason="im_pb_morph") if (i % 2 == 0) else _step(session, reason="im_pb_morph_w")

    pb0 = int(session.state.power_bombs)
    if pb0 <= 0:
        return False
    skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=25)
    for i in range(25):
        _wait_if_auto_refilling(session, deadline=deadline)
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False
        if int(session.state.power_bombs) < pb0:
            break
        _step(session, "X", reason="im_pb_drop") if (i % 3 == 0) else _step(session, reason="im_pb_drop_w")
    for _ in range(wait_frames):
        _wait_if_auto_refilling(session, deadline=deadline)
        if heat:
            pause_refill_reserve_if_low(session, threshold=18, min_hp=4, deadline=deadline)
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False
        _step(session, reason="im_pb_wait")
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=18)
    return int(session.state.power_bombs) < pb0


def _enter_door_clean(
    session: Any,
    start_room: int,
    side: str,
    *,
    lock_color: str | None = None,
    max_frames: int = 140,
    heat: bool = False,
    shoot_period: int = 4,
    deadline: float | None = None,
) -> bool:
    """Open a side door cap and complete the room transition without false death exits."""
    lc = (lock_color or "").lower()
    if lc == "red":
        wep = skills.WEAPON_MISSILE if int(session.state.missiles) > 0 else skills.WEAPON_SUPER
        skills.ensure_weapon_selected(session, wep, max_frames=20)
    elif lc == "green":
        skills.ensure_weapon_selected(session, skills.WEAPON_SUPER, max_frames=20)
    elif lc == "yellow":
        _lay_power_bomb_clean(session, wait_frames=75, heat=heat, deadline=deadline)
        _unmorph_in_place(session, max_frames=28)
    else:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)

    for ef in range(max_frames):
        _wait_if_auto_refilling(session, deadline=deadline)
        if heat:
            pause_refill_reserve_if_low(session, threshold=18, min_hp=4, deadline=deadline)
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False
        gs = int(session.state.game_state)
        if gs in (9, 10, 11):
            for _ in range(120):
                if _is_dead(session):
                    return False
                if int(session.state.room_id) != start_room and int(session.state.game_state) == ram.GS_ORDINARY:
                    return True
                _step(session, reason="im_door_wait")
            return int(session.state.room_id) != start_room and not _is_dead(session)
        if ef % shoot_period == 0:
            _step(session, side, "B", "X", reason="im_door_shoot")
        else:
            _step(session, side, "B", reason="im_door_run")
    return False


def perform_rollout_ledge_climb(
    session: Any,
    col_min: int,
    col_max: int,
    target_y: int,
    *,
    max_hops: int = 55,
    dmg_weight: float = 5.0,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Climb a vertical shaft of solid ledges via Clean snapshot/restore lookahead.

    Strictly skipped under ``LiveGuardEnv``.
    """
    if _deadline_exceeded(deadline) or is_live_guarded_env(getattr(session, "env", None)):
        return False, 0
    cd = hcs._get_clipdata(session)
    if cd is None:
        return False, 0
    start_room = int(session.state.room_id)
    plats: list[tuple[int, int, int, int, int]] = []
    c_hi = min(cd.width - 1, col_max)
    c_lo = max(0, col_min)
    for r in range(2, cd.height - 2):
        xs = [c for c in range(c_lo, c_hi + 1) if int(cd.clip[r, c]) in (1, 8) and int(cd.clip[r - 1, c]) == 0]
        if xs:
            runs: list[list[int]] = []
            for c in xs:
                if not runs or c > runs[-1][1] + 1:
                    runs.append([c, c])
                else:
                    runs[-1][1] = c
            for c0, c1 in runs:
                plats.append((r, c0, c1, (c0 + c1 + 1) * 8, r * 16 - 21))
    plats.sort(key=lambda t: t[4])

    for hop in range(max_hops):
        _wait_if_auto_refilling(session, deadline=deadline)
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False, hop
        for _ in range(2):
            _step(session, reason="im_lc_settle")
        s0 = session.state
        x0, y0, hp0 = int(s0.samus_x), int(s0.samus_y), int(s0.health)
        if _is_dead(session):
            return False, hop
        if y0 <= target_y:
            return True, hop
        cands = [p for p in plats if 14 <= (y0 - p[4]) <= 130]
        if not cands:
            return False, hop
        snap, snap_f = _snapshot(session)
        best: tuple[float, tuple[bytes, int]] | None = None
        for _tr, _tc0, _tc1, tcx, tsy in cands[:6]:
            for swing in (0, -32, 32):
                if _deadline_exceeded(deadline):
                    _restore(session, snap, snap_f)
                    return False, hop
                _restore(session, snap, snap_f)
                if int(session.state.vertical_direction) != 0:
                    continue
                aim1 = tcx + swing
                d0 = "RIGHT" if aim1 >= x0 else "LEFT"
                _step(session, d0, "B", reason="im_lc_pre1")
                _step(session, d0, "B", reason="im_lc_pre2")
                if int(session.state.vertical_direction) != 0:
                    _restore(session, snap, snap_f)
                for jf in range(72):
                    _wait_if_auto_refilling(session, deadline=deadline)
                    cs = session.state
                    if _is_dead(session) or int(cs.room_id) != start_room:
                        break
                    cx, cy, cvd = int(cs.samus_x), int(cs.samus_y), int(cs.vertical_direction)
                    if jf >= 8 and cvd == 0 and cy <= y0 - 10:
                        dmg = max(0, hp0 - int(cs.health))
                        score = float(y0 - cy) - dmg * dmg_weight
                        if best is None or score > best[0]:
                            best = (score, _snapshot(session))
                        break
                    cur_aim = aim1 if cy > tsy - 8 else tcx
                    dx = cur_aim - cx
                    db = ("RIGHT",) if dx > 3 else (("LEFT",) if dx < -3 else ())
                    if jf == 0 or (cvd == 1 and cy > tsy - 18):
                        _step(session, *db, "B", "A", reason="im_lc_up")
                    else:
                        _step(session, *db, "B", reason="im_lc_air")
                if best is not None and best[0] >= 75.0:
                    break
            if best is not None and best[0] >= 75.0:
                break
        if best is None:
            _restore(session, snap, snap_f)
            for _ in range(10):
                _step(session, reason="im_lc_wait")
            continue
        _restore(session, best[1][0], best[1][1])
    return int(session.state.samus_y) <= target_y and not _is_dead(session), max_hops


def solve_red_fish_room_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    jobs: int = 1,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Red Fish Room (``0xD104`` ``n2 -> n1``) suitless underwater exit + shaft ascent.

    Uses fastcore beam lookahead to escape the lower Maridia pool damageless up
    to the upper tunnel ledge (``r7``), then hands off to Clean ``reactive_nav``
    through the upper tunnel straight out top-left door ``n1``.
    """
    _ = (from_node, to_node)
    if int(session.state.room_id) != ROOM_RED_FISH_ROOM:
        return False, 0, "wrong_room"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    if is_live_guarded_env(getattr(session, "env", None)):
        return False, 0, "live_guard_no_rollout"

    f0 = int(getattr(session, "frame", 0))
    now = time.monotonic()
    beam_dl = min(deadline, now + 9.0) if deadline is not None else (now + 9.0)
    sp = beam.BeamSpec(
        room=ROOM_RED_FISH_ROOM,
        guide=(
            (650, 443),
            (560, 420),
            (576, 331),
            (630, 260),
            (725, 225),
            (635, 171),
            (650, 120),
            (610, 91),
        ),
        chords=("L+B+A", "R+B+A", "L+A", "R+A", "L+B", "R+B", "A"),
        goal_x=(580, 645),
        goal_y=(60, 108),
        goal="region",
        chunk=6,
        width=26,
        per_cell=5,
        tube=180.0,
        max_frames=340,
        energy_weight=2.0,
        max_damage=35,
        jobs=1,
    )
    ok_b, _ = hcs._beam_replay(session, sp, deadline=beam_dl)
    if not ok_b or _is_dead(session):
        return False, int(getattr(session, "frame", f0)) - f0, "red_fish_beam_miss"

    goal_px = target_px if target_px is not None else (8, 136)
    res = reactive_nav.run_reactive_nav(
        session,
        goal_px,
        goal_kind="door",
        lock_color=lock_color,
        max_frames=900,
        stall_frames=200,
        max_damage=120,
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    ok = bool(res.reached and not _is_dead(session))
    return ok, used, ("red_fish_n2_n1_ok" if ok else f"red_fish_nav_{res.reason}")


def solve_climb_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Climb (``0x96BA`` ``n5 -> n3`` and ``n4 -> n3``) PB-gated shaft ascent.

    From ``n4``, hops up the 3 entry stairs, clears the ``r118`` Power Bomb wall
    into the main shaft, and climbs all 144 rows via ``perform_rollout_ledge_climb``.
    At the top, clears the ``r5`` Power Bomb wall, Spring Ball hops right into
    the upper corridor, and exits top-right door ``n3``.
    """
    _ = to_node
    if int(session.state.room_id) != ROOM_CLIMB:
        return False, 0, "wrong_room"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    if is_live_guarded_env(getattr(session, "env", None)):
        return False, 0, "live_guard_no_rollout"
    st = session.state
    if not (bool(st.morph_ball) and int(st.power_bombs) >= (2 if from_node == 4 else 1)):
        return False, 0, "missing_morph_or_power_bombs"

    f0 = int(getattr(session, "frame", 0))
    # n4 entry starts on the right alcove (x > 520, y > 1800) behind a PB wall at r118.
    if from_node == 4 or (int(session.state.samus_x) >= 520 and int(session.state.samus_y) >= 1800):
        for stair_x in (680, 620, 560, 534):
            for f in range(55):
                if _deadline_exceeded(deadline) or _is_dead(session):
                    return False, int(getattr(session, "frame", f0)) - f0, "climb_n4_stair_abort"
                s = session.state
                x, vd = int(s.samus_x), int(s.vertical_direction)
                if x <= stair_x and vd == 0:
                    break
                if vd == 0:
                    _step(session, "LEFT", "B", "A", reason="im_cl_stair_j")
                elif vd == 1 and (f % 14) < 8:
                    _step(session, "LEFT", "B", "A", reason="im_cl_stair_up")
                else:
                    _step(session, "LEFT", "B", reason="im_cl_stair_run")
        if not _lay_power_bomb_clean(session, wait_frames=75, deadline=deadline):
            return False, int(getattr(session, "frame", f0)) - f0, "climb_n4_pb_fail"
        for _ in range(150):
            if _deadline_exceeded(deadline) or _is_dead(session):
                return False, int(getattr(session, "frame", f0)) - f0, "climb_n4_tunnel_abort"
            s = session.state
            if int(s.samus_x) <= 450:
                break
            if int(s.samus_y) > 1900 and int(s.vertical_direction) == 0:
                _step(session, "LEFT", "A", reason="im_cl_tun_j")
            elif int(s.vertical_direction) == 1 and int(s.samus_y) > 1888:
                _step(session, "LEFT", "A", reason="im_cl_tun_up")
            else:
                _step(session, "LEFT", reason="im_cl_tun_l")
        _unmorph_in_place(session, max_frames=36)
        for _ in range(45):
            if int(session.state.vertical_direction) == 0:
                break
            _step(session, reason="im_cl_shaft_land")

    ok_c, hops = perform_rollout_ledge_climb(
        session, 18, 29, target_y=110, max_hops=55, dmg_weight=5.0, deadline=deadline
    )
    if not ok_c or _is_dead(session):
        return False, int(getattr(session, "frame", f0)) - f0, f"climb_shaft_fail_h{hops}"

    reactive_nav.run_reactive_nav(
        session,
        (456, 75),
        goal_kind="region",
        goal_radius_px=14.0,
        max_frames=260,
        stall_frames=120,
        max_damage=80,
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    if not _lay_power_bomb_clean(session, wait_frames=75, deadline=deadline):
        return False, int(getattr(session, "frame", f0)) - f0, "climb_top_pb_fail"

    for _ in range(180):
        if _deadline_exceeded(deadline) or _is_dead(session):
            return False, int(getattr(session, "frame", f0)) - f0, "climb_top_tun_abort"
        s = session.state
        if int(s.samus_x) >= 540:
            break
        if int(s.samus_y) > 92 and int(s.vertical_direction) == 0:
            _step(session, "RIGHT", "A", reason="im_cl_top_j")
        elif int(s.vertical_direction) == 1 and int(s.samus_y) > 84:
            _step(session, "RIGHT", "A", reason="im_cl_top_up")
        else:
            _step(session, "RIGHT", reason="im_cl_top_r")

    goal_px = target_px if target_px is not None else (760, 136)
    res = reactive_nav.run_reactive_nav(
        session,
        goal_px,
        goal_kind="door",
        lock_color=lock_color,
        max_frames=360,
        stall_frames=150,
        max_damage=80,
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    used = int(getattr(session, "frame", f0)) - f0
    ok = bool(res.reached and not _is_dead(session))
    return ok, used, (f"climb_n{from_node}_n3_ok" if ok else f"climb_exit_{res.reason}")


def solve_ice_beam_snake_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Ice Beam Snake Room (``0xA8B9`` ``n1 -> n2`` & ``n2 -> n3``) heated traversal.

    Uses Clean Manual Reserve refills (``pause_refill_reserve_if_low``) to
    survive suitless Norfair heat:
    - ``n1 -> n2``: Bombs open ``r11``, resets vertical velocity on ``r18/r20``
      to catch the 1-tile ``r23`` tunnel mid-fall, Spring Ball hops over the
      Magdollite pit, unmorphs, and exits ``n2``.
    - ``n2 -> n3``: Morphs immediately, Spring Ball hops into ``r23``, steers a
      zero-bounce drop through the vertical snake chute to ``r41``, unmorphs
      completely, and exits ``n3``.
    """
    _ = target_px
    if int(session.state.room_id) != ROOM_ICE_BEAM_SNAKE:
        return False, 0, "wrong_room"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    st = session.state
    if not (bool(st.morph_ball) and (int(st.equipped_items) & ram.SPRING_BALL_MASK)):
        return False, 0, "missing_morph_or_springball"

    f0 = int(getattr(session, "frame", 0))

    # Branch 1: n1 -> n2 (top-right door -> middle-right door)
    if from_node == 1 and to_node == 2:
        if not (int(st.equipped_items) & ram.BOMBS_MASK):
            return False, 0, "missing_bombs"
        for _ in range(25):
            if int(session.state.samus_x) <= 204:
                break
            _step(session, "LEFT", reason="im_sn_align")
        if not _morph_in_place(session):
            return False, int(getattr(session, "frame", f0)) - f0, "snake_n1_morph_fail"
        for _ in range(8):
            _step(session, reason="im_sn_settle")
        for f in range(300):
            _wait_if_auto_refilling(session, deadline=deadline)
            pause_refill_reserve_if_low(session, threshold=20, min_hp=4, deadline=deadline)
            if _deadline_exceeded(deadline) or _is_dead(session):
                return False, int(getattr(session, "frame", f0)) - f0, "snake_n1_drop_abort"
            s = session.state
            x, y, vd = int(s.samus_x), int(s.samus_y), int(s.vertical_direction)
            if x >= 230 and 365 <= y <= 386:
                break
            if y < 180:
                _step(session, "X", reason="im_sn_bomb") if (f % 35 == 0) else _step(session, reason="im_sn_bw")
            elif y < 310:
                if vd == 0 and y >= 270:
                    _step(session, "LEFT", reason="im_sn_r18_l")
                else:
                    _step(session, "RIGHT", reason="im_sn_r18_r") if x < 215 else _step(session, reason="im_sn_r18_w")
            elif y < 355:
                _step(session, "LEFT", reason="im_sn_c12") if x > 202 else _step(session, reason="im_sn_c12_w")
            else:
                _step(session, "RIGHT", reason="im_sn_r23_in")
        if int(session.state.samus_x) < 225:
            return False, int(getattr(session, "frame", f0)) - f0, "snake_n1_r23_miss"
        for _ in range(240):
            _wait_if_auto_refilling(session, deadline=deadline)
            pause_refill_reserve_if_low(session, threshold=20, min_hp=4, deadline=deadline)
            if _deadline_exceeded(deadline) or _is_dead(session):
                return False, int(getattr(session, "frame", f0)) - f0, "snake_n1_pit_abort"
            s = session.state
            x, y, vd = int(s.samus_x), int(s.samus_y), int(s.vertical_direction)
            if x >= 456 and y <= 405 and vd == 0:
                break
            if x < 312:
                _step(session, "RIGHT", reason="im_sn_r23_roll")
            elif x < 456:
                if vd == 0 or (vd == 1 and y > 365):
                    _step(session, "RIGHT", "A", reason="im_sn_pit_hop")
                else:
                    _step(session, "RIGHT", reason="im_sn_pit_r")
            else:
                _step(session, "RIGHT", reason="im_sn_n2_r")
        for i in range(40):
            _wait_if_auto_refilling(session, deadline=deadline)
            pause_refill_reserve_if_low(session, threshold=20, min_hp=4, deadline=deadline)
            if int(session.state.pose) in (0x01, 0x02) and int(session.state.vertical_direction) == 0:
                break
            _step(session, "UP", reason="im_sn_um") if (i % 2 == 0) else _step(session, reason="im_sn_umw")
        ok = _enter_door_clean(
            session, ROOM_ICE_BEAM_SNAKE, "RIGHT", lock_color=lock_color, max_frames=120, heat=True, deadline=deadline
        )
        used = int(getattr(session, "frame", f0)) - f0
        return ok, used, ("ice_snake_n1_n2_ok" if ok else "ice_snake_n1_n2_door_fail")

    # Branch 2: n2 -> n3 (middle-right door -> bottom-right door)
    if from_node == 2 and to_node == 3:
        if not _morph_in_place(session):
            return False, int(getattr(session, "frame", f0)) - f0, "snake_n2_morph_fail"
        for _ in range(180):
            _wait_if_auto_refilling(session, deadline=deadline)
            pause_refill_reserve_if_low(session, threshold=18, min_hp=4, deadline=deadline)
            if _deadline_exceeded(deadline) or _is_dead(session):
                return False, int(getattr(session, "frame", f0)) - f0, "snake_n2_r23_abort"
            s = session.state
            x, y, vd = int(s.samus_x), int(s.samus_y), int(s.vertical_direction)
            if x <= 204 and y <= 385:
                break
            if x > 330:
                _step(session, "LEFT", reason="im_sn2_roll")
            elif x >= 312 and y > 382:
                _step(session, "A", reason="im_sn2_hop") if (vd == 0 or vd == 1) else _step(session, "LEFT", reason="im_sn2_l")
            else:
                _step(session, "LEFT", reason="im_sn2_tun")
        for _ in range(160):
            _wait_if_auto_refilling(session, deadline=deadline)
            pause_refill_reserve_if_low(session, threshold=18, min_hp=4, deadline=deadline)
            if _deadline_exceeded(deadline) or _is_dead(session):
                return False, int(getattr(session, "frame", f0)) - f0, "snake_n2_drop_abort"
            s = session.state
            x, y = int(s.samus_x), int(s.samus_y)
            if y >= 656:
                break
            if y < 450:
                _step(session, "LEFT", reason="im_sn2_d1") if x > 200 else _step(session, reason="im_sn2_d1w")
            elif y < 520:
                _step(session, "RIGHT", reason="im_sn2_d2") if x < 216 else _step(session, reason="im_sn2_d2w")
            elif y < 580:
                _step(session, "LEFT", reason="im_sn2_d3") if x > 200 else _step(session, reason="im_sn2_d3w")
            else:
                _step(session, reason="im_sn2_d4")
        for i in range(18):
            _wait_if_auto_refilling(session, deadline=deadline)
            if int(session.state.pose) in (0x01, 0x02):
                break
            _step(session, "UP", reason="im_sn2_um") if (i % 2 == 0) else _step(session, reason="im_sn2_umw")
        ok = _enter_door_clean(
            session,
            ROOM_ICE_BEAM_SNAKE,
            "RIGHT",
            lock_color=lock_color,
            max_frames=90,
            heat=True,
            shoot_period=3,
            deadline=deadline,
        )
        used = int(getattr(session, "frame", f0)) - f0
        return ok, used, ("ice_snake_n2_n3_ok" if ok else "ice_snake_n2_n3_door_fail")

    return False, 0, "ice_snake_unsupported_edge"


# ---------------------------------------------------------------------------
# Generalized Insane+ Movement Dispatcher (Matches #9 Plumbing Contract)
# ---------------------------------------------------------------------------


def can_handle_insane_movement(
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
) -> bool:
    """Return True if this module has a Clean Insane+ movement solver for this edge."""
    rid = int(room_id)
    strat_blob = " ".join(str(s).lower() for s in strat_names)
    if any(kw in strat_blob for kw in _ALL_MOVEMENT_KEYWORDS):
        return True

    if rid == ROOM_THE_MOAT:
        return (from_node in (None, 1)) and (to_node in (None, 2, 3))
    if rid == ROOM_CLIMB:
        return (from_node in (4, 5)) and (to_node == 3)
    if rid == ROOM_MT_EVEREST:
        return (from_node in (None, 2)) and (to_node in (None, 4, 5, 11))
    if rid == ROOM_RED_FISH_ROOM:
        return (from_node in (None, 2)) and (to_node in (None, 1))
    if rid == ROOM_CRAB_SHAFT:
        return (from_node in (None, 1)) and (to_node in (None, 4))
    if rid == ROOM_ACID_STATUE:
        return (from_node in (None, 1)) and (to_node in (None, 2, 3))
    if rid == ROOM_BOULDER_ROOM:
        return (from_node in (None, 3)) and (to_node in (None, 2))
    if rid == ROOM_ICE_BEAM_SNAKE:
        return (from_node == 1 and to_node == 2) or (from_node == 2 and to_node == 3)
    if rid == ROOM_CRUMBLE_SHAFT:
        return (from_node in (None, 2)) and (to_node in (None, 1))
    if rid == ROOM_CLIMB_SUPERS:
        return (from_node in (None, 1)) and (goal_kind == "item" or to_node in (None, 4, 6))
    return False


def try_insane_movement_solver(
    session: Any,
    target_px: tuple[int, int] | None,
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
    """Dispatch to a specialized Clean Insane+ movement solver with safe rollback.

    Enforces ``room_id`` guard, ``deadline`` guard, ``1 <= jobs <= 4`` cap,
    zero RAM writes, and bit-exact snapshot rollback on miss (never rolling back
    under ``LiveGuardEnv``).
    """
    _ = item_plm_slot
    n_jobs = _clamp_jobs(jobs)
    if _deadline_exceeded(deadline):
        return False, 0, "deadline_exceeded"
    env = getattr(session, "env", None)
    if env is None or getattr(session, "state", None) is None:
        return False, 0, "no_session_env"
    rid = int(room_id)
    if int(session.state.room_id) != rid:
        return False, 0, "room_id_mismatch"
    if not can_handle_insane_movement(
        rid,
        from_node=from_node,
        to_node=to_node,
        goal_kind=goal_kind,
        strat_names=strat_names,
    ):
        return False, 0, "unsupported_room_or_edge"

    live_guarded = is_live_guarded_env(env)
    snap: bytes | None = None
    snap_f = int(getattr(session, "frame", 0))
    if not live_guarded:
        snap, snap_f = _snapshot(session)

    def _finish(ok: bool, used: int, detail: str) -> tuple[bool, int, str]:
        if not ok and snap is not None:
            _restore(session, snap, snap_f)
            return False, 0, detail
        return ok, used, detail

    strat_blob = " ".join(str(s).lower() for s in strat_names)

    if rid == ROOM_THE_MOAT:
        ok, used, det = solve_moat_double_spring_fling(
            session, target_px, to_node=to_node, goal_kind=goal_kind, lock_color=lock_color, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_CLIMB:
        ok, used, det = solve_climb_insane(
            session, target_px, from_node=from_node, to_node=to_node, lock_color=lock_color, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_MT_EVEREST:
        ok, used, det = solve_mt_everest_gravity_jump(
            session, target_px, to_node=to_node, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_RED_FISH_ROOM:
        ok, used, det = solve_red_fish_room_insane(
            session,
            target_px,
            from_node=from_node,
            to_node=to_node,
            lock_color=lock_color,
            jobs=n_jobs,
            deadline=deadline,
        )
        return _finish(ok, used, det)

    if rid == ROOM_CRAB_SHAFT:
        ok, used, det = solve_crab_shaft_bootless_uwj(
            session, target_px, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_ACID_STATUE:
        ok, used, det = solve_acid_statue_ceiling_bj(
            session, target_px, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_BOULDER_ROOM:
        ok, used, det = solve_boulder_room_water_escape(
            session, target_px, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_ICE_BEAM_SNAKE:
        ok, used, det = solve_ice_beam_snake_insane(
            session, target_px, from_node=from_node, to_node=to_node, lock_color=lock_color, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_CRUMBLE_SHAFT:
        ok, used, det = solve_crumble_shaft_consecutive_jumps(
            session, target_px, deadline=deadline
        )
        return _finish(ok, used, det)

    if rid == ROOM_CLIMB_SUPERS:
        ok, used, det = solve_climb_supers_diagonal_bj(
            session, target_px, deadline=deadline
        )
        return _finish(ok, used, det)

    # Generic strat-keyword fallback for other rooms.
    if any(kw in strat_blob for kw in _GRAVITY_JUMP_KEYWORDS):
        ok, used, det = perform_gravity_jump(session, deadline=deadline)
        return _finish(ok, used, det)
    if any(kw in strat_blob for kw in _SPRING_FLING_KEYWORDS):
        ok, used, det = perform_spring_fling(session, deadline=deadline)
        return _finish(ok, used, det)
    if any(kw in strat_blob for kw in _CEILING_BJ_KEYWORDS) and target_px is not None:
        d = "LEFT" if target_px[0] < int(session.state.samus_x) else "RIGHT"
        ok, used, det = perform_ceiling_bomb_jump(
            session, direction=d, target_x=target_px[0], ceiling_y=max(72, target_px[1] - 48), deadline=deadline
        )
        return _finish(ok, used, det)
    if any(kw in strat_blob for kw in _DIAGONAL_BJ_KEYWORDS) and target_px is not None:
        d = "LEFT" if target_px[0] < int(session.state.samus_x) else "RIGHT"
        ok, used, det = perform_diagonal_bomb_jump(
            session, direction=d, target_x=target_px[0], target_y=target_px[1], deadline=deadline
        )
        return _finish(ok, used, det)
    if any(kw in strat_blob for kw in _WATER_ESCAPE_KEYWORDS):
        ok, used, det = perform_bomb_jump_water_escape(session, deadline=deadline)
        return _finish(ok, used, det)
    if any(kw in strat_blob for kw in _CRUMBLE_JUMP_KEYWORDS):
        ok, used, det = perform_crumble_jump_climb(session, deadline=deadline)
        return _finish(ok, used, det)

    return _finish(False, 0, "no_matching_insane_movement_solver")
