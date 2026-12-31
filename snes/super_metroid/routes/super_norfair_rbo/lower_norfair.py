"""Super Norfair v1.1 HELL Mode RBO Act 4 skills (Lower Norfair 20 E/s + Ridley Boss #1 + Exit).

Covers the complete Act 4 span from settled Lava Dive Room (``0xAF14``) through
Lower Norfair, Boss #1 Ridley (``0xB32E``), Ridley E-Tank (``0xB698``), LN
Fireflea E-Tank (``0xB6EE``), Three Musketeers exit (``0xB656 -> 0xAD5E``), and
Upper Norfair return to settled Glass Tunnel (``0xCEFB``) for Act 5 Maridia.

Super Norfair v1.1 HELL Mode (``$09EC == 7``) mechanics honored by every skill:
- ZERO RAM writes, ZERO state loads in committed actions, ZERO opposing D-pad.
- Continuous heat drain: ``0xAF14`` Lava Dive is Upper Norfair (``10 E/s`` heat,
  ``30 E/s`` lava = ``40 E/s`` submerged); Lower Norfair (``0xAF3F`` + ``0xB1BB..0xB741``)
  drains ``20.0 E/s`` heat and ``120.0 E/s`` lava/acid (``140 E/s`` submerged!).
- Shinesparks cost ``0`` energy at any ``E >= 1``; Moonwalk (``$09E4=1``) and
  Icon Cancel (``$09E6=1``) are ON; item boxes dismiss via ``wait_sn_message``.
- Crystal Flash checks ``E <= 50`` and ``R == 0`` at PB blast end (``~160–219f``
  after PB lay), requiring ``M >= 10, S >= 10, PB >= 11`` and exact held buttons
  ``L + R + DOWN + X``; in ``20 E/s`` LN, laying PB at ``E in [66, 98]`` triggers
  a ``~415–470f`` full heal of both ``max_health`` and ``max_reserve_health``.
"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import Any, Sequence

from retro_harness.actions import snes_action
from super_metroid.dev.common import env_rom_path, make_search_env, state_backend
from super_metroid.ram import (
    ADDR_SPEED_COUNTER,
    SuperMetroidState,
    read_wram_u16,
)
from super_metroid.routes.controller_common import (
    BEAM_MENU_ROWS,
    beam_door_exit,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    hold,
    hold_until,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    stand_fully,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.norfair import lower_norfair_approach as lna
from super_metroid.routes.rooms.norfair import lower_norfair_gauntlet as lng
from super_metroid.routes.rooms.norfair import ridley_return as rr
from super_metroid.routes.rooms.room_ids import (
    ROOM_BUBBLE,
    ROOM_BUSINESS,
    ROOM_EAST_TUNNEL,
    ROOM_FROG_SAVE,
    ROOM_FROG_SPEEDWAY,
    ROOM_GLASS,
    ROOM_SINGLE_CHAMBER,
    ROOM_UPPER_NORFAIR_FARM,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
from super_metroid.routes.skills.race import RecordingRolloutSession, RolloutSession, race, race_map
from super_metroid.routes.skills.shinespark import SPARK_POSES, short_charge_plan
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

# Room IDs re-exported for Act 4 clarity
ROOM_LAVA_DIVE = lna.ROOM_LAVA_DIVE              # 0xAF14
ROOM_LN_ELEV = lna.ROOM_LN_ELEV                  # 0xAF3F
ROOM_MAIN_HALL = lna.ROOM_MAIN_HALL              # 0xB236
ROOM_FAST_PILLARS = lng.ROOM_FAST_PILLARS        # 0xB3A5
ROOM_PILLAR_ROOM = lng.ROOM_PILLAR_ROOM          # 0xB457
ROOM_WORST_ROOM = lng.ROOM_WORST_ROOM            # 0xB4AD
ROOM_AMPHITHEATRE = lng.ROOM_AMPHITHEATRE        # 0xB4E5
ROOM_RED_KIHUNTER = lng.ROOM_RED_KIHUNTER        # 0xB585
ROOM_WASTELAND = lng.ROOM_WASTELAND              # 0xB5D5
ROOM_METAL_PIRATES = lng.ROOM_METAL_PIRATES      # 0xB62B
ROOM_PLOWERHOUSE = lng.ROOM_PLOWERHOUSE          # 0xB482
ROOM_LN_FARMING = lng.ROOM_LN_FARMING            # 0xB37A
ROOM_RIDLEY = lng.ROOM_RIDLEY                    # 0xB32E
ROOM_RIDLEY_TANK = rr.ROOM_RIDLEY_TANK           # 0xB698
ROOM_FIREFLEA = rr.ROOM_FIREFLEA                # 0xB6EE
ROOM_SPRING_BALL_MAZE = rr.ROOM_SPRING_BALL_MAZE # 0xB510
ROOM_THREE_MUSKETEERS = rr.ROOM_THREE_MUSKETEERS # 0xB656

_WATCH_IFRAMES = ((0x18A8, 4), (0x18AA, 3))
_BASE_MOTION = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "R+X", "L+X")
_CF_POSES = frozenset({0xD4, 0xD5, 0xD6, 0xD7, 0xD8})
_ADDR_SAMUS_POSE_HANDLER = 0x0A58
_POSE_HANDLER_NORMAL = 0xA337
_POSE_HANDLER_CF = 0xD6CE


# ---------------------------------------------------------------------------
# Shared Super Norfair v1.1 HELL Mode helpers
# ---------------------------------------------------------------------------


def _sn_spec(session: ControllerSession, spec: BeamSpec) -> BeamSpec:
    """Attach Super Norfair ROM path, pool-respecting ``jobs=0``, and HELL ``no_damage=False``."""
    return replace(
        spec,
        no_damage=False,
        jobs=0,
        rom_path=env_rom_path(session.env),
    )


def _sn_beam(session: ControllerSession, spec: BeamSpec, *, label: str) -> Any:
    return play_beam(session, _sn_spec(session, spec), label=label)


def _sn_door_leg(
    session: ControllerSession,
    specs: Sequence[BeamSpec],
    target_room: int,
    *,
    label: str,
    keep: int = 6,
    settle_frames: int = 320,
    ready: Any = None,
    exit_bonus: Any = None,
) -> SuperMetroidState:
    return play_door_leg(
        session,
        tuple(_sn_spec(session, s) for s in specs),
        target_room,
        label=label,
        keep=keep,
        settle_frames=settle_frames,
        ready=ready,
        exit_bonus=exit_bonus,
    )


def _has_cf_ammo(st: SuperMetroidState) -> bool:
    return st.missiles >= 10 and st.super_missiles >= 10 and st.power_bombs >= 11


def play_manual_reserve_refill(
    session: ControllerSession,
    *,
    beams_mask: int | None = None,
    exact_beams: bool = False,
    restore_auto: bool = True,
    label: str = "sn_reserve_refill",
) -> SuperMetroidState:
    """Cleanly empty Reserve Tank into Main Energy via Pause Equipment (0 heat drain during transfer!).

    Optionally sets equipped beams (``beams_mask``) in the exact same Pause visit so
    Ridley Phase-1 -> Phase-2 beam re-equip and full 200 HP Reserve transfer share one fade.
    """
    env = session.env
    st0 = session.state
    need_refill = st0.reserve_health > 0 and st0.health < st0.max_health
    collected = read_wram_u16(env, 0x09A8)
    equipped = read_wram_u16(env, 0x09A6)
    target_beams = (collected & beams_mask) if beams_mask is not None else None
    need_beams = False
    if target_beams is not None:
        need_beams = (equipped != target_beams) if exact_beams else ((equipped & target_beams) != target_beams)
    if not need_refill and not need_beams:
        return st0

    def step(*btns: str) -> None:
        hold(session, 1, *btns, reason=label)

    # Open Pause -> Equipment screen ($0727 == 1). Retry START while still in gs==8 (e.g. SBA/hitstop frames ignore START!).
    step("START")
    for i in range(120):
        gs_now = read_wram_u16(env, 0x0998)
        if gs_now == 15:
            break
        if gs_now == 8 and i % 6 == 5:
            step("START")
        else:
            step("R")
    if read_wram_u16(env, 0x0998) != 15:
        raise RuntimeError(
            f"{label}: failed to open pause menu (gs={read_wram_u16(env, 0x0998)}, E={session.state.health})"
        )
    for _ in range(80):
        if read_wram_u16(env, 0x0727) == 1:
            break
        step("R")

    # 1. Refill Reserve Tank (column 0: row 0 = AUTO/MANUAL toggle, row 1 = RESERVE TANK transfer).
    if need_refill:
        for _ in range(24):
            if (read_wram_u16(env, 0x0755) & 0xFF) == 0:
                break
            step("LEFT")
            step()
        for _ in range(20):
            if (read_wram_u16(env, 0x0756) & 0xFF) == 0:
                break
            step("UP")
            step()
        for _ in range(20):
            if read_wram_u16(env, 0x09C0) == 2:
                break
            step("A")
            step()
        for _ in range(20):
            if (read_wram_u16(env, 0x0756) & 0xFF) == 1:
                break
            step("DOWN")
            step()
        step("A")
        for _ in range(420):
            step()
            if read_wram_u16(env, 0x09D6) == 0 or read_wram_u16(env, 0x09C2) >= read_wram_u16(env, 0x09C4):
                break
        if restore_auto:
            for _ in range(20):
                if (read_wram_u16(env, 0x0756) & 0xFF) == 0:
                    break
                step("UP")
                step()
            for _ in range(20):
                if read_wram_u16(env, 0x09C0) == 1:
                    break
                step("A")
                step()

    # 2. Optionally configure beams (column 1) in the very same Pause menu!
    if need_beams and target_beams is not None:
        for _ in range(24):
            col = read_wram_u16(env, 0x0755) & 0xFF
            if col == 1:
                break
            step("RIGHT" if col < 1 else "LEFT")
            step()
        prev_btn: str | None = None
        for row_idx, bit in BEAM_MENU_ROWS:
            want_on = bool(target_beams & bit)
            is_on = bool(read_wram_u16(env, 0x09A6) & bit)
            skip = (not want_on or is_on) if not exact_beams else (not (collected & bit) or is_on == want_on)
            if skip:
                continue
            for _ in range(40):
                row = read_wram_u16(env, 0x0756) & 0xFF
                if row == row_idx:
                    break
                btn = "DOWN" if row < row_idx else "UP"
                if prev_btn == btn:
                    step()
                step(btn)
                prev_btn = btn
            for _ in range(20):
                if bool(read_wram_u16(env, 0x09A6) & bit) == want_on:
                    break
                if prev_btn == "A":
                    step()
                step("A")
                prev_btn = "A"

    # Unpause cleanly back to ordinary gameplay (gs == 8).
    for _ in range(30):
        if read_wram_u16(env, 0x0998) != 15:
            break
        step("START")
    for _ in range(120):
        if read_wram_u16(env, 0x0998) == 8:
            break
        step()
    st1 = session.state
    print(
        f"[{label}] pause refill complete: E:{st0.health}->{st1.health}/{st1.max_health} "
        f"R:{st0.reserve_health}->{st1.reserve_health} beams=0x{st1.equipped_beams:04X}",
        flush=True,
    )
    return st1


def play_crystal_flash(
    session: ControllerSession,
    *,
    heat_rate: float = 20.0,
    wait_drain: bool = True,
    max_wait_frames: int = 720,
    label: str = "sn_cf",
) -> SuperMetroidState:
    """Perform a Clean Crystal Flash under HELL heat (refills full ``max_E`` + ``max_R``).

    Requirements:
    - Samus grounded on a safe dry tile (no enemy interrupts).
    - ``M >= 10, S >= 10, PB >= 11`` and ``reserve_health == 0`` (or if ``wait_drain``
      is True and ``reserve_health > 0`` in Auto mode, lets heat burn reserve first
      only when total ``E + R`` is small enough to reach the window within ``max_wait_frames``).
    - Exact PB-lay window: PB explosion takes ``~175–220f`` draining ``~52 HP`` at
      ``20 E/s`` (``~27 HP`` at ``10 E/s``), and CF checks ``E <= 50, R == 0`` at PB
      blast end while holding exact ``L + R + DOWN + X`` (``$008B == 0x0470``).
    """
    env = session.env
    st = session.state
    if not _has_cf_ammo(st):
        raise RuntimeError(
            f"{label}: insufficient CF ammo (M={st.missiles}, S={st.super_missiles}, PB={st.power_bombs}; need 10/10/11)"
        )

    # Target PB-lay HP window: leave ~4..46 HP at blast end (safely in [1, 50]).
    # 20 E/s LN drains ~52 HP across ~215f PB fuse+blast -> lay at E in [56, 98].
    # 10 E/s UN drains ~26 HP -> lay at E in [30, 72].
    pb_drain = int(round(heat_rate * 2.6))
    lay_lo = max(12, pb_drain + 3)
    lay_hi = min(88, pb_drain + 36)

    # Wait until grounded first.
    for _ in range(90):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_ground")

    # Morph and select Power Bomb FIRST so we lose 0 extra HP once E enters [lay_lo, lay_hi]!
    for f in range(30):
        st = session.state
        if is_morph(st.pose) and st.selected_item == 3 and st.vertical_direction == 0:
            break
        btns: list[str] = []
        if not is_morph(st.pose) and f % 2 == 0:
            btns.append("DOWN")
        if st.selected_item != 3 and f % 2 == 1:
            btns.append("SELECT")
        hold(session, 1, *btns, reason=f"{label}_prep")
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")
    if session.state.selected_item != 3:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")

    # Wait for freshly-morphed Samus to finish dropping onto the floor (~6f from standing y to morph y)
    # so a Power Bomb is never laid in mid-air when E is already <= lay_hi.
    for _ in range(12):
        y_prev = session.state.samus_y
        hold(session, 1, reason=f"{label}_morph_settle")
        if session.state.samus_y == y_prev and session.state.vertical_direction == 0 and session.state.velocity_x == 0:
            break

    # If E (or Auto-Reserve) is above lay_hi, optionally wait for heat to tick down into [lay_lo, lay_hi].
    waited = 0
    while waited < max_wait_frames:
        st = session.state
        if st.health <= 0:
            raise RuntimeError(f"{label}: Samus died waiting for CF window")
        if st.reserve_health == 0 and st.health <= lay_hi:
            break
        if not wait_drain:
            raise RuntimeError(
                f"{label}: E={st.health}, R={st.reserve_health} outside CF lay window [{lay_lo},{lay_hi}] (wait_drain=False)"
            )
        hold(session, 1, reason=f"{label}_drain")
        waited += 1
    else:
        raise TimeoutError(
            f"{label}: did not drain into CF window [{lay_lo},{lay_hi}] within {max_wait_frames}f "
            f"(E={session.state.health}, R={session.state.reserve_health})"
        )

    # Ensure completely stationary grounded morph ball before laying PB (prevents rolling 1px off PB!).
    for _ in range(45):
        st_s = session.state
        if st_s.velocity_x == 0 and st_s.velocity_x_sub == 0 and st_s.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_brake")

    st = session.state
    if st.reserve_health > 0:
        raise RuntimeError(f"{label}: reserve_health={st.reserve_health} must be 0 for Crystal Flash")
    if st.health < lay_lo:
        raise RuntimeError(
            f"{label}: E={st.health} too low to survive PB fuse ({pb_drain} HP at {heat_rate} E/s)"
        )

    pb0 = session.state.power_bombs
    e_lay = session.state.health
    hold(session, 1, "X", reason=f"{label}_lay_pb")
    if session.state.power_bombs >= pb0:
        hold(session, 2, "X", reason=f"{label}_lay_pb2")
    if session.state.power_bombs >= pb0:
        raise RuntimeError(f"{label}: Power Bomb failed to deploy (PB={session.state.power_bombs})")

    # Release X briefly so PB lay doesn't stick, then hold EXACT L + R + DOWN + X ($008B == 0x0470) until CF begins!
    hold(session, 15, reason=f"{label}_fuse_wait")
    triggered = False
    for f in range(280):
        st = session.state
        if st.health <= 0:
            raise RuntimeError(
                f"{label}: Samus died before CF triggered (E_lay={e_lay}, f={f}, xy=({st.samus_x},{st.samus_y}), "
                f"pose=0x{st.pose:02X}, inv={st.invincibility_timer})"
            )
        if st.pose in _CF_POSES or read_wram_u16(env, _ADDR_SAMUS_POSE_HANDLER) == _POSE_HANDLER_CF:
            triggered = True
            print(f"[{label}] CF triggered at +{f + 15}f (E_lay={e_lay} -> E_trig={st.health})", flush=True)
            break
        hold(session, 1, "L", "R", "DOWN", "X", reason=f"{label}_hold")
    if not triggered:
        st_f = session.state
        raise TimeoutError(
            f"{label}: Crystal Flash did not trigger (E_lay={e_lay}, E_now={st_f.health}, "
            f"R={st_f.reserve_health}, M={st_f.missiles}, S={st_f.super_missiles}, PB={st_f.power_bombs}, "
            f"xy=({st_f.samus_x},{st_f.samus_y}), pb=({read_wram_u16(env, 0x0CE2)},{read_wram_u16(env, 0x0CE4)}), "
            f"pose=0x{st_f.pose:02X}, inv={st_f.invincibility_timer}, 0A42=0x{read_wram_u16(env, 0x0A42):04X})"
        )

    # Wait until CF animation completes and Samus regains normal grounded standing control.
    for f in range(360):
        st = session.state
        if (
            f >= 20
            and st.pose not in _CF_POSES
            and read_wram_u16(env, _ADDR_SAMUS_POSE_HANDLER) == _POSE_HANDLER_NORMAL
        ):
            break
        hold(session, 1, reason=f"{label}_heal")
    else:
        raise TimeoutError(f"{label}: CF did not finish cleanly: {session.state}")

    # Touch down cleanly (CF exits ~5px airborne in pose 41/42) so shinespark/movement starts grounded.
    for f in range(44):
        if f >= 8 and session.state.vertical_direction == 0 and session.state.pose in (1, 2, 3, 4):
            break
        hold(session, 1, "UP", reason=f"{label}_land")

    ensure_beam_ready(session, label=f"{label}_beam")
    st = session.state
    print(
        f"[{label}] CF complete: E={st.health}/{st.max_health} R={st.reserve_health}/{st.max_reserve_health} "
        f"M={st.missiles} S={st.super_missiles} PB={st.power_bombs}",
        flush=True,
    )
    return st


def maybe_crystal_flash(
    session: ControllerSession,
    *,
    min_total_hp: int,
    heat_rate: float = 20.0,
    max_wait_e: int = 195,
    label: str = "sn_maybe_cf",
) -> bool:
    """Trigger a Crystal Flash if ``E + R < min_total_hp``, ``R == 0``, ammo available, and E in reachable range."""
    st = session.state
    if st.health + st.reserve_health >= min_total_hp:
        return False
    if st.reserve_health > 0 or not _has_cf_ammo(st):
        return False
    pb_drain = int(round(heat_rate * 2.6))
    if st.health < pb_drain + 3 or st.health > max_wait_e:
        return False
    play_crystal_flash(session, heat_rate=heat_rate, wait_drain=True, label=label)
    return True


# ---------------------------------------------------------------------------
# Batch 1: Lava Dive (0xAF14) -> Worst Room (0xB4AD) -> Amphitheatre (0xB4E5)
# ---------------------------------------------------------------------------


def play_sn_lava_dive_to_ln_elev(session: ControllerSession) -> SuperMetroidState:
    """Act 4.1a: Suitless Lava Dive Room (0xAF14 -> 0xAF3F) without Gravity or Space Jump.

    Uses Bounceball descent to Node 4 (on top of Bottom-Left Namihe at x~308, y~547),
    HiJump Criss-Cross Walljump dodging Upper-Right Namihe's fireball at y=268 to pop
    out through the r11-12 opening (cols 24..29), land on the upper shelf (y=171),
    and dash-exit west into Lower Norfair Elevator (0xAF3F).
    """
    label = "sn_rbo_lava_dive"
    require_room(session, ROOM_LAVA_DIVE, label)
    ensure_beam_ready(session, label=label)
    if session.state.pose == 12:
        # Running-left entry (e.g. live R195) settles cleanly onto the fast node4 timing in 4f.
        hold(session, 4, reason=f"{label}_settle_stand")

    # 1. Morph Bounceball / drop to Node 4 (standing on top of Bottom-Left Namihe, x~308, y~547).
    st0 = session.state
    node4_spec = BeamSpec(
        room=ROOM_LAVA_DIVE,
        guide=(
            (st0.samus_x, st0.samus_y),
            (900, 145), (875, 290), (800, 410), (650, 500),
            (500, 580), (380, 625), (318, 560),
        ),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "D", "L+D", "U"),
        goal="region",
        goal_x=(295, 345),
        goal_y=(535, 576),
        goal_grounded=True,
        chunk=4,
        width=160,
        per_cell=18,
        tube=140.0,
        speed_weight=16.0,
        energy_weight=2.0,
        max_damage=420,
        max_frames=540,
        watch=_WATCH_IFRAMES,
    )
    try:
        _sn_beam(session, node4_spec, label=f"{label}_node4")
    except TimeoutError:
        _sn_beam(
            session,
            replace(node4_spec, width=220, max_damage=480, max_frames=620),
            label=f"{label}_node4_fb",
        )

    # 2. HiJump Criss-Cross Walljumps up left wall -> right rock wall (col 31) dodging y=268 fireball
    #    -> pop out through c24..29 opening AND LAND GROUNDED ON THE r12 UPPER SHELF (c18..23, x=288..378, y=171)!
    #    6-segment guide prevents points below r12 (seg 1..2) from projecting onto seg 6 (lookahead_segs=2).
    st1 = session.state
    proj_watch = ((0x1A4B, 16), (0x1A4D, 16), (0x1A4F, 16), (0x18A8, 4))
    pop_spec = BeamSpec(
        room=ROOM_LAVA_DIVE,
        guide=(
            (st1.samus_x, st1.samus_y),
            (314, 435), (320, 340), (420, 305), (484, 290), (475, 225), (435, 142), (350, 168),
        ),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
        goal="region",
        goal_x=(288, 378),
        goal_y=(140, 176),
        goal_grounded=True,
        chunk=2,
        width=280,
        per_cell=32,
        tube=95.0,
        lookahead_segs=2,
        speed_weight=14.0,
        energy_weight=3.0,
        max_damage=280,
        max_frames=360,
        max_drop=110,
        miss_cost=6.0,
        footing_quota=0.35,
        watch=proj_watch,
    )
    try:
        _sn_beam(session, pop_spec, label=f"{label}_pop")
    except TimeoutError:
        _sn_beam(
            session,
            replace(pop_spec, width=320, tube=115.0, max_damage=360, max_frames=400),
            label=f"{label}_pop_fb",
        )

    # 2b. Safe dry r12 shelf in Upper Norfair (10 E/s): if E < 340 and Reserve >= 100,
    #     Manual Pause Refill recovers ~190/200 HP here (+57 HP vs Auto-Reserve, +10 HP vs 20 E/s LN!).
    if session.state.health < 340 and session.state.reserve_health >= 100:
        play_manual_reserve_refill(session, label=f"{label}_refill")

    # Turn LEFT cleanly (without X!) so Moonwalk ON ($09E4=1) doesn't slow the hallway sprint!
    if not session.state.facing_left:
        hold(session, 2, "LEFT", reason=f"{label}_face_l")

    # 3. Sprint west along dry r12->r11 corridor and exit west door into 0xAF3F!
    st2 = session.state
    cap = 0x10002 + 2 * (6 * 64 + 1)
    hall_spec = BeamSpec(
        room=ROOM_LAVA_DIVE,
        guide=((st2.samus_x, st2.samus_y), (330, 171), (280, 150), (190, 155), (90, 155), (45, 130), (16, 128)),
        chords=with_pumps(("-", "L", "L+B", "A", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal="door",
        goal_x=(0, 36),
        goal_y=(90, 165),
        chunk=2,
        width=200,
        per_cell=24,
        tube=100.0,
        speed_weight=16.0,
        energy_weight=2.0,
        max_damage=45,
        max_frames=140,
        extra_frames=12,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 8, 180.0), (cap, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (hall_spec,), ROOM_LN_ELEV, label=f"{label}_hall", keep=8)
    except (RuntimeError, TimeoutError):
        return beam_door_exit(
            session,
            ROOM_LN_ELEV,
            "LEFT",
            label=f"{label}_exit_fb",
            shoot_y=(96, 164),
            hop=True,
            allowed_rooms=(ROOM_LAVA_DIVE, ROOM_LN_ELEV),
        )


def play_sn_ln_elev_to_main_hall(session: ControllerSession) -> SuperMetroidState:
    """Act 4.1b: Lower Norfair Elevator (0xAF3F -> 0xB236) optional manual refill + fast arm-pump board."""
    require_room(session, ROOM_LN_ELEV, "sn_rbo_ln_elev")
    if session.state.health < 215 and session.state.reserve_health >= 100:
        play_manual_reserve_refill(session, label="sn_rbo_ln_elev_refill")
    return lna.play_ln_elevator_down(session)


def play_sn_main_hall_to_fast_pillars(session: ControllerSession) -> SuperMetroidState:
    """Act 4.1c: Main Hall (0xB236 -> 0xB3A5) unlock + optional CF #1 + 0-energy stutter shinespark over both hills."""
    label = "sn_rbo_main_hall_east"
    require_room(session, ROOM_MAIN_HALL, label)
    x0 = session.state.samus_x
    for _ in range(620):
        st = hold(session, 1, "RIGHT", reason=f"{label}_unlock")
        if st.samus_x > x0 and st.pose != 155:
            break
    ensure_beam_ready(session, label=label)
    # Safe elevator pad right after LN descent: only CF #1 here if E + R < 130 (too low to spark Main Hall safely!).
    # With 6 E-Tanks (E ~ 163 here), skip CF in Main Hall, 0-E spark into Fast Pillars, and do CF #1 at Fast Pillars!
    # Real row195 (E=639/799) lands here ~100 HP below the synthetic 740 E fixture and reached the east CF at E=48
    # (needs 55), so flash on the pad whenever the ~120 HP spark crossing cannot arrive inside the CF window.
    print(f"[{label}] pad E={session.state.health} R={session.state.reserve_health}", flush=True)
    maybe_crystal_flash(session, min_total_hp=190, heat_rate=20.0, label=f"{label}_cf1")

    # Shinesparks cost 0 energy in Super Norfair v1.1 -> ALWAYS stutter-spark across Main Hall!
    env = session.env
    plan = short_charge_plan(stutter=True, store_on_last=True, direction="RIGHT")
    snap = env.em.get_state()
    best_pre: int | None = None

    def _fly_sp(s: ControllerSession, rf: int, hf: int) -> None:
        hold(s, rf, "RIGHT", "B", reason=f"{label}_sp_run")
        hold(s, hf, "RIGHT", "B", "A", reason=f"{label}_sp_hop")
        hold(s, 1, "L", reason=f"{label}_sp_unspin")
        hold(s, 1, "A", reason=f"{label}_sp_arm")
        for sf in range(150):
            if sf > 20 and s.state.pose not in SPARK_POSES and s.state.pose not in (0xC7, 0xC8):
                break
            hold(s, 1, "RIGHT", "A", reason=f"{label}_sp_fly")

    try:
        for pre in range(9):
            env.em.set_state(snap)
            env.data.update_ram()
            p = RolloutSession(env)
            if pre:
                hold(p, pre, reason="pre")
            for btns in plan:
                hold(p, 1, *btns, reason="sc")
                if p.state.shinesparking or p.state.samus_x >= 1349:
                    break
            if p.state.shinesparking:
                best_pre = pre
                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    if best_pre is not None:
        if best_pre:
            hold(session, best_pre, reason=f"{label}_sc_pre")
        for btns in plan:
            hold(session, 1, *btns, reason=f"{label}_sc")
            if session.state.shinesparking:
                break
        snap_sp = env.em.get_state()
        best_sp: tuple[int, tuple[int, int]] | None = None
        try:
            for run_f in (4, 5, 6, 7):
                for hop_f in (6, 7, 8):
                    env.em.set_state(snap_sp)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    _fly_sp(p, run_f, hop_f)
                    if p.state.samus_x >= 1965 and p.state.health > 0:
                        for k in range(65):
                            st2 = p.state
                            if st2.room_id == ROOM_FAST_PILLARS or st2.game_state != 8 or st2.door_transition:
                                if best_sp is None or p.frame < best_sp[0]:
                                    best_sp = (p.frame, (run_f, hop_f))
                                break
                            hold(p, 1, "RIGHT", "B", *(("X",) if k % 2 == 0 else ()), reason="dr")
        finally:
            env.em.set_state(snap_sp)
            env.data.update_ram()
        if best_sp is not None:
            _fly_sp(session, *best_sp[1])
            # Safe dry east landing in Main Hall (0 enemies here!): if E+R < 145 (5/6-ETank route!), CF #1 right here.
            # On 7-ETank route (E~171 here), skip Main Hall CF and do 0-wait CF #1 on Fast Pillars bottom floor -> keeps R=200!
            maybe_crystal_flash(session, min_total_hp=145, heat_rate=20.0, label=f"{label}_cf1_east")
            for k in range(80):
                st2 = check_alive_and_room(session, (ROOM_MAIN_HALL, ROOM_FAST_PILLARS), label=label)
                if st2.room_id == ROOM_FAST_PILLARS or st2.game_state != 8 or st2.door_transition:
                    return wait_ordinary_room(session, ROOM_FAST_PILLARS, settle_frames=260, label=label)
                hold(session, 1, "RIGHT", "B", *(("X",) if k % 2 == 0 else ()), reason=f"{label}_sp_door")
            return beam_door_exit(
                session,
                ROOM_FAST_PILLARS,
                "RIGHT",
                label=label,
                shoot_y=(590, 675),
                keep_y=650,
                allowed_rooms=(ROOM_MAIN_HALL, ROOM_FAST_PILLARS),
            )

    # Beam fallback (HELL heat-safe!)
    st = session.state
    door_tile = 0x10002 + 2 * (38 * 128 + 126)
    chords = with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X"))
    spec = BeamSpec(
        room=ROOM_MAIN_HALL,
        guide=(
            (st.samus_x, st.samus_y), (1410, 600), (1485, 570), (1570, 585), (1655, 635),
            (1720, 635), (1800, 575), (1880, 585), (1955, 645), (2025, 651),
        ),
        chords=chords,
        goal="door",
        goal_x=(1990, 2048),
        goal_y=(590, 675),
        watch=((door_tile, 0x1000), (0x0CCE, 1), (0x0B42, 1), (0x0B46, 1), (ADDR_SPEED_COUNTER, 256)),
        reward=((door_tile, 0x1000, 0, 90.0), (0x0B42, 1, 2, 16.0)),
        chunk=3,
        width=200,
        per_cell=22,
        tube=135.0,
        speed_weight=14.0,
        energy_weight=2.0,
        max_damage=180,
        max_frames=360,
        smooth=True,
    )
    return _sn_door_leg(session, (spec,), ROOM_FAST_PILLARS, label=f"{label}_beam", keep=4)


def play_sn_fast_pillars_to_pillar_room(session: ControllerSession) -> SuperMetroidState:
    """Act 4.1d: Fast Pillars Setup Room (0xB3A5 -> 0xB457) PB shaft + 0-E spark carry into Pillar Room."""
    label = "sn_rbo_fast_pillars"
    require_room(session, ROOM_FAST_PILLARS, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    def _prep_and_sink(sess: ControllerSession, dash_x: int, fuse_x: int, y_cut: int, unm_after: int) -> bool:
        for f in range(90):
            st = check_alive_and_room(sess, (ROOM_FAST_PILLARS,), label=label)
            if is_morph(st.pose) and st.selected_item == 3 and 118 <= st.samus_x <= 125:
                break
            btns = ["RIGHT"]
            if not is_morph(st.pose):
                if st.samus_x < dash_x:
                    btns.append("B")
                    if f == 0 or (f % 2 == 1 and st.vertical_direction == 0):
                        btns.append("L")
                elif f % 2 == 0 and st.samus_x >= min(68, dash_x + 12):
                    btns.append("DOWN")
            if st.selected_item != 3 and f % 2 == 1:
                btns.append("SELECT")
            hold(sess, 1, *btns, reason=f"{label}_prep")
        if is_morph(sess.state.pose) and sess.state.selected_item == 3:
            hold(sess, 1, "X", reason=f"{label}_pb")
            hold(sess, 1, "Y", reason=f"{label}_beam")
        else:
            place_power_bomb(sess, label=label)
        for f in range(360):
            st = check_alive_and_room(sess, (ROOM_FAST_PILLARS,), label=label)
            y = st.samus_y
            if y >= 648 and st.vertical_direction == 0 and not is_morph(st.pose):
                return True
            if y >= y_cut:
                hold(sess, 1, "LEFT", "B", *(("UP",) if is_morph(st.pose) else ()), reason=f"{label}_fall_unm")
                continue
            if fuse_x and f < 62 and y < 414:
                target_x = fuse_x
            else:
                target_x = 122 if y < 414 else (120 if y < 488 else 135)
            keys: list[str] = []
            if st.samus_x < target_x - 2:
                keys.append("RIGHT")
            elif st.samus_x > target_x + 2:
                keys.append("LEFT")
            if unm_after > 0 and f >= unm_after and is_morph(st.pose):
                keys.append("UP")
            hold(sess, 1, *keys, reason=f"{label}_sink")
        return False

    snap_s = env.em.get_state()
    pb_s = session.state.power_bombs
    best_plan = (68, 0, 575, 0)
    best_skey = (-1, -99999, -99999)
    try:
        for dash_x, fuse_x in ((68, 0), (68, 96), (52, 0), (36, 0), (0, 0)):
            for y_cut, unm_after in ((545, 76), (575, 76), (575, 80), (575, 0)):
                env.em.set_state(snap_s)
                env.data.update_ram()
                p = RolloutSession(env)
                try:
                    ok = _prep_and_sink(p, dash_x, fuse_x, y_cut, unm_after)
                except (RuntimeError, TimeoutError):
                    ok = False
                if ok and p.state.health > 0:
                    # Score: prefer PB gain (Viola drops) + high remaining HP + fast frames.
                    skey = (int(p.state.power_bombs >= pb_s), p.state.health - p.frame // 2, -p.frame)
                    if skey > best_skey:
                        best_skey, best_plan = skey, (dash_x, fuse_x, y_cut, unm_after)
    finally:
        env.em.set_state(snap_s)
        env.data.update_ram()

    if not _prep_and_sink(session, *best_plan):
        raise TimeoutError(f"{label}: did not reach the bottom corridor")
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # Safe empty bottom corridor in Fast Pillars: on 7-ETank route (E~95, R=0 here!), fire 0-wait CF #1 right here
    # BEFORE short-charge sparking into Pillar Room -> exits Fast Pillars at E~765/799, R=200/200!
    maybe_crystal_flash(session, min_total_hp=160, heat_rate=20.0, label=f"{label}_cf1_bot")

    # Shinesparks cost 0 energy -> ALWAYS short-charge spark into Pillar Room (saves 2 PBs + ~400f!).
    if session.state.equipped_items & 0x2000:
        snap = env.em.get_state()
        best: tuple[int, int, int, int] | None = None
        best_key = (-999999, -999999)
        sc_plan = short_charge_plan(stutter=True, direction="RIGHT")
        try:
            for run_l in (0, 6, 12, 18, 26, 34):
                for bk in (0, 2, 4, 6, 10):
                    for turn_f in (1, 2, 4):
                        for plant_f in (0, 2, 4, 6):
                            env.em.set_state(snap)
                            env.data.update_ram()
                            p = RolloutSession(env)
                            if run_l:
                                hold(p, run_l, "LEFT", "B", reason="rl")
                            if bk:
                                hold(p, bk, reason="bk")
                            hold(p, turn_f, "RIGHT", reason="tr")
                            if plant_f:
                                hold(p, plant_f, reason="pl")
                            charged = False
                            for idx, names in enumerate(sc_plan):
                                hold(p, 1, *names, *(("X",) if idx in (14, 48) else ()), reason="sc")
                                if p.state.room_id != ROOM_FAST_PILLARS or p.state.door_transition:
                                    break
                                if p.state.speed_boosting:
                                    hold(p, 1, "DOWN", reason="st")
                                    if p.state.shinesparking:
                                        charged = True
                                    break
                            if not charged:
                                continue
                            hold(p, 1, "RIGHT", "X", reason="ox")
                            for _ in range(44):
                                hold(p, 1, "RIGHT", "B", reason="in")
                                if p.state.room_id == ROOM_PILLAR_ROOM or p.state.door_transition:
                                    key = (p.state.health, -p.frame)
                                    if key > best_key:
                                        best_key, best = key, (run_l, bk, turn_f, plant_f)
                                    break
                        if best is not None and -best_key[1] <= 135:
                            break
                    if best is not None and -best_key[1] <= 135:
                        break
                if best is not None and -best_key[1] <= 135:
                    break
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best is not None:
            run_l, bk, turn_f, plant_f = best
            if run_l:
                hold(session, run_l, "LEFT", "B", reason=f"{label}_rl")
            if bk:
                hold(session, bk, reason=f"{label}_bk")
            hold(session, turn_f, "RIGHT", reason=f"{label}_tr")
            if plant_f:
                hold(session, plant_f, reason=f"{label}_pl")
            for idx, names in enumerate(sc_plan):
                hold(session, 1, *names, *(("X",) if idx in (14, 48) else ()), reason=f"{label}_sc")
                if session.state.speed_boosting:
                    break
            hold(session, 1, "DOWN", reason=f"{label}_store_spark")
            hold(session, 1, "RIGHT", "X", reason=f"{label}_open_door")
            for _ in range(55):
                if session.state.room_id == ROOM_PILLAR_ROOM or session.state.door_transition:
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_enter_pillars")
            return wait_ordinary_room(session, ROOM_PILLAR_ROOM, settle_frames=320, label=label)

    return beam_door_exit(
        session,
        ROOM_PILLAR_ROOM,
        "RIGHT",
        label=label,
        shoot_y=(600, 668),
        keep_y=651,
        allowed_rooms=(ROOM_FAST_PILLARS, ROOM_PILLAR_ROOM),
    )


def _run_pillar_spark(
    sess: ControllerSession,
    jump_f: int,
    coast_f: int,
    label: str,
    *,
    check_height: bool = False,
) -> bool:
    hold_until(sess, lambda st: st.samus_x >= 90, "RIGHT", "B", timeout=40, reason=f"{label}_spark_run")
    hold(sess, jump_f, "RIGHT", "B", "A", reason=f"{label}_spark_hop")
    if coast_f:
        hold(sess, coast_f, "RIGHT", "B", reason=f"{label}_spark_coast")
    if check_height and (sess.state.samus_y > 130 or sess.state.samus_y < 55):
        return False
    hold(sess, 1, "L", reason=f"{label}_break_spin")
    hold(sess, 1, "A", reason=f"{label}_spark_arm")
    for f in range(135):
        hold(sess, 1, "RIGHT", "A", reason=f"{label}_spark_fly")
        if f > 20 and sess.state.pose not in SPARK_POSES and sess.state.pose not in (0xC7, 0xC8):
            break
    return True


def play_sn_pillar_room_to_worst_room(session: ControllerSession) -> SuperMetroidState:
    """Act 4.1e: Pillar Room (0xB457 -> 0xB4AD) via 0-energy midair horizontal shinespark (0 PB!)."""
    label = "sn_rbo_pillar_room"
    require_room(session, ROOM_PILLAR_ROOM, label)
    ensure_beam_ready(session, label=label)

    # Shinesparks cost 0 energy -> ALWAYS spark across Pillar Room whenever charged!
    if session.state.shinesparking:
        env = session.env
        snap = env.em.get_state()
        best_plan: tuple[int, int] | None = None
        best_key = (-1, -99999)
        try:
            for jump_f in (8, 10, 12, 6):
                for coast_f in (24, 18, 12, 6, 0):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    try:
                        ok = _run_pillar_spark(p, jump_f, coast_f, label, check_height=True)
                    except (RuntimeError, TimeoutError):
                        ok = False
                    if ok and p.state.samus_x >= 920 and p.state.health > 0:
                        key = (p.state.health, -p.frame)
                        if key > best_key:
                            best_key, best_plan = key, (jump_f, coast_f)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_plan is not None:
            _run_pillar_spark(session, best_plan[0], best_plan[1], label)
            # Safe dry landing platform at x~960: optional CF #1 right before Worst Room if critically low!
            maybe_crystal_flash(session, min_total_hp=240, heat_rate=20.0, label=f"{label}_cf1")
            return beam_door_exit(
                session,
                ROOM_WORST_ROOM,
                "RIGHT",
                label=label,
                shoot_y=(70, 164),
                hop=True,
                allowed_rooms=(ROOM_PILLAR_ROOM, ROOM_WORST_ROOM),
            )

    # Fallback: 2-PB Pillar Room crossing (heat-safe).
    if session.state.power_bombs < 2:
        raise RuntimeError(f"{label}: need sparks or PB >= 2")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb1")
    hold_until(session, lambda s: s.samus_x >= 90, "RIGHT", "B", reason=f"{label}_runup")
    hold_until(session, lambda s: s.samus_x >= 216, "RIGHT", "B", "A", reason=f"{label}_first_wall")
    place_power_bomb(session, label=f"{label}_first_pb")
    hold_until(session, lambda s: s.samus_x <= 145, "LEFT", "B", reason=f"{label}_retreat")
    stand_fully(session, label=f"{label}_stand")
    hold_until(session, lambda s: read_room_tile_type(session.env, 7, 29) == 0, timeout=160, reason=f"{label}_blast1")
    lna._hop_prkd_pillars(session, 458, 134, label=f"{label}_p4")
    hold_until(session, lambda s: s.samus_x >= 488, "RIGHT", "B", reason=f"{label}_runup2")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb2")
    hold_until(session, lambda s: s.samus_x >= 550, "RIGHT", "B", "A", reason=f"{label}_wall2")
    place_power_bomb(session, label=f"{label}_pb2")
    hold(session, 1, "UP", reason=f"{label}_unm")
    hold_until(session, lambda s: not is_morph(s.pose), "UP", timeout=28, reason=f"{label}_unm2")
    ensure_beam_ready(session, label=label)
    lna._hop_prkd_pillars(session, 934, 210, label=f"{label}_hatch")
    maybe_crystal_flash(session, min_total_hp=240, heat_rate=20.0, label=f"{label}_cf1_fb")
    return beam_door_exit(
        session,
        ROOM_WORST_ROOM,
        "RIGHT",
        label=label,
        shoot_y=(70, 164),
        hop=True,
        allowed_rooms=(ROOM_PILLAR_ROOM, ROOM_WORST_ROOM),
    )


def _worst_left_open_hell(env: Any, job: tuple[int, int, int, int]) -> list[Any] | None:
    """Turn back on the first ledge, midair ceiling PB, walljump off broken lip (HELL heat-tolerant)."""
    dt, run_x, turn, lip_x = job
    trial = RecordingRolloutSession(env)
    start = trial.state

    def press(n: int, *keys: str) -> None:
        hold(trial, n, *keys, reason="left_climb")

    def until(predicate: Any, *keys: str) -> None:
        hold_until(trial, predicate, *keys, timeout=60, reason="left_climb")

    try:
        if dt > 0:
            press(dt)
        if trial.state.vertical_direction == 0:
            press(3, "RIGHT")
            press(3)
        press(3, "LEFT")
        until(lambda st: st.samus_y >= 1413)
        press(3, "LEFT")
        press(3, "RIGHT", "A")
        press(3, "LEFT", "A")
        press(3, "RIGHT", "A")
        until(lambda st: st.samus_y <= 1316, "A")
        press(3, "RIGHT")
        until(lambda st: st.samus_x >= run_x, "RIGHT", "B")
        press(5, "LEFT", "A")
        until(lambda st: st.samus_y <= 1115, "A")
        for _ in range(3):
            press(1, "DOWN", *(("SELECT",) if trial.state.selected_item != 3 else ()))
            press(1)
        until(lambda st: is_morph(st.pose))
        if trial.state.selected_item != 3:
            return None
        press(1, "X")
        if trial.state.power_bombs != start.power_bombs - 1:
            return None
        press(1, "Y")
        until(lambda st: st.samus_y >= 1300)
        stand_fully(trial, label="left_unmorph")

        press(8)
        press(4, "LEFT", "A")
        press(4, "LEFT")
        press(4, "LEFT", "B")
        press(4, "LEFT", "B", "A")
        until(lambda st: st.samus_y <= 1174, "A")
        press(2)
        for frames in (8, turn):
            press(frames - 1, "LEFT", "A")
            press(1, "LEFT")
            press(13, "RIGHT")
            press(3, "RIGHT", "A")
        until(lambda st: st.samus_x >= lip_x, "RIGHT", "A")
        press(1, "LEFT")
        press(3, "RIGHT")
        until(lambda st: st.samus_y <= 920, "RIGHT", "A")
    except TimeoutError:
        return None
    # Under 20 E/s heat (~310f = ~103 HP heat), reject Ninja Pirate contact (-50/-100 HP) by bounding loss.
    max_heat_loss = int(trial.frame * 0.45) + 45
    if trial.state.health > 0 and (start.health - trial.state.health) <= max_heat_loss and 86 <= trial.state.samus_x <= 119:
        return trial.actions
    return None


def play_sn_worst_room_to_amphitheatre(session: ControllerSession) -> SuperMetroidState:
    """Act 4.1f: The Worst Room In The Game (0xB4AD -> 0xB4E5) under 20 E/s HELL heat."""
    label = "sn_rbo_worst_room"
    require_room(session, ROOM_WORST_ROOM, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB >= 1 for ceiling r58..59")

    # Optional CF #1 on the safe dry bottom-left entry sill if entering low with R==0.
    maybe_crystal_flash(session, min_total_hp=320, heat_rate=20.0, label=f"{label}_cf1")
    ensure_beam_ready(session, label=label)

    # 1. Try fast left PB + walljump opening across entry-phase delays dt (race_map on Super Norfair ROM).
    jobs = [
        (dt, x, turn, lip)
        for dt in (0, 6, 12, 18, 24, 30)
        for x in (86, 89, 92, 95)
        for turn in (34, 35, 36, 37)
        for lip in (89, 90, 91, 92)
    ]
    openings = race_map(session, _worst_left_open_hell, jobs)
    best = min(((len(a), i) for i, a in enumerate(openings) if a), default=None)
    if best is not None:
        frames, idx = best
        print(f"[{label}] left PB + wallkicks {jobs[idx]} in {frames}f", flush=True)
        for act in openings[idx]:
            session.step(act, f"{label}_left_open")
    else:
        # Fast hitless opener: land on r83 c4..5 (x=62..82, y=1307), run RIGHT+B to x>=94, spinjump LEFT+A
        # to y<=1115 (dodges left Ninja Pirate e2!), midair morph+PB, land in r84 bowl (openE~712, 0 enemy dmg!).
        st0 = session.state
        snap_open = session.env.em.get_state()
        n_act0 = len(session.actions)
        fast_pb_ok = False
        try:
            r83_spec = BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=((st0.samus_x, st0.samus_y), (44, 1410), (70, 1307)),
                chords=with_pumps(_BASE_MOTION),
                goal_x=(62, 82),
                goal_y=(1300, 1312),
                goal_grounded=True,
                chunk=3,
                width=200,
                tube=140.0,
                watch=_WATCH_IFRAMES,
                energy_weight=10.0,
                max_damage=45,
                max_frames=100,
            )
            _sn_beam(session, r83_spec, label=f"{label}_r83")
            e_r83 = int(session.state.health)
            hold(session, 3, "RIGHT", reason=f"{label}_r83_r0")
            hold_until(session, lambda x: x.samus_x >= 94, "RIGHT", "B", timeout=40, reason=f"{label}_r83_run")
            hold(session, 5, "LEFT", "A", reason=f"{label}_r83_la")
            hold_until(session, lambda x: x.samus_y <= 1115, "A", timeout=60, reason=f"{label}_r83_hi")
            for _ in range(3):
                hold(
                    session,
                    1,
                    "DOWN",
                    *(("SELECT",) if session.state.selected_item != 3 else ()),
                    reason=f"{label}_r83_m",
                )
                hold(session, 1, reason=f"{label}_r83_m2")
            hold_until(session, lambda x: is_morph(x.pose), timeout=20, reason=f"{label}_r83_mc")
            pb0 = session.state.power_bombs
            hold(session, 1, "X", reason=f"{label}_r83_pb")
            hold(session, 1, "Y", reason=f"{label}_r83_beam")
            if session.state.power_bombs < pb0 and (e_r83 - int(session.state.health)) < 90:
                hold_until(session, lambda x: x.samus_y >= 1300, timeout=60, reason=f"{label}_r83_fall")
                stand_fully(session, label=f"{label}_r83_unm")
                if (e_r83 - int(session.state.health)) < 120:
                    fast_pb_ok = True
                    print(f"[{label}] r83 hitless PB ok: E={session.state.health} xy=({session.state.samus_x},{session.state.samus_y})", flush=True)
        except Exception:
            fast_pb_ok = False
        if not fast_pb_ok:
            del session.actions[n_act0:]
            session.env.em.set_state(snap_open)
            session.env.data.update_ram()
            fast_select_weapon(session, 3, label=f"{label}_sel_pb")
            st = session.state
            launch = BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=((st.samus_x, st.samus_y), (110, 1345), (165, 1305), (195, 1215), (170, 1125), (130, 1065)),
                chords=with_pumps(_BASE_MOTION),
                goal_x=(95, 165),
                goal_y=(980, 1112),
                chunk=3,
                width=260,
                tube=150.0,
                watch=_WATCH_IFRAMES,
                energy_weight=10.0,
                max_damage=75,
                max_frames=220,
                max_drop=150,
                miss_cost=16.0,
                footing_quota=0.28,
            )
            try:
                _sn_beam(session, launch, label=f"{label}_pb_launch")
            except TimeoutError:
                _sn_beam(session, replace(launch, energy_weight=4.0, max_damage=180, max_frames=320), label=f"{label}_pb_launch_fb")
            print(f"[{label}] post_launch E={session.state.health} xy=({session.state.samus_x},{session.state.samus_y})", flush=True)
            for f in range(16):
                if is_morph(session.state.pose) and session.state.selected_item == 3:
                    break
                btns: list[str] = []
                if not is_morph(session.state.pose) and f % 2 == 0:
                    btns.append("DOWN")
                if session.state.selected_item != 3 and f % 2 == 1:
                    btns.append("SELECT")
                hold(session, 1, *btns, reason=f"{label}_m_pb")
            pb0 = session.state.power_bombs
            hold(session, 1, "X", reason=f"{label}_drop_pb")
            if session.state.power_bombs == pb0:
                place_power_bomb(session, label=f"{label}_drop_pb_fb")
            hold(session, 1, "Y", reason=f"{label}_beam")
        ceil_block = 0x10770
        # One search over the fall, the fuse and the climb: the Ninja Pirates' phase decides where
        # Samus can wait out the blast, so no fixed fall/stand script survives every entry.
        st_p = session.state
        pirate_watch = tuple(
            (0x0F78 + slot * 0x40 + off, 8) for slot in (1, 2, 3) for off in (2, 6)
        )
        thru_all = BeamSpec(
            room=ROOM_WORST_ROOM,
            guide=((st_p.samus_x, st_p.samus_y), (140, 1280), (197, 1260), (212, 1180), (205, 1080), (142, 1008), (129, 929)),
            chords=_BASE_MOTION + ("D", "U"),
            goal_x=(85, 171),
            goal_y=(885, 932),
            chunk=3,
            width=320,
            tube=160.0,
            speed_weight=4.0,
            energy_weight=6.0,
            max_damage=165 if fast_pb_ok else 295,
            max_drop=260,
            max_frames=360 if fast_pb_ok else 460,
            watch=_WATCH_IFRAMES + ((ceil_block, 0x1000),) + pirate_watch,
            reward=((ceil_block, 0x1000, 0, 200.0),),
        )
        snap_thru = session.env.em.get_state()
        try:
            _sn_beam(session, thru_all, label=f"{label}_thru_all")
            thru_ok = True
        except TimeoutError:
            session.env.em.set_state(snap_thru)
            session.env.data.update_ram()
            thru_ok = False
        if not thru_ok:
            # Choose hitless fall direction ("LEFT", "RIGHT", "") via 0-write rollout so Ninja Pirate never clips Samus!
            snap_f = session.env.em.get_state()
            best_fdir: str = "LEFT"
            best_fe = -1
            try:
                for cand_d in ("LEFT", "RIGHT", ""):
                    session.env.em.set_state(snap_f)
                    session.env.data.update_ram()
                    rs_f = RolloutSession(session.env)
                    for _ in range(120):
                        if rs_f.state.samus_y >= 1290 and rs_f.state.vertical_direction == 0:
                            break
                        if cand_d:
                            hold(rs_f, 1, cand_d, reason="sim_f")
                        else:
                            hold(rs_f, 1, reason="sim_f")
                    if rs_f.state.health > best_fe:
                        best_fe, best_fdir = rs_f.state.health, cand_d
            finally:
                session.env.em.set_state(snap_f)
                session.env.data.update_ram()
            for _ in range(120):
                if session.state.samus_y >= 1290 and session.state.vertical_direction == 0:
                    break
                if best_fdir:
                    hold(session, 1, best_fdir, reason=f"{label}_fall")
                else:
                    hold(session, 1, reason=f"{label}_fall")
            stand_fully(session, label=f"{label}_stand")
        if not thru_ok:
            st_b = session.state
            thru_spec = BeamSpec(
                room=ROOM_WORST_ROOM,
                guide=((st_b.samus_x, st_b.samus_y), (197, 1270), (212, 1180), (205, 1080), (142, 1008), (129, 929)),
                chords=_BASE_MOTION,
                goal_x=(85, 171),
                goal_y=(885, 932),
                chunk=3,
                width=260,
                tube=115.0,
                speed_weight=10.0,
                energy_weight=8.0,
                max_damage=115,
                max_frames=300,
                max_drop=150,
                miss_cost=20.0,
                footing_quota=0.28,
                watch=_WATCH_IFRAMES + ((ceil_block, 0x1000),) + pirate_watch,
                reward=((ceil_block, 0x1000, 0, 200.0),),
            )
            try:
                _sn_beam(session, thru_spec, label=f"{label}_thru_ceil")
            except TimeoutError:
                try:
                    _sn_beam(session, replace(thru_spec, energy_weight=3.0, max_damage=200, max_frames=340), label=f"{label}_thru_ceil_w")
                except TimeoutError:
                    env = session.env
                    for _ in range(120):
                        if read_room_tile_type(env, 58, 7) == 0 and read_room_tile_type(env, 59, 7) == 0:
                            break
                        hold(session, 1, reason=f"{label}_fuse_fb")
                    st_c = session.state
                    _sn_beam(
                        session,
                        BeamSpec(
                            room=ROOM_WORST_ROOM,
                            guide=((st_c.samus_x, st_c.samus_y), (197, 1270), (212, 1180), (205, 1080), (142, 1008), (129, 929)),
                            chords=_BASE_MOTION,
                            goal_x=(85, 171),
                            goal_y=(885, 932),
                            chunk=4,
                            width=260,
                            tube=95.0,
                            energy_weight=2.0,
                            max_damage=220,
                            max_frames=400,
                            max_drop=150,
                            miss_cost=20.0,
                            footing_quota=0.28,
                            watch=_WATCH_IFRAMES,
                        ),
                        label=f"{label}_thru_ceil_fb",
                    )
        print(f"[{label}] post_ceil E={session.state.health} xy=({session.state.samus_x},{session.state.samus_y})", flush=True)

    # 2. Ledge -> Middle -> Top Pirate -> East Door into Amphitheatre (HELL max_damage budgets!).
    #    Watch the wall dragons and pirates so their phases stay distinct nodes; on a miss, widen
    #    the search (enemy phase differs per entry) with a heat-aware damage budget.
    upper_watch = tuple((0x0F78 + slot * 0x40 + off, 8) for slot in (4, 5, 6, 7) for off in (2, 6))
    for name, guide, gx, gy, w, tube, md in (
        ("ledge", ((70, 913), (69, 859), (109, 835)), (103, 142), (820, 844), 120, 72.0, 90),
        ("middle", ((103, 782), (52, 755), (56, 717), (108, 692)), (102, 142), (653, 700), 160, 80.0, 100),
    ):
        st = session.state
        leg = BeamSpec(
            room=ROOM_WORST_ROOM,
            guide=((st.samus_x, st.samus_y), *guide),
            chords=_BASE_MOTION,
            goal_x=gx,
            goal_y=gy,
            chunk=3,
            width=w,
            tube=tube,
            speed_weight=12.0,
            energy_weight=2.0,
            max_damage=md,
            watch=_WATCH_IFRAMES,
            max_frames=200,
            max_drop=105,
            miss_cost=16.0,
            footing_quota=0.28,
        )
        try:
            _sn_beam(session, leg, label=f"{label}_{name}")
        except TimeoutError:
            _sn_beam(
                session,
                replace(
                    leg,
                    width=320,
                    tube=tube + 40.0,
                    energy_weight=4.0,
                    max_damage=int(330 * 20 / 60) + 40,
                    max_frames=330,
                    watch=_WATCH_IFRAMES + upper_watch,
                ),
                label=f"{label}_{name}_wide",
            )

    # Split top climb past Pirate 10 (128,368) with tight tube=58 so beam cannot shortcut under r25/r26 floor.
    st = session.state
    pirate10_watch = ((0x0F78 + 10 * 0x40 + 2, 8), (0x0F78 + 10 * 0x40 + 6, 8))
    top_a = BeamSpec(
        room=ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), (87, 655), (105, 586), (112, 510), (62, 430), (54, 372), (112, 344), (176, 370)),
        chords=_BASE_MOTION + ("R+A+X", "L+A+X"),
        goal_x=(152, 224),
        goal_y=(335, 405),
        chunk=3,
        width=220,
        tube=58.0,
        speed_weight=10.0,
        energy_weight=4.0,
        max_damage=135,
        watch=_WATCH_IFRAMES + pirate10_watch,
        max_frames=300,
        max_drop=145,
        miss_cost=18.0,
        footing_quota=0.28,
    )
    try:
        _sn_beam(session, top_a, label=f"{label}_top_a")
    except TimeoutError:
        try:
            _sn_beam(
                session,
                replace(top_a, width=320, tube=78.0, energy_weight=6.0, max_damage=165, max_frames=340),
                label=f"{label}_top_a_wide",
            )
        except TimeoutError:
            _sn_beam(
                session,
                replace(top_a, width=260, tube=78.0, energy_weight=2.5, max_damage=300, max_frames=340),
                label=f"{label}_top_a_fb",
            )
    st2 = session.state
    cap_wr = 0x10002 + 2 * (22 * 16 + 14)
    top_b = BeamSpec(
        room=ROOM_WORST_ROOM,
        guide=((st2.samus_x, st2.samus_y), (208, 376), (228, 384)),
        chords=_EAST_PUMP_CHORDS,
        goal="door",
        goal_x=(212, 250),
        goal_y=(352, 419),
        chunk=2,
        width=160,
        tube=80.0,
        speed_weight=14.0,
        energy_weight=2.0,
        max_damage=120,
        watch=_WATCH_IFRAMES + ((cap_wr, 0x1000), (0x0CCE, 1)),
        reward=((cap_wr, 0x1000, 8, 160.0), (cap_wr, 0x1000, 0, 240.0)),
        max_frames=140,
    )
    try:
        return _sn_door_leg(session, (top_b,), ROOM_AMPHITHEATRE, label=f"{label}_top_b", keep=4)
    except TimeoutError:
        return _sn_door_leg(
            session,
            (replace(top_b, width=220, max_damage=240, max_frames=220),),
            ROOM_AMPHITHEATRE,
            label=f"{label}_top_b_fb",
            keep=4,
        )


# ---------------------------------------------------------------------------
# Batch 2: Amphitheatre (0xB4E5) -> Fireflea E-Tank (0xB6EE) -> Ridley Entry (0xB32E)
# ---------------------------------------------------------------------------

_HUNTER_WATCH = tuple(
    (address + slot * 0x40, divisor)
    for slot in range(6)
    for address, divisor in ((0x0F7A, 8), (0x0F7E, 8), (0x0F8C, 1), (0x0FA8, 4))
)


def play_sn_amphitheatre_to_red_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Act 4.2a: Amphitheatre (0xB4E5 -> 0xB585) under 20 E/s HELL heat (avoiding 140 E/s acid!)."""
    label = "sn_rbo_amphitheatre"
    require_room(session, ROOM_AMPHITHEATRE, label)
    ensure_beam_ready(session, label=label)

    # Safe dry entry sill: refill Reserve manually ONLY if E < 240 so R=200 survives past Fireflea E-Tank!
    if session.state.health < 240 and session.state.reserve_health >= 100:
        play_manual_reserve_refill(session, label=f"{label}_refill")

    # 1. Drop under hanging wall to bottom floor, then run across bottom ledges to east climb base (x~800, y~915).
    hold_until(
        session,
        lambda s: s.samus_y >= 1050 and s.vertical_direction == 0,
        "RIGHT",
        "B",
        timeout=210,
        reason=f"{label}_drop",
    )
    st = session.state
    leg1_spec = BeamSpec(
        room=ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (390, 1080), (490, 1055), (600, 1020), (690, 995), (760, 945), (810, 915)),
        chords=with_pumps(("R+B", "R+A+B", "R+A", "R", "A", "L+B", "L+A", "-")),
        goal_x=(774, 860),
        goal_y=(885, 935),
        goal_grounded=False,
        chunk=3,
        width=200,
        tube=125.0,
        speed_weight=20.0,
        energy_weight=2.0,
        max_damage=120,
        watch=_WATCH_IFRAMES,
        max_frames=300,
    )
    try:
        _sn_beam(session, leg1_spec, label=f"{label}_leg1")
    except TimeoutError:
        _sn_beam(
            session,
            replace(leg1_spec, chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X")), goal_grounded=True, max_damage=180, max_frames=320),
            label=f"{label}_leg1_fb",
        )

    # 3. Non-stop walljump climb up right shaft -> central ledges -> top corridor (y~203).
    st = session.state
    climb_spec = BeamSpec(
        room=ROOM_AMPHITHEATRE,
        guide=(
            (st.samus_x, st.samus_y), (885, 810), (825, 700),
            (745, 620), (660, 500), (575, 420),
            (505, 360), (518, 255), (565, 203),
        ),
        chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")),
        goal_x=(535, 645),
        goal_y=(172, 214),
        goal_grounded=True,
        chunk=3,
        width=240,
        tube=100.0,
        speed_weight=20.0,
        energy_weight=2.5,
        max_damage=180,
        watch=_WATCH_IFRAMES,
        max_frames=360,
        max_drop=120,
        miss_cost=16.0,
        footing_quota=0.25,
    )
    try:
        _sn_beam(session, climb_spec, label=f"{label}_climb")
    except TimeoutError:
        _sn_beam(
            session,
            replace(climb_spec, chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X")), width=260, max_damage=240, max_frames=460),
            label=f"{label}_climb_fb",
        )

    # 4. Sprint east along top corridor to Red Kihunter Shaft door (0xB585).
    st = session.state
    top_door = BeamSpec(
        room=ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (685, 183), (760, 177), (861, 163), (1000, 139)),
        chords=with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "R+X", "R+A+X", "R+B+X", "R+A+B+X", "L+A+X",
        )),
        goal="door",
        goal_x=(974, 1023),
        goal_y=(120, 160),
        chunk=3,
        width=180,
        tube=115.0,
        speed_weight=18.0,
        energy_weight=2.0,
        max_damage=100,
        max_frames=220,
        extra_frames=18,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 18.0)),
    )
    return _sn_door_leg(session, (top_door,), ROOM_RED_KIHUNTER, label=f"{label}_upper", keep=8)


def play_sn_red_kihunter_top_to_fireflea(session: ControllerSession) -> SuperMetroidState:
    """Act 4.2b: Quick top-corridor hop across Red Kihunter Shaft (0xB585 -> 0xB6EE) to grab Fireflea E-Tank early!"""
    label = "sn_rbo_rk_to_fireflea"
    require_room(session, ROOM_RED_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    cap = 0x10002 + 2 * (6 * 48 + 14)
    spec = BeamSpec(
        room=ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (110, 139), (185, 139), (236, 136)),
        chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(215, 256),
        goal_y=(90, 162),
        chunk=2,
        width=160,
        per_cell=20,
        tube=90.0,
        speed_weight=18.0,
        energy_weight=2.0,
        max_damage=60,
        max_frames=140,
        extra_frames=10,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (spec,), ROOM_FIREFLEA, label=label, keep=6)
    except (RuntimeError, TimeoutError):
        return beam_door_exit(
            session, ROOM_FIREFLEA, "RIGHT", label=f"{label}_fb",
            shoot_y=(96, 156), keep_y=139, allowed_rooms=(ROOM_RED_KIHUNTER, ROOM_FIREFLEA),
        )


def play_sn_fireflea_etank_to_red_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Act 4.2c: Lower Norfair Fireflea Room (0xB6EE -> 0xB585) — grab Fireflea E-Tank (699/699 HP FULL HEAL!) & return!

    Drops through the r56 c31 hidden passage behind Fune into the c43..45 chute,
    crosses the bottom spikes (using Ice Beam on Firefleas or 1 spike boost) to grab
    the E-Tank at (680, 1304) -> full 699/699 HP heal, dismisses Super Norfair box,
    climbs back up to r56, and returns west into Red Kihunter Shaft (0xB585) at E~480..540/699!
    """
    label = "sn_rbo_fireflea_etank_in"
    require_room(session, ROOM_FIREFLEA, label)
    ensure_beam_ready(session, label=label)
    start_max_e = session.state.max_health

    # 1. Fire 1 Super immediately on the run (kills Fune BEFORE it spits!), 5f short-hop over r58 c21..22
    #    spike gap, fast morph through r56 c31, unmorph sprint to right chute c43..45 (arrives E~140!).
    env = session.env
    jumped_gap = False
    jump_f = 0
    fired_fune = False
    for f in range(240):
        st = check_alive_and_room(session, (ROOM_FIREFLEA,), label=label)
        if st.samus_y >= 1030:
            break
        if st.samus_y > 928 and st.samus_x < 460:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_gap_rec")
            continue
        fune_hp = read_wram_u16(env, 0x0F78 + 4 * 0x40 + 0x14)
        if not jumped_gap and st.samus_x >= 322 and st.vertical_direction == 0:
            jumped_gap = True
            jump_f = f
        do_jump = jumped_gap and (f - jump_f) < 5
        if fune_hp > 0 and st.super_missiles > 0:
            if st.selected_item != 2:
                hold(
                    session, 1, "RIGHT", "B",
                    *(("A",) if do_jump else ()),
                    *(("SELECT",) if f % 2 == 0 else ()),
                    reason=f"{label}_sel_s",
                )
            elif (not fired_fune) or (st.vertical_direction == 0 and f % 16 == 0):
                hold(
                    session, 1, "RIGHT", "B", "X",
                    *(("A",) if do_jump else ()),
                    reason=f"{label}_kill_fune",
                )
                fired_fune = True
            else:
                hold(
                    session, 1, *(() if st.samus_x >= 445 else ("RIGHT", "B")),
                    *(("A",) if do_jump else ()),
                    reason=f"{label}_wait_fune",
                )
        elif st.selected_item != 0:
            hold(session, 1, "RIGHT", "B", "Y", *(("A",) if do_jump else ()), reason=f"{label}_beam_fune")
        elif st.samus_x < 462:
            hold(session, 1, "RIGHT", "B", *(("A",) if do_jump else ()), reason=f"{label}_to_c31")
        elif st.samus_x < 516:
            if not is_morph(st.pose):
                hold(session, 1, "RIGHT", *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_morph_c31")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_roll_c31")
        elif st.samus_x < 704:
            if is_morph(st.pose) or st.pose in (39, 40, 61, 62):
                hold(session, 1, "RIGHT", "B", *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unm_chute")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_chute")
        else:
            hold(session, 1, "LEFT" if st.samus_x > 714 else "RIGHT", reason=f"{label}_drop_chute")
    print(f"[{label}] reached chute bottom xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    if session.state.health < 130 and session.state.reserve_health >= 100:
        play_manual_reserve_refill(session, label=f"{label}_chute_refill")

    # 2a. Drop left through c18..25 gap onto bottom-left platform r85 (x~344, y~1339).
    st1 = session.state
    drop_r85 = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=((st1.samus_x, st1.samus_y), (580, 1110), (410, 1135), (344, 1210), (344, 1339)),
        chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U")),
        goal="region",
        goal_x=(316, 372),
        goal_y=(1315, 1352),
        goal_grounded=True,
        chunk=3,
        width=200,
        per_cell=24,
        tube=125.0,
        speed_weight=16.0,
        energy_weight=2.0,
        max_damage=min(80, max(10, st1.health - 20)),
        max_frames=200,
        watch=_WATCH_IFRAMES,
    )
    _sn_beam(session, drop_r85, label=f"{label}_drop_r85")

    # 2a-bis. Free PB top-up before E-Tank full-heal: shoot & Grapple e08/e09 (0xD6BF, 99.6% PB!) from safe r85 (343,1339).
    def _ff_snatch_pb(slots: tuple[int, ...], max_f: int, min_e: int, tag: str) -> None:
        from super_metroid.routes.skills.beam import live_drops

        ensure_beam_ready(session, label=f"{label}_{tag}")
        last_kill = -999
        for k in range(max_f):
            st_p = check_alive_and_room(session, (ROOM_FIREFLEA,), label=label)
            if st_p.health < min_e or st_p.power_bombs >= st_p.max_power_bombs:
                break
            ram = env.get_ram()
            # Reel any nearby drop within Grapple reach (dx<=135, dy within +-55).
            drops = [
                d for d in live_drops(ram, include_enemy_drops=True)
                if abs(d[1] - st_p.samus_x) <= 135 and abs(d[2] - st_p.samus_y) <= 68
            ]
            alive = [
                sl for sl in slots
                if read_wram_u16(env, 0x0F78 + sl * 0x40 + 20) > 0
            ]
            if not alive and not drops and k >= max(8, last_kill + 36):
                break
            if drops:
                _kd, dx, dy = min(drops, key=lambda d: abs(d[1] - st_p.samus_x))
                wd = "LEFT" if dx < st_p.samus_x else "RIGHT"
                fast_select_weapon(session, 4, label=f"{label}_{tag}_g")
                for _ in range(8):
                    ok = session.state.facing_left if wd == "LEFT" else session.state.facing_right
                    if ok and session.state.pose not in (37, 38):
                        break
                    hold(session, 1, wd, reason=f"{label}_{tag}_gf")
                aims: tuple[tuple[str, ...], ...] = (
                    (("L",), ()) if dy > st_p.samus_y + 18 else ((("R",), ()) if dy < st_p.samus_y - 26 else ((), ("L",), ("R",)))
                )
                got = False
                for ab in aims:
                    if ab:
                        hold(session, 2, *ab, reason=f"{label}_{tag}_ga")
                    n0 = len([d for d in live_drops(env.get_ram(), include_enemy_drops=True) if abs(d[1] - session.state.samus_x) <= 135])
                    for j in range(16):
                        if j == 2 and read_wram_u16(env, 0x0D32) == 0xC4F0:
                            hold(session, 1, *ab, reason=f"{label}_{tag}_re")
                        else:
                            hold(session, 1, *ab, "X", reason=f"{label}_{tag}_gx")
                        if len([d for d in live_drops(env.get_ram(), include_enemy_drops=True) if abs(d[1] - session.state.samus_x) <= 135]) < n0:
                            got = True
                            break
                    hold(session, 1, reason=f"{label}_{tag}_rl")
                    if got:
                        break
                hold(session, 1, "Y", reason=f"{label}_{tag}_gb")
                continue
            # Shoot any target 0xD6BF aligned horizontally or diagonally!
            shot_t = None
            for sl in alive:
                b = 0x0F78 + sl * 0x40
                ex, ey = read_wram_u16(env, b + 2), read_wram_u16(env, b + 6)
                if abs(ex - st_p.samus_x) <= 140 and abs(ey - st_p.samus_y) <= 64:
                    shot_t = (sl, ex, ey)
                    break
            if shot_t is not None:
                sl, ex, ey = shot_t
                wd = "LEFT" if ex < st_p.samus_x else "RIGHT"
                ok = st_p.facing_left if wd == "LEFT" else st_p.facing_right
                if not ok or st_p.pose in (37, 38):
                    hold(session, 1, wd, reason=f"{label}_{tag}_t")
                else:
                    ab = ("L",) if ey > st_p.samus_y + 20 else (("R",) if ey < st_p.samus_y - 24 else ())
                    if read_wram_u16(env, 0x0CCC) == 0:
                        hold(session, 1, *ab, "X", reason=f"{label}_{tag}_s")
                        if read_wram_u16(env, 0x0F78 + sl * 0x40 + 20) == 0:
                            last_kill = k
                    else:
                        hold(session, 1, *ab, reason=f"{label}_{tag}_cd")
                continue
            hold(session, 1, reason=f"{label}_{tag}_w")
        ensure_beam_ready(session, label=f"{label}_{tag}_end")

    # (Keep e08/e09 alive before etank_spec so Ice-Beam platforms stay intact for crossing r90 spikes!)

    # 2b. Cross r90 spikes (Ice-Beam Fireflea platforms OR 1 clean spike boost) straight into E-Tank (680, 1304)!
    st_e = session.state
    fireflea_watch = tuple(
        (0x0F78 + slot * 0x40 + off, bkt)
        for slot in range(8, 12)
        for off, bkt in ((2, 16), (6, 16), (0x2E, 1))
    )
    etank_spec = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=((st_e.samus_x, st_e.samus_y), (450, 1365), (560, 1355), (650, 1320), (680, 1304)),
        chords=with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "R+X", "R+B+X", "R+A+X", "R+l+X", "R+B+A+X", "U",
        )),
        goal="pickup",
        goal_x=(640, 720),
        goal_y=(1250, 1345),
        goal_words=((0x09C4, 1, start_max_e + 100),),
        chunk=3,
        width=260,
        per_cell=28,
        tube=135.0,
        lookahead_segs=2,
        speed_weight=14.0,
        energy_weight=1.0,
        max_damage=max(1, st_e.health - 3),
        max_frames=220,
        watch=_WATCH_IFRAMES + fireflea_watch + ((0x09C4, 100),),
        reward=((0x09C4, 100, (start_max_e + 100) // 100, 1500.0),),
    )
    try:
        _sn_beam(session, etank_spec, label=f"{label}_grab")
    except TimeoutError:
        _sn_beam(
            session,
            replace(etank_spec, chunk=4, width=320, max_frames=300),
            label=f"{label}_grab_fb",
        )
    if session.state.max_health <= start_max_e:
        raise RuntimeError(f"{label}: Fireflea E-Tank not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")
    ensure_beam_ready(session, label=label)
    # Grab e10 (615,1368) + e11 (727,1336) right from E-Tank pedestal (660,1307) (+2 PB -> PB=9..10, ~15 E cost!).
    if session.state.power_bombs < 12 and session.state.health >= 820:
        _ff_snatch_pb((10, 11), max_f=115, min_e=820, tag="pb1011")
        print(f"[{label}] after etank pb1011 E={session.state.health} PB={session.state.power_bombs}", flush=True)

    # 3. Fast zero-spike return from E-Tank pedestal (660, 1307) back across spikes -> wall-kick onto r72 (450, 1125)!
    #    Reward grabbing e08/e09/e12 PB drops (+1..+3 PB -> PB=11..12/20) strictly within zero-spike max_damage!
    st2 = session.state
    pb_ret0 = st2.power_bombs
    ret_left_spec = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=(
            (st2.samus_x, st2.samus_y),
            (540, 1365), (420, 1365), (344, 1339), (296, 1245), (370, 1160), (460, 1120),
        ),
        chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X")),
        goal="region",
        goal_x=(410, 560),
        goal_y=(1065, 1148),
        goal_grounded=False,
        chunk=3,
        width=260,
        per_cell=26,
        tube=145.0,
        lookahead_segs=2,
        speed_weight=18.0,
        energy_weight=3.0,
        max_damage=125,
        max_frames=320,
        max_drop=135,
        miss_cost=14.0,
        footing_quota=0.28,
        watch=_WATCH_IFRAMES + ((0x09CE, 1),),
        reward=(
            (0x09CE, 1, pb_ret0 + 1, 220.0),
            (0x09CE, 1, pb_ret0 + 2, 440.0),
            (0x09CE, 1, pb_ret0 + 3, 660.0),
        ),
    )
    try:
        _sn_beam(session, ret_left_spec, label=f"{label}_ret_left")
    except TimeoutError:
        _sn_beam(session, replace(ret_left_spec, max_damage=280, energy_weight=2.0), label=f"{label}_ret_left_fb")
    if session.state.power_bombs < 11 and session.state.health >= 740:
        _ff_snatch_pb((12,), max_f=70, min_e=730, tag="pb12")
        print(f"[{label}] after r72 pb12 E={session.state.health} PB={session.state.power_bombs}", flush=True)

    # 4. Climb right chute c43..45 (walls c42/c46, fake ceiling r57 c43..45) back up to r56 (y~891),
    #    morph-roll west through r56 c31, and exit west to 0xB585!
    st3 = session.state
    ret_chute_spec = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=(
            (st3.samus_x, st3.samus_y),
            (610, 1110), (704, 1065), (712, 985), (704, 905), (580, 891),
        ),
        chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A")),
        goal="region",
        goal_x=(520, 640),
        goal_y=(865, 912),
        goal_grounded=True,
        chunk=3,
        width=260,
        per_cell=26,
        tube=115.0,
        lookahead_segs=2,
        speed_weight=20.0,
        energy_weight=3.0,
        max_damage=160,
        max_frames=280,
        max_drop=130,
        miss_cost=14.0,
        footing_quota=0.28,
        watch=_WATCH_IFRAMES,
    )
    _sn_beam(session, ret_chute_spec, label=f"{label}_ret_chute")

    # Morph-roll cleanly west through 1-tile-high r56 c31 (x=512..496), then unmorph and hop west over c21..22!
    morph_pose_confirmed(session, label=f"{label}_ret_morph")
    for _ in range(90):
        st_m = check_alive_and_room(session, (ROOM_FIREFLEA,), label=label)
        if st_m.samus_x <= 474:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_ret_c31")
    for f in range(18):
        st_u = session.state
        if not is_morph(st_u.pose) and st_u.pose not in (39, 40, 61, 62):
            break
        hold(session, 1, "LEFT", "B", *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_ret_unm")
    ensure_beam_ready(session, label=label)

    st4 = session.state
    cap_w = 0x10002 + 2 * (54 * 48 + 16)
    exit_spec = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=((st4.samus_x, st4.samus_y), (420, 907), (355, 882), (272, 907)),
        chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal="door",
        goal_x=(256, 304),
        goal_y=(865, 922),
        chunk=3,
        width=200,
        per_cell=22,
        tube=95.0,
        speed_weight=16.0,
        energy_weight=2.0,
        max_damage=90,
        max_frames=180,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap_w, 0x1000), (0x0CCE, 1)),
        reward=((cap_w, 0x1000, 8, 160.0), (cap_w, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (exit_spec,), ROOM_RED_KIHUNTER, label=f"{label}_exit", keep=6)
    except (RuntimeError, TimeoutError):
        return beam_door_exit(
            session, ROOM_RED_KIHUNTER, "LEFT", label=f"{label}_exit_fb",
            shoot_y=(864, 920), keep_y=907, allowed_rooms=(ROOM_FIREFLEA, ROOM_RED_KIHUNTER),
        )


def play_sn_red_kihunter_to_wasteland(session: ControllerSession) -> SuperMetroidState:
    """Act 4.2d: Red Kihunter Shaft descent (0xB585 -> 0xB5D5) under 20 E/s HELL heat."""
    from super_metroid.routes.rooms.norfair import prkd_gauntlet as pg

    label = "sn_rbo_red_kihunter"
    require_room(session, ROOM_RED_KIHUNTER, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB >= 1 for yellow floor hatch")
    ensure_beam_ready(session, label=label)

    # 1. Fast Wave top drop through (10,6) and (16,7) shot blocks (works from either west or east top door!).
    pg._hunter_top(session, label)
    print(f"[{label}] after _hunter_top xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    stand_chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
        "L+B+X", "R+B+X", "R+r+X", "L+r+X", "L+A+X", "R+A+X",
    ))
    red_chords = _BASE_MOTION + ("D+X", "R+B+X", "L+B+X", "R+A+X", "L+A+X", "R+l+X", "L+l+X")

    # 2. Fast HELL-budgeted shaft descent (strictly < 100/200 HP Kihunter hits!).
    #    Merge zig2+zig3 into one leg so beam search never stops at (55,705) right inside a Red Kihunter swing!
    zigs = (
        (
            "upper",
            ((112, 390), (68, 414), (70, 464), (144, 472), (190, 492), (192, 524)),
            (165, 234),
            (496, 555),
            210,
            75,
        ),
        (
            "zig23",
            ((124, 548), (112, 608), (94, 656), (56, 712), (125, 745), (195, 770), (195, 825)),
            (150, 240),
            (805, 865),
            300,
            105,
        ),
    )
    for name, guide, gx, gy, mf, md in zigs:
        st = session.state
        spec = BeamSpec(
            room=ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), *guide),
            chords=stand_chords,
            goal_x=gx,
            goal_y=gy,
            chunk=3,
            width=200,
            tube=85.0,
            lookahead_segs=2,
            speed_weight=16.0,
            energy_weight=2.5,
            max_damage=md,
            watch=_WATCH_IFRAMES + _HUNTER_WATCH[:16],
            max_frames=mf,
        )
        try:
            _sn_beam(session, spec, label=f"{label}_{name}")
        except TimeoutError:
            try:
                _sn_beam(
                    session,
                    replace(
                        spec,
                        chords=red_chords,
                        chunk=4,
                        width=240,
                        tube=98.0,
                        max_damage=min(125, max(md + 50, st.health - 80)),
                        max_frames=mf + 100,
                    ),
                    label=f"{label}_{name}_fb1",
                )
            except TimeoutError:
                _sn_beam(
                    session,
                    replace(
                        spec,
                        chords=red_chords,
                        chunk=4,
                        width=240,
                        tube=98.0,
                        max_damage=min(360, max(md + 120, st.health - 60)),
                        max_frames=mf + 100,
                    ),
                    label=f"{label}_{name}_fb",
                )
        print(f"[{label}] after {name} xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 3. Cross spire down to r71 c6..7 (119, 1140) — try midair early PB bomb (saves ~140f / +47 HP!).
    st = session.state
    spire_spec = _sn_spec(
        session,
        BeamSpec(
            room=ROOM_RED_KIHUNTER,
            guide=(
                (st.samus_x, st.samus_y), (154, 891), (88, 904), (48, 926), (63, 964), (87, 961),
                (119, 972), (145, 1009), (150, 1040), (136, 1087), (124, 1119), (119, 1140),
            ),
            chords=with_pumps(_BASE_MOTION + ("L+D", "R+D", "A+D", "R+B+A+D", "D", "R+A+X", "L+A+X")),
            goal_x=(105, 138),
            goal_y=(1126, 1148),
            chunk=3,
            width=240,
            tube=84.0,
            speed_weight=3.0,
            energy_weight=2.0,
            max_damage=165,
            watch=_WATCH_IFRAMES,
            max_frames=320,
        ),
    )
    try:
        early = pg._hunter_spire(session, spire_spec, label)
    except TimeoutError:
        early = False
    print(f"[{label}] after spire early={early} xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 4. Break r71..72 bomb blocks (if not already blasted by early PB!) + race earliest hatch PB!
    if not early:
        pg._hunter_blocks(session, label)
    print(f"[{label}] after blocks xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    try:
        bomb_x, frames, clears = race(session, pg._hunter_tunnel, list(range(300, 441, 10)), label=f"{label}_tun")
        print(f"[{label}] hatch PB at x{bomb_x} in {frames}f ({clears} clears)", flush=True)
        return pg._hunter_tunnel(session, bomb_x)
    except TimeoutError:
        pass
    env = session.env
    pb_laid = read_room_tile_type(env, 77, 38) == 0
    pb_wait = 0
    for f in range(520):
        st = check_alive_and_room(session, (ROOM_RED_KIHUNTER, ROOM_WASTELAND), label=label)
        if st.room_id == ROOM_WASTELAND or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_WASTELAND, settle_frames=320, label=label)
        if not pb_laid:
            if st.selected_item != 3:
                hold(session, 1, "RIGHT", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_tun_sel")
            elif st.samus_x >= 430 and read_wram_u16(env, 0x0CEE) == 0:
                pb0 = st.power_bombs
                hold(session, 1, "RIGHT", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_tunnel_pb")
                if session.state.power_bombs == pb0 - 1:
                    pb_laid = True
                    pb_wait = 0
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_roll_r72")
        else:
            pb_wait += 1
            if pb_wait >= 170 and st.samus_y >= 1210 and read_wram_u16(env, 0x0CEE) == 0 and read_room_tile_type(env, 77, 38) != 0 and st.power_bombs > 0:
                pb_laid = False
                continue
            keys = ("LEFT",) if st.samus_x > 644 else ("RIGHT",) if st.samus_x < 628 else ()
            hold(session, 1, *keys, reason=f"{label}_fall_hatch")
    raise TimeoutError(f"{label}: missed bottom hatch at ({session.state.samus_x},{session.state.samus_y})")


def play_sn_wasteland_to_metal_pirates(
    session: ControllerSession,
    *,
    collect_pb: bool = True,
) -> SuperMetroidState:
    """Act 4.2e: Wasteland (0xB5D5 -> 0xB62B) — fast crossing, Wasteland PB (+5 max PB -> 25!), shaft, green door."""
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.rooms.norfair import prkd_gauntlet as pg

    label = "sn_rbo_wasteland"
    require_room(session, ROOM_WASTELAND, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB >= 1 for Wasteland floor")
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S >= 1 for Metal Pirates green door")
    env = session.env
    if session.state.selected_item != 0:
        hold(session, 1, "Y", "LEFT", reason=f"{label}_beam")

    # 1. Drop to r09 morph tunnel mouth (1304, 152) with strict HELL heat budget (no spike/enemy hit!).
    st = session.state
    entry_chords = (
        "-", "L", "R", "A", "U", "L+B", "L+A", "L+B+A",
        "L+X", "L+B+X", "L+A+X",
        "D/-/D", "L+D/L/L+D", "L+D+A/L+A/L+D+A",
    )
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (1368, 114), (1334, 134), (1304, 152)),
            chords=entry_chords,
            goal_x=(1294, 1312),
            goal_y=(146, 158),
            goal_grounded=True,
            chunk=3,
            width=180,
            tube=95.0,
            energy_weight=3.0,
            max_damage=55,
            watch=_WATCH_IFRAMES,
            max_frames=180,
        ),
        label=f"{label}_entry",
    )
    # Safe tunnel mouth (1304, 153): refill Reserve manually AFTER clearing the x=1344 Hibashi fire pillar!
    if session.state.health < 520 and session.state.reserve_health >= 100:
        play_manual_reserve_refill(session, label=f"{label}_refill")
    print(f"[{label}] after entry xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    pg._fast_bomb_through_left(session, tile_row=9, tile_col=80, bomb_x=1308, pass_x=1020, label=f"{label}_t80")
    pg._fast_bomb_through_left(session, tile_row=9, tile_col=61, bomb_x=1016, pass_x=954, label=f"{label}_t61")
    for _ in range(18):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", "B", "UP", reason=f"{label}_tstand")
    ensure_beam_ready(session, label=label)
    print(f"[{label}] after tunnel xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 2. Sprint west over Dessgeegas straight into c17 PB pit (268..290, 150..192) when collect_pb=True
    #    (Speed Booster clears e5 hitless!), or onto raised c26..27 block (416..442, 107) if skipping PB.
    st_w = session.state
    if collect_pb and session.state.max_power_bombs < 35 and session.state.health >= 160:
        west_spec = BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st_w.samus_x, st_w.samus_y), (820, 128), (680, 132), (540, 120), (430, 107), (324, 107), (280, 176)),
            chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+B+X", "L+B+A+X", "D", "L+D")),
            goal_x=(268, 290),
            goal_y=(148, 192),
            chunk=3,
            width=240,
            tube=115.0,
            speed_weight=16.0,
            energy_weight=4.0,
            max_damage=95,
            watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
            max_frames=260,
        )
    else:
        west_spec = BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st_w.samus_x, st_w.samus_y), (820, 128), (680, 132), (540, 120), (430, 107)),
            chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+B+X", "L+B+A+X")),
            goal_x=(416, 442),
            goal_y=(90, 114),
            goal_grounded=True,
            chunk=3,
            width=200,
            tube=90.0,
            speed_weight=14.0,
            energy_weight=3.0,
            max_damage=62,
            watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
            max_frames=220,
        )
    try:
        _sn_beam(session, west_spec, label=f"{label}_west")
    except TimeoutError:
        _sn_beam(session, replace(west_spec, goal_x=(268, 444), goal_y=(90, 192), max_damage=120), label=f"{label}_west_fb")
    print(f"[{label}] after west xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 3. Wasteland PB (+5 max PB -> 35! +5 current PB!): bomb r11 c16 from c17 pit, grab (120,136), return to r09 shaft!
    if collect_pb and session.state.max_power_bombs < 35 and session.state.health >= 160 and session.state.samus_x <= 300:
        def _stand_upright(tag: str, *, allow_crouch: bool = False) -> None:
            bad = (59, 60, 61, 62, 65, 66, 138, 139) if allow_crouch else (39, 40, 59, 60, 61, 62, 65, 66, 138, 139)
            for k in range(36):
                st_s = session.state
                if not is_morph(st_s.pose) and st_s.pose not in bad:
                    break
                hold(session, 1, *(("UP",) if k % 3 != 2 else ()), reason=tag)

        if read_room_tile_type(env, 11, 16) != 0 and session.state.samus_x > 220:
            pg._fast_bomb_through_left(session, tile_row=11, tile_col=16, bomb_x=282, pass_x=220, label=f"{label}_b16")
        else:
            morph_pose_confirmed(session, label=f"{label}_hop_m")
            for _ in range(45):
                if session.state.samus_x <= 220:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_roll_pb_chamber")
        _stand_upright(f"{label}_pb_stand")
        start_max_pb = session.state.max_power_bombs
        st_c = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_WASTELAND,
                guide=((st_c.samus_x, st_c.samus_y), (185, 175), (155, 136), (120, 136)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+B+A", "D", "L+D", "U"),
                goal="pickup",
                goal_x=(100, 145),
                goal_y=(105, 155),
                goal_words=((0x09D0, 1, start_max_pb + 5),),
                chunk=3,
                width=180,
                tube=105.0,
                energy_weight=2.0,
                max_damage=120,
                max_frames=220,
                watch=((0x09D0, 1),),
                reward=((0x09D0, 1, start_max_pb + 5, 1000.0),),
            ),
            label=f"{label}_grab_pb",
        )
        if session.state.max_power_bombs > start_max_pb:
            wait_sn_message(session, label=f"{label}_pb_msg")
        # Return east through r11 c16 -> climb c17..18 -> drop straight into open c23..24 shaft!
        st_ret = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_WASTELAND,
                guide=((st_ret.samus_x, st_ret.samus_y), (185, 180), (242, 187)),
                chords=("-", "L", "R", "A", "R+B", "R+A", "R+B+A", "D", "R+D"),
                goal_x=(228, 250),
                goal_y=(168, 192),
                chunk=3,
                width=140,
                tube=90.0,
                energy_weight=2.0,
                max_damage=60,
                max_frames=115,
            ),
            label=f"{label}_ret_m",
        )
        morph_pose_confirmed(session, label=f"{label}_pb_ret_m")
        if session.state.selected_item != 0:
            fast_select_weapon(session, 0, label=f"{label}_pb_ret_b")
        if read_room_tile_type(env, 11, 16) != 0:
            rr._morph_bomb_through(
                session, tile_row=11, tile_col=16, approach_x=242, direction="RIGHT",
                pass_x=284, label=f"{label}_ret_b16",
            )
        else:
            for _ in range(40):
                if session.state.samus_x >= 282:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_ret_roll")
        _stand_upright(f"{label}_pb_ret_um")
        # If ceiling Dessgeega e5 camped above c19..20 (x < 355), finish it cleanly through the wall with Wave+Spazer!
        e5_now = next((e for e in list_enemies(session) if e.slot == 5), None)
        if e5_now is not None and e5_now.x < 355:
            for f in range(180):
                e5_k = next((e for e in list_enemies(session) if e.slot == 5), None)
                if e5_k is None or e5_k.x >= 380:
                    break
                aim = "UP" if e5_k.x <= 308 else "R"
                cd = read_wram_u16(env, 0x0CCC)
                hold(session, 1, aim, *(("X",) if cd == 0 and f % 2 == 0 else ()), reason=f"{label}_kill_e5")
        st_up = session.state
        shaft_open = read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_WASTELAND,
                guide=(
                    ((st_up.samus_x, st_up.samus_y), (284, 108), (324, 104), (384, 165))
                    if shaft_open
                    else ((st_up.samus_x, st_up.samus_y), (284, 108), (324, 104), (384, 123))
                ),
                chords=with_pumps(("-", "L", "R", "A", "R+B", "R+A", "R+B+A", "L+A", "D", "R+D", "U")),
                goal_x=(364, 404) if shaft_open else (352, 436),
                goal_y=(150, 200) if shaft_open else (90, 142),
                goal_grounded=not shaft_open,
                chunk=2,
                width=180,
                tube=105.0,
                speed_weight=14.0,
                energy_weight=3.0,
                max_damage=75,
                watch=_WATCH_IFRAMES,
                max_frames=165,
            ),
            label=f"{label}_ret_shaft",
        )

    # 4. Ensure r09 c23..24 PB shaft is open (stay on raised y=107 block to dodge both e3 & e5 Dessgeegas,
    #    then roll early onto x=384 as the PB blast clears r09 c23..24!).
    if read_room_tile_type(env, 9, 23) != 0 or read_room_tile_type(env, 9, 24) != 0:
        snap_pb = env.em.get_state()
        cur_x = session.state.samus_x
        best_pb_cfg: tuple[int, int] = (0, cur_x)
        best_pb_key: tuple[int, int] = (-1, -9999)
        try:
            for pre_shift in (0, -3, 3, -6):
                for tx in (cur_x, 424, 434, 440, 392):
                    env.em.set_state(snap_pb)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if pre_shift < 0:
                        hold(p, -pre_shift, "LEFT", "B", reason="p_shl")
                    elif pre_shift > 0:
                        hold(p, pre_shift, "RIGHT", "B", reason="p_shr")
                    for k in range(20):
                        st_p = p.state
                        if is_morph(st_p.pose) and st_p.selected_item == 3:
                            break
                        btns: list[str] = []
                        if not is_morph(st_p.pose) and k % 2 == 0:
                            btns.append("DOWN")
                        if st_p.selected_item != 3 and k % 2 == 1:
                            btns.append("SELECT")
                        hold(p, 1, *btns, reason="p_prep")
                    pb0 = p.state.power_bombs
                    hold(p, 1, "X", reason="p_pb")
                    if p.state.power_bombs != pb0 - 1:
                        continue
                    hold(p, 1, "Y", reason="p_y")
                    for t in range(155):
                        st_t = p.state
                        if st_t.health <= 0:
                            break
                        if read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0:
                            key = (st_t.health, -abs(st_t.samus_x - 384))
                            if key > best_pb_key:
                                best_pb_key, best_pb_cfg = key, (pre_shift, tx)
                            break
                        want_x = 384 if t >= 96 else tx
                        keys = ("LEFT",) if st_t.samus_x > want_x + 2 else ("RIGHT",) if st_t.samus_x < want_x - 2 else ()
                        hold(p, 1, *keys, reason="p_wait")
        finally:
            env.em.set_state(snap_pb)
            env.data.update_ram()

        pre_shift, best_tx = best_pb_cfg
        if pre_shift < 0:
            hold(session, -pre_shift, "LEFT", "B", reason=f"{label}_shl")
        elif pre_shift > 0:
            hold(session, pre_shift, "RIGHT", "B", reason=f"{label}_shr")
        for k in range(20):
            st_p = session.state
            if is_morph(st_p.pose) and st_p.selected_item == 3:
                break
            btns = []
            if not is_morph(st_p.pose) and k % 2 == 0:
                btns.append("DOWN")
            if st_p.selected_item != 3 and k % 2 == 1:
                btns.append("SELECT")
            hold(session, 1, *btns, reason=f"{label}_shaft_prep")
        pb0 = session.state.power_bombs
        hold(session, 1, "X", reason=f"{label}_shaft_pb")
        if session.state.power_bombs != pb0 - 1:
            place_power_bomb(session, label=f"{label}_shaft_pb_fb")
        else:
            hold(session, 1, "Y", reason=f"{label}_shaft_pb_y")
        for t in range(165):
            st_p = check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
            if read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0:
                break
            want_x = 384 if t >= 96 else best_tx
            keys = ("LEFT",) if st_p.samus_x > want_x + 2 else ("RIGHT",) if st_p.samus_x < want_x - 2 else ()
            hold(session, 1, *keys, reason=f"{label}_shaft_wait")
    print(f"[{label}] after shaft_pb xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 5. Deterministic zero-hit Kzan shaft ride (pick pre_wait via fast rollout so Kzan NEVER deals -200 HP!).
    def _run_kzan_shaft(sess_s: Any, pre_wait: int, *, log: bool = False) -> bool:
        for _ in range(pre_wait):
            hold(sess_s, 1, reason=f"{label}_sh_pre")
            if sess_s.state.health <= 0:
                return False
        ducked = False
        r17_laid_f = -999
        for f in range(620):
            st_f = sess_s.state
            if st_f.health <= 0 or st_f.room_id != ROOM_WASTELAND:
                return False
            y = st_f.samus_y
            if y >= 616 and st_f.samus_x <= 368:
                return True
            if 150 <= y < 608 and not is_morph(st_f.pose):
                hold(sess_s, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_shaft_m")
                continue
            if 240 <= y <= 275 and read_room_tile_type(env, 17, 25) != 0:
                if y >= 263 and f - r17_laid_f > 75 and abs(st_f.samus_x - 408) <= 4:
                    hold(sess_s, 1, "X", reason=f"{label}_r17_b")
                    r17_laid_f = f
                elif f - r17_laid_f <= 75:
                    hold(sess_s, 1, *(("RIGHT",) if st_f.samus_x < 420 else ()), reason=f"{label}_r17_db")
                else:
                    hold(sess_s, 1, "RIGHT" if st_f.samus_x < 408 else "LEFT", reason=f"{label}_r17_p")
                continue
            if y < 200:
                gx = 384
            elif y < 268:
                gx = 408
            elif y < 448 and not ducked:
                gx = 384
            elif y < 480:
                s11 = next((e for e in list_enemies(sess_s) if e.slot == 11), None)
                if not ducked and s11 is not None and s11.y >= y - 12:
                    ducked = True
                gx = 414 if (ducked and s11 is not None and s11.y > 452) else 384
            elif y < 608:
                gx = 384
                keys = ("LEFT",) if st_f.samus_x > gx + 2 else ("RIGHT",) if st_f.samus_x < gx - 2 else ()
                if y >= 570 and st_f.selected_item != 2 and (f % 2 == 0):
                    hold(sess_s, 1, *keys, "SELECT", reason=f"{label}_s9_sel")
                    continue
                hold(sess_s, 1, *keys, reason=f"{label}_shaft")
                continue
            else:
                hold(sess_s, 1, "LEFT", "B", *(("UP",) if is_morph(st_f.pose) else ()), reason=f"{label}_dleft")
                continue
            keys = ("LEFT",) if st_f.samus_x > gx + 2 else ("RIGHT",) if st_f.samus_x < gx - 2 else ()
            hold(sess_s, 1, *keys, reason=f"{label}_shaft")
        return sess_s.state.samus_y >= 616

    snap_sh = env.em.get_state()
    best_sh_w = 0
    best_sh_e = -1
    try:
        for pw in (0, 18, 36, 54, 72, 90):
            env.em.set_state(snap_sh)
            env.data.update_ram()
            rp_s = RolloutSession(env)
            if _run_kzan_shaft(rp_s, pw) and rp_s.state.health > best_sh_e:
                best_sh_e = rp_s.state.health
                best_sh_w = pw
                if best_sh_e >= session.state.health - 85:
                    break
    finally:
        env.em.set_state(snap_sh)
        env.data.update_ram()
    _run_kzan_shaft(session, best_sh_w, log=True)
    check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
    print(f"[{label}] after shaft (pw={best_sh_w}) xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)

    # 6. Stand, open green door r38 c17 with 1 Super, sprint into 0xB62B Metal Pirates!
    for f in range(24):
        st = session.state
        if not is_morph(st.pose) and st.pose not in (39, 40, 61, 62):
            break
        hold(session, 1, *(("LEFT", "B") if st.samus_x > 312 else ()), *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_dstand")
    if read_room_tile_type(env, 38, 17) != 0:
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s0 = session.state.super_missiles
        for f in range(45):
            st = session.state
            if st.super_missiles < s0 and read_room_tile_type(env, 38, 17) == 0:
                break
            if st.super_missiles < s0:
                hold(session, 1, "LEFT", "B", reason=f"{label}_dsuper_wait")
                continue
            move = ("LEFT", "B") if st.samus_x > 308 else (("LEFT",) if not st.facing_left else ())
            if st.facing_left and st.samus_y >= 612:
                hold(session, 1, *move, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_dsuper")
            else:
                hold(session, 1, *move, reason=f"{label}_dland")
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_dbeam")
    return beam_door_exit(
        session, ROOM_METAL_PIRATES, "LEFT", label=label,
        shoot_y=(608, 668), keep_y=646, allowed_rooms=(ROOM_WASTELAND, ROOM_METAL_PIRATES),
    )


# --- Heat-aware Metal Pirates (0xB62B -> 0xB482): 0-ammo 0-E Speed Echoes + Super/Spazer fallback ---

def _mp_hit_within_hell(env: Any, seq: list[Any], horizon: int) -> bool:
    """True iff Samus takes a pirate/laser hit (single-frame drop >= 10 HP, ignoring 1-HP heat ticks)."""
    snap = env.em.get_state()
    try:
        prev_e = read_wram_u16(env, 0x09C2)
        for f in range(horizon):
            env.step(seq[min(f, len(seq) - 1)])
            cur_e = read_wram_u16(env, 0x09C2)
            if cur_e == 0 or (prev_e - cur_e) >= 10:
                return True
            prev_e = cur_e
        return False
    finally:
        env.em.set_state(snap)


def _mp_charge_hell(env: Any, d: int, walk_until: int = 0, pre_walk: int = 0, max_frames: int = 190) -> list[Any] | None:
    """Heat-aware Speed Booster charge & crouch store in Metal Pirates Room."""
    from super_metroid.combat import metal_pirates as mp

    snap = env.em.get_state()
    side = "LEFT" if d < 0 else "RIGHT"
    out: list[Any] = []
    queued: list[Any] = []
    still, x_prev = 0, -1
    prev_e = read_wram_u16(env, 0x09C2)
    try:
        for _ in range(max_frames):
            if mp._speed_phase(env) >= 4 and mp._grounded(env):
                a = snes_action("DOWN", "B")
                env.step(a)
                out.append(a)
                cur_e = read_wram_u16(env, 0x09C2)
                if cur_e == 0 or (prev_e - cur_e) >= 10:
                    return None
                if read_wram_u16(env, mp._ADDR_SHINE_TIMER):
                    return out
                prev_e = cur_e
                continue
            extra = ("Y",) if read_wram_u16(env, mp._ADDR_SELECTED) else ()
            if queued:
                a = queued.pop(0)
            elif not mp._grounded(env):
                a = snes_action(side, *extra)
            elif pre_walk > 0:
                pre_walk -= 1
                a = snes_action(side, *extra)
            else:
                a = snes_action(side, "B", *extra)
                sx = read_wram_u16(env, mp._ADDR_SAMUS_X)
                ahead = any(0 < (p["x"] - sx) * d < 140 for p in mp._pirates(env))
                if ahead and _mp_hit_within_hell(env, [a], 28):
                    run = snes_action(side, "B")
                    for move in ([snes_action(side, "B", "X")], [snes_action(side, "B", "A")] * 10):
                        for k in range(24, -1, -4):
                            seq = [run] * k + move + [run]
                            if not _mp_hit_within_hell(env, seq, 34):
                                queued = seq[:-1]
                                break
                        if queued:
                            break
                    if queued:
                        a = queued.pop(0)
                if not queued and mp._speed_phase(env) < walk_until:
                    slow = snes_action(side, *extra)
                    if mp._counter_after(env, slow) == mp._counter_after(env, a):
                        a = slow
            env.step(a)
            out.append(a)
            cur_e = read_wram_u16(env, 0x09C2)
            if cur_e == 0 or (prev_e - cur_e) >= 10:
                return None
            prev_e = cur_e
            x = read_wram_u16(env, mp._ADDR_SAMUS_X)
            still = still + 1 if (x == x_prev and mp._grounded(env)) else 0
            x_prev = x
            if still >= 4:
                return None
        return None
    finally:
        env.em.set_state(snap)


def _mp_echo_probe_hell(env: Any, job: tuple[list[Any], tuple[int, int, int, int, int]]) -> tuple[int, int] | None:
    """Worker: frames to a hitless (heat-tolerant!) Speed Echo pirate kill."""
    from super_metroid.combat import metal_pirates as mp

    charge, plan = job
    prev_e = read_wram_u16(env, 0x09C2)
    for a in charge:
        env.step(a)
        cur_e = read_wram_u16(env, 0x09C2)
        if cur_e == 0 or (prev_e - cur_e) >= 10:
            return None
        prev_e = cur_e
    seq = mp._spark_actions(mp._face_left(env), *plan)
    alive0 = mp._alive(env)
    kills = 0
    seen = gone = crashed = False
    for f in range(len(seq) + 220):
        env.step(seq[f] if f < len(seq) else snes_action())
        cur_e = read_wram_u16(env, 0x09C2)
        if cur_e == 0 or (prev_e - cur_e) >= 10:
            return None
        prev_e = cur_e
        now = mp._alive(env)
        if len(now) < len(alive0):
            kills += len(alive0) - len(now)
            alive0 = now
        crashed = crashed or read_wram_u16(env, mp._ADDR_MOVE_HANDLER) == mp._CRASH
        seen = seen or mp._echoes_out(env)
        gone = gone or (seen and not mp._echoes_out(env))
        if gone and mp._grounded(env):
            if kills > 0:
                return (len(charge) + f + 1, kills)
            return None
        if f > len(seq) + 20 and not crashed:
            break
    return None


def _mp_laser_dodge_hell(env: Any, horizon: int = 16, *, check_contact: bool = False, hold_charge: bool = True) -> tuple[tuple[str, ...], int] | None:
    """Heat-aware Metal Pirates laser/contact dodge (ignores 1-HP/3f heat ticks, only dodges real >=15 HP hits)."""
    from super_metroid.combat import metal_pirates as mp

    has_proj = any(read_wram_u16(env, mp._ADDR_EPROJ_ID + slot * 2) not in (0, *mp._EPROJ_DROPS) for slot in range(18))
    near_pirate = False
    if check_contact and not has_proj:
        sx = read_wram_u16(env, 0x0AF6)
        near_pirate = any(
            abs(p["x"] - sx) <= 145 and (p["ai"] not in mp._GUARD or abs(p["x"] - sx) <= 75)
            for p in mp._pirates(env)
        )
    if not has_proj and not near_pirate:
        return None
    snap = env.em.get_state()
    base_btns: tuple[str, ...] = ("X",) if hold_charge else ()
    probe_h = 16 if has_proj else horizon
    eval_h = 16 if has_proj else 42
    try:
        act_base = snes_action(*base_btns)
        prev_e = read_wram_u16(env, 0x09C2)
        hit_dmg = 0
        for _ in range(probe_h):
            env.step(act_base)
            cur_e = read_wram_u16(env, 0x09C2)
            if prev_e - cur_e >= 10:
                hit_dmg += prev_e - cur_e
            prev_e = cur_e
        if hit_dmg == 0:
            return None
        candidates: list[tuple[tuple[str, ...], int]] = (
            [(("DOWN", *base_btns), 12), (("A", *base_btns), 10), (("A", *base_btns), 16)]
            if has_proj
            else [
                (("DOWN", *base_btns), 14), (("RIGHT", "B", "A", *base_btns), 14),
                (("RIGHT", "A", *base_btns), 16), (("RIGHT", "B"), 16), (("A", *base_btns), 12),
            ]
        )
        best: tuple[int, tuple[str, ...], int] | None = None
        for btns, dur in candidates:
            env.em.set_state(snap)
            act = snes_action(*btns)
            pe = read_wram_u16(env, 0x09C2)
            dmg = 0
            for i in range(eval_h):
                env.step(act if i < dur else act_base)
                ce = read_wram_u16(env, 0x09C2)
                if pe - ce >= 10:
                    dmg += pe - ce
                pe = ce
            if dmg == 0:
                return btns, dur
            if dmg < hit_dmg and (best is None or dmg < best[0]):
                best = (dmg, btns, dur)
        return (best[1], best[2]) if best is not None else None
    finally:
        env.em.set_state(snap)


def play_sn_metal_pirates_to_plowerhouse(
    session: ControllerSession,
    *,
    target_s: int = 20,
    exit_dir: str = "WEST",
) -> SuperMetroidState:
    """Act 4.2f: Metal Pirates Room (0xB62B -> 0xB482) — 0-ammo 0-E Speed Echo kills + drop sweep!"""
    from super_metroid.combat import metal_pirates as mp

    label = "sn_rbo_metal_pirates"
    require_room(session, ROOM_METAL_PIRATES, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # If entered from WEST door (0xB482, on raised ledge x~48 y~139), drop cleanly onto arena floor first!
    if session.state.samus_x < 120 and session.state.samus_y < 170:
        for _ in range(70):
            st_w = session.state
            if st_w.samus_x >= 136 and st_w.samus_y >= 184 and st_w.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_west_drop")

    # 1. Try heat-aware 0-ammo 0-energy Speed Echo kills first (4,096 dmg one-shot per pirate!).
    if session.state.equipped_items & 0x2000:
        for round_idx in range(3):
            pirates = mp._pirates(env)
            if not pirates:
                break
            charges: list[list[Any]] = []
            for d in (-1, 1):
                for wu, pw in mp._CHARGE_VARIANTS:
                    c = _mp_charge_hell(env, d, wu, pw)
                    if c is not None and all(mp._key(c) != mp._key(x) for x in charges):
                        charges.append(c)
            jobs = []
            for c in charges:
                fl = mp._face_after(env, c)
                jobs += [(c, p) for p in mp._SPARK_GRID if not (p[1] and (p[0] < 0) == fl)]
            if not jobs:
                break
            res = race_map(session, _mp_echo_probe_hell, jobs)
            # Prefer double-kills first, then fastest clean single kill!
            ranked = sorted(
                ((-r[1], r[0], i) for i, r in enumerate(res) if r is not None),
                key=lambda t: (t[0], t[1]),
            )
            if not ranked:
                break
            neg_k, kf, idx = ranked[0]
            spark_dt = 0
            # Clean lookahead (0 RAM writes): test top winning plans + short shinespark crouch delays (dt=0..18f)
            # to roll 5-6/6 BigE (+100..+120 HP) drops on BOTH rounds so Plowerhouse always clears with margin!
            snap_r = env.em.get_state()
            n_pirates0 = len(pirates)
            best_drop_score = (-1, -1, -9999, -9999, -9999)
            try:
                for cand_neg_k, cand_kf, cand_idx in ranked[:18]:
                    if cand_neg_k != neg_k or cand_kf > kf + 70:
                        continue
                    c_chg, c_pln = jobs[cand_idx]
                    c_fl = mp._face_after(env, c_chg)
                    # Snapshot right after c_chg so testing dt=0..36 only steps the ~85f spark+wait!
                    env.em.set_state(snap_r)
                    env.data.update_ram()
                    p_pre = RolloutSession(env)
                    for a in c_chg:
                        p_pre.step(a, "sim_c")
                    snap_post_chg = env.em.get_state()
                    s_acts = mp._spark_actions(c_fl, *c_pln)
                    idle_act = snes_action()
                    max_dt_r = 24 if n_pirates0 >= 2 else 36
                    for dt_try in range(0, max_dt_r):
                        env.em.set_state(snap_post_chg)
                        env.data.update_ram()
                        p_sim = RolloutSession(env)
                        hit = False
                        for _ in range(dt_try):
                            p_sim.step(idle_act, "sim_dt")
                            if p_sim.state.invincibility_timer > 0 or p_sim.state.health <= 0:
                                hit = True
                                break
                        if hit:
                            continue
                        for a in s_acts:
                            p_sim.step(a, "sim_e")
                            if p_sim.state.invincibility_timer > 0 or p_sim.state.health <= 0:
                                hit = True
                                break
                        if hit:
                            continue
                        mp._echo_wait(env, lambda a: p_sim.step(a, "sim_w"))
                        if p_sim.state.health <= 0 or len(mp._pirates(env)) > n_pirates0 + neg_k:
                            continue
                        for _ in range(34):
                            if mp._grounded(env):
                                break
                            hold(p_sim, 1, reason="sim_l")
                        for _ in range(8):
                            if len(mp._live_drops(env)) >= 6:
                                break
                            hold(p_sim, 1, reason="sim_d")
                        if p_sim.state.health <= 0 or p_sim.state.invincibility_timer > 0:
                            continue
                        rem_p_sim = mp._pirates(env)
                        # On Round 1 (pirate alive), stay on west half (x<=325) so Grapple & R2 Echo stay open!
                        if exit_dir == "WEST" and rem_p_sim and p_sim.state.samus_x > 325:
                            continue
                        ds_sim = mp._live_drops(env)
                        n_bige = sum(1 for d in ds_sim if d[0] == 4)
                        n_sme = sum(1 for d in ds_sim if d[0] == 0)
                        n_sup = sum(1 for d in ds_sim if d[0] == 10)
                        est_e = p_sim.state.health + 20 * n_bige + 5 * n_sme
                        est_s = p_sim.state.super_missiles + n_sup
                        if rem_p_sim:
                            # Round 1: maximize Supers while keeping E >= 115 for R2 + in-room CF#2!
                            sc = (
                                1 if est_e >= 120 else 0,
                                1 if est_e >= 110 else 0,
                                min(est_s, target_s),
                                est_e,
                                -(cand_kf + dt_try),
                            )
                        else:
                            # Final round: maximize Supers while keeping E >= 88 for in-room CF#2!
                            sc = (
                                1 if (est_e >= 90 and est_s >= 10) else 0,
                                1 if (est_e >= 82 and est_s >= 10) else 0,
                                min(est_s, target_s),
                                est_e,
                                -(cand_kf + dt_try),
                            )
                        if sc > best_drop_score:
                            best_drop_score = sc
                            kf, idx, spark_dt = cand_kf + dt_try, cand_idx, dt_try
                        if rem_p_sim:
                            if best_drop_score[0] == 1 and best_drop_score[2] >= 14:
                                break
                        else:
                            if best_drop_score[0] == 1 and best_drop_score[2] >= min(20, target_s):
                                break
                    if n_pirates0 >= 2:
                        if best_drop_score[0] == 1 and best_drop_score[2] >= 14:
                            break
                    else:
                        if best_drop_score[0] == 1 and best_drop_score[2] >= min(20, target_s):
                            break
            finally:
                env.em.set_state(snap_r)
                env.data.update_ram()
            charge, plan = jobs[idx]
            est_e_log = best_drop_score[3]
            est_s_log = best_drop_score[2]
            print(f"[{label}] Speed Echo round {round_idx+1}: kills={-neg_k} in {kf}f dt={spark_dt} plan={plan} estE={est_e_log} estS={est_s_log}", flush=True)
            fl = mp._face_after(env, charge)
            for a in list(charge) + ([snes_action()] * spark_dt) + mp._spark_actions(fl, *plan):
                session.step(a, f"{label}_echo_spark")
            # Pre-select Grapple (4) during echo_wait so midair Grapple snatches BigE orbs while falling!
            want_air_g = bool(session.state.equipped_items & 0x4000)
            ew_k = [0]

            def _ew_step(a: Any) -> None:
                ew_k[0] += 1
                if want_air_g and session.state.selected_item != 4 and ew_k[0] % 2 == 0:
                    session.step(snes_action("SELECT"), f"{label}_echo_sel_g")
                else:
                    session.step(a, f"{label}_echo_wait")

            mp._echo_wait(env, _ew_step)
            for lf in range(38):
                if mp._grounded(env):
                    break
                l_btns: list[str] = []
                if want_air_g and not mp._pirates(env):
                    r_air = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                    if r_air and session.state.selected_item == 4:
                        adx = sum(d[1] for d in r_air) // len(r_air)
                        want_r = adx >= session.state.samus_x
                        if (want_r and not session.state.facing_right) or (not want_r and not session.state.facing_left):
                            l_btns.append("RIGHT" if want_r else "LEFT")
                        else:
                            l_btns.append("X")
                    elif session.state.selected_item != 4 and lf % 2 == 0:
                        l_btns.append("SELECT")
                hold(session, 1, *l_btns, reason=f"{label}_echo_land")
            # If Pirate 2 is still alive and drops remain, use a fast 0.05s RolloutSession to pick the
            # highest-HP scoop/Grapple pattern that collects ALL BigE/Super orbs safely before Round 2!
            if mp._pirates(env):
                r1_drops = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                if r1_drops:
                    x_origin = session.state.samus_x
                    rem_px = mp._pirates(env)[0]["x"]
                    back_tx = min(310, x_origin) if x_origin < rem_px else max(555, x_origin)

                    def _exec_r1_scoop(sess_g: Any, mode: str, pre_f: int, hold_a: int) -> None:
                        ds_g = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                        if not ds_g:
                            return
                        avg_dx = sum(d[1] for d in ds_g) // len(ds_g)
                        g_face = "RIGHT" if avg_dx >= sess_g.state.samus_x else "LEFT"
                        ret_face = "LEFT" if g_face == "RIGHT" else "RIGHT"
                        if mode == "jump":
                            if sess_g.state.selected_item != 0:
                                hold(sess_g, 1, "Y", reason="r1_jb")
                            if pre_f > 0:
                                hold(sess_g, pre_f, g_face, "B", reason="r1_jpre")
                            for _ in range(hold_a):
                                hold(sess_g, 1, g_face, "B", "A", reason="r1_jup")
                            for _ in range(58):
                                if mp._grounded(env) and (
                                    (ret_face == "LEFT" and sess_g.state.samus_x <= back_tx)
                                    or (ret_face == "RIGHT" and sess_g.state.samus_x >= back_tx)
                                ):
                                    break
                                hold(sess_g, 1, ret_face, "B", reason="r1_jback")
                        elif mode == "hop":
                            # In-place short-hop horizontal Grapple (0 walking overhead, keeps x~305 for R2 Echo!).
                            if sess_g.state.selected_item != 4:
                                fast_select_weapon(sess_g, 4, label="r1_shg")
                            if (g_face == "RIGHT" and not sess_g.state.facing_right) or (g_face == "LEFT" and not sess_g.state.facing_left):
                                hold(sess_g, 1, g_face, reason="r1_hface")
                            for k in range(pre_f + 6):
                                hold(sess_g, 1, "A", *(("X",) if k >= pre_f else ()), reason="r1_hopg")
                            for j in range(28):
                                cur_ds = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                                if mp._grounded(env) and not cur_ds:
                                    break
                                if j in (8, 17) and cur_ds:
                                    hold(sess_g, 1, reason="r1_hrel")
                                else:
                                    hold(sess_g, 1, *(("X",) if cur_ds else ()), reason="r1_hopgl")
                            for _ in range(14):
                                if mp._grounded(env):
                                    break
                                hold(sess_g, 1, reason="r1_hset")
                        else:
                            if sess_g.state.selected_item != 4:
                                fast_select_weapon(sess_g, 4, label="r1_sg")
                            for _ in range(6):
                                cur_ds = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                                if not cur_ds:
                                    break
                                tgt = max(cur_ds, key=lambda d: (d[0] == 4, -abs(d[1] - sess_g.state.samus_x)))
                                gf = "RIGHT" if tgt[1] >= sess_g.state.samus_x else "LEFT"
                                dy_off = max(20, 179 - tgt[2])
                                tx = (tgt[1] - dy_off - 8 + pre_f) if gf == "RIGHT" else (tgt[1] + dy_off + 8 + pre_f)
                                tx = max(140, min(rem_px - 115, tx)) if x_origin < rem_px else max(rem_px + 115, min(720, tx))
                                for _ in range(18):
                                    if abs(sess_g.state.samus_x - tx) <= 5:
                                        break
                                    hold(sess_g, 1, "RIGHT" if sess_g.state.samus_x < tx else "LEFT", "B", reason="r1_pos")
                                if (gf == "RIGHT" and not sess_g.state.facing_right) or (gf == "LEFT" and not sess_g.state.facing_left):
                                    hold(sess_g, 1, gf, "R", reason="r1_face")
                                else:
                                    hold(sess_g, 1, "R", reason="r1_aim")
                                n0 = len(cur_ds)
                                for j in range(16):
                                    if j == 2 and read_wram_u16(env, 0x0D32) == 0xC4F0:
                                        hold(sess_g, 1, "R", reason="r1_re")
                                    else:
                                        hold(sess_g, 1, "R", "X", reason="r1_gx")
                                    if len([d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]) < n0:
                                        break
                                hold(sess_g, 1, "R", reason="r1_rel")
                            for _ in range(36):
                                if abs(sess_g.state.samus_x - back_tx) <= 6:
                                    break
                                hold(sess_g, 1, "LEFT" if sess_g.state.samus_x > back_tx else "RIGHT", "B", reason="r1_back")

                    snap_g = env.em.get_state()
                    best_g: tuple[tuple[int, int, int, int], tuple[str, int, int]] | None = None
                    cands_g = (
                        [("hop", pf, 0) for pf in (4, 6, 8, 10)]
                        + [("jump", pf, ha) for pf in (6, 10, 14, 18, 22) for ha in (10, 14, 18)]
                        + [("diag", pf, 0) for pf in (-8, 0, 8)]
                    )
                    try:
                        for m_g, pf_g, ha_g in cands_g:
                            env.em.set_state(snap_g)
                            env.data.update_ram()
                            rs_g = RolloutSession(env)
                            _exec_r1_scoop(rs_g, m_g, pf_g, ha_g)
                            if rs_g.state.health <= 0 or rs_g.state.invincibility_timer > 0:
                                continue
                            # Must return safely near back_tx so Round 2 Speed Echo has full runway!
                            rem_ps = mp._pirates(env)
                            safe_p = 1 if (
                                mp._grounded(env)
                                and abs(rs_g.state.samus_x - back_tx) <= 18
                                and (not rem_ps or abs(rem_ps[0]["x"] - rs_g.state.samus_x) >= 165)
                            ) else 0
                            if rs_g.state.health >= 112 and session.state.super_missiles < target_s:
                                sc_g = (safe_p, 1, min(rs_g.state.super_missiles, target_s), rs_g.state.health)
                            else:
                                sc_g = (safe_p, 0, rs_g.state.health, rs_g.state.super_missiles)
                            if best_g is None or sc_g > best_g[0]:
                                best_g = (sc_g, (m_g, pf_g, ha_g))
                    finally:
                        env.em.set_state(snap_g)
                        env.data.update_ram()
                    if best_g is not None:
                        _exec_r1_scoop(session, *best_g[1])
                if session.state.selected_item != 0:
                    hold(session, 2, "Y", reason=f"{label}_r1_beam")
                print(f"[{label}] after r1 grapple xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health} S={session.state.super_missiles}", flush=True)
            else:
                # Round 2 done: switch back to Beam and pick the fastest high-HP deterministic sweep through
                # ALL remaining BigE/Super orbs (zero beam overhead, ~0.2s rollout -> leaves E>=105..112!).
                for _ in range(4):
                    if session.state.selected_item == 0:
                        break
                    hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_r2_beam")
                if any(d[0] in (4, 0, 10) for d in mp._live_drops(env)):
                    snap_sw = env.em.get_state()
                    best_sw: tuple[tuple[int, int, int, int], tuple[int, int]] | None = None
                    try:
                        for trig in (16, 22, 30, 40, 52):
                            for hold_a in (4, 6, 8, 10, 12):
                                env.em.set_state(snap_sw)
                                env.data.update_ram()
                                p_sw = RolloutSession(env)
                                j_rem = 0
                                f_sw = 0
                                for f_sw in range(62):
                                    ds_sw = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                                    if not ds_sw:
                                        break
                                    tgt = max(ds_sw, key=lambda d: d[1])
                                    dx = tgt[1] - p_sw.state.samus_x
                                    dir_b = "RIGHT" if dx > 10 else "LEFT"
                                    if j_rem == 0 and p_sw.state.vertical_direction == 0 and abs(dx) <= trig and tgt[2] <= 172:
                                        j_rem = hold_a
                                    btns_sw = [dir_b, "B"] + (["A"] if j_rem > 0 else [])
                                    if j_rem > 0:
                                        j_rem -= 1
                                    hold(p_sw, 1, *btns_sw, reason="sim_sw")
                                # Finish landing while running LEFT+B so we score the true exit-ready HP & x!
                                for _ in range(28):
                                    if mp._grounded(env) and p_sw.state.samus_y >= 180:
                                        break
                                    hold(p_sw, 1, "LEFT", "B", reason="sim_sw_l")
                                    f_sw += 1
                                # Score R2 scoop: maximize Supers while keeping E >= 76 for in-room CF#2!
                                sc_sw = (
                                    1 if (p_sw.state.health >= 76 and p_sw.state.super_missiles >= 10) else 0,
                                    1 if p_sw.state.health >= 76 else 0,
                                    min(p_sw.state.super_missiles, target_s),
                                    p_sw.state.health,
                                    -f_sw,
                                )
                                if best_sw is None or sc_sw > best_sw[0]:
                                    best_sw = (sc_sw, (trig, hold_a))
                    finally:
                        env.em.set_state(snap_sw)
                        env.data.update_ram()
                    if best_sw is not None:
                        trig, hold_a = best_sw[1]
                        j_rem = 0
                        for _ in range(62):
                            ds_sw = [d for d in mp._live_drops(env) if d[0] in (4, 0, 10)]
                            if not ds_sw:
                                break
                            tgt = max(ds_sw, key=lambda d: d[1])
                            dx = tgt[1] - session.state.samus_x
                            dir_b = "RIGHT" if dx > 10 else "LEFT"
                            if j_rem == 0 and session.state.vertical_direction == 0 and abs(dx) <= trig and tgt[2] <= 172:
                                j_rem = hold_a
                            btns_sw = [dir_b, "B"] + (["A"] if j_rem > 0 else [])
                            if j_rem > 0:
                                j_rem -= 1
                            hold(session, 1, *btns_sw, reason=f"{label}_r2_scoop")
                        for _ in range(28):
                            if mp._grounded(env) and session.state.samus_y >= 180:
                                break
                            hold(session, 1, "LEFT", "B", reason=f"{label}_r2_scoop_land")
                print(f"[{label}] after r2 scoop xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health} S={session.state.super_missiles}", flush=True)

    # 2. Heat-aware Super + Charged Spazer fallback if any pirate remains alive.
    if mp._pirates(env):
        from super_metroid.routes.controller_common import CROUCH_POSES

        for _ in range(60):
            if session.state.samus_y >= 171 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_drop_floor")
        super_cd = 0
        for _ in range(1800):
            pirates = mp._pirates(env)
            if not pirates:
                break
            st = session.state
            if st.health <= 0:
                raise RuntimeError(f"{label}: Samus died fighting Metal Pirates")
            if super_cd > 0:
                super_cd -= 1
            target = max(pirates, key=lambda p: p["x"])
            dx = target["x"] - st.samus_x
            dist = abs(dx)
            want_left = dx < 0
            facing = (st.facing_left and want_left) or (st.facing_right and not want_left)
            guarded = target["ai"] in mp._GUARD
            if st.super_missiles >= 2:
                if st.selected_item != 2:
                    fast_select_weapon(session, 2, label=f"{label}_sel_s")
                    continue
                if (
                    facing
                    and st.vertical_direction == 0
                    and st.pose not in CROUCH_POSES
                    and super_cd == 0
                    and dist <= 220
                    and (not guarded or any(2 <= t <= 38 for t in mp._window_times(target)))
                    and mp._super_shot_hits(env, horizon=38)
                ):
                    hold(session, 1, "X", reason=f"{label}_fire_s")
                    super_cd = 16
                    continue
                dodge = _mp_laser_dodge_hell(env, horizon=20, check_contact=True, hold_charge=False) if st.vertical_direction == 0 else None
                if dodge is not None:
                    btns, dur = dodge
                    for _ in range(dur):
                        if not mp._pirates(env):
                            break
                        hold(session, 1, *btns, reason=f"{label}_s_dodge")
                elif st.pose in CROUCH_POSES:
                    hold(session, 1, "UP", reason=f"{label}_stand")
                elif not facing and st.vertical_direction == 0:
                    hold(session, 1, "LEFT" if want_left else "RIGHT", reason=f"{label}_turn")
                elif dist > 120:
                    hold(session, 1, "LEFT" if want_left else "RIGHT", "B", reason=f"{label}_app")
                elif dist < 90 and st.samus_x < 710:
                    hold(session, 1, "RIGHT" if want_left else "LEFT", "B", reason=f"{label}_back")
                else:
                    hold(session, 1, reason=f"{label}_swait")
            else:
                if st.selected_item != 0:
                    hold(session, 1, "Y", reason=f"{label}_beam")
                    continue
                dodge = _mp_laser_dodge_hell(env, horizon=16, check_contact=True, hold_charge=True) if st.vertical_direction == 0 else None
                if dodge is not None:
                    btns, dur = dodge
                    for _ in range(dur):
                        if not mp._pirates(env):
                            break
                        hold(session, 1, *btns, reason=f"{label}_b_dodge")
                elif st.pose in CROUCH_POSES:
                    hold(session, 1, "UP", "X", reason=f"{label}_stand_c")
                elif (
                    st.facing_left
                    and dx < 0
                    and read_wram_u16(env, mp._ADDR_CHARGE) >= mp._CHARGE_READY
                    and st.vertical_direction == 0
                    and (not guarded or any(4 <= t <= 44 for t in mp._window_times(target)))
                    and mp._spazer_shot_hits(env, horizon=44)
                ):
                    hold(session, 1, reason=f"{label}_fire_sp")
                elif dx < 0 and not st.facing_left and st.vertical_direction == 0:
                    hold(session, 1, "LEFT", reason=f"{label}_face_l")
                elif dx < 0 and dist > 150:
                    hold(session, 1, "LEFT", "B", "X", reason=f"{label}_app_c")
                elif dx < 0 and dist < 95 and st.samus_x < 710:
                    hold(session, 1, "RIGHT", "X", reason=f"{label}_back_c")
                else:
                    hold(session, 1, "X", reason=f"{label}_chg")

    # 2b. Cast CF #2 right on the empty Metal Pirates floor whenever E < 175 (or < 320 on return) -> exit at full max_E + 200R!
    st_cf = session.state
    cf_e_cap = 320 if exit_dir == "EAST" else 175
    if (
        not mp._pirates(env)
        and st_cf.health < cf_e_cap
        and st_cf.reserve_health == 0
        and _has_cf_ammo(st_cf)
    ):
        ensure_beam_ready(session, label=label)
        play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=1800, label=f"{label}_cf2")
        stand_fully(session, label=f"{label}_cf2_stand")
        ensure_beam_ready(session, label=label)
        # Top off Supers post-CF2 (1 fast Speed Echo cycle -> S>=12) so 14_ln_farming_in pre_s can fill M->98!
        if (
            exit_dir == "WEST"
            and session.state.max_super_missiles >= 20
            and session.state.super_missiles < 12
            and session.state.health >= 820
        ):
            _mp_bige_topoff_in_room(session, target_s=12, min_e=760, label=f"{label}_post_s")
            for _ in range(50):
                st_l = session.state
                if st_l.vertical_direction == 0 and st_l.samus_y >= 178:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_post_s_land")
            ensure_beam_ready(session, label=label)

    if exit_dir == "EAST":
        return session.state

    # 3. Fast full-speed sprint + midair Wave-Beam door exit west into 0xB482 Plowerhouse (~60f / -20 HP!).
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_ex_beam")

    def _run_fast_mp_exit(sess_e: Any, jx: int, ha: int) -> bool:
        j_rem = 0
        jumped = False
        shot_cd = 0
        for f_e in range(155):
            st_c = sess_e.state
            if st_c.health <= 0:
                return False
            if st_c.room_id == ROOM_PLOWERHOUSE or st_c.door_transition or st_c.game_state != 8:
                return True
            if shot_cd > 0:
                shot_cd -= 1
            if not jumped and st_c.samus_x <= jx and st_c.vertical_direction == 0:
                j_rem = ha
                jumped = True
            btns_e = ["LEFT", "B"]
            if j_rem > 0:
                btns_e.append("A")
                j_rem -= 1
            elif st_c.samus_x <= 135 and st_c.samus_y >= 170 and st_c.vertical_direction == 0:
                btns_e.append("A")
            # Fire Wave Beam early at blue door cap while sprinting west (Wave oscillates vertically and hits door!).
            cap_val = read_room_tile_type(env, 7, 1)
            if cap_val != 0 and st_c.samus_x <= 290 and shot_cd == 0:
                btns_e.append("X")
                shot_cd = 10
            hold(sess_e, 1, *btns_e, reason="mp_fast_ex")
        return False

    snap_ex = env.em.get_state()
    best_ex: tuple[tuple[int, int], tuple[int, int]] | None = None
    try:
        for jx in (200, 185, 170, 155, 140, 125):
            for ha in (10, 14, 18, 22, 26):
                env.em.set_state(snap_ex)
                env.data.update_ram()
                rs_e = RolloutSession(env)
                if _run_fast_mp_exit(rs_e, jx, ha):
                    sc_e = (rs_e.state.health, -rs_e.frame)
                    if best_ex is None or sc_e > best_ex[0]:
                        best_ex = (sc_e, (jx, ha))
    finally:
        env.em.set_state(snap_ex)
        env.data.update_ram()
    if best_ex is not None:
        jx_b, ha_b = best_ex[1]
        if _run_fast_mp_exit(session, jx_b, ha_b):
            return wait_ordinary_room(session, ROOM_PLOWERHOUSE, settle_frames=320, label=f"{label}_fast_ex")

    rm_w = read_wram_u16(env, 0x07A5)
    cap = 0x10002 + 2 * (7 * rm_w + 1)
    st_ex = session.state
    ex_pts = [(st_ex.samus_x, st_ex.samus_y)]
    if st_ex.samus_x > 250:
        ex_pts.append((220, 187))
    ex_pts.extend(((104, 150), (24, 139)))
    ex_spec = BeamSpec(
        room=ROOM_METAL_PIRATES,
        guide=tuple(ex_pts),
        chords=with_pumps(("-", "L", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal="door",
        goal_x=(0, 40),
        goal_y=(96, 162),
        chunk=3,
        width=220,
        tube=140.0,
        speed_weight=20.0,
        energy_weight=3.0,
        max_damage=max(120, st_ex.health + 120),
        max_frames=280,
        watch=_WATCH_IFRAMES + ((cap, 0x1000), (0x0CCE, 1), (ADDR_SPEED_COUNTER, 256)),
        reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (ex_spec,), ROOM_PLOWERHOUSE, label=f"{label}_ex", keep=4)
    except (RuntimeError, TimeoutError):
        return mp._exit_to_plowerhouse(session, label)


def play_sn_plowerhouse_to_ln_farming(session: ControllerSession) -> SuperMetroidState:
    """Act 4.2g: Plowerhouse Room westbound (0xB482 -> 0xB37A) over upper islands ONLY (exact mirror of eastbound!)."""
    label = "sn_rbo_plowerhouse_west"
    require_room(session, ROOM_PLOWERHOUSE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    rm_w = read_wram_u16(env, 0x07A5)
    cap = 0x10002 + 2 * (6 * rm_w + 1)
    chords = with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "L+B+X", "L+B+A+X", "L+X", "L+A+X", "A"))

    # Leg 1: Exact mirror of eastbound l1 — east sill -> west side of Island 2 (c20..24, x=323..383, ~150f / -50 E!).
    st = session.state
    l1 = BeamSpec(
        room=ROOM_PLOWERHOUSE,
        guide=((st.samus_x, st.samus_y), (658, 120), (568, 148), (478, 122), (373, 130), (333, 130)),
        chords=chords,
        goal_x=(323, 383),
        goal_y=(95, 162),
        chunk=3,
        width=260,
        tube=115.0,
        speed_weight=28.0,
        energy_weight=6.0,
        max_damage=min(52, max(46, st.health - 55)),
        max_frames=170,
        watch=_WATCH_IFRAMES,
    )
    try:
        _sn_beam(session, l1, label=f"{label}_l1")
    except TimeoutError:
        _sn_beam(
            session,
            replace(l1, width=300, tube=125.0, max_damage=min(92, max(62, st.health - 24)), max_frames=200),
            label=f"{label}_l1_fb",
        )

    # Leg 2: Island 2 -> Island 3 -> shoot west blue door cap (r6 c1) -> LN Farming (0xB37A)!
    # NOTE: omit reward=((cap,...)) so beam never prematurely stops at x~168 to shoot the door into diving Holtz!
    st2 = session.state
    spec2 = BeamSpec(
        room=ROOM_PLOWERHOUSE,
        guide=((st2.samus_x, st2.samus_y), (273, 122), (203, 148), (113, 120), (50, 138), (20, 139)),
        chords=chords,
        goal="door",
        goal_x=(0, 48),
        goal_y=(88, 162),
        chunk=3,
        width=280,
        tube=125.0,
        speed_weight=24.0,
        energy_weight=6.0,
        max_damage=min(48, max(44, st2.health - 20)) if st2.health >= 70 else max(46, st2.health - 1),
        max_frames=185,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 0, 60.0),),
    )
    try:
        return _sn_door_leg(session, (spec2,), ROOM_LN_FARMING, label=f"{label}_l2", keep=4)
    except (RuntimeError, TimeoutError):
        return _sn_door_leg(
            session,
            (
                replace(
                    spec2,
                    width=300,
                    tube=130.0,
                    energy_weight=1.5,
                    max_damage=max(60, st2.health - 1),
                    max_frames=280,
                    reward=((cap, 0x1000, 0, 80.0),),
                ),
            ),
            ROOM_LN_FARMING,
            label=f"{label}_l2_fb",
            keep=4,
        )


def _scan_ln_farm_drops(env: Any) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for slot in range(18):
        if read_wram_u16(env, 0x1997 + 2 * slot) != 0xF345:
            continue
        px = read_wram_u16(env, 0x1A4B + 2 * slot)
        py = read_wram_u16(env, 0x1A93 + 2 * slot)
        il = read_wram_u16(env, 0x1B47 + 2 * slot)
        if 0xEDA3 <= il <= 0xEDB8:
            kind = "BIG_E"
        elif 0xEDDD <= il <= 0xEDEA:
            kind = "S"
        elif 0xEDEB <= il <= 0xEE00:
            kind = "PB"
        elif 0xED8D <= il <= 0xEDA2:
            kind = "SM_E"
        elif 0xEDB9 <= il <= 0xEDDC:
            kind = "M"
        else:
            continue
        out.append((kind, px, py))
    return out


def _ln_farm_sweep_once(session: ControllerSession, *, want_kinds: tuple[str, ...], label: str) -> None:
    """Blast all 11 LN Farming enemies (5x 99.6%-PB + 6x BigE/Super) with 1 PB on c34..35 and sweep drops!"""
    env = session.env
    st = session.state
    if st.samus_y > 140 or not (540 <= st.samus_x <= 580):
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((st.samus_x, st.samus_y), (650, 124), (556, 123)),
                chords=with_pumps(_BASE_MOTION),
                goal_x=(542, 574),
                goal_y=(108, 134),
                goal_grounded=True,
                chunk=3,
                width=160,
                tube=100.0,
                speed_weight=14.0,
                energy_weight=2.0,
                max_damage=120,
                max_frames=180,
                watch=_WATCH_IFRAMES,
            ),
            label=f"{label}_to_pillar",
        )
    if session.state.power_bombs < 1:
        # Kill the pillar Zeela/Metaree (0xDABF, 30 HP, 99.6% PB drop!) with Wave+Spazer to seed PB >= 1!
        from super_metroid.combat.enemies.scan import list_enemies

        ensure_beam_ready(session, label=label)
        for f_pb in range(90):
            if session.state.power_bombs >= 1:
                break
            pb_drops = [d for d in _scan_ln_farm_drops(env) if d[0] == "PB" and 500 <= d[1] <= 610]
            if pb_drops:
                dx = pb_drops[0][1]
                st_p = session.state
                if abs(st_p.samus_x - dx) <= 6:
                    hold(session, 1, reason=f"{label}_seed_wait")
                else:
                    hold(session, 1, "LEFT" if st_p.samus_x > dx else "RIGHT", reason=f"{label}_seed_grab")
                continue
            cands = [e for e in list_enemies(session) if e.enemy_id == 0xDABF and 500 <= e.x <= 610]
            if not cands:
                break
            tgt = min(cands, key=lambda e: abs(e.x - session.state.samus_x))
            st_p = session.state
            want_l = tgt.x <= st_p.samus_x
            btns_p: list[str] = []
            if want_l and not st_p.facing_left:
                btns_p.append("LEFT")
            elif not want_l and st_p.facing_left:
                btns_p.append("RIGHT")
            else:
                if abs(tgt.y - st_p.samus_y) >= 12 and tgt.y > st_p.samus_y:
                    btns_p.append("L")
                if f_pb % 3 == 0:
                    btns_p.append("X")
            hold(session, 1, *btns_p, reason=f"{label}_seed_shoot")
        if session.state.power_bombs < 1:
            return
    place_power_bomb(session, label=f"{label}_pb")
    hold(session, 155, reason=f"{label}_fuse")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    drops = [d for d in _scan_ln_farm_drops(env) if d[0] in want_kinds and 310 <= d[1] <= 690]
    pts = sorted({(px, min(py, 219)) for _, px, py in drops}, key=lambda p: abs(p[0] - session.state.samus_x))
    for idx, (dx, dy) in enumerate(pts[:6]):
        if not any(abs(px - dx) <= 32 for _, px, _ in _scan_ln_farm_drops(env)):
            continue
        s = session.state
        if s.health <= 40:
            break
        try:
            _sn_beam(
                session,
                BeamSpec(
                    room=ROOM_LN_FARMING,
                    guide=((s.samus_x, s.samus_y), (dx, dy)),
                    chords=with_pumps(_BASE_MOTION),
                    goal_x=(dx - 16, dx + 16),
                    goal_y=(dy - 14, dy + 14),
                    chunk=3,
                    width=140,
                    tube=140.0,
                    speed_weight=14.0,
                    energy_weight=2.0,
                    max_damage=70,
                    max_frames=110,
                ),
                label=f"{label}_drop{idx}",
            )
        except TimeoutError:
            continue
    # Return back up onto c34..35 pillar cleanly.
    s = session.state
    if s.samus_y > 140 or not (538 <= s.samus_x <= 582):
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((s.samus_x, s.samus_y), (556, 123)),
                chords=with_pumps(_BASE_MOTION),
                goal_x=(538, 582),
                goal_y=(105, 136),
                goal_grounded=True,
                chunk=3,
                width=160,
                tube=150.0,
                speed_weight=14.0,
                energy_weight=2.0,
                max_damage=100,
                max_frames=160,
            ),
            label=f"{label}_back_pillar",
        )


def _bounce_east_door_ln_farm(session: ControllerSession, label: str) -> None:
    """Exit east into Plowerhouse (0xB482) and immediately re-enter LN Farming (0xB37A) to respawn all 11 enemies!"""
    st = session.state
    if st.samus_x >= 700 and st.samus_y <= 165:
        beam_door_exit(
            session, ROOM_PLOWERHOUSE, "RIGHT", label=f"{label}_out_e",
            shoot_y=(96, 158), keep_y=139, allowed_rooms=(ROOM_LN_FARMING, ROOM_PLOWERHOUSE),
        )
    else:
        _sn_door_leg(
            session,
            (BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((st.samus_x, st.samus_y), (660, 124), (745, 139)),
                chords=with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X")),
                goal="door",
                goal_x=(720, 768),
                goal_y=(90, 162),
                chunk=3,
                width=140,
                tube=100.0,
                speed_weight=16.0,
                energy_weight=2.0,
                max_damage=90,
                max_frames=160,
            ),),
            ROOM_PLOWERHOUSE,
            label=f"{label}_out_e",
            keep=4,
        )
    # Immediately shoot and re-enter west door of 0xB482 back into 0xB37A!
    ensure_beam_ready(session, label=label)
    for k in range(300):
        if session.state.room_id == ROOM_LN_FARMING and session.state.game_state == 8 and not session.state.door_transition:
            break
        hold(session, 1, "LEFT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_reenter")
    ensure_beam_ready(session, label=label)


def play_sn_ln_farming_to_ridley(
    session: ControllerSession,
    *,
    target_e: int = 560,
    target_s: int = 15,
    target_pb: int = 1,
    need_reserve: bool = True,
) -> SuperMetroidState:
    """Act 4.2h: LN Farming Room (0xB37A -> 0xB32E) — CF #2 on safe east sill + fast c39 Super/PB top-off + 1-Super Gadora!"""
    from super_metroid.routes.skills.beam import live_drops

    label = "sn_rbo_ln_farming_to_ridley"
    require_room(session, ROOM_LN_FARMING, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    def _c39_topoff_pre_ridley(
        want_s: int,
        want_pb: int,
        min_e: int,
        tag: str,
        *,
        want_m: int = 0,
        max_k: int = 1800,
    ) -> None:
        for _ in range(18):
            if session.state.pose not in (135, 136, 137, 138):
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 632 else "LEFT", reason=f"{label}_{tag}_kb")
        st_c39 = session.state
        if not (625 <= st_c39.samus_x <= 639 and 158 <= st_c39.samus_y <= 176 and st_c39.vertical_direction == 0):
            c39_guide = (
                ((st_c39.samus_x, st_c39.samus_y), (680, 128), (632, 171))
                if st_c39.samus_x > 645
                else ((st_c39.samus_x, st_c39.samus_y), (600, 128), (632, 171))
            )
            c39_chords = (
                _WEST_PUMP_CHORDS + ("R", "R+A")
                if st_c39.samus_x > 645
                else _EAST_PUMP_CHORDS + ("L", "L+A")
            )
            c39_spec = BeamSpec(
                room=ROOM_LN_FARMING,
                guide=c39_guide,
                chords=c39_chords,
                goal_x=(625, 639),
                goal_y=(158, 176),
                goal_grounded=True,
                chunk=2,
                width=160,
                tube=130.0,
                speed_weight=20.0,
                energy_weight=3.0,
                max_damage=65,
                max_frames=120,
                watch=_WATCH_IFRAMES,
            )
            try:
                _sn_beam(session, c39_spec, label=f"{label}_{tag}_c39")
            except TimeoutError:
                _sn_beam(
                    session,
                    replace(c39_spec, width=220, tube=165.0, energy_weight=1.5, max_damage=135, max_frames=180),
                    label=f"{label}_{tag}_c39_fb",
                )
        for _ in range(12):
            if 630 <= session.state.samus_x <= 634:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 632 else "LEFT", reason=f"{label}_{tag}_al")
        skip_until: dict[tuple[int, int], int] = {}
        for k in range(max_k):
            st_z = check_alive_and_room(session, (ROOM_LN_FARMING,), label=label)
            eff_min_e = min_e if st_z.power_bombs >= want_pb else max(min_e, 215)
            if st_z.samus_y > 180 or (st_z.health + st_z.reserve_health) < eff_min_e:
                break
            if st_z.missiles >= want_m and st_z.super_missiles >= want_s and st_z.power_bombs >= want_pb:
                break
            ram = env.get_ram()
            hp5 = int(ram[0x0F78 + 5 * 0x40 + 20]) | (int(ram[0x0F78 + 5 * 0x40 + 21]) << 8)
            x5 = int(ram[0x0F78 + 5 * 0x40 + 2]) | (int(ram[0x0F78 + 5 * 0x40 + 3]) << 8)
            y5 = int(ram[0x0F78 + 5 * 0x40 + 6]) | (int(ram[0x0F78 + 5 * 0x40 + 7]) << 8)
            frz5 = int(ram[0x0F78 + 5 * 0x40 + 0x26]) | (int(ram[0x0F78 + 5 * 0x40 + 0x27]) << 8)
            hp6 = int(ram[0x0F78 + 6 * 0x40 + 20]) | (int(ram[0x0F78 + 6 * 0x40 + 21]) << 8)
            x6 = int(ram[0x0F78 + 6 * 0x40 + 2]) | (int(ram[0x0F78 + 6 * 0x40 + 3]) << 8)
            y6 = int(ram[0x0F78 + 6 * 0x40 + 6]) | (int(ram[0x0F78 + 6 * 0x40 + 7]) << 8)
            frz6 = int(ram[0x0F78 + 6 * 0x40 + 0x26]) | (int(ram[0x0F78 + 6 * 0x40 + 0x27]) << 8)
            hp1 = int(ram[0x0F78 + 1 * 0x40 + 20]) | (int(ram[0x0F78 + 1 * 0x40 + 21]) << 8)
            x1 = int(ram[0x0F78 + 1 * 0x40 + 2]) | (int(ram[0x0F78 + 1 * 0x40 + 3]) << 8)
            y1 = int(ram[0x0F78 + 1 * 0x40 + 6]) | (int(ram[0x0F78 + 1 * 0x40 + 7]) << 8)
            drops = [
                d
                for d in _drop_kinds_with_size(ram)
                if 572 <= d[1] <= 730
                and skip_until.get((d[1], d[2]), -1) <= k
                and (
                    (d[0] == "M" and st_z.missiles < st_z.max_missiles)
                    or (d[0] == "S" and st_z.super_missiles < st_z.max_super_missiles)
                    or (d[0] == "PB" and st_z.power_bombs < st_z.max_power_bombs)
                    or (d[0] == "bE" and st_z.health <= st_z.max_health - 12)
                    or (
                        d[0] == "sE"
                        and st_z.health <= st_z.max_health - 4
                        and abs(d[1] - st_z.samus_x) <= 18
                        and abs(d[2] - st_z.samus_y) <= 22
                    )
                )
            ]
            danger = (hp5 > 0 and frz5 == 0 and y5 <= 192) or (hp6 > 0 and frz6 == 0 and y6 <= 192)
            safe_refill = (
                not danger
                and (hp5 == 0 or frz5 > 0 or y5 > 218)
                and (hp6 == 0 or frz6 > 0 or y6 > 218)
            )
            if safe_refill and st_z.reserve_health >= 50 and st_z.health <= st_z.max_health - 200:
                play_manual_reserve_refill(session, label=f"{label}_{tag}_refill")
                continue
            if drops and not danger:
                _kind, dx, dy = min(drops, key=lambda d: abs(d[1] - st_z.samus_x))
                if abs(dx - st_z.samus_x) <= 18 and abs(dy - st_z.samus_y) <= 22:
                    hold(session, 2, "LEFT" if dx < st_z.samus_x else "RIGHT", reason=f"{label}_{tag}_touch")
                    continue
                wd = "LEFT" if dx < st_z.samus_x else "RIGHT"
                cand_aims: tuple[tuple[str, ...], ...] = (
                    (("R",), (), ("L",)) if dy < 158 else (((), ("L",), ("R",)) if dy <= 180 else (("L",), (), ("R",)))
                )
                snap_gr = env.em.get_state()
                best_gr_acts: list[Any] | None = None
                try:
                    for ab in cand_aims:
                        env.em.set_state(snap_gr)
                        env.data.update_ram()
                        rs_gr = RecordingRolloutSession(env)
                        e_gr0 = rs_gr.state.health
                        m_gr0 = rs_gr.state.missiles
                        s_gr0 = rs_gr.state.super_missiles
                        pb_gr0 = rs_gr.state.power_bombs
                        fast_select_weapon(rs_gr, 4, label="gr_s")
                        for _ in range(8):
                            s_t = rs_gr.state
                            if (s_t.facing_left if wd == "LEFT" else s_t.facing_right) and s_t.pose not in (37, 38):
                                break
                            hold(rs_gr, 1, wd, reason="gr_f")
                        if not any(
                            d[0] == _kind and abs(d[1] - dx) <= 16 and abs(d[2] - dy) <= 16
                            for d in _drop_kinds_with_size(env.get_ram())
                        ):
                            hold(rs_gr, 1, "Y", reason="gr_b0")
                            best_gr_acts = list(rs_gr.actions)
                            break
                        if ab:
                            hold(rs_gr, 2, *ab, reason="gr_a")
                        got_ab = False
                        for j in range(18):
                            if j == 2 and read_wram_u16(env, 0x0D32) == 0xC4F0:
                                hold(rs_gr, 1, *ab, reason="gr_re")
                            else:
                                hold(rs_gr, 1, *ab, "X", reason="gr_x")
                            st_g = rs_gr.state
                            if st_g.health <= e_gr0 - 15:
                                break
                            if (
                                (_kind == "M" and st_g.missiles > m_gr0)
                                or (_kind == "S" and st_g.super_missiles > s_gr0)
                                or (_kind == "PB" and st_g.power_bombs > pb_gr0)
                                or (_kind == "bE" and st_g.health > e_gr0 + 4)
                                or (_kind == "sE" and st_g.health > e_gr0)
                            ):
                                got_ab = True
                                break
                        if got_ab:
                            hold(rs_gr, 1, "Y", reason="gr_b")
                            best_gr_acts = list(rs_gr.actions)
                            break
                finally:
                    env.em.set_state(snap_gr)
                    env.data.update_ram()
                if best_gr_acts is not None:
                    for act in best_gr_acts:
                        session.step(act, f"{label}_{tag}_gr_win")
                else:
                    skip_until[(dx, dy)] = k + 60
                continue
            if not danger and st_z.vertical_direction == 0 and (st_z.samus_x < 627 or st_z.samus_x > 637):
                hold(session, 1, "RIGHT" if st_z.samus_x < 632 else "LEFT", reason=f"{label}_{tag}_rec")
                continue
            need_g = st_z.missiles < want_m or st_z.super_missiles < want_s
            td5 = "LEFT" if x5 < st_z.samus_x else "RIGHT"
            td6 = "LEFT" if x6 < st_z.samus_x else "RIGHT"
            target: tuple[int, str, int, bool] | None = None
            unfrz_cands: list[tuple[int, int, str, int]] = []
            if hp5 > 0 and frz5 == 0 and y5 <= 190:
                unfrz_cands.append((abs(x5 - st_z.samus_x) + abs(y5 - st_z.samus_y), y5, td5, 5))
            if hp6 > 0 and frz6 == 0 and y6 <= 190:
                unfrz_cands.append((abs(x6 - st_z.samus_x) + abs(y6 - st_z.samus_y), y6, td6, 6))
            if unfrz_cands:
                _, ty_u, td_u, sl_u = min(unfrz_cands)
                target = (ty_u, td_u, sl_u, False)
            elif need_g and hp5 > 0 and frz5 > 0:
                target = (y5, td5, 5, True)
            elif need_g and hp6 > 0 and frz6 > 0:
                target = (y6, td6, 6, True)
            elif hp1 > 0 and st_z.power_bombs < want_pb and x1 >= 572 and 140 <= y1 <= 192:
                target = (y1, "LEFT" if x1 < st_z.samus_x else "RIGHT", 1, False)
            if target is not None:
                ty, td, slot_i, is_frz = target
                if not (st_z.facing_left if td == "LEFT" else st_z.facing_right) or st_z.pose in (37, 38):
                    hold(session, 1, td, reason=f"{label}_{tag}_t")
                else:
                    ab = ("R",) if ty < 156 else (("L",) if ty >= 182 else ())
                    if slot_i in (5, 6) and is_frz:
                        aims_try = (ab,) + tuple(a for a in ((), ("R",), ("L",), ("DOWN",), ("UP",)) if a != ab)
                        want_k = tuple(
                            x
                            for x, cond in (
                                ("M", st_z.missiles < want_m),
                                ("S", st_z.super_missiles < want_s),
                                ("PB", st_z.power_bombs < want_pb),
                            )
                            if cond
                        )
                        fb_k = ("bE",) if st_z.health <= st_z.max_health - 15 else ()
                        picked = None
                        rare_k = tuple(x for x in ("M", "PB") if x in want_k)
                        if rare_k and st_z.super_missiles < want_s:
                            p_m = _pick_kill_aim_dt(
                                env,
                                enemy_slot=slot_i,
                                want_kinds=rare_k,
                                aims=aims_try,
                                max_dt=16,
                                watch_frames=52,
                            )
                            if p_m is not None and p_m[1] >= 0:
                                picked = p_m
                        if picked is None:
                            picked = _pick_kill_aim_dt(
                                env,
                                enemy_slot=slot_i,
                                want_kinds=want_k,
                                fallback_kinds=fb_k,
                                aims=aims_try,
                                max_dt=(26 if st_z.super_missiles >= want_s else 18),
                                watch_frames=52,
                            )
                        if picked is not None:
                            ab_hit, dt_pick = picked
                            if dt_pick >= 0:
                                if dt_pick:
                                    hold(session, dt_pick, *ab_hit, reason=f"{label}_{tag}_dt")
                                hold(session, 1, *ab_hit, "X", reason=f"{label}_{tag}_sx")
                                hold(session, 3, *ab_hit, reason=f"{label}_{tag}_sf")
                                if "DOWN" in ab_hit:
                                    hold(session, 1, "UP", reason=f"{label}_{tag}_su")
                                continue
                            # Hitting aim found, but no want_k drop in next 24f (or static RNG): kill now to cycle next Gamet!
                            if read_wram_u16(env, 0x0CCC) == 0:
                                hold(session, 1, *ab_hit, "X", reason=f"{label}_{tag}_sk")
                                hold(session, 3, *ab_hit, reason=f"{label}_{tag}_skf")
                                if "DOWN" in ab_hit:
                                    hold(session, 1, "UP", reason=f"{label}_{tag}_su")
                            else:
                                hold(session, 1, *ab_hit, reason=f"{label}_{tag}_skcd")
                                if "DOWN" in ab_hit:
                                    hold(session, 1, "UP", reason=f"{label}_{tag}_su")
                            continue
                        hold(session, 4, *ab, reason=f"{label}_{tag}_dtw")
                        continue
                    if read_wram_u16(env, 0x0CCC) == 0:
                        hold(session, 1, *ab, "X", reason=f"{label}_{tag}_s")
                        if not is_frz and slot_i in (5, 6):
                            hold(session, 3, *ab, reason=f"{label}_{tag}_frw")
                    else:
                        hold(session, 1, *ab, reason=f"{label}_{tag}_cd")
            else:
                hold(session, 1, reason=f"{label}_{tag}_w")
        ensure_beam_ready(session, label=label)
        st_f = session.state
        print(
            f"[{label}_{tag}] E={st_f.health}/{st_f.max_health} R={st_f.reserve_health} "
            f"M={st_f.missiles} S={st_f.super_missiles} PB={st_f.power_bombs}",
            flush=True,
        )

    def _c34_grab_2pb_pre(want_pb: int, min_e: int, tag: str, *, max_grab: int = 2) -> None:
        ensure_beam_ready(session, label=label)
        if session.state.samus_x >= 690:
            for _ in range(10):
                if session.state.samus_x <= 713:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_sl")
            if not session.state.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_fl")
            hold(session, 1, "X", reason=f"{label}_{tag}_s1")
            hold(session, 11, reason=f"{label}_{tag}_w1")
            hold(session, 4, "LEFT", "B", reason=f"{label}_{tag}_w1m")
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_{tag}_s2")
        if not (542 <= session.state.samus_x <= 576 and 112 <= session.state.samus_y <= 132):
            c34_spec = BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((session.state.samus_x, session.state.samus_y), (656, 120), (558, 123)),
                chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "R+A")),
                goal_x=(544, 574),
                goal_y=(108, 132),
                goal_grounded=True,
                chunk=2,
                width=160,
                tube=130.0,
                speed_weight=20.0,
                energy_weight=3.0,
                max_damage=60,
                max_frames=120,
                watch=_WATCH_IFRAMES,
            )
            try:
                _sn_beam(session, c34_spec, label=f"{label}_{tag}_c34")
            except TimeoutError:
                _sn_beam(
                    session,
                    replace(c34_spec, width=200, tube=150.0, energy_weight=2.0, max_damage=110, max_frames=150),
                    label=f"{label}_{tag}_c34_fb",
                )
        pb_cap = min(want_pb, session.state.power_bombs + max_grab)
        last_kill_k = -999
        prev_alive = 2
        for k in range(210):
            st_c = check_alive_and_room(session, (ROOM_LN_FARMING,), label=label)
            if st_c.samus_y > 140 or st_c.health < min_e or st_c.power_bombs >= pb_cap:
                break
            ram = env.get_ram()
            x0 = int(ram[0x0F7A]) | (int(ram[0x0F7B]) << 8)
            y0 = int(ram[0x0F7E]) | (int(ram[0x0F7F]) << 8)
            hp0 = int(ram[0x0F8C]) | (int(ram[0x0F8D]) << 8)
            x1 = int(ram[0x0FBA]) | (int(ram[0x0FBB]) << 8)
            y1 = int(ram[0x0FBE]) | (int(ram[0x0FBF]) << 8)
            hp1 = int(ram[0x0FCC]) | (int(ram[0x0FCD]) << 8)
            cur_alive = (1 if hp0 > 0 else 0) + (1 if hp1 > 0 else 0)
            if cur_alive < prev_alive:
                last_kill_k = k
            prev_alive = cur_alive
            pb_drops = [d for d in _drop_kinds_with_size(ram) if d[0] == "PB" and 526 <= d[1] <= 594 and d[2] <= 156]
            if hp0 == 0 and (max_grab < 2 or hp1 == 0) and not pb_drops and k >= max(10, last_kill_k + 38):
                break
            if pb_drops:
                _, dx, _dy = min(pb_drops, key=lambda d: abs(d[1] - st_c.samus_x))
                tx = max(552, min(570, dx))
                if abs(st_c.samus_x - tx) > 2:
                    hold(session, 1, "LEFT" if tx < st_c.samus_x else "RIGHT", reason=f"{label}_{tag}_gpb")
                else:
                    hold(session, 1, "DOWN", reason=f"{label}_{tag}_cpb")
                continue
            sova = (x1, y1) if (max_grab >= 2 and hp1 > 0 and y1 <= 156) else ((x0, y0) if (hp0 > 0 and y0 <= 156) else None)
            if sova is not None:
                sx, _sy = sova
                if sx >= 566 and st_c.samus_x > 558:
                    hold(session, 1, "LEFT", reason=f"{label}_{tag}_sp_l")
                elif sx <= 552 and st_c.samus_x < 562:
                    hold(session, 1, "RIGHT", reason=f"{label}_{tag}_sp_r")
                else:
                    td = "LEFT" if sx < st_c.samus_x else "RIGHT"
                    if not (st_c.facing_left if td == "LEFT" else st_c.facing_right) or st_c.pose in (37, 38):
                        hold(session, 1, td, reason=f"{label}_{tag}_ft")
                    elif read_wram_u16(env, 0x0CCC) == 0:
                        hold(session, 1, "L", "X", reason=f"{label}_{tag}_sh")
                    else:
                        hold(session, 1, "L", reason=f"{label}_{tag}_cd")
                continue
            if st_c.samus_x < 554:
                hold(session, 1, "RIGHT", reason=f"{label}_{tag}_mc")
            elif st_c.samus_x > 560:
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_mc")
            else:
                hold(session, 1, reason=f"{label}_{tag}_wt")
        stand_fully(session, label=f"{label}_{tag}_st")
        ensure_beam_ready(session, label=label)

    def _hop_east_sill_pre(tag: str) -> None:
        s_r = session.state
        if 708 <= s_r.samus_x <= 730 and 126 <= s_r.samus_y <= 146 and s_r.vertical_direction == 0:
            return
        spec_s = BeamSpec(
            room=ROOM_LN_FARMING,
            guide=((s_r.samus_x, s_r.samus_y), (665, 118), (722, 139)),
            chords=_EAST_PUMP_CHORDS + ("L", "L+A", "A"),
            goal_x=(710, 730),
            goal_y=(126, 146),
            goal_grounded=True,
            chunk=2,
            width=200,
            tube=135.0,
            speed_weight=22.0,
            energy_weight=4.5,
            max_damage=40,
            max_frames=120,
            watch=_WATCH_IFRAMES,
        )
        try:
            _sn_beam(session, spec_s, label=f"{label}_sill_{tag}")
        except TimeoutError:
            _sn_beam(
                session,
                replace(spec_s, goal_x=(706, 736), width=220, tube=155.0, energy_weight=2.5, max_damage=95, max_frames=160),
                label=f"{label}_sill_{tag}_fb",
            )

    def _fast_bounce_east(tag: str) -> None:
        _hop_east_sill_pre(tag)
        ensure_beam_ready(session, label=label)
        for k in range(300):
            if session.state.room_id == ROOM_PLOWERHOUSE and session.state.game_state == 8 and not session.state.door_transition:
                break
            hold(session, 1, "RIGHT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_{tag}_out")
        ensure_beam_ready(session, label=label)
        for k in range(300):
            if session.state.room_id == ROOM_LN_FARMING and session.state.game_state == 8 and not session.state.door_transition:
                break
            hold(session, 1, "LEFT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_{tag}_in")
        ensure_beam_ready(session, label=label)

    def _cast_cf_on_east_sill(tag: str) -> None:
        # Stand cleanly on safe east sill 716<=x<=728 (clear of Alcoon fireballs AND west of x=742 east door)!
        if is_morph(session.state.pose):
            stand_fully(session, label=f"{label}_{tag}_unm")
        for _ in range(60):
            s_l = session.state
            if 716 <= s_l.samus_x <= 728 and s_l.velocity_x == 0 and s_l.momentum_x == 0 and s_l.vertical_direction == 0:
                break
            d_l = ("RIGHT",) if s_l.samus_x < 716 else (("LEFT",) if s_l.samus_x > 728 else ())
            hold(session, 1, *d_l, reason=f"{label}_{tag}_ledge_r")
        if session.state.reserve_health > 0:
            play_manual_reserve_refill(session, label=f"{label}_{tag}_empty_r")
        play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=3600, label=f"{label}_{tag}")

    # 1. Ensure Ridley-ready ammo + full 999/999 + 200R heal on safe east sill before crossing west!
    st = session.state
    did_local_cf = False
    if (
        _has_cf_ammo(st)
        and (st.health < target_e or (need_reserve and st.reserve_health < 180 and st.max_reserve_health > 0))
        and st.health <= 210
    ):
        _cast_cf_on_east_sill("cf2a")
        stand_fully(session, label=f"{label}_cf2a_stand")
        ensure_beam_ready(session, label=label)
        did_local_cf = True

    # 1b. If not yet Ridley-ready (E >= 900, R >= 180, S >= 10, PB >= 1) after CF #2 in Metal Pirates:
    #     farm PB -> 12 on c34 (2 PB/bounce; starting from PB=3 only needs 5 bounces!), then farm c39 S -> 20
    #     (and M -> 92), then cast CF #3 right on the safe east sill -> E=991/999 R=200/200 M>=75 S=10 PB>=1!
    if (
        session.state.super_missiles < 10
        or session.state.power_bombs < target_pb
        or session.state.health < 900
    ):
        want_cf_s = min(20, session.state.max_super_missiles)
        want_cf_m = min(90, session.state.max_missiles)
        want_cf_pb = min(12, session.state.max_power_bombs)
        just_bounced = False
        # Farm S->20 and M->90 FIRST on c39 (proven task-323: M=90, S=20, PB=11 at E=214!),
        # then pack PB->13..15 on c34 before CF #3 -> Ridley enters E~840, R=200, M=80, S=9, PB=2..4!
        if not did_local_cf and session.state.health >= 560 and (
            session.state.super_missiles < want_cf_s or session.state.missiles < want_cf_m
        ):
            if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 180:
                play_manual_reserve_refill(session, label=f"{label}_pre_s_ref")
            _c39_topoff_pre_ridley(
                want_cf_s,
                want_cf_pb,
                min_e=155,
                tag="pre_s",
                want_m=want_cf_m,
                max_k=3800,
            )
            if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 200:
                play_manual_reserve_refill(session, label=f"{label}_post_s_ref")
        want_c34_pb = min(16, session.state.max_power_bombs) if session.state.super_missiles >= want_cf_s else want_cf_pb
        did_c34 = False
        for pb_pass in range(9):
            if session.state.power_bombs >= want_c34_pb:
                break
            if session.state.power_bombs >= want_cf_pb and session.state.health < 195 and session.state.reserve_health == 0:
                break
            if session.state.health < 240 and session.state.reserve_health >= 100:
                play_manual_reserve_refill(session, label=f"{label}_pb{pb_pass}_ref")
            if session.state.health < 105 and session.state.reserve_health == 0:
                break
            if pb_pass > 0 or did_local_cf or not just_bounced:
                _fast_bounce_east(f"pb{pb_pass}")
                did_local_cf = False
            just_bounced = False
            _c34_grab_2pb_pre(want_c34_pb, 85, f"pb{pb_pass}", max_grab=2)
            did_c34 = True
        # Only chase extra Missiles if M<90 and surplus HP remains.
        if (
            session.state.power_bombs >= want_cf_pb
            and session.state.super_missiles >= want_cf_s
            and session.state.missiles < want_cf_m
            and session.state.health >= 230
            and session.state.reserve_health == 0
        ):
            _fast_bounce_east("post_pb")
            _c39_topoff_pre_ridley(
                want_cf_s,
                want_cf_pb,
                min_e=155,
                tag="post_pb_m",
                want_m=want_cf_m,
                max_k=1800,
            )
        if (
            did_c34
            and (session.state.power_bombs < want_cf_pb or session.state.super_missiles < want_cf_s)
            and (session.state.health >= 175 or session.state.reserve_health >= 50)
        ):
            # Fresh room bounce straight to c39 (33f!) where Sova #1 drops the 12th PB while farming S->20!
            _fast_bounce_east("c39_pb")
        if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 200:
            # Refill Reserve on the safe east sill BEFORE jumping onto c39 so c39 runs uninterrupted!
            play_manual_reserve_refill(session, label=f"{label}_pre_c39_ref")
        for c_i in range(8):
            if session.state.super_missiles >= want_cf_s and session.state.power_bombs >= want_cf_pb:
                break
            if session.state.health < 240 and session.state.reserve_health >= 100:
                play_manual_reserve_refill(session, label=f"{label}_c39_{c_i}_ref")
            if session.state.health < 160 and session.state.reserve_health == 0:
                break
            _c39_topoff_pre_ridley(
                want_cf_s,
                want_cf_pb,
                min_e=155 if session.state.reserve_health == 0 else 220,
                tag=f"pre_cf3_{c_i}",
                want_m=want_cf_m,
                max_k=2600,
            )
            if session.state.health < 240 and session.state.reserve_health >= 100:
                play_manual_reserve_refill(session, label=f"{label}_c39_{c_i}_ref2")
        if _has_cf_ammo(session.state) and (session.state.health < 900 or session.state.reserve_health < 180):
            s_cf = session.state
            if 542 <= s_cf.samus_x <= 576 and 112 <= s_cf.samus_y <= 132 and s_cf.vertical_direction == 0:
                # Finish any remaining c34 Sova (#0/#1) right here (~6f = 2 HP) so c34 CF #3 is 100% enemy-free!
                for _ in range(36):
                    ram_cf = env.get_ram()
                    hp0 = int(ram_cf[0x0F8C]) | (int(ram_cf[0x0F8D]) << 8)
                    hp1 = int(ram_cf[0x0FCC]) | (int(ram_cf[0x0FCD]) << 8)
                    if hp0 == 0 and hp1 == 0:
                        break
                    sx_s = (int(ram_cf[0x0F7A]) | (int(ram_cf[0x0F7B]) << 8)) if hp0 > 0 else (int(ram_cf[0x0FBA]) | (int(ram_cf[0x0FBB]) << 8))
                    td_s = "LEFT" if sx_s < session.state.samus_x else "RIGHT"
                    if not (session.state.facing_left if td_s == "LEFT" else session.state.facing_right):
                        hold(session, 1, td_s, reason=f"{label}_cf3_cl_t")
                    elif read_wram_u16(env, 0x0CCC) == 0:
                        hold(session, 1, "L", "X", reason=f"{label}_cf3_cl_s")
                    else:
                        hold(session, 1, "L", reason=f"{label}_cf3_cl_cd")
            ram_cf = env.get_ram()
            sova_clear = (
                (int(ram_cf[0x0F8C]) | (int(ram_cf[0x0F8D]) << 8)) == 0
                and (int(ram_cf[0x0FCC]) | (int(ram_cf[0x0FCD]) << 8)) == 0
            )
            s_cf = session.state
            if sova_clear and 542 <= s_cf.samus_x <= 576 and 112 <= s_cf.samus_y <= 132 and s_cf.vertical_direction == 0:
                if s_cf.reserve_health > 0:
                    play_manual_reserve_refill(session, label=f"{label}_cf3_empty_r")
                play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=3600, label=f"{label}_cf3")
            else:
                _hop_east_sill_pre("cf3")
                _cast_cf_on_east_sill("cf3")
            stand_fully(session, label=f"{label}_cf3_stand")
            ensure_beam_ready(session, label=label)
        if session.state.power_bombs < target_pb:
            _fast_bounce_east("postcf_pb")
            _c34_grab_2pb_pre(target_pb, 720, "postcf_pb", max_grab=1)
    print(
        f"[{label}] pre-west E={session.state.health}/{session.state.max_health} R={session.state.reserve_health} "
        f"M={session.state.missiles} S={session.state.super_missiles} PB={session.state.power_bombs}",
        flush=True,
    )

    # 2. Cross pillars west to Ridley Gadora door (x~42, y~134).
    st = session.state
    w_pts = [(st.samus_x, st.samus_y)]
    if st.samus_x > 680:
        w_pts.append((656, 118))
    elif st.samus_x > 585 and st.samus_y > 145:
        w_pts.append((596, 128))
    w_pts.extend(((554, 118), (455, 118), (360, 118), (260, 122), (160, 126), (104, 128), (44, 134)))
    west_spec = BeamSpec(
        room=ROOM_LN_FARMING,
        guide=tuple(w_pts),
        chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal_x=(34, 60),
        goal_y=(96, 162),
        chunk=3,
        width=220,
        tube=105.0,
        speed_weight=20.0,
        energy_weight=2.5,
        max_damage=min(180, max(40, st.health - 20)),
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        max_frames=420,
    )
    try:
        _sn_beam(session, west_spec, label=f"{label}_west")
    except TimeoutError:
        _sn_beam(
            session,
            replace(west_spec, width=260, tube=125.0, energy_weight=1.5, max_damage=min(240, max(60, st.health - 15)), max_frames=480),
            label=f"{label}_west_fb",
        )

    # 3. Position at x~42, 1-Super Gadora kill, and hop cleanly into Ridley's Room (0xB32E)!
    for f in range(55):
        st = session.state
        if 36 <= st.samus_x <= 50 and st.vertical_direction == 0 and st.samus_y <= 156:
            break
        steer = moonwalk_steer(st, 42, tol=5, dash=False)
        sel = ("SELECT",) if st.selected_item != 2 and f % 2 == 0 else ()
        hold(session, 1, *steer, *sel, reason=f"{label}_epos")
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_eface")
    if lng._plm_instr(env, lng._PLM_GADORA_EYE) is not None:
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
        for _ in range(420):
            if lng._plm_instr(env, lng._PLM_GADORA_EYE) is None:
                break
            check_alive_and_room(session, (ROOM_LN_FARMING, ROOM_RIDLEY), label=label)
            body_ip = lng._plm_instr(env, lng._PLM_GADORA_BODY)
            if body_ip in lng._GADORA_OPEN_INSTRS and read_room_tile_type(env, 7, 1) == 0xC:
                snap = env.em.get_state()
                best_jf = None
                try:
                    for jf in (0, 2, 3, 4, 5, 6):
                        env.em.set_state(snap)
                        env.data.update_ram()
                        p = RolloutSession(env)
                        s0 = p.state.super_missiles
                        for k in range(14):
                            if p.state.super_missiles < s0:
                                break
                            hold(p, 1, *(("A",) if k < jf else ()), *(("X",) if k >= max(0, jf - 1) else ()), reason="probe_eye")
                        for _ in range(25):
                            if lng._plm_instr(env, lng._PLM_GADORA_EYE) is None:
                                best_jf = jf
                                break
                            hold(p, 1, reason="probe_hit")
                        if best_jf is not None:
                            break
                finally:
                    env.em.set_state(snap)
                    env.data.update_ram()
                if best_jf is not None:
                    s0 = session.state.super_missiles
                    for k in range(14):
                        if session.state.super_missiles < s0 or lng._plm_instr(env, lng._PLM_GADORA_EYE) is None:
                            break
                        hold(session, 1, *(("A",) if k < best_jf else ()), *(("X",) if k >= max(0, best_jf - 1) else ()), reason=f"{label}_eye")
                    for _ in range(30):
                        if lng._plm_instr(env, lng._PLM_GADORA_EYE) is None:
                            break
                        hold(session, 1, reason=f"{label}_eye_confirm")
                    break
            hold(session, 1, reason=f"{label}_ewait")
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
    for _ in range(160):
        body_ip = lng._plm_instr(env, lng._PLM_GADORA_BODY)
        if body_ip is None or body_ip == 0xC4E9:
            break
        hold(session, 1, "LEFT", reason=f"{label}_eye_die")
    return beam_door_exit(
        session, ROOM_RIDLEY, "LEFT", label=label,
        shoot_y=(96, 152), hop=True, allowed_rooms=(ROOM_LN_FARMING, ROOM_RIDLEY),
    )


# ---------------------------------------------------------------------------
# Batch 3: Boss #1 Ridley (0xB32E) -> Ridley E-Tank (0xB698) -> Single Chamber (0xAD5E)
# ---------------------------------------------------------------------------

_EAST_CHORDS = ("-", "L", "R", "A", "X", "R+B", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")
_EAST_PUMP_CHORDS = with_pumps(_EAST_CHORDS)
_WEST_PUMP_CHORDS = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+A+B", "L+X", "L+B+X", "L+A+X", "L+B+A+X"))
_DASH_CLIMB_10 = ("B", "L+B", "R+B", "B+A", "L+B+A", "R+B+A", "L+A", "R+A", "L", "R")
_DASH_CLIMB_10_PUMP = with_pumps(_DASH_CLIMB_10)
_DASH_CLIMB = ("-", "A", "B", "L+B", "R+B", "B+A", "L+B+A", "R+B+A", "L+A", "R+A", "L", "R")
_DASH_CLIMB_PUMP = with_pumps(_DASH_CLIMB)


def _exit_ridley_left_hijump(session: ControllerSession, label: str) -> SuperMetroidState:
    """Hi-Jump left exit from Ridley's Room (0xB32E -> 0xB698) over the x48..72 acid pit (NO Space Jump!)."""
    from super_metroid.combat import ridley as rmod

    ensure_beam_ready(session, label=label)
    for _ in range(120):
        st = session.state
        if st.room_id == ROOM_RIDLEY_TANK or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RIDLEY_TANK, settle_frames=320, label=label)
        if st.samus_y <= 412:
            break
        hold(session, 1, *rmod._hi_jump_pit_escape(st), reason=f"{label}_pit")
    st = session.state
    cap_l = 0x10002 + 2 * (23 * 16 + 1)
    spec = BeamSpec(
        room=ROOM_RIDLEY,
        guide=((st.samus_x, st.samus_y), (92, 404), (56, 368), (22, 392)),
        chords=_WEST_PUMP_CHORDS,
        goal="door",
        goal_x=(0, 44),
        goal_y=(352, 422),
        chunk=2,
        width=200,
        per_cell=24,
        tube=110.0,
        speed_weight=14.0,
        energy_weight=2.0,
        max_damage=120,
        max_frames=180,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap_l, 0x1000), (0x0CCE, 1)),
        reward=((cap_l, 0x1000, 8, 160.0), (cap_l, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (spec,), ROOM_RIDLEY_TANK, label=f"{label}_left_door", keep=6)
    except TimeoutError:
        return beam_door_exit(
            session, ROOM_RIDLEY_TANK, "LEFT", label=f"{label}_left_fb",
            shoot_y=(355, 420), hop=True, allowed_rooms=(ROOM_RIDLEY, ROOM_RIDLEY_TANK),
        )


def _intro_wave_sba_hell(session: ControllerSession, *, pb_floor: int, label: str) -> None:
    """Cast opening 4-orb Wave SBA (1,200 dmg) with early charge so Samus dodges right before Ridley's 160-HP spawn contact."""
    from super_metroid.combat import ridley as rmod

    env, pb0 = session.env, session.state.power_bombs
    if pb0 <= pb_floor or read_wram_u16(env, 0x09A6) != rmod.BEAM_WAVE_ONLY_MASK:
        return
    fired_f: int | None = None
    for k in range(300):
        st = session.state
        rai = read_wram_u16(env, 0x0FA8)
        cd = read_wram_u16(env, 0x0CCC)
        pcnt = read_wram_u16(env, 0x0CCE)
        if st.power_bombs < pb0 and fired_f is None:
            fired_f = k
        if (
            (fired_f is not None and ((cd == 0 and pcnt == 0 and k >= fired_f + 10) or k >= fired_f + 65 or rai >= rmod.AI_INTRO_MAX))
            or (fired_f is None and rai >= rmod.AI_INTRO_MAX)
        ):
            return
        if fired_f is not None:
            btns: list[str] = ["RIGHT", "B"] if st.samus_x < 138 else (["LEFT"] if st.samus_x > 146 else [])
        else:
            tol = 2 if (st.samus_y < 405 or st.vertical_direction != 0) else 3
            btns = ["LEFT"] if st.samus_x > 104 + tol else (["RIGHT"] if st.samus_x < 104 - tol else [])
            if st.selected_item != 3:
                if k % 2 == 0:
                    btns.append("Y" if st.selected_item > 3 else "SELECT")
            elif k >= 52 or rai >= 0xA389:
                btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_intro_sba")


def _plan_ridley_hell(
    env: Any,
    *,
    super_floor: int = 0,
    missile_floor: int = 0,
    pb_floor: int = 0,
    width: int = 64,
    chunk: int = 10,
    max_chunks: int = 520,
    jobs: int = 6,
    steer: bool = True,
    rom_path: str | None = None,
    wave_sba: bool = False,
    min_kill_e: int = 195,
    allow_partial: bool = False,
) -> list[tuple[str, ...]]:
    """HELL-mode Ridley beam search: Pareto multi-slope (eff_rHP - w*E) avoids 160-HP face-tanks & stalling."""
    import time
    from pathlib import Path
    from retro_harness.fastcore import StateSlots
    from retro_harness.fastcore.pool import get_pool, make_state_slots
    from super_metroid.combat import ridley as rmod
    from super_metroid.dev import common

    t0, start_state = time.time(), env.em.get_state()
    has_plasma = bool(read_wram_u16(env, 0x09A6) & rmod.BEAM_PLASMA_BIT)
    backend = common.state_backend(start_state)
    # Keep DSP enabled on Super Norfair: skip_dsp=True desyncs SPC700 audio phase from stock snes9x over >1100f Ridley fights!
    skip_dsp = False
    n_jobs = max(1, min(jobs, common.rollout_jobs(backend, jobs)))
    resolved_rom = str(Path(rom_path).resolve()) if rom_path else common.env_rom_path(env)
    pool, owned = get_pool(
        (backend, skip_dsp, resolved_rom),
        n_jobs,
        common.SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom),
    )
    slots, best_win, first_kill_step, first_tier0_step = None, None, None, None
    kill_pool: list[tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...], int]] = []
    last_obs: list[tuple[int, ...]] = [rmod._read_ridley_obs(env)]
    chg_eff_w = 13.0 if has_plasma else 4.85
    eff_rhp = lambda obs: rmod._ridley_eff_rhp(obs, chg_eff_w, steer, wave_sba=wave_sba)

    def _bkey(obs: tuple[int, ...]) -> tuple[int, int, int, int, int]:
        c_bin = (
            (obs[10] // 20 if obs[6] == 3 else -1)
            if wave_sba
            else (obs[1] // 32 if obs[12] == 0 else (obs[10] // 15 if obs[6] == 0 else -1))
        )
        return (obs[0] // 16, int(eff_rhp(obs)) // 100, obs[2] // 24, c_bin, 1 if obs[18] > 0 else 0)

    # Multi-slope HELL Pareto quotas: balance damage rate against 20 E/s heat & 160-HP unsuited hits!
    slopes = ((18.0, 0.35), (26.0, 0.40), (40.0, 0.25)) if wave_sba else ((11.0, 0.20), (16.0, 0.35), (24.0, 0.30), (38.0, 0.15))

    try:
        slots, root_node = make_state_slots(start_state, max(2, width), pool=pool) if backend == "snes9x" else (None, start_state)
        frontier: list[tuple[Any, tuple[int, int] | None, tuple[int, ...]]] = [(root_node, None, ())]
        for step_idx in range(1, max_chunks + 1):
            bank, where = step_idx % 2, None if slots is None else slots.path
            tasks = [
                (idx, src_s, last_s, None if slots is None else slots.slot(bank, idx), where, chunk, super_floor, missile_floor, pb_floor, 14, wave_sba)
                for idx, (src_s, last_s, _) in enumerate(frontier)
            ]
            cands = []
            for node_idx, blob, children in pool.map(rmod._ridley_slot_expand, tasks, chunksize=1):
                path = frontier[node_idx][2]
                cur_node = blob if slots is None else slots.slot(bank, node_idx)
                for mid, obs, killed, tail_f, c538, n_pb, n_s, pred_e, min_x in children:
                    new_path = path + (mid,)
                    if killed:
                        tot_f = (len(new_path) - 1) * chunk + tail_f + c538
                        if wave_sba:
                            # Prefer maximum (damage dealt + 24*E) when finishing Wave SBA phase!
                            rk = (0 if obs[2] >= 240 else 1, int(obs[12] - 24 * obs[2]), tot_f, -obs[2])
                        else:
                            # Must survive ~490f death seq (~165 E) + left exit (~25 E) -> rank by post-c538 energy!
                            post_c538_e = obs[2] - (c538 // 3)
                            tier = 0 if post_c538_e >= max(175, min_kill_e) else (1 if post_c538_e >= 145 else 2)
                            rk = (tier, -post_c538_e, tot_f, -obs[2])
                        if best_win is None or rk < best_win[0]:
                            best_win = (rk, new_path, obs, c538, n_pb, n_s, pred_e, min_x)
                        if not wave_sba:
                            entry = (rk, new_path, obs, c538)
                            if len(kill_pool) < 20:
                                kill_pool.append(entry)
                            else:
                                worst_i = max(range(len(kill_pool)), key=lambda i: kill_pool[i][0])
                                if rk < kill_pool[worst_i][0]:
                                    kill_pool[worst_i] = entry
                        if first_kill_step is None:
                            first_kill_step = step_idx
                        if not wave_sba and rk[0] == 0 and first_tier0_step is None:
                            first_tier0_step = step_idx
                    else:
                        cands.append((eff_rhp(obs), cur_node, (mid, chunk), new_path, obs, node_idx))

            have_tier0 = first_tier0_step is not None
            check_now = (
                (wave_sba and first_kill_step is not None and step_idx >= first_kill_step + 4)
                or (not wave_sba and have_tier0 and step_idx >= first_tier0_step + 10)
                or (not wave_sba and not have_tier0 and first_kill_step is not None and step_idx >= first_kill_step + 32 and (step_idx - first_kill_step) % 10 == 2)
                or (not wave_sba and first_kill_step is not None and step_idx >= first_kill_step + 48)
                or not cands
            )
            if best_win is not None and check_now:
                _wrk, win_path, wobs, wc538, wpb, ws, wpe, wmx = best_win
                keep_going = False
                # For real kills, simulate the exact 0xC538->0xC600 death sequence on the top candidates so we NEVER pick an acid-dip death!
                if not wave_sba and kill_pool:
                    best_real: tuple[tuple[int, int, int], list[tuple[str, ...]], tuple[int, ...], int] | None = None
                    seen_p: set[tuple[int, ...]] = set()
                    for _rk, cand_path, cobs, cc538 in sorted(kill_pool, key=lambda x: x[0])[:14]:
                        if cand_path in seen_p:
                            continue
                        seen_p.add(cand_path)
                        rmod._restore_state(env, start_state)
                        cflat: list[tuple[str, ...]] = []
                        for mid in cand_path:
                            cflat.extend(
                                rmod._run_ridley_macro(
                                    env, mid, chunk,
                                    super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=False,
                                )[0]
                            )
                        # Step exact death sequence to ridley_bit_set (Hi-Jump UP into Ridley on 0xC538 for fast grab!).
                        r_live = rmod._live_ram(env)
                        bit_ok = False
                        for _ in range(700):
                            if rmod.ridley_bit_set(env):
                                bit_ok = True
                                break
                            e_now = rmod._ru16(r_live, 0x09C2)
                            if e_now <= 0:
                                break
                            sy_now = rmod._ru16(r_live, 0x0AFA)
                            sx_now = rmod._ru16(r_live, 0x0AF6)
                            ai_now = rmod._ru16(r_live, 0x0FA8)
                            if sy_now > 413:
                                d_e = "RIGHT" if sx_now < 136 else "LEFT"
                                b_d: tuple[str, ...] = (d_e, "A") if int(r_live[0x0B36]) != 2 else (d_e,)
                            elif ai_now == 0xC538:
                                rx_now = rmod._ru16(r_live, 0x0F7A)
                                ry_now = rmod._ru16(r_live, 0x0F7E)
                                d_g = "LEFT" if sx_now > rx_now + 4 else ("RIGHT" if sx_now < rx_now - 4 else None)
                                jump_g = abs(sx_now - rx_now) <= 44 and ry_now < sy_now - 20 and sy_now > 240 and int(r_live[0x0B36]) != 2
                                b_d = ((d_g,) if d_g else ()) + (("A",) if jump_g else ())
                            else:
                                b_d = ()
                            rmod._step_raw(env, b_d)
                            r_live = rmod._live_ram(env)
                        end_e = rmod._ru16(r_live, 0x09C2) if bit_ok else 0
                        end_y = rmod._ru16(r_live, 0x0AFA)
                        real_key = (1 if (bit_ok and end_e >= 25 and end_y <= 413) else 0, end_e, -len(cflat))
                        if best_real is None or real_key > best_real[0]:
                            best_real = (real_key, cflat, cobs, cc538)
                    if best_real is not None and best_real[0][1] >= 22:
                        flat, wobs, wc538 = best_real[1], best_real[2], best_real[3]
                        rmod._restore_state(env, start_state)
                        print(
                            f"[ridley_hell] HELL-KILL at chunk {step_idx} ({len(flat)}f, rHP={wobs[12]}, c538={wc538}f, "
                            f"bit_E={best_real[0][1]}, {time.time()-t0:.1f}s): E={wobs[2]} S={wobs[4]} M={wobs[3]} PB={wobs[5]}",
                            flush=True,
                        )
                        return flat
                    if cands and first_kill_step is not None and step_idx < first_kill_step + 48:
                        # No candidate survived death wait yet: keep expanding frontier rather than returning a dying kill!
                        rmod._restore_state(env, start_state)
                        first_tier0_step = None
                        keep_going = True
                    elif best_real is not None and best_real[0][1] > 0:
                        flat, wobs, wc538 = best_real[1], best_real[2], best_real[3]
                        rmod._restore_state(env, start_state)
                        print(
                            f"[ridley_hell] HELL-KILL at chunk {step_idx} ({len(flat)}f, rHP={wobs[12]}, c538={wc538}f, "
                            f"bit_E={best_real[0][1]}, {time.time()-t0:.1f}s): E={wobs[2]} S={wobs[4]} M={wobs[3]} PB={wobs[5]}",
                            flush=True,
                        )
                        return flat
                if not keep_going:
                    rmod._restore_state(env, start_state)
                    flat = []
                    for mid in win_path:
                        flat.extend(
                            rmod._run_ridley_macro(
                                env, mid, chunk,
                                super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=wave_sba,
                            )[0]
                        )
                    rmod._restore_state(env, start_state)
                    tag = "HELL-SBA" if wave_sba else "HELL-KILL"
                    print(
                        f"[ridley_hell] {tag} at chunk {step_idx} ({len(flat)}f, rHP={wobs[12]}, c538={wc538}f, "
                        f"{time.time()-t0:.1f}s): E={wobs[2]} S={wobs[4]} M={wobs[3]} PB={wobs[5]}",
                        flush=True,
                    )
                    return flat

            if not cands:
                raise RuntimeError(f"ridley_hell: all beam branches died at chunk {step_idx}")

            next_f, next_obs, seen, parent_cnt, picked = [], [], {}, {}, set()
            max_per_parent = 3 if len(frontier) >= 12 else width

            def _take(item: tuple[Any, ...], cap: int) -> bool:
                if len(next_f) >= width or id(item) in picked:
                    return False
                obs, p_idx = item[4], item[5]
                if parent_cnt.get(p_idx, 0) >= max_per_parent:
                    return False
                k = _bkey(obs)
                if seen.get(k, 0) >= cap:
                    return False
                seen[k], parent_cnt[p_idx] = seen.get(k, 0) + 1, parent_cnt.get(p_idx, 0) + 1
                next_f.append((item[1], item[2], item[3]))
                next_obs.append(obs)
                picked.add(id(item))
                return True

            # Allocate Pareto multi-slope quotas so high-DPS hitless lines dominate!
            cum_slots = 0
            for slope_w, frac in slopes:
                cum_slots = min(width, cum_slots + max(6, int(round(width * frac))))
                for item in sorted(
                    cands,
                    key=lambda x, w=slope_w: (
                        x[0] - w * x[4][2] + (600.0 if x[4][1] > 415 else 0.0) + (900.0 if x[4][7] in rmod.GRABBED_POSES else 0.0),
                        -x[4][2],
                    ),
                ):
                    if _take(item, 2) and len(next_f) >= cum_slots:
                        break
            if len(next_f) < width:
                for item in sorted(cands, key=lambda x: (x[0] - 18.0 * x[4][2], -x[4][2])):
                    if _take(item, 3) and len(next_f) >= width:
                        break

            frontier, last_obs = next_f, next_obs
            if step_idx % 45 == 0:
                b = min(next_obs, key=lambda o: o[12] - 16 * o[2])
                lo = min(next_obs, key=lambda o: o[12])
                hi = max(next_obs, key=lambda o: o[2])
                print(
                    f"[ridley_hell] chunk {step_idx:3d} ({step_idx*chunk:4d}f, {time.time()-t0:4.1f}s): "
                    f"best=(rHP={b[12]:5d},E={b[2]:3d}) min_rHP={lo[12]:5d}(E={lo[2]:3d}) "
                    f"max_E={hi[2]:3d}(rHP={hi[12]:5d}) S={b[4]} M={b[3]} PB={b[5]}",
                    flush=True,
                )

        if (wave_sba or allow_partial) and frontier:
            best_idx = min(
                range(len(last_obs)),
                key=lambda i: (
                    1 if (wave_sba and last_obs[i][11] == 2) else 0,
                    eff_rhp(last_obs[i]) - (24.0 if wave_sba else 18.0) * last_obs[i][2],
                ),
            )
            win_path = frontier[best_idx][2]
            rmod._restore_state(env, start_state)
            flat = [
                b for mid in win_path
                for b in rmod._run_ridley_macro(
                    env, mid, chunk,
                    super_floor=super_floor, missile_floor=missile_floor, pb_floor=pb_floor, wave_sba=wave_sba,
                )[0]
            ]
            rmod._restore_state(env, start_state)
            bo = last_obs[best_idx]
            ptag = "SBA" if wave_sba else "P2-STAGE1"
            print(f"[ridley_hell] {ptag} partial at {max_chunks} ({len(flat)}f, rHP={bo[12]}, E={bo[2]} S={bo[4]} M={bo[3]} PB={bo[5]})", flush=True)
            return flat
    finally:
        if slots is not None:
            slots.close()
        if owned and hasattr(pool, "close"):
            pool.close()
            pool.join()
    b = min(last_obs, key=lambda o: o[12] - 16 * o[2])
    raise TimeoutError(f"ridley_hell: beam did not kill Ridley in {max_chunks*chunk}f (best rHP={b[12]}, E={b[2]})")


def play_sn_ridley_boss_to_tank(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3a: Boss #1 Ridley (0xB32E -> 0xB698) under 20 E/s HELL heat -> Hi-Jump left to Ridley E-Tank!"""
    from super_metroid.combat import ridley as rmod

    label = "sn_rbo_ridley_boss"
    require_room(session, ROOM_RIDLEY, label)
    env = session.env
    for _ in range(240):
        if session.state.game_state == 8 and not session.state.door_transition:
            break
        hold(session, 1, reason=f"{label}_settle")
    if rmod.ridley_bit_set(env):
        return _exit_ridley_left_hijump(session, label)

    resolved_rom = env_rom_path(env)
    collected = read_wram_u16(env, 0x09A8)
    can_sba = (collected & rmod.BEAM_WAVE_ONLY_MASK) == rmod.BEAM_WAVE_ONLY_MASK

    # Phase 1: Single 0-hit opening Wave SBA (1,200 dmg during intro) + safe right-side Super volley until E<=698 (zero Reserve cap waste!), then combined Pause -> 0x1007 + Reserve!
    if can_sba and session.state.power_bombs >= 1 and read_wram_u16(env, 0x0FA8) not in rmod.AI_DEATH:
        if read_wram_u16(env, 0x09A6) != rmod.BEAM_WAVE_ONLY_MASK:
            rmod.ensure_wave_only_beams(session, label=label)
        _intro_wave_sba_hell(session, pb_floor=0, label=label)

        # Dump safe Supers from x~158 only while E is above Reserve transfer threshold (else let Phase 2 beam search aim all Supers!).
        e_pause_target = max(480, session.state.max_health - session.state.reserve_health - 1)
        if (
            session.state.super_missiles >= 1
            and session.state.health > e_pause_target
            and read_wram_u16(env, 0x0FA8) not in rmod.AI_DEATH
        ):
            fast_select_weapon(session, 2, label=f"{label}_intro_sel_s")
            for k in range(115):
                st_i = session.state
                rx_i, ry_i = read_wram_u16(env, 0x0F7A), read_wram_u16(env, 0x0F7E)
                if (
                    st_i.super_missiles == 0
                    or (k >= 70 and session.state.reserve_health >= 100 and st_i.health <= e_pause_target)
                    or (abs(st_i.samus_x - rx_i) < 42 and ry_i > 330)
                    or read_wram_u16(env, 0x0FA8) in rmod.AI_DEATH
                ):
                    break
                btns_i: list[str] = []
                if st_i.samus_x < 156:
                    btns_i.append("RIGHT")
                elif not st_i.facing_left:
                    btns_i.append("LEFT")
                else:
                    if ry_i < st_i.samus_y - 35:
                        btns_i.append("R")
                    if read_wram_u16(env, 0x0CCC) == 0 and k % 2 == 0:
                        btns_i.append("X")
                hold(session, 1, *btns_i, reason=f"{label}_intro_s")
            if session.state.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_intro_beam")

        # Phase 1b (proven task-371 2-stage opener!): 800f uninterrupted opening Super+Missile burst drops
        # rHP 16.8k->~8.3k while draining E->~520 so zero-hit pause refills full +180 HP into fresh 160-wide Phase 2!
        sba_pb_floor = max(1, session.state.power_bombs - 1) if session.state.power_bombs >= 2 else 0
        if (
            session.state.power_bombs > sba_pb_floor
            and session.state.health >= 450
            and read_wram_u16(env, 0x0FA8) not in rmod.AI_DEATH
            and read_wram_u16(env, 0x0F8C) > 3600
        ):
            sba_plan = _plan_ridley_hell(
                env,
                super_floor=0,
                missile_floor=min(session.state.missiles, 34 if session.state.missiles >= 78 else 24),
                pb_floor=sba_pb_floor,
                width=96,
                chunk=10,
                max_chunks=83,
                jobs=int(os.environ.get("RETRO_SM_MAX_JOBS", "6")),
                steer=True,
                rom_path=resolved_rom,
                wave_sba=True,
                min_kill_e=220,
            )
            for btns in sba_plan:
                hold(session, 1, *btns, reason=f"{label}_sba")

        # Clean zero-hit pause selector: probe short dodge-then-pause offsets so we get +175..180 HP refill
        # with zero Ridley contact hits during pause/unpause fade!
        if read_wram_u16(env, 0x0FA8) not in rmod.AI_DEATH and read_wram_u16(env, 0x0F8C) > 0:
            need_ref_p1 = session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 120
            if need_ref_p1:
                snap_p1 = env.em.get_state()
                e_orig_p = session.state.health
                best_p1: tuple[int, list[Any]] | None = None
                try:
                    for mode_i in (0, 1, 2):
                        for wait_f in (0, 2, 4, 6, 8, 12, 16, 20, 28):
                            if mode_i > 0 and wait_f == 0:
                                continue
                            env.em.set_state(snap_p1)
                            env.data.update_ram()
                            rs_p = RecordingRolloutSession(env)
                            e_start_p = rs_p.state.health
                            ok_p = True
                            for wf in range(wait_f):
                                st_p = rs_p.state
                                if st_p.health <= max(80, e_start_p - 60):
                                    ok_p = False
                                    break
                                rx_p = read_wram_u16(env, 0x0F7A)
                                if st_p.samus_y > 412:
                                    hold(rs_p, 1, *rmod._hi_jump_pit_escape(st_p), reason="p1p_pit")
                                else:
                                    if mode_i == 0:
                                        d_a = "RIGHT" if (st_p.samus_x >= rx_p and st_p.samus_x < 192) or st_p.samus_x < 84 else "LEFT"
                                        hold(rs_p, 1, d_a, "B", reason="p1p_d0")
                                    elif mode_i == 1:
                                        d_a = "LEFT" if st_p.samus_x > 84 else "RIGHT"
                                        hold(rs_p, 1, d_a, "B", *(("A",) if wf < 8 and st_p.vertical_direction == 0 else ()), reason="p1p_d1")
                                    else:
                                        d_a = "RIGHT" if st_p.samus_x < 192 else "LEFT"
                                        hold(rs_p, 1, d_a, "B", *(("A",) if wf < 8 and st_p.vertical_direction == 0 else ()), reason="p1p_d2")
                            if not ok_p or read_wram_u16(env, 0x0CCC) == 2 or read_wram_u16(env, 0x0CEE) != 0:
                                continue
                            try:
                                st_after = play_manual_reserve_refill(
                                    rs_p,
                                    beams_mask=0x1007,
                                    exact_beams=False,
                                    restore_auto=True,
                                    label=f"{label}_p1p_try",
                                )
                            except RuntimeError:
                                continue
                            if st_after.room_id == ROOM_RIDLEY and st_after.health > 0:
                                sc_p = st_after.health
                                if best_p1 is None or sc_p > best_p1[0]:
                                    best_p1 = (sc_p, list(rs_p.actions))
                                if sc_p >= e_start_p + 175:
                                    break
                        if best_p1 is not None and best_p1[0] >= e_orig_p + 175:
                            break
                finally:
                    env.em.set_state(snap_p1)
                    env.data.update_ram()
                if best_p1 is not None:
                    e_pre = session.state.health
                    for act in best_p1[1]:
                        session.step(act, f"{label}_p1_p2_refill")
                    print(
                        f"[{label}_p1_p2_refill] zero-hit pause selected: E:{e_pre}->{session.state.health}/{session.state.max_health} "
                        f"R:{session.state.reserve_health} beams=0x{session.state.equipped_beams:04X}",
                        flush=True,
                    )
                else:
                    play_manual_reserve_refill(
                        session,
                        beams_mask=0x1007,
                        exact_beams=False,
                        restore_auto=True,
                        label=f"{label}_p1_p2_refill",
                    )
            else:
                rmod.ensure_beams_equipped(session, rmod.BEAM_SPAZER_MASK)
    else:
        rmod.ensure_beams_equipped(session, rmod.BEAM_SPAZER_MASK)

    # Phase 2: Finish Ridley with 0x1007 Wave+Ice+Spazer+Charge + Supers/Missiles using HELL Pareto search!
    # Keep 10 Missiles in reserve for return CF #1 when entering Phase 2 well-stocked (E>=820, S>=10, M>=20)!
    if read_wram_u16(env, 0x0FA8) not in rmod.AI_DEATH:
        if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 150:
            for _ in range(30):
                st_p = session.state
                rx_p, ry_p = read_wram_u16(env, 0x0F7A), read_wram_u16(env, 0x0F7E)
                if st_p.samus_y <= 412 and (abs(st_p.samus_x - rx_p) >= 52 or ry_p <= 310):
                    break
                d_away = "RIGHT" if (st_p.samus_x >= rx_p and st_p.samus_x < 192) or st_p.samus_x < 84 else "LEFT"
                hold(session, 1, d_away, "B", reason=f"{label}_p2_safe")
            play_manual_reserve_refill(session, restore_auto=True, label=f"{label}_p2_refill")
        rhp_p2 = read_wram_u16(env, 0x0F8C)
        if rhp_p2 <= 9500 and session.state.missiles >= 42:
            m_floor = 10
        elif session.state.missiles >= 86 and session.state.health >= 820:
            m_floor = min(18, max(14, session.state.missiles - 74))
        elif session.state.missiles >= 78 and session.state.health >= 860:
            m_floor = 10
        elif (
            session.state.missiles >= 74
            and session.state.health >= 840
            and (session.state.super_missiles >= 9 or rhp_p2 <= 16500)
        ):
            m_floor = min(12, max(2, session.state.missiles - 72))
        elif (
            session.state.missiles >= 30
            and session.state.super_missiles >= 10
            and session.state.health + 4 * (session.state.missiles - 20) >= 895
        ):
            m_floor = 20
        elif (
            session.state.missiles >= 20
            and session.state.super_missiles >= 10
            and session.state.health + 4 * (session.state.missiles - 10) >= 900
        ):
            m_floor = 10
        else:
            m_floor = 0
        min_kill_e = 175 if session.state.reserve_health < 100 else 50
        if read_wram_u16(env, 0x0FA8) not in rmod.AI_DEATH:
            p2_plan = _plan_ridley_hell(
                env,
                super_floor=0,
                missile_floor=m_floor,
                pb_floor=session.state.power_bombs,
                width=160,
                chunk=10,
                max_chunks=320,
                jobs=int(os.environ.get("RETRO_SM_MAX_JOBS", "6")),
                steer=True,
                rom_path=resolved_rom,
                wave_sba=False,
                min_kill_e=min_kill_e,
            )
            for btns in p2_plan:
                hold(session, 1, *btns, reason=f"{label}_fight")

    # Death grab & drops: survive ~460f death animation under 20 E/s heat (manual Reserve refill at 0xC5DA if low!).
    refilled_death = False
    for _ in range(1800):
        st = session.state
        ai = read_wram_u16(env, 0x0FA8)
        if not refilled_death and ai == 0xC5DA and st.health < 180 and st.reserve_health >= 50:
            if st.samus_y <= 412 and st.vertical_direction == 0:
                play_manual_reserve_refill(session, label=f"{label}_death_refill")
                refilled_death = True
                continue
        if rmod.ridley_bit_set(env):
            break
        if st.samus_y > 413:
            hold(session, 1, *rmod._hi_jump_pit_escape(st), reason=f"{label}_death_pit")
            continue
        if ai == 0xC538:
            rx, ry = read_wram_u16(env, 0x0F7A), read_wram_u16(env, 0x0F7E)
            d = "LEFT" if st.samus_x > rx + 4 else ("RIGHT" if st.samus_x < rx - 4 else None)
            jump_g = abs(st.samus_x - rx) <= 44 and ry < st.samus_y - 20 and st.samus_y > 240 and st.vertical_direction != 2
            hold(session, 1, *((d,) if d else ()), *(("A",) if jump_g else ()), reason=f"{label}_death_grab")
        elif ai in rmod.AI_DEATH[1:5]:
            hold(session, 1, reason=f"{label}_death_wait")
        else:
            if st.samus_x > 100 and st.vertical_direction == 0 and st.health >= 160:
                hold(session, 1, "LEFT", "B", reason=f"{label}_stage_west")
            else:
                hold(session, 1, reason=f"{label}_wait_bit")

    if not rmod.ridley_bit_set(env):
        raise RuntimeError(f"{label}: Ridley boss bit not set after fight: {session.state}")

    # Sweep nearby S/PB/M/BigE drops before exiting left into 0xB698 Ridley E-Tank (instant full heal; survives E>=12!).
    # Always allow grabbing a nearby BigE (+20 HP!) when E < 35 so we enter 0xB698 with comfortable HP!
    for f in range(130):
        st = session.state
        all_drops = [d for d in rmod.ridley_drops(env) if d[0] in (10, 6, 8, 4) and 64 <= d[1] <= 204]
        big_e_near = [d for d in all_drops if d[0] == 4 and abs(d[1] - st.samus_x) <= 44]
        if st.health < 28:
            if not big_e_near or st.health < 8:
                break
            drops = big_e_near
        else:
            if st.power_bombs >= 9 and st.super_missiles >= 5 and st.missiles >= 12 and st.health >= 45:
                break
            drops = all_drops
        if not drops:
            if f >= 18:
                break
            hold(session, 1, reason=f"{label}_drop_wait")
            continue
        _, tx, ty = min(
            drops,
            key=lambda d: (
                0 if (d[0] == 4 and st.health < 75) else (1 if d[0] == 10 else (2 if d[0] == 6 else (3 if d[0] == 8 and st.missiles < 14 else 4))),
                abs(d[1] - st.samus_x),
            ),
        )
        dx = max(rmod.FLOOR_LO, min(rmod.FLOOR_HI, tx)) - st.samus_x
        if abs(dx) > 8:
            d = "RIGHT" if dx > 0 else "LEFT"
            hold(session, 1, d, "B", *(("A",) if ty < st.samus_y - 18 and st.vertical_direction == 0 else ()), reason=f"{label}_sweep")
        elif ty < st.samus_y - 10 and st.vertical_direction == 0:
            hold(session, 1, "A", reason=f"{label}_sweep_j")
        else:
            hold(session, 1, reason=f"{label}_sweep_f")

    return _exit_ridley_left_hijump(session, label)


def play_sn_ridley_tank_to_ridley(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3b: Ridley Tank Room (0xB698 -> 0xB32E) — collect Ridley E-Tank (FULL HEAL!) & Hi-Jump east exit."""
    label = "sn_rbo_ridley_tank"
    require_room(session, ROOM_RIDLEY_TANK, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    start_max = session.state.max_health
    # 1. Tight drop off entrance ledge onto r11 floor right next to r11 c14 block (survives E >= 11!).
    for f in range(90):
        st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
        if st.samus_y >= 165 and st.vertical_direction == 0:
            break
        if st.samus_y < 146 and st.samus_x > 202:
            hold(session, 1, "LEFT", "B", reason=f"{label}_drop_edge")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_drop_r")

    # 2. Crouch right, fire 1 Wave/Spazer shot, immediately pure-DOWN morph & roll right into Ridley E-Tank (~24f -> survives E>=9!).
    if read_room_tile_type(env, 11, 14) != 0:
        hold(session, 1, "RIGHT", reason=f"{label}_face_r")
        hold(session, 1, "DOWN", reason=f"{label}_crouch")
        hold(session, 1, "X", reason=f"{label}_shoot_blk0")
        for f in range(6):
            if read_room_tile_type(env, 11, 14) == 0:
                break
            hold(session, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_morph_fast")
    for f in range(16):
        st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
        if is_morph(st.pose):
            break
        hold(session, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_fast_morph")
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(95):
        st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
        if st.max_health > start_max:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll_tank")
    if session.state.max_health <= start_max:
        raise TimeoutError(f"{label}: Ridley E-Tank not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    # 3. Roll left out of tunnel, unmorph, and Hi-Jump beam back onto east door sill -> 0xB32E!
    for _ in range(65):
        st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
        if st.samus_x <= 194:
            break
        hold(session, 1, "LEFT", reason=f"{label}_clear_ledge")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)

    st = session.state
    cap_e = 0x10002 + 2 * (6 * 16 + 14)
    exit_spec = BeamSpec(
        room=ROOM_RIDLEY_TANK,
        guide=((st.samus_x, st.samus_y), (175, 165), (186, 122), (222, 122), (246, 132)),
        chords=_EAST_PUMP_CHORDS + ("L+A", "L+B+A"),
        goal="door",
        goal_x=(224, 256),
        goal_y=(90, 158),
        chunk=2,
        width=200,
        per_cell=24,
        tube=110.0,
        speed_weight=14.0,
        energy_weight=2.0,
        max_damage=120,
        max_frames=180,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap_e, 0x1000), (0x0CCE, 1)),
        reward=((cap_e, 0x1000, 8, 160.0), (cap_e, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (exit_spec,), ROOM_RIDLEY, label=f"{label}_exit", keep=6)
    except TimeoutError:
        return beam_door_exit(
            session, ROOM_RIDLEY, "RIGHT", label=f"{label}_exit_fb",
            shoot_y=(96, 152), hop=True, allowed_rooms=(ROOM_RIDLEY_TANK, ROOM_RIDLEY),
        )


def play_sn_ridley_exit_to_ln_farming(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3c: Ridley's Room (0xB32E -> 0xB37A) HELL wall-jump climb + east door exit."""
    from super_metroid.combat import ridley as rmod

    label = "sn_rbo_ridley_exit"
    require_room(session, ROOM_RIDLEY, label)
    ensure_beam_ready(session, label=label)
    for _ in range(120):
        st = session.state
        if st.room_id == ROOM_LN_FARMING or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LN_FARMING, settle_frames=300, label=label)
        if st.samus_y <= 412:
            break
        hold(session, 1, *rmod._hi_jump_pit_escape(st), reason=f"{label}_pit")
    st = session.state
    cap122 = 0x10002 + 2 * (6 * 16 + 14)
    leg1 = BeamSpec(
        room=ROOM_RIDLEY,
        guide=((st.samus_x, st.samus_y), (140, 395), (195, 390), (235, 315), (195, 240), (235, 180), (224, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+A+X", "R+B+X"),
        goal="region",
        goal_x=(210, 238),
        goal_y=(126, 146),
        goal_grounded=True,
        chunk=3,
        width=240,
        per_cell=24,
        tube=115.0,
        energy_weight=2.0,
        max_damage=160,
        max_drop=120,
        miss_cost=16.0,
        footing_quota=0.25,
        max_frames=260,
    )
    _sn_beam(session, leg1, label=f"{label}_wj")
    st1 = session.state
    leg2 = BeamSpec(
        room=ROOM_RIDLEY,
        guide=((st1.samus_x, st1.samus_y), (228, 139), (251, 139)),
        chords=("-", "R", "R+B", "R+X", "R+B+X", "R+A", "R+A+X", "R+A+B+X", "L", "A"),
        goal="door",
        goal_x=(230, 265),
        goal_y=(90, 165),
        chunk=2,
        width=120,
        per_cell=24,
        tube=72.0,
        max_frames=140,
        watch=((cap122, 0x1000), (0x0CCE, 1)),
        reward=((cap122, 0x1000, 8, 160.0), (cap122, 0x1000, 0, 260.0)),
    )
    return _sn_door_leg(session, (leg2,), ROOM_LN_FARMING, label=f"{label}_door", keep=6)


def _drop_kinds_with_size(ram: Any) -> list[tuple[str, int, int]]:
    """Return active enemy/boss drops as ``(kind, x, y)`` where kind in {'sE','bE','M','S','PB'}."""
    out: list[tuple[str, int, int]] = []
    for slot in range(18):
        pid = int(ram[0x1997 + 2 * slot]) | (int(ram[0x1998 + 2 * slot]) << 8)
        if pid not in (0xF337, 0xF345):
            continue
        il = int(ram[0x1B47 + 2 * slot]) | (int(ram[0x1B48 + 2 * slot]) << 8)
        if 0xED8D <= il < 0xEDA3:
            k = "sE"
        elif 0xEDA3 <= il < 0xEDB9:
            k = "bE"
        elif 0xEDB9 <= il < 0xEDC7:
            k = "M"
        elif 0xEDDD <= il < 0xEDEB:
            k = "S"
        elif 0xEDEB <= il < 0xEDFF:
            k = "PB"
        else:
            continue
        dx = int(ram[0x1A4B + 2 * slot]) | (int(ram[0x1A4C + 2 * slot]) << 8)
        dy = int(ram[0x1A93 + 2 * slot]) | (int(ram[0x1A94 + 2 * slot]) << 8)
        out.append((k, dx, dy))
    return out


def _pick_kill_dt(
    env: Any,
    *,
    enemy_slot: int,
    want_kinds: tuple[str, ...],
    aim: tuple[str, ...] = (),
    max_dt: int = 14,
    watch_frames: int = 36,
) -> int | None:
    """Clean lookahead (0 RAM writes): smallest dt >= beam_cd where aim+X kills enemy_slot & drops want_kinds nearby."""
    picked = _pick_kill_aim_dt(
        env,
        enemy_slot=enemy_slot,
        want_kinds=want_kinds,
        aims=(aim,),
        max_dt=max_dt,
        watch_frames=watch_frames,
    )
    if picked is None or picked[1] < 0:
        return None
    return picked[1]


def _pick_kill_aim_dt(
    env: Any,
    *,
    enemy_slot: int,
    want_kinds: tuple[str, ...],
    fallback_kinds: tuple[str, ...] = (),
    aims: tuple[tuple[str, ...], ...] = ((),),
    max_dt: int = 24,
    watch_frames: int = 48,
) -> tuple[tuple[str, ...], int] | None:
    """Fast Clean lookahead: pick first hitting aim, then smallest dt dropping want_kinds (or fallback_kinds, else -1)."""
    snap = env.em.get_state()
    hp_addr = 0x0F78 + enemy_slot * 0x40 + 20
    ex0 = read_wram_u16(env, 0x0F78 + enemy_slot * 0x40 + 2)
    cd = read_wram_u16(env, 0x0CCC)

    def _probe_one(aim_btn: tuple[str, ...], dt: int) -> tuple[bool, bool, bool]:
        """Return (killed, dropped_want, dropped_fallback)."""
        env.em.set_state(snap)
        env.data.update_ram()
        rs = RolloutSession(env)
        e0 = rs.state.health
        d0 = [d for d in _drop_kinds_with_size(env.get_ram()) if abs(d[1] - ex0) <= 28]
        before_want = sum(1 for d in d0 if d[0] in want_kinds)
        before_fb = sum(1 for d in d0 if d[0] in fallback_kinds) if fallback_kinds else 0
        before_any = len(d0)
        for _ in range(dt):
            hold(rs, 1, *aim_btn, reason="dt_w")
            if rs.state.health <= e0 - 15 or read_wram_u16(env, hp_addr) == 0:
                return (False, False, False)
        hold(rs, 1, *aim_btn, "X", reason="dt_s")
        killed = False
        post_kill = 0
        for f_w in range(watch_frames):
            if read_wram_u16(env, hp_addr) == 0:
                killed = True
                post_kill += 1
            elif f_w >= 18:
                # Stationary frozen Gamet is within 5 tiles; beam hits in <=14f if aim intersects!
                return (False, False, False)
            if not killed and rs.state.health <= e0 - 15:
                return (False, False, False)
            if killed:
                d_now = [d for d in _drop_kinds_with_size(env.get_ram()) if abs(d[1] - ex0) <= 28]
                if sum(1 for d in d_now if d[0] in want_kinds) > before_want:
                    return (True, True, False)
                if fallback_kinds and sum(1 for d in d_now if d[0] in fallback_kinds) > before_fb:
                    return (True, False, True)
                if len(d_now) > before_any or post_kill >= 32:
                    # Drop materialized as a non-wanted kind (or enemy rolled no drop).
                    return (True, False, False)
            hold(rs, 1, *aim_btn, reason="dt_f")
        return (killed, False, False)

    try:
        hit_aim: tuple[str, ...] | None = None
        fb_dt: int | None = None
        for aim_try in aims:
            killed, got, got_fb = _probe_one(aim_try, cd)
            if got:
                return (aim_try, cd)
            if killed:
                hit_aim = aim_try
                if got_fb:
                    fb_dt = cd
                break
        if hit_aim is None:
            return None
        for dt in range(cd + 1, cd + max_dt):
            _killed, got, got_fb = _probe_one(hit_aim, dt)
            if got:
                return (hit_aim, dt)
            if got_fb and fb_dt is None:
                fb_dt = dt
        return (hit_aim, fb_dt if fb_dt is not None else -1)
    finally:
        env.em.set_state(snap)
        env.data.update_ram()


def play_sn_ln_farming_to_plowerhouse(
    session: ControllerSession,
    *,
    min_m: int = 10,
    min_s: int = 10,
    min_pb: int = 23,
    east_ms_topoff: bool = False,
) -> SuperMetroidState:
    """Act 4.3d: LN Farming Room eastbound (0xB37A -> 0xB482) — dry c39 Ice-freeze dt Super + DABF PB + optional CF #1."""
    from super_metroid.routes.skills.beam import live_drops

    label = "sn_rbo_ln_farming_return"
    require_room(session, ROOM_LN_FARMING, label)
    ensure_beam_ready(session, label=label)

    env = session.env
    st = session.state
    eff_pb = min(min_pb, max(13, st.max_power_bombs - 1))
    eff_s = min(min_s, st.max_super_missiles)
    eff_m = min(min_m, st.max_missiles)
    rm_w = read_wram_u16(env, 0x07A5)
    cap = 0x10002 + 2 * (6 * rm_w + (rm_w - 2))

    if (
        st.missiles >= eff_m
        and st.super_missiles >= eff_s
        and st.power_bombs >= eff_pb
        and st.health >= 760
        and st.reserve_health >= st.max_reserve_health
    ):
        crossing = BeamSpec(
            room=ROOM_LN_FARMING,
            guide=((st.samus_x, st.samus_y), (130, 128), (240, 122), (350, 118), (460, 118), (556, 123), (660, 124), (745, 139)),
            chords=_EAST_PUMP_CHORDS,
            goal="door",
            goal_x=(720, 768),
            goal_y=(90, 162),
            chunk=3,
            width=200,
            per_cell=20,
            tube=115.0,
            watch=_WATCH_IFRAMES + ((cap, 0x1000), (0x0CCE, 1)),
            reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
            speed_weight=16.0,
            energy_weight=2.5,
            max_damage=160,
            max_frames=380,
        )
        try:
            return _sn_door_leg(session, (crossing,), ROOM_PLOWERHOUSE, label=f"{label}_fast", keep=4)
        except TimeoutError:
            pass

    def _c39_infinite_farm(
        want_s: int,
        want_pb: int,
        min_e: int,
        max_k: int,
        tag: str,
        *,
        want_m: int = 0,
        want_gamet_pb: int = 0,
        bounce_for_pb: bool = False,
    ) -> None:
        """Zero-hit zero-lava c39 (632,171) 0xF1D3 (Ice-freeze + Clean dt Super/Missile) + 0xDABF (99.6% PB) farm!"""
        ensure_beam_ready(session, label=label)
        for _ in range(6):
            if session.state.vertical_direction == 0 and session.state.pose not in (39, 40, 61, 62, 166):
                break
            hold(session, 1, *(("UP",) if session.state.pose in (39, 40, 61, 62, 166) else ()), reason=f"{label}_{tag}_st")
        ensure_beam_ready(session, label=label)
        cx_lo, cx_hi = (626, 630) if bounce_for_pb else (630, 634)
        cx_mid = (cx_lo + cx_hi) // 2
        for _ in range(12):
            if cx_lo <= session.state.samus_x <= cx_hi:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < cx_mid else "LEFT", reason=f"{label}_{tag}_c")
        skip_until: dict[tuple[int, int], int] = {}
        last_kill_k = -999
        prev_d_alive = 2
        for k in range(max_k):
            st_z = check_alive_and_room(session, (ROOM_LN_FARMING,), label=label)
            if st_z.samus_y > 180 or (st_z.health + st_z.reserve_health) < min_e:
                break
            if st_z.missiles >= want_m and st_z.super_missiles >= want_s and st_z.power_bombs >= want_pb:
                break
            ram = env.get_ram()
            hp5 = int(ram[0x0F78 + 5 * 0x40 + 20]) | (int(ram[0x0F78 + 5 * 0x40 + 21]) << 8)
            x5 = int(ram[0x0F78 + 5 * 0x40 + 2]) | (int(ram[0x0F78 + 5 * 0x40 + 3]) << 8)
            y5 = int(ram[0x0F78 + 5 * 0x40 + 6]) | (int(ram[0x0F78 + 5 * 0x40 + 7]) << 8)
            frz5 = int(ram[0x0F78 + 5 * 0x40 + 0x26]) | (int(ram[0x0F78 + 5 * 0x40 + 0x27]) << 8)
            hp6 = int(ram[0x0F78 + 6 * 0x40 + 20]) | (int(ram[0x0F78 + 6 * 0x40 + 21]) << 8)
            x6 = int(ram[0x0F78 + 6 * 0x40 + 2]) | (int(ram[0x0F78 + 6 * 0x40 + 3]) << 8)
            y6 = int(ram[0x0F78 + 6 * 0x40 + 6]) | (int(ram[0x0F78 + 6 * 0x40 + 7]) << 8)
            frz6 = int(ram[0x0F78 + 6 * 0x40 + 0x26]) | (int(ram[0x0F78 + 6 * 0x40 + 0x27]) << 8)
            hp1 = int(ram[0x0F78 + 1 * 0x40 + 20]) | (int(ram[0x0F78 + 1 * 0x40 + 21]) << 8)
            x1 = int(ram[0x0F78 + 1 * 0x40 + 2]) | (int(ram[0x0F78 + 1 * 0x40 + 3]) << 8)
            y1 = int(ram[0x0F78 + 1 * 0x40 + 6]) | (int(ram[0x0F78 + 1 * 0x40 + 7]) << 8)
            cur_d_alive = 1 if hp1 > 0 else 0
            if cur_d_alive < prev_d_alive:
                last_kill_k = k
            prev_d_alive = cur_d_alive
            # Only reel useful drops strictly EAST of solid c34..35 pillar (x>=572); e0 drops at x=536 are behind rock!
            drops = [
                d
                for d in _drop_kinds_with_size(ram)
                if 572 <= d[1] <= 730
                and skip_until.get((d[1], d[2]), -1) <= k
                and (
                    (d[0] == "M" and st_z.missiles < st_z.max_missiles)
                    or (d[0] == "S" and st_z.super_missiles < st_z.max_super_missiles)
                    or (d[0] == "PB" and st_z.power_bombs < st_z.max_power_bombs)
                    or (d[0] == "bE" and st_z.health <= st_z.max_health - 12)
                    or (
                        d[0] == "sE"
                        and st_z.health <= st_z.max_health - 4
                        and abs(d[1] - st_z.samus_x) <= 18
                        and abs(d[2] - st_z.samus_y) <= 22
                    )
                )
            ]
            e1_reachable = hp1 > 0 and st_z.power_bombs < max(want_pb, 11) and x1 >= 572 and 140 <= y1 <= 192
            if st_z.missiles >= want_m and st_z.super_missiles >= want_s and st_z.power_bombs >= max(want_gamet_pb, 0) and not e1_reachable and not drops:
                break
            danger = (hp5 > 0 and frz5 == 0 and y5 <= 192) or (hp6 > 0 and frz6 == 0 and y6 <= 192)
            safe_refill = (
                not danger
                and (hp5 == 0 or frz5 > 0 or y5 > 218)
                and (hp6 == 0 or frz6 > 0 or y6 > 218)
            )
            if safe_refill and st_z.reserve_health >= 50 and st_z.health <= st_z.max_health - 200:
                play_manual_reserve_refill(session, label=f"{label}_{tag}_refill")
                continue
            if drops and not danger:
                _kind, dx, dy = min(drops, key=lambda d: abs(d[1] - st_z.samus_x))
                # If drop is right next to Samus on c39 (<=18px), collect by stepping 2f instead of Grapple!
                if abs(dx - st_z.samus_x) <= 18 and abs(dy - st_z.samus_y) <= 22:
                    wd = "LEFT" if dx < st_z.samus_x else "RIGHT"
                    hold(session, 2, wd, reason=f"{label}_{tag}_touch")
                    continue
                wd = "LEFT" if dx < st_z.samus_x else "RIGHT"
                # Zero-waste Clean rollout: find the shortest aim that actually reels this drop (0 frames wasted on misses!).
                if dy < 158:
                    cand_aims: tuple[tuple[str, ...], ...] = (("R",), (), ("L",))
                elif dy <= 180:
                    cand_aims = ((), ("L",), ("R",))
                else:
                    cand_aims = (("L",), (), ("R",))
                snap_gr = env.em.get_state()
                best_gr_acts: list[Any] | None = None
                try:
                    for ab in cand_aims:
                        env.em.set_state(snap_gr)
                        env.data.update_ram()
                        rs_gr = RecordingRolloutSession(env)
                        e_gr0 = rs_gr.state.health
                        m_gr0 = rs_gr.state.missiles
                        s_gr0 = rs_gr.state.super_missiles
                        pb_gr0 = rs_gr.state.power_bombs
                        fast_select_weapon(rs_gr, 4, label="gr_s")
                        for _ in range(8):
                            s_t = rs_gr.state
                            if (s_t.facing_left if wd == "LEFT" else s_t.facing_right) and s_t.pose not in (37, 38):
                                break
                            hold(rs_gr, 1, wd, reason="gr_f")
                        if not any(
                            d[0] == _kind and abs(d[1] - dx) <= 16 and abs(d[2] - dy) <= 16
                            for d in _drop_kinds_with_size(env.get_ram())
                        ):
                            hold(rs_gr, 1, "Y", reason="gr_b0")
                            best_gr_acts = list(rs_gr.actions)
                            break
                        if ab:
                            hold(rs_gr, 2, *ab, reason="gr_a")
                        got_ab = False
                        for j in range(18):
                            if j == 2 and read_wram_u16(env, 0x0D32) == 0xC4F0:
                                hold(rs_gr, 1, *ab, reason="gr_re")
                            else:
                                hold(rs_gr, 1, *ab, "X", reason="gr_x")
                            st_g = rs_gr.state
                            if st_g.health <= e_gr0 - 15:
                                break
                            if (
                                (_kind == "M" and st_g.missiles > m_gr0)
                                or (_kind == "S" and st_g.super_missiles > s_gr0)
                                or (_kind == "PB" and st_g.power_bombs > pb_gr0)
                                or (_kind == "bE" and st_g.health > e_gr0 + 4)
                                or (_kind == "sE" and st_g.health > e_gr0)
                            ):
                                got_ab = True
                                break
                        if got_ab:
                            hold(rs_gr, 1, "Y", reason="gr_b")
                            if best_gr_acts is None or len(rs_gr.actions) < len(best_gr_acts):
                                best_gr_acts = list(rs_gr.actions)
                            break
                finally:
                    env.em.set_state(snap_gr)
                    env.data.update_ram()
                if best_gr_acts is not None:
                    for act in best_gr_acts:
                        session.step(act, f"{label}_{tag}_gr_win")
                else:
                    skip_until[(dx, dy)] = k + 60
                continue
            # Keep Samus centered at midpoint x=631..633 of the two Gamet pipes (600 & 664) when safe!
            if not danger and st_z.vertical_direction == 0 and (st_z.samus_x < 627 or st_z.samus_x > 637):
                hold(session, 1, "RIGHT" if st_z.samus_x < 632 else "LEFT", reason=f"{label}_{tag}_rec")
                continue
            # 1) Early L+X freeze any unfrozen rising e[5]/e[6] at y<=194 (0 hits!).
            # 2) If M<want_m or S<want_s, shatter frozen e[5]/e[6] with Clean dt lookahead (bE fallback!).
            # 3) Kill e[1] when east of c34..35 wall (x>=572) for +1 PB if needed.
            need_gamet = st_z.missiles < want_m or st_z.super_missiles < want_s or st_z.power_bombs < want_gamet_pb
            td5 = "LEFT" if x5 < st_z.samus_x else "RIGHT"
            td6 = "LEFT" if x6 < st_z.samus_x else "RIGHT"
            target: tuple[int, str, int, bool] | None = None
            unfrz_cands: list[tuple[int, int, str, int]] = []
            if hp5 > 0 and frz5 == 0 and y5 <= 190:
                unfrz_cands.append((abs(x5 - st_z.samus_x) + abs(y5 - st_z.samus_y), y5, td5, 5))
            if hp6 > 0 and frz6 == 0 and y6 <= 190:
                unfrz_cands.append((abs(x6 - st_z.samus_x) + abs(y6 - st_z.samus_y), y6, td6, 6))
            if unfrz_cands:
                _, ty_u, td_u, sl_u = min(unfrz_cands)
                target = (ty_u, td_u, sl_u, False)
            elif need_gamet and hp5 > 0 and frz5 > 0:
                target = (y5, td5, 5, True)
            elif need_gamet and hp6 > 0 and frz6 > 0:
                target = (y6, td6, 6, True)
            elif hp1 > 0 and st_z.power_bombs < max(want_pb, 11) and x1 >= 572 and 140 <= y1 <= 192:
                target = (y1, "LEFT", 1, False)
            if target is not None:
                ty, td, slot_i, is_frz = target
                ok_dir = st_z.facing_left if td == "LEFT" else st_z.facing_right
                if not ok_dir or st_z.pose in (37, 38):
                    hold(session, 1, td, reason=f"{label}_{tag}_t")
                else:
                    ab = ("R",) if ty < 156 else (("L",) if ty >= 182 else ())
                    if slot_i in (5, 6) and is_frz:
                        aims_try = (ab,) + tuple(a for a in ((), ("R",), ("L",), ("DOWN",), ("UP",)) if a != ab)
                        want_k = tuple(
                            x
                            for x, cond in (
                                ("M", st_z.missiles < want_m),
                                ("S", st_z.super_missiles < want_s),
                                ("PB", st_z.power_bombs < want_pb),
                            )
                            if cond
                        )
                        fb_k = ("bE",) if st_z.health <= st_z.max_health - 15 else ()
                        picked = None
                        rare_k = tuple(x for x in ("M", "PB") if x in want_k)
                        if rare_k and st_z.super_missiles < want_s and (st_z.missiles < want_m or st_z.power_bombs < max(want_gamet_pb, 5)):
                            p_m = _pick_kill_aim_dt(
                                env, enemy_slot=slot_i, want_kinds=rare_k, aims=aims_try, max_dt=16, watch_frames=52
                            )
                            if p_m is not None and p_m[1] >= 0:
                                picked = p_m
                        if picked is None:
                            picked = _pick_kill_aim_dt(
                                env,
                                enemy_slot=slot_i,
                                want_kinds=want_k,
                                fallback_kinds=fb_k,
                                aims=aims_try,
                                max_dt=(26 if st_z.super_missiles >= want_s else 18),
                                watch_frames=52,
                            )
                        if picked is not None:
                            ab_hit, dt_pick = picked
                            if dt_pick >= 0:
                                if dt_pick:
                                    hold(session, dt_pick, *ab_hit, reason=f"{label}_{tag}_dt")
                                hold(session, 1, *ab_hit, "X", reason=f"{label}_{tag}_sx")
                                hold(session, 3, *ab_hit, reason=f"{label}_{tag}_sf")
                                if "DOWN" in ab_hit:
                                    hold(session, 1, "UP", reason=f"{label}_{tag}_su")
                                continue
                            # Hitting aim found, but no want_k drop in next 24f (or static RNG): kill now to cycle next Gamet!
                            if read_wram_u16(env, 0x0CCC) == 0:
                                hold(session, 1, *ab_hit, "X", reason=f"{label}_{tag}_sk")
                                hold(session, 3, *ab_hit, reason=f"{label}_{tag}_skf")
                                if "DOWN" in ab_hit:
                                    hold(session, 1, "UP", reason=f"{label}_{tag}_su")
                            else:
                                hold(session, 1, *ab_hit, reason=f"{label}_{tag}_skcd")
                                if "DOWN" in ab_hit:
                                    hold(session, 1, "UP", reason=f"{label}_{tag}_su")
                            continue
                        hold(session, 4, *ab, reason=f"{label}_{tag}_dtw")
                        continue
                    if read_wram_u16(env, 0x0CCC) == 0:
                        hold(session, 1, *ab, "X", reason=f"{label}_{tag}_s")
                        if not is_frz and slot_i in (5, 6):
                            hold(session, 3, *ab, reason=f"{label}_{tag}_frw")
                    else:
                        hold(session, 1, *ab, reason=f"{label}_{tag}_cd")
            else:
                hold(session, 1, reason=f"{label}_{tag}_w")
        ensure_beam_ready(session, label=label)
        st_f = session.state
        print(
            f"[{label}_{tag}] E={st_f.health} R={st_f.reserve_health} M={st_f.missiles} S={st_f.super_missiles} PB={st_f.power_bombs}",
            flush=True,
        )

    def _exit_east(tag: str) -> SuperMetroidState:
        st_e = session.state
        if st_e.samus_x < 600 and 108 <= st_e.samus_y <= 142:
            # From c34..35, hop straight onto east sill (~89f) + walk 10f through door (fast & consistent Sova phase!).
            try:
                _hop_to_east_sill(tag)
                st_e = session.state
            except TimeoutError:
                pass
        if st_e.samus_x >= 696 and 126 <= st_e.samus_y <= 148:
            # Already on east sill (706..738,139): shoot door and walk straight through (~15f + door fade)!
            ensure_beam_ready(session, label=label)
            for k in range(360):
                if session.state.room_id == ROOM_PLOWERHOUSE and session.state.game_state == 8 and not session.state.door_transition:
                    return session.state
                hold(session, 1, "RIGHT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_{tag}_sill")
        mid_pt = (675, 118) if st_e.samus_x < 600 else (min(max(st_e.samus_x, 632), 680), 132)
        door_spec = BeamSpec(
            room=ROOM_LN_FARMING,
            guide=((st_e.samus_x, st_e.samus_y), mid_pt, (718, 134), (748, 139)),
            chords=_EAST_PUMP_CHORDS + ("L+A", "L+B+A"),
            goal="door",
            goal_x=(720, 768),
            goal_y=(90, 162),
            chunk=3,
            width=180,
            tube=130.0,
            watch=_WATCH_IFRAMES + ((cap, 0x1000), (0x0CCE, 1)),
            reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
            speed_weight=22.0,
            energy_weight=4.0,
            max_damage=120,
            max_frames=190,
        )
        return _sn_door_leg(session, (door_spec,), ROOM_PLOWERHOUSE, label=f"{label}_{tag}", keep=4)

    def _hop_to_east_sill(tag: str) -> None:
        s_r = session.state
        if s_r.samus_x >= 706 and 126 <= s_r.samus_y <= 146 and s_r.vertical_direction == 0:
            return
        sill_spec = BeamSpec(
            room=ROOM_LN_FARMING,
            guide=((s_r.samus_x, s_r.samus_y), (665, 118), (722, 139)),
            chords=_EAST_PUMP_CHORDS + ("L", "L+A", "A"),
            goal_x=(706, 738),
            goal_y=(126, 146),
            goal_grounded=True,
            chunk=2,
            width=200,
            tube=135.0,
            speed_weight=22.0,
            energy_weight=3.5,
            max_damage=70,
            max_frames=120,
            watch=_WATCH_IFRAMES,
        )
        try:
            _sn_beam(session, sill_spec, label=f"{label}_sill_{tag}")
        except TimeoutError:
            _sn_beam(
                session,
                replace(sill_spec, width=200, tube=145.0, energy_weight=2.0, max_damage=90, max_frames=150),
                label=f"{label}_sill_{tag}_fb",
            )

    def _reenter_east(tag: str) -> None:
        for k in range(300):
            if session.state.room_id == ROOM_LN_FARMING and session.state.game_state == 8 and not session.state.door_transition:
                break
            hold(session, 1, "LEFT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_re_{tag}")
        ensure_beam_ready(session, label=label)

    def _hop_to_c39(tag: str) -> None:
        s_r = session.state
        if s_r.samus_y > 176:
            spec = BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((s_r.samus_x, s_r.samus_y), (632, 138), (632, 171)),
                chords=with_pumps(_BASE_MOTION),
                goal_x=(625, 639),
                goal_y=(158, 176),
                goal_grounded=True,
                chunk=2,
                width=180,
                tube=130.0,
                energy_weight=2.0,
                max_damage=160,
                max_frames=120,
                watch=_WATCH_IFRAMES,
            )
        elif s_r.samus_x < 600:
            # High arc from c34..35 over e1 (576,136) onto dry c39 (632,171)!
            spec = BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((s_r.samus_x, s_r.samus_y), (605, 102), (632, 171)),
                chords=_EAST_PUMP_CHORDS + ("L", "L+A"),
                goal_x=(625, 639),
                goal_y=(158, 176),
                goal_grounded=True,
                chunk=2,
                width=140,
                tube=125.0,
                energy_weight=3.0,
                max_damage=65,
                max_frames=110,
                watch=_WATCH_IFRAMES,
            )
        else:
            spec = BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((s_r.samus_x, s_r.samus_y), (675, 130), (632, 171)),
                chords=with_pumps(_BASE_MOTION),
                goal_x=(625, 639),
                goal_y=(158, 176),
                goal_grounded=True,
                chunk=2,
                width=140,
                tube=110.0,
                energy_weight=3.0,
                max_damage=45,
                max_frames=95,
                watch=_WATCH_IFRAMES,
            )
        _sn_beam(session, spec, label=f"{label}_c39_{tag}")

    def _e_xyhf(slot_i: int) -> tuple[int, int, int, int]:
        ram = env.get_ram()
        b = 0x0F78 + slot_i * 0x40
        return (
            int(ram[b + 2]) | (int(ram[b + 3]) << 8),
            int(ram[b + 6]) | (int(ram[b + 7]) << 8),
            int(ram[b + 20]) | (int(ram[b + 21]) << 8),
            int(ram[b + 0x26]) | (int(ram[b + 0x27]) << 8),
        )

    def _east_sill_to_c34_grab_2pb(
        want_pb: int,
        min_e: int,
        tag: str,
        *,
        fresh_entry: bool = True,
        max_grab: int = 2,
    ) -> None:
        """Fast zero-hit east-sill -> c34..35 (544..574,123) sweep collecting e0 + e1 (+2 PB, ~90 E incl. door)!"""
        ensure_beam_ready(session, label=label)
        if fresh_entry and session.state.samus_x >= 690:
            # Proven task-1465 96 E launch: step to x<=713, fire s1, wait 11f, build LEFT+B momentum 4f, fire s2!
            for _ in range(10):
                if session.state.samus_x <= 713:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_sl")
            if not session.state.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_fl")
            hold(session, 1, "X", reason=f"{label}_{tag}_s1")
            hold(session, 11, reason=f"{label}_{tag}_w1")
            hold(session, 4, "LEFT", "B", reason=f"{label}_{tag}_w1m")
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_{tag}_s2")
        if not (542 <= session.state.samus_x <= 576 and 112 <= session.state.samus_y <= 132):
            # Omit X from chords so e1 stays unfrozen and crawls onto top of c34..35 at (580,136)!
            c34_spec = BeamSpec(
                room=ROOM_LN_FARMING,
                guide=((session.state.samus_x, session.state.samus_y), (656, 120), (558, 123)),
                chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "R+A")),
                goal_x=(544, 574),
                goal_y=(108, 132),
                goal_grounded=True,
                chunk=2,
                width=160,
                tube=130.0,
                speed_weight=20.0,
                energy_weight=3.0,
                max_damage=60,
                max_frames=120,
                watch=_WATCH_IFRAMES,
            )
            try:
                _sn_beam(session, c34_spec, label=f"{label}_c34_{tag}")
            except TimeoutError:
                _sn_beam(
                    session,
                    replace(c34_spec, width=200, tube=150.0, energy_weight=2.0, max_damage=110, max_frames=150),
                    label=f"{label}_c34_{tag}_fb",
                )
        # Collect e0 (+ e1 when max_grab >= 2) PB drops right on top of c34..35 using L+X diagonal shots (0 hits!).
        pb_entry = session.state.power_bombs
        pb_cap = min(want_pb, pb_entry + max_grab)
        last_kill_k = -999
        prev_alive = 2
        for k in range(210):
            st_c = check_alive_and_room(session, (ROOM_LN_FARMING,), label=label)
            if st_c.samus_y > 140 or st_c.health < min_e or st_c.power_bombs >= pb_cap:
                break
            x0, y0, hp0, _fz0 = _e_xyhf(0)
            x1, y1, hp1, _fz1 = _e_xyhf(1)
            cur_alive = (1 if hp0 > 0 else 0) + (1 if hp1 > 0 else 0)
            if cur_alive < prev_alive:
                last_kill_k = k
            prev_alive = cur_alive
            pb_drops = [d for d in _drop_kinds_with_size(env.get_ram()) if d[0] == "PB" and 526 <= d[1] <= 594 and d[2] <= 156]
            if hp0 == 0 and (max_grab < 2 or hp1 == 0) and not pb_drops and k >= max(10, last_kill_k + 38):
                break
            # 1) Walk over any reachable PB drop right on/beside c34..35 (x=554 touches 536, x=566 touches 580!).
            if pb_drops:
                _, dx, _dy = min(pb_drops, key=lambda d: abs(d[1] - st_c.samus_x))
                tx = max(552, min(570, dx))
                if abs(st_c.samus_x - tx) > 2:
                    hold(session, 1, "LEFT" if tx < st_c.samus_x else "RIGHT", reason=f"{label}_{tag}_gpb")
                else:
                    hold(session, 1, "DOWN", reason=f"{label}_{tag}_cpb")
                continue
            # 2) Kill e1 or e0 with safe diagonal L+X as soon as y<=156 (keeping >=10 px x separation!).
            sova = None
            if max_grab >= 2 and hp1 > 0 and y1 <= 156:
                sova = (x1, y1)
            elif hp0 > 0 and y0 <= 156:
                sova = (x0, y0)
            if sova is not None:
                sx, _sy = sova
                if sx >= 566 and st_c.samus_x > 558:
                    hold(session, 1, "LEFT", reason=f"{label}_{tag}_sp_l")
                elif sx <= 552 and st_c.samus_x < 562:
                    hold(session, 1, "RIGHT", reason=f"{label}_{tag}_sp_r")
                else:
                    td = "LEFT" if sx < st_c.samus_x else "RIGHT"
                    if not (st_c.facing_left if td == "LEFT" else st_c.facing_right) or st_c.pose in (37, 38):
                        hold(session, 1, td, reason=f"{label}_{tag}_ft")
                    elif read_wram_u16(env, 0x0CCC) == 0:
                        hold(session, 1, "L", "X", reason=f"{label}_{tag}_sh")
                    else:
                        hold(session, 1, "L", reason=f"{label}_{tag}_cd")
                continue
            if st_c.samus_x < 554:
                hold(session, 1, "RIGHT", reason=f"{label}_{tag}_mc")
            elif st_c.samus_x > 560:
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_mc")
            else:
                hold(session, 1, reason=f"{label}_{tag}_wt")
        stand_fully(session, label=f"{label}_{tag}_st")
        ensure_beam_ready(session, label=label)
        st_f = session.state
        print(
            f"[{label}_c34_{tag}] E={st_f.health} R={st_f.reserve_health} M={st_f.missiles} S={st_f.super_missiles} PB={st_f.power_bombs}",
            flush=True,
        )

    if east_ms_topoff:
        _hop_to_c39("ms_top")
        for rec_m in range(4):
            if session.state.missiles >= min_m and session.state.super_missiles >= min_s:
                break
            if (session.state.health + session.state.reserve_health) < 760:
                break
            if rec_m > 0 and (session.state.samus_y > 180 or not (624 <= session.state.samus_x <= 640)):
                _hop_to_c39(f"ms_top_r{rec_m}")
            _c39_infinite_farm(min_s, 0, 760, 2200, f"ms_top_{rec_m}", want_m=min_m)
        return _exit_east("ms_top_out")

    # Unified Self-Sustaining Return CF Bootstrap (works cleanly for any M>=20 or M<20 entry!):
    # Direct west -> c34..35 (+2 FREE PBs!) -> c39 (y<=194 hitless) -> c34 PB bounces -> CF!
    # With M>=20 surviving Ridley, CF #1 leaves M>=10, PB>=4..5; CF #2 leaves M>=10, PB>=7..9;
    # Final Stock exits Step 18 with E+R >= 750, M >= 10, S >= 10, PB >= 12!
    if False:  # superseded by unified Return CF Bootstrap below
        want_c1_s = min(10, session.state.max_super_missiles)
        want_c2_s = min(13, session.state.max_super_missiles)
        want_pre_pb = min(19, session.state.max_power_bombs)
        want_c2_pb = min(22, session.state.max_power_bombs)
        want_post_pb = 12
        # Step 1: Clean zero-hit west -> c39 (proven E=840!) and farm M->28, S->10, e1 (+1 PB -> 13)!
        init_c39_m20 = BeamSpec(
            room=ROOM_LN_FARMING,
            guide=((st.samus_x, st.samus_y), (130, 128), (240, 122), (350, 118), (460, 118), (558, 123), (632, 171)),
            chords=_EAST_PUMP_CHORDS,
            goal_x=(624, 640),
            goal_y=(158, 176),
            goal_grounded=True,
            chunk=3,
            width=220,
            tube=115.0,
            watch=_WATCH_IFRAMES,
            speed_weight=18.0,
            energy_weight=4.0,
            max_damage=130,
            max_frames=360,
        )
        try:
            _sn_beam(session, init_c39_m20, label=f"{label}_init_c39")
        except TimeoutError:
            _sn_beam(
                session,
                replace(init_c39_m20, width=260, tube=135.0, energy_weight=2.0, max_damage=200, max_frames=420),
                label=f"{label}_init_c39_fb",
            )
        _c39_infinite_farm(want_c1_s, want_pre_pb, 110, 2200, "s1", want_m=min(28, session.state.max_missiles))
        res_st = _exit_east("s_e1")
        for scyc in range(2, 4):
            if session.state.super_missiles >= min(10, eff_s) or session.state.health < 120:
                break
            _reenter_east(f"s{scyc}")
            _hop_to_c39(f"s{scyc}")
            _c39_infinite_farm(want_c1_s, want_pre_pb, 100, 1800, f"s{scyc}")
            res_st = _exit_east(f"s_e{scyc}")
        # Step 2: Fast c34 PB bounces (+2 PB each -> PB=19); guard E>=95 on c34 so hop_to_east_sill lands >= 60!
        on_east_sill = False
        for cyc in range(1, 8):
            s_c = session.state
            if s_c.power_bombs >= want_pre_pb or s_c.health < 135:
                break
            _reenter_east(f"pb{cyc}")
            mg = 1 if (session.state.health < 155 or want_pre_pb - session.state.power_bombs == 1) else 2
            _east_sill_to_c34_grab_2pb(want_pre_pb, 95, f"pb{cyc}", fresh_entry=True, max_grab=mg)
            if session.state.power_bombs >= want_pre_pb or session.state.health < 160:
                _hop_to_east_sill(f"pb{cyc}")
                on_east_sill = True
                break
            res_st = _exit_east(f"pb_e{cyc}")
        # Step 3: CF #1 on the 100%-enemy-free east sill (728,139) -> E=990+200R, M=18, S=0, PB=8!
        if _has_cf_ammo(session.state) and session.state.missiles >= 20 and session.state.reserve_health == 0:
            if not on_east_sill:
                _reenter_east("cf1")
            for _ in range(36):
                s_l = session.state
                if 718 <= s_l.samus_x <= 728 and s_l.momentum_x == 0 and s_l.vertical_direction == 0:
                    break
                d_l = ("RIGHT",) if s_l.samus_x < 718 else (("LEFT",) if s_l.samus_x > 728 else ())
                hold(session, 1, *d_l, reason=f"{label}_cf1_ledge")
            for _ in range(200):
                if session.state.health <= 85:
                    break
                hold(session, 1, reason=f"{label}_cf1_pre")
            play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=2000, label=f"{label}_cf1")
            # Step 3b (3-CF Bootstrap!): Run ONE self-sustaining CF #2 cycle inside 0xB37A (using R=200 -> 1,190 E!)
            # to reach M>=20, S>=13, PB>=21..22 -> CF #2 leaves E=990+200R, M=10, S=3, PB=10..11!
            if session.state.power_bombs < 10 and session.state.max_missiles >= 20:
                res_st = _exit_east("c2_re0")
                _reenter_east("c2_re0")
                _hop_to_c39("c2_ms")
                _c39_infinite_farm(want_c2_s, want_c2_pb, 300, 2600, "c2_ms", want_m=20)
                if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 150:
                    play_manual_reserve_refill(session, label=f"{label}_c2_refill")
                res_st = _exit_east("c2_ms_e")
                c2_on_sill = False
                for cyc in range(1, 10):
                    if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 150:
                        play_manual_reserve_refill(session, label=f"{label}_c2_refill_{cyc}")
                    s_c2 = session.state
                    if s_c2.power_bombs >= want_c2_pb or s_c2.health < 130:
                        break
                    _reenter_east(f"c2_pb{cyc}")
                    mg = 1 if (session.state.health < 155 or want_c2_pb - session.state.power_bombs == 1) else 2
                    _east_sill_to_c34_grab_2pb(want_c2_pb, 95, f"c2_pb{cyc}", fresh_entry=True, max_grab=mg)
                    if session.state.power_bombs >= want_c2_pb or session.state.health < 160:
                        _hop_to_east_sill(f"c2_pb{cyc}")
                        c2_on_sill = True
                        break
                    res_st = _exit_east(f"c2_pb_e{cyc}")
                if _has_cf_ammo(session.state) and session.state.missiles >= 20:
                    if not c2_on_sill:
                        _reenter_east("cf2")
                    if session.state.reserve_health > 0:
                        play_manual_reserve_refill(session, label=f"{label}_cf2_refill")
                    for _ in range(36):
                        s_l = session.state
                        if 718 <= s_l.samus_x <= 728 and s_l.momentum_x == 0 and s_l.vertical_direction == 0:
                            break
                        d_l = ("RIGHT",) if s_l.samus_x < 718 else (("LEFT",) if s_l.samus_x > 728 else ())
                        hold(session, 1, *d_l, reason=f"{label}_cf2_ledge")
                    for _ in range(300):
                        if session.state.health <= 85:
                            break
                        hold(session, 1, reason=f"{label}_cf2_pre")
                    play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=2000, label=f"{label}_cf2")
            # Step 4: Always bounce east sill (~21 E) so e0+e1 are 100% fresh for single post-CF c34 + c39 visit!
            res_st = _exit_east("post_cf_re0")
            _reenter_east("post_cf_re0")
            for pcyc in range(6):
                s_p = session.state
                if (s_p.super_missiles >= eff_s and s_p.power_bombs >= want_post_pb) or s_p.health < 550:
                    break
                if pcyc > 0:
                    _reenter_east(f"pcf{pcyc}")
                pb_gap = want_post_pb - session.state.power_bombs
                need_s = session.state.super_missiles < eff_s
                if pb_gap >= 2 or (pb_gap >= 1 and not need_s):
                    _east_sill_to_c34_grab_2pb(want_post_pb, 560, f"pcf{pcyc}", fresh_entry=True, max_grab=2)
                    if session.state.power_bombs >= want_post_pb and session.state.super_missiles < eff_s:
                        _hop_to_c39(f"pcf{pcyc}")
                        _c39_infinite_farm(eff_s, want_post_pb, 520, 1400, f"pcf{pcyc}")
                else:
                    # pb_gap <= 1 and need_s: straight to c39 for S->10 + e1 (+1 PB -> 12 for FREE!)
                    _hop_to_c39(f"pcf{pcyc}")
                    _c39_infinite_farm(eff_s, want_post_pb, 520, 1600, f"pcf{pcyc}")
                res_st = _exit_east(f"pcf_e{pcyc}")
                if session.state.super_missiles >= eff_s and session.state.power_bombs >= want_post_pb:
                    return res_st
            if session.state.room_id == ROOM_LN_FARMING:
                return _exit_east("pcf_e")
            return res_st
        if on_east_sill:
            return _exit_east("pre_cf_e")
        return res_st

    # Self-Sustaining Return CF Bootstrap (M < 20):
    # Direct west -> c34..35 (proven E=867, PB=3!) -> c39 (M=10, S=10, PB>=5) -> fast 59f-door c34 bounces -> CF #1!
    # Then loop CF cycles until post-CF has enough surplus (M>=10, PB>=7) to top off S->10 and PB->12..13
    # and exit east with E+R >= 750, M >= 10, S >= 10, PB >= 12.
    pb_init0 = st.power_bombs
    init_c34_spec = BeamSpec(
        room=ROOM_LN_FARMING,
        guide=((st.samus_x, st.samus_y), (130, 128), (210, 139), (285, 118), (360, 123), (460, 118), (558, 123)),
        chords=_EAST_PUMP_CHORDS,
        goal_x=(544, 574),
        goal_y=(108, 132),
        goal_grounded=True,
        chunk=3,
        width=220,
        tube=120.0,
        watch=_WATCH_IFRAMES + ((0x09CE, 1),),
        reward=(
            (0x09CE, 1, pb_init0 + 1, 220.0),
            (0x09CE, 1, pb_init0 + 2, 440.0),
            (0x09CE, 1, pb_init0 + 3, 660.0),
            (0x09CE, 1, pb_init0 + 4, 880.0),
        ),
        speed_weight=18.0,
        energy_weight=2.5,
        max_damage=160,
        max_frames=360,
    )
    try:
        _sn_beam(session, init_c34_spec, label=f"{label}_init_c34")
    except TimeoutError:
        _sn_beam(
            session,
            replace(init_c34_spec, width=260, tube=140.0, energy_weight=1.5, max_damage=240, max_frames=420),
            label=f"{label}_init_c34_fb",
        )
    _east_sill_to_c34_grab_2pb(min(12, session.state.max_power_bombs), 760, "init_pb", fresh_entry=False, max_grab=2)
    # Bounce east door before hopping to c39 so e5/e6 reset cleanly to y=240 (prevents 170-HP mid-flight lava hit!)
    # and e1 respawns for +1 FREE PB on c39!
    _exit_east("init_o")
    _reenter_east("init_i")
    _hop_to_c39("init")

    def _can_exit_boot(s_chk: SuperMetroidState) -> bool:
        return (
            s_chk.missiles >= 10
            and s_chk.super_missiles >= 10
            and s_chk.power_bombs >= 12
            and (s_chk.health + s_chk.reserve_health) >= 1100
        )

    def _cast_cf_safe(cf_tag: str) -> None:
        s_cf = session.state
        if 542 <= s_cf.samus_x <= 576 and 112 <= s_cf.samus_y <= 132 and s_cf.vertical_direction == 0:
            for _ in range(36):
                ram_rcf = env.get_ram()
                hp0 = int(ram_rcf[0x0F8C]) | (int(ram_rcf[0x0F8D]) << 8)
                hp1 = int(ram_rcf[0x0FCC]) | (int(ram_rcf[0x0FCD]) << 8)
                if hp0 == 0 and hp1 == 0:
                    break
                sx_s = (
                    (int(ram_rcf[0x0F7A]) | (int(ram_rcf[0x0F7B]) << 8))
                    if hp0 > 0
                    else (int(ram_rcf[0x0FBA]) | (int(ram_rcf[0x0FBB]) << 8))
                )
                td_s = "LEFT" if sx_s < session.state.samus_x else "RIGHT"
                if not (session.state.facing_left if td_s == "LEFT" else session.state.facing_right):
                    hold(session, 1, td_s, reason=f"{label}_{cf_tag}_cl_t")
                elif read_wram_u16(env, 0x0CCC) == 0:
                    hold(session, 1, "L", "X", reason=f"{label}_{cf_tag}_cl_s")
                else:
                    hold(session, 1, "L", reason=f"{label}_{cf_tag}_cl_cd")
        ram_rcf = env.get_ram()
        sova_ok = (
            (int(ram_rcf[0x0F8C]) | (int(ram_rcf[0x0F8D]) << 8)) == 0
            and (int(ram_rcf[0x0FCC]) | (int(ram_rcf[0x0FCD]) << 8)) == 0
        )
        s_cf = session.state
        cf_done = False
        if sova_ok and 542 <= s_cf.samus_x <= 576 and 112 <= s_cf.samus_y <= 132 and s_cf.vertical_direction == 0:
            # Probe c34 CF in a Clean rollout first (0s overhead; catches any Gamet knock-off like boot_cf4 before committing!).
            snap_cf = env.em.get_state()
            try:
                for pre_mode in (0, 1, 2):
                    env.em.set_state(snap_cf)
                    env.data.update_ram()
                    rs_cf = RecordingRolloutSession(env)
                    if pre_mode == 1:
                        # Shoot right to clear/freeze any Gamet approaching c34 from e[6] (x=600) before morphing!
                        if rs_cf.state.facing_left:
                            hold(rs_cf, 1, "RIGHT", reason="cfp_tr")
                        hold(rs_cf, 1, "X", reason="cfp_sr")
                        hold(rs_cf, 14, reason="cfp_wr")
                    elif pre_mode == 2:
                        # Step right toward x=566 (away from x=544 left cliff) & wait 18f to shift Gamet phase.
                        for _ in range(18):
                            d_p = ("RIGHT",) if rs_cf.state.samus_x < 564 else ()
                            hold(rs_cf, 1, *d_p, reason="cfp_sh")
                    if rs_cf.state.reserve_health > 0:
                        play_manual_reserve_refill(rs_cf, label=f"{label}_{cf_tag}_er")
                    try:
                        play_crystal_flash(rs_cf, heat_rate=20.0, wait_drain=True, max_wait_frames=3600, label=f"{label}_{cf_tag}")
                    except (RuntimeError, TimeoutError):
                        continue
                    if rs_cf.state.health >= rs_cf.state.max_health - 40:
                        env.em.set_state(snap_cf)
                        env.data.update_ram()
                        for act in rs_cf.actions:
                            session.step(act, f"{label}_{cf_tag}")
                        cf_done = True
                        break
            finally:
                if not cf_done:
                    env.em.set_state(snap_cf)
                    env.data.update_ram()
        if not cf_done:
            _hop_to_east_sill(cf_tag)
            for _ in range(48):
                s_l = session.state
                if 716 <= s_l.samus_x <= 728 and s_l.velocity_x == 0 and s_l.momentum_x == 0 and s_l.vertical_direction == 0:
                    break
                d_l = ("RIGHT",) if s_l.samus_x < 716 else (("LEFT",) if s_l.samus_x > 728 else ())
                hold(session, 1, *d_l, reason=f"{label}_{cf_tag}_sill")
            if session.state.reserve_health > 0:
                play_manual_reserve_refill(session, label=f"{label}_{cf_tag}_er")
            play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=3600, label=f"{label}_{cf_tag}")
        stand_fully(session, label=f"{label}_{cf_tag}_st")
        ensure_beam_ready(session, label=label)

    for bcyc in range(12):
        s_b = session.state
        if _can_exit_boot(s_b):
            return _exit_east(f"boot_done_{bcyc}")
        # Check if current post-CF surplus can finish M>=10, S>=10, PB>=12 while leaving E+R >= 1120!
        est_need = (
            ((max(0, 10 - s_b.missiles) + 1) // 2) * 35
            + max(0, 10 - s_b.super_missiles) * 26
            + ((max(0, 12 - s_b.power_bombs) + 1) // 2) * 102
        )
        if bcyc > 0 and (s_b.health + s_b.reserve_health) - est_need >= 1120:
            # Final stock pass: bounce east sill -> fresh c39 for M/S first (e5/e6 at y=240!), then c34 PB bounces -> EXIT!
            _exit_east(f"fin_o_{bcyc}")
            _reenter_east(f"fin_i_{bcyc}")
            if session.state.missiles < 10 or session.state.super_missiles < 10:
                _hop_to_c39(f"fin_{bcyc}")
                for rec_f in range(4):
                    if session.state.missiles >= 10 and session.state.super_missiles >= 10:
                        break
                    if (session.state.health + session.state.reserve_health) < 900:
                        break
                    if rec_f > 0 and (session.state.samus_y > 180 or not (624 <= session.state.samus_x <= 640)):
                        _hop_to_c39(f"fin_{bcyc}_r{rec_f}")
                    _c39_infinite_farm(10, 13, 900, 2200, f"fin_{bcyc}_{rec_f}", want_m=10)
            for pbi in range(5):
                s_p = session.state
                if s_p.power_bombs >= 12 or (s_p.health + s_p.reserve_health) < 1140:
                    break
                if pbi > 0 or session.state.samus_x < 680:
                    _exit_east(f"fin_po_{bcyc}_{pbi}")
                    _reenter_east(f"fin_pi_{bcyc}_{pbi}")
                need_pb = min(2, 12 - session.state.power_bombs)
                _east_sill_to_c34_grab_2pb(
                    12, max(900, 1100 - session.state.reserve_health), f"fin_pb_{bcyc}_{pbi}", fresh_entry=True, max_grab=max(1, need_pb)
                )
            if _can_exit_boot(session.state):
                return _exit_east(f"fin_exit_{bcyc}")

        # Surplus Build Cycle -> guaranteed CF at end of cycle!
        tgt_pb = min(28, session.state.max_power_bombs) if (bcyc > 0 or session.state.missiles >= 10) else 12
        if bcyc > 0:
            _exit_east(f"b_o_{bcyc}")
            _reenter_east(f"b_i_{bcyc}")
            _hop_to_c39(f"b_{bcyc}")

        # Phase 1 on c39: always hit mandatory M>=10, S>=10 first (only hunt 2% Gamet PB if M<10 on b0).
        c39_min_e = 380 if bcyc == 0 else 440
        _c39_infinite_farm(
            10, tgt_pb, c39_min_e, 2800, f"b{bcyc}", want_m=10, want_gamet_pb=(5 if (bcyc == 0 and session.state.missiles < 10) else 0)
        )
        if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 200:
            play_manual_reserve_refill(session, label=f"{label}_b{bcyc}_refill")
        for rec_i in range(5):
            if session.state.missiles >= 10 and session.state.super_missiles >= 10:
                break
            if (session.state.health + session.state.reserve_health) < 180:
                break
            if session.state.samus_y > 180 or not (624 <= session.state.samus_x <= 640):
                _hop_to_c39(f"b{bcyc}_rec{rec_i}")
            _c39_infinite_farm(10, tgt_pb, 160, 1600, f"b{bcyc}_top{rec_i}", want_m=10)

        # Phase 2 on c39: on bcyc<3 keep proven zero-lava line; on bcyc>=3 only hunt surplus M/S once PB is high enough
        # (on bcyc>=6 reserve HP for PB>=23 and hunt BOTH M->20 & S->20 so post-CF exits at E+R>=1100 with M>=10, S>=10, PB>=12!).
        want_sm_pb = 23 if bcyc >= 6 else 11
        if (
            session.state.missiles >= 10
            and session.state.super_missiles >= 10
            and (
                session.state.missiles < min(20, session.state.max_missiles)
                or (bcyc >= 6 and session.state.super_missiles < min(20, session.state.max_super_missiles))
            )
            and (bcyc < 3 or session.state.power_bombs >= (14 if bcyc >= 6 else 13))
        ):
            bounces_for_11 = (max(0, want_sm_pb - session.state.power_bombs) + 1) // 2
            pb_reserve = bounces_for_11 * 108 + 115
            if (session.state.health + session.state.reserve_health) >= pb_reserve + 45:
                if session.state.samus_y > 180 or not (624 <= session.state.samus_x <= 640):
                    _hop_to_c39(f"b{bcyc}_sm_rec")
                want_surp_m = min(20, session.state.max_missiles, session.state.missiles + 10)
                want_surp_s = min(20, session.state.max_super_missiles) if bcyc >= 6 else 10
                _c39_infinite_farm(want_surp_s, (tgt_pb if bcyc < 3 else 0), pb_reserve + 20, 2200, f"b{bcyc}_sm", want_m=want_surp_m)
                if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 200:
                    play_manual_reserve_refill(session, label=f"{label}_b{bcyc}_refill2")

        for pbi in range(12):
            if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 200:
                play_manual_reserve_refill(session, label=f"{label}_b{bcyc}_pbr_{pbi}")
            s_p = session.state
            if s_p.power_bombs >= tgt_pb:
                break
            # Stop bonus PB bounces safely once PB>=11; keep bcyc<4 threshold=190 (zero-lava prefix) & 172 on bcyc>=4!
            min_start_e = (172 if bcyc >= 4 else 190) if s_p.power_bombs >= 11 else 120
            if s_p.health < min_start_e:
                break
            _exit_east(f"b{bcyc}_po_{pbi}")
            _reenter_east(f"b{bcyc}_pi_{pbi}")
            mg = 1 if (tgt_pb - session.state.power_bombs == 1 or (session.state.power_bombs >= 10 and session.state.health < 140)) else 2
            grab_min_e = 62 if session.state.power_bombs >= 7 else 85
            _east_sill_to_c34_grab_2pb(tgt_pb, grab_min_e, f"b{bcyc}_pb_{pbi}", fresh_entry=True, max_grab=mg)

        if _has_cf_ammo(session.state):
            _cast_cf_safe(f"boot_cf{bcyc}")
            print(
                f"[{label}_after_cf{bcyc}] E={session.state.health}/{session.state.max_health} "
                f"R={session.state.reserve_health}/{session.state.max_reserve_health} "
                f"M={session.state.missiles} S={session.state.super_missiles} PB={session.state.power_bombs}",
                flush=True,
            )
        else:
            break

    return _exit_east("e_boot_fin")


def play_sn_plowerhouse_to_metal_pirates(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3e: Plowerhouse Room eastbound (0xB482 -> 0xB62B) over dry upper islands ONLY (never 140 E/s acid!)."""
    label = "sn_rbo_plowerhouse_east"
    require_room(session, ROOM_PLOWERHOUSE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    st0 = session.state
    if (
        st0.power_bombs >= 12
        and (st0.missiles < 10 or st0.super_missiles < 10)
        and (st0.health + st0.reserve_health) >= 950
        and st0.samus_x <= 72
    ):
        for k in range(300):
            if session.state.room_id == ROOM_LN_FARMING and session.state.game_state == 8 and not session.state.door_transition:
                break
            hold(session, 1, "LEFT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_re_farm")
        play_sn_ln_farming_to_plowerhouse(session, min_m=10, min_s=10, east_ms_topoff=True)
        ensure_beam_ready(session, label=label)
    rm_w = read_wram_u16(env, 0x07A5)
    cap = 0x10002 + 2 * (6 * rm_w + (rm_w - 2))
    chords = with_pumps(("-", "R", "L", "R+B", "R+A", "R+B+A", "R+B+X", "R+B+A+X", "R+X", "R+A+X", "A"))

    # Leg 1: Fast upper-island crossing west sill -> Island 2 (c20..27, x=370..425).
    st = session.state
    l1 = BeamSpec(
        room=ROOM_PLOWERHOUSE,
        guide=((st.samus_x, st.samus_y), (110, 120), (200, 148), (290, 122), (395, 148)),
        chords=chords,
        goal_x=(370, 425),
        goal_y=(105, 162),
        chunk=3,
        width=180,
        tube=100.0,
        speed_weight=22.0,
        energy_weight=3.0,
        max_damage=min(90, max(50, st.health - 45)),
        max_frames=185,
        watch=_WATCH_IFRAMES,
    )
    try:
        _sn_beam(session, l1, label=f"{label}_l1")
    except TimeoutError:
        _sn_beam(session, replace(l1, width=280, tube=130.0, energy_weight=2.0, max_damage=min(180, max(90, st.health - 25)), max_frames=260), label=f"{label}_l1_fb")

    # Leg 2: Island 2 -> Island 3 -> shoot east blue door cap (r6 c46) -> Metal Pirates (0xB62B)!
    st2 = session.state
    spec2 = BeamSpec(
        room=ROOM_PLOWERHOUSE,
        guide=((st2.samus_x, st2.samus_y), (495, 122), (565, 148), (655, 120), (718, 138), (748, 139)),
        chords=chords,
        goal="door",
        goal_x=(720, 768),
        goal_y=(88, 162),
        chunk=3,
        width=240,
        tube=115.0,
        speed_weight=22.0,
        energy_weight=2.5,
        max_damage=min(125, max(55, st2.health - 25)),
        max_frames=220,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
    )
    try:
        return _sn_door_leg(session, (spec2,), ROOM_METAL_PIRATES, label=f"{label}_l2", keep=4)
    except TimeoutError:
        return _sn_door_leg(
            session,
            (replace(spec2, width=260, max_damage=min(180, max(80, st2.health - 10)), max_frames=260),),
            ROOM_METAL_PIRATES,
            label=f"{label}_l2_fb",
            keep=4,
        )


def _mp_bige_topoff_in_room(
    session: ControllerSession,
    *,
    target_total_hp: int = 1220,
    target_m: int | None = None,
    target_s: int | None = None,
    min_e: int = 100,
    label: str,
) -> None:
    """Zero-ammo Speed Echo top-off in 0xB62B (fills Missiles/Supers when target_m/target_s set, else BigE, via west-door respawns)."""
    from super_metroid.combat import metal_pirates as mp

    env = session.env
    if not (session.state.equipped_items & 0x2000):
        return

    def _tot(st: SuperMetroidState) -> int:
        return int(st.health) + int(st.reserve_health)

    def _done(st: SuperMetroidState) -> bool:
        if target_s is not None or target_m is not None:
            ok_s = target_s is None or st.super_missiles >= target_s
            ok_m = target_m is None or st.missiles >= target_m
            return (ok_s and ok_m) or _tot(st) < min_e
        return _tot(st) >= target_total_hp

    def _bounce_west(tag: str) -> None:
        st_b = session.state
        w_guide = [(st_b.samus_x, st_b.samus_y)]
        for wx in (460, 260, 120):
            if wx < st_b.samus_x - 24:
                w_guide.append((wx, 187))
        w_guide.extend(((66, 140), (16, 139)))
        w_spec = BeamSpec(
            room=ROOM_METAL_PIRATES,
            guide=tuple(w_guide),
            chords=_WEST_PUMP_CHORDS,
            goal="door",
            goal_x=(0, 44),
            goal_y=(96, 162),
            chunk=3,
            width=180,
            tube=80.0,
            speed_weight=16.0,
            energy_weight=4.0,
            max_damage=120,
            max_frames=300,
            watch=_WATCH_IFRAMES,
        )
        _sn_door_leg(session, (w_spec,), ROOM_PLOWERHOUSE, label=f"{label}_bige_w{tag}", keep=4)
        ensure_beam_ready(session, label=label)
        for k in range(300):
            if session.state.room_id == ROOM_METAL_PIRATES and session.state.game_state == 8 and not session.state.door_transition:
                break
            hold(session, 1, "RIGHT", *(["X"] if k % 6 == 0 else []), reason=f"{label}_bige_re{tag}")
        ensure_beam_ready(session, label=label)

    if not _done(session.state) and not mp._pirates(env):
        _bounce_west("pre")

    def _want_drop_kinds(st: SuperMetroidState) -> set[str]:
        ks = {"bE", "sE"}
        if target_m is not None and st.missiles < target_m:
            ks.add("M")
        if target_s is not None and st.super_missiles < target_s:
            ks.add("S")
        return ks

    for cyc in range(8 if (target_s is not None or target_m is not None) else 10):
        if _done(session.state):
            return
        ensure_beam_ready(session, label=label)
        # Drop cleanly from west entry ledge onto arena floor (y >= 184).
        if session.state.samus_x < 120 and session.state.samus_y < 170:
            for _ in range(70):
                st_w = session.state
                if st_w.samus_x >= 136 and st_w.samus_y >= 184 and st_w.vertical_direction == 0:
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_bige_drop_{cyc}")

        gained_any = False
        for round_idx in range(3):
            if _done(session.state):
                return
            pirates = mp._pirates(env)
            if not pirates:
                break
            charges: list[list[Any]] = []
            for d in (-1, 1):
                for wu, pw in mp._CHARGE_VARIANTS:
                    c = _mp_charge_hell(env, d, wu, pw)
                    if c is not None and all(mp._key(c) != mp._key(x) for x in charges):
                        charges.append(c)
            jobs = []
            for c in charges:
                fl = mp._face_after(env, c)
                jobs += [(c, p) for p in mp._SPARK_GRID if not (p[1] and (p[0] < 0) == fl)]
            if not jobs:
                break
            res = race_map(session, _mp_echo_probe_hell, jobs)
            ranked = sorted(
                ((-r[1], r[0], i) for i, r in enumerate(res) if r is not None),
                key=lambda t: (t[0], t[1]),
            )
            if not ranked:
                break
            neg_k, kf, idx = ranked[0]
            spark_dt = 0
            snap_r = env.em.get_state()
            n_pirates0 = len(pirates)
            best_sc = (-9999, -9999, -9999)
            try:
                for cand_neg_k, cand_kf, cand_idx in ranked[:12]:
                    if cand_neg_k != neg_k or cand_kf > kf + 60:
                        continue
                    c_chg, c_pln = jobs[cand_idx]
                    c_fl = mp._face_after(env, c_chg)
                    env.em.set_state(snap_r)
                    env.data.update_ram()
                    p_pre = RolloutSession(env)
                    for a in c_chg:
                        p_pre.step(a, "sim_c")
                    snap_post = env.em.get_state()
                    s_acts = mp._spark_actions(c_fl, *c_pln)
                    idle_act = snes_action()
                    for dt_try in range(0, 24):
                        env.em.set_state(snap_post)
                        env.data.update_ram()
                        p_sim = RolloutSession(env)
                        hit = False
                        for _ in range(dt_try):
                            p_sim.step(idle_act, "sim_dt")
                            if p_sim.state.invincibility_timer > 0 or p_sim.state.health <= 0:
                                hit = True
                                break
                        if hit:
                            continue
                        for a in s_acts:
                            p_sim.step(a, "sim_e")
                            if p_sim.state.invincibility_timer > 0 or p_sim.state.health <= 0:
                                hit = True
                                break
                        if hit:
                            continue
                        mp._echo_wait(env, lambda a: p_sim.step(a, "sim_w"))
                        if p_sim.state.health <= 0 or len(mp._pirates(env)) > n_pirates0 + neg_k:
                            continue
                        for _ in range(34):
                            if mp._grounded(env):
                                break
                            hold(p_sim, 1, reason="sim_l")
                        for _ in range(8):
                            if len(mp._live_drops(env)) >= 6:
                                break
                            hold(p_sim, 1, reason="sim_d")
                        if p_sim.state.health <= 0 or p_sim.state.invincibility_timer > 0:
                            continue
                        ds_sim = _drop_kinds_with_size(env.get_ram())
                        hp_drop = sum(20 if d[0] == "bE" else (5 if d[0] == "sE" else 0) for d in ds_sim)
                        n_sup = sum(1 for d in ds_sim if d[0] == "S")
                        n_mis = sum(2 for d in ds_sim if d[0] == "M")
                        est_tot = _tot(p_sim.state) + hp_drop
                        if target_s is not None or target_m is not None:
                            need_m_rem = max(0, (target_m or 0) - p_sim.state.missiles)
                            need_s_rem = max(0, (target_s or 0) - p_sim.state.super_missiles)
                            ammo_score = min(n_mis, need_m_rem) * 3 + min(n_sup, need_s_rem) * 4
                            sc = (ammo_score, est_tot, -(cand_kf + dt_try))
                        else:
                            sc = (est_tot, hp_drop, -(cand_kf + dt_try))
                        if sc > best_sc:
                            best_sc = sc
                            kf, idx, spark_dt = cand_kf + dt_try, cand_idx, dt_try
                        if (target_s is not None or target_m is not None) and (
                            (target_m is None or p_sim.state.missiles + n_mis >= target_m)
                            and (target_s is None or p_sim.state.super_missiles + n_sup >= target_s)
                        ):
                            break
                        if target_s is None and target_m is None and hp_drop >= 100 * (-neg_k):
                            break
                    if (target_s is not None or target_m is not None) and best_sc[0] >= (
                        max(0, (target_m or 0) - session.state.missiles) * 3
                        + max(0, (target_s or 0) - session.state.super_missiles) * 4
                    ) and best_sc[0] > 0:
                        break
                    if target_s is None and target_m is None and best_sc[1] >= 100 * (-neg_k):
                        break
            finally:
                env.em.set_state(snap_r)
                env.data.update_ram()
            charge, plan = jobs[idx]
            fl = mp._face_after(env, charge)
            for a in list(charge) + ([snes_action()] * spark_dt) + mp._spark_actions(fl, *plan):
                session.step(a, f"{label}_bige_sp")
            mp._echo_wait(env, lambda a: session.step(a, f"{label}_bige_ew"))
            for _ in range(38):
                if mp._grounded(env):
                    break
                hold(session, 1, reason=f"{label}_bige_ld")
            gained_any = True
            # Sweep all wanted drops cleanly (if room clear or safely away from remaining pirate).
            for _ in range(8):
                if mp._live_drops(env):
                    break
                hold(session, 1, reason=f"{label}_bige_dw")
            rem_ps = mp._pirates(env)
            want_now = _want_drop_kinds(session.state)
            if not rem_ps:
                if any(d[0] in want_now for d in _drop_kinds_with_size(env.get_ram())):
                    snap_sw = env.em.get_state()
                    best_sw: tuple[tuple[int, int, int], tuple[int, int]] | None = None
                    try:
                        for trig in (16, 24, 34, 46):
                            for hold_a in (4, 7, 10, 14):
                                env.em.set_state(snap_sw)
                                env.data.update_ram()
                                p_sw = RolloutSession(env)
                                j_rem = 0
                                f_sw = 0
                                for f_sw in range(72):
                                    w_sw = _want_drop_kinds(p_sw.state)
                                    ds_sw = [d for d in _drop_kinds_with_size(env.get_ram()) if d[0] in w_sw]
                                    if not ds_sw:
                                        break
                                    tgt = min(ds_sw, key=lambda d: abs(d[1] - p_sw.state.samus_x))
                                    dx = tgt[1] - p_sw.state.samus_x
                                    dir_b = "RIGHT" if dx > 6 else "LEFT"
                                    if j_rem == 0 and p_sw.state.vertical_direction == 0 and abs(dx) <= trig and tgt[2] <= 174:
                                        j_rem = hold_a
                                    btns_sw = [dir_b, "B"] + (["A"] if j_rem > 0 else [])
                                    if j_rem > 0:
                                        j_rem -= 1
                                    hold(p_sw, 1, *btns_sw, reason="sim_sw")
                                ammo_sw = (
                                    (min(p_sw.state.missiles, target_m) * 3 if target_m is not None else 0)
                                    + (min(p_sw.state.super_missiles, target_s) * 4 if target_s is not None else 0)
                                )
                                sc_sw = (ammo_sw, _tot(p_sw.state), -f_sw)
                                if best_sw is None or sc_sw > best_sw[0]:
                                    best_sw = (sc_sw, (trig, hold_a))
                    finally:
                        env.em.set_state(snap_sw)
                        env.data.update_ram()
                    if best_sw is not None:
                        trig, hold_a = best_sw[1]
                        j_rem = 0
                        for _ in range(72):
                            w_sw = _want_drop_kinds(session.state)
                            ds_sw = [d for d in _drop_kinds_with_size(env.get_ram()) if d[0] in w_sw]
                            if not ds_sw:
                                break
                            tgt = min(ds_sw, key=lambda d: abs(d[1] - session.state.samus_x))
                            dx = tgt[1] - session.state.samus_x
                            dir_b = "RIGHT" if dx > 6 else "LEFT"
                            if j_rem == 0 and session.state.vertical_direction == 0 and abs(dx) <= trig and tgt[2] <= 174:
                                j_rem = hold_a
                            btns_sw = [dir_b, "B"] + (["A"] if j_rem > 0 else [])
                            if j_rem > 0:
                                j_rem -= 1
                            hold(session, 1, *btns_sw, reason=f"{label}_bige_sw")
            else:
                # One pirate left: quick safe hop-grapple if wanted drops are on our side!
                rem_px = rem_ps[0]["x"]
                ds_r1 = [d for d in _drop_kinds_with_size(env.get_ram()) if d[0] in want_now and abs(d[1] - rem_px) >= 64]
                if ds_r1:
                    fast_select_weapon(session, 4, label=f"{label}_bige_g")
                    for _ in range(3):
                        w_now = _want_drop_kinds(session.state)
                        ds_now = [d for d in _drop_kinds_with_size(env.get_ram()) if d[0] in w_now and abs(d[1] - rem_px) >= 64]
                        if not ds_now:
                            break
                        tgt = min(ds_now, key=lambda d: abs(d[1] - session.state.samus_x))
                        gf = "RIGHT" if tgt[1] >= session.state.samus_x else "LEFT"
                        if (gf == "RIGHT" and not session.state.facing_right) or (gf == "LEFT" and not session.state.facing_left):
                            hold(session, 1, gf, reason=f"{label}_bige_gf")
                        hold(session, 1, "R", "X", reason=f"{label}_bige_gx1")
                        hold(session, 12, "R", "X", reason=f"{label}_bige_gx2")
                        hold(session, 2, reason=f"{label}_bige_grl")
                    ensure_beam_ready(session, label=label)

        print(
            f"[{label}_bige_{cyc}] E={session.state.health}/{session.state.max_health} "
            f"R={session.state.reserve_health}/{session.state.max_reserve_health} "
            f"M={session.state.missiles} S={session.state.super_missiles}",
            flush=True,
        )
        if _done(session.state) or not gained_any:
            return
        _bounce_west(str(cyc))


def play_sn_metal_pirates_to_wasteland(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3f: Metal Pirates Room eastbound (0xB62B -> 0xB5D5) — optional Speed Echo Super+CF #1 + Speed Booster sprint!"""
    label = "sn_rbo_metal_pirates_east"
    require_room(session, ROOM_METAL_PIRATES, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    if (
        st0.health < 450
        and st0.reserve_health == 0
        and st0.missiles >= 10
        and st0.super_missiles < 10
        and st0.power_bombs >= 11
    ):
        play_sn_metal_pirates_to_plowerhouse(session, target_s=12, exit_dir="EAST")
        ensure_beam_ready(session, label=label)
    st = session.state
    e_guide: list[tuple[int, int]] = [(st.samus_x, st.samus_y)]
    for wx, wy in ((104, 182), (136, 188), (300, 188), (500, 188), (696, 188), (712, 172), (745, 148)):
        if wx > st.samus_x + 20 or wx >= 696:
            e_guide.append((wx, wy))
    spec = BeamSpec(
        room=ROOM_METAL_PIRATES,
        guide=tuple(e_guide),
        chords=_EAST_PUMP_CHORDS,
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 162),
        chunk=3,
        width=180,
        tube=56.0,
        speed_weight=16.0,
        watch=_WATCH_IFRAMES,
        energy_weight=4.0,
        max_damage=120,
        max_frames=300,
    )
    try:
        return _sn_door_leg(session, (spec,), ROOM_WASTELAND, label=label, keep=4)
    except TimeoutError:
        return _sn_door_leg(
            session,
            (replace(spec, chunk=4, width=220, tube=80.0, max_damage=200, max_frames=380),),
            ROOM_WASTELAND,
            label=f"{label}_fb",
            keep=4,
        )


def _try_sn_wasteland_blue_tunnel(session: ControllerSession, *, min_hp: int, label: str) -> bool:
    """HELL fastcore lookahead from r08 shaft edge or r11 floor: charge sc=4, blue-ball mockball shattering c61 & c80."""
    import numpy as np

    if not hasattr(session, "env"):
        return False
    env = session.env
    st0 = session.state
    if st0.health < min_hp or st0.samus_x > 730:
        return False
    saved = env.em.get_state()
    hp0 = st0.health
    backend = state_backend(saved)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=env_rom_path(env))

    a_idle = snes_action()
    a_r = snes_action("RIGHT")
    a_rb = snes_action("RIGHT", "B")
    a_rbl = snes_action("RIGHT", "B", "L")
    a_rba = snes_action("RIGHT", "B", "A")
    a_d = snes_action("DOWN")
    a_a = snes_action("A")
    a_rd = snes_action("RIGHT", "DOWN")
    plan_stut = [snes_action(*names) for names in short_charge_plan("NTSC", stutter=True, direction="RIGHT")]
    plan_simp = [snes_action(*names) for names in short_charge_plan("NTSC", stutter=False, direction="RIGHT")]

    def u16(addr: int) -> int:
        r = look.get_ram()
        return int(r[addr]) | (int(r[addr + 1]) << 8)

    best_acts: list[np.ndarray] | None = None
    best_key: tuple[int, int] | None = None  # (-health, total_frames)
    n_land = n_sc = 0
    try:
        look.reset()
        # Stage 0: reach r11 floor (y>=170, x>=490) cleanly from r08 shaft edge without taking an enemy hit.
        landings: list[tuple[int, int, int, list[np.ndarray], bytes]] = []
        if st0.samus_y >= 168 and st0.vertical_direction == 0 and st0.samus_x >= 490:
            landings.append((0, st0.samus_x, st0.health, [], saved))
        else:
            seen_land: set[tuple[int, int, int]] = set()
            for pre_w in (0, 4, 8):
                for jump_x in (404, 412, 418, 425, 442):
                    for jlen in (0, 4, 6, 8, 12, 16):
                        look.em.set_state(saved)
                        acts: list[np.ndarray] = []
                        jumped = -1
                        prev_hp = hp0
                        for f in range(130):
                            hp = u16(0x09C2)
                            if u16(0x079B) != ROOM_WASTELAND or hp < min_hp or (prev_hp - hp) >= 20:
                                break
                            prev_hp = hp
                            sx, sy, vd = u16(0x0AF6), u16(0x0AFA), u16(0x0B36)
                            if sy >= 170 and vd == 0 and sx >= 490:
                                lkey = (sx // 4, len(acts) // 2, hp // 8)
                                if lkey not in seen_land:
                                    seen_land.add(lkey)
                                    landings.append((len(acts), sx, hp, acts, look.em.get_state()))
                                break
                            if jumped < 0 and jlen > 0 and sx >= jump_x and vd == 0:
                                jumped = f
                            if jumped >= 0 and f - jumped < jlen:
                                a = a_rba
                            elif vd == 0 and (f & 1) == 0:
                                a = a_rbl
                            else:
                                a = a_rb
                            look.step(a)
                            acts.append(a)
        n_land = len(landings)
        if not landings:
            print(f"[{label}] blue_tunnel: 0 r11 landings from xy=({st0.samus_x},{st0.samus_y}) E={st0.health}", flush=True)
            return False
        landings.sort(key=lambda t: (t[0] + max(0, t[1] - 530) // 3, -t[2]))

        # Stage 1: charge Speed Booster (sc=4) on r11 via hybrid walk+dash, simple, or stutter short-charge.
        sc_cands: list[tuple[int, int, int, list[np.ndarray], bytes]] = []
        seen_sc: set[tuple[int, int, int]] = set()

        def _try_charge(l_f: int, l_hp: int, l_acts: list[np.ndarray], l_snap: bytes, seq_gen: Any) -> None:
            look.em.set_state(l_snap)
            c_acts: list[np.ndarray] = []
            prev_hp = l_hp
            for a in seq_gen:
                look.step(a)
                c_acts.append(a)
                hp = u16(0x09C2)
                sx = u16(0x0AF6)
                if u16(0x079B) != ROOM_WASTELAND or hp < min_hp or (prev_hp - hp) >= 20 or sx >= 942:
                    return
                prev_hp = hp
                if (u16(ADDR_SPEED_COUNTER) >> 8) >= 4 and sx <= 920:
                    vx = u16(0x0B42)
                    skey = (sx // 6, vx, (l_f + len(c_acts)) // 3)
                    if skey not in seen_sc:
                        seen_sc.add(skey)
                        sc_cands.append((l_f + len(c_acts), sx, hp, l_acts + c_acts, look.em.get_state()))
                    return

        for l_f, _lx, l_hp, l_acts, l_snap in landings[:6]:
            for w0 in (0, 2, 4, 8):
                for wlen in (0, 4, 6, 8, 10, 12, 16, 20, 24):
                    _try_charge(l_f, l_hp, l_acts, l_snap, (a_r if (w0 <= f < w0 + wlen) else a_rb for f in range(125)))
            for plan in (plan_simp, plan_stut):
                for brk in (0, 2, 4, 6):
                    for pln in (0, 2):
                        _try_charge(l_f, l_hp, l_acts, l_snap, [a_idle] * brk + [a_r] * pln + plan)

        n_sc = len(sc_cands)
        if not sc_cands:
            print(f"[{label}] blue_tunnel: {n_land} landings but 0 sc=4 cands (min_hp={min_hp})", flush=True)
            return False
        sc_cands.sort(key=lambda t: (-t[2], t[0], t[1]))

        # Stage 2: blue-speed mockball into r09 shattering BOTH c61 and c80 with zero bombs!
        for sc_f, _sx, _sh, pre_acts, sc_snap in sc_cands[:8]:
            for run_f in range(0, 16, 2):
                for jmp_f in (1, 2, 3):
                    for air_f in (0, 2, 4, 6):
                        for rd_f in (1, 4):
                            look.em.set_state(sc_snap)
                            tail: list[np.ndarray] = []
                            for _ in range(run_f):
                                look.step(a_rb)
                                tail.append(a_rb)
                            for _ in range(jmp_f):
                                look.step(a_rba)
                                tail.append(a_rba)
                            for _ in range(air_f):
                                look.step(a_rb)
                                tail.append(a_rb)
                            look.step(a_d)
                            tail.append(a_d)
                            look.step(a_a)
                            tail.append(a_a)
                            for _ in range(rd_f):
                                look.step(a_rd)
                                tail.append(a_rd)
                            c61_ok = False
                            c80_ok = False
                            for step_i in range(96):
                                look.step(a_r)
                                tail.append(a_r)
                                hp = u16(0x09C2)
                                if hp < min_hp:
                                    break
                                if not c61_ok and read_room_tile_type(look, 9, 61) == 0:
                                    c61_ok = True
                                if c61_ok and not c80_ok and read_room_tile_type(look, 9, 80) == 0:
                                    c80_ok = True
                                if c80_ok and u16(0x0AF6) >= 1326:
                                    tot = sc_f + len(tail)
                                    key = (-hp, tot)
                                    if best_key is None or key < best_key:
                                        best_key = key
                                        best_acts = pre_acts + tail
                                    break
                                if step_i >= 32 and not c61_ok:
                                    break
    finally:
        look.close()

    if best_acts is None:
        print(f"[{label}] blue_tunnel: {n_land} landings, {n_sc} sc=4 cands, 0 shatter wins", flush=True)
        return False
    print(f"[{label}] blue-speed mockball shattered c61+c80 in {len(best_acts)}f (E={-best_key[0]}, dmg={hp0 + best_key[0]})", flush=True)
    for act in best_acts:
        session.step(act, f"{label}_blue_tunnel")
    return True


def play_sn_wasteland_to_red_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3g: Wasteland eastbound return (0xB5D5 -> 0xB585) under 20 E/s HELL heat (1 PB, no Space Jump)."""
    from super_metroid.routes.rooms.norfair import prkd_escape as pe

    label = "sn_rbo_wasteland_return"
    require_room(session, ROOM_WASTELAND, label)
    env = session.env
    if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 200:
        play_manual_reserve_refill(session, label=f"{label}_reserve_refill")
    if read_room_tile_type(env, 11, 23) != 0 and session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB >= 1 for r09..11 ceiling")
    for _ in range(20):
        st0 = session.state
        if st0.vertical_direction == 0 and not is_morph(st0.pose) and st0.pose not in (39, 40, 61, 62):
            break
        hold(session, 1, *(("UP",) if st0.vertical_direction == 0 else ()), reason=f"{label}_entry_land")
    ensure_beam_ready(session, label=label)

    # Locate the two falling Kzan stone plugs (0xDFFF) at r37 (y~604) and r21 (y~348).
    plugs = sorted(
        (
            (read_wram_u16(env, 0x0F78 + i * 0x40 + 6), 0x0F78 + i * 0x40 + 6)
            for i in range(min(session.state.num_enemies, 16))
            if read_wram_u16(env, 0x0F78 + i * 0x40) == 0xDFFF
        ),
        reverse=True,
    )
    e9_y_addr = plugs[0][1] if len(plugs) >= 1 else 0x0F78 + 9 * 0x40 + 6
    e11_y_addr = plugs[1][1] if len(plugs) >= 2 else 0x0F78 + 11 * 0x40 + 6

    # 1a. Stage at r42 lip until lower plug e9 drops (e9y >= 608).
    if read_wram_u16(env, e9_y_addr) < 608:
        for _ in range(150):
            st = check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
            if read_wram_u16(env, e9_y_addr) >= 608:
                break
            if is_morph(st.pose) or st.pose in (39, 40, 61, 62):
                hold(session, 1, "UP", reason=f"{label}_e9_stand")
            elif st.samus_x < 330:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_e9")
            elif st.samus_x < 349:
                hold(session, 1, "RIGHT", reason=f"{label}_align_e9")
            elif st.samus_x > 354:
                hold(session, 1, "LEFT", reason=f"{label}_brake_e9")
            else:
                hold(session, 1, reason=f"{label}_wait_e9")

    # 1b. Climb past dropping e9 onto r25 lip (x=336..358) to trigger e11's countdown.
    st = session.state
    trig_e11_spec = BeamSpec(
        room=ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (384, 608), (384, 540), (384, 480)),
        chords=_DASH_CLIMB,
        goal_x=(364, 412),
        goal_y=(440, 492),
        chunk=2,
        width=220,
        tube=88.0,
        speed_weight=16.0,
        watch=_WATCH_IFRAMES + ((e9_y_addr, 4),),
        energy_weight=3.0,
        max_damage=45,
        max_frames=85,
        max_drop=90,
        miss_cost=16.0,
        footing_quota=0.28,
    )
    try:
        _sn_beam(session, trig_e11_spec, label=f"{label}_trig_e11")
    except TimeoutError:
        _sn_beam(
            session,
            replace(trig_e11_spec, width=260, tube=110.0, max_damage=85, max_frames=140),
            label=f"{label}_trig_e11_fb",
        )
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 440), (384, 396), (350, 379)),
            chords=_DASH_CLIMB,
            goal_x=(336, 358),
            goal_y=(365, 386),
            goal_grounded=True,
            chunk=2,
            width=180,
            tube=95.0,
            speed_weight=12.0,
            watch=_WATCH_IFRAMES,
            energy_weight=3.0,
            max_damage=45,
            max_frames=95,
            max_drop=90,
            miss_cost=16.0,
            footing_quota=0.28,
        ),
        label=f"{label}_climb1_top",
    )

    # 1c. Pre-select PB during e11 countdown and wait until e11 clears r21 (y >= 370).
    if read_room_tile_type(env, 9, 23) != 0 and session.state.selected_item != 3:
        fast_select_weapon(session, 3, label=f"{label}_presel_pb")
    if read_wram_u16(env, e11_y_addr) < 370:
        for _ in range(150):
            st = check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
            y11 = read_wram_u16(env, e11_y_addr)
            if y11 >= 370:
                break
            if y11 >= 354 and st.samus_x < 358:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_prep_e11")
            elif st.samus_x > 348 and y11 < 354:
                hold(session, 1, "LEFT", reason=f"{label}_safe_e11")
            elif st.samus_x < 342:
                hold(session, 1, "RIGHT", reason=f"{label}_safe_e11")
            else:
                hold(session, 1, reason=f"{label}_wait_e11")

    # 2. Race past dropping e11 onto r20 (x=396..424), lay 1 PB, shoot r17 c25, hop into r16!
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 340), (408, 315)),
            chords=_BASE_MOTION + ("D", "R+D"),
            goal_x=(396, 424),
            goal_y=(300, 326),
            goal_grounded=True,
            chunk=3,
            width=180,
            tube=95.0,
            watch=_WATCH_IFRAMES + ((e11_y_addr, 8),),
            energy_weight=3.0,
            max_damage=55,
            max_frames=110,
            max_drop=90,
            miss_cost=16.0,
            footing_quota=0.25,
        ),
        label=f"{label}_to_r20",
    )
    if read_room_tile_type(env, 9, 23) != 0:
        pe._fast_morph(session, label=f"{label}_r20_morph")
        if session.state.selected_item != 3:
            fast_select_weapon(session, 3, label=f"{label}_r20_pb_sel")
        pb_before = session.state.power_bombs
        for _ in range(12):
            hold(session, 1, "X", reason=f"{label}_r20_pb")
            if session.state.power_bombs < pb_before:
                break
        if session.state.power_bombs >= pb_before:
            place_power_bomb(session, label=f"{label}_r20_pb_fb")
        hold(session, 1, "Y", reason=f"{label}_r20_cancel")
        stand_fully(session, label=f"{label}_r20_stand")
        ensure_beam_ready(session, label=label)
        if read_room_tile_type(env, 17, 25) != 0:
            for sf in range(36):
                if read_room_tile_type(env, 17, 25) == 0:
                    break
                st = session.state
                steer = ("RIGHT",) if st.samus_x < 408 else (("LEFT",) if st.samus_x > 416 else ())
                fire = ("X",) if sf % 3 == 0 else ()
                hold(session, 1, *steer, "UP", *fire, reason=f"{label}_shoot_r17")
    if read_room_tile_type(env, 17, 25) != 0:
        rr._shoot_up_until_clear(session, 17, 25, target_x=408, label=f"{label}_r17_fb", hop=True)

    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (408, 252), (384, 251)),
            chords=_DASH_CLIMB_10,
            goal_x=(370, 404),
            goal_y=(236, 260),
            chunk=2,
            width=160,
            tube=85.0,
            speed_weight=14.0,
            watch=_WATCH_IFRAMES,
            energy_weight=3.0,
            max_damage=45,
            max_frames=85,
            max_drop=80,
            miss_cost=16.0,
            footing_quota=0.25,
        ),
        label=f"{label}_r16",
    )
    if read_room_tile_type(env, 9, 23) != 0:
        snap_fuse = env.em.get_state()
        rem_fuse = 0
        try:
            p = RolloutSession(env)
            for k in range(160):
                if read_room_tile_type(env, 9, 23) == 0:
                    rem_fuse = k
                    break
                hold(p, 1, reason="fuse_probe")
            else:
                raise TimeoutError(f"{label}: r09 c23 PB ceiling did not break")
        finally:
            env.em.set_state(snap_fuse)
            env.data.update_ram()
        for _ in range(max(0, rem_fuse - 24)):
            if read_room_tile_type(env, 9, 23) == 0:
                break
            st = session.state
            hold(session, 1, *(("RIGHT",) if st.samus_x < 378 else (("LEFT",) if st.samus_x > 390 else ())), reason=f"{label}_wait_r09")

    # 3. Climb out of shaft + sprint east over Dessgeegas (strictly < 160 HP hits!) + 2-bomb r09 tunnel!
    r09_addr = 0x10002 + 2 * (9 * 96 + 23)
    r11_addr = 0x10002 + 2 * (11 * 96 + 23)
    ram = env.get_ram()
    hunters = tuple(
        (0x0F78 + i * 0x40 + off, 16)
        for i in range(16)
        if (int(ram[0x0F78 + i * 0x40]) | int(ram[0x0F79 + i * 0x40]) << 8) == 0xDA3F
        for off in (2, 6)
    )
    st = session.state
    climb_out_spec = BeamSpec(
        room=ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (384, 195), (384, 140), (428, 107)),
        chords=_DASH_CLIMB_10,
        goal_x=(416, 446),
        goal_y=(96, 114),
        goal_grounded=True,
        chunk=3,
        width=220,
        tube=105.0,
        speed_weight=14.0,
        watch=_WATCH_IFRAMES + ((r09_addr, 1), (r11_addr, 1)) + hunters,
        energy_weight=3.0,
        max_damage=85,
        max_frames=165,
    )
    try:
        _sn_beam(session, climb_out_spec, label=f"{label}_climb_out")
    except TimeoutError:
        _sn_beam(
            session,
            replace(climb_out_spec, width=260, tube=125.0, energy_weight=2.0, max_damage=165, max_frames=220),
            label=f"{label}_climb_out_fb",
        )
    if is_morph(session.state.pose) or session.state.pose in (39, 40, 61, 62, 166):
        stand_fully(session, label=f"{label}_stand_out")
    ensure_beam_ready(session, label=label)
    # Compact 10-chord hitless east sprint (0xDA3F Red Dessgeegas are Ice-immune; omit X bloat so beam dodges all 4 with 0 hits!).
    st = session.state
    hitless_spec = BeamSpec(
        room=ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (420, 107), (520, 171), (650, 171), (752, 110), (855, 171), (952, 150)),
        chords=("-", "R", "L", "A", "R+B", "R+A", "R+B+A", "L+B", "L+A", "L+B+A"),
        goal_x=(936, 972),
        goal_y=(125, 168),
        chunk=3,
        width=320,
        tube=200.0,
        speed_weight=14.0,
        watch=_WATCH_IFRAMES + hunters,
        energy_weight=8.0,
        max_damage=95,
        max_frames=260,
    )
    try:
        _sn_beam(session, hitless_spec, label=f"{label}_sprint_east")
    except TimeoutError:
        _sn_beam(
            session,
            replace(hitless_spec, width=360, energy_weight=5.0, max_damage=220, max_frames=300),
            label=f"{label}_sprint_east_fb",
        )

    pe._fast_morph(session, move="RIGHT", label=f"{label}_tunnel_morph")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_tunnel_beam")
    for tile_col, drop_x, lim in ((61, 962, 160), (80, 1266, 220)):
        bomb_cd = 0
        for _ in range(lim):
            st = check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
            if read_room_tile_type(env, 9, tile_col) == 0:
                break
            if st.samus_x >= drop_x and bomb_cd <= 0:
                hold(session, 2, "RIGHT", "X", reason=f"{label}_b{tile_col}")
                bomb_cd = 52
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_r{tile_col}")
                bomb_cd = max(0, bomb_cd - 1)
        else:
            raise TimeoutError(f"{label}: failed to bomb r09 c{tile_col}")
    for _ in range(28):
        if session.state.samus_x >= 1326:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_exit_r80")
    for _ in range(14):
        st = session.state
        if not is_morph(st.pose) and st.pose not in (39, 40, 61, 62):
            break
        hold(session, 1, *(("UP",) if st.samus_x >= 1336 else ("RIGHT", "UP")), reason=f"{label}_exit_unm")
    ensure_beam_ready(session, label=label)

    # 4. Climb ceiling blue door into 0xB585 Red Kihunter Shaft!
    cap_addr = 0x10002 + 2 * (2 * 96 + 86)
    st = session.state
    direct_door = BeamSpec(
        room=ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (1358, 130), (1380, 96), (1404, 56), (1404, 24)),
        chords=_DASH_CLIMB + (
            "U+B+X", "U+B+A+X", "R+B+A+X", "U+A+X", "U+X", "U", "R+U",
            "r+R+X", "r+R+B+X", "r+R+A+X", "r+R+B+A+X", "U+R+B+X", "U+R+A+X",
        ),
        goal="door",
        goal_x=(1376, 1440),
        goal_y=(0, 48),
        chunk=2,
        width=260,
        tube=115.0,
        speed_weight=14.0,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap_addr, 1), (0x0915, 4)),
        reward=((cap_addr, 1, 0, 220.0),),
        energy_weight=3.0,
        max_damage=75,
        max_frames=150,
        max_drop=90,
        miss_cost=14.0,
        footing_quota=0.25,
    )
    try:
        return _sn_door_leg(session, (direct_door,), ROOM_RED_KIHUNTER, label=f"{label}_door", keep=6)
    except TimeoutError:
        stand_fully(session, label=f"{label}_stand_fb")
        ensure_beam_ready(session, label=label)
        if read_room_tile_type(env, 2, 86) != 0:
            rr._shoot_up_until_clear(session, 2, 86, target_x=1408, label=f"{label}_cap_fb", hop=True)
        st = session.state
        fb_door = BeamSpec(
            room=ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (1408, 48), (1408, 16)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "U+X", "U+A"),
            goal="door",
            goal_x=(1376, 1440),
            goal_y=(0, 48),
            chunk=3,
            width=120,
            tube=90.0,
            watch=_WATCH_IFRAMES,
            energy_weight=3.0,
            max_damage=95,
            max_frames=140,
        )
        return _sn_door_leg(session, (fb_door,), ROOM_RED_KIHUNTER, label=f"{label}_door_fb", keep=4)


def _try_sn_r127_fast_tunnel(session: ControllerSession, *, label: str) -> bool:
    """HELL fastcore air-morph onto r72 + rolling c35/c12/c10/c9 tunnel (saves ~35-45 E in Red Kihunter!)."""
    import numpy as np

    if not hasattr(session, "env"):
        return False
    env = session.env
    saved = env.em.get_state()
    hp0 = session.state.health
    backend = state_backend(saved)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=env_rom_path(env))

    a_n = snes_action()
    a_l = snes_action("LEFT")
    a_r = snes_action("RIGHT")
    a_d = snes_action("DOWN")
    a_lb = snes_action("LEFT", "B")
    a_lba = snes_action("LEFT", "B", "A")
    a_lx = snes_action("LEFT", "X")

    def u16(addr: int) -> int:
        r = look.get_ram()
        return int(r[addr]) | (int(r[addr + 1]) << 8)

    def _bomb_act(df: int, bf: int, dodge_r: int, wait_f: int) -> np.ndarray:
        if bf < 0:
            return a_l
        dt = df - bf
        return a_lx if dt < 2 else (a_r if dt < 2 + dodge_r else (a_n if dt < 2 + dodge_r + wait_f else a_l))

    best_a: tuple[int, list[np.ndarray], bytes] | None = None
    best_b: list[np.ndarray] | None = None
    try:
        look.reset()
        for n_hold in (0, 20, 28):
            for jstart in (22, 26, 32, 36, 42):
                if jstart < n_hold:
                    continue
                for jlen in (14, 16, 18, 20):
                    for m_at in (jstart + jlen - 2, jstart + jlen, jstart + jlen + 2):
                        look.em.set_state(saved)
                        acts: list[np.ndarray] = []
                        bf, lim = -1, (155 if best_a is None else min(155, best_a[0]))
                        for f in range(lim):
                            hp = u16(0x09C2)
                            if u16(0x079B) != ROOM_RED_KIHUNTER or hp <= 40 or (hp0 - hp) > 75:
                                break
                            sx, sy, pose = u16(0x0AF6), u16(0x0AFA), u16(0x0A1C)
                            if read_room_tile_type(look, 71, 35) == 0 and sx <= 540:
                                best_a = (f, acts, look.em.get_state())
                                break
                            if f < n_hold:
                                a = a_n
                            elif f < jstart:
                                a = a_lb
                            elif f < jstart + jlen:
                                a = a_lba
                            elif not is_morph(pose):
                                k = f - m_at
                                a = a_lb if k < 0 else (a_d if k in (0, 2) else (a_n if k == 1 else (a_d if k % 2 == 0 else a_l)))
                            elif bf < 0 and sx <= 586 and 1130 <= sy <= 1164:
                                a, bf = a_lx, f
                            else:
                                a = a_r if (bf >= 0 and f - bf < 6) else (a_n if (bf >= 0 and f - bf < 52) else a_l)
                            look.step(a)
                            acts.append(a)
        if best_a is None:
            return False
        _, acts_a, snap_a = best_a
        look.em.set_state(snap_a)
        acts_roll: list[np.ndarray] = []
        for _ in range(130):
            if u16(0x0AF6) <= 235:
                break
            look.step(a_l)
            acts_roll.append(a_l)
        snap235 = look.em.get_state()
        for dodge_r, wait_f in ((6, 42), (8, 40), (0, 0)):
            for c9_gap in (14, 16):
                look.em.set_state(snap235)
                tail: list[np.ndarray] = []
                b12 = b10 = b9 = -1
                for df in range(250 if best_b is None else min(250, len(best_b))):
                    hp = u16(0x09C2)
                    if u16(0x079B) != ROOM_RED_KIHUNTER or hp <= 40:
                        break
                    sx = u16(0x0AF6)
                    if sx <= 148:
                        best_b = tail
                        break
                    if read_room_tile_type(look, 72, 12) != 0:
                        if b12 < 0 and sx <= 229:
                            b12 = df
                        a = _bomb_act(df, b12, dodge_r, wait_f)
                    elif read_room_tile_type(look, 72, 10) != 0:
                        if b10 < 0 and sx <= 197:
                            b10 = df
                        a = _bomb_act(df, b10, dodge_r, wait_f)
                    else:
                        if b9 < 0 and sx <= 168:
                            b9 = df
                        a = a_lx if (b9 >= 0 and (df - b9 < 2 or c9_gap <= df - b9 < c9_gap + 2)) else a_l
                    look.step(a)
                    tail.append(a)
    finally:
        look.close()
    if best_b is None:
        return False
    full = acts_a + acts_roll + best_b
    print(f"[{label}] HELL fastcore r72 tunnel: {len(full)}f (c35={len(acts_a)}f)", flush=True)
    for act in full:
        session.step(act, f"{label}_fast_tunnel")
    return True


def play_sn_red_kihunter_to_fireflea(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3h: Red Kihunter Shaft return climb (0xB585 -> 0xB6EE) under 20 E/s HELL heat (no Space Jump)."""
    from super_metroid.routes.rooms.norfair import prkd_escape as pe

    label = "sn_rbo_rk_return"
    require_room(session, ROOM_RED_KIHUNTER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # Empty Reserve manually on the safe dry bottom-right entry sill so Samus crosses ALL of 22_rk into 23_fireflea for CF #2!
    if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 150:
        play_manual_reserve_refill(session, label=f"{label}_refill")

    # Optional CF #1 on the safe dry bottom-right entry sill if entering too low for the r72 bomb tunnel (~155 E).
    if session.state.reserve_health == 0 and 56 <= session.state.health < 215 and _has_cf_ammo(session.state):
        play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=720, label=f"{label}_cf_entry")

    # 1. Fast air-morph onto r72 + rolling c35/c12/c10/c9 tunnel (with reactive fallback).
    if session.state.samus_x > 220 and session.state.samus_y > 1130:
        if not _try_sn_r127_fast_tunnel(session, label=label):
            st = session.state
            _sn_beam(
                session,
                BeamSpec(
                    room=ROOM_RED_KIHUNTER,
                    guide=((st.samus_x, st.samus_y), (610, 1152), (576, 1161)),
                    chords=("-", "L", "L+A", "L+B", "L+B+A", "D", "D+L", "D+A", "L+D+A"),
                    goal_x=(568, 586),
                    goal_y=(1132, 1166),
                    chunk=2,
                    width=160,
                    tube=85.0,
                    speed_weight=12.0,
                    energy_weight=2.0,
                    max_damage=45,
                    max_frames=95,
                ),
                label=f"{label}_r72_hop",
            )
            pe._fast_morph(session, move="LEFT", label=f"{label}_morph_r72")
            if session.state.selected_item != 0:
                fast_select_weapon(session, 0, label=f"{label}_beam_r72")
            for row_t, col_t, ax, px in ((71, 35, 580, 540), (72, 12, 228, 200), (72, 10, 196, 166)):
                if read_room_tile_type(env, row_t, col_t) != 0:
                    rr._morph_bomb_through(
                        session, tile_row=row_t, tile_col=col_t, approach_x=ax, direction="LEFT",
                        pass_x=px, label=f"{label}_b{col_t}",
                    )
            # Break (71,9) bomb block & bomb-jump from r72 up onto r71 (note $0C18 retains 0x0500 after blast, so pulse X cleanly!).
            bomb_cd = 0
            for _ in range(210):
                st = check_alive_and_room(session, (ROOM_RED_KIHUNTER,), label=label)
                if st.samus_x <= 148:
                    break
                if st.samus_x > 168:
                    hold(session, 1, "LEFT", reason=f"{label}_to_step")
                    continue
                if bomb_cd <= 0:
                    hold(session, 2, "LEFT", "X", reason=f"{label}_b9_bj")
                    bomb_cd = 48
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_b9_wait")
                    bomb_cd -= 1
            if session.state.samus_x > 148:
                raise TimeoutError(f"{label}: failed r72->r71 step at ({session.state.samus_x},{session.state.samus_y})")
        hold(session, 2, "UP", "LEFT", reason=f"{label}_unm_crouch")
        for _ in range(10):
            if not is_morph(session.state.pose):
                break
            hold(session, 1, "UP", "LEFT", reason=f"{label}_unm_w")
        ensure_beam_ready(session, label=label)

    # Safe dry shaft floor after r72 tunnel: trigger CF #1 here if E is too low to climb Red Kihunter (~270 E) + reach Fireflea CF (>=56 E)!
    if session.state.reserve_health == 0 and 56 <= session.state.health < 332 and _has_cf_ammo(session.state):
        play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=960, label=f"{label}_cf_shaft")

    # 2. Wall-jump shaft climb up Red Kihunter Shaft (strictly < 200 HP Red Kihunter contact hits!).
    s = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_RED_KIHUNTER,
            guide=((s.samus_x, s.samus_y), (144, 1055), (140, 968), (44, 960), (38, 918)),
            chords=_DASH_CLIMB_10,
            goal_x=(20, 56),
            goal_y=(880, 945),
            chunk=3,
            width=220,
            tube=100.0,
            speed_weight=14.0,
            energy_weight=2.5,
            max_damage=85,
            max_frames=190,
            max_drop=110,
            miss_cost=14.0,
            footing_quota=0.28,
        ),
        label=f"{label}_leg1a",
    )
    s = session.state
    bot_watch = pe._kihunter_watch(env, s.num_enemies, 680, 1020)
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_RED_KIHUNTER,
            guide=((s.samus_x, s.samus_y), (40, 888), (145, 891), (204, 830), (200, 755)),
            chords=_DASH_CLIMB_PUMP,
            goal_x=(164, 232),
            goal_y=(720, 772),
            chunk=3,
            width=280,
            tube=115.0,
            speed_weight=14.0,
            lookahead_segs=2,
            energy_weight=3.0,
            max_damage=110,
            watch=_WATCH_IFRAMES + bot_watch,
            max_frames=240,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.28,
        ),
        label=f"{label}_leg1b2a",
    )
    s = session.state
    hunter_watch = pe._kihunter_watch(env, s.num_enemies, 420, 960)
    leg2_fused = BeamSpec(
        room=ROOM_RED_KIHUNTER,
        guide=(
            (s.samus_x, s.samus_y),
            (145, 748), (92, 742), (42, 732), (42, 668), (95, 650), (155, 636), (195, 595), (155, 558), (192, 535),
        ),
        chords=_DASH_CLIMB_PUMP,
        goal_x=(164, 232),
        goal_y=(505, 554),
        goal_grounded=False,
        chunk=3,
        width=300,
        tube=82.0,
        speed_weight=16.0,
        lookahead_segs=2,
        energy_weight=3.0,
        max_damage=125,
        watch=_WATCH_IFRAMES + hunter_watch,
        max_frames=280,
        max_drop=130,
        miss_cost=18.0,
        footing_quota=0.28,
    )
    try:
        _sn_beam(session, leg2_fused, label=f"{label}_leg2")
    except TimeoutError:
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_RED_KIHUNTER,
                guide=((s.samus_x, s.samus_y), (120, 745), (42, 735), (40, 665)),
                chords=_DASH_CLIMB_PUMP,
                goal_x=(20, 76),
                goal_y=(635, 694),
                chunk=3,
                width=260,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=3.0,
                max_damage=110,
                watch=_WATCH_IFRAMES + hunter_watch,
                max_frames=260,
                max_drop=130,
                miss_cost=18.0,
                footing_quota=0.28,
            ),
            label=f"{label}_leg2b",
        )
        s = session.state
        leg2c_spec = BeamSpec(
            room=ROOM_RED_KIHUNTER,
            guide=((s.samus_x, s.samus_y), (145, 645), (195, 595), (145, 558), (186, 539)),
            chords=_DASH_CLIMB_PUMP,
            goal_x=(164, 232),
            goal_y=(505, 554),
            goal_grounded=False,
            chunk=3,
            width=260,
            tube=115.0,
            speed_weight=14.0,
            energy_weight=3.0,
            max_damage=115,
            watch=_WATCH_IFRAMES + hunter_watch,
            max_frames=230,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.28,
        )
        try:
            _sn_beam(session, leg2c_spec, label=f"{label}_leg2c")
        except TimeoutError:
            _sn_beam(
                session,
                replace(leg2c_spec, width=300, tube=135.0, max_damage=180, max_frames=280),
                label=f"{label}_leg2c_fb",
            )

    # 3. Upper climb + shoot (16,7)/(10,9)/(9,9) + east door into 0xB6EE Fireflea Room!
    b16 = 0x10002 + 2 * (16 * 48 + 7)
    b10 = 0x10002 + 2 * (10 * 48 + 9)
    b09 = 0x10002 + 2 * (9 * 48 + 9)
    cap_r127 = 0x10002 + 2 * (6 * 48 + 14)
    top_watch = ((b16, 1), (b10, 1), (b09, 1), (cap_r127, 0x1000), (0x0915, 4))
    top_reward = (
        (b16, 1, 0, 50.0), (b10, 1, 0, 70.0), (b09, 1, 0, 90.0),
        (cap_r127, 0x1000, 8, 120.0), (cap_r127, 0x1000, 0, 180.0),
    )
    door_chords = _DASH_CLIMB_PUMP + ("U+B+X", "U+B+A+X", "R+B+X", "R+B+A+X", "U+X", "U+A")
    s = session.state
    upper_watch = pe._kihunter_watch(env, s.num_enemies, 0, 560)
    # Try 0f vs 24f Kihunter phase shift on leg3a so e[0] doesn't trap Samus at y=450 for 150f (+45 E saved!).
    from super_metroid.routes.skills.race import best_line

    def _run_leg3a(rs: Any, delay_f: int) -> None:
        if delay_f:
            hold(rs, delay_f, reason=f"{label}_l3_d{delay_f}")
        s3 = rs.state
        uw = pe._kihunter_watch(rs.env, s3.num_enemies, 0, 560)
        _sn_beam(
            rs,
            BeamSpec(
                room=ROOM_RED_KIHUNTER,
                guide=((s3.samus_x, s3.samus_y), (204, 496), (200, 460), (140, 448), (58, 434), (58, 392)),
                chords=_DASH_CLIMB_PUMP,
                goal_x=(24, 96),
                goal_y=(360, 412),
                goal_grounded=False,
                chunk=3,
                width=220,
                tube=100.0,
                speed_weight=14.0,
                lookahead_segs=2,
                watch=_WATCH_IFRAMES + uw,
                energy_weight=3.5,
                max_damage=120,
                max_frames=240,
                max_drop=125,
                miss_cost=16.0,
                footing_quota=0.28,
            ),
            label=f"{label}_leg3a_d{delay_f}",
        )

    snap_l3 = env.em.get_state()
    hp_l3 = session.state.health
    r0_l3: RecordingRolloutSession | None = None
    try:
        cand0 = RecordingRolloutSession(env)
        _run_leg3a(cand0, 0)
        if len(cand0.actions) <= 115 and (hp_l3 - cand0.state.health) <= 45:
            r0_l3 = cand0
    except TimeoutError:
        pass
    env.em.set_state(snap_l3)
    env.data.update_ram()
    if r0_l3 is not None:
        for act in r0_l3.actions:
            session.step(act, f"{label}_leg3a_d0")
    else:
        best_line(
            session,
            (("d0", lambda rs: _run_leg3a(rs, 0)), ("d24", lambda rs: _run_leg3a(rs, 24))),
            cost=lambda f, st_end, _n: float(f) - 3.0 * float(st_end.health),
            label=f"{label}_leg3a_race",
        )
    s = session.state
    direct_door = BeamSpec(
        room=ROOM_RED_KIHUNTER,
        guide=((s.samus_x, s.samus_y), (112, 376), (168, 368), (180, 326), (138, 250), (148, 195), (148, 130), (200, 128), (235, 132)),
        chords=door_chords,
        goal="door",
        goal_x=(215, 255),
        goal_y=(90, 160),
        chunk=3,
        width=220,
        tube=95.0,
        speed_weight=14.0,
        lookahead_segs=2,
        extra_frames=14,
        watch=_WATCH_IFRAMES + top_watch,
        reward=top_reward,
        energy_weight=3.0,
        max_damage=135,
        max_frames=260,
        max_drop=115,
        miss_cost=16.0,
        footing_quota=0.25,
    )
    return _sn_door_leg(session, (direct_door,), ROOM_FIREFLEA, label=f"{label}_door", keep=6)


def play_sn_fireflea_to_spring_ball_maze(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3i: Lower Norfair Fireflea Room straight climb (0xB6EE -> 0xB510, E-Tank already collected!)."""
    label = "sn_rbo_fireflea_return"
    require_room(session, ROOM_FIREFLEA, label)
    ensure_beam_ready(session, label=label)
    if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 150:
        play_manual_reserve_refill(session, label=f"{label}_refill")
    if session.state.reserve_health == 0 and 56 <= session.state.health < 360 and _has_cf_ammo(session.state):
        play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=1100, label=f"{label}_cf")

    st = session.state
    leg12 = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (304, 815), (340, 745), (464, 672), (464, 635), (380, 580), (296, 512), (296, 468)),
        chords=_DASH_CLIMB_10_PUMP,
        goal_x=(270, 340),
        goal_y=(436, 492),
        chunk=3,
        width=260,
        tube=95.0,
        speed_weight=14.0,
        lookahead_segs=2,
        energy_weight=2.5,
        max_damage=100,
        max_frames=240,
        max_drop=120,
        miss_cost=14.0,
        footing_quota=0.28,
    )
    try:
        _sn_beam(session, leg12, label=f"{label}_leg12")
    except TimeoutError:
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_FIREFLEA,
                guide=((st.samus_x, st.samus_y), (304, 815), (340, 745), (464, 672), (464, 635)),
                chords=_DASH_CLIMB_10_PUMP,
                goal_x=(420, 496),
                goal_y=(600, 672),
                chunk=3,
                width=220,
                tube=105.0,
                speed_weight=14.0,
                energy_weight=2.5,
                max_damage=90,
                max_frames=200,
                max_drop=120,
                miss_cost=14.0,
                footing_quota=0.28,
            ),
            label=f"{label}_leg1",
        )
        st = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_FIREFLEA,
                guide=((st.samus_x, st.samus_y), (380, 580), (296, 512), (296, 468)),
                chords=_DASH_CLIMB,
                goal_x=(270, 340),
                goal_y=(436, 492),
                chunk=3,
                width=220,
                tube=105.0,
                speed_weight=12.0,
                energy_weight=2.5,
                max_damage=90,
                max_frames=200,
                max_drop=120,
                miss_cost=14.0,
                footing_quota=0.28,
            ),
            label=f"{label}_leg2",
        )

    st = session.state
    leg3_top = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=(
            (st.samus_x, st.samus_y),
            (385, 420), (464, 348), (464, 315), (390, 278), (324, 240), (324, 204),
            (356, 184), (384, 174), (384, 132), (340, 132),
        ),
        chords=_DASH_CLIMB_PUMP + ("L+B+l", "R+B+X", "L+B+X", "U+B+X"),
        goal_x=(310, 382),
        goal_y=(95, 144),
        goal_grounded=False,
        chunk=3,
        width=280,
        tube=95.0,
        speed_weight=14.0,
        lookahead_segs=2,
        watch=_WATCH_IFRAMES,
        energy_weight=4.5,
        max_damage=74,
        max_frames=250,
        max_drop=120,
        miss_cost=14.0,
        footing_quota=0.28,
    )
    try:
        _sn_beam(session, leg3_top, label=f"{label}_leg3_top")
    except TimeoutError:
        try:
            _sn_beam(session, replace(leg3_top, max_damage=115, max_frames=280), label=f"{label}_leg3_top_fb")
        except TimeoutError:
            _sn_beam(
                session,
                BeamSpec(
                    room=ROOM_FIREFLEA,
                    guide=((st.samus_x, st.samus_y), (385, 420), (464, 348), (464, 315)),
                    chords=_DASH_CLIMB_10_PUMP,
                    goal_x=(420, 496),
                    goal_y=(290, 355),
                    chunk=3,
                    width=220,
                    tube=105.0,
                    speed_weight=14.0,
                    energy_weight=2.5,
                    max_damage=80,
                    max_frames=180,
                    max_drop=120,
                    miss_cost=14.0,
                    footing_quota=0.28,
                ),
                label=f"{label}_leg3a",
            )
            st = session.state
            _sn_beam(
                session,
                BeamSpec(
                    room=ROOM_FIREFLEA,
                    guide=((st.samus_x, st.samus_y), (390, 290), (324, 240), (336, 196), (384, 175), (384, 132)),
                    chords=_DASH_CLIMB_PUMP,
                    goal_x=(310, 410),
                    goal_y=(95, 148),
                    chunk=3,
                    width=240,
                    tube=105.0,
                    speed_weight=12.0,
                    energy_weight=2.5,
                    max_damage=100,
                    max_frames=240,
                    max_drop=120,
                    miss_cost=14.0,
                    footing_quota=0.28,
                ),
                label=f"{label}_leg3b",
            )

    cap_r128 = 0x10002 + 2 * (6 * 48 + 1)
    st = session.state
    door_spec = BeamSpec(
        room=ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (260, 132), (120, 132), (24, 132)),
        chords=_WEST_PUMP_CHORDS + ("L+B+l",),
        goal="door",
        goal_x=(12, 48),
        goal_y=(90, 160),
        chunk=3,
        width=240,
        tube=105.0,
        speed_weight=16.0,
        energy_weight=2.5,
        max_damage=85,
        max_frames=190,
        extra_frames=16,
        watch=((cap_r128, 0x1000), (0x0CCE, 1), (0x0915, 4), (ADDR_SPEED_COUNTER, 256)),
        reward=(
            (cap_r128, 0x1000, 8, 160.0),
            (cap_r128, 0x1000, 0, 240.0),
            (ADDR_SPEED_COUNTER, 256, 2, 40.0),
        ),
    )
    return _sn_door_leg(session, (door_spec,), ROOM_SPRING_BALL_MAZE, label=f"{label}_door", keep=6)


def play_sn_spring_ball_maze_to_three_musketeers(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3j: Spring Ball Maze (0xB510 -> 0xB656) west spike crossing + shaft climb under 20 E/s HELL heat."""
    label = "sn_rbo_spring_ball_maze"
    require_room(session, ROOM_SPRING_BALL_MAZE, label)
    ensure_beam_ready(session, label=label)

    if session.state.vertical_direction != 0:
        for k in range(16):
            st_e = session.state
            if st_e.vertical_direction == 0 and st_e.samus_y >= 390:
                break
            hold(session, 1, "LEFT", "B", *(("L",) if k == 0 else ()), reason=f"{label}_land")

    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_SPRING_BALL_MAZE,
            guide=((st.samus_x, st.samus_y), (350, 415), (240, 420), (144, 410)),
            chords=_WEST_PUMP_CHORDS,
            goal_x=(105, 185),
            goal_y=(340, 445),
            chunk=3,
            width=220,
            tube=115.0,
            speed_weight=12.0,
            energy_weight=3.0,
            max_damage=75,
            max_frames=180,
        ),
        label=f"{label}_west",
    )
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_SPRING_BALL_MAZE,
            guide=((st.samus_x, st.samus_y), (144, 320), (144, 260), (88, 225), (144, 155), (144, 128)),
            chords=_BASE_MOTION,
            goal_x=(104, 185),
            goal_y=(96, 148),
            chunk=3,
            width=180,
            tube=95.0,
            energy_weight=2.5,
            max_damage=105,
            max_frames=260,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.28,
        ),
        label=f"{label}_climb",
    )
    st = session.state
    door_spec = BeamSpec(
        room=ROOM_SPRING_BALL_MAZE,
        guide=((st.samus_x, st.samus_y), (80, 132), (24, 132)),
        chords=_WEST_PUMP_CHORDS,
        goal="door",
        goal_x=(12, 48),
        goal_y=(90, 160),
        chunk=3,
        width=120,
        tube=90.0,
        energy_weight=2.5,
        max_damage=65,
        max_frames=140,
    )
    return _sn_door_leg(session, (door_spec,), ROOM_THREE_MUSKETEERS, label=f"{label}_door", keep=4)


def _try_sn_o41_to_r44(session: ControllerSession, *, label: str) -> bool:
    """HELL fastcore air-morph drop from over c41 (x~630..652, y<=622) cleanly through r44 acid tunnel to x<=388!"""
    import numpy as np

    if not hasattr(session, "env"):
        return False
    saved = session.env.em.get_state()
    hp0 = session.state.health
    backend = state_backend(saved)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=env_rom_path(session.env))

    a_lb = snes_action("LEFT", "B")
    a_lba = snes_action("LEFT", "B", "A")
    a_l = snes_action("LEFT")
    a_d = snes_action("DOWN")
    a_a = snes_action("A")
    a_ld = snes_action("LEFT", "DOWN")
    a_n = snes_action()

    def u16(addr: int) -> int:
        r = look.get_ram()
        return int(r[addr]) | (int(r[addr + 1]) << 8)

    best_acts: list[np.ndarray] | None = None
    best_key: tuple[int, int] | None = None  # (dmg, total_frames)
    best_hp = 0
    try:
        look.reset()
        for pre_a in (0, 2, 4, 6):
            air_range = range(18, 37, 1) if pre_a == 0 else range(12, 38, 2)
            for air_f in air_range:
                for seq in (
                    (a_d, a_a, a_ld, a_ld),
                    (a_d, a_a, a_ld, a_ld, a_ld, a_ld),
                    (a_d, a_n, a_d, a_ld, a_ld),
                ):
                    look.em.set_state(saved)
                    acts: list[np.ndarray] = []
                    for _ in range(pre_a):
                        look.step(a_lba)
                        acts.append(a_lba)
                    for _ in range(air_f):
                        look.step(a_lb)
                        acts.append(a_lb)
                    for a in seq:
                        look.step(a)
                        acts.append(a)
                    ok = False
                    for step_i in range(185):
                        look.step(a_lb)
                        acts.append(a_lb)
                        hp = u16(0x09C2)
                        if hp <= 30 or (best_key is not None and (hp0 - hp) > best_key[0] + 15):
                            break
                        sx, sy = u16(0x0AF6), u16(0x0AFA)
                        if sx <= 388 and sy >= 695:
                            ok = True
                            break
                    if ok:
                        hp = u16(0x09C2)
                        dmg = hp0 - hp
                        key = (dmg, len(acts))
                        if best_key is None or key < best_key:
                            best_key = key
                            best_acts = acts
                            best_hp = hp
    finally:
        look.close()

    if best_acts is None:
        return False
    print(f"[{label}] HELL fastcore o41->r44 drop: {len(best_acts)}f (E={best_hp}, dmg={hp0 - best_hp})", flush=True)
    for act in best_acts:
        session.step(act, f"{label}_o41_fast_r44")
    return True


def play_sn_three_musketeers_to_single_chamber(session: ControllerSession) -> SuperMetroidState:
    """Act 4.3k: Three Musketeers' Room (0xB656 -> 0xAD5E) slalom + r44 acid mockball + 3 chimneys -> Single Chamber!"""
    from super_metroid.routes.rooms.norfair import prkd_escape as pe

    label = "sn_rbo_three_musketeers"
    require_room(session, ROOM_THREE_MUSKETEERS, label)
    ensure_beam_ready(session, label=label)
    # Empty Reserve manually on safe entry sill so Samus has full HP buffer for r44 acid + 3 chimneys (and R==0 for CF!).
    if session.state.reserve_health >= 50 and session.state.health <= session.state.max_health - 150:
        play_manual_reserve_refill(session, label=f"{label}_refill")
    if session.state.reserve_health == 0 and 56 <= session.state.health < 750 and _has_cf_ammo(session.state):
        for _ in range(18):
            if session.state.vertical_direction == 0:
                break
            hold(session, 1, reason=f"{label}_cf_land")
        play_crystal_flash(session, heat_rate=20.0, wait_drain=True, max_wait_frames=2600, label=f"{label}_cf")

    # 1. Fast 2-leg dry-air slalom (u56->o51, u46->air o41) + fastcore air-morph drop through r44 acid tunnel!
    slalom_chords = with_pumps(("-", "L", "R", "A", "B", "L+B", "R+B", "L+A", "B+A", "L+B+A", "R+B+A", "D", "L+D"))
    fast_hops = (
        ("u56_o51", ((910, 665), (860, 668), (835, 592), (790, 592)), (758, 808), (555, 625), 190, 90),
        ("u46_o41", ((744, 672), (696, 672), (675, 592), (632, 595)), (612, 646), (555, 608), 200, 90),
    )
    fast_ok = True
    for hop_name, pts, gx, gy, mf, md in fast_hops:
        st = session.state
        try:
            _sn_beam(
                session,
                BeamSpec(
                    room=ROOM_THREE_MUSKETEERS,
                    guide=((st.samus_x, st.samus_y),) + pts,
                    chords=slalom_chords,
                    goal="region",
                    goal_x=gx,
                    goal_y=gy,
                    goal_grounded=False,
                    chunk=2,
                    width=240,
                    per_cell=24,
                    tube=120.0,
                    speed_weight=18.0 if hop_name == "u46_o41" else 16.0,
                    watch=_WATCH_IFRAMES,
                    energy_weight=4.0,
                    max_damage=md,
                    max_frames=mf,
                ),
                label=f"{label}_{hop_name}",
            )
        except TimeoutError:
            fast_ok = False
            break
    if not fast_ok:
        east_chords = ("-", "L", "R", "A", "B", "L+B", "R+B", "L+A", "B+A", "L+B+A", "R+B+A", "L+B+X")
        hops = (
            ("u56", ((945, 655), (896, 668), (856, 668)), (836, 886), (635, 708), 115, 40, east_chords),
            ("o51", ((848, 592), (792, 592)), (756, 802), (555, 628), 130, 45, east_chords + ("D", "L+D")),
            ("u46", ((784, 668), (744, 672), (696, 672)), (680, 728), (645, 708), 130, 45, east_chords + ("D", "L+D")),
            ("o41", ((684, 592), (636, 592)), (608, 644), (565, 616), 130, 45, east_chords),
        )
        for hop_name, pts, gx, gy, mf, md, h_chords in hops:
            if session.state.samus_x <= gx[1]:
                continue
            st = session.state
            hop_spec = BeamSpec(
                room=ROOM_THREE_MUSKETEERS,
                guide=((st.samus_x, st.samus_y),) + pts,
                chords=h_chords,
                goal_x=gx,
                goal_y=gy,
                chunk=3,
                width=220,
                tube=120.0,
                speed_weight=16.0,
                watch=_WATCH_IFRAMES,
                energy_weight=6.0,
                max_damage=md,
                max_frames=mf,
            )
            try:
                _sn_beam(session, hop_spec, label=f"{label}_{hop_name}")
            except TimeoutError:
                _sn_beam(
                    session,
                    replace(hop_spec, chords=h_chords + ("D", "L+D"), width=260, max_damage=md + 85, max_frames=mf + 80),
                    label=f"{label}_{hop_name}_fb",
                )

    if not _try_sn_o41_to_r44(session, label=label):
        for _ in range(90):
            st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
            if st.samus_y >= 695 and st.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(st, 584, tol=8, dash=False), reason=f"{label}_drop_r44")
        if session.state.samus_x > 388:
            for f in range(14):
                st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
                if is_morph(st.pose):
                    break
                hold(session, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_fast_morph")
            if not is_morph(session.state.pose):
                morph_pose_confirmed(session, label=f"{label}_morph")
            for _ in range(180):
                st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
                if st.samus_x <= 388:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_roll_r44")

    # Instant crouch-jump out of the 140 E/s acid!
    hold(session, 2, "UP", reason=f"{label}_acid_crouch")
    for _ in range(18):
        st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
        if st.pose == 0x28:
            break
        steer = ("RIGHT",) if st.samus_x < 378 else (("LEFT",) if st.samus_x > 390 else ())
        hold(session, 1, *steer, reason=f"{label}_wait_crouch")
    for _ in range(35):
        st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_y <= 645:
            break
        steer = ("RIGHT",) if st.samus_x < 378 else (("LEFT",) if st.samus_x > 388 else ())
        hold(session, 1, *steer, "B", "A", reason=f"{label}_acid_exit")
    ensure_beam_ready(session, label=label)

    # 2. Climb the 3 staggered chimneys (c18 -> c24 -> c18) + shoot r10..12 + west door into 10 E/s Single Chamber!
    def _ninja_watch(y_lo: int, y_hi: int) -> tuple[tuple[int, int], ...]:
        ram = session.env.get_ram()
        out_w: list[tuple[int, int]] = []
        for i in range(min(session.state.num_enemies, 16)):
            base = 0x0F78 + i * 0x40
            eid = int(ram[base]) | (int(ram[base + 1]) << 8)
            ey = int(ram[base + 6]) | (int(ram[base + 7]) << 8)
            if eid in (0xEBBF, 0xEBFF, 0xDA3F) and y_lo <= ey <= y_hi:
                out_w.append((base + 2, 16))
                out_w.append((base + 6, 16))
        return tuple(out_w)

    cap_r130 = 0x10002 + 2 * (6 * 64 + 17)
    r10_chords = _DASH_CLIMB + ("U+B+X", "U+B+A+X", "U+X", "U+A+X", "L+B+X", "L+B+A+X", "L+X")
    r10_watch = (
        (0x10002 + 2 * (12 * 64 + 23), 1),
        (0x10002 + 2 * (11 * 64 + 23), 1),
        (0x10002 + 2 * (10 * 64 + 23), 1),
    )
    r10_reward = (
        (0x10002 + 2 * (12 * 64 + 23), 1, 0, 50.0),
        (0x10002 + 2 * (11 * 64 + 23), 1, 0, 70.0),
        (0x10002 + 2 * (10 * 64 + 23), 1, 0, 100.0),
    )
    cap_watch = ((cap_r130, 0x1000), (0x0CCE, 1), (0x0915, 4))
    cap_reward = ((cap_r130, 0x1000, 8, 180.0), (cap_r130, 0x1000, 0, 260.0))

    st0 = session.state
    kh12 = _ninja_watch(320, 580)
    try:
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_THREE_MUSKETEERS,
                guide=(
                    (st0.samus_x, st0.samus_y),
                    (350, 625), (296, 610), (296, 540),
                    (324, 515), (364, 515), (392, 496), (392, 405),
                ),
                chords=_DASH_CLIMB,
                goal_x=(376, 408),
                goal_y=(380, 422),
                chunk=3,
                width=260,
                tube=115.0,
                speed_weight=14.0,
                lookahead_segs=2,
                watch=_WATCH_IFRAMES + kh12,
                energy_weight=5.0,
                max_damage=120,
                max_frames=260,
                max_drop=120,
                miss_cost=14.0,
                footing_quota=0.28,
            ),
            label=f"{label}_c12",
        )
    except TimeoutError:
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_THREE_MUSKETEERS,
                guide=((st0.samus_x, st0.samus_y), (350, 625), (296, 610), (296, 540), (316, 520)),
                chords=_DASH_CLIMB_10,
                goal_x=(284, 340),
                goal_y=(495, 530),
                chunk=3,
                width=200,
                tube=95.0,
                speed_weight=12.0,
                watch=_WATCH_IFRAMES + kh12,
                energy_weight=5.0,
                max_damage=95,
                max_frames=200,
                max_drop=120,
                miss_cost=16.0,
                footing_quota=0.28,
            ),
            label=f"{label}_c1",
        )
        sc = session.state
        kh2 = _ninja_watch(220, 560)
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_THREE_MUSKETEERS,
                guide=((sc.samus_x, sc.samus_y), (345, 515), (392, 492), (392, 412), (374, 392)),
                chords=_DASH_CLIMB,
                goal_x=(346, 380),
                goal_y=(356, 396),
                chunk=2,
                width=240,
                tube=110.0,
                speed_weight=12.0,
                watch=_WATCH_IFRAMES + kh2,
                energy_weight=5.0,
                max_damage=120,
                max_frames=240,
                max_drop=120,
                miss_cost=14.0,
                footing_quota=0.28,
            ),
            label=f"{label}_c2",
        )

    s3 = session.state
    kh3 = _ninja_watch(180, 420)
    c3_spec = BeamSpec(
        room=ROOM_THREE_MUSKETEERS,
        guide=((s3.samus_x, s3.samus_y), (390, 368), (345, 355), (296, 355), (296, 284), (340, 256)),
        chords=_DASH_CLIMB + ("L+B+X", "L+X"),
        goal_x=(332, 372),
        goal_y=(235, 266),
        chunk=3,
        width=280,
        tube=140.0,
        speed_weight=14.0,
        watch=_WATCH_IFRAMES + kh3,
        energy_weight=5.0,
        max_damage=170,
        max_frames=260,
        max_drop=120,
        miss_cost=14.0,
        footing_quota=0.28,
    )
    try:
        _sn_beam(session, c3_spec, label=f"{label}_c3")
    except TimeoutError:
        _sn_beam(
            session,
            replace(c3_spec, chords=r10_chords, width=300, energy_weight=5.0, max_damage=200, max_frames=260),
            label=f"{label}_c3_fb",
        )
    st_r = session.state
    top_kh = _ninja_watch(180, 340)
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_THREE_MUSKETEERS,
            guide=((st_r.samus_x, st_r.samus_y), (368, 255), (384, 232), (384, 175), (352, 136)),
            chords=r10_chords,
            goal_x=(315, 362),
            goal_y=(95, 142),
            chunk=3,
            width=220,
            tube=110.0,
            speed_weight=14.0,
            watch=r10_watch + top_kh + _WATCH_IFRAMES,
            reward=r10_reward,
            energy_weight=5.0,
            max_damage=130,
            max_frames=280,
            max_drop=120,
            miss_cost=14.0,
            footing_quota=0.28,
        ),
        label=f"{label}_r10",
    )
    st = session.state
    door_spec = BeamSpec(
        room=ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (312, 139), (272, 139)),
        chords=with_pumps(("B", "L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+A+X", "R+B", "L", "A")),
        goal="door",
        goal_x=(260, 295),
        goal_y=(90, 160),
        chunk=2,
        width=180,
        tube=90.0,
        speed_weight=14.0,
        energy_weight=2.5,
        max_damage=90,
        max_frames=140,
        extra_frames=14,
        watch=cap_watch + _WATCH_IFRAMES,
        reward=cap_reward,
    )
    return _sn_door_leg(session, (door_spec,), ROOM_SINGLE_CHAMBER, label=f"{label}_door", keep=6)


# ---------------------------------------------------------------------------
# Batch 4: Single Chamber (0xAD5E) -> Upper Norfair (10 E/s) -> Glass Tunnel (0xCEFB)
# ---------------------------------------------------------------------------


def play_sn_single_chamber_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4a: Single Chamber return (0xAD5E -> 0xACB3) under 10 E/s HELL heat (no Space Jump)."""
    from super_metroid.routes.rooms.norfair import business_frog as bf

    label = "sn_rbo_single_chamber"
    require_room(session, ROOM_SINGLE_CHAMBER, label)
    ensure_beam_ready(session, label=label)

    # 1. Climb 3-step stairs onto c81 runway and fast-drop through c79..80 crumble stack.
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_SINGLE_CHAMBER,
            guide=((st.samus_x, st.samus_y), (1440, 123), (1405, 107), (1350, 91), (1314, 91)),
            chords=with_pumps(("-", "L", "L+B", "L+B+A", "L+A", "A")),
            goal="region",
            goal_x=(1304, 1326),
            goal_y=(86, 95),
            goal_grounded=True,
            chunk=2,
            width=180,
            tube=85.0,
            speed_weight=12.0,
            energy_weight=2.0,
            max_damage=45,
            max_frames=140,
        ),
        label=f"{label}_stairs",
    )
    bf._search_fast_crumble_drop(session, room_id=ROOM_SINGLE_CHAMBER, label=f"{label}_drop")

    # 2. Jump over c71/c67, dual-bomb c61, sprint through; then c57/c53 + dual-bomb c48!
    for tag, jxr, wcol, wx, px, sats, fb_guide, fb_gx, fb_px in (
        ("c61", (1220, 1214, 1208, 1202, 1196), 61, 1008, 990, (28, 32, 36, 40, 44, 48, 52),
         ((1210, 185), (1140, 110), (1075, 110), (1004, 187)), (994, 1020), 970),
        ("c48", (992, 986, 980, 974, 968), 48, 800, 780, (28, 32, 36, 40, 44, 48, 52, 56),
         ((920, 110), (855, 110), (796, 187)), (786, 812), 762),
    ):
        if not bf._search_bomb_wall_pass(
            session,
            room_id=ROOM_SINGLE_CHAMBER,
            jump_x_range=jxr,
            j_frames_range=(16, 18, 20, 22, 24, 26),
            wall_col=wcol,
            wall_x=wx,
            pass_x=px,
            sprint_ats=sats,
            label=f"{label}_{tag}",
        ):
            st_fb = session.state
            _sn_beam(
                session,
                BeamSpec(
                    room=ROOM_SINGLE_CHAMBER,
                    guide=((st_fb.samus_x, st_fb.samus_y),) + fb_guide,
                    chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
                    goal_x=fb_gx,
                    goal_y=(176, 196),
                    goal_grounded=True,
                    chunk=3,
                    width=200,
                    tube=110.0,
                    energy_weight=2.0,
                    max_damage=85,
                    max_frames=320,
                ),
                label=f"{label}_to_{tag}_fb",
            )
            rr._morph_bomb_through(
                session, tile_row=11, tile_col=wcol, approach_x=wx - 4, direction="LEFT",
                pass_x=fb_px, label=f"{label}_b{wcol}_fb",
            )
            stand_fully(session, label=f"{label}_s{wcol}_fb")
            ensure_beam_ready(session, label=label)

    # 3. Mockball west through r08 tunnel to c14, then west door into 0xACB3 Bubble Mountain!
    st = session.state
    try:
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_SINGLE_CHAMBER,
                guide=((st.samus_x, st.samus_y), (725, 165), (665, 122), (615, 137), (480, 137), (340, 137), (216, 137)),
                chords=("-", "L", "L+B", "L+B+A", "L+A", "A", "D", "L+D", "D+A", "L+B+D"),
                goal="region",
                goal_x=(206, 224),
                goal_y=(130, 148),
                goal_grounded=False,
                chunk=2,
                width=200,
                per_cell=20,
                tube=95.0,
                speed_weight=10.0,
                energy_weight=2.0,
                max_damage=65,
                max_frames=240,
            ),
            label=f"{label}_mockball",
        )
    except TimeoutError:
        st = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_SINGLE_CHAMBER,
                guide=((st.samus_x, st.samus_y), (660, 155), (596, 132), (556, 139)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
                goal_x=(544, 572),
                goal_y=(115, 146),
                goal_grounded=True,
                chunk=3,
                width=160,
                tube=95.0,
                energy_weight=2.0,
                max_damage=65,
                max_frames=200,
            ),
            label=f"{label}_to_tunnel_fb",
        )
        morph_pose_confirmed(session, label=f"{label}_morph_fb")
        for _ in range(240):
            st = check_alive_and_room(session, (ROOM_SINGLE_CHAMBER,), label=label)
            if st.samus_x <= 228:
                break
            hold(session, 1, "LEFT", reason=f"{label}_roll_fb")

    st = session.state
    cap = 0x10002 + 2 * (6 * 96 + 1)
    door_chords = (
        "-", "L", "R", "U", "L+U", "R+U", "A", "L+A", "R+A", "U+A", "L+U+A",
        "L+B", "L+B/L+B+l", "L+A+B", "R+B", "R+A+B", "L+B+X", "L+A+X", "L+B+A+X", "L+X",
    )
    door_spec = BeamSpec(
        room=ROOM_SINGLE_CHAMBER,
        guide=((st.samus_x, st.samus_y), (201, 148), (165, 139), (130, 139), (20, 139)),
        chords=door_chords,
        goal="door",
        goal_x=(12, 52),
        goal_y=(100, 155),
        chunk=2,
        width=240,
        per_cell=22,
        tube=115.0,
        speed_weight=14.0,
        energy_weight=4.5,
        max_damage=42,
        max_frames=260,
        extra_frames=16,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
    )
    door_dip = replace(
        door_spec,
        guide=((st.samus_x, st.samus_y), (176, 180), (170, 255), (156, 175), (128, 139), (20, 139)),
        max_damage=48,
    )
    return _sn_door_leg(session, (door_spec, door_dip), ROOM_BUBBLE, label=f"{label}_door", keep=6)


def play_sn_bubble_to_un_farm(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4b: Bubble Mountain (0xACB3 -> 0xAF72) under 10 E/s HELL heat (low-HP Bat Cave 5-stack Gamet refill + 1 PB at r42)."""
    from super_metroid.routes.skills.beam import live_drops
    from super_metroid.routes.super_norfair_rbo.norfair_upper import play_sn_bat_cave_to_bubble

    label = "sn_rbo_bubble_return"
    require_room(session, ROOM_BUBBLE, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 0. If entering low-HP (<130 E) with the top-right Bat Cave door already open (Act 3B),
    #    dip into Bat Cave (0xB07A), farm the 5-stack 0xF213 Gamet pipe to E>=500 (+full M/S!),
    #    and return to Bubble Mountain top-right (472, 133) already above the dividing wall!
    bat_door_open = bool(int(env.get_ram()[0xD8B0 + (0x54 >> 3)]) & (1 << (0x54 & 7)))
    if session.state.health < 130 and session.state.samus_x > 245 and bat_door_open:
        st0 = session.state
        cap_bat = 0x10002 + 2 * (6 * 32 + 30)
        bat_chords = with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B",
            "L+A+B", "R+A+B", "R+X", "R+B+X", "R+A+X", "R+B+A+X",
        ))
        _sn_door_leg(
            session,
            (BeamSpec(
                room=ROOM_BUBBLE,
                guide=((st0.samus_x, st0.samus_y), (400, 350), (360, 240), (360, 138), (470, 139)),
                chords=bat_chords,
                goal="door",
                goal_x=(460, 512),
                goal_y=(96, 168),
                chunk=2,
                width=220,
                per_cell=24,
                tube=130.0,
                speed_weight=14.0,
                energy_weight=3.0,
                max_damage=45,
                max_frames=180,
                extra_frames=12,
                watch=((cap_bat, 0x1000), (0x0CCE, 1)),
                reward=((cap_bat, 0x1000, 8, 160.0), (cap_bat, 0x1000, 0, 240.0)),
            ),),
            0xB07A,
            label=f"{label}_to_bat",
            keep=4,
        )
        ensure_beam_ready(session, label=label)
        b1 = 0x10002 + 2 * (17 * 16 + 9)
        b2 = 0x10002 + 2 * (10 * 16 + 10)
        st_b = session.state
        climb_chords = with_pumps((
            "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
            "U+X", "U+A", "U+A+X", "U+R+A+X", "r+R+B+X", "r+R+A+X", "r+R+B+A+X",
            "R+X", "R+B+X", "R+A+X", "X",
        ))
        _sn_beam(
            session,
            BeamSpec(
                room=0xB07A,
                guide=((st_b.samus_x, st_b.samus_y), (110, 395), (150, 370), (152, 300), (154, 240), (164, 190), (170, 145), (185, 139)),
                chords=climb_chords,
                goal="region",
                goal_x=(152, 215),
                goal_y=(115, 146),
                goal_grounded=True,
                watch=((b1, 0x1000), (b2, 0x1000), (0x0CCE, 16)),
                reward=((b1, 0x1000, 0, 260.0), (b2, 0x1000, 0, 260.0)),
                chunk=3,
                width=260,
                per_cell=26,
                tube=110.0,
                max_drop=72,
                miss_cost=16.0,
                speed_weight=20.0,
                energy_weight=6.0,
                max_damage=47,
                max_frames=280,
            ),
            label=f"{label}_bat_climb",
        )
        # Hop left over c10 shaft mouth onto solid c08 lip (x=123..128) and farm 5-stack 0xF213 Gamets!
        for f in range(55):
            st_h = check_alive_and_room(session, (0xB07A,), label=label)
            if 122 <= st_h.samus_x <= 132 and st_h.samus_y <= 142 and st_h.vertical_direction == 0:
                break
            if f < 8:
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_bat_hop")
            elif st_h.samus_x > 130:
                hold(session, 1, "LEFT", reason=f"{label}_bat_l")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_bat_r")
        ensure_beam_ready(session, label=label)
        for f in range(6500):
            st_z = check_alive_and_room(session, (0xB07A,), label=label)
            if st_z.health >= 500:
                break
            ram = env.get_ram()
            vis = sum(
                1 for i in range(0, 5)
                if (int(ram[0x0F78 + i * 0x40 + 6]) | (int(ram[0x0F78 + i * 0x40 + 7]) << 8)) < 170
                and (int(ram[0x0F78 + i * 0x40 + 20]) | (int(ram[0x0F78 + i * 0x40 + 21]) << 8)) > 0
            )
            drops = [d for d in live_drops(ram, include_enemy_drops=True) if 60 <= d[1] <= 150 and 95 <= d[2] <= 175]
            if drops and vis == 0:
                fast_select_weapon(session, 4, label=f"{label}_bat_gr")
                for _ in range(6):
                    if session.state.facing_left and session.state.pose not in (37, 38):
                        break
                    hold(session, 1, "LEFT", reason=f"{label}_bat_gf")
                for _ in range(len(drops) + 2):
                    cur_d = [d for d in live_drops(env.get_ram(), include_enemy_drops=True) if 60 <= d[1] <= 150]
                    if not cur_d:
                        break
                    dy = cur_d[0][2] - session.state.samus_y
                    aim = ("L",) if dy > 8 else (("R",) if dy < -14 else ())
                    for _ in range(6):
                        if read_wram_u16(env, 0x0D32) == 0xC4F0:
                            break
                        hold(session, 1, reason=f"{label}_bat_gid")
                    if aim:
                        hold(session, 1, *aim, reason=f"{label}_bat_ga")
                    for _ in range(12):
                        hold(session, 1, *aim, "X", reason=f"{label}_bat_gx")
                    hold(session, 4, reason=f"{label}_bat_grl")
                hold(session, 2, "Y", reason=f"{label}_bat_gb")
                continue
            if st_z.samus_x < 123:
                hold(session, 1, "RIGHT", reason=f"{label}_bat_p")
            elif st_z.samus_x > 128:
                hold(session, 1, "LEFT", reason=f"{label}_bat_p")
            elif not st_z.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_bat_f")
            else:
                hold(session, 1, *(["X"] if f % 4 == 0 else []), reason=f"{label}_bat_sh")
        play_sn_bat_cave_to_bubble(session)
        ensure_beam_ready(session, label=label)

    # 1. Climb/cross over dividing pillar (x <= 250, y <= 175).
    if session.state.samus_x > 245 and session.state.samus_y < 672:
        st = session.state
        chords = with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B",
            "L+A+B", "R+A+B", "L+B+X", "L+A+X", "L+B+A+X", "L+X",
        ))
        guide = (
            ((st.samus_x, st.samus_y), (390, 125), (310, 125), (235, 135))
            if st.samus_y < 200
            else ((st.samus_x, st.samus_y), (400, 340), (360, 240), (350, 135), (235, 135))
        )
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_BUBBLE,
                guide=guide,
                chords=chords,
                goal="region",
                goal_x=(180, 250),
                goal_y=(90, 175),
                goal_grounded=False,
                chunk=2,
                width=240,
                per_cell=24,
                tube=130.0,
                speed_weight=15.0,
                energy_weight=3.0,
                max_damage=45,
                max_frames=180,
            ),
            label=f"{label}_chimney",
        )

    # 2. Freefall + midair PB on r42 c04 + chute to y >= 752!
    if session.state.samus_y < 674:
        pb0 = session.state.power_bombs
        pb_laid = read_room_tile_type(env, 42, 4) == 0
        pb_wait = 0
        down_t = 0
        for _ in range(280):
            st_f = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
            if st_f.samus_y >= 674:
                break
            tx = 195 if st_f.samus_y < 240 else (122 if st_f.samus_y < 510 else (92 if st_f.samus_y < 580 else 72))
            if pb_laid and st_f.samus_y >= 640:
                pb_wait += 1
                if pb_wait >= 130 and read_room_tile_type(env, 42, 4) != 0 and st_f.power_bombs > 0:
                    pb_laid = False
                    pb_wait = 0
                    pb0 = st_f.power_bombs
                    continue
                steer = ("LEFT",) if st_f.samus_x > 72 else ("RIGHT",) if st_f.samus_x < 71 else ()
                hold(session, 1, *(("Y",) + steer if st_f.selected_item != 0 else steer), reason=f"{label}_pb_wait")
                continue
            if not pb_laid and not is_morph(st_f.pose) and st_f.samus_y >= 175 and st_f.samus_x <= 245:
                btns = ("DOWN",) if down_t % 2 == 0 else ()
                down_t += 1
                hold(session, 1, *btns, reason=f"{label}_morph_fall")
                continue
            steer = ("LEFT",) if st_f.samus_x > tx + 2 else (("RIGHT",) if st_f.samus_x < tx - 2 else ())
            if pb_laid:
                hold(session, 1, *(("Y",) + steer if st_f.selected_item != 0 else steer), reason=f"{label}_pb_fall")
                continue
            if is_morph(st_f.pose) and st_f.power_bombs == 0:
                # r42 c4..5 are type-0xC shot blocks: break cleanly with regular Morph Bomb (0 PB needed!).
                if st_f.selected_item != 0:
                    hold(session, 1, "Y", *steer, reason=f"{label}_sel_mb")
                elif st_f.samus_y >= 640 and pb_wait % 28 == 0:
                    hold(session, 1, "X", *steer, reason=f"{label}_lay_mb")
                    pb_wait += 1
                else:
                    hold(session, 1, *steer, reason=f"{label}_wait_mb")
                    if st_f.samus_y >= 640:
                        pb_wait += 1
                continue
            if is_morph(st_f.pose) and st_f.selected_item != 3:
                hold(session, 1, "SELECT", *steer, reason=f"{label}_sel_pb")
                hold(session, 1, *steer, reason=f"{label}_sel_rel")
                continue
            if is_morph(st_f.pose) and st_f.selected_item == 3 and st_f.samus_y >= 500:
                hold(session, 1, "X", *steer, reason=f"{label}_lay_pb")
                if session.state.power_bombs < pb0:
                    pb_laid = True
                continue
            hold(session, 1, *steer, reason=f"{label}_freefall")
        else:
            raise TimeoutError(f"{label}: failed to break r42 PB floor at ({session.state.samus_x},{session.state.samus_y})")

    for _ in range(95):
        st_c = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
        if st_c.samus_y >= 752:
            break
        steer = ("LEFT",) if st_c.samus_x > 73 else ("RIGHT",) if st_c.samus_x < 70 else ()
        hold(session, 1, *steer, reason=f"{label}_chute")

    # 3. Clear r52 lip and exit bottom-left blue door into 0xAF72 Upper Norfair Farming!
    cap = 0x10002 + 2 * (56 * 32 + 1)
    st_l = session.state
    door_spec = BeamSpec(
        room=ROOM_BUBBLE,
        guide=((st_l.samus_x, st_l.samus_y), (102, 825), (104, 868), (64, 907), (18, 907)),
        chords=with_pumps((
            "-", "L", "R", "U", "L+U", "R+U", "R+B", "R+B+A",
            "L+B", "L+B+X", "L+X", "L+A", "L+A+B", "L+B+A+X", "R+A", "D",
        )),
        goal="door",
        goal_x=(10, 48),
        goal_y=(885, 920),
        chunk=2,
        width=240,
        per_cell=24,
        tube=100.0,
        speed_weight=14.0,
        energy_weight=2.5,
        max_damage=68,
        max_frames=190,
        extra_frames=16,
        watch=_WATCH_IFRAMES + ((cap, 0x1000), (0x0CCE, 1), (0x0A1C, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 8, 220.0), (cap, 0x1000, 0, 320.0)),
    )
    return _sn_door_leg(session, (door_spec,), ROOM_UPPER_NORFAIR_FARM, label=f"{label}_door", keep=6)


def play_sn_un_farm_to_frog_speedway(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4c: Upper Norfair Farming Room (0xAF72 -> 0xB106) — solid c20 Grapple Gamet farm + CF #2 + Act 5 stock -> Frog Speedway!"""
    from super_metroid.routes.rooms.norfair import business_frog as bf
    from super_metroid.routes.skills.beam import live_drops

    label = "sn_rbo_un_farm"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    # Under Act 5-Pre (Landing Site Crystal Spark + Gunship refill), Act 4 exit only needs to reach
    # 0xCEFB alive (~215 HP from here to Glass Tunnel); E>=310 leaves ~95+ HP at 0xCEFB with zero farming!
    if session.state.reserve_health > 0 and session.state.health < 310:
        play_manual_reserve_refill(session, label=f"{label}_empty_r")
    st0 = session.state
    if st0.health >= 310:
        return bf.play_un_farm_to_frog_speedway(session)

    ensure_beam_ready(session, label=label)
    env = session.env

    def _to_c20(tag: str) -> None:
        for k in range(120):
            s = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM,), label=label)
            if s.samus_x >= 352 and s.samus_y <= 398 and s.vertical_direction == 0:
                break
            btns = ["RIGHT", "B"]
            if (s.samus_y > 396 or (264 <= s.samus_x <= 326)) and (s.vertical_direction == 1 or (s.vertical_direction == 0 and k % 6 < 4)):
                btns.append("A")
            if k % 5 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_{tag}_c20")

    def _farm_c20(stop_fn: Any, max_f: int, tag: str) -> None:
        """Farm the 5-stack 0xF213 pipe at (304,448) from solid c20 (x=352..362, >=48px outside spawn radius) + L+X Grapple!"""
        _to_c20(tag)
        ensure_beam_ready(session, label=label)
        for f in range(max_f):
            st_z = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM,), label=label)
            if stop_fn(st_z):
                break
            ram = env.get_ram()
            e0_hp = int(ram[0x0F78 + 20]) | (int(ram[0x0F78 + 21]) << 8)
            e0_x = int(ram[0x0F78 + 2]) | (int(ram[0x0F78 + 3]) << 8)
            if e0_hp > 0 and e0_x < 445:
                hold(session, 1, "RIGHT", *(["X"] if f % 4 == 0 else []), reason=f"{label}_{tag}_e0")
                continue
            vis = sum(
                1 for i in range(1, 6)
                if (int(ram[0x0F78 + i * 0x40 + 6]) | (int(ram[0x0F78 + i * 0x40 + 7]) << 8)) < 432
                and (int(ram[0x0F78 + i * 0x40 + 20]) | (int(ram[0x0F78 + i * 0x40 + 21]) << 8)) > 0
            )
            drops = [
                d for d in live_drops(ram, include_enemy_drops=True)
                if 280 <= d[1] <= 365 and 365 <= d[2] <= 440
            ]
            if drops and vis == 0:
                # Walk slowly (no B!) to solid c20 lip (x=334, safely on c20!) & reel all stacked drops at (304,413) with L+X Grapple!
                for _ in range(28):
                    if session.state.samus_x <= 334:
                        break
                    hold(session, 1, "LEFT", reason=f"{label}_{tag}_edge")
                fast_select_weapon(session, 4, label=f"{label}_{tag}_gr")
                for _ in range(8):
                    s_t = session.state
                    if s_t.facing_left and s_t.pose not in (37, 38):
                        break
                    hold(session, 1, "LEFT", reason=f"{label}_{tag}_gf")
                for _ in range(len(drops) + 2):
                    if not [d for d in live_drops(env.get_ram(), include_enemy_drops=True) if 280 <= d[1] <= 365]:
                        break
                    for _ in range(6):
                        if read_wram_u16(env, 0x0D32) == 0xC4F0:
                            break
                        hold(session, 1, reason=f"{label}_{tag}_gid")
                    hold(session, 1, "L", reason=f"{label}_{tag}_ga")
                    for _ in range(14):
                        hold(session, 1, "L", "X", reason=f"{label}_{tag}_gx")
                    hold(session, 4, reason=f"{label}_{tag}_grl")
                hold(session, 2, "Y", reason=f"{label}_{tag}_gb")
                continue
            if st_z.samus_y > 398:
                hold(session, 1, "RIGHT", "B", *(["A"] if (st_z.vertical_direction == 1 or (st_z.vertical_direction == 0 and f % 6 < 4)) else []), reason=f"{label}_{tag}_up")
            elif st_z.samus_x < 352:
                hold(session, 1, "RIGHT", reason=f"{label}_{tag}_p")
            elif st_z.samus_x > 362:
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_p")
            elif not st_z.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_{tag}_f")
            else:
                hold(session, 1, *(["X"] if f % 4 == 0 else []), reason=f"{label}_{tag}_sh")

    b18a = 0x10002 + 2 * (18 * 32 + 14)
    b18b = 0x10002 + 2 * (18 * 32 + 16)
    cap_w = 0x10002 + 2 * (6 * 32 + 1)

    def _drop_to_bottom(tag: str) -> None:
        ensure_beam_ready(session, label=label)
        for _ in range(140):
            s_sh = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM,), label=label)
            if s_sh.samus_y >= 165:
                break
            d_sh = "LEFT" if s_sh.samus_x > 246 else ("RIGHT" if s_sh.samus_x < 232 else None)
            # Walk without B near the shaft mouth (200..300) so Samus drops in cleanly instead of running across!
            sprint = ("B",) if (d_sh and abs(s_sh.samus_x - 240) > 65) else ()
            hold(session, 1, *((d_sh,) if d_sh else ()), *sprint, reason=f"{label}_{tag}_shaft")
        for f in range(200):
            st_d = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM,), label=label)
            if st_d.samus_y >= 390 and st_d.vertical_direction == 0:
                break
            steer = ("LEFT",) if st_d.samus_x > 256 else (("RIGHT",) if st_d.samus_x < 232 else ())
            btns = steer + (("DOWN", "X") if (f % 4 == 0 and 210 <= st_d.samus_y <= 300) else ())
            hold(session, 1, *btns, reason=f"{label}_{tag}_drop")
        stand_fully(session, label=f"{label}_{tag}_st")
        ensure_beam_ready(session, label=label)

    def _climb_to_top(tag: str) -> None:
        if session.state.samus_y <= 155:
            return
        ensure_beam_ready(session, label=label)
        st_c = session.state
        _sn_beam(
            session,
            BeamSpec(
                room=ROOM_UPPER_NORFAIR_FARM,
                guide=((st_c.samus_x, st_c.samus_y), (310, 355), (256, 360), (244, 280), (244, 200), (236, 134)),
                chords=_DASH_CLIMB + ("U+X", "U+A+X", "U+B+X", "U+B+A+X", "L+X", "L+B+X"),
                goal_x=(195, 275),
                goal_y=(96, 148),
                goal_grounded=False,
                chunk=3,
                width=220,
                tube=125.0,
                speed_weight=14.0,
                energy_weight=2.0,
                max_damage=120,
                max_frames=300,
                max_drop=120,
                miss_cost=14.0,
                footing_quota=0.28,
                watch=((b18a, 1), (b18b, 1)),
                reward=((b18a, 1, 0, 140.0), (b18b, 1, 0, 140.0)),
            ),
            label=f"{label}_{tag}_climb",
        )

    def _stocked(st_z: SuperMetroidState) -> bool:
        return st_z.health >= 310

    def _do_top_cf2() -> None:
        if session.state.samus_x < 300:
            for _ in range(70):
                st_t = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM,), label=label)
                if st_t.samus_x <= 155 and st_t.vertical_direction == 0:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_cf_spot")
        else:
            for _ in range(40):
                st_t = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM,), label=label)
                if 360 <= st_t.samus_x <= 430 and st_t.vertical_direction == 0:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_cf_spot_e")
        play_crystal_flash(session, heat_rate=10.0, wait_drain=True, max_wait_frames=1800, label=f"{label}_cf2")

    # 1. If arriving low with CF ammo already in hand, fire CF #2 immediately on the 100%-enemy-free top corridor!
    if session.state.reserve_health == 0 and 45 <= session.state.health <= 260 and _has_cf_ammo(session.state):
        _do_top_cf2()

    # 2. Otherwise (or post-CF2 top-off), farm the net-positive (+13 E/s) 5-stack 0xF213 pipe on solid c20 until either
    #    CF #2 ammo completes while still low (E<=230 -> fast CF #2) OR full E+R+Act5 stock is reached directly!
    if not _stocked(session.state):
        _drop_to_bottom("farm")
        _farm_c20(
            lambda st_z: _stocked(st_z) or (
                st_z.reserve_health == 0
                and 78 <= st_z.health <= 230
                and _has_cf_ammo(st_z)
            ),
            12000,
            "farm",
        )
        _climb_to_top("farm")
        if session.state.reserve_health == 0 and 45 <= session.state.health <= 240 and _has_cf_ammo(session.state):
            _do_top_cf2()
        if not _stocked(session.state):
            _drop_to_bottom("post")
            _farm_c20(_stocked, 6000, "post")
            _climb_to_top("post")

    # 3. Exit west door into 0xB106 Frog Speedway!
    ensure_beam_ready(session, label=label)
    st_e = session.state
    if st_e.samus_x > 260:
        return bf.play_un_farm_to_frog_speedway(session)
    return _sn_door_leg(
        session,
        (BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st_e.samus_x, st_e.samus_y), (min(st_e.samus_x, 190), 134), (110, 134), (20, 134)),
            chords=_WEST_PUMP_CHORDS,
            goal="door",
            goal_x=(0, 38),
            goal_y=(96, 158),
            chunk=2,
            width=180,
            tube=115.0,
            speed_weight=16.0,
            energy_weight=2.0,
            max_damage=75,
            max_frames=240,
            watch=((cap_w, 0x1000), (0x0CCE, 1)),
            reward=((cap_w, 0x1000, 8, 160.0), (cap_w, 0x1000, 0, 240.0)),
        ),),
        ROOM_FROG_SPEEDWAY,
        label=f"{label}_exit",
        keep=4,
    )


def play_sn_frog_speedway_to_frog_save(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4d: Frog Speedway (0xB106 -> 0xB167) full Speed Booster west sprint."""
    from super_metroid.routes.rooms.norfair import business_frog as bf

    return bf.play_frog_speedway_return(session)


def play_sn_frog_save_to_business(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4e: Frog Savestation (0xB167 -> 0xA7DE) fast west sprint over save pod."""
    from super_metroid.routes.rooms.norfair import business_frog as bf

    return bf.play_frog_save_return(session)


def play_sn_business_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4f: Business Center (0xA7DE -> 0xA6A1) HELL 2-stage Hi-Jump climb + elevator UP past -82 HP tick."""
    label = "sn_rbo_business_to_warehouse"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)

    chords = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U"))
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=((st.samus_x, st.samus_y), (152, 1291), (115, 1227), (205, 1147), (120, 1067), (124, 987), (185, 907)),
            chords=chords,
            goal="region",
            goal_x=(155, 224),
            goal_y=(896, 916),
            goal_grounded=True,
            chunk=3,
            width=260,
            per_cell=26,
            tube=120.0,
            max_drop=96,
            miss_cost=25.0,
            footing_quota=0.25,
            speed_weight=14.0,
            energy_weight=4.0,
            max_damage=75,
            max_frames=240,
        ),
        label=f"{label}_climb_mid",
    )
    st = session.state
    _sn_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=((st.samus_x, st.samus_y), (132, 843), (92, 779), (128, 683)),
            chords=chords,
            goal="region",
            goal_x=(122, 134),
            goal_y=(678, 688),
            goal_grounded=True,
            chunk=2,
            width=260,
            per_cell=26,
            tube=115.0,
            max_drop=96,
            miss_cost=30.0,
            footing_quota=0.25,
            speed_weight=14.0,
            energy_weight=4.0,
            max_damage=55,
            max_frames=180,
        ),
        label=f"{label}_climb_top",
    )

    hold(session, 2, reason=f"{label}_pad_settle")
    for f in range(600):
        st = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_elev_up")
        if int(st.room_id) == ROOM_WAREHOUSE:
            break
    else:
        raise TimeoutError(f"{label}: Business Center elevator UP did not enter Warehouse")

    wait_ordinary_room(session, ROOM_WAREHOUSE, settle_frames=360, label=f"{label}_wh_arr")
    # Step left off the elevator pad past the -82 HP elevator heat tick (~wh+106).
    for _ in range(140):
        st = hold(session, 1, "LEFT", "B", reason=f"{label}_wh_rise")
        if int(st.samus_x) < 126 or int(st.health) <= 0:
            break
    if int(session.state.health) < 15:
        raise RuntimeError(f"{label}: arrived at Warehouse top too low: {session.state}")
    return session.state


def play_sn_warehouse_to_east_tunnel(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4g: Warehouse Entrance -> East Tunnel (0xA6A1 -> 0xCF80) fast west exit."""
    label = "sn_rbo_warehouse_to_east"
    require_room(session, ROOM_WAREHOUSE, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    rm_w = read_wram_u16(session.env, 0x07A5)
    cap = 0x10002 + 2 * (7 * rm_w + 1)
    st = session.state
    spec = BeamSpec(
        room=ROOM_WAREHOUSE,
        guide=((st.samus_x, st.samus_y), (70, 139), (18, 139)),
        chords=with_pumps(("-", "L", "L+B", "L+X", "L+B+X", "L+A", "L+B+A", "L+B+A+X")),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 168),
        chunk=2,
        width=160,
        per_cell=18,
        tube=75.0,
        speed_weight=14.0,
        energy_weight=3.0,
        max_damage=40,
        max_frames=140,
        watch=((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
    )
    return _sn_door_leg(session, (spec,), ROOM_EAST_TUNNEL, label=label, keep=4)


def play_sn_east_tunnel_to_glass_tunnel(session: ControllerSession) -> SuperMetroidState:
    """Act 4.4h: East Tunnel -> Glass Tunnel (0xCF80 -> 0xCEFB) — Act 4 final handoff settled in Glass Tunnel!"""
    label = "sn_rbo_east_to_glass"
    require_room(session, ROOM_EAST_TUNNEL, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    rm_w = read_wram_u16(session.env, 0x07A5)
    cap = 0x10002 + 2 * (22 * rm_w + 1)
    st = session.state
    spec = BeamSpec(
        room=ROOM_EAST_TUNNEL,
        guide=((st.samus_x, st.samus_y), (min(int(st.samus_x), 140), 395), (18, 395)),
        chords=with_pumps(("-", "L", "L+B", "L+X", "L+B+X", "L+A", "L+B+A", "L+B+A+X")),
        goal="door",
        goal_x=(0, 38),
        goal_y=(352, 416),
        chunk=2,
        width=160,
        per_cell=18,
        tube=80.0,
        speed_weight=16.0,
        energy_weight=3.0,
        max_damage=45,
        max_frames=140,
        watch=((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 160.0), (cap, 0x1000, 0, 240.0)),
    )
    return _sn_door_leg(session, (spec,), ROOM_GLASS, label=label, keep=4)


__all__ = [
    "play_manual_reserve_refill",
    "play_crystal_flash",
    "maybe_crystal_flash",
    "play_sn_lava_dive_to_ln_elev",
    "play_sn_ln_elev_to_main_hall",
    "play_sn_main_hall_to_fast_pillars",
    "play_sn_fast_pillars_to_pillar_room",
    "play_sn_pillar_room_to_worst_room",
    "play_sn_worst_room_to_amphitheatre",
    "play_sn_amphitheatre_to_red_kihunter",
    "play_sn_red_kihunter_top_to_fireflea",
    "play_sn_fireflea_etank_to_red_kihunter",
    "play_sn_red_kihunter_to_wasteland",
    "play_sn_wasteland_to_metal_pirates",
    "play_sn_metal_pirates_to_plowerhouse",
    "play_sn_plowerhouse_to_ln_farming",
    "play_sn_ln_farming_to_ridley",
    "play_sn_ridley_boss_to_tank",
    "play_sn_ridley_tank_to_ridley",
    "play_sn_ridley_exit_to_ln_farming",
    "play_sn_ln_farming_to_plowerhouse",
    "play_sn_plowerhouse_to_metal_pirates",
    "play_sn_metal_pirates_to_wasteland",
    "play_sn_wasteland_to_red_kihunter",
    "play_sn_red_kihunter_to_fireflea",
    "play_sn_fireflea_to_spring_ball_maze",
    "play_sn_spring_ball_maze_to_three_musketeers",
    "play_sn_three_musketeers_to_single_chamber",
    "play_sn_single_chamber_to_bubble",
    "play_sn_bubble_to_un_farm",
    "play_sn_un_farm_to_frog_speedway",
    "play_sn_frog_speedway_to_frog_save",
    "play_sn_frog_save_to_business",
    "play_sn_business_to_warehouse",
    "play_sn_warehouse_to_east_tunnel",
    "play_sn_east_tunnel_to_glass_tunnel",
]
