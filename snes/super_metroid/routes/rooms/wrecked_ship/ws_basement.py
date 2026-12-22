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
from super_metroid.routes.rooms.room_ids import (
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
) -> tuple[bool, list[int], int, int, bytes, int]:
    """Simulate blue-shell exit from ``start`` and check Phantoon Round-1 wait (60=fast) and open_y."""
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
            elif x >= 1228 and f >= 60 + door_off and (f - 60 - door_off) % 6 == 0:
                mask |= _FIRE
            elif gslot < 0 and f >= door_off and (f - door_off) % 6 == 0:
                mask |= _FIRE
        env.em.step_mask(mask)
        seq.append(mask)
    if not entered:
        return False, seq, 720, 0, b"", 0
    ram0 = _wram(env)
    entry_rng = int(ram0[0x05E5]) | (int(ram0[0x05E6]) << 8)
    entry_snap = env.em.get_state()
    # Peek Phantoon Round-1 figure-8 wait ($0FE8 on first $D5E7) and eye-open y ($0F7E on $D60D: ~127 low-left vs ~65 high-right).
    wait, open_y = 720, 0
    for _ in range(960):
        env.em.step_mask(0)
        ram = _wram(env)
        fn = int(ram[0xFB2]) | (int(ram[0xFB3]) << 8)
        if fn == 0xD5E7 and wait == 720:
            wait = int(ram[0xFE8]) | (int(ram[0xFE9]) << 8)
            if wait != 60:
                break
        elif fn == 0xD60D:
            open_y = int(ram[0xF7E]) | (int(ram[0xF7F]) << 8)
            break
    return True, seq, wait, open_y, entry_snap, entry_rng


def _blue_shell_worker(job: tuple[bytes, int, int]) -> tuple[int, bool, list[int], int, int, bytes, int]:
    from retro_harness.fastcore.pool import worker_env

    start, door_off, gslot = job
    ok, seq, wait, open_y, entry_snap, entry_rng = _blue_shell_exit_masks(worker_env(), start, door_off, gslot)
    return door_off, ok, seq, wait, open_y, entry_snap, entry_rng


def _ws_basement_to_gadora_dead(
    session: ControllerSession, *, weapon: int, label: str,
) -> int:
    """Fast searched Basement PB-tunnel + point-blank Gadora kill; returns Gadora PLM slot."""
    from super_metroid.routes.rooms.wrecked_ship.gravity_run import _BOMB_WATCH, _blocks
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps

    state = session.state
    tunnel_watch, tunnel_open = _blocks(80, ((66, 12),), 160.0)
    pb0 = int(state.power_bombs)
    if pb0 >= 1:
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
                guide=(here, (735, 115), (822, 165)),
                chords=with_pumps((
                    "-", "R", "R+B", "R+A", "R+A+B",
                    "D", "D+A", "D+B+A", "B+A", "D+R", "X", "R+X", "D+X", "B+A+X",
                )),
                goal_x=(808, 885),
                goal_y=(95, 205),
                goal_words=((0x09CE, 1, pb0 - 1),),
                chunk=2,
                width=260,
                per_cell=36,
                tube=92.0,
                speed_weight=12.0,
                max_frames=105,
                no_damage=True,
                watch=((0x09CE, 1),),
                need=((0x09CE, 1, pb0), (0x09CE, 1, pb0 - 1)),
            ),
            label=f"{label}_to_pb",
        )
        # Pre-select the Gadora weapon (Missile/Super) while moving right so Samus arrives armed.
        for i in range(6):
            sel = int(session.state.selected_item)
            if sel == weapon:
                break
            btn = "Y" if sel > weapon else ("SELECT" if i % 2 == 0 else None)
            hold(session, 1, "RIGHT", *((btn,) if btn else ()), reason=f"{label}_arm_gadora")
        here = (int(session.state.samus_x), int(session.state.samus_y))
        tunnel_ledge = BeamSpec(
            room=ROOM_WS_BASEMENT,
            guide=(here, (895, 165), (970, 195), (1055, 201), (1135, 201), (1182, 187), (1205, 142)),
            chords=with_pumps((
                "-", "R", "R+B", "R+A", "R+A+B", "A", "D", "D+R", "D+A", "D+R+A",
                "U", "U+R", "U+R+B", "U+R+A", "U+R+B+A",
            )),
            goal_x=(1188, 1236),
            goal_y=(120, 152),
            chunk=2,
            width=280,
            per_cell=36,
            tube=92.0,
            speed_weight=12.0,
            max_frames=200,
            no_damage=True,
            watch=((0x0CE6, 8), (0x0CEA, 16)) + tunnel_watch,
            reward=tunnel_open,
        )
        try:
            play_beam(session, tunnel_ledge, label=f"{label}_tunnel_ledge")
        except TimeoutError:
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_WS_BASEMENT,
                    guide=(here, (885, 155), (960, 187), (1035, 201), (1105, 201), (1160, 201)),
                    chords=with_pumps(("-", "R", "R+B", "R+A", "R+A+B", "D", "D+R", "U", "U+R")),
                    goal_x=(1156, 1190),
                    goal_y=(165, 210),
                    chunk=2,
                    width=180,
                    per_cell=32,
                    tube=72.0,
                    speed_weight=8.0,
                    max_frames=220,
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
            return slot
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
            and 115 <= y <= 148
            and x >= 1170
            and cd == 0
            and sel == weapon
            and frame - last_shot >= 10
        ):
            keys.append("X")
            last_shot = frame
        prev_a = "A" in keys
        hold(session, 1, *keys, reason=f"{label}_gadora")
    raise TimeoutError(f"{label}: Gadora did not open within budget")


def _scout_blue_shell_exits(
    live_snap: bytes,
    slot: int,
    *,
    rom_path: str | None,
    n_jobs: int,
    max_off: int = 96,
    scout_slack: int = 70,
    max_scout: int = 14,
) -> tuple[
    tuple[int, int, int, list[int]] | None,
    tuple[tuple[int, int, int, int], int, int, int, list[int]] | None,
    list[tuple[tuple[int, int, int], int, int, list[int], bytes, int, str]],
    list[tuple[int, int, int, bytes, int, list[int]]],
]:
    """Scan blue-shell offsets for Fast-R1 Low-Left Phantoon entries and scout top RNG seeds."""
    from dataclasses import replace

    from retro_harness.fastcore.pool import get_pool
    from super_metroid.combat import phantoon as ph
    from super_metroid.dev.common import SearchEnvFactory

    pool_key = ("snes9x", True, rom_path) if rom_path else ("snes9x", True)
    factory = SearchEnvFactory("snes9x", skip_dsp=True, **({"rom_path": rom_path} if rom_path else {}))
    pool, owned = get_pool(pool_key, n_jobs, factory)
    earliest: tuple[int, int, int, list[int]] | None = None
    best_choice: tuple[tuple[int, int, int, int], int, int, int, list[int]] | None = None
    fast_cands: list[tuple[int, int, int, bytes, int, list[int]]] = []
    try:
        results = pool.map(
            _blue_shell_worker,
            [(live_snap, off, slot) for off in range(max_off)],
            chunksize=2,
        )
        seen_rng: set[tuple[int, int]] = set()
        for off, ok, seq, r1_wait, open_y, entry_snap, entry_rng in results:
            if not ok:
                continue
            n_f = len(seq)
            if earliest is None or (n_f, off) < (earliest[0], earliest[1]):
                earliest = (n_f, off, r1_wait, seq)
            low_pen = 0 if (r1_wait == 60 and open_y >= 100) else (60 if r1_wait == 60 else 0)
            rank = (n_f + r1_wait + low_pen, low_pen, n_f, off)
            if best_choice is None or rank < best_choice[0]:
                best_choice = (rank, off, n_f, r1_wait, seq)
            if r1_wait == 60 and open_y >= 100 and (entry_rng, n_f) not in seen_rng:
                seen_rng.add((entry_rng, n_f))
                fast_cands.append((n_f, off, open_y, entry_snap, entry_rng, seq))
    finally:
        if owned:
            pool.terminate()
            pool.join()

    scouted: list[tuple[tuple[int, int, int], int, int, list[int], bytes, int, str]] = []
    if fast_cands:
        fast_cands.sort(key=lambda c: (c[0], c[1]))
        min_nf = fast_cands[0][0]
        scout_list = [c for c in fast_cands if c[0] <= min_nf + scout_slack][:max_scout]
        best_stock_ok = False
        best_cost = 10**9
        base_cfg = replace(ph.PhantoonSearchConfig(), race_widths=(), max_frames=1_430, jobs=n_jobs)
        for idx, (n_f, off, _oy, esnap, erng, seq) in enumerate(scout_list):
            widths = (240, 320) if idx < 3 else (240,)
            cand_best: tuple[tuple[int, int, int], int, int, list[int], bytes, int, str] | None = None
            cand_ok = False
            for w in widths:
                drops_out: list[tuple[int, int, int, int, int]] = []
                plans = ph._search_doppler(
                    esnap, replace(base_cfg, width=w), 1, None, rom_path=rom_path, out_drops=drops_out,
                )
                if not plans:
                    continue
                kill_f = len(plans[0].actions)
                ds = drops_out[0] if drops_out else (0, 0, 0, 0, -1025)
                s_v, pb_v, e_v, m_v, df_v = ds
                ammo_ok = s_v >= 3 and pb_v >= 3 and m_v >= 5
                stock_ok = ammo_ok and pb_v >= 4 and e_v >= 165
                tot_f = n_f + kill_f - df_v
                pen = (
                    max(0, 3 - pb_v) * 360
                    + max(0, 4 - pb_v) * 220
                    + max(0, 4 - s_v) * 140
                    + max(0, 5 - m_v) * 35
                    + max(0, 165 - e_v) * 22
                    + max(0, 180 - e_v) * 4
                )
                bonus = (25 if pb_v >= 5 else 0) + (20 if m_v >= 7 else 0) + (25 if e_v >= 180 else 0)
                cost = tot_f + pen - bonus
                srank = (cost, tot_f, off)
                note = f"w{w} kill={kill_f}f df={-df_v}f E~={e_v} M~={m_v} S={s_v} PB={pb_v} rng=0x{erng:04X}"
                if cand_best is None or srank < cand_best[0]:
                    cand_best = (srank, off, n_f, seq, esnap, erng, note)
                    cand_ok = stock_ok
                if stock_ok:
                    break
            if cand_best is not None:
                scouted.append(cand_best)
                if cand_best[0][0] < best_cost:
                    best_cost = cand_best[0][0]
                    best_stock_ok = cand_ok
            if best_stock_ok and best_cost <= min_nf + 2_480:
                break
        scouted.sort(key=lambda c: c[0])
    return earliest, best_choice, scouted, fast_cands


def play_ws_basement_fast_entry(
    session: ControllerSession, *, weapon: int | None = None
) -> SuperMetroidState:
    """Fast searched Basement PB-tunnel + point-blank Gadora + Fast-R1 door alignment.

    When ``power_bombs >= 1``, lays an early mid-air Power Bomb near ``x=815..875``
    to open the tunnel bomb block ``(66, 12)`` on arrival (~234f vs 296f regular
    bomb). Uses 1 Super when ``S >= 2`` (keeping ``S=1`` for Phantoon's ``$D65C``
    window) or 3 point-blank Missiles otherwise, then picks the fastest legal
    blue-shell shot timing that lands Phantoon Round 1 on Fast (``60f``) with
    healthy drops.
    """
    import numpy as np

    from super_metroid.dev.common import rollout_jobs, state_backend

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

    slot = _ws_basement_to_gadora_dead(session, weapon=weapon, label=label)
    env = session.env

    # Roll rule: take a legal blue-shell exit that opens Phantoon Round-1 Fast (60f)
    # on the low-left pattern (open_y >= 100) and verifies a Round-2 Doppler kill with
    # healthy drops (minimizing R52 door + R53 kill + downstream Attic energy cost).
    live_snap = env.em.get_state()
    if state_backend(live_snap) == "snes9x":
        n_jobs = rollout_jobs("snes9x", 0)
        resolved_rom = str(getattr(env, "rom_path", "") or "") or None
        earliest, best_choice, scouted, _ = _scout_blue_shell_exits(
            live_snap, slot, rom_path=resolved_rom, n_jobs=n_jobs,
        )
        if scouted:
            _, off, n_f, seq, _esnap, _erng, note = scouted[0]
            e_nf = earliest[0] if earliest is not None else n_f
            e_off = earliest[1] if earliest is not None else off
            print(
                f"[{label}] PHANTOON ALIGN +{n_f - e_nf}f (off {e_off}->{off}, door {n_f}f): {note}",
                flush=True,
            )
            arr = ((np.asarray(seq)[:, None] >> np.arange(12)) & 1).astype(np.int8)
            for row in arr:
                session.step(row, f"{label}_door")
            if ws_basement_phantoon_settled(session.state):
                return session.state
        if best_choice is not None and earliest is not None:
            _, off, n_f, r1_wait, seq = best_choice
            e_nf, e_off, e_wait, _ = earliest
            wait_f = n_f - e_nf
            save_f = (e_nf + e_wait) - (n_f + r1_wait)
            if wait_f > 0 and save_f > 0:
                print(
                    f"[{label}] ROLL WAIT +{wait_f}f (off {e_off}->{off}, door {n_f}f): "
                    f"Phantoon R1 wait {e_wait}f->{r1_wait}f (saves {save_f}f)",
                    flush=True,
                )
            else:
                print(
                    f"[{label}] blue-shell earliest off={off} ({n_f}f) -> Phantoon R1 wait={r1_wait}f",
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


def play_ws_basement_candidates(
    env: object, *, max_candidates: int = 4, weapon: int | None = None,
) -> list[tuple[str, object, bytes]]:
    """Multi-exit provider for R052 WS Basement: returns diverse Fast-R1 Phantoon entries."""
    import numpy as np

    from super_metroid.dev.common import rollout_jobs, state_backend
    from super_metroid.routes.skills.race import RecordingRolloutSession

    snap = env.em.get_state()
    env.data.update_ram()
    rec = RecordingRolloutSession(env)
    st0 = rec.state
    if weapon is None:
        weapon = WEAPON_SUPER if st0.super_missiles >= 2 else WEAPON_MISSILE
    out: list[tuple[str, object, bytes]] = []
    try:
        slot = _ws_basement_to_gadora_dead(rec, weapon=weapon, label="ws_basement_cands")
        prefix = rec.actions_array()
        live_snap = env.em.get_state()
        if state_backend(live_snap) == "snes9x":
            n_jobs = rollout_jobs("snes9x", 0)
            resolved_rom = str(getattr(env, "rom_path", "") or "") or None
            _, _, scouted, fast_cands = _scout_blue_shell_exits(
                live_snap, slot, rom_path=resolved_rom, n_jobs=n_jobs,
            )
            chosen: list[tuple[str, list[int], int]] = []
            seen_rng: set[int] = set()
            for _, off, _nf, seq, _esnap, erng, note in scouted:
                if erng in seen_rng:
                    continue
                seen_rng.add(erng)
                chosen.append((f"ws52:off{off}_0x{erng:04X}({note.split()[1]})", seq, erng))
                if len(chosen) >= max_candidates:
                    break
            for _nf, off, _oy, _esnap, erng, seq in fast_cands:
                if len(chosen) >= max_candidates:
                    break
                if erng in seen_rng:
                    continue
                seen_rng.add(erng)
                chosen.append((f"ws52:fast_off{off}_0x{erng:04X}", seq, erng))
            seen_ram: set[bytes] = set()
            for tag, seq, _erng in chosen:
                env.em.set_state(live_snap)
                env.data.update_ram()
                tail = ((np.asarray(seq)[:, None] >> np.arange(12)) & 1).astype(np.int8)
                for row in tail:
                    env.em.set_button_mask(row, 0)
                    env.em.step()
                env.data.update_ram()
                ram_b = np.asarray(env.get_ram()).tobytes()
                if ram_b in seen_ram:
                    continue
                seen_ram.add(ram_b)
                full_acts = np.concatenate([prefix, tail], axis=0) if len(prefix) else tail
                out.append((f"{tag}[{len(full_acts)}f]", full_acts, env.em.get_state()))
    except (RuntimeError, TimeoutError):
        pass
    if not out:
        env.em.set_state(snap)
        env.data.update_ram()
        rec_fb = RecordingRolloutSession(env)
        play_ws_basement_fast_entry(rec_fb, weapon=weapon)
        acts_fb = rec_fb.actions_array()
        out.append((f"ws52:default[{len(acts_fb)}f]", acts_fb, env.em.get_state()))
    env.em.set_state(snap)
    env.data.update_ram()
    return out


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
    "play_ws_basement_candidates",
    "play_ws_basement_fast_entry",
    "play_ws_basement_stocked_arrival",
    "play_ws_basement_to_phantoon",
    "ws_basement_phantoon_settled",
]
