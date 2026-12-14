"""Full-knowledge Bomb Torizo strategy (RAM positions + hitbox catalog).

Mirrors the Spore Spawn pattern: a deterministic controller that reads enemy
X/Y/HP/spritemap and chooses face / range / jump / fire each frame. This is
the baseline policy; structured RL can later refine the same feature vector.

Vision BC from the legacy project is intentionally not used here — it only
wins on its training save distribution and fails natural Flyway entry.

Clean-track economy: defaults hold a slightly wider kite band so natural
10-missile capacity + drops clear the fight without ammo writes (see
``docs/CLEAN_TRACK.md``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import product
from typing import Any

from retro_harness.actions import snes_action
from super_metroid.combat.features import (
    bomb_torizo_catalog,
    features_from_state,
)
from super_metroid.combat.primitives import (
    ADDR_PROJ_ID,
    ADDR_PROJ_ILIST,
    ADDR_PROJ_X,
    ADDR_PROJ_Y,
    N_ENEMY_PROJECTILES,
    PICKUP_PROJ_ID,
)
from super_metroid.ram import (
    BOMBS_MASK,
    FACING_RIGHT,
    GameplayPhase,
    SuperMetroidState,
    parse_env_state,
    read_bank7e_wram,
)
from super_metroid.routes.controller_common import select_weapon
from super_metroid.routes.kpdr.room_ids import ROOM_BOMB_TORIZO, ROOM_FLYWAY
from super_metroid.routes.runtime import ControllerSession, hold

# Idle statue spritemap (no combat AI) observed on incomplete entry states.
STATUE_SPRITEMAP = 0x87D0
# Room-load / chozo spawn before the idle statue settles.
SPAWN_SPRITEMAP = 0x804F
# Crateria boss bits $7E:D828 — bit 0x04 = Bomb Torizo defeated.
ADDR_CRATERIA_BOSS_BITS = 0xD828
BOMB_TORIZO_BOSS_BIT = 0x04

# Bomb Torizo live RAM addresses (read-only; bank-$7E low WRAM).
_ADDR_SAMUS_PROJ_TYPE = 0x0C18  # 5 slots (stride 2); bit 0x0100 = missile
_N_SAMUS_PROJECTILES = 5
_SAMUS_MISSILE_MASK = 0x0100
_ADDR_ENEMY0_FLASH = 0x0F9C  # 15 on normal hit; 39 on <=300 HP Phase-2 crumble
_ADDR_ENEMY0_AI5 = 0x0FB2  # 0xC95E wakeup, 0xC752 walk, 0xC828 swipe/spit, 0xC82C jump
_AI_WAKEUP = 0xC95E
_AI_JUMP = 0xC82C
_ADDR_PROJ_DROP_KIND = 0x1AFF  # enemy-proj pickup kind: 2/4 energy, 8 missile
_EPROJ_ORB_ID = 0xAD5E
_DROP_SPENT_ILIST = 0xECA7
_DROP_KIND_MISSILE = 8
_DROP_KINDS_ENERGY = (2, 4)
# Left gray-door PLM slot 39 in room 0x9804 (0xBA50 waits for Bombs pickup).
_ADDR_BT_DOOR_PLM_IP = 0x1D27 + 78
_DOOR_WAIT_BOMBS_IP = 0xBA50
_MORPH_OR_CROUCH_POSES = frozenset(
    {0x1D, 0x26, 0x27, 0x28, 0x38, 0x41, 0x71, 0x72, 0x79, 0x7A}
)


@dataclass(frozen=True)
class BombTorizoStrategy:
    """Tunable range-kite + missile spray parameters.

    Defaults proven clean on ``natural_bomb_torizo_active`` (10 missiles, no
    resource writes): wider band + longer jump holds vs the original spray so
    contact damage stays under starting energy while drops refill ammo.
    """

    # Continuous clean entry often has only ~3/10 missiles; wider kite + longer
    # jump holds farm egg drops while staying under contact lethal.
    min_range: int = 100
    max_range: int = 160
    jump_range: int = 100
    jump_hold_frames: int = 28
    jump_period: int = 40
    fire_period: int = 2  # fire every N frames
    max_fight_frames: int = 12_000
    # After body HP 0, wait this many frames for the Crateria boss bit.
    boss_bit_grace_frames: int = 1_200


@dataclass(frozen=True)
class BombTorizoEvidence:
    start_frame: int
    activation_seen: bool
    defeat_frame: int | None
    end_frame: int
    peak_hp: int
    min_enemy_hp: int
    action_frames: int
    final_enemy_hp: int
    outcome: str
    boss_bit_frame: int | None = None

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
            "outcome": self.outcome,
        }


@dataclass(frozen=True)
class BombTorizoSearchEvidence:
    """Development lookahead; only the resulting buttons belong on a Clean tape."""

    fight: BombTorizoEvidence
    strategy: BombTorizoStrategy
    candidates: int
    rollout_restores: int
    search_frames: int


class BombTorizoSearchError(RuntimeError):
    def __init__(self, candidates: int, search_frames: int, rollout_restores: int) -> None:
        self.candidates = candidates
        self.search_frames = search_frames
        self.rollout_restores = rollout_restores
        super().__init__(
            f"Bomb Torizo search found no survivor in {candidates} candidates "
            f"({search_frames} frames, {rollout_restores} restores)"
        )


@dataclass(frozen=True)
class BombTorizoLeaveEvidence:
    fight: BombTorizoSearchEvidence
    recovery_frames: int
    exit_frames: int
    final_health: int
    final_missiles: int


def play_flyway_to_bomb_torizo_tas(session: ControllerSession) -> SuperMetroidState:
    """Flyway east (0x9879 -> 0x9804) via sanitized Sniq 3653M TAS-follow (~394f).

    Falls back to :func:`play_flyway_to_bomb_torizo_fast` if TAS-follow misses.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import (
        LEGAL_TRACK_CHORDS,
        Follow,
        Replay,
        TasRoom,
        play_tas_room,
    )

    state = session.state
    if state.room_id != ROOM_FLYWAY or state.missiles < 5:
        raise RuntimeError(f"Flyway TAS requires five Missiles in 0x9879: {state}")
    slice_path = TAS_SLICE_DIR / "prkd_v7/r026_9879_9804.json"
    if not slice_path.exists():
        return play_flyway_to_bomb_torizo_fast(session)
    ref = TasRoom.load_file(slice_path, ROOM_FLYWAY).sanitized()
    try:
        play_tas_room(
            session,
            ref,
            (
                Follow(goal=20, max_frames=50, width=120, per_cell=16, near=32.0, chords=LEGAL_TRACK_CHORDS, retries=((48.0, 180, 20),)),
                Replay(goal=len(ref.states) - 25, near=32.0),
                Follow(max_frames=80, width=140, per_cell=18, near=36.0, chords=LEGAL_TRACK_CHORDS),
            ),
            dest=ROOM_BOMB_TORIZO,
            label="flyway_to_bt_tas",
            gap_weight=2.0,
            door_limit=16,
        )
        return session.state
    except TimeoutError as exc:
        print(f"[flyway_to_bt_tas] fallback: {exc}", flush=True)
    return play_flyway_to_bomb_torizo_fast(session)


def play_flyway_to_bomb_torizo_fast(session: ControllerSession) -> SuperMetroidState:
    """Arm-pump east across Flyway (0x9879 -> 0x9804), air-select Missiles, and open the pink hatch."""
    state = session.state
    if state.room_id != ROOM_FLYWAY or state.missiles < 5:
        raise RuntimeError(f"Flyway fast requires five Missiles in 0x9879: {state}")

    jump_frame = None
    missiles_after_hatch = state.missiles - 5
    for tick in range(520):
        state = session.state
        if state.room_id == ROOM_BOMB_TORIZO and state.game_state == 8 and not state.door_transition:
            return state
        if state.room_id != ROOM_FLYWAY or state.game_state != 8 or state.missiles <= missiles_after_hatch:
            names: tuple[str, ...] = ("RIGHT", "B")
        else:
            names = ("RIGHT", "B")
            if tick % 2 == 1 and state.samus_x < 622:
                names += ("L",)
            if state.samus_x >= 622 and jump_frame is None:
                jump_frame = tick
            if jump_frame is not None and tick - jump_frame < 14:
                names += ("A",)
            if state.selected_item != 1 and state.samus_x >= 400:
                names += ("Y",) if state.selected_item > 1 else ("SELECT",)
            elif state.selected_item == 1 and state.samus_x >= 650 and tick % 2 == 0:
                names += ("X", "R") if state.samus_y > 148 else ("X",)
        hold(session, 1, *names, reason="flyway_east_fast")
    raise TimeoutError(f"Flyway fast hatch did not lead to Bomb Torizo: {session.state}")


def play_flyway_to_bomb_torizo(session: ControllerSession) -> None:
    """Spend one full Missile pack at the Flyway hatch from the upper ledge."""
    if session.state.room_id != ROOM_FLYWAY or session.state.missiles < 5:
        raise RuntimeError("Flyway requires five Missiles for the pink hatch")

    if session.state.selected_item:
        hold(session, 1, "Y", reason="flyway_select_beam")
    jump_frame = None
    missiles_after_hatch = None
    for tick in range(650):
        state = session.state
        if state.room_id == ROOM_BOMB_TORIZO and state.game_state == 8 and not state.door_transition:
            return
        if (
            state.room_id != ROOM_FLYWAY
            or state.game_state != 8
            or (missiles_after_hatch is not None and state.missiles <= missiles_after_hatch)
        ):
            names = ("RIGHT", "B")
        elif state.samus_x < 700:
            names = ("RIGHT", "B")
            if state.samus_x >= 642 and jump_frame is None:
                jump_frame = tick
            if jump_frame is not None and tick - jump_frame < 31:
                names += ("A",)
            if jump_frame is None and tick % 2 == 0:
                names += ("X", "R")
        else:
            if missiles_after_hatch is None:
                missiles_after_hatch = state.missiles - 5
            if not state.selected_item:
                names = ("SELECT",)
            elif state.samus_y == 139 and state.vertical_direction == 0 and tick % 2 == 0:
                names = ("X",)
            else:
                names = ()
        hold(session, 1, *names, reason="flyway_missile_hatch")
    raise TimeoutError(f"Flyway hatch did not lead to Bomb Torizo: {session.state}")


def _u16(ram: Any, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _active_samus_missiles(ram: Any) -> int:
    return sum(
        1 for k in range(_N_SAMUS_PROJECTILES)
        if _u16(ram, _ADDR_SAMUS_PROJ_TYPE + 2 * k) & _SAMUS_MISSILE_MASK
    )


def _read_torizo_orbs(ram: Any) -> list[tuple[int, int]]:
    return [
        (_u16(ram, ADDR_PROJ_X + 2 * k), _u16(ram, ADDR_PROJ_Y + 2 * k))
        for k in range(N_ENEMY_PROJECTILES)
        if _u16(ram, ADDR_PROJ_ID + 2 * k) == _EPROJ_ORB_ID
    ]


def _read_torizo_drops(ram: Any) -> list[tuple[int, int, int]]:
    """Return active ``0xF337`` drops as ``(kind, x, y)`` (8=missile, 2/4=energy)."""
    out: list[tuple[int, int, int]] = []
    for k in range(N_ENEMY_PROJECTILES):
        if (
            _u16(ram, ADDR_PROJ_ID + 2 * k) != PICKUP_PROJ_ID
            or _u16(ram, ADDR_PROJ_ILIST + 2 * k) == _DROP_SPENT_ILIST
        ):
            continue
        x, y = _u16(ram, ADDR_PROJ_X + 2 * k), _u16(ram, ADDR_PROJ_Y + 2 * k)
        if x or y:
            out.append((_u16(ram, _ADDR_PROJ_DROP_KIND + 2 * k), x, y))
    return out


def _missile_fire_ready(ram: Any, dx: int, samus_y: int, tick: int, last_mf: int) -> bool:
    """True when Torizo's flash timer will expire as our missile lands and none is in flight."""
    lead = max(0, (abs(dx) - 24) // 8)
    return (
        samus_y >= 152
        and _u16(ram, _ADDR_ENEMY0_FLASH) <= lead
        and _active_samus_missiles(ram) == 0
        and tick - last_mf >= 6
    )


def _orb_aim_button(odx: int, *, aim_up_only: bool) -> str:
    """Aim UP or UP-RIGHT at overhead orbs without ever turning away from Torizo."""
    return "R" if (not aim_up_only and odx > 15) else "UP"


def _chase_drop_buttons(state: SuperMetroidState, tx: int, ty: int) -> list[str]:
    """Steer toward ``(tx, ty)`` with height-exact jumps (release A while falling)."""
    names: list[str] = []
    if state.samus_x > tx + 4:
        names.append("LEFT")
    elif state.samus_x < tx - 4:
        names.append("RIGHT")
    if ty < state.samus_y - 10 and (
        state.vertical_direction == 0
        or (state.vertical_direction == 1 and state.samus_y > ty + 4)
    ):
        names.append("A")
    return names


def _pickup_action(
    state: SuperMetroidState, tick: int, jump_start: int | None
) -> tuple[tuple[str, ...], int | None]:
    """One-frame reactive TAS arm-pump action to break the orb and take Bombs."""
    names: list[str] = []
    if state.selected_item and tick % 2 == 0:
        names.append("Y")
    if state.samus_x < 178:
        names.extend(("RIGHT", "B"))
        if tick % 2 == 1 and state.samus_y >= 187:
            names.append("L")
    elif state.samus_x < 192:
        names.append("RIGHT")
    elif state.samus_x > 194:
        names.append("LEFT")
    if state.samus_x >= 95 and tick % 2 == 0:
        names.append("X")
    if state.samus_x >= 160 and state.samus_y >= 187 and jump_start is None:
        jump_start = tick
    if jump_start is not None:
        dt = tick - jump_start
        hold_len = 5 if state.samus_x < 180 else 14
        if dt < hold_len:
            names.append("A")
        elif state.samus_y >= 187 and dt >= hold_len + 2:
            jump_start = None
    return tuple(dict.fromkeys(names)), jump_start


def play_bomb_torizo_pickup(session: ControllerSession) -> None:
    """Arm-pump dash to the Chozo pedestal, break the orb in stride, take Bombs."""
    if session.state.room_id != ROOM_BOMB_TORIZO:
        raise RuntimeError("Bombs pickup requires Bomb Torizo's room")
    jump_start: int | None = None
    for tick in range(700):
        state = session.state
        if state.collected_items & BOMBS_MASK:
            return
        names, jump_start = _pickup_action(state, tick, jump_start)
        hold(session, 1, *names, reason="bomb_torizo_pickup")
    raise RuntimeError(f"Bombs pickup missed the statue: {session.state}")


def _wait_fanfare_and_wakeup(session: ControllerSession) -> None:
    """Dismiss fanfare, dodge swipe morphed at x=133 (E=99), and deal pre-orb damage."""
    env = session.env  # type: ignore[attr-defined]
    for _ in range(440):
        if _u16(env.get_ram(), _ADDR_BT_DOOR_PLM_IP) != _DOOR_WAIT_BOMBS_IP:
            break
        hold(session, 1, "LEFT", reason="bomb_torizo_fanfare")
    if _u16(env.get_ram(), _ADDR_ENEMY0_AI5) != _AI_WAKEUP:
        return

    wake_tick: int | None = None
    jumped = False
    last_mf, sel_cd = -99, 0
    for tick in range(960):
        st = session.state
        ram = env.get_ram()
        if st.enemy0_hp == 0 or bomb_torizo_boss_bit_set(env):
            return
        ai5 = _u16(ram, _ADDR_ENEMY0_AI5)
        if wake_tick is None and ai5 != _AI_WAKEUP:
            wake_tick = tick
        if ai5 == _AI_JUMP:
            jumped = True
        if wake_tick is not None and (tick - wake_tick >= 175 or _read_torizo_orbs(ram)):
            return

        names: list[str] = []
        if wake_tick is None or (tick - wake_tick) < 52:
            if st.samus_x > 134:
                names = ["LEFT"]
            elif st.samus_x < 132:
                names = ["RIGHT"]
            elif st.samus_y < 198 and tick % 6 == 0:
                names = ["DOWN"]
        elif not jumped and (tick - wake_tick) < 72:
            names = ["RIGHT"]
        elif st.samus_y > 188 or st.pose in _MORPH_OR_CROUCH_POSES:
            if tick % 2 == 0:
                names = ["UP"]
        else:
            dx = st.enemy0_x - st.samus_x
            move = _stand_or_face(st, 157, dx, slack=7)
            if move is not None:
                names = move
            elif st.missiles > 0:
                if st.selected_item != 1:
                    if sel_cd == 0:
                        names, sel_cd = ["SELECT"], 2
                else:
                    names = ["R", "X"] if _missile_fire_ready(ram, dx, st.samus_y, tick, last_mf) else ["R"]
                    if "X" in names:
                        last_mf = tick
            elif st.selected_item != 0:
                if sel_cd == 0:
                    names, sel_cd = ["Y"], 2
            else:
                names = ["R", "X"] if tick % 2 == 0 else ["R"]
        if sel_cd > 0:
            sel_cd -= 1
        hold(session, 1, *names, reason="bomb_torizo_wakeup")


def _stand_or_face(state: SuperMetroidState, stand_x: int, dx: int, slack: int = 4) -> list[str] | None:
    """Return movement/facing buttons if Samus is outside ``stand_x ± slack`` or facing away."""
    if state.samus_x > stand_x + slack:
        return ["LEFT"]
    if state.samus_x < stand_x - slack:
        return ["RIGHT"]
    if (state.facing == FACING_RIGHT) != (dx >= 0):
        return ["RIGHT" if dx >= 0 else "LEFT"]
    return None


def _fast_ram(env: Any) -> Any:
    ram = getattr(env, "wram", None)
    return env.get_ram() if ram is None else ram


def _step_fast(env: Any, names: tuple[str, ...], cache: dict[tuple[str, ...], Any]) -> None:
    act = cache.get(names)
    if act is None:
        act = snes_action(*names)
        cache[names] = act
    env.em.set_button_mask(act, 0)
    env.em.step()
    if getattr(env, "wram", None) is None:
        env.data.update_ram()


def _orb_harvest_rollout(
    env: Any,
    *,
    stand_x: int,
    fire_mod: int,
    fire_phase: int,
    aim_up_only: bool,
    jmp_t: int | None = None,
    jmp_h: int = 16,
    pre_shoot: bool = True,
    duration: int = 84,
    cache: dict[tuple[str, ...], Any] | None = None,
) -> tuple[tuple[int, int, int, int], tuple[tuple[int, int], ...], list[tuple[str, ...]]]:
    """Run one short orb-shooting (or mid-air orb-catch) rollout to align $05E5 drops."""
    if cache is None:
        cache = {}
    actions: list[tuple[str, ...]] = []
    sel_cd, last_mf = 0, -99
    for t in range(duration):
        ram = _fast_ram(env)
        e0hp = _u16(ram, 0x0F8C)
        hp_s = _u16(ram, 0x09C2)
        if e0hp == 0 or hp_s <= 0:
            break
        sx = _u16(ram, 0x0AF6)
        sy = _u16(ram, 0x0AFA)
        fac = int(ram[0x0A1E]) & 0xFF
        m = _u16(ram, 0x09C6)
        sel = _u16(ram, 0x09D2)
        e0x = _u16(ram, 0x0F7A)
        orbs = [(ox, oy) for ox, oy in _read_torizo_orbs(ram) if 110 <= ox <= 210 and oy < 150]
        dx = e0x - sx
        names: list[str] = []
        if jmp_t is not None and jmp_t <= t < jmp_t + jmp_h:
            names = ["A", "UP"]
            if t % fire_mod == fire_phase:
                names.append("X")
        elif sx > stand_x + (2 if jmp_t is not None else 4):
            names = ["LEFT", "B"] if jmp_t is not None else ["LEFT"]
        elif sx < stand_x - (2 if jmp_t is not None else 4):
            names = ["RIGHT", "B"] if jmp_t is not None else ["RIGHT"]
        elif (fac == FACING_RIGHT) != (dx >= 0):
            names = ["RIGHT" if dx >= 0 else "LEFT"]
        elif orbs:
            if sel != 0:
                if sel_cd == 0:
                    names, sel_cd = ["Y"], 2
            else:
                ox, _ = min(orbs, key=lambda o: abs(o[0] - sx))
                names = [_orb_aim_button(ox - sx, aim_up_only=aim_up_only)]
                if t % fire_mod == fire_phase:
                    names.append("X")
        elif m > 0 and jmp_t is None:
            if sel != 1:
                if sel_cd == 0:
                    names, sel_cd = ["SELECT"], 2
            else:
                names = ["R"]
                if _missile_fire_ready(ram, dx, sy, t, last_mf):
                    names.append("X")
                    last_mf = t
        elif sel != 0:
            if sel_cd == 0:
                names, sel_cd = ["Y"], 2
        elif pre_shoot:
            names = ["R", "X"] if t % 2 == 0 else ["R"]
        else:
            names = ["R"]
        if sel_cd > 0:
            sel_cd -= 1
        step_names = tuple(dict.fromkeys(names))
        actions.append(step_names)
        _step_fast(env, step_names, cache)
    ram = _fast_ram(env)
    sx = _u16(ram, 0x0AF6)
    m = _u16(ram, 0x09C6)
    e0hp = _u16(ram, 0x0F8C)
    m_drops = tuple(
        sorted(
            (x, y)
            for k, x, y in _read_torizo_drops(ram)
            if k == _DROP_KIND_MISSILE and 95 <= x <= 215 and 75 <= y <= 190
        )
    )
    score = (
        2 * len(m_drops) + m,
        m,
        -e0hp,
        -sum(abs(x - sx) for x, _ in m_drops),
    )
    return score, m_drops, actions


def _reactive_kill_rollout(
    env: Any,
    *,
    stand_x: int,
    grab_cap: int,
    max_frames: int,
    lead_bonus: int = 0,
    p2_hold_init: int = 0,
    track_close: bool = False,
    cache: dict[tuple[str, ...], Any] | None = None,
) -> tuple[int, int, int, list[tuple[str, ...]]]:
    """Reactive Missile + orb-farm + Phase-2 crumble controller until HP == 0."""
    if cache is None:
        cache = {}
    actions: list[tuple[str, ...]] = []
    last_mf, sel_cd, in_p2, p2_hold = -99, 0, False, 0
    for t in range(max_frames):
        ram = _fast_ram(env)
        hp_s = _u16(ram, 0x09C2)
        e0hp = _u16(ram, 0x0F8C)
        if hp_s <= 0:
            return 9999, 800, 0, actions
        if e0hp == 0:
            return t, 0, hp_s, actions
        sx = _u16(ram, 0x0AF6)
        sy = _u16(ram, 0x0AFA)
        vdir = int(ram[0x0B36]) & 0xFF
        fac = int(ram[0x0A1E]) & 0xFF
        m = _u16(ram, 0x09C6)
        max_m = _u16(ram, 0x09C8)
        sel = _u16(ram, 0x09D2)
        e0x = _u16(ram, 0x0F7A)
        drops = _read_torizo_drops(ram)
        m_drops = [(x, y) for k, x, y in drops if k == _DROP_KIND_MISSILE]
        e_drops = [(x, y) for k, x, y in drops if k in _DROP_KINDS_ENERGY]
        orbs = [(ox, oy) for ox, oy in _read_torizo_orbs(ram) if 90 <= ox <= 215 and oy < 150]
        flash = _u16(ram, _ADDR_ENEMY0_FLASH)
        if flash >= 20:
            in_p2 = True
        elif in_p2 and flash == 0:
            in_p2, p2_hold = False, p2_hold_init
        elif p2_hold > 0:
            p2_hold -= 1
        p2_inv = in_p2 or p2_hold > 0
        dx = e0x - sx
        names: list[str] = []

        need_m = m < max_m and e0hp > max(40, 100 * m)
        want_grab = need_m and bool(m_drops) and (
            m == 0 or p2_inv or (m <= grab_cap and len(m_drops) >= 2)
        )
        want_heal = hp_s < 45 and bool(e_drops)

        if m > 0 and not want_grab and not want_heal and not p2_inv:
            if sel != 1:
                if sel_cd == 0:
                    names, sel_cd = ["SELECT"], 2
            else:
                tx_s = min(stand_x, e0x - 36) if track_close else stand_x
                slack = 6 if track_close else 8
                if sx > tx_s + slack:
                    names = ["LEFT", "B"] if track_close else ["LEFT"]
                elif sx < tx_s - slack:
                    names = ["RIGHT", "B"] if track_close else ["RIGHT"]
                elif (fac == FACING_RIGHT) != (dx >= 0):
                    names = ["RIGHT" if dx >= 0 else "LEFT"]
                else:
                    if sy >= 175:
                        names.append("R")
                    lead = (
                        max(0, (abs(dx) - 20) // 7 + lead_bonus)
                        if lead_bonus
                        else max(0, (abs(dx) - 24) // 8)
                    )
                    if (
                        sy >= 152
                        and flash <= lead
                        and _active_samus_missiles(ram) == 0
                        and t - last_mf >= 6
                    ):
                        names.append("X")
                        last_mf = t
        elif want_grab or want_heal:
            pool = m_drops if want_grab else e_drops
            tx, ty = min(pool, key=lambda d: abs(d[0] - sx) + abs(d[1] - sy))
            if sx > tx + 4:
                names.append("LEFT")
            elif sx < tx - 4:
                names.append("RIGHT")
            if ty < sy - 10 and (vdir == 0 or (vdir == 1 and sy > ty + 4)):
                names.append("A")
        elif p2_inv and m > 0 and sel != 1:
            if sel_cd == 0:
                names, sel_cd = ["SELECT"], 2
        elif sel != 0 and not p2_inv:
            if sel_cd == 0:
                names, sel_cd = ["Y"], 2
        else:
            if sx > stand_x + 4:
                names = ["LEFT"]
            elif sx < stand_x - 4:
                names = ["RIGHT"]
            elif (fac == FACING_RIGHT) != (dx >= 0):
                names = ["RIGHT" if dx >= 0 else "LEFT"]
            elif orbs and m == 0:
                ox, _ = min(orbs, key=lambda o: abs(o[0] - sx))
                names = [_orb_aim_button(ox - sx, aim_up_only=False)]
                if t % 2 == 0:
                    names.append("X")
            else:
                if sy >= 175:
                    names.append("R")
                if t % 2 == 0:
                    names.append("X")
        if sel_cd > 0:
            sel_cd -= 1
        step_names = tuple(dict.fromkeys(names))
        actions.append(step_names)
        _step_fast(env, step_names, cache)
    ram = _fast_ram(env)
    return 9999, _u16(ram, 0x0F8C), _u16(ram, 0x09C2), actions


def _search_rng_adaptive_kill(session: ControllerSession) -> None:
    """Two-stage live lookahead from the pre-orb snapshot, then replay winning buttons."""
    env = session.env  # type: ignore[attr-defined]
    if session.state.enemy0_hp == 0 or bomb_torizo_boss_bit_set(env):
        return
    saved = env.em.get_state()
    best_actions: list[tuple[str, ...]] | None = None
    cache: dict[tuple[str, ...], Any] = {}
    try:
        # Stage 3a: mid-air orb-catch seeds first (fast ~206f kill across live $05E5 RNG).
        jump_seeds: list[tuple[tuple[int, int, int, int], int, list[tuple[str, ...]]]] = []
        seen_clouds: set[tuple[tuple[tuple[int, int], ...], int, int, int, bool]] = set()
        for stand_x in (168, 170, 174):
            for jmp_t in (10, 12, 16):
                for fire_phase in (0, 1):
                    for pre_shoot in (True, False):
                        env.em.set_state(saved)
                        if getattr(env, "wram", None) is None:
                            env.data.update_ram()
                        score, m_drops, acts = _orb_harvest_rollout(
                            env, stand_x=stand_x, fire_mod=2, fire_phase=fire_phase,
                            aim_up_only=True, jmp_t=jmp_t, jmp_h=16, pre_shoot=pre_shoot,
                            duration=64, cache=cache,
                        )
                        ck = (m_drops, score[1], score[2], stand_x, True)
                        if ck not in seen_clouds and score[0] >= 4:
                            seen_clouds.add(ck)
                            jump_seeds.append((score, stand_x, acts))
        jump_seeds.sort(key=lambda item: item[0], reverse=True)

        best_tot, best_key = 380, None
        # Evaluate top mid-air orb-catch seeds first (cuts best_tot down to ~206f immediately!).
        for _, stand_x, acts3a in jump_seeds[:8]:
            for cut in (24, 28, 34, 44):
                cut_eff = min(cut, len(acts3a))
                for lead_bonus in (2, 1, 3, 4, 0):
                    budget = min(320, best_tot - cut_eff)
                    if budget <= 10:
                        continue
                    env.em.set_state(saved)
                    if getattr(env, "wram", None) is None:
                        env.data.update_ram()
                    for step_names in acts3a[:cut_eff]:
                        _step_fast(env, step_names, cache)
                    tk, rem_hp, hp_s, acts3b = _reactive_kill_rollout(
                        env, stand_x=stand_x, grab_cap=0, max_frames=budget,
                        lead_bonus=lead_bonus, p2_hold_init=0, track_close=True, cache=cache,
                    )
                    tot = cut_eff + tk if tk < 9999 else 9999
                    best_tot = min(best_tot, tot)
                    key = (tot, rem_hp, -hp_s)
                    if best_key is None or key < best_key:
                        best_key, best_actions = key, acts3a[:cut_eff] + acts3b

        # Standing fallback seeds (only run if mid-air catch didn't find a fast <=235f kill).
        if best_tot > 235:
            stand_seeds: list[tuple[tuple[int, int, int, int], int, list[tuple[str, ...]]]] = []
            for stand_x in (148, 154, 160):
                for fire_mod, fire_phase in ((2, 0), (2, 1), (3, 0), (3, 1), (3, 2)):
                    for aim_up_only in (False, True):
                        env.em.set_state(saved)
                        if getattr(env, "wram", None) is None:
                            env.data.update_ram()
                        score, m_drops, acts = _orb_harvest_rollout(
                            env, stand_x=stand_x, fire_mod=fire_mod,
                            fire_phase=fire_phase, aim_up_only=aim_up_only, cache=cache,
                        )
                        ck = (m_drops, score[1], score[2], stand_x, False)
                        if ck not in seen_clouds:
                            seen_clouds.add(ck)
                            stand_seeds.append((score, stand_x, acts))
            stand_seeds.sort(key=lambda item: item[0], reverse=True)
            for _, stand_x, acts3a in stand_seeds[:4]:
                for cut in (36, 52, 68, 84):
                    cut_eff = min(cut, len(acts3a))
                    for grab_cap in (0, 2):
                        budget = min(380, best_tot - cut_eff)
                        if budget <= 10:
                            continue
                        env.em.set_state(saved)
                        if getattr(env, "wram", None) is None:
                            env.data.update_ram()
                        for step_names in acts3a[:cut_eff]:
                            _step_fast(env, step_names, cache)
                        tk, rem_hp, hp_s, acts3b = _reactive_kill_rollout(
                            env, stand_x=stand_x, grab_cap=grab_cap, max_frames=budget,
                            lead_bonus=0, p2_hold_init=8, track_close=False, cache=cache,
                        )
                        tot = cut_eff + tk if tk < 9999 else 9999
                        best_tot = min(best_tot, tot)
                        key = (tot, rem_hp, -hp_s)
                        if best_key is None or key < best_key:
                            best_key, best_actions = key, acts3a[:cut_eff] + acts3b
    finally:
        env.em.set_state(saved)
        env.data.update_ram()

    for step_names in best_actions or ():
        hold(session, 1, *step_names, reason="bomb_torizo_rng_kill")
    if session.state.enemy0_hp > 0 and not bomb_torizo_boss_bit_set(env):
        cont_saved = env.em.get_state()
        try:
            _, _, _, extra = _reactive_kill_rollout(
                env, stand_x=154, grab_cap=1, max_frames=2_400, p2_hold_init=8, cache=cache,
            )
        finally:
            env.em.set_state(cont_saved)
            env.data.update_ram()
        for step_names in extra:
            hold(session, 1, *step_names, reason="bomb_torizo_reactive_finish")
            if session.state.enemy0_hp == 0 or bomb_torizo_boss_bit_set(env):
                break
    if session.state.health <= 0:
        raise RuntimeError("Bomb Torizo depleted Samus's energy")
    if session.state.enemy0_hp > 0 and not bomb_torizo_boss_bit_set(env):
        raise RuntimeError(f"Bomb Torizo fight timed out: {session.state}")


def _rollout_fast_exit(
    env: Any,
    snap: bytes,
    *,
    wait_x: int,
    pre_jmp: int,
    need_m: int,
    max_frames: int = 165,
    cache: dict[tuple[str, ...], Any] | None = None,
) -> tuple[int, int, int, list[tuple[str, ...]]] | None:
    """From ~35f before boss=1, test positioning at wait_x + pre-jump sprint-exit."""
    if cache is None:
        cache = {}
    env.em.set_state(snap)
    if getattr(env, "wram", None) is None:
        env.data.update_ram()
    actions: list[tuple[str, ...]] = []
    boss_f: int | None = None
    cap_hit = False
    for dt in range(max_frames):
        ram = _fast_ram(env)
        gs = _u16(ram, 0x0998)
        m = _u16(ram, 0x09C6)
        hp_s = _u16(ram, 0x09C2)
        if gs != 8:
            return (dt, m, hp_s, actions) if m >= need_m else None
        sx = _u16(ram, 0x0AF6)
        sy = _u16(ram, 0x0AFA)
        vdir = int(ram[0x0B36]) & 0xFF
        fac = int(ram[0x0A1E]) & 0xFF
        sel = _u16(ram, 0x09D2)
        plm = _u16(ram, _ADDR_BT_DOOR_PLM_IP)
        if boss_f is None and bomb_torizo_boss_bit_set(env):
            boss_f = dt
        if boss_f is not None and plm >= 0xBAC0:
            cap_hit = True
        names: list[str] = []
        if sel != 0:
            names = ["Y"]
        elif boss_f is None:
            if pre_jmp and dt >= 35 - pre_jmp:
                names = ["LEFT"]
                if vdir == 0 or (vdir == 1 and sy > 134):
                    names.append("A")
            elif sx > wait_x + 3:
                names = ["LEFT", "B"]
            elif sx < wait_x - 3:
                names = ["RIGHT", "B"]
            elif fac == FACING_RIGHT:
                names = ["LEFT"]
        else:
            if not cap_hit and sy >= 165 and sx >= 62:
                names = ["LEFT", "B", "R", "X"] if dt % 2 == 0 else ["LEFT", "B", "R"]
            else:
                names = ["LEFT", "B"] if sx > 38 else ["LEFT"]
                if sx <= 104 and (vdir == 0 or (vdir == 1 and sy > 134)):
                    names.append("A")
                if not cap_hit and dt % 2 == 0:
                    names.append("X")
        k = tuple(dict.fromkeys(names))
        actions.append(k)
        _step_fast(env, k, cache)
    return None


def _harvest_death_drops_and_exit(
    session: ControllerSession, *, min_exit_missiles: int | None = None
) -> SuperMetroidState:
    """Sweep leftover drops during death explosion, live-search fast boss=1 exit, and settle in Flyway."""
    env = session.env  # type: ignore[attr-defined]
    need_m = (
        min(5, session.state.max_missiles)
        if min_exit_missiles is None
        else min(min_exit_missiles, session.state.max_missiles)
    )
    # Phase A: sweep leftover drops during the first 340f of Torizo's 375f death explosion
    # and pre-position near x=88 facing left with Beam selected.
    for tick in range(340):
        st = session.state
        if st.room_id == ROOM_FLYWAY and st.game_state == 8 and not st.door_transition:
            return st
        if bomb_torizo_boss_bit_set(env):
            break
        ram = env.get_ram()
        drops = _read_torizo_drops(ram)
        m_drops = [(x, y) for k, x, y in drops if k == _DROP_KIND_MISSILE]
        names: list[str] = []
        if st.missiles < need_m and m_drops:
            tx, ty = min(m_drops, key=lambda d: abs(d[0] - st.samus_x) + abs(d[1] - st.samus_y))
            names = _chase_drop_buttons(st, tx, ty)
        elif st.selected_item != 0:
            names = ["Y"]
        else:
            target_pre = 58 if st.missiles >= need_m else 92
            if st.samus_x > target_pre + 4:
                names = ["LEFT", "B"]
            elif st.samus_x < target_pre - 4:
                names = ["RIGHT", "B"]
            elif st.facing == FACING_RIGHT:
                names = ["LEFT"]
        hold(session, 1, *names, reason="bomb_torizo_death_prepos")

    # Phase B: short bounded live lookahead (~0.3s) over (wait_x, pre_jmp) to grab exit missiles
    # in stride at boss=1 and shoot the raised west door on the first unlock frame!
    if not bomb_torizo_boss_bit_set(env):
        snap = env.em.get_state()
        cache: dict[tuple[str, ...], Any] = {}
        best_exit: tuple[int, int, list[tuple[str, ...]]] | None = None
        try:
            cands = (
                (58, 14), (68, 14), (74, 14), (80, 12), (84, 14), (92, 12),
                (96, 14), (104, 0), (108, 0), (108, 14), (116, 0), (120, 14),
                (124, 0), (128, 0), (132, 0), (136, 0), (124, 14), (132, 14),
            )
            for wait_x, pre_jmp in cands:
                budget = best_exit[0] if best_exit is not None else 155
                got = _rollout_fast_exit(
                    env, snap, wait_x=wait_x, pre_jmp=pre_jmp,
                    need_m=need_m, max_frames=budget, cache=cache,
                )
                if got is not None:
                    dt, _m, hp_s, acts = got
                    if best_exit is None or (dt, -hp_s) < (best_exit[0], -best_exit[1]):
                        best_exit = (dt, hp_s, acts)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_exit is not None:
            for step_names in best_exit[2]:
                hold(session, 1, *step_names, reason="bomb_torizo_fast_flyway_exit")
            for _ in range(280):
                st = session.state
                if st.room_id == ROOM_FLYWAY and st.game_state == 8 and not st.door_transition:
                    return st
                hold(session, 1, "LEFT", "B", reason="bomb_torizo_flyway_settle")
            raise RuntimeError(f"Bomb Torizo missed settled Flyway: {session.state}")

    # Phase C: reactive fallback if none of the sprint-exits collected need_m in stride.
    unlock_tick: int | None = None
    cap_hit = False
    for tick in range(560):
        st = session.state
        if st.room_id == ROOM_FLYWAY and st.game_state == 8 and not st.door_transition:
            return st
        ram = env.get_ram()
        plm = _u16(ram, _ADDR_BT_DOOR_PLM_IP)
        if unlock_tick is None and bomb_torizo_boss_bit_set(env):
            unlock_tick = tick
        if unlock_tick is not None and plm >= 0xBAC0:
            cap_hit = True
        drops = _read_torizo_drops(ram)
        m_drops = [(x, y) for k, x, y in drops if k == _DROP_KIND_MISSILE]
        e_drops = [(x, y) for k, x, y in drops if k in _DROP_KINDS_ENERGY]
        names = []
        if unlock_tick is None:
            names = ["Y"] if st.selected_item != 0 else []
        elif st.missiles < need_m and m_drops and (tick - unlock_tick) < 120:
            tx, ty = min(
                m_drops,
                key=lambda d: (
                    abs(d[0] - st.samus_x)
                    + (0 if d[1] >= 122 else (122 - d[1]) * 2)
                    + (0 if d[0] <= st.samus_x + 12 else 24)
                ),
            )
            names = _chase_drop_buttons(st, tx, ty)
            if "LEFT" in names or "RIGHT" in names:
                names.append("B")
        elif st.health < 55 and e_drops and (tick - unlock_tick) < 60:
            tx, ty = min(e_drops, key=lambda d: abs(d[0] - st.samus_x) + abs(d[1] - st.samus_y))
            names = _chase_drop_buttons(st, tx, ty)
        elif st.selected_item != 0:
            names = ["Y"]
        elif not cap_hit and st.samus_y >= 165 and st.samus_x >= 62:
            names = ["LEFT", "B", "R", "X"] if tick % 2 == 0 else ["LEFT", "B", "R"]
        else:
            names = ["LEFT", "B"] if st.samus_x > 38 else ["LEFT"]
            if st.samus_x <= 104 and (
                st.vertical_direction == 0
                or (st.vertical_direction == 1 and st.samus_y > 134)
            ):
                names.append("A")
            if not cap_hit and tick % 2 == 0:
                names.append("X")
        hold(session, 1, *names, reason="bomb_torizo_fast_flyway_exit")
    raise RuntimeError(f"Bomb Torizo missed settled Flyway: {session.state}")


def play_bomb_torizo_room(
    session: ControllerSession,
    *,
    min_exit_missiles: int | None = None,
) -> SuperMetroidState:
    """Route-agnostic reactive Bomb Torizo room (0x9804 -> 0x9879).

    Handles both fresh Flyway entry (collects Bombs with TAS arm-pumping) and
    post-Bombs entry, dodges the wakeup swipe at E=99 for full-health missile
    drop weighting, adapts orb-kill timing to live ``$05E5`` RNG via bounded
    lookahead, sweeps exit missiles during unlock, and TAS-exits to Flyway.
    """
    if session.state.room_id != ROOM_BOMB_TORIZO:
        raise RuntimeError(
            f"Bomb Torizo room expected 0x{ROOM_BOMB_TORIZO:04X}, got 0x{session.state.room_id:04X}"
        )
    if not (session.state.collected_items & BOMBS_MASK):
        play_bomb_torizo_pickup(session)
    _wait_fanfare_and_wakeup(session)
    _search_rng_adaptive_kill(session)
    return _harvest_death_drops_and_exit(session, min_exit_missiles=min_exit_missiles)


def play_bomb_torizo_fast_leave(
    session: ControllerSession, *, statue_side_x: int = 165,
) -> None:
    """Fight Bomb Torizo with RNG-adaptive 1-cycle Missile strategy and exit to Flyway."""
    del statue_side_x
    state = session.state
    if state.room_id != ROOM_BOMB_TORIZO or not state.collected_items & BOMBS_MASK:
        raise RuntimeError("Bomb Torizo fight requires the natural Bombs pickup")
    play_bomb_torizo_room(session)


def play_bomb_torizo_one_pack_leave(session: ControllerSession) -> None:
    """One-pack Bomb Torizo fight and fast Flyway exit with full exit missiles."""
    play_bomb_torizo_fast_leave(session, statue_side_x=158)


def play_clean_bomb_torizo_leave(
    session: ControllerSession,
) -> BombTorizoLeaveEvidence:
    """Search the live low-ammo fight, collect natural drops, leave for Flyway.

    The short fan tries the two survivors measured on the power-on human
    chain. If that entry has drifted enough that neither survives, expand to
    the full fan from the same entry. No resource or selected-weapon writes
    occur: every interaction, including selection, uses controller buttons.
    """
    proven = tuple(
        BombTorizoStrategy(jump_hold_frames=12, jump_period=period)
        for period in (48, 32)
    )
    try:
        fight = search_bomb_torizo_fight(session, strategies=proven)
    except BombTorizoSearchError as failed:
        expanded = search_bomb_torizo_fight(session)
        fight = replace(
            expanded,
            candidates=expanded.candidates + failed.candidates,
            search_frames=expanded.search_frames + failed.search_frames,
            rollout_restores=expanded.rollout_restores + failed.rollout_restores,
        )

    # Dead Torizo and destroyed eggs release ordinary game pickups. Sweep
    # under their fall before leaving; the measured entry heals 28 -> 99.
    recovery_start = session.frame
    for index in range(900):
        state = session.state
        names = ["LEFT"]
        if index % 2 == 0:
            names.append("X")
        if state.samus_x < 120 and state.samus_y > 150 and index % 50 < 18:
            names.append("A")
        hold(session, 1, *names, reason="clean_bomb_torizo_natural_drops")
    recovery_frames = session.frame - recovery_start

    # Hold the jump through its ascent. Releasing A as soon as y<150 makes
    # the hop too short to shoot and enter this raised left doorway.
    exit_start = session.frame
    for index in range(600):
        state = session.state
        if state.room_id == ROOM_FLYWAY and state.game_state == 8 and not state.door_transition:
            return BombTorizoLeaveEvidence(
                fight=fight,
                recovery_frames=recovery_frames,
                exit_frames=session.frame - exit_start,
                final_health=state.health,
                final_missiles=state.missiles,
            )
        names = ["LEFT"]
        if index < 28:
            names.append("A")
        if index % 2 == 0:
            names.append("X")
        hold(session, 1, *names, reason="clean_bomb_torizo_flyway_exit")
    raise RuntimeError(f"Clean Bomb Torizo missed settled Flyway: {session.state}")


def search_bomb_torizo_fight(
    session: ControllerSession,
    *,
    strategies: tuple[BombTorizoStrategy, ...] | None = None,
) -> BombTorizoSearchEvidence:
    """Try a strategy fan from the live frame, then play the winning buttons.

    Every branch uses the same real entry, natural energy/ammo, and the ROM.
    Branches never run through the caller's assist or recording callbacks.
    Prefer surviving energy, then ammo, then time; failed branches cannot
    modify the caller's state. A loadless replay of the recorded buttons is
    the proof, rather than this development search.

    The fan includes the 2026-11-16 winner from the human power-on chain's
    94-energy, three-missile entry: range 100, jump hold 12, period 48.
    """
    env = getattr(session, "env", None)
    if env is None:
        raise TypeError("Bomb Torizo search needs a live emulator session")
    if strategies is None:
        strategies = tuple(
            BombTorizoStrategy(
                min_range=minimum,
                jump_range=jump_range,
                jump_hold_frames=hold_frames,
                jump_period=period,
                max_fight_frames=7000,
            )
            for minimum, jump_range, hold_frames, period in product(
                (60, 100, 140), (100, 160), (12, 28), (32, 48)
            )
        )
    saved = env.em.get_state()
    search_frames = 0
    restores = 0
    best: tuple[tuple[int, int, int], BombTorizoStrategy] | None = None

    class Branch:
        def __init__(self) -> None:
            self.env = env
            self.frame = 0
            self.state = parse_env_state(env, mode="nav")

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            env.step(action)
            self.frame += 1
            self.state = parse_env_state(env, mode="nav")
            return self.state

    try:
        for strategy in strategies:
            env.em.set_state(saved)
            restores += 1
            branch = Branch()
            evidence = play_bomb_torizo_fight(branch, strategy=strategy)
            search_frames += branch.frame
            if evidence.outcome != "bomb_torizo_defeated":
                continue
            score = (branch.state.health, branch.state.missiles, -branch.frame)
            if best is None or score > best[0]:
                best = score, strategy
    finally:
        env.em.set_state(saved)
        restores += 1
    if best is None:
        raise BombTorizoSearchError(len(strategies), search_frames, restores)

    # The winning policy is deterministic from the restored entry. Play it
    # through the owner to preserve the caller's frame/transition telemetry.
    evidence = play_bomb_torizo_fight(session, strategy=best[1])
    return BombTorizoSearchEvidence(
        fight=evidence,
        strategy=best[1],
        candidates=len(strategies),
        rollout_restores=restores,
        search_frames=search_frames,
    )


def crateria_boss_bits(env: Any) -> int:
    """Read Crateria boss flags ($7E:D828) via bank-$7E WRAM."""
    return int(read_bank7e_wram(env)[ADDR_CRATERIA_BOSS_BITS])


def bomb_torizo_boss_bit_set(env: Any) -> bool:
    """True when Crateria boss bit 0x04 is set (Bomb Torizo)."""
    return bool(crateria_boss_bits(env) & BOMB_TORIZO_BOSS_BIT)


def fight_bomb_torizo_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: BombTorizoStrategy = BombTorizoStrategy(),
) -> tuple[str, ...]:
    """One-frame button names from full-knowledge features (no pixels).

    Defeat is keyed on ``enemy0_hp == 0`` only. Low-WRAM ``boss_bits`` from
    ``env.get_ram()`` are open-bus garbage and must not idle the controller.
    """
    catalog = bomb_torizo_catalog()
    feat = features_from_state(state, catalog)
    if state.enemy0_hp == 0:
        return ()
    if not feat.enemy_active and state.enemy0_spritemap in (
        STATUE_SPRITEMAP,
        SPAWN_SPRITEMAP,
    ):
        # Pre-combat chozo/statue: walk right to touch (live entries).
        return ("RIGHT",)

    dx = feat.dx
    face = "RIGHT" if dx >= 0 else "LEFT"
    abs_dx = abs(dx)
    if abs_dx < strategy.min_range:
        move = "LEFT" if dx >= 0 else "RIGHT"
    elif abs_dx > strategy.max_range:
        move = face
    else:
        move = face

    names: list[str] = [move]
    if abs_dx < strategy.jump_range and (
        frame_index % strategy.jump_period < strategy.jump_hold_frames
    ):
        names.append("A")
    # Only pulse fire when missiles remain (or beam as fallback when empty —
    # still faces the boss). fire_period gates the spray rate.
    if frame_index % strategy.fire_period == 0:
        names.append("X")
    # Deduplicate while preserving order.
    return tuple(dict.fromkeys(names))


def play_bomb_torizo_fight(
    session: ControllerSession,
    *,
    strategy: BombTorizoStrategy = BombTorizoStrategy(),
    require_active: bool = True,
    require_boss_bit: bool = True,
) -> BombTorizoEvidence:
    """Fight Bomb Torizo until HP 0 (and optionally Crateria boss bit).

    Expects the session already in room ``0x9804`` with combat-active Torizo
    (or a live entry that activates when approached). Incomplete save-states
    that freeze on spritemap ``0x87D0`` will fail activation and return a
    non-success outcome.

    When ``require_boss_bit`` is True and the session exposes ``env``, wait
    after body HP 0 for $7E:D828 bit 0x04 (door unlock precondition).
    """
    catalog = bomb_torizo_catalog()
    start = session.frame
    if session.state.room_id != ROOM_BOMB_TORIZO:
        raise RuntimeError(
            f"Bomb Torizo fight expected room 0x{ROOM_BOMB_TORIZO:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    if session.state.selected_item != 1 and session.state.missiles > 0:
        select_weapon(session, 1)

    peak_hp = session.state.enemy0_hp
    min_hp = session.state.enemy0_hp
    activation_seen = session.state.enemy0_spritemap != STATUE_SPRITEMAP
    defeat_frame: int | None = None
    boss_bit_frame: int | None = None
    prev_hp = session.state.enemy0_hp
    env = getattr(session, "env", None)

    for index in range(strategy.max_fight_frames):
        state = session.state
        if state.health == 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            break
        peak_hp = max(peak_hp, state.enemy0_hp)
        min_hp = min(min_hp, state.enemy0_hp)
        feat = features_from_state(state, catalog)
        if feat.enemy_active:
            activation_seen = True

        names = fight_bomb_torizo_action(state, index, strategy)
        if names:
            hold(session, 1, *names, reason="fight_bomb_torizo")
        else:
            hold(session, 1, reason="fight_bomb_torizo_idle")

        if (
            defeat_frame is None
            and session.state.enemy0_hp == 0
            and prev_hp > 0
        ):
            defeat_frame = session.frame
            min_hp = 0
            if not require_boss_bit or env is None:
                break
        prev_hp = session.state.enemy0_hp

        if (
            defeat_frame is not None
            and require_boss_bit
            and env is not None
            and bomb_torizo_boss_bit_set(env)
        ):
            boss_bit_frame = session.frame
            break

        if (
            defeat_frame is not None
            and require_boss_bit
            and env is not None
            and (session.frame - defeat_frame) >= strategy.boss_bit_grace_frames
        ):
            break

    if defeat_frame is not None and (
        not require_boss_bit
        or env is None
        or boss_bit_frame is not None
        or bomb_torizo_boss_bit_set(env)
    ):
        if boss_bit_frame is None and env is not None and bomb_torizo_boss_bit_set(env):
            boss_bit_frame = session.frame
        outcome = "bomb_torizo_defeated"
    elif session.state.health == 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        outcome = "death"
    elif require_active and not activation_seen:
        outcome = "torizo_inactive_statue"
    elif defeat_frame is not None and require_boss_bit:
        outcome = "boss_bit_timeout"
    else:
        outcome = "timeout"

    return BombTorizoEvidence(
        start_frame=start,
        activation_seen=activation_seen,
        defeat_frame=defeat_frame,
        boss_bit_frame=boss_bit_frame,
        end_frame=session.frame,
        peak_hp=peak_hp,
        min_enemy_hp=min_hp,
        action_frames=session.frame - start,
        final_enemy_hp=session.state.enemy0_hp,
        outcome=outcome,
    )
