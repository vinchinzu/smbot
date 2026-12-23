"""Kraid: searched quick kill, older scripted fights, and the Varia pickup.

The route skill is :func:`play_kraid_adaptive_kill`: no fixed shot timings and
no entry delay. :func:`play_kraid_quick_kill_no_hijump` is the fixed-timing V10
skill, kept so V10 rebuilds; it only clears a few entry frames. The Super-spray
:func:`play_kraid_fight` serves the assisted boss closeout.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

from retro_harness.actions import buttons
from super_metroid.combat.features import kraid_catalog
from super_metroid.combat.primitives import (
    ensure_weapon,
    lane_hold_action,
    settle_standing,
    spray_action,
)
from super_metroid.ram import (
    GameplayPhase,
    SuperMetroidState,
    parse_env_state,
    read_bank7e_wram,
    read_wram_u16,
)
from super_metroid.routes.controller_common import ensure_beam_ready, is_morph, select_weapon, unmorph
from super_metroid.routes.runtime import ControllerSession, hold
from super_metroid.routes.skills.beam import BeamSpec, live_drops, play_door_leg, sweep_drops

ROOM_KRAID = 0xA59F
ROOM_VARIA = 0xA6E2
VARIA_MASK = 0x0001
# Brinstar boss bits live at $7E:D829; bit 0 = Kraid defeated.
ADDR_BRINSTAR_BOSS_BITS = 0xD829
KRAID_BOSS_BIT = 0x01
# Selected item index for Super Missiles / beams.
WEAPON_SUPERS = 2
WEAPON_BEAM = 0
KRAID_FUNCTION = 0x0FA8
KRAID_ANIMATION = 0x0FAA
KRAID_ANIMATION_TIMER = 0x0FAC
KRAID_PHASE_ONE_THINKING = 0xAEA4
KRAID_HALF_OPEN_MOUTH = 0x96F4


@dataclass(frozen=True)
class KraidStrategy:
    """Tunable left-lane Super spray parameters."""

    min_x: int = 50
    max_x: int = 260
    jump_hold_frames: int = 10
    jump_period: int = 50
    fire_hold_frames: int = 6
    fire_period: int = 12
    max_fight_frames: int = 15_000
    # After body HP 0, wait this many frames for the boss bit (death anim).
    boss_bit_grace_frames: int = 1_200


@dataclass(frozen=True)
class KraidEvidence:
    start_frame: int
    body_zero_frame: int | None
    boss_bit_frame: int | None
    end_frame: int
    peak_body_hp: int
    min_body_hp: int
    action_frames: int
    final_body_hp: int
    boss_bit_set: bool
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {
            "start_frame": self.start_frame,
            "body_zero_frame": self.body_zero_frame,
            "boss_bit_frame": self.boss_bit_frame,
            "end_frame": self.end_frame,
            "peak_body_hp": self.peak_body_hp,
            "min_body_hp": self.min_body_hp,
            "action_frames": self.action_frames,
            "final_body_hp": self.final_body_hp,
            "boss_bit_set": self.boss_bit_set,
            "outcome": self.outcome,
        }


def brinstar_boss_bits(env: Any) -> int:
    """Read Brinstar boss flags ($7E:D829) via bank-$7E WRAM."""
    return int(read_bank7e_wram(env)[ADDR_BRINSTAR_BOSS_BITS])


def kraid_defeated(env: Any) -> bool:
    """True when Brinstar boss bit 0 is set (Kraid)."""
    return bool(brinstar_boss_bits(env) & KRAID_BOSS_BIT)


def body_hp(state: SuperMetroidState) -> int:
    """Kraid body HP from enemy0 (live probes pin body to slot 0)."""
    return int(state.enemy0_hp)


def fight_kraid_action(
    state: SuperMetroidState,
    frame_index: int,
    strategy: KraidStrategy = KraidStrategy(),
    *,
    body_dead: bool = False,
) -> tuple[str, ...]:
    """One-frame button names for the Super-spray Kraid policy.

    ``body_dead`` is True after body HP has hit 0 (death animation / exit
    prep). Returns button name tuples suitable for ``hold(session, 1, *names)``.

    Measured clear: doorway entry (``eye_hj_kraid_entry``) body-zero ~1321f,
    boss bit ~1520f, zero energy restored under unlimited-assist contract.
    """
    x = state.samus_x
    # Off-map / wall wrap: idle and let the runner re-place if needed.
    if x > 60_000:
        return ()

    if body_dead:
        # Death animation: keep some motion so the camera unlocks.
        if state.pose in (137, 138):  # knockback / spin variants
            if (frame_index // 30) % 2 == 0:
                return ("LEFT",)
            return ("RIGHT", "A", "B")
        return ("RIGHT", "B", "A")

    # Lane: stay left-mid so Supers hit the rising body without walking into it.
    if x > strategy.max_x or x < strategy.min_x:
        return lane_hold_action(
            x,
            min_x=strategy.min_x,
            max_x=strategy.max_x,
            face="RIGHT",
            dash=True,
        )

    return spray_action(
        frame_index,
        face="RIGHT",
        fire_period=strategy.fire_period,
        fire_hold_frames=strategy.fire_hold_frames,
        jump_period=strategy.jump_period,
        jump_hold_frames=strategy.jump_hold_frames,
        dash_when_not_jumping=True,
    )


# ---------------------------------------------------------------- adaptive kill
# No fixed shot timings and no entry delay: from whatever frame the room is
# entered, the ROM is asked which volley lands soonest (save, try, restore).
KRAID_EYE_HIT = 0xB6D7
KRAID_MOUTH_ATTACK = 0xAEE4
KRAID_BODY_HP = 1000
_SHOT_DAMAGE = {1: 100, 2: 300}  # selected item -> damage in the mouth
_EYE_LEAD = 44  # the eye can already be hit this long before the phase-one cue


@dataclass(frozen=True)
class Volley:
    """``wait`` frames, then a jump and a shot ``fire`` frames later.

    ``weapon`` 0 is the eye shot: the held charge is released at that frame.
    """

    weapon: int
    wait: int
    jump: int
    fire: int


@dataclass(frozen=True)
class KraidKill:
    actions: tuple[Any, ...]
    cue_frame: int  # ROM phase-one cue, counted from the search start
    kill_frame: int
    shots: tuple[tuple[int, Volley], ...]  # (landing frame, volley)
    rollouts: int


def _btn_bit(name: str) -> int:
    row = buttons(name)
    for i, v in enumerate(row[:12]):
        if v:
            return 1 << i
    raise ValueError(f"unknown SNES button {name!r}")


_BIT_A = _btn_bit("A")
_BIT_X = _btn_bit("X")
_BIT_Y = _btn_bit("Y")
_BIT_SELECT = _btn_bit("SELECT")


def _restore_kraid_state(env: Any, blob: bytes) -> None:
    if env.em.set_state(blob) is False:
        raise RuntimeError("kraid: restore failed")


def _volley_step_fast(env: Any, ram: Any, frame: int, volley: Volley) -> Any:
    """Step one volley frame without allocating action arrays when ``step_mask`` is available."""
    shot = volley.wait + volley.fire
    jump_on = volley.wait <= frame < volley.wait + volley.jump
    selected = int(ram[0x09D2])
    switch_btn = None
    if selected != volley.weapon and frame < shot and frame % 4 < 2:
        switch_btn = "Y" if selected > volley.weapon else "SELECT"
    fire_on = (frame < shot) if volley.weapon == 0 else (frame == shot)
    step_mask = getattr(env.em, "step_mask", None)
    if step_mask is not None:
        mask = _BIT_A if jump_on else 0
        if switch_btn == "Y":
            mask |= _BIT_Y
        elif switch_btn == "SELECT":
            mask |= _BIT_SELECT
        if fire_on:
            mask |= _BIT_X
        step_mask(mask)
        return _restored_ram(env)
    keys = ["A"] if jump_on else []
    if switch_btn is not None:
        keys.append(switch_btn)
    if fire_on:
        keys.append("X")
    action = buttons(*keys)
    env.em.set_button_mask(action, 0)
    env.em.step()
    return _restored_ram(env)


def _volley_step(env: Any, ram: Any, frame: int, volley: Volley) -> tuple[Any, Any]:
    """Play frame ``frame`` of a volley; return ``(action, ram after it)``."""
    shot = volley.wait + volley.fire
    keys = ["A"] if volley.wait <= frame < volley.wait + volley.jump else []
    selected = int(ram[0x09D2])
    # Lag frames swallow taps, so selection is closed-loop.
    if selected != volley.weapon and frame < shot and frame % 4 < 2:
        keys.append("Y" if selected > volley.weapon else "SELECT")
    if (frame < shot) if volley.weapon == 0 else (frame == shot):
        keys.append("X")
    action = buttons(*keys)
    env.em.set_button_mask(action, 0)
    env.em.step()
    return action, _restored_ram(env)


def _restored_ram(env: Any) -> Any:
    wram = getattr(env, "wram", None)
    if wram is not None:
        return wram
    env.data.update_ram()
    return env.get_ram()


def _ram_u16(ram: Any, address: int) -> int:
    return int(ram[address]) | int(ram[address + 1]) << 8


def _try_volleys(
    job: tuple[bytes, int, list[tuple[tuple[int, int, int], list[int]]]],
) -> list[tuple[int, bool, int, int, Volley]]:
    """``(energy lost, mouth let go, landing, shot frame, volley)`` for volleys that land.

    Shots sharing a run-up ``(weapon, wait, jump)`` branch off one simulation of
    it. A hit in a narrow window snaps the mouth back to half-open with a fresh
    timer, leaving room for the next shot; any other hit lets it close.
    """
    from retro_harness.fastcore.pool import worker_env

    blob, target_hp, groups = job
    env = worker_env()
    get_fork = env.em.get_fast_state if hasattr(env.em, "get_fast_state") else env.em.get_state
    landed = []
    for (weapon, wait, jump), fires in groups:
        _restore_kraid_state(env, blob)
        ram = _restored_ram(env)
        energy = _ram_u16(ram, 0x09C2)
        ammo_at = {1: 0x09C6, 2: 0x09CA}.get(weapon)
        loaded = _ram_u16(ram, ammo_at) if ammo_at else 0
        trunk, frame = Volley(weapon, wait, jump, 1 << 20), 0
        for fire in sorted(fires):
            volley, shot = Volley(weapon, wait, jump, fire), wait + fire
            while frame < shot:
                ram = _volley_step_fast(env, ram, frame, trunk)
                frame += 1
            fork, after = get_fork(), ram
            for f in range(shot, shot + 45):
                after = _volley_step_fast(env, after, f, volley)
                if _ram_u16(after, 0x09C2) == 0 or (
                    ammo_at and f == shot + 4 and _ram_u16(after, ammo_at) >= loaded
                ):
                    break  # dead, or the shot never left the cannon
                if (
                    _ram_u16(after, KRAID_FUNCTION) == KRAID_EYE_HIT
                    if weapon == 0
                    else _ram_u16(after, 0x0F8C) <= target_hp
                ):
                    held = (
                        _ram_u16(after, KRAID_ANIMATION) == KRAID_HALF_OPEN_MOUTH
                        and _ram_u16(after, KRAID_ANIMATION_TIMER) >= 60
                    )
                    lost = energy - _ram_u16(after, 0x09C2)
                    landed.append((lost, not held, f + 1, shot, volley))
                    break
            _restore_kraid_state(env, fork)
            ram = _restored_ram(env)
    return landed


def search_kraid_kill(
    env: Any,
    *,
    width: int = 4,
    jobs: int = 0,
    rom_path: str | None = None,
) -> KraidKill:
    """Beam search over volleys from a held charge on the ledge to HP zero.

    Each level keeps ``width`` volleys that remove health without damage,
    preferring ones that hold the mouth open and then the soonest; a node
    resumes right after its shot leaves, so shots may overlap. Leaves the
    emulator where it started.
    """
    from retro_harness.fastcore.pool import get_pool
    from super_metroid.dev.common import SearchEnvFactory, env_rom_path, rollout_jobs, state_backend

    start = env.em.get_state()
    charge = buttons("X")
    for cue in range(1, 2400):
        env.step(charge)
        if read_wram_u16(env, KRAID_FUNCTION) == KRAID_PHASE_ONE_THINKING:
            break
    else:
        raise RuntimeError("kraid: phase-one cue never came")
    _restore_kraid_state(env, start)
    lead = [charge] * max(0, cue - _EYE_LEAD)
    for action in lead:
        env.step(action)
    backend = state_backend(start)
    resolved_rom = str(Path(rom_path).resolve()) if rom_path else env_rom_path(env)
    jobs = rollout_jobs(backend, jobs)
    rollouts = 0

    def advance(blob: bytes, volley: Volley, frames: int) -> tuple[bytes, list[Any]]:
        _restore_kraid_state(env, blob)
        ram, actions = _restored_ram(env), []
        for frame in range(frames):
            action, ram = _volley_step(env, ram, frame, volley)
            actions.append(action)
        return env.em.get_state(), actions

    def mouth_opens_in(blob: bytes) -> int:
        _restore_kraid_state(env, blob)
        for frame in range(1, 151):
            env.step(buttons())
            if read_wram_u16(env, KRAID_FUNCTION) == KRAID_MOUTH_ATTACK:
                return frame
        return 0

    # node: (blob, actions, hp left once shots in flight land, energy lost, shots)
    root = (env.em.get_state(), lead, KRAID_BODY_HP, 0, ())
    best: tuple | None = None  # (energy lost, kill frame, actions, shots)
    skip_dsp = backend == "snes9x"
    pool, owned = get_pool(
        (backend, skip_dsp, resolved_rom),
        jobs,
        SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom),
    )
    try:

        def run(blob: bytes, target: int, volleys: list[Volley]) -> list[tuple]:
            nonlocal rollouts
            rollouts += len(volleys)
            run_ups: dict[tuple[int, int, int], list[int]] = {}
            for v in volleys:
                run_ups.setdefault((v.weapon, v.wait, v.jump), []).append(v.fire)
            groups = list(run_ups.items())
            chunks = [groups[i :: jobs * 3] for i in range(jobs * 3)]
            parts = pool.map(_try_volleys, [(blob, target, c) for c in chunks if c], chunksize=1)
            return sorted(
                (hit for part in parts for hit in part),
                key=lambda h: (*h[:4], h[4].weapon, h[4].wait, h[4].jump),
            )

        def eye_shots(node: tuple, waits: range, keep: int) -> list[tuple]:
            blob, actions, hp, lost, shots = node
            grid = product(waits, (12, 16, 20, 24), range(2, 36, 2))
            volleys = [Volley(0, w, j, r) for w, j, r in grid]
            opened: list[tuple] = []
            for hurt, _closing, frame, _shot, volley in run(blob, 0, volleys):
                if any(abs(len(n[1]) - len(actions) - frame) < 6 for n in opened):
                    continue
                after, played = advance(blob, volley, frame)
                landing = len(actions) + frame
                opened.append((after, actions + played, hp, lost + hurt, shots + ((landing, volley),)))
                if len(opened) >= keep:
                    break
            return opened

        nodes = eye_shots(root, range(0, 70, 3), 2)
        for _depth in range(12):
            children: list[tuple] = []
            bound = best[1] if best else 1 << 20  # no volley after a known kill
            for node in nodes:
                blob, actions, hp, lost, _shots = node
                env.em.set_state(blob)
                ammo = {1: read_wram_u16(env, 0x09C6), 2: read_wram_u16(env, 0x09CA)}
                opens = mouth_opens_in(blob)
                first = range(max(0, opens - 48), opens + 31, 3) if opens else range(0, 31, 2)
                found: list[tuple] = []
                for waits in (first, range(0, 150, 3)):
                    waits = [w for w in waits if len(actions) + w < bound]
                    for weapon in (2, 1):
                        # Missiles only finish him, or fill in for missing Supers.
                        if not ammo[weapon] or (weapon == 1 and hp > 100 and 300 * ammo[2] >= hp):
                            continue
                        grid = product(waits, (0, 8, 12, 16, 22), range(1, 29, 3))
                        volleys = [Volley(weapon, w, j, k) for w, j, k in grid]
                        at = len(actions)
                        found += [
                            (lost + hurt, closing, at + frame, at + shot, volley, frame, shot)
                            for hurt, closing, frame, shot, volley
                            in run(blob, hp - _SHOT_DAMAGE[weapon], volleys)
                        ]
                    # The first hit must also hold the mouth open.
                    if any(f[0] == lost and (hp < KRAID_BODY_HP or not f[1]) for f in found):
                        break
                found.sort(key=lambda f: f[:4])
                picked: set[tuple] = set()
                for total, closing, landing, fired, volley, frame, shot in found:
                    key = (closing, volley.weapon, landing // 4)
                    if key not in picked and len(picked) < 2 * width:
                        picked.add(key)
                        left = hp - _SHOT_DAMAGE[volley.weapon]
                        if left <= 0 and total == lost:
                            bound = min(bound, landing)
                        children.append((total, left, closing, landing, fired, node, volley, frame, shot))
            if not children:
                break
            children.sort(key=lambda c: c[:5])
            for total, left, _closing, landing, _fired, node, volley, frame, _shot in children:
                if left <= 0 and (best is None or (total, landing) < best[:2]):
                    _, played = advance(node[0], volley, frame)
                    best = (total, landing, node[1] + played, node[4] + ((landing, volley),))
            nodes, seen = [], set()
            for total, left, closing, landing, fired, node, volley, _frame, shot in children:
                key = (left, closing, landing // 3, fired // 3)
                if left <= 0 or key in seen or (best is not None and fired + 12 >= best[1]):
                    continue
                seen.add(key)
                after, played = advance(node[0], volley, shot + 1)
                nodes.append((after, node[1] + played, left, total, node[4] + ((landing, volley),)))
                if len(nodes) >= width:
                    break
            if not nodes:
                break
    finally:
        if owned:
            pool.close()
            pool.join()
    _restore_kraid_state(env, start)
    if best is None:
        raise RuntimeError(f"kraid: no volley sequence kills him ({rollouts} rollouts)")
    return KraidKill(tuple(best[2]), cue, best[1], best[3], rollouts)


def _leave_over_rear_lip(session: ControllerSession, label: str) -> SuperMetroidState:
    """Rear ledge base, jump the lip, shoot the door with the beam, settle in Varia."""
    for _ in range(250):
        st = hold(session, 1, "RIGHT", "B", reason=f"{label}_rear_run")
        if st.samus_x >= 427 and st.velocity_y == 0 and st.vertical_direction == 0:
            break
    jump_from = 0
    for f in range(350):
        st = session.state
        if st.room_id == ROOM_VARIA and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_VARIA or st.door_transition:
            hold(session, 1, reason=f"{label}_rear_settle")
        elif f - jump_from == 8 and st.vertical_direction == 0:
            # A was already down on arrival, so no jump started: press it again.
            hold(session, 1, "RIGHT", "B", reason=f"{label}_rear_repress")
            jump_from = f + 1
        elif f - jump_from < 40:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_rear_jump")
        else:
            hold(session, 1, "RIGHT", "X" if f % 6 == 0 else "B", reason=f"{label}_rear_door")
    raise RuntimeError(f"{label}: Varia room did not settle: {session.state}")


def play_kraid_adaptive_kill(
    session: ControllerSession,
    *,
    rom_path: str | None = None,
) -> SuperMetroidState:
    """Kill Kraid from any left-door entry, take his drops, and reach Varia.

    Phase-one quick kill found by :func:`search_kraid_kill`; then
    :func:`~super_metroid.routes.skills.beam.sweep_drops` fills the tanks while
    the death animation holds the door shut. Needs Charge and 1000 damage of
    Missiles (100) and Supers (300).
    """
    label = "kraid_adaptive"
    state = session.state
    if state.room_id != ROOM_KRAID:
        raise RuntimeError(f"{label}: expected room 0x{ROOM_KRAID:04X}, got 0x{state.room_id:04X}")
    if 100 * state.missiles + 300 * state.super_missiles < KRAID_BODY_HP:
        raise RuntimeError(
            f"{label}: not enough ammo for a kill, M={state.missiles} S={state.super_missiles}"
        )
    if state.selected_item != WEAPON_BEAM:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Charge on the way to the blue-block ledge.
    for _ in range(60):
        if session.state.samus_x >= 62:
            break
        hold(session, 1, "RIGHT", "X", reason=f"{label}_ledge")
    entered = session.frame
    resolved_rom = rom_path or (str(getattr(session.env, "rom_path", "") or "") or None)
    kill = search_kraid_kill(session.env, rom_path=resolved_rom)
    for action in kill.actions:
        session.step(action, f"{label}_kill")
    if body_hp(session.state) != 0:
        raise RuntimeError(f"{label}: replay left Kraid at HP={body_hp(session.state)}")
    swept = sweep_drops(session, label=label, exit_x=427)
    for waited in range(KraidStrategy().boss_bit_grace_frames):
        if kraid_defeated(session.env):
            break
        hold(session, 1, reason=f"{label}_boss_bit")
    else:
        raise RuntimeError(f"{label}: Kraid boss bit did not set")
    st = session.state
    print(
        f"[{label}] from frame {entered}: phase-one cue +{kill.cue_frame}f, kill +{kill.kill_frame}f; "
        f"shots (landing, weapon, chosen wait) {[(f, v.weapon, v.wait) for f, v in kill.shots]}; "
        f"{kill.rollouts} rollouts; drop sweep {swept}f, then {waited}f idle for the boss bit; "
        f"E={st.health} M={st.missiles} S={st.super_missiles}",
        flush=True,
    )
    if session.state.selected_item != WEAPON_BEAM:
        hold(session, 1, "Y", reason=f"{label}_rear_beam")
    return _leave_over_rear_lip(session, label)


KRAID_RAISE_HANDLER = 0xC924


def _kraid_lag_reduced_rise(
    session: ControllerSession, label: str, *, pit_eye: bool = False
) -> bool:
    """Minimize SNES rise lag during Kraid_Raise_Handler (0xC924).

    Holding X (Charge) or standing on the ledge during Kraid's rising-rock
    earthquakes causes 170-233 lag frames. Sitting morphed on the ledge until
    0xC924 starts (zero damage, zero lag), then rolling morphed into the spike
    pit cuts rise lag to 1-28f (~200-230f saved) for only 16-20 HP (fully
    recovered from Kraid's drops). When ``pit_eye=True`` and health allows,
    stays morphed in the pit until ``ey <= 461`` (1 lag frame total) and
    unmorphs in the pit for an immediate ~f785 eye hit; returns ``True`` in
    that case. When entry health is too low, stays morphed on the left ledge
    (zero spike damage) and returns ``False``.
    """
    env = session.env
    has_grav = bool(session.state.collected_items & 0x0020)
    # Keep HP >= 30 through Kraid's death so Super Metroid does not activate
    # its critical-health (< 30 HP) drop-table override (which turns all 16
    # Kraid drops into Energy and yields 0 Power Bombs / 0 Supers).
    e0 = session.state.health
    use_spike_morph = e0 >= (50 if has_grav else 56)
    pit_ey_in = 700
    if pit_eye and use_spike_morph:
        for step_i in range(900):
            st = session.state
            fn = read_wram_u16(env, KRAID_FUNCTION)
            ey = read_wram_u16(env, 0x0F7E)
            if (fn == KRAID_RAISE_HANDLER and ey <= 461) or fn == KRAID_PHASE_ONE_THINKING:
                break
            if fn != KRAID_RAISE_HANDLER or ey > pit_ey_in:
                if st.samus_x < 74:
                    hold(session, 1, "RIGHT", reason=f"{label}_ledge_prep")
                elif not is_morph(st.pose):
                    hold(session, 1, *(("DOWN",) if step_i % 4 < 2 else ()), reason=f"{label}_morph_prep")
                else:
                    hold(session, 1, reason=f"{label}_wait_rise")
            else:
                if not is_morph(st.pose):
                    hold(session, 1, *(("DOWN",) if step_i % 4 < 2 else ()), reason=f"{label}_spike_morph")
                elif st.samus_x < 115:
                    hold(session, 1, "RIGHT", reason=f"{label}_spike_lag")
                else:
                    hold(session, 1, reason=f"{label}_rise_morph")
        else:
            raise RuntimeError(f"{label}: Kraid pit rise cue never settled: {session.state}")
        for i in range(18):
            st = session.state
            if not is_morph(st.pose) and st.pose not in (39, 40, 121, 122):
                break
            hold(session, 1, *(("UP",) if i % 2 == 0 else ()), reason=f"{label}_pit_unmorph")
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_pit_face_r")
        return True

    ey_back = 490 if use_spike_morph else 480
    ey_ret = 478 if use_spike_morph else 466
    jump_cnt = 0
    for step_i in range(1050):
        st = session.state
        fn = read_wram_u16(env, KRAID_FUNCTION)
        ey = read_wram_u16(env, 0x0F7E)
        standing = (not is_morph(st.pose)) and st.pose not in (39, 40, 121, 122) and st.samus_y <= 396
        on_ledge = 68 <= st.samus_x <= 84 and standing and st.vertical_direction == 0 and st.facing_right
        if fn == KRAID_PHASE_ONE_THINKING and on_ledge:
            return False
        if fn == KRAID_RAISE_HANDLER and ey <= ey_ret and on_ledge:
            return False
        if fn != KRAID_RAISE_HANDLER:
            if st.samus_x < 74:
                hold(session, 1, "RIGHT", reason=f"{label}_ledge_prep")
            elif not is_morph(st.pose):
                hold(session, 1, *(("DOWN",) if step_i % 4 < 2 else ()), reason=f"{label}_morph_prep")
            else:
                hold(session, 1, reason=f"{label}_wait_rise")
        elif ey > ey_back:
            if not is_morph(st.pose):
                hold(session, 1, *(("DOWN",) if step_i % 4 < 2 else ()), reason=f"{label}_spike_morph")
            elif use_spike_morph and st.samus_x < 115:
                hold(session, 1, "RIGHT", reason=f"{label}_spike_lag")
            else:
                hold(session, 1, reason=f"{label}_rise_morph")
        else:
            if is_morph(st.pose) or st.pose in (39, 40, 121, 122):
                hold(session, 1, *(("UP",) if step_i % 4 < 2 else ()), reason=f"{label}_unmorph")
            elif st.samus_x > 82 or st.samus_y > 396:
                if st.samus_y > 395 and st.vertical_direction == 0:
                    jump_cnt = 14
                if jump_cnt > 0:
                    jump_cnt -= 1
                    hold(session, 1, "LEFT", "A", reason=f"{label}_back_jump")
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_back_left")
            elif st.samus_x < 72:
                hold(session, 1, "RIGHT", reason=f"{label}_ledge_east")
            elif not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
            else:
                hold(session, 1, reason=f"{label}_ledge_ready")
    raise RuntimeError(f"{label}: Kraid rise cue never settled: {session.state}")


def _search_kraid_eye_hit(env: Any, *, max_w: int = 38) -> tuple[int, int, int, int] | None:
    """Trunk-reused lookahead for the earliest 0-ammo uncharged beam eye hit."""
    get_fork = env.em.get_fast_state if hasattr(env.em, "get_fast_state") else env.em.get_state
    step_mask = getattr(env.em, "step_mask", None)
    snap0 = get_fork()
    best: tuple[int, int, int, int] | None = None
    for w in range(0, max_w, 2):
        if best is not None and w >= best[0] - 10:
            break
        for j in (7, 10, 13):
            _restore_kraid_state(env, snap0)
            for _ in range(w):
                if step_mask is not None:
                    step_mask(0)
                else:
                    env.em.set_button_mask(buttons(), 0)
                    env.em.step()
            trunk_t = w
            for fire in range(4, j + 7, 2):
                shot_t = w + fire
                if best is not None and shot_t >= best[0] - 6:
                    break
                while trunk_t < shot_t:
                    if step_mask is not None:
                        step_mask(_BIT_A if w <= trunk_t < w + j else 0)
                    else:
                        act = buttons("A") if w <= trunk_t < w + j else buttons()
                        env.em.set_button_mask(act, 0)
                        env.em.step()
                    trunk_t += 1
                fork = get_fork()
                limit = min(shot_t + 32, best[0] if best else 999)
                for t in range(shot_t, limit):
                    if step_mask is not None:
                        m = (_BIT_A if w <= t < w + j else 0) | (_BIT_X if t == shot_t else 0)
                        step_mask(m)
                    else:
                        keys = []
                        if w <= t < w + j:
                            keys.append("A")
                        if t == shot_t:
                            keys.append("X")
                        env.em.set_button_mask(buttons(*keys), 0)
                        env.em.step()
                    ram = _restored_ram(env)
                    if _ram_u16(ram, KRAID_FUNCTION) == KRAID_EYE_HIT:
                        if best is None or t + 1 < best[0]:
                            best = (t + 1, w, j, fire)
                        break
                _restore_kraid_state(env, fork)
    _restore_kraid_state(env, snap0)
    if not hasattr(env, "wram"):
        env.data.update_ram()
    return best


def _search_kraid_volley_step(
    env: Any,
    blob: bytes,
    want_w: int,
    target_hp: int,
    req_hold: bool,
    max_w: int,
    *,
    wide: bool = False,
    w_step: int = 2,
) -> list[tuple[int, int, int, int, int]]:
    """Trunk-reused lookahead for one shot in Kraid's Phase-1 quick-kill volley."""
    get_fork = env.em.get_fast_state if hasattr(env.em, "get_fast_state") else env.em.get_state
    step_mask = getattr(env.em, "step_mask", None)
    hits: list[tuple[int, int, int, int, int]] = []
    if wide:
        jumps = (0, 3, 5, 7, 9, 11, 13)
    else:
        jumps = (5, 7, 9, 11) if req_hold else (0, 4, 7, 10)
    ammo_addr = 0x09C6 if want_w == 1 else 0x09CA
    for w in range(0, max_w, w_step):
        if hits and w > hits[0][2] + (6 if wide else 4):
            break
        for j in jumps:
            fires = [fi for fi in (0, 2, 4, 6, 8, 10) if j == 0 or fi <= j + 2] if j > 0 else [0]
            _restore_kraid_state(env, blob)
            ram = _restored_ram(env)
            ammo0 = _ram_u16(ram, ammo_addr)
            trunk_t = 0
            for fire in fires:
                shot_t = w + fire
                while trunk_t < shot_t:
                    sel = int(ram[0x09D2])
                    if step_mask is not None:
                        m = _BIT_A if w <= trunk_t < w + j else 0
                        if sel != want_w and trunk_t % 2 == 0:
                            m |= _BIT_Y if sel > want_w else _BIT_SELECT
                        step_mask(m)
                    else:
                        keys = []
                        if sel != want_w and trunk_t % 2 == 0:
                            keys.append("Y" if sel > want_w else "SELECT")
                        if w <= trunk_t < w + j:
                            keys.append("A")
                        env.em.set_button_mask(buttons(*keys), 0)
                        env.em.step()
                    ram = _restored_ram(env)
                    trunk_t += 1
                fork = get_fork()
                for t in range(shot_t, shot_t + 36):
                    if step_mask is not None:
                        m = (_BIT_A if w <= t < w + j else 0) | (_BIT_X if t == shot_t else 0)
                        step_mask(m)
                    else:
                        keys = []
                        if w <= t < w + j:
                            keys.append("A")
                        if t == shot_t:
                            keys.append("X")
                        env.em.set_button_mask(buttons(*keys), 0)
                        env.em.step()
                    ram = _restored_ram(env)
                    if t == shot_t + 4 and _ram_u16(ram, ammo_addr) >= ammo0:
                        break
                    if _ram_u16(ram, 0x0F8C) <= target_hp:
                        vb = _ram_u16(ram, KRAID_ANIMATION)
                        vc = _ram_u16(ram, KRAID_ANIMATION_TIMER)
                        if (not req_hold) or (vb == KRAID_HALF_OPEN_MOUTH and vc >= 55):
                            hits.append((t + 1, shot_t + 1, w, j, fire))
                        break
                _restore_kraid_state(env, fork)
                ram = _restored_ram(env)
    hits.sort(key=lambda h: (h[0], h[1]) if target_hp == 0 else (h[1], h[0]))
    out: list[tuple[int, int, int, int, int]] = []
    seen: set[tuple[int, int]] = set()
    limit = 3 if wide else 2
    for h in hits:
        k = (h[1] // 2, h[3])
        if k not in seen:
            seen.add(k)
            out.append(h)
            if len(out) >= limit:
                break
    return out


def _play_volley_segment(
    env: Any, blob: bytes, want_w: int, w: int, j: int, fire: int, steps: int
) -> tuple[bytes, list[Any]]:
    _restore_kraid_state(env, blob)
    ram = _restored_ram(env)
    acts: list[Any] = []
    shot_t = w + fire
    for t in range(steps):
        sel = int(ram[0x09D2])
        keys = []
        if sel != want_w and t < shot_t and t % 2 == 0:
            keys.append("Y" if sel > want_w else "SELECT")
        if w <= t < w + j:
            keys.append("A")
        if t == shot_t:
            keys.append("X")
        act = buttons(*keys)
        acts.append(act)
        env.em.set_button_mask(act, 0)
        env.em.step()
        ram = _restored_ram(env)
    get_st = env.em.get_fast_state if hasattr(env.em, "get_fast_state") else env.em.get_state
    return get_st(), acts


def _search_kraid_quick_volley(
    env: Any, plan_weapons: tuple[int, ...], targets: tuple[int, ...], *, wide: int = 0
) -> list[Any] | None:
    """Volley search; ``wide`` 0/1/2 widens the per-shot wait window and the frontier."""
    snap_m = env.em.get_state()
    frontier: list[tuple[int, bytes, list[Any]]] = [(0, snap_m, [])]
    best_kill: tuple[int, list[Any]] | None = None
    n_shots = len(plan_weapons)
    for si in range(n_shots):
        nxt: list[tuple[int, bytes, list[Any]]] = []
        want_w = plan_weapons[si]
        tgt = targets[si]
        req_h = si == 0
        max_w = (48, 36)[si > 0] if wide > 1 else ((34 if wide else 24) if si == 0 else (24 if wide else 18))
        for tot_f, blob, acts in frontier:
            cands = _search_kraid_volley_step(
                env, blob, want_w, tgt, req_h, max_w, wide=bool(wide), w_step=2
            )
            for land_f, fire_f, w, j, fire in cands:
                steps = land_f if si == n_shots - 1 else fire_f
                if best_kill is not None and tot_f + steps >= best_kill[0]:
                    continue
                nb, na = _play_volley_segment(env, blob, want_w, w, j, fire, steps)
                if si == n_shots - 1:
                    if best_kill is None or tot_f + steps < best_kill[0]:
                        best_kill = (tot_f + steps, acts + na)
                else:
                    nxt.append((tot_f + steps, nb, acts + na))
        nxt.sort(key=lambda x: x[0])
        frontier = nxt[: (5 if wide > 1 else 3 if wide else 2)]
    env.em.set_state(snap_m)
    env.data.update_ram()
    return best_kill[1] if best_kill is not None else None


def play_prkd_kraid_quick_kill(
    session: ControllerSession, *, label: str = "prkd_kraid_qk", pit_eye: bool = True
) -> SuperMetroidState:
    """Fast, offset-proof Phase-1 Kraid quick-kill (3 Supers + 1 Missile or 4 Supers) + Varia exit.

    Uses lag-reduced morph rise (~200f saved), ROM-locked uncharged beam eye hit,
    adaptive closed-loop Phase-1 mouth volley (saving 1 Super when Missiles >= 1),
    zero-lag sink pre-positioning, and a single eastbound beam leg that scoops
    drops and shoots the rear door open mid-air.
    """
    from super_metroid.dev.common import make_search_env
    from super_metroid.routes.skills.beam import play_beam, with_pumps

    env = session.env
    ensure_beam_ready(session, label=label)
    in_pit = _kraid_lag_reduced_rise(session, label, pit_eye=pit_eye)

    search_env = None
    try:
        if not hasattr(env.em, "step_mask"):
            search_env = make_search_env()
            search_env.reset()
        look_env = search_env if search_env is not None else env
        if search_env is not None:
            search_env.em.set_state(env.em.get_state())
            if not hasattr(search_env, "wram"):
                search_env.data.update_ram()

        best_eye = _search_kraid_eye_hit(look_env, max_w=46 if in_pit else 64)
        if best_eye is None:
            raise RuntimeError(f"{label}: no eye hit from xy=({session.state.samus_x},{session.state.samus_y})")
        t_eye, ew, ej, efire = best_eye
        for t in range(t_eye):
            keys = (["A"] if ew <= t < ew + ej else []) + (["X"] if t == ew + efire else [])
            hold(session, 1, *keys, reason=f"{label}_eye")

        # Hop cleanly onto the left ledge during the eye->mouth wait while selecting Supers,
        # and exit ~14f before KRAID_MOUTH_ATTACK (0xB73D + 18f) so Shot 1 is already in flight.
        jcnt = 0
        b73d_t = -1
        mouth_t = 0
        for t in range(140):
            st = session.state
            kfn = read_wram_u16(env, KRAID_FUNCTION)
            if kfn == 0xB73D and b73d_t < 0:
                b73d_t = t
            standing = (not is_morph(st.pose)) and st.pose not in (39, 40, 121, 122)
            on_ledge = (
                68 <= st.samus_x <= 84
                and st.samus_y <= 396
                and st.velocity_y == 0
                and st.vertical_direction == 0
                and standing
                and st.facing_right
            )
            if kfn == KRAID_MOUTH_ATTACK:
                mouth_t += 1
                if on_ledge or mouth_t >= 12:
                    break
            if b73d_t >= 0 and t - b73d_t >= 18 and on_ledge and st.selected_item == WEAPON_SUPERS:
                break
            keys = []
            if st.selected_item != WEAPON_SUPERS and t % 4 < 2:
                keys.append("SELECT")
            if not standing:
                if t % 2 == 0:
                    keys.append("UP")
            elif st.samus_y > 396 or st.samus_x > 84:
                if st.vertical_direction == 2 and st.velocity_y > 0:
                    jcnt = 0
                elif st.samus_y > 396 and st.velocity_y == 0 and jcnt == 0 and st.pose not in (137, 138):
                    jcnt = 14
                if jcnt > 0:
                    jcnt -= 1
                    keys.extend(["LEFT", "A"])
                else:
                    keys.append("LEFT")
            elif st.samus_x < 70 or not st.facing_right:
                keys.append("RIGHT")
            hold(session, 1, *keys, reason=f"{label}_mouth_wait")
        else:
            raise RuntimeError(f"{label}: Kraid mouth did not open")

        use_missile_last = session.state.missiles >= 1
        plan_weapons = (2, 2, 2, 1 if use_missile_last else 2)
        targets = (700, 400, 100, 0)
        if search_env is not None:
            search_env.em.set_state(env.em.get_state())
            if not hasattr(search_env, "wram"):
                search_env.data.update_ram()
        volley_acts = _search_kraid_quick_volley(look_env, plan_weapons, targets, wide=0)
        if volley_acts is None:
            volley_acts = _search_kraid_quick_volley(look_env, plan_weapons, targets, wide=1)
        if volley_acts is None and use_missile_last and session.state.super_missiles >= 4:
            volley_acts = _search_kraid_quick_volley(look_env, (2, 2, 2, 2), targets, wide=1)
        # Entry RNG can leave no volley inside those windows (v10b R142): widen once more.
        if volley_acts is None:
            volley_acts = _search_kraid_quick_volley(look_env, plan_weapons, targets, wide=2)
        if volley_acts is None and use_missile_last and session.state.super_missiles >= 4:
            volley_acts = _search_kraid_quick_volley(look_env, (2, 2, 2, 2), targets, wide=2)
        if volley_acts is None:
            raise RuntimeError(f"{label}: quick-kill volley search failed")

        # Closed-loop drop-RNG guard: if the fastest volley rolls a Super-starved
        # (or low-HP Energy-starved) 16-drop table, search neutral delays before
        # shot 4 (0..25f) and, if still short of S>=4 + E>=96 + PB>=4, re-search
        # shot 4's jump/fire timing across kill frames so Kraid exits with S>=4
        # (clearing both R146 S>=7 and R158 Botwoon S>=6 gates!) and E>=96.
        snap_v = look_env.em.get_state()
        ram_v = _restored_ram(look_env)
        e_pre = _ram_u16(ram_v, 0x09C2)
        shot4_idx = 0
        for i, act in enumerate(volley_acts):
            look_env.em.set_button_mask(act, 0)
            look_env.em.step()
            ram_v = _restored_ram(look_env)
            if _ram_u16(ram_v, 0x0F8C) <= 100 and shot4_idx == 0:
                shot4_idx = i + 1
        if shot4_idx > 0:
            _restore_kraid_state(look_env, snap_v)
            for act in volley_acts[:shot4_idx]:
                look_env.em.set_button_mask(act, 0)
                look_env.em.step()
            snap_s3 = look_env.em.get_state()
            rem_acts = volley_acts[shot4_idx:]
            want_e96 = e_pre < 96
            want_e150 = e_pre < 150
            want_e165 = e_pre < 165
            best_tail: list[Any] = rem_acts
            best_key = (-1, -1, -1, -1, -1, -1, -1, -1, -1, 0)
            best_info = (0, 0, 0, 0, 0)

            def _eval_kraid_drops(extra_f: int) -> tuple[tuple[int, ...], tuple[int, int, int, int, int]]:
                ram_d = _restored_ram(look_env)
                e_aft = _ram_u16(ram_d, 0x09C2)
                m_aft = _ram_u16(ram_d, 0x09C6)
                s_aft = _ram_u16(ram_d, 0x09CA)
                pb_aft = _ram_u16(ram_d, 0x09CE)
                d_sim: list[tuple[int, int, int]] = []
                for _ in range(260):
                    d_sim = live_drops(ram_d)
                    if d_sim:
                        break
                    look_env.em.set_button_mask(buttons(), 0)
                    look_env.em.step()
                    ram_d = _restored_ram(look_env)
                n_be = 0
                n_se = 0
                for _sl in range(18):
                    if _ram_u16(ram_d, 0x1997 + 2 * _sl) != 0xF337:
                        continue
                    _il = _ram_u16(ram_d, 0x1B47 + 2 * _sl)
                    if 0xEDA0 <= _il < 0xEDB9:
                        n_be += 1
                    elif 0xED8D <= _il < 0xEDA0:
                        n_se += 1
                e_reach = e_aft + 20 * n_be + 5 * n_se
                nm = sum(1 for r, _, _ in d_sim if r == 1)
                ns = sum(1 for r, _, _ in d_sim if r == 2)
                npb = sum(1 for r, _, _ in d_sim if r == 3)
                m_cap = min(7, m_aft + 2 * nm)
                s_cap = min(5, s_aft + ns)
                pb_cap = min(4, pb_aft + npb)
                has_e = 1 if (not want_e96 or e_reach >= 96) else 0
                has_e150 = 1 if (not want_e150 or e_reach >= 150) else 0
                has_e165 = 1 if (not want_e165 or e_reach >= 165) else 0
                has_s3 = 1 if s_cap >= 3 else 0
                has_s4 = 1 if s_cap >= 4 else 0
                has_m3 = 1 if m_cap >= 3 else 0
                has_pb4 = 1 if pb_cap >= 4 else 0
                # Prefer earliest kill frame meeting downstream gates: E>=96, E>=150, and E>=165
                # (so R145-R148 hits + R154 spark still leave E>=93 for unbiased Botwoon Super drops),
                # S>=4 (R146->R158), M>=3 (R146), PB>=4.
                key = (has_e, has_s3, has_s4, has_m3, has_pb4, has_e150, has_e165, -extra_f, min(5, n_be), min(5, s_cap), min(185, e_reach))
                return key, (extra_f, e_reach, s_cap, pb_cap, n_be)

            for dly in range(0, 26):
                _restore_kraid_state(look_env, snap_s3)
                for _ in range(dly):
                    look_env.em.set_button_mask(buttons(), 0)
                    look_env.em.step()
                for act in rem_acts:
                    look_env.em.set_button_mask(act, 0)
                    look_env.em.step()
                if _ram_u16(_restored_ram(look_env), 0x0F8C) != 0:
                    continue
                key, info = _eval_kraid_drops(dly)
                if key > best_key:
                    best_key = key
                    best_tail = [buttons()] * dly + rem_acts
                    best_info = info
                if key[0] and key[2] and key[3] and key[4] and key[5] and key[6]:
                    break
            # Fallback: if neutral-delay reuse missed E>=165 + S>=4 + M>=3 + PB>=4, search shot-4 jumps.
            if not (best_key[0] and best_key[2] and best_key[3] and best_key[4] and best_key[5] and best_key[6]):
                want_w4 = plan_weapons[-1]
                seen_kf: set[int] = set()
                for w in range(0, 26):
                    for j in (0, 4, 7, 10):
                        for fire in ((0,) if j == 0 else (0, 2, 4, 6, 8)):
                            _restore_kraid_state(look_env, snap_s3)
                            ram_v = _restored_ram(look_env)
                            shot_t = w + fire
                            tail: list[Any] = []
                            killed = False
                            for t in range(shot_t + 36):
                                sel = int(ram_v[0x09D2])
                                ks = []
                                if sel != want_w4 and t < shot_t and t % 2 == 0:
                                    ks.append("Y" if sel > want_w4 else "SELECT")
                                if w <= t < w + j:
                                    ks.append("A")
                                if t == shot_t:
                                    ks.append("X")
                                act = buttons(*ks)
                                tail.append(act)
                                look_env.em.set_button_mask(act, 0)
                                look_env.em.step()
                                ram_v = _restored_ram(look_env)
                                if _ram_u16(ram_v, 0x0F8C) == 0:
                                    killed = True
                                    break
                            if not killed or len(tail) in seen_kf:
                                continue
                            seen_kf.add(len(tail))
                            extra_f = len(tail) - len(rem_acts)
                            key, info = _eval_kraid_drops(extra_f)
                            if key > best_key:
                                best_key = key
                                best_tail = tail
                                best_info = info
                            if key[0] and key[2] and key[3] and key[4] and key[5] and key[6]:
                                break
                        if best_key[0] and best_key[2] and best_key[3] and best_key[4] and best_key[5] and best_key[6]:
                            break
                    if best_key[0] and best_key[2] and best_key[3] and best_key[4] and best_key[5] and best_key[6]:
                        break
            volley_acts = volley_acts[:shot4_idx] + best_tail
            if not label.endswith("_look"):
                ef, er, sc, pbc, nbe = best_info
                print(f"[{label}] drop-RNG extra={ef:+d}f -> reach E={er}(bE={nbe}) S={sc} PB={pbc}", flush=True)
        _restore_kraid_state(look_env, snap_v)
        if not hasattr(look_env, "wram"):
            look_env.data.update_ram()
    finally:
        if search_env is not None:
            search_env.close()

    for act in volley_acts:
        session.step(act, f"{label}_volley")
    if body_hp(session.state) != 0:
        raise RuntimeError(f"{label}: Kraid survived with HP={body_hp(session.state)}")

    # Zero-lag sink wait, stage at floor x~92, then rolling-start RIGHT+B at ey=596 so Samus
    # hits the drop cloud (x=150..360) already at run speed the exact frame drops spawn.
    ensure_beam_ready(session, label=f"{label}_post_beam")
    for _ in range(180):
        if read_wram_u16(env, 0x0F7E) >= 500 or live_drops(env.get_ram()):
            break
        hold(session, 1, reason=f"{label}_sink_wait")
    for _ in range(40):
        if (session.state.samus_y >= 425 and session.state.vertical_direction == 0) or live_drops(env.get_ram()):
            break
        hold(session, 1, "RIGHT", reason=f"{label}_drop_floor")
    for _ in range(40):
        if session.state.samus_x <= 92 or live_drops(env.get_ram()):
            break
        hold(session, 1, "LEFT", reason=f"{label}_stage_92")
    if not live_drops(env.get_ram()):
        hold(session, 2, "RIGHT", reason=f"{label}_face_r")
    drops: list[tuple[int, int, int]] = []
    for _ in range(150):
        drops = live_drops(env.get_ram())
        if drops:
            break
        if read_wram_u16(env, 0x0F7E) >= 597:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_runway")
        else:
            hold(session, 1, reason=f"{label}_pre_wait")

    # Leg 1: fast eastbound sweep of live Super/PB (+ Energy if low & reachable) drops; Leg 2: pure speed door exit.
    st = session.state
    ram_sw = env.get_ram()
    n_big_e = 0
    n_sm_e = 0
    for _slot in range(18):
        if _ram_u16(ram_sw, 0x1997 + 2 * _slot) != 0xF337:
            continue
        _il = _ram_u16(ram_sw, 0x1B47 + 2 * _slot)
        if 0xEDA0 <= _il < 0xEDB9:
            n_big_e += 1
        elif 0xED8D <= _il < 0xEDA0:
            n_sm_e += 1
    n_e = n_big_e + n_sm_e
    n_m = sum(1 for r, _, _ in drops if r == 1)
    n_s = sum(1 for r, _, _ in drops if r == 2)
    n_pb = sum(1 for r, _, _ in drops if r == 3)
    e_possible = st.health + 20 * n_big_e + 5 * n_sm_e
    if st.health < 145 and e_possible >= 145:
        need_e = 145
    elif st.health < 96 and e_possible >= 96:
        need_e = 96
    else:
        need_e = 0
    reach_s = min(st.max_super_missiles, st.super_missiles + n_s)
    reach_pb = min(st.max_power_bombs, st.power_bombs + n_pb)
    reach_m = min(st.max_missiles, st.missiles + 2 * n_m)
    want_pb = min(4, reach_pb)
    want_s4 = min(4, reach_s)
    want_m = min(reach_m, st.missiles + 2 * min(n_m, 2))
    target_xs = [x for r, x, _ in drops if r in (2, 3) or (need_e and r == 0)]
    sweep_x0 = max(315, min(375, (max(target_xs) - 8) if target_xs else 335))
    watch_sw: tuple[tuple[int, int], ...] = (
        ((0x09C2, 20), (0x09C6, 2), (0x09CA, 1), (0x09CE, 1))
        if need_e
        else ((0x09C6, 2), (0x09CA, 1), (0x09CE, 1))
    )
    rew_sw: list[tuple[int, int, int, float]] = []
    if need_e:
        top_e = min(st.max_health, max(need_e + 19, st.health + 20 * min(n_e, 4)))
        for eb in range(st.health // 20 + 1, top_e // 20 + 1):
            rew_sw.append((0x09C2, 20, eb, 180.0 * (eb - st.health // 20)))
    m_req = (0x09C6, min(3, reach_m), 1) if (st.missiles < 3 and reach_m >= 3) else None
    for m in range(st.missiles // 2 + 1, want_m // 2 + 1):
        rew_sw.append((0x09C6, 2, m, (150.0 if st.missiles < 3 else 50.0) * (m - st.missiles // 2)))
    for sv in range(st.super_missiles + 1, reach_s + 1):
        rew_sw.append((0x09CA, 1, sv, 260.0 * (sv - st.super_missiles)))
    for pb in range(st.power_bombs + 1, want_pb + 1):
        rew_sw.append((0x09CE, 1, pb, 120.0 * (pb - st.power_bombs)))
    guide_pts = ((160, 366), (208, 354), (252, 395), (330, 395), (395, 395), (430, 395))
    guide_sw = [(st.samus_x, st.samus_y)] + [
        (gx, gy) for gx, gy in guide_pts
        if gx > st.samus_x + 12
    ]
    chords_sw = with_pumps(("-", "L", "R", "A", "R+B", "L+B", "R+A", "L+A", "R+B+A", "R+B+X"))
    low_s = max(st.super_missiles, min(3, reach_s))
    min_s2 = max(st.super_missiles, min(2, reach_s))
    e_req = (0x09C2, need_e, 1) if need_e else None
    raw_tiers: list[tuple[tuple[int, int, int] | None, ...]] = []
    if e_req is not None:
        if m_req is not None:
            raw_tiers.append((
                e_req,
                m_req,
                (0x09CA, want_s4, 1) if want_s4 > st.super_missiles else None,
                (0x09CE, want_pb, 1) if want_pb > st.power_bombs else None,
            ))
        raw_tiers.extend([
            (
                e_req,
                (0x09CA, want_s4, 1) if want_s4 > st.super_missiles else None,
                (0x09CE, want_pb, 1) if want_pb > st.power_bombs else None,
            ),
            (
                e_req,
                (0x09CA, low_s, 1) if low_s > st.super_missiles else None,
                (0x09CE, want_pb, 1) if want_pb > st.power_bombs else None,
            ),
            (
                e_req,
                (0x09CA, low_s, 1) if low_s > st.super_missiles else None,
                (0x09CE, min(3, reach_pb), 1) if reach_pb > st.power_bombs else None,
            ),
        ])
    raw_tiers.extend([
        (
            (0x09CA, want_s4, 1) if want_s4 > st.super_missiles else None,
            (0x09CE, want_pb, 1) if want_pb > st.power_bombs else None,
        ),
        (
            (0x09CA, low_s, 1) if low_s > st.super_missiles else None,
            (0x09CE, min(3, reach_pb), 1) if reach_pb > st.power_bombs else None,
        ),
        (
            (0x09CA, min_s2, 1) if min_s2 > st.super_missiles else None,
        ),
    ])
    sweep_tiers: list[tuple[tuple[int, int, int], ...]] = []
    for raw in raw_tiers:
        gw = tuple(g for g in raw if g is not None)
        if gw and gw not in sweep_tiers:
            sweep_tiers.append(gw)
    # Try a single direct eastbound door beam first on a rollout: when drops lie along the
    # exit corridor, scooping them in stride saves 40-100f over a separate sweep leg.
    cap = 0x10002 + 2 * (22 * 32 + 30)
    chords_dr = with_pumps((
        "-", "R", "A", "R+B", "R+A", "R+B+A",
        "R+X", "R+B+X", "R+A+X", "R+B+A+X", "R+r+X", "R+B+r+X",
    ))
    req_e = need_e if need_e else 0
    req_s = want_s4
    req_m = min(3, reach_m) if st.missiles < 3 else st.missiles
    req_pb = want_pb
    snap_dr = env.em.get_state()
    try:
        from super_metroid.routes.skills.race import RecordingRolloutSession

        dcap = RecordingRolloutSession(env)
        guide_direct = [(st.samus_x, st.samus_y)] + [
            (gx, gy) for gx, gy in ((250, 395), (350, 395), (425, 418), (445, 395), (492, 395))
            if gx > st.samus_x + 12
        ]
        direct_spec = BeamSpec(
            room=ROOM_KRAID,
            guide=tuple(guide_direct),
            chords=chords_dr,
            goal="door",
            goal_x=(472, 512),
            goal_y=(360, 420),
            chunk=2,
            width=220,
            per_cell=26,
            tube=150.0,
            speed_weight=20.0,
            energy_weight=2.0,
            watch=((cap, 0x1000),),
            reward=((cap, 0x1000, 8, 180.0), (cap, 0x1000, 0, 320.0)),
            no_damage=True,
            max_frames=130,
            extra_frames=0,
        )
        direct_end = play_door_leg(dcap, (direct_spec,), ROOM_VARIA, label=f"{label}_direct", keep=5)
        if (
            direct_end.health >= req_e
            and direct_end.super_missiles >= req_s
            and direct_end.missiles >= req_m
            and direct_end.power_bombs >= req_pb
        ):
            direct_acts = list(dcap.actions)
            env.em.set_state(snap_dr)
            env.data.update_ram()
            for act in direct_acts:
                session.step(act, f"{label}_direct")
            return session.state
    except TimeoutError:
        pass
    finally:
        if session.state.room_id != ROOM_VARIA:
            env.em.set_state(snap_dr)
            env.data.update_ram()

    for ti, gw in enumerate(sweep_tiers):
        try:
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_KRAID,
                    guide=tuple(guide_sw),
                    chords=chords_sw,
                    goal="region",
                    goal_x=(sweep_x0 if ti < 2 else 295, 460),
                    goal_y=(370, 435),
                    goal_words=gw,
                    chunk=2,
                    width=200 if ti == 0 else 240,
                    per_cell=26 if ti == 0 else 30,
                    tube=160.0,
                    speed_weight=14.0,
                    energy_weight=2.0,
                    watch=watch_sw,
                    reward=tuple(rew_sw),
                    no_damage=True,
                    max_frames=90 if ti == 0 else 115,
                    extra_frames=0,
                ),
                label=f"{label}_sweep" if ti == 0 else f"{label}_sweep_{ti}",
            )
            break
        except TimeoutError:
            continue

    st1 = session.state
    guide_dr = [(st1.samus_x, st1.samus_y)] + [
        (gx, gy) for gx, gy in ((425, 418), (445, 395), (492, 395))
        if gx > st1.samus_x + 12
    ]
    door_spec = BeamSpec(
        room=ROOM_KRAID,
        guide=tuple(guide_dr),
        chords=chords_dr,
        goal="door",
        goal_x=(472, 512),
        goal_y=(360, 420),
        chunk=2,
        width=200,
        per_cell=24,
        tube=140.0,
        speed_weight=22.0,
        energy_weight=2.0,
        watch=((cap, 0x1000),),
        reward=((cap, 0x1000, 8, 180.0), (cap, 0x1000, 0, 320.0)),
        no_damage=True,
        max_frames=150,
        extra_frames=0,
    )
    try:
        return play_door_leg(session, (door_spec,), ROOM_VARIA, label=f"{label}_door", keep=5)
    except TimeoutError:
        pass
    sweep_drops(session, label=label, exit_x=427)
    for _ in range(KraidStrategy().boss_bit_grace_frames):
        if kraid_defeated(env):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_boss_bit")
    else:
        raise RuntimeError(f"{label}: Kraid boss bit did not set")
    ensure_beam_ready(session, label=f"{label}_fallback_beam")
    return _leave_over_rear_lip(session, label)


def play_kraid_quick_kill_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Restore-free Phase-1 Kraid quick kill and Varia exit without Hi-Jump.

    Uses Charge+Spazer to open Kraid's mouth for zero ammo, then three Supers
    and one Missile (or a fourth Super if Missiles are empty) during the
    extended half-open mouth window, leaving a spare Super when entering with
    4 Supers and 1 Missile.
    """
    label = "kraid_qk_no_hj"
    st = session.state
    if st.room_id != ROOM_KRAID:
        raise RuntimeError(f"{label}: expected room 0x{ROOM_KRAID:04X}, got 0x{st.room_id:04X}")
    if st.super_missiles < 3 or (st.super_missiles < 4 and st.missiles < 1):
        raise RuntimeError(
            f"{label}: need >=3 Supers + 1 Missile (or 4 Supers), got M={st.missiles} S={st.super_missiles}"
        )

    if st.selected_item != WEAPON_BEAM:
        hold(session, 1, "Y", reason=f"{label}_beam")

    has_spazer = bool(st.collected_beams & 0x0004)
    # Step onto the blue-block entry ledge while pre-charging Charge (or Charge+Spazer).
    if has_spazer:
        for _ in range(35):
            if session.state.samus_x >= 59:
                break
            hold(session, 1, "RIGHT", "X", reason=f"{label}_ledge")
    else:
        for _ in range(45):
            cur = session.state
            if 59 <= cur.samus_x <= 70 and cur.velocity_x == 0 and cur.vertical_direction == 0:
                break
            if cur.samus_x < 59:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_ledge")
            elif cur.samus_x > 70:
                hold(session, 1, "LEFT", "X", reason=f"{label}_ledge")
            else:
                hold(session, 1, "X", reason=f"{label}_ledge")
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_face")
    for _ in range(1500):
        if read_wram_u16(session.env, KRAID_FUNCTION) == KRAID_PHASE_ONE_THINKING:
            break
        hold(session, 1, "X", reason=f"{label}_rise_charge")
    else:
        raise RuntimeError(f"{label}: Kraid never reached phase one")

    # Hit Kraid's eye with Charged beam (0 ammo) and switch to Supers while mouth opens.
    # Narrow Charge-only beam needs +2f release height vs Charge+Spazer's 3-beam spread.
    eye_rel = 14 if has_spazer else 16
    eye_jump = 16 if has_spazer else 18
    hold(session, 14, "X", reason=f"{label}_eye_delay")
    need_two_selects = session.state.missiles > 0
    for f in range(105):
        keys: list[str] = []
        if f < eye_jump:
            keys.append("A")
        if f < eye_rel:
            keys.append("X")
        if f == eye_rel + 6 or (need_two_selects and f == eye_rel + 10):
            keys.append("SELECT")
        hold(session, 1, *keys, reason=f"{label}_eye_open")

    def _hop_shot(delay: int, jump: int, shot: int, *, to_missile: bool = False) -> None:
        if delay:
            hold(session, delay, reason=f"{label}_hop_wait")
        for f in range(16):
            keys = []
            if f < jump:
                keys.append("A")
            if f == shot:
                keys.append("X")
            if to_missile and f == shot + 2:
                keys.append("Y")
            if to_missile and f == shot + 4:
                keys.append("SELECT")
            hold(session, 1, *keys, reason=f"{label}_volley")

    use_missile_finish = session.state.missiles >= 1
    _hop_shot(0, jump=8, shot=4)
    _hop_shot(6, jump=10, shot=5)
    _hop_shot(8, jump=10, shot=5, to_missile=use_missile_finish)

    # Finishing 100-damage Missile (or 4th Super) into the extended mouth window.
    hold(session, 6, reason=f"{label}_finish_wait")
    for f in range(35):
        keys = []
        if f < (4 if use_missile_finish else 10):
            keys.append("A")
        if f == (3 if use_missile_finish else 5):
            keys.append("X")
        hold(session, 1, *keys, reason=f"{label}_finish_shot")
        if body_hp(session.state) == 0:
            break
    if body_hp(session.state) != 0:
        raise RuntimeError(f"{label}: Kraid survived volley with HP={body_hp(session.state)}")

    for _ in range(KraidStrategy().boss_bit_grace_frames):
        if kraid_defeated(session.env):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_boss_bit")
    else:
        raise RuntimeError(f"{label}: Kraid boss bit did not set")

    # Switch to beam, reach the rear ledge base, and clear the lip without Hi-Jump.
    hold(session, 1, "Y", reason=f"{label}_rear_beam")
    return _leave_over_rear_lip(session, label)


def play_kraid_fight(
    session: ControllerSession,
    *,
    strategy: KraidStrategy = KraidStrategy(),
    require_boss_bit: bool = True,
) -> KraidEvidence:
    """Fight Kraid from the current doorway/arena entry until body dies.

    Expects ``session`` already in room ``0xA59F``. Does not door-warp or
    place Samus — start from a natural (or doorway-natural) entry state.
    """
    catalog = kraid_catalog()
    start = session.frame
    if session.state.room_id != ROOM_KRAID:
        raise RuntimeError(
            f"Kraid fight expected room 0x{ROOM_KRAID:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    if session.state.max_super_missiles > 0:
        ensure_weapon(session, WEAPON_SUPERS)

    # Composed doorway entries often load mid-air (pose 81). Idle until the
    # floor so the spray starts from a stable standing distribution. Settled
    # saves (y≥390, not falling) skip immediately.
    settle_standing(
        session,
        min_y=390,
        bad_poses=frozenset({81, 164}),
        max_frames=60,
        reason="fight_kraid_land",
    )

    peak_hp = 0
    min_hp = catalog.max_hp
    body_zero_frame: int | None = None
    boss_bit_frame: int | None = None
    prev_hp = body_hp(session.state)
    if 0 < prev_hp <= catalog.max_hp:
        peak_hp = prev_hp
        min_hp = prev_hp

    for index in range(strategy.max_fight_frames):
        state = session.state
        if state.room_id != ROOM_KRAID:
            break

        body_dead = body_zero_frame is not None
        names = fight_kraid_action(state, index, strategy, body_dead=body_dead)
        if names:
            hold(session, 1, *names, reason="fight_kraid")
        else:
            hold(session, 1, reason="fight_kraid_idle")

        post = session.state
        hp = body_hp(post)
        if 0 <= hp <= catalog.max_hp:
            peak_hp = max(peak_hp, hp)
            min_hp = min(min_hp, hp)

        if body_zero_frame is None and hp == 0 and prev_hp > 0:
            body_zero_frame = session.frame
            min_hp = 0
        if boss_bit_frame is None and kraid_defeated(session.env):
            boss_bit_frame = session.frame

        if require_boss_bit:
            if boss_bit_frame is not None:
                break
            if (
                body_zero_frame is not None
                and session.frame - body_zero_frame > strategy.boss_bit_grace_frames
            ):
                break
        elif body_zero_frame is not None:
            break

        prev_hp = hp

    final_hp = body_hp(session.state)
    boss_set = kraid_defeated(session.env)
    if boss_set:
        outcome = "kraid_defeated"
    elif body_zero_frame is not None:
        outcome = "kraid_body_zero_no_boss_bit"
    elif session.state.room_id != ROOM_KRAID:
        outcome = "left_room"
    else:
        outcome = "timeout"

    return KraidEvidence(
        start_frame=start,
        body_zero_frame=body_zero_frame,
        boss_bit_frame=boss_bit_frame,
        end_frame=session.frame,
        peak_body_hp=peak_hp,
        min_body_hp=min_hp,
        action_frames=session.frame - start,
        final_body_hp=final_hp,
        boss_bit_set=boss_set,
        outcome=outcome,
    )


@dataclass(frozen=True)
class VariaEvidence:
    """Rear-door exit + real Varia PLM collect after Kraid is defeated."""

    start_frame: int
    varia_room_frame: int | None
    collect_frame: int | None
    end_frame: int
    final_items: int
    final_room_id: int
    samus_x: int
    samus_y: int
    outcome: str

    def to_dict(self) -> dict[str, object]:
        return {
            "start_frame": self.start_frame,
            "varia_room_frame": self.varia_room_frame,
            "collect_frame": self.collect_frame,
            "end_frame": self.end_frame,
            "final_items": self.final_items,
            "final_items_hex": f"0x{self.final_items:04X}",
            "final_room_id": self.final_room_id,
            "final_room_id_hex": f"0x{self.final_room_id:04X}",
            "samus_x": self.samus_x,
            "samus_y": self.samus_y,
            "outcome": self.outcome,
        }


@dataclass(frozen=True)
class KraidVariaEvidence:
    """Boss-only closeout: fight + rear door + Varia PLM."""

    fight: KraidEvidence
    varia: VariaEvidence

    def to_dict(self) -> dict[str, object]:
        return {
            "fight": self.fight.to_dict(),
            "varia": self.varia.to_dict(),
            "success": (
                self.fight.outcome == "kraid_defeated"
                and self.varia.outcome == "varia_collected"
            ),
        }


def play_kraid_rear_exit(
    session: ControllerSession,
    *,
    max_frames: int = 1_200,
) -> SuperMetroidState:
    """Exit Kraid's Room through the rear (right) door into Varia Suit Room.

    Expects Kraid already defeated (boss bit 0). Works from the mid-air
    post-death pose (~x=475) and from a grounded right-wall pin: hold right,
    pulse jump + beam shots so the blue door opens and the transition fires.
    """
    if session.state.room_id == ROOM_VARIA:
        return session.state
    if session.state.room_id != ROOM_KRAID:
        raise RuntimeError(
            f"kraid rear exit expected 0x{ROOM_KRAID:04X} or 0x{ROOM_VARIA:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )
    if not kraid_defeated(session.env):
        raise RuntimeError("kraid rear exit: Brinstar boss bit 0 not set")

    # Beams open the blue door; Supers are fine too but beam is the default.
    if session.state.selected_item != WEAPON_BEAM:
        try:
            select_weapon(session, WEAPON_BEAM)
        except RuntimeError:
            pass

    for index in range(max_frames):
        state = session.state
        if state.room_id == ROOM_VARIA:
            break
        if state.room_id != ROOM_KRAID:
            break

        # Mid-air death-anim pose: keep drifting right into the door zone.
        if state.samus_y < 360 and state.pose in (81, 19, 20, 25, 26, 27, 28):
            hold(session, 1, "RIGHT", reason="kraid_rear_fall")
            continue

        if state.pose in (137, 138):
            # Knockback near the right wall — keep pushing through rather than
            # idling forever on residual nails.
            hold(session, 1, "RIGHT", "B", "A", reason="kraid_rear_knockback")
            continue

        if state.samus_x < 400:
            hold(session, 1, "RIGHT", "B", reason="kraid_rear_run")
            continue

        phase = index % 24
        if phase < 3:
            hold(session, 1, "RIGHT", reason="kraid_rear_face")
        elif phase < 6:
            hold(session, 1, "X", reason="kraid_rear_shot")
        elif phase < 14:
            hold(session, 1, "RIGHT", "A", "B", reason="kraid_rear_jump")
        else:
            hold(session, 1, "RIGHT", "B", reason="kraid_rear_push")
    else:
        raise TimeoutError(
            f"kraid rear exit: door failed @ frame {session.frame}: {session.state}"
        )

    if session.state.room_id != ROOM_VARIA:
        raise RuntimeError(
            f"kraid rear exit: expected Varia 0x{ROOM_VARIA:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )

    # Door transition lands with Kraid-room x during ROOM_TRANSITION; wait for
    # ordinary gameplay in the 1-screen Varia room.
    for frame in range(400):
        state = hold(session, 1, reason="kraid_rear_settle")
        if (
            state.room_id == ROOM_VARIA
            and state.phase is GameplayPhase.ORDINARY_GAMEPLAY
            and state.game_state == 8
            and state.door_transition == 0
            and frame > 10
        ):
            break
    for _ in range(30):
        st = session.state
        if st.samus_y >= 130 and st.pose not in (81,):
            break
        hold(session, 1, reason="kraid_rear_land")
    return session.state


def play_varia_collect(
    session: ControllerSession,
    *,
    max_frames: int = 1_200,
    fanfare_frames: int = 480,
) -> int:
    """Shoot the Varia Chozo and collect the real PLM (item bit ``0x0001``).

    Expects ordinary gameplay in Varia Suit Room ``0xA6E2``. Chozo items need
    a shot to open the hand (same pattern as Hi-Jump); then walk into the orb
    near block (7, 9) ≈ pixel (112, 144).

    Returns the frame when the Varia bit first set.
    """
    if session.state.room_id != ROOM_VARIA:
        raise RuntimeError(
            f"varia collect expected room 0x{ROOM_VARIA:04X}, "
            f"got 0x{session.state.room_id:04X}"
        )
    if session.state.collected_items & VARIA_MASK:
        return session.frame

    unmorph(session)
    if session.state.selected_item != WEAPON_BEAM:
        try:
            select_weapon(session, WEAPON_BEAM)
        except RuntimeError:
            pass

    collect_frame: int | None = None
    for index in range(max_frames):
        state = session.state
        if state.collected_items & VARIA_MASK:
            collect_frame = session.frame
            break
        if state.room_id != ROOM_VARIA:
            break

        # Pose 137/138 is knockback (and some fall recoveries). Idling never
        # leaves it — pulse direction + jump to stand, then resume the cycle.
        if state.pose in (137, 138, 9, 10):
            if index % 20 < 8:
                hold(session, 1, "UP", reason="varia_recover")
            elif index % 20 < 14:
                hold(session, 1, "A", reason="varia_recover")
            else:
                hold(session, 1, "LEFT" if state.samus_x > 90 else "RIGHT", reason="varia_recover")
            continue

        x = state.samus_x
        if x < 45:
            hold(session, 1, "RIGHT", "B", reason="varia_approach")
            continue
        if x > 150:
            hold(session, 1, "LEFT", "B", reason="varia_backoff")
            continue

        phase = index % 50
        if phase < 3:
            hold(session, 1, "RIGHT", reason="varia_face")
        elif phase < 5:
            hold(session, 1, reason="varia_face_release")
        elif phase < 8:
            # Standing beam shot opens the Chozo hand (Hi-Jump pattern).
            hold(session, 1, "X", reason="varia_statue_shot")
        elif phase < 16:
            hold(session, 1, "A", reason="varia_jump")
        elif phase < 20:
            hold(session, 1, "RIGHT", "X", reason="varia_air_shot")
        elif phase < 38:
            # Touch band: Chozo orb ~block (7,9) ≈ x=112.
            if x < 112:
                hold(session, 1, "RIGHT", "B", reason="varia_touch")
            elif x > 125:
                hold(session, 1, "LEFT", reason="varia_touch")
            else:
                hold(session, 1, "RIGHT", reason="varia_touch")
        else:
            hold(session, 1, reason="varia_wait")

        if session.state.collected_items & VARIA_MASK:
            collect_frame = session.frame
            break
    else:
        raise TimeoutError(
            f"varia collect: PLM not collected @ frame {session.frame}: {session.state}"
        )

    if collect_frame is None or not (session.state.collected_items & VARIA_MASK):
        raise RuntimeError(
            f"varia collect: left room or failed; items=0x{session.state.collected_items:04X}"
        )

    # Item fanfare locks controls substantially longer than the pickup flash.
    for _ in range(fanfare_frames):
        hold(session, 1, reason="varia_fanfare")
    return collect_frame


def play_varia_collect_state(session: ControllerSession) -> SuperMetroidState:
    """Collect Varia Suit PLM in 0xA6E2 and return the post-fanfare state."""
    play_varia_collect(session)
    return session.state


def play_kraid_to_varia(
    session: ControllerSession,
    *,
    max_exit_frames: int = 1_200,
    max_collect_frames: int = 1_200,
) -> VariaEvidence:
    """From defeated Kraid, rear-door exit and collect Varia (no fight)."""
    start = session.frame
    if session.state.collected_items & VARIA_MASK:
        return VariaEvidence(
            start_frame=start,
            varia_room_frame=start if session.state.room_id == ROOM_VARIA else None,
            collect_frame=start,
            end_frame=session.frame,
            final_items=session.state.collected_items,
            final_room_id=session.state.room_id,
            samus_x=session.state.samus_x,
            samus_y=session.state.samus_y,
            outcome="varia_collected",
        )

    varia_room_frame: int | None = None
    if session.state.room_id != ROOM_VARIA:
        play_kraid_rear_exit(session, max_frames=max_exit_frames)
    if session.state.room_id == ROOM_VARIA and varia_room_frame is None:
        varia_room_frame = session.frame

    collect_frame: int | None = None
    if session.state.room_id == ROOM_VARIA and not (
        session.state.collected_items & VARIA_MASK
    ):
        collect_frame = play_varia_collect(
            session, max_frames=max_collect_frames
        )

    if session.state.collected_items & VARIA_MASK:
        outcome = "varia_collected"
    elif session.state.room_id == ROOM_VARIA:
        outcome = "varia_room_no_item"
    else:
        outcome = "no_varia_room"

    return VariaEvidence(
        start_frame=start,
        varia_room_frame=varia_room_frame,
        collect_frame=collect_frame,
        end_frame=session.frame,
        final_items=session.state.collected_items,
        final_room_id=session.state.room_id,
        samus_x=session.state.samus_x,
        samus_y=session.state.samus_y,
        outcome=outcome,
    )


def play_kraid_fight_to_varia(
    session: ControllerSession,
    *,
    strategy: KraidStrategy = KraidStrategy(),
    require_boss_bit: bool = True,
) -> KraidVariaEvidence:
    """Boss-only closeout: Super-spray fight, rear door, Varia PLM.

    Expects doorway entry into Kraid's Room (``0xA59F``). Does not door-warp
    or place Samus. Not continuous evidence until composed on the power-on
    KPDR prefix after ``play_eye_to_kraid``.
    """
    fight = play_kraid_fight(
        session, strategy=strategy, require_boss_bit=require_boss_bit
    )
    if fight.outcome != "kraid_defeated":
        return KraidVariaEvidence(
            fight=fight,
            varia=VariaEvidence(
                start_frame=session.frame,
                varia_room_frame=None,
                collect_frame=None,
                end_frame=session.frame,
                final_items=session.state.collected_items,
                final_room_id=session.state.room_id,
                samus_x=session.state.samus_x,
                samus_y=session.state.samus_y,
                outcome="skipped_fight_failed",
            ),
        )
    varia = play_kraid_to_varia(session)
    return KraidVariaEvidence(fight=fight, varia=varia)
