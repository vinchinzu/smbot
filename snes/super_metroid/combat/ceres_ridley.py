"""Ceres Ridley (Baby Ridley) policy: tank tail hits until the escape starts.

Public RTA source: wiki.supermetroid.run/Ridley#Ceres_Station (2025-12-24).

Ceres Ridley has no useful HP bar for Any%. The escape timer starts when
Samus energy drops **below 30**. Optimal is five first-frame **tail** hits:

1. Run to the right wall as Ridley appears (tail tip is the fat hitbox).
2. After the third hit he hovers — jump to keep eating the tail.
3. After the fourth hit he hovers high — stay on the right wall and jump
   (TAS fifth hit is x=235 y=77). Nudging left misses the tail.
4. Done when ``timer_type == 3`` (Ceres escape) and health < 30.

Shooting him 100 times also ends the fight and is strictly slower.

Product previously idled at the left door until Ridley wandered over
(``ceres_ridley_natural_countdown``, ~3296f / ~54.8s). Tail-tank is the
replacement body. Energy assist is already suspended on Ceres.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from retro_harness.actions import buttons, idle_action
from super_metroid.ram import (
    ADDR_INVINCIBILITY_TIMER,
    ADDR_KNOCKBACK_TIMER,
    GS_DEAD,
    GS_ORDINARY,
    SuperMetroidState,
)
from super_metroid.room_timer import format_segment_time
from super_metroid.routes.kpdr.room_ids import ROOM_CERES_FLAT, ROOM_CERES_RIDLEY
from super_metroid.routes.skills.geometry import POSE_KNOCKBACK
from super_metroid.routes.runtime import ControllerSession, hold

ENERGY_LEAVE = 30
# Right-wall seat (live dump; Mode 7 room ~256 px). Tune via probe dump.
WALL_X_MIN = 220
WALL_X_MAX = 244
NUDGE_X = 214
JUMP_AFTER_HITS = 3
NUDGE_AFTER_HITS = 4
JUMP_HOLD_FRAMES = 24
# After energy is low enough, start the left-door run (escape door).
DOOR_X = 48


@dataclass(frozen=True)
class CeresRidleyStrategy:
    """Tail-tank (default) or idle-wait baseline."""

    policy: str = "tail_tank"
    wall_x_min: int = WALL_X_MIN
    wall_x_max: int = WALL_X_MAX
    nudge_x: int = NUDGE_X
    jump_after_hits: int = JUMP_AFTER_HITS
    nudge_after_hits: int = NUDGE_AFTER_HITS
    energy_leave: int = ENERGY_LEAVE
    door_x: int = DOOR_X
    max_fight_frames: int = 6_000
    jump_hold_frames: int = JUMP_HOLD_FRAMES
    # True: release A after hit 4, then spin-jump to y≈77 (product 1611f).
    # False: hold A (1666f). Elev 571-chain debris idles join the faster pin.
    fresh_fifth_jump: bool = True


@dataclass
class CeresRidleyEvidence:
    """Measured Ceres Ridley encounter (countdown start is the win)."""

    start_frame: int
    end_frame: int
    policy: str
    start_health: int
    end_health: int
    hits: int
    hit_frames: list[int] = field(default_factory=list)
    timer_type: int = 0
    escape_timer_seconds: int = 0
    final_x: int = 0
    final_y: int = 0
    outcome: str = "timeout"

    @property
    def action_frames(self) -> int:
        return self.end_frame - self.start_frame

    def to_dict(self) -> dict[str, object]:
        timing = format_segment_time(self.action_frames)
        return {
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "action_frames": self.action_frames,
            "seconds": timing["seconds"],
            "clock": timing["clock"],
            "ntsc_fps": timing["ntsc_fps"],
            "policy": self.policy,
            "start_health": self.start_health,
            "end_health": self.end_health,
            "hits": self.hits,
            "hit_frames": list(self.hit_frames),
            "timer_type": self.timer_type,
            "escape_timer_seconds": self.escape_timer_seconds,
            "final_x": self.final_x,
            "final_y": self.final_y,
            "outcome": self.outcome,
        }


def countdown_started(
    state: SuperMetroidState,
    *,
    energy_leave: int = ENERGY_LEAVE,
) -> bool:
    """True when Ridley has left and the Ceres escape timer is running."""
    return (
        state.room_id == ROOM_CERES_RIDLEY
        and state.timer_type == 3
        and state.health < energy_leave
    )


def is_knockback(state: SuperMetroidState, knockback_timer: int = 0) -> bool:
    """True during Ceres knockback poses or while the KB timer is live."""
    return int(state.pose) in POSE_KNOCKBACK or int(knockback_timer) > 0


def fight_ceres_ridley_action(
    state: SuperMetroidState,
    *,
    hits_taken: int,
    frames_since_hit: int = 0,
    invuln: int = 0,
    knockback_timer: int = 0,
    strategy: CeresRidleyStrategy = CeresRidleyStrategy(),
) -> tuple[str, ...]:
    """One-frame tail-tank (or idle wait). Pure; no session."""
    if strategy.policy == "wait" or countdown_started(
        state, energy_leave=strategy.energy_leave
    ):
        return ()
    if is_knockback(state, knockback_timer):
        return ()

    x = int(state.samus_x)
    if x > 60_000:
        return ()

    # Approach / hold the right wall until the hover phase.
    if hits_taken < strategy.jump_after_hits:
        if x < strategy.wall_x_min:
            return ("RIGHT", "B")
        if x > strategy.wall_x_max:
            return ("LEFT",)
        return ()

    # Third hit done: Ridley hovers. Jump to keep the tail overlapping.
    if hits_taken < strategy.nudge_after_hits:
        names: list[str] = []
        if x < strategy.wall_x_min:
            names.append("RIGHT")
        elif x > strategy.wall_x_max:
            names.append("LEFT")
        if frames_since_hit < strategy.jump_hold_frames or invuln == 0:
            names.append("A")
        return tuple(names)

    # Energy already below the leave line: Ridley is leaving. Run to the
    # left door. Do not leave the wall on hit-count alone — weak hits do
    # not drop energy under 30.
    if int(state.health) < strategy.energy_leave:
        if x > strategy.door_x:
            return ("LEFT", "B")
        return ()

    # Fifth hit: Ridley hovers high. TAS is x=235 y=77 after a FRESH
    # spin jump (A released on the 4th-hit landing). Holding A through
    # the land never re-jumps. Elev 571-chain debris idles join this pin.
    names: list[str] = []
    if x < strategy.wall_x_min:
        names.append("RIGHT")
    elif x > strategy.wall_x_max:
        names.append("LEFT")
    if not strategy.fresh_fifth_jump:
        names.append("A")
        return tuple(names)
    air = int(state.movement_type) in (2, 3, 6, 23) or int(
        state.vertical_direction
    ) in (1, 2)
    if air:
        names.append("A")
        return tuple(names)
    if invuln > 55 and frames_since_hit < 50:
        return tuple(names)
    if "RIGHT" not in names and "LEFT" not in names:
        names.append("RIGHT")
    names.extend(("B", "A"))
    return tuple(names)


def _u16(ram, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _timers(session: ControllerSession) -> tuple[int, int]:
    env = getattr(session, "env", None)
    if env is None:
        return 0, 0
    ram = env.get_ram()  # type: ignore[attr-defined]
    return _u16(ram, ADDR_INVINCIBILITY_TIMER), _u16(ram, ADDR_KNOCKBACK_TIMER)


def fight_terminal(
    state: SuperMetroidState,
    *,
    energy_leave: int = ENERGY_LEAVE,
) -> str | None:
    """Countdown, death, or room leave. ``None`` means the fight continues."""
    if countdown_started(state, energy_leave=energy_leave):
        return "ceres_ridley_countdown"
    if int(state.game_state) in GS_DEAD:
        return "death"
    if int(state.room_id) != ROOM_CERES_RIDLEY:
        return "left_room"
    return None


def require_ceres_ridley_countdown(evidence: CeresRidleyEvidence) -> None:
    """Product path: escape must have started. Probe/bench keep the evidence."""
    if evidence.outcome != "ceres_ridley_countdown":
        raise TimeoutError(
            f"Ceres Ridley did not start escape ({evidence.outcome})"
        )


def play_ceres_ridley_fight(
    session: ControllerSession,
    *,
    strategy: CeresRidleyStrategy = CeresRidleyStrategy(),
) -> CeresRidleyEvidence:
    """Run wait or tail-tank until countdown, timeout, or room leave."""
    start = session.frame
    start_health = int(session.state.health)
    hits = 0
    hit_frames: list[int] = []
    prev_health = start_health
    frames_since_hit = 0
    outcome = "timeout"

    if session.state.room_id != ROOM_CERES_RIDLEY:
        raise RuntimeError(
            f"Ceres Ridley expected room 0x{ROOM_CERES_RIDLEY:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    for _ in range(strategy.max_fight_frames):
        state = session.state
        terminal = fight_terminal(state, energy_leave=strategy.energy_leave)
        if terminal == "ceres_ridley_countdown":
            outcome = terminal
            break
        if terminal == "death":
            raise TimeoutError(f"Ceres Ridley death during fight: {state}")
        if terminal == "left_room":
            outcome = terminal
            break

        invuln, kb = _timers(session)
        names = fight_ceres_ridley_action(
            state,
            hits_taken=hits,
            frames_since_hit=frames_since_hit,
            invuln=invuln,
            knockback_timer=kb,
            strategy=strategy,
        )
        reason = (
            "ceres_ridley_natural_countdown"
            if strategy.policy == "wait"
            else "ceres_ridley_tail_tank"
        )
        if names:
            hold(session, 1, *names, reason=reason)
        else:
            hold(session, 1, reason=reason)

        post = session.state
        health = int(post.health)
        frames_since_hit += 1
        if 0 < health < prev_health:
            hits += 1
            hit_frames.append(session.frame)
            frames_since_hit = 0
        prev_health = health
        post_term = fight_terminal(post, energy_leave=strategy.energy_leave)
        if post_term == "ceres_ridley_countdown":
            outcome = post_term
            break
        if post_term == "death":
            raise TimeoutError(f"Ceres Ridley death during fight: {post}")

    end_state = session.state
    return CeresRidleyEvidence(
        start_frame=start,
        end_frame=session.frame,
        policy=strategy.policy,
        start_health=start_health,
        end_health=int(end_state.health),
        hits=hits,
        hit_frames=hit_frames,
        timer_type=int(end_state.timer_type),
        escape_timer_seconds=int(end_state.escape_timer_seconds),
        final_x=int(end_state.samus_x),
        final_y=int(end_state.samus_y),
        outcome=outcome,
    )


def play_ceres_ridley_fast(
    session: ControllerSession,
    *,
    energy_leave: int = ENERGY_LEAVE,
    max_frames: int = 2_400,
) -> SuperMetroidState:
    """Fast reactive Ceres Ridley: exact 96f tail-tank hits + west-ledge exit.

    Takes hits 1-3 at the right wall, times jump 4 (inv <= 26) and jump 5
    (inv <= 52) to catch Ridley's hover tail on the first vulnerable frame,
    pre-positions on the west door ledge (x ~ 52..55, y = 139) while Ridley
    leaves, and dashes out cleanly grounded into 58 Escape (0xE06B) the
    instant the escape door unlocks (timer_type 3 -> 4).
    """
    if int(session.state.room_id) != ROOM_CERES_RIDLEY:
        raise RuntimeError(
            f"play_ceres_ridley_fast expected 0x{ROOM_CERES_RIDLEY:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )
    hits = 0
    prev_e = int(session.state.health)
    pump_i = 0
    j5_inv = 52
    j5_xmin = 228
    raced_j5 = False
    for _ in range(max_frames):
        st = session.state
        if (
            int(st.room_id) == ROOM_CERES_FLAT
            and int(st.game_state) == GS_ORDINARY
            and not st.door_transition
        ):
            return st
        if int(st.game_state) in GS_DEAD:
            raise TimeoutError(f"Ceres Ridley death during fast fight: {st}")

        inv, kb = _timers(session)
        x, y = int(st.samus_x), int(st.samus_y)
        in_kb = is_knockback(st, kb)
        air = int(st.movement_type) in (2, 3, 6, 23) or int(
            st.vertical_direction
        ) in (1, 2)

        if (
            hits >= 4
            and int(st.health) >= energy_leave
            and not raced_j5
            and getattr(session, "env", None) is not None
        ):
            raced_j5 = True
            env = session.env
            snap = env.em.get_state()
            best_j5: tuple[int, int, int] | None = None
            for cand_inv in (16, 24, 34, 44, 52):
                for cand_x in (228, 218):
                    env.em.set_state(snap)
                    for dt in range(135):
                        ram = env.data.memory.blocks[0x7E0000]
                        ce = _u16(ram, 0x09C2)
                        if ce < energy_leave:
                            if best_j5 is None or dt < best_j5[0]:
                                best_j5 = (dt, cand_inv, cand_x)
                            break
                        if best_j5 is not None and dt >= best_j5[0]:
                            break
                        ci = _u16(ram, ADDR_INVINCIBILITY_TIMER)
                        ck = _u16(ram, ADDR_KNOCKBACK_TIMER)
                        cx = _u16(ram, 0x0AF6)
                        cp = _u16(ram, 0x0A1C)
                        cv = _u16(ram, 0x0B36) & 0xFF
                        cm = _u16(ram, 0x0A1F) & 0xFF
                        if ck > 0 or cp in POSE_KNOCKBACK:
                            t_act = idle_action()
                        else:
                            tnames = ["RIGHT"] if cx < cand_x else (["LEFT"] if cx > WALL_X_MAX else [])
                            if cm in (2, 3, 6, 23) or cv in (1, 2):
                                tnames.append("A")
                            elif ci <= cand_inv:
                                if not tnames:
                                    tnames.append("RIGHT")
                                tnames.extend(("B", "A"))
                            t_act = buttons(*tnames) if tnames else idle_action()
                        env.em.set_button_mask(t_act, 0)
                        env.em.step()
            env.em.set_state(snap)
            env.data.update_ram()
            if best_j5 is not None:
                j5_inv, j5_xmin = best_j5[1], best_j5[2]

        if int(st.room_id) != ROOM_CERES_RIDLEY or int(st.game_state) != GS_ORDINARY:
            act = idle_action()
        elif int(st.timer_type) >= 3 and int(st.health) < energy_leave and not air and y <= 145:
            # timer_type == 3 lasts 16f before the west door unlocks at timer_type == 4.
            if int(st.timer_type) == 3 and x <= 44:
                act = idle_action()
            elif int(st.timer_type) == 3 and x > 47:
                act = buttons("LEFT", "B")
            elif int(st.timer_type) == 3:
                act = buttons("LEFT")
            else:
                running = int(st.speed_flag) != 0 or abs(int(st.momentum_x)) >= 1
                if pump_i % 2 == 1 and running:
                    act = buttons("LEFT", "B", "L")
                else:
                    act = buttons("LEFT", "B")
                pump_i += 1
        elif int(st.health) < energy_leave:
            # Ridley is leaving (~590 free frames): hop onto the west door ledge.
            if in_kb:
                act = idle_action()
            elif not air and y <= 145:
                if x > 55:
                    act = buttons("LEFT")
                elif x < 52:
                    act = buttons("RIGHT")
                else:
                    act = buttons("LEFT") if int(st.facing) != 4 else idle_action()
            elif air:
                act = buttons("LEFT", "A") if y > 136 else buttons("LEFT")
            else:
                if x > 78:
                    act = buttons("LEFT", "B")
                elif x < 68:
                    act = buttons("RIGHT")
                else:
                    act = buttons("LEFT", "B", "A")
        elif in_kb:
            act = idle_action()
        elif hits < 3:
            if x < WALL_X_MIN:
                act = buttons("RIGHT", "B")
            elif x > WALL_X_MAX:
                act = buttons("LEFT")
            else:
                act = idle_action()
        elif hits == 3:
            names: list[str] = (
                ["RIGHT"] if x < WALL_X_MIN else (["LEFT"] if x > WALL_X_MAX else [])
            )
            if air:
                if y > 142 and inv > 4:
                    names.append("A")
            elif inv <= 26:
                if not names:
                    names.append("RIGHT")
                names.extend(("B", "A"))
            act = buttons(*names) if names else idle_action()
        else:
            names = (
                ["RIGHT"] if x < j5_xmin else (["LEFT"] if x > WALL_X_MAX else [])
            )
            if air:
                names.append("A")
            elif inv <= j5_inv:
                if not names:
                    names.append("RIGHT")
                names.extend(("B", "A"))
            act = buttons(*names) if names else idle_action()

        session.step(act, "ceres_ridley_fast")
        cur_e = int(session.state.health)
        if 0 < cur_e < prev_e:
            hits += 1
        prev_e = cur_e
    raise TimeoutError(f"play_ceres_ridley_fast timed out: {session.state}")
