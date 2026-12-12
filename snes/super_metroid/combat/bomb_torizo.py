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


def _orb_harvest_rollout(
    env: Any,
    *,
    stand_x: int,
    fire_mod: int,
    fire_phase: int,
    aim_up_only: bool,
    duration: int = 84,
) -> tuple[tuple[int, int, int], tuple[tuple[int, int], ...], list[tuple[str, ...]]]:
    """Run one short orb-shooting rollout to align $05E5 orb-death missile drops."""
    actions: list[tuple[str, ...]] = []
    sel_cd, last_mf = 0, -99
    for t in range(duration):
        st = parse_env_state(env, mode="nav")
        ram = env.get_ram()
        if st.enemy0_hp == 0 or st.health <= 0:
            break
        orbs = [(ox, oy) for ox, oy in _read_torizo_orbs(ram) if 110 <= ox <= 205 and oy < 145]
        dx = st.enemy0_x - st.samus_x
        move = _stand_or_face(st, stand_x, dx, slack=4)
        names: list[str] = []
        if move is not None:
            names = move
        elif orbs:
            if st.selected_item != 0:
                if sel_cd == 0:
                    names, sel_cd = ["Y"], 2
            else:
                ox, _ = min(orbs, key=lambda o: abs(o[0] - st.samus_x))
                names = [_orb_aim_button(ox - st.samus_x, aim_up_only=aim_up_only)]
                if t % fire_mod == fire_phase:
                    names.append("X")
        elif st.missiles > 0:
            if st.selected_item != 1:
                if sel_cd == 0:
                    names, sel_cd = ["SELECT"], 2
            else:
                names = ["R"]
                if _missile_fire_ready(ram, dx, st.samus_y, t, last_mf):
                    names.append("X")
                    last_mf = t
        elif st.selected_item != 0:
            if sel_cd == 0:
                names, sel_cd = ["Y"], 2
        else:
            names = ["R", "X"] if t % 2 == 0 else ["R"]
        if sel_cd > 0:
            sel_cd -= 1
        step_names = tuple(dict.fromkeys(names))
        actions.append(step_names)
        env.step(snes_action(*step_names))
    ram = env.get_ram()
    st = parse_env_state(env, mode="nav")
    m_drops = tuple(
        sorted(
            (x, y)
            for k, x, y in _read_torizo_drops(ram)
            if k == _DROP_KIND_MISSILE and 100 <= x <= 195 and 80 <= y <= 185
        )
    )
    score = (
        len(m_drops) + st.missiles // 2,
        -st.enemy0_hp,
        -sum(abs(x - st.samus_x) for x, _ in m_drops),
    )
    return score, m_drops, actions


def _reactive_kill_rollout(
    env: Any, *, stand_x: int, grab_cap: int, max_frames: int
) -> tuple[int, int, int, list[tuple[str, ...]]]:
    """Reactive Missile + orb-farm + Phase-2 crumble controller until HP == 0."""
    actions: list[tuple[str, ...]] = []
    last_mf, sel_cd, in_p2, p2_hold = -99, 0, False, 0
    for t in range(max_frames):
        st = parse_env_state(env, mode="nav")
        ram = env.get_ram()
        if st.health <= 0:
            return 9999, 800, 0, actions
        if st.enemy0_hp == 0:
            return t, 0, st.health, actions
        drops = _read_torizo_drops(ram)
        m_drops = [(x, y) for k, x, y in drops if k == _DROP_KIND_MISSILE]
        e_drops = [(x, y) for k, x, y in drops if k in _DROP_KINDS_ENERGY]
        orbs = [(ox, oy) for ox, oy in _read_torizo_orbs(ram) if 90 <= ox <= 215 and oy < 150]
        flash = _u16(ram, _ADDR_ENEMY0_FLASH)
        if flash >= 20:
            in_p2 = True
        elif in_p2 and flash == 0:
            in_p2, p2_hold = False, 8
        elif p2_hold > 0:
            p2_hold -= 1
        p2_inv = in_p2 or p2_hold > 0
        dx = st.enemy0_x - st.samus_x
        names: list[str] = []

        need_m = st.missiles < st.max_missiles and st.enemy0_hp > max(40, 100 * st.missiles)
        want_grab = need_m and bool(m_drops) and (
            st.missiles == 0 or p2_inv or (st.missiles <= grab_cap and len(m_drops) >= 2)
        )
        want_heal = st.health < 45 and bool(e_drops)

        if st.missiles > 0 and not want_grab and not want_heal and not p2_inv:
            if st.selected_item != 1:
                if sel_cd == 0:
                    names, sel_cd = ["SELECT"], 2
            else:
                move = _stand_or_face(st, stand_x, dx, slack=8)
                if move is not None:
                    names = move
                else:
                    if st.samus_y >= 175:
                        names.append("R")
                    if _missile_fire_ready(ram, dx, st.samus_y, t, last_mf):
                        names.append("X")
                        last_mf = t
        elif want_grab or want_heal:
            pool = m_drops if want_grab else e_drops
            tx, ty = min(pool, key=lambda d: abs(d[0] - st.samus_x) + abs(d[1] - st.samus_y))
            names = _chase_drop_buttons(st, tx, ty)
        elif st.selected_item != 0:
            if sel_cd == 0:
                names, sel_cd = ["Y"], 2
        else:
            move = _stand_or_face(st, stand_x, dx, slack=4)
            if move is not None:
                names = move
            elif orbs and st.missiles == 0:
                ox, _ = min(orbs, key=lambda o: abs(o[0] - st.samus_x))
                names = [_orb_aim_button(ox - st.samus_x, aim_up_only=False)]
                if t % 2 == 0:
                    names.append("X")
            else:
                if st.samus_y >= 175:
                    names.append("R")
                if t % 2 == 0:
                    names.append("X")
        if sel_cd > 0:
            sel_cd -= 1
        step_names = tuple(dict.fromkeys(names))
        actions.append(step_names)
        env.step(snes_action(*step_names))
    st = parse_env_state(env, mode="nav")
    return 9999, st.enemy0_hp, st.health, actions


def _search_rng_adaptive_kill(session: ControllerSession) -> None:
    """Two-stage live lookahead from the pre-orb snapshot, then replay winning buttons."""
    env = session.env  # type: ignore[attr-defined]
    if session.state.enemy0_hp == 0 or bomb_torizo_boss_bit_set(env):
        return
    saved = env.em.get_state()
    best_actions: list[tuple[str, ...]] | None = None
    try:
        stage3a: list[tuple[tuple[int, int, int], int, list[tuple[str, ...]]]] = []
        seen_clouds: set[tuple[tuple[tuple[int, int], ...], int]] = set()
        for stand_x in (148, 154, 160):
            for fire_mod, fire_phase in ((2, 0), (2, 1), (3, 0), (3, 1), (3, 2)):
                for aim_up_only in (False, True):
                    env.em.set_state(saved)
                    score, m_drops, acts = _orb_harvest_rollout(
                        env, stand_x=stand_x, fire_mod=fire_mod,
                        fire_phase=fire_phase, aim_up_only=aim_up_only,
                    )
                    cloud_key = (m_drops, score[1])
                    if cloud_key not in seen_clouds:
                        seen_clouds.add(cloud_key)
                        stage3a.append((score, stand_x, acts))
        stage3a.sort(key=lambda item: item[0], reverse=True)

        best_tot, best_key = 380, None
        for _, stand_x, acts3a in stage3a[:5]:
            for cut in (36, 52, 68, 84):
                cut_eff = min(cut, len(acts3a))
                for grab_cap in (0, 2):
                    budget = min(380, best_tot - cut_eff)
                    if budget <= 10:
                        continue
                    env.em.set_state(saved)
                    for step_names in acts3a[:cut_eff]:
                        env.step(snes_action(*step_names))
                    tk, rem_hp, hp_s, acts3b = _reactive_kill_rollout(
                        env, stand_x=stand_x, grab_cap=grab_cap, max_frames=budget
                    )
                    tot = cut_eff + tk if tk < 9999 else 9999
                    best_tot = min(best_tot, tot)
                    key = (tot, rem_hp, -hp_s)
                    if best_key is None or key < best_key:
                        best_key, best_actions = key, acts3a[:cut_eff] + acts3b
    finally:
        env.em.set_state(saved)

    for step_names in best_actions or ():
        hold(session, 1, *step_names, reason="bomb_torizo_rng_kill")
    if session.state.enemy0_hp > 0 and not bomb_torizo_boss_bit_set(env):
        cont_saved = env.em.get_state()
        try:
            _, _, _, extra = _reactive_kill_rollout(env, stand_x=154, grab_cap=1, max_frames=2_400)
        finally:
            env.em.set_state(cont_saved)
        for step_names in extra:
            hold(session, 1, *step_names, reason="bomb_torizo_reactive_finish")
            if session.state.enemy0_hp == 0 or bomb_torizo_boss_bit_set(env):
                break
    if session.state.health <= 0:
        raise RuntimeError("Bomb Torizo depleted Samus's energy")
    if session.state.enemy0_hp > 0 and not bomb_torizo_boss_bit_set(env):
        raise RuntimeError(f"Bomb Torizo fight timed out: {session.state}")


def _harvest_death_drops_and_exit(
    session: ControllerSession, *, min_exit_missiles: int | None = None
) -> SuperMetroidState:
    """Wait out death explosion near drops, sweep exit missiles, and TAS-exit to Flyway."""
    env = session.env  # type: ignore[attr-defined]
    wait_x = max(100, min(155, session.state.enemy0_x - 30))
    need_m = (
        min(5, session.state.max_missiles)
        if min_exit_missiles is None
        else min(min_exit_missiles, session.state.max_missiles)
    )
    unlock_tick: int | None = None
    for tick in range(900):
        st = session.state
        if st.room_id == ROOM_FLYWAY and st.game_state == 8 and not st.door_transition:
            return st
        ram = env.get_ram()
        if unlock_tick is None and bomb_torizo_boss_bit_set(env):
            unlock_tick = tick
        drops = _read_torizo_drops(ram)
        m_drops = [(x, y) for k, x, y in drops if k == _DROP_KIND_MISSILE]
        e_drops = [(x, y) for k, x, y in drops if k in _DROP_KINDS_ENERGY]
        names: list[str] = []

        if unlock_tick is None:
            if st.missiles < need_m and m_drops:
                tx, ty = min(m_drops, key=lambda d: abs(d[0] - st.samus_x) + abs(d[1] - st.samus_y))
                names = _chase_drop_buttons(st, tx, ty)
            else:
                target_wait = 96 if st.missiles >= need_m and st.health >= 70 else max(100, min(132, wait_x))
                names = _stand_or_face(st, target_wait, -1, slack=4) or []
        elif st.missiles < need_m and m_drops and (tick - unlock_tick) < 135:
            tx, ty = min(
                m_drops,
                key=lambda d: (
                    abs(d[0] - st.samus_x)
                    + (0 if d[1] >= 122 else (122 - d[1]) * 2)
                    + (0 if d[0] <= st.samus_x + 12 else 24)
                ),
            )
            names = _chase_drop_buttons(st, tx, ty)
        elif st.health < 70 and e_drops and (tick - unlock_tick) < 90:
            tx, ty = min(e_drops, key=lambda d: abs(d[0] - st.samus_x) + abs(d[1] - st.samus_y))
            names = _chase_drop_buttons(st, tx, ty)
        elif st.selected_item != 0:
            names = ["Y"]
        else:
            names = ["LEFT"]
            if st.samus_x > 46:
                names.append("B")
            if st.samus_x <= 102 and (
                st.vertical_direction == 0
                or (st.vertical_direction == 1 and st.samus_y > 134)
            ):
                names.append("A")
            if 55 <= st.samus_x <= 125 and st.samus_y >= 165 and tick % 4 == 0:
                # Angle-up shot (R = aim up) while running left pre-opens the raised west grey door!
                names.extend(["R", "X"])
            elif st.samus_x <= 105 and st.samus_y < 165 and tick % 2 == 0:
                names.append("X")
            elif st.samus_x > 125 and tick % 2 == 1 and st.samus_y >= 187:
                names.append("L")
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
