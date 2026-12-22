"""Restore-free reactive Upper & Lower Norfair approach controllers (r236, r240-r257)."""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import ADDR_POWER_BOMBS, SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    ITEM_SCREW_ATTACK, beam_door_exit, board_elevator, check_alive_and_room, ensure_beam_ready,
    fast_select_weapon, fly_gates, hold, hold_until, is_morph, moonwalk_steer,
    morph_pose_confirmed, place_power_bomb, read_room_tile_type, require_room,
    run_corridor_to_door, stand_fully, unmorph, wait_elevator_arrival, wait_ordinary_room,
)
from super_metroid.routes.kpdr.maridia.post_draygon import _glide
from super_metroid.routes.kpdr.norfair.ridley_return import _morph_bomb_through, _wait_fanfare_move
from super_metroid.routes.kpdr.room_ids import (
    ROOM_BUBBLE, ROOM_BUSINESS, ROOM_FROG_SAVE, ROOM_FROG_SPEEDWAY,
    ROOM_UPPER_NORFAIR_FARM, ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, live_drops, play_beam, play_door_leg, with_pumps
from super_metroid.routes.skills.race import RolloutSession

ROOM_SINGLE_CHAMBER, ROOM_SPIKY_PLATFORMS, ROOM_VOLCANO = 0xAD5E, 0xAE07, 0xAE32
ROOM_PURPLE_SHAFT, ROOM_MAGDOLLITE, ROOM_KRONIC = 0xAEDF, 0xAEB4, 0xAE74
ROOM_LAVA_DIVE, ROOM_LN_ELEV, ROOM_MAIN_HALL = 0xAF14, 0xAF3F, 0xB236
ROOM_ACID_STATUE, ROOM_GOLDEN_TORIZO, ROOM_SCREW_ATTACK = 0xB1E5, 0xB283, 0xB6C1
ROOM_GT_RECHARGE, ROOM_FAST_RIPPER = 0xB305, 0xB2DA

# WRAM FX liquid target Y ($1962): Acid Statue Chozo lowers acid to >= 700.
_ADDR_FX_TARGET_Y = 0x1962


def _pb_drops(env) -> list[tuple[int, int]]:
    ram = env.data.memory.blocks[0x7E0000]
    return [(x, y) for resource, x, y in live_drops(ram, include_enemy_drops=True) if resource == 3]


# --- Upper Norfair (r236, r240-r244) ---

def _arm_pump_board_elevator(
    session: ControllerSession,
    from_room: int,
    to_room: int,
    run_dir: str,
    brake_dir: str,
    *,
    label: str,
    max_run: int,
    x_window: tuple[int, int],
    taps: tuple[int, ...],
) -> SuperMetroidState:
    """O(run_f) save/restore arm-pump approach onto an elevator pad at x=128."""
    require_room(session, from_room, label)
    ensure_beam_ready(session, label=label)

    def _finish(sess: ControllerSession, tap_b: int, idle_f: int) -> bool:
        if tap_b: hold(sess, tap_b, brake_dir, reason=f"{label}_br")
        if idle_f: hold(sess, idle_f, reason=f"{label}_id")
        hold(sess, 2, "DOWN", reason=f"{label}_dn")
        for _ in range(8):
            if sess.state.pose == 155 or sess.state.room_id == to_room: return True
            hold(sess, 1, "DOWN", reason=f"{label}_dn2")
        return False

    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        snap, cur, best, best_f = env.em.get_state(), env.em.get_state(), None, 99999
        x_lo, x_hi = x_window
        try:
            for run_f in range(1, max_run):
                if run_f + 2 >= best_f: break
                env.em.set_state(cur)
                r0 = RolloutSession(env)
                st0 = r0.state
                hold(r0, 1, run_dir, "B", *(("L",) if (run_f % 2 == 0 and st0.vertical_direction == 0) else ()), reason="r")
                cur = env.em.get_state()
                if not (x_lo <= r0.state.samus_x <= x_hi): continue
                for tap_b in taps:
                    for idle_f in range(10):
                        if run_f + tap_b + idle_f + 2 >= best_f: break
                        env.em.set_state(cur)
                        p = RolloutSession(env)
                        if _finish(p, tap_b, idle_f) and (run_f + p.frame) < best_f:
                            best_f, best = run_f + p.frame, (run_f, tap_b, idle_f)
        finally:
            env.em.set_state(snap)
        if best is not None:
            for f in range(best[0]):
                st0 = session.state
                hold(session, 1, run_dir, "B", *(("L",) if (f % 2 == 1 and st0.vertical_direction == 0) else ()), reason=f"{label}_run")
            _finish(session, best[1], best[2])
            return wait_ordinary_room(session, to_room, settle_frames=460, label=label)
    return board_elevator(session, to_room, pad_x=128, direction="DOWN", label=label)


def play_warehouse_down_to_business(session: ControllerSession) -> SuperMetroidState:
    """r236 (0xA6A1 -> 0xA7DE): O(run_f) save/restore arm-pump board on elevator pad x=128 -> Business Center."""
    return _arm_pump_board_elevator(
        session, ROOM_WAREHOUSE, ROOM_BUSINESS, "RIGHT", "LEFT",
        label="warehouse_down_to_business", max_run=45, x_window=(98, 144), taps=(0, 1, 2, 3, 4),
    )


def play_frog_save_east(session: ControllerSession) -> SuperMetroidState:
    """r240 (0xB167 -> 0xB106): sprint east over Frog Save pod into Frog Speedway."""
    label = "frog_save_east"
    require_room(session, ROOM_FROG_SAVE, label)
    ensure_beam_ready(session, label=label)
    return beam_door_exit(session, ROOM_FROG_SPEEDWAY, "RIGHT", label=label, shoot_y=(96, 154), keep_y=134, allowed_rooms=(ROOM_FROG_SAVE, ROOM_FROG_SPEEDWAY))


def play_frog_speedway_east(session: ControllerSession) -> SuperMetroidState:
    """r241 (0xB106 -> 0xAF72): Speed Booster sprint east through Boost Blocks to UN Farm."""
    return run_corridor_to_door(session, ROOM_FROG_SPEEDWAY, ROOM_UPPER_NORFAIR_FARM, "RIGHT", label="frog_speedway_east", door_x=2016, shoot_range=220, timeout=360)


def play_un_farm_east(session: ControllerSession) -> SuperMetroidState:
    """r242 (0xAF72 -> 0xACB3): sprint east, hop central pit, open east door into Bubble Mountain."""
    label = "un_farm_east"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    for f in range(280):
        st = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM, ROOM_BUBBLE), label=label)
        if st.room_id == ROOM_BUBBLE or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BUBBLE, settle_frames=300, label=label)
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn"); continue
        if st.samus_y > 165:
            fly_gates(session, [(240, 128), (400, 128)], label=f"{label}_rec", fall_speed=1, allowed_rooms=(ROOM_UPPER_NORFAIR_FARM,))
            return beam_door_exit(session, ROOM_BUBBLE, "RIGHT", label=label, shoot_y=(96, 152), keep_y=136, allowed_rooms=(ROOM_UPPER_NORFAIR_FARM, ROOM_BUBBLE))
        in_pit = 195 <= st.samus_x <= 305
        jump = in_pit and (st.vertical_direction == 0 or (st.vertical_direction == 1 and st.samus_y > 118))
        shoot = st.samus_x >= 325 and st.vertical_direction == 0 and (f % 7 == 0)
        hold(session, 1, "RIGHT", "B", *(("X",) if shoot else ()), *(("A",) if jump else ()), reason=label)
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_bubble_bottom_drop(session: ControllerSession) -> SuperMetroidState:
    """r243 (0xACB3 -> 0xAEDF): run east from bottom-west door, shoot r61 c6 floor, drop into Purple Shaft."""
    label = "bubble_bottom_drop"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    for f in range(260):
        st = check_alive_and_room(session, (ROOM_BUBBLE, ROOM_PURPLE_SHAFT), label=label)
        if st.room_id == ROOM_PURPLE_SHAFT or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_PURPLE_SHAFT, settle_frames=300, label=label)
        if read_room_tile_type(env, 61, 6) == 0:
            keys = ("LEFT",) if st.samus_x > 134 else ("RIGHT",) if st.samus_x < 110 else ()
            hold(session, 1, *keys, reason=f"{label}_fall"); continue
        if st.samus_x < 104: hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_run")
        elif st.samus_x > 142: hold(session, 1, "LEFT", "B", reason=f"{label}_back")
        elif st.vertical_direction == 0 and f % 14 == 0: hold(session, 1, "A", reason=f"{label}_j")
        else: hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shot")
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_purple_shaft_return(session: ControllerSession) -> SuperMetroidState:
    """r244 (0xAEDF -> 0xAEB4): direct shaft drop to bottom-east Magdollite door (skips 1768f side-room farm)."""
    label = "purple_shaft_return"
    require_room(session, ROOM_PURPLE_SHAFT, label)
    for _ in range(320):
        st = check_alive_and_room(session, (ROOM_PURPLE_SHAFT, ROOM_MAGDOLLITE), label=label)
        if st.room_id == ROOM_MAGDOLLITE or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_MAGDOLLITE, settle_frames=300, label=label)
        y = st.samus_y
        if y >= 645 and st.vertical_direction == 0: break
        gx = next((x for max_y, x in ((185, 64), (275, 128), (375, 192), (445, 128), (545, 192)) if y < max_y), 128)
        hold(session, 1, *(("LEFT",) if st.samus_x > gx + 4 else ("RIGHT",) if st.samus_x < gx - 4 else ()), reason=f"{label}_drop")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    return beam_door_exit(session, ROOM_MAGDOLLITE, "RIGHT", label=label, shoot_y=(608, 668), allowed_rooms=(ROOM_PURPLE_SHAFT, ROOM_MAGDOLLITE))


# --- Lower Norfair Approach (r245-r250) ---

def play_magdollite_direct(session: ControllerSession) -> SuperMetroidState:
    """r245 (0xAEB4 -> 0xAE74): Space Jump fly_gates east above pillars & Magdollites (knockback-safe)."""
    label = "magdollite_direct"
    require_room(session, ROOM_MAGDOLLITE, label)
    ensure_beam_ready(session, label=label)
    fly_gates(session, [(160, 88), (360, 88), (580, 88), (696, 118)], label=f"{label}_fly", fall_speed=2, x_tol=18, timeout=560, allowed_rooms=(ROOM_MAGDOLLITE,))
    return beam_door_exit(session, ROOM_KRONIC, "RIGHT", label=label, shoot_y=(96, 154), keep_y=128, allowed_rooms=(ROOM_MAGDOLLITE, ROOM_KRONIC))


def _runs_east(session: ControllerSession) -> bool:  # a closing hatch can pin Samus (v11 R106)
    start = session.state.samus_x
    hold(session, 24, "RIGHT", "B", reason="door_leg_ready")
    return session.state.samus_x >= start + 16


def play_single_chamber_to_spiky(session: ControllerSession) -> SuperMetroidState:
    """Drop through the two lower shafts to the Spiky Platforms hatch."""
    label = "single_chamber_to_spiky"
    require_room(session, ROOM_SINGLE_CHAMBER, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    cap = 0x10002 + 2 * (54 * 96 + 14)
    spec = BeamSpec(
        room=ROOM_SINGLE_CHAMBER,
        guide=((st0.samus_x, st0.samus_y), (156, 665), (150, 770), (65, 780), (46, 845), (85, 888), (170, 907), (236, 907)),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "L+X")),
        goal="door", goal_x=(215, 256), goal_y=(865, 924),
        chunk=2, width=220, per_cell=26, tube=110.0, speed_weight=14.0,
        max_damage=min(15, max(0, st0.health - 280)) if st0.health >= 280 else 15,
        energy_weight=0.5, max_frames=210, extra_frames=12, smooth=False,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0915, 4), (0x18A8, 4)),
        reward=((cap, 0x1000, 8, 180.0), (cap, 0x1000, 0, 220.0)),
    )
    try:
        return play_door_leg(session, (spec,), ROOM_SPIKY_PLATFORMS, label=label, keep=10, ready=_runs_east)
    except (RuntimeError, TimeoutError):
        pass
    for _ in range(360):
        st = check_alive_and_room(session, (ROOM_SINGLE_CHAMBER,), label=label)
        if st.samus_y >= 825:
            return beam_door_exit(session, ROOM_SPIKY_PLATFORMS, "RIGHT", label=label, shoot_y=(855, 920), keep_y=907, allowed_rooms=(ROOM_SINGLE_CHAMBER, ROOM_SPIKY_PLATFORMS))
        center = 157 if st.samus_y < 690 else 46
        keys = ("LEFT", "B") if st.samus_x > center + 5 else ()
        if st.samus_x < center - 5:
            keys = ("RIGHT", "B")
        hold(session, 1, *keys, reason=label)
    raise TimeoutError(f"{label}: did not reach the bottom corridor")


_SPIKY_MOTION = ("-", "R", "R+B", "L", "A", "R+A", "R+B+A", "R+X", "R+B+X",
                 "R+A+X", "D", "R+D", "R+A+D", "U")
_SPIKY_CENTER = BeamSpec(
    room=ROOM_SPIKY_PLATFORMS,
    guide=((377, 191), (420, 123), (470, 107), (510, 103), (553, 100),
           (600, 126), (659, 174), (691, 186)),
    chords=_SPIKY_MOTION, goal_x=(661, 745), goal_y=(95, 204),
    chunk=3, width=250, tube=95, energy_weight=1, max_frames=220, jobs=8,
    watch=((0x18A8, 4),),
)
_SPIKY_EXIT = BeamSpec(
    room=ROOM_SPIKY_PLATFORMS,
    guide=((675, 186), (774, 188), (841, 187), (920, 178), (968, 135), (1005, 139)),
    chords=_SPIKY_MOTION, goal="door", goal_x=(980, 1024), goal_y=(96, 156),
    chunk=3, width=110, tube=80, energy_weight=8, max_frames=200, jobs=6,
)


def play_spiky_platforms_to_volcano(session: ControllerSession) -> SuperMetroidState:
    """Run under the hanging spikes and jump across the raised center."""
    label = "spiky_platforms_to_volcano"
    require_room(session, ROOM_SPIKY_PLATFORMS, label)
    ensure_beam_ready(session, label=label)
    for _ in range(170):
        if session.state.samus_x >= 377:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_runup")
    else:
        raise TimeoutError(f"{label}: could not reach the central platforms")
    play_beam(session, _SPIKY_CENTER, label=f"{label}_center")
    return play_door_leg(session, (_SPIKY_EXIT,), ROOM_VOLCANO, label=label)


_VOLCANO_SHAFT = BeamSpec(
    room=ROOM_VOLCANO,
    guide=((551, 139), (628, 178), (663, 205), (617, 282), (627, 311),
           (678, 346), (622, 413), (614, 462), (664, 501), (641, 579), (638, 640)),
    chords=with_pumps(("-", "L", "R", "L+B", "R+B", "D", "D+X", "D+A", "L+D+X",
                       "R+D+X", "L+A", "R+A", "L+A+X", "R+A+X", "X", "U")),
    goal_x=(564, 705), goal_y=(618, 666), chunk=2, width=320, per_cell=34, tube=96,
    speed_weight=12.0, watch=((0x10E2E, 0x1000), (0x10E32, 0x1000), (0x0CCE, 1)),
    reward=((0x10E2E, 0x1000, 0, 180.0), (0x10E32, 0x1000, 0, 180.0)),
    energy_weight=2.0, max_damage=20, max_frames=280, extra_frames=6, moonfall=True,
    smooth=False,
)
_VOLCANO_TUNNEL = BeamSpec(
    room=ROOM_VOLCANO,
    guide=((638, 640), (592, 655), (552, 664), (496, 664), (454, 664),
           (407, 671), (350, 661), (288, 651), (215, 655), (143, 655),
           (82, 655), (16, 645)),
    chords=with_pumps(("-", "L", "R", "L+B", "A", "L+A", "L+B+A", "L+X", "L+B+X",
                       "L+A+X", "L+B+A+X", "D", "L+D", "L+A+D", "U")),
    goal="door", goal_x=(0, 32), goal_y=(604, 674), chunk=3, width=260, per_cell=28, tube=85,
    speed_weight=8.0, watch=((0x10E44, 0x1000), (0x0CCE, 1), (0x0B3E, 1)),
    reward=((0x10E44, 0x1000, 0, 180.0),),
    energy_weight=2.0, max_damage=25, max_frames=320, extra_frames=9, smooth=True,
)


def play_volcano_to_kronic(session: ControllerSession) -> SuperMetroidState:
    """Descend the shaft and morph through the low lava passage to Kronic Boost."""
    label = "volcano_to_kronic"
    require_room(session, ROOM_VOLCANO, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    shaft = replace(_VOLCANO_SHAFT, guide=((st0.samus_x, st0.samus_y), *_VOLCANO_SHAFT.guide[1:]))
    play_beam(session, shaft, label=f"{label}_shaft")
    st = session.state
    tunnel = replace(_VOLCANO_TUNNEL, guide=((st.samus_x, st.samus_y), *_VOLCANO_TUNNEL.guide[1:]))
    return play_door_leg(session, (tunnel,), ROOM_KRONIC, label=f"{label}_tunnel")


def _collect_kronic_viola_drops(session: ControllerSession, label: str, *, high_blast: bool = False) -> None:
    """Take the Viola Power Bombs spawned by the bomb that opens the yellow hatch."""
    if high_blast:
        hold(session, 151, reason=f"{label}_blast")
    else:
        for _ in range(155):
            if len(_pb_drops(session.env)) >= 2: break
            hold(session, 1, reason=f"{label}_blast")
    unmorph(session)
    for _ in range(3 if high_blast else 2):
        st, drops = session.state, _pb_drops(session.env)
        if not drops or st.power_bombs >= st.max_power_bombs: break
        target = min(drops, key=lambda d: abs(st.samus_x - d[0]) + abs(st.samus_y - d[1]))
        guide = ((st.samus_x, st.samus_y), target)
        if high_blast and target[1] <= 500 and st.samus_y > 545:
            guide = (guide[0], (388, 551), (378, 522), (342, 495), target)
        play_beam(session, BeamSpec(
            room=ROOM_KRONIC, guide=guide,
            chords=("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A"),
            goal_x=(0, 512), goal_y=(0, 740), goal_words=((ADDR_POWER_BOMBS, 1, st.power_bombs + 1),),
            width=145 if high_blast else 84, chunk=3, jobs=7 if high_blast else 3,
            tube=75 if high_blast else 110, max_frames=245 if high_blast else 150, energy_weight=8,
        ), label=f"{label}_viola")


def _descend_kronic_shaft(session: ControllerSession, *, high_blast: bool, label: str) -> None:
    last_y, stall = -1, 0
    for _ in range(620):
        st = check_alive_and_room(session, (ROOM_KRONIC,), label=label)
        y = st.samus_y
        if (high_blast and y >= 553) or (not high_blast and y >= 642 and st.vertical_direction == 0):
            return
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        if y < 185:
            gx = 356
        elif y < 252:
            hold(session, 1, "RIGHT", "B", *(("A",) if stall >= 8 else ()), reason=f"{label}_r15")
            if stall >= 8:
                stall = 0
            continue
        elif y < 440:
            gx = 384
        else:
            gx = 320
        keys = moonwalk_steer(st, gx, tol=6, dash=True)
        if stall >= 8:
            hold(session, 5, *(keys or ("RIGHT",)), "A", reason=f"{label}_hop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop")
    if high_blast or session.state.samus_y < 600:
        raise TimeoutError(f"{label}: shaft descent stalled at ({session.state.samus_x},{session.state.samus_y})")


def play_kronic_boost_direct(
    session: ControllerSession, *, collect_power_bombs: bool = False,
) -> SuperMetroidState:
    """r246 (0xAE74 -> 0xAF14): drop east shaft, 1 mandatory PB on bottom-west yellow door r38 c17."""
    label = "kronic_boost_direct"
    require_room(session, ROOM_KRONIC, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for yellow door r38 c17")
    ensure_beam_ready(session, label=label)
    env = session.env
    _descend_kronic_shaft(session, high_blast=False, label=label)
    if read_room_tile_type(env, 38, 17) != 0:
        for _ in range(90):
            st = session.state
            if st.samus_x <= 306 and st.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(st, 296, tol=6, dash=True), reason=f"{label}_to_door")
        place_power_bomb(session, label=f"{label}_pb")
        if collect_power_bombs:
            _collect_kronic_viola_drops(session, label)
        for _ in range(180):
            if read_room_tile_type(env, 38, 17) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        else:
            raise TimeoutError(f"{label}: yellow door r38 c17 did not open")
    stand_fully(session, label=f"{label}_stand")
    return beam_door_exit(session, ROOM_LAVA_DIVE, "LEFT", label=label, shoot_y=(608, 668), allowed_rooms=(ROOM_KRONIC, ROOM_LAVA_DIVE))


def _kronic_blue_short_charge(session: ControllerSession, label: str) -> bool:
    """Short-charge LEFT across Kronic floor during PB blast and carry Speed Booster into Lava Dive."""
    from super_metroid.routes.skills.shinespark import short_charge_plan

    env = session.env
    for f in range(120):
        st = check_alive_and_room(session, (ROOM_KRONIC,), label=label)
        if st.samus_y >= 648 and st.samus_x >= 488 and st.vertical_direction == 0 and not is_morph(st.pose):
            break
        up = ("UP",) if (is_morph(st.pose) and f % 2 == 0) else ()
        hold(session, 1, "RIGHT", "B", *up, reason=f"{label}_wall")
    hold(session, 5, reason=f"{label}_brake")

    def _run(sess: ControllerSession, pre_wait: int, turn: int, plant: int, max_in: int = 36) -> bool:
        if pre_wait:
            hold(sess, pre_wait, reason=f"{label}_pw")
        hold(sess, turn, "LEFT", reason=f"{label}_tr")
        if plant:
            hold(sess, plant, reason=f"{label}_pl")
        charged = False
        for idx, names in enumerate(short_charge_plan(stutter=True, direction="LEFT")):
            extra = ("X",) if (idx in (48, 60, 72) and read_room_tile_type(env, 38, 17) == 0) else ()
            hold(sess, 1, *names, *extra, reason=f"{label}_sc")
            if sess.state.room_id != ROOM_KRONIC or sess.state.door_transition:
                break
            if sess.state.speed_boosting:
                charged = True
                break
        if not charged or read_room_tile_type(env, 38, 17) != 0:
            return False
        for k in range(max_in):
            if sess.state.room_id == ROOM_LAVA_DIVE or sess.state.door_transition:
                return True
            hold(sess, 1, "LEFT", "B", *(("X",) if k in (0, 4) else ()), reason=f"{label}_in")
            if sess.state.room_id == ROOM_LAVA_DIVE or sess.state.door_transition:
                return True
            if not sess.state.speed_boosting and max_in == 36:
                return False
        return False

    snap, best, best_key = env.em.get_state(), None, (-1, -1, -1, -99999, -1)
    try:
        for pre_wait in (0, 2, 4, 6, 8, 10, 12, 16, 20, 26, 34, 44, 56, 70):
            for turn in (2, 4):
                for plant in (0, 2, 4, 5, 6, 8, 10):
                    env.em.set_state(snap)
                    p = RolloutSession(env)
                    if _run(p, pre_wait, turn, plant):
                        key = (
                            int(p.state.power_bombs >= 2),
                            int(p.state.speed_boosting),
                            int(p.state.health >= 230),
                            -p.frame,
                            p.state.health,
                        )
                        if key > best_key:
                            best_key, best = key, (pre_wait, turn, plant)
                if best is not None and best_key[:3] == (1, 1, 1):
                    break
            if best is not None and best_key[:3] == (1, 1, 1):
                break
    finally:
        env.em.set_state(snap)
    if best is None:
        return False
    _run(session, *best, max_in=40)
    return True


def play_prkd_kronic_boost_high_bomb(session: ControllerSession) -> SuperMetroidState:
    """Fast beam drop down Kronic Boost, high PB on yellow hatch, short-charge blue-speed carry into Lava Dive."""
    label = "prkd_kronic_boost_high_bomb"
    require_room(session, ROOM_KRONIC, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "D")
    try:
        play_beam(session, BeamSpec(
            room=ROOM_KRONIC,
            guide=((st.samus_x, st.samus_y), (370, 145), (390, 230), (440, 260), (410, 360), (355, 440), (355, 520)),
            chords=chords, goal_x=(310, 368), goal_y=(485, 550),
            chunk=2, width=300, per_cell=32, tube=140, speed_weight=10.0,
            energy_weight=1.0, max_damage=25, max_frames=180, extra_frames=6,
            moonfall=True, smooth=False,
        ), label=f"{label}_drop")
        for f in range(18):
            st = session.state
            if is_morph(st.pose) and st.selected_item == 3: break
            btns = (*(("DOWN",) if not is_morph(st.pose) and f % 2 == 0 else ()),
                    *(("SELECT",) if st.selected_item != 3 and f % 2 == 1 else ()))
            hold(session, 1, *btns, reason=f"{label}_m_pb")
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            hold(session, 1, "X", reason=f"{label}_pb")
            hold(session, 1, "Y", reason=f"{label}_beam")
        else:
            place_power_bomb(session, label=label)
        if (session.state.equipped_items & 0x2000) and _kronic_blue_short_charge(session, label):
            return wait_ordinary_room(session, ROOM_LAVA_DIVE, settle_frames=320, label=label)
        _collect_kronic_viola_drops(session, label, high_blast=False)
    except (RuntimeError, TimeoutError):
        _descend_kronic_shaft(session, high_blast=True, label=label)
        place_power_bomb(session, label=label)
        _collect_kronic_viola_drops(session, label, high_blast=True)
    stand_fully(session, label=label)
    for _ in range(240):
        state = check_alive_and_room(session, (ROOM_KRONIC,), label=label)
        if state.samus_y >= 642: break
        hold(session, 1, *moonwalk_steer(state, 320 if state.samus_y < 520 else 365, tol=6, dash=False), reason=f"{label}_floor")
    return beam_door_exit(session, ROOM_LAVA_DIVE, "LEFT", label=label, shoot_y=(608, 668), allowed_rooms=(ROOM_KRONIC, ROOM_LAVA_DIVE))


def play_lava_dive_direct(session: ControllerSession) -> SuperMetroidState:
    """r247 (0xAF14 -> 0xAF3F): drop east slope under central rock, climb west shaft clear of spikes, exit west."""
    label = "lava_dive_direct"
    require_room(session, ROOM_LAVA_DIVE, label); ensure_beam_ready(session, label=label)
    for _ in range(360):
        st = check_alive_and_room(session, (ROOM_LAVA_DIVE,), label=label)
        if st.samus_x <= 485 and st.samus_y >= 340: break
        y = st.samus_y
        gx = 900 if y < 185 else ((700 if st.samus_x > 700 else 450) if y < 385 else 450)
        if y > 382:
            _glide(session, 450, 404, lambda s: s.samus_x <= 485, label=f"{label}_under", hop=10, timeout=280)
            break
        hold(session, 1, *moonwalk_steer(st, gx, tol=8, dash=True), reason=f"{label}_descend")
    fly_gates(session, [(436, 240), (420, 152), (360, 128), (120, 128)], label=f"{label}_climb", fall_speed=1, cut_vy=0, x_tol=12, timeout=520, allowed_rooms=(ROOM_LAVA_DIVE,))
    return beam_door_exit(session, ROOM_LN_ELEV, "LEFT", label=label, shoot_y=(96, 154), keep_y=128, allowed_rooms=(ROOM_LAVA_DIVE, ROOM_LN_ELEV))


_GRAVITY_SUIT, _PAUSE_MENU_INDEX, _EQUIPMENT_CURSOR = 0x0020, 0x0727, 0x0755
_GRAVITY_CURSOR, _PAUSED, _UNPAUSE_FADE_IN = 0x0102, 0x0F, 0x12


def _toggle_lava_dive_gravity(session: ControllerSession, *, carry_jump: bool, label: str) -> None:
    """Toggle the suit through the pause menu and resume at the gameplay fade-in."""
    env = session.env
    hold_until(session, lambda s: s.game_state == _PAUSED and read_wram_u16(env, _PAUSE_MENU_INDEX) == 1, "R", timeout=120, reason=f"{label}_equipment_screen")
    hold(session, 1, "RIGHT", reason=f"{label}_suit_column")
    hold(session, 1, "UP", reason=f"{label}_gravity_cursor")
    if read_wram_u16(env, _EQUIPMENT_CURSOR) != _GRAVITY_CURSOR: raise RuntimeError(f"{label}: equipment cursor did not reach Gravity Suit")
    equipped = session.state.equipped_items
    hold(session, 1, "A", reason=f"{label}_toggle_suit")
    if session.state.equipped_items != equipped ^ _GRAVITY_SUIT: raise RuntimeError(f"{label}: Gravity Suit did not toggle")
    hold_until(session, lambda s: s.game_state == _UNPAUSE_FADE_IN, *(("START", "A") if carry_jump else ("START",)), timeout=100, reason=f"{label}_resume")


def _try_lava_dive_spark_boost(session: ControllerSession, label: str) -> bool:
    """Blue-carry/spark Lava Dive: store spark -> Namihe mx=5 boost -> vertical shinespark to upper shelf."""
    from super_metroid.routes.skills.shinespark import SPARK_POSES

    env = session.env
    if not (session.state.speed_boosting or session.state.shinesparking): return False
    snap0 = env.em.get_state()

    def _store(sess: ControllerSession, pre_st: int) -> bool:
        if sess.state.speed_boosting and not sess.state.shinesparking:
            if pre_st: hold(sess, pre_st, "LEFT", "B", reason=f"{label}_pre_st")
            hold(sess, 1, "DOWN", reason=f"{label}_store")
        if not sess.state.shinesparking: return False
        for _ in range(30):
            if sess.state.samus_x <= 902: break
            hold(sess, 1, "LEFT", "B", reason=f"{label}_chute")
        return True

    def _spark(sess: ControllerSession, dl: int, rf: int, spark_x: int) -> bool:
        for n, btns in ((dl, ("LEFT", "L")), (3, ("L",)), (rf, ("RIGHT", "L")), (6, ("L",)),
                        (6, ("A", "L")), (6, ("LEFT", "A", "L")), (8, ("LEFT", "A"))):
            hold(sess, n, *btns, reason=f"{label}_setup")
        for _ in range(108):
            if sess.state.samus_x <= spark_x: break
            hold(sess, 1, "LEFT", "A", "R", reason=f"{label}_boost")
        if not sess.state.shinesparking: return False
        hold(sess, 1, "UP", reason=f"{label}_rel_a"); hold(sess, 1, "UP", "A", reason=f"{label}_arm_v")
        for f in range(95):
            hold(sess, 1, "LEFT", "A", reason=f"{label}_vspark")
            if f > 22 and sess.state.pose not in SPARK_POSES and sess.state.pose not in (0xC7, 0xC8): break
        for _ in range(55):
            st = sess.state
            if st.samus_x <= 384 and st.samus_y <= 174 and st.vertical_direction == 0: break
            hold(sess, 1, "LEFT", "B", reason=f"{label}_shelf")
        return True

    best_plan, best_score = None, (-999999, -999999)
    try:
        pre_opts = (8, 9, 10) if (session.state.speed_boosting and not session.state.shinesparking) else (0,)
        for pre_st in pre_opts:
            env.em.set_state(snap0); env.data.update_ram(); p0 = RolloutSession(env)
            if not _store(p0, pre_st): continue
            base_f, snap_c = p0.frame, env.em.get_state()
            for dl, rf, spark_x in ((d, r, x) for d in (26, 28, 30) for r in (12, 14, 16) for x in (394, 400, 406)):
                env.em.set_state(snap_c); p = RolloutSession(env)
                if not _spark(p, dl, rf, spark_x): continue
                st = p.state
                if st.samus_x <= 384 and st.samus_y <= 174 and st.vertical_direction == 0 and st.health > 50:
                    score = (1 if st.health >= 180 else 0, -(base_f + p.frame), st.health)
                    if score > best_score: best_score, best_plan = score, (pre_st, dl, rf, spark_x)
    finally:
        env.em.set_state(snap0); env.data.update_ram()
    return False if best_plan is None else (_store(session, best_plan[0]) and _spark(session, *best_plan[1:]))


def play_prkd_lava_dive(session: ControllerSession) -> SuperMetroidState:
    """Cross Lava Dive via Namihe damage-boost + vertical shinespark (0 pauses) when charged, else Gravity Jump."""
    label = "prkd_lava_dive"
    require_room(session, ROOM_LAVA_DIVE, label)
    ensure_beam_ready(session, label=label)
    if not session.state.equipped_items & _GRAVITY_SUIT:
        raise RuntimeError(f"{label}: Gravity Suit must be equipped at entry")
    if not ((session.state.speed_boosting or session.state.shinesparking) and _try_lava_dive_spark_boost(session, label)):
        hold_until(
            session, lambda s: s.samus_x <= 459 and s.samus_y == 651 and s.vertical_direction == 0,
            "LEFT", "B", timeout=520, reason=f"{label}_lava_steps",
        )
        hold(session, 1, "START", reason=f"{label}_pause")
        hold(session, 28, reason=f"{label}_pause_fade")
        hold(session, 1, "LEFT", "A", reason=f"{label}_launch")
        hold_until(session, lambda s: s.game_state == 0x0D, "A", reason=f"{label}_hold_launch")
        _toggle_lava_dive_gravity(session, carry_jump=True, label=label)
        for _ in range(180):
            st = check_alive_and_room(session, (ROOM_LAVA_DIVE,), label=label)
            if st.samus_x < 384 and st.samus_y <= 171 and st.vertical_direction == 0:
                break
            target_x = 398 if st.samus_y > 220 else 360
            hold(session, 1, *(("LEFT", "A") if st.samus_x > target_x else ("A",)), reason=f"{label}_rise")
        else:
            raise TimeoutError(f"{label}: Gravity Jump missed the upper shelf")
        hold(session, 1, "START", reason=f"{label}_pause_on_shelf")
        _toggle_lava_dive_gravity(session, carry_jump=False, label=label)
        hold_until(session, lambda s: s.game_state == 8, reason=f"{label}_unpause_on_shelf")
    st = session.state
    cap = 0x10002 + 2 * (6 * 64 + 1)
    hall_spec = BeamSpec(
        room=ROOM_LAVA_DIVE,
        guide=((st.samus_x, st.samus_y), (355, 171), (285, 150), (210, 155), (110, 155), (50, 130), (16, 128)),
        chords=with_pumps(("-", "L", "L+B", "A", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal="door", goal_x=(0, 36), goal_y=(90, 165),
        chunk=2, width=220, per_cell=26, tube=100.0, speed_weight=14.0,
        no_damage=True, max_frames=170, extra_frames=14, smooth=False,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 8, 180.0), (cap, 0x1000, 0, 240.0)),
    )
    try:
        return play_door_leg(session, (hall_spec,), ROOM_LN_ELEV, label=f"{label}_hall", keep=10)
    except (RuntimeError, TimeoutError):
        pass
    hold_until(session, lambda s: s.samus_x <= 310, "LEFT", "B", reason=f"{label}_shelf")
    hold_until(session, lambda s: s.samus_x <= 280, "LEFT", "B", "A", reason=f"{label}_shelf_step")
    hold_until(session, lambda s: s.samus_x <= 82, "LEFT", "B", reason=f"{label}_hallway")
    return beam_door_exit(session, ROOM_LN_ELEV, "LEFT", label=label, shoot_y=(96, 164), hop=True, allowed_rooms=(ROOM_LAVA_DIVE, ROOM_LN_ELEV))


def play_ln_elevator_down(session: ControllerSession) -> SuperMetroidState:
    """r248 (0xAF3F -> 0xB236): O(run_f) save/restore arm-pump board on LN elevator pad x=128 -> Main Hall."""
    return _arm_pump_board_elevator(
        session, ROOM_LN_ELEV, ROOM_MAIN_HALL, "LEFT", "RIGHT",
        label="ln_elevator_down", max_run=40, x_window=(106, 158), taps=(0, 1, 2),
    )


def play_prkd_main_hall_east(session: ControllerSession) -> SuperMetroidState:
    """Fast unlock + stutter shinespark (when E>=215) or full-Dash arm-pump beam over both hills."""
    from super_metroid.ram import ADDR_SPEED_COUNTER
    from super_metroid.routes.kpdr.norfair.lower_norfair_gauntlet import ROOM_FAST_PILLARS
    from super_metroid.routes.skills.shinespark import SPARK_POSES, short_charge_plan

    label, x0, use_spark = "prkd_main_hall_east", session.state.samus_x, session.state.health >= 215
    require_room(session, ROOM_MAIN_HALL, label)
    unlock_btns = ("RIGHT",) if use_spark else ("RIGHT", "B")
    for _ in range(620):
        st = hold(session, 1, *unlock_btns, reason=f"{label}_unlock")
        if st.samus_x > x0 and st.pose != 155: break
    ensure_beam_ready(session, label=label)
    env = getattr(session, "env", None)
    if use_spark and env is not None and hasattr(env, "em"):
        plan, snap, best_pre = short_charge_plan(stutter=True, store_on_last=True, direction="RIGHT"), env.em.get_state(), None
        def _fly_sp(s: ControllerSession, rf: int, hf: int) -> None:
            hold(s, rf, "RIGHT", "B", reason=f"{label}_sp_run")
            hold(s, hf, "RIGHT", "B", "A", reason=f"{label}_sp_hop")
            hold(s, 1, "L", reason=f"{label}_sp_unspin")
            hold(s, 1, "A", reason=f"{label}_sp_arm")
            for sf in range(150):
                if sf > 20 and s.state.pose not in SPARK_POSES and s.state.pose not in (0xC7, 0xC8): break
                hold(s, 1, "RIGHT", "A", reason=f"{label}_sp_fly")
        try:
            for pre in range(7):
                env.em.set_state(snap); p = RolloutSession(env)
                if pre: hold(p, pre, reason="pre")
                for btns in plan:
                    hold(p, 1, *btns, reason="sc")
                    if p.state.shinesparking or p.state.samus_x >= 1349: break
                if p.state.shinesparking: best_pre = pre; break
        finally: env.em.set_state(snap); env.data.update_ram()
        if best_pre is not None:
            if best_pre: hold(session, best_pre, reason=f"{label}_sc_pre")
            for btns in plan:
                hold(session, 1, *btns, reason=f"{label}_sc")
                if session.state.shinesparking: break
            snap_sp, best_sp = env.em.get_state(), None
            try:
                for run_f, hop_f in ((r, h) for r in (5, 6) for h in (6, 7, 8)):
                    env.em.set_state(snap_sp); p = RolloutSession(env)
                    _fly_sp(p, run_f, hop_f)
                    if p.state.samus_x >= 1965 and p.state.health >= 150:
                        for k in range(60):
                            st2 = p.state
                            if st2.room_id == ROOM_FAST_PILLARS or st2.game_state != 8 or st2.door_transition:
                                if best_sp is None or p.frame < best_sp[0]: best_sp = (p.frame, (run_f, hop_f))
                                break
                            hold(p, 1, "RIGHT", "B", *(("X",) if k % 2 == 0 else ()), reason="dr")
            finally: env.em.set_state(snap_sp); env.data.update_ram()
            if best_sp is not None:
                _fly_sp(session, *best_sp[1])
                for k in range(80):
                    st2 = check_alive_and_room(session, (ROOM_MAIN_HALL, ROOM_FAST_PILLARS), label=label)
                    if st2.room_id == ROOM_FAST_PILLARS or st2.game_state != 8 or st2.door_transition:
                        return wait_ordinary_room(session, ROOM_FAST_PILLARS, settle_frames=260, label=label)
                    hold(session, 1, "RIGHT", "B", *(("X",) if k % 2 == 0 else ()), reason=f"{label}_sp_door")
                return beam_door_exit(session, ROOM_FAST_PILLARS, "RIGHT", label=label, shoot_y=(590, 675), keep_y=650, allowed_rooms=(ROOM_MAIN_HALL, ROOM_FAST_PILLARS))
    for f in range(80):
        st = session.state
        if st.samus_x >= 1330: break
        hold(session, 1, "RIGHT", "B", *(("L",) if (f % 2 == 0 and st.vertical_direction == 0) else ()), reason=f"{label}_run")
    st, door_tile = session.state, 0x10002 + 2 * (38 * 128 + 126)
    chords = with_pumps(("-", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X"))
    spec = BeamSpec(
        room=ROOM_MAIN_HALL,
        guide=((st.samus_x, st.samus_y), (1410, 600), (1485, 570), (1570, 585), (1655, 635),
               (1720, 635), (1800, 575), (1880, 585), (1955, 645), (2025, 651)),
        chords=chords, goal="door", goal_x=(1990, 2048), goal_y=(590, 675),
        watch=((door_tile, 0x1000), (0x0CCE, 1), (0x0B42, 1), (0x0B46, 1), (ADDR_SPEED_COUNTER, 256)),
        reward=((door_tile, 0x1000, 0, 90.0), (0x0B42, 1, 2, 16.0)),
        chunk=3, width=220, per_cell=24, tube=135.0, speed_weight=14.0, no_damage=True, max_frames=340, smooth=True,
    )
    try: return play_door_leg(session, (spec,), ROOM_FAST_PILLARS, label=f"{label}_beam", keep=4)
    except (RuntimeError, TimeoutError): pass
    jump_frames = 0
    for frame in range(750):
        st = check_alive_and_room(session, (ROOM_MAIN_HALL,), label=label)
        if st.samus_x > 1950:
            return beam_door_exit(session, ROOM_FAST_PILLARS, "RIGHT", label=label, shoot_y=(590, 670), keep_y=650, allowed_rooms=(ROOM_MAIN_HALL, ROOM_FAST_PILLARS))
        obstacles = 1315 <= st.samus_x <= 1510 or 1668 <= st.samus_x <= 1910
        if not jump_frames and obstacles and st.vertical_direction == 0: jump_frames = 16
        keys = ("A",) if jump_frames else ()
        jump_frames = max(0, jump_frames - 1)
        hold(session, 1, "RIGHT", "B", *keys, *(("X",) if frame % 10 < 5 else ()), reason=label)
    raise TimeoutError(f"{label}: no east hatch at ({session.state.samus_x},{session.state.samus_y})")


def _hop_prkd_pillars(session: ControllerSession, x: int, y: int, *, label: str) -> None:
    """Traverse the exposed pillar bases with short running jumps."""
    from super_metroid.routes.kpdr.norfair.lower_norfair_gauntlet import ROOM_PILLAR_ROOM
    jumped = False
    for frame in range(770):
        st = check_alive_and_room(session, (ROOM_PILLAR_ROOM,), label=label)
        if st.samus_x >= x and st.samus_y <= y: return
        takeoff = st.vertical_direction == 0 and not jumped and (st.movement_type == 1 or frame % 12 == 10)
        jumped = st.vertical_direction == 1 or takeoff
        hold(session, 1, "RIGHT", "B", *(("A",) if jumped else ()), reason=label)
    raise TimeoutError(f"{label}: did not reach ({x}, {y})")


def _run_pillar_spark(sess: ControllerSession, jump_f: int, coast_f: int, spark_poses: set[int] | frozenset[int], label: str, *, check_height: bool = False) -> bool:
    hold_until(sess, lambda st: st.samus_x >= 90, "RIGHT", "B", timeout=40, reason=f"{label}_spark_run")
    hold(sess, jump_f, "RIGHT", "B", "A", reason=f"{label}_spark_hop")
    if coast_f: hold(sess, coast_f, "RIGHT", "B", reason=f"{label}_spark_coast")
    if check_height and (sess.state.samus_y > 130 or sess.state.samus_y < 55): return False
    hold(sess, 1, "L", reason=f"{label}_break_spin")
    hold(sess, 1, "A", reason=f"{label}_spark_arm")
    for f in range(135):
        hold(sess, 1, "RIGHT", "A", reason=f"{label}_spark_fly")
        if f > 20 and sess.state.pose not in spark_poses: break
    return True


def play_prkd_pillar_room(session: ControllerSession) -> SuperMetroidState:
    """Cross Pillar Room via midair horizontal shinespark (0 PB) if charged, else two midair Power Bombs."""
    from super_metroid.routes.kpdr.norfair.lower_norfair_gauntlet import ROOM_PILLAR_ROOM, ROOM_WORST_ROOM
    from super_metroid.routes.skills.shinespark import SPARK_POSES

    label = "prkd_pillar_room"
    require_room(session, ROOM_PILLAR_ROOM, label)
    ensure_beam_ready(session, label=label)

    if session.state.shinesparking and session.state.health >= 95:
        env = session.env
        snap, best_plan, best_key = env.em.get_state(), None, (-1, -99999)
        try:
            for jump_f, coast_f in ((j, c) for j in (8, 10, 12, 6) for c in (24, 18, 12, 6, 0)):
                env.em.set_state(snap); p = RolloutSession(env)
                if not _run_pillar_spark(p, jump_f, coast_f, SPARK_POSES, label, check_height=True): continue
                if p.state.samus_x >= 920 and p.state.health > 0 and (p.state.health, -p.frame) > best_key:
                    best_key, best_plan = (p.state.health, -p.frame), (jump_f, coast_f)
        finally: env.em.set_state(snap)
        if best_plan is not None:
            _run_pillar_spark(session, best_plan[0], best_plan[1], SPARK_POSES, label)
            return beam_door_exit(session, ROOM_WORST_ROOM, "RIGHT", label=label, shoot_y=(70, 164), hop=True, allowed_rooms=(ROOM_PILLAR_ROOM, ROOM_WORST_ROOM))
    if session.state.power_bombs < 2: raise RuntimeError(f"{label}: need two Power Bombs")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb1")
    hold_until(session, lambda s: s.samus_x >= 90, "RIGHT", "B", reason=f"{label}_runup")
    hold_until(session, lambda s: s.samus_x >= 216, "RIGHT", "B", "A", reason=f"{label}_first_wall")
    place_power_bomb(session, label=f"{label}_first_pb")
    hold_until(session, lambda s: s.samus_x <= 145, "LEFT", "B", reason=f"{label}_retreat")
    stand_fully(session, label=f"{label}_stand")
    hold_until(session, lambda s: read_room_tile_type(session.env, 7, 29) == 0, timeout=150, reason=f"{label}_first_blast")
    def _finish(sess: ControllerSession, wait_f: int) -> SuperMetroidState:
        if wait_f: hold(sess, wait_f, reason=f"{label}_hop_sync")
        _hop_prkd_pillars(sess, 458, 134, label=f"{label}_to_fourth_base")
        hold_until(sess, lambda s: s.samus_x >= 488, "RIGHT", "B", reason=f"{label}_second_runup")
        fast_select_weapon(sess, 3, label=f"{label}_sel_pb2")
        hold_until(sess, lambda s: s.samus_x >= 550, "RIGHT", "B", "A", reason=f"{label}_second_wall")
        place_power_bomb(sess, label=f"{label}_second_pb")
        hold(sess, 1, "UP", reason=f"{label}_unmorph")
        hold_until(sess, lambda s: not is_morph(s.pose), "UP", timeout=28, reason=f"{label}_unmorph")
        ensure_beam_ready(sess, label=label)
        _hop_prkd_pillars(sess, 934, 210, label=f"{label}_to_hatch")
        return beam_door_exit(sess, ROOM_WORST_ROOM, "RIGHT", label=label, shoot_y=(70, 164), hop=True, allowed_rooms=(ROOM_PILLAR_ROOM, ROOM_WORST_ROOM))
    env = session.env
    snap, best_wait, best_key = env.em.get_state(), 0, (-1, -99999)
    try:
        for d in (0, 2, 4, 6, 8, 10, 12, 16, 20):
            env.em.set_state(snap); probe = RolloutSession(env)
            try: st = _finish(probe, d)
            except (RuntimeError, TimeoutError): continue
            if (st.health, -probe.frame) > best_key: best_key, best_wait = (st.health, -probe.frame), d
    finally: env.em.set_state(snap)
    if best_wait: print(f"[{label}] search wait {best_wait}f before pillar hops (beats acid drop: E={best_key[0]})", flush=True)
    return _finish(session, best_wait)


def _play_main_hall_west_core(session: ControllerSession, *, runup: int, label: str) -> SuperMetroidState:
    if runup > 0:
        for _ in range(runup):
            if session.state.samus_x <= 990 or session.state.samus_y > 655: break
            hold(session, 1, "LEFT", "B", reason=f"{label}_runup")
    else: hold(session, 3, "LEFT", reason=f"{label}_step_off")
    _glide(session, target_x=56, cruise_y=624, done=lambda s: s.samus_x <= 84 or s.room_id == ROOM_ACID_STATUE or s.door_transition != 0, label=f"{label}_glide", hop=10, timeout=950)
    return beam_door_exit(session, ROOM_ACID_STATUE, "LEFT", label=label, shoot_y=(608, 668), keep_y=632, allowed_rooms=(ROOM_MAIN_HALL, ROOM_ACID_STATUE))


def play_main_hall_west(session: ControllerSession) -> SuperMetroidState:
    """r249 (0xB236 -> 0xB1E5): wait LN elevator arrival, race run-up length, glide west to Acid Statue."""
    label, best_runup = "main_hall_west", 0
    require_room(session, ROOM_MAIN_HALL, label)
    wait_elevator_arrival(session, ROOM_MAIN_HALL, label=f"{label}_arr", timeout=620)
    ensure_beam_ready(session, label=label)
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        snap, e0, best_score = env.em.get_state(), session.state.health, (9, 999999)
        try:
            for runup in (50, 44, 38, 32, 24, 0):
                env.em.set_state(snap); p = RolloutSession(env)
                try:
                    st = _play_main_hall_west_core(p, runup=runup, label=label)
                    score = (0 if st.health >= e0 - 30 else 1, p.frame)
                    if score < best_score: best_score, best_runup = score, runup
                except (RuntimeError, TimeoutError): pass
        finally: env.em.set_state(snap)
    return _play_main_hall_west_core(session, runup=best_runup, label=label)


def play_acid_statue_1pb(session: ControllerSession) -> SuperMetroidState:
    """r250 (0xB1E5 -> 0xB283): 1 mandatory PB for Chozo + acid lowering, then normal bombs at r40..41 (saves 1 PB!)."""
    label = "acid_statue_1pb"
    require_room(session, ROOM_ACID_STATUE, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for Chozo PB blocks")
    ensure_beam_ready(session, label=label)
    env = session.env
    _glide(session, 100, 138, lambda s: s.samus_x <= 110, label=f"{label}_to_chozo", hop=10, timeout=360)
    if read_room_tile_type(env, 8, 5) != 0:
        for _ in range(90):
            st = session.state
            if st.samus_x <= 108 and st.vertical_direction == 0: break
            hold(session, 1, *moonwalk_steer(st, 96, tol=6, dash=False), reason=f"{label}_c_pos")
        place_power_bomb(session, label=f"{label}_pb1")
        for _ in range(180):
            if read_room_tile_type(env, 8, 5) == 0 and read_room_tile_type(env, 6, 4) == 0: break
            hold(session, 1, reason=f"{label}_pb1_wait")
    stand_fully(session, label=f"{label}_to_hands_s")
    if session.state.samus_y > 195:
        fly_gates(session, [(168, 108), (76, 108)], label=f"{label}_hands_up", fall_speed=2, x_tol=8, timeout=280, allowed_rooms=(ROOM_ACID_STATUE,))
    else:
        for _ in range(40):
            if session.state.vertical_direction == 0: break
            hold(session, 1, reason=f"{label}_hland")
        for f in range(90):
            st = session.state
            if st.samus_y <= 116 and st.samus_x <= 86: break
            if st.vertical_direction == 0 and f > 0:
                hold(session, 1, "LEFT", reason=f"{label}_hrel")
                continue
            keys = ("LEFT", "A") if st.samus_x > 76 else (("RIGHT", "A") if st.samus_x < 70 else ("A",))
            hold(session, 1, *keys, reason=f"{label}_hjump")
    morph_pose_confirmed(session, label=f"{label}_hands_m")
    if session.state.samus_y > 145:
        stand_fully(session, label=f"{label}_hands_rec_s")
        fly_gates(session, [(168, 108), (76, 108)], label=f"{label}_hands_rec", fall_speed=2, x_tol=8, timeout=280, allowed_rooms=(ROOM_ACID_STATUE,))
        morph_pose_confirmed(session, label=f"{label}_hands_rec_m")
    for _ in range(120):
        st = session.state
        if 73 <= st.samus_x <= 78 and st.vertical_direction == 0 and st.samus_y <= 145: break
        hold(session, 1, "LEFT" if st.samus_x > 76 else "RIGHT", reason=f"{label}_hands_roll")
    if session.state.pose in (0x1F, 0x41): hold(session, 1, "RIGHT", reason=f"{label}_hands_face_r")
    hold(session, 4, reason=f"{label}_hands_settle")
    for _ in range(1100):
        if read_room_tile_type(env, 29, 12) == 0 and read_wram_u16(env, _ADDR_FX_TARGET_Y) >= 700: break
        hold(session, 1, reason=f"{label}_acid_wait")
    else:
        raise TimeoutError(f"{label}: Chozo acid did not lower (fx_ty={read_wram_u16(env, _ADDR_FX_TARGET_Y)}) at ({session.state.samus_x},{session.state.samus_y})")
    hold(session, 40, "RIGHT", reason=f"{label}_leave_hands")
    stand_fully(session, label=f"{label}_unm")
    for _ in range(360):
        st = check_alive_and_room(session, (ROOM_ACID_STATUE,), label=label)
        if st.samus_y >= 565: break
        hold(session, 1, *moonwalk_steer(st, 200 if st.samus_y >= 340 else 216, tol=4, dash=True), reason=f"{label}_chute")
    if session.state.power_bombs >= 3:
        for _ in range(60):
            st = session.state
            if abs(st.samus_x - 118) <= 8 and st.vertical_direction == 0: break
            hold(session, 1, *moonwalk_steer(st, 118, tol=6, dash=True), reason=f"{label}_b0_pos")
        place_power_bomb(session, label=f"{label}_pb2")
        for _ in range(160):
            st = session.state
            if st.samus_y >= 660 and read_room_tile_type(env, 41, 10) == 0: break
            hold(session, 1, *(("LEFT",) if st.samus_x > 122 else (("RIGHT",) if st.samus_x < 114 else ())), reason=f"{label}_pb2_wait")
        for _ in range(120):
            if session.state.samus_x >= 224: break
            hold(session, 1, "RIGHT", reason=f"{label}_pb2_roll")
    else:
        morph_pose_confirmed(session, label=f"{label}_b0_m")
        if session.state.selected_item != 0: fast_select_weapon(session, 0, label=f"{label}_b0_beam")
        for f in range(360):
            st = session.state
            if st.samus_y >= 660: break
            if abs(st.samus_x - 118) > 5: hold(session, 1, "LEFT" if st.samus_x > 118 else "RIGHT", reason=f"{label}_b0_pos")
            else: hold(session, 1, *(("X",) if f % 44 == 0 else ()), reason=f"{label}_b0_bomb")
        _morph_bomb_through(session, tile_row=41, tile_col=10, approach_x=152, direction="RIGHT", pass_x=224, label=f"{label}_b2")
    stand_fully(session, label=f"{label}_exit_stand")
    ensure_beam_ready(session, label=label)
    _glide(session, target_x=712, cruise_y=624, done=lambda s: s.samus_x >= 690 or s.room_id == ROOM_GOLDEN_TORIZO or s.door_transition != 0, label=f"{label}_east", hop=10, timeout=520)
    return beam_door_exit(session, ROOM_GOLDEN_TORIZO, "RIGHT", label=label, shoot_y=(608, 668), keep_y=632, allowed_rooms=(ROOM_ACID_STATUE, ROOM_GOLDEN_TORIZO))


# --- Post-Golden-Torizo: Screw Attack, GT Supers, Recharge (r252-r257) ---

def play_screw_attack_pickup_and_exit(session: ControllerSession) -> SuperMetroidState:
    """r252+253 collapsed (0xB6C1 -> 0xB283): grab Screw Attack, wait fanfare, exit west to GT room."""
    label = "screw_attack_pickup"
    require_room(session, ROOM_SCREW_ATTACK, label); ensure_beam_ready(session, label=label)
    for _ in range(180):
        st = session.state
        if st.collected_items & ITEM_SCREW_ATTACK: break
        if st.vertical_direction == 0 and not st.facing_right: hold(session, 1, "RIGHT", reason=f"{label}_turn"); continue
        jump = st.samus_x >= 145 and (st.vertical_direction == 0 or (st.vertical_direction == 1 and st.samus_y > 626))
        hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=f"{label}_grab")
    else: raise TimeoutError(f"{label}: did not collect Screw Attack at ({session.state.samus_x},{session.state.samus_y})")
    _wait_fanfare_move(session, "LEFT", label=label, min_wait=330, max_wait=460)
    return beam_door_exit(session, ROOM_GOLDEN_TORIZO, "LEFT", label=label, shoot_y=(608, 672), keep_y=646, allowed_rooms=(ROOM_SCREW_ATTACK, ROOM_GOLDEN_TORIZO))

def play_gt_supers_pickup(session: ControllerSession) -> SuperMetroidState:
    """r254 (0xB283 -> 0xB6C1): Space Jump + Screw Attack up right ceiling to r8 c21 GT Supers (maxS=10), exit east."""
    label, max_s0 = "gt_supers_pickup", session.state.max_super_missiles
    require_room(session, ROOM_GOLDEN_TORIZO, label); ensure_beam_ready(session, label=label)
    fly_gates(session, [(430, 210), (416, 155), (416, 118), (372, 118)], label=f"{label}_up", fall_speed=2, x_tol=12, timeout=380, allowed_rooms=(ROOM_GOLDEN_TORIZO,), stop_when=lambda s: s.max_super_missiles > max_s0)
    for f in range(140):
        if session.state.max_super_missiles > max_s0: break
        st = session.state
        if st.samus_y > 146: fly_gates(session, [(376, 118)], label=f"{label}_reup", fall_speed=2, x_tol=10, timeout=140, allowed_rooms=(ROOM_GOLDEN_TORIZO,)); continue
        if st.vertical_direction == 0 and not st.facing_left: hold(session, 1, "LEFT", reason=f"{label}_face"); continue
        if f % 18 < 6: hold(session, 1, "LEFT", "B", "A", reason=f"{label}_jtouch")
        elif f % 18 in (8, 12): hold(session, 1, "LEFT", "X", reason=f"{label}_shot")
        else: hold(session, 1, "LEFT", reason=f"{label}_push")
    if session.state.max_super_missiles <= max_s0: raise RuntimeError(f"{label}: did not collect GT Supers at ({session.state.samus_x},{session.state.samus_y})")
    _wait_fanfare_move(session, "RIGHT", label=label, min_wait=330, max_wait=460)
    for _ in range(180):
        st = session.state
        if st.samus_y >= 380 and st.vertical_direction == 0: break
        hold(session, 1, *moonwalk_steer(st, 420 if st.samus_y < 190 else 448, tol=6, dash=True), reason=f"{label}_drop")
    return beam_door_exit(session, ROOM_SCREW_ATTACK, "RIGHT", label=label, shoot_y=(352, 412), allowed_rooms=(ROOM_GOLDEN_TORIZO, ROOM_SCREW_ATTACK))

def _screw_attack_climb(session: ControllerSession, target_room: int, y: int, shoot_y: tuple[int, int], keep_y: int, label: str) -> SuperMetroidState:
    require_room(session, ROOM_SCREW_ATTACK, label); ensure_beam_ready(session, label=label)
    fly_gates(session, [(128, y), (190, y)], label=f"{label}_up", fall_speed=1, x_tol=10, allowed_rooms=(ROOM_SCREW_ATTACK,))
    return beam_door_exit(session, target_room, "RIGHT", label=label, shoot_y=shoot_y, keep_y=keep_y, allowed_rooms=(ROOM_SCREW_ATTACK, target_room))

def play_screw_attack_to_recharge(session: ControllerSession) -> SuperMetroidState:
    """r255 (0xB6C1 -> 0xB305): Screw Attack Space Jump through r34 ceiling to middle-east Recharge door."""
    return _screw_attack_climb(session, ROOM_GT_RECHARGE, 388, (352, 412), 388, "screw_to_recharge")

def play_gt_recharge_roundtrip(session: ControllerSession) -> SuperMetroidState:
    """r256 (0xB305 -> 0xB6C1): refill health at GT Energy Recharge station and exit west."""
    label = "gt_recharge"
    require_room(session, ROOM_GT_RECHARGE, label); ensure_beam_ready(session, label=label)
    for _ in range(200):
        st = session.state
        if st.health >= st.max_health: break
        if abs(st.samus_x - 128) > 3: hold(session, 1, *moonwalk_steer(st, 128, tol=3, dash=abs(128 - st.samus_x) > 16), reason=f"{label}_pad")
        else: hold(session, 1, reason=f"{label}_fill")
    x0 = session.state.samus_x
    for _ in range(260):
        st = hold(session, 1, "LEFT", reason=f"{label}_unlock")
        if abs(st.samus_x - x0) >= 2: break
    return beam_door_exit(session, ROOM_SCREW_ATTACK, "LEFT", label=label, shoot_y=(96, 152), keep_y=136, allowed_rooms=(ROOM_GT_RECHARGE, ROOM_SCREW_ATTACK))

def play_screw_attack_to_fast_ripper(session: ControllerSession) -> SuperMetroidState:
    """r257 (0xB6C1 -> 0xB2DA): Screw Attack Space Jump up through r10 ceiling to top-east Fast Ripper door."""
    return _screw_attack_climb(session, ROOM_FAST_RIPPER, 128, (96, 152), 132, "screw_to_fast_ripper")


__all__ = [
    "ROOM_ACID_STATUE", "ROOM_FAST_RIPPER", "ROOM_GOLDEN_TORIZO", "ROOM_GT_RECHARGE", "ROOM_KRONIC", "ROOM_LAVA_DIVE",
    "ROOM_LN_ELEV", "ROOM_MAGDOLLITE", "ROOM_MAIN_HALL", "ROOM_PURPLE_SHAFT", "ROOM_SCREW_ATTACK",
    "play_acid_statue_1pb", "play_bubble_bottom_drop", "play_frog_save_east", "play_frog_speedway_east",
    "play_gt_recharge_roundtrip", "play_gt_supers_pickup", "play_kronic_boost_direct", "play_lava_dive_direct",
    "play_prkd_lava_dive", "play_ln_elevator_down", "play_magdollite_direct", "play_main_hall_west",
    "play_purple_shaft_return", "play_screw_attack_pickup_and_exit", "play_screw_attack_to_fast_ripper",
    "play_screw_attack_to_recharge", "play_un_farm_east", "play_warehouse_down_to_business",
]
