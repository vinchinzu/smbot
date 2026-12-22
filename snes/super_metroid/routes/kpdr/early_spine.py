"""Morph spine: Ceres prefix + Landing→Morph seeds.

Ceres boot / outbound / escape live in :mod:`super_metroid.routes.rooms.ceres.spine`.
This module composes that prefix with hash-pinned Crateria seeds.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid.door_kinematics import DoorExitTrace
from super_metroid.paths import POLICY_DIR
from super_metroid.progression.types import (
    DoorEdge,
    ProgressCondition,
    ProgressionMilestone,
)
from super_metroid.ram import MORPH_BALL_MASK, SuperMetroidState
from super_metroid.routes.controller_common import hold_until, require_room
from super_metroid.routes.rooms.ceres import (
    _CERES_ARM_PUMP_PERIOD,
    _arm_pump_dash_spans,
    play_ceres_escape_to_landing,
    play_ceres_outbound_to_ridley,
)
from super_metroid.routes.rooms.ceres.spine import (
    CERES_DOOR_EDGES,
    CERES_MILESTONES,
    CERES_SPINE,
    _BOOT_MAX_FRAMES,
    _BOOT_MENU_MASH_FRAMES,
    _boot_spans,
    play_boot_to_ceres,
    play_boot_to_ceres_tas,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_BLUE_BRINSTAR_ELEVATOR,
    ROOM_CLIMB,
    ROOM_CONSTRUCTION,
    ROOM_FLYWAY,
    ROOM_LANDING_SITE,
    ROOM_MORPH,
    ROOM_PARLOR,
    ROOM_PIT,
)
from super_metroid.routes.kpdr.spine import SpineHop
from super_metroid.routes.runtime import Action, ActionSpan, ControllerSession, RouteSession, Split, hold
from super_metroid.routes.skills.door_exit import (
    HorizontalDoorExitConfig,
    ShortHopRule,
    dash_exit_horizontal,
)

__all__ = [
    "MORPH_SPINE",
    "MORPH_DOOR_EDGES",
    "MORPH_MILESTONES",
    "play_morph_hops",
    "play_ship_to_morph",
    "play_landing_to_parlor_fast",
    "play_flyway_to_parlor_fast",
    "play_construction_return_beam",
    "morph_route_hops",
    "continuous_edges_from_morph_spine",
    "validate_morph_spine",
    # Stable re-exports for tests / continuous consumers.
    "play_ceres_outbound_to_ridley",
    "play_ceres_escape_to_landing",
    "play_boot_to_ceres",
    "play_boot_to_ceres_tas",
    "_boot_spans",
    "_BOOT_MENU_MASH_FRAMES",
    "_BOOT_MAX_FRAMES",
    "_CERES_ARM_PUMP_PERIOD",
    "_arm_pump_dash_spans",
]


# ---------------------------------------------------------------------------
# Landing → Morph seed hops (hash-pinned room seeds)
# ---------------------------------------------------------------------------


def _load_room_seed(index: int, name: str) -> list[Action]:
    path = POLICY_DIR / f"seg{index:02d}_{name}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [np.asarray(action, dtype=np.int8) for action in payload["raw_buttons"]]


def _play_seed_to_room(
    session: RouteSession,
    *,
    index: int,
    name: str,
    target_room: int | None,
    align_elevator: bool = False,
    landing_door_adapter: bool = False,
) -> None:
    if align_elevator:
        session.span(ActionSpan((), 17, "elevator_seed_alignment"))
    source_room = session.state.room_id
    session.raw_actions(_load_room_seed(index, name), f"seed_{name}")

    if landing_door_adapter and session.state.room_id == source_room:
        for _ in range(90):
            session.step(buttons("LEFT", "X"), "landing_door_adapter_shoot")
            if session.state.game_state == 11:
                break
        for _ in range(180):
            session.step(buttons("LEFT"), "landing_door_adapter_enter")
            if session.state.room_id != source_room:
                break

    if target_room is not None and session.state.room_id != target_room:
        if session.state.game_state != 11:
            raise RuntimeError(
                f"seed {name} missed 0x{target_room:04X}: {session.state}"
            )
        session.wait_until(
            lambda state, target=target_room: state.room_id == target,
            timeout=180,
            reason=f"seed_{name}_transition_settle",
        )


def play_landing_to_parlor(session: RouteSession) -> None:
    _play_seed_to_room(
        session,
        index=0,
        name="landing_site",
        target_room=ROOM_PARLOR,
        landing_door_adapter=True,
    )


def play_landing_to_parlor_fast(
    session: ControllerSession,
    *,
    trace_out: list[DoorExitTrace] | None = None,
) -> SuperMetroidState:
    """State-driven Landing Site (0x91F8 -> 0x92FD) west dash with arm-pumped beam line.

    Waits out the ship-landing cutscene (``pose==0``) while preloading ``LEFT+B``,
    then uses a fast arm-pumped beam search (avoiding the ship fall-stop at
    ``x=941`` and pre-opening the west blue hatch in flight) to beat WR 1,056f
    by ~10f while carrying speed into Parlor. Falls back to
    ``dash_exit_horizontal`` when ``trace_out`` is requested or without an env.
    """
    label = "landing_to_parlor_fast"
    require_room(session, ROOM_LANDING_SITE, label)
    if trace_out is None and getattr(session, "env", None) is not None:
        from super_metroid.routes.controller_common import hold
        from super_metroid.routes.skills.beam import BeamSpec, play_door_leg, with_pumps

        while session.state.pose == 0 and session.frame < 750:
            hold(session, 1, "LEFT", "B", reason=f"{label}_cutscene")
        cap_tile = 0x10002 + 2 * (72 * 144 + 1)
        st0 = session.state
        spec = BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=(
                (st0.samus_x, st0.samus_y),
                (1040, 1106),
                (920, 1163),
                (750, 1211),
                (550, 1195),
                (350, 1211),
                (180, 1211),
                (80, 1163),
                (12, 1163),
            ),
            chords=with_pumps(
                ("L+B", "L+B+A", "L+B+X", "L+B+r+X", "L+B+A+X", "L+B+A+r+X", "L+A", "L")
            ),
            goal="door",
            goal_x=(0, 48),
            goal_y=(1120, 1190),
            chunk=3,
            width=180,
            per_cell=24,
            tube=96.0,
            speed_weight=16.0,
            max_frames=320,
            extra_frames=4,
            smooth=True,
            watch=((cap_tile, 0x1000),),
            reward=((cap_tile, 0x1000, 8, 80.0), (cap_tile, 0x1000, 0, 140.0)),
        )
        try:
            return play_door_leg(session, (spec,), ROOM_PARLOR, label=label, keep=5)
        except TimeoutError:
            pass
    cfg = HorizontalDoorExitConfig(
        direction="LEFT",
        shoot_x_range=(20, 215),
        shoot_y_range=(1135, 1220),
        shoot_aim="R",
        shoot_every=0,
        arm_pump=False,
        carry_momentum=True,
        wait_cutscene_pose0=True,
        preload_cutscene_input=True,
        timeout=1100,
        allowed_rooms=(ROOM_LANDING_SITE, ROOM_PARLOR),
    )
    return dash_exit_horizontal(session, ROOM_PARLOR, cfg, label=label, trace_out=trace_out)


def play_flyway_to_parlor_fast(
    session: ControllerSession,
    *,
    trace_out: list[DoorExitTrace] | None = None,
) -> SuperMetroidState:
    """State-driven Flyway (0x9879 -> 0x92FD) west dash with angle-up cap shot and short-hop.

    Arm-pumps west across the lower trough, fires one angle-up (``R+X``) shot to
    pre-open the elevated west blue hatch before jumping, short-hops the west step
    with early ``A`` release (``release_y=122``), and carries momentum into Parlor.
    """
    label = "flyway_to_parlor_fast"
    require_room(session, ROOM_FLYWAY, label)
    cfg = HorizontalDoorExitConfig(
        direction="LEFT",
        hop_rules=(
            ShortHopRule(
                (100, 140),
                min_y=152,
                release_y=122,
                max_hold_frames=16,
                label="west_step",
            ),
        ),
        shoot_x_range=(20, 200),
        shoot_y_range=(110, 195),
        shoot_aim="R",
        shoot_every=0,
        arm_pump=True,
        carry_momentum=True,
        timeout=360,
        allowed_rooms=(ROOM_FLYWAY, ROOM_PARLOR),
    )
    return dash_exit_horizontal(session, ROOM_PARLOR, cfg, label=label, trace_out=trace_out)


def play_parlor_to_climb(session: RouteSession) -> None:
    from super_metroid.routes.rooms.crateria.parlor_descent import (
        parlor_moonfall_enabled,
        play_parlor_to_climb_moonfall,
    )

    if parlor_moonfall_enabled(session):
        play_parlor_to_climb_moonfall(session)
        return
    _play_seed_to_room(session, index=1, name="parlor", target_room=ROOM_CLIMB)


def play_climb_to_pit(session: RouteSession) -> None:
    from super_metroid.routes.rooms.crateria.climb_descent import (
        climb_moonfall_enabled,
        play_climb_to_pit_moonfall,
    )

    if climb_moonfall_enabled(session):
        play_climb_to_pit_moonfall(session)
        return
    _play_seed_to_room(session, index=2, name="climb", target_room=ROOM_PIT)


def play_pit_to_elevator(session: RouteSession) -> None:
    _play_seed_to_room(
        session, index=3, name="pit_room", target_room=ROOM_BLUE_BRINSTAR_ELEVATOR
    )


def play_pit_to_elevator_fast(session: ControllerSession) -> None:
    """Carry the Climb exit speed across Pit's upper platforms."""
    if session.state.room_id != ROOM_PIT:
        raise RuntimeError(f"Pit crossing requires the Climb entrance: {session.state}")

    def run_to(x: int, *aim: str) -> None:
        hold_until(
            session,
            lambda state: state.samus_x >= x,
            "RIGHT", "B", *aim,
            timeout=100,
            reason=f"pit_run_to_{x}",
        )

    def jump(frames: int) -> None:
        hold(session, frames, "RIGHT", "B", "A", reason="pit_spin_jump")

    # Cross the first low ceiling and land on the narrow shelf.
    run_to(64, "L", "X")
    run_to(89)
    run_to(114, "X")
    run_to(138, "L", "X")
    jump(15)
    run_to(258)
    run_to(274, "X")
    jump(5)
    run_to(308)
    run_to(314, "X")
    run_to(321, "L", "X")

    # Two jumps across the center pillars and one onto the last platform.
    jump(20)
    run_to(415)
    run_to(424, "X")
    run_to(431)
    run_to(449, "L", "X")
    jump(15)
    run_to(556)
    run_to(563, "X")
    run_to(571, "L", "X")
    jump(10)
    run_to(649)
    run_to(655, "DOWN")
    run_to(710)
    run_to(719, "X")
    run_to(725, "L", "X")

    for _ in range(220):
        state = session.state
        if (
            state.room_id == ROOM_BLUE_BRINSTAR_ELEVATOR
            and state.game_state == 8
            and not state.door_transition
        ):
            return
        names = ("RIGHT", "B") if state.room_id == ROOM_PIT and state.game_state == 8 else ()
        hold(session, 1, *names, reason="pit_exit")
    raise TimeoutError(f"Pit missed the Blue Brinstar elevator: {session.state}")


class _PitCaptureSession:
    """Scratch session capturing buttons on ``env`` without touching the caller's session."""

    def __init__(self, env) -> None:
        from super_metroid.ram import parse_env_state

        self.env = env
        self.frame = 0
        self.actions: list = []
        self.state = parse_env_state(env, mode="nav")

    def step(self, action, reason: str) -> object:
        import numpy as np
        from super_metroid.ram import parse_env_state

        row = np.asarray(action, dtype=np.int8)
        self.env.em.set_button_mask(row, 0)
        self.env.em.step()
        self.env.data.update_ram()
        self.actions.append(row.copy())
        self.frame += 1
        self.state = parse_env_state(self.env, frame=self.frame, mode="nav")
        return self.state


def _eval_pit_tape(env, snap: bytes, actions, ref_entry, *, check_from: int = 0):
    """Replay ``actions`` from ``snap`` and return ``(frames, gap, E, M, buttons)`` or ``None``."""
    import numpy as np
    from super_metroid.routes.skills.tas_follow import _entry_gap, _live
    from super_metroid.routes.skills.beam import chord

    env.em.set_state(snap)
    out = []
    start_check = max(0, check_from)
    for idx, row in enumerate(actions):
        env.em.set_button_mask(row, 0)
        env.em.step()
        out.append(row)
        if idx >= start_check:
            env.data.update_ram()
            motion, gs, room, energy, *_ = _live(env)
            if gs == 8 and room == ROOM_CLIMB:
                ram = env.data.memory.blocks[0x7E0000]
                missiles = int(ram[0x09C6]) | (int(ram[0x09C7]) << 8)
                return len(out), _entry_gap(motion, ref_entry), energy, missiles, np.stack(out)
    idle = chord("-")
    for _ in range(36):
        env.em.set_button_mask(idle, 0)
        env.em.step()
        out.append(idle)
        env.data.update_ram()
        motion, gs, room, energy, *_ = _live(env)
        if gs == 8 and room == ROOM_CLIMB:
            ram = env.data.memory.blocks[0x7E0000]
            missiles = int(ram[0x09C6]) | (int(ram[0x09C7]) << 8)
            return len(out), _entry_gap(motion, ref_entry), energy, missiles, np.stack(out)
    return None


def _recover_pit_resources(
    env,
    snap: bytes,
    actions,
    min_missiles: int,
    min_energy: int,
    ref_entry,
):
    """Live read-only lookahead: recover both ``E >= min_energy`` and ``M >= min_missiles``.

    On the Sniq 3653M line Samus spends 1 Missile on ``f01`` and takes two 15-HP
    damage boosts (``slot 1`` and ``slot 3``), walking directly over ``slot 2``
    and ``slot 4`` drops and passing within 5 px of ``slot 0``'s drop around
    ``x=613``. Shifting mid-room beam shots (and, when needed, pausing 3–8f at
    ``x<=614`` with an optional 1–2f shift on the opening shot so ``slot 0``
    drops Big Energy or Missile) restores ``E=99/99`` (needed for Bomb Torizo's
    full-health ``$86:F106`` drop boost) and ``M=5/5`` (Flyway pink door) in
    ~422–431f with zero RAM writes.
    """
    import numpy as np
    from super_metroid.dev.common import make_search_env

    arr = np.asarray(actions, dtype=np.int8)
    check_from = max(0, len(arr) - 24)
    search_env = make_search_env(skip_dsp=True)
    search_env.reset()
    try:
        return _recover_pit_resources_inner(
            search_env, snap, arr, check_from, min_missiles, min_energy, ref_entry
        )
    finally:
        search_env.close()


def _recover_pit_resources_inner(
    env,
    snap: bytes,
    arr,
    check_from: int,
    min_missiles: int,
    min_energy: int,
    ref_entry,
):
    import numpy as np

    base = _eval_pit_tape(env, snap, arr, ref_entry, check_from=check_from)
    if base is not None and base[2] >= min_energy and base[3] >= min_missiles:
        return base

    # Locate opening Missile shot (x1), grounded landing near slot 0 (x<=614),
    # and in-room beam shots before the door transition.
    env.em.set_state(snap)
    door_f = len(arr)
    pause_f = 40
    found_pause = False
    for f, row in enumerate(arr):
        env.em.set_button_mask(row, 0)
        env.em.step()
        if 28 <= f <= 60 and not found_pause:
            env.data.update_ram()
            ram = env.data.memory.blocks[0x7E0000]
            sx = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
            vdir = int(ram[0x0B36]) & 0xFF
            if sx <= 616 and vdir == 0:
                pause_f = f
                found_pause = True
        elif f >= 180 and (f & 3) == 0:
            env.data.update_ram()
            ram = env.data.memory.blocks[0x7E0000]
            if (int(ram[0x0998]) | (int(ram[0x0999]) << 8)) != 8:
                door_f = f
                break

    x1_candidates = [f for f in range(min(8, len(arr))) if arr[f, 9]]
    x1 = x1_candidates[0] if x1_candidates else 1
    shots = [
        f for f in range(24, min(door_f, len(arr)))
        if arr[f, 9] and (f == 0 or not arr[f - 1, 9])
    ]

    def _meets(cand) -> bool:
        return (
            cand is not None
            and cand[2] >= min_energy
            and cand[3] >= min_missiles
        )

    def _better(cand, cur) -> bool:
        if not _meets(cand):
            return False
        if cur is None:
            return True
        return (cand[0] + 2.0 * cand[1], -cand[2]) < (cur[0] + 2.0 * cur[1], -cur[2])

    best = None

    # Pass 1: zero-pause single-shot shifts (422f if slot 2 + slot 4 suffice).
    for sf in shots:
        for df in range(-8, 14):
            nf = sf + df
            if df == 0 or nf < 20 or nf >= door_f:
                continue
            cand_arr = arr.copy()
            cand_arr[sf : min(sf + 3, door_f), 9] = 0
            cand_arr[nf, 9] = 1
            got = _eval_pit_tape(env, snap, cand_arr, ref_entry, check_from=check_from)
            if _better(got, best):
                best = got
    if best is not None:
        return best

    # Pass 2: brief pause at x<=616 to collect slot 0's drop (+20 E or +2 M),
    # pruned by a fast 75-frame check that slot 0 actually yielded E>=min_energy
    # or M>=min_missiles before running full-room shot shifts.
    idle = np.zeros((1, 12), dtype=np.int8)
    for x1_df in (0, 1, 2):
        shifted = arr.copy()
        if x1_df:
            nx1 = x1 + x1_df
            if nx1 >= 10:
                continue
            shifted[x1, 9] = 0
            shifted[nx1, 9] = 1
        for k in (3, 4, 5, 6, 7, 8):
            cand0 = np.concatenate([shifted[:pause_f], np.repeat(idle, k, axis=0), shifted[pause_f:]])
            probe_end = min(pause_f + k + 26, len(cand0))
            env.em.set_state(snap)
            for row in cand0[:probe_end]:
                env.em.set_button_mask(row, 0)
                env.em.step()
            env.data.update_ram()
            ram = env.data.memory.blocks[0x7E0000]
            e_mid = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
            m_mid = int(ram[0x09C6]) | (int(ram[0x09C7]) << 8)
            if e_mid < min_energy and m_mid < min_missiles:
                continue

            cf = max(0, len(cand0) - 24)
            got0 = _eval_pit_tape(env, snap, cand0, ref_entry, check_from=cf)
            if _better(got0, best):
                best = got0
                return best

            # Shift mid-room beam shots (slot 2 / slot 4) to roll the complementary drop.
            for sf_orig in shots:
                sf = sf_orig + (k if sf_orig >= pause_f else 0)
                df_end = door_f + k
                for df in range(-8, 14):
                    nf = sf + df
                    if df == 0 or nf < 20 or nf >= df_end:
                        continue
                    cand = cand0.copy()
                    cand[sf : min(sf + 3, df_end), 9] = 0
                    cand[nf, 9] = 1
                    got = _eval_pit_tape(env, snap, cand, ref_entry, check_from=cf)
                    if _better(got, best):
                        best = got
                        return best

    return best


def _play_pit_return_clear(session: ControllerSession, *, min_missiles: int):
    """Beam-only grey-door clear fallback for Pit Room (0x975C -> 0x96BA)."""
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.skills.beam import ClearSpec, clear_room

    if session.state.selected_item:
        hold(session, 1, "Y", reason="pit_clear_select_beam")
    spec = ClearSpec(
        room=ROOM_PIT,
        targets=(0xF653, 0xF353),
        exit_x=24,
        key_shots=True,  # the unlocked west cap still has to be shot
        exit_reach=64,
        reach=120,
        chunk=4,
        width=180,
        max_frames=460,
        reserve=(min_missiles, 0, 0),
        keep=(min_missiles, 0, 0),
        min_energy=40,
        holds=("L+B+X", "L+B+A", "L+B+A+X", "L+B+l", "L+B+l+X", "L+B+r", "R+B+A"),
    )
    clear_room(session, spec, label="pit_return_clear")
    return wait_ordinary_room(session, ROOM_CLIMB, settle_frames=220, label="pit_return_clear")


# ShinyZeni 40:22 WR (NmMx9s-77Qo) beam-only Pit Room return: 5 kills, 0 Missiles spent,
# 1 damage boost (99->84) recovered by the slot-4 Big Energy drop (+20->99), door at ~270f.
_PIT_WR_CORE = (
    (3, "B+L+X"), (1, "B+L+A+X"), (18, "B+L+A"), (2, "B+A"), (8, "B+R"), (1, "B+R+X"),
    (5, "B+L+X"), (5, "B+L"), (6, "B+L+X"), (7, "B+L"), (6, "B+L+A"), (3, "B+L"),
    (1, "B+L+A"), (2, "B+A"), (5, "B+R+A"), (2, "B+A"), (31, "B+L+A"), (4, "B+L"),
    (6, "B+L+X"), (1, "B+L"), (3, "B+D+L"), (7, "B+D"), (3, "B+D+L"), (15, "B+L"),
    (7, "B+L+A"), (27, "B+L"), (6, "B+L+X"), (12, "B+L"), (8, "B+L+A"), (17, "B+L"),
    (5, "B+L+X"), (3, "B+L"), (7, "B+L+l"), (3, "B+L"), (8, "B+L+l"), (7, "B+L"),
)


def _play_pit_wr(
    session: ControllerSession, *, min_energy: int, min_missiles: int
) -> SuperMetroidState | None:
    """Race Zeni's beam-only Pit WR line on a read-only rollout; replay if E/M targets hold."""
    import numpy as np
    from super_metroid.dev.common import make_search_env
    from super_metroid.routes.skills.beam import chord

    env = getattr(session, "env", None)
    if env is None:
        return None
    snap = env.em.get_state()
    core = np.stack([chord(c) for n, c in _PIT_WR_CORE for _ in range(n)])
    cancel = [chord("Y")] if int(session.state.selected_item) != 0 else []
    b_l, b_l_x, idle = chord("B+L"), chord("B+L+X"), chord("-")
    tail = np.stack([b_l_x if (k % 8 < 2) else b_l for k in range(55)])

    same_core = type(env).__name__ == "FastEnv"
    search_env = env if same_core else make_search_env(skip_dsp=True)
    if not same_core:
        search_env.reset()
    best = None
    try:
        def _try(tape_in: np.ndarray, wait: int) -> None:
            nonlocal best
            search_env.em.set_state(snap)
            acts = []
            for _ in range(wait):
                search_env.em.set_button_mask(idle, 0); search_env.em.step(); acts.append(idle)
            for a in cancel:
                search_env.em.set_button_mask(a, 0); search_env.em.step(); acts.append(a)
            door_f = None
            for a in tape_in:
                search_env.em.set_button_mask(a, 0); search_env.em.step(); acts.append(a)
                r = search_env.get_ram()
                gs = int(r[0x0998]) | (int(r[0x0999]) << 8)
                room = int(r[0x079B]) | (int(r[0x079C]) << 8)
                if gs != 8 or room != ROOM_PIT:
                    door_f = len(acts)
                    break
            if door_f is None:
                return
            for _ in range(220):
                search_env.em.set_button_mask(idle, 0); search_env.em.step(); acts.append(idle)
                r = search_env.get_ram()
                gs = int(r[0x0998]) | (int(r[0x0999]) << 8)
                room = int(r[0x079B]) | (int(r[0x079C]) << 8)
                if gs == 8 and room == ROOM_CLIMB:
                    e = int(r[0x09C2]) | (int(r[0x09C3]) << 8)
                    m = int(r[0x09C6]) | (int(r[0x09C7]) << 8)
                    if e >= min_energy and m >= min_missiles:
                        cand = (len(acts), -e, -m, door_f, acts)
                        if best is None or cand[:3] < best[:3]:
                            best = cand
                    return

        for wait in range(0, 7):
            for cut in (237, 239, 241, 243):
                _try(np.vstack([core[:cut], tail]), wait)
            if best is not None and best[0] <= 446:
                break
        if best is None:
            # RNG drop fallback: shift one of the mid-room shots on the same WR tape.
            shot_idx = [i for i in range(24, 235) if core[i, 9] and not core[i - 1, 9]]
            for sf in shot_idx:
                for df in (-3, -2, -1, 1, 2, 3):
                    nf = sf + df
                    if nf < 20 or nf >= 238:
                        continue
                    mod = core[:239].copy()
                    mod[sf : min(sf + 3, 239), 9] = 0
                    mod[nf, 9] = 1
                    _try(np.vstack([mod, tail]), 0)
                    if best is not None:
                        break
                if best is not None:
                    break
    finally:
        if same_core:
            env.em.set_state(snap)
            env.data.update_ram()
        else:
            search_env.close()

    if best is None:
        return None
    frames, neg_e, neg_m, door_f, acts = best
    for a in acts:
        session.step(a, "pit_return_wr")
    if session.state.room_id != ROOM_CLIMB:
        raise RuntimeError(f"pit_return_wr: replay left the plan: {session.state}")
    print(
        f"[pit_return_tas] WR beam line settled at {frames}f (door {door_f}f), "
        f"E={-neg_e}, M={-neg_m}",
        flush=True,
    )
    return session.state


def play_pit_return_tas(session: ControllerSession):
    """Cross Pit Room east-to-west (0x975C -> 0x96BA) via WR beam line or Sniq TAS-follow.

    Both Pit doors are grey (`$0E50 == 5` kills required). First tries Zeni's
    40:22 WR beam-only line (~445f, 0 Missiles spent, E=99/M=5 preserved) on
    read-only rollouts, falling back to Sniq's `return_any_3653M/975C` line
    with shot-timing recovery and then beam-only :func:`clear_room`.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.beam import chord
    from super_metroid.routes.skills.tas_follow import LEGAL_TRACK_CHORDS, Follow, TasRoom, play_tas_room

    state = session.state
    env = getattr(session, "env", None)
    if state.room_id != ROOM_PIT or env is None:
        raise RuntimeError(f"Pit TAS return requires room 0x975C with an emulator: {state}")

    entry_missiles = int(state.missiles)
    entry_energy = int(state.health)
    min_missiles = min(entry_missiles, 5)
    # Preserve full base health (E=99) when arriving healthy so Bomb Torizo
    # keeps the $86:F106 full-health Missile drop boost.
    min_energy = min(entry_energy, 99)
    wr_done = _play_pit_wr(session, min_energy=min_energy, min_missiles=min_missiles)
    if wr_done is not None:
        return wr_done
    if entry_missiles <= 0:
        return _play_pit_return_clear(session, min_missiles=0)

    from dataclasses import replace

    slice_dir = TAS_SLICE_DIR / "return_any_3653M"
    try:
        ref0 = TasRoom.load(ROOM_PIT, slice_dir)
    except FileNotFoundError as exc:
        print(f"[pit_return_tas] {exc}; falling back to clear_room", flush=True)
        return _play_pit_return_clear(session, min_missiles=min_missiles)

    # Keep the movie's f007 SELECT (deselects Missiles back to Beam after the
    # f001 opening shot), and strip later SELECT presses (f135) so Samus stays
    # on Beam for the rest of the room and never spends a second Missile.
    se_mask = ~(1 << 13)
    ref = replace(
        ref0,
        raw_pads=tuple(p if i < 20 else (p & se_mask) for i, p in enumerate(ref0.raw_pads)),
        pads=tuple(p if ref0.frames[i] < 20 else (p & se_mask) for i, p in enumerate(ref0.pads)),
    )

    snap = env.em.get_state()
    best = None
    try:
        cap = _PitCaptureSession(env)
        if cap.state.selected_item > 1:
            cap.step(chord("Y"), "pit_return_cancel_item")
        if cap.state.selected_item == 0:
            cap.step(chord("SE"), "pit_return_select_missiles")
        step = Follow(
            chunk=1,
            width=280,
            per_cell=24,
            max_frames=360,
            near=24.0,
            shifts=(-2, -1, 0, 1, 2),
            chords=LEGAL_TRACK_CHORDS,
            pickups=((30, 0x0E50, 2), (70, 0x0E50, 3), (135, 0x0E50, 4), (185, 0x0E50, 5)),
            retries=((38.0, 360, 28),),
        )
        play_tas_room(
            cap,
            ref,
            (step,),
            join=12,
            dest=ROOM_CLIMB,
            label="pit_return_tas",
            gap_weight=2.0,
            door_limit=48,
        )
        best = _recover_pit_resources(env, snap, cap.actions, min_missiles, min_energy, ref.entry)
    except TimeoutError as exc:
        print(f"[pit_return_tas] TAS follow failed: {exc}; falling back to clear_room", flush=True)
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    if best is None:
        print(
            f"[pit_return_tas] could not recover E>={min_energy} M>={min_missiles} on TAS line; "
            f"falling back to beam-only clear_room",
            flush=True,
        )
        return _play_pit_return_clear(session, min_missiles=min_missiles)

    frames, gap, energy, missiles, buttons_arr = best
    for action in buttons_arr:
        session.step(action, "pit_return_tas")
    if session.state.room_id != ROOM_CLIMB:
        raise RuntimeError(f"pit_return_tas: replay left the plan: {session.state}")
    print(
        f"[pit_return_tas] settled at {frames}f, next entry gap {gap:.1f}, "
        f"E={energy}, M={missiles}",
        flush=True,
    )
    return session.state


def play_elevator_to_morph_room(session: RouteSession) -> None:
    """BB elev → Morph. Prefer product seed; re-pin if elev status phase misses.

    Elev standing flag ``$0E16`` toggles each frame. Product open-loop DOWN
    lands on a ``1`` frame; a faster Ceres path (TAS boot) can invert that
    parity so the same seed crouches instead of boarding. First attempt is
    exact product (parity 1, no pad walk). On miss, re-seat pad and try
    parity 0 / 2, then WRAM-reactive board.
    """
    seed = _load_room_seed(4, "bb_elev_hallway")

    def _try_seed(parity: int, *, reseat: bool) -> bool:
        if session.state.room_id == ROOM_MORPH:
            return True
        if session.state.room_id != ROOM_BLUE_BRINSTAR_ELEVATOR:
            return False
        if reseat:
            for _ in range(80):
                st = session.state
                if st.room_id != ROOM_BLUE_BRINSTAR_ELEVATOR:
                    break
                x = int(st.samus_x)
                if 128 <= x <= 148 and abs(int(st.velocity_x)) <= 1:
                    break
                if x < 128:
                    session.step(buttons("RIGHT"), "bb_elev_to_pad")
                elif x > 148:
                    session.step(buttons("LEFT"), "bb_elev_to_pad")
                else:
                    session.step(idle_action(), "bb_elev_to_pad")
        for _ in range(parity):
            session.step(idle_action(), "elevator_seed_parity")
        session.span(ActionSpan((), 17, "elevator_seed_alignment"))
        session.raw_actions(seed, "seed_bb_elev_hallway")
        if session.state.room_id == ROOM_MORPH or (
            session.state.room_id == ROOM_BLUE_BRINSTAR_ELEVATOR
            and session.state.game_state in (9, 11)
        ):
            session.wait_until(
                lambda s: s.room_id == ROOM_MORPH,
                timeout=180,
                reason="seed_bb_elev_hallway_transition_settle",
            )
            return True
        return False

    # Faster Ceres shifts $0E16 phase. Try both parities on the pad before
    # the WRAM board; do not burn a reseat+replay when parity 0 is enough.
    if _try_seed(0, reseat=False):
        return
    if _try_seed(1, reseat=False):
        return
    _play_bb_elev_reactive(session)


def _elev_status(session: RouteSession) -> int:
    """Samus-on-elevator flag at WRAM ``$0E16`` (toggles while standing on pad)."""
    ram = session.env.get_ram()  # type: ignore[attr-defined]
    return int(ram[0x0E16])


def play_blue_brinstar_elevator_fast(session: RouteSession) -> None:
    """Brake on the pad with angle-up and board on the first ready frame."""
    for _ in range(400):
        state = session.state
        if state.room_id == ROOM_MORPH:
            if state.game_state == 8 and not state.door_transition:
                return
            hold(session, 1, reason="blue_brinstar_elevator_transition")
        elif state.room_id != ROOM_BLUE_BRINSTAR_ELEVATOR:
            break
        elif state.pose == 0 or state.game_state in (9, 11):
            hold(session, 1, reason="blue_brinstar_elevator_ride")
        elif _elev_status(session) == 1 and not (state.velocity_x or state.momentum_x):
            hold(session, 1, "DOWN", reason="blue_brinstar_elevator_board")
        elif state.samus_x < 121:
            hold(session, 1, "RIGHT", "B", reason="blue_brinstar_elevator_run")
        elif state.samus_x > 135:
            hold(session, 1, "LEFT", reason="blue_brinstar_elevator_center")
        else:
            hold(session, 1, "L", reason="blue_brinstar_elevator_brake")
    raise TimeoutError(f"Blue Brinstar elevator missed Morph: {session.state}")


# Construction Zone return: morph tunnel, shaft, the middle platform, then up
# the column of shot blocks to the upper-left door. Guides only rank the
# search; the ROM picks every button.
def _cz_block(row: int, col: int) -> tuple[int, int]:
    """Level word of a Construction Zone block (16 wide), read as its type."""
    return (0x10002 + 2 * (row * 16 + col), 0x1000)


# Shot blocks around the column, projectile count and the first two shot heights.
_CZ_WATCH = tuple(_cz_block(r, c) for r in (8, 10, 12, 16) for c in (6, 7, 8, 9)) + (
    (0x0CCE, 1), (0x0B78, 24), (0x0B7A, 24),
)
_CZ_REWARD = tuple((*_cz_block(r, 8), 0, 40.0) for r in (8, 10, 12))
_CZ_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "D", "U", "X", "U+X", "U+A", "U+A+X", "D+A", "D+A+X",
)


def play_construction_return_beam(session: ControllerSession) -> SuperMetroidState:
    """First Missile door back to the Morph Ball Room on four beam legs."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    state = session.state
    if not (
        state.room_id == ROOM_CONSTRUCTION
        and state.game_state == 8
        and not state.door_transition
        and state.collected_items & MORPH_BALL_MASK
        and state.samus_x < 100
        and state.samus_y > 340
    ):
        raise RuntimeError(f"Construction return needs the lower-left door seat: {state}")
    column = dict(watch=_CZ_WATCH, reward=_CZ_REWARD)
    legs: tuple[tuple[str, dict], ...] = (
        ("tunnel", dict(
            guide=((39, 395), (60, 408), (140, 408), (144, 370), (144, 320), (140, 290)),
            goal_x=(70, 215), goal_y=(200, 310), width=160, tube=64.0,
            max_frames=300, extra_frames=24,
        )),
        ("platform", dict(
            guide=((144, 370), (150, 320), (185, 300), (180, 250), (150, 230), (136, 235)),
            goal_x=(100, 170), goal_y=(200, 240), goal_grounded=True, width=240, tube=90.0,
            max_frames=300, extra_frames=45, **column,
        )),
        ("column", dict(
            guide=((136, 250), (136, 235), (136, 200), (136, 175), (136, 140), (136, 110), (100, 110)),
            goal_x=(20, 215), goal_y=(60, 142), width=320, tube=70.0,
            max_frames=360, extra_frames=24, **column,
        )),
        ("door", dict(
            guide=((136, 230), (136, 180), (136, 120), (90, 115), (50, 135), (5, 139)),
            goal="door", goal_x=(0, 60), goal_y=(90, 180), width=240, tube=90.0,
            max_frames=300, extra_frames=6,
            watch=_CZ_WATCH + (_cz_block(6, 1),), reward=_CZ_REWARD,  # plus the door cap
        )),
    )
    for name, leg in legs:
        play_beam(session, BeamSpec(
            room=ROOM_CONSTRUCTION, chords=_CZ_CHORDS, per_cell=30, smooth=True, **leg,
        ), label=f"construction_return_{name}")
    for _ in range(400):
        state = session.state
        if state.room_id == ROOM_MORPH and state.game_state == 8 and not state.door_transition:
            return state
        hold(session, 1, "LEFT", "B", reason="construction_return_door")
    raise TimeoutError(f"Construction return never settled in the Morph Ball Room: {session.state}")


def _play_bb_elev_reactive(session: RouteSession) -> None:
    """Board Blue Brinstar elev by elev-status WRAM, ride to Morph."""
    # Settle door if still transitioning.
    for _ in range(200):
        st = session.state
        if st.room_id != ROOM_BLUE_BRINSTAR_ELEVATOR:
            if st.room_id == ROOM_MORPH:
                return
            break
        if st.game_state == 8 and st.door_transition == 0:
            break
        session.step(buttons("RIGHT"), "bb_elev_door")

    # Walk onto pad center (~x128–145). Product boards from x≈142.
    for _ in range(120):
        st = session.state
        if st.room_id == ROOM_MORPH:
            return
        if st.room_id != ROOM_BLUE_BRINSTAR_ELEVATOR:
            break
        x = int(st.samus_x)
        if 128 <= x <= 148 and abs(int(st.velocity_x)) <= 1:
            break
        if x < 128:
            session.step(buttons("RIGHT", "B"), "bb_elev_to_pad")
        elif x > 148:
            session.step(buttons("LEFT"), "bb_elev_to_pad")
        else:
            session.step(buttons("RIGHT"), "bb_elev_to_pad")

    for _ in range(8):
        session.step(idle_action(), "bb_elev_plant")

    # Wait for elev standing flag ($0E16==1) then DOWN (snaps to elev pose 0).
    boarded = False
    for _ in range(40):
        st = session.state
        if st.room_id == ROOM_MORPH:
            return
        if int(st.pose) == 0 or int(st.samus_y) > 150:
            boarded = True
            break
        if _elev_status(session) == 1:
            session.step(buttons("DOWN"), "bb_elev_board")
        else:
            session.step(idle_action(), "bb_elev_wait_flag")
    if not boarded and int(session.state.pose) != 0:
        # One more forced DOWN pair across both parity frames.
        session.step(buttons("DOWN"), "bb_elev_board")
        session.step(buttons("DOWN"), "bb_elev_board")

    # Ride / wait Morph room.
    for _ in range(400):
        st = session.state
        if st.room_id == ROOM_MORPH:
            if st.game_state == 8:
                return
            session.step(idle_action(), "bb_elev_morph_settle")
            continue
        if st.room_id != ROOM_BLUE_BRINSTAR_ELEVATOR:
            break
        if int(st.pose) == 0 or st.game_state in (9, 11) or int(st.samus_y) > 150:
            session.step(idle_action(), "bb_elev_ride")
        elif _elev_status(session) == 1:
            session.step(buttons("DOWN"), "bb_elev_board")
        else:
            session.step(idle_action(), "bb_elev_ride")
    if session.state.room_id != ROOM_MORPH:
        raise RuntimeError(
            f"bb elev reactive missed Morph: {session.state}"
        )
    # Morph open-loop seed expects elev pose 0 entry (product). Do not force
    # ordinary stand here — that desyncs the seed.


def play_morph_ball_collect(session: RouteSession) -> None:
    """Morph Ball room seed. On miss, return to elev pad and re-seed once.

    Product seed expects elev pose 0 @ x≈128. TAS boot + reactive BB elev can
    land with matching kinematics yet still desync the open-loop tape by phase;
    one pad return + idle-14 re-seed is the cheap residual (not thrash).
    """
    seed = _load_room_seed(5, "morph_ball_room")
    _play_seed_to_room(
        session, index=5, name="morph_ball_room", target_room=None
    )
    if session.state.collected_items & MORPH_BALL_MASK:
        return

    # Walk back toward elev pad (product entry ~x128 y292 pose 0).
    for _ in range(400):
        st = session.state
        if st.room_id != ROOM_MORPH:
            break
        if session.state.collected_items & MORPH_BALL_MASK:
            return
        x = int(st.samus_x)
        if int(st.pose) in (137, 138):
            session.step(idle_action(), "morph_seed_kb")
            continue
        if 110 <= x <= 145 and abs(int(st.velocity_x)) <= 1:
            if int(st.pose) == 0 or abs(int(st.velocity_y)) <= 1:
                break
        if x > 145:
            session.step(buttons("LEFT"), "morph_return_elev")
        elif x < 110:
            session.step(buttons("RIGHT"), "morph_return_elev")
        else:
            session.step(idle_action(), "morph_return_elev")

    for _ in range(14):
        session.step(idle_action(), "morph_seed_phase_align")
    session.raw_actions(seed, "seed_morph_ball_room")
    if not session.state.collected_items & MORPH_BALL_MASK:
        raise RuntimeError(f"Morph Ball was not acquired: {session.state}")


# ---------------------------------------------------------------------------
# Morph play spine = Ceres prefix + Landing→Morph seeds
# ---------------------------------------------------------------------------

MORPH_SPINE: tuple[SpineHop, ...] = CERES_SPINE + (
    SpineHop(
        "landing_to_parlor",
        play_landing_to_parlor,
        ROOM_LANDING_SITE,
        ROOM_PARLOR,
        "Parlor",
        "morph",
        use_transition_split=False,
        exit_direction="left",
        entry_direction="right",
        policy_id="legacy_seed_adapter",
    ),
    SpineHop(
        "parlor_to_climb",
        play_parlor_to_climb,
        ROOM_PARLOR,
        ROOM_CLIMB,
        "Climb",
        "morph",
        use_transition_split=False,
        exit_direction="bottom_left",
        entry_direction="top",
        policy_id="legacy_room_seed",
    ),
    SpineHop(
        "climb_to_pit",
        play_climb_to_pit,
        ROOM_CLIMB,
        ROOM_PIT,
        "Pit",
        "morph",
        use_transition_split=False,
        exit_direction="bottom",
        entry_direction="left",
        policy_id="legacy_room_seed",
    ),
    SpineHop(
        "pit_to_elevator",
        play_pit_to_elevator,
        ROOM_PIT,
        ROOM_BLUE_BRINSTAR_ELEVATOR,
        "Blue Brinstar Elevator",
        "morph",
        use_transition_split=False,
        exit_direction="right",
        entry_direction="left",
        policy_id="legacy_room_seed",
    ),
    SpineHop(
        "elevator_to_morph",
        play_elevator_to_morph_room,
        ROOM_BLUE_BRINSTAR_ELEVATOR,
        ROOM_MORPH,
        "Morph Ball Room",
        "morph",
        use_transition_split=False,
        exit_direction="elevator",
        entry_direction="right",
        policy_id="legacy_room_seed",
    ),
    SpineHop(
        "morph_ball",
        play_morph_ball_collect,
        ROOM_MORPH,
        ROOM_MORPH,
        "Morph Ball collect",
        "morph",
        use_transition_split=False,
        policy_id="legacy_room_seed",
    ),
)


# ---------------------------------------------------------------------------
# Graph tables (morph stage source of truth for progression/stages/morph.py)
# ---------------------------------------------------------------------------

MORPH_DOOR_EDGES: tuple[DoorEdge, ...] = CERES_DOOR_EDGES + (
    # Seed hops — also emitted from MORPH_SPINE door meta (see continuous_edges).
    DoorEdge(
        "landing_to_parlor",
        ROOM_LANDING_SITE,
        ROOM_PARLOR,
        "left",
        "right",
        policy_id="legacy_seed_adapter",
        verification="continuous",
    ),
    DoorEdge(
        "parlor_to_climb",
        ROOM_PARLOR,
        ROOM_CLIMB,
        "bottom_left",
        "top",
        policy_id="legacy_room_seed",
        verification="continuous",
    ),
    DoorEdge(
        "climb_to_pit",
        ROOM_CLIMB,
        ROOM_PIT,
        "bottom",
        "left",
        policy_id="legacy_room_seed",
        verification="continuous",
    ),
    DoorEdge(
        "pit_to_elevator",
        ROOM_PIT,
        ROOM_BLUE_BRINSTAR_ELEVATOR,
        "right",
        "left",
        policy_id="legacy_room_seed",
        verification="continuous",
    ),
    DoorEdge(
        "elevator_to_morph",
        ROOM_BLUE_BRINSTAR_ELEVATOR,
        ROOM_MORPH,
        "elevator",
        "right",
        policy_id="legacy_room_seed",
        verification="continuous",
    ),
    # Post-collect continuity into bombs (not a morph play hop).
    DoorEdge(
        "morph_to_construction",
        ROOM_MORPH,
        ROOM_CONSTRUCTION,
        "right",
        "left",
        frozenset({"morph_ball"}),
        "legacy_room_seed",
        "continuous",
    ),
)

MORPH_MILESTONES: tuple[ProgressionMilestone, ...] = CERES_MILESTONES + (
    ProgressionMilestone(
        "morph_ball",
        "Morph Ball collected naturally",
        ProgressCondition(room_id=ROOM_MORPH, collected_items_mask=MORPH_BALL_MASK),
        acquires=frozenset({"morph_ball"}),
        timeout_frames=8_000,
        policy_id="legacy_room_seed",
    ),
)


def continuous_edges_from_morph_spine(
    spine: Sequence[SpineHop] = MORPH_SPINE,
) -> tuple[DoorEdge, ...]:
    """DoorEdges emitted by morph play hops that declare door meta.

    Full topology (including multi-room Ceres intermediates and morph→construction)
    remains :data:`MORPH_DOOR_EDGES`. This helper is for tests / join checks that
    seed hops match the graph.
    """
    return tuple(hop.as_door_edge() for hop in spine if hop.emits_door_edge)


def morph_route_hops(spine: Sequence[SpineHop] = MORPH_SPINE) -> tuple[SpineHop, ...]:
    """Morph spine as hop sequence (same type as Super+ deltas)."""
    return tuple(spine)


def play_morph_hops(
    session: RouteSession,
    splits: list[Split],
    spine: Sequence[SpineHop] = MORPH_SPINE,
) -> None:
    """Run morph spine via shared :func:`~super_metroid.routes.tips.play_hops`."""
    from super_metroid.routes.tips import play_hops

    play_hops(session, splits, spine)


def play_ship_to_morph(
    session: RouteSession,
    splits: list[Split],
) -> None:
    """Run the real Landing Site → Morph Ball suffix of the vanilla spine.

    This is the reusable edge-policy entry point for randomizer consumers that
    begin at a natural Landing Site observation.  It deliberately reuses the
    vanilla room policies and excludes the power-on/Ceres prefix.
    """
    play_morph_hops(session, splits, MORPH_SPINE[3:])


def validate_morph_spine(spine: Sequence[SpineHop] = MORPH_SPINE) -> None:
    """Dev check: morph tip hops unique; door edge ids unique vs hand list."""
    hop_ids: set[str] = set()
    for hop in spine:
        if hop.tip_id != "morph":
            raise RuntimeError(f"Morph spine hop {hop.hop_id!r} tip_id={hop.tip_id!r}")
        if hop.hop_id in hop_ids:
            raise RuntimeError(f"Duplicate morph hop_id {hop.hop_id!r}")
        hop_ids.add(hop.hop_id)
    required = {
        "first_ceres_control",
        "ridley_countdown",
        "zebes_landing",
        "morph_ball",
    }
    missing = required - hop_ids
    if missing:
        raise RuntimeError(f"Morph spine missing milestone hops: {sorted(missing)}")

    hand_ids = {e.edge_id for e in MORPH_DOOR_EDGES}
    for edge in continuous_edges_from_morph_spine(spine):
        if edge.edge_id not in hand_ids:
            raise RuntimeError(
                f"Morph spine DoorEdge {edge.edge_id!r} missing from MORPH_DOOR_EDGES"
            )


validate_morph_spine()
