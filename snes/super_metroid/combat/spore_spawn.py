"""Spore Spawn fight policies: Survival floor-bounce and Clean left-ledge.

Human tape (full_start_v1 s6 hop 11, room ``0x9DC7``) sits morphed at the
left-corner ledge top ``(x≈21, y≈697)``. Windows 1–3 are two-missile
dash-bounces under the live eye. Later parks collapse after one hit.
Missiles are farmable from bouncing-spore droplets (sm-json 80% missiles)
so a short fight can clear on the natural 10-cap without resource writes.

- :func:`play_spore_spawn_floor_bounce` — Survival continuous (assisted
  floor bounce + aim-up missiles). Approach/exit stay on the hop.
- :func:`play_spore_spawn_fight` — Clean left-ledge ball + 2-missile windows.
- :func:`play_spore_spawn_rollout` — ROM beam search with a hit-free first pass.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from collections.abc import Callable

from super_metroid.combat.features import (
    boss_defeated_in_state,
    spore_spawn_catalog,
)
from super_metroid.combat.primitives import (
    ADDR_PROJ_ID,
    ADDR_PROJ_ILIST,
    ADDR_PROJ_X,
    ADDR_PROJ_Y,
    ILIST_BIG_ENERGY,
    ILIST_MISSILES,
    ILIST_SMALL_ENERGY,
    N_ENEMY_PROJECTILES,
    PICKUP_BIG_ENERGY,
    PICKUP_MISSILE,
    PICKUP_PROJ_ID,
    PICKUP_SMALL_ENERGY,
    Pickup,
    ensure_weapon,
    list_pickups,
    settle_standing,
)
from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_morph,
    is_morph,
    select_weapon,
    unmorph,
)
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_SPORE_SPAWN = 0x9DC7
WEAPON_BEAM = 0
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2

# Human-tape morph seat (left corner of the raised pit ledge).
SEAT_X = 21
SEAT_Y = 697
LEDGE_Y_MIN = 668
LEDGE_Y_MAX = 705
FLOOR_Y = 710

# Mouth-open / fully-open hold spritemaps (same set as the continuous fight).
VULNERABLE_SPRITEMAPS = frozenset(
    {
        0xEE79,
        0xEE8B,
        0xEE9D,
        0xEEAF,
        0xEEC1,
        0xEED3,
        0xEEE5,
        0xEF3D,
        0xEF4F,
        0xEF61,
    }
)
# Fully-open holds — transition maps (EE79…) are not a reliable hit.
FULLY_OPEN_SPRITEMAPS = frozenset({0xEF3D, 0xEF4F, 0xEF61})

@dataclass(frozen=True)
class SporeSpawnStrategy:
    """Left-ledge ball + two-missile eye windows + droplet farm."""

    seat_x: int = SEAT_X
    seat_x_max: int = 28
    missiles_per_window: int = 2
    # Late parks collapse after the first hit (10f cooldown is too long).
    # Allow a 1-missile chip so the last 60 HP does not go to farm.
    min_missiles_to_fire: int = 1
    farm_until: int = 2
    jump_hold_frames: int = 48
    seat_hop_frames: int = 8
    hop_x_min: int = 62
    hop_x_max: int = 78
    missile_cooldown: int = 10
    fire_hold_frames: int = 2
    max_fight_frames: int = 24_000
    farm_sweep_frames: int = 1_600
    boss_bit_grace_frames: int = 1_200
    # Leave the seat once the eye is on the right half. Later windows park
    # around (142, 604), not the first-window (185, 586) — fire under the
    # live eye, not a hardcoded x=180–195 band.
    fire_enemy_x_min: int = 120
    fire_airborne_y: int = 660
    fire_x_left: int = 4
    fire_x_right: int = 12
    fire_x_bias: int = 6


@dataclass(frozen=True)
class SporeSpawnEvidence:
    start_frame: int
    activation_seen: bool
    defeat_frame: int | None
    boss_bit_frame: int | None
    end_frame: int
    peak_hp: int
    min_enemy_hp: int
    action_frames: int
    final_enemy_hp: int
    shots_fired: int
    farm_frames: int
    windows: int
    outcome: str
    vulnerable_spritemaps: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "start_frame": self.start_frame,
            "activation_seen": self.activation_seen,
            "defeat_frame": self.defeat_frame,
            "boss_bit_frame": self.boss_bit_frame,
            "end_frame": self.end_frame,
            "peak_hp": self.peak_hp,
            "min_enemy_hp": self.min_enemy_hp,
            "action_frames": self.action_frames,
            "final_enemy_hp": self.final_enemy_hp,
            "shots_fired": self.shots_fired,
            "farm_frames": self.farm_frames,
            "windows": self.windows,
            "outcome": self.outcome,
            "vulnerable_spritemaps": list(self.vulnerable_spritemaps),
        }


def mouth_open(state: SuperMetroidState) -> bool:
    """True while Spore Spawn's eye/mouth spritemap is a damage window."""
    return int(state.enemy0_spritemap) in VULNERABLE_SPRITEMAPS


def eye_fully_open(state: SuperMetroidState) -> bool:
    """True on the long open-hold maps where missiles actually connect."""
    return int(state.enemy0_spritemap) in FULLY_OPEN_SPRITEMAPS


def on_left_ledge(state: SuperMetroidState) -> bool:
    """True when Samus is on the raised left pit ledge (not the floor)."""
    return LEDGE_Y_MIN <= int(state.samus_y) <= LEDGE_Y_MAX and int(state.samus_x) <= 80


def under_eye(
    state: SuperMetroidState,
    slop: int | None = None,
    *,
    left: int = 4,
    right: int = 12,
) -> bool:
    """True when a straight-up missile from Samus can hit the live eye.

    Hits sit to the right of the eye: (193, 185)=+8, (193, 182)=+11 after
    the flinch. x=174 vs 185 (−11) misses. ``slop`` (legacy) uses ±slop.
    """
    dx = int(state.samus_x) - int(state.enemy0_x)
    if slop is not None:
        return abs(dx) <= slop
    return -left <= dx <= right


def in_fire_height(state: SuperMetroidState, below: int = 30) -> bool:
    """True when Samus is at/below the eye, close enough to clear the shell.

    y grows downward. Window-1 hits were 18–26px below (612 vs 586);
    36px below (622 vs 586) spent into the stalk. Later parks sit lower
    (604) so the same 30px window still includes the 622 bounce. A
    floor park (eye y≥650) is next to standing Samus — allow the floor.
    """
    eye_y = int(state.enemy0_y)
    samus_y = int(state.samus_y)
    if eye_y >= 650:
        # Must be at/below the eye (missiles go up). 35px below hits the
        # stalk; 8px above spends into empty air.
        return eye_y <= samus_y <= eye_y + 20
    return eye_y <= samus_y <= eye_y + below


def _low_floor_park(state: SuperMetroidState) -> bool:
    """Eye parked near the floor (window 4 sat at (96, 666))."""
    return int(state.enemy0_y) >= 650


def _high_right_park(state: SuperMetroidState) -> bool:
    """First-window park: eye on the right wall at y≈586, not the later (142, 604)."""
    return int(state.enemy0_x) >= 170 and int(state.enemy0_y) < 595


def _fire_target_x(state: SuperMetroidState, bias: int) -> int:
    """Bounce peak we want: proven 188 band, or just right of a low park."""
    if _high_right_park(state):
        return 188
    return int(state.enemy0_x) + bias


def seated(state: SuperMetroidState, strategy: SporeSpawnStrategy | None = None) -> bool:
    """Morphed in the left-corner seat from the human tape."""
    strat = strategy or SporeSpawnStrategy()
    return (
        is_morph(int(state.pose))
        and int(state.samus_x) <= strat.seat_x_max
        and LEDGE_Y_MIN <= int(state.samus_y) <= LEDGE_Y_MAX
    )


def fight_spore_spawn_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: SporeSpawnStrategy = SporeSpawnStrategy(),
) -> tuple[str, ...]:
    """One-frame seat / fire / farm hint (tests + AP). Play loop owns morph."""
    if state.enemy0_hp == 0:
        return ()
    if seated(state, strategy):
        if (
            mouth_open(state)
            and state.missiles >= strategy.min_missiles_to_fire
            and state.enemy0_x >= strategy.fire_enemy_x_min
        ):
            return ("UP",)
        return ()
    if on_left_ledge(state) and state.samus_x > strategy.seat_x_max:
        return ("LEFT",)
    if state.samus_y >= FLOOR_Y:
        if state.samus_x > 80:
            return ("LEFT", "B")
        return ("LEFT", "A")
    if mouth_open(state) and state.missiles >= 1 and not is_morph(state.pose):
        names: list[str] = []
        if state.samus_y > strategy.fire_airborne_y:
            names.append("A")
        if state.enemy0_y + 20 < state.samus_y:
            names.append("UP")
        if frame_index % (strategy.missile_cooldown + strategy.fire_hold_frames) < (
            strategy.fire_hold_frames
        ):
            names.append("X")
        return tuple(names)
    return ()


# Open Map Rando bottom-door pit (cols 6..9 = x 96..159, row 46 = y 736).
# On first visit (door_bit == 0), PLM 0xFA0C leaves row 46 as open air above the 0x9 exit door.
_PIT_X_LEFT = 90
_PIT_X_RIGHT = 166
_HATCH_TILE_RAM_OFF = 0x10002 + 2 * (46 * 16 + 7)
_ITEM_SPACE_JUMP = 0x0200


def _dead(session: ControllerSession) -> bool:
    st = session.state
    return int(st.health) == 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER


def _bottom_hatch_open(session: ControllerSession) -> bool:
    """True when 0x9DC7's bottom floor hatch (cols 6..9, row 46) is open air without a fast-closing cap."""
    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_SPORE_SPAWN:
        return False
    try:
        ram = env.wram if hasattr(env, "wram") else env.get_ram()
        if len(ram) <= _HATCH_TILE_RAM_OFF + 1:
            return False
        tile = int(ram[_HATCH_TILE_RAM_OFF]) | (int(ram[_HATCH_TILE_RAM_OFF + 1]) << 8)
        if (tile >> 12) != 0:
            return False
        # Standard blue closing cap PLM 0xC8C2 at 0x5CC closes into solid floor on frame 11 (db=0xFF);
        # Map Rando's 0xFA0C green cap leaves row 46 open air when door_bit == 0.
        for s in range(40):
            pid = int(ram[0x1C37 + 2 * s]) | (int(ram[0x1C38 + 2 * s]) << 8)
            if pid == 0xC8C2:
                loc = int(ram[0x1C87 + 2 * s]) | (int(ram[0x1C88 + 2 * s]) << 8)
                if loc == 0x05CC:
                    return False
        return True
    except Exception:
        return False


def _has_space_jump(state: SuperMetroidState) -> bool:
    items = int(getattr(state, "equipped_items", 0) or 0) | int(getattr(state, "collected_items", 0) or 0)
    return bool(items & _ITEM_SPACE_JUMP)


def _escape_open_bottom_hatch(session: ControllerSession) -> None:
    """Immediately steer/somersault clear of an open bottom hatch onto solid left/right floor."""
    if not _bottom_hatch_open(session):
        return
    st0 = session.state
    if not (_PIT_X_LEFT <= int(st0.samus_x) <= _PIT_X_RIGHT and int(st0.samus_y) >= 660):
        return
    esc_dir = "RIGHT" if int(st0.samus_x) >= 124 else "LEFT"
    for f in range(55):
        st = session.state
        if _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN:
            return
        sx, sy = int(st.samus_x), int(st.samus_y)
        if (sx <= _PIT_X_LEFT or sx >= _PIT_X_RIGHT) and int(st.vertical_direction) == 0:
            return
        if is_morph(int(st.pose)):
            hold(session, 1, esc_dir, "UP", reason="spore_pit_unmorph")
            continue
        has_sj = _has_space_jump(st)
        # While rising out of the upward bottom door (vertical_direction == 1) or during the
        # first 6f of pose 81/82, hold (esc_dir, "B", "A") continuously so Samus rides the full
        # upward arc onto solid floor (x>=166 or x<=90) with zero movement upgrades.
        if int(st.vertical_direction) == 1 or f < 6:
            hold(session, 1, esc_dir, "B", "A", reason="spore_pit_escape")
        elif has_sj and int(st.vertical_direction) == 2 and sy > 680 and f % 2 == 0:
            hold(session, 1, esc_dir, "B", "A", reason="spore_pit_escape_sj")
        else:
            hold(session, 1, esc_dir, "B", reason="spore_pit_escape")


def _cross_open_hatch(session: ControllerSession, direction: str) -> None:
    """Jump cleanly across the 4-tile open bottom hatch (x=96..159) onto opposite solid floor."""
    if not _bottom_hatch_open(session):
        return
    if is_morph(int(session.state.pose)):
        unmorph(session)
    if direction == "LEFT":
        # Build run-up on solid right floor (x=160..207, y>=FLOOR_Y) before leaping left over x=96..159.
        for _ in range(45):
            st = session.state
            if _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN or int(st.samus_x) <= _PIT_X_LEFT:
                return
            if int(st.samus_y) >= FLOOR_Y and int(st.samus_x) >= 186 and int(st.vertical_direction) == 0:
                break
            if int(st.vertical_direction) != 0 and _PIT_X_LEFT <= int(st.samus_x) <= _PIT_X_RIGHT:
                _escape_open_bottom_hatch(session)
                continue
            if int(st.samus_x) > 204 and int(st.samus_y) < FLOOR_Y:
                hold(session, 1, "LEFT", reason="spore_pit_drop_r")
            else:
                hold(session, 1, "RIGHT", "B", reason="spore_pit_runup_r")
        jumped = False
        for f in range(90):
            st = session.state
            if _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN:
                return
            sx, sy = int(st.samus_x), int(st.samus_y)
            if sx <= _PIT_X_LEFT and (int(st.vertical_direction) == 0 or sy <= LEDGE_Y_MAX):
                return
            has_sj = _has_space_jump(st)
            if not jumped:
                if sx <= 176 and int(st.vertical_direction) == 0 and sy >= FLOOR_Y:
                    jumped = True
                    hold(session, 1, "LEFT", "B", "A", reason="spore_pit_jump_l")
                else:
                    hold(session, 1, "LEFT", "B", reason="spore_pit_run_l")
            else:
                if int(st.vertical_direction) == 1 and sy > 600:
                    hold(session, 1, "LEFT", "B", "A", reason="spore_pit_air_l")
                elif has_sj and int(st.vertical_direction) == 2 and sx > _PIT_X_LEFT and sy > 670 and f % 2 == 0:
                    hold(session, 1, "LEFT", "B", "A", reason="spore_pit_air_l_sj")
                else:
                    hold(session, 1, "LEFT", "B", reason="spore_pit_air_l")
    else:
        # First drop from left ledge onto solid left floor (y>=FLOOR_Y, x<=72) before leaping right!
        for _ in range(55):
            st = session.state
            if _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN or int(st.samus_x) >= _PIT_X_RIGHT:
                return
            sx, sy = int(st.samus_x), int(st.samus_y)
            if sy >= FLOOR_Y and sx <= 72 and int(st.vertical_direction) == 0:
                break
            if int(st.vertical_direction) != 0 and _PIT_X_LEFT <= sx <= _PIT_X_RIGHT:
                _escape_open_bottom_hatch(session)
                continue
            if sy < FLOOR_Y or sx < 52:
                hold(session, 1, "RIGHT", reason="spore_pit_drop_l")
            else:
                hold(session, 1, "LEFT", "B", reason="spore_pit_runup_l")
        jumped = False
        for f in range(90):
            st = session.state
            if _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN:
                return
            sx, sy = int(st.samus_x), int(st.samus_y)
            if sx >= _PIT_X_RIGHT and (int(st.vertical_direction) == 0 or sy <= LEDGE_Y_MAX):
                return
            has_sj = _has_space_jump(st)
            if not jumped:
                if sx >= 74 and int(st.vertical_direction) == 0 and sy >= FLOOR_Y:
                    jumped = True
                    hold(session, 1, "RIGHT", "B", "A", reason="spore_pit_jump_r")
                else:
                    hold(session, 1, "RIGHT", "B", reason="spore_pit_run_r")
            else:
                if int(st.vertical_direction) == 1 and sy > 600:
                    hold(session, 1, "RIGHT", "B", "A", reason="spore_pit_air_r")
                elif has_sj and int(st.vertical_direction) == 2 and sx < _PIT_X_RIGHT and sy > 670 and f % 2 == 0:
                    hold(session, 1, "RIGHT", "B", "A", reason="spore_pit_air_r_sj")
                else:
                    hold(session, 1, "RIGHT", "B", reason="spore_pit_air_r")


def _seated_right(state: SuperMetroidState) -> bool:
    """Morphed in the right floor corner (x>=196, y>=710) — 0 dmg, zero pit crossings."""
    return is_morph(int(state.pose)) and int(state.samus_x) >= 196 and int(state.samus_y) >= FLOOR_Y


def _go_to_right_seat(session: ControllerSession) -> None:
    """Stay strictly on solid right floor (x>=166) and morph in the 0-dmg right corner (203, 729)."""
    _escape_open_bottom_hatch(session)
    for _ in range(90):
        st = session.state
        if _dead(session) or _seated_right(st) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
            return
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _PIT_X_LEFT <= sx <= _PIT_X_RIGHT and sy >= 660:
            _escape_open_bottom_hatch(session)
            continue
        if sx < _PIT_X_LEFT:
            _cross_open_hatch(session, "RIGHT")
            continue
        if sy < FLOOR_Y and sx > 204:
            hold(session, 1, "LEFT", reason="spore_rseat_drop")
            continue
        if sx < 198:
            if is_morph(int(st.pose)):
                hold(session, 1, "RIGHT", reason="spore_rseat_roll")
            else:
                hold(session, 1, "RIGHT", "B", reason="spore_rseat_walk")
            continue
        if int(st.vertical_direction) != 0:
            hold(session, 1, "RIGHT", reason="spore_rseat_land")
            continue
        if not is_morph(int(st.pose)):
            try:
                ensure_morph(session)
            except TimeoutError:
                return
        return


def _fire_window_right_side(
    session: ControllerSession, strategy: SporeSpawnStrategy
) -> int:
    """Open-hatch safe window: ping-pong jump arc between solid left (x<=88) and right (x>=168) floors.

    - If the open eye sits over solid right floor (ex >= 166) and Samus is on the right side,
      hops straight up on solid right floor (0 pit crossings).
    - If the open eye sits over the open bottom-door pit (ex < 166), leaps continuously from
      one solid floor to the opposite solid floor while firing straight-UP under the live eye
      at apex (holding horizontal momentum so Samus NEVER stops or falls over x=96..159!),
      then morphs in the 0-damage corner on whichever solid side she landed on.
    """
    if is_morph(int(session.state.pose)):
        unmorph(session)
    supers_avail = int(getattr(session.state, "super_missiles", 0) or 0)
    missiles_avail = int(getattr(session.state, "missiles", 0) or 0)
    if supers_avail > 0:
        want_w = WEAPON_SUPERS
    elif missiles_avail > 0:
        want_w = WEAPON_MISSILES
    else:
        return 0
    try:
        ensure_weapon(session, want_w)
    except RuntimeError:
        if want_w == WEAPON_SUPERS and missiles_avail > 0:
            want_w = WEAPON_MISSILES
            try:
                ensure_weapon(session, want_w)
            except RuntimeError:
                return 0
        else:
            return 0

    # Wait briefly on solid floor until eye is fully open (avoid launching during closing/swing).
    for _ in range(110):
        st = session.state
        if _dead(session) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
            return 0
        if eye_fully_open(st):
            break
        if not mouth_open(st):
            break
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _PIT_X_LEFT <= sx <= _PIT_X_RIGHT and sy >= 660:
            _escape_open_bottom_hatch(session)
            continue
        # Pre-position on solid floor for a clean run-up.
        if sx >= _PIT_X_RIGHT:
            if sy < FLOOR_Y and sx > 204:
                hold(session, 1, "LEFT", reason="spore_oh_prep")
            elif sx < 194:
                hold(session, 1, "RIGHT", "B", reason="spore_oh_prep")
            else:
                hold(session, 1, reason="spore_oh_prep")
        else:
            if sy < FLOOR_Y or sx < 52:
                hold(session, 1, "RIGHT", reason="spore_oh_prep")
            elif sx > 64:
                hold(session, 1, "LEFT", "B", reason="spore_oh_prep")
            else:
                hold(session, 1, reason="spore_oh_prep")

    st0 = session.state
    if _dead(session) or st0.enemy0_hp == 0 or int(st0.room_id) != ROOM_SPORE_SPAWN or not mouth_open(st0):
        return 0

    shots = 0
    last_spend = -99
    hurt = frozenset({81, 83, 84, 109, 143, 158, 159, 160})
    cd_gap = 20 if want_w == WEAPON_SUPERS else 10
    left = strategy.fire_x_left
    right = strategy.fire_x_right
    ex0 = int(st0.enemy0_x)

    # Case A: Eye parked directly over solid right floor (ex >= 166) and Samus is on right floor!
    if ex0 >= 166 and int(st0.samus_x) >= _PIT_X_RIGHT:
        jump_hold = 0
        for idx in range(180):
            st = session.state
            if st.enemy0_hp == 0 or _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN:
                break
            sx, sy = int(st.samus_x), int(st.samus_y)
            if _PIT_X_LEFT <= sx <= _PIT_X_RIGHT and sy >= 660:
                _escape_open_bottom_hatch(session)
                break
            ammo_left = int(getattr(st, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(st.missiles)
            if ammo_left <= 0 or (idx >= 30 and not mouth_open(st)):
                break
            ex, ey = int(st.enemy0_x), int(st.enemy0_y)
            on_floor = sy >= FLOOR_Y and int(st.vertical_direction) == 0
            if on_floor and jump_hold == 0 and mouth_open(st):
                jump_hold = 52
            hold_jump = jump_hold > 0 and (on_floor or sy > ey + 12)
            jump_hold = max(0, jump_hold - 1)
            fire = (
                under_eye(st, left=left, right=right)
                and in_fire_height(st)
                and eye_fully_open(st)
                and int(st.pose) not in hurt
                and ammo_left > 0
                and shots < strategy.missiles_per_window
            )
            tap_x = fire and (session.frame - last_spend) >= cd_gap
            if fire and tap_x:
                names = ["UP", "A", "X"]
            elif fire:
                names = ["UP", "A"]
            elif on_floor:
                tdir = "LEFT" if sx > ex + 8 and sx > _PIT_X_RIGHT + 10 else "RIGHT"
                names = [tdir, "B", "A"]
            else:
                names = ["UP"]
                if sx < ex - left:
                    names.insert(0, "RIGHT")
                elif sx > ex + right and sx > _PIT_X_RIGHT + 8:
                    names.insert(0, "LEFT")
                if hold_jump and int(st.vertical_direction) == 1:
                    names.extend(("A", "B"))
                elif _has_space_jump(st) and int(st.vertical_direction) == 2 and sy > ey + 28 and idx % 2 == 0:
                    names.append("A")
            ms_before = ammo_left
            hold(session, 1, *tuple(dict.fromkeys(names)), reason="spore_oh_right")
            ammo_after = int(getattr(session.state, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(session.state.missiles)
            if ammo_after < ms_before:
                shots += 1
                last_spend = session.frame
            if shots >= strategy.missiles_per_window:
                break
        return shots

    # Case B: Ping-pong arc jump across the open hatch (from solid floor to opposite solid floor),
    # firing straight-UP under the live eye as Samus sails through x=ex at apex!
    for pass_i in range(2):
        st = session.state
        if _dead(session) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
            break
        if shots >= strategy.missiles_per_window or not mouth_open(st):
            break
        ammo_left = int(getattr(st, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(st.missiles)
        if ammo_left <= 0:
            break
        go_left = int(st.samus_x) >= 128
        move_dir = "LEFT" if go_left else "RIGHT"
        # Step 1: get clean grounded run-up on current solid floor.
        for _ in range(45):
            st = session.state
            if _dead(session) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
                return shots
            sx, sy = int(st.samus_x), int(st.samus_y)
            if _PIT_X_LEFT <= sx <= _PIT_X_RIGHT and sy >= 660:
                _escape_open_bottom_hatch(session)
                continue
            if go_left:
                if sy >= FLOOR_Y and sx >= 190 and int(st.vertical_direction) == 0:
                    break
                hold(session, 1, "LEFT" if (sy < FLOOR_Y and sx > 204) else "RIGHT", "B", reason="spore_oh_runup")
            else:
                if sy >= FLOOR_Y and sx <= 64 and int(st.vertical_direction) == 0:
                    break
                if sy < FLOOR_Y or sx < 52:
                    hold(session, 1, "RIGHT", reason="spore_oh_runup")
                else:
                    hold(session, 1, "LEFT", "B", reason="spore_oh_runup")
        # Step 2: sprint to takeoff edge and leap across the open pit, tapping UP+X under the eye!
        jumped = False
        for f in range(95):
            st = session.state
            if _dead(session) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
                return shots
            sx, sy = int(st.samus_x), int(st.samus_y)
            if jumped and ((go_left and sx <= _PIT_X_LEFT) or ((not go_left) and sx >= _PIT_X_RIGHT)):
                if int(st.vertical_direction) == 0 or sy <= LEDGE_Y_MAX:
                    break
            ammo_left = int(getattr(st, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(st.missiles)
            ey = int(st.enemy0_y)
            has_sj = _has_space_jump(st)
            if not jumped:
                takeoff = (sx <= 176) if go_left else (sx >= 74)
                if takeoff and sy >= FLOOR_Y and int(st.vertical_direction) == 0:
                    jumped = True
                    hold(session, 1, move_dir, "B", "A", reason="spore_oh_leap")
                else:
                    hold(session, 1, move_dir, "B", reason="spore_oh_sprint")
                continue

            fire = (
                under_eye(st, left=left, right=right)
                and in_fire_height(st, below=30)
                and eye_fully_open(st)
                and int(st.pose) not in hurt
                and ammo_left > 0
                and shots < strategy.missiles_per_window
            )
            tap_x = fire and (session.frame - last_spend) >= cd_gap
            if fire:
                # NEVER hold LEFT/RIGHT on the fire frame — horizontal d-pad aims diagonally into the shell!
                # Samus keeps her airborne horizontal momentum across the pit during the 1-2f straight-UP shot.
                names = ["UP"]
                if sy > ey + 12 and int(st.vertical_direction) == 1:
                    names.append("A")
                if tap_x:
                    names.append("X")
            else:
                names = [move_dir, "B"]
                # Hold jump while rising to clear the 4-tile pit & reach eye height; hold UP near eye.
                if int(st.vertical_direction) == 1 and sy > max(595, ey + 10):
                    names.append("A")
                elif has_sj and int(st.vertical_direction) == 2 and sy > 665 and (
                    (go_left and sx > _PIT_X_LEFT) or ((not go_left) and sx < _PIT_X_RIGHT)
                ) and f % 2 == 0:
                    names.append("A")
                if abs(sx - int(st.enemy0_x)) <= 24 and sy <= ey + 38 and eye_fully_open(st):
                    names = ["UP"]
                    if sy > ey + 12 and int(st.vertical_direction) == 1:
                        names.append("A")
            ms_before = ammo_left
            hold(session, 1, *tuple(dict.fromkeys(names)), reason="spore_oh_arc")
            ammo_after = int(getattr(session.state, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(session.state.missiles)
            if ammo_after < ms_before:
                shots += 1
                last_spend = session.frame
        if shots >= strategy.missiles_per_window or not eye_fully_open(session.state):
            break
    return shots


def _morph_in_corner(session: ControllerSession, strategy: SporeSpawnStrategy) -> None:
    """Walk LEFT on the ledge to the human corner, then morph."""
    for _ in range(40):
        st = session.state
        if _dead(session) or seated(st, strategy):
            return
        if not on_left_ledge(st):
            return
        if st.samus_x <= strategy.seat_x_max:
            break
        hold(session, 1, "LEFT", reason="spore_ledge_left")
    if _dead(session) or seated(session.state, strategy):
        return
    if on_left_ledge(session.state) and not is_morph(session.state.pose):
        try:
            ensure_morph(session)
        except TimeoutError:
            return


def _go_to_seat(session: ControllerSession, strategy: SporeSpawnStrategy) -> None:
    """Land, one short hop from x≈70, morph in the human-tape corner.

    Tune-hop from the enter pin: LEFT+A ×8 at x≈74 lands (21, 697) pose 65.
    Holding A against the left wall (x<50) wall-jumps out of the pit.
    Also handles Map Rando top-door (n1, x=216, y=139) entry by walking LEFT off the top ledge
    and Map Rando open bottom-door pit (door_bit=0, x=96..159).
    """
    open_hatch = _bottom_hatch_open(session)
    if open_hatch:
        _escape_open_bottom_hatch(session)
    if session.state.samus_y < 500:
        for _ in range(300):
            st_f = session.state
            if st_f.samus_y >= LEDGE_Y_MIN or _dead(session):
                break
            if st_f.samus_y < 240 and st_f.samus_x > 140:
                hold(session, 1, "LEFT", "B", reason="spore_drop_n1")
            else:
                hold(session, 1, reason="spore_fall_in")
    if open_hatch:
        _escape_open_bottom_hatch(session)
    settle_standing(session, min_y=LEDGE_Y_MIN, max_frames=80, reason="spore_land")
    if seated(session.state, strategy) or _dead(session) or session.state.enemy0_hp == 0:
        return
    if on_left_ledge(session.state):
        _morph_in_corner(session, strategy)
        return
    if open_hatch and int(session.state.samus_x) > _PIT_X_LEFT:
        _cross_open_hatch(session, "LEFT")
        if seated(session.state, strategy) or _dead(session) or session.state.enemy0_hp == 0:
            return
        if on_left_ledge(session.state):
            _morph_in_corner(session, strategy)
            return

    for _ in range(90):
        st = session.state
        if _dead(session) or seated(st, strategy) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
            return
        if on_left_ledge(st):
            _morph_in_corner(session, strategy)
            return
        if open_hatch and int(st.samus_x) > _PIT_X_LEFT:
            _cross_open_hatch(session, "LEFT")
            continue
        if st.samus_y < LEDGE_Y_MIN:
            hold(session, 1, reason="spore_fall_in")
            continue
        if st.samus_y >= FLOOR_Y and strategy.hop_x_min <= st.samus_x <= strategy.hop_x_max:
            break
        if st.samus_x < strategy.hop_x_min:
            hold(session, 1, "RIGHT", reason="spore_off_wall")
        else:
            hold(session, 1, "LEFT", "B", reason="spore_floor_left")

    st = session.state
    if seated(st, strategy) or _dead(session) or st.enemy0_hp == 0:
        return
    if on_left_ledge(st):
        _morph_in_corner(session, strategy)
        return
    if st.samus_y >= FLOOR_Y and 60 <= st.samus_x <= 80:
        hold(session, strategy.seat_hop_frames, "LEFT", "A", reason="spore_ledge_hop")
        for _ in range(28):
            st = session.state
            if _dead(session) or on_left_ledge(st):
                break
            if st.samus_x < 50:
                hold(session, 1, reason="spore_hop_idle")
            else:
                hold(session, 1, "LEFT", reason="spore_ledge_left")
    if on_left_ledge(session.state):
        _morph_in_corner(session, strategy)


def _keep_seat(session: ControllerSession, strategy: SporeSpawnStrategy) -> None:
    """Nudge back into the morph corner if a shot or hit pushed Samus out."""
    st = session.state
    if seated(st, strategy):
        return
    if is_morph(st.pose) and on_left_ledge(st) and st.samus_x > strategy.seat_x:
        hold(session, 4, "LEFT", reason="spore_seat_nudge")
        return
    if on_left_ledge(st):
        if st.samus_x > strategy.seat_x_max:
            hold(session, 4, "LEFT", reason="spore_seat_nudge")
        if not is_morph(session.state.pose):
            try:
                ensure_morph(session)
            except TimeoutError:
                return
        return
    _go_to_seat(session, strategy)


def _fire_window(
    session: ControllerSession, strategy: SporeSpawnStrategy
) -> int:
    """Dash-bounce under the live eye and tap two straight-up missiles.

    Window 1 parks at (185, 586); later windows park near (142, 604). A
    hardcoded x=180–195 band spends both shots into empty air. Missiles go
    straight up — no LEFT/RIGHT on the fire frame. Dash-bounce (B+A) is
    required: standing hops stall at y≈660. Take off from ~30px left of
    the eye so the bounce peaks underneath.
    """
    open_hatch = _bottom_hatch_open(session)
    if is_morph(session.state.pose):
        unmorph(session)
    supers_avail = int(getattr(session.state, "super_missiles", 0) or 0)
    missiles_avail = int(getattr(session.state, "missiles", 0) or 0)
    if supers_avail > 0:
        want_w = WEAPON_SUPERS
    elif missiles_avail > 0:
        want_w = WEAPON_MISSILES
    else:
        return 0
    try:
        ensure_weapon(session, want_w)
    except RuntimeError:
        if want_w == WEAPON_SUPERS and missiles_avail > 0:
            want_w = WEAPON_MISSILES
            try:
                ensure_weapon(session, want_w)
            except RuntimeError:
                return 0
        else:
            return 0

    left = strategy.fire_x_left
    right = strategy.fire_x_right
    bias = strategy.fire_x_bias
    if open_hatch and int(session.state.samus_x) <= _PIT_X_LEFT:
        # Jump cleanly across the open bottom hatch onto solid right floor (x>=166).
        _cross_open_hatch(session, "RIGHT")

    for _ in range(100):
        st = session.state
        if _dead(session) or st.enemy0_hp == 0 or int(st.room_id) != ROOM_SPORE_SPAWN:
            return 0
        if open_hatch and _PIT_X_LEFT <= int(st.samus_x) <= _PIT_X_RIGHT and int(st.samus_y) >= 675:
            _escape_open_bottom_hatch(session)
            continue
        if st.samus_x < 55:
            hold(session, 1, "RIGHT", reason="spore_off_wall")
            continue
        target = _fire_target_x(st, bias)
        if open_hatch:
            # Stay on solid right floor (x>=168) when approaching; never walk into x=96..159.
            target = max(_PIT_X_RIGHT + 2, target)
        close = 40 if _high_right_park(st) else 12 if _low_floor_park(st) else 18
        if st.samus_y >= FLOOR_Y and abs(st.samus_x - target) <= close:
            break
        face = "RIGHT" if st.samus_x < target else "LEFT"
        if open_hatch and st.samus_y >= FLOOR_Y and st.samus_x >= _PIT_X_RIGHT and face == "LEFT" and st.samus_x <= _PIT_X_RIGHT + 4:
            break
        if st.samus_y >= FLOOR_Y:
            # Dash only while far — a long run-up through a low park
            # overlaps the body (pose 143) and skips the fire frame.
            dash = _high_right_park(st) or abs(st.samus_x - target) > 50
            names = (face, "B") if dash else (face,)
            hold(session, 1, *names, reason="spore_close")
        else:
            hold(session, 1, face, reason="spore_close")

    shots = 0
    jump_hold = 0
    last_spend = -99
    hurt = frozenset({81, 83, 84, 109, 143, 158, 159, 160})
    for _index in range(220):
        st = session.state
        if st.enemy0_hp == 0 or _dead(session) or int(st.room_id) != ROOM_SPORE_SPAWN:
            break
        on_floor = st.samus_y >= FLOOR_Y
        sx, sy = int(st.samus_x), int(st.samus_y)
        # Open bottom-hatch safety guard: never fall into x=96..159 at y>=675!
        if open_hatch and _PIT_X_LEFT <= sx <= _PIT_X_RIGHT and sy >= 675 and int(st.vertical_direction) == 2:
            esc = "RIGHT" if sx >= 128 else "LEFT"
            has_sj = _has_space_jump(st)
            if has_sj and _index % 2 == 0:
                hold(session, 1, esc, "B", "A", reason="spore_pit_guard_sj")
            else:
                hold(session, 1, esc, "B", reason="spore_pit_guard")
            jump_hold = 0
            continue
        if st.samus_x < 55:
            jump_hold = 0
            hold(session, 1, "RIGHT", reason="spore_off_wall")
            continue
        # Steer at the live eye (not eye+bias). Bias is only the approach
        # target; using it here leaves a dead zone at x=157 vs eye 142
        # (inside ±(eye+6) so no steer, outside ±eye so no fire).
        aim = int(st.enemy0_x)
        if open_hatch and aim < _PIT_X_RIGHT - 16:
            # Eye moved over/left of the open floor hatch: don't step into x=96..159; wait on solid right floor.
            if on_floor and sx >= _PIT_X_RIGHT:
                break
            aim = _PIT_X_RIGHT + 14
        dx = st.samus_x - aim
        if dx < -left:
            jump_dir = "RIGHT"
        elif dx > right:
            jump_dir = "LEFT"
        else:
            jump_dir = ""
        # With open floor hatch, clamp grounded & airborne steering strictly onto solid right floor (x>=168).
        edge_jump = False
        if open_hatch:
            if sx <= _PIT_X_RIGHT + 6 and jump_dir == "LEFT":
                jump_dir = ""
            if sx < _PIT_X_RIGHT:
                jump_dir = "RIGHT"
        if on_floor and jump_hold == 0:
            if _low_floor_park(st):
                # Short hop: 18f peaks above the eye (y≈651) and contacts.
                # 8f stays in the 20px-below band for both taps.
                jump_hold = 12 if mouth_open(st) else 0
            else:
                jump_hold = 52 if mouth_open(st) else 36
        hold_jump = jump_hold > 0
        # Don't rise through the eye — the second tap then spends above it.
        if not on_floor and st.samus_y <= int(st.enemy0_y) + 12:
            hold_jump = False
        jump_hold = max(0, jump_hold - 1)
        ammo_left = int(getattr(st, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(st.missiles)
        fire = (
            under_eye(st, left=left, right=right)
            and in_fire_height(st)
            and mouth_open(st)
            and st.pose not in hurt
            and ammo_left > 0
            and shots < strategy.missiles_per_window
        )
        cd_gap = 20 if want_w == WEAPON_SUPERS else 10
        tap_x = fire and (session.frame - last_spend) >= cd_gap
        if fire and tap_x:
            names_list = ["UP", "A", "X"]
        elif fire:
            # Stay put through the 10f cooldown. Steering here walked
            # window 1 off the proven (193, 612) seat; if the eye leaves
            # slop, `fire` drops and the airborne steer tracks it.
            names_list = ["UP", "A"]
        elif on_floor:
            if edge_jump:
                names_list = [jump_dir, "B", "A"]
            elif _low_floor_park(st):
                if open_hatch and ((sx >= _PIT_X_RIGHT and jump_dir == "LEFT") or (sx <= _PIT_X_LEFT and jump_dir == "RIGHT")):
                    names_list = [jump_dir, "B", "A"]
                else:
                    names_list = [jump_dir or "RIGHT"]
                    if hold_jump:
                        names_list.append("A")
            else:
                names_list = [jump_dir or "RIGHT", "A"]
                if hold_jump:
                    names_list.append("B")
        else:
            names_list = ["UP"]
            if jump_dir:
                names_list.insert(0, jump_dir)
            if hold_jump:
                names_list.append("A")
                if not _low_floor_park(st):
                    names_list.append("B")
        ms_before = ammo_left
        hold(session, 1, *tuple(dict.fromkeys(names_list)), reason="spore_eye_shot")
        ammo_after = int(getattr(session.state, "super_missiles", 0) or 0) if want_w == WEAPON_SUPERS else int(session.state.missiles)
        if ammo_after < ms_before:
            shots += 1
            last_spend = session.frame
        if shots >= strategy.missiles_per_window:
            break

    if not _dead(session) and session.state.enemy0_hp > 0 and int(session.state.room_id) == ROOM_SPORE_SPAWN:
        if open_hatch:
            _escape_open_bottom_hatch(session)
        for _ in range(24):
            if session.state.pose not in hurt:
                break
            if open_hatch and _PIT_X_LEFT <= int(session.state.samus_x) <= _PIT_X_RIGHT:
                esc = "RIGHT" if int(session.state.samus_x) >= 128 else "LEFT"
                hold(session, 1, esc, "B", reason="spore_land_pit")
            else:
                hold(session, 1, reason="spore_land")
        _go_to_seat(session, strategy)
        if not seated(session.state, strategy) and not _dead(session):
            _go_to_seat(session, strategy)
    return shots


def _walk_toward_x(session: ControllerSession, target_x: int, frames: int) -> None:
    for _ in range(frames):
        st = session.state
        if abs(st.samus_x - target_x) <= 4:
            return
        hold(
            session,
            1,
            "RIGHT" if st.samus_x < target_x else "LEFT",
            reason="spore_farm_walk",
        )


def _farm_drops(session: ControllerSession, strategy: SporeSpawnStrategy) -> int:
    """Shoot bouncing spores with the beam; collect $F337 missile pickups.

    Spores only drop when shot (bank $86 DC34). select_weapon(missiles) at 0
    ammo raises — stay on beam until missiles > 0.
    """
    start = session.frame
    open_hatch = _bottom_hatch_open(session)
    want = min(strategy.farm_until, int(session.state.max_missiles) or strategy.farm_until)
    if is_morph(session.state.pose):
        unmorph(session)
    try:
        select_weapon(session, 0)
    except RuntimeError:
        pass
    env = getattr(session, "env", None)
    walk_right = True
    for index in range(strategy.farm_sweep_frames):
        st = session.state
        if _dead(session) or st.enemy0_hp == 0 or st.missiles >= want or int(st.room_id) != ROOM_SPORE_SPAWN:
            break
        if open_hatch and _PIT_X_LEFT <= int(st.samus_x) <= _PIT_X_RIGHT and int(st.samus_y) >= 675:
            _escape_open_bottom_hatch(session)
            continue
        if st.samus_y < 500:
            hold(session, 1, reason="spore_farm_fall")
            continue
        drops = list_pickups(env)
        missiles = [
            d for d in drops
            if d.kind == PICKUP_MISSILE
            and (
                not open_hatch
                or (int(st.samus_x) <= _PIT_X_LEFT and d.x <= _PIT_X_LEFT - 4)
                or (int(st.samus_x) >= _PIT_X_RIGHT and d.x >= _PIT_X_RIGHT + 4)
            )
        ]
        if missiles:
            _walk_toward_x(session, missiles[0].x, 6)
            continue
        if open_hatch:
            lo_x, hi_x = (50, _PIT_X_LEFT - 6) if int(st.samus_x) <= _PIT_X_LEFT else (_PIT_X_RIGHT + 6, 200)
        else:
            lo_x, hi_x = 50, 200
        if st.samus_x >= hi_x:
            walk_right = False
        elif st.samus_x <= lo_x:
            walk_right = True
        face = "RIGHT" if walk_right else "LEFT"
        names = [face, "UP"]
        if index % 40 < 18:
            names.append("A")
        if index % 8 < 2:
            names.append("X")
        hold(session, 1, *names, reason="spore_farm_shoot")
    if session.state.missiles > 0:
        try:
            ensure_weapon(session, WEAPON_MISSILES)
        except RuntimeError:
            pass
    if open_hatch:
        _go_to_right_seat(session)
    else:
        _go_to_seat(session, strategy)
    return session.frame - start


def play_spore_spawn_fight(
    session: ControllerSession,
    *,
    strategy: SporeSpawnStrategy = SporeSpawnStrategy(),
    require_boss_bit: bool = True,
) -> SporeSpawnEvidence:
    """Fight Spore Spawn from room ``0x9DC7`` until HP 0 (+ optional boss bit)."""
    catalog = spore_spawn_catalog()
    start = session.frame
    if session.state.room_id != ROOM_SPORE_SPAWN:
        raise RuntimeError(
            f"Spore Spawn fight expected room 0x{ROOM_SPORE_SPAWN:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    # Clear an open Map Rando bottom-door pit (door_bit=0) BEFORE idling in ensure_weapon!
    open_hatch = _bottom_hatch_open(session)
    if open_hatch:
        _escape_open_bottom_hatch(session)

    if session.state.missiles > 0:
        try:
            ensure_weapon(session, WEAPON_MISSILES)
        except RuntimeError:
            pass
    if open_hatch:
        _go_to_right_seat(session)
    else:
        _go_to_seat(session, strategy)

    peak_hp = session.state.enemy0_hp
    min_hp = session.state.enemy0_hp
    activation_seen = peak_hp >= 900 or mouth_open(session.state)
    defeat_frame: int | None = start if peak_hp == 0 else None
    boss_bit_frame: int | None = None
    shots_fired = 0
    farm_frames = 0
    windows = 0
    seen: set[int] = set()
    prev_hp = session.state.enemy0_hp

    for _ in range(strategy.max_fight_frames):
        state = session.state
        # One iteration can run a whole seat/fire routine: bound real frames too,
        # or an unreachable seat spins for millions of frames (Map Rando Seed 1).
        if session.frame - start >= strategy.max_fight_frames:
            break
        if state.room_id != ROOM_SPORE_SPAWN:
            break
        if _dead(session):
            break
        # Re-check dynamically: Map Rando's 0xFA0C bottom cap closes into solid floor (C555)
        # once Samus clears the bottom screen / lands Window 1, unlocking full floor mobility!
        open_hatch = _bottom_hatch_open(session)
        peak_hp = max(peak_hp, state.enemy0_hp)
        min_hp = min(min_hp, state.enemy0_hp)
        if mouth_open(state):
            seen.add(int(state.enemy0_spritemap))
            activation_seen = True

        if defeat_frame is None and state.enemy0_hp == 0 and prev_hp > 0:
            defeat_frame = session.frame
            min_hp = 0
        prev_hp = state.enemy0_hp

        if defeat_frame is not None:
            if boss_defeated_in_state(session.state, catalog):
                boss_bit_frame = session.frame
                break
            if not require_boss_bit:
                break
            if session.frame - defeat_frame >= strategy.boss_bit_grace_frames:
                break
            if open_hatch and _PIT_X_LEFT <= int(state.samus_x) <= _PIT_X_RIGHT:
                _escape_open_bottom_hatch(session)
            else:
                hold(session, 1, reason="spore_death_anim")
            continue

        has_ammo_now = (
            int(getattr(state, "super_missiles", 0) or 0) > 0
            or int(state.missiles) >= strategy.min_missiles_to_fire
        )
        if not has_ammo_now:
            farm_frames += _farm_drops(session, strategy)
            continue

        if open_hatch:
            # Open bottom-door pit (door_bit=0): park in the 0-dmg corner on whichever solid side
            # Samus is on (left corner (21,697) or right corner (203,729)) and ping-pong jump over
            # x=96..159 whenever the eye opens!
            if mouth_open(state) and state.enemy0_x >= 100 and has_ammo_now:
                windows += 1
                shots_fired += _fire_window_right_side(session, strategy)
                continue
            sx_cur = int(state.samus_x)
            if _PIT_X_LEFT <= sx_cur <= _PIT_X_RIGHT:
                _escape_open_bottom_hatch(session)
            elif sx_cur >= _PIT_X_RIGHT:
                if not _seated_right(state):
                    _go_to_right_seat(session)
                else:
                    hold(session, 1, reason="spore_wait_eye")
            else:
                if not seated(state, strategy):
                    _keep_seat(session, strategy)
                else:
                    hold(session, 1, reason="spore_wait_eye")
            continue

        # Leave the ball on the first vulnerable spritemap of the right-wall open.
        # Leave the ball on the first right-side open; _fire_window waits
        # at the standoff for the fully-open hold before spending missiles.
        ready = (
            mouth_open(state)
            and state.enemy0_x >= 120
            and has_ammo_now
            and (seated(state, strategy) or on_left_ledge(state))
        )
        if ready:
            windows += 1
            shots_fired += _fire_window(session, strategy)
            continue

        if not seated(state, strategy):
            _keep_seat(session, strategy)
        else:
            hold(session, 1, reason="spore_wait_eye")

    if _dead(session):
        outcome = "died"
    elif defeat_frame is not None and (
        not require_boss_bit or boss_bit_frame is not None
    ):
        outcome = "spore_spawn_defeated"
    elif defeat_frame is not None:
        outcome = "boss_bit_timeout"
    else:
        outcome = "timeout"

    return SporeSpawnEvidence(
        start_frame=start,
        activation_seen=activation_seen,
        defeat_frame=defeat_frame,
        boss_bit_frame=boss_bit_frame,
        end_frame=session.frame,
        peak_hp=peak_hp,
        min_enemy_hp=min_hp,
        action_frames=session.frame - start,
        final_enemy_hp=session.state.enemy0_hp,
        shots_fired=shots_fired,
        farm_frames=farm_frames,
        windows=windows,
        outcome=outcome,
        vulnerable_spritemaps=tuple(sorted(seen)),
    )


@dataclass(frozen=True)
class SporeSpawnFloorBounceEvidence:
    """Survival floor-bounce fight only (approach/exit stay on the hop)."""

    entry_frame: int
    activation_frame: int
    defeat_frame: int
    peak_hp: int
    observed_hp: tuple[int, ...]
    brinstar_boss_bits_before: int
    vulnerable_spritemaps: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def play_spore_spawn_floor_bounce(
    session: ControllerSession,
) -> SporeSpawnFloorBounceEvidence:
    """Assisted floor bounce + aim-up missiles until HP 0.

    Continuous Survival path. Expects natural doorway entry already in
    ``0x9DC7`` at full HP. Leave/exit climb stays on the hop.
    """
    if int(session.state.room_id) != ROOM_SPORE_SPAWN:
        raise RuntimeError(
            f"Spore Spawn floor bounce expected room 0x{ROOM_SPORE_SPAWN:04X}, "
            f"got {session.state}"
        )
    if session.state.enemy0_hp < 960:
        raise RuntimeError(f"Spore Spawn did not activate at 960 HP: {session.state}")

    entry_frame = session.frame
    activation_frame = session.frame
    peak_hp = session.state.enemy0_hp
    observed_hp = {session.state.enemy0_hp}
    boss_bits_before = session.state.boss_bits[1]
    seen_spritemaps: set[int] = set()
    # Floor bounce + aim-up missiles during open windows. Unlimited energy
    # means survival is free; damage requires airborne proximity to the core
    # (shell blocks floor shots). Continuous power-on fight ~5.2k frames
    # (~86s) vs the prior ~23k (~6+ min) single-hit-per-window loop.
    jump_direction = "RIGHT"
    jump_hold = 0
    for index in range(12_000):
        state = session.state
        peak_hp = max(peak_hp, state.enemy0_hp)
        observed_hp.add(state.enemy0_hp)
        mouth = mouth_open(state)
        if mouth:
            seen_spritemaps.add(state.enemy0_spritemap)
        # Bounce across the floor so open windows still cross under the core.
        if state.samus_x <= 65:
            jump_direction = "RIGHT"
        elif state.samus_x >= 191:
            jump_direction = "LEFT"
        if state.samus_y >= 710 and jump_hold == 0:
            # Slightly longer hold while open keeps height for multi-missile
            # windows (missile cadence ~every other frame while open).
            jump_hold = 52 if mouth else 44
        hold_jump = jump_hold > 0
        jump_hold = max(0, jump_hold - 1)
        fire = mouth and index % 2 == 0
        aim_direction = "LEFT" if state.enemy0_x < state.samus_x else "RIGHT"
        if state.samus_y >= 710:
            # Launch jump; still fire if the mouth opens during takeoff.
            names_list = [jump_direction, "A"]
            if hold_jump:
                names_list.append("B")
            if fire:
                names_list.extend(("UP", "X"))
            names = tuple(names_list)
        else:
            # Airborne: hold UP to unspin so missiles can fire, face the core.
            names_list = [aim_direction, "UP"]
            if hold_jump:
                names_list.extend(("A", "B"))
            if fire:
                names_list.append("X")
            names = tuple(names_list)
        hold(session, 1, *names, reason="fight_spore_spawn")
        if session.state.enemy0_hp == 0:
            observed_hp.add(0)
            break
    else:
        raise TimeoutError(f"Spore Spawn HP never reached zero: {session.state}")

    return SporeSpawnFloorBounceEvidence(
        entry_frame=entry_frame,
        activation_frame=activation_frame,
        defeat_frame=session.frame,
        peak_hp=peak_hp,
        observed_hp=tuple(sorted(observed_hp, reverse=True)),
        brinstar_boss_bits_before=boss_bits_before,
        vulnerable_spritemaps=tuple(sorted(seen_spritemaps)),
    )


# Development search only. The caller's session sees only the winning buttons;
# its loadless replay, rather than this rollout, is the Clean evidence.
_SPORE_SEARCH_ENV = None
_SPORE_SEARCH_ACTIONS = (
    (), ("LEFT", "B"), ("RIGHT", "B"),
    ("LEFT", "A", "B"), ("RIGHT", "A", "B"),
    ("UP", "A", "X"), ("UP", "X"), ("UP", "A"), ("UP",),
    ("LEFT", "UP", "X"), ("RIGHT", "UP", "X"),
    ("RIGHT", "UP", "A", "B"), ("LEFT", "UP", "A", "B"),
    ("UP", "A", "B", "X"), ("DOWN",), ("LEFT", "DOWN"),
    ("SELECT",),
)


def _init_spore_search(backend: str, inherited_env) -> None:
    """Create the selected emulator in the worker."""
    global _SPORE_SEARCH_ENV
    from super_metroid.dev.common import make_dev_env

    if inherited_env is not None:
        inherited_env.close()
    _SPORE_SEARCH_ENV = make_dev_env(backend=backend)
    _SPORE_SEARCH_ENV.reset()


def _spore_search_fan(task):
    """Try short presses from one saved frame within the current energy limit."""
    from retro_harness.actions import buttons
    from retro_harness.headed import fast_env_step
    from super_metroid.ram import parse_env_state

    blob, path, origin_hp, minimum_health, missiles, chunk, health_weight = task
    env = _SPORE_SEARCH_ENV
    children = []
    trials = 0
    frames = 0
    for index, names in enumerate(_SPORE_SEARCH_ACTIONS):
        env.em.set_state(blob)
        trials += 1
        action = buttons(*names)
        for _ in range(chunk):
            fast_env_step(env, action, update_obs=False)
            frames += 1
            ram = env.get_ram()
            energy = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
            if energy < minimum_health:
                break
        else:
            state = parse_env_state(env, mode="nav")
            if state.room_id != ROOM_SPORE_SPAWN:
                continue
            # The target is a candidate ordering, not an enemy simulation.
            # Only observed ROM damage gives a branch the large reward.
            target = (
                (max(21, state.enemy0_x - 50), state.enemy0_y + 30)
                if mouth_open(state) else (SEAT_X, SEAT_Y)
            )
            score = (
                (origin_hp - state.enemy0_hp) * 10_000
                + health_weight * state.health
                - (missiles - state.missiles) * 50
                - abs(state.samus_x - target[0])
                - abs(state.samus_y - target[1]) * 0.7
                + (3 if state.selected_item == WEAPON_MISSILES else 0)
            )
            if is_morph(state.pose):
                score += 20 if not mouth_open(state) and state.samus_x < 30 else -80
            end_blob = env.em.get_state()
            children.append((score, end_blob, path + ((index, chunk),), state))
    return children, trials, frames


def play_spore_spawn_rollout(
    session: ControllerSession,
    *,
    workers: int = 8,
    beam_width: int = 64,
    max_frames: int = 12_000,
    damage_budget: int = 0,
    target_damage: int | None = None,
    progress: Callable[[dict[str, object]], None] | None = None,
    checkpoint: Callable[[bytes, list, dict[str, object]], None] | None = None,
) -> dict[str, object]:
    """Search buttons against the ROM, then commit only a winning path.

    ``target_damage`` bounds a one-window bench. A full fight requires HP zero.
    If the hit-free beam runs out of moves, ``damage_budget`` allows one retry
    from the last ledge checkpoint with a lower energy floor.
    """
    import multiprocessing

    from retro_harness.actions import buttons
    from super_metroid.dev.common import state_backend, supports_fork
    from super_metroid.ram import parse_env_state

    env = getattr(session, "env", None)
    if env is None or session.state.room_id != ROOM_SPORE_SPAWN:
        raise ValueError("Spore rollout requires a live session in 0x9DC7")
    if workers < 1 or beam_width < 1 or max_frames < 8:
        raise ValueError("positive workers/beam_width and at least eight frames required")
    if damage_budget < 0:
        raise ValueError("damage_budget must be nonnegative")
    origin = parse_env_state(env, mode="nav")
    if origin.enemy0_hp <= 0 or origin.health <= 0:
        raise ValueError("Spore rollout requires a living, active boss and Samus")
    saved = env.em.get_state()
    backend = state_backend(saved)
    can_fork = supports_fork(backend)
    context = multiprocessing.get_context("fork" if can_fork else "spawn")
    inherited = env if can_fork else None
    # Start from the human ledge shortly before the next opening.
    class Prepare:
        def __init__(self):
            self.env, self.frame, self.state, self.actions = env, 0, origin, []
        def step(self, action, reason=""):
            env.step(action)
            self.frame += 1
            self.state = parse_env_state(env, mode="nav")
            self.actions.append(action)
            if self.state.health < origin.health:
                raise RuntimeError("Spore seat candidate took a hit")
            return self.state
    prepare = Prepare()
    try:
        if origin.missiles > 0:
            ensure_weapon(prepare, WEAPON_MISSILES)
        _go_to_seat(prepare, SporeSpawnStrategy())
        seat = env.em.get_state()
        idle = buttons()
        for delay in range(2_000):
            probe = parse_env_state(env, mode="nav")
            if probe.health < origin.health or mouth_open(probe):
                break
            env.step(idle)
        env.em.set_state(seat)
        prepare.state = parse_env_state(env, mode="nav")
        if probe.health >= origin.health:
            hold(prepare, max(0, delay - 39), reason="spore_window_approach")
    except Exception:
        env.em.set_state(saved)
        raise
    prefix = prepare.actions
    beam = [(0.0, env.em.get_state(), (), prepare.state)]
    trials = trial_frames = 0
    prep_restores = 1
    winner = None
    best = recovery_start = beam[0]
    minimum_health = origin.health
    recovery_floor = max(1, origin.health - damage_budget)
    checkpoint_hp = origin.enemy0_hp
    def tape(node):
        return prefix + [buttons(*_SPORE_SEARCH_ACTIONS[index])
                         for index, count in node[2] for _ in range(count)]
    try:
        with context.Pool(
            workers, initializer=_init_spore_search, initargs=(backend, inherited)
        ) as pool:
            for _ in range(max_frames // 2):
                if sum(count for _, count in best[2]) >= max_frames:
                    break
                rows = pool.map(_spore_search_fan, [
                    (node[1], node[2], origin.enemy0_hp, minimum_health,
                     origin.missiles, 8, 30 if minimum_health < origin.health else 0)
                    for node in beam
                ])
                trials += sum(row[1] for row in rows)
                trial_frames += sum(row[2] for row in rows)
                children = sorted(
                    (child for row in rows for child in row[0]),
                    key=lambda node: node[0], reverse=True,
                )
                beam = []
                seen = set()
                for node in children:
                    state = node[3]
                    key = (state.samus_x // 5, state.samus_y // 5, state.pose,
                           state.vertical_direction, state.velocity_y,
                           state.selected_item, state.missiles, state.enemy0_hp)
                    if key not in seen:
                        seen.add(key)
                        beam.append(node)
                    if len(beam) >= beam_width:
                        break
                if not beam:
                    if minimum_health == recovery_floor:
                        break
                    minimum_health = recovery_floor
                    best = recovery_start
                    beam = [best]
                    checkpoint_hp = best[3].enemy0_hp
                    continue
                best = beam[0]
                state = best[3]
                damage = origin.enemy0_hp - state.enemy0_hp
                if progress is not None:
                    progress({"frames": sum(count for _, count in best[2]),
                              "enemy_hp": state.enemy0_hp,
                              "health": state.health, "missiles": state.missiles,
                              "x": state.samus_x, "y": state.samus_y,
                              "rollout_restores": trials})
                if state.enemy0_hp == 0 or (target_damage is not None and damage >= target_damage):
                    winner = best
                    break
                # Checkpoint the ledge and verify any idle wait against the ROM.
                if seated(state) and not mouth_open(state):
                    beam = [best]
                    if state.enemy0_hp < checkpoint_hp:
                        checkpoint_hp = state.enemy0_hp
                        recovery_start = best
                        if checkpoint is not None:
                            checkpoint(best[1], tape(best), {"enemy_hp": checkpoint_hp,
                                       "health": state.health, "safe_seat": True})
                        delay = 0
                        env.em.set_state(best[1])
                        prep_restores += 1
                        for step_idx in range(1, 2_000):
                            env.step(idle)
                            trial_frames += 1
                            probe = parse_env_state(env, mode="nav")
                            if probe.health < origin.health or mouth_open(probe):
                                delay = step_idx if probe.health >= origin.health else 0
                                break
                        wait = max(0, delay - 39)
                        if wait > 0:
                            env.em.set_state(best[1])
                            prep_restores += 1
                            for _ in range(wait):
                                env.step(idle)
                            best = (best[0], env.em.get_state(), best[2] + ((0, wait),), parse_env_state(env, mode="nav"))
                            beam = [best]
    finally:
        env.em.set_state(saved)

    start = session.frame
    if checkpoint is not None:
        checkpoint(best[1], tape(best), {"enemy_hp": best[3].enemy0_hp,
                   "health": best[3].health, "safe_seat": seated(best[3])})
    if winner is not None:
        for action in tape(winner):
            session.step(action, "spore_rom_rollout")
        if env.em.get_state() != winner[1]:
            raise RuntimeError("Spore winning buttons did not replay exactly")
    return {
        "outcome": ("spore_spawn_defeated" if winner and winner[3].enemy0_hp == 0
                    else "damage_window" if winner else "no_hit_free_path"),
        "start_frame": start, "end_frame": session.frame,
        "rollout_restores": trials + prep_restores + 1, "trial_frames": trial_frames,
        "committed_frames": session.frame - start,
        "health": session.state.health,
        "initial_enemy_hp": origin.enemy0_hp,
        "final_enemy_hp": session.state.enemy0_hp,
        "best_search_enemy_hp": best[3].enemy0_hp,
    }
