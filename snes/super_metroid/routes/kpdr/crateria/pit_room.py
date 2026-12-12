"""Cross Pit Room's upper platforms from Climb to the Blue Brinstar elevator."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import require_room, wait_ordinary_room
from super_metroid.routes.kpdr.room_ids import ROOM_BLUE_BRINSTAR_ELEVATOR, ROOM_PIT
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, beam_search

# The low ceiling over each pillar forces the jump to start before the gap.
# The first line clips the inside slopes, and the second follows Sniq's high hop.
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


def play_pit_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """Find a crossing from Samus's current pose and carry it through the hatch."""
    label = "pit_to_elevator"
    require_room(session, ROOM_PIT, label)
    entry = session.state
    snapshot = session.env.em.get_state()
    best = None
    for line, width, max_frames in (
        (_UPPER_LINE, 160, _FAST_DOOR_FRAMES),
        (_HIGH_HOP_LINE, 180, _FAST_DOOR_FRAMES),
        (_UPPER_LINE, 240, 330),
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
                tube=48.0,
                max_frames=max_frames,
                extra_frames=0,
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
