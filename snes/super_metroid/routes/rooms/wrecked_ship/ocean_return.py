"""Gravity Suit back to Red Brinstar (rows 150-154) as searched legs.

Replaces the human tape slices from West Ocean to the Caterpillar Room's Hellway
door. Each leg searches from its live snapshot
(:mod:`~super_metroid.routes.skills.beam`); only room geometry is fixed here.
Nothing writes RAM.
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    MORPH_POSES,
    hold,
    require_room,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_CATERPILLAR,
    ROOM_CRATERIA_KIHUNTER,
    ROOM_HELLWAY,
    ROOM_RED_BRINSTAR_ELEVATOR,
    ROOM_WEST_OCEAN,
)
from super_metroid.routes.economy import (
    R66_KIHUNTER_DIRECT_HP,
    R66_KIHUNTER_DIRECT_PB,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    beam_search,
    play_beam,
    play_door_leg,
    smooth_actions,
    with_pumps,
)

ROOM_MOAT = 0x95FF
ROOM_KIHUNTER = ROOM_CRATERIA_KIHUNTER
ROOM_ELEVATOR = ROOM_RED_BRINSTAR_ELEVATOR
_DOOR_SETTLE = 340
_ITEM_POWER_BOMB = 3
_ELEVATOR_STATUS = 0x0E18
_ELEVATOR_POSE = 155
_PARKED_Y = 650  # the Caterpillar elevator stops a little below this
_STANDING_POSES = frozenset({1, 2})
_PAD_X, _PAD_REACH = 128, 18
_AT_REST = 3  # standing frames before the elevator accepts the press
_POWER_BOMB_RADIUS = 0x0CEA
_POWER_BOMB_FUSE = 0x0C86
# Speed Booster and Gravity: dash works in the water; Down morphs or aims down.
_WEST = ("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "D", "L+X", "L+A+X", "L+B+X", "X")


def _word(width: int, col: int, row: int) -> int:
    """Level-data word of one block; its high nibble reads 0 once it is air."""
    return 0x10002 + 2 * (row * width + col)


def _enter(session: ControllerSession, room: int, label: str) -> None:
    require_room(session, room, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")


def _select_running(session: ControllerSession, item: int, direction: str, label: str) -> None:
    """Tap Select on alternate frames, without giving up the run, until ``item`` is chosen."""
    for frame in range(24):
        if session.state.selected_item == item:
            return
        hold(session, 1, direction, "B", *(("SELECT",) if frame % 2 == 0 else ()), reason=label)
    raise RuntimeError(f"{label}: could not select item {item}: {session.state}")


def _lay_power_bomb(session: ControllerSession, label: str) -> None:
    """Morph where Samus is (in mid-air too) and lay one Power Bomb."""
    bombs = session.state.power_bombs
    if bombs < 1:
        raise RuntimeError(f"{label}: the hatch needs one Power Bomb")
    for frame in range(24):
        if session.state.pose in MORPH_POSES:
            break
        hold(session, 1, *(() if frame % 3 == 2 else ("DOWN",)), reason=f"{label}_morph")
    else:
        raise RuntimeError(f"{label}: never morphed: {session.state}")
    for frame in range(24):
        if session.state.selected_item == _ITEM_POWER_BOMB:
            break
        hold(session, 1, *(("SELECT",) if frame % 2 == 0 else ()), reason=f"{label}_select")
    for frame in range(24):
        if session.state.power_bombs < bombs:
            return
        hold(session, 1, *(("X",) if frame % 3 == 0 else ()), reason=f"{label}_lay")
    raise RuntimeError(f"{label}: the Power Bomb was not laid: {session.state}")


def _runs_west(session: ControllerSession) -> bool:
    """Whether Samus makes ground west from the settle: a hatch can close on her."""
    start = session.state.samus_x
    for _ in range(24):
        state = hold(session, 1, "LEFT", "B", reason="door_leg_ready")
    return state.samus_x <= start - 16


# ------------------------------------------------------- West Ocean (row 150)
_OCEAN_DOOR = dict(
    room=ROOM_WEST_OCEAN, chords=_WEST, goal="door", goal_x=(-10, 30), goal_y=(1100, 1200),
    chunk=4, width=300, per_cell=24, tube=120.0, energy_weight=8.0, max_damage=40,
    max_frames=1100, smooth=True,
)
# High past the two pillars' feet, or along the sea floor like the human line.
OCEAN_WEST = (
    BeamSpec(guide=((1496, 907), (1420, 940), (1330, 1090), (1200, 1150), (1050, 1150), (880, 1140),
                    (720, 1150), (560, 1170), (400, 1200), (250, 1180), (120, 1165), (20, 1163)),
             **_OCEAN_DOOR),
    BeamSpec(guide=((1496, 907), (1420, 940), (1370, 1100), (1300, 1360), (1190, 1450), (1000, 1455),
                    (800, 1450), (680, 1440), (640, 1360), (520, 1270), (380, 1200), (220, 1180),
                    (20, 1163)),
             **_OCEAN_DOOR),
)


OCEAN_WEST_FAST = (
    replace(
        OCEAN_WEST[0],
        chords=with_pumps(_WEST),
        chunk=3,
        width=320,
        per_cell=32,
        speed_weight=4.0,
        max_frames=700,
        extra_frames=8,
        smooth=False,
    ),
)


def play_west_ocean_to_moat(session: ControllerSession) -> SuperMetroidState:
    """Row 150: from the Gravity Suit door down and across to the Moat."""
    label = "ocean_return"
    _enter(session, ROOM_WEST_OCEAN, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    try:
        return play_door_leg(session, OCEAN_WEST_FAST, ROOM_MOAT, label=f"{label}_fast",
                             settle_frames=_DOOR_SETTLE, ready=_runs_west)
    except TimeoutError:
        return play_door_leg(session, OCEAN_WEST, ROOM_MOAT, label=label,
                             settle_frames=_DOOR_SETTLE, ready=_runs_west)


# ------------------------------------------------------------ Moat (row 151)
# Over the Missile pedestal (touching the item costs its message box), down into
# the west half and up the wall. A long jump straight to the west ledge settles
# later (440f against 265f to the hatch).
MOAT_WEST = (
    BeamSpec(
        room=ROOM_MOAT,
        guide=((472, 139), (360, 100), (232, 90), (170, 180), (150, 300), (130, 330), (100, 260),
               (80, 200), (45, 139), (20, 139)),
        chords=_WEST, goal="door", goal_x=(-10, 30), goal_y=(90, 175), chunk=3, width=400,
        per_cell=40, tube=90.0, max_frames=700, extra_frames=15, smooth=True,
    ),
)
_MOAT_CLIMB_CHORDS = (
    "-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "L+X", "L+B+X", "L+A+X", "L+A+B+X",
)


def _probe_moat_jump(start: bytes) -> tuple[int, int, int, int, int] | None:
    """Probe the fastest east-ledge run-up + spin-jump across the Moat on a scratch core.

    Returns ``(rb, rf, air_f, land_x, land_y)`` where ``rb`` is optional step-back RIGHT+B
    frames (only when direct run-up cannot clear the center pillar), ``rf`` is LEFT+B run
    frames before takeoff, and ``air_f`` is LEFT+A+B spin frames to first landing.
    """
    from retro_harness.actions import snes_action
    from super_metroid.dev import common

    act_rb = snes_action("RIGHT", "B")
    act_lb = snes_action("LEFT", "B")
    act_lab = snes_action("LEFT", "A", "B")
    env = common.make_search_env(skip_dsp=True)
    try:
        def _scan(rb_list: tuple[int, ...]) -> tuple[int, int, int, int, int] | None:
            best_key: tuple[int, int, int] | None = None
            best_plan: tuple[int, int, int, int, int] | None = None
            for rb in rb_list:
                env.em.set_state(start)
                for _ in range(rb):
                    env.em.set_button_mask(act_rb, 0)
                    env.em.step()
                # Walk LEFT+B to collect takeoff candidates near the east ledge edge (x=416..436).
                edge_snaps: list[tuple[int, bytes]] = []
                for rf in range(1, 40):
                    env.em.set_button_mask(act_lb, 0)
                    env.em.step()
                    r = env.get_ram()
                    x = int(r[0xAF6]) | (int(r[0xAF7]) << 8)
                    y = int(r[0xAFA]) | (int(r[0xAFB]) << 8)
                    if y > 139:
                        break
                    if 415 <= x <= 436:
                        edge_snaps.append((rf, env.em.get_state()))
                for rf, snap in edge_snaps:
                    env.em.set_state(snap)
                    for j in range(1, 120):
                        env.em.set_button_mask(act_lab, 0)
                        env.em.step()
                        r = env.get_ram()
                        x = int(r[0xAF6]) | (int(r[0xAF7]) << 8)
                        y = int(r[0xAFA]) | (int(r[0xAFB]) << 8)
                        vd = int(r[0xB36])
                        if vd == 0 and x < 350:
                            # Tier 0: flew straight over center pillar to west slope (x < 180)
                            # Tier 1: landed cleanly on center pillar top (218 <= x <= 246, y <= 145)
                            if x < 180 and y <= 320:
                                key = (0, rb + rf + j + (y - 139) // 3, y)
                            elif 218 <= x <= 246 and y <= 145:
                                key = (1, rb + rf + j, x)
                            else:
                                break
                            if best_key is None or key < best_key:
                                best_key = key
                                best_plan = (rb, rf, j, x, y)
                            break
                        if y > 220 and x > 200:
                            break
            return best_plan

        hit = _scan((0,))
        if hit is not None:
            return hit
        return _scan((8, 16, 22, 28))
    finally:
        env.close()


def play_moat_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Row 151: west over the Moat via fast probed takeoff + west-slope climb."""
    label = "moat_return"
    _enter(session, ROOM_MOAT, label)
    env = getattr(session, "env", None)
    if env is not None:
        plan = _probe_moat_jump(env.em.get_state())
        if plan is not None:
            rb, rf, air_f, land_x, land_y = plan
            if rb:
                hold(session, rb, "RIGHT", "B", reason=f"{label}_runup")
            hold(session, rf, "LEFT", "B", reason=f"{label}_ledge")
            # Release A on the last 2 air frames so Samus can re-jump immediately on landing.
            hold(session, max(1, air_f - 2), "LEFT", "A", "B", reason=f"{label}_jump1")
            hold(session, min(2, air_f), "LEFT", "B", reason=f"{label}_land1")
            if session.state.samus_x > 200:
                # Landed on the center pillar: dash to its west edge and jump to the west slope.
                for _ in range(18):
                    st = session.state
                    if st.samus_x <= 224 or st.vertical_direction != 0:
                        break
                    hold(session, 1, "LEFT", "B", reason=f"{label}_pillar")
                for j in range(95):
                    st = session.state
                    if j > 15 and st.vertical_direction == 0 and st.samus_x < 180:
                        break
                    hold(session, 1, "LEFT", "A", "B", reason=f"{label}_jump2")
            here = (session.state.samus_x, session.state.samus_y)
            climb = BeamSpec(
                room=ROOM_MOAT,
                guide=(here, (96, min(here[1], 220)), (76, 172), (50, 139), (20, 139)),
                chords=_MOAT_CLIMB_CHORDS,
                goal="door", goal_x=(-10, 30), goal_y=(90, 175),
                chunk=2, width=240, per_cell=48, tube=110.0, speed_weight=4.0, lookahead_segs=2,
                max_frames=160, extra_frames=6, smooth=False,
            )
            try:
                return play_door_leg(session, (climb,), ROOM_KIHUNTER, label=f"{label}_climb",
                                     settle_frames=_DOOR_SETTLE, ready=_runs_west)
            except TimeoutError:
                pass
    return play_door_leg(session, MOAT_WEST, ROOM_KIHUNTER, label=label,
                         settle_frames=_DOOR_SETTLE, ready=_runs_west)


# ----------------------------------------------- Crateria Kihunter (row 152)
_KIHUNTER_WIDTH = 48
# The two-by-two shot block in the floor over the shaft, and the yellow cap of
# the elevator hatch at the bottom.
_SHAFT_BLOCK = _word(_KIHUNTER_WIDTH, 23, 13)
_SHAFT_CAP = _word(_KIHUNTER_WIDTH, 22, 45)
KIHUNTER_TO_SHAFT = BeamSpec(
    room=ROOM_KIHUNTER, guide=((728, 139), (620, 165), (500, 180), (420, 175), (384, 160), (376, 230), (376, 290)),
    chords=_WEST + ("D+X", "A+D+X", "L+A+D+X"), goal_x=(340, 420), goal_y=(262, 330),
    chunk=3, width=300, per_cell=40, tube=60.0, max_frames=500, energy_weight=10.0,
    watch=((_SHAFT_BLOCK, 0x1000),), reward=((_SHAFT_BLOCK, 0x1000, 0, 60.0),), smooth=True,
)
# Down to where a Power Bomb still reaches the elevator hatch: the blast opens it
# from about 180 px above and not from 256.
KIHUNTER_DESCENT = BeamSpec(
    room=ROOM_KIHUNTER, guide=((376, 290), (340, 330), (360, 420), (330, 500), (400, 560), (390, 580)),
    chords=("-", "L", "R", "L+A", "R+A", "L+B", "R+B", "D", "A"), goal_x=(340, 420), goal_y=(560, 620),
    chunk=3, width=200, per_cell=40, tube=80.0, max_frames=240, energy_weight=10.0, smooth=True,
)
KIHUNTER_HATCH = BeamSpec(
    room=ROOM_KIHUNTER, guide=((380, 500), (350, 560), (360, 640), (376, 690), (376, 750)),
    chords=("-", "L", "R", "A", "L+A", "R+A", "D", "U", "L+B", "R+B"), goal="door",
    goal_x=(340, 420), goal_y=(690, 780), chunk=3, width=250, per_cell=40, tube=90.0, max_frames=420,
    energy_weight=6.0, watch=((_POWER_BOMB_RADIUS, 0x800), (_SHAFT_CAP, 0x1000), (_POWER_BOMB_FUSE, 8)),
    reward=((_SHAFT_CAP, 0x1000, 0, 80.0),), smooth=True,
)


def play_kihunter_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """Row 152: shoot into the shaft, lay a Power Bomb falling, drop out the bottom."""
    label = "kihunter_return"
    _enter(session, ROOM_KIHUNTER, label)
    _select_running(session, _ITEM_POWER_BOMB, "LEFT", label)
    play_beam(session, KIHUNTER_TO_SHAFT, label=f"{label}_shaft")
    play_beam(session, KIHUNTER_DESCENT, label=f"{label}_descent")
    _lay_power_bomb(session, label)
    play_beam(session, KIHUNTER_HATCH, label=f"{label}_hatch")
    return wait_ordinary_room(session, ROOM_ELEVATOR, settle_frames=_DOOR_SETTLE, label=label)


# PRKD reaches the Maridia Tube and Business Center needing two more Power Bombs than
# it carries. The hatch bomb's blast kills both shaft crabs (0xD77F, 200 HP, drop
# weights [1, 100, 0, 0, 0, 154]: mostly Power Bombs) about 105f after the lay, and
# their drops wait above the hatch. Take both, then the hatch.
_POWER_BOMBS = 0x09CE
_DROP_SLOTS = 18
_PB_DROP_LIST = (0xEDEB, 0xEDFF)  # pickup instruction lists of a Power Bomb drop
# A pickup appears about 30f after its crab's death blast, and the roll depends on the
# path Samus takes meanwhile. Up to the upper crab's ledge first (its drop is then a Power
# Bomb), then down to whatever Power Bomb the lower crab left, never touching a crab (it
# hits for 30). The counts are the goals.
KIHUNTER_UPPER_DROP = BeamSpec(
    room=ROOM_KIHUNTER, guide=((389, 563), (410, 520), (430, 465)),
    chords=("-", "L", "R", "L+A", "R+A", "A", "L+B", "R+B", "U", "D"),
    goal_x=(370, 470), goal_y=(420, 500), chunk=3, width=300, per_cell=40, tube=90.0,
    max_frames=420, no_damage=True, smooth=True,
)
KIHUNTER_LOWER_DROP = replace(KIHUNTER_UPPER_DROP, goal_x=(0, 800), goal_y=(0, 800), max_frames=300)


def _power_bomb_drops(session: ControllerSession) -> list[tuple[int, int]]:
    """Power Bomb pickups lying in the room. Enemy drops are $F345, not $F337."""
    ram = session.env.data.memory.blocks[0x7E0000]

    def u16(addr: int) -> int:
        return int(ram[addr]) | int(ram[addr + 1]) << 8

    drops = [
        (u16(0x1A4B + 2 * slot), u16(0x1A93 + 2 * slot)) for slot in range(_DROP_SLOTS)
        if u16(0x1997 + 2 * slot) in (0xF337, 0xF345)
        and _PB_DROP_LIST[0] <= u16(0x1B47 + 2 * slot) < _PB_DROP_LIST[1]
    ]
    return drops


_KIHUNTER_SHAFT_FAST = BeamSpec(
    room=ROOM_KIHUNTER,
    guide=((728, 139), (600, 155), (485, 170), (384, 175), (376, 225), (360, 265)),
    chords=with_pumps(("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "L+X", "L+A+X", "L+B+X",
                       "L+A+B+X", "X", "D+X", "A+D+X", "L+A+D+X", "l+L+B+X", "l+L+A+B+X")),
    goal_x=(325, 405), goal_y=(225, 290),
    chunk=2, width=280, per_cell=36, tube=84.0, speed_weight=10.0, lookahead_segs=2,
    max_frames=190, extra_frames=4, no_damage=True,
    watch=((_SHAFT_BLOCK, 0x1000),), reward=((_SHAFT_BLOCK, 0x1000, 0, 160.0),),
    smooth=False,
)
_KIHUNTER_DESCENT_FAST = BeamSpec(
    room=ROOM_KIHUNTER,
    guide=((376, 240), (344, 325), (376, 415), (358, 485), (400, 545)),
    chords=("-", "L", "R", "L+B", "R+B", "D", "D+L", "D+R", "L+A", "R+A"),
    goal_x=(345, 435), goal_y=(535, 575),
    chunk=2, width=260, per_cell=36, tube=96.0, speed_weight=12.0, lookahead_segs=2,
    max_frames=140, extra_frames=4, moonfall=True, no_damage=True,
    watch=((0x0B2E, 2),), smooth=False,
)
_KIHUNTER_DESCENT_FAST_NOPB = _KIHUNTER_DESCENT_FAST


def _probe_kihunter_shaft_entry(start: bytes, *, select_pb: bool) -> list[tuple[str, ...]] | None:
    """Probe a fast 0-damage sprint + jump over Kihunter + neutral-hop D+X shaft break."""
    from retro_harness.actions import snes_action
    from super_metroid.dev import common
    from super_metroid.ram import parse_env_state

    env = common.make_search_env(skip_dsp=True)
    try:
        env.em.set_state(start)
        env.data.update_ram()
        e0 = int(parse_env_state(env, mode="nav").health)
        best: tuple[int, int, int, int, int, int] | None = None
        for j1 in (46, 50, 54, 58):
            for jlen in (10, 12, 14):
                for j2_x in (422, 432, 440):
                    for j2_len in (1, 2, 3):
                        env.em.set_state(start)
                        env.data.update_ram()
                        blk_f = None
                        j2_start = None
                        lim = best[0] if best is not None else 172
                        for f in range(lim):
                            st = parse_env_state(env, mode="nav")
                            if int(st.health) < e0:
                                break
                            bw = read_wram_u16(env, _SHAFT_BLOCK)
                            if blk_f is None and (bw & 0xF000) == 0:
                                blk_f = f
                            if blk_f is not None and int(st.samus_y) >= 233:
                                best = (f, blk_f, j1, jlen, j2_x, j2_len)
                                break
                            if blk_f is None:
                                if j2_start is None and int(st.samus_x) <= j2_x:
                                    j2_start = f
                                if j2_start is not None:
                                    dt = f - j2_start
                                    btns: tuple[str, ...] = ("A",) if dt < j2_len else (("DOWN", "X") if dt % 2 == 0 else ("DOWN",))
                                else:
                                    bl = ["LEFT", "B"]
                                    if select_pb and f < 16 and int(st.selected_item) != _ITEM_POWER_BOMB and f % 2 == 0:
                                        bl.append("SELECT")
                                    if j1 <= f < j1 + jlen:
                                        bl.append("A")
                                    elif st.vertical_direction == 0 and f % 2 == 0:
                                        bl.append("L")
                                    btns = tuple(bl)
                            else:
                                btns = ("RIGHT",) if int(st.samus_x) < 376 else (("LEFT",) if int(st.samus_x) > 390 else ())
                            env.em.set_button_mask(snes_action(*btns), 0)
                            env.em.step()
        if best is None:
            return None
        frames, _blk_f, j1, jlen, j2_x, j2_len = best
        env.em.set_state(start)
        env.data.update_ram()
        seq: list[tuple[str, ...]] = []
        blk_f = None
        j2_start = None
        for f in range(frames):
            st = parse_env_state(env, mode="nav")
            bw = read_wram_u16(env, _SHAFT_BLOCK)
            if blk_f is None and (bw & 0xF000) == 0:
                blk_f = f
            if blk_f is None:
                if j2_start is None and int(st.samus_x) <= j2_x:
                    j2_start = f
                if j2_start is not None:
                    dt = f - j2_start
                    btns = ("A",) if dt < j2_len else (("DOWN", "X") if dt % 2 == 0 else ("DOWN",))
                else:
                    bl = ["LEFT", "B"]
                    if select_pb and f < 16 and int(st.selected_item) != _ITEM_POWER_BOMB and f % 2 == 0:
                        bl.append("SELECT")
                    if j1 <= f < j1 + jlen:
                        bl.append("A")
                    elif st.vertical_direction == 0 and f % 2 == 0:
                        bl.append("L")
                    btns = tuple(bl)
            else:
                btns = ("RIGHT",) if int(st.samus_x) < 376 else (("LEFT",) if int(st.samus_x) > 390 else ())
            seq.append(btns)
            env.em.set_button_mask(snes_action(*btns), 0)
            env.em.step()
        return seq
    finally:
        env.close()
# Drop through the left half of the yellow hatch (x~364; col 21 solid wall ends at x=352,
# Samus half-width=8 -> x>=360 clears cleanly) for a faster R067 entry.
_KIHUNTER_HATCH_FAST = BeamSpec(
    room=ROOM_KIHUNTER,
    guide=((370, 537), (364, 650), (364, 705), (364, 750)),
    chords=("-", "L", "R", "A", "L+A", "R+A", "D", "U", "L+B", "R+B"),
    goal="door", goal_x=(356, 378), goal_y=(690, 780),
    chunk=2, width=260, per_cell=40, tube=96.0, speed_weight=10.0, lookahead_segs=2, max_frames=220, extra_frames=4,
    no_damage=True,
    watch=((_POWER_BOMB_RADIUS, 0x800), (_SHAFT_CAP, 0x1000), (_POWER_BOMB_FUSE, 8)),
    reward=((_SHAFT_CAP, 0x1000, 8, 120.0), (_SHAFT_CAP, 0x1000, 0, 180.0)), smooth=False,
)


def _lay_power_bomb_fast(session: ControllerSession, label: str) -> None:
    """Morph (if needed) and lay one Power Bomb with minimal frames (PB already selected)."""
    bombs = session.state.power_bombs
    if bombs < 1:
        raise RuntimeError(f"{label}: the hatch needs one Power Bomb")
    for k in range(28):
        st = session.state
        if st.power_bombs < bombs:
            return
        btns: list[str] = []
        if st.selected_item != _ITEM_POWER_BOMB and (k & 1) == 0:
            btns.append("SELECT")
        if st.pose not in MORPH_POSES:
            if (k & 1) == 0:
                btns.append("DOWN")
        elif st.selected_item == _ITEM_POWER_BOMB and (k & 1) == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_lay_fast")
    _lay_power_bomb(session, label)


_KIHUNTER_BLUE_HATCH_DESCENT = BeamSpec(
    room=ROOM_KIHUNTER,
    guide=((376, 240), (344, 340), (380, 440), (364, 560), (368, 660), (368, 745)),
    chords=(
        "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A",
        "D", "D+X", "D+L+X", "D+R+X", "X", "L+X", "R+X", "l+X", "L+l+X", "R+l+X", "U",
    ),
    goal="door",
    goal_x=(346, 398),
    goal_y=(690, 780),
    chunk=2,
    width=340,
    per_cell=40,
    tube=105.0,
    speed_weight=10.0,
    lookahead_segs=2,
    max_frames=190,
    extra_frames=6,
    moonfall=True,
    no_damage=True,
    watch=((_SHAFT_CAP, 0x1000), (0x0CCE, 1)),
    reward=((_SHAFT_CAP, 0x1000, 8, 140.0), (_SHAFT_CAP, 0x1000, 0, 240.0)),
    smooth=False,
)


def play_prkd_kihunter_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """KPDR's shaft, descent and hatch bomb, racing Sciser Power Bomb grab vs direct drop."""
    label = "prkd_kihunter_return"
    _enter(session, ROOM_KIHUNTER, label)
    env = getattr(session, "env", None)
    hatch_unlocked = bool(env is not None and (env.data.memory.blocks[0x7E0000][0xD8B1] & 0x40))
    probed = (
        _probe_kihunter_shaft_entry(env.em.get_state(), select_pb=not hatch_unlocked)
        if env is not None
        else None
    )
    if probed is not None:
        for btns in probed:
            hold(session, 1, *btns, reason=f"{label}_shaft_probe")
    else:
        if not hatch_unlocked:
            _select_running(session, _ITEM_POWER_BOMB, "LEFT", label)
        try:
            here = (session.state.samus_x, session.state.samus_y)
            play_beam(session, replace(_KIHUNTER_SHAFT_FAST, guide=(here, *_KIHUNTER_SHAFT_FAST.guide[1:])),
                      label=f"{label}_shaft_fast")
        except TimeoutError:
            play_beam(session, KIHUNTER_TO_SHAFT, label=f"{label}_shaft")
    if hatch_unlocked and session.state.power_bombs >= R66_KIHUNTER_DIRECT_PB and session.state.health >= R66_KIHUNTER_DIRECT_HP:
        # Fast 2-leg blue-hatch descent: morph through r20 gap, then unmorph + mid-fall down-shot (0 PB).
        here = (session.state.samus_x, session.state.samus_y)
        try:
            play_beam(
                session,
                replace(_KIHUNTER_DESCENT_FAST, guide=(here, *_KIHUNTER_DESCENT_FAST.guide[1:])),
                label=f"{label}_blue_desc",
            )
            here2 = (session.state.samus_x, session.state.samus_y)
            spec_blue = replace(
                _KIHUNTER_BLUE_HATCH_DESCENT,
                guide=(here2, (396, 595), (366, 650), (366, 705), (366, 745)),
                chords=("-", "L", "R", "L+B", "R+B", "U", "U/-", "D+X", "D+L+X", "D+R+X", "A", "L+A", "R+A", "X"),
                max_frames=140,
            )
            return play_door_leg(session, (spec_blue,), ROOM_ELEVATOR, label=f"{label}_blue_hatch", keep=4, settle_frames=_DOOR_SETTLE)
        except TimeoutError:
            pass
    pb_before_desc = session.state.power_bombs
    laid_in_desc = False
    if pb_before_desc >= 1 and session.state.selected_item == _ITEM_POWER_BOMB and session.state.health >= 50:
        try:
            here = (session.state.samus_x, session.state.samus_y)
            fused_pb = BeamSpec(
                room=ROOM_KIHUNTER,
                guide=(here, (344, 315), (382, 415), (358, 480), (402, 540)),
                chords=("-", "L", "R", "L+B", "R+B", "D", "D+L", "D+R", "X", "L+X", "R+X", "L+A", "R+A"),
                goal="region",
                goal_x=(320, 445),
                goal_y=(533, 620),
                goal_words=((_POWER_BOMBS, 1, pb_before_desc - 1),),
                chunk=2,
                width=360,
                per_cell=48,
                tube=120.0,
                speed_weight=14.0,
                lookahead_segs=3,
                max_frames=140,
                extra_frames=4,
                moonfall=True,
                no_damage=True,
                watch=((0x0B2E, 2), (_POWER_BOMBS, 1)),
                reward=((_POWER_BOMBS, 1, pb_before_desc - 1, 400.0),),
                need=((_POWER_BOMBS, 1, pb_before_desc), (_POWER_BOMBS, 1, pb_before_desc - 1)),
                smooth=False,
            )
            play_beam(session, fused_pb, label=f"{label}_descent_pb")
            laid_in_desc = session.state.power_bombs < pb_before_desc
        except TimeoutError:
            laid_in_desc = False
    if not laid_in_desc:
        try:
            here = (session.state.samus_x, session.state.samus_y)
            desc_spec = _KIHUNTER_DESCENT_FAST_NOPB if session.state.power_bombs >= 3 else _KIHUNTER_DESCENT_FAST
            play_beam(session, replace(desc_spec, guide=(here, *desc_spec.guide[1:])),
                      label=f"{label}_descent_fast")
        except TimeoutError:
            play_beam(session, KIHUNTER_DESCENT, label=f"{label}_descent")
        _lay_power_bomb_fast(session, label)
    left = session.state.power_bombs
    if left < 2:
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_cancel_pb")
        here = (session.state.samus_x, session.state.samus_y)
        # Fast path: grab the lower shaft crab's PB drop (~341, 568) when it spawns (~136f),
        # then drop straight through the already-open yellow hatch.
        try:
            play_beam(
                session,
                replace(
                    KIHUNTER_UPPER_DROP,
                    guide=(here, (365, 568), (341, 568)),
                    chords=KIHUNTER_UPPER_DROP.chords + ("X", "L+X", "R+X"),
                    goal_x=(310, 440),
                    goal_y=(500, 650),
                    goal_words=((_POWER_BOMBS, 1, left + 1),),
                    watch=((_POWER_BOMB_RADIUS, 0x800), (_POWER_BOMB_FUSE, 8), (_POWER_BOMBS, 1), (0x05B6, 6), (0x05E5, 32)),
                    reward=((_POWER_BOMBS, 1, left + 1, 600.0),),
                    chunk=2,
                    width=300,
                    max_frames=200,
                    no_damage=True,
                    smooth=False,
                ),
                label=f"{label}_lower_pb",
            )
            print(f"[{label}] Fast lower PB grab: E={session.state.health} PB={session.state.power_bombs}", flush=True)
            if session.state.power_bombs >= 2:
                here = (session.state.samus_x, session.state.samus_y)
                try:
                    play_beam(session, replace(_KIHUNTER_HATCH_FAST, guide=(here, *_KIHUNTER_HATCH_FAST.guide[1:])),
                              label=f"{label}_hatch_fast")
                except TimeoutError:
                    play_beam(session, replace(KIHUNTER_HATCH, guide=(here, *KIHUNTER_HATCH.guide)), label=f"{label}_hatch")
                return wait_ordinary_room(session, ROOM_ELEVATOR, settle_frames=_DOOR_SETTLE, label=label)
        except TimeoutError:
            pass
        if session.state.power_bombs < 2:
            here = (session.state.samus_x, session.state.samus_y)
            cur_pb = session.state.power_bombs
            any_pb = replace(
                KIHUNTER_UPPER_DROP,
                guide=(here, *KIHUNTER_UPPER_DROP.guide[1:]),
                chords=KIHUNTER_UPPER_DROP.chords + ("X", "L+X", "R+X", "L+A+B", "R+A+B"),
                goal_x=(310, 480),
                goal_y=(400, 660),
                width=320,
                max_frames=300,
                watch=((_POWER_BOMB_RADIUS, 0x800), (0x05B6, 4), (0x05E5, 8)),
                goal_words=((_POWER_BOMBS, 1, cur_pb + 1),),
            )
            try:
                play_beam(session, any_pb, label=f"{label}_upper_drop")
                if session.state.power_bombs < 2:
                    for target in _power_bomb_drops(session)[:1]:
                        here = (session.state.samus_x, session.state.samus_y)
                        lower = replace(KIHUNTER_LOWER_DROP, guide=(here, target),
                                        goal_words=((_POWER_BOMBS, 1, session.state.power_bombs + 1),))
                        try:
                            play_beam(session, lower, label=f"{label}_lower_drop")
                        except TimeoutError:
                            pass
            except TimeoutError:
                print(f"[{label}] no PB drop rolled from shaft crabs (PB={session.state.power_bombs}); proceeding to hatch", flush=True)
    elif session.state.health < 50:
        # Below 50 HP: grab the lower crab's guaranteed energy drop fast so Below Spazer arrives >= 50 HP.
        here = (session.state.samus_x, session.state.samus_y)
        target_bucket = (session.state.health + 20) // 20
        try:
            play_beam(
                session,
                replace(
                    KIHUNTER_UPPER_DROP,
                    guide=(here, (365, 568), (341, 568)),
                    goal_x=(310, 440), goal_y=(500, 650),
                    goal_words=((0x09C2, 20, target_bucket),),
                    watch=((_POWER_BOMB_RADIUS, 0x800), (_POWER_BOMB_FUSE, 8), (0x09C2, 20)),
                    chunk=2, width=280, max_frames=200, no_damage=True, smooth=False,
                ),
                label=f"{label}_fast_energy",
            )
        except TimeoutError:
            upper_goals: tuple[tuple[int, int, int], ...] = ((0x09C2, 20, target_bucket),)
            upper_watch: tuple[tuple[int, int], ...] = ()
            upper_reward: tuple[tuple[int, int, int, float], ...] = ()
            if not hatch_unlocked:
                upper_goals = upper_goals + ((_SHAFT_CAP, 0x1000, 0),)
                upper_watch = ((_POWER_BOMB_RADIUS, 0x800), (_SHAFT_CAP, 0x1000), (_POWER_BOMB_FUSE, 8))
                upper_reward = ((_SHAFT_CAP, 0x1000, 0, 200.0),)
            upper_e = replace(
                KIHUNTER_UPPER_DROP,
                guide=(here, *KIHUNTER_UPPER_DROP.guide[1:]),
                goal_words=upper_goals,
                watch=upper_watch,
                reward=upper_reward,
            )
            play_beam(session, upper_e, label=f"{label}_upper_energy")
        if session.state.health < 50:
            here = (session.state.samus_x, session.state.samus_y)
            lower_e = replace(KIHUNTER_LOWER_DROP, guide=(here, (380, 620)),
                              goal_words=((0x09C2, 20, (session.state.health + 20) // 20),))
            try:
                play_beam(session, lower_e, label=f"{label}_lower_energy")
            except TimeoutError:
                pass
    elif (
        env is not None
        and not hatch_unlocked
        and left < int(session.state.max_power_bombs)
        and int(session.state.health) >= 50
    ):
        # PB>=2 and E>=50, but below max PBs: race direct hatch drop vs grabbing the lower
        # Sciser's PB drop during the blast fuse (often +1 PB for <=25f while still beating 648f).
        from super_metroid.routes.skills.race import best_line

        def _play_direct(rollout: Any) -> None:
            h = (rollout.state.samus_x, rollout.state.samus_y)
            try:
                play_beam(rollout, replace(_KIHUNTER_HATCH_FAST, guide=(h, (358, 635), (364, 700), (364, 750))),
                          label=f"{label}_hatch_direct")
            except TimeoutError:
                play_beam(rollout, replace(KIHUNTER_HATCH, guide=(h, *KIHUNTER_HATCH.guide)),
                          label=f"{label}_hatch_direct_fb")
            wait_ordinary_room(rollout, ROOM_ELEVATOR, settle_frames=_DOOR_SETTLE, label=f"{label}_direct")

        def _play_grab_pb(rollout: Any) -> None:
            if int(rollout.state.selected_item) != 0:
                hold(rollout, 1, "Y", reason=f"{label}_cancel_pb")
            h = (rollout.state.samus_x, rollout.state.samus_y)
            play_beam(
                rollout,
                replace(
                    KIHUNTER_UPPER_DROP,
                    guide=(h, (365, 568), (341, 568)),
                    chords=KIHUNTER_UPPER_DROP.chords + ("X", "L+X", "R+X"),
                    goal_x=(310, 440),
                    goal_y=(500, 650),
                    goal_words=((_POWER_BOMBS, 1, left + 1),),
                    watch=((_POWER_BOMB_RADIUS, 0x800), (_POWER_BOMB_FUSE, 8), (_POWER_BOMBS, 1), (0x05B6, 6), (0x05E5, 32)),
                    reward=((_POWER_BOMBS, 1, left + 1, 600.0),),
                    chunk=2,
                    width=260,
                    max_frames=190,
                    no_damage=True,
                    smooth=False,
                ),
                label=f"{label}_race_pb",
            )
            h2 = (rollout.state.samus_x, rollout.state.samus_y)
            try:
                play_beam(rollout, replace(_KIHUNTER_HATCH_FAST, guide=(h2, (358, 635), (364, 700), (364, 750))),
                          label=f"{label}_race_hatch")
            except TimeoutError:
                play_beam(rollout, replace(KIHUNTER_HATCH, guide=(h2, *KIHUNTER_HATCH.guide)),
                          label=f"{label}_race_hatch_fb")
            wait_ordinary_room(rollout, ROOM_ELEVATOR, settle_frames=_DOOR_SETTLE, label=f"{label}_grab_pb")

        def _score_r66(frames: int, end_st: Any, _name: str) -> float:
            pb_gain = max(0, int(end_st.power_bombs) - left)
            return float(frames) - 35.0 * pb_gain

        best_line(
            session,
            (("direct", _play_direct), ("grab_pb", _play_grab_pb)),
            cost=_score_r66,
            label=f"{label}_post_pb",
        )
        print(f"[{label}] Post-PB race done: E={session.state.health} PB={session.state.power_bombs}", flush=True)
        return session.state
    print(f"[{label}] After drops: E={session.state.health} PB={session.state.power_bombs}", flush=True)
    hatch_now_unlocked = hatch_unlocked or bool(
        env is not None and (env.data.memory.blocks[0x7E0000][0xD8B1] & 0x40)
    )
    if hatch_now_unlocked:
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_cancel_pb_after")
        here = (session.state.samus_x, session.state.samus_y)
        try:
            spec_blue = replace(
                _KIHUNTER_BLUE_HATCH_DESCENT,
                guide=(here, (364, max(here[1] + 40, 560)), (368, 660), (368, 745)),
            )
            return play_door_leg(session, (spec_blue,), ROOM_ELEVATOR, label=f"{label}_blue_hatch_after", keep=4, settle_frames=_DOOR_SETTLE)
        except TimeoutError:
            pass
    here = (session.state.samus_x, session.state.samus_y)
    try:
        play_beam(session, replace(_KIHUNTER_HATCH_FAST, guide=(here, (358, 635), (364, 700), (364, 750))),
                  label=f"{label}_hatch_fast")
    except TimeoutError:
        play_beam(session, replace(KIHUNTER_HATCH, guide=(here, *KIHUNTER_HATCH.guide)), label=f"{label}_hatch")
    return wait_ordinary_room(session, ROOM_ELEVATOR, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------- Red Brinstar elevator (row 153)
# Past the middle platform to the floor, then onto the elevator.
ELEVATOR_PAD = BeamSpec(
    room=ROOM_ELEVATOR, guide=((110, 90), (60, 100), (40, 140), (80, 160), (128, 170)),
    chords=("-", "L", "R", "U", "A", "L+A", "R+A", "L+B", "R+B"), goal_x=(112, 144), goal_y=(150, 185),
    goal_grounded=True, chunk=2, width=300, per_cell=40, tube=70.0, max_frames=300, smooth=True,
)
ELEVATOR_PAD_EAST = replace(ELEVATOR_PAD, guide=((110, 90), (200, 100), (216, 140), (170, 160), (128, 170)))


ELEVATOR_PAD_FAST = (
    BeamSpec(
        room=ROOM_ELEVATOR,
        guide=((120, 88), (84, 96), (82, 140), (128, 171)),
        chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+A+B", "R+A+B", "U"),
        goal_x=(121, 135), goal_y=(166, 178), goal_grounded=True,
        chunk=1, width=220, per_cell=40, tube=56.0, speed_weight=4.0, lookahead_segs=2,
        max_frames=85, extra_frames=3, smooth=False,
    ),
    BeamSpec(
        room=ROOM_ELEVATOR,
        guide=((120, 88), (172, 96), (174, 140), (128, 171)),
        chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+A+B", "R+A+B", "U"),
        goal_x=(121, 135), goal_y=(166, 178), goal_grounded=True,
        chunk=1, width=220, per_cell=40, tube=56.0, speed_weight=4.0, lookahead_segs=2,
        max_frames=85, extra_frames=3, smooth=False,
    ),
)


def _ride_down(session: ControllerSession, dest: int, label: str, *, fast: bool = False) -> SuperMetroidState:
    """Stand on the elevator and press Down once; it takes only a Samus standing at rest."""
    standing = 0
    rest_need = 1 if fast else _AT_REST
    reach = 8 if fast else _PAD_REACH
    for frame in range(180):
        state = session.state
        if state.pose == _ELEVATOR_POSE or read_wram_u16(session.env, _ELEVATOR_STATUS):
            break
        standing = standing + 1 if state.pose in _STANDING_POSES else 0
        if standing and abs(state.samus_x - _PAD_X) > reach:
            hold(session, 2 if fast else 4, "RIGHT" if state.samus_x < _PAD_X else "LEFT", reason=f"{label}_center")
        elif standing > rest_need:
            hold(session, 1, "DOWN", reason=f"{label}_board")
            hold(session, 1 if fast else 2, reason=f"{label}_board")
            standing = 0
        elif state.pose in MORPH_POSES or state.pose in CROUCH_POSES:
            hold(session, 1, *(("UP",) if frame % 2 == 0 else ()), reason=f"{label}_stand")
        else:  # still landing, braking or rising from a crouch
            hold(session, 1, reason=f"{label}_settle")
    else:
        raise TimeoutError(f"{label}: the elevator never took Samus: {session.state}")
    return wait_ordinary_room(session, dest, settle_frames=900, label=label)


def play_elevator_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Row 153: drop to the elevator and ride it down."""
    label = "elevator_down"
    _enter(session, ROOM_ELEVATOR, label)
    for frame in range(24):  # the elevator takes a standing Samus, not a ball
        if session.state.pose not in MORPH_POSES:
            break
        hold(session, 1, *(("UP",) if frame % 4 < 2 else ()), reason=f"{label}_unmorph")
    start = session.env.em.get_state()
    here = (session.state.samus_x, session.state.samus_y)
    best_fast = None
    for number, base in enumerate(ELEVATOR_PAD_FAST, start=1):
        spec = replace(base, guide=(here, *base.guide[1:]))
        for hit in beam_search(start, spec, keep=1, log=lambda line, n=number: print(f"[{label}_fast_{n}]{line}", flush=True)):
            cand = (hit.frames, number, hit.actions)
            if best_fast is None or cand[:2] < best_fast[:2]:
                best_fast = cand
    if best_fast is not None:
        for action in best_fast[2]:
            session.step(action, label)
        return _ride_down(session, ROOM_CATERPILLAR, label, fast=True)
    best = None
    for number, spec in enumerate((ELEVATOR_PAD, ELEVATOR_PAD_EAST), start=1):
        for hit in beam_search(start, spec, keep=1, log=lambda line, n=number: print(f"[{label}_{n}]{line}", flush=True)):
            best = min(best, (hit.frames, number, spec, hit.actions), key=lambda b: b[:2]) if best else (
                hit.frames, number, spec, hit.actions)
    if best is None:
        raise TimeoutError(f"{label}: no way to the pad from {session.state}")
    _frames, number, spec, actions = best
    for action in smooth_actions(session.env, start, spec, actions):
        session.step(action, label)
    return _ride_down(session, ROOM_CATERPILLAR, label)


# ------------------------------------------------------ Caterpillar (row 154)
_CATERPILLAR_WIDTH = 48
_HELLWAY_CAP = _word(_CATERPILLAR_WIDTH, 1, 86)
CATERPILLAR_DOWN = BeamSpec(
    room=ROOM_CATERPILLAR,
    guide=((128, 690), (60, 700), (60, 800), (100, 900), (100, 960), (70, 1080), (60, 1150), (75, 1230),
           (70, 1300)),
    chords=("-", "L", "R", "L+A", "R+A", "L+B", "R+B", "A", "D", "L+D+X", "D+X", "X"),
    goal_x=(16, 110), goal_y=(1250, 1330), chunk=3, width=250, per_cell=40, tube=90.0, max_frames=420,
    energy_weight=8.0, max_damage=40, smooth=True,
)
CATERPILLAR_HATCH = BeamSpec(
    room=ROOM_CATERPILLAR, guide=((80, 1240), (80, 1340), (75, 1420), (40, 1430), (10, 1430)),
    chords=("-", "L", "R", "L+A", "R+A", "A", "D", "U", "L+B", "L+X"), goal="door",
    goal_x=(-10, 30), goal_y=(1370, 1450), chunk=3, width=250, per_cell=40, tube=90.0, max_frames=420,
    energy_weight=6.0, watch=((_POWER_BOMB_RADIUS, 0x800), (_HELLWAY_CAP, 0x1000), (_POWER_BOMB_FUSE, 8)),
    reward=((_HELLWAY_CAP, 0x1000, 0, 80.0),), smooth=True,
)


_CATERPILLAR_FAST_DROP = BeamSpec(
    room=ROOM_CATERPILLAR,
    guide=((128, 660), (62, 710), (62, 820), (120, 920), (74, 1056), (48, 1152), (48, 1208)),
    chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+A+B", "R+A+B", "D", "D+L", "D+R"),
    goal="region", goal_x=(24, 96), goal_y=(1196, 1235),
    chunk=2, width=320, per_cell=48, tube=120.0, speed_weight=10.0, lookahead_segs=3,
    watch=((0x0B2E, 2),),
    max_frames=180, extra_frames=4, moonfall=True, max_damage=40, smooth=False,
)
_CATERPILLAR_BLUE_DOOR_DROP = BeamSpec(
    room=ROOM_CATERPILLAR,
    guide=((128, 660), (62, 710), (62, 820), (120, 920), (74, 1056), (48, 1180), (92, 1304), (55, 1419), (16, 1419)),
    chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+A+B", "R+A+B", "D", "D+L", "D+R", "L+X", "L+B+X", "L+A+X", "X"),
    goal="door", goal_x=(-10, 32), goal_y=(1370, 1450),
    chunk=2, width=340, per_cell=48, tube=128.0, speed_weight=10.0, lookahead_segs=3,
    watch=((_HELLWAY_CAP, 0x1000), (0x0B2E, 2), (0x0CCE, 1)),
    reward=((_HELLWAY_CAP, 0x1000, 8, 120.0), (_HELLWAY_CAP, 0x1000, 0, 220.0)),
    max_frames=260, extra_frames=6, moonfall=True, max_damage=40, smooth=False,
)
_CATERPILLAR_FAST_DOWN = replace(
    CATERPILLAR_DOWN,
    width=260,
    per_cell=40,
    max_frames=260,
    extra_frames=4,
    smooth=False,
)


def _settle_hellway_holding_left(session: ControllerSession, label: str) -> SuperMetroidState:
    """Hold LEFT+B through the Hellway door transition so R069 keeps full entry momentum."""
    for _ in range(_DOOR_SETTLE):
        st = session.state
        if st.room_id == ROOM_HELLWAY and st.game_state == 8 and not st.door_transition:
            return st
        hold(session, 1, "LEFT", "B", reason=f"{label}_door_hold")
    return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=_DOOR_SETTLE, label=label)


def _caterpillar_grab_cacatac_super(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Hop onto the r81 right ledge (177, 1283) during the PB blast to grab +1 Super, then sprint into Hellway."""
    from super_metroid.routes.controller_common import is_morph

    s0 = int(session.state.super_missiles)
    got_s = False
    j_start: int | None = None
    for f in range(380):
        st = session.state
        if st.room_id == ROOM_HELLWAY or st.door_transition:
            return _settle_hellway_holding_left(session, f"{label}_s1")
        if int(st.super_missiles) > s0:
            got_s = True
        if not got_s:
            if is_morph(st.pose) or st.pose in (39, 40, 55, 56):
                btns: tuple[str, ...] = ("UP", "RIGHT") if f % 2 == 0 else ("RIGHT",)
            elif int(st.samus_y) < 1270 and j_start is None:
                btns = ("RIGHT", "B") if int(st.samus_x) < 48 else ()
            elif j_start is None and st.vertical_direction == 0 and int(st.samus_x) < 60:
                btns = ("RIGHT", "B")
            elif j_start is None and int(st.samus_x) >= 60:
                j_start = f
                btns = ("RIGHT", "B", "A")
            elif j_start is not None and f < j_start + 35:
                btns = ("RIGHT", "B", "A")
            elif int(st.samus_x) < 164:
                btns = ("RIGHT", "B")
            elif f < 122:
                btns = ("LEFT",) if int(st.samus_x) > 165 else ()
            elif f < 175:
                btns = ("RIGHT",) if int(st.samus_x) < 177 else (("LEFT",) if int(st.samus_x) > 180 else ())
            else:
                got_s = True
                btns = ("LEFT", "B")
        else:
            btns = ("LEFT", "B")
        hold(session, 1, *btns, reason=f"{label}_s1")
    return None


def play_caterpillar_to_hellway(
    session: ControllerSession,
    *,
    grab_super: bool = False,
    min_exit_supers: int = 2,
) -> SuperMetroidState:
    """Row 154 / PRKD R068: off the elevator, fast drop to y~1160, mid-air PB lay, optional +1S grab, Hellway."""
    from super_metroid.routes.controller_common import is_morph

    label = "caterpillar_return"
    require_room(session, ROOM_CATERPILLAR, label)
    still, previous = 0, None
    for _ in range(900):
        state = session.state
        if state.pose != _ELEVATOR_POSE:
            break
        still = still + 1 if state.samus_y == previous else 0
        previous = state.samus_y
        # Parked at the bottom, she keeps riding pose until a direction is pressed.
        parked = still >= 1 and _PARKED_Y <= state.samus_y < 0x8000
        hold(session, 1, *(("LEFT", "B") if parked else ()), reason=f"{label}_ride")
    else:
        raise TimeoutError(f"{label}: the elevator never stopped: {session.state}")

    env = getattr(session, "env", None)
    hellway_unlocked = bool(env is not None and (env.data.memory.blocks[0x7E0000][0xD8B7] & 0x10))
    if hellway_unlocked and not grab_super and int(session.state.super_missiles) >= min_exit_supers:
        if session.state.selected_item != 0:
            hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
        try:
            here = (session.state.samus_x, session.state.samus_y)
            spec_blue = replace(_CATERPILLAR_BLUE_DOOR_DROP, guide=(here, *_CATERPILLAR_BLUE_DOOR_DROP.guide[1:]))
            play_beam(session, spec_blue, label=f"{label}_blue_drop")
            return _settle_hellway_holding_left(session, label)
        except TimeoutError:
            pass

    # Pre-select Power Bomb while starting the run left off the elevator (0 extra frames).
    for k in range(12):
        if session.state.selected_item == _ITEM_POWER_BOMB:
            break
        hold(session, 1, "LEFT", "B", *(("SELECT",) if (k & 1) == 0 else ()), reason=f"{label}_sel_pb")

    pb0 = session.state.power_bombs
    fast_drop_ok = False
    try:
        here = (session.state.samus_x, session.state.samus_y)
        spec_drop = replace(_CATERPILLAR_FAST_DROP, guide=(here, *_CATERPILLAR_FAST_DROP.guide[1:]))
        play_beam(session, spec_drop, label=f"{label}_drop")
        fast_drop_ok = True
    except TimeoutError:
        try:
            here = (session.state.samus_x, session.state.samus_y)
            spec_down = replace(_CATERPILLAR_FAST_DOWN, guide=(here, *_CATERPILLAR_FAST_DOWN.guide[1:]))
            play_beam(session, spec_down, label=f"{label}_down")
        except TimeoutError:
            play_beam(session, CATERPILLAR_DOWN, label=f"{label}_down_fb")

    if session.state.power_bombs >= pb0:
        if fast_drop_ok:
            for k in range(28):
                st = session.state
                if st.power_bombs < pb0:
                    break
                btns: list[str] = []
                if st.selected_item != _ITEM_POWER_BOMB and (k & 1) == 0:
                    btns.append("SELECT")
                if not is_morph(st.pose):
                    if (k & 1) == 0:
                        btns.append("DOWN")
                elif st.samus_y >= 1196 and st.selected_item == _ITEM_POWER_BOMB and (k & 1) == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_lay_midair")
            if session.state.power_bombs >= pb0:
                _lay_power_bomb_fast(session, label)
        else:
            _lay_power_bomb_fast(session, label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    def _play_direct_drop(sess: ControllerSession) -> SuperMetroidState:
        up_prev = False
        for _ in range(220):
            st = sess.state
            if st.room_id == ROOM_HELLWAY or st.door_transition:
                return _settle_hellway_holding_left(sess, label)
            tx = 92 if st.samus_y < 1304 else 16
            if st.samus_y >= 1330 and (is_morph(st.pose) or st.pose in (39, 40, 55, 56)):
                btns = ["UP"] if (not up_prev and st.pose not in (55, 56)) else []
                up_prev = not up_prev
                hold(sess, 1, *btns, reason=f"{label}_unmorph")
                continue
            up_prev = False
            btns = []
            if st.samus_x > tx + 4:
                btns.extend(["LEFT", "B"] if not is_morph(st.pose) else ["LEFT"])
            elif st.samus_x < tx - 4:
                btns.extend(["RIGHT", "B"] if not is_morph(st.pose) else ["RIGHT"])
            hold(sess, 1, *btns, reason=f"{label}_hatch_drop")
        play_beam(sess, CATERPILLAR_HATCH, label=f"{label}_hatch")
        return _settle_hellway_holding_left(sess, label)

    s0 = int(session.state.super_missiles)
    can_grab = (
        int(session.state.health) + int(session.state.reserve_health) >= 50
        and s0 < int(session.state.max_super_missiles)
    )
    if (grab_super or s0 < min_exit_supers) and can_grab:
        got = _caterpillar_grab_cacatac_super(session, label)
        if got is not None:
            print(f"[{label}] Cacatac +S grab exit: E={got.health} S={got.super_missiles} PB={got.power_bombs}", flush=True)
            return got
    elif can_grab and s0 < 8 and getattr(session, "env", None) is not None:
        from super_metroid.routes.skills.race import best_line

        def _play_grab(sess: ControllerSession) -> SuperMetroidState:
            got = _caterpillar_grab_cacatac_super(sess, label)
            if got is None:
                raise TimeoutError(f"{label}: cacatac super grab timed out")
            return got

        best_line(
            session,
            (("direct", _play_direct_drop), ("grab_s", _play_grab)),
            cost=lambda frames, st, _name: float(frames) - 45.0 * max(0, int(st.super_missiles) - s0),
            label=f"{label}_post_pb",
        )
        print(f"[{label}] Post-PB race exit: E={session.state.health} S={session.state.super_missiles} PB={session.state.power_bombs}", flush=True)
        return session.state
    return _play_direct_drop(session)


__all__ = [
    "CATERPILLAR_DOWN", "CATERPILLAR_HATCH", "ELEVATOR_PAD", "KIHUNTER_DESCENT", "KIHUNTER_HATCH",
    "KIHUNTER_TO_SHAFT", "MOAT_WEST", "OCEAN_WEST", "play_caterpillar_to_hellway",
    "play_elevator_to_caterpillar", "play_kihunter_to_elevator", "play_moat_to_kihunter",
    "play_prkd_kihunter_to_elevator",
    "play_west_ocean_to_moat",
]
