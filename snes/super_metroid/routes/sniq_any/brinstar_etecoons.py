"""Chunk C1 (Rows 38-48): Etecoons, Main Shaft Power Bomb, Big Pink Charge, to Red Tower.

Follows Sniq Any% (#3653M) through Green and Pink Brinstar:
- Rows 38-42: Etecoons E-Tank (299 max E) + Etecoon Super (10 max Supers).
- Row 43: Green Brinstar Main Shaft self-door (``0x9AD9 -> 0x9AD9``) collecting
  the first Power Bomb pack (5 max PB) while bridging 16 illegal L+R frames.
- Rows 44-48: Dachora, Big Pink Charge Beam only (no Pink Missile!), Green Hill
  Zone, and Noob Bridge into Red Tower (``0xA253``).
"""

from __future__ import annotations

from super_metroid.ram import (
    ADDR_COLLECTED_BEAMS,
    ADDR_MAX_HEALTH,
    ADDR_MAX_POWER_BOMBS,
    ADDR_MAX_SUPER_MISSILES,
    SuperMetroidState,
    parse_env_state,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.tas_follow import Follow, Replay
from super_metroid.routes.sniq_any.slices import (
    FAST_CHORDS,
    FAST_SHIFTS,
    follow_pickup_leg,
    follow_sniq_leg,
)

ROOM_MAIN_SHAFT = 0x9AD9
ROOM_BEETOM = 0x9FE5
ROOM_ETECOON_ETANK = 0xA011
ROOM_ETECOON_SUPER = 0xA051
ROOM_DACHORA = 0x9CB3
ROOM_BIG_PINK = 0x9D19
ROOM_GHZ = 0x9E52
ROOM_NOOB_BRIDGE = 0x9FBA
ROOM_RED_TOWER = 0xA253

_CHORDS = FAST_CHORDS + ("D+L", "D+R")


def _door_accept(room: int, door: int, *, min_energy: int = 1, check=None):
    def _pred(env) -> bool:
        st = parse_env_state(env, mode="nav")
        if st.room_id != room or st.door_def_ptr != door or st.health < min_energy:
            return False
        return True if check is None else bool(check(st))
    return _pred


def play_r38_main_shaft_to_beetom(session: ControllerSession) -> SuperMetroidState:
    """Row 38: Green Brinstar Main Shaft SFS (Stored Fall Speed) clip through the y=1696 PB floor."""
    from retro_harness.fastcore.pool import SearchContext, get_pool
    from super_metroid.dev.common import SearchEnvFactory, rollout_jobs, state_backend, supports_skip_dsp
    from super_metroid.routes.controller_common import require_room
    from super_metroid.routes.skills.beam import chord
    from super_metroid.routes.skills.tas_follow import Seed, _follow, _replay, _seeds_from
    from super_metroid.routes.sniq_any.slices import load_row_slice
    import numpy as np

    label = "sniq_r38_main_shaft_to_beetom"
    require_room(session, ROOM_MAIN_SHAFT, label)
    env = session.env
    ref = load_row_slice(38, ROOM_MAIN_SHAFT, sanitize=True)
    start = env.em.get_state()
    backend = state_backend(start)
    n_jobs = rollout_jobs(backend, 0)
    skip_dsp = supports_skip_dsp(backend)
    pool, owned = get_pool((backend, skip_dsp), n_jobs, SearchEnvFactory(backend, skip_dsp=skip_dsp))
    clipped_actions: np.ndarray | None = None
    try:
        with SearchContext(ref) as (ctx_id, ctx_path):
            seeds = [Seed(start, 0, np.zeros((0, 12), dtype=np.int8))]
            # 1. Climb to elevator edge (bridging 1 L+R frame at tau~106).
            s1 = _replay(pool, ctx_id, ctx_path, env, seeds, Replay(goal=100, near=16.0, offsets=(-2, -1, 0, 1, 2)))
            if s1:
                hits, _ = _follow(
                    pool, ctx_id, ctx_path, s1, ref,
                    Follow(goal=125, near=18.0, chunk=2, width=80, per_cell=8, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=50, stall=40),
                    backend,
                )
            else:
                hits, _ = _follow(
                    pool, ctx_id, ctx_path, seeds, ref,
                    Follow(goal=125, near=24.0, chunk=2, width=90, per_cell=10, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=180, stall=80),
                    backend,
                )
            if not hits:
                raise TimeoutError(f"{label}: climb to tau=125 failed")
            seeds = _seeds_from(env, start, hits)
            # 2. Pump Stored Fall Speed to vy=-17 across tau=175..435.
            seeds = _replay(pool, ctx_id, ctx_path, env, seeds, Replay(goal=175, near=10.0, offsets=(-3, -2, -1, 0, 1, 2, 3)))
            if not seeds:
                raise TimeoutError(f"{label}: replay to tau=175 failed")
            seeds = _replay(pool, ctx_id, ctx_path, env, seeds, Replay(goal=435, near=6.0, offsets=(-3, -2, -1, 0, 1, 2, 3)))
            if not seeds:
                raise TimeoutError(f"{label}: SFS pump replay to tau=435 failed")
            # 3. Dodge the mid-shaft Zeela and clip straight through the y=1696 PB floor to (132, 1754).
            hits, _ = _follow(
                pool, ctx_id, ctx_path, seeds, ref,
                Follow(goal=475, near=24.0, chunk=2, width=80, per_cell=8, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=65, stall=50),
                backend,
            )
            if not hits:
                raise TimeoutError(f"{label}: Zeela-dodge follow to tau=475 failed")
            seeds = _seeds_from(env, start, hits)
            hits, fur = _follow(
                pool, ctx_id, ctx_path, seeds, ref,
                Follow(goal=578, near=220.0, chunk=2, width=80, per_cell=8, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=130, stall=60),
                backend,
            )
            if not hits:
                raise TimeoutError(f"{label}: PB-floor clip stalled at {fur}/676")
            clipped_actions = hits[0][2]
    finally:
        if owned:
            pool.close()
            pool.join()
        env.em.set_state(start)
        env.data.update_ram()

    # Commit the verified SFS clip (lands below the y=1696 PB floor at y~1755!).
    for act in clipped_actions:
        session.step(act, f"{label}_sfs_clip")
    print(f"[{label}] clipped below y=1696 PB floor @ f={session.frame} xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 4. Break the shot block at (112, 1776) (0xC, bts=04), drop down the shaft to y=2699, and open blue door 0x8CBE!
    if session.state.selected_item != 0:
        session.step(chord("Y"), f"{label}_beam")
    broke = False
    for k in range(950):
        st = session.state
        if st.room_id == ROOM_BEETOM and st.game_state == 8 and not st.door_transition:
            if st.door_def_ptr != 0x8CBE:
                raise RuntimeError(f"{label}: unexpected door 0x{st.door_def_ptr:04X}")
            return st
        if st.room_id != ROOM_MAIN_SHAFT or st.game_state != 8:
            session.step(chord("L+B"), f"{label}_door_settle")
            continue
        if st.samus_y < 1815:
            # Stand over/next to col 7 (x=112..127) and shoot down / morph-bomb through y=1776.
            if not broke:
                if st.samus_x > 134:
                    act = chord("L")
                elif st.samus_x < 126:
                    act = chord("R")
                elif st.facing != 4:
                    act = chord("L")
                elif k % 6 == 0:
                    act = chord("L+l+X")
                    broke = True
                else:
                    act = chord("L+l")
            else:
                # Step onto x=118..122 and drop through the opened block!
                if st.samus_x > 123:
                    act = chord("L")
                elif st.samus_x < 117:
                    act = chord("R")
                elif k % 14 == 0:
                    act = chord("D+X")
                elif k % 14 == 4:
                    act = chord("D")
                else:
                    act = chord("-")
            session.step(act, f"{label}_break_1776")
        elif st.samus_y < 2680:
            # Cols 2-3 (x=42..56) are 100% open air from y=1824 all the way to y=2699!
            if st.samus_x > 54:
                act = chord("L+B")
            elif st.samus_x < 42:
                act = chord("R")
            elif st.pose in (29, 30, 31, 49, 50, 65):
                act = chord("U")
            else:
                act = chord("-")
            session.step(act, f"{label}_shaft_drop")
        else:
            # On the y=2699 floor: unmorph if still in ball, shoot blue door 0x8CBE, dash into 0x9FE5!
            if st.pose in (29, 30, 31, 49, 50, 65) or st.samus_y > 2704:
                act = chord("U")
            else:
                act = chord("L+B+X") if k % 8 == 0 else chord("L+B")
            session.step(act, f"{label}_enter_beetom")
    raise TimeoutError(
        f"{label}: never settled in Beetom Room 0x9FE5 (end room=0x{session.state.room_id:04X} gs={session.state.game_state} "
        f"xy=({session.state.samus_x},{session.state.samus_y}) p={session.state.pose})"
    )


def play_r39_beetom_to_etecoon(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 39, ROOM_BEETOM, ROOM_ETECOON_ETANK, "sniq_r39_beetom_to_etecoon",
        width=72, per_cell=8, chords=_CHORDS,
        accept=_door_accept(ROOM_ETECOON_ETANK, 0x8F22),
    )


def play_r40_etecoon_etank_to_super(session: ControllerSession) -> SuperMetroidState:
    want_max_e = session.state.max_health + 100
    return follow_pickup_leg(
        session, 40, ROOM_ETECOON_ETANK, ROOM_ETECOON_SUPER, "sniq_r40_etecoon_etank",
        pickup_addr=ADDR_MAX_HEALTH, pickup_rise=100,
        approach_width=72, exit_width=72, chords=_CHORDS,
        accept=_door_accept(ROOM_ETECOON_SUPER, 0x8F3A, check=lambda st: st.max_health == want_max_e),
    )


def play_r41_etecoon_super_pickup(session: ControllerSession) -> SuperMetroidState:
    want_supers = session.state.max_super_missiles + 5
    return follow_pickup_leg(
        session, 41, ROOM_ETECOON_SUPER, ROOM_ETECOON_ETANK, "sniq_r41_etecoon_super",
        pickup_addr=ADDR_MAX_SUPER_MISSILES, pickup_rise=5,
        approach_width=64, exit_width=72, chords=_CHORDS,
        accept=_door_accept(ROOM_ETECOON_ETANK, 0x8F5E, check=lambda st: st.max_super_missiles == want_supers),
    )


def play_r42_etecoon_to_main_shaft(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 42, ROOM_ETECOON_ETANK, ROOM_MAIN_SHAFT, "sniq_r42_etecoon_to_main_shaft",
        width=90, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_door_accept(ROOM_MAIN_SHAFT, 0x8F46),
    )


def play_r43_main_shaft_pb_self_door(session: ControllerSession) -> SuperMetroidState:
    """Row 43: Main Shaft self-door (0x9AD9 -> 0x9AD9) with Power Bomb pickup."""
    want_pb = session.state.max_power_bombs + 5
    return follow_pickup_leg(
        session, 43, ROOM_MAIN_SHAFT, ROOM_MAIN_SHAFT, "sniq_r43_main_shaft_pb",
        pickup_addr=ADDR_MAX_POWER_BOMBS, pickup_rise=5,
        approach_width=100, approach_per_cell=10, exit_width=90, exit_per_cell=8,
        chords=_CHORDS,
        accept=_door_accept(ROOM_MAIN_SHAFT, 0x8D06, check=lambda st: st.max_power_bombs == want_pb),
    )


def play_r44_main_shaft_to_dachora(session: ControllerSession) -> SuperMetroidState:
    """Row 44: Main Shaft -> Dachora Room (PB through y=1696 floor, beam climb, Super door)."""
    from super_metroid.routes.controller_common import require_room
    from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam

    label = "sniq_r44_main_shaft_to_dachora"
    require_room(session, ROOM_MAIN_SHAFT, label)
    # 1. Lay Power Bomb on f=0 so the blast clears the y=1696 PB floor while we climb.
    if session.state.selected_item != 3:
        for _ in range(8):
            if session.state.selected_item == 3:
                break
            session.step(chord("SELECT"), f"{label}_sel_pb")
    before_pb = session.state.power_bombs
    for _ in range(6):
        if session.state.power_bombs < before_pb:
            break
        session.step(chord("L+X"), f"{label}_lay_pb")
    if session.state.selected_item != 0:
        session.step(chord("L+Y"), f"{label}_beam_cancel")

    # 2. Climb out of the morph alcove, through the PB-cleared floor, onto the y=1675 Dachora sill.
    climb = BeamSpec(
        room=ROOM_MAIN_SHAFT,
        guide=(
            (session.state.samus_x, session.state.samus_y),
            (132, 1900),
            (123, 1810),
            (126, 1755),
            (168, 1700),
            (192, 1675),
        ),
        chords=("L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A", "U", "U+A", "L", "R", "-"),
        chunk=2,
        width=64,
        per_cell=10,
        goal_x=(172, 214),
        goal_y=(1673, 1677),
        goal_grounded=True,
        max_frames=220,
        extra_frames=0,
        no_damage=True,
    )
    play_beam(session, climb, label=f"{label}_climb")

    # 3. Dump any stray Missile so M=0 matches Sniq's HUD Select cycle downstream,
    #    then open the Dachora red door (0x8CE2) with 1 Super Missile and dash into 0x9CB3!
    before_s = session.state.super_missiles
    for k in range(280):
        st = session.state
        if st.room_id == ROOM_DACHORA and st.game_state == 8 and not st.door_transition:
            if st.door_def_ptr != 0x8CE2:
                raise RuntimeError(f"{label}: unexpected door 0x{st.door_def_ptr:04X}")
            return st
        if st.room_id != ROOM_MAIN_SHAFT or st.game_state != 8:
            session.step(chord("R+B"), f"{label}_settle")
            continue
        if st.missiles > 0:
            if st.selected_item != 1:
                act = chord("SELECT")
            else:
                act = chord("R+X") if k % 6 == 0 else chord("R")
        elif st.super_missiles == before_s:
            if st.selected_item != 2:
                act = chord("SELECT")
            else:
                act = chord("R+X") if k % 6 == 0 else chord("R")
        else:
            act = chord("R+B+Y") if st.selected_item != 0 else chord("R+B")
        session.step(act, f"{label}_dachora_door")
    raise TimeoutError(f"{label}: never settled in Dachora 0x9CB3")


def play_r45_dachora_to_big_pink(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 45, ROOM_DACHORA, ROOM_BIG_PINK, "sniq_r45_dachora_to_big_pink",
        width=80, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_door_accept(ROOM_BIG_PINK, 0x8DAE),
    )


def play_r46_big_pink_charge_only(session: ControllerSession) -> SuperMetroidState:
    """Row 46: Big Pink -> Green Hill Zone collecting Charge Beam (skipping Pink Missile)."""
    before_missiles = session.state.max_missiles
    return follow_pickup_leg(
        session, 46, ROOM_BIG_PINK, ROOM_GHZ, "sniq_r46_big_pink_charge",
        pickup_addr=ADDR_COLLECTED_BEAMS, pickup_rise=0x1000,
        approach_width=96, approach_per_cell=10, exit_width=96, exit_per_cell=10,
        chords=_CHORDS,
        accept=_door_accept(
            ROOM_GHZ, 0x8DEA,
            check=lambda st: bool(st.collected_beams & 0x1000) and st.max_missiles == before_missiles,
        ),
    )


def play_r47_ghz_to_noob_bridge(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 47, ROOM_GHZ, ROOM_NOOB_BRIDGE, "sniq_r47_ghz_to_noob_bridge",
        width=88, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_door_accept(ROOM_NOOB_BRIDGE, 0x8E92),
    )


def play_r48_noob_bridge_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    return follow_sniq_leg(
        session, 48, ROOM_NOOB_BRIDGE, ROOM_RED_TOWER, "sniq_r48_noob_bridge_to_red_tower",
        width=88, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_door_accept(ROOM_RED_TOWER, 0x8F0A),
    )


__all__ = [
    "play_r38_main_shaft_to_beetom",
    "play_r39_beetom_to_etecoon",
    "play_r40_etecoon_etank_to_super",
    "play_r41_etecoon_super_pickup",
    "play_r42_etecoon_to_main_shaft",
    "play_r43_main_shaft_pb_self_door",
    "play_r44_main_shaft_to_dachora",
    "play_r45_dachora_to_big_pink",
    "play_r46_big_pink_charge_only",
    "play_r47_ghz_to_noob_bridge",
    "play_r48_noob_bridge_to_red_tower",
]
