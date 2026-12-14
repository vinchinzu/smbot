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
_GADORA_PRE = frozenset({0xD83C, 0xD8C0})
_GADORA_DEFEATED = frozenset({0xD8D7, 0xD8DB, 0xC4B8})
_WEAPON_PB = 3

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
    env: object, start: bytes, door_off: int, gslot: int = -1,
) -> tuple[bool, list[int], int, bytes, int]:
    """Simulate blue-shell exit from ``start`` and check Phantoon Round-1 wait (60=fast)."""
    from super_metroid.routes.skills.beam import _wram

    _RUN, _CANCEL, _RIGHT, _JUMP, _FIRE = 1, 2, 128, 256, 512
    env.em.set_state(start)
    seq: list[int] = []
    entered = False
    shell_seen = -1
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
            y = int(ram[0xAFA]) | (int(ram[0xAFB]) << 8)
            if gslot >= 0 and shell_seen < 0:
                inst = int(ram[ADDR_PLM_INST + 2 * gslot]) | (int(ram[ADDR_PLM_INST + 2 * gslot + 1]) << 8)
                if inst == 0xC4B8:
                    shell_seen = f
            mask = _RIGHT | _RUN
            if sel != 0:
                mask |= _CANCEL
            if y > 142 and f % 26 < 16:
                mask |= _JUMP
            if shell_seen >= 0:
                if f >= shell_seen + door_off and (f - shell_seen - door_off) % 6 == 0:
                    mask |= _FIRE
            elif x >= 1236 and f >= 68 + door_off and (f - 68 - door_off) % 6 == 0:
                mask |= _FIRE
            elif gslot < 0 and f >= door_off and (f - door_off) % 6 == 0:
                mask |= _FIRE
        env.em.step_mask(mask)
        seq.append(mask)
    if not entered:
        return False, seq, 720, b"", 0
    ram0 = _wram(env)
    entry_rng = int(ram0[0x05E5]) | (int(ram0[0x05E6]) << 8)
    entry_snap = env.em.get_state()
    # Peek Phantoon Round-1 figure-8 wait ($0FE8 on first $D5E7) in the worker core.
    wait = 720
    for _ in range(900):
        env.em.step_mask(0)
        ram = _wram(env)
        if (int(ram[0xFB2]) | (int(ram[0xFB3]) << 8)) == 0xD5E7:
            wait = int(ram[0xFE8]) | (int(ram[0xFE9]) << 8)
            break
    return True, seq, wait, entry_snap, entry_rng


def _blue_shell_worker(job: tuple[bytes, int, int]) -> tuple[int, bool, list[int], int, bytes, int]:
    from retro_harness.fastcore.pool import worker_env

    start, door_off, gslot = job
    ok, seq, wait, entry_snap, entry_rng = _blue_shell_exit_masks(worker_env(), start, door_off, gslot)
    return door_off, ok, seq, wait, entry_snap, entry_rng


def play_ws_basement_fast_entry(
    session: ControllerSession, *, weapon: int | None = None
) -> SuperMetroidState:
    """Fast searched Basement PB-tunnel + point-blank Gadora + Fast-R1 door alignment.

    When ``power_bombs >= 2``, lays an early mid-air Power Bomb near ``x=815..875``
    to open the tunnel bomb block ``(66, 12)`` on arrival (~234f vs 296f regular
    bomb, keeping ``PB >= 1`` since Phantoon refills ``PB=5/5``). Falls back to
    the regular-bomb tunnel when ``power_bombs < 2``. Fires 3 point-blank Missiles
    from the top ``y=139`` ledge (keeping ``S=1`` for Phantoon's ``$D65C`` window)
    and picks the fastest legal blue-shell shot timing (``0..13f``) that lands
    Phantoon Round 1 on Fast (``60f``).
    """
    import numpy as np

    from super_metroid.dev.common import state_backend
    from super_metroid.routes.kpdr.wrecked_ship.gravity_run import _BOMB_WATCH, _blocks
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps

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

    tunnel_watch, tunnel_open = _blocks(80, ((66, 12),), 160.0)
    pb0 = int(state.power_bombs)
    if pb0 >= 2:
        # Pre-select Power Bomb while moving right (0 extra frames), lay 1 early PB at x=815..875.
        for i in range(8):
            if int(session.state.selected_item) == _WEAPON_PB:
                break
            btns = ["RIGHT", "B"] + (["SELECT"] if i % 2 == 0 else [])
            hold(session, 1, *btns, reason=f"{label}_sel_pb")
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
                room=ROOM_WS_BASEMENT,
                guide=(here, (735, 115), (835, 165)),
                chords=with_pumps(("-", "R", "R+B", "R+A", "R+A+B", "D", "D+A", "D+R", "D+R+B",
                                   "D+R+A+B", "X", "R+X", "R+B+X", "R+A+X")),
                goal_x=(815, 885),
                goal_y=(100, 205),
                goal_words=((0x09CE, 1, pb0 - 1),),
                chunk=2,
                width=220,
                per_cell=36,
                tube=88.0,
                speed_weight=12.0,
                lookahead_segs=2,
                max_frames=105,
                extra_frames=4,
                no_damage=True,
                watch=((0x09CE, 1),),
                need=((0x09CE, 1, pb0), (0x09CE, 1, pb0 - 1)),
            ),
            label=f"{label}_to_pb",
        )
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", "RIGHT", reason=f"{label}_cancel_pb")
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
                room=ROOM_WS_BASEMENT,
                guide=(here, (885, 155), (960, 187), (1035, 201), (1105, 201), (1160, 201)),
                chords=with_pumps(("-", "R", "R+B", "R+A", "R+A+B", "D", "D+R", "D+R+B", "U", "U+R", "U+R+B")),
                goal_x=(1156, 1190),
                goal_y=(165, 210),
                chunk=2,
                width=200,
                per_cell=36,
                tube=80.0,
                speed_weight=12.0,
                lookahead_segs=2,
                max_frames=200,
                extra_frames=4,
                no_damage=True,
                watch=((0x0CE6, 8), (0x0CEA, 16)) + tunnel_watch,
                reward=tunnel_open,
            ),
            label=f"{label}_tunnel",
        )
    else:
        if state.selected_item:
            hold(session, 1, "Y", reason=f"{label}_select_regular_bombs")
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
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
            ),
            label=f"{label}_tunnel",
        )

    # Unmorph while approaching top ledge (x~1231, y=139) and kill Gadora cleanly.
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
        morphed = is_morph(int(st.pose))
        grounded = st.vertical_direction == 0 and st.velocity_y == 0
        sel = int(st.selected_item)
        cd = read_wram_u16(env, 0x0CCC) & 0xFF
        keys: list[str] = []
        if morphed or int(st.pose) in (61, 62):
            if frame % 2 == 0:
                keys.append("UP")
        if sel != weapon and frame % 2 == 0:
            keys.append("SELECT" if sel < weapon else "Y")
        if x < 1230:
            keys.extend(("RIGHT", "B"))
        elif x > 1235:
            keys.append("LEFT")
        if not morphed and grounded and y > 142 and not prev_a:
            jump_start = frame
        if 0 <= frame - jump_start < 18 and y > 136:
            keys.append("A")
        if (
            not morphed
            and (inst == _GADORA_OPEN or (inst in _GADORA_PRE and x <= 1236))
            and 115 <= y <= 142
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

    # Pick a legal blue-shell shot offset (0..23f) that lands Phantoon Fast-R1 (60f)
    # and scores cleanly through a 2-round kill with S>=4, PB=5, E>=95, M>=7.
    live_snap = env.em.get_state()
    if state_backend(live_snap) == "snes9x":
        from retro_harness.fastcore.pool import get_pool
        from super_metroid.combat.phantoon import scout_phantoon_fast_entry
        from super_metroid.dev.common import SearchEnvFactory, rollout_jobs

        n_jobs = rollout_jobs("snes9x", 0)
        resolved_rom = str(getattr(env, "rom_path", "") or "") or None
        pool_key = ("snes9x", True, resolved_rom) if resolved_rom else ("snes9x", True)
        factory = SearchEnvFactory("snes9x", skip_dsp=True, **({"rom_path": resolved_rom} if resolved_rom else {}))
        pool, owned = get_pool(pool_key, n_jobs, factory)
        best_choice: tuple[tuple[int, int], int, list[int]] | None = None
        fast_cands: list[tuple[int, int, list[int], bytes, int]] = []
        try:
            results = pool.map(
                _blue_shell_worker,
                [(live_snap, off, slot) for off in range(72)],
                chunksize=2,
            )
            seen_rng: set[int] = set()
            for off, ok, seq, r1_wait, entry_snap, entry_rng in sorted(results, key=lambda r: (r[3], len(r[2]), r[0])):
                if not ok:
                    continue
                rank = (r1_wait, len(seq))
                if best_choice is None or rank < best_choice[0]:
                    best_choice = (rank, off, seq)
                if r1_wait == 60 and entry_rng not in seen_rng:
                    seen_rng.add(entry_rng)
                    fast_cands.append((len(seq), off, seq, entry_snap, entry_rng))
        finally:
            if owned:
                pool.terminate()
                pool.join()
        chosen_msg = ""
        if fast_cands:
            best_scout: tuple[tuple, int, list[int], str] | None = None
            def _eval_scout(cand_list: list, mf: int) -> bool:
                nonlocal best_scout
                for n_f, off, seq, entry_snap, _erng in cand_list:
                    hit = scout_phantoon_fast_entry(entry_snap, max_frames=mf, width=160, rom_path=resolved_rom)
                    if hit is None:
                        continue
                    kf, ds = hit
                    core_ok = ds[0] >= 4 and ds[1] >= 3 and ds[3] >= 5
                    meets = core_ok and ds[2] >= 140
                    ideal = meets and kf <= 1_440
                    s_rank = (
                        int(meets),
                        int(core_ok),
                        int(ds[1] >= 4),
                        int(ds[0] >= 4),
                        int(ds[1] >= 3),
                        int(ds[3] >= 5),
                        int(ds[2] >= 140),
                        -(n_f + kf),
                        ds[2],
                        ds[0],
                    )
                    msg = (
                        f"[{label}] blue-shell off={off} ({n_f}f) -> Phantoon R1 wait=60f, "
                        f"kill@{kf}f drops(S={ds[0]} PB={ds[1]} E~={ds[2]} M~={ds[3]})"
                    )
                    if best_scout is None or s_rank > best_scout[0]:
                        best_scout = (s_rank, off, seq, msg)
                    if ideal:
                        return True
                return best_scout is not None and bool(best_scout[0][0])

            if not _eval_scout(fast_cands[:3], 1_460):
                _eval_scout(fast_cands[:2], 1_760)
            if best_scout is not None:
                _, off, seq, chosen_msg = best_scout
                best_choice = ((60, len(seq)), off, seq)
        if best_choice is not None:
            (r1_wait, n_f), off, seq = best_choice
            print(
                chosen_msg or f"[{label}] blue-shell off={off} ({n_f}f) -> Phantoon R1 wait={r1_wait}f",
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
