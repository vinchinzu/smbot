"""Kraid return reverse hops (Eye → Baby → Kihunter → Zeela → Warehouse).

Several hops on this spine are locked ``continuous`` on the Business /
Frog Save tip (see ``SPEED_GRAPH``). Controllers stay pure — no
env ownership, door-warps, or progression writes.

Climb / door / morph-bomb open-loops live as named skills under
:mod:`super_metroid.routes.skills.kraid_return` and
:mod:`super_metroid.routes.skills.door_exit` /
:mod:`super_metroid.routes.skills.morph_bomb`. Product hops here only
compose phases and keep hop signatures stable.
"""

from __future__ import annotations

from super_metroid.policy import StateRequirement
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    require_state,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.rooms import (
    ROOM_BABY_KRAID,
    ROOM_KRAID_EYE,
    ROOM_WAREHOUSE,
    ROOM_WAREHOUSE_KIHUNTER,
    ROOM_ZEELA,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.door_exit import (
    beam_open_door,
    jump_enter_exit,
    lip_stage,
)
from super_metroid.routes.skills.kraid_return import (
    eye_mid_room_approach,
    kihunter_bomb_hole,
    kihunter_mid_ledge,
    kihunter_upper_to_zeela_window,
    kihunter_wall_plant,
    zeela_below_platform_lip,
    zeela_bottom_roll,
    zeela_mid_platform,
    zeela_shotblock_wall_climb,
    zeela_wall_plant,
    zeela_warehouse_door_exit,
)


def play_eye_to_baby_return(session: ControllerSession) -> SuperMetroidState:
    """Left return from Kraid Eye Door Room to Baby Kraid (post pure K3.3).

    Controller-dev reverse hop. Not continuous evidence.

    Geometry (SM-K4-R-01B): walk-only / floor spin pins mid-room (~x=373,
    pose 138) on a ledge. Clear with sustained jump-left, open the left blue
    hatch with standing beams near the lip, then jump-enter. Source:
    ``scratch/post_kraid_to_eye_return.state`` (0xA56B).
    """
    require_state(
        session,
        StateRequirement(room_id=ROOM_KRAID_EYE, game_states=frozenset({8})),
        "eye_to_baby_return",
    )
    require_room(session, ROOM_KRAID_EYE, "eye_to_baby_return")
    select_weapon(session, 0)

    # Jump-left across the mid-room ledge that floor-walk pins at x≈373.
    eye_mid_room_approach(session, "eye_to_baby_return")

    # Stage just right of the left lip; open blue hatch with X-only beams.
    lip_stage(
        session,
        label="eye_to_baby",
        backoff="RIGHT",
        face="LEFT",
        backoff_frames=8,
        face_frames=8,
        release_frames=6,
        settle_frames=8,
    )
    beam_open_door(
        session,
        label="eye_to_baby",
        shots=6,
        shot_frames=4,
        fuse_frames=14,
    )
    jump_enter_exit(
        session,
        ROOM_BABY_KRAID,
        label="eye_to_baby",
        direction="LEFT",
        max_frames=700,
        transition_drain=80,
    )

    return wait_ordinary_room(
        session,
        ROOM_BABY_KRAID,
        settle_frames=320,
        label="eye_to_baby_return",
    )


def play_baby_to_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Left return Baby Kraid → Warehouse Kihunter (post pure eye→baby).

    Controller-dev reverse hop. Not continuous evidence.

    The left hatch is **gray** with ``clear_room_enemies`` (graph node Baby
    Kraid Left Door). Floor spin alone pins at the shell (x≈37–69, pose 138,
    door_transition=0). Clear pirates/Mini-Kraid first, then beam-open and
    exit left. Source: ``scratch/post_eye_to_baby_return.state``.
    """
    from super_metroid.routes.rooms.kraid.to_kraid import _baby_kraid_sweep

    require_state(
        session,
        StateRequirement(room_id=ROOM_BABY_KRAID, game_states=frozenset({8})),
        "baby_to_kihunter_return",
    )
    require_room(session, ROOM_BABY_KRAID, "baby_to_kihunter_return")
    # Supers match play_baby_kraid_to_eye — beams alone leave Mini-Kraid alive
    # and the gray left hatch stays locked (clear_room_enemies).
    select_weapon(session, 2)

    # Land from elevated eye-door entry if needed, then clear the room lock.
    for _ in range(30):
        state = hold(session, 1, reason="baby_return_land")
        if state.velocity_y == 0 and state.pose in (1, 2, 5, 6, 9, 10, 137, 138):
            break
    _baby_kraid_sweep(session, "LEFT", 80, limit=1700, label="baby_return_clear_left")
    if session.state.enemies_killed < session.state.num_enemies:
        _baby_kraid_sweep(
            session, "RIGHT", 1490, limit=1900, label="baby_return_clear_right"
        )
    if session.state.enemies_killed < session.state.num_enemies:
        _baby_kraid_sweep(
            session, "LEFT", 80, limit=1900, label="baby_return_clear_left2"
        )

    # Stage near left gray door; beams open the unlocked shell.
    select_weapon(session, 0)
    for _ in range(200):
        state = hold(session, 1, "LEFT", "B", reason="baby_return_door_approach")
        if state.samus_x <= 120:
            break
    lip_stage(
        session,
        label="baby_return",
        backoff="RIGHT",
        face="LEFT",
        backoff_frames=10,
        face_frames=8,
        release_frames=6,
    )
    beam_open_door(
        session,
        label="baby_return",
        shots=6,
        shot_frames=4,
        fuse_frames=14,
    )
    jump_enter_exit(
        session,
        ROOM_WAREHOUSE_KIHUNTER,
        label="baby_return",
        direction="LEFT",
        max_frames=700,
        transition_drain=80,
    )

    return wait_ordinary_room(
        session,
        ROOM_WAREHOUSE_KIHUNTER,
        settle_frames=320,
        label="baby_to_kihunter_return",
    )


def play_kihunter_to_zeela_return(session: ControllerSession) -> SuperMetroidState:
    """Climb out of the lower Kihunter alcove and drop through Zeela's door.

    This is not continuous evidence; it requires a natural source state.

    Redesign (Wave 9 / SM-K4-R-CLIMB-REDESIGN) — room geometry:

    * Floor hard wall at **x≈357** blocks walking under the hole.
    * Mid ledge at **y≈299, x≈367–379** is reached by wall-plant Hi-Jump then
      RIGHT drift at apex.
    * Forward bomb hole is exactly **x≈376** (upper floor y≈171). From the mid
      ledge, **morph bomb-jump** through that hole, then left to the Zeela
      down-door window **x∈[96,160]**.
    """
    label = "kihunter_to_zeela_return"
    require_state(
        session,
        StateRequirement(
            room_id=ROOM_WAREHOUSE_KIHUNTER,
            game_states=frozenset({8}),
        ),
        label,
    )
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, label)
    select_weapon(session, 0)
    unmorph(session)

    best_min_y = [session.state.samus_y]
    kihunter_wall_plant(session, label)
    kihunter_mid_ledge(session, label, best_min_y=best_min_y)
    kihunter_bomb_hole(session, label, best_min_y=best_min_y)
    kihunter_upper_to_zeela_window(session, label)

    return wait_ordinary_room(
        session,
        ROOM_ZEELA,
        settle_frames=320,
        label=label,
        # The down-door transition becomes ordinary while Samus is still
        # falling.  Do not hand its successor the airborne x≈357/y≈362 frame:
        # Zeela's reverse controller needs the real floor handoff near y=395.
        y_range=(385, 410),
    )


def play_zeela_to_warehouse_return(session: ControllerSession) -> SuperMetroidState:
    """Climb Zeela reverse to the upper-left Warehouse door.

    Continuous on the Business / Frog Save tip (graph verification
    ``continuous``). Pure probes still need a continuous-like source state.

    Phases (named; one-knob geometry edits stay inside a single phase):

    1. ``bottom_roll`` — morph reverse-roll + align second-drop lane
    2. ``mid_platform`` — reverse-shot climb onto middle platform
    3. ``below_platform_lip`` — crouch-load from mid right-edge to lip
    4. ``wall_plant`` — hop-left to wall plant band (x≈37, y≈219)
    5. ``shotblock_clear`` — stand + UP+X clear reverse-entry shot blocks
    6. ``wall_replant`` — LEFT+B re-plant on wall after clear
    7. ``wall_spin_climb`` — wall-spin cadence to top door band (y≤150)
    8. ``warehouse_door_exit`` — standing LEFT beams into Warehouse 0xA6A1

    Steps 5–7 are composed by ``zeela_shotblock_wall_climb`` (retry wrapper).

    Geometry facts (SM-K4-R-ZEELA-REDESIGN):

    * Historical fixtures begin bottom-right after the Kihunter drop (~x=403)
      without Hi-Jump (``items=0x1005``); the natural Varia lineage has
      Hi-Jump and needs a farther-right mid-platform landing gate.
    * Floor-left is the Energy Tank door ``0xA4B1`` — fail-loud if ``y>250``.
    * Middle platform is narrow (~x=90–107, y≈331). Reach it with reverse-shot
      **RIGHT bias in the hole** (left-only peaks the shaft at x≈52 and falls).
    * Below-platform lip (~x=40–70, y≈219–235) is reached by crouch-load from
      mid right-edge (x≈107), then LEFT drift — not by floor-left spam.
    * Lip crouch-load lands ~x=69 (LEFT walk blocked); hop-left to plant
      x≈37 y≈219.
    * Reverse re-entry leaves shot blocks solid above the left wall — clear
      with ~40 UP+X before wall-spin climb. Hard cap without clear: y≈188.
    * Top door band is **y≈112–139**. Stop only on grounded standing/crouch
      at y≤150 (pose 1/2/137/138), not walljump pose 26.
    * Warehouse door opens with standing LEFT beams from that top band.
    """
    label = "zeela_to_warehouse_return"
    require_state(
        session,
        StateRequirement(room_id=ROOM_ZEELA, game_states=frozenset({8})),
        label,
    )
    require_room(session, ROOM_ZEELA, label)
    select_weapon(session, 0)

    zeela_bottom_roll(session, label)
    zeela_mid_platform(session, label)
    zeela_below_platform_lip(session, label)
    zeela_wall_plant(session, label)
    early = zeela_shotblock_wall_climb(session, label)
    if early is not None:
        return early
    zeela_warehouse_door_exit(session, label)

    return wait_ordinary_room(
        session,
        ROOM_WAREHOUSE,
        settle_frames=320,
        label=label,
    )


def _active_baby_kraid_enemies(env: object) -> list[tuple[int, int, int, int, int]]:
    ram = env.get_ram()  # type: ignore[attr-defined]
    out: list[tuple[int, int, int, int, int]] = []
    for slot in range(16):
        base = 0x0F78 + slot * 0x40
        eid = int(ram[base]) | (int(ram[base + 1]) << 8)
        if eid not in (0xF693, 0xE0FF):
            continue
        hp = int(ram[base + 0x14]) | (int(ram[base + 0x15]) << 8)
        if hp <= 0:
            continue
        ex = int(ram[base + 2]) | (int(ram[base + 3]) << 8)
        ey = int(ram[base + 6]) | (int(ram[base + 7]) << 8)
        out.append((slot, eid, ex, ey, hp))
    return out


def _active_item_drops(env: object) -> list[tuple[int, int, int, int]]:
    ram = env.get_ram()  # type: ignore[attr-defined]
    out: list[tuple[int, int, int, int]] = []
    for slot in range(18):
        pid = int(ram[0x1997 + 2 * slot]) | (int(ram[0x1998 + 2 * slot]) << 8)
        if pid not in (0xF345, 0xF337):
            continue
        px = int(ram[0x1A4B + 2 * slot]) | (int(ram[0x1A4C + 2 * slot]) << 8)
        py = int(ram[0x1A93 + 2 * slot]) | (int(ram[0x1A94 + 2 * slot]) << 8)
        out.append((slot, pid, px, py))
    return out


def play_baby_kraid_clean(
    session: ControllerSession,
    *,
    direction: str = "RIGHT",
) -> SuperMetroidState:
    """Bidirectional Charge-only Baby Kraid Room (0xA521 -> 0xA56B or 0xA4DA).

    Clears all 3 Pink Space Pirates (0xF693, immune to uncharged Power Beam) and
    Mini-Kraid (0xE0FF) with WRAM-gated ($0CD0 >= 60) Charged Beam shots and
    moonwalk-safe turns, harvests drops (including Mini-Kraid's Super drops),
    and exits through the unlocked gray door using zero ammo.
    """
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import check_alive_and_room, ensure_beam_ready

    if direction not in ("RIGHT", "LEFT"):
        raise ValueError(f"direction must be RIGHT or LEFT, got {direction!r}")
    target_room = ROOM_KRAID_EYE if direction == "RIGHT" else ROOM_WAREHOUSE_KIHUNTER
    label = f"baby_kraid_clean_{direction.lower()}"
    env = session.env
    require_room(session, ROOM_BABY_KRAID, label)
    unmorph(session)
    ensure_beam_ready(session, label=label)

    for _ in range(45):
        if session.state.vertical_direction == 0 and session.state.samus_y >= 165:
            break
        hold(session, 1, direction, "X", reason=f"{label}_drop")

    for f in range(2800):
        st = check_alive_and_room(session, (ROOM_BABY_KRAID, target_room), label=label)
        if st.room_id == target_room:
            return wait_ordinary_room(session, target_room, settle_frames=280, label=label)
        enemies = _active_baby_kraid_enemies(env)
        drops = _active_item_drops(env)
        if drops and (not enemies or min(abs(e[2] - st.samus_x) for e in enemies) > 85):
            dx = drops[0][2] - st.samus_x
            if abs(dx) <= 180:
                keys: list[str] = ["RIGHT", "B"] if dx > 4 else (["LEFT", "B"] if dx < -4 else [])
                if st.samus_y - drops[0][3] > 18 and st.vertical_direction == 0:
                    keys.append("A")
                hold(session, 1, *keys, reason=f"{label}_collect")
                continue
        if not enemies:
            keys = [direction, "B"] + (["X"] if f % 8 == 0 else [])
            near_sill = (st.samus_x >= 1380) if direction == "RIGHT" else (st.samus_x <= 156)
            if near_sill and st.samus_y > 142 and f % 28 < 18:
                keys.append("A")
            hold(session, 1, *keys, reason=f"{label}_exit")
            continue

        _, eid, ex, ey, _ = min(enemies, key=lambda e: abs(e[2] - st.samus_x))
        dist = ex - st.samus_x
        standoff = 110 if eid == 0xE0FF else 78
        if dist >= 0:
            if dist > standoff + 16:
                move: tuple[str, ...] = ("RIGHT", "B")
            elif dist < standoff - 24 and st.samus_x > 120:
                move = ("LEFT", "B")
            elif not st.facing_right:
                move = ("RIGHT",)
            else:
                move = ()
        else:
            if -dist > standoff + 16:
                move = ("LEFT", "B")
            elif -dist < standoff - 24 and st.samus_x < 1420:
                move = ("RIGHT", "B")
            elif not st.facing_left:
                move = ("LEFT",)
            else:
                move = ()
        facing = (dist >= 0 and st.facing_right) or (dist < 0 and st.facing_left)
        if not facing and st.vertical_direction == 0 and abs(dist) <= standoff + 40:
            hold(session, 2, "RIGHT" if dist >= 0 else "LEFT", reason=f"{label}_turn")
            continue
        chg = read_wram_u16(env, 0x0CD0)
        if chg >= 60 and abs(dist) <= 210 and facing and st.vertical_direction == 0 and st.movement_type != 3:
            hold(session, 3, *(("UP",) if ey < st.samus_y - 28 else ()), reason=f"{label}_release")
            continue
        fire = ("X",) if facing else ()
        hop = (
            ("A",)
            if (
                chg < 50
                and st.vertical_direction == 0
                and (st.movement_type == 21 or (eid == 0xE0FF and abs(dist) < 145 and (f % 75 < 8)))
            )
            else ()
        )
        hold(session, 1, *move, *fire, *hop, reason=f"{label}_fight")
    raise TimeoutError(f"{label}: timed out at {session.state}")


def play_baby_kraid_to_eye_clean(session: ControllerSession) -> SuperMetroidState:
    """Eastbound Charge-only Baby Kraid Room (0xA521 -> 0xA56B)."""
    return play_baby_kraid_clean(session, direction="RIGHT")


def _run_prkd_baby_kraid_dash(
    session: ControllerSession,
    *,
    period: int,
    phase: int,
    wait_x: int | None,
    need_s: int,
    label: str,
    hop_x: int = 1390,
    hop_len: int = 8,
    wave_only_missiles: bool = False,
) -> SuperMetroidState | None:
    """Execute one Speed Booster + beam-cadence crossing of Baby Kraid Room.

    When ``wave_only_missiles`` is True (equipped_beams == 0x1001, no Ice/Spazer),
    fires 2 Missiles into Mini-Kraid while running at sc=4 so it dies without
    losing Speed Booster (matching Zeni 0sm2rKllXGg). ``hop_x`` + ``hop_len``
    keep Samus airborne (pose=25) through the east door so live sc=4 carries
    straight into R141 Kraid Eye Door!
    """
    picked_pirate = wait_x is None or need_s <= 0
    wait_start: int | None = None
    m0 = session.state.missiles
    m_shots = 0
    m_sel_cd = 0
    m_cancel_done = False
    hop_start: int | None = None
    for f in range(420):
        st = session.state
        if st.room_id == ROOM_KRAID_EYE:
            return wait_ordinary_room(session, ROOM_KRAID_EYE, settle_frames=240, label=label)
        if st.health <= 0 or st.room_id != ROOM_BABY_KRAID:
            return None
        if not picked_pirate and st.super_missiles >= need_s:
            picked_pirate = True
        if not picked_pirate and wait_x is not None and st.samus_x >= wait_x - 8:
            if wait_start is None:
                wait_start = f
            if f - wait_start > 55:
                return None
            if st.samus_x > wait_x + 4:
                hold(session, 1, "LEFT", reason=f"{label}_wait_l")
            elif st.samus_x < wait_x - 4:
                hold(session, 1, "RIGHT", reason=f"{label}_wait_r")
            else:
                hold(session, 1, reason=f"{label}_wait")
            continue
        keys: list[str] = ["RIGHT", "B"]
        m_fired = m0 - st.missiles
        if wave_only_missiles and st.samus_x >= 880 and m_fired < 2 and m0 >= 2:
            if st.selected_item != 1:
                if m_sel_cd <= 0:
                    keys.append("SELECT" if st.selected_item == 0 else "Y")
                    m_sel_cd = 2
                else:
                    m_sel_cd -= 1
            elif st.samus_x >= (920 if m_fired == 0 else 975) and f % 2 == 0:
                keys.append("X")
        elif wave_only_missiles and m_fired >= 2 and not m_cancel_done and st.selected_item != 0:
            keys.append("Y")
            m_cancel_done = True
        elif wave_only_missiles and st.samus_x >= 1150 and st.selected_item == 0:
            # Fire Wave Beam straight right once Mini-Kraid dies so the east blue door
            # finishes opening before Samus hops through with live sc=4 intact.
            if f % 2 == 0:
                keys.append("X")
        elif (f + phase) % period == 0:
            keys.append("X")
        if hop_start is None and st.samus_x >= hop_x and st.vertical_direction == 0:
            hop_start = f
        if hop_start is not None and f - hop_start < hop_len:
            keys.append("A")
        hold(session, 1, *keys, reason=f"{label}_dash")
    return None


def play_prkd_baby_kraid_to_eye(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 140 (0xA521 -> 0xA56B): Speed Booster dash + live-rollout Super drop & sc=4 handoff."""
    from super_metroid.dev.common import make_search_env
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.rooms.maridia.plasma_return import scan_enemy_drops
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_baby_kraid_to_eye"
    require_room(session, ROOM_BABY_KRAID, label)
    unmorph(session)
    ensure_beam_ready(session, label=label)

    st0 = session.state
    if not hasattr(session, "env") or not (st0.equipped_items & 0x2000):
        return play_baby_kraid_clean(session, direction="RIGHT")

    env = session.env
    snap = env.em.get_state()
    eq_beams = read_wram_u16(env, 0x09A6)
    wave_only = (eq_beams & 0x0006) == 0 and st0.missiles >= 2
    # R141 uses 1S and R142 quick-kill uses 3S+1M (or 4S if M==0), then Kraid's
    # drop-RNG guard refills S to 4+. Skipping a +100f pirate stop at S=0 when
    # M>=1 saves ~102f while still carrying S>=4 (and S>=5 free when entry S>=1).
    m_after = st0.missiles - (2 if wave_only else 0)
    min_s = 4 if m_after >= 1 else 5
    want_s = min(st0.max_super_missiles, max(min_s, min(5, st0.super_missiles + 4)))
    need_pirate_s = max(0, want_s - 4)
    need_stop = st0.super_missiles < need_pirate_s
    candidates = [(p, ph) for p in (4, 5, 6, 7, 8, 9, 10) for ph in range(p)]
    hop_xs = (1350, 1360, 1370, 1380, 1390, 1400) if wave_only else (1400, 1390, 1380, 1385, 1370, 1410)

    # Key: (lost_sc4_handoff, frames, -health, period, phase, wx, hop_x)
    # Prefer carrying live sc=4 + non-pose-230 into R141 (-73f downstream!).
    best_nodmg: tuple[int, int, int, int, int, int | None, int] | None = None
    best_any: tuple[int, int, int, int, int, int | None, int] | None = None
    hits = 0

    search_env = None
    try:
        if not hasattr(env.em, "step_mask"):
            search_env = make_search_env()
            search_env.reset()
        look_env = search_env if search_env is not None else env

        for period, phase in candidates:
            if need_stop:
                look_env.em.set_state(snap)
                look_env.data.update_ram()
                probe = RolloutSession(look_env)
                for f in range(155):
                    keys = ("RIGHT", "B", "X") if (f + phase) % period == 0 else ("RIGHT", "B")
                    hold(probe, 1, *keys, reason=f"{label}_probe")
                _, drops = scan_enemy_drops(look_env)
                wait_xs: list[int | None] = sorted(d[1] for d in drops if d[3] == "S" and d[1] <= 600)
                if not wait_xs:
                    continue
            else:
                wait_xs = [None]

            for wx in wait_xs:
                for hx in hop_xs:
                    look_env.em.set_state(snap)
                    look_env.data.update_ram()
                    trial = RolloutSession(look_env)
                    res = _run_prkd_baby_kraid_dash(
                        trial, period=period, phase=phase, wait_x=wx, need_s=need_pirate_s,
                        label=label, hop_x=hx, wave_only_missiles=wave_only,
                    )
                    if res is None or res.super_missiles < want_s or res.health <= 0:
                        continue
                    good_handoff = int(res.speed_counter == 4 and res.pose != 230)
                    cand = (1 - good_handoff, trial.frame, -res.health, period, phase, wx, hx)
                    if res.health >= st0.health:
                        if best_nodmg is None or cand < best_nodmg:
                            best_nodmg = cand
                        if good_handoff:
                            hits += 1
                            break
                    elif best_any is None or cand < best_any:
                        best_any = cand
                if hits >= 3:
                    break
            if hits >= 4 or (hits >= 3 and best_nodmg is not None and best_nodmg[1] <= 390):
                break
    finally:
        if search_env is not None:
            search_env.close()
        else:
            env.em.set_state(snap)
            env.data.update_ram()

    picked = best_nodmg or best_any
    if picked is None:
        return play_baby_kraid_clean(session, direction="RIGHT")
    lost_sc, _, _, period, phase, wx, hx = picked
    print(
        f"[{label}] picked dash p={period} ph={phase} wx={wx} hop_x={hx} want_s={want_s} sc4_handoff={lost_sc == 0}",
        flush=True,
    )
    out = _run_prkd_baby_kraid_dash(
        session, period=period, phase=phase, wait_x=wx, need_s=need_pirate_s,
        label=label, hop_x=hx, wave_only_missiles=wave_only,
    )
    if out is None:
        raise RuntimeError(f"{label}: replay of winning dash ({period}, {phase}, {wx}, {hx}) failed")
    return out


def play_baby_kraid_return_clean(session: ControllerSession) -> SuperMetroidState:
    """Westbound Charge-only Baby Kraid Room return (0xA521 -> 0xA4DA)."""
    return play_baby_kraid_clean(session, direction="LEFT")


def play_kihunter_return_clean(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Kihunter Return (0xA4DA -> 0xA471) via searched Hi-Jump climb or wall-jump + IBJ."""
    from super_metroid.routes.controller_common import hold_until, morph_pose_confirmed

    label = "kihunter_return_clean"
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, label)
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    if session.state.selected_item:
        select_weapon(session, 0)
    # With Hi-Jump (PRKD / post-Norfair), a fast 2-leg beam climb + down-shot floor hatch clears in ~325f.
    if session.state.equipped_items & 0x0100:
        from super_metroid.ram import read_wram_u16
        from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

        st = session.state
        w_tiles = max(16, read_wram_u16(session.env, 0x07A5))
        shot_blk = 0x10002 + 2 * (12 * w_tiles + 23)
        door_cap = 0x10002 + 2 * (12 * w_tiles + 6)
        shaft = BeamSpec(
            room=ROOM_WAREHOUSE_KIHUNTER,
            guide=(
                (st.samus_x, st.samus_y), (410, 395), (372, 375), (363, 330),
                (373, 275), (373, 220), (368, 171), (335, 171),
            ),
            chords=(
                "-", "L", "R", "A", "L+B", "R+B", "L+B/L+B+l",
                "L+A", "R+A", "L+B+A", "R+B+A",
                "U+X", "U+A", "U+A+X", "L+U+X", "R+U+X", "A+X",
            ),
            goal="region",
            goal_x=(310, 362),
            goal_y=(140, 176),
            watch=((shot_blk, 0x1000), (0x0CCE, 1)),
            reward=((shot_blk, 0x1000, 0, 260.0),),
            chunk=2,
            width=280,
            per_cell=28,
            tube=80.0,
            max_drop=130,
            miss_cost=16.0,
            footing_quota=0.25,
            energy_weight=4.0,
            max_damage=40,
            max_frames=140,
            extra_frames=4,
        )
        try:
            try:
                play_beam(session, shaft, label=f"{label}_hj_shaft")
            except TimeoutError:
                from dataclasses import replace as _dc_replace

                play_beam(
                    session,
                    _dc_replace(shaft, goal_x=(310, 376), max_frames=180, width=260, per_cell=26),
                    label=f"{label}_hj_shaft_wide",
                )
            st = session.state
            door_leg = BeamSpec(
                room=ROOM_WAREHOUSE_KIHUNTER,
                guide=(
                    (st.samus_x, st.samus_y), (250, 171), (185, 152), (140, 175), (122, 234),
                ),
                chords=(
                    "-", "L", "R", "A", "L+B", "L+B/L+B+l", "L+A", "L+B+A",
                    "D+X", "L+D+X", "L+l+X", "L+B+l+X", "D+A+X", "L+B+X", "L+X", "D",
                ),
                goal="door",
                goal_x=(92, 164),
                goal_y=(196, 252),
                watch=((door_cap, 0x1000), (0x0CCE, 1)),
                reward=((door_cap, 0x1000, 0, 320.0),),
                speed_weight=20.0,
                chunk=2,
                width=220,
                per_cell=24,
                tube=96.0,
                energy_weight=6.0,
                max_damage=40,
                max_frames=150,
                extra_frames=4,
            )
            return play_door_leg(session, (door_leg,), ROOM_ZEELA, label=f"{label}_hj_door", keep=6)
        except TimeoutError:
            pass
    hold_until(session, lambda s: s.samus_x <= 390 and s.samus_y >= 390, "LEFT", "B", timeout=90, reason=f"{label}_app")
    hold_until(session, lambda s: s.samus_x <= 359 and s.samus_y <= 345, "LEFT", "B", "A", timeout=50, reason=f"{label}_wj_in")
    hold(session, 2, "RIGHT", reason=f"{label}_latch")
    hold(session, 1, "RIGHT", "A", "B", reason=f"{label}_kick")
    hold_until(
        session,
        lambda s: s.samus_x >= 365 and s.samus_y <= 305 and s.velocity_y == 0 and s.vertical_direction == 0,
        "RIGHT", "B", "A", timeout=65, reason=f"{label}_land",
    )
    morph_pose_confirmed(session, label=f"{label}_morph")
    hold_until(session, lambda s: s.samus_x >= 379 and s.samus_y >= 310, "RIGHT", timeout=45, reason=f"{label}_align")
    bomb_frames = {0, 1, 45, 46}
    for k in range(1, 24):
        bf = 45 + k * 26
        bomb_frames.add(bf)
        bomb_frames.add(bf + 1)
    for _ in range(3):
        hold(session, 10, reason=f"{label}_ibj_settle")
        for f in range(520):
            if session.state.samus_y <= 185:
                break
            hold(session, 1, *(("X",) if f in bomb_frames else ()), reason=f"{label}_ibj")
        if session.state.samus_y <= 185:
            break
        for _ in range(40):
            if session.state.samus_y >= 310 and session.state.vertical_direction == 0:
                break
            hold(session, 1, reason=f"{label}_ibj_fall")
        hold_until(session, lambda s: s.samus_x >= 379, "RIGHT", timeout=45, reason=f"{label}_realign")
    if session.state.samus_y > 185:
        raise TimeoutError(f"{label}: IBJ climb failed: {session.state}")

    hold_until(session, lambda s: s.samus_x <= 150 and s.samus_y >= 180, "LEFT", timeout=190, reason=f"{label}_roll")
    for f in range(360):
        st = session.state
        if st.room_id == ROOM_ZEELA and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != ROOM_WAREHOUSE_KIHUNTER or st.door_transition:
            hold(session, 1, reason=f"{label}_settle")
        elif st.samus_x > 148:
            hold(session, 1, "LEFT", reason=f"{label}_hl")
        elif st.samus_x < 142:
            hold(session, 1, "RIGHT", reason=f"{label}_hr")
        else:
            hold(session, 1, "X" if f % 40 < 2 else "DOWN", reason=f"{label}_hb")
    raise TimeoutError(f"{label}: Zeela room did not settle: {session.state}")


def play_zeela_to_etank_clean(session: ControllerSession) -> SuperMetroidState:
    """Zeela Room bottom-right drop (0xA471 -> 0xA4B1 Warehouse Energy Tank Room)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, ensure_morph

    label = "zeela_to_etank_clean"
    require_room(session, ROOM_ZEELA, label)
    ensure_morph(session)
    for _ in range(260):
        if session.state.samus_x <= 130:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll")
    for f in range(360):
        st = session.state
        if st.room_id == 0xA4B1 or st.door_transition:
            return wait_ordinary_room(session, 0xA4B1, settle_frames=240, label=label)
        if st.samus_x <= 72:
            unmorph(session)
            ensure_beam_ready(session, label=label)
            hold(session, 1, "LEFT", "B", *(("X",) if f % 7 == 0 else ()), reason=f"{label}_door")
        else:
            hold(session, 1, "LEFT", *(("X",) if f % 50 < 2 else ()), reason=f"{label}_bomb")
    raise TimeoutError(f"{label}: Warehouse E-Tank door missed: {session.state}")


def play_zeela_return_clean(session: ControllerSession) -> SuperMetroidState:
    """Zeela Room return climb (0xA471 -> 0xA6A1) without Hi-Jump or Spazer (tile-verified r10 c2 clear)."""
    from super_metroid.routes.controller_common import hold_until, read_room_tile_type

    label = "zeela_return_clean"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    hold(session, 20, "RIGHT", "B", reason=f"{label}_s1")
    hold(session, 4, "RIGHT", "B", "A", reason=f"{label}_j1a")
    hold(session, 19, "RIGHT", "A", reason=f"{label}_j1b")
    hold(session, 10, "RIGHT", reason=f"{label}_l1")
    hold(session, 6, reason=f"{label}_st1")
    hold(session, 16, "A", reason=f"{label}_j2a")
    hold(session, 7, "LEFT", "A", reason=f"{label}_j2b")
    hold(session, 11, "LEFT", "A", "X", reason=f"{label}_j2s")
    hold(session, 15, "LEFT", "X", reason=f"{label}_l2s")
    hold(session, 5, "LEFT", reason=f"{label}_l2")
    hold(session, 1, "LEFT", "X", reason=f"{label}_cs")
    hold(session, 5, "UP", "LEFT", "X", reason=f"{label}_us1")
    hold(session, 5, "UP", "LEFT", reason=f"{label}_um1")
    hold(session, 9, "UP", "LEFT", "X", reason=f"{label}_us2")
    hold(session, 4, "UP", "LEFT", reason=f"{label}_um2")
    hold(session, 4, "UP", "LEFT", "A", reason=f"{label}_h3a")
    hold(session, 7, "LEFT", "A", reason=f"{label}_h3b")
    hold(session, 22, "LEFT", reason=f"{label}_sl")

    for _ in range(3):
        for f in range(60):
            st = session.state
            if read_room_tile_type(env, 10, 2) == 0:
                break
            if st.samus_x > 44:
                hold(session, 1, "LEFT", reason=f"{label}_c2l")
            else:
                hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_c2u")
        hold(session, 4, reason=f"{label}_st2")
        hold(session, 10, "RIGHT", reason=f"{label}_wjs")
        hold(session, 3, "LEFT", "B", reason=f"{label}_wjt")
        hold_until(
            session, lambda s: s.samus_x <= 38 and s.samus_y <= 178,
            "LEFT", "B", "A", timeout=50, reason=f"{label}_wjw",
        )
        hold(session, 2, "RIGHT", reason=f"{label}_wjl")
        hold(session, 1, "RIGHT", "A", "B", reason=f"{label}_wjk")
        for frame in range(180):
            st = session.state
            if st.room_id == ROOM_WAREHOUSE and st.game_state == 8 and not st.door_transition:
                return st
            if st.room_id == ROOM_WAREHOUSE or st.door_transition:
                hold(session, 1, reason=f"{label}_swh")
            elif frame < 4:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_wjr")
            elif frame < 24:
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_wjstr")
            elif st.samus_y >= 210 and st.vertical_direction == 0:
                break
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if frame % 6 == 0 else ()), reason=f"{label}_ewh")
        if session.state.room_id == ROOM_WAREHOUSE:
            return wait_ordinary_room(session, ROOM_WAREHOUSE, settle_frames=260, label=label)
    raise TimeoutError(f"{label}: Warehouse door not settled: {session.state}")
