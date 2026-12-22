"""Alpha PB escape and K6 approach tapes to Moat."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    ensure_beam_ready,
    hold,
    is_morph,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_ALPHA_PB,
    ROOM_CATERPILLAR,
    ROOM_CRATERIA_KIHUNTER,
    ROOM_MOAT,
    ROOM_RED_BRINSTAR_ELEVATOR,
)
from super_metroid.routes.rooms.red_tower.alpha_pb import play_alpha_pb_collect_search
from super_metroid.routes.rle import load_rle_json, play_rle_room_exit
from super_metroid.routes.runtime import ControllerSession

_DATA = Path(__file__).resolve().parents[1] / "data"
_CATERPILLAR_RLE = load_rle_json(_DATA / "caterpillar_to_elevator_human_rle.json")
_ELEVATOR_RLE = load_rle_json(_DATA / "elevator_to_kihunter_human_rle.json")
_KIHUNTER_RLE = load_rle_json(_DATA / "kihunter_to_moat_human_rle.json")

_ESCAPE_BUDGET = 2200
_PROGRESS_WINDOW = 42


def _clear_obstacle(session: ControllerSession, *, label: str) -> None:
    """Jump and multi-shot diagonally through a stalled obstacle/enemy."""
    for _ in range(18):
        hold(session, 1, "A", reason=f"{label}_jump")
    for frame in range(34):
        buttons = ["R"]
        if frame % 3 == 0:
            buttons.append("X")
        hold(session, 1, *buttons, reason=f"{label}_aim_shoot")
    hold(session, 10, reason=f"{label}_land")


def play_alpha_pb_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Leave collected Alpha PB rightward despite enemy timing differences.

    Public policy: jump the five midair platforms back to the right door.
    Do not fall into the floor Samus Eaters; Boyons can knock Samus off.
    Skip the missile-tank wall behind the Chozo. Ice-pin collect leave is
    ``(341,171)`` p138 facing left — turn and run right.
    https://wiki.supermetroid.run/Alpha_Power_Bomb_Room
    """
    require_room(session, ROOM_ALPHA_PB, "alpha_pb_to_caterpillar")
    select_weapon(session, 0)

    best_x = int(session.state.samus_x)
    stale = 0
    for frame in range(_ESCAPE_BUDGET):
        state = session.state
        if int(state.room_id) == ROOM_CATERPILLAR:
            wait_ordinary_room(
                session,
                ROOM_CATERPILLAR,
                settle_frames=260,
                label="alpha_pb_to_caterpillar",
                x_range=(20, 80),
                y_range=(1920, 1940),
            )
            for _ in range(60):
                state = session.state
                if int(state.samus_y) >= 1930 and int(state.velocity_y) == 0:
                    return state
                hold(session, 1, reason="alpha_pb_to_caterpillar_land")
            raise TimeoutError(
                "alpha_pb_to_caterpillar: Caterpillar entry did not land: "
                f"{session.state}"
            )
        if int(state.room_id) != ROOM_ALPHA_PB:
            raise RuntimeError(
                "alpha_pb_to_caterpillar: unexpected room "
                f"0x{int(state.room_id):04X}"
            )
        if int(state.max_power_bombs) <= 0:
            raise RuntimeError("alpha_pb_to_caterpillar: Alpha PB is not collected")

        x = int(state.samus_x)
        if x > best_x + 2:
            best_x = x
            stale = 0
        else:
            stale += 1

        if stale >= _PROGRESS_WINDOW:
            _clear_obstacle(session, label="alpha_pb_escape_stall")
            stale = 0
            best_x = int(session.state.samus_x)
            continue

        buttons = ["RIGHT", "B", "X"]
        if frame % 52 < 30:
            buttons.append("A")
        hold(session, 1, *buttons, reason="alpha_pb_escape_advance")

    state = session.state
    raise TimeoutError(
        "alpha_pb_to_caterpillar: escape timeout: "
        f"xy=({state.samus_x},{state.samus_y}) pose={state.pose}"
    )


def play_caterpillar_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """Replay the dual-green climb from the natural Alpha PB return seat."""
    return play_rle_room_exit(
        session,
        from_room=ROOM_CATERPILLAR,
        to_room=ROOM_RED_BRINSTAR_ELEVATOR,
        script=_CATERPILLAR_RLE,
        label="caterpillar_to_elevator",
        settle_frames=260,
    )


def play_elevator_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Ride up, traverse the connector, and settle in Kihunter."""
    return play_rle_room_exit(
        session,
        from_room=ROOM_RED_BRINSTAR_ELEVATOR,
        to_room=ROOM_CRATERIA_KIHUNTER,
        script=_ELEVATOR_RLE,
        label="elevator_to_kihunter",
    )


def play_kihunter_to_moat(session: ControllerSession) -> SuperMetroidState:
    """Traverse Kihunter from its natural elevator entry and settle in Moat."""
    return play_rle_room_exit(
        session,
        from_room=ROOM_CRATERIA_KIHUNTER,
        to_room=ROOM_MOAT,
        script=_KIHUNTER_RLE,
        label="kihunter_to_moat",
        settle_frames=260,
    )


def play_prkd_kihunter_to_moat(session: ControllerSession) -> SuperMetroidState:
    """Climb from the elevator, bomb the yellow door, and dash into the Moat.

    When entering with ``PB >= 4`` and the floor yellow hatch (``$D8B1 & 0x40``)
    still locked, lays an immediate entry Power Bomb to unlock the return hatch
    during the climb (saving ~150-200f and 1 PB on R066 Kihunter Return, since
    Phantoon refills PBs to 5/5 in between).
    """
    from super_metroid.routes.controller_common import place_power_bomb
    from super_metroid.routes.rooms.wrecked_ship.moat import (
        _CLIMB_CHORDS,
        _CLIMB_GUIDE,
        _KIHUNTER_FLOOR_SHOTS,
        lay_kihunter_door_bomb,
        play_kihunter_climb,
    )
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "prkd_kihunter_to_moat"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    energy = session.state.health
    env = getattr(session, "env", None)
    hatch_locked = bool(env is not None and not (env.data.memory.blocks[0x7E0000][0xD8B1] & 0x40))
    laid_floor_pb = False
    if hatch_locked and session.state.power_bombs >= 5:
        pb0 = session.state.power_bombs
        for k in range(20):
            st = session.state
            if st.power_bombs < pb0:
                laid_floor_pb = True
                break
            btns: list[str] = []
            if st.selected_item != 3 and (k & 1) == 0:
                btns.append("SELECT")
            if not is_morph(st.pose):
                if (k & 1) == 0:
                    btns.append("DOWN")
            elif st.selected_item == 3:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_floor_pb")
        for k in range(16):
            if session.state.pose in (1, 2, 9, 10):
                break
            hold(session, 1, *(("UP",) if (k & 1) == 0 else ()), reason=f"{label}_floor_up")
        if laid_floor_pb:
            print(
                f"[{label}] unlocked return hatch PB laid at ({session.state.samus_x},{session.state.samus_y}) "
                f"PB={session.state.power_bombs}",
                flush=True,
            )
    here = (session.state.samus_x, session.state.samus_y)
    climb_spec = BeamSpec(
        room=ROOM_CRATERIA_KIHUNTER,
        guide=(here,) + _CLIMB_GUIDE[1:] + ((505, 171),),
        chords=_CLIMB_CHORDS + ("R+B/R+B+l",),
        goal="region",
        goal_x=(494, 535),
        goal_y=(120, 196),
        goal_grounded=True,
        chunk=2 if laid_floor_pb else 3,
        width=360,
        per_cell=40 if laid_floor_pb else 36,
        tube=92.0 if laid_floor_pb else 85.0,
        speed_weight=8.0,
        max_frames=380 if laid_floor_pb else 360,
        extra_frames=4 if laid_floor_pb else 6,
        no_damage=True,
        smooth=not laid_floor_pb,
        max_drop=64 if laid_floor_pb else 40,
        miss_cost=45.0 if laid_floor_pb else 60.0,
        footing_quota=0.25,
        watch=tuple((word, 0x1000) for word in _KIHUNTER_FLOOR_SHOTS),
        reward=tuple((word, 0x1000, 0, 80.0 if laid_floor_pb else 60.0) for word in _KIHUNTER_FLOOR_SHOTS),
    )
    try:
        play_beam(session, climb_spec, label=f"{label}_climb")
    except TimeoutError:
        play_kihunter_climb(session)
    if session.state.selected_item == 3 and session.state.power_bombs >= 1:
        for _ in range(90):
            if session.state.samus_x >= 494 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_pb")
        pb0 = session.state.power_bombs
        for k in range(80 if laid_floor_pb else 6):
            if session.state.power_bombs < pb0:
                break
            st = session.state
            if not laid_floor_pb:
                seq = (("DOWN",), (), ("DOWN",), (), ("X",), ("X",))
                hold(session, 1, *seq[k], reason=f"{label}_fast_pb")
            else:
                btns = []
                if not is_morph(st.pose):
                    if (k & 1) == 0:
                        btns.append("DOWN")
                elif (k & 1) == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_fast_pb")
        if session.state.power_bombs == pb0:
            place_power_bomb(session, label=f"{label}_pb", cancel_beam=False)
        for _ in range(20):
            if not is_morph(session.state.pose):
                break
            hold(session, 1, "UP", "RIGHT", "B", reason=f"{label}_unmorph")
        state = session.state
    else:
        state = lay_kihunter_door_bomb(session)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRATERIA_KIHUNTER,
            guide=((state.samus_x, state.samus_y), (552, 165), (600, 122),
                   (657, 115), (705, 139), (735, 139)),
            chords=("-", "L", "R", "R+B", "R+B/R+B+l", "R+A", "R+B+A", "A"),
            goal_x=(705, 735), goal_y=(138, 140), goal_grounded=True,
            chunk=2 if laid_floor_pb else 3, width=180 if laid_floor_pb else 120,
            per_cell=28 if laid_floor_pb else 20, tube=85, no_damage=True, max_frames=210,
            smooth=not laid_floor_pb,
        ),
        label=label,
    )
    for _ in range(360):
        state = session.state
        if state.health < energy:
            raise RuntimeError(f"{label}: took damage reaching the Moat: {state}")
        if state.room_id == ROOM_MOAT and state.game_state == 8 and not state.door_transition:
            return state
        hold(session, 1, "RIGHT", "B", reason=f"{label}_carry")
    raise TimeoutError(f"{label}: Moat door never settled: {session.state}")


_ALPHA_PB_ESCAPE_GUIDE = (
    (341, 171), (428, 139), (512, 133), (590, 139), (675, 139), (735, 139),
)
_ALPHA_PB_ESCAPE_CHORDS = (
    "R+B", "R+B+A", "R+A", "R", "L+B", "L+A", "A", "R+X", "R+B+X", "-",
)


def play_alpha_pb_to_caterpillar_search(session: ControllerSession) -> SuperMetroidState:
    """Alpha Power Bomb Room (0xA3AE -> 0xA322) live beam-search east crossing."""
    from super_metroid.routes.controller_common import unmorph
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "alpha_pb_to_caterpillar_search"
    require_room(session, ROOM_ALPHA_PB, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ALPHA_PB,
            guide=_ALPHA_PB_ESCAPE_GUIDE,
            chords=_ALPHA_PB_ESCAPE_CHORDS,
            goal="region",
            goal_x=(690, 750),
            goal_y=(115, 155),
            goal_grounded=True,
            chunk=4,
            width=120,
            per_cell=16,
            tube=64.0,
            max_frames=600,
        ),
        label=label,
    )
    for frame in range(200):
        st = session.state
        if int(st.room_id) == ROOM_CATERPILLAR:
            break
        phase = frame % 16
        if phase < 4:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shot")
        elif phase < 12:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_door_push")
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_door_spin")
    else:
        raise TimeoutError(f"{label}: Caterpillar door missed: {session.state}")
    return wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=280, label=label)


_ALPHA_PB_RETURN_DOOR_WORD = 0x10002 + 2 * (6 * 48 + 46)
_ALPHA_PB_RETURN_GUIDE = (
    (341, 171), (395, 171), (450, 82), (504, 93), (528, 96),
    (575, 80), (618, 93), (658, 105), (696, 139), (752, 139),
)
_ALPHA_PB_RETURN_CHORDS = (
    "R+B", "R+B+A", "R+B+X", "R+B+A+X",
    "R+B+r", "R+B+r+X",
    "R+B+D", "R+B+A+D",
    "R+A", "R+X", "R", "A", "-",
)

_CATERPILLAR_WIDTH = 48
_CATERPILLAR_SHOT_BLOCKS = ((102, 5), (92, 5), (90, 5))
_CATERPILLAR_BLOCK_WORDS = tuple(
    0x10002 + 2 * (row * _CATERPILLAR_WIDTH + col)
    for row, col in _CATERPILLAR_SHOT_BLOCKS
)
_CATERPILLAR_WATCH_LOWER = tuple((word, 0x1000) for word in _CATERPILLAR_BLOCK_WORDS)
_CATERPILLAR_REWARD_LOWER = tuple((word, 0x1000, 0, 75.0) for word in _CATERPILLAR_BLOCK_WORDS)
_CATERPILLAR_CHORDS_LOWER = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "U+X", "U+A+X", "R+B+r+X", "L+B+l+X", "R+r+X", "L+l+X", "R+A+r+X", "L+A+l+X",
)
_CATERPILLAR_CHORDS_UPPER = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
)
_CATERPILLAR_GUIDE_LOWER = (
    (39, 1931), (75, 1900), (105, 1850), (88, 1795), (80, 1744),
    (80, 1690), (96, 1640), (96, 1595), (80, 1552), (96, 1500),
    (96, 1456), (96, 1405), (108, 1365),
)
_CATERPILLAR_GUIDE_UPPER = (
    (108, 1380), (112, 1300), (168, 1220), (186, 1152), (174, 1080),
    (156, 1000), (128, 928), (170, 870), (195, 816), (176, 740),
    (128, 683),
)
_ELEVATOR_PROPERTIES = 0x0E16
_ELEVATOR_STATUS = 0x0E18


_ALPHA_PB_IGT_FRAMES = 0x09DA
_ALPHA_PB_INVULN = 0x18A8
_ALPHA_PB_KNOCKBACK = 0x18AA
_ALPHA_PB_INBOUND_GUIDE = (
    (728, 139), (685, 139), (635, 95), (580, 80),
    (540, 94), (478, 90), (430, 125), (341, 171),
)
_ALPHA_PB_INBOUND_FAST_GUIDE = (
    (728, 139), (660, 120), (560, 115), (460, 120), (380, 155), (341, 171),
)
_ALPHA_PB_RETURN_FAST_GUIDE = (
    (341, 171), (400, 150), (490, 125), (580, 120), (670, 125), (752, 139),
)
_ALPHA_PB_INBOUND_CHORDS = (
    "L+B", "L+B/L+B+l", "L+B+A", "L+B+A+X", "L+B+X",
    "L+A", "L+X", "L", "X", "A",
    "L+B+D", "L+B+A+D", "D", "U", "L+B+l", "L+B+l+X", "-",
)
_ALPHA_PB_INBOUND_FAST_CHORDS = (
    "L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+B+l+X", "L+l+X",
    "L+A", "L+X", "L", "A", "X", "D", "R+B+A", "R+A", "-",
)
_ALPHA_PB_RETURN_FAST_CHORDS = (
    "R+B", "R+B+A", "R+B+X", "R+B+A+X", "R+B+r+X", "R+A", "R+X", "R", "A", "L+B+A", "-",
)
_ALPHA_PB_RETURN_0DMG_GUIDE = (
    (341, 171), (415, 135), (490, 90), (575, 85), (655, 105), (745, 139),
)
# ShinyZeni 40:22 WR (NmMx9s-77Qo) 110f 1-hit inbound (right-turn Boyon damage boost).
_ALPHA_PB_WR_IN = (
    (6, "B+L"), (20, "B+L+A"), (1, "B+L"), (9, "B+L+A"), (3, "B+A"), (4, "B+R+A"),
    (5, "B+A"), (45, "B+L+A"), (5, "B+U+L+A"), (5, "B+U+L+A+X"), (2, "B+U+L+X"), (14, "B+L"),
)


def _try_alpha_pb_wr_in(session: ControllerSession, *, max_damage: int, label: str) -> bool:
    """Race Zeni's 110f WR inbound over small entry offsets on a read-only rollout."""
    import numpy as np
    from super_metroid.dev.common import make_search_env
    from super_metroid.routes.skills.beam import chord

    env = getattr(session, "env", None)
    if env is None or max_damage < 10:
        return False
    snap = env.em.get_state()
    base = np.stack([chord(c) for n, c in _ALPHA_PB_WR_IN for _ in range(n)])
    b_l = chord("B+L")
    e0 = int(session.state.health)
    same_core = type(env).__name__ == "FastEnv"
    search_env = env if same_core else make_search_env(skip_dsp=True)
    if not same_core:
        search_env.reset()
    best = None
    try:
        for off in range(-4, 5):
            search_env.em.set_state(snap)
            tape = np.vstack([np.repeat(b_l[None], -off, axis=0), base]) if off < 0 else base[off:]
            for idx, a in enumerate(tape, 1):
                search_env.em.set_button_mask(a, 0)
                search_env.em.step()
                r = search_env.get_ram()
                hp = int(r[0x09C2]) | (int(r[0x09C3]) << 8)
                if e0 - hp > max_damage:
                    break
                max_pb = int(r[0x09D0]) | (int(r[0x09D1]) << 8)
                if max_pb > 0:
                    cand = (idx, -hp, off, tape[:idx].copy())
                    if best is None or cand[:2] < best[:2]:
                        best = cand
                    break
    finally:
        if same_core:
            env.em.set_state(snap)
            env.data.update_ram()
        else:
            search_env.close()
    if best is None:
        return False
    frames, neg_hp, off, acts = best
    for a in acts:
        session.step(a, f"{label}_wr_in")
    print(f"[{label}] WR inbound: PB at {frames}f (offset {off:+d}, E={-neg_hp})", flush=True)
    return True


def _wait_alpha_pb_message(session: ControllerSession, *, label: str) -> None:
    picked = session.frame
    igt = read_wram_u16(session.env, _ALPHA_PB_IGT_FRAMES)
    frozen = 0
    for _ in range(600):
        hold(session, 1, "RIGHT", "B", reason=f"{label}_message")
        now = read_wram_u16(session.env, _ALPHA_PB_IGT_FRAMES)
        if now == igt:
            frozen += 1
        elif frozen >= 5:
            print(f"[{label}] forced wait: message box {session.frame - picked}f", flush=True)
            return
        igt = now
    raise TimeoutError(f"{label}: Power Bomb message did not close")


def play_alpha_pb_return_fast(
    session: ControllerSession,
    *,
    max_damage: int = 0,
) -> SuperMetroidState:
    """Alpha Power Bomb Room (0xA3AE -> 0xA322) fast crossing with pre-opened door."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "alpha_pb_return_fast"
    require_room(session, ROOM_ALPHA_PB, label)
    energy = session.state.health
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    st = session.state
    if max_damage > 0:
        # Clean 14f RIGHT+B run-up off the Chozo pedestal avoids the early jump-bonk (~129f vs 138f).
        def _run_10dmg(sess: Any, pre_run: int) -> SuperMetroidState:
            for _ in range(pre_run):
                hold(sess, 1, "RIGHT", "B", reason=f"{label}_prerun")
            s1 = sess.state
            fast_spec = BeamSpec(
                room=ROOM_ALPHA_PB,
                guide=((s1.samus_x, s1.samus_y),) + _ALPHA_PB_RETURN_FAST_GUIDE[1:],
                chords=with_pumps(_ALPHA_PB_RETURN_FAST_CHORDS + ("L+B+A+X", "B+A+X", "R+B+D+A+X")),
                goal="door",
                goal_x=(730, 768),
                goal_y=(90, 155),
                goal_grounded=False,
                chunk=2,
                width=400,
                per_cell=44,
                tube=130.0,
                speed_weight=12.0,
                energy_weight=0.5,
                no_damage=False,
                max_damage=max_damage,
                max_frames=200,
                extra_frames=10,
                watch=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000), (_ALPHA_PB_INVULN, 8), (_ALPHA_PB_KNOCKBACK, 1)),
                reward=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 8, 25.0), (_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 0, 60.0)),
                smooth=False,
            )
            leave = play_door_leg(sess, (fast_spec,), ROOM_CATERPILLAR, label=label, keep=4, settle_frames=280)
            if leave.health < energy - max_damage:
                raise RuntimeError(f"{label}: damage {energy - leave.health} exceeded budget {max_damage}")
            return leave

        env = getattr(session, "env", None)
        if env is not None and st.samus_x <= 355:
            from super_metroid.routes.skills.race import best_line

            try:
                best_line(
                    session,
                    (
                        ("pre14", lambda s: _run_10dmg(s, 14)),
                        ("pre0", lambda s: _run_10dmg(s, 0)),
                    ),
                    label=f"{label}_out10",
                )
                return session.state
            except TimeoutError:
                pass
        else:
            try:
                return _run_10dmg(session, 14 if st.samus_x <= 355 else 0)
            except TimeoutError:
                pass

    fast0 = BeamSpec(
        room=ROOM_ALPHA_PB,
        guide=((st.samus_x, st.samus_y),) + _ALPHA_PB_RETURN_0DMG_GUIDE[1:],
        chords=with_pumps(_ALPHA_PB_RETURN_CHORDS),
        goal="door",
        goal_x=(730, 768),
        goal_y=(90, 155),
        goal_grounded=False,
        chunk=3,
        width=400,
        per_cell=48,
        tube=115.0,
        speed_weight=12.0,
        max_frames=220,
        extra_frames=12,
        watch=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000),),
        reward=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 8, 25.0), (_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 0, 60.0)),
        no_damage=True,
        smooth=False,
    )
    try:
        leave = play_door_leg(session, (fast0,), ROOM_CATERPILLAR, label=f"{label}_0dmg", keep=6, settle_frames=280)
        if leave.health >= energy:
            return leave
    except TimeoutError:
        pass
    guide = ((st.samus_x, st.samus_y),) + _ALPHA_PB_RETURN_GUIDE[1:]
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ALPHA_PB,
            guide=guide,
            chords=with_pumps(_ALPHA_PB_RETURN_CHORDS),
            goal="door",
            goal_x=(730, 768),
            goal_y=(90, 155),
            goal_grounded=False,
            chunk=3,
            width=360,
            per_cell=45,
            tube=60.0,
            speed_weight=10.0,
            max_frames=260,
            extra_frames=12,
            watch=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000),),
            reward=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 0, 15.0),),
            no_damage=True,
            smooth=True,
        ),
        label=label,
    )
    leave = wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=280, label=label)
    if leave.health < energy:
        raise RuntimeError(f"{label}: took damage returning to Caterpillar Room")
    return leave


def _play_alpha_pb_in_and_out(
    session: ControllerSession,
    *,
    in_dmg: int,
    out_dmg: int,
    min_exit_hp: int,
    label: str,
) -> SuperMetroidState:
    """Run one (in_dmg, out_dmg) inbound + message box + outbound plan."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps

    energy = session.state.health
    st0 = session.state
    if not (in_dmg >= 10 and _try_alpha_pb_wr_in(session, max_damage=in_dmg, label=label)):
        try:
            if in_dmg > 0:
                in_spec = BeamSpec(
                    room=ROOM_ALPHA_PB,
                    guide=((st0.samus_x, st0.samus_y),) + _ALPHA_PB_INBOUND_FAST_GUIDE[1:],
                    chords=with_pumps(_ALPHA_PB_INBOUND_FAST_CHORDS),
                    goal="power_bombs",
                    goal_x=(315, 370),
                    goal_y=(130, 188),
                    chunk=2,
                    width=400,
                    per_cell=40,
                    speed_weight=10.0,
                    energy_weight=0.5,
                    tube=125.0,
                    max_frames=220,
                    extra_frames=8,
                    no_damage=False,
                    max_damage=in_dmg,
                    watch=((_ALPHA_PB_INVULN, 8), (_ALPHA_PB_KNOCKBACK, 1)),
                    smooth=False,
                )
            else:
                in_spec = BeamSpec(
                    room=ROOM_ALPHA_PB,
                    guide=((st0.samus_x, st0.samus_y),) + _ALPHA_PB_INBOUND_GUIDE[1:],
                    chords=with_pumps(_ALPHA_PB_INBOUND_CHORDS),
                    goal="power_bombs",
                    goal_x=(315, 370),
                    goal_y=(130, 188),
                    chunk=2,
                    width=360,
                    per_cell=40,
                    speed_weight=12.0,
                    tube=120.0,
                    max_frames=200,
                    extra_frames=8,
                    no_damage=True,
                    smooth=False,
                )
            play_beam(session, in_spec, label=f"{label}_in")
        except TimeoutError:
            play_alpha_pb_collect_search(session)
    _wait_alpha_pb_message(session, label=label)
    if session.state.health < energy - in_dmg:
        raise RuntimeError(f"{label}: took excessive damage collecting Alpha Power Bombs")
    rem_dmg = min(out_dmg, max(0, session.state.health - min_exit_hp))
    return play_alpha_pb_return_fast(session, max_damage=rem_dmg)


def play_alpha_pb_collect_and_return(
    session: ControllerSession,
    *,
    min_exit_hp: int = 50,
) -> SuperMetroidState:
    """Collect Alpha Power Bombs with WR/beam lines and return east within HP budget.

    ``min_exit_hp`` is 50 because Phantoon (R053) fights in its low-entry mode
    below that: from E67, leaving at E47 cost R053 +1,955f; one hit total
    (leaving E57) keeps the normal fight. When budget allows exactly one 10-HP
    hit (10..19), races WR 1-hit inbound + 0-dmg outbound against 0-dmg inbound
    + 1-hit outbound via :func:`best_line` and replays the fastest winner.
    """
    label = "alpha_pb_collect_and_return"
    require_room(session, ROOM_ALPHA_PB, label)
    energy = session.state.health
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_carry_entry")
    ensure_beam_ready(session, label=label)
    budget = max(0, energy - min_exit_hp)
    if budget >= 20:
        return _play_alpha_pb_in_and_out(
            session, in_dmg=10, out_dmg=10, min_exit_hp=min_exit_hp, label=label
        )
    if budget >= 10 and getattr(session, "env", None) is not None:
        from super_metroid.routes.skills.race import best_line

        min_keep = max(min_exit_hp, energy - 10)
        best_line(
            session,
            (
                ("wr_in_0out", lambda s: _play_alpha_pb_in_and_out(s, in_dmg=10, out_dmg=0, min_exit_hp=min_keep, label=f"{label}_a")),
                ("0in_10out", lambda s: _play_alpha_pb_in_and_out(s, in_dmg=0, out_dmg=10, min_exit_hp=min_keep, label=f"{label}_b")),
            ),
            cost=lambda frames, st, _name: float(frames) + (10000.0 if st.health < min_keep else 0.0),
            label=label,
        )
        return session.state
    if budget >= 10:
        return _play_alpha_pb_in_and_out(
            session, in_dmg=0, out_dmg=10, min_exit_hp=max(min_exit_hp, energy - 10), label=label
        )
    return _play_alpha_pb_in_and_out(
        session, in_dmg=0, out_dmg=0, min_exit_hp=min_exit_hp, label=label
    )


def _caterpillar_climb_legs() -> tuple[Any, Any]:
    """The lower (shot blocks) and upper (wall kicks to the pad) climb legs."""
    from super_metroid.routes.skills.beam import BeamSpec

    climb = dict(
        room=ROOM_CATERPILLAR, chunk=3, width=400, per_cell=40, speed_weight=6.0, extra_frames=15,
        no_damage=True, smooth=True, max_drop=32, miss_cost=60.0, footing_quota=0.25,
    )
    lower = BeamSpec(
        guide=_CATERPILLAR_GUIDE_LOWER, chords=_CATERPILLAR_CHORDS_LOWER, goal="region",
        goal_x=(30, 165), goal_y=(1335, 1415), goal_grounded=False, tube=80.0, max_frames=400,
        watch=_CATERPILLAR_WATCH_LOWER, reward=_CATERPILLAR_REWARD_LOWER, **climb,
    )
    upper = BeamSpec(
        guide=_CATERPILLAR_GUIDE_UPPER, chords=_CATERPILLAR_CHORDS_UPPER, goal="region",
        goal_x=(124, 132), goal_y=(680, 686), goal_grounded=True, tube=92.0, max_frames=420, **climb,
    )
    return lower, upper


def _ride_caterpillar_elevator(session: ControllerSession, *, label: str, energy: int, started: int) -> SuperMetroidState:
    """Board the elevator from the pad and settle in Red Brinstar Elevator Room."""
    climbed = session.frame - started
    boarded_at: int | None = None
    for frame in range(750):
        st = session.state
        if int(st.room_id) == ROOM_RED_BRINSTAR_ELEVATOR:
            if st.game_state == 8 and not st.door_transition:
                if st.health < energy:
                    raise RuntimeError(f"{label}: took damage climbing Caterpillar Room")
                print(
                    f"[{label}] climb {climbed}f, board +{boarded_at or 0}f, "
                    f"total {session.frame - started}f",
                    flush=True,
                )
                return st
            hold(session, 1, reason=f"{label}_elevator_settle")
            continue
        if int(st.room_id) != ROOM_CATERPILLAR:
            raise RuntimeError(f"{label}: unexpected room 0x{int(st.room_id):04X}")
        elev_prop = read_wram_u16(session.env, _ELEVATOR_PROPERTIES)
        elev_stat = read_wram_u16(session.env, _ELEVATOR_STATUS)
        if st.game_state in (9, 11) or st.pose == 155 or elev_stat != 0:
            if boarded_at is None:
                boarded_at = frame
            hold(session, 1, reason=f"{label}_elevator_ride")
        elif elev_prop == 1 and 121 <= st.samus_x <= 135 and st.velocity_x == 0 and st.momentum_x == 0:
            hold(session, 1, "UP", reason=f"{label}_elevator_board")
        elif st.samus_x < 123:
            hold(session, 1, "RIGHT", reason=f"{label}_elevator_center_right")
        elif st.samus_x > 133:
            hold(session, 1, "LEFT", reason=f"{label}_elevator_center_left")
        else:
            hold(session, 1, "L", reason=f"{label}_elevator_brake")
    raise TimeoutError(f"{label}: Caterpillar elevator ride timed out: {session.state}")


_CATERPILLAR_GUIDE_LOWER_FAST = (
    (39, 1931), (78, 1895), (105, 1845), (72, 1795), (50, 1744),
    (52, 1690), (88, 1640), (88, 1595), (58, 1552), (88, 1500),
    (88, 1456), (88, 1405), (108, 1365),
)


def play_caterpillar_to_elevator_searched(
    session: ControllerSession, *, take_super: bool = True,
) -> SuperMetroidState:
    """Caterpillar Room (0xA322 -> 0x962A) fast wall-kick climb and elevator ride.

    ``take_super`` kills the row-80 ledge Cacatac in motion (1 Missile when
    available, ~+15f) for +1 Super (E>=50), unlocking R052's Super-eye line
    (-226f, saving 3 Missiles so Phantoon enters with M=9 instead of M=7).
    """
    from dataclasses import replace

    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.skills.beam import BeamSpec, play_climb, with_pumps

    label = "caterpillar_to_elevator_searched"
    require_room(session, ROOM_CATERPILLAR, label)
    energy = session.state.health
    ensure_beam_ready(session, label=label)
    started = session.frame
    env = getattr(session, "env", None)
    if env is not None:
        snap = env.em.get_state()
        try:
            from super_metroid.routes.skills.race import RecordingRolloutSession

            cap = RecordingRolloutSession(env)
            lower = BeamSpec(
                room=ROOM_CATERPILLAR,
                guide=_CATERPILLAR_GUIDE_LOWER_FAST,
                chords=with_pumps(_CATERPILLAR_CHORDS_LOWER + ("U+L+X", "U+R+X")),
                goal="region",
                goal_x=(30, 165),
                goal_y=(1335, 1415),
                goal_grounded=False,
                chunk=2,
                width=360,
                per_cell=40,
                tube=88.0,
                speed_weight=12.0,
                max_frames=280,
                extra_frames=4,
                no_damage=True,
                smooth=False,
                max_drop=32,
                miss_cost=60.0,
                footing_quota=0.25,
                watch=_CATERPILLAR_WATCH_LOWER,
                reward=_CATERPILLAR_REWARD_LOWER,
            )
            snap_lo = env.em.get_state()
            try:
                play_climb(cap, (lower,), label=f"{label}_low")
            except TimeoutError:
                # The fast lower guide misses from some entries; the base leg still
                # reaches the ledge, so the Super grab below runs either way.
                print(f"[{label}] fast lower fallback: base lower leg", flush=True)
                env.em.set_state(snap_lo)
                env.data.update_ram()
                del cap.actions[:]
                base_lower, _ = _caterpillar_climb_legs()
                play_climb(cap, (base_lower,), label=f"{label}_low_fb")
            # Grab +1 Super from the row-80 ledge Cacatac when E>=50 and Supers < max,
            # so R052 enters with S>=2 and Supers Phantoon's Gadora (the WR line).
            st1 = cap.state
            supers0 = int(st1.super_missiles)
            low = st1.health + st1.reserve_health < 50
            want_super = take_super and not low and supers0 < int(st1.max_super_missiles)
            # Below 50 the Cacatac drops energy instead: take it when it lifts Samus to
            # 50+, so Phantoon (R053) does not fight in its low-entry mode (+1,955f
            # from E47 on 2026-12-16).
            want_energy = take_super and low and st1.reserve_health == 0 and 45 <= st1.health < 50
            if want_super or want_energy:
                prize = ((_SUPERS, 1, supers0 + 1),) if want_super else ((_HEALTH, 50, 1),)
                ledge = [e for e in list_enemies(cap) if e.enemy_id == _CACATAC and 1200 <= e.y <= 1320]
                if ledge:
                    hp = 0x0F8C + 0x40 * ledge[0].slot
                    snap_s = env.em.get_state()
                    n_s = len(cap.actions)
                    got_prize = False
                    # Fast 1-Missile kill (100 dmg > 60 HP, ~+15f net) when Missiles >= 1.
                    m0 = int(cap.state.missiles)
                    if m0 >= 1:
                        try:
                            if int(cap.state.selected_item) != 1:
                                hold(cap, 1, "SELECT", reason=f"{label}_sel_m")
                            take_m = BeamSpec(
                                room=ROOM_CATERPILLAR,
                                guide=((cap.state.samus_x, cap.state.samus_y), (112, 1300), (168, 1283), (185, 1283)),
                                chords=with_pumps(
                                    _CATERPILLAR_CHORDS_UPPER
                                    + ("R+X", "R+A+X", "R+B+X", "R+B+A+X", "X", "L+X", "r+R+X", "r+R+A+X", "r+R+B+A+X", "r+R+B+X", "U+X", "U+R+A+X")
                                ),
                                goal="region",
                                goal_x=(80, 225),
                                goal_y=(1150, 1340),
                                goal_words=prize,
                                chunk=2,
                                width=400,
                                per_cell=44,
                                tube=104.0,
                                speed_weight=10.0,
                                lookahead_segs=2,
                                max_frames=180,
                                extra_frames=6,
                                no_damage=True,
                                smooth=False,
                                watch=((hp, 20), (0x09C6, 1), (_FRAME, 6)),
                                reward=((hp, 1, 0, 220.0), (*prize[0], 350.0)),
                                need=((0x09C6, 1, m0), (0x09C6, 1, m0 - 1)),
                            )
                            play_climb(cap, (take_m,), label=f"{label}_m_super")
                            if int(cap.state.selected_item) != 0:
                                hold(cap, 1, "Y", reason=f"{label}_beam")
                            got_prize = True
                        except TimeoutError as exc:
                            print(f"[{label}] missile {'super' if want_super else 'energy'} grab fallback ({str(exc)[:70]})", flush=True)
                            env.em.set_state(snap_s)
                            env.data.update_ram()
                            del cap.actions[n_s:]
                    if not got_prize:
                        take = BeamSpec(
                            room=ROOM_CATERPILLAR,
                            guide=((cap.state.samus_x, cap.state.samus_y), (108, 1380), (112, 1300), (168, 1270), (168, 1220), (186, 1152)),
                            chords=_CATERPILLAR_SHOOT_CHORDS,
                            goal="region",
                            goal_x=(30, 225),
                            goal_y=(1000, 1340),
                            goal_words=prize,
                            chunk=3,
                            width=400,
                            per_cell=40,
                            tube=92.0,
                            speed_weight=6.0,
                            max_frames=320,
                            extra_frames=15,
                            no_damage=True,
                            smooth=True,
                            watch=((_CHARGE, 8), (hp, 10), *_SHOTS, (_FRAME, 6)),
                            reward=((hp, 20, 2, 20.0), (hp, 20, 1, 40.0), (hp, 1, 0, 60.0), (*prize[0], 150.0)),
                        )
                        try:
                            play_climb(cap, (take,), label=f"{label}_super")
                        except TimeoutError as exc:
                            print(f"[{label}] {'super' if want_super else 'energy'} grab skipped ({str(exc)[:80]})", flush=True)
                            env.em.set_state(snap_s)
                            env.data.update_ram()
                            del cap.actions[n_s:]

            st2 = cap.state
            rest = tuple(p for p in _CATERPILLAR_GUIDE_UPPER if p[1] < st2.samus_y) or _CATERPILLAR_GUIDE_UPPER[-1:]
            guide_hi = ((st2.samus_x, st2.samus_y),) + rest
            upper = BeamSpec(
                room=ROOM_CATERPILLAR,
                guide=guide_hi,
                chords=with_pumps(_CATERPILLAR_CHORDS_UPPER),
                goal="region",
                goal_x=(123, 133),
                goal_y=(680, 686),
                goal_grounded=True,
                chunk=2,
                width=380,
                per_cell=44,
                tube=115.0,
                speed_weight=8.0,
                lookahead_segs=2,
                max_frames=340,
                extra_frames=4,
                no_damage=True,
                smooth=False,
                max_drop=48,
                miss_cost=45.0,
                footing_quota=0.25,
            )
            snap_hi = env.em.get_state()
            n_low = len(cap.actions)
            try:
                play_climb(cap, (upper,), label=f"{label}_hi")
            except TimeoutError as exc:
                print(f"[{label}] fast upper fallback: {exc}", flush=True)
                env.em.set_state(snap_hi)
                env.data.update_ram()
                del cap.actions[n_low:]
                _, base_upper = _caterpillar_climb_legs()
                play_climb(cap, (replace(base_upper, guide=guide_hi, tube=100.0),), label=f"{label}_hi_fb")
            actions = cap.actions
            env.em.set_state(snap)
            env.data.update_ram()
            for act in actions:
                session.step(act, label)
            return _ride_caterpillar_elevator(session, label=label, energy=energy, started=started)
        except TimeoutError as exc:
            print(f"[{label}] fast climb fallback: {exc}", flush=True)
            env.em.set_state(snap)
            env.data.update_ram()
    play_climb(session, _caterpillar_climb_legs(), label=label)
    return _ride_caterpillar_elevator(session, label=label, energy=energy, started=started)


# The Cacatac on the ledge beside the climb (row 80) drops a Super 254 times in
# 255 once health plus reserve is 50 or more (``ghz_to_red`` has the drop rule).
# The one on the platform above (row 71) is out of the climb's line of fire.
_CACATAC = 0xCFFF
_SUPERS, _CHARGE, _FRAME, _HEALTH = 0x09CA, 0x0CD0, 0x05B6, 0x09C2
_SHOTS = ((0x0B64, 8), (0x0B66, 8), (0x0B68, 8))
_CATERPILLAR_SHOOT_CHORDS = _CATERPILLAR_CHORDS_UPPER + ("U+X", "U+A+X", "R+X", "L+X", "R+A+X", "L+A+X", "D+X", "X")


def play_prkd_caterpillar_super_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """PRKD: the searched climb, taking the ledge Cacatac's Super on the way up."""
    from dataclasses import replace

    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.skills.beam import BeamSpec, play_climb

    label = "prkd_caterpillar_super"
    require_room(session, ROOM_CATERPILLAR, label)
    energy = session.state.health
    if energy + session.state.reserve_health < 50:
        raise RuntimeError(f"{label}: under 50 energy a Cacatac drops energy, not a Super ({energy})")
    supers = int(session.state.super_missiles)
    if supers >= int(session.state.max_super_missiles):
        raise RuntimeError(f"{label}: Supers already full, the Cacatac would drop nothing useful")
    ledge = [e for e in list_enemies(session) if e.enemy_id == _CACATAC and 1200 <= e.y <= 1320]
    if not ledge:
        raise RuntimeError(f"{label}: no Cacatac on the ledge beside the climb")
    hp = 0x0F8C + 0x40 * ledge[0].slot
    ensure_beam_ready(session, label=label)
    started = session.frame
    lower, upper = _caterpillar_climb_legs()
    play_climb(session, (lower,), label=f"{label}_lower")
    # Each 20-damage hit scores; the frame counter keeps the 31f wait for the drop apart from a loop.
    take = BeamSpec(
        room=ROOM_CATERPILLAR, guide=((108, 1380), (112, 1300), (168, 1270), (168, 1220), (186, 1152)),
        chords=_CATERPILLAR_SHOOT_CHORDS, goal="region", goal_x=(30, 220), goal_y=(1000, 1300),
        goal_words=((_SUPERS, 1, supers + 1),), chunk=3, width=400, per_cell=40, tube=92.0, speed_weight=6.0,
        max_frames=600, extra_frames=15, no_damage=True, smooth=True,
        watch=((_CHARGE, 8), (hp, 10), *_SHOTS, (_FRAME, 6)),
        reward=((hp, 20, 2, 20.0), (hp, 20, 1, 40.0), (hp, 1, 0, 60.0), (_SUPERS, 1, supers + 1, 150.0)),
    )
    play_climb(session, (take,), label=f"{label}_take")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    rest = tuple(p for p in _CATERPILLAR_GUIDE_UPPER if p[1] < here[1])
    play_climb(session, (replace(upper, guide=(here, *rest)),), label=f"{label}_upper")
    return _ride_caterpillar_elevator(session, label=label, energy=energy, started=started)


# Red Brinstar Elevator Room: one cap block of the yellow ceiling door (16 wide).
_ELEVATOR_DOOR_CAP = 0x10002 + 2 * (2 * 16 + 6)
_POWER_BOMB_RADIUS = 0x0CEA
_POWER_BOMB_FUSE = 0x0C86
_ELEVATOR_EXIT_GUIDE = (
    (126, 180), (96, 170), (80, 140), (75, 100), (90, 85), (110, 91), (128, 70),
    (128, 40), (128, 0),
)
_ELEVATOR_EXIT_CHORDS = (
    "-", "U", "A", "L", "R", "L+A", "R+A", "U+A", "L+B", "R+B", "X", "U+X",
)
# The ride takes input again a few frames before it stops at y=168.
_ELEVATOR_CONTROL_Y = 174


def play_elevator_to_kihunter_bombed(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator (0x962A -> 0x948C): open the ceiling door and climb out.

    With Wave Beam and Hi-Jump (late-game return, R175), fires a single UP+X Wave
    shot through the r07 platform as the elevator stops (zero PB spent, ~300f).
    Otherwise (early game, R46), lays a mid-air Power Bomb and climbs as it opens.
    """
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "elevator_to_kihunter_bombed"
    require_room(session, ROOM_RED_BRINSTAR_ELEVATOR, label)
    st_in = session.state
    if (st_in.equipped_beams & 0x0001) and (st_in.equipped_items & 0x0100):
        for _ in range(200):
            if read_wram_u16(session.env, _ELEVATOR_STATUS) == 0 and session.state.samus_y <= 176:
                break
            hold(session, 1, *(("Y",) if session.state.selected_item else ()), reason=f"{label}_ride")
        hold(session, 1, "LEFT", *(("Y",) if session.state.selected_item else ()), reason=f"{label}_step")
        for _ in range(8):
            if session.state.pose in (3, 4):
                break
            hold(session, 1, "UP", reason=f"{label}_aim")
        hold(session, 1, "UP", "X", reason=f"{label}_wave_door")
        st0 = session.state
        wave_guide = (
            (st0.samus_x, st0.samus_y), (96, 170), (72, 140), (70, 96), (95, 80), (128, 65), (128, 32),
        )
        wave_chords = _ELEVATOR_EXIT_CHORDS + ("L+A+B", "R+A+B", "U+A+X")
        wave_spec = BeamSpec(
            room=ROOM_RED_BRINSTAR_ELEVATOR,
            guide=wave_guide,
            chords=wave_chords,
            goal="door",
            goal_x=(90, 166),
            goal_y=(0, 60),
            chunk=2,
            width=360,
            per_cell=45,
            tube=65.0,
            speed_weight=6.0,
            no_damage=True,
            max_frames=100,
            extra_frames=8,
            max_drop=80,
            miss_cost=15.0,
            footing_quota=0.2,
            watch=((_ELEVATOR_DOOR_CAP, 0x1000),),
            reward=((_ELEVATOR_DOOR_CAP, 0x1000, 8, 80.0), (_ELEVATOR_DOOR_CAP, 0x1000, 0, 160.0)),
            smooth=False,
        )
        return play_door_leg(session, (wave_spec,), ROOM_CRATERIA_KIHUNTER, label=f"{label}_wave", settle_frames=300, keep=8)

    for _ in range(200):
        if session.state.samus_y <= _ELEVATOR_CONTROL_Y:
            break
        hold(session, 1, reason=f"{label}_ride")
    bombs = session.state.power_bombs
    if bombs < 1:
        raise RuntimeError(f"{label}: the ceiling door needs one Power Bomb")
    hold(session, 8, "RIGHT", "A", reason=f"{label}_jump")
    for buttons in (("DOWN",), ("DOWN",), (), ("DOWN",), ("DOWN",), ()):
        hold(session, 1, *buttons, reason=f"{label}_morph")
    for _ in range(8):
        if session.state.selected_item == 3:
            break
        hold(session, 1, "SELECT", reason=f"{label}_select")
        hold(session, 1, reason=f"{label}_select")
    for _ in range(4):
        hold(session, 2, "X", reason=f"{label}_lay")
        if session.state.power_bombs < bombs:
            break
        hold(session, 2, reason=f"{label}_lay")
    if session.state.power_bombs >= bombs:
        raise RuntimeError(f"{label}: Power Bomb was not laid: {session.state}")
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_BRINSTAR_ELEVATOR,
            guide=_ELEVATOR_EXIT_GUIDE,
            chords=_ELEVATOR_EXIT_CHORDS,
            goal="door",
            goal_x=(90, 166),
            goal_y=(0, 60),
            chunk=2,
            width=700,
            per_cell=60,
            tube=120.0,
            speed_weight=4.0,
            no_damage=True,
            max_frames=260,
            extra_frames=9,
            smooth=True,
            watch=((_POWER_BOMB_RADIUS, 0x800), (_ELEVATOR_DOOR_CAP, 0x1000), (_POWER_BOMB_FUSE, 8)),
            reward=((_ELEVATOR_DOOR_CAP, 0x1000, 0, 60.0), (_ELEVATOR_DOOR_CAP, 0x1000, 8, 30.0)),
        ),
        label=label,
    )
    hold(session, 4, "UP", reason=f"{label}_door")
    return wait_ordinary_room(session, ROOM_CRATERIA_KIHUNTER, settle_frames=300, label=label)


def play_caterpillar_to_elevator_cacatac(session: ControllerSession) -> SuperMetroidState:
    """R45 with the ledge Cacatac taken on the climb (``take_super=True``).

    Charge Beam is in hand from Big Pink, so one charged shot (60 damage) kills the
    60-HP Cacatac; at E+reserve >= 50 its drop is a Super 254 times in 255.
    """
    return play_caterpillar_to_elevator_searched(session, take_super=True)


__all__ = [
    "ROOM_ALPHA_PB",
    "ROOM_CATERPILLAR",
    "play_alpha_pb_collect_and_return",
    "play_alpha_pb_return_fast",
    "play_caterpillar_to_elevator_cacatac",
    "play_alpha_pb_to_caterpillar",
    "play_alpha_pb_to_caterpillar_search",
    "play_caterpillar_to_elevator",
    "play_caterpillar_to_elevator_searched",
    "play_elevator_to_kihunter",
    "play_elevator_to_kihunter_bombed",
    "play_kihunter_to_moat",
    "play_prkd_caterpillar_super_to_elevator",
    "play_prkd_kihunter_to_moat",
]

