"""KPDR rooms that follow the 100% movie's room traces from the live entry.

The 4010M movie carries this route's items through the Warehouse, Hi-Jump and
Speed rooms (Morph, Bombs and Charge, then Varia, Hi-Jump and Speed), so
:mod:`super_metroid.routes.skills.tas_follow` can track its inputs and adapt
them to the entry we actually have. A leg falls back to the older controller
when the search loses the movie, so a new arrival cannot stop a build.

Slices come from ``scripts/export/tas_room_refs.py`` (see each leg's folder).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Callable

from super_metroid.paths import TAS_SLICE_DIR
from super_metroid.routes.runtime import ControllerSession

_FINISH_CHORDS = (
    "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U", "D",
    "L+B+l", "R+B+r", "X", "L+B+X", "R+B+X",
)


@dataclass(frozen=True)
class TasLeg:
    """One room: the slice to follow, where it leads, and what to do if lost."""

    slices: str  # folder under ``tas/slices``
    room: int
    dest: int
    fallback: tuple[str, str]  # (module, function) of the older controller
    max_frames: int = 900
    # Follow to this trace state, then search plain chords to the door: for a
    # stretch where the movie waits on an enemy that our run has elsewhere.
    chords_after: int | None = None
    width: int = 300
    per_cell: int = 24
    # Cut any node that spends a Missile or Super, and drop the movie's Select
    # presses, for a leg where the movie only shoots the beam (Frog rooms).
    keep_ammo: bool = False


def finish_spec(ref: Any, start: int):
    """A chord leg along the movie's own line from trace state ``start`` to its door."""
    from super_metroid.routes.skills.beam import BeamSpec

    line = [ref.states[i] for i in range(start, len(ref.states), 6)] + [ref.states[-1]]
    end = ref.states[-1]
    return BeamSpec(
        room=ref.room, guide=tuple((int(s.x), int(s.y)) for s in line), chords=_FINISH_CHORDS,
        goal="door", goal_x=(int(end.x) - 40, int(end.x) + 40),
        goal_y=(int(end.y) - 40, int(end.y) + 40), chunk=3, width=300, max_frames=700,
        energy_weight=4.0,
    )


def leg_steps(ref: Any, leg: TasLeg) -> tuple:
    from super_metroid.routes.skills.tas_follow import Finish, Follow

    search = dict(width=leg.width, per_cell=leg.per_cell, max_frames=leg.max_frames)
    if leg.keep_ammo:
        search["pickups"] = ((0, SUPERS, 0), (0, MISSILES, 0))
    if leg.chords_after is None:
        return (Follow(**search),)
    return (
        Follow(goal=leg.chords_after, **search),
        Finish((finish_spec(ref, leg.chords_after),), seeds=4, kept=3),
    )


def beam_first(ref: Any, selected: int, pads: int = 4) -> Any:
    """The movie enters on the beam: add item cancel (Y) to its first ``pads`` entries if we do not.

    Y on the movie's own frames costs nothing. Without it, a leg that enters with
    Missiles selected fires them where the movie shoots the beam, and loses the movie
    (R147 Kihunter return after the R146 Missile line: stalled at 63/156).
    """
    from dataclasses import replace

    if not selected:
        return ref
    cancel = 1 << 14
    raw_end = ref.frames[min(pads, len(ref.frames) - 1)]
    return replace(
        ref,
        pads=tuple(pad | cancel if i < pads else pad for i, pad in enumerate(ref.pads)),
        raw_pads=tuple(pad | cancel if i < raw_end else pad for i, pad in enumerate(ref.raw_pads)),
    )


def without_select(ref: Any) -> Any:
    """The movie with every Select press removed, so a follow never arms Missiles."""
    from dataclasses import replace

    select = 1 << 13
    return replace(
        ref,
        raw_pads=tuple(pad & ~select for pad in ref.raw_pads),
        pads=tuple(pad & ~select for pad in ref.pads),
        tail=tuple(pad & ~select for pad in ref.tail),
    )


def play_tas_leg(
    session: ControllerSession, leg: TasLeg, label: str, *, accept: Callable[[Any], bool] | None = None,
) -> object:
    """Follow the movie through ``leg.room``; the older controller if it is lost."""
    from super_metroid.routes.skills.tas_follow import TasRoom, play_tas_room

    if session.state.room_id != leg.room:
        raise RuntimeError(f"{label} requires room 0x{leg.room:04X}, in 0x{session.state.room_id:04X}")
    ref = TasRoom.load(leg.room, TAS_SLICE_DIR / leg.slices).sanitized()
    ref = beam_first(without_select(ref) if leg.keep_ammo else ref, session.state.selected_item)
    try:
        return play_tas_room(session, ref, leg_steps(ref, leg), dest=leg.dest, label=label, accept=accept)
    except TimeoutError as error:
        module, func = leg.fallback
        print(f"[{label}] {error}; falling back to {func}", flush=True)
        return getattr(importlib.import_module(module), func)(session)


_FROM_KRAID = "super_metroid.routes.rooms.kraid.from_kraid"

EYE_TO_BABY = TasLeg(
    "warehouse_out_4010M", 0xA56B, 0xA521, (_FROM_KRAID, "play_eye_to_baby_return"),
)
BABY_RETURN = TasLeg(
    "warehouse_out_4010M", 0xA521, 0xA4DA, (_FROM_KRAID, "play_baby_kraid_return_clean"),
    max_frames=1200,
)
KIHUNTER_RETURN = TasLeg(
    "warehouse_out_4010M", 0xA4DA, 0xA471, (__name__, "_play_kihunter_return_precise"),
    keep_ammo=True,
)
ZEELA_TO_ETANK = TasLeg(
    "warehouse_out_4010M", 0xA471, 0xA4B1, (_FROM_KRAID, "play_zeela_to_etank_clean"),
    chords_after=60,
)


_BUSINESS_FROG = "super_metroid.routes.rooms.norfair.business_frog"
# Sniq any% 3653M: blue run with shots ahead to open the west door, then the blue
# hop over the save pod. The movie carries Speed Booster here, as PRKD does.
# The movie leaves the Farming Room already running (vx 2), so the Speedway starts
# with speed. Beam only, as above.
UN_FARM = TasLeg(
    "frog_any_3653M", 0xAF72, 0xB106, (_BUSINESS_FROG, "play_un_farm_to_frog_speedway"), keep_ammo=True,
)
FROG_SPEEDWAY = TasLeg(
    "frog_any_3653M", 0xB106, 0xB167, (_BUSINESS_FROG, "play_frog_speedway_return"), keep_ammo=True,
)
FROG_SAVE = TasLeg(
    "frog_any_3653M", 0xB167, 0xA7DE, (_BUSINESS_FROG, "play_frog_save_return"), keep_ammo=True,
)


_NORFAIR_GAUNTLET = "super_metroid.routes.rooms.norfair.prkd_gauntlet"
# Sniq low% 3273M: Amphitheatre in 498f and Red Kihunter Shaft in 1,065f (ours: 1,225f
# and 1,638f). Slices in ``tas/slices/norfair_low_3273M`` (``tas_room_refs.py``).
FAST_PILLARS = TasLeg(
    "norfair_low_3273M", 0xB3A5, 0xB457,
    ("super_metroid.routes.rooms.norfair.lower_norfair_gauntlet", "play_prkd_fast_pillars_setup"), max_frames=1000,
)
PILLAR_ROOM = TasLeg(
    "norfair_low_3273M", 0xB457, 0xB4AD, ("super_metroid.routes.rooms.norfair.lower_norfair_approach", "play_prkd_pillar_room"), max_frames=1000,
)
WORST_ROOM = TasLeg(
    "norfair_low_3273M", 0xB4AD, 0xB4E5, (_NORFAIR_GAUNTLET, "play_prkd_worst_room"), max_frames=1100,
)
AMPHITHEATRE = TasLeg(
    "norfair_low_3273M", 0xB4E5, 0xB585, (_NORFAIR_GAUNTLET, "play_prkd_amphitheatre"), max_frames=900,
)
RED_KIHUNTER = TasLeg(
    "norfair_low_3273M", 0xB585, 0xB5D5, (_NORFAIR_GAUNTLET, "play_prkd_red_kihunter"), max_frames=1400,
    keep_ammo=True,
)


def play_frog_speedway_tas(session: ControllerSession) -> object:
    return play_tas_leg(session, FROG_SPEEDWAY, "frog_speedway_tas")


def play_frog_save_tas(session: ControllerSession) -> object:
    return play_tas_leg(session, FROG_SAVE, "frog_save_tas")


def play_eye_to_baby_tas(session: ControllerSession) -> object:
    """Eye Door Room -> Baby Kraid Room (0xA56B -> 0xA521): fast spike-boost beam, TAS fallback."""
    from super_metroid.routes.controller_common import hold
    from super_metroid.routes.skills.beam import BeamSpec, play_door_leg, with_pumps

    st0 = session.state
    has_grav = bool(st0.collected_items & 0x0020)
    has_hj = bool(st0.collected_items & 0x0100)
    if has_grav and has_hj and st0.health >= 25:
        if st0.selected_item:
            hold(session, 1, "Y", reason="eye_to_baby_beam")
            st0 = session.state
        cap_west = 0x10002 + 2 * (22 * 32 + 1)
        chords = with_pumps((
            "-", "L", "R", "A", "L+A", "L+B", "L+A+B",
            "L+X", "L+B+X", "L+A+X", "L+A+B+X", "R+A", "D", "L+D", "L+D+A", "U", "L+U",
        ))
        spec = BeamSpec(
            room=0xA56B,
            guide=((st0.samus_x, st0.samus_y), (400, 375), (300, 360), (200, 375), (100, 395), (16, 395)),
            chords=chords,
            goal="door",
            goal_x=(-16, 36),
            goal_y=(350, 430),
            chunk=2,
            width=360,
            per_cell=40,
            tube=140.0,
            speed_weight=14.0,
            max_frames=185,
            extra_frames=8,
            max_damage=4,
            energy_weight=0.2,
            watch=((0x18A8, 4), (0x0B46, 1), (cap_west, 0x1000)),
            reward=((cap_west, 0x1000, 8, 120.0), (cap_west, 0x1000, 0, 240.0)),
            smooth=False,
        )
        try:
            return play_door_leg(session, (spec,), 0xA521, label="eye_to_baby_fast", settle_frames=320, keep=8)
        except (RuntimeError, TimeoutError):
            pass
    return play_tas_leg(session, EYE_TO_BABY, "eye_to_baby_tas")


SUPERS, MISSILES = 0x09CA, 0x09C6  # WRAM ammo counts
BABY_RETURN_MISSILES = 6  # 2 for Mini-Kraid (400 HP, 200 a Missile) + 1 per pink pirate, 1 spare


def _play_baby_kraid_speed_reactive(session: ControllerSession, label: str) -> object | None:
    """Fast reactive Speed-Booster westbound Baby Kraid clear (0xA521 -> 0xA4DA).

    Kills Mini-Kraid with 2 Missiles (or 1 Super when M<2), cancels to Beam on
    the run so all +4 Super drops are scooped and ZERO Supers are spent on the
    three pink pirates (killed by Speed Booster blue-speed contact), hops onto
    the left sill, opens the unlocked gray door, and exits with Beam selected.
    """
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import hold, is_morph, wait_ordinary_room

    env = getattr(session, "env", None)
    st0 = session.state
    if env is None or not (st0.equipped_items & 0x2000):
        return None
    if st0.missiles < 2 and st0.super_missiles < 1:
        return None
    snap = env.em.get_state()
    use_m = st0.missiles >= 2
    want_w = 1 if use_m else 2

    def run(sess: Any, *, shoot_x: int = 240, jump_x: int = 165, parity: int = 1) -> bool:
        sel_cd = 0
        fired_m = 0
        prev_m = st0.missiles
        last_shot_f = -99
        for f in range(340):
            st = sess.state
            if st.room_id == BABY_RETURN.dest or st.door_transition:
                out = wait_ordinary_room(sess, BABY_RETURN.dest, settle_frames=260, label=label)
                if out.selected_item != 0:
                    hold(sess, 1, "LEFT", "B", "Y", reason=f"{label}_beam_out")
                return True
            if st.missiles < prev_m:
                fired_m += prev_m - st.missiles
                prev_m = st.missiles
                last_shot_f = f
            btns: list[str] = ["LEFT", "B"]
            if is_morph(st.pose) or st.pose in (39, 40, 121, 122):
                if f % 2 == 0:
                    btns.append("UP")
                if st.selected_item != want_w and sel_cd == 0:
                    btns.append("SELECT")
                    sel_cd = 2
                elif sel_cd > 0:
                    sel_cd -= 1
                hold(sess, 1, *btns, reason=f"{label}_unmorph")
                continue
            mk = any(e.enemy_id == 0xE0FF and e.hp > 0 for e in list_enemies(sess))
            # After 2 Missiles fired (400 dmg == Mini-Kraid HP), wait up to 20f for shot #2 to connect
            # instead of firing a wasted 3rd Missile; retry if still alive past +20f.
            need_fire_mk = mk and (not use_m or fired_m < 2 or f - last_shot_f >= 20)
            if need_fire_mk:
                if st.selected_item != want_w:
                    if sel_cd == 0:
                        btns.append("SELECT")
                        sel_cd = 2
                elif read_wram_u16(env, 0x0CCC) == 0:
                    btns.append("X")
            else:
                if st.selected_item != 0:
                    btns.append("Y")
                elif st.samus_x <= jump_x and st.samus_y > 142 and st.vertical_direction in (0, 1):
                    btns.append("A")
                    if st.samus_x <= shoot_x and st.enemies_killed >= 4 and (f % 4 == 0):
                        btns.append("X")
                elif st.samus_x <= shoot_x and st.enemies_killed >= 4 and (f % 4 == 0):
                    btns.append("X")
                elif st.vertical_direction == 0 and (f % 2 == parity):
                    btns.append("L")
            if sel_cd > 0:
                sel_cd -= 1
            hold(sess, 1, *btns, reason=f"{label}_sb")
        return False

    # Race sill-vault + door-shot candidates on throwaway rollouts, preferring full +4 Super loot
    # and fastest room settle (a rollback here never touches the recording tape).
    from super_metroid.routes.skills.race import RecordingRolloutSession

    best: tuple[int, int, list[Any]] | None = None
    want_s = min(st0.max_super_missiles, st0.super_missiles + 4)
    try:
        for jump_x in (140, 165, 185, 92):
            for shoot_x in (240, 185):
                for parity in (0, 1):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    cap = RecordingRolloutSession(env)
                    if not run(cap, shoot_x=shoot_x, jump_x=jump_x, parity=parity):
                        continue
                    out_st = cap.state
                    if out_st.health < st0.health:
                        continue
                    s_ok = 0 if out_st.super_missiles >= want_s else 1
                    key = (s_ok, len(cap.actions))
                    if best is None or key < (best[0], best[1]):
                        best = (s_ok, len(cap.actions), cap.actions)
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if best is None:
        return None
    for act in best[2]:
        session.step(act, label)
    return session.state


def play_baby_kraid_return_tas(session: ControllerSession) -> object:
    """Clear the westbound gray door: reactive Speed-Booster run when equipped, else TAS follow.

    With Speed Booster (PRKD), kills Mini-Kraid with 2 Missiles, scoops +4
    Supers, clears the three pink pirates at blue speed with zero Super spend,
    and leaves on Beam so R147 never wastes Supers. Falls back to the TAS
    follower when Speed Booster is absent or ammo is empty.
    """
    from super_metroid.routes.skills.tas_follow import Follow, TasRoom, play_tas_room

    label = "baby_kraid_return_tas"
    if session.state.room_id != BABY_RETURN.room:
        raise RuntimeError(f"{label} requires room 0x{BABY_RETURN.room:04X}, in 0x{session.state.room_id:04X}")
    reactive = _play_baby_kraid_speed_reactive(session, label)
    if reactive is not None:
        return reactive
    ref = TasRoom.load(BABY_RETURN.room, TAS_SLICE_DIR / BABY_RETURN.slices).sanitized()
    spend = min(BABY_RETURN_MISSILES, session.state.missiles)
    # With <5 Missiles (e.g. fast 1-cycle Kraid leave), allow spending 1 Super on Mini-Kraid;
    # Mini-Kraid drops 3 Supers on the exit path so net Super stock still increases.
    sup_spend = 1 if (session.state.missiles < 5 and session.state.super_missiles >= 2) else 0
    guard = Follow(
        width=BABY_RETURN.width, per_cell=BABY_RETURN.per_cell, max_frames=BABY_RETURN.max_frames,
        pickups=((0, SUPERS, -sup_spend), (0, MISSILES, -spend)),
    )
    try:
        return play_tas_room(session, ref, (guard,), dest=BABY_RETURN.dest, label=label, join=3)
    except TimeoutError as error:
        # Retry with wider beam / stall tolerance and uncapped ammo before the 1,600f fallback;
        # Mini-Kraid's drops replenish Supers on the exit path.
        wide_guard = Follow(
            width=max(280, BABY_RETURN.width),
            per_cell=max(32, BABY_RETURN.per_cell),
            stall=160,
            max_frames=BABY_RETURN.max_frames,
        )
        try:
            return play_tas_room(session, ref, (wide_guard,), dest=BABY_RETURN.dest, label=f"{label}_wide", join=3)
        except TimeoutError as error2:
            module, func = BABY_RETURN.fallback
            print(f"[{label}] {error} / {error2}; falling back to {func}", flush=True)
            return getattr(importlib.import_module(module), func)(session)


def play_kihunter_return_tas(session: ControllerSession) -> object:
    return play_tas_leg(session, KIHUNTER_RETURN, "kihunter_return_tas")


def _play_kihunter_return_precise(session: ControllerSession) -> object:
    from super_metroid.routes.rooms.kraid.from_kraid import play_kihunter_return_clean
    from super_metroid.routes.skills.tas_follow import MOVE_CHORDS, Follow, TasRoom, play_tas_room

    leg = KIHUNTER_RETURN
    label = "kihunter_return_precise"
    ref = beam_first(without_select(TasRoom.load(leg.room, TAS_SLICE_DIR / leg.slices).sanitized()), session.state.selected_item)
    # After jumping into the shaft, the horizontal turn has to wait for the lip.
    # One-frame steps let the rising aim pose survive a different number of lag frames.
    steps = (
        Follow(goal=53, width=160, pickups=((0, SUPERS, 0),)),
        Follow(chunk=1, width=240, per_cell=24, stall=110,
               pickups=((0, SUPERS, 0),),
               chords=MOVE_CHORDS + ("A+l", "A+r", "U+A", "U+A+X", "A+L", "A+R")),
    )
    try:
        return play_tas_room(session, ref, steps, dest=leg.dest, label=label)
    except TimeoutError as error:
        print(f"[{label}] {error}; falling back to play_kihunter_return_clean", flush=True)
        return play_kihunter_return_clean(session)


def play_zeela_to_etank_tas(session: ControllerSession) -> object:
    return play_tas_leg(session, ZEELA_TO_ETANK, "zeela_to_etank_tas")
