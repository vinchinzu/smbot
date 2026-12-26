"""ROM-free tests for inventory-aware $7F pathfinding, segment climbing, and randomized door exits."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid.door_kinematics import DoorExitTrace
from super_metroid.ram import FACING_LEFT, GameplayPhase, parse_state
from super_metroid.rooms.pathfind import (
    GuideLeg,
    InventoryCaps,
    _build_physics_grid,
    _compress_path,
    _dijkstra_grid,
    _grid_path,
    _nearest_open,
    build_guide_legs,
    clip_and_bts_from_wram,
    compute_distance_field,
    grid_path_inventory,
    inventory_caps_from_state,
    is_grounded_tile,
    snap_split_point_to_ground,
    split_long_guide_legs,
)
from super_metroid.routes.skills import beam, door_exit, race


# ------------------------------------------------------------ pathfind tests
def _open_box(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    """Bordered solid (0x8) room with open air (0x0) interior."""
    clip = np.zeros((height, width), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[-1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    bts = np.zeros((height, width), dtype=np.uint8)
    return clip, bts


def test_legacy_pathfind_functions_unchanged() -> None:
    grid = [
        [1, 1, 1, 1],
        [1, 0, 0, 1],
        [1, 0, 0, 1],
        [1, 1, 1, 1],
    ]
    assert _nearest_open(grid, (0, 0)) == (1, 1)
    path = _grid_path(grid, (1, 1), (2, 2))
    assert path is not None and path[0] == (1, 1) and path[-1] == (2, 2)
    assert _compress_path([(0, 0), (1, 0), (2, 0), (2, 1)]) == [[0, 0], [2, 0], [2, 1]]


def test_inventory_caps_from_state_reads_bitmasks_and_ammo() -> None:
    empty = SimpleNamespace(
        collected_items=0,
        equipped_items=0,
        collected_beams=0,
        equipped_beams=0,
        missiles=0,
        super_missiles=0,
        power_bombs=0,
    )
    caps0 = inventory_caps_from_state(empty)
    assert caps0 == InventoryCaps(wall_jump=True)

    full = SimpleNamespace(
        collected_items=0x0001 | 0x0004 | 0x0008 | 0x0020 | 0x0100 | 0x0200 | 0x1000 | 0x2000 | 0x4000,
        equipped_items=0,
        collected_beams=0x0001 | 0x0002 | 0x1000,
        equipped_beams=0,
        missiles=10,
        super_missiles=5,
        power_bombs=3,
    )
    caps = inventory_caps_from_state(full)
    assert caps.varia and caps.morph and caps.screw_attack and caps.gravity
    assert caps.hi_jump and caps.space_jump and caps.bombs and caps.speed_booster and caps.grapple
    assert caps.wave and caps.ice and caps.charge
    assert caps.missiles and caps.supers and caps.power_bombs and caps.wall_jump


def test_clip_and_bts_from_wram_decodes_7f_layout() -> None:
    wram = np.zeros(0x20000, dtype=np.uint8)
    width, height = 4, 3
    wram[0x07A5] = width
    wram[0x07A7] = height

    # Write a few tile words at $7F:0002 (offset 0x10002) and BTS at $7F:6402 (offset 0x16402)
    tiles = {
        (0, 0): (0x8, 0x00),  # solid
        (1, 1): (0xC, 0x0A),  # super block
        (2, 1): (0x5, 0xFF),  # horizontal ext -1
        (3, 2): (0x9, 0x02),  # door transition
    }
    for (x, y), (clip_val, bts_val) in tiles.items():
        idx = y * width + x
        word = (clip_val << 12) | 0x0123
        wram[0x10002 + 2 * idx] = word & 0xFF
        wram[0x10002 + 2 * idx + 1] = (word >> 8) & 0xFF
        wram[0x16402 + idx] = bts_val

    w, h, clip, bts = clip_and_bts_from_wram(wram)
    assert (w, h) == (4, 3)
    assert clip.shape == (3, 4) and bts.shape == (3, 4)
    for (x, y), (clip_val, bts_val) in tiles.items():
        assert int(clip[y, x]) == clip_val
        assert int(bts[y, x]) == bts_val

    small = np.zeros(0x2000, dtype=np.uint8)
    small[0x07A5] = 4
    small[0x07A7] = 3
    with pytest.raises(ValueError, match="WRAM buffer too small"):
        clip_and_bts_from_wram(small)


def test_slopes_doors_crumble_and_spikes() -> None:
    clip, bts = _open_box(10, 6)
    # Place slope (0x1) and door transition (0x9) along the floor row y=4
    clip[4, 3] = 0x1
    clip[4, 4] = 0x3  # conveyor
    clip[4, 8] = 0x9  # door transition
    path = grid_path_inventory(clip, (1, 4), (8, 4), bts=bts)
    assert path is not None and path[-1] == (8, 4)
    assert (3, 4) in path

    # Crumble (0xB) is traversable, but open floor is preferred when equal distance
    clip2, bts2 = _open_box(8, 6)
    clip2[3, :] = 0x8  # divider with two equal corridors: y=2 (crumble) vs y=4 (open)
    clip2[3, 1] = 0x0
    clip2[3, 6] = 0x0
    clip2[2, 3] = 0xB
    # Make y=2 corridor 2 tiles tall so morph isn't needed
    clip2, bts2 = _open_box(8, 8)
    clip2[4, 2:6] = 0x8
    clip2[3, 3] = 0xB  # upper corridor y=3 has crumble
    path2 = grid_path_inventory(clip2, (1, 4), (6, 4), bts=bts2)
    assert path2 is not None
    assert (3, 3) not in path2  # took lower open corridor instead of crumble

    # Spikes (0xA) blocked by default, passable when allow_spikes=True
    clip3, bts3 = _open_box(8, 6)
    clip3[1:5, 4] = 0xA
    assert grid_path_inventory(clip3, (2, 4), (6, 4), bts=bts3, allow_spikes=False) is None
    spike_path = grid_path_inventory(clip3, (2, 4), (6, 4), bts=bts3, allow_spikes=True)
    assert spike_path is not None and any(x == 4 for x, _y in spike_path)


def test_crumble_blocks_are_downward_only() -> None:
    clip, bts = _open_box(8, 8)
    # Horizontal solid floor at y=4 with a single crumble block (0xB) + vertical extension (0xD) at x=3.
    clip[4, 1:7] = 0x8
    clip[4, 3] = 0xB
    bts[4, 3] = 0x02
    clip[5, 3] = 0xD
    bts[5, 3] = 0xFF
    clip[5, 1:3] = 0x8
    clip[5, 4:7] = 0x8

    # Downward from top chamber (3, 2) to bottom chamber (3, 6) succeeds through crumble.
    down = grid_path_inventory(clip, (3, 2), (3, 6), bts=bts, caps=InventoryCaps(space_jump=True))
    assert down is not None and (3, 4) in down and (3, 5) in down

    # Upward from bottom chamber (3, 6) to top chamber (3, 2) is blocked!
    assert grid_path_inventory(clip, (3, 6), (3, 2), bts=bts, caps=InventoryCaps(space_jump=True)) is None

    # Distance field agrees: (3, 6) cannot reach (3, 2), while (3, 2) can reach (3, 6).
    dist_top, _tr, _req = compute_distance_field(clip, (3, 2), bts=bts, caps=InventoryCaps(space_jump=True))
    dist_bot, _tr2, _req2 = compute_distance_field(clip, (3, 6), bts=bts, caps=InventoryCaps(space_jump=True))
    assert np.isinf(dist_top[6, 3])
    assert np.isfinite(dist_bot[2, 3])

    # Horizontal entry sideways into a crumble wall is also blocked.
    clip_wall, bts_wall = _open_box(8, 6)
    clip_wall[1:5, 4] = 0x8
    clip_wall[3, 4] = 0xB
    assert grid_path_inventory(clip_wall, (2, 3), (6, 3), bts=bts_wall, caps=InventoryCaps(space_jump=True)) is None


def test_under_crumble_pillar_above_quicksand_flags_needs_morph() -> None:
    clip = np.zeros((16, 60), dtype=np.uint8)
    bts = np.zeros((16, 60), dtype=np.uint8)
    clip[0:8, :] = 0x8
    clip[12:16, :] = 0x3
    bts[12:16, :] = 0x81
    for x in (50, 51, 56, 57):
        clip[8:11, x] = 0xB
        bts[8:11, x] = 0x0F
    caps = InventoryCaps(morph=True, gravity=True, space_jump=True)
    legs = build_guide_legs(clip, (46 * 16 + 8, 9 * 16 + 8), (59 * 16 + 8, 9 * 16 + 8), bts=bts, caps=caps)
    assert legs
    assert legs[0].needs_morph is True
    assert any(y == 11 * 16 + 8 for (_x, y) in legs[0].guide)


def test_morph_chimney_up_flags_bomb_or_power_bomb() -> None:
    clip, bts = _open_box(10, 8)
    # Build a Botwoon-ETank-style 1-tile morph maze with a 1-tile vertical chimney at x=6, y=3..5.
    clip[2:7, 1:9] = 0x8
    clip[5, 2:8] = 0x0  # lower morph tunnel
    clip[3:5, 6] = 0x0  # 1-tile vertical chimney up
    clip[3, 2:7] = 0x0  # upper morph tunnel
    pb_legs = build_guide_legs(
        clip, (7 * 16 + 8, 5 * 16 + 8), (2 * 16 + 8, 3 * 16 + 8),
        bts=bts, caps=InventoryCaps(morph=True, bombs=False, power_bombs=True, space_jump=True),
    )
    assert pb_legs and any(leg.needs_morph and leg.needs_power_bomb and not leg.needs_bomb for leg in pb_legs)
    bomb_legs = build_guide_legs(
        clip, (7 * 16 + 8, 5 * 16 + 8), (2 * 16 + 8, 3 * 16 + 8),
        bts=bts, caps=InventoryCaps(morph=True, bombs=True, power_bombs=True, space_jump=True),
    )
    assert bomb_legs and any(leg.needs_morph and leg.needs_bomb and not leg.needs_power_bomb for leg in bomb_legs)


def test_extensions_5_and_d_inherit_anchor_traversability() -> None:
    clip, bts = _open_box(10, 7)
    # Vertical wall at x=5, rows 1..5
    clip[1:6, 5] = 0x8
    # Put a 2x2 Super Missile block anchored at (4, 3):
    # (4,3)=0xC bts=0x0A, (5,3)=0x5 bts=-1, (4,4)=0xD bts=-1, (5,4)=0xD bts=-1 (chains to (5,3)->(4,3))
    clip[3, 4] = 0xC
    bts[3, 4] = 0x0A
    clip[3, 5] = 0x5
    bts[3, 5] = 0xFF
    clip[4, 4] = 0xD
    bts[4, 4] = 0xFF
    clip[4, 5] = 0xD
    bts[4, 5] = 0xFF

    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(supers=False)) is None
    ok = grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(supers=True))
    assert ok is not None and any(x == 5 for x, _y in ok)

    # Solid anchor (0x8) referenced by 0x5 stays solid!
    clip_solid, bts_solid = _open_box(10, 6)
    clip_solid[1:5, 5] = 0x8
    clip_solid[3, 4] = 0x8
    clip_solid[3, 5] = 0x5
    bts_solid[3, 5] = 0xFF
    assert grid_path_inventory(clip_solid, (2, 4), (7, 4), bts=bts_solid, caps=InventoryCaps(morph=True)) is None

    # Door cap (0xC bts=0x40 and locked/Bomb-Torizo cap bts=0x44) with vertical extensions (0xD) is shootable
    for cap_bts in (0x40, 0x44):
        clip_door, bts_door = _open_box(10, 7)
        clip_door[1:6, 5] = 0x8
        clip_door[2, 5] = 0xC
        bts_door[2, 5] = cap_bts
        clip_door[3, 5] = 0xD
        bts_door[3, 5] = 0xFF  # -1 -> (5, 2)
        clip_door[4, 5] = 0xD
        bts_door[4, 5] = 0xFE  # -2 -> (5, 2)
        ok_door = grid_path_inventory(clip_door, (2, 4), (7, 4), bts=bts_door, caps=InventoryCaps())
        assert ok_door is not None


@pytest.mark.parametrize(
    ("clip_val", "bts_val", "need_cap", "other_cap"),
    [
        (0xB, 0x84, InventoryCaps(speed_booster=True), InventoryCaps(screw_attack=True)),
        (0xC, 0x08, InventoryCaps(power_bombs=True), InventoryCaps(bombs=True, supers=True)),
        (0xC, 0x0A, InventoryCaps(supers=True), InventoryCaps(missiles=True, power_bombs=True)),
        (0xC, 0x10, InventoryCaps(supers=True), InventoryCaps(missiles=True, power_bombs=True)),
        (0xC, 0x0C, InventoryCaps(speed_booster=True), InventoryCaps(screw_attack=True)),
        (0xC, 0x0E, InventoryCaps(screw_attack=True), InventoryCaps()),
        (0xC, 0x0F, InventoryCaps(speed_booster=True), InventoryCaps()),
        (0xE, 0x00, InventoryCaps(grapple=True), InventoryCaps()),
        (0xF, 0x00, InventoryCaps(bombs=True), InventoryCaps(screw_attack=True)),
        (0xF, 0x00, InventoryCaps(power_bombs=True), InventoryCaps()),
        (0xF, 0x07, InventoryCaps(screw_attack=True), InventoryCaps()),
    ],
)
def test_breakable_block_bts_gating(
    clip_val: int,
    bts_val: int,
    need_cap: InventoryCaps,
    other_cap: InventoryCaps,
) -> None:
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    # 2-tile tall breakable gate so morph isn't required
    clip[3, 5] = clip_val
    bts[3, 5] = bts_val
    clip[4, 5] = clip_val
    bts[4, 5] = bts_val

    assert not is_grounded_tile(clip, bts, 5, 4, caps=other_cap)
    assert is_grounded_tile(clip, bts, 5, 4, caps=need_cap)
    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=other_cap) is None
    path = grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=need_cap)
    assert path is not None and any(x == 5 for x, _y in path)


def test_grapple_solid_bts_and_shot_block_always_shootable() -> None:
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    clip[3:5, 5] = 0xE
    bts[3:5, 5] = 0x03  # solid grapple anchor, not breakable
    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(grapple=True)) is None

    # Regular shot block (0xC bts=0x00) requires no special inventory
    clip[3:5, 5] = 0xC
    bts[3:5, 5] = 0x00
    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps()) is not None


def test_morph_tunnel_gating_and_standing_preference() -> None:
    # 1-tile-tall morph tunnel through a wall at x=5, y=4
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    clip[4, 5] = 0x0  # (5,3) is 0x8 and (5,5) is 0x8 -> 1-block-tall morph corridor

    assert grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(morph=False)) is None
    path = grid_path_inventory(clip, (2, 4), (7, 4), bts=bts, caps=InventoryCaps(morph=True))
    assert path is not None and (5, 4) in path

    legs = build_guide_legs(clip, (2 * 16 + 8, 4 * 16 + 8), (7 * 16 + 8, 4 * 16 + 8), bts=bts, caps=InventoryCaps(morph=True))
    assert len(legs) == 1
    assert legs[0].needs_morph is True

    # When both a standing (2-tile) passage and a morph tunnel exist at equal distance, prefer standing
    clip2, bts2 = _open_box(10, 8)
    clip2[1:7, 5] = 0x8
    clip2[5, 5] = 0x0  # 1-tile morph tunnel at y=5 (above (5,4)=0x8, below (5,6)=0x8? Wait: (5,6) is 0x8 below)
    clip2[6, 5] = 0x8
    clip2[2, 5] = 0x0  # 2-tile standing opening at y=2..3
    clip2[3, 5] = 0x0
    path2 = grid_path_inventory(clip2, (2, 4), (7, 4), bts=bts2, caps=InventoryCaps(morph=True))
    assert path2 is not None
    assert (5, 5) not in path2


def test_build_guide_legs_splits_up_then_down_and_down_then_up() -> None:
    # Build an inverted-U alcove (like Bubble Mountain n6): climb up left shaft, cross top, drop down right shaft
    clip, bts = _open_box(14, 12)
    # Central pillar separating left shaft (x=2..4) and right shaft (x=9..11), open across top y=1..3
    clip[4:11, 5:9] = 0x8
    # Put a bomb block at the bottom of the right shaft so only Leg 2 flags needs_bomb
    clip[9, 9:12] = 0xF
    clip[10, 9:12] = 0xF

    start_px = (2 * 16 + 8, 10 * 16 + 8)
    target_px = (11 * 16 + 8, 10 * 16 + 8)
    legs = build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=InventoryCaps(bombs=True), goal_radius_px=16,
    )
    assert len(legs) == 2
    assert isinstance(legs[0], GuideLeg)
    assert legs[0].ascending is True
    assert legs[0].needs_bomb is False
    assert legs[1].ascending is False
    assert legs[1].needs_bomb is True
    # Handoff continuity: leg 0 ends where leg 1 begins
    assert legs[0].guide[-1] == legs[1].guide[0]
    assert legs[1].goal_x == (legs[1].guide[-1][0] - 16, legs[1].guide[-1][0] + 16)
    assert legs[1].goal_y == (legs[1].guide[-1][1] - 16, legs[1].guide[-1][1] + 16)

    # Down-then-up U-valley splits into descending leg + ascending leg
    clip_u, bts_u = _open_box(14, 12)
    clip_u[1:8, 5:9] = 0x8  # ceiling pillar separating left shaft and right shaft, open at bottom y=8..10
    legs_u = build_guide_legs(
        clip_u, (2 * 16 + 8, 2 * 16 + 8), (11 * 16 + 8, 2 * 16 + 8), bts=bts_u,
    )
    assert len(legs_u) == 2
    assert legs_u[0].ascending is False
    assert legs_u[1].ascending is True

    # Pure climb stays 1 ascending leg
    clip_c, bts_c = _open_box(6, 12)
    legs_c = build_guide_legs(clip_c, (2 * 16 + 8, 10 * 16 + 8), (2 * 16 + 8, 2 * 16 + 8), bts=bts_c)
    assert len(legs_c) == 1 and legs_c[0].ascending is True


def test_gravity_ground_hugging_over_flat_floor_and_cliff() -> None:
    """Without Space Jump, Dijkstra drops off a high ledge, hugs the floor, and climbs the cliff wall."""
    # 32x16 room: floor solid at y=15 (ground air at y=14), left ledge at y=6 (x=1..4), right cliff at x=25..30, y=6..14
    clip, bts = _open_box(32, 16)
    clip[6, 1:5] = 0x8       # left ledge top is y=5 (air_height=9 above y=14!)
    clip[6:15, 25:31] = 0x8  # right cliff wall at x=25, top is y=5

    start = (2, 5)
    target = (27, 5)
    path = grid_path_inventory(clip, start, target, bts=bts, caps=InventoryCaps())
    assert path is not None
    # Must drop down onto the floor (y=14) across the open chasm (x=8..22), never float horizontally at y=5
    mid_chasm = [y for x, y in path if 8 <= x <= 22]
    assert mid_chasm and all(y == 14 for y in mid_chasm)
    # Must climb up right along the cliff wall (x in 23..24) rather than in open air
    climb_xs = [x for x, y in path if x >= 15 and 6 <= y <= 13]
    assert climb_xs and all(x in (23, 24) for x in climb_xs)

    legs = build_guide_legs(clip, (2 * 16 + 8, 5 * 16 + 8), (27 * 16 + 8, 5 * 16 + 8), bts=bts, caps=InventoryCaps())
    assert len(legs) == 2
    assert legs[0].ascending is False
    assert legs[0].needs_wall_jump is False
    assert legs[1].ascending is True
    assert legs[1].needs_wall_jump is True
    # Handoff at base of cliff is grounded!
    hx, hy = legs[0].guide[-1]
    assert is_grounded_tile(clip, bts, hx // 16, hy // 16)


def test_falling_vs_open_air_climb_vs_wall_climb_and_hi_jump() -> None:
    """Falling down a shaft is cheap, climbing open mid-air routes to walls, and Hi-Jump raises jump reach."""
    # Wide tall room (22x16): center x=11 is far from side walls x=0 and x=21
    clip, bts = _open_box(22, 16)
    top_px = (11 * 16 + 8, 2 * 16 + 8)
    bot_px = (11 * 16 + 8, 14 * 16 + 8)

    # Falling straight down open center is cheap (~12 tiles * 1.0)
    df_down, _, _ = compute_distance_field(clip, bot_px, bts=bts, caps=InventoryCaps())
    df_up, _, _ = compute_distance_field(clip, top_px, bts=bts, caps=InventoryCaps())
    fall_cost = float(df_down[2, 11])
    climb_cost = float(df_up[14, 11])
    assert fall_cost == pytest.approx(12.0, abs=0.05)
    assert climb_cost > fall_cost * 3.0

    # Falling path goes straight down x=11; climbing path detours to wall (x<=2 or x>=19) to wall-jump
    path_down = grid_path_inventory(clip, (11, 2), (11, 14), bts=bts, caps=InventoryCaps())
    assert path_down is not None
    assert all(x == 11 for x, _y in path_down)

    # Put a solid ceiling ledge at top-left so wall-climb reaches (2, 2) easily
    clip_w, bts_w = _open_box(22, 16)
    path_up = grid_path_inventory(clip_w, (11, 14), (2, 2), bts=bts_w, caps=InventoryCaps())
    assert path_up is not None
    # Walks along the ground (y=14) to the left wall before climbing up along x=1..2
    assert any(x <= 2 and y == 14 for x, y in path_up)
    legs_up = build_guide_legs(clip_w, (11 * 16 + 8, 14 * 16 + 8), (2 * 16 + 8, 2 * 16 + 8), bts=bts_w)
    assert any(leg.ascending and leg.needs_wall_jump for leg in legs_up)

    # 6-tile cliff: exceeds base jump (5 tiles -> needs_wall_jump=True) but within Hi-Jump (7 tiles -> False)
    clip_hj, bts_hj = _open_box(14, 12)
    clip_hj[5:11, 8:13] = 0x8  # cliff top at y=4, floor at y=10 -> 6-tile climb (96px)
    legs_base = build_guide_legs(
        clip_hj, (3 * 16 + 8, 10 * 16 + 8), (10 * 16 + 8, 4 * 16 + 8), bts=bts_hj, caps=InventoryCaps(hi_jump=False),
    )
    legs_hi = build_guide_legs(
        clip_hj, (3 * 16 + 8, 10 * 16 + 8), (10 * 16 + 8, 4 * 16 + 8), bts=bts_hj, caps=InventoryCaps(hi_jump=True),
    )
    assert len(legs_base) == 1 and legs_base[0].needs_wall_jump is True
    assert len(legs_hi) == 1 and legs_hi[0].needs_wall_jump is False


def test_space_jump_allows_direct_midair_paths_without_wall_jump() -> None:
    """With Space Jump, Dijkstra flies directly across high open air and sets needs_wall_jump=False."""
    clip, bts = _open_box(32, 16)
    clip[6, 1:5] = 0x8       # left ledge (y=5)
    clip[6:15, 25:31] = 0x8  # right cliff (y=5)

    caps_sj = InventoryCaps(space_jump=True)
    path = grid_path_inventory(clip, (2, 5), (27, 5), bts=bts, caps=caps_sj)
    assert path is not None
    # Flies directly across at y=5 without dropping to the floor (y=14)
    assert all(y <= 6 for _x, y in path)

    legs = build_guide_legs(clip, (2 * 16 + 8, 5 * 16 + 8), (27 * 16 + 8, 5 * 16 + 8), bts=bts, caps=caps_sj)
    assert all(not leg.needs_wall_jump for leg in legs)

    # Tall shaft climb with Space Jump also sets needs_wall_jump=False
    clip_s, bts_s = _open_box(22, 16)
    legs_s = build_guide_legs(
        clip_s, (11 * 16 + 8, 14 * 16 + 8), (11 * 16 + 8, 2 * 16 + 8), bts=bts_s, caps=caps_sj,
    )
    assert len(legs_s) == 1
    assert legs_s[0].ascending is True
    assert legs_s[0].needs_wall_jump is False


def test_wall_climb_overhang_and_ceiling_slope_penalty_prefers_open_chimney() -> None:
    """Wall-climb tiles under solid overhangs or ceiling slopes incur +3.0 cost so open chimneys win."""
    # Two parallel tall chimneys separated by a central wall (2-tile standing corridor at bottom y=13..14):
    # Left chimney (cols 1..4) has 3 ceiling-slope overhangs; right chimney (cols 10..13) is clear.
    clip, bts = _open_box(15, 16)
    clip[3:13, 5:10] = 0x8  # central pillar separating left chimney (x=1..4) and right chimney (x=10..13)
    # Place ceiling slopes (clip=0x1, bts=0x80) across the left chimney at rows 5, 8, 11.
    for r in (5, 8, 11):
        clip[r, 1:5] = 0x1
        bts[r, 1:5] = 0x80  # ceiling slope

    grid = _build_physics_grid(clip, bts, InventoryCaps(), allow_spikes=False)
    # Directly 1-2 rows below a ceiling slope in wall-climb air gets +3.0 penalty vs matching clear chimney tile.
    assert grid.step_cost[6, 4] == pytest.approx(grid.step_cost[6, 10] + 3.0, abs=0.05)
    assert grid.step_cost[7, 4] == pytest.approx(grid.step_cost[7, 10] + 3.0, abs=0.05)
    # Floor slopes (bts & 0x80 == 0) must NOT trigger the overhang penalty.
    clip_fl, bts_fl = clip.copy(), bts.copy()
    bts_fl[5, 4] = 0x12
    bts_fl[5, 3] = 0x12
    grid_fl = _build_physics_grid(clip_fl, bts_fl, InventoryCaps(), allow_spikes=False)
    assert grid_fl.step_cost[6, 4] < grid.step_cost[6, 4]

    # Starting centered at bottom (7, 14) climbing to centered top (7, 2): prefers clear right chimney (x >= 10)!
    path = grid_path_inventory(clip, (7, 14), (7, 2), bts=bts, caps=InventoryCaps())
    assert path is not None
    mid_climb_xs = [x for x, y in path if 4 <= y <= 11]
    assert mid_climb_xs and all(x >= 10 for x in mid_climb_xs)

    # Purely additive: a tile under an overhang remains reachable when it is the only route.
    clip_only = clip.copy()
    clip_only[6, 10:14] = 0x8  # seal off right chimney
    path_only = grid_path_inventory(clip_only, (7, 14), (7, 2), bts=bts, caps=InventoryCaps())
    assert path_only is not None and path_only[-1] == (7, 2)


def test_guide_leg_speed_booster_and_grapple_flags() -> None:
    clip, bts = _open_box(10, 6)
    clip[1:5, 5] = 0x8
    clip[3:5, 5] = 0xC
    bts[3:5, 5] = 0x0C  # speed booster block
    legs_spd = build_guide_legs(
        clip, (2 * 16 + 8, 4 * 16 + 8), (7 * 16 + 8, 4 * 16 + 8),
        bts=bts, caps=InventoryCaps(speed_booster=True),
    )
    assert len(legs_spd) == 1
    assert legs_spd[0].needs_speed_booster is True
    assert legs_spd[0].needs_grapple is False

    clip[3:5, 5] = 0xE
    bts[3:5, 5] = 0x00  # breakable grapple block
    legs_grp = build_guide_legs(
        clip, (2 * 16 + 8, 4 * 16 + 8), (7 * 16 + 8, 4 * 16 + 8),
        bts=bts, caps=InventoryCaps(grapple=True),
    )
    assert len(legs_grp) == 1
    assert legs_grp[0].needs_grapple is True
    assert legs_grp[0].needs_speed_booster is False


def test_grounded_helpers_and_split_long_guide_legs() -> None:
    clip, bts = _open_box(40, 14)
    # Floor slope at (5, 11) (bts=0x12) and ceiling slope at (5, 3) (bts=0x80)
    clip[11, 5] = 0x1
    bts[11, 5] = 0x12
    clip[3, 5] = 0x1
    bts[3, 5] = 0x80
    # 1-tile morph tunnel at (10, 12) with solid above (10, 11) and below (10, 13)
    clip[11, 10] = 0x8

    assert is_grounded_tile(clip, bts, 2, 12) is True   # above y=13 solid floor
    assert is_grounded_tile(clip, bts, 2, 8) is False   # mid-air
    assert is_grounded_tile(clip, bts, 0, 12) is False  # solid wall
    assert is_grounded_tile(clip, bts, 5, 11) is True   # floor slope
    assert is_grounded_tile(clip, bts, 5, 3) is False   # ceiling slope in air
    assert is_grounded_tile(clip, bts, 10, 12, caps=InventoryCaps(morph=False)) is False
    assert is_grounded_tile(clip, bts, 10, 12, caps=InventoryCaps(morph=True)) is True

    # snap_split_point_to_ground avoids mid-air waypoint idx=2 and snaps to grounded idx=1 or idx=3
    pts = (
        (2 * 16 + 8, 12 * 16 + 8),   # 0: grounded
        (12 * 16 + 8, 12 * 16 + 8),  # 1: grounded
        (18 * 16 + 8, 5 * 16 + 8),   # 2: mid-air!
        (24 * 16 + 8, 12 * 16 + 8),  # 3: grounded
        (35 * 16 + 8, 12 * 16 + 8),  # 4: grounded
    )
    snapped = snap_split_point_to_ground(clip, bts, pts, 2)
    assert snapped in (1, 3)
    assert is_grounded_tile(clip, bts, pts[snapped][0] // 16, pts[snapped][1] // 16)

    # split_long_guide_legs splits a long run + climb at the grounded base of the climb
    long_leg = GuideLeg(
        guide=(
            (2 * 16 + 8, 12 * 16 + 8),
            (30 * 16 + 8, 12 * 16 + 8),  # grounded cliff base, ~448px from start
            (30 * 16 + 8, 6 * 16 + 8),   # mid-air on climb
            (30 * 16 + 8, 2 * 16 + 8),   # top of climb
        ),
        ascending=True,
        needs_morph=False,
        needs_bomb=False,
        needs_shoot=False,
        needs_power_bomb=False,
        needs_super=False,
        goal_x=(30 * 16 - 16, 30 * 16 + 32),
        goal_y=(2 * 16 - 16, 2 * 16 + 32),
        needs_wall_jump=True,
    )
    split = split_long_guide_legs(clip, bts, [long_leg], max_arc_px=500.0)
    assert len(split) == 2
    assert split[0].ascending is False
    assert split[0].needs_wall_jump is False
    assert split[0].guide[-1] == (30 * 16 + 8, 12 * 16 + 8)
    assert is_grounded_tile(clip, bts, split[0].guide[-1][0] // 16, split[0].guide[-1][1] // 16)
    assert split[1].ascending is True
    assert split[1].needs_wall_jump is True
    assert split[1].goal_x == long_leg.goal_x and split[1].goal_y == long_leg.goal_y


def test_compute_distance_field_accuracy_and_monotonicity() -> None:
    """compute_distance_field matches forward Dijkstra exactly and decreases monotonically along paths."""
    clip, bts = _open_box(24, 14)
    # Build a cliff + sealed pocket
    clip[6:13, 12:15] = 0x8  # wall/pillar in middle (open across top y=1..5)
    clip[1:13, 20] = 0x8     # seals off x=21..22 as unreachable

    caps = InventoryCaps()
    target_px = (18 * 16 + 8, 12 * 16 + 8)
    dist_grid, traversable, req = compute_distance_field(clip, target_px, bts=bts, caps=caps)
    assert dist_grid.shape == clip.shape and dist_grid.dtype == np.float32
    assert traversable.shape == clip.shape and req.shape == clip.shape
    assert dist_grid[12, 18] == pytest.approx(0.0)
    assert np.isinf(dist_grid[0, 0])    # solid border
    assert np.isinf(dist_grid[12, 21])  # sealed unreachable pocket

    grid = _build_physics_grid(clip, bts, caps, False)
    for start_blk in ((2, 12), (2, 3), (11, 12), (16, 2)):
        path = _dijkstra_grid(grid.traversable, grid.step_cost, start_blk, (18, 12), fall_cost=grid.fall_cost)
        assert path is not None
        fwd_cost = sum(
            float(grid.fall_cost[y1, x1] if y1 > y0 else grid.step_cost[y1, x1])
            for (x0, y0), (x1, y1) in zip(path, path[1:])
        )
        assert float(dist_grid[start_blk[1], start_blk[0]]) == pytest.approx(fwd_cost, rel=1e-4, abs=1e-3)
        # Strictly monotonically decreasing along the optimal path
        for (x0, y0), (x1, y1) in zip(path, path[1:]):
            assert float(dist_grid[y1, x1]) < float(dist_grid[y0, x0])


@pytest.mark.rom
def test_rom_landing_site_ground_hugging_and_spire_wall_jump() -> None:
    """Live ROM verification: Landing Site n2->n4 and n5->n4 hug the floor and flag needs_wall_jump."""
    root = Path(__file__).resolve().parents[3]
    rom_path = root / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    state_path = root / "roms" / "maprando" / "seed_1" / "boot_landing.state"
    if not (rom_path.is_file() and state_path.is_file()):
        pytest.skip("roms/maprando/seed_1 ROM or state not present")

    from retro_harness.env import read_state_bytes
    from super_metroid import ram
    from super_metroid.dev.common import make_maprando_env

    env = make_maprando_env(rom_path, skip_dsp=True)
    try:
        env.reset()
        env.em.set_state(read_state_bytes(state_path))
        st = ram.parse_env_state(env)
        cd = ram.read_room_clipdata(env)
        caps = inventory_caps_from_state(st)
    finally:
        env.close()

    legs_n2 = build_guide_legs(cd.clip, (8, 1160), (2296, 1160), bts=cd.bts, caps=caps, goal_radius_px=24)
    assert len(legs_n2) >= 2
    # Approach leg walks on ground (y >= 1192) across the open basin under/past the Gunship (x=1000..1600)
    basin_ys = [y for leg in legs_n2 for x, y in leg.guide if 1000 <= x <= 1560]
    assert basin_ys and all(y >= 1192 for y in basin_ys)
    # Climbing leg up the east spire flags needs_wall_jump=True
    assert any(leg.ascending and leg.needs_wall_jump for leg in legs_n2)

    legs_n5 = build_guide_legs(cd.clip, (st.samus_x, st.samus_y), (2296, 1160), bts=cd.bts, caps=caps, goal_radius_px=24)
    assert len(legs_n5) >= 2
    # Past the Gunship nose overhang drop (x > 1256) through the spire base (x=1640), path stays grounded at y >= 1192
    basin_ys_n5 = [y for leg in legs_n5 for x, y in leg.guide if 1256 < x <= 1640 and leg is legs_n5[0]]
    assert basin_ys_n5 and all(y >= 1192 for y in basin_ys_n5)
    assert any(leg.ascending and leg.needs_wall_jump for leg in legs_n5)


# ------------------------------------------------------------ beam.py tests
def _spec(**kw: Any) -> beam.BeamSpec:
    base = dict(
        room=0xA7DE,
        guide=((100, 300), (100, 100), (200, 100), (200, 300)),
        chords=("R",),
        goal_x=(190, 210),
        goal_y=(290, 310),
    )
    return beam.BeamSpec(**(base | kw))


def _feat(**kw: Any) -> dict[str, Any]:
    return {
        "x": 100.0,
        "y": 300.0,
        "gs": 8,
        "room": 0xA7DE,
        "E": 99,
        "pose": 1,
        "vdir": 0,
        "mx": 0,
        "spd": 0.0,
        "yspd": 0.0,
    } | kw


def test_segment_climbing_follow_and_rank(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _spec(max_drop=32, miss_cost=60.0, segment_climbing=True)

    # On ascending segment: dropping 60px below footing fails held=False
    f0 = beam.start_footing(_feat(x=100.0, y=200.0))
    _f1, held_asc = beam.follow(spec, f0, _feat(x=100.0, y=260.0, vdir=2, yspd=2.0, pose=25), ascending=True)
    assert held_asc is False

    # On descending segment: dropping 60px below footing is allowed and resets fy=y without adding misses
    f_desc, held_desc = beam.follow(spec, f0, _feat(x=200.0, y=260.0, vdir=2, yspd=2.0, pose=25), ascending=False)
    assert held_desc is True
    assert f_desc.y == 260
    assert f_desc.misses == 0

    # In _rank: entering descending segment (seg 2: (200,100)->(200,300)) resets footing baseline and skips miss_cost
    cum = beam._guide_cum(spec.guide)
    stance_with_miss = beam.Footing(100, 100, True, 100, 2, False, False, 90)
    score_seg, _key, j_seg, new_stance = beam._rank(
        spec, cum, 1, 99, _feat(x=200.0, y=180.0, vdir=2, yspd=2.0, pose=25), stance_with_miss,
    )
    assert j_seg == 2
    assert new_stance.y == 180

    # Compare against legacy segment_climbing=False which charges miss_cost=60*2=120
    spec_legacy = replace(spec, segment_climbing=False)
    score_leg, _key2, _j2, leg_stance = beam._rank(
        spec_legacy, cum, 1, 99, _feat(x=200.0, y=180.0, vdir=2, yspd=2.0, pose=25), stance_with_miss,
    )
    assert leg_stance.y == 100
    assert score_seg == pytest.approx(score_leg + 120.0)


def test_segment_climbing_expand_and_footing_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    # Guide: seg 0 climbs (100,300)->(100,100), seg 1 crosses (100,100)->(200,100), seg 2 drops (200,100)->(200,300)
    spec = _spec(chunk=1, max_drop=32, miss_cost=60.0, footing_quota=0.5, segment_climbing=True)
    env = SimpleNamespace(em=SimpleNamespace(set_state=lambda _: None), get_ram=lambda: None)
    monkeypatch.setattr(beam, "_WORKER", dict(env=env, spec=spec, chords=[beam.chord("R")]))

    # Falling 60px below footing on seg 0 (ascending) is pruned
    f_start_asc = beam.start_footing(_feat(x=100.0, y=200.0))
    monkeypatch.setattr(beam, "_step", lambda *_: _feat(x=100.0, y=260.0, vdir=2, yspd=2.0, pose=25))
    _, _, _, hits_asc, cands_asc = beam._expand((0, b"s", None, f_start_asc, 0, (99, 0, None), None))
    assert hits_asc == [] and cands_asc == []

    # Falling 60px below footing on seg 2 (descending) is kept and resets footing y=260
    f_start_desc = beam.start_footing(_feat(x=200.0, y=200.0))
    monkeypatch.setattr(beam, "_step", lambda *_: _feat(x=200.0, y=260.0, vdir=2, yspd=2.0, pose=25))
    _, _, _, hits_desc, cands_desc = beam._expand((0, b"s", None, f_start_desc, 2, (99, 0, None), None))
    assert hits_desc == [] and len(cands_desc) == 1
    assert cands_desc[0][3].y == 260

    # Verify footing_quota in beam_search only reserves slots for ascending-segment candidates
    chosen_segs: list[int] = []

    class _QuotaPool:
        def __init__(self) -> None:
            self.step = 0

        def apply(self, fn: Any, args: tuple[Any, ...]) -> dict[str, Any]:
            return _feat(x=100.0, y=300.0)

        def map(self, fn: Any, batch: list[Any], chunksize: int = 1) -> list[Any]:
            self.step += 1
            if self.step == 1:
                # 3 candidates for width=2, footing_quota=0.5 (share=1):
                # - desc_high: on seg 2 (descending), highest score=100, very low y=50 (would win footed if unfiltered)
                # - desc_mid: on seg 2 (descending), score=90, y=60
                # - asc_low: on seg 0 (ascending), lower score=10, y=200 -> MUST get the 1 ascending footing_quota seat!
                cands = [
                    (100.0, (1, 1, 1, 0, 0, 0, 0, 99, None, None, 3, False), 2, beam.Footing(200, 50, False, 50, 0, False, False, 50), 0),
                    (90.0, (2, 2, 1, 0, 0, 0, 0, 99, None, None, 3, False), 2, beam.Footing(200, 60, False, 60, 0, False, False, 60), 0),
                    (10.0, (3, 3, 1, 0, 0, 0, 0, 99, None, None, 12, False), 0, beam.Footing(100, 200, False, 200, 0, False, False, 200), 0),
                ]
                return [(0, b"blob", 99, [], cands)]
            chosen_segs.extend(job[4] for job in batch)
            return [(i, b"blob", 99, [], []) for i in range(len(batch))]

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

    monkeypatch.setattr(beam, "get_pool", lambda key, jobs, factory: (_QuotaPool(), False))
    monkeypatch.setattr(beam, "_make_search_factory", lambda *a, **kw: "f")
    spec_q = _spec(width=2, chunk=1, max_frames=2, max_drop=32, footing_quota=0.5, segment_climbing=True)
    beam.beam_search(b"state", spec_q, keep=1)
    assert sorted(chosen_segs) == [0, 2]


def test_lookahead_segs_controls_progress_window() -> None:
    guide = ((0, 0), (30, 0), (60, 0), (90, 0), (120, 0), (150, 0))
    cum = beam._guide_cum(guide)
    spec_default = _spec(guide=guide, tube=48.0, lookahead_segs=3)
    spec_wide = _spec(guide=guide, tube=48.0, lookahead_segs=5)

    # Point at x=135 is on segment 4; from seg=0, lookahead=3 checks [0,1,2] (max x=90 -> dist 45)
    # whereas lookahead=5 checks [0,1,2,3,4] and snaps right onto seg 4 (dist 0)!
    _along3, j3, dist3 = beam._progress(spec_default, cum, 0, 135.0, 0.0)
    _along5, j5, dist5 = beam._progress(spec_wide, cum, 0, 135.0, 0.0)
    assert j3 == 2 and dist3 == pytest.approx(45.0)
    assert j5 == 4 and dist5 == pytest.approx(0.0)


def test_inventory_chords_and_watch() -> None:
    base = beam.inventory_chords(InventoryCaps())
    assert "-" in base and "L+B+A" in base and "L+X" in base
    for dash_shoot in ("L+B+X", "R+B+X", "L+B+A+X", "R+B+A+X"):
        assert dash_shoot in base
    assert "L+A/L/L" not in base
    assert "D/-/-" not in base
    assert "X/-/-" not in base
    assert "SE/-/-" not in base

    # Full capabilities + all leg flags
    full_caps = InventoryCaps(space_jump=True, morph=True, bombs=True)
    chords = beam.inventory_chords(
        full_caps,
        ascending=True,
        needs_morph=True,
        needs_bomb=True,
        needs_shoot=True,
        needs_select=True,
    )
    for expected in ("L+A/L/L", "R+A/R/R", "A/-/-", "D/-/-", "D+A", "U/-/-", "D+L", "D+R",
                     "X/-/-", "L+X/L/L", "R+X/R/R", "SE/-/-", "Y/-/-"):
        assert expected in chords
    # Every chord parses cleanly via chord_cycle
    for c in chords:
        arr = beam.chord_cycle(c)
        assert arr.ndim == 2 and arr.shape[1] == 12

    # Gating: needs_morph without morph capability does NOT add morph chords
    no_morph = beam.inventory_chords(InventoryCaps(morph=False, bombs=False), needs_morph=True, needs_bomb=True)
    assert "D/-/-" not in no_morph
    assert "X/-/-" not in no_morph

    assert beam.inventory_watch() == ()
    assert beam.inventory_watch(needs_select=True) == ((0x09D2, 1),)
    assert beam.inventory_watch(needs_speed=True) == ((0x0B3E, 1), (0x0A68, 4))
    assert beam.inventory_watch(needs_spikes=True) == ((0x18A8, 4),)
    assert beam.inventory_watch(needs_select=True, needs_speed=True, needs_spikes=True) == (
        (0x09D2, 1),
        (0x0B3E, 1),
        (0x0A68, 4),
        (0x18A8, 4),
    )


def test_beam_and_race_rom_path_plumbing(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_keys: list[tuple[Any, ...]] = []
    seen_factory_args: list[tuple[Any, ...]] = []

    class _FakePool:
        def apply(self, fn: Any, args: tuple[Any, ...]) -> dict[str, Any]:
            return _feat(x=100.0, y=300.0)

        def map(self, fn: Any, batch: list[Any], chunksize: int = 1) -> list[Any]:
            # Return immediate hit on first node
            return [(0, b"blob", 99, [(0, 1, 99, _feat(x=200.0, y=300.0))], [])]

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

    def _fake_get_pool(key: tuple[Any, ...], jobs: int, factory: Any) -> tuple[_FakePool, bool]:
        seen_keys.append(key)
        return _FakePool(), False

    def _fake_make_factory(backend: str, *, skip_dsp: bool, rom_path: str | None) -> str:
        seen_factory_args.append((backend, skip_dsp, rom_path))
        return "factory"

    monkeypatch.setattr(beam, "get_pool", _fake_get_pool)
    monkeypatch.setattr(beam, "_make_search_factory", _fake_make_factory)

    spec = _spec(rom_path="/tmp/rando_seed.sfc", max_frames=3, extra_frames=0)
    hits = beam.beam_search(b"snes9x_state", spec, keep=1)
    assert len(hits) == 1
    assert seen_keys == [("snes9x", True, "/tmp/rando_seed.sfc")]
    assert seen_factory_args == [("snes9x", True, "/tmp/rando_seed.sfc")]

    # ClearSpec accepts rom_path
    cspec = beam.ClearSpec(room=0x91F8, targets=(0xE4BF,), exit_x=100, rom_path="/tmp/rando_seed.sfc")
    assert cspec.rom_path == "/tmp/rando_seed.sfc"

    # race_map inherits rom_path from session.env.rom_path through the production get_pool path
    captured_race: list[tuple[Any, Any]] = []

    class _FakeRacePool:
        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

        def map(self, fn: Any, tasks: list[Any], chunksize: int = 1) -> list[Any]:
            return [42 for _ in tasks]

    def _fake_race_get_pool(key: Any, jobs: int, factory: Any) -> tuple[_FakeRacePool, bool]:
        captured_race.append((key, factory.rom_path))
        return _FakeRacePool(), True

    monkeypatch.setattr(race, "get_pool", _fake_race_get_pool)
    fake_session = SimpleNamespace(
        env=SimpleNamespace(em=SimpleNamespace(get_state=lambda: b"state"), rom_path="/tmp/rando_seed.sfc"),
        state=None,
    )
    res = race.race_map(fake_session, lambda env, job: job, [1, 2])
    assert res == [42, 42]
    assert captured_race == [(("snes9x", True, "/tmp/rando_seed.sfc"), "/tmp/rando_seed.sfc")]


# ------------------------------------------------------------ door_exit tests
class _FakeSession:
    def __init__(self, state: Any, transitions: list[Any]) -> None:
        self.state = state
        self.frame = int(state.frame)
        self._transitions = list(transitions)
        self._idx = 0

    def step(self, action: np.ndarray, reason: str = "") -> Any:
        del action, reason
        self.frame += 1
        if self._idx < len(self._transitions):
            self.state = self._transitions[self._idx]
            self._idx += 1
        else:
            self.state = replace(self.state, frame=self.frame)
        return self.state


def test_dash_exit_horizontal_randomized_exit_when_allowed_rooms_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = replace(
        parse_state(np.zeros(0x10000, dtype=np.uint8)),
        room_id=0x91F8,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        health=99,
        facing=FACING_LEFT,
        movement_type=1,
        pose=10,
        samus_x=100,
        samus_y=187,
    )
    # Door transitions to an arbitrary randomized destination room 0xBEEF!
    transitions = [
        replace(base, frame=1, samus_x=60),
        replace(base, frame=2, samus_x=20, game_state=9, door_transition=1),
        replace(base, frame=3, room_id=0xBEEF, game_state=11, door_transition=1),
        replace(base, frame=4, room_id=0xBEEF, samus_x=900, samus_y=200, game_state=8, door_transition=0),
    ]

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        for _ in range(frames):
            sess.step(np.zeros(12, dtype=np.int8), reason)
        return sess.state

    monkeypatch.setattr(door_exit, "hold", _hold)

    # With allowed_rooms=None and target_room=None, any room != start_room_id succeeds
    traces: list[DoorExitTrace] = []
    out = door_exit.dash_exit_horizontal(
        _FakeSession(base, transitions),
        None,
        door_exit.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=None, timeout=20),
        label="rando_exit",
        trace_out=traces,
    )
    assert out.room_id == 0xBEEF
    assert traces[0].target_room == 0xBEEF
    assert traces[0].room_flip_frame == 3
    assert traces[0].settled_frame == 4

    # Death is still guarded even when allowed_rooms=None
    dead_transitions = [
        replace(base, frame=1, health=0, phase=GameplayPhase.DEATH_OR_GAME_OVER),
    ]
    with pytest.raises(RuntimeError, match="Samus died"):
        door_exit.dash_exit_horizontal(
            _FakeSession(base, dead_transitions),
            None,
            door_exit.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=None, timeout=20),
            label="rando_dead",
        )

    # Explicit allowed_rooms still rejects unexpected randomized rooms identically
    with pytest.raises(RuntimeError, match="unexpected room"):
        door_exit.dash_exit_horizontal(
            _FakeSession(base, transitions),
            0x92FD,
            door_exit.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=(0x91F8, 0x92FD), timeout=20),
            label="strict_exit",
        )


def test_shaft_climb_prefers_stepping_platforms_over_overhang_wall() -> None:
    """Without Hi-Jump/Space Jump, a tall shaft climb uses 4-tile stepping platforms rather than an overhang."""
    clip, bts = _open_box(16, 22)
    # Left wall (x=1) has an overhang ceiling jutting out at y=10 (x=1..4) that blocks straight wall-jump.
    clip[10, 1:5] = 0x8
    # Center-right stepping platforms spaced 4 tiles apart (within base jump reach = 4 tiles).
    clip[17, 7:11] = 0x8
    clip[13, 8:12] = 0x8
    clip[9, 7:11] = 0x8
    clip[5, 8:12] = 0x8

    path = grid_path_inventory(clip, (8, 20), (9, 4), bts=bts, caps=InventoryCaps())
    assert path is not None
    # Path should step onto the middle platforms (x in 7..11) rather than going under the left overhang (x<=3, y=11).
    assert any(7 <= x <= 11 and y == 16 for x, y in path)
    assert any(7 <= x <= 11 and y == 12 for x, y in path)
    assert not any(x <= 3 and 9 <= y <= 12 for x, y in path)


def test_split_long_guide_legs_avoids_enemy_occupied_handoff() -> None:
    """split_long_guide_legs skips grounded climb bases occupied by a live enemy."""
    clip, bts = _open_box(40, 14)
    pts = (
        (2 * 16 + 8, 12 * 16 + 8),
        (16 * 16 + 8, 12 * 16 + 8),  # grounded, ~224px
        (24 * 16 + 8, 12 * 16 + 8),  # grounded, ~352px (safe alternative)
        (30 * 16 + 8, 12 * 16 + 8),  # grounded climb base, ~448px (enemy directly overhead!)
        (30 * 16 + 8, 6 * 16 + 8),
        (30 * 16 + 8, 2 * 16 + 8),
    )
    long_leg = GuideLeg(
        guide=pts,
        ascending=True,
        needs_morph=False,
        needs_bomb=False,
        needs_shoot=False,
        needs_power_bomb=False,
        needs_super=False,
        goal_x=(30 * 16 - 16, 30 * 16 + 32),
        goal_y=(2 * 16 - 16, 2 * 16 + 32),
        needs_wall_jump=True,
    )
    enemy_at_base = (30 * 16 + 8, 12 * 16 - 16)  # 24px above climb base
    split = split_long_guide_legs(
        clip, bts, [long_leg], max_arc_px=500.0, avoid_px=(enemy_at_base,), avoid_radius_px=48.0
    )
    assert len(split) >= 2
    assert split[0].guide[-1] != pts[3]
    dx = split[0].guide[-1][0] - enemy_at_base[0]
    dy = split[0].guide[-1][1] - enemy_at_base[1]
    assert (dx * dx + dy * dy) ** 0.5 >= 48.0


def test_bomb_block_cost_prefers_open_air_detour() -> None:
    """Open air bypasses a horizontal 0xF bomb ceiling rather than mid-air bombing through it."""
    clip, bts = _open_box(16, 12)
    # Horizontal shelf at y=6 with 0xF bomb blocks at x=4..7 and open air at x=12..14 (Red Tower shape).
    clip[6, 1:12] = 0x8
    clip[6, 4:8] = 0xF
    path = grid_path_inventory(
        clip, (5, 9), (5, 3), bts=bts, caps=InventoryCaps(morph=True, bombs=True, space_jump=True),
    )
    assert path is not None
    # Must fly around the open air at x>=12 instead of bombing through (5, 6).
    assert any(x >= 12 and y == 6 for x, y in path)
    assert not any(4 <= x <= 7 and y == 6 for x, y in path)


def test_ceiling_slope_tile_incurs_extra_cost_prefers_open_column() -> None:
    """Ceiling slope tiles (clip=0x1, bts&0x80) incur extra cost so paths use adjacent open columns."""
    clip, bts = _open_box(12, 12)
    clip[6, 6:11] = 0x8
    clip[6, 5] = 0x1
    bts[6, 5] = 0x80  # ceiling slope at (5, 6); open column is x=4
    path = grid_path_inventory(clip, (5, 9), (5, 3), bts=bts, caps=InventoryCaps(space_jump=True))
    assert path is not None
    assert (5, 6) not in path
    assert any(x <= 4 and y == 6 for x, y in path)


def test_pinched_ceiling_slope_above_solid_excluded_from_physics_grid() -> None:
    """Ceiling slopes sitting directly atop solid/breakable tiles have <12px clearance and are blocked."""
    clip, bts = _open_box(10, 8)
    clip[4, 4] = 0x1
    bts[4, 4] = 0x80  # ceiling slope directly above solid (4, 5)
    clip[5, 4] = 0x8
    clip[2, 4] = 0x1
    bts[2, 4] = 0x80  # open ceiling slope above air (4, 3)

    grid = _build_physics_grid(clip, bts, InventoryCaps(morph=True), allow_spikes=False)
    assert bool(grid.traversable[4, 4]) is False
    assert bool(grid.traversable[2, 4]) is True


def test_vertical_climb_maintains_overhang_lateral_clearance() -> None:
    """Vertical Space-Jump climb around a ceiling/slope overhang keeps >=1-tile lateral margin."""
    clip, bts = _open_box(24, 24)
    # Amphitheatre-shaped overhang at y=8, x=11..20 with ceiling slope at lip (11, 8).
    clip[8, 12:21] = 0x8
    clip[8, 11] = 0x1
    bts[8, 11] = 0x80
    caps = InventoryCaps(space_jump=True)
    legs = build_guide_legs(
        clip, (10 * 16 + 8, 20 * 16 + 8), (18 * 16 + 8, 5 * 16 + 8), bts=bts, caps=caps
    )
    assert legs
    # Path climbing past y=8 must shift left to x<=9 (at least 1 full open tile from lip x=11),
    # never routing straight up at x=10 flush against the overhang corner (11, 8).
    path = grid_path_inventory(clip, (10, 20), (18, 5), bts=bts, caps=caps)
    assert path is not None
    assert (10, 8) not in path
    assert any(x <= 9 and y == 8 for x, y in path)


def test_flat_ceiling_not_marked_near_wall() -> None:
    """Flat horizontal ceilings are not climbable vertical walls (The Moat / Swiss Cheese)."""
    clip, bts = _open_box(20, 14)
    # Suspended horizontal ceiling beam at y=4, x=5..14 (open air above and below).
    clip[4, 5:15] = 0x8
    grid = _build_physics_grid(clip, bts, InventoryCaps(wall_jump=True), allow_spikes=False)
    # Interior tiles directly under the flat ceiling must NOT be marked near_wall.
    for x in range(6, 14):
        assert bool(grid.near_wall[5, x]) is False
    # True vertical room walls at x=0 and x=19 STILL mark adjacent air tiles x=1, x=18 near_wall.
    assert bool(grid.near_wall[7, 1]) is True
    assert bool(grid.near_wall[7, 18]) is True






