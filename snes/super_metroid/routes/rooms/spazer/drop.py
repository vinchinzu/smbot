"""Top return handoff → mid/floor, then West Tunnel exit."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import hold, require_room, unmorph
from super_metroid.routes.rooms.red_tower.below_spazer_west import play_below_spazer_floor_to_west
from super_metroid.routes.rooms.rooms import ROOM_BELOW_SPAZER
from super_metroid.routes.rooms.spazer.geometry import (
    FLOOR_UNMORPH_POSES,
    FLOOR_Y_MIN,
    MID_PLATFORM_Y,
    in_below_spazer,
    is_lag_pose,
    is_true_ground_pose,
    on_mid_or_floor,
)
from super_metroid.routes.rooms.spazer.helpers import play_script
from super_metroid.routes.rooms.spazer.scripts import TOP_MID_RLE
from super_metroid.routes.rle import break_rle_lag
from super_metroid.routes.runtime import ControllerSession


def _settle_floor_land(session: ControllerSession) -> SuperMetroidState:
    """After y≥360 fall, wait for standing pose before West runner."""
    for _ in range(80):
        if not in_below_spazer(session.state):
            return session.state
        if is_true_ground_pose(session.state):
            hold(session, 8, reason="spazer_top_mid_floor_stand")
            return session.state
        if is_lag_pose(session.state):
            break_rle_lag(session)
            continue
        if int(session.state.pose) in FLOOR_UNMORPH_POSES:
            hold(session, 1, "UP", reason="spazer_top_mid_unmorph")
            continue
        hold(session, 1, reason="spazer_top_mid_land")
    return session.state


def play_spazer_top_to_mid(session: ControllerSession) -> SuperMetroidState:
    """Top return handoff ~(380,155) → mid band / floor via guide-shaped RLE.

    Spin-left across top, morph crawl left shelf (bombs = X), fall left shaft
    to floor ~(43,395). Lag recovery during script. **Do not** RIGHT into Super.
    """
    require_room(session, ROOM_BELOW_SPAZER, "spazer_top_to_mid")
    unmorph(session)
    if on_mid_or_floor(session.state):
        return session.state
    break_rle_lag(session)

    def _stop(state: SuperMetroidState) -> bool:
        if int(state.samus_y) >= FLOOR_Y_MIN:
            return True
        return on_mid_or_floor(state) and is_true_ground_pose(state)

    play_script(
        session,
        TOP_MID_RLE,
        reason="spazer_top_mid",
        room_id=ROOM_BELOW_SPAZER,
        stop_when=_stop,
        on_lag="break",
    )

    if not in_below_spazer(session.state):
        raise TimeoutError(f"spazer_top_to_mid: left Below Spazer: {session.state}")
    if int(session.state.samus_y) >= FLOOR_Y_MIN:
        return _settle_floor_land(session)
    if not on_mid_or_floor(session.state):
        raise TimeoutError(
            "spazer_top_to_mid: missed mid/floor "
            f"(need y≥{MID_PLATFORM_Y}): {session.state}"
        )
    return session.state


def _walk_mid_platforms_to_floor(session: ControllerSession) -> None:
    """Walk LEFT off mid platforms into water/floor when still elevated."""
    for _ in range(250):
        if not in_below_spazer(session.state):
            return
        if int(session.state.samus_y) >= FLOOR_Y_MIN:
            return
        if is_lag_pose(session.state):
            hold(session, 6, "A", reason="spazer_mid_lag")
            hold(session, 4, reason="spazer_mid_lag")
            continue
        hold(session, 1, "LEFT", "B", reason="spazer_mid_left")


def mid_or_floor_to_west(session: ControllerSession) -> SuperMetroidState:
    """From mid platforms or floor in Below Spazer → West Tunnel."""
    _walk_mid_platforms_to_floor(session)
    return play_below_spazer_floor_to_west(session)


def play_spazer_top_to_west(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer after Spazer return → West (mainline fuse).

    From top return handoff ~(380,155): guide-shaped top→mid/floor drop, then
    stock mid/floor → West. From mid-platform band (y≥220) or floor: stock West
    only. **Do not** RIGHT into open Super door from the handoff pin.
    """
    require_room(session, ROOM_BELOW_SPAZER, "spazer_top_to_west")
    unmorph(session)

    if not on_mid_or_floor(session.state):
        play_spazer_top_to_mid(session)
    if not on_mid_or_floor(session.state):
        raise TimeoutError(
            "spazer_top_to_west: top→mid failed "
            f"(need y≥{MID_PLATFORM_Y}; got y={session.state.samus_y}): "
            f"{session.state}"
        )
    return mid_or_floor_to_west(session)


def play_spazer_top_to_west_fast(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 74 (0xA408 -> 0xCF54): fast beam climb to r6 c8, bomb shaft drop + dry-pillar land, arm-pump exit."""
    from super_metroid.routes.controller_common import ensure_beam_ready, is_morph, read_room_tile_type
    from super_metroid.routes.rooms.rooms import ROOM_WEST_TUNNEL
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "spazer_top_to_west_fast"
    require_room(session, ROOM_BELOW_SPAZER, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    b_c9 = 0x10002 + 2 * (6 * 32 + 9)
    b_east_door = 0x10002 + 2 * (22 * 32 + 30)
    st = session.state
    top_guide = (
        ((st.samus_x, st.samus_y), (420, 139), (340, 100), (268, 91), (200, 105), (136, 105))
        if st.samus_x >= 420
        else ((st.samus_x, st.samus_y), (290, 155), (275, 91), (200, 105), (136, 105))
    )
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=top_guide,
            chords=with_pumps((
                "-", "L", "R", "A", "X",
                "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
                "L+X", "L+B+X", "L+A+X", "L+B+A+X", "D", "L+D",
                "L+D+A/L+A/L+D+A",
            )),
            goal_x=(130, 142),
            goal_y=(96, 112),
            goal_grounded=False,
            chunk=2,
            width=260,
            per_cell=32,
            tube=110.0,
            speed_weight=16.0,
            max_frames=180,
            extra_frames=4,
            watch=((b_c9, 0x1000), (0x0A1C, 1)),
            reward=((b_c9, 0x1000, 0, 180.0),),
            no_damage=True,
            smooth=False,
        ),
        label=f"{label}_top",
    )

    # Fast morph + align to r6 c8 (x=135..136) + single bomb + drop past r19,
    # staying morphed until landing on the dry c11 pillar (x=181, y=427) so
    # Samus never triggers a mid-air unmorph vy=0 reset above the water line.
    env = getattr(session, "env", None)
    _low_poses = (29, 30, 31, 39, 40, 49, 50, 55, 56, 61, 62, 65, 121, 122)
    dn_prev = False
    up_prev = False
    bombed_at: int | None = None
    for f in range(230):
        st = session.state
        if st.samus_y >= 390 and st.vertical_direction == 0 and st.pose not in _low_poses:
            break
        if st.samus_y < 140:
            if not is_morph(st.pose):
                if st.pose in (55, 56):
                    hold(session, 1, reason=f"{label}_mwait")
                    dn_prev = False
                else:
                    btns = [] if dn_prev else ["DOWN"]
                    if not btns and st.samus_x > 137:
                        btns = ["LEFT"]
                    elif not btns and st.samus_x < 134:
                        btns = ["RIGHT"]
                    hold(session, 1, *btns, reason=f"{label}_morph")
                    dn_prev = not dn_prev
            elif st.samus_x > 136:
                hold(session, 1, "LEFT", reason=f"{label}_align_l")
            elif st.samus_x < 135:
                hold(session, 1, "RIGHT", reason=f"{label}_align_r")
            elif bombed_at is None or (
                f - bombed_at >= 65
                and (env is None or read_room_tile_type(env, 7, 8) != 0)
            ):
                hold(session, 1, "X", reason=f"{label}_bomb")
                bombed_at = f
            else:
                hold(session, 1, reason=f"{label}_wait_bomb")
        else:
            btns: list[str] = []
            if st.samus_y >= 312:
                if st.samus_x < 182:
                    btns.extend(["RIGHT", "B"])
                elif st.samus_x > 186:
                    btns.append("LEFT")
            if st.vertical_direction == 0 and st.samus_y >= 400 and st.pose in _low_poses:
                if not up_prev and st.pose not in (55, 56):
                    btns.append("UP")
                up_prev = not up_prev
            else:
                up_prev = False
            hold(session, 1, *btns, reason=f"{label}_fall")
    if session.state.samus_y < 340:
        raise TimeoutError(f"{label}: shaft drop failed: {session.state}")
    if is_morph(session.state.pose) or session.state.pose in (39, 40, 55, 56, 61, 62):
        unmorph(session)

    s0 = session.state.super_missiles
    st = session.state
    rewards: list[tuple[int, int, int, float]] = [
        (b_east_door, 0x1000, 8, 60.0),
        (b_east_door, 0x1000, 0, 160.0),
    ]
    watch: list[tuple[int, int]] = [(b_east_door, 0x1000)]
    if s0 < 2:
        watch.append((0x09CA, 1))
        rewards.append((0x09CA, 1, s0 + 1, 200.0))
    spec_exit = BeamSpec(
        room=ROOM_BELOW_SPAZER,
        guide=((st.samus_x, st.samus_y), (220, 395), (320, 395), (430, 395), (500, 395)),
        chords=with_pumps(("-", "R", "R+B", "R+A", "R+B+A", "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(470, 512),
        goal_y=(340, 420),
        chunk=2,
        width=260,
        per_cell=32,
        tube=120.0,
        speed_weight=12.0,
        max_frames=200,
        extra_frames=4,
        watch=tuple(watch),
        reward=tuple(rewards),
        max_damage=15,
        energy_weight=12.0,
        smooth=False,
    )
    return play_door_leg(session, (spec_exit,), ROOM_WEST_TUNNEL, label=f"{label}_exit", keep=4, settle_frames=320)


__all__ = [
    "mid_or_floor_to_west",
    "play_spazer_top_to_mid",
    "play_spazer_top_to_west",
    "play_spazer_top_to_west_fast",
]
