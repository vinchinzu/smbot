"""Optional full-knowledge Golden Torizo combat scaffold.

This controller is practice evidence only.  It assumes a natural room entry,
uses the catalogued enemy slot, and never writes inventory, progression, or
boss/event RAM.
"""

from __future__ import annotations

from dataclasses import dataclass

from super_metroid.combat.features import (
    features_from_state,
    golden_torizo_catalog,
)
from super_metroid.combat.primitives import ensure_weapon, range_kite_action
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import require_room
from super_metroid.routes.runtime import ControllerSession, hold


ROOM_GOLDEN_TORIZO = 0xB283
ROOM_SCREW_ATTACK = 0xB6C1
WEAPON_SUPERS = 2

_ADDR_CHARGE_COUNTER = 0x0CD0
_ADDR_ENEMY0_ID = 0x0F78
_ADDR_ENEMY0_X = 0x0F7A
_ADDR_ENEMY0_Y = 0x0F7E
_ADDR_ENEMY0_HP = 0x0F8C
_ADDR_ENEMY0_INV = 0x0FA0
_ADDR_EPROJ_ID_BASE = 0x1997
_ADDR_EPROJ_X_BASE = 0x1A4B
_ADDR_EPROJ_Y_BASE = 0x1A93
_EPROJ_DROP_ID = 0xF337
_EPROJ_SLOTS = 18
_FACING_RIGHT = 8
_SPIN_JUMP = 3
_RISING = 1
_FALLING = 2
_CHARGE_READY = 60
_REQUIRED_BEAMS_GT = 0x1008  # Charge + Plasma


@dataclass(frozen=True)
class GoldenTorizoStrategy:
    """Tunable Super Missile range-kite parameters for optional practice."""

    min_range: int = 90
    max_range: int = 170
    jump_range: int = 140
    jump_hold_frames: int = 16
    jump_period: int = 48
    fire_period: int = 3
    max_fight_frames: int = 16_000
    weapon: int = WEAPON_SUPERS


@dataclass(frozen=True)
class GoldenTorizoEvidence:
    """Measured result of one bounded Golden Torizo fight attempt."""

    start_frame: int
    body_zero_frame: int | None
    end_frame: int
    peak_body_hp: int
    min_body_hp: int
    action_frames: int
    final_body_hp: int
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {
            "start_frame": self.start_frame,
            "body_zero_frame": self.body_zero_frame,
            "end_frame": self.end_frame,
            "peak_body_hp": self.peak_body_hp,
            "min_body_hp": self.min_body_hp,
            "action_frames": self.action_frames,
            "final_body_hp": self.final_body_hp,
            "outcome": self.outcome,
        }


def fight_golden_torizo_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: GoldenTorizoStrategy = GoldenTorizoStrategy(),
) -> tuple[str, ...]:
    """Return one pure RAM-driven Super Missile action."""
    catalog = golden_torizo_catalog()
    features = features_from_state(state, catalog)
    if features.enemy_defeated or state.enemy0_hp == 0:
        return ()
    return range_kite_action(
        state.samus_x,
        features.enemy_x,
        min_range=strategy.min_range,
        max_range=strategy.max_range,
        jump_range=strategy.jump_range,
        frame_index=frame_index,
        jump_period=strategy.jump_period,
        jump_hold_frames=strategy.jump_hold_frames,
        fire_period=strategy.fire_period,
        fire_button="X",
    )


def play_golden_torizo_fight(
    session: ControllerSession,
    *,
    strategy: GoldenTorizoStrategy = GoldenTorizoStrategy(),
) -> GoldenTorizoEvidence:
    """Fight Golden Torizo until enemy HP reaches zero or the budget expires.

    The session must already be in room ``0xB283``.  Golden Torizo has no
    catalogued major-boss bit, so HP-zero is the only defeat signal here.
    """
    catalog = golden_torizo_catalog()
    start = session.frame
    if session.state.room_id != ROOM_GOLDEN_TORIZO:
        raise RuntimeError(
            f"Golden Torizo fight expected room 0x{ROOM_GOLDEN_TORIZO:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    ensure_weapon(session, strategy.weapon)
    initial_hp = session.state.enemy0_hp
    peak_hp = initial_hp
    min_hp = initial_hp
    body_zero_frame: int | None = start if initial_hp == 0 else None
    prev_hp = initial_hp

    for index in range(strategy.max_fight_frames):
        if body_zero_frame is not None:
            break
        state = session.state
        names = fight_golden_torizo_action(state, index, strategy)
        if names:
            hold(session, 1, *names, reason="fight_golden_torizo")
        else:
            hold(session, 1, reason="fight_golden_torizo_idle")

        hp = session.state.enemy0_hp
        if 0 <= hp <= catalog.max_hp:
            peak_hp = max(peak_hp, hp)
            min_hp = min(min_hp, hp)
        if body_zero_frame is None and hp == 0 and prev_hp > 0:
            body_zero_frame = session.frame
            min_hp = 0
            break
        prev_hp = hp

    final_hp = session.state.enemy0_hp
    outcome = (
        "golden_torizo_defeated"
        if body_zero_frame is not None
        else "timeout"
    )
    return GoldenTorizoEvidence(
        start_frame=start,
        body_zero_frame=body_zero_frame,
        end_frame=session.frame,
        peak_body_hp=peak_hp,
        min_body_hp=min_hp,
        action_frames=session.frame - start,
        final_body_hp=final_hp,
        outcome=outcome,
    )


def _active_item_drops(env: object) -> list[tuple[int, int, int]]:
    """Return active ``0xF337`` item-drop ``(slot, x, y)`` tuples in WRAM."""
    drops: list[tuple[int, int, int]] = []
    for slot in range(_EPROJ_SLOTS):
        if read_wram_u16(env, _ADDR_EPROJ_ID_BASE + slot * 2) == _EPROJ_DROP_ID:
            drops.append((
                slot,
                read_wram_u16(env, _ADDR_EPROJ_X_BASE + slot * 2),
                read_wram_u16(env, _ADDR_EPROJ_Y_BASE + slot * 2),
            ))
    return drops


def play_golden_torizo_clean_room(
    session: ControllerSession,
    *,
    stand_x: int = 335,
    dist_lo: int = 65,
    dist_hi: int = 125,
    target_supers: int = 5,
    max_fight_frames: int = 4000,
    max_exit_frames: int = 900,
    _probe: bool = True,
    allow_non_plasma: bool = False,
    exit_room: bool = True,
) -> SuperMetroidState:
    """Defeat Golden Torizo restore-free with Charged Beam and optionally exit to ``0xB6C1``.

    Runs directly into the pit while pre-charging, fights Golden Torizo with
    zero-ammo Charged Beam (never stalling charge in spin jump, pre-aiming
    diagonal/up shots before releasing X), sweeps Golden Torizo's death drops,
    and either waits in-room for ``$7E:D82A`` bit 2 (``exit_room=False``, used by
    Map Rando) or exits through the unlocked right hatch into Screw Attack Room
    (``0xB6C1``).
    """
    label = "golden_torizo_clean"
    require_room(session, ROOM_GOLDEN_TORIZO, label)
    env = session.env
    state = session.state
    if state.game_state != 8 or state.health <= 0:
        raise RuntimeError(f"{label}: expected alive ordinary gameplay, got {state}")
    equipped_beams = read_wram_u16(env, 0x09A6)
    req_beams = 0x1000 if allow_non_plasma else _REQUIRED_BEAMS_GT
    if (equipped_beams & req_beams) != req_beams:
        raise RuntimeError(
            f"{label}: requires beams 0x{req_beams:04X}, "
            f"got 0x{equipped_beams:04X}"
        )

    if _probe and stand_x == 335 and not (equipped_beams & 0x0004):
        from super_metroid.ram import parse_state as _ps
        saved, best = env.em.get_state(), None
        class _P:
            def __init__(self): self.env, self.frame, self.state = env, 0, _ps(env.get_ram())
            def step(self, act, r=""): env.step(act); self.frame += 1; self.state = _ps(env.get_ram()); return self.state
        try:
            for sx, d in ((365, 0), (335, 0), (325, 0), (315, 0), (345, 0), (355, 0), (305, 0), (315, 10), (335, 10)):
                env.em.set_state(saved); p = _P()
                try:
                    if d: hold(p, d, reason=f"{label}_d")
                    st_out = play_golden_torizo_clean_room(p, stand_x=sx, dist_lo=dist_lo, dist_hi=dist_hi, target_supers=target_supers, max_fight_frames=max_fight_frames, max_exit_frames=max_exit_frames, _probe=False)
                    if st_out.health >= 45 and st_out.super_missiles >= 3:
                        cand = (st_out.power_bombs >= 2, -p.frame, st_out.health, sx, d)
                        if best is None or cand > best: best = cand
                except (RuntimeError, TimeoutError): pass
        finally:
            env.em.set_state(saved)
        if best is not None:
            stand_x = best[3]
            if best[4]: hold(session, best[4], reason=f"{label}_d")
        else:
            stand_x = 315

    def step(*buttons: str, tag: str = label) -> SuperMetroidState:
        hold(session, 1, *buttons, reason=tag)
        if session.state.health <= 0:
            raise RuntimeError(f"{label}: Samus died at frame {session.frame}")
        return session.state

    if session.state.selected_item != 0:
        step("Y", tag=f"{label}_beam")

    # Phase 1: Drop directly into the pit and wake Golden Torizo while pre-charging.
    woke_frame: int | None = None
    for _ in range(300):
        if read_wram_u16(env, _ADDR_ENEMY0_Y) > 145:
            woke_frame = session.frame
            break
        step("RIGHT", "B", "X", tag=f"{label}_wake")
    if woke_frame is None:
        raise TimeoutError(f"{label}: Golden Torizo did not wake up: {session.state}")

    for _ in range(110):
        if session.state.samus_x <= stand_x:
            break
        step("LEFT", "B", "X", tag=f"{label}_setup")
    for _ in range(10):
        if session.state.facing == _FACING_RIGHT:
            break
        step("RIGHT", "X", tag=f"{label}_face_setup")

    # Phase 2: Reactive Charged Plasma fight (0 Supers spent, charge never stalls in spin).
    jump_held = False
    retreating = False
    escaping = 0
    escape_dir = "RIGHT"
    pre_aim: tuple[str, ...] | None = None
    fire_cd = 0
    defeated = False

    for _ in range(max_fight_frames):
        st = session.state
        hp = read_wram_u16(env, _ADDR_ENEMY0_HP)
        if hp == 0:
            defeated = True
            break

        gx = read_wram_u16(env, _ADDR_ENEMY0_X)
        gy = read_wram_u16(env, _ADDR_ENEMY0_Y)
        inv = read_wram_u16(env, _ADDR_ENEMY0_INV)
        chg = read_wram_u16(env, _ADDR_CHARGE_COUNTER)
        dx = gx - st.samus_x
        dy = gy - st.samus_y
        dist = abs(dx)
        want_right = dx >= 0
        face = "RIGHT" if want_right else "LEFT"
        away = "LEFT" if want_right else "RIGHT"
        facing_gt = (st.facing == _FACING_RIGHT) == want_right
        flight_f = max(2, dist // 12)
        gt_ready_release = (session.frame + flight_f) >= (woke_frame + 379)

        if fire_cd > 0:
            fire_cd -= 1

        aim: tuple[str, ...] | None = None
        if gt_ready_release and inv <= flight_f and fire_cd == 0 and dist >= 16:
            if -46 <= dy <= 38:
                aim = ()
            elif dy < -28 and abs((dy + 10) + dist) <= 44:
                aim = ("R",)
            elif dy > 22 and abs((dy - 2) - dist) <= 42:
                aim = ("L",)
            elif dist <= 28 and dy < -15:
                aim = ("UP",)

        if pre_aim is not None and chg >= _CHARGE_READY and st.movement_type not in (_SPIN_JUMP, 10, 23):
            step(*pre_aim, tag=f"{label}_fire_aim")
            pre_aim = None
            fire_cd = 6
            jump_held = False
            continue
        pre_aim = None

        if chg >= _CHARGE_READY and aim is not None and escaping == 0:
            if not facing_gt:
                step(face, "X", tag=f"{label}_turn_fire")
                jump_held = False
                continue
            if st.movement_type == _SPIN_JUMP:
                step(face, "R" if dy <= 0 else "L", "X", tag=f"{label}_unspin_fire")
                jump_held = False
                continue
            if st.movement_type in (10, 23):
                step(face, "X", tag=f"{label}_recoil_wait")
                jump_held = False
                continue
            if aim:
                step(*aim, "X", tag=f"{label}_pre_aim")
                pre_aim = aim
                jump_held = False
                continue
            step(tag=f"{label}_fire")
            fire_cd = 6
            jump_held = False
            continue

        if escaping > 0:
            escaping -= 1
            if (
                (escape_dir == "RIGHT" and st.samus_x > gx + 55)
                or (escape_dir == "LEFT" and st.samus_x < gx - 55)
            ):
                escaping = 0
        elif (st.samus_x < 88 and dx > 0 and dist < 110) or (
            st.samus_x > 428 and dx < 0 and dist < 110
        ):
            escaping = 52
            escape_dir = "RIGHT" if st.samus_x < 256 else "LEFT"

        if st.movement_type == _SPIN_JUMP and escaping == 0:
            step(face, "R", "X", tag=f"{label}_unspin")
            jump_held = False
            continue

        if dist < dist_lo:
            retreating = True
        elif dist >= dist_lo + 32:
            retreating = False

        want_jump = False
        if escaping > 0:
            move: str | None = escape_dir
            want_jump = st.samus_y > 220
        elif retreating:
            move = away
        elif dist > dist_hi:
            move = face
        else:
            move = face if (not facing_gt and st.vertical_direction == 0) else None

        if want_jump:
            if st.movement_type == _SPIN_JUMP:
                do_a = (st.vertical_direction == _RISING) or (
                    st.vertical_direction == _FALLING and st.velocity_y >= 2 and not jump_held
                )
            else:
                do_a = st.vertical_direction == 0 and not jump_held
        else:
            do_a = False

        btns = ["X"]
        if move is not None:
            btns.append(move)
            if st.vertical_direction == 0:
                if (move == "RIGHT") == (st.facing == _FACING_RIGHT):
                    btns.append("B")
                elif do_a:
                    do_a = False
            else:
                btns.append("B")
        if do_a:
            btns.append("A")
        step(*btns, tag=f"{label}_fight")
        jump_held = do_a

    if not defeated:
        raise TimeoutError(
            f"{label}: Golden Torizo not defeated in {max_fight_frames}f "
            f"(hp={read_wram_u16(env, _ADDR_ENEMY0_HP)}, state={session.state})"
        )

    # Phase 3: Death wait, conditional Super drop sweep, and optional right-door exit.
    from super_metroid.ram import ADDR_BOSS_BITS, read_bank7e_wram

    death_gt_x = read_wram_u16(env, _ADDR_ENEMY0_X)
    e0_zero_k: int | None = None
    for k in range(max_exit_frames):
        st = session.state
        if not exit_room:
            wram7e = read_bank7e_wram(env)
            if len(wram7e) > ADDR_BOSS_BITS + 2 and (int(wram7e[ADDR_BOSS_BITS + 2]) & 0x04):
                return st
        if st.room_id == ROOM_SCREW_ATTACK and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != ROOM_GOLDEN_TORIZO or st.game_state != 8:
            step(tag=f"{label}_door_settle")
            continue
        if st.selected_item != 0:
            step("Y", tag=f"{label}_exit_beam")
            continue
        if e0_zero_k is None and read_wram_u16(env, _ADDR_ENEMY0_ID) == 0:
            e0_zero_k = k
        if (not exit_room) or st.super_missiles < target_supers:
            drops = _active_item_drops(env)
            if k < 385:
                tx = max(180, min(390, death_gt_x))
                if st.samus_x < tx - 8:
                    step("RIGHT", "B", tag=f"{label}_drop_wait")
                elif st.samus_x > tx + 8:
                    step("LEFT", "B", tag=f"{label}_drop_wait")
                else:
                    step(tag=f"{label}_drop_wait")
                continue
            if drops and k < 470:
                target_drop = min(
                    drops,
                    key=lambda d: abs(d[1] - st.samus_x) + abs(d[2] - st.samus_y),
                )
                btns_drop: list[str] = []
                if target_drop[1] < st.samus_x - 4:
                    btns_drop.extend(("LEFT", "B"))
                elif target_drop[1] > st.samus_x + 4:
                    btns_drop.extend(("RIGHT", "B"))
                if target_drop[2] < st.samus_y - 20 and (
                    st.vertical_direction == 0
                    or (st.vertical_direction == _RISING and st.samus_y > target_drop[2])
                    or (st.vertical_direction == _FALLING and k % 6 < 3)
                ):
                    btns_drop.append("A")
                step(*btns_drop, tag=f"{label}_drop_sweep")
                continue
            if not exit_room:
                step(tag=f"{label}_boss_bit_wait")
                continue
        if st.samus_x < 466:
            step("RIGHT", "B", tag=f"{label}_exit_run")
        elif e0_zero_k is not None:
            if (k - e0_zero_k) % 6 in (0, 1):
                step("RIGHT", "B", "X", tag=f"{label}_exit_shoot")
            else:
                step("RIGHT", "B", tag=f"{label}_exit_cross")
        else:
            step("RIGHT", "B", tag=f"{label}_exit_wait")

    raise TimeoutError(f"{label}: failed to settle in 0x{ROOM_SCREW_ATTACK:04X}: {session.state}")
