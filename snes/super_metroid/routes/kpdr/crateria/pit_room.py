"""Cross Pit Room's upper platforms from Climb to the Blue Brinstar elevator."""

from __future__ import annotations

from retro_harness.actions import snes_action
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import require_room, wait_ordinary_room
from super_metroid.routes.kpdr.room_ids import ROOM_BLUE_BRINSTAR_ELEVATOR, ROOM_PIT
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, beam_search

# The low ceiling over each pillar forces the jump to start before the gap.
# The first line follows the clean top-pillar dash, then the inside slopes, then Sniq's high hop.
_FAST_LINE = (
    (113, 139), (171, 104), (221, 99), (270, 125), (294, 131), (325, 123),
    (356, 123), (405, 123), (443, 123), (465, 113), (488, 123), (536, 114),
    (573, 97), (609, 124), (645, 125), (674, 123), (697, 134), (749, 139),
)
_UPPER_LINE = (
    (135, 139), (192, 92), (260, 121), (300, 123), (354, 128),
    (442, 123), (469, 110), (520, 123), (563, 94), (618, 123),
    (680, 123), (749, 139),
)
_HIGH_HOP_LINE = (
    (140, 139), (184, 92), (273, 126), (296, 122), (355, 74),
    (412, 83), (480, 135), (525, 123), (565, 106), (581, 133),
    (629, 85), (672, 112), (711, 139), (749, 139),
)
_CHORDS = (
    "R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+A", "A", "D",
    "D/R+B", "R+X", "R+B+X", "R+B+l+X", "R+B+D", "D+A",
    "R+B+A/R+B", "R+B/R+B+A", "D/D+A", "R+X/R+B", "R", "-",
)
_EAST_DOOR_CAP = 0x1029E
# The east transition takes 161 frames from the first door frame.
_FAST_DOOR_FRAMES = 279


_STAGE_TARGETS: tuple[tuple[int, bool, tuple[tuple[int, int], ...]], ...] = (
    (260, False, ((139, 6), (139, 8), (139, 10), (136, 12), (133, 14), (130, 16))),
    (380, False, ((263, 8), (266, 8), (269, 8), (263, 10), (266, 12), (260, 14))),
    (510, False, ((395, 8), (392, 8), (398, 8), (395, 10), (392, 12), (388, 14))),
    (620, False, ((524, 6), (526, 6), (524, 8), (528, 8), (522, 10), (526, 12))),
    (750, True, ((628, 6), (626, 8), (630, 8), (624, 10), (632, 10), (628, 12), (622, 14))),
)


def _rollout_pit_stage(
    env,
    snapshot: bytes,
    target_x: int,
    jx: int,
    jh: int,
    *,
    entry_hp: int,
    shoot_door: bool,
    max_frames: int = 85,
) -> tuple[list, bytes] | None:
    """Run one hop stage from ``snapshot`` until landing past ``target_x`` or touching the east door."""
    env.em.set_state(snapshot)
    env.data.update_ram()
    actions: list = []
    hop_start: int | None = None
    for tick in range(max_frames):
        ram = env.get_ram()
        gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
        if shoot_door and gs != 8:
            return actions, env.em.get_state()
        sx = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
        sy = int(ram[0x0AFA]) | (int(ram[0x0AFB]) << 8)
        vdir = int(ram[0x0B36]) & 0xFF
        hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
        if sy > 162 or hp < entry_hp:
            return None
        if not shoot_door and sx >= target_x and vdir == 0 and sy <= 145:
            return actions, env.em.get_state()
        names: list[str] = ["RIGHT", "B"]
        if hop_start is None and sx >= jx and vdir == 0:
            hop_start = tick
        if hop_start is not None and tick - hop_start < jh:
            names.append("A")
        else:
            cap_closed = shoot_door and (read_wram_u16(env, _EAST_DOOR_CAP) >> 12) == 0xC
            if cap_closed and sx >= 615 and tick % 4 == 0:
                names.append("X")
            elif vdir == 0 and tick % 2 == 1:
                names.append("L")
        act = snes_action(*tuple(dict.fromkeys(names)))
        env.em.set_button_mask(act, 0)
        env.em.step()
        env.data.update_ram()
        actions.append(act)
    return None


def _search_pit_hops(env, snapshot: bytes, *, entry_hp: int) -> list | None:
    """Live 5-stage hop lookahead across Pit Room (~415-425f, <1s, zero damage)."""
    frontier: list[tuple[list, bytes]] = [([], snapshot)]
    for target_x, shoot_door, cands in _STAGE_TARGETS:
        next_front: list[tuple[list, bytes]] = []
        best_len = 280
        for prefix, snap in frontier[:3]:
            for jx, jh in cands:
                budget = min(85, best_len - len(prefix))
                if budget <= 4:
                    continue
                res = _rollout_pit_stage(
                    env, snap, target_x, jx, jh,
                    entry_hp=entry_hp, shoot_door=shoot_door, max_frames=budget,
                )
                if res is not None:
                    seg_acts, end_snap = res
                    full_acts = prefix + seg_acts
                    if shoot_door and len(full_acts) < best_len:
                        best_len = len(full_acts)
                    next_front.append((full_acts, end_snap))
        if not next_front:
            return None
        next_front.sort(key=lambda item: len(item[0]))
        frontier = next_front[:3]
    return frontier[0][0]


def play_pit_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """Find a crossing from Samus's current pose and carry it through the hatch."""
    label = "pit_to_elevator"
    require_room(session, ROOM_PIT, label)
    entry = session.state
    env = session.env
    snapshot = env.em.get_state()

    best_hops: list | None = None
    try:
        best_hops = _search_pit_hops(env, snapshot, entry_hp=entry.health)
    finally:
        env.em.set_state(snapshot)
        env.data.update_ram()

    if best_hops is not None:
        for action in best_hops:
            session.step(action, label)
        return wait_ordinary_room(
            session, ROOM_BLUE_BRINSTAR_ELEVATOR, settle_frames=220, label=label,
        )

    best = None
    for line, width, max_frames in (
        (_FAST_LINE, 220, _FAST_DOOR_FRAMES),
        (_UPPER_LINE, 220, _FAST_DOOR_FRAMES),
        (_HIGH_HOP_LINE, 220, _FAST_DOOR_FRAMES),
        (_UPPER_LINE, 260, 330),
    ):
        hit = beam_search(
            snapshot,
            BeamSpec(
                room=ROOM_PIT,
                guide=((entry.samus_x, entry.samus_y),) + line,
                chords=_CHORDS,
                goal="door",
                goal_x=(740, 768),
                goal_y=(120, 154),
                chunk=2,
                width=width,
                per_cell=24,
                tube=60.0,
                speed_weight=6.0,
                max_frames=max_frames,
                extra_frames=4,
                no_damage=True,
                watch=((_EAST_DOOR_CAP, 0x1000), (0x0CCE, 1)),
                reward=((_EAST_DOOR_CAP, 0x1000, 8, 40.0), (_EAST_DOOR_CAP, 0x1000, 0, 50.0)),
            ),
            keep=1,
        )
        if hit:
            best = hit[0]
            break
    if best is None:
        raise TimeoutError(f"{label}: no crossing from ({entry.samus_x}, {entry.samus_y})")

    # The search restores snapshots in its workers. The live session only
    # receives the winning buttons.
    for action in best.actions:
        session.step(action, label)
    return wait_ordinary_room(
        session, ROOM_BLUE_BRINSTAR_ELEVATOR, settle_frames=220, label=label,
    )


def play_pit_to_elevator_tas(session: ControllerSession) -> SuperMetroidState:
    """Pit Room east crossing (0x975C -> 0x97B5) via sanitized Sniq 3653M TAS-follow.

    Falls back to :func:`play_pit_to_elevator` if TAS-follow misses.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import (
        LEGAL_TRACK_CHORDS,
        Follow,
        Replay,
        TasRoom,
        play_tas_room,
    )

    require_room(session, ROOM_PIT, "pit_to_elevator_tas")
    ref = TasRoom.load(ROOM_PIT, TAS_SLICE_DIR / "opening_any_3653M").sanitized()
    plans = (
        (
            Follow(goal=20, max_frames=45, width=96, per_cell=12, retries=((28.0, 160, 16),)),
            Replay(goal=56, near=20.0),
            Follow(max_frames=220, width=140, per_cell=18, near=36.0, chords=LEGAL_TRACK_CHORDS, retries=((48.0, 200, 24),)),
        ),
        (
            Follow(max_frames=280, width=160, per_cell=20, near=40.0, chords=LEGAL_TRACK_CHORDS),
        ),
    )
    for idx, steps in enumerate(plans, start=1):
        try:
            play_tas_room(
                session, ref, steps,
                dest=ROOM_BLUE_BRINSTAR_ELEVATOR, label="pit_to_elevator_tas",
                gap_weight=2.0, door_limit=12,
            )
            return session.state
        except TimeoutError as exc:
            print(f"[pit_to_elevator_tas] plan {idx} failed: {exc}", flush=True)
    return play_pit_to_elevator(session)
