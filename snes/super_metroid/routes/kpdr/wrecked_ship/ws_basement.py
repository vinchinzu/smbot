"""Wrecked Ship Basement → Phantoon's Room (rr-cjpp).

Unpowered hallway. Map station LEFT is dead — skip. Walk RIGHT. Bomb the
morph-tunnel obstruction (X while morph). Unmorph. Super the Gadora eye,
then the remaining blue shell. Enter ``0xCD13`` and settle. Do not fight.
"""

from __future__ import annotations

from super_metroid.plm import ADDR_PLM_ID, ADDR_PLM_INST, N_PLMS, snapshot_plms
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    ensure_morph,
    hold,
    is_morph,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.room_ids import (
    ROOM_PHANTOON,
    ROOM_WS_BASEMENT,
    ROOM_WS_MAIN,
    ROOM_WS_MAP,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

WEAPON_SUPER = 2
WEAPON_MISSILE = 1

_GADORA = 0xDB56
_GADORA_OPEN = 0xD846
_GADORA_DEFEATED = frozenset({0xD8D7, 0xD8DB, 0xC4B8})

# Pin lands on the center platform ~(657,91) p165 after a few idle frames.
# Floor standing ~y=187; morph ~y=201. Map door is far left.
# Bomb-block stall in the morph tunnel ~x=1051. Eye alcove x≳1160.
WS_BASEMENT_FLOOR_Y = 170
WS_BASEMENT_MORPH_X_MIN = 930
WS_BASEMENT_BOMB_X_MIN = 1000
WS_BASEMENT_ALCOVE_X = 1160
WS_BASEMENT_MAP_X = 80
_FALLING_POSES = frozenset({23, 24, 25, 26})
_STAND_POSES = frozenset({1, 2, 9, 10})
_RUN_BUDGET = 420
_BOMB_CYCLES = 6
_EYE_BUDGET = 900
_SETTLE = 200


def ws_basement_phantoon_settled(state: SuperMetroidState) -> bool:
    """Ordinary Phantoon-room handoff: ``0xCD13`` gs=8 door_transition=0."""
    return (
        int(state.room_id) == ROOM_PHANTOON
        and int(state.game_state) == 8
        and int(state.door_transition) == 0
    )


def at_ws_basement_bomb_blocks(state: SuperMetroidState) -> bool:
    """True in the morph-tunnel bomb-block stall of unpowered Basement."""
    return (
        int(state.room_id) == ROOM_WS_BASEMENT
        and int(state.samus_x) >= WS_BASEMENT_BOMB_X_MIN
        and int(state.samus_y) >= WS_BASEMENT_FLOOR_Y
    )


def at_ws_basement_eye_seat(state: SuperMetroidState) -> bool:
    """True in the Gadora alcove (past the morph tunnel) of Basement."""
    return (
        int(state.room_id) == ROOM_WS_BASEMENT
        and int(state.samus_x) >= WS_BASEMENT_ALCOVE_X
        and int(state.samus_y) >= WS_BASEMENT_FLOOR_Y - 40
    )


def _guard(session: ControllerSession, label: str) -> None:
    room = int(session.state.room_id)
    if room == ROOM_PHANTOON:
        return
    if room == ROOM_WS_MAP:
        raise TimeoutError(f"{label}: entered map 0xCCCB: {session.state}")
    if room == ROOM_WS_MAIN:
        raise TimeoutError(f"{label}: back to Main Shaft 0xCAF6: {session.state}")
    if room != ROOM_WS_BASEMENT:
        raise TimeoutError(
            f"{label}: left Basement into 0x{room:04X}: {session.state}"
        )
    if int(session.state.samus_x) < WS_BASEMENT_MAP_X:
        raise TimeoutError(f"{label}: walked into left map door: {session.state}")


def _land(session: ControllerSession, label: str) -> None:
    """Idle out of pose-24 fall onto the center platform (or floor)."""
    for _ in range(80):
        st = session.state
        _guard(session, label)
        pose = int(st.pose)
        if (
            pose not in _FALLING_POSES
            and int(st.velocity_y) == 0
            and not is_knockback(st)
        ):
            return
        hold(session, 1, reason=f"{label}_land")


def _kb(session: ControllerSession, label: str) -> None:
    escape_knockback_spin(
        session,
        prefer_dir="RIGHT",
        run_frames=6,
        spin_frames=24,
        label=label,
        stop_room_id=ROOM_PHANTOON,
    )


def _run_to_morph_seat(session: ControllerSession, label: str) -> None:
    """Turn RIGHT, drop off the platform, tank Coverns, stop on the floor."""
    hold(session, 12, "RIGHT", reason=f"{label}_turn")
    for _ in range(_RUN_BUDGET):
        st = session.state
        _guard(session, label)
        if int(st.room_id) == ROOM_PHANTOON:
            return
        if is_knockback(st):
            _kb(session, f"{label}_run_kb")
            continue
        x = int(st.samus_x)
        y = int(st.samus_y)
        if (
            y >= WS_BASEMENT_FLOOR_Y
            and x >= WS_BASEMENT_MORPH_X_MIN
            and int(st.velocity_y) == 0
            and not is_morph(int(st.pose))
        ):
            return
        hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
    raise TimeoutError(f"{label}: did not reach morph-tunnel floor: {session.state}")


def _bomb_tunnel(session: ControllerSession, label: str) -> None:
    """Morph-roll RIGHT; bomb (X) at the tunnel stall; reach the eye alcove."""
    if int(session.state.room_id) == ROOM_PHANTOON:
        return
    ensure_morph(session)
    for _cycle in range(_BOMB_CYCLES):
        st = session.state
        _guard(session, label)
        if int(st.room_id) == ROOM_PHANTOON:
            return
        if int(st.samus_x) >= WS_BASEMENT_ALCOVE_X:
            return
        prev = int(st.samus_x)
        stall = 0
        rolled = False
        for _ in range(160):
            st = session.state
            _guard(session, label)
            if int(st.room_id) == ROOM_PHANTOON:
                return
            if int(st.samus_x) >= WS_BASEMENT_ALCOVE_X:
                return
            if is_knockback(st):
                _kb(session, f"{label}_roll_kb")
                stall = 0
                continue
            if not is_morph(int(st.pose)):
                ensure_morph(session)
            hold(session, 1, "RIGHT", reason=f"{label}_roll")
            rolled = True
            x = int(session.state.samus_x)
            stall = stall + 1 if abs(x - prev) < 2 else 0
            prev = x
            if stall >= 16:
                # Morph bombs are X, not A.
                hold(session, 3, "X", reason=f"{label}_bomb")
                hold(session, 80, reason=f"{label}_boom")
                break
        else:
            if rolled and int(session.state.samus_x) >= WS_BASEMENT_ALCOVE_X:
                return
            break
    if int(session.state.room_id) == ROOM_PHANTOON:
        return
    if int(session.state.samus_x) < WS_BASEMENT_ALCOVE_X:
        raise TimeoutError(
            f"{label}: morph tunnel did not reach alcove: {session.state}"
        )


def _super_eye_door(session: ControllerSession, label: str) -> None:
    """Super the Gadora (eye-open cycle), then the remaining blue shell."""
    if int(session.state.room_id) == ROOM_PHANTOON:
        return
    unmorph(session)
    select_weapon(session, WEAPON_SUPER)
    for frame in range(_EYE_BUDGET):
        st = session.state
        _guard(session, label)
        if int(st.room_id) == ROOM_PHANTOON:
            return
        if is_knockback(st):
            _kb(session, f"{label}_eye_kb")
            continue
        if is_morph(int(st.pose)):
            unmorph(session)
            continue
        phase = frame % 28
        if phase < 4:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_super")
        elif phase >= 16:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_spin")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
    if int(session.state.room_id) != ROOM_PHANTOON:
        raise TimeoutError(f"{label}: Gadora / blue door missed: {session.state}")


def play_ws_basement_to_phantoon(session: ControllerSession) -> SuperMetroidState:
    """Unpowered basement hallway. Map station LEFT is dead — skip. Walk RIGHT.

    Bomb the morph-tunnel obstruction (X while morph; morph bombs are X, not A).
    Unmorph. Gadora eye door: Super Missile (already selected) or 3 missiles
    while the eye is open. The Gadora leaves a blue shell — shoot and walk
    through. Enter Phantoon ``0xCD13``. Coverns possible; tank. Do not fight
    Phantoon this card.

    https://wiki.supermetroid.run/Wrecked_Ship_Basement

    Source: ``scratch/post_ws_main_to_basement.state`` ``0xCC6F`` ~(657,92)
    p24 gs=8 (still falling, facing left). Lands ordinary ``gs=8``.
    """
    label = "ws_basement_to_phantoon"
    if ws_basement_phantoon_settled(session.state):
        return session.state
    require_room(session, ROOM_WS_BASEMENT, label)
    _land(session, label)
    _run_to_morph_seat(session, label)
    _bomb_tunnel(session, label)
    _super_eye_door(session, label)
    return wait_ordinary_room(
        session, ROOM_PHANTOON, settle_frames=_SETTLE, label=label
    )


def _gadora_ledge(session: ControllerSession, label: str) -> None:
    """Roll under the low ceiling before unmorphing beside the eye ledge."""
    for _ in range(40):
        _guard(session, label)
        if session.state.samus_x >= 1186:
            hold(session, 1, "UP", "RIGHT", reason=f"{label}_unmorph_approach")
            hold(session, 2, "UP", reason=f"{label}_unmorph")
            hold(session, 10, reason=f"{label}_unmorph_settle")
            return
        hold(session, 1, "RIGHT", reason=f"{label}_roll_to_ledge")
    raise TimeoutError(f"{label}: failed to reach the eye ledge")


def _shoot_gadora(session: ControllerSession, weapon: int, label: str) -> None:
    """Send shots at the live open eye from a jump, then crouch under its fire."""
    env = session.env
    slot = next((p["i"] for p in snapshot_plms(env.get_ram()) if p["id"] == _GADORA), None)
    if slot is None:
        raise RuntimeError(f"{label}: missing Gadora PLM")
    select_weapon(session, weapon)
    slot_offset = 2 * slot
    ammo = "missiles" if weapon == WEAPON_MISSILE else "super_missiles"
    allowed_shots = 3 if weapon == WEAPON_MISSILE else 1
    initial_ammo = getattr(session.state, ammo)
    last_shot = -50
    jump_at = -30
    for frame in range(600):
        state = session.state
        _guard(session, label)
        header = read_wram_u16(env, ADDR_PLM_ID + slot_offset)
        instruction = read_wram_u16(env, ADDR_PLM_INST + slot_offset)
        if header != _GADORA or instruction in _GADORA_DEFEATED:
            return
        if initial_ammo - getattr(state, ammo) >= allowed_shots and frame - last_shot >= 16:
            raise RuntimeError(f"{label}: Gadora still alive after {allowed_shots} shots")
        opened = instruction == _GADORA_OPEN
        x, y = state.samus_x, state.samus_y
        if opened and x >= 1195 and 119 <= y <= 136 and frame - last_shot >= 16:
            hold(session, 1, "X", reason=f"{label}_shoot_open_eye")
            last_shot = frame
            continue
        grounded = state.vertical_direction == 0 and state.velocity_y == 0
        if grounded and x >= 1184 and (y > 155 or opened) and frame - jump_at > 25:
            jump_at = frame
        keys = ("A",) if frame - jump_at < 16 else ()
        if x < 1212:
            keys += ("RIGHT",)
        if not keys and grounded and not opened:
            keys = ("DOWN",)
        hold(session, 1, *keys, reason=f"{label}_align_eye")
    raise TimeoutError(f"{label}: Gadora did not open within the jump budget")


def play_ws_basement_stocked_arrival(
    session: ControllerSession, *, weapon: int | None = None
) -> SuperMetroidState:
    """Keep a Super when possible and use regular bombs and a beam on the shell."""
    label = "ws_basement_stocked_arrival"
    require_room(session, ROOM_WS_BASEMENT, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: Basement entry must have settled")
    if weapon is None:
        weapon = WEAPON_SUPER if state.super_missiles >= 2 else WEAPON_MISSILE
    if weapon not in (WEAPON_MISSILE, WEAPON_SUPER):
        raise ValueError(f"{label}: invalid eye-door weapon {weapon}")
    if (weapon == WEAPON_MISSILE and state.missiles < 3) or (
        weapon == WEAPON_SUPER and state.super_missiles < 1
    ):
        raise RuntimeError(f"{label}: insufficient Gadora ammo")
    _land(session, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_select_regular_bombs")
    _run_to_morph_seat(session, label)
    _bomb_tunnel(session, label)
    _gadora_ledge(session, label)
    _shoot_gadora(session, weapon, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_select_beam")
    for frame in range(400):
        state = session.state
        _guard(session, label)
        if ws_basement_phantoon_settled(state):
            return state
        if state.room_id == ROOM_PHANTOON or state.game_state != 8:
            hold(session, 1, reason=f"{label}_settle")
            continue
        keys = ("RIGHT",)
        if state.samus_x < 1239 and frame % 38 < 24:
            keys += ("A",)
        if frame % 8 == 0:
            keys += ("X",)
        hold(session, 1, *keys, reason=f"{label}_blue_shell")
    raise TimeoutError(f"{label}: did not reach settled Phantoon entry")


def _blue_shell_exit_masks(
    env: object, start: bytes, door_off: int
) -> tuple[bool, list[int], int]:
    """Simulate blue-shell exit from ``start`` and check Phantoon Round-1 wait (60=fast)."""
    from super_metroid.routes.skills.beam import _wram

    _CANCEL, _RIGHT, _JUMP, _FIRE = 2, 128, 256, 512
    env.em.set_state(start)
    seq: list[int] = []
    entered = False
    for f in range(420):
        ram = _wram(env)
        rm = int(ram[0x79B]) | (int(ram[0x79C]) << 8)
        gs = int(ram[0x998])
        dt = int(ram[0x797]) | (int(ram[0x798]) << 8)
        if rm == ROOM_PHANTOON and gs == 8 and dt == 0:
            entered = True
            break
        if rm == ROOM_PHANTOON or gs != 8:
            mask = 0
        else:
            sel = int(ram[0x9D2])
            x = int(ram[0xAF6]) | (int(ram[0xAF7]) << 8)
            mask = _RIGHT
            if sel != 0:
                mask |= _CANCEL
            if x < 1239 and f % 34 < 22:
                mask |= _JUMP
            if f >= door_off and (f - door_off) % 6 == 0:
                mask |= _FIRE
        env.em.step_mask(mask)
        seq.append(mask)
    if not entered:
        return False, seq, 720
    # Peek Phantoon Round-1 figure-8 wait ($0FE8 on first $D5E7) in the worker core.
    wait = 720
    for _ in range(900):
        env.em.step_mask(0)
        ram = _wram(env)
        if (int(ram[0xFB2]) | (int(ram[0xFB3]) << 8)) == 0xD5E7:
            wait = int(ram[0xFE8]) | (int(ram[0xFE9]) << 8)
            break
    return True, seq, wait


def _blue_shell_worker(job: tuple[bytes, int]) -> tuple[int, bool, list[int], int]:
    from retro_harness.fastcore.pool import worker_env

    start, door_off = job
    ok, seq, wait = _blue_shell_exit_masks(worker_env(), start, door_off)
    return door_off, ok, seq, wait


def play_ws_basement_fast_entry(
    session: ControllerSession, *, weapon: int | None = None
) -> SuperMetroidState:
    """Fast searched Basement tunnel + Gadora + Fast-R1 Phantoon door alignment.

    Replaces the 1,024f scripted arrival with a ~292f searched bomb-tunnel leg,
    1-frame-clean Gadora shot timing (keeping ``S=1`` for Phantoon unless
    ``S >= 2``), and a read-only lookahead over legal blue-shell shot timings
    (0..9f) to pick the fastest exit that lands Phantoon Round 1 on Fast (60f).
    """
    from dataclasses import replace

    import numpy as np

    from super_metroid.dev.common import make_search_env, state_backend
    from super_metroid.routes.kpdr.wrecked_ship.gravity_run import _BOMB_WATCH, _blocks
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "ws_basement_fast_entry"
    require_room(session, ROOM_WS_BASEMENT, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: Basement entry must have settled")
    if weapon is None:
        weapon = WEAPON_SUPER if state.super_missiles >= 2 else WEAPON_MISSILE
    if weapon not in (WEAPON_MISSILE, WEAPON_SUPER):
        raise ValueError(f"{label}: invalid eye-door weapon {weapon}")
    if (weapon == WEAPON_MISSILE and state.missiles < 3) or (
        weapon == WEAPON_SUPER and state.super_missiles < 1
    ):
        raise RuntimeError(f"{label}: insufficient Gadora ammo")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_select_regular_bombs")

    tunnel_watch, tunnel_open = _blocks(80, ((66, 12),), 80.0)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    spec = BeamSpec(
        room=ROOM_WS_BASEMENT,
        guide=(
            here, (730, 120), (800, 187), (900, 187), (970, 201),
            (1030, 201), (1080, 201), (1140, 201), (1192, 201),
        ),
        chords=("-", "R", "R+B", "R+A", "R+A+B", "D", "D+R", "X", "R+X", "A", "U", "L"),
        goal_x=(1188, 1225),
        goal_y=(170, 210),
        chunk=3,
        width=192,
        per_cell=64,
        tube=72.0,
        max_frames=380,
        max_damage=0,
        watch=_BOMB_WATCH + tunnel_watch,
        reward=tunnel_open + ((0x0B6E, 8, 131, 40.0),),
        smooth=True,
        max_drop=96,
    )
    play_beam(session, spec, label=f"{label}_tunnel")

    # Unmorph cleanly while pre-selecting the Gadora weapon.
    for step_i in range(25):
        st = session.state
        if int(st.pose) in (1, 2, 9, 10, 137, 138):
            break
        keys: list[str] = ["UP"] if step_i % 2 == 0 else []
        if int(st.selected_item) != weapon and step_i % 2 == 1:
            keys.append("SELECT" if int(st.selected_item) < weapon else "Y")
        hold(session, 1, *keys, reason=f"{label}_unmorph")

    # Shoot Gadora eye cleanly (zero damage, minimum eye cycles).
    env = session.env
    slot = next((p["i"] for p in snapshot_plms(env.get_ram()) if p["id"] == _GADORA), None)
    if slot is None:
        raise RuntimeError(f"{label}: missing Gadora PLM")
    slot_offset = 2 * slot
    last_shot = -50
    jump_start = -50
    prev_a = False
    for frame in range(360):
        st = session.state
        _guard(session, label)
        hid = read_wram_u16(env, ADDR_PLM_ID + slot_offset)
        inst = read_wram_u16(env, ADDR_PLM_INST + slot_offset)
        if hid != _GADORA or inst in _GADORA_DEFEATED:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        grounded = st.vertical_direction == 0 and st.velocity_y == 0
        sel = int(st.selected_item)
        cd = read_wram_u16(env, 0x0CCC) & 0xFF
        keys = []
        if sel != weapon and frame % 2 == 0:
            keys.append("SELECT" if sel < weapon else "Y")
        if x < 1212:
            keys.extend(("RIGHT", "B"))
        if grounded and (y > 155 or (inst == _GADORA_OPEN and y > 134)) and not prev_a:
            jump_start = frame
        if 0 <= frame - jump_start < 18:
            keys.append("A")
        if (
            inst == _GADORA_OPEN
            and 115 <= y <= 136
            and x >= 1195
            and cd == 0
            and sel == weapon
            and frame - last_shot >= 10
        ):
            keys.append("X")
            last_shot = frame
        prev_a = "A" in keys
        hold(session, 1, *keys, reason=f"{label}_gadora")
    else:
        raise TimeoutError(f"{label}: Gadora did not open within budget")

    # Pick the fastest legal blue-shell shot offset (0..9f) that aligns Phantoon R1 to Fast (60f).
    # Run in worker processes (never instantiate a second fastcore env in the live process).
    live_snap = env.em.get_state()
    if state_backend(live_snap) == "snes9x":
        from retro_harness.fastcore.pool import get_pool
        from super_metroid.dev.common import SearchEnvFactory, rollout_jobs

        n_jobs = rollout_jobs("snes9x", 0)
        pool, owned = get_pool(("snes9x", True), n_jobs, SearchEnvFactory("snes9x", skip_dsp=True))
        best_choice: tuple[tuple[int, int], int, list[int]] | None = None
        try:
            results = pool.map(_blue_shell_worker, [(live_snap, off) for off in range(10)], chunksize=1)
            for off, ok, seq, r1_wait in results:
                if not ok:
                    continue
                rank = (r1_wait, len(seq))
                if best_choice is None or rank < best_choice[0]:
                    best_choice = (rank, off, seq)
        finally:
            if owned:
                pool.terminate()
                pool.join()
        if best_choice is not None:
            (r1_wait, n_f), off, seq = best_choice
            print(
                f"[{label}] blue-shell off={off} ({n_f}f) -> Phantoon R1 wait={r1_wait}f",
                flush=True,
            )
            arr = ((np.asarray(seq)[:, None] >> np.arange(12)) & 1).astype(np.int8)
            for row in arr:
                session.step(row, f"{label}_door")
            if ws_basement_phantoon_settled(session.state):
                return session.state

    # Fallback direct blue-shell exit.
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_select_beam")
    for frame in range(420):
        st = session.state
        _guard(session, label)
        if ws_basement_phantoon_settled(st):
            return st
        if st.room_id == ROOM_PHANTOON or st.game_state != 8:
            hold(session, 1, reason=f"{label}_settle")
            continue
        keys = ["RIGHT"]
        if st.samus_x < 1239 and frame % 34 < 22:
            keys.append("A")
        if frame % 6 == 0:
            keys.append("X")
        hold(session, 1, *keys, reason=f"{label}_blue_shell")
    raise TimeoutError(f"{label}: did not reach settled Phantoon entry")


__all__ = [
    "ROOM_PHANTOON",
    "ROOM_WS_BASEMENT",
    "ROOM_WS_MAP",
    "WEAPON_SUPER",
    "WS_BASEMENT_ALCOVE_X",
    "WS_BASEMENT_BOMB_X_MIN",
    "WS_BASEMENT_FLOOR_Y",
    "WS_BASEMENT_MORPH_X_MIN",
    "at_ws_basement_bomb_blocks",
    "at_ws_basement_eye_seat",
    "play_ws_basement_fast_entry",
    "play_ws_basement_stocked_arrival",
    "play_ws_basement_to_phantoon",
    "ws_basement_phantoon_settled",
]
