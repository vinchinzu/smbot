"""Development-only Crocomire acid-push strategy scaffold.

Crocomire is a side-path boss and is explicitly not part of the KPDR
continuous spine. The fight is won by pushing the boss into the acid wall;
the catalog HP field is therefore not a defeat condition. This module does
not warp, place Samus, or write boss/event RAM.
"""

from __future__ import annotations

from dataclasses import dataclass

from super_metroid.combat.features import (
    boss_defeated_in_state,
    crocomire_catalog,
)
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_CROCOMIRE = 0xA98D
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2


@dataclass(frozen=True)
class CrocomireStrategy:
    """Tunable acid-facing push and periodic-fire parameters."""

    push_direction: str = "RIGHT"
    fire_period: int = 3
    fire_hold_frames: int = 1
    max_fight_frames: int = 12_000
    weapon: int = WEAPON_MISSILES


@dataclass(frozen=True)
class CrocomireEvidence:
    """Measured result of one development-only acid-push attempt."""

    start_frame: int
    boss_bit_frame: int | None
    end_frame: int
    action_frames: int
    final_enemy_hp: int
    boss_bit_set: bool
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {
            "start_frame": self.start_frame,
            "boss_bit_frame": self.boss_bit_frame,
            "end_frame": self.end_frame,
            "action_frames": self.action_frames,
            "final_enemy_hp": self.final_enemy_hp,
            "boss_bit_set": self.boss_bit_set,
            "outcome": self.outcome,
        }


def fight_crocomire_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: CrocomireStrategy = CrocomireStrategy(),
) -> tuple[str, ...]:
    """Return one pure push/fire action while Crocomire remains active.

    The direction is intentionally strategy-configured: the acid wall is a
    room-specific fact, while the action remains independent of emulator
    ownership and never treats enemy HP zero as victory.
    """
    if boss_defeated_in_state(state, crocomire_catalog()):
        return ()

    names = [strategy.push_direction]
    if (
        strategy.fire_period > 0
        and frame_index % strategy.fire_period < strategy.fire_hold_frames
    ):
        names.append("X")
    return tuple(names)


def _croc_mouth_open(env: object, state: SuperMetroidState) -> bool:
    """Return True when Crocomire's mouth is open and vulnerable to pushback shots."""
    sm = int(state.enemy0_spritemap)
    if sm in (0xC5AE, 0xC5E8):
        return True
    try:
        from super_metroid.combat.ridley import enemy_hitboxes
        from super_metroid.ram import read_wram_u16

        bank = read_wram_u16(env, 0x0FA6) & 0xFF
        boxes = enemy_hitboxes(bank, sm)
        return len(boxes) >= 5 and any(t <= -52 for _, t, _, _ in boxes)
    except Exception:
        return False


def play_crocomire_fight(
    session: ControllerSession,
    *,
    strategy: CrocomireStrategy = CrocomireStrategy(),
) -> CrocomireEvidence:
    """Push Crocomire into the east acid pit until its boss bit sets or budget expires.

    Restore-free, read-only RAM reactive controller:
    1. Walks right to ``x >= 1090`` to wake Crocomire if entered from top door ``n2``.
    2. Maintains safe standoff ``cx - 92`` (clamped dry ``[810, 1480]``) so a 45-deg
       ``R`` shot hits dead center of Crocomire's open mouth (``y=67..104``).
    3. Fires Supers -> Missiles -> Charged Beam ONLY while his mouth is open.
    4. Once Crocomire drops onto the collapsing acid bridge / melts (``cy > 140`` or
       ``cx >= 1640`` or ``cx < 700``), waits safely at ``x=900..1050`` clear of the
       west skeleton-burst wall (``x=576``) until ``$7E:D82A`` bit 1 sets.
    """
    from super_metroid.ram import GameplayPhase, read_wram_u16

    catalog = crocomire_catalog()
    start = session.frame
    if session.state.room_id != ROOM_CROCOMIRE:
        raise RuntimeError(
            f"Crocomire fight expected room 0x{ROOM_CROCOMIRE:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    env = getattr(session, "env", None)
    boss_bit_frame: int | None = None
    woke = int(session.state.samus_x) >= 1085

    for index in range(strategy.max_fight_frames):
        state = session.state
        if boss_defeated_in_state(state, catalog):
            boss_bit_frame = session.frame
            break
        if int(state.room_id) != ROOM_CROCOMIRE:
            break
        if state.phase is GameplayPhase.DEATH_OR_GAME_OVER or (
            int(state.health) <= 0 and int(getattr(state, "reserve_health", 0) or 0) <= 0
        ):
            break

        if env is None:
            names = fight_crocomire_action(state, index, strategy)
            hold(session, 1, *names, reason="fight_crocomire" if names else "fight_crocomire_idle")
            continue

        if int(state.health) <= 0 and int(getattr(state, "reserve_health", 0) or 0) > 0:
            hold(session, 1, reason="crocomire_reserve")
            continue

        sx, sy = int(state.samus_x), int(state.samus_y)
        cx, cy = int(state.enemy0_x), int(state.enemy0_y)
        beams = int(state.equipped_beams) | int(state.collected_beams)
        has_charge = bool(beams & 0x1000)

        # Wake Crocomire when entering from top door n2 (x ~ 903).
        if not woke and sx < 1090 and 1050 <= cx <= 1220:
            hold(session, 1, "RIGHT", "B", reason="crocomire_wake")
            continue
        woke = True

        # Crocomire pushed past bridge / melting / skeleton phase:
        # Once melted, Crocomire's skeleton waits at x=480 until Samus walks west to x <= 620
        # to trigger the wall burst, then steps right to x >= 720 to avoid burst contact damage!
        if cy > 140 or cx >= 1640 or cx < 700:
            if cx <= 520 and cy < 100:
                # Skeleton is staged behind west wall (480, 54): walk west to x <= 620 to trigger burst!
                if sx > 620:
                    hold(session, 1, "LEFT", "B", reason="crocomire_trigger_skel")
                else:
                    hold(session, 1, reason="crocomire_wait_burst")
            elif cx < 700 and cy >= 100:
                # Skeleton is bursting out through wall at x~576: back off east to x >= 720!
                if sx < 720:
                    hold(session, 1, "RIGHT", "B", reason="crocomire_dodge_skel")
                else:
                    hold(session, 1, reason="crocomire_wait_death")
            else:
                # Melting in acid pit: walk west toward west wall (x ~ 660) ready to trigger!
                if sx > 680:
                    hold(session, 1, "LEFT", "B", reason="crocomire_wait_safe")
                else:
                    hold(session, 1, reason="crocomire_wait_death")
            continue

        want_w = (
            WEAPON_SUPERS
            if int(state.super_missiles) > 0
            else (WEAPON_MISSILES if int(state.missiles) > 0 else 0)
        )
        if int(state.selected_item) != want_w:
            btn = "Y" if (want_w == 0 or int(state.selected_item) > want_w) else "SELECT"
            hold(session, 1, *((btn,) if index % 2 == 0 else ()), reason="crocomire_select")
            continue

        tx = max(810, min(1480, cx - 92))
        keep_x = ("X",) if (want_w == 0 and has_charge) else ()
        if sx > tx + 8:
            hold(session, 1, "LEFT", "B", *keep_x, reason="crocomire_back")
        elif sx < tx - 14:
            hold(session, 1, "RIGHT", "B", *keep_x, reason="crocomire_fwd")
        elif not state.facing_right:
            hold(session, 1, "RIGHT", reason="crocomire_face")
        else:
            mouth = _croc_mouth_open(env, state)
            cd = read_wram_u16(env, 0x0CCC)
            chg = read_wram_u16(env, 0x0CD0)
            if want_w in (WEAPON_MISSILES, WEAPON_SUPERS):
                if mouth and cd == 0 and index % 6 == 0:
                    hold(session, 1, "R", "X", reason="crocomire_fire")
                else:
                    hold(session, 1, "R", reason="crocomire_wait_mouth")
            elif has_charge:
                if mouth and chg >= 60:
                    hold(session, 1, "R", reason="crocomire_release")
                else:
                    hold(session, 1, "R", "X", reason="crocomire_charge")
            else:
                hold(session, 1, *(("R", "X") if (mouth and index % 2 == 0) else ("R",)), reason="crocomire_beam")

        if boss_defeated_in_state(session.state, catalog):
            boss_bit_frame = session.frame
            break

    boss_set = boss_defeated_in_state(session.state, catalog)
    return CrocomireEvidence(
        start_frame=start,
        boss_bit_frame=boss_bit_frame,
        end_frame=session.frame,
        action_frames=session.frame - start,
        final_enemy_hp=session.state.enemy0_hp,
        boss_bit_set=boss_set,
        outcome="pushed" if boss_set else "timeout",
    )
