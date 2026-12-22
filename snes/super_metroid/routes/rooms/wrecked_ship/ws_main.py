"""Wrecked Ship Main Shaft → Basement (rr-4btp).

Unpowered first visit toward Phantoon. Human s21 hop body from the Main
Shaft pin dual-greens: dash switchbacks, morph PB the floor pipes,
jump-down Super, hold DOWN through the hatch. Lands ordinary ``gs=8``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    is_morph,
    require_room,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_WS_ATTIC,
    ROOM_WS_BASEMENT,
    ROOM_WS_MAIN,
    ROOM_WS_SAVE,
)
from super_metroid.routes.rle import load_rle_json, play_script
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, _wram, play_beam, with_pumps

_DATA = Path(__file__).resolve().parents[1] / "data"
_WS_MAIN_RLE = load_rle_json(_DATA / "ws_main_to_basement_rle.json")

WEAPON_SUPER = 2
_WEAPON_PB = 3
_RUN_DESC_CHORDS = with_pumps(("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A"))
_MORPH_DESC_CHORDS = _RUN_DESC_CHORDS + ("D", "D+L", "D+R", "U")
_B, _Y, _SEL, _UP, _DN, _L, _R, _A, _X = 1, 2, 4, 16, 32, 64, 128, 256, 512

# Main Shaft descent (rr-4btp dumps from post_ws_entrance_to_main).
# Pin (1063,907) p9 is the entry ledge. Save is x≳1240 at this y — do not enter.
# Morph-only hole in the grated floor around x∈[1140,1176] drops onto stairs
# at y≳950. Ping-pong morph-roll reaches the node-3 platform y≳1650.
# Green floor hatch is below x∈[1135,1165]; shoot pipes, Super, drop.
WS_MAIN_SAVE_X = 1240
WS_MAIN_HOLE_Y = 950
WS_MAIN_BOTTOM_Y = 1650
WS_MAIN_HATCH_X_MIN = 1135
WS_MAIN_HATCH_X_MAX = 1165
WS_MAIN_ATTIC_Y = 850
_WS_MAIN_SETTLE = 200


def ws_main_basement_settled(state: SuperMetroidState) -> bool:
    """Ordinary Basement handoff: room ``0xCC6F`` gs=8 door_transition=0."""
    return (
        int(state.room_id) == ROOM_WS_BASEMENT
        and int(state.game_state) == 8
        and int(state.door_transition) == 0
    )


def at_ws_main_green_floor(state: SuperMetroidState) -> bool:
    """True over the green floor-hatch band of unpowered Main Shaft."""
    return (
        int(state.room_id) == ROOM_WS_MAIN
        and WS_MAIN_HATCH_X_MIN <= int(state.samus_x) <= WS_MAIN_HATCH_X_MAX
        and int(state.samus_y) >= WS_MAIN_BOTTOM_Y
    )


def ws_main_to_basement_action(state: SuperMetroidState) -> tuple[str, ...]:
    """One-frame buttons. Never UP (attic). Super the green floor door, not save."""
    room = int(state.room_id)
    if room == ROOM_WS_BASEMENT:
        return ()
    if room != ROOM_WS_MAIN:
        return ()
    y = int(state.samus_y)
    x = int(state.samus_x)
    if y < WS_MAIN_ATTIC_Y:
        return ("DOWN",)
    if y < WS_MAIN_HOLE_Y:
        if not is_morph(int(state.pose)):
            return ("DOWN",)
        return ("RIGHT",)
    if y < WS_MAIN_BOTTOM_Y:
        return ("DOWN", "RIGHT") if int(state.samus_x) < 1150 else ("DOWN", "LEFT")
    if not at_ws_main_green_floor(state):
        return ("RIGHT",) if x < WS_MAIN_HATCH_X_MIN else ("LEFT",)
    if int(state.selected_item) != WEAPON_SUPER:
        return ("SELECT",)
    # Shoulder angle-down Super — DOWN+X from standing double-tap morphs.
    return ("L", "X")


def _hatch_trial_worker(job: tuple[bytes, int, int, int, int, int]) -> tuple[bool, int, list[int]]:
    """Simulate bottom green-floor-hatch Super shot in a worker emulator."""
    from retro_harness.fastcore.pool import worker_env

    start, e0, s0, x_tgt, hop_len, wait_pre = job
    env = worker_env()
    env.em.set_state(start)
    seq: list[int] = []
    fired = False
    hop = 0
    down_held = 0
    for f in range(180):
        ram = _wram(env)
        rm = int(ram[0x079B]) | (int(ram[0x079C]) << 8)
        gs = int(ram[0x0998])
        hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
        if hp < e0 or gs >= 20:
            return False, 999, []
        if rm == ROOM_WS_BASEMENT or (rm == ROOM_WS_MAIN and gs in (9, 10, 11)):
            sup = int(ram[0x09CA]) | (int(ram[0x09CB]) << 8)
            return sup == s0 - 1, f, seq
        if rm != ROOM_WS_MAIN:
            return False, 999, []
        x = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
        pose = int(ram[0x0A1C])
        vdir = int(ram[0x0B36]) | (int(ram[0x0B37]) << 8)
        vy = int(ram[0x0B2E]) | (int(ram[0x0B2F]) << 8)
        sel = int(ram[0x09D2])
        sup = int(ram[0x09CA]) | (int(ram[0x09CB]) << 8)
        if sup < s0:
            fired = True
        grounded = vdir == 0 and vy == 0
        mask = 0
        if x < x_tgt - 8:
            mask |= _R | _B
        elif x > x_tgt + 8:
            mask |= _L | _B
        if is_morph(pose) or pose in (61, 62):
            down_held = 0
            if f % 2 == 0:
                mask |= _UP
        elif not fired:
            if sel != WEAPON_SUPER:
                down_held = 0
                if f % 2 == 0:
                    mask |= _SEL if sel < WEAPON_SUPER else _Y
            elif f < wait_pre:
                down_held = 0
            elif grounded and hop == 0:
                down_held = 0
                hop = max(6, hop_len)
                mask |= _A
            elif hop > 0:
                hop -= 1
                mask |= _A
            elif not grounded:
                mask |= _DN
                down_held += 1
                if pose in (23, 24, 45, 46):
                    mask |= _X
        env.em.step_mask(mask)
        seq.append(mask)
    return False, 999, []


def _play_ws_main_searched(session: ControllerSession, label: str) -> SuperMetroidState:
    """Fast searched Main Shaft descent + early r100 PB + beam-grate pit + mid-air Super hatch."""
    from retro_harness.fastcore.pool import get_pool
    from super_metroid.dev.common import SearchEnvFactory, rollout_jobs
    from super_metroid.routes.rooms.wrecked_ship.gravity_run import _blocks

    env = session.env
    st0 = session.state
    e0, s0, pb0 = int(st0.health), int(st0.super_missiles), int(st0.power_bombs)

    # Pre-select Power Bomb during the initial rightward run (0 extra frames).
    for i in range(6):
        if int(session.state.selected_item) == _WEAPON_PB:
            break
        btns = ["RIGHT", "B"] + (["SELECT"] if i % 2 == 0 else [])
        hold(session, 1, *btns, reason=f"{label}_sel_pb")

    # Leg 1: Continuous chunk=2 arm-pumped run descent all the way to the r100 slope PB zone.
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WS_MAIN,
            guide=(
                here,
                (1152, 965),
                (1048, 1045),
                (1060, 1083),
                (1155, 1185),
                (1060, 1295),
                (1195, 1429),
                (1239, 1475),
                (1202, 1547),
                (1110, 1605),
            ),
            chords=_RUN_DESC_CHORDS,
            goal_x=(1092, 1135),
            goal_y=(1590, 1622),
            chunk=2,
            width=260,
            per_cell=36,
            tube=88.0,
            speed_weight=6.0,
            no_damage=True,
            lookahead_segs=2,
            max_frames=400,
            extra_frames=4,
        ),
        label=f"{label}_descent",
    )

    # Morph & lay 1 early PB on the r100 slope (y >= 1606, x ~ 1100..1120) so its blast opens
    # all 7 pit blocks (r106..r112) while Samus drops through r101 and shoots r106/r107.
    for i in range(36):
        st = session.state
        if int(st.power_bombs) < pb0:
            break
        btns = ["LEFT"] if st.samus_x > 1105 else []
        if int(st.selected_item) != _WEAPON_PB and i % 2 == 0:
            btns.append("SELECT")
        if not is_morph(int(st.pose)) and i % 2 == 0:
            btns.append("DOWN")
        elif is_morph(int(st.pose)) and int(st.selected_item) == _WEAPON_PB and int(st.samus_y) >= 1606 and i % 2 == 1:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_lay_pb")
    if int(session.state.power_bombs) >= pb0:
        raise RuntimeError(f"{label}: failed to lay Power Bomb: {session.state}")
    if int(session.state.selected_item) != 0:
        hold(session, 1, "LEFT", "Y", reason=f"{label}_cancel_pb")

    # Leg 2: Drop through r101, open r106/r107/r109 early while PB fuse burns, and exit pit.
    pit_cells = ((67, 106), (67, 107), (68, 109), (74, 109), (74, 110), (76, 111), (75, 112))
    pit_w, pit_r = _blocks(96, pit_cells, 80.0)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WS_MAIN,
            guide=(here, (1070, 1630), (1085, 1689), (1085, 1748), (1150, 1752), (1228, 1756), (1228, 1835)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "U/-", "U+L/-", "U+R/-", "D/-", "D+R", "D+L", "D+X", "R+X", "D+R+X", "l+X"),
            goal_x=(1185, 1255),
            goal_y=(1810, 1885),
            chunk=2,
            width=260,
            per_cell=36,
            tube=80.0,
            speed_weight=6.0,
            no_damage=True,
            lookahead_segs=2,
            max_drop=96,
            max_frames=220,
            extra_frames=4,
            watch=((0x0CE6, 8), (0x0CEA, 16)) + pit_w,
            reward=pit_r,
        ),
        label=f"{label}_pit",
    )

    # Cleanly unmorph & select Super while drifting left out of the pit.
    for i in range(10):
        st = session.state
        unm_ok = not is_morph(int(st.pose)) and int(st.pose) not in (61, 62)
        if unm_ok and int(st.selected_item) == WEAPON_SUPER:
            break
        btns = ["LEFT"]
        if int(st.selected_item) != WEAPON_SUPER and i % 2 == 0:
            btns.append("SELECT" if int(st.selected_item) < WEAPON_SUPER else "Y")
        if not unm_ok and i % 2 == 0:
            btns.append("UP")
        hold(session, 1, *btns, reason=f"{label}_prep_super")

    # Leg 3a: Dash unmorphed (no D) into the chute above the green floor hatch, dodging Covern.
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WS_MAIN,
            guide=(here, (1180, 1885), (1152, 1920)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "U/-")),
            goal_x=(1132, 1172),
            goal_y=(1875, 1945),
            chunk=2,
            width=160,
            per_cell=32,
            tube=96.0,
            speed_weight=6.0,
            no_damage=True,
            max_frames=100,
            extra_frames=4,
        ),
        label=f"{label}_approach_hatch",
    )

    # Leg 3b: Worker-pool race over hatch shot timings (0 damage, 1 Super, fastest door entry).
    snap = env.em.get_state()
    n_jobs = rollout_jobs("snes9x", 0)
    resolved_rom = str(getattr(env, "rom_path", "") or "") or None
    pool_key = ("snes9x", True, resolved_rom) if resolved_rom else ("snes9x", True)
    factory = SearchEnvFactory("snes9x", skip_dsp=True, **({"rom_path": resolved_rom} if resolved_rom else {}))
    pool, owned = get_pool(pool_key, n_jobs, factory)
    jobs = [
        (snap, e0, s0, xt, hl, wp)
        for xt in (1138, 1152, 1166)
        for hl in (0, 4, 8, 12)
        for wp in (0, 2, 5, 9)
    ]
    try:
        res = pool.map(_hatch_trial_worker, jobs, chunksize=4)
    finally:
        if owned:
            pool.terminate()
            pool.join()
    ok_res = [(n, seq) for ok, n, seq in res if ok]
    if not ok_res:
        raise RuntimeError(f"{label}: hatch race found no damageless clear: {session.state}")
    _best_n, best_seq = min(ok_res, key=lambda t: t[0])
    arr = ((np.asarray(best_seq)[:, None] >> np.arange(12)) & 1).astype(np.int8)
    for row in arr:
        session.step(row, f"{label}_open_hatch")
    return wait_ordinary_room(
        session, ROOM_WS_BASEMENT, settle_frames=_WS_MAIN_SETTLE, label=label
    )


def play_ws_main_to_basement(session: ControllerSession) -> SuperMetroidState:
    """Unpowered first visit toward Phantoon (``0xCAF6`` -> ``0xCC6F``).

    On snes9x with Super + Power Bomb stock, runs the searched fast descent
    (~870f vs 1,209f RLE, zero damage, spends 1 PB on the pit and 1 Super on
    the green floor hatch). Falls back to ``_WS_MAIN_RLE`` on non-snes9x or
    unit doubles.
    """
    from super_metroid.dev.common import state_backend

    label = "ws_main_to_basement"
    require_room(session, ROOM_WS_MAIN, label)
    if ws_main_basement_settled(session.state):
        return session.state
    env = getattr(session, "env", None)
    st = session.state
    if (
        env is not None
        and int(st.power_bombs) >= 1
        and int(st.super_missiles) >= 1
        and state_backend(env.em.get_state()) == "snes9x"
    ):
        return _play_ws_main_searched(session, label)
    play_script(
        session,
        _WS_MAIN_RLE,
        reason=f"{label}_body",
        room_id=ROOM_WS_MAIN,
        stop_when=lambda state: int(state.room_id) != ROOM_WS_MAIN,
    )
    return wait_ordinary_room(
        session, ROOM_WS_BASEMENT, settle_frames=_WS_MAIN_SETTLE, label=label
    )


__all__ = [
    "ROOM_WS_ATTIC",
    "ROOM_WS_BASEMENT",
    "ROOM_WS_MAIN",
    "ROOM_WS_SAVE",
    "WEAPON_SUPER",
    "WS_MAIN_BOTTOM_Y",
    "WS_MAIN_HATCH_X_MAX",
    "WS_MAIN_HATCH_X_MIN",
    "WS_MAIN_HOLE_Y",
    "WS_MAIN_SAVE_X",
    "at_ws_main_green_floor",
    "play_ws_main_to_basement",
    "ws_main_basement_settled",
    "ws_main_to_basement_action",
]
