"""Searched & TAS-guided live Clean skills for all 11 Ceres Station rooms.

Every room runs live from its predecessor's actual settled leave with zero
RAM writes and zero post-replay state loads:

- R1  (0xDF45 -> 0xDF8D): TAS spinning moonfall (exact 412f via outbound.py)
- R2  (0xDF8D -> 0xDFD7): beam search with live proximity-shutter spritemap watch
- R3  (0xDFD7 -> 0xE021): 2-leg short-hop descent + live-raced shutter dash
- R4  (0xE021 -> 0xE06B): live-raced shutter-brake L-pump dash
- R5  (0xE06B -> 0xE0B5): live-raced shutter-brake L-pump dash
- R6  (0xE0B5 -> 0xE06B): reactive 96f tail-tank + west-ledge exit
- R7  (0xE06B -> 0xE021): live-raced shutter-brake L-pump dash
- R8  (0xE021 -> 0xDFD7): live-raced shutter-brake L-pump dash
- R9  (0xDFD7 -> 0xDF8D): beam climb to top corridor + live-raced shutter dash
- R10 (0xDF8D -> 0xDF45): beam search d-boost across Falling Tile into spin entry
- R11 (0xDF45 -> 0x91F8): beam search 6-WJ central chimney climb to ship pad -> Zebes
"""

from __future__ import annotations

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid.combat.ceres_ridley import play_ceres_ridley_fast
from super_metroid.combat.enemies import CERES_DOOR_ID, list_enemies
from super_metroid.combat.enemies.scan import ENEMY_BASE, ENEMY_STRIDE
from super_metroid.ram import GS_CERES_LEAVE, GS_ORDINARY, SuperMetroidState
from super_metroid.routes.kpdr.ceres.outbound import play_ceres_first_room_moonfall_clean
from super_metroid.routes.kpdr.room_ids import (
    ROOM_CERES_ELEVATOR,
    ROOM_CERES_FALLING,
    ROOM_CERES_FLAT,
    ROOM_CERES_MAGNET,
    ROOM_CERES_RIDLEY,
    ROOM_CERES_SCIENTIST,
    ROOM_LANDING_SITE,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, beam_search, play_beam, play_door_leg
from super_metroid.routes.skills.geometry import SPIN_POSES
from super_metroid.routes.skills.race import RolloutSession


def _door_watch(session: ControllerSession, *, side: str) -> tuple[tuple[int, int], ...]:
    """Watch the exit Ceres proximity door ($E23F) spritemap word (+0x16).

    The spritemap stays constant while idle and steps cleanly through four
    5-frame opening phases once Samus enters the ~50 px proximity zone, so
    beam search never prunes shutter-pacing states as loops. (Do not watch
    +0x1C: it toggles 1<->2 every idle frame and splits beam keys in half.)
    """
    doors = [e for e in list_enemies(session) if int(e.enemy_id) == CERES_DOOR_ID]
    if not doors:
        return ()
    target = (
        max(doors, key=lambda e: int(e.x))
        if side == "RIGHT"
        else min(doors, key=lambda e: int(e.x))
    )
    base = ENEMY_BASE + int(target.slot) * ENEMY_STRIDE
    return ((base + 0x16, 1),)


def _guide_from(
    session: ControllerSession, tail: tuple[tuple[int, int], ...]
) -> tuple[tuple[int, int], ...]:
    """Anchor the guide polyline at Samus's live entry coordinates."""
    sx, sy = int(session.state.samus_x), int(session.state.samus_y)
    if abs(sx - tail[0][0]) + abs(sy - tail[0][1]) <= 6:
        return tail
    return ((sx, sy),) + tail


def _u16(ram: object, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)  # type: ignore[index]


def _run_speed(ram: object) -> float:
    return (
        _u16(ram, 0x0B42)
        + _u16(ram, 0x0B44) / 65536.0
        + _u16(ram, 0x0B46)
        + _u16(ram, 0x0B48) / 65536.0
    )


def _race_shutter_dash(
    env: object,
    start: bytes,
    *,
    door_x: int,
    direction: str,
    dest: int,
    max_frames: int = 360,
    max_door_frames: int = 160,
) -> tuple[int, float, list[np.ndarray]] | None:
    """Fast direct-step race for a proximity-door L-pump dash from ``start``.

    Two-stage: first prunes candidates at the fastest door-trigger frame
    (gs != GS_ORDINARY) so only ~100 frames are stepped per trial; then replays
    the fastest door-frame candidates through the full door transition to rank
    by ``(settled_frames, -arrival_run_speed)`` so exit momentum carries into
    the next room. Restores ``start`` before returning.
    """
    em = env.em  # type: ignore[attr-defined]
    opp = "LEFT" if direction == "RIGHT" else "RIGHT"
    act_dir_b = buttons(direction, "B")
    act_dir_bl = buttons(direction, "B", "L")
    act_opp = buttons(opp)
    act_b = buttons("B")
    act_idle = idle_action()

    def _to_door(
        brake_dist: int, brake_len: int, kind: str, pump_phase: int, limit: int
    ) -> int | None:
        em.set_state(start)
        trig_t: int | None = None
        pump_i = pump_phase
        b_act = act_opp if kind == "opp" else act_b
        for t in range(limit):
            ram = env.data.memory.blocks[0x7E0000]  # type: ignore[attr-defined]
            if _u16(ram, 0x0998) != GS_ORDINARY:
                return t
            x = _u16(ram, 0x0AF6)
            dist = (door_x - x) if direction == "RIGHT" else (x - door_x)
            if trig_t is None and dist <= brake_dist:
                trig_t = t
            if trig_t is not None and (t - trig_t) < brake_len:
                act = b_act
            else:
                running = (_u16(ram, 0x0B3C) != 0) or (_u16(ram, 0x0B46) != 0)
                act = act_dir_bl if (pump_i % 2 == 1 and running) else act_dir_b
                pump_i += 1
            em.set_button_mask(act, 0)
            em.step()
        return None

    def _full(
        brake_dist: int, brake_len: int, kind: str, pump_phase: int
    ) -> tuple[int, float, list[np.ndarray]] | None:
        em.set_state(start)
        trig_t: int | None = None
        pump_i = pump_phase
        b_act = act_opp if kind == "opp" else act_b
        acts: list[np.ndarray] = []
        for t in range(max_frames):
            ram = env.data.memory.blocks[0x7E0000]  # type: ignore[attr-defined]
            rid = _u16(ram, 0x079B)
            gs = _u16(ram, 0x0998)
            if rid == dest and gs == GS_ORDINARY:
                env.data.update_ram()  # type: ignore[attr-defined]
                if not RolloutSession(env).state.door_transition:
                    return t, _run_speed(ram), acts
            if gs != GS_ORDINARY:
                act = act_idle
            else:
                x = _u16(ram, 0x0AF6)
                dist = (door_x - x) if direction == "RIGHT" else (x - door_x)
                if trig_t is None and dist <= brake_dist:
                    trig_t = t
                if trig_t is not None and (t - trig_t) < brake_len:
                    act = b_act
                else:
                    running = (_u16(ram, 0x0B3C) != 0) or (_u16(ram, 0x0B46) != 0)
                    act = act_dir_bl if (pump_i % 2 == 1 and running) else act_dir_b
                    pump_i += 1
            acts.append(act)
            em.set_button_mask(act, 0)
            em.step()
        return None

    candidates: list[tuple[int, int, str, int]] = [(0, 0, "opp", 0), (0, 0, "opp", 1)]
    for phase in (0, 1):
        for dist in (40, 44, 48, 52, 56, 60):
            for bl in (2, 3, 4, 5, 6):
                candidates.append((dist, bl, "opp", phase))
            for bl in (6, 9, 12):
                candidates.append((dist, bl, "B", phase))

    best_door = max_door_frames
    shortlist: list[tuple[int, tuple[int, int, str, int]]] = []
    for cand in candidates:
        got = _to_door(*cand, best_door + 2)
        if got is not None:
            if got < best_door:
                best_door = got
            shortlist.append((got, cand))

    shortlist = [item for item in shortlist if item[0] <= best_door + 1]
    shortlist.sort(key=lambda item: item[0])

    best: tuple[int, float, list[np.ndarray]] | None = None
    for _, cand in shortlist[:10]:
        got_full = _full(*cand)
        if got_full is not None and (
            best is None
            or got_full[0] < best[0]
            or (got_full[0] == best[0] and got_full[1] > best[1])
        ):
            best = got_full
    em.set_state(start)
    env.data.update_ram()  # type: ignore[attr-defined]
    return best


def _play_shutter_dash(
    session: ControllerSession,
    *,
    direction: str,
    dest: int,
    label: str,
    max_frames: int = 360,
) -> SuperMetroidState:
    """Live-raced TAS L-pump dash with proximity-shutter brake for flat/stairs rooms."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: shutter dash needs session.env")
    start = env.em.get_state()
    doors = [e for e in list_enemies(session) if int(e.enemy_id) == CERES_DOOR_ID]
    if not doors:
        raise RuntimeError(f"{label}: no Ceres door found in 0x{session.state.room_id:04X}")
    target = (
        max(doors, key=lambda e: int(e.x))
        if direction == "RIGHT"
        else min(doors, key=lambda e: int(e.x))
    )
    best = _race_shutter_dash(
        env,
        start,
        door_x=int(target.x),
        direction=direction,
        dest=dest,
        max_frames=max_frames,
    )
    if best is None:
        raise TimeoutError(f"{label}: shutter dash missed 0x{dest:04X} from {session.state}")
    for act in best[2]:
        session.step(act, label)
    return session.state


# ------------------------------------------------------------------ R1 .. R5
def play_ceres_elevator_out(session: ControllerSession) -> SuperMetroidState:
    """R1: Ceres Elevator (0xDF45 -> 0xDF8D) TAS spinning moonfall (412f)."""
    play_ceres_first_room_moonfall_clean(session)
    return session.state


def play_ceres_falling_out(session: ControllerSession) -> SuperMetroidState:
    """R2: Falling Tile outbound (0xDF8D -> 0xDFD7) via searched magnet-feet line."""
    spec = BeamSpec(
        room=ROOM_CERES_FALLING,
        guide=_guide_from(
            session,
            (
                (39, 139), (83, 165), (135, 187), (179, 171), (250, 171),
                (320, 171), (355, 153), (418, 167), (450, 145), (492, 139),
            ),
        ),
        chords=("R+B/R+B+l", "R+B", "R", "R+B+A", "L+R+B+A", "R+B+X", "A", "-"),
        goal="door",
        goal_x=(470, 520),
        goal_y=(105, 155),
        chunk=2,
        width=160,
        per_cell=18,
        tube=60.0,
        speed_weight=6.0,
        max_frames=165,
        extra_frames=10,
        watch=_door_watch(session, side="RIGHT"),
    )
    return play_door_leg(session, (spec,), ROOM_CERES_MAGNET, label="ceres_r2_falling_out", keep=6)


def play_ceres_magnet_out(session: ControllerSession) -> SuperMetroidState:
    """R3: Magnet Stairs outbound (0xDFD7 -> 0xE021) via 2-leg descent + shutter dash."""
    env = getattr(session, "env", None)
    if env is not None and int(session.state.samus_y) <= 165:
        start = env.em.get_state()
        leg1 = BeamSpec(
            room=ROOM_CERES_MAGNET,
            guide=_guide_from(
                session,
                ((39, 139), (124, 139), (165, 138), (206, 160), (196, 211), (185, 219)),
            ),
            chords=("R+B/R+B+l", "R+B", "R", "L", "R+B+A/-", "R+B+A/R", "R+B+A", "D", "L+B", "-"),
            goal="region",
            goal_x=(160, 200),
            goal_y=(215, 223),
            goal_grounded=True,
            chunk=2,
            width=220,
            per_cell=24,
            tube=64.0,
            speed_weight=4.0,
            max_frames=85,
            extra_frames=8,
        )
        hits1 = beam_search(start, leg1, keep=2)
        if hits1:
            for act in hits1[0].actions:
                env.em.set_button_mask(act, 0)
                env.em.step()
            mid1 = env.em.get_state()
            m1x, m1y = int(hits1[0].features["x"]), int(hits1[0].features["y"])
            leg2 = BeamSpec(
                room=ROOM_CERES_MAGNET,
                guide=(
                    (m1x, m1y), (146, 239), (127, 258), (74, 268), (52, 291),
                    (64, 347), (103, 361), (141, 395), (168, 395),
                ),
                chords=(
                    "R+B/R+B+l", "L+B/L+B+l", "R+B", "L+B", "R", "L",
                    "L+B+A/-", "L+B+A", "L+B+A+X", "D", "D+A", "A", "-",
                ),
                goal="region",
                goal_x=(135, 174),
                goal_y=(390, 399),
                goal_grounded=True,
                chunk=2,
                width=240,
                per_cell=24,
                tube=64.0,
                speed_weight=4.0,
                max_frames=120,
                extra_frames=8,
            )
            hits2 = beam_search(mid1, leg2, keep=4)
            doors = [e for e in list_enemies(session) if int(e.enemy_id) == CERES_DOOR_ID]
            door_x = int(max(doors, key=lambda e: int(e.x)).x) if doors else 224
            best_plan: tuple[int, float, list[np.ndarray]] | None = None
            for h2 in hits2:
                env.em.set_state(mid1)
                for act in h2.actions:
                    env.em.set_button_mask(act, 0)
                    env.em.step()
                mid2 = env.em.get_state()
                dash = _race_shutter_dash(
                    env,
                    mid2,
                    door_x=door_x,
                    direction="RIGHT",
                    dest=ROOM_CERES_SCIENTIST,
                    max_frames=260,
                    max_door_frames=80,
                )
                if dash is not None:
                    total = len(hits1[0].actions) + len(h2.actions) + dash[0]
                    if best_plan is None or total < best_plan[0] or (
                        total == best_plan[0] and dash[1] > best_plan[1]
                    ):
                        best_plan = (
                            total,
                            dash[1],
                            list(hits1[0].actions) + list(h2.actions) + dash[2],
                        )
            env.em.set_state(start)
            env.data.update_ram()
            if best_plan is not None:
                for act in best_plan[2]:
                    session.step(act, "ceres_r3_magnet_out")
                print(
                    f"[ceres_r3_magnet_out] 2-leg+shutter settled at {best_plan[0]}f "
                    f"(exit_spd={best_plan[1]:.2f})",
                    flush=True,
                )
                return session.state
        else:
            env.em.set_state(start)
            env.data.update_ram()

    # Fallback: single-spec full-room door leg.
    spec = BeamSpec(
        room=ROOM_CERES_MAGNET,
        guide=_guide_from(
            session,
            (
                (39, 139), (94, 139), (144, 135), (177, 142), (207, 160),
                (190, 219), (163, 222), (127, 258), (100, 255), (74, 268),
                (52, 291), (71, 347), (103, 361), (141, 395), (185, 395), (236, 395),
            ),
        ),
        chords=(
            "R+B/R+B+l", "L+B/L+B+l", "R+B", "L+B", "R", "L",
            "R+B+A", "L+B+A", "L+B+A+X", "D+A", "A", "-",
        ),
        goal="door",
        goal_x=(215, 260),
        goal_y=(385, 405),
        goal_grounded=True,
        chunk=2,
        width=220,
        per_cell=20,
        tube=64.0,
        speed_weight=6.0,
        energy_weight=1.0,
        max_frames=225,
        extra_frames=12,
        watch=((0x18A8, 8), (0x0A5A, 1)) + _door_watch(session, side="RIGHT"),
    )
    return play_door_leg(session, (spec,), ROOM_CERES_SCIENTIST, label="ceres_r3_magnet_out", keep=8)


def play_ceres_scientist_out(session: ControllerSession) -> SuperMetroidState:
    """R4: Dead Scientist outbound (0xE021 -> 0xE06B) shutter-paced L-pump dash."""
    return _play_shutter_dash(
        session, direction="RIGHT", dest=ROOM_CERES_FLAT, label="ceres_r4_scientist_out"
    )


def play_ceres_flat_out(session: ControllerSession) -> SuperMetroidState:
    """R5: 58 Escape outbound (0xE06B -> 0xE0B5) shutter-paced L-pump dash."""
    return _play_shutter_dash(
        session, direction="RIGHT", dest=ROOM_CERES_RIDLEY, label="ceres_r5_flat_out"
    )


# ------------------------------------------------------------------ R6 .. R11
def play_ceres_ridley(session: ControllerSession) -> SuperMetroidState:
    """R6: Ceres Ridley (0xE0B5 -> 0xE06B) exact 96f tail-tank + west-ledge exit."""
    return play_ceres_ridley_fast(session)


def play_ceres_flat_return(session: ControllerSession) -> SuperMetroidState:
    """R7: 58 Escape return (0xE06B -> 0xE021) shutter-paced L-pump dash."""
    return _play_shutter_dash(
        session, direction="LEFT", dest=ROOM_CERES_SCIENTIST, label="ceres_r7_flat_return"
    )


def play_ceres_scientist_return(session: ControllerSession) -> SuperMetroidState:
    """R8: Dead Scientist return (0xE021 -> 0xDFD7) shutter-paced L-pump dash."""
    return _play_shutter_dash(
        session, direction="LEFT", dest=ROOM_CERES_MAGNET, label="ceres_r8_scientist_return"
    )


def play_ceres_magnet_return(session: ControllerSession) -> SuperMetroidState:
    """R9: Magnet Stairs return (0xDFD7 -> 0xDF8D) climb past top steam + shutter dash."""
    env = getattr(session, "env", None)
    guide_corridor = _guide_from(
        session,
        (
            (216, 395), (159, 395), (119, 380), (79, 347), (56, 312),
            (59, 276), (75, 267), (111, 267), (136, 233), (190, 219),
            (202, 184), (197, 148), (179, 139), (136, 139), (85, 139),
        ),
    )
    chords = (
        "L+B/L+B+l", "R+B/R+B+l", "L+B", "R+B",
        "L+B+A", "R+B+A", "L+A", "R+A", "A", "L", "R", "-",
    )
    if env is not None:
        start = env.em.get_state()
        doors = [e for e in list_enemies(session) if int(e.enemy_id) == CERES_DOOR_ID]
        door_x = int(min(doors, key=lambda e: int(e.x)).x) if doors else 32
        climb_spec = BeamSpec(
            room=ROOM_CERES_MAGNET,
            guide=guide_corridor,
            chords=chords,
            goal="region",
            goal_x=(74, 108),
            goal_y=(135, 143),
            goal_grounded=True,
            chunk=3,
            width=260,
            per_cell=22,
            tube=64.0,
            speed_weight=6.0,
            energy_weight=1.0,
            max_frames=195,
            extra_frames=15,
            watch=((0x18A8, 8), (0x0A5A, 1)),
            max_drop=56,
            miss_cost=15.0,
            footing_quota=0.25,
        )
        hits = beam_search(start, climb_spec, keep=12)
        best_plan: tuple[int, float, list[np.ndarray]] | None = None
        seen_mid: set[tuple[int, int, int]] = set()
        for h in hits:
            env.em.set_state(start)
            for act in h.actions:
                env.em.set_button_mask(act, 0)
                env.em.step()
            ram = env.data.memory.blocks[0x7E0000]
            sig = (len(h.actions), _u16(ram, 0x0AF6) // 2, _u16(ram, 0x0915))
            if sig in seen_mid:
                continue
            seen_mid.add(sig)
            mid = env.em.get_state()
            dash = _race_shutter_dash(
                env,
                mid,
                door_x=door_x,
                direction="LEFT",
                dest=ROOM_CERES_FALLING,
                max_frames=260,
                max_door_frames=70,
            )
            if dash is not None:
                total = len(h.actions) + dash[0]
                if best_plan is None or total < best_plan[0] or (
                    total == best_plan[0] and dash[1] > best_plan[1]
                ):
                    best_plan = (total, dash[1], list(h.actions) + dash[2])
        env.em.set_state(start)
        env.data.update_ram()
        if best_plan is not None:
            for act in best_plan[2]:
                session.step(act, "ceres_r9_magnet_return")
            print(
                f"[ceres_r9_magnet_return] climb+shutter settled at {best_plan[0]}f "
                f"(exit_spd={best_plan[1]:.2f})",
                flush=True,
            )
            return session.state

    # Fallback: single-spec full-room door leg.
    spec = BeamSpec(
        room=ROOM_CERES_MAGNET,
        guide=guide_corridor + ((20, 139),),
        chords=chords,
        goal="door",
        goal_x=(0, 44),
        goal_y=(130, 148),
        goal_grounded=True,
        chunk=3,
        width=260,
        per_cell=22,
        tube=64.0,
        speed_weight=6.0,
        energy_weight=1.0,
        max_frames=240,
        extra_frames=12,
        watch=((0x18A8, 8), (0x0A5A, 1)) + _door_watch(session, side="LEFT"),
        max_drop=56,
        miss_cost=15.0,
        footing_quota=0.25,
    )
    return play_door_leg(session, (spec,), ROOM_CERES_FALLING, label="ceres_r9_magnet_return", keep=8)


def play_ceres_falling_return(session: ControllerSession) -> SuperMetroidState:
    """R10: Falling Tile return (0xDF8D -> 0xDF45) d-boost into spin entry for 6-WJ climb."""
    guide = _guide_from(
        session,
        (
            (472, 139), (426, 168), (374, 187), (331, 171), (261, 171),
            (236, 162), (220, 138), (177, 141), (134, 151), (91, 168),
            (73, 157), (54, 139), (40, 139), (26, 120),
        ),
    )
    chords = (
        "L+B/L+B+l", "L+B", "R+B", "L+B+A", "R+B+A",
        "L+A", "R+A", "A", "L", "R", "B+A+X", "-",
    )
    watch = ((0x18A8, 4), (0x0A5A, 1)) + _door_watch(session, side="LEFT")
    # Primary: require airborne door leave (y <= 136) so Samus arrives in 0xDF45
    # spinning near (216, 626..638) right on the right wall for the 6-WJ climb.
    spin_spec = BeamSpec(
        room=ROOM_CERES_FALLING,
        guide=guide,
        chords=chords,
        goal="door",
        goal_x=(0, 44),
        goal_y=(106, 136),
        chunk=2,
        width=280,
        per_cell=26,
        tube=72.0,
        speed_weight=6.0,
        energy_weight=1.0,
        max_frames=185,
        extra_frames=14,
        watch=watch,
    )
    try:
        return play_door_leg(
            session,
            (spin_spec,),
            ROOM_CERES_ELEVATOR,
            label="ceres_r10_falling_return",
            keep=16,
            ready=lambda tr: int(tr.state.samus_y) <= 645 and int(tr.state.pose) in SPIN_POSES,
        )
    except TimeoutError:
        wide_spec = BeamSpec(
            room=ROOM_CERES_FALLING,
            guide=guide,
            chords=chords,
            goal="door",
            goal_x=(0, 44),
            goal_y=(106, 145),
            chunk=2,
            width=260,
            per_cell=24,
            tube=72.0,
            speed_weight=6.0,
            energy_weight=1.0,
            max_frames=195,
            extra_frames=12,
            watch=watch,
        )
        return play_door_leg(
            session,
            (wide_spec,),
            ROOM_CERES_ELEVATOR,
            label="ceres_r10_falling_return_fb",
            keep=8,
        )


def play_ceres_elevator_return(session: ControllerSession) -> SuperMetroidState:
    """R11: Ceres Elevator return (0xDF45 -> 0x91F8) searched 6-WJ central chimney climb.

    Follows Sniq's central chimney wall-jump line (204,597 -> 171,518 -> 155,404
    -> 165,312 -> 155,209 -> 168,120 -> ship pad 144,75), steps onto the pad to
    trigger gs=32, and waits through the escape cutscene to settled Landing Site.
    Automatically widens the tube if entered from a non-spin floor seat.
    """
    st = session.state
    if int(st.room_id) != ROOM_CERES_ELEVATOR or int(st.game_state) != GS_ORDINARY:
        raise RuntimeError(f"ceres_r11_elevator_return expected 0xDF45 gs=8, got {st}")

    guide = _guide_from(
        session,
        (
            (204, 597), (188, 550), (171, 518), (158, 461), (155, 404),
            (160, 354), (165, 312), (160, 260), (155, 209), (157, 171),
            (168, 120), (160, 75), (144, 75),
        ),
    )
    chords = (
        "L+A", "R+A", "A", "L", "R",
        "L/L+A", "R/R+A", "L+B/L+B+l", "R+B", "D+A", "A+X",
    )
    # Primary tube=84 covers the central 6-WJ chimney cleanly without pinching at y=192..207.
    tubes = (84.0, 108.0) if int(st.samus_y) <= 645 and int(st.pose) in SPIN_POSES else (96.0,)
    climbed = False
    for idx, tube in enumerate(tubes):
        spec = BeamSpec(
            room=ROOM_CERES_ELEVATOR,
            guide=guide,
            chords=chords,
            goal="region",
            goal_x=(110, 146),
            goal_y=(70, 78),
            goal_grounded=True,
            chunk=2,
            # 300/32 found no climb from the faster R10 exit; 500/48 finds 183f.
            width=500,
            per_cell=48,
            tube=tube,
            speed_weight=8.0,
            energy_weight=1.0,
            max_frames=230 if idx == 0 else 280,
            extra_frames=12,
            max_drop=48,
            miss_cost=20.0,
            footing_quota=0.35,
        )
        try:
            play_beam(session, spec, label=f"ceres_r11_elev_climb_{idx + 1}")
            climbed = True
            break
        except TimeoutError:
            if idx + 1 >= len(tubes):
                raise
    if not climbed:
        raise TimeoutError(f"ceres_r11_elev_climb failed from {st}")

    # Step onto the ship pad trigger (gs=32) if not already triggered on landing.
    for _ in range(40):
        cur = session.state
        if int(cur.game_state) in GS_CERES_LEAVE or int(cur.room_id) != ROOM_CERES_ELEVATOR:
            break
        if int(cur.samus_x) > 136:
            act = buttons("LEFT", "B")
        elif int(cur.samus_x) < 120:
            act = buttons("RIGHT", "B")
        else:
            act = idle_action()
        session.step(act, "ceres_r11_ship_pad")

    for _ in range(2_400):
        cur = session.state
        if (
            int(cur.room_id) == ROOM_LANDING_SITE
            and int(cur.game_state) == GS_ORDINARY
            and not cur.door_transition
        ):
            return cur
        session.step(idle_action(), "ceres_to_zebes")
    raise TimeoutError(f"ceres_r11_elev_climb missed Landing Site: {session.state}")


__all__ = [
    "play_ceres_elevator_out",
    "play_ceres_elevator_return",
    "play_ceres_falling_out",
    "play_ceres_falling_return",
    "play_ceres_flat_out",
    "play_ceres_flat_return",
    "play_ceres_magnet_out",
    "play_ceres_magnet_return",
    "play_ceres_ridley",
    "play_ceres_scientist_out",
    "play_ceres_scientist_return",
]
