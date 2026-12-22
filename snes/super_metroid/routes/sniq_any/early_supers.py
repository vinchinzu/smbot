"""Chunk B (Rows 34-37): Stocked Main Shaft -> Early Supers -> Reserve Tank -> Early Supers return.

Route-defining Sniq Any% (#3653M, KRDP) sequence:
- Row 34 (``0x9AD9 -> 0x9BC8``): ride the Green Brinstar elevator down, unlock
  the Early Supers red door (5 Missiles), climb two ledges to ``y=987``, snipe
  nearby Zeelas with live ROM-lookahead drop timing to refill ``5/5`` Missiles,
  and enter Early Supers Room stocked for the second red door.
- Row 35 (``0x9BC8 -> 0x9C07``): hop onto the ``y=347`` crumble bridge, cross
  before the shutters close via ``tas_follow``, open the east red door
  (``PLM 0xC88A``) with 5 Missiles, and dash into Brinstar Reserve Tank Room.
- Row 36 (``0x9C07 -> 0x9BC8``): collect the Brinstar Reserve Tank only
  (skipping both Reserve Room Missile packs) and exit west with running speed.
- Row 37 (``0x9BC8 -> 0x9AD9``): wall-jump up the east shaft from row 36's live
  leave, collect Early Supers (skipping Bridge Missile), drop down the left
  chute, and exit west to Green Brinstar Main Shaft.
"""

from __future__ import annotations

import numpy as np

from retro_harness.fastcore.pool import SearchContext, get_pool
from super_metroid.dev.common import SearchEnvFactory, make_search_env, rollout_jobs, state_backend
from super_metroid.ram import (
    ADDR_MAX_RESERVE_HEALTH,
    ADDR_MAX_SUPER_MISSILES,
    SuperMetroidState,
    parse_env_state,
)
from super_metroid.routes.controller_common import require_room
from super_metroid.routes.rooms.brinstar.early_supers import drops, zeelas
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam
from super_metroid.routes.skills.tas_follow import Follow, Seed, _follow, _live, cost
from super_metroid.routes.sniq_any.slices import (
    FAST_CHORDS,
    FAST_SHIFTS,
    follow_pickup_leg,
    load_row_slice,
)

ROOM_GREEN_MAIN_SHAFT = 0x9AD9
ROOM_EARLY_SUPERS = 0x9BC8
ROOM_BRINSTAR_RESERVE = 0x9C07

_DOOR_MAIN_SHAFT_TO_EARLY_SUPERS = 0x8CD6
_DOOR_EARLY_SUPERS_EAST = 0x8D5A
_DOOR_RESERVE_WEST = 0x8D66
_DOOR_EARLY_SUPERS_WEST = 0x8D4E

_BRIDGE_CHORDS = tuple(c for c in FAST_CHORDS if c != "SELECT") + ("R+B+r", "R+B+l", "L+B+r", "L+B+l")
_ADDR_MISSILES = 0x09C6


def _fast_zeelas(fenv) -> list[tuple[int, int, int]]:
    ram = fenv.wram
    out = []
    for slot in range(16):
        b = 0x0F78 + slot * 0x40
        if (int(ram[b]) | (int(ram[b + 1]) << 8)) == 0xDC7F:
            out.append((
                int(ram[b + 2]) | (int(ram[b + 3]) << 8),
                int(ram[b + 6]) | (int(ram[b + 7]) << 8),
                int(ram[b + 0x14]) | (int(ram[b + 0x15]) << 8),
            ))
    return out


def _fast_drops(fenv) -> list[tuple[str, int, int]]:
    ram = fenv.wram
    out = []
    for slot in range(18):
        if (int(ram[0x1997 + 2 * slot]) | (int(ram[0x1998 + 2 * slot]) << 8)) != 0xF345:
            continue
        loop = int(ram[0x1B47 + 2 * slot]) | (int(ram[0x1B48 + 2 * slot]) << 8)
        kind = (
            "pop" if loop < 0xED8D else "small" if loop < 0xEDA3 else "big" if loop < 0xEDB9
            else "missile" if loop < 0xEDCF else "other"
        )
        dx = int(ram[0x1A4B + 2 * slot]) | (int(ram[0x1A4C + 2 * slot]) << 8)
        dy = int(ram[0x1A93 + 2 * slot]) | (int(ram[0x1A94 + 2 * slot]) << 8)
        out.append((kind, dx, dy))
    return out


def _snipe_missile_zeela(
    fenv,
    session: ControllerSession,
    face_btn: str,
    aims: tuple[tuple[str, str], ...],
    *,
    spot_x: int | None = None,
    max_wait: int = 160,
    max_y: int = 1005,
) -> tuple[int, int] | None:
    """ROM-lookahead snipe on ``fastcore``: fewest frames to kill a Zeela with a missile drop."""
    base = session.env.em.get_state()
    fenv.em.set_state(base)
    alive0 = len(_fast_zeelas(fenv))
    hp0 = session.state.health
    a_face, a_l, a_r = chord(face_btn), chord("L"), chord("R")
    best: tuple[int, list[np.ndarray], tuple[int, int]] | None = None

    for aim_hold, aim_fire in aims:
        a_hold, a_fire = chord(aim_hold), chord(aim_fire)
        for wait in range(0, max_wait, 4):
            if best is not None and wait >= best[0]:
                break
            fenv.em.set_state(base)
            ready: int | None = None
            faced = False
            killed: int | None = None
            died_at: tuple[int, int] | None = None
            before = _fast_zeelas(fenv)
            acts: list[np.ndarray] = []
            for f in range(wait + 90 + 42):
                if best is not None and f >= best[0] + 42:
                    break
                ram = fenv.wram
                hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
                if hp < hp0:
                    break
                sx = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
                sy = int(ram[0x0AFA]) | (int(ram[0x0AFB]) << 8)
                if sy > max_y:
                    break
                if ready is None and (spot_x is None or abs(sx - spot_x) <= 2):
                    ready = f
                if ready is None:
                    act = a_r if sx < spot_x else a_l
                elif not faced:
                    act = a_face
                    faced = True
                else:
                    k = f - ready - 1 - wait
                    act = a_fire if (k >= 0 and k % 10 == 0 and k < 90 and killed is None) else a_hold
                fenv.em.set_button_mask(act, 0)
                fenv.em.step()
                acts.append(act)
                now = _fast_zeelas(fenv)
                if killed is None and len(now) < alive0:
                    killed = f
                    hurt = min(before, key=lambda z: z[2])
                    died_at = (hurt[0], hurt[1])
                before = now
                if killed is not None and f >= killed + 40 and died_at is not None:
                    if died_at[1] < 860 or died_at[1] > 1175:
                        break
                    near = [
                        kind for kind, dx, dy in _fast_drops(fenv)
                        if abs(dx - died_at[0]) <= 40 and abs(dy - died_at[1]) <= 64
                    ]
                    if "missile" in near:
                        best = (killed + 1, acts[: killed + 1], died_at)
                    break

    if best is None:
        return None
    for act in best[1]:
        session.step(act, "r34_snipe_zeela")
    return best[2]


def _collect_missile_drop(fenv, session: ControllerSession) -> bool:
    """Fastcore BFS over movement chords directly to the live missile drop."""
    before_m = session.state.missiles
    hp0 = session.state.health
    base = session.env.em.get_state()
    fenv.em.set_state(base)
    macros = tuple(
        chord(c) for c in ("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")
    )
    beam: list[tuple[float, bytes, list[np.ndarray]]] = [(0.0, base, [])]
    chunk = 4
    for depth in range(55):
        kids: list[tuple[float, bytes, list[np.ndarray]]] = []
        seen: set[tuple[int, int, int, int]] = set()
        for _, blob, path in beam:
            for act in macros:
                fenv.em.set_state(blob)
                ok = True
                got = False
                for _ in range(chunk):
                    fenv.em.set_button_mask(act, 0)
                    fenv.em.step()
                    ram = fenv.wram
                    hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
                    if hp < hp0:
                        ok = False
                        break
                    m = int(ram[_ADDR_MISSILES]) | (int(ram[_ADDR_MISSILES + 1]) << 8)
                    if m > before_m:
                        got = True
                        break
                if not ok:
                    continue
                if got:
                    for step_act in path + [act] * chunk:
                        session.step(step_act, "r34_collect_missile")
                        if session.state.missiles > before_m:
                            return True
                    return session.state.missiles > before_m
                spots = [(x, y) for k, x, y in _fast_drops(fenv) if k in ("pop", "missile")]
                if not spots:
                    continue
                ram = fenv.wram
                sx = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
                sy = int(ram[0x0AFA]) | (int(ram[0x0AFB]) << 8)
                if sy > 1190:
                    continue
                pose = int(ram[0x0A1C]) | (int(ram[0x0A1D]) << 8)
                vy = int(ram[0x0B2E]) | (int(ram[0x0B2F]) << 8)
                tx, ty = min(spots, key=lambda sp: abs(sp[0] - sx) + abs(sp[1] - sy))
                score = abs(tx - sx) + 1.5 * abs(ty - sy) + 0.15 * depth
                key = (sx // 4, sy // 4, pose, vy // 2)
                if key not in seen:
                    seen.add(key)
                    kids.append((score, fenv.em.get_state(), path + [act] * chunk))
        if not kids:
            break
        kids.sort(key=lambda k: k[0])
        beam = kids[:24]
    return False


def play_r34_main_shaft_stocked(session: ControllerSession) -> SuperMetroidState:
    """Row 34: Green Brinstar Main Shaft -> Early Supers Room arriving with 5/5 Missiles."""
    label = "sniq_r34_main_shaft_stocked"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    if session.state.missiles < 5:
        raise RuntimeError(f"{label}: expected 5 Missiles on entry, got {session.state.missiles}")

    # 1. Ride elevator to bottom and step off right.
    for _ in range(520):
        st = session.state
        if st.samus_x != 128:
            break
        session.step(chord("R+B") if 650 <= st.samus_y < 60000 else chord("-"), f"{label}_elev")
    if session.state.selected_item != 1:
        session.step(chord("R+B+SELECT"), f"{label}_sel_m")

    # 2. Drop straight to the y=1163 Early Supers door sill.
    for _ in range(220):
        st = session.state
        if st.samus_y >= 1150 and st.vertical_direction == 0 and st.samus_x >= 180:
            break
        if st.samus_y < 690:
            act = chord("R+B")
        elif st.samus_y < 915:
            act = chord("L") if st.samus_x > 148 else chord("R") if st.samus_x < 140 else chord("-")
        elif st.samus_y < 1090:
            act = chord("R+B") if st.samus_x < 168 else chord("L") if st.samus_x > 192 else chord("-")
        else:
            act = chord("R+B")
        session.step(act, f"{label}_drop")

    # 3. Fire 5 Missiles into the Early Supers red door (permanently unlocks PLM 31) without entering.
    after_zero = 0
    for k in range(110):
        st = session.state
        if st.missiles == 0:
            after_zero += 1
            if after_zero >= 24:
                break
            session.step(chord("L") if st.samus_x > 190 else chord("-"), f"{label}_wait_unlock")
            continue
        if st.samus_x > 202:
            act = chord("L")
        elif st.samus_x < 185:
            act = chord("R")
        elif k % 12 == 0:
            act = chord("R+X")
        else:
            act = chord("R")
        session.step(act, f"{label}_unlock_red")

    # 4. Hop up two ledges to y=987 and snipe nearby Zeelas with live ROM lookahead until M=5/5.
    climb987 = BeamSpec(
        room=ROOM_GREEN_MAIN_SHAFT,
        guide=((session.state.samus_x, session.state.samus_y), (175, 1080), (120, 1083), (105, 985), (72, 987)),
        chords=("L+B", "L+A", "L+B+A", "A", "L", "R", "R+A", "-"),
        chunk=2,
        width=48,
        per_cell=8,
        goal_x=(55, 92),
        goal_y=(985, 989),
        goal_grounded=True,
        max_frames=140,
        extra_frames=0,
        no_damage=True,
    )
    play_beam(session, climb987, label=f"{label}_climb987")

    fenv = make_search_env(backend="snes9x", skip_dsp=True)
    try:
        fenv.reset()
        # Snipe both upper Zeelas from y=987 before jumping off the ledge (zero reclimb!):
        # 1) left-wall Zeela (~40, 885..914) FIRST before it crawls above y=860,
        # 2) center-platform Zeela (~88..136, 950) from x=84 or x=56.
        # Both drops stay alive ~300f, so grab both right after (0 -> 2 -> 4).
        d1 = _snipe_missile_zeela(fenv, session, "L", (("U", "U+X"), ("r", "r+X"), ("-", "X")), spot_x=44, max_wait=120, max_y=1005)
        print(f"[{label}] snipe L@44: died={d1} M={session.state.missiles}", flush=True)
        d2 = None
        for sx in (56, 84):
            d2 = _snipe_missile_zeela(fenv, session, "R", (("r", "r+X"), ("U", "U+X"), ("-", "X")), spot_x=sx, max_wait=120, max_y=1005)
            print(f"[{label}] snipe R@{sx}: died={d2} M={session.state.missiles}", flush=True)
            if d2 is not None:
                break
        for _ in range(2):
            if session.state.missiles >= 4:
                break
            if not _collect_missile_drop(fenv, session):
                break
        print(f"[{label}] after upper grabs: xy=({session.state.samus_x},{session.state.samus_y}) M={session.state.missiles}", flush=True)

        # Third Zeela on the right wall (~216..232, 1050..1164): shoot from the unobstructed y=1083 center block!
        if session.state.missiles < 5:
            to_center = BeamSpec(
                room=ROOM_GREEN_MAIN_SHAFT,
                guide=((session.state.samus_x, session.state.samus_y), (118, 1040), (120, 1083)),
                chords=("R+B", "R", "R+A", "L", "L+A", "-"),
                chunk=2,
                width=40,
                per_cell=6,
                goal_x=(106, 136),
                goal_y=(1081, 1085),
                goal_grounded=True,
                max_frames=120,
                extra_frames=0,
                no_damage=True,
            )
            play_beam(session, to_center, label=f"{label}_center1083")
            died = _snipe_missile_zeela(
                fenv, session, "R", (("-", "X"), ("r", "r+X"), ("l", "l+X")),
                spot_x=122, max_wait=160, max_y=1100,
            )
            print(f"[{label}] snipe center@122: died={died} M={session.state.missiles}", flush=True)
            if died is not None:
                _collect_missile_drop(fenv, session)
    finally:
        fenv.close()

    if session.state.missiles < 5:
        raise RuntimeError(f"{label}: only refilled {session.state.missiles}/5 Missiles")

    # 5. Drop back to y=1163, open the now-blue Early Supers door with Beam, and dash into 0x9BC8!
    if session.state.selected_item != 0:
        session.step(chord("Y"), f"{label}_beam")
    to_sill = BeamSpec(
        room=ROOM_GREEN_MAIN_SHAFT,
        guide=((session.state.samus_x, session.state.samus_y), (140, 1060), (195, 1163)),
        chords=("R+B", "R", "R+A", "L", "-", "R+B+X"),
        chunk=2,
        width=40,
        per_cell=6,
        goal_x=(180, 210),
        goal_y=(1161, 1165),
        goal_grounded=True,
        max_frames=140,
        extra_frames=0,
        no_damage=True,
    )
    play_beam(session, to_sill, label=f"{label}_sill")

    for k in range(260):
        st = session.state
        if st.room_id == ROOM_EARLY_SUPERS and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_GREEN_MAIN_SHAFT and st.game_state == 8:
            act = chord("R+B+X") if k % 6 == 0 else chord("R+B")
        else:
            act = chord("R+B")
        session.step(act, f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Early Supers Room 0x9BC8")


def play_early_supers_to_reserve(session: ControllerSession) -> SuperMetroidState:
    """Row 35: Early Supers Room (0x9BC8) -> Brinstar Reserve Tank Room (0x9C07)."""
    label = "sniq_r35_early_supers_to_reserve"
    require_room(session, ROOM_EARLY_SUPERS, label)
    entry = session.state
    before_missiles = entry.max_missiles
    if entry.missiles < 5:
        raise RuntimeError(f"{label}: need 5 Missiles for Reserve red door, have {entry.missiles}")

    if entry.selected_item != 0:
        session.step(chord("R+B+Y"), f"{label}_beam_cancel")

    # 1. Hop onto the y=347 crumble bridge shelf if arriving grounded at y=395.
    st = session.state
    if st.samus_y > 360:
        shelf = BeamSpec(
            room=ROOM_EARLY_SUPERS,
            guide=((st.samus_x, st.samus_y), (55, 345), (90, 347), (130, 347)),
            chords=("R+B", "R+B+A", "R+A", "A", "R", "L", "L+A", "L+B", "-"),
            chunk=2,
            width=48,
            per_cell=8,
            goal_x=(75, 135),
            goal_y=(345, 349),
            goal_grounded=True,
            max_frames=88,
            extra_frames=0,
            speed_weight=2.0,
            no_damage=True,
        )
        play_beam(session, shelf, label=f"{label}_shelf")

    # 2. Follow Sniq's crumble bridge run + east chute drop to the red door (tau=175).
    env = session.env
    ref = load_row_slice(35, ROOM_EARLY_SUPERS, sanitize=True, strip_select=True)
    env.data.update_ram()
    m0 = _live(env)[0]
    tau0 = min(range(min(45, len(ref.states))), key=lambda j: cost(m0, ref.states[j]))
    start = env.em.get_state()
    backend = state_backend(start)
    from super_metroid.dev.common import supports_skip_dsp

    n_jobs = rollout_jobs(backend, 0)
    skip_dsp = supports_skip_dsp(backend)
    pool, owned = get_pool((backend, skip_dsp), n_jobs, SearchEnvFactory(backend, skip_dsp=skip_dsp))
    hits: list[tuple] = []
    furthest = 0
    try:
        with SearchContext(ref) as (ctx_id, ctx_path):
            step = Follow(
                goal=175,
                near=32.0,
                chunk=2,
                width=80,
                per_cell=8,
                shifts=FAST_SHIFTS,
                chords=_BRIDGE_CHORDS,
                max_frames=220,
                stall=80,
            )
            hits, furthest = _follow(
                pool, ctx_id, ctx_path, [Seed(start, tau0, np.zeros((0, 12), dtype=np.int8))],
                ref, step, backend,
            )
    finally:
        if owned:
            pool.close()
            pool.join()
        env.em.set_state(start)
        env.data.update_ram()

    if not hits:
        raise TimeoutError(f"{label}: bridge follow stalled at {furthest}/{len(ref.states)}")
    for act in hits[0][2]:
        session.step(act, f"{label}_bridge")
    print(f"[{label}] at red door: xy=({session.state.samus_x},{session.state.samus_y}) M={session.state.missiles} sel={session.state.selected_item}", flush=True)

    # 3. Select Missiles, open the east red door (PLM 0xC88A) with 5 Missiles, and dash into 0x9C07!
    for k in range(280):
        st = session.state
        if st.room_id == ROOM_BRINSTAR_RESERVE and st.game_state == 8 and not st.door_transition:
            if st.door_def_ptr != _DOOR_EARLY_SUPERS_EAST or st.max_missiles != before_missiles:
                raise RuntimeError(f"{label}: unexpected leave door=0x{st.door_def_ptr:04X} maxM={st.max_missiles}")
            return st
        if st.room_id == ROOM_EARLY_SUPERS and st.game_state == 8:
            if st.missiles > 0:
                if st.selected_item != 1:
                    act = chord("SELECT")
                elif st.facing != 8:
                    act = chord("R")
                elif k % 10 == 0:
                    act = chord("X")
                else:
                    act = chord("-")
            else:
                act = chord("R+B")
        else:
            act = chord("R+B")
        session.step(act, f"{label}_red_door")
    raise TimeoutError(
        f"{label}: never settled in 0x9C07 (end room=0x{session.state.room_id:04X} "
        f"xy=({session.state.samus_x},{session.state.samus_y}) M={session.state.missiles} sel={session.state.selected_item})"
    )


def play_reserve_tank_pickup(session: ControllerSession) -> SuperMetroidState:
    """Row 36: Brinstar Reserve Tank Room (0x9C07) -> Early Supers Room (0x9BC8)."""
    entry = session.state
    before_missiles = entry.max_missiles
    want_reserve = entry.max_reserve_health + 100

    def _accept(env) -> bool:
        cur = parse_env_state(env, mode="nav")
        return (
            cur.room_id == ROOM_EARLY_SUPERS
            and cur.door_def_ptr == _DOOR_RESERVE_WEST
            and cur.max_reserve_health == want_reserve
            and cur.max_missiles == before_missiles
        )

    return follow_pickup_leg(
        session,
        row=36,
        room=ROOM_BRINSTAR_RESERVE,
        dest=ROOM_EARLY_SUPERS,
        label="sniq_r36_reserve_tank_pickup",
        pickup_addr=ADDR_MAX_RESERVE_HEALTH,
        pickup_rise=100,
        approach_width=64,
        approach_per_cell=8,
        exit_width=80,
        exit_per_cell=8,
        chords=_BRIDGE_CHORDS,
        strip_select=True,
        gap_weight=3.0,
        accept=_accept,
    )


def play_early_supers_return(session: ControllerSession) -> SuperMetroidState:
    """Row 37: Early Supers Room (0x9BC8) -> Green Brinstar Main Shaft (0x9AD9)."""
    entry = session.state
    before_missiles = entry.max_missiles
    want_supers = entry.max_super_missiles + 5

    def _accept(env) -> bool:
        cur = parse_env_state(env, mode="nav")
        return (
            cur.room_id == ROOM_GREEN_MAIN_SHAFT
            and cur.door_def_ptr == _DOOR_EARLY_SUPERS_WEST
            and cur.max_super_missiles == want_supers
            and cur.max_missiles == before_missiles
        )

    return follow_pickup_leg(
        session,
        row=37,
        room=ROOM_EARLY_SUPERS,
        dest=ROOM_GREEN_MAIN_SHAFT,
        label="sniq_r37_early_supers_return",
        pickup_addr=ADDR_MAX_SUPER_MISSILES,
        pickup_rise=5,
        approach_width=100,
        approach_per_cell=10,
        exit_width=80,
        exit_per_cell=8,
        chords=_BRIDGE_CHORDS + ("D+L", "D+R"),
        gap_weight=2.0,
        accept=_accept,
    )


__all__ = [
    "play_early_supers_return",
    "play_early_supers_to_reserve",
    "play_r34_main_shaft_stocked",
    "play_reserve_tank_pickup",
]
