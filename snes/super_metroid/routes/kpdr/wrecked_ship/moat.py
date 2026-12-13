"""Crateria Kihunter → Moat shinespark → West Ocean (K6).

V11 rows 134-136 use :func:`play_kihunter_spark_to_ws` (end of file): one
spark from the Kihunter corridor into the Wrecked Ship. The phases below are
the earlier Moat-only spark that V10 runs.

Natural source:``scratch/speed_with_spazer_human_end.state`` (or promoted
``scratch/post_kihunter_pre_moat_spark.state``) — Speed + HJ + Varia + PBs,
beams Charge+Wave+Ice+Spazer, standing in Crateria Kihunter ``0x948C``.

Also accepts **Moat standing** handoffs (e.g. human ``alpha_pb_to_moat`` end):
leave Moat → open Kihunter→Moat blue door (stay in room) → clear → left pin
→ same charge/store/spark as the product pin. Door must stay open for the
spark to pass x≈748; walking through the shell after open re-closes it.

Harness buttons (canonical — do not swap for VOD A/B labels):

* **B = dash / speed-charge**, **A = jump / shine-activate**, **DOWN = store**.
* Verified: ``RIGHT+B`` builds echoes; ``RIGHT+A`` does not. After store,
  ``RIGHT+B`` only walks while $0A68 drains.

Phases (bot / pure — verified hop path from pin):

1. **(Optional Moat)** leave left door → open Moat shell without entering.
2. **Clear** flying Kihunters so knockback cannot cancel store.
3. **Runway / pre-spark pin** — product left floor ~(39,139); full charge
   needs x≲100 so sc≥4 before the x555 trap.
4. **Charge** — grounded ``RIGHT+B`` to sc≥4 pose 9 (trench x≈503 y≈178 OK).
5. **Store** — DOWN from pose 9 arms $0A68. Do **not** store from spin
   pose 25/166 (DOWN crouches but wipes echoes without arming).
6. **Hop-unspin-activate** — stand → micro-run (leave crouch) →
   ``RIGHT+B+A`` spin over x555 → UP mid-air → horizontal spark pose 201
   into Moat at y≈115–122 → jam ~x475 → after spark dies, ``RIGHT+X``
   opens blue door into West Ocean ``0x93FE``.

A/B: ``scripts/probe/kpdr.py pure`` the Moat hop (pure residual purged after green).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from super_metroid.ram import ADDR_SHINESPARK_TIMER, SuperMetroidState
from super_metroid.routes.controller_common import (
    beam_door_exit,
    hold,
    is_morph,
    place_power_bomb,
    require_room,
    select_weapon,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.basic_moves import dismiss_item_box
from super_metroid.routes.skills.door_exit import beam_open_door
from super_metroid.routes.skills.knockback import escape_knockback_spin, is_knockback
from super_metroid.routes.skills.race import RolloutSession, race
from super_metroid.routes.skills import shinespark as spark
from super_metroid.routes.kpdr.wrecked_ship.west_ocean import finish_ocean_spark
from super_metroid.routes.skills.shinespark import ChargeMode

ROOM_KIHUNTER = 0x948C
ROOM_MOAT = 0x95FF
ROOM_WEST_OCEAN = 0x93FE

# Enemy table: 0x40-byte slots from $0F78 (low WRAM mirror).
_ENEMY_BASE = 0x0F78
_ENEMY_STRIDE = 0x40
_ENEMY_HP_OFF = 0x14
_ENEMY_X_OFF = 0x02
_ENEMY_Y_OFF = 0x06
_MAX_ENEMIES = 8
# Kihunters ~60 HP; ignore deep-pit / high-HP junk while clearing air.
_KIHUNTER_HP_MAX = 120

_CLEAR_BUDGET = 2400
_PIN_BUDGET = 700
_LEAVE_MOAT_BUDGET = 1500
_OPEN_MOAT_DOOR_SHOTS = 24
_CHARGE_BUDGET = 500
_STORE_FRAMES = 18
# Hop-unspin-activate band (verified pure from post_kihunter_pre_moat_spark)
_STAND_FRAMES = 4
_MICRO_RUN = 2
_HOP_FRAMES = 14
_UNSPIN_FRAMES = 3
_SPARK_ACTIVATE = 16
_SPARK_TRAVEL = 700
_SPARK_POSES = frozenset({199, 200, 201, 202})
# Product pre-spark pin ~(39,139). Must start charge left enough that sc≥4
# store lands ~x530 — not on the x555 trap (store-at-555 kills the hop).
_PRE_SPARK_PIN_X = (28, 50)
_PRE_SPARK_PIN_Y_MAX = 200


def _u16(ram, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def list_air_enemies(env) -> list[tuple[int, int, int, int, int]]:
    """Return ``(slot, x, y, hp, enemy_id)`` for living upper-room Kihunters.

    Super Metroid leaves stale HP in freed slots — **enemy id at +0x00 must be
    non-zero** or the slot is dead/garbage (was the stuck ``air_enemies=2`` bug).
    Kihunters are paired body/parts (``0xEABF`` / ``0xEAFF``); both count until
    their ids clear. Scisers in the pit (y large / high HP) are ignored.
    """
    ram = env.get_ram()
    out: list[tuple[int, int, int, int, int]] = []
    for i in range(_MAX_ENEMIES):
        base = _ENEMY_BASE + i * _ENEMY_STRIDE
        enemy_id = _u16(ram, base)  # +0x00 — 0 means free/dead slot
        if enemy_id == 0:
            continue
        hp = _u16(ram, base + _ENEMY_HP_OFF)
        if hp <= 0 or hp > _KIHUNTER_HP_MAX:
            continue
        x = _u16(ram, base + _ENEMY_X_OFF)
        y = _u16(ram, base + _ENEMY_Y_OFF)
        # Defeated Kihunter parts can retain HP at (0, 0). Scisers are in the pit.
        if (x == 0 and y == 0) or y > 350:
            continue
        out.append((i, x, y, hp, enemy_id))
    return out


def air_enemies_alive(env) -> bool:
    return bool(list_air_enemies(env))


def _session_env(session: ControllerSession):
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError("moat controller needs session.env for enemy scan")
    return env


# Crateria Kihunter doors (room is 3 screens wide; left = Tube, right = Moat).
# Human left-door entry ~x≤22; never hold LEFT inside the lip band.
_LEFT_DOOR_LIP_X = 80  # hard: steer RIGHT if x under this
_WALK_STOP_X = 180  # stop walking left; plant-fire from here
_RIGHT_DOOR_LIP_X = 720  # Moat door — only enter on purpose during spark
_FACING_LEFT = 8


def near_left_door(state: SuperMetroidState) -> bool:
    """True when Samus is on the Tube-door lip (must not hold LEFT)."""
    return (
        state.room_id == ROOM_KIHUNTER
        and state.samus_x < _LEFT_DOOR_LIP_X
        and state.samus_y < 250
    )


def near_right_door(state: SuperMetroidState) -> bool:
    """True when Samus is on the Moat-door lip."""
    return (
        state.room_id == ROOM_KIHUNTER
        and state.samus_x > _RIGHT_DOOR_LIP_X
        and state.samus_y < 250
    )


def avoid_kihunter_doors(
    session: ControllerSession,
    *,
    label: str,
    allow_right: bool = False,
) -> bool:
    """Hard door guard. Returns True if a steer frame was applied.

    Detects left Tube lip / right Moat lip by x-band (door shells sit at the
    room edges). Holding into a blue door walks through it — so clear/runway
    must never hold LEFT inside the left lip.
    """
    st = session.state
    if st.room_id != ROOM_KIHUNTER:
        return False
    if st.door_transition != 0:
        # Transition already started — idle; caller should treat as fail soon.
        hold(session, 1, reason=f"{label}_door_transition")
        return True
    if near_left_door(st):
        hold(session, 1, "RIGHT", reason=f"{label}_avoid_tube")
        return True
    if not allow_right and near_right_door(st):
        hold(session, 1, "LEFT", reason=f"{label}_avoid_moat")
        return True
    return False


def play_leave_moat_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Leave Moat ``0x95FF`` left door into Crateria Kihunter ``0x948C``.

    Human / natural handoffs often stand in Moat after walking in. Blue door
    needs LEFT+X pulse at the left lip (same pattern as other beam doors).
    Lands near the right lip of Kihunter ~(728,139).
    """
    require_room(session, ROOM_MOAT, "leave_moat")
    label = "leave_moat"
    for frame in range(_LEAVE_MOAT_BUDGET):
        st = session.state
        if (
            st.room_id == ROOM_KIHUNTER
            and st.game_state == 8
            and st.door_transition == 0
        ):
            return st
        if st.room_id == ROOM_MOAT:
            if st.samus_x < 100:
                if frame % 8 < 5:
                    hold(session, 1, "LEFT", "X", reason=f"{label}_door")
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_push")
            else:
                hold(session, 1, "LEFT", "B", reason=f"{label}_walk")
        else:
            hold(session, 1, reason=f"{label}_transition")
    raise TimeoutError(f"{label}: never reached Kihunter 0x948C: {session.state}")


def play_open_kihunter_moat_door(
    session: ControllerSession, *, shots: int = _OPEN_MOAT_DOOR_SHOTS
) -> SuperMetroidState:
    """Open the Kihunter→Moat blue door **without walking through**.

    Spark travel dies on a closed shell at x≈731; product pin already has the
    door open. After leave, open from the right lip, stay in ``0x948C`` — do
    **not** probe-enter Moat (re-entry re-closes the shell).
    """
    require_room(session, ROOM_KIHUNTER, "open_moat_door")
    select_weapon(session, 0)
    label = "open_moat_door"
    # Align off the transition lip (~640–680) so beams hit the shell.
    for _ in range(50):
        st = session.state
        if st.room_id != ROOM_KIHUNTER:
            raise TimeoutError(f"{label}: left Kihunter: {st}")
        if 640 <= st.samus_x <= 680:
            break
        hold(
            session,
            1,
            "LEFT" if st.samus_x > 680 else "RIGHT",
            reason=f"{label}_align",
        )
    hold(session, 12, "RIGHT", reason=f"{label}_face")
    hold(session, 8, reason=f"{label}_face_release")
    beam_open_door(
        session,
        label=label,
        shots=shots,
        shot_frames=2,
        fuse_frames=7,
    )
    # Abort if a shot pushed us into the transition — pull left, stay put.
    for _ in range(40):
        st = session.state
        if st.room_id == ROOM_KIHUNTER and st.door_transition == 0:
            if st.samus_x < 700:
                break
            hold(session, 1, "LEFT", reason=f"{label}_safe")
            continue
        if st.room_id == ROOM_MOAT or st.door_transition != 0:
            hold(session, 1, "LEFT", reason=f"{label}_abort_enter")
            if st.room_id == ROOM_MOAT and st.door_transition == 0:
                return play_leave_moat_to_kihunter(session)
    if session.state.room_id != ROOM_KIHUNTER:
        raise TimeoutError(f"{label}: not in Kihunter after open: {session.state}")
    return session.state


def play_kihunter_pre_spark_pin(session: ControllerSession) -> SuperMetroidState:
    """Plant on the product left charge pin ~(39,139), face RIGHT.

    Full-runway charge from mid-room (x≈140–200) only reaches sc=3 before the
    x555 trap. Product pure uses x≲100 so store lands ~x530 before the hop.
    """
    require_room(session, ROOM_KIHUNTER, "kihunter_pre_spark_pin")
    label = "kihunter_pre_spark_pin"
    lo, hi = _PRE_SPARK_PIN_X
    for _ in range(_PIN_BUDGET):
        st = session.state
        if st.room_id != ROOM_KIHUNTER:
            raise TimeoutError(f"{label}: left room: {st}")
        if st.door_transition != 0:
            hold(session, 1, "RIGHT", reason=f"{label}_door_trans")
            continue
        if is_knockback(st):
            escape_knockback_spin(
                session,
                prefer_dir="RIGHT",
                run_frames=4,
                spin_frames=12,
                label=label,
            )
            continue
        if (
            lo <= st.samus_x <= hi
            and st.samus_y <= _PRE_SPARK_PIN_Y_MAX
            and st.velocity_y == 0
        ):
            hold(session, 8, reason=f"{label}_settle")
            hold(session, 6, "RIGHT", reason=f"{label}_face")
            hold(session, 6, reason=f"{label}_face_settle")
            return session.state
        # Tube lip: never hold LEFT under x≈28 (walk through Tube).
        if st.samus_x < lo:
            hold(session, 1, "RIGHT", reason=f"{label}_too_left")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_left")
    raise TimeoutError(f"{label}: never reached left pin: {session.state}")


def play_clear_kihunter_room(session: ControllerSession) -> SuperMetroidState:
    """Clear flying Kihunters: walk LEFT and shoot. No chase / L-R thrash.

    Start is on the right (Moat door). Walk left while firing, then **plant**
    facing into the room (usually RIGHT — enemies are not in the Tube wall).
    Shoot only (no direction hold) so we never walk through doors.
    """
    require_room(session, ROOM_KIHUNTER, "kihunter_clear")
    select_weapon(session, 0)
    env = _session_env(session)
    label = "kihunter_clear"
    plant_face: str | None = None
    zero_streak = 0

    for frame in range(_CLEAR_BUDGET):
        st = session.state
        if st.room_id != ROOM_KIHUNTER:
            raise TimeoutError(
                f"{label}: left room 0x{st.room_id:04X} during clear "
                f"(Tube/Moat door — guard failed)"
            )
        if avoid_kihunter_doors(session, label=label, allow_right=False):
            plant_face = None
            continue

        if is_knockback(st):
            prefer = "RIGHT" if st.samus_x < _WALK_STOP_X else "LEFT"
            escape_knockback_spin(
                session,
                prefer_dir=prefer,
                run_frames=4,
                spin_frames=12,
                label=label,
                run_with=("B", "X"),
                spin_with=("B", "X"),
            )
            avoid_kihunter_doors(session, label=label, allow_right=False)
            continue

        enemies = list_air_enemies(env)
        if not enemies:
            zero_streak += 1
            hold(session, 1, reason=f"{label}_confirm")
            # Need a few clean frames — free slots can flicker.
            if zero_streak >= 20:
                return session.state
            continue
        zero_streak = 0

        # Plant zone: stand still, face toward remaining enemies, shoot only.
        if st.samus_x <= _WALK_STOP_X:
            # Enemies after a left walk are almost always to the RIGHT (in-room).
            # Shooting LEFT only hits the Tube wall — that was the "stuck glitching".
            mean_x = sum(e[1] for e in enemies) / len(enemies)
            want = "RIGHT" if mean_x >= st.samus_x - 8 else "LEFT"
            # Never hold toward Tube lip.
            if want == "LEFT" and st.samus_x < _LEFT_DOOR_LIP_X + 40:
                want = "RIGHT"
            if plant_face != want:
                hold(session, 2, want, reason=f"{label}_face")
                hold(session, 3, reason=f"{label}_face_release")
                plant_face = want
            pulse = frame % 32
            if pulse < 26:
                hold(session, 1, "X", reason=f"{label}_plant")
            else:
                hold(session, 1, reason=f"{label}_plant_rel")
            continue

        # Approach: walk left + shoot (still outside door lip).
        plant_face = None
        pulse = frame % 30
        if pulse < 24:
            hold(session, 1, "LEFT", "X", reason=f"{label}_walk_shot")
        elif pulse < 26:
            hold(session, 1, "LEFT", reason=f"{label}_release")
        else:
            hold(session, 1, "LEFT", "X", reason=f"{label}_walk_shot")

    raise TimeoutError(
        f"{label}: air enemies still alive after left-walk clear: "
        f"{list_air_enemies(env)} state={session.state}"
    )


def play_kihunter_charge_store(
    session: ControllerSession,
    *,
    charge_mode: ChargeMode = "full",
) -> SuperMetroidState:
    """Ground-charge Speed Booster and crouch-store.

    ``charge_mode``:
      * ``full`` — continuous RIGHT+B (classic long runway; product default).
      * ``short`` / ``stutter`` — magic-frame short charge (see
        :mod:`super_metroid.routes.skills.shinespark`); useful when the left
        runway is cramped. Mid-room x555 trap hop is only used in ``full``.
    """
    require_room(session, ROOM_KIHUNTER, "kihunter_charge")
    label = "kihunter_charge"

    if charge_mode in ("short", "stutter"):
        # Short charge needs a clear grounded stretch; knockback mid-plan fails
        # the plan — escape once then re-run the full short plan.
        for attempt in range(3):
            if is_knockback(session.state):
                hold(session, 20, reason=f"{label}_kb_idle")
                if is_knockback(session.state):
                    escape_knockback_spin(
                        session,
                        prefer_dir="LEFT",
                        run_frames=6,
                        spin_frames=14,
                        label=label,
                        run_with=("B",),
                        spin_with=("B", "A"),
                    )
            charge = spark.short_charge_until_boost(
                session,
                "RIGHT",
                stutter=(charge_mode == "stutter"),
                store_on_last=False,
                label=f"{label}_{charge_mode}",
            )
            st = session.state
            if st.room_id != ROOM_KIHUNTER:
                return st
            if charge.get("ok") and st.velocity_y == 0 and st.samus_y >= 170:
                for _ in range(_STORE_FRAMES):
                    hold(session, 1, "DOWN", reason=f"{label}_store")
                return session.state
            # Failed or bad y — step left and retry
            hold(session, 12, "LEFT", reason=f"{label}_retry_left")
        raise TimeoutError(
            f"{label}: short-charge store failed ({charge_mode}): "
            f"last={charge} state={session.state}"
        )

    for frame in range(_CHARGE_BUDGET):
        st = session.state
        if st.room_id != ROOM_KIHUNTER:
            return st
        if is_knockback(st):
            # Mid-room x≈555 trap: idle clear then step left and re-run.
            hold(session, 20, reason=f"{label}_kb_idle")
            if is_knockback(session.state):
                escape_knockback_spin(
                    session,
                    prefer_dir="LEFT",
                    run_frames=6,
                    spin_frames=14,
                    label=label,
                    run_with=("B",),
                    spin_with=("B", "A"),
                )
            continue

        # Store only on trench floor (y≥170). Elevated mid-path can hit sc≥4
        # around x≈460 y≈176; hop from there activates too high/low and jams
        # before the Moat door. Verified green band: store ~x503 y178 pose 9.
        if (
            st.speed_boosting
            and st.velocity_y == 0
            and st.pose not in (137, 138)
            and st.samus_y >= 170
        ):
            # Immediate crouch — do not keep holding RIGHT into the 555 trap.
            for _ in range(_STORE_FRAMES):
                hold(session, 1, "DOWN", reason=f"{label}_store")
            return session.state

        x = st.samus_x
        # Hop only the mid collision band; dash is B (not A).
        if 545 <= x <= 575 and st.velocity_y == 0:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_trap_hop")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")

    raise TimeoutError(
        f"{label}: no grounded speed store in {_CHARGE_BUDGET}f: {session.state}"
    )


def play_moat_shinespark(
    session: ControllerSession,
    *,
    skip_clear: bool = False,
    charge_mode: ChargeMode = "full",
    from_moat: bool | None = None,
    door_shots: int = _OPEN_MOAT_DOOR_SHOTS,
) -> SuperMetroidState:
    """Clear → charge-store → hop-unspin-activate → Moat → West Ocean.

    Store-first trench charge, then micro-run + spin hop over the x555 wall,
    UP mid-air (often arms pose 199), horizontal spark into Moat, then after
    spark dies at the ~x475 wall walk RIGHT+X to open the blue door.

    ``charge_mode`` defaults to continuous full run; ``short`` / ``stutter``
    use magic-frame short charge for tighter runways (see shinespark skill).

    When ``session`` is in Moat (or ``from_moat=True``), reuses leave + open
    door (stay) before clear — natural human Moat end → West Ocean.
    """
    st = session.state
    need_moat_setup = from_moat if from_moat is not None else st.room_id == ROOM_MOAT
    if need_moat_setup:
        if st.room_id == ROOM_MOAT:
            play_leave_moat_to_kihunter(session)
        require_room(session, ROOM_KIHUNTER, "moat_spark")
        # Open shell while still on the right lip; do not walk through.
        play_open_kihunter_moat_door(session, shots=door_shots)
    else:
        require_room(session, ROOM_KIHUNTER, "moat_spark")

    env = _session_env(session)
    if not skip_clear and air_enemies_alive(env):
        # Residual air after door-open beam spam: one RIGHT re-seed + retry.
        try:
            play_clear_kihunter_room(session)
        except TimeoutError:
            hold(session, 30, "RIGHT", reason="kihunter_clear_retry_right")
            play_clear_kihunter_room(session)
        if air_enemies_alive(env):
            hold(session, 40, "RIGHT", "X", reason="kihunter_clear_retry_shot")
            play_clear_kihunter_room(session)
    # Product left pin (x≲100) charges in place with pure RIGHT+B.
    # Mid-room uses pre-spark pin so sc≥4 before the x555 trap.
    st0 = session.state
    if not (
        st0.samus_x < 100
        and st0.samus_y <= _PRE_SPARK_PIN_Y_MAX
        and st0.velocity_y == 0
    ):
        play_kihunter_pre_spark_pin(session)
    play_kihunter_charge_store(session, charge_mode=charge_mode)

    label = "moat_spark"
    # Leave crouch-store (pose 39) — idle alone does not stand; need RIGHT+B.
    for _ in range(_STAND_FRAMES):
        hold(session, 1, reason=f"{label}_stand")
    for _ in range(_MICRO_RUN):
        hold(session, 1, "RIGHT", "B", reason=f"{label}_micro_run")
    # Spin over wall (continuous A while spinning does not early-activate
    # once standing pose 9; from crouch it would shine into the wall).
    for _ in range(_HOP_FRAMES):
        hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_hop")
    for _ in range(_UNSPIN_FRAMES):
        hold(session, 1, "UP", reason=f"{label}_unspin")

    # Activate / travel (UP may already have started windup pose 199).
    for _ in range(_SPARK_ACTIVATE):
        hold(session, 1, "RIGHT", "A", reason=f"{label}_activate")
        st = session.state
        if st.pose in _SPARK_POSES or st.room_id in (ROOM_MOAT, ROOM_WEST_OCEAN):
            break

    for frame in range(_SPARK_TRAVEL):
        st = session.state
        if st.room_id == ROOM_WEST_OCEAN and st.door_transition == 0 and st.game_state == 8:
            hold(session, 8, reason=f"{label}_west_settle")
            return session.state
        if st.room_id == ROOM_WEST_OCEAN:
            # Finish door transition
            hold(session, 1, "RIGHT", reason=f"{label}_west_trans")
            continue
        if st.room_id == ROOM_MOAT and st.pose not in _SPARK_POSES:
            # Spark died on mid-Moat wall (~x475) — open blue door + walk in.
            if frame % 8 < 5:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_door_open")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_door_walk")
            continue
        hold(session, 1, "RIGHT", "A", reason=f"{label}_travel")

    st = session.state
    if st.room_id == ROOM_WEST_OCEAN:
        return st
    raise TimeoutError(
        f"{label}: did not reach West Ocean 0x93FE "
        f"(room=0x{st.room_id:04X} xy=({st.samus_x},{st.samus_y}) "
        f"spark={st.shinespark_timer} sc={st.speed_counter}): {st}"
    )


def play_moat_cross(session: ControllerSession) -> SuperMetroidState:
    """Full Moat spark path from Kihunter **or** Moat standing handoff.

    Moat start: leave → open door (stay) → clear → left pin → spark
    (see :func:`play_moat_shinespark`). Kihunter start: clear → pin → spark.
    """
    st = session.state
    if st.room_id in (ROOM_KIHUNTER, ROOM_MOAT):
        return play_moat_shinespark(session)
    raise TimeoutError(
        f"moat_cross: expected Kihunter 0x948C or Moat 0x95FF, got 0x{st.room_id:04X}"
    )


def play_moat_stocked_cross(session: ControllerSession) -> SuperMetroidState:
    """Shorter beam volley before the existing guarded Kihunter clear."""
    label = "moat_stocked_cross"
    require_room(session, ROOM_MOAT, label)
    # Let the eastbound doorway carry move Samus clear of the door sill
    # before reversing. Already-planted entries do not need this coast.
    for _ in range(6):
        state = session.state
        if state.samus_x >= 52 or not (state.velocity_x or state.momentum_x):
            break
        hold(session, 1, reason=f"{label}_door_carry")
    return play_moat_shinespark(session, door_shots=10)


def play_moat_to_west_ocean(
    session: ControllerSession,
    *,
    charge_mode: ChargeMode = "full",
) -> SuperMetroidState:
    """Moat ``0x95FF`` (or Kihunter) → West Ocean via pure shinespark."""
    st = session.state
    if st.room_id not in (ROOM_KIHUNTER, ROOM_MOAT):
        raise TimeoutError(
            f"moat_to_west_ocean: expected Kihunter 0x948C or Moat 0x95FF, "
            f"got 0x{st.room_id:04X}"
        )
    return play_moat_shinespark(session, charge_mode=charge_mode)


# ---------------------------------------------------------------------------
# One spark from the Kihunter corridor to the Wrecked Ship (V11 rows 134-136)
# ---------------------------------------------------------------------------
# Climb the shaft, bomb the yellow Moat door, charge in the corridor while the
# fuse burns, carry the stored spark into the Moat, open its far door with a
# Missile and fly over the Missile tank and across West Ocean to the green door.


def _block(row: int, col: int, width: int) -> int:
    """``$7F`` level-data word of one block, as the beam search reads it."""
    return 0x10002 + 2 * (row * width + col)


# Shot blocks in the floor hole between the shaft and the corridor (48 wide).
_KIHUNTER_FLOOR_SHOTS = (_block(12, 23, 48), _block(13, 23, 48))
_CLIMB_GUIDE = (
    (378, 697), (385, 619), (395, 590), (390, 523), (400, 460), (385, 391),
    (362, 340), (370, 299), (386, 270), (386, 215), (400, 180), (450, 170),
)
_CLIMB_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
    "U+X", "U+A+X", "U+R+X", "U+L+X", "X",
)
# The Moat door opens only within about 245 px of the bomb (x >= 491).
_BOMB_LAY_X = 505
_BACK_GUIDE = (
    (527, 190), (480, 171), (440, 165), (400, 140), (360, 180), (300, 175),
    (240, 187), (170, 171), (140, 171),
)
_BACK_CHORDS = ("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X", "U")
_KIHUNTER_BODY_ID = 0xEABF
_CARRY_GUIDE = (
    (348, 190), (384, 150), (440, 175), (520, 180), (560, 150), (600, 135),
    (660, 120), (750, 125), (800, 125),
)
_CARRY_CHORDS = ("-", "R", "R+B", "R+B+A", "R+A")
# Idle frames after the Missile before the spark fires: sooner and the door is
# still shut on arrival, later and the Missile leaves the screen and dies. Only
# 21 has ever cleared, and only from about one door entry in ten (sub-pixel), so
# the search is wide in entries and narrow in delays.
_MOAT_DELAYS = (20, 21, 22)
_MOAT_FLIGHT_BUDGET = 150
_TURN_TAPS = (1, 2, 3, 4, 6)
_PLANT_FRAMES = tuple(range(17))


def play_kihunter_climb(session: ControllerSession) -> SuperMetroidState:
    """Searched shaft climb from the bottom door onto the corridor floor."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    require_room(session, ROOM_KIHUNTER, "kihunter_climb")
    return play_beam(
        session,
        BeamSpec(
            room=ROOM_KIHUNTER, guide=_CLIMB_GUIDE, chords=_CLIMB_CHORDS, goal="region",
            goal_x=(428, 530), goal_y=(120, 196), goal_grounded=True, chunk=3, width=360,
            per_cell=36, tube=80.0, speed_weight=6.0, max_frames=600, extra_frames=12,
            no_damage=True, smooth=True, max_drop=40, miss_cost=60.0, footing_quota=0.25,
            watch=tuple((word, 0x1000) for word in _KIHUNTER_FLOOR_SHOTS),
            reward=tuple((word, 0x1000, 0, 60.0) for word in _KIHUNTER_FLOOR_SHOTS),
        ),
        label="kihunter_climb",
    )


def lay_kihunter_door_bomb(session: ControllerSession) -> SuperMetroidState:
    """Run into range of the yellow Moat door, lay one Power Bomb and stand up."""
    label = "kihunter_door_bomb"
    require_room(session, ROOM_KIHUNTER, label)
    for _ in range(90):
        if session.state.samus_x >= _BOMB_LAY_X:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
    place_power_bomb(session, label=label, cancel_beam=False)
    for _ in range(24):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph")
    hold(session, 2, reason=f"{label}_stand")
    return session.state


def play_kihunter_walk_back(session: ControllerSession) -> SuperMetroidState:
    """Searched damage-free dash west to the runway, shooting the Kihunter there."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "kihunter_walk_back"
    require_room(session, ROOM_KIHUNTER, label)
    ram = session.env.get_ram()
    # Ice+Wave kills a Kihunter in one hit; the one over the runway would
    # otherwise meet Samus as she turns around.
    reward = tuple(
        (_ENEMY_BASE + i * _ENEMY_STRIDE + _ENEMY_HP_OFF, 1, 0, 90.0)
        for i in range(_MAX_ENEMIES)
        if _u16(ram, _ENEMY_BASE + i * _ENEMY_STRIDE) == _KIHUNTER_BODY_ID
        and _u16(ram, _ENEMY_BASE + i * _ENEMY_STRIDE + _ENEMY_X_OFF) < 300
    )
    return play_beam(
        session,
        BeamSpec(
            room=ROOM_KIHUNTER, guide=_BACK_GUIDE, chords=_BACK_CHORDS, goal="region",
            goal_x=(130, 150), goal_y=(150, 196), goal_grounded=True, chunk=3, width=240,
            per_cell=30, tube=70.0, speed_weight=8.0, max_frames=420, extra_frames=9,
            no_damage=True, smooth=True, watch=tuple((word, 1) for word, *_ in reward),
            reward=reward,
        ),
        label=label,
    )


def _turn_and_store(session: ControllerSession, job: tuple[int, int]) -> None:
    """Turn east for ``tap`` frames, stand ``plant`` more, short charge, crouch-store."""
    tap, plant = job
    label = "kihunter_short_store"
    energy = session.state.health
    hold(session, tap, "RIGHT", reason=f"{label}_turn")
    for _ in range(40):
        state = session.state
        if state.pose == 1 and not (state.velocity_x or state.momentum_x):
            break
        hold(session, 1, reason=f"{label}_plant")
    if plant:
        hold(session, plant, reason=f"{label}_phase")
    charge = spark.short_charge_until_boost(session, "RIGHT", label=label)
    if not charge.get("ok"):
        raise TimeoutError(f"{label}: no boost: {charge.get('error')} state={session.state}")
    store = spark.crouch_store(session, label=label)
    if not store.get("ok"):
        raise TimeoutError(f"{label}: store failed: {store.get('error')}")
    if session.state.health < energy:
        raise RuntimeError(f"{label}: took damage charging: {session.state}")


def play_kihunter_turn_and_store(session: ControllerSession) -> SuperMetroidState:
    """Turn east and short charge (about 210 px) into a crouch-stored spark.

    The boost counter only ticks when the run starts on the right phase of the
    standing animation, so the turn and plant lengths are raced from the live
    snapshot and the fastest damage-free store is played.
    """
    require_room(session, ROOM_KIHUNTER, "kihunter_short_store")
    jobs = [(tap, plant) for tap in _TURN_TAPS for plant in _PLANT_FRAMES]
    job, frames, clears = race(session, _turn_and_store, jobs, label="kihunter_short_store")
    print(
        f"[kihunter_short_store] {clears}/{len(jobs)} trials stored; turn {job[0]}f, "
        f"phase wait {job[1]}f, {frames}f",
        flush=True,
    )
    _turn_and_store(session, job)
    return session.state


def _through_door(session: ControllerSession, room: int, label: str) -> None:
    for frame in range(320):
        if frame < 4:
            hold(session, 1, "RIGHT", reason=f"{label}_door")
        else:
            hold(session, 1, reason=f"{label}_door")
        state = session.state
        if state.room_id == room and state.game_state == 8:
            return
    raise TimeoutError(f"{label}: no settle in 0x{room:04X}: {session.state}")


def _carry_and_fire(session: ControllerSession, carry: np.ndarray, delay: int) -> None:
    """Carry the stored spark through the Moat door, fire the door Missile, spark out."""
    label = "kihunter_spark_moat"
    for action in carry:
        session.step(action, label)
    _through_door(session, ROOM_MOAT, label)
    hold(session, 2, "R", "X", reason=f"{label}_missile")  # aim-up press also arms
    hold(session, delay, reason=f"{label}_windup")
    for _ in range(_MOAT_FLIGHT_BUDGET):
        if session.state.room_id == ROOM_WEST_OCEAN:
            break
        hold(session, 1, "RIGHT", "A", reason=f"{label}_fly")
    else:
        raise TimeoutError(f"{label}: spark never left the Moat: {session.state}")
    for _ in range(320):
        if session.state.game_state == 8:
            return
        hold(session, 1, "RIGHT", reason=f"{label}_ocean_door")
    raise TimeoutError(f"{label}: no settle in West Ocean: {session.state}")


def _carry_job(session: ControllerSession, job: tuple[np.ndarray, int]) -> None:
    _carry_and_fire(session, *job)


def play_kihunter_spark_through_moat(session: ControllerSession) -> SuperMetroidState:
    """From the fresh crouch-store: search the carry and the Moat shot, then fly out.

    The carry search offers several airborne door entries; worker emulators try
    every entry against every firing delay and the fastest one that reaches West
    Ocean still sparking is played.
    """
    from super_metroid.routes.skills.beam import BeamSpec, beam_search

    label = "kihunter_spark_carry"
    require_room(session, ROOM_KIHUNTER, label)
    if session.state.missiles < 1:
        raise RuntimeError(f"{label}: the Moat door needs one Missile")
    # Stand and pick Missiles while crouched; neither moves Samus.
    for buttons in (("UP", "Y"), ("UP",), ("UP", "SELECT"), ("UP",)):
        hold(session, 1, *buttons, reason=label)
    if session.state.selected_item != 1:
        raise RuntimeError(f"{label}: Missiles not selected: {session.state}")
    hold(session, 3, "RIGHT", "B", reason=label)
    start = session.env.em.get_state()
    hits = beam_search(
        start,
        BeamSpec(
            room=ROOM_KIHUNTER, guide=_CARRY_GUIDE, chords=_CARRY_CHORDS, goal="door",
            goal_x=(720, 768), goal_y=(80, 124), chunk=3, width=500, per_cell=50,
            tube=90.0, speed_weight=8.0, no_damage=True, max_frames=178, extra_frames=45,
            watch=((ADDR_SHINESPARK_TIMER, 12),),
        ),
        keep=1500,
        log=lambda line: print(f"[{label}]{line}", flush=True),
    )
    if not hits:
        raise TimeoutError(f"{label}: stored spark never reached the Moat door: {session.state}")
    entries: dict[tuple[float, float, int, int], Any] = {}
    for hit in hits:  # fastest first, so each door entry keeps its quickest carry
        f = hit.features
        entries.setdefault((f["x"], f["y"], f["vdir"], f["pose"]), hit)
    jobs = [(hit.actions, delay) for hit in entries.values() for delay in _MOAT_DELAYS]
    (carry, delay), frames, clears = race(session, _carry_job, jobs, label=label)
    print(
        f"[{label}] {clears}/{len(jobs)} trials through; carry {len(carry)}f, "
        f"door wait {delay}f, {frames}f to West Ocean",
        flush=True,
    )
    _carry_and_fire(session, carry, delay)
    return session.state


def play_kihunter_spark_to_ws(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter bottom door to the Wrecked Ship Entrance on one shinespark.

    Needs one Power Bomb (Moat door), one Missile (West Ocean door) and one
    Super (Wrecked Ship door).
    """
    label = "kihunter_spark_to_ws"
    require_room(session, ROOM_KIHUNTER, label)
    state = session.state
    if min(state.power_bombs, state.missiles, state.super_missiles) < 1:
        raise RuntimeError(f"{label}: needs a Power Bomb, a Missile and a Super: {state}")
    marks = [session.frame]
    for play in (
        play_kihunter_climb,
        lay_kihunter_door_bomb,
        play_kihunter_walk_back,
        play_kihunter_turn_and_store,
        play_kihunter_spark_through_moat,
        finish_ocean_spark,
    ):
        play(session)
        marks.append(session.frame)
    climb, bomb, back, store, moat, ocean = (b - a for a, b in zip(marks, marks[1:]))
    print(
        f"[{label}] climb {climb}f, bomb {bomb}f, walk back {back}f, charge {store}f, "
        f"moat {moat}f, ocean {ocean}f",
        flush=True,
    )
    return session.state


def _prkd_moat_missile(session: ControllerSession, run: int, back: int = 0) -> bool:
    label = "prkd_moat_missile"
    capacity = session.state.max_missiles
    if back > 0:
        hold(session, back, "LEFT", "B", reason=f"{label}_back")
    launch = hold(session, run, "RIGHT", "B", reason=f"{label}_run")
    if launch.samus_x > 68 or launch.vertical_direction != 0:
        return False
    for _ in range(90):
        state = hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_jump")
        if state.max_missiles == capacity + 5:
            return True
        if state.samus_y >= 190 or state.samus_x >= 250:
            break
    return False


def _prkd_moat_cwj(session: ControllerSession, coast: int) -> bool:
    """Test a fresh Jump press while the pedestal is in wall-jump range."""
    label = "prkd_moat_cwj"
    hold(session, coast, "RIGHT", reason=f"{label}_coast")
    state = hold(session, 1, "RIGHT", "A", reason=f"{label}_kick")
    if state.pose != 0x83:  # facing-right wall-jump animation
        return False
    for _ in range(90):
        if state.samus_x >= 415:
            return state.samus_y <= 139
        if state.samus_y >= 190:
            break
        state = hold(session, 1, "RIGHT", "A", reason=f"{label}_flight")
    return False


def _find_prkd_moat_jumps(
    session: ControllerSession, *, max_run: int = 18
) -> tuple[int, int] | None:
    env = session.env
    entry = env.em.get_state()
    best: tuple[int, int, int] | None = None
    try:
        for run in range(max_run):
            env.em.set_state(entry)
            env.data.update_ram()
            trial = RolloutSession(env)
            if not _prkd_moat_missile(trial, run):
                continue
            f_msl = trial.frame
            if best is not None and f_msl >= best[0]:
                continue
            # The Missile box freezes the approach pose and speed. Resume the
            # same spin to pass the pedestal, then press Jump without turning.
            dismiss_item_box(trial, buttons=("Y",), label="prkd_moat_trial")
            pickup = env.em.get_state()
            for coast in range(9):
                env.em.set_state(pickup)
                env.data.update_ram()
                if _prkd_moat_cwj(RolloutSession(env), coast):
                    cand = (f_msl + coast, run, coast)
                    if best is None or cand < best:
                        best = cand
                    break
    finally:
        env.em.set_state(entry)
        env.data.update_ram()
    return (best[1], best[2]) if best is not None else None


def play_prkd_moat_to_west_ocean(session: ControllerSession) -> SuperMetroidState:
    """Carry door speed to the Moat Missile, CWJ east, and beam-search the door exit.

    When entry speed is lost (e.g. non-zero idle entry offsets), backs up to the
    west ledge edge (x<=38) and searches a longer run-up for the same Missile + CWJ.
    """
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps

    label = "prkd_moat"
    require_room(session, ROOM_MOAT, label)
    energy = session.state.health
    found = _find_prkd_moat_jumps(session)
    if found is None:
        # Standing / slowed entry lost door speed on the 31px west ledge: step back
        # into Kihunter, stay on the y=139 door ledge, and dash back through at speed.
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
        play_leave_moat_to_kihunter(session)
        for _ in range(14):
            if session.state.samus_x <= 700:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_kihunter_back")
        for f in range(260):
            st = session.state
            if st.room_id == ROOM_MOAT and st.game_state == 8 and st.door_transition == 0:
                break
            if st.room_id == ROOM_KIHUNTER and st.game_state == 8:
                if f < 4 or f % 8 == 0:
                    hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_reenter_shoot")
                else:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_reenter_run")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_reenter_trans")
        found = _find_prkd_moat_jumps(session)
    if found is None:
        raise TimeoutError(f"{label}: no Missile + CWJ jump from {session.state}")
    run, coast = found
    if not _prkd_moat_missile(session, run):
        raise RuntimeError(f"{label}: live jump missed the Missile: {session.state}")
    dismiss_item_box(session, buttons=("Y",), label=label)
    hold(session, coast, "RIGHT", reason=f"{label}_coast")
    kick = hold(session, 1, "RIGHT", "A", reason=f"{label}_kick")
    if kick.pose != 0x83:
        raise RuntimeError(f"{label}: live wall jump missed kick pose: {kick}")
    hold(session, 14, "RIGHT", "A", reason=f"{label}_rise")
    print(f"[{label}] run-up {run}f, post-pickup coast {coast}f", flush=True)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_MOAT,
            guide=(here, (360, 105), (430, 139), (500, 139)),
            chords=with_pumps(("R+A", "R+B", "R+B+A", "R", "R+B+X", "R+A+X", "R+X")),
            goal="door",
            goal_x=(470, 512),
            goal_y=(100, 165),
            chunk=2,
            width=180,
            per_cell=30,
            tube=110.0,
            speed_weight=8.0,
            no_damage=True,
            max_frames=120,
            extra_frames=6,
            watch=((0x0CCE, 1),),
        ),
        label=f"{label}_door",
    )
    leave = wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=320, label=label)
    if leave.health < energy or leave.game_state != 8 or leave.door_transition:
        raise RuntimeError(f"{label}: damaged or unsettled West Ocean arrival: {leave}")
    return leave


__all__ = [
    "ROOM_KIHUNTER",
    "ROOM_MOAT",
    "ROOM_WEST_OCEAN",
    "air_enemies_alive",
    "avoid_kihunter_doors",
    "list_air_enemies",
    "near_left_door",
    "near_right_door",
    "play_clear_kihunter_room",
    "lay_kihunter_door_bomb",
    "play_kihunter_charge_store",
    "play_kihunter_climb",
    "play_kihunter_spark_through_moat",
    "play_kihunter_spark_to_ws",
    "play_kihunter_turn_and_store",
    "play_kihunter_walk_back",
    "play_kihunter_pre_spark_pin",
    "play_leave_moat_to_kihunter",
    "play_moat_cross",
    "play_moat_shinespark",
    "play_moat_to_west_ocean",
    "play_open_kihunter_moat_door",
    "play_prkd_moat_to_west_ocean",
]
