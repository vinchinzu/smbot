"""Metal Pirates Room (0xB62B -> 0xB482): restore-free Charged Plasma clear and door exit.

Measured on the ROM (V8 r267 arrival, E149/M19/S8/PB0, Super selected):

* Two Metal Pirates (id 0xF593, 1800 HP). A shot only hurts one while its fire animation
  shows the raised-arm sprite (a 2-frame window) or while it walks/jumps; otherwise the
  shot is deflected. Charged Plasma+Wave+Ice does 900 (uncharged 300).
* The east pirate fires two lasers per animation (two windows 33f apart) and repeats about
  every 126f. The west pirate fires one laser, leaps over Samus, then patrols between its
  home (x231) and x425 and is open in every walk/jump state.
* Windows are timed from the pirate's animation pointer (+0x1A) and instruction timer
  (+0x1C). The shot flight to a standing target is about 6 + 0.186 * (distance - 63) frames.
* Facing the west pirate while it guards x425 stalls it; it attacks once Samus is 75+ px
  away. Turning on the ground needs X released (moonwalk is on), so the fight never turns:
  Samus stays facing west and lets the leaping pirate pass.
* The exit is the upper-left alcove. PLM 0xC848 gates it and a beam shot opens it.

No RAM writes, restores or ammo use.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import require_room
from super_metroid.routes.runtime import ControllerSession, hold

ROOM_METAL_PIRATES = 0xB62B
ROOM_PLOWERHOUSE = 0xB482
PIRATE_ID = 0xF593
REQUIRED_BEAMS = 0x100B  # Charge + Plasma + Ice + Wave
PRKD_BEAMS = 0x1007      # Charge + Spazer + Ice + Wave

_ENEMY_BASE = 0x0F78
_ENEMY_STRIDE = 0x40
_ADDR_CHARGE = 0x0CD0
_ADDR_BEAMS = 0x09A6
_ADDR_EPROJ_ID = 0x1997
_ADDR_EPROJ_X = 0x1A4B
_EPROJ_DROPS = (0xF337, 0xF345)
_ADDR_PLM_ID = 0x1C37
_PLM_GATE = 0xC848
_CHARGE_READY = 60

# (animation pointer, frames shown, open to shots). The east pirate runs the first chain
# (two raised-arm windows), the west pirate the second (one window).
_CHAINS = (
    ((0xF352, 5, 0), (0xF356, 5, 0), (0xF35A, 5, 0), (0xF35E, 5, 0), (0xF362, 5, 0), (0xF366, 2, 0),
     (0xF376, 2, 0), (0xF37A, 2, 1), (0xF37E, 2, 0), (0xF382, 5, 0), (0xF386, 5, 0), (0xF38A, 5, 0),
     (0xF38E, 5, 0), (0xF392, 5, 0), (0xF396, 2, 0), (0xF3A2, 2, 0), (0xF3AA, 2, 1), (0xF3AE, 2, 0)),
    ((0xF3BA, 5, 0), (0xF3BE, 5, 0), (0xF3C2, 5, 0), (0xF3C6, 5, 0), (0xF3CA, 5, 0), (0xF3CE, 2, 0),
     (0xF3DE, 2, 0), (0xF3E2, 2, 1), (0xF3E6, 2, 0)),
)
_CHAIN_INDEX = {ptr: (c, i) for c, chain in enumerate(_CHAINS) for i, (ptr, _, _) in enumerate(chain)}
# Guard and idle loops deflect shots; every other animation (walk, jump arcs) is open.
_GUARD = (
    set(range(0xF4D4, 0xF4E5, 4)) | set(range(0xF50A, 0xF517, 4)) | set(range(0xF428, 0xF435, 4))
    | set(range(0xF2E2, 0xF2F3, 4)) | set(range(0xF304, 0xF329, 4))
    | set(ptr for chain in _CHAINS for ptr, _, _ in chain)
    | {0xF3F0, 0xF3F4, 0xF3F8}
)


def _pirates(env: object) -> list[dict[str, int]]:
    """Alive Metal Pirates as dicts (slot, x, y, hp, ai pointer, instruction timer)."""
    wram = env.data.memory.blocks[0x7E0000]  # type: ignore[attr-defined]

    def word(addr: int) -> int:
        return int(wram[addr]) | (int(wram[addr + 1]) << 8)

    out = []
    for slot in range(4):
        base = _ENEMY_BASE + slot * _ENEMY_STRIDE
        if word(base) != PIRATE_ID:
            continue
        hp = word(base + 0x14)
        if hp > 0:
            out.append({
                "slot": slot, "x": word(base + 2), "y": word(base + 6),
                "hp": hp, "ai": word(base + 0x1A), "timer": word(base + 0x1C),
            })
    return out


def _window_times(pirate: dict[str, int]) -> list[int]:
    """Frames until each upcoming open-window start of this pirate's fire animation."""
    if pirate["ai"] not in _CHAIN_INDEX:
        return []
    c, i = _CHAIN_INDEX[pirate["ai"]]
    chain = _CHAINS[c]
    out, t = [], pirate["timer"]
    for j in range(i + 1, len(chain)):
        if chain[j][2]:
            out.append(t)
        t += chain[j][1]
    return out


def _shot_flight(distance: int) -> int:
    """Frames a charged Plasma shot takes to reach a pirate ``distance`` px away."""
    return int(6 + (abs(distance) - 63) * 0.186 + 0.35)


def _drops(env: object) -> list[tuple[int, int]]:
    out = []
    for slot in range(18):
        if read_wram_u16(env, _ADDR_EPROJ_ID + slot * 2) in _EPROJ_DROPS:
            out.append((read_wram_u16(env, _ADDR_EPROJ_X + slot * 2), 0))
    return out


def _spazer_shot_hits(env: object, horizon: int = 44) -> bool:
    """Single-frame lookahead: does releasing Charge right now damage a pirate?"""
    from retro_harness.actions import snes_action

    snap = env.em.get_state()
    hp0 = sum(p["hp"] for p in _pirates(env))
    try:
        env.step(snes_action())
        for _ in range(horizon):
            env.step(snes_action("X"))
            if sum(p["hp"] for p in _pirates(env)) < hp0:
                return True
        return False
    finally:
        env.em.set_state(snap)


def _super_shot_hits(env: object, horizon: int = 32) -> bool:
    """Single-frame lookahead: does firing a Super Missile right now deal >=300 dmg to a pirate?"""
    from retro_harness.actions import snes_action

    snap = env.em.get_state()
    hp0 = sum(p["hp"] for p in _pirates(env))
    try:
        env.step(snes_action("X"))
        for _ in range(horizon):
            env.step(snes_action())
            if hp0 - sum(p["hp"] for p in _pirates(env)) >= 300:
                return True
        return False
    finally:
        env.em.set_state(snap)


def _laser_dodge(
    env: object,
    horizon: int = 16,
    *,
    check_contact: bool = False,
    hold_charge: bool = True,
) -> tuple[tuple[str, ...], int] | None:
    """If a laser or nearby pirate hits Samus within ``horizon`` frames, return (btns, hold_f) that avoids it."""
    has_proj = any(
        read_wram_u16(env, _ADDR_EPROJ_ID + slot * 2) not in (0, *_EPROJ_DROPS)
        for slot in range(18)
    )
    near_pirate = False
    if check_contact and not has_proj:
        sx = read_wram_u16(env, 0x0AF6)
        near_pirate = any(
            abs(p["x"] - sx) <= 145 and (p["ai"] not in _GUARD or abs(p["x"] - sx) <= 75)
            for p in _pirates(env)
        )
    if not has_proj and not near_pirate:
        return None
    from retro_harness.actions import snes_action

    snap = env.em.get_state()
    e0 = read_wram_u16(env, 0x09C2)
    sx0 = read_wram_u16(env, 0x0AF6)
    base_btns: tuple[str, ...] = ("X",) if hold_charge else ()
    probe_h = 16 if has_proj else horizon
    eval_h = 16 if has_proj else 44
    try:
        act_base = snes_action(*base_btns)
        stand_min = e0
        for _ in range(probe_h):
            env.step(act_base)
            stand_min = min(stand_min, read_wram_u16(env, 0x09C2))
        if stand_min >= e0:
            return None
        if has_proj:
            candidates: list[tuple[tuple[str, ...], int]] = [
                (("DOWN", *base_btns), 12),
                (("A", *base_btns), 10),
                (("A", *base_btns), 16),
            ]
        else:
            # Evaluate contact dodges over a full landing arc (44f) and keep Samus east of
            # the west pirate by only dodging in place or east.
            candidates = [
                (("DOWN", *base_btns), 14),
                (("DOWN", *base_btns), 26),
                (("RIGHT", "B", "A", *base_btns), 14),
                (("RIGHT", "B", "A", *base_btns), 22),
                (("RIGHT", "A", *base_btns), 16),
                (("RIGHT", "B"), 16),
                (("RIGHT", "B"), 24),
                (("A", *base_btns), 10),
                (("A", *base_btns), 16),
            ]
        best: tuple[int, int, tuple[str, ...], int] | None = None
        for idx, (btns, dur) in enumerate(candidates):
            env.em.set_state(snap)
            act = snes_action(*btns)
            min_e = e0
            for i in range(eval_h):
                env.step(act if i < dur else act_base)
                min_e = min(min_e, read_wram_u16(env, 0x09C2))
            if min_e == e0:
                return btns, dur
            if min_e > stand_min and (best is None or min_e > best[0]):
                best = (min_e, -idx, btns, dur)
        return (best[2], best[3]) if best is not None else None
    finally:
        env.em.set_state(snap)


def _gate_closed(env: object) -> bool:
    return any(read_wram_u16(env, _ADDR_PLM_ID + 2 * i) == _PLM_GATE for i in range(40))


def play_metal_pirates_clean_room(
    session: ControllerSession,
    *,
    stand_distance: int = 125,
    max_fight_frames: int = 3600,
    max_exit_frames: int = 700,
) -> SuperMetroidState:
    """Kill both Metal Pirates with timed Charged Plasma (or PRKD Spazer) shots and settle in 0xB482."""
    label = "metal_pirates_clean"
    require_room(session, ROOM_METAL_PIRATES, label)
    env = session.env
    state = session.state
    if state.game_state != 8 or state.health <= 0:
        raise RuntimeError(f"{label}: expected alive ordinary gameplay, got {state}")
    beams = read_wram_u16(env, _ADDR_BEAMS)
    has_plasma = (beams & REQUIRED_BEAMS) == REQUIRED_BEAMS
    has_prkd = (beams & PRKD_BEAMS) == PRKD_BEAMS
    if not (has_plasma or has_prkd):
        raise RuntimeError(
            f"{label}: needs Charge+Plasma+Ice+Wave 0x{REQUIRED_BEAMS:04X} or PRKD 0x{PRKD_BEAMS:04X}, got 0x{beams:04X}"
        )

    from super_metroid.routes.controller_common import CROUCH_POSES, fast_select_weapon

    def step(*names: str, tag: str = label) -> SuperMetroidState:
        hold(session, 1, *names, reason=tag)
        return session.state

    if not has_plasma and session.state.super_missiles > 0:
        fast_select_weapon(session, 2, label=f"{label}_sel_super")
    elif session.state.selected_item != 0:
        step("Y", tag=f"{label}_beam")

    # Fight: stand west-facing 125px from the east-most pirate, hold X (charge), and release for
    # one frame when a shot will arrive in an open window or the target is in an open state.
    # On PRKD (no Plasma), fire 600-dmg Super Missiles whenever available (each pirate drops +3 Supers).
    swept_first = False
    super_cd = 0
    for _ in range(max_fight_frames):
        pirates = _pirates(env)
        if not pirates:
            break
        if super_cd > 0:
            super_cd -= 1
        if not has_plasma and len(pirates) == 1 and not swept_first:
            swept_first = True
            if session.state.selected_item != 0:
                step("Y", tag=f"{label}_mid_beam")
            for _ in range(90):
                drops = _drops(env)
                if drops:
                    tx = min((x for x, _ in drops), key=lambda x: abs(x - session.state.samus_x))
                    if abs(tx - session.state.samus_x) <= 6:
                        step("X", tag=f"{label}_mid_drop_wait")
                    else:
                        step("LEFT" if tx < session.state.samus_x else "RIGHT", "B", "X", tag=f"{label}_mid_drop")
                elif session.state.samus_x > 545:
                    step("LEFT", "B", "X", tag=f"{label}_mid_to_drop")
                else:
                    step("X", tag=f"{label}_mid_wait")
            if not session.state.facing_left:
                step("LEFT", tag=f"{label}_mid_face_left")
            continue
        st = session.state
        target = max(pirates, key=lambda p: p["x"])
        dx = target["x"] - st.samus_x
        dist = abs(dx)
        charge = read_wram_u16(env, _ADDR_CHARGE)
        guarded = target["ai"] in _GUARD
        front = st.facing_left and dx < 0
        if has_plasma:
            if dx < 0 and dist > stand_distance + 62:
                step("LEFT", "B", "X", tag=f"{label}_approach")
            elif st.pose not in (1, 2):
                step("X", tag=f"{label}_coast")
            elif front and charge >= _CHARGE_READY and not guarded and target["y"] > 100 and 24 <= dist <= 175:
                step(tag=f"{label}_fire_open")
            elif dx < 0 and guarded and dist > stand_distance + 14:
                step("LEFT", "X", tag=f"{label}_close")
            elif dx < 0 and guarded and dist < stand_distance - 30:
                step("RIGHT", "X", tag=f"{label}_back_off")
            elif dx > 0 and guarded and dist < 75:
                step("LEFT", "X", tag=f"{label}_clear_guard")
            elif dx > 0 and guarded and dist > 115:
                step("RIGHT", "X", tag=f"{label}_moonwalk_back")
            elif front and charge >= _CHARGE_READY and any(
                t == _shot_flight(dist) - 1 for t in _window_times(target)
            ):
                step(tag=f"{label}_fire_window")
            else:
                step("X", tag=f"{label}_charge")
        elif (
            (len(pirates) >= 2 and st.super_missiles >= 7)
            or (len(pirates) == 1 and st.super_missiles >= 6 and (target["hp"] <= 600 or (target["hp"] <= 1200 and st.health <= 60)))
        ):
            if st.selected_item != 2:
                fast_select_weapon(session, 2, label=f"{label}_resel_super")
                continue
            want_left = dx < 0
            facing = (st.facing_left and want_left) or (st.facing_right and not want_left)
            if (
                facing
                and st.vertical_direction == 0
                and st.pose not in CROUCH_POSES
                and super_cd == 0
                and dist <= 220
                and (not guarded or any(2 <= t <= 38 for t in _window_times(target)))
                and _super_shot_hits(env, horizon=38)
            ):
                step("X", tag=f"{label}_fire_super")
                super_cd = 16
                continue
            dodge = (
                _laser_dodge(env, horizon=20, check_contact=True, hold_charge=False)
                if st.vertical_direction == 0
                else None
            )
            if dodge is not None:
                btns, dur = dodge
                for _ in range(dur):
                    if not _pirates(env):
                        break
                    step(*btns, tag=f"{label}_super_dodge")
            elif st.pose in CROUCH_POSES:
                step("UP", tag=f"{label}_stand")
            elif not facing and st.vertical_direction == 0:
                step("LEFT" if want_left else "RIGHT", tag=f"{label}_turn")
            elif dist > 115:
                step("LEFT" if want_left else "RIGHT", "B", tag=f"{label}_approach")
            elif dist < 95 and st.samus_x < 710:
                step("RIGHT" if want_left else "LEFT", "B", tag=f"{label}_back")
            else:
                step(tag=f"{label}_super_wait")
        else:
            if st.selected_item != 0:
                step("Y", tag=f"{label}_fallback_beam")
                continue
            dodge = (
                _laser_dodge(env, horizon=16, check_contact=True, hold_charge=True)
                if st.vertical_direction == 0
                else None
            )
            if dodge is not None:
                btns, dur = dodge
                for _ in range(dur):
                    if not _pirates(env):
                        break
                    step(*btns, tag=f"{label}_laser_dodge")
            elif st.pose in CROUCH_POSES:
                step("UP", "X", tag=f"{label}_stand_charge")
            elif front and charge >= _CHARGE_READY and st.vertical_direction == 0 and (
                not guarded or any(4 <= t <= 44 for t in _window_times(target))
            ) and _spazer_shot_hits(env, horizon=44):
                step(tag=f"{label}_fire_spazer")
            elif dx < 0 and not st.facing_left and st.vertical_direction == 0:
                step("LEFT", tag=f"{label}_face_left")
            elif dx < 0 and dist > 180:
                step("LEFT", "B", "X", tag=f"{label}_approach")
            elif dx < 0 and guarded and dist > 125:
                step("LEFT", "X", tag=f"{label}_close")
            elif dx < 0 and guarded and dist < 95 and st.samus_x < 710:
                step("RIGHT", "X", tag=f"{label}_back_off")
            elif dx > 0 and guarded and dist < 75:
                step("LEFT", "X", tag=f"{label}_clear_guard")
            elif dx > 0 and guarded and dist > 115:
                step("RIGHT", "X", tag=f"{label}_moonwalk_back")
            else:
                step("X", tag=f"{label}_charge")
    else:
        raise TimeoutError(f"{label}: pirates alive after {max_fight_frames}f: {_pirates(env)}")

    # Death drops: walk over them (energy, Supers).
    drop_limit = 240 if has_plasma else 140
    for _ in range(drop_limit):
        if not has_plasma and session.state.super_missiles >= 6 and session.state.health >= 130:
            break
        drops = _drops(env)
        if not drops:
            if has_plasma or (session.state.super_missiles >= 5 and session.state.health >= 100):
                break
            step(tag=f"{label}_drop_wait_spawn")
            continue
        target_x = min((x for x, _ in drops), key=lambda x: abs(x - session.state.samus_x))
        if abs(target_x - session.state.samus_x) <= 6:
            step(tag=f"{label}_drop_wait")
        else:
            step("LEFT" if target_x < session.state.samus_x else "RIGHT", "B", tag=f"{label}_drop_sweep")
    return _exit_to_plowerhouse(session, label, max_exit_frames)


def _exit_to_plowerhouse(session: ControllerSession, label: str, max_exit_frames: int = 700) -> SuperMetroidState:
    """Floor run west, single-jump into the upper-left alcove while shooting the gate, and settle in 0xB482."""
    env = session.env

    def step(*names: str, tag: str = label) -> SuperMetroidState:
        hold(session, 1, *names, reason=tag)
        return session.state

    if session.state.selected_item != 0:
        step("Y", tag=f"{label}_exit_beam")
    a_held = False
    for f in range(max_exit_frames):
        st = session.state
        if st.room_id == ROOM_PLOWERHOUSE:
            break
        sx, sy, vd = st.samus_x, st.samus_y, st.vertical_direction
        if sx > 100 and sy >= 170:
            a_held = False
            step("LEFT", "B", tag=f"{label}_exit_run")
        elif sx > 26:
            tap = _gate_closed(env) and (f % 2 == 0) and sy <= 165
            shoot = ("X",) if tap else ()
            if sy <= 130 and vd == 1:
                a_held = False
                step("LEFT", *shoot, tag=f"{label}_exit_alcove")
            elif vd == 0 and sy >= 165:
                if a_held:
                    a_held = False
                    step("LEFT", "B", *shoot, tag=f"{label}_exit_rel")
                else:
                    a_held = True
                    step("LEFT", "B", "A", *shoot, tag=f"{label}_exit_jump")
            elif vd == 1:
                a_held = True
                step("LEFT", "A", *shoot, tag=f"{label}_exit_rise")
            else:
                a_held = False
                step("LEFT", *shoot, tag=f"{label}_exit_fall")
        else:
            step("LEFT", tag=f"{label}_exit_door")
    else:
        raise TimeoutError(f"{label}: door not reached: {session.state}")

    for _ in range(400):
        st = session.state
        if st.room_id == ROOM_PLOWERHOUSE and st.game_state == 8 and not st.door_transition:
            return st
        step(tag=f"{label}_door_settle")
    raise TimeoutError(f"{label}: 0xB482 did not settle: {session.state}")


# ---------------------------------------------------------------- speed echoes (no Plasma)
#
# From the decompiled source (snes_editor/super_metroid_rl/sm_rev/src) and the ROM:
# * A shinespark that crashes into a wall or ceiling, or whose energy falls below 30,
#   plays a ~68f crash animation (Samus_EndSuperJump $90:D2BA). Then
#   Samus_MoveHandler_ShinesparkCrashFinish ($90:D40D) fires two echo projectiles in
#   slots 3 and 4, type 0x8029, at right angles to the spark: a right-diagonal spark
#   sends them up-left and down-right. Each moves 8 px/f out from Samus's current
#   position (ProjPreInstr_SpeedEcho $90:D4D2), through walls, until it leaves the screen.
# * An echo deals 4096 (ROM $93:86C1). WalkingSpacePirates_87C8 ($B2:87C8) reads type
#   0x8029 as beam combo 9, Plasma+Wave, which the Metal Pirate takes at x1
#   ($B4:EC74 = 0x82). One echo kills an 1800 HP pirate. Spazer combos only do x0.5.
# * The pirate turns to its guard pose ($B2:FE4B) when the highest active Samus projectile
#   comes within 32 px. EnemyMain ($A0:8FD4) checks collisions before the AI, and an echo
#   reaches the body from farther out, so the echo lands first.
# * A pirate walks or leaps (open poses) while Samus is more than 16 px above it
#   (WalkingSpacePirates_FD44/FDCE), so a ceiling crash draws it out.
# * The spark drains 1 E/f while E >= 30 ($90:D0D7). The speed counter only advances on
#   run-cycle end frames with dash held ($90:852C). Dash released keeps momentum, so
#   holding dash only on those frames turns Samus blue in about 230 px of floor.

_ADDR_ITEMS = 0x09A4
_SPEED_BOOSTER = 0x2000
_ADDR_ENERGY = 0x09C2
_ADDR_SELECTED = 0x09D2
_ADDR_SHINE_TIMER = 0x0A68
_ADDR_MOVE_HANDLER = 0x0A58
_ADDR_POSE_DIR = 0x0A1E
_ADDR_SAMUS_X = 0x0AF6
_ADDR_Y_DIR = 0x0B36
_ADDR_SPEED_COUNTER = 0x0B3E
_ADDR_PROJ_TYPE = 0x0C18
_ECHO_TYPE = 0x8029
_SPARK_MOVES = (0xD0AB, 0xD0D7, 0xD106)  # vertical, diagonal, horizontal spark
_CRASH = 0xD346  # then 0xD3F3 and 0xD40D; the echoes launch ~70f after the crash
# (walk_until speed phase, walk frames before the first dash), tried in both directions.
_CHARGE_VARIANTS = ((0, 0), (0, 10), (0, 20), (2, 0), (2, 20), (4, 0), (4, 10))
# (direction, crouched turn frames, run, jump, coast frames) after the store. Turning while
# crouched and turning on the run take different lines, so both are tried.
_SPARK_GRID = tuple(
    (d, t, r, h, c)
    for d in (-1, 1) for t in (0, 4) for r in range(0, 72, 6) for h in (6, 12, 20, 30) for c in (0, 6, 12, 20)
)
_FIRST_KILL_CANDIDATES = 12  # fastest clean first kills; avoids redundant single-core probes
_ADDR_SUPERS = 0x09CA
_ADDR_MAX_SUPERS = 0x09CC
_ADDR_EPROJ_Y = 0x1A93
_ADDR_EPROJ_KIND = 0x1AFF
_ADDR_EPROJ_ILIST = 0x1B47
_DROP_SPENT_ILIST = 0xECA7
_planning: dict[str, object] = {}


def _live_drops(env: object) -> list[tuple[int, int, int]]:
    """Uncollected enemy drops as (kind, x, y); kind 4=big E, 10=Super, 0=popping."""
    out = []
    for slot in range(18):
        if _w(env, _ADDR_EPROJ_ID + 2 * slot) not in _EPROJ_DROPS:
            continue
        if _w(env, _ADDR_EPROJ_ILIST + 2 * slot) == _DROP_SPENT_ILIST:
            continue
        x, y = _w(env, _ADDR_EPROJ_X + 2 * slot), _w(env, _ADDR_EPROJ_Y + 2 * slot)
        if x or y:
            out.append((_w(env, _ADDR_EPROJ_KIND + 2 * slot), x, y))
    return out


def _grab_mid_energy_actions(env: object, target_e: int = 62) -> list:
    """When E < 50 after Pirate 1 dies, hop through its Big Energy drops so Pirate 2 can drop Supers.

    Simulates on ``env`` and restores ``env``; returns [] if contact occurs or E < 50.
    """
    if len(_pirates(env)) != 1 or _w(env, _ADDR_ENERGY) >= 50:
        return []
    if _w(env, _ADDR_SUPERS) >= _w(env, _ADDR_MAX_SUPERS):
        return []
    snap = env.em.get_state()  # type: ignore[attr-defined]
    try:
        tally = _Tally(env)
        out: list = []
        # Wait briefly if Pirate 1's drops haven't spawned yet.
        e_drops = [(x, y) for k, x, y in _live_drops(env) if k in (2, 4, 0)]
        for _ in range(30):
            if e_drops:
                break
            a = _act()
            tally(a)
            out.append(a)
            if tally.damage > 0:
                return []
            e_drops = [(x, y) for k, x, y in _live_drops(env) if k in (2, 4, 0)]
        if not e_drops:
            return []
        tx = sum(x for x, _ in e_drops) // len(e_drops)
        ty = sum(y for _, y in e_drops) // len(e_drops)
        base_snap = env.em.get_state()  # type: ignore[attr-defined]
        base_out = list(out)
        for jdist in (35, 58, 75):
            env.em.set_state(base_snap)  # type: ignore[attr-defined]
            tally_j = _Tally(env)
            out_j = list(base_out)
            for _ in range(70):
                e = _w(env, _ADDR_ENERGY)
                if e >= target_e:
                    break
                sx, sy, vd = _w(env, _ADDR_SAMUS_X), _w(env, 0x0AFA), _w(env, _ADDR_Y_DIR)
                side = "RIGHT" if tx >= sx else "LEFT"
                if vd != 0:
                    a = _act(side, "B", "A") if (vd == 1 and sy > ty) else _act(side, "B")
                elif abs(sx - tx) <= jdist and ty < sy - 16:
                    a = _act(side, "B", "A")
                else:
                    a = _act(side, "B")
                tally_j(a)
                out_j.append(a)
                if tally_j.damage > 0:
                    break
            if tally_j.damage > 0:
                continue
            if not _grounded(env):
                px = _pirates(env)[0]["x"] if _pirates(env) else 256
                for _ in range(45):
                    if _grounded(env) or tally_j.damage > 0:
                        break
                    sx = _w(env, _ADDR_SAMUS_X)
                    a = _act("LEFT" if px >= sx else "RIGHT", "B")
                    tally_j(a)
                    out_j.append(a)
            if _grounded(env) and _w(env, _ADDR_ENERGY) >= 50 and tally_j.damage == 0:
                if _last_kill(env, top=2) is not None:
                    return out_j
        return []
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _sweep_post_kill_drops(session: ControllerSession, label: str, *, max_frames: int = 85) -> None:
    """Sweep nearby Super Missile (and needed Energy) drops after both pirates die."""
    env = session.env
    for f in range(max_frames):
        s_cur, s_max = _w(env, _ADDR_SUPERS), _w(env, _ADDR_MAX_SUPERS)
        e_cur = _w(env, _ADDR_ENERGY)
        want_s, want_e = s_cur < s_max, e_cur < 145
        if not (want_s or want_e):
            return
        drops = _live_drops(env)
        want = [
            (k, x, y) for k, x, y in drops
            if (k == 10 and want_s) or (k == 4 and want_e) or (k == 0 and f < 26)
        ]
        # Ignore far-away drops (>170px east) that aren't worth the detour.
        sx, sy, vd = _w(env, _ADDR_SAMUS_X), _w(env, 0x0AFA), _w(env, _ADDR_Y_DIR)
        want = [d for d in want if abs(d[1] - sx) <= 170]
        if not want:
            return
        # Prioritize Supers first, then east-most first so the final sweep flows west toward the exit.
        _, tx, ty = min(want, key=lambda d: (0 if d[0] == 10 else (1 if d[0] == 0 else 2), -d[1]))
        dx = tx - sx
        if abs(dx) <= 6:
            if ty < sy - 18 and vd == 0:
                hold(session, 1, "A", reason=f"{label}_drop_hop")
            elif ty < sy - 18 and vd == 1:
                hold(session, 1, "A", reason=f"{label}_drop_rise")
            else:
                hold(session, 1, reason=f"{label}_drop_wait")
        else:
            side = "RIGHT" if dx > 0 else "LEFT"
            if ty < sy - 20 and abs(dx) <= 44 and vd in (0, 1):
                hold(session, 1, side, "B", "A", reason=f"{label}_drop_jump")
            else:
                hold(session, 1, side, "B", reason=f"{label}_drop_run")


def _w(env: object, addr: int) -> int:
    """WRAM word from the bank block (read_wram_u16 copies all RAM below $2000)."""
    block = env.data.memory.blocks[0x7E0000]  # type: ignore[attr-defined]
    return int(block[addr]) | (int(block[addr + 1]) << 8)


def _act(*names: str) -> list[int]:
    from retro_harness.actions import snes_action

    return snes_action(*names)


def _grounded(env: object) -> bool:
    return _w(env, _ADDR_Y_DIR) == 0


def _speed_phase(env: object) -> int:
    return _w(env, _ADDR_SPEED_COUNTER) >> 8


def _echoes_out(env: object) -> bool:
    return any(_w(env, _ADDR_PROJ_TYPE + 2 * i) == _ECHO_TYPE for i in (3, 4))


def _alive(env: object) -> set[int]:
    return {p["slot"] for p in _pirates(env)}


def _hit_within(env: object, seq: list, horizon: int) -> bool:
    """Does Samus lose energy within ``horizon`` frames of ``seq`` (its last action repeated)?"""
    snap = env.em.get_state()  # type: ignore[attr-defined]
    try:
        e0 = _w(env, _ADDR_ENERGY)
        for f in range(horizon):
            env.step(seq[min(f, len(seq) - 1)])  # type: ignore[attr-defined]
            if _w(env, _ADDR_ENERGY) < e0:
                return True
        return False
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _counter_after(env: object, action: list) -> int:
    snap = env.em.get_state()  # type: ignore[attr-defined]
    try:
        env.step(action)  # type: ignore[attr-defined]
        return _w(env, _ADDR_SPEED_COUNTER)
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _pass_pirate(env: object, side: str) -> list:
    """Run past a pirate untouched: a one-frame beam tap (it guards, $B2:FE4B) or, failing
    that, a hop, each at the latest clean frame within 24. Empty if neither is clean."""
    run = _act(side, "B")
    for move in ([_act(side, "B", "X")], [_act(side, "B", "A")] * 10):
        for k in range(24, -1, -1):
            seq = [run] * k + move + [run]
            if not _hit_within(env, seq, 34):
                return seq[:-1]
    return []


def _charge_actions(env: object, d: int, walk_until: int = 0, pre_walk: int = 0, max_frames: int = 200) -> list | None:
    """Buttons that run toward ``d`` until blue and crouch to store a spark, or None.

    ``pre_walk`` grounded frames walk first; below speed phase ``walk_until`` dash is held
    only on frames that advance the speed counter. Restores ``env``.
    """
    snap = env.em.get_state()  # type: ignore[attr-defined]
    side = "LEFT" if d < 0 else "RIGHT"
    out: list = []
    queued: list = []
    still, x_prev = 0, -1
    energy = _w(env, _ADDR_ENERGY)
    try:
        for _ in range(max_frames):
            if _speed_phase(env) >= 4 and _grounded(env):
                a = _act("DOWN", "B")
                env.step(a)  # type: ignore[attr-defined]
                out.append(a)
                if _w(env, _ADDR_SHINE_TIMER):
                    return out if _w(env, _ADDR_ENERGY) >= energy else None  # hit on the way
                continue
            extra = ("Y",) if _w(env, _ADDR_SELECTED) else ()
            if queued:
                a = queued.pop(0)
            elif not _grounded(env):
                a = _act(side, *extra)
            elif pre_walk > 0:
                pre_walk -= 1
                a = _act(side, *extra)
            else:
                a = _act(side, "B", *extra)
                sx = _w(env, _ADDR_SAMUS_X)
                ahead = any(0 < (p["x"] - sx) * d < 140 for p in _pirates(env))
                if ahead and _hit_within(env, [a], 28):
                    queued = _pass_pirate(env, side)
                    if queued:
                        a = queued.pop(0)
                if not queued and _speed_phase(env) < walk_until:
                    slow = _act(side, *extra)
                    if _counter_after(env, slow) == _counter_after(env, a):
                        a = slow
            env.step(a)  # type: ignore[attr-defined]
            out.append(a)
            x = _w(env, _ADDR_SAMUS_X)
            still = still + 1 if (x == x_prev and _grounded(env)) else 0
            x_prev = x
            if still >= 4 or _w(env, _ADDR_ENERGY) == 0:
                return None  # against a wall before blue, or dead
        return None
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _spark_actions(face_left: bool, d: int, turn: int, run: int, jump: int, coast: int) -> list:
    """Turn crouched if asked, stand, run ``run`` toward ``d``, jump, coast, then a diagonal spark."""
    side = "LEFT" if d < 0 else "RIGHT"
    seq = [_act(side, "DOWN")] * turn if (d < 0) != face_left else []
    seq += [_act("UP")] * 6 + [_act(side, "B")] * run
    seq += [_act(side, "B", "A")] * jump + [_act(side)] * coast
    return seq + [_act(side, "R")] * 2 + [_act(side, "A", "R")] * 3


class _Tally:
    """Steps an emulator and adds up energy lost to hits (spark drain excluded)."""

    def __init__(self, env: object) -> None:
        self.env, self.frames, self.damage = env, 0, 0
        self.energy, self.move = _w(env, _ADDR_ENERGY), _w(env, _ADDR_MOVE_HANDLER)

    def __call__(self, action: list) -> None:
        self.env.step(action)  # type: ignore[attr-defined]
        self.frames += 1
        energy, move = _w(self.env, _ADDR_ENERGY), _w(self.env, _ADDR_MOVE_HANDLER)
        drain = move in _SPARK_MOVES or self.move in _SPARK_MOVES or (move == _CRASH and self.move != _CRASH)
        if energy < self.energy and not drain:
            self.damage += self.energy - energy
        self.energy, self.move = energy, move


def _echo_wait(env: object, step) -> int:
    """Idle until the echoes have come and gone (or 250f). Returns frames used."""
    seen = False
    for n in range(250):
        seen = seen or _echoes_out(env)
        if seen and not _echoes_out(env):
            return n
        step(_act())
    return 250


def _spark_outcome(env: object, seq: list) -> dict:
    """Play ``seq``, idle until the echoes are gone and Samus lands. Restores ``env``.

    Returns the kills as (frame, slot), the energy lost to hits, and where and when Samus lands.
    """
    snap = env.em.get_state()  # type: ignore[attr-defined]
    try:
        alive, tally = _alive(env), _Tally(env)
        kills, seen, gone, crashed = [], False, False, False
        for f in range(len(seq) + 260):
            tally(seq[f] if f < len(seq) else _act())
            now = _alive(env)
            kills += [(f, slot) for slot in alive - now]
            alive = now
            crashed = crashed or _w(env, _ADDR_MOVE_HANDLER) == _CRASH
            seen = seen or _echoes_out(env)
            gone = gone or (seen and not _echoes_out(env))
            if gone and _grounded(env):
                return {"kills": kills, "damage": tally.damage, "land": f, "x": _w(env, _ADDR_SAMUS_X)}
            if f > len(seq) + 20 and not crashed:
                break  # never sparked
        return {"kills": kills, "damage": tally.damage, "land": None, "x": None}
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _face_left(env: object) -> bool:
    return _w(env, _ADDR_POSE_DIR) & 0xFF == 4  # pose direction: 4 left, 8 right


def _kill_candidates(env: object, *, slack: int = 8, margin: int = 0) -> list[tuple[int, list]]:
    """Clean echo kills from here as (frames to the kill, buttons), fastest first. Restores ``env``.

    Every charge variant is tried; spark plans run shortest first, and once one kills, plans up
    to ``slack`` button frames longer still run. Plans that cannot beat the best kill by
    ``margin`` frames are skipped.
    """
    found: list[tuple[int, list]] = []
    seen: set[tuple] = set()
    for d in (-1, 1):
        for walk_until, pre_walk in _CHARGE_VARIANTS:
            charge = _charge_actions(env, d, walk_until, pre_walk)
            if charge is None or _key(charge) in seen:
                continue
            seen.add(_key(charge))
            snap = env.em.get_state()  # type: ignore[attr-defined]
            try:
                for a in charge:
                    env.step(a)  # type: ignore[attr-defined]
                face_left = _face_left(env)
                cutoff = None
                for plan in sorted(_SPARK_GRID, key=lambda p: p[1] + p[2] + p[3] + p[4]):
                    if plan[1] and (plan[0] < 0) == face_left:
                        continue  # no turn needed: same as turn 0
                    length = plan[1] + plan[2] + plan[3] + plan[4]
                    if cutoff is not None and length > cutoff:
                        break
                    if found and len(charge) + length + 70 >= found[0][0] + margin:
                        break  # cannot crash in time
                    seq = _spark_actions(face_left, *plan)
                    res = _spark_outcome(env, seq)
                    if res["damage"] or not res["kills"] or res["land"] is None:
                        continue
                    found.append((len(charge) + res["kills"][0][0] + 1, charge + seq))
                    found.sort(key=lambda c: c[0])
                    cutoff = length + slack if cutoff is None else cutoff
            finally:
                env.em.set_state(snap)  # type: ignore[attr-defined]
    return [c for c in found if c[0] < found[0][0] + max(margin, 1)] if found else []


def _sweep_and_exit(env: object) -> tuple[int, int, int]:
    """Frames, exit energy, and exit supers from here through drop sweep + 0xB482 exit. Restores ``env``."""
    from super_metroid.routes.skills.race import RolloutSession

    snap = env.em.get_state()  # type: ignore[attr-defined]
    try:
        session = RolloutSession(env)
        _sweep_post_kill_drops(session, "metal_pirates_drop_probe")  # type: ignore[arg-type]
        st = _exit_to_plowerhouse(session, "metal_pirates_exit_probe")  # type: ignore[arg-type]
        return session.frame, st.health, st.super_missiles
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _last_kill_scored(env: object, top: int = 6) -> tuple[tuple[int, int, int], int, int, int, list] | None:
    """Best last-pirate kill: (score, total_frames, exit_e, exit_s, buttons). Restores ``env``."""
    s0 = _w(env, _ADDR_SUPERS)
    best: tuple[tuple[int, int, int], int, int, int, list] | None = None
    for _, buttons in _kill_candidates(env, margin=60)[:top]:
        snap = env.em.get_state()  # type: ignore[attr-defined]
        try:
            tally = _Tally(env)
            for a in buttons:
                tally(a)
            _echo_wait(env, tally)
            if tally.damage or _pirates(env):
                continue
            ex_f, ex_e, ex_s = _sweep_and_exit(env)
            total = tally.frames + ex_f
            score = (0 if ex_e >= 135 else 1, total - 110 * max(0, ex_s - s0), -ex_e)
        except (RuntimeError, TimeoutError):
            continue
        finally:
            env.em.set_state(snap)  # type: ignore[attr-defined]
        if best is None or score < best[0]:
            best = (score, total, ex_e, ex_s, buttons)
    return best


def _last_kill(env: object, top: int = 6) -> tuple[int, list] | None:
    """Buttons for the last pirate that minimize effective room cost (frames - 110*dS),
    among the ``top`` fastest clean kills within 60f of the best. Restores ``env``."""
    res = _last_kill_scored(env, top=top)
    return (res[1], res[4]) if res is not None else None


def _first_kill_probe(env: object, job: tuple) -> tuple[int, int] | None:
    """Worker: frames to a clean first kill by (charge, spark plan), and the landing x."""
    charge, plan = job
    for a in charge:
        env.step(a)  # type: ignore[attr-defined]
    res = _spark_outcome(env, _spark_actions(_face_left(env), *plan))
    if res["damage"] or not res["kills"] or res["land"] is None:
        return None
    return len(charge) + res["kills"][0][0] + 1, res["x"]


def _room_probe(env: object, job: tuple) -> int | None:
    """Worker: frames to 0xB482 after this first kill, with the best last kill; None if hit."""
    charge, plan = job
    tally = _Tally(env)
    for a in list(charge) + _spark_actions(_face_after(env, charge), *plan):
        tally(a)
    _echo_wait(env, tally)
    if tally.damage or len(_pirates(env)) != 1:
        return None
    last = _last_kill(env)
    return None if last is None else tally.frames + last[0]


def _face_after(env: object, charge: list) -> bool:
    snap = env.em.get_state()  # type: ignore[attr-defined]
    try:
        for a in charge:
            env.step(a)  # type: ignore[attr-defined]
        return _face_left(env)
    finally:
        env.em.set_state(snap)  # type: ignore[attr-defined]


def _planning_env(session: ControllerSession, *, rom_path: str | None = None) -> object:
    """A fast-core emulator at the live frame (the session's own when it already is one)."""
    env = session.env
    if hasattr(env, "wram"):
        return env
    from super_metroid.dev.common import make_search_env, state_backend

    resolved_rom = rom_path or (str(getattr(env, "rom_path", "") or "") or None)
    state = env.em.get_state()  # type: ignore[attr-defined]
    backend = state_backend(state)
    cache_key = f"{backend}:{resolved_rom or ''}"
    if cache_key not in _planning:
        kwargs: dict[str, object] = {"backend": backend}
        if resolved_rom:
            kwargs["rom_path"] = resolved_rom
        _planning[cache_key] = make_search_env(**kwargs)  # type: ignore[arg-type]
    planner = _planning[cache_key]
    planner.em.set_state(state)  # type: ignore[attr-defined]
    return planner


def _key(actions: list) -> tuple:
    return tuple(tuple(int(v) for v in a) for a in actions)


def _plan_echo_kill(session: ControllerSession, label: str, *, rom_path: str | None = None) -> list | None:
    """Buttons for the next echo kill from the live frame (charge, spark), or None.

    With one pirate left: the kill whose exit reaches 0xB482 soonest. With two: every charge
    and spark plan races for a clean first kill, the fastest are each played out through the
    last kill and the exit, and the fastest room wins.
    """
    import time

    from super_metroid.routes.skills.race import race_map

    t0 = time.time()
    resolved_rom = rom_path or (str(getattr(session.env, "rom_path", "") or "") or None)
    env = _planning_env(session, rom_path=resolved_rom)
    if len(_pirates(env)) == 1:
        def _parallel_last_kill(probe_env: object, probe_sess: ControllerSession) -> tuple[int, int, int, list] | None:
            s0 = _w(probe_env, _ADDR_SUPERS)
            c_list: list = []
            for d in (-1, 1):
                for wu, pw in _CHARGE_VARIANTS:
                    a_c = _charge_actions(probe_env, d, wu, pw)
                    if a_c is not None and all(_key(a_c) != _key(x) for x in c_list):
                        c_list.append(a_c)
            p_jobs = []
            for c in c_list:
                fl = _face_after(probe_env, c)
                p_jobs += [(c, p) for p in _SPARK_GRID if not (p[1] and (p[0] < 0) == fl)]
            if not p_jobs:
                return None
            p_res = race_map(probe_sess, _first_kill_probe, p_jobs)
            p_ranked = sorted((r[0], i) for i, r in enumerate(p_res) if r is not None)
            if not p_ranked:
                return None
            cutoff_f = p_ranked[0][0] + 45
            best_k: tuple[tuple[int, int, int], int, int, int, list] | None = None
            snap_l = probe_env.em.get_state()  # type: ignore[attr-defined]
            try:
                for kf, idx in p_ranked[:24]:
                    if kf > cutoff_f:
                        break
                    charge, plan = p_jobs[idx]
                    probe_env.em.set_state(snap_l)  # type: ignore[attr-defined]
                    btns = list(charge) + _spark_actions(_face_after(probe_env, charge), *plan)
                    tally = _Tally(probe_env)
                    for a in btns:
                        tally(a)
                    _echo_wait(probe_env, tally)
                    if tally.damage or _pirates(probe_env):
                        continue
                    try:
                        ex_f, ex_e, ex_s = _sweep_and_exit(probe_env)
                    except (RuntimeError, TimeoutError):
                        continue
                    total = tally.frames + ex_f
                    sc = (0 if ex_e >= 135 else 1, total - 110 * max(0, ex_s - s0), -ex_e)
                    if best_k is None or sc < best_k[0]:
                        best_k = (sc, total, ex_e, ex_s, btns)
            finally:
                probe_env.em.set_state(snap_l)  # type: ignore[attr-defined]
            return (best_k[1], best_k[2], best_k[3], best_k[4]) if best_k is not None else None

        res_last = _parallel_last_kill(env, session)
        prefix: list = []
        if res_last is None:
            # Step away from the surviving pirate for runway before charging.
            px = _pirates(env)[0]["x"]
            sx = _w(env, _ADDR_SAMUS_X)
            away = "LEFT" if px >= sx else "RIGHT"
            e0 = _w(env, _ADDR_ENERGY)
            snap = env.em.get_state()  # type: ignore[attr-defined]
            try:
                for step_n in (20, 40, 60):
                    env.em.set_state(snap)  # type: ignore[attr-defined]
                    run = [_act(away, "B") for _ in range(step_n)]
                    for a in run:
                        env.step(a)  # type: ignore[attr-defined]
                    if _w(env, _ADDR_ENERGY) < e0 or not _pirates(env):
                        continue
                    cand = _last_kill(env, top=12)
                    if cand is not None:
                        res_last, prefix = (cand[0], 0, 0, cand[1]), run
                        break
            finally:
                env.em.set_state(snap)  # type: ignore[attr-defined]
        print(
            f"[{label}] last pirate: room done in {res_last and (len(prefix) + res_last[0])}f "
            f"(E={res_last[1] if res_last else 0}, S={res_last[2] if res_last else 0}, "
            f"shift {len(prefix)}f, {time.time() - t0:.0f}s)",
            flush=True,
        )
        return (prefix + res_last[3]) if res_last else None
    charges: list = []
    for d in (-1, 1):
        for walk_until, pre_walk in _CHARGE_VARIANTS:
            acts = _charge_actions(env, d, walk_until, pre_walk)
            if acts is not None and all(_key(acts) != _key(c) for c in charges):
                charges.append(acts)
    jobs = []
    for charge in charges:
        face_left = _face_after(env, charge)
        jobs += [(charge, p) for p in _SPARK_GRID if not (p[1] and (p[0] < 0) == face_left)]
    probes = race_map(session, _first_kill_probe, jobs)
    ranked = sorted((r[0], r[1], i) for i, r in enumerate(probes) if r is not None)
    firsts = [(kill, land_x, jobs[i]) for kill, land_x, i in ranked[:_FIRST_KILL_CANDIDATES]]
    if not firsts:
        print(f"[{label}] {len(charges)} charges, no clean first kill ({time.time() - t0:.0f}s)", flush=True)
        return None
    rooms = race_map(session, _room_probe, [job for _, _, job in firsts])
    done = sorted((n, i) for i, n in enumerate(rooms) if n is not None)
    print(
        f"[{label}] {len(charges)} charges, {len(ranked)} clean first kills (best {ranked[0][0]}f); "
        f"{len(done)}/{len(firsts)} of those clear the room, best {done[0][0] if done else None}f "
        f"({time.time() - t0:.0f}s)",
        flush=True,
    )
    if not done:
        kill, land_x, (charge, plan) = firsts[0]
        print(f"[{label}] no direct 2nd kill; taking fastest 1st kill {kill}f, lands x{land_x}, plan {plan}", flush=True)
        return list(charge) + _spark_actions(_face_after(env, charge), *plan)
    kill, land_x, (charge, plan) = firsts[done[0][1]]
    print(f"[{label}] first kill at {kill}f, lands x{land_x}, plan {plan}", flush=True)
    return list(charge) + _spark_actions(_face_after(env, charge), *plan)


def play_metal_pirates_echo_room(
    session: ControllerSession,
    *,
    rom_path: str | None = None,
) -> SuperMetroidState:
    """Kill both Metal Pirates with shinespark echoes, then exit to 0xB482.

    Each kill is a planned speed charge, crouch store and diagonal spark into the ceiling.
    The crash echoes are what kill (see the notes above). Without Speed Booster, or if no
    clean plan clears, it falls back to the beam and Super fight.
    """
    label = "metal_pirates_echo"
    require_room(session, ROOM_METAL_PIRATES, label)
    env = session.env
    resolved_rom = rom_path or (str(getattr(env, "rom_path", "") or "") or None)
    if not read_wram_u16(env, _ADDR_ITEMS) & _SPEED_BOOSTER:
        return _beam_fight_from_anywhere(session, label)
    while _pirates(env):
        if len(_pirates(env)) == 1:
            grab = _grab_mid_energy_actions(_planning_env(session, rom_path=resolved_rom))
            for a in grab:
                session.step(a, f"{label}_mid_energy")
        buttons = _plan_echo_kill(session, label, rom_path=resolved_rom)
        if buttons is None:
            print(f"[{label}] no echo plan from {session.state}; falling back to the beam fight", flush=True)
            return _beam_fight_from_anywhere(session, label)
        alive = len(_pirates(env))
        for a in buttons:
            session.step(a, f"{label}_spark")
        _echo_wait(env, lambda a: session.step(a, f"{label}_echo"))
        if len(_pirates(env)) >= alive:
            raise RuntimeError(f"{label}: planned spark did not kill: {session.state}")
    _sweep_post_kill_drops(session, label)
    return _exit_to_plowerhouse(session, label)


def _beam_fight_from_anywhere(session: ControllerSession, label: str) -> SuperMetroidState:
    """The beam and Super fight, after stepping off the east door ledge if Samus is still on it."""
    for _ in range(90):
        st = session.state
        if st.samus_y >= 171 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_drop")
    return play_metal_pirates_clean_room(session)
