"""Offline unit tests for Map Rando movement, climbing, and pathfinding fixes."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from super_metroid import ram
from super_metroid.direct_weights.circuit_compiler import BTN, N_BUTTONS
from super_metroid.maprando import reactive_nav as rnav
from super_metroid.rooms import pathfind


def _put_u16(buf: np.ndarray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


def _make_wram(
    *,
    width: int = 16,
    height: int = 16,
    samus_x: int = 80,
    samus_y: int = 80,
    collected_items: int = 0,
    missiles: int = 0,
    supers: int = 0,
    pbs: int = 0,
    selected_item: int = 0,
    facing: int = ram.FACING_RIGHT,
    movement_type: int = 0,
    pose: int = 0x01,
    vertical_dir: int = 0,
    velocity_y: int = 0,
    health: int = 99,
) -> np.ndarray:
    wram = np.zeros(0x20000, dtype=np.uint8)
    _put_u16(wram, ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
    _put_u16(wram, ram.ADDR_ROOM_ID, 0x91F8)
    _put_u16(wram, ram.ADDR_ROOM_WIDTH, width)
    _put_u16(wram, ram.ADDR_ROOM_HEIGHT, height)
    _put_u16(wram, ram.ADDR_SAMUS_X, samus_x)
    _put_u16(wram, ram.ADDR_SAMUS_Y, samus_y)
    _put_u16(wram, ram.ADDR_HEALTH, health)
    _put_u16(wram, ram.ADDR_MAX_HEALTH, max(99, health))
    _put_u16(wram, ram.ADDR_COLLECTED_ITEMS, collected_items)
    _put_u16(wram, ram.ADDR_EQUIPPED_ITEMS, collected_items)
    _put_u16(wram, ram.ADDR_MISSILES, missiles)
    _put_u16(wram, ram.ADDR_MAX_MISSILES, missiles)
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, supers)
    _put_u16(wram, ram.ADDR_MAX_SUPER_MISSILES, supers)
    _put_u16(wram, ram.ADDR_POWER_BOMBS, pbs)
    _put_u16(wram, ram.ADDR_MAX_POWER_BOMBS, pbs)
    _put_u16(wram, ram.ADDR_SELECTED_ITEM, selected_item)
    wram[ram.ADDR_SAMUS_FACING] = facing
    wram[ram.ADDR_MOVEMENT_TYPE] = movement_type
    _put_u16(wram, ram.ADDR_SAMUS_POSE, pose)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, vertical_dir)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, velocity_y)
    _put_u16(wram, rnav._ADDR_SAMUS_INPUT_HANDLER, rnav._SAMUS_INPUT_NORMAL)
    return wram


def _ov_call(
    st: ram.GameState,
    caps: pathfind.InventoryCaps,
    *,
    field: rnav.LiveNavField | None,
    target_px: tuple[int, int],
    dir_x: float,
    dir_y: float,
    goal_kind: str = "door",
    lock_color: str | None = None,
    upcoming_req: int = 0,
    step_idx: int = 0,
    ov: rnav._OverlayState | None = None,
    raw_action: np.ndarray | None = None,
    enemy_rel_px: tuple[float, float] | None = None,
    enemy_vx: float = 0.0,
    enemy_screw_immune: bool = False,
    solid_killable_rel_px: tuple[float, float] | None = None,
    shutter_blocker_rel_px: tuple[float, float] | None = None,
    oum_enemies: tuple[tuple[int, int, int, int], ...] = (),
) -> np.ndarray:
    act = (
        raw_action.copy()
        if raw_action is not None
        else np.zeros(N_BUTTONS, dtype=np.int8)
    )
    return rnav._apply_overlays(
        act,
        st,
        caps,
        dir_x=dir_x,
        dir_y=dir_y,
        target_px=target_px,
        goal_kind=goal_kind,
        lock_color=lock_color,
        is_elevator=False,
        elevator_dir=None,
        upcoming_req=upcoming_req,
        step_idx=step_idx,
        ov=ov if ov is not None else rnav._OverlayState(),
        field=field,
        enemy_rel_px=enemy_rel_px,
        enemy_vx=enemy_vx,
        enemy_screw_immune=enemy_screw_immune,
        solid_killable_rel_px=solid_killable_rel_px,
        shutter_blocker_rel_px=shutter_blocker_rel_px,
        oum_enemies=oum_enemies,
    )


# ------------------------------------------------------------ pathfind.py tests


def test_inventory_caps_gates_bombs_and_power_bombs_on_morph() -> None:
    st_no_morph = SimpleNamespace(
        collected_items=pathfind._ITEM_BOMBS,
        equipped_items=pathfind._ITEM_BOMBS,
        collected_beams=0,
        equipped_beams=0,
        power_bombs=5,
        missiles=10,
        super_missiles=5,
        timer_type=0,
    )
    caps_no = pathfind.inventory_caps_from_state(st_no_morph)
    assert caps_no.morph is False
    assert caps_no.bombs is False
    assert caps_no.power_bombs is False

    st_morph = SimpleNamespace(
        **{
            **st_no_morph.__dict__,
            "collected_items": pathfind._ITEM_BOMBS | pathfind._ITEM_MORPH,
            "equipped_items": pathfind._ITEM_BOMBS | pathfind._ITEM_MORPH,
        }
    )
    caps_yes = pathfind.inventory_caps_from_state(st_morph)
    assert caps_yes.morph is True
    assert caps_yes.bombs is True
    assert caps_yes.power_bombs is True


def test_pathfind_screw_attack_breaks_only_never_respawning_bomb_blocks() -> None:
    caps_screw = pathfind.InventoryCaps(screw_attack=True)
    for bts_val in (0x01, 0x03, 0x07):
        ok, cost, req = pathfind._classify_resolved_tile(0xF, bts_val, caps_screw, False)
        assert ok is True
        assert req == 0
        assert cost == 2.5
    # Respawning 0xF:00 and 0xF:05 stay bomb/PB-only without bombs/PBs.
    for bts_val in (0x00, 0x05):
        ok, _cost, _req = pathfind._classify_resolved_tile(0xF, bts_val, caps_screw, False)
        assert ok is False

    clip = np.full((6, 8), 0x8, dtype=np.uint8)
    bts = np.zeros((6, 8), dtype=np.uint8)
    clip[2:4, 1:7] = 0x0
    clip[2:4, 4] = 0xF
    bts[2:4, 4] = 0x01
    phys = pathfind._build_physics_grid(clip, bts, caps_screw, allow_spikes=False)
    assert bool(phys.traversable[2, 4]) is True
    assert int(phys.req[2, 4]) == 0


def test_pathfind_excludes_spikes_from_support_and_climb_wall_when_disallowed() -> None:
    # Vertical shaft whose left wall and floor are 0xA spikes.
    clip = np.zeros((10, 10), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[9, :] = 0x8
    clip[:, 9] = 0x8
    clip[1:9, 0] = 0xA  # spike wall
    clip[8, 1:6] = 0xA  # spike floor
    caps = pathfind.InventoryCaps(wall_jump=True)

    phys_safe = pathfind._build_physics_grid(clip, None, caps, allow_spikes=False)
    # Standing directly above 0xA floor spikes is NOT grounded (air_height > 0),
    # and tiles beside 0xA spike wall are NOT climbable near_wall.
    assert int(phys_safe.air_height[7, 2]) > 0
    assert bool(phys_safe.near_wall[4, 1]) is False
    assert bool(phys_safe.near_wall[4, 8]) is True  # solid 0x8 right wall still climbable

    phys_allow = pathfind._build_physics_grid(clip, None, caps, allow_spikes=True)
    assert int(phys_allow.air_height[7, 2]) == 0
    assert bool(phys_allow.traversable[4, 0]) is True


def test_pathfind_crumble_hext_steps_horizontally_between_paired_crumble_tiles() -> None:
    # Vertical chute containing a 2-wide crumble block pair (B:05 + 5:FF) at (3..4, 4):
    # horizontal transition between the pair works, while horizontal entry from open air
    # into a crumble wall remains blocked.
    clip = np.full((8, 8), 0x8, dtype=np.uint8)
    bts = np.zeros((8, 8), dtype=np.uint8)
    clip[1:7, 2:6] = 0x0
    clip[4, 3] = 0xB
    bts[4, 3] = 0x05
    clip[4, 4] = 0x5
    bts[4, 4] = 0xFF  # horizontal extension pointing -1 to (3, 4)
    # Block directly below (3, 4) so Samus must shift horizontally from (3, 4) to (4, 4) to drop.
    clip[5, 3] = 0x8
    clip[3, 4] = 0x8

    caps = pathfind.InventoryCaps()
    field = rnav.build_live_nav_field(clip, bts, caps, (4 * 16 + 8, 6 * 16 + 8))
    assert np.isfinite(field.dist_grid[2, 3])

    # A vertical 4-tile-tall crumble wall (B:05 + 5:FF) across a horizontal corridor must
    # remain impassable from adjacent air (no horizontal entry from air into crumble).
    clip2 = np.full((6, 8), 0x8, dtype=np.uint8)
    bts2 = np.zeros((6, 8), dtype=np.uint8)
    clip2[1:5, 1:7] = 0x0
    clip2[1:5, 3] = 0xB
    bts2[1:5, 3] = 0x05
    clip2[1:5, 4] = 0x5
    bts2[1:5, 4] = 0xFF
    field2 = rnav.build_live_nav_field(clip2, bts2, caps, (1 * 16 + 8, 3 * 16 + 8))
    assert not np.isfinite(field2.dist_grid[3, 6])


# --------------------------------------------------------- reactive_nav.py tests


def test_live_bfs_compass_step0_climbs_chimney_despite_high_air_mask() -> None:
    # 1-tile vertical chimney rising 10 tiles above floor with no Space Jump:
    # high_air_mask is active above max_jump_tiles, yet compass must point UP (dir_y < -0.7),
    # never invert downward on step == 0.
    h, w = 16, 7
    clip = np.full((h, w), 0x8, dtype=np.uint8)
    clip[1:14, 3] = 0x0
    clip[1:3, 1:6] = 0x0
    clip[12:14, 1:6] = 0x0
    caps = pathfind.InventoryCaps(wall_jump=True, space_jump=False)
    target_px = (3 * 16 + 8, 2 * 16 + 8)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)
    # Stand halfway up chimney in high_air (row 6 -> 7 tiles above floor row 13)
    dx, dy, _mh, dist, _ureq = rnav.live_bfs_compass(
        field, 3 * 16 + 8, 6 * 16 + 8, target_px, morphed=False
    )
    assert np.isfinite(dist)
    assert dy < -0.7
    assert abs(dx) < 0.3


def test_build_live_nav_field_penalizes_floor_spikes_and_tracks_non_target_door() -> None:
    h, w = 10, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[9, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    # Target door on right wall (col 11, rows 4..7)
    clip[4:8, w - 1] = 0x9
    # Non-target exterior door on left wall (col 0, rows 4..7) + cap at col 1
    clip[4:8, 0] = 0x9
    clip[4:8, 1] = 0xC
    bts[4:8, 1] = 0x40
    # Floor spikes on bottom row cols 4..6
    clip[8, 4:7] = 0xA

    caps = pathfind.InventoryCaps(wall_jump=True)
    target_px = ((w - 1) * 16 + 8, 6 * 16 + 8)
    field = rnav.build_live_nav_field(clip, bts, caps, target_px, allow_spikes=False)

    assert field.non_target_door is not None
    assert bool(field.non_target_door[5, 0]) is True
    assert bool(field.non_target_door[5, 1]) is True
    assert bool(field.non_target_door[5, w - 1]) is False
    # Tile directly above floor spikes (row 7, col 5) carries the +35 landing penalty.
    assert field.step_cost is not None
    assert float(field.step_cost[7, 5]) >= 35.0
    assert float(field.step_cost[6, 5]) < 10.0


def test_section8_non_target_door_guardrail_blocks_wrong_door_entry() -> None:
    h, w = 10, 10
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[9, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[4:8, 0] = 0x9  # non-target open exterior door on left
    clip[4:8, w - 1] = 0x9  # target door on right

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=1 * 16 + 6,  # col 1, right beside non-target door col 0
        samus_y=6 * 16 + 8,
        facing=ram.FACING_LEFT,
        movement_type=3,
        pose=0x1A,
        vertical_dir=1,
        velocity_y=3,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = ((w - 1) * 16 + 8, 6 * 16 + 8)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)

    raw = np.zeros(N_BUTTONS, dtype=np.int8)
    raw[BTN["Left"]] = 1
    out = _ov_call(st, caps, field=field, target_px=target_px, dir_x=-0.5, dir_y=-0.8, raw_action=raw)
    assert out[BTN["Left"]] == 0
    assert out[BTN["Right"]] == 1


def test_low_tunnel_ahead_never_breaks_space_jump_over_pit() -> None:
    # Space-jumping over open pit toward an elevated 1-tile low tunnel mouth:
    # overlay must NOT press X to break spin mid-air and drop into the pit.
    h, w = 14, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    # Open pit below col 5..6; 1-tile low tunnel mouth at col 7, row 6 (solid at row 5 and row 7).
    clip[0:6, 7:13] = 0x8
    clip[7:, 7:13] = 0x8
    clip[6, 7:13] = 0x0

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=6 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK,
        movement_type=3,
        pose=0x1B,
        vertical_dir=2,
        velocity_y=1,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = (12 * 16 + 8, 6 * 16 + 8)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)

    out = _ov_call(st, caps, field=field, target_px=target_px, dir_x=1.0, dir_y=0.0)
    assert out[BTN["X"]] == 0


def test_aerial_red_door_prefers_super_missile_and_breaks_spin_on_upswing() -> None:
    # Deep water/pit shaft with an aerial red door at col 10, rows 4..7 (no floor below).
    h, w = 16, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[4:8, w - 1] = 0x9
    clip[4:8, w - 2] = 0xC
    bts[4:8, w - 2] = 0x40

    # Samus hovering in Space Jump facing the red door with 5 Missiles + 2 Supers (Super selected).
    wram = _make_wram(
        width=w,
        height=h,
        samus_x=7 * 16 + 8,
        samus_y=5 * 16 + 12,
        collected_items=ram.SPACE_JUMP_MASK,
        missiles=5,
        supers=2,
        selected_item=2,  # Super Missile
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=4,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = ((w - 1) * 16 + 8, 5 * 16 + 12)
    field = rnav.build_live_nav_field(clip, bts, caps, target_px, goal_kind="door")

    out = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=1.0,
        dir_y=0.0,
        goal_kind="door",
        lock_color="red",
        step_idx=1,
    )
    assert out[BTN["Select"]] == 0  # keeps Super selected over 5 Missiles over open air
    assert out[BTN["X"]] == 1       # breaks spin on fresh upswing to open the door
    assert out[BTN["A"]] == 1       # holds A through the upswing


def test_deep_shaft_sj_overhead_shot_waits_for_fresh_upswing_and_holds_a_through_hole() -> None:
    # Deep 24-tile vertical shaft (floor at row 23) with a 2-wide 0xC shot opening at row 6
    # flanked by solid 0x8 ceiling tiles (Red Tower row 10 CC pattern).
    h, w = 24, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[6, :] = 0x8
    clip[6, 5:7] = 0xC
    bts[6, 5] = 0x01
    clip[6, 6] = 0x5
    bts[6, 6] = 0xFF
    target_px = (10 * 16 + 8, 4 * 16 + 8)

    # 1. Near apex (vy=1) in Space Jump over deep shaft: stay in spin (do NOT press X).
    wram_slow = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 6,
        samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=1,
    )
    st_slow = ram.parse_state(wram_slow)
    caps = pathfind.inventory_caps_from_state(st_slow)
    field = rnav.build_live_nav_field(clip, bts, caps, target_px)
    out_slow = _ov_call(st_slow, caps, field=field, target_px=target_px, dir_x=0.0, dir_y=-1.0)
    assert out_slow[BTN["X"]] == 0

    # 2. Fresh Space Jump upswing (vy=4, ddy=3): immediately breaks spin and fires UP.
    wram_fast = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 6,
        samus_y=9 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=4,
    )
    out_fast = _ov_call(
        ram.parse_state(wram_fast),
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.1,
        dir_y=-0.99,
        step_idx=2,  # even on pulse-off phase, instant_spin_break fires immediately!
    )
    assert out_fast[BTN["Up"]] == 1
    assert out_fast[BTN["X"]] == 1
    assert out_fast[BTN["A"]] == 1

    # 3. Once out of spin (mt=2) and 1px against solid ceiling lip col 7 (sx%16 == 14):
    # nudges LEFT clear of solid col 7 instead of shooting into it.
    wram_edge = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 14,
        samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=2,
        pose=0x16,
        vertical_dir=1,
        velocity_y=4,
    )
    out_edge = _ov_call(
        ram.parse_state(wram_edge),
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.1,
        dir_y=-0.99,
        step_idx=0,
    )
    assert out_edge[BTN["Left"]] == 1
    assert out_edge[BTN["Right"]] == 0
    assert out_edge[BTN["X"]] == 0
    assert out_edge[BTN["A"]] == 1

    # 4. After breaking row 6 (now open air), rising in mt=2 over the deep shaft holds A=1
    # through the full jump arc instead of cutting the jump short.
    clip_open = clip.copy()
    clip_open[6, 5:7] = 0x0
    field_open = rnav.build_live_nav_field(clip_open, bts, caps, target_px)
    wram_pass = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 6,
        samus_y=6 * 16 + 12,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=2,
        pose=0x16,
        vertical_dir=1,
        velocity_y=3,
    )
    out_pass = _ov_call(
        ram.parse_state(wram_pass),
        caps,
        field=field_open,
        target_px=target_px,
        dir_x=0.2,
        dir_y=-0.95,
    )
    assert out_pass[BTN["A"]] == 1


def test_grounded_sj_overhang_edge_completes_runup_and_launches_over_hazard() -> None:
    # 2-tile dry island (cols 6..7, row 9) above Acid (hazard_y=169) with pit at col 5.
    # Samus already turned right away from the left cliff edge and is in _RUNNING_MTYPE (1):
    # she must keep running right and press A to launch Space Jump instead of turning back
    # left into an infinite turnaround loop.
    h, w = 13, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[12, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[9:12, 6:8] = 0x8  # 2-tile island over acid

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 6,
        samus_y=7 * 16 + 11,  # feet at row 9
        collected_items=ram.SPACE_JUMP_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=1,  # _RUNNING_MTYPE moving right away from left cliff
        pose=0x09,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = (1 * 16 + 8, 7 * 16 + 8)
    field = rnav.build_live_nav_field(clip, None, caps, target_px, hazard_y_px=169)

    out = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=-1.0,
        dir_y=0.0,
    )
    assert out[BTN["Right"]] == 1
    assert out[BTN["B"]] == 1
    assert out[BTN["A"]] == 1


def test_pb_reserve_for_yellow_door_and_post_pb_drop_stays_morphed() -> None:
    # 1. With lock_color="yellow", caps.bombs=True, and only 1 Power Bomb left,
    # an elevated regular 0xF bomb wall must NOT spend the last PB (keep Beam selected).
    h, w = 12, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[10:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[6:9, 5] = 0xF
    bts[6:9, 5] = 0x07
    clip[9, 5] = 0x8  # bottom of wall 1 tile above floor row 10

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=7 * 16 + 8,
        samus_y=9 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=1,
        selected_item=0,
        movement_type=4,  # morphed
        pose=0x1D,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = (1 * 16 + 8, 8 * 16 + 8)
    field = rnav.build_live_nav_field(clip, bts, caps, target_px)

    out = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=-1.0,
        dir_y=0.0,
        goal_kind="door",
        lock_color="yellow",
        upcoming_req=pathfind._REQ_BOMB,
    )
    assert out[BTN["Select"]] == 0  # does not switch to Power Bomb

    # 2. Dropping straight down into a PB-opened shaft while morphed (pb_wait_frames > 0,
    # dir_y >= 0.55) keeps Samus morphed (Up=0) instead of unmorphing mid-air.
    wram_drop = _make_wram(
        width=w,
        height=h,
        samus_x=7 * 16 + 8,
        samus_y=4 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK,
        pbs=2,
        movement_type=8,  # falling morphed
        pose=0x32,
        vertical_dir=2,
        velocity_y=1,
    )
    st_drop = ram.parse_state(wram_drop)
    caps_drop = pathfind.inventory_caps_from_state(st_drop)
    clip_drop = np.zeros((h, w), dtype=np.uint8)
    clip_drop[0, :] = 0x8
    clip_drop[11, :] = 0x8
    clip_drop[:, 0] = 0x8
    clip_drop[:, w - 1] = 0x8
    field_drop = rnav.build_live_nav_field(clip_drop, None, caps_drop, (7 * 16 + 8, 10 * 16 + 8))
    ov_pb = rnav._OverlayState(pb_wait_frames=90)
    out_drop = _ov_call(
        st_drop,
        caps_drop,
        field=field_drop,
        target_px=(7 * 16 + 8, 10 * 16 + 8),
        dir_x=0.0,
        dir_y=1.0,
        ov=ov_pb,
    )
    assert out_drop[BTN["Up"]] == 0


def test_overhead_solid_blocker_faces_wall_side_and_shoots_super_up() -> None:
    # Grounded Samus directly under an overhead solid blocker (e.g. LN Fireflea Fune at
    # dx=-8, dy=-96) with Super Missile already selected: first faces left toward blocker
    # side, then aims straight UP and fires Super.
    h, w = 14, 10
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[12:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    target_px = (5 * 16 + 8, 2 * 16 + 8)

    wram_wrong_face = _make_wram(
        width=w,
        height=h,
        samus_x=4 * 16 + 8,
        samus_y=10 * 16 + 11,
        supers=2,
        selected_item=2,
        facing=ram.FACING_RIGHT,
        movement_type=0,
        pose=0x01,
    )
    st_r = ram.parse_state(wram_wrong_face)
    caps = pathfind.inventory_caps_from_state(st_r)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)

    out_turn = _ov_call(
        st_r,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        solid_killable_rel_px=(-8.0, -96.0),
    )
    assert out_turn[BTN["Left"]] == 1
    assert out_turn[BTN["X"]] == 0

    wram_left = _make_wram(
        width=w,
        height=h,
        samus_x=4 * 16 + 8,
        samus_y=10 * 16 + 11,
        supers=2,
        selected_item=2,
        facing=ram.FACING_LEFT,
        movement_type=0,
        pose=0x02,
    )
    out_fire = _ov_call(
        ram.parse_state(wram_left),
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        solid_killable_rel_px=(-8.0, -96.0),
        step_idx=0,
    )
    assert out_fire[BTN["Up"]] == 1
    assert out_fire[BTN["X"]] == 1
    assert out_fire[BTN["Left"]] == 0
    assert out_fire[BTN["Right"]] == 0


def test_sj_enemy_dodge_avoids_approaching_enemy_and_falling_contact() -> None:
    h, w = 16, 16
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    target_px = (8 * 16 + 8, 2 * 16 + 8)

    # Enemy to the right (+28px) moving LEFT toward Samus (enemy_vx = -1.5):
    # Samus must dodge LEFT (away from approaching enemy), not fly head-on right!
    wram = _make_wram(
        width=w,
        height=h,
        samus_x=8 * 16,
        samus_y=8 * 16,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=3,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)
    out = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        enemy_rel_px=(28.0, -16.0),
        enemy_vx=-1.5,
    )
    assert out[BTN["Left"]] == 1
    assert out[BTN["Right"]] == 0

    # Falling (vd=2) toward an enemy 18px below-right (+18, +18): dodges LEFT.
    wram_fall = _make_wram(
        width=w,
        height=h,
        samus_x=8 * 16,
        samus_y=8 * 16,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=3,
        pose=0x1B,
        vertical_dir=2,
        velocity_y=1,
    )
    out_fall = _ov_call(
        ram.parse_state(wram_fall),
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        enemy_rel_px=(18.0, 18.0),
        enemy_vx=0.0,
    )
    assert out_fall[BTN["Left"]] == 1
    assert out_fall[BTN["Right"]] == 0


def test_non_sj_wall_jump_bonk_escape_and_falling_spike_avoidance() -> None:
    # 1. After 3 wall-jump bonks without vertical gain on left wall (col 2),
    # pose 0x83 triggers bonk_escape_k: kicks RIGHT with B=1 and arms wj_escape_ticks=14.
    h, w = 16, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0:3] = 0x8  # left wall at col 2
    clip[:, w - 1] = 0x8
    target_px = (9 * 16 + 8, 2 * 16 + 8)

    wram_wj = _make_wram(
        width=w,
        height=h,
        samus_x=3 * 16 + 6,
        samus_y=8 * 16 + 8,
        movement_type=3,
        pose=0x83,  # latched on left wall facing right
        vertical_dir=2,
        velocity_y=1,
    )
    st_wj = ram.parse_state(wram_wj)
    caps_wj = pathfind.inventory_caps_from_state(st_wj)
    field_wj = rnav.build_live_nav_field(clip, None, caps_wj, target_px)
    ov = rnav._OverlayState(wj_bonk_best_y=8 * 16 + 8, wj_bonk_count=2)
    out_wj = _ov_call(
        st_wj,
        caps_wj,
        field=field_wj,
        target_px=target_px,
        dir_x=0.1,
        dir_y=-0.95,
        ov=ov,
    )
    assert out_wj[BTN["Right"]] == 1
    assert out_wj[BTN["B"]] == 1
    assert out_wj[BTN["A"]] == 1
    assert ov.wj_escape_ticks == 14
    assert ov.wj_escape_dir == 1

    # 2. Falling directly onto 0xA floor spikes (col 5, row 11) with safe floor at col 7:
    # non-SJ overlay steers RIGHT onto safe floor.
    clip_sp = np.zeros((14, 12), dtype=np.uint8)
    clip_sp[0, :] = 0x8
    clip_sp[12:, :] = 0x8
    clip_sp[:, 0] = 0x8
    clip_sp[:, 11] = 0x8
    clip_sp[11, 3:7] = 0xA  # floor spikes under col 5
    clip_sp[11, 7:11] = 0x8  # safe floor to the right
    wram_sp = _make_wram(
        width=12,
        height=14,
        samus_x=5 * 16 + 8,
        samus_y=9 * 16 + 8,
        movement_type=2,
        pose=0x51,
        vertical_dir=2,
        velocity_y=2,
    )
    st_sp = ram.parse_state(wram_sp)
    caps_sp = pathfind.inventory_caps_from_state(st_sp)
    field_sp = rnav.build_live_nav_field(clip_sp, None, caps_sp, (9 * 16 + 8, 9 * 16 + 8))
    out_sp = _ov_call(
        st_sp,
        caps_sp,
        field=field_sp,
        target_px=(9 * 16 + 8, 9 * 16 + 8),
        dir_x=0.0,
        dir_y=0.5,
    )
    assert out_sp[BTN["Right"]] == 1
    assert out_sp[BTN["Left"]] == 0


def test_elevated_2tile_mouth_morphs_in_instead_of_wall_jumping_away() -> None:
    # Elevated 2-tile-tall horizontal alcove on right wall (col 6..10, rows 5..6)
    # above an open drop shaft (col 5 open down to row 11) — Green Hill Zone pattern.
    # Airborne Samus with Morph aligned with the mouth must steer/morph in instead of
    # latching/wall-jumping left away from the mouth.
    h, w = 13, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[1:5, 6:w] = 0x8   # ceiling above mouth (row 4 solid)
    clip[7:, 6:w] = 0x8    # floor below mouth (row 7 solid)
    target_px = (10 * 16 + 8, 6 * 16 + 8)

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=5 * 16 + 10,
        samus_y=6 * 16 + 4,  # aligned with 2-tile mouth rows 5..6
        collected_items=ram.MORPH_BALL_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x19,
        vertical_dir=1,
        velocity_y=2,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, None, caps, target_px, goal_kind="item")
    ov = rnav._OverlayState(wj_wall_side=1, wj_away_ticks=3, prev_samus_x=5 * 16 + 10)

    out = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.95,
        dir_y=-0.10,
        goal_kind="item",
        ov=ov,
    )
    assert ov.wj_wall_side == 0  # exited single-wall cycle cleanly
    assert out[BTN["Left"]] == 0
    assert out[BTN["Right"]] == 1 or out[BTN["Down"]] == 1


def test_wj_bonk_best_y_resets_after_shaft_fall() -> None:
    # Falling >=48px down a shaft must reset wj_bonk_best_y / wj_bonk_count so
    # subsequent healthy wall-jumps up the same wall do not falsely trigger bonk_escape_k.
    h, w = 20, 10
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0:2] = 0x8  # left wall at col 1
    clip[:, w - 1] = 0x8
    target_px = (5 * 16 + 8, 2 * 16 + 8)

    prev_best_y = 6 * 16
    fall_y = prev_best_y + 56  # fell >48px below prior high-water mark
    wram = _make_wram(
        width=w,
        height=h,
        samus_x=2 * 16 + 6,
        samus_y=fall_y,
        movement_type=3,
        pose=0x83,  # latched on left wall facing right
        vertical_dir=2,
        velocity_y=1,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)
    ov = rnav._OverlayState(wj_bonk_best_y=prev_best_y, wj_bonk_count=2)

    out = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.05,
        dir_y=-0.99,
        ov=ov,
    )
    assert out[BTN["Right"]] == 1
    assert out[BTN["A"]] == 1
    assert ov.wj_bonk_best_y == fall_y
    assert ov.wj_bonk_count == 0
    assert ov.wj_escape_ticks == 0


def test_descending_enemy_dodge_tucks_against_wall_and_holds_past_item_commit() -> None:
    # Falling down an open shaft beside a solid left wall (col 2) with an item
    # within 48px to the right and an enemy hovering in the way on the right:
    # 1. With enemy >=20px to the right at torso height (dy=-4), stay tucked LEFT
    #    against col 2 instead of ping-ponging RIGHT into the enemy or letting
    #    pit_or_hazard_air / item-commit steer into it.
    # 2. With enemy directly below against the same wall (dx=+8 < 20, dy=+24),
    #    cross RIGHT (alt_clear) to avoid landing on top of the enemy.
    h, w = 16, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0:3] = 0x8  # solid left wall cols 0..2
    clip[:, w - 1] = 0x8
    target_px = (5 * 16 + 8, 10 * 16 + 8)

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=3 * 16 + 12,  # bx=3, immediately beside left wall col 2
        samus_y=8 * 16 + 8,   # dist_px ~ 42px <= 48px, dy_t = +32
        movement_type=6,      # normal fall
        pose=0x29,
        vertical_dir=2,
        velocity_y=2,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, None, caps, target_px, goal_kind="item")

    out_tuck = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.72,
        dir_y=0.70,
        goal_kind="item",
        enemy_rel_px=(30.0, -4.0),
        enemy_vx=-1.0,
    )
    assert out_tuck[BTN["Left"]] == 1
    assert out_tuck[BTN["Right"]] == 0

    out_cross = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.72,
        dir_y=0.70,
        goal_kind="item",
        enemy_rel_px=(8.0, 24.0),
        enemy_vx=0.0,
    )
    assert out_cross[BTN["Right"]] == 1
    assert out_cross[BTN["Left"]] == 0


def test_non_sj_quicksand_pulses_a_when_rising_stalls() -> None:
    # Non-SJ Samus in quicksand (clip=0x3, bts=0x80) rising with stalled vy<=1:
    # must pulse A on alternating frames so she hops free instead of sinking.
    h, w = 12, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[10:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[7:10, 4:8] = 0x3
    bts[7:10, 4:8] = 0x80  # quicksand

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 8,
        movement_type=2,
        pose=0x51,
        vertical_dir=1,
        velocity_y=0,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = (9 * 16 + 8, 5 * 16 + 8)
    field = rnav.build_live_nav_field(clip, bts, caps, target_px)

    out_rel = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.7,
        dir_y=-0.7,
        ov=rnav._OverlayState(prev_a_held=True),
    )
    assert out_rel[BTN["A"]] == 0

    out_press = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.7,
        dir_y=-0.7,
        ov=rnav._OverlayState(prev_a_held=False),
    )
    assert out_press[BTN["A"]] == 1


def test_flat_runway_speed_wall_traversable_and_runup_charge_overlay() -> None:
    # 1. A horizontal 0xB:0x0F speed-booster wall with >=20 open flat-floor tiles on one side
    # stays traversable when caps.speed_booster=True, while a runway-less 0xB:0x0E floor stays masked.
    h, w = 10, 36
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[8:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[5:8, 6] = 0xB
    bts[5:8, 6] = 0x0F  # speed wall with 28-tile flat runway on right (cols 7..34)
    clip[8, 3] = 0xB
    bts[8, 3] = 0x0E    # shinespark-only floor (no flat runway below)

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=12 * 16 + 8,
        samus_y=6 * 16 + 11,
        collected_items=ram.SPEED_BOOSTER_MASK,
        facing=ram.FACING_LEFT,
        movement_type=0,
        pose=0x02,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    target_px = (2 * 16 + 8, 6 * 16 + 8)
    field = rnav.build_live_nav_field(clip, bts, caps, target_px)
    assert bool(field.traversable[7, 6])
    assert not bool(field.traversable[8, 3])

    # 2. Only 6 tiles right of the speed wall -> Section 1e arms backup & runs RIGHT (away from wall).
    ov = rnav._OverlayState()
    _ov_call(st, caps, field=field, target_px=target_px, dir_x=-1.0, dir_y=0.0, ov=ov)
    assert ov.speed_charge_dir == -1
    assert ov.speed_runup_x > st.samus_x
    out_back = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=-1.0,
        dir_y=0.0,
        ov=ov,
    )
    assert out_back[BTN["Right"]] == 1
    assert out_back[BTN["Left"]] == 0
    assert out_back[BTN["B"]] == 1

    # 3. Once backed up >=22 tiles right (col 34), with a 0xC shot block at col 26 on the runway,
    # Section 1e clears speed_runup_x, charges LEFT holding B=1, and pulses X through the shot block.
    clip[6:8, 26] = 0xC
    bts[6:8, 26] = 0x00
    field_shot = rnav.build_live_nav_field(clip, bts, caps, target_px)
    wram_far = _make_wram(
        width=w,
        height=h,
        samus_x=34 * 16 + 8,
        samus_y=6 * 16 + 11,
        collected_items=ram.SPEED_BOOSTER_MASK,
        facing=ram.FACING_LEFT,
        movement_type=1,
        pose=0x0A,
    )
    st_far = ram.parse_state(wram_far)
    out_charge = _ov_call(
        st_far,
        caps,
        field=field_shot,
        target_px=target_px,
        dir_x=-1.0,
        dir_y=0.0,
        step_idx=0,
        ov=ov,
    )
    assert out_charge[BTN["Left"]] == 1
    assert out_charge[BTN["B"]] == 1
    assert out_charge[BTN["X"]] == 1


def test_sj_ceiling_pinched_slot_triggers_midair_morph_dip_and_rise() -> None:
    # Crab Hole pattern: 1-tile morph slot at (col 6, row 4) where bx=5 has solid ceiling at row 3
    # and ax=6 has solid floor at row 5 + open ceiling at row 3.
    h, w = 12, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[10:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[1:4, 1:6] = 0x8   # ceiling over shaft cols 1..5 down to row 3
    clip[5:10, 6:w] = 0x8  # wall below slot at col 6 (rows 5..9)
    target_px = (9 * 16 + 8, 2 * 16 + 8)

    # 1. Hovering right under ceiling (sy = 4*16 + 12 = 76 < 4*16 + 30 = 94): dip (A=0, Down=0).
    wram_hi = _make_wram(
        width=w,
        height=h,
        samus_x=5 * 16 + 8,
        samus_y=4 * 16 + 12,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x1B,
        vertical_dir=2,
        velocity_y=1,
    )
    st_hi = ram.parse_state(wram_hi)
    caps = pathfind.inventory_caps_from_state(st_hi)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)
    out_dip = _ov_call(
        st_hi,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.95,
        dir_y=-0.20,
    )
    assert out_dip[BTN["A"]] == 0
    assert out_dip[BTN["Down"]] == 0

    # 2. Rising strongly (vd=1, vy=4) into the slot (sy = 4*16 + 24 = 88): hold A=1 + tap Down=1.
    wram_rise = _make_wram(
        width=w,
        height=h,
        samus_x=5 * 16 + 8,
        samus_y=4 * 16 + 24,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=4,
    )
    ov_sj = rnav._OverlayState(elev_morph_phase=0)
    out_morph = _ov_call(
        ram.parse_state(wram_rise),
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.95,
        dir_y=-0.20,
        ov=ov_sj,
    )
    assert out_morph[BTN["A"]] == 1
    assert out_morph[BTN["Down"]] == 1
    assert out_morph[BTN["Left"]] == 0
    assert out_morph[BTN["Right"]] == 0


def test_chimney_unmorph_0x3d_only_pulses_up_in_narrow_pit() -> None:
    # Pose 0x3D (unmorph/wall-pinned transition):
    # - Inside a 1-tile vertical chimney (in_narrow_pit=True): pulses Up to finish standing.
    # - On an open ledge (in_narrow_pit=False, Big Pink pattern): does NOT freeze pulsing Up.
    h, w = 12, 10
    clip_pit = np.zeros((h, w), dtype=np.uint8)
    clip_pit[0, :] = 0x8
    clip_pit[10:, :] = 0x8
    clip_pit[:, 0:4] = 0x8  # left chimney wall
    clip_pit[:, 5:] = 0x8   # right chimney wall -> 1-tile chimney at col 4
    clip_pit[1:5, 4] = 0x0
    target_px = (4 * 16 + 8, 2 * 16 + 8)

    wram_pit = _make_wram(
        width=w,
        height=h,
        samus_x=4 * 16 + 8,
        samus_y=8 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK,
        movement_type=15,
        pose=0x3D,
    )
    st_pit = ram.parse_state(wram_pit)
    caps = pathfind.inventory_caps_from_state(st_pit)
    field_pit = rnav.build_live_nav_field(clip_pit, None, caps, target_px)
    out_pit = _ov_call(
        st_pit,
        caps,
        field=field_pit,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
    )
    assert out_pit[BTN["Up"]] == 1

    # Open room (no narrow pit): pose 0x3D must NOT freeze on Up.
    clip_open = np.zeros((h, w), dtype=np.uint8)
    clip_open[0, :] = 0x8
    clip_open[10:, :] = 0x8
    clip_open[:, 0] = 0x8
    clip_open[:, w - 1] = 0x8
    field_open = rnav.build_live_nav_field(clip_open, None, caps, target_px)
    out_open = _ov_call(
        st_pit,
        caps,
        field=field_open,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
    )
    assert out_open[BTN["Up"]] == 0


def test_overhead_enemy_shot_narrow_band_and_cooldown_timeout() -> None:
    h, w = 14, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[12:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    target_px = (6 * 16 + 8, 2 * 16 + 8)

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=10 * 16 + 11,
        movement_type=0,
        pose=0x01,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)

    # 1. Enemy offset horizontally (+18px > 12px band) must NOT freeze Samus shooting straight up.
    out_off = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        enemy_rel_px=(18.0, -32.0),
    )
    assert not (out_off[BTN["Up"]] == 1 and out_off[BTN["X"]] == 1)

    # 2. Directly overhead (+6px <= 12px) shoots up, and exceeding 24 frames sets 60f cooldown.
    ov_ovh = rnav._OverlayState(overhead_shoot_frames=24)
    out_ovh = _ov_call(
        st,
        caps,
        field=field,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        enemy_rel_px=(6.0, -32.0),
        step_idx=0,
        ov=ov_ovh,
    )
    assert out_ovh[BTN["Up"]] == 1
    assert out_ovh[BTN["X"]] == 1
    assert ov_ovh.overhead_shoot_cooldown == 60
    assert ov_ovh.overhead_shoot_frames == 0


def test_wave4_walljump_overhang_horizontal_break_and_airborne_pb_guards() -> None:
    # 1. Ceiling-slope old_wall_capped clears single-wall climb (Climb pattern) while
    # pure solid 0x8 overhead without opposite chute wall keeps climbing (Big Pink r52 pattern).
    h, w = 16, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[6, 3] = 0x1
    bts[6, 3] = 0x92  # ceiling slope capping old left wall column col 3 at by-2
    target_px = (5 * 16 + 8, 2 * 16 + 8)

    wram_slope = _make_wram(
        width=w,
        height=h,
        samus_x=4 * 16 + 12,  # trail_tx == 4 (past col 3 overhang) so old_wall_capped triggers
        samus_y=8 * 16 + 8,
        movement_type=3,
        pose=0x19,
        vertical_dir=1,
        velocity_y=3,
    )
    st_sl = ram.parse_state(wram_slope)
    caps_sl = pathfind.inventory_caps_from_state(st_sl)
    field_sl = rnav.build_live_nav_field(clip, bts, caps_sl, target_px)
    ov_sl = rnav._OverlayState(wj_wall_side=-1, wj_away_ticks=0)
    out_sl = _ov_call(
        st_sl,
        caps_sl,
        field=field_sl,
        target_px=target_px,
        dir_x=0.1,
        dir_y=-0.99,
        ov=ov_sl,
    )
    assert ov_sl.wj_wall_side == 0
    assert out_sl[BTN["Right"]] == 1
    assert out_sl[BTN["B"]] == 1

    # Pure solid 0x8 at (3, 6) without ceiling slope or opposite chute wall keeps wj_wall_side=-1.
    clip_solid = clip.copy()
    bts_solid = np.zeros((h, w), dtype=np.uint8)
    clip_solid[6, 3] = 0x8
    field_solid = rnav.build_live_nav_field(clip_solid, bts_solid, caps_sl, target_px)
    ov_solid = rnav._OverlayState(wj_wall_side=-1, wj_away_ticks=0)
    _ov_call(
        st_sl,
        caps_sl,
        field=field_solid,
        target_px=target_px,
        dir_x=0.1,
        dir_y=-0.99,
        ov=ov_solid,
    )
    assert ov_solid.wj_wall_side == -1

    # 2. Purely horizontal compass away from single-wall side (dir_x=+0.95, dir_y=0.0)
    # breaks single-wall climb (wj_wall_side -> 0) and flies right with B=1, A=1.
    ov_horiz = rnav._OverlayState(wj_wall_side=-1, wj_away_ticks=0)
    out_horiz = _ov_call(
        st_sl,
        caps_sl,
        field=field_solid,
        target_px=(9 * 16, 2 * 16),
        dir_x=0.95,
        dir_y=0.0,
        ov=ov_horiz,
    )
    assert ov_horiz.wj_wall_side == 0
    assert out_horiz[BTN["Right"]] == 1
    assert out_horiz[BTN["B"]] == 1
    assert out_horiz[BTN["A"]] == 1

    # 3. Airborne vertical climb (dir_x=0.05, dir_y=-0.99) past a 0xF bomb block 4 tiles left
    # on an upper floor (Big Pink n11->n1 pattern) must NOT kill jump A=0 for elevated_pb_wall.
    h2, w2 = 14, 14
    clip_bp = np.zeros((h2, w2), dtype=np.uint8)
    bts_bp = np.zeros((h2, w2), dtype=np.uint8)
    clip_bp[0, :] = 0x8
    clip_bp[12:, :] = 0x8
    clip_bp[:, 0] = 0x8
    clip_bp[:, w2 - 1] = 0x8
    clip_bp[6, 1:8] = 0x8  # upper floor left of shaft
    clip_bp[5, 4] = 0xF
    bts_bp[5, 4] = 0x01    # bomb block 4 tiles left on upper floor
    target_bp = (2 * 16 + 8, 5 * 16 + 8)

    wram_bp = _make_wram(
        width=w2,
        height=h2,
        samus_x=8 * 16 + 8,
        samus_y=7 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK,
        pbs=1,
        movement_type=3,
        pose=0x19,
        vertical_dir=1,
        velocity_y=4,
    )
    st_bp = ram.parse_state(wram_bp)
    caps_bp = pathfind.inventory_caps_from_state(st_bp)
    field_bp = rnav.build_live_nav_field(clip_bp, bts_bp, caps_bp, target_bp)
    raw_jump = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_jump[BTN["A"]] = 1
    out_bp = _ov_call(
        st_bp,
        caps_bp,
        field=field_bp,
        target_px=target_bp,
        dir_x=-0.05,
        dir_y=-0.99,
        raw_action=raw_jump,
    )
    assert out_bp[BTN["A"]] == 1

    # 4. Non-SJ wall-pinned under ceiling overhang (mtype=21, ceil_blocked=True, open at (bx+1, by-2),
    # step at foot_by, Bubble Mountain pattern) hops (A=1) instead of pinning forever with A=0.
    clip_bm = np.zeros((12, 10), dtype=np.uint8)
    clip_bm[0, :] = 0x8
    clip_bm[9:, :] = 0x8
    clip_bm[:, 0:3] = 0x8
    clip_bm[:, 6:] = 0x8
    clip_bm[4, 4] = 0x8  # overhang above bx=4 at by-2 (col 5 open!)
    clip_bm[8, 5] = 0x8  # 1-tile foot step at foot_by=8, col 5
    wram_bm = _make_wram(
        width=10,
        height=12,
        samus_x=4 * 16 + 10,
        samus_y=6 * 16 + 12,  # bx=4, by=6, foot_by=8
        facing=ram.FACING_RIGHT,
        movement_type=21,     # _WALL_PINNED_MTYPE
        pose=0x89,
    )
    st_bm = ram.parse_state(wram_bm)
    caps_bm = pathfind.inventory_caps_from_state(st_bm)
    field_bm = rnav.build_live_nav_field(clip_bm, None, caps_bm, (5 * 16 + 8, 2 * 16 + 8))
    ov_bm = rnav._OverlayState(gnd_still_frames=12, prev_samus_x=4 * 16 + 10)
    out_bm = _ov_call(
        st_bm,
        caps_bm,
        field=field_bm,
        target_px=(5 * 16 + 8, 2 * 16 + 8),
        dir_x=0.28,
        dir_y=-0.96,
        ov=ov_bm,
    )
    assert out_bm[BTN["A"]] == 1
    assert out_bm[BTN["Right"]] == 1


def test_wave5_midair_sj_pb_and_aerial_bomb_depth_guards() -> None:
    # 1. Mid-air Space Jump PB over an open shaft (safe_floor_by is None, e.g. Landing Site
    # 0xF:0x07 bomb wall): triggers PB clearing while approaching horizontally AND keeps
    # targeting while already morphed & falling up to ddy <= 5 instead of unmorphing mid-air.
    h, w = 22, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[6:9, 8] = 0xF
    bts[6:9, 8] = 0x07  # vertical bomb wall over open air (no floor within 14 tiles)
    target_px = (12 * 16 + 8, 7 * 16 + 8)

    wram_air = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=7 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=2,
        selected_item=3,  # Power Bomb selected
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=2,
    )
    st_air = ram.parse_state(wram_air)
    caps_air = pathfind.inventory_caps_from_state(st_air)
    field_air = rnav.build_live_nav_field(clip, bts, caps_air, target_px)
    ov_air = rnav._OverlayState()
    _ov_call(
        st_air,
        caps_air,
        field=field_air,
        target_px=target_px,
        dir_x=0.95,
        dir_y=0.0,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_air,
    )
    assert ov_air.bomb_active is True

    # Already morphed and falling 3 tiles below the 0xF block (ddy = -3): retains PB target
    # and fires X (no unmorph Up=1).
    wram_mf = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=11 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=2,
        selected_item=3,
        movement_type=8,
        pose=0x32,
        vertical_dir=2,
        velocity_y=2,
    )
    st_mf = ram.parse_state(wram_mf)
    ov_mf = rnav._OverlayState()
    out_mf = _ov_call(
        st_mf,
        caps_air,
        field=field_air,
        target_px=target_px,
        dir_x=0.0,
        dir_y=-1.0,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_mf,
    )
    assert ov_mf.bomb_active is True
    assert out_mf[BTN["Up"]] == 0
    assert out_mf[BTN["X"]] == 1

    # 2. Regular-bomb (pb=0) aerial_bomb_wall over a 6-tile deep pit (Big Pink n9 pattern)
    # must NOT drop Samus into the pit (bomb_active stays False), whereas with PB ammo
    # (pb_ok_blk=True, Red Tower pattern) it DOES allow PB clearing.
    clip_pit = np.zeros((16, 12), dtype=np.uint8)
    bts_pit = np.zeros((16, 12), dtype=np.uint8)
    clip_pit[0, :] = 0x8
    clip_pit[13:, :] = 0x8  # safe floor at row 13 (6 tiles below row 7)
    clip_pit[:, 0] = 0x8
    clip_pit[:, 11] = 0x8
    clip_pit[7, 6] = 0xF
    bts_pit[7, 6] = 0x07
    clip_pit[8:13, 6] = 0x8  # pillar under bomb block
    target_pit = (9 * 16 + 8, 7 * 16 + 8)

    wram_nopb = _make_wram(
        width=12,
        height=16,
        samus_x=5 * 16 + 8,
        samus_y=7 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=0,
        movement_type=3,
        pose=0x1B,
        vertical_dir=2,
        velocity_y=1,
    )
    st_nopb = ram.parse_state(wram_nopb)
    caps_nopb = pathfind.inventory_caps_from_state(st_nopb)
    field_pit = rnav.build_live_nav_field(clip_pit, bts_pit, caps_nopb, target_pit)
    ov_nopb = rnav._OverlayState()
    _ov_call(
        st_nopb,
        caps_nopb,
        field=field_pit,
        target_px=target_pit,
        dir_x=1.0,
        dir_y=0.0,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_nopb,
    )
    assert ov_nopb.bomb_active is False

    wram_withpb = _make_wram(
        width=12,
        height=16,
        samus_x=5 * 16 + 8,
        samus_y=7 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=2,
        movement_type=3,
        pose=0x1B,
        vertical_dir=2,
        velocity_y=1,
    )
    st_withpb = ram.parse_state(wram_withpb)
    caps_withpb = pathfind.inventory_caps_from_state(st_withpb)
    field_pit_pb = rnav.build_live_nav_field(clip_pit, bts_pit, caps_withpb, target_pit)
    ov_withpb = rnav._OverlayState()
    _ov_call(
        st_withpb,
        caps_withpb,
        field=field_pit_pb,
        target_px=target_pit,
        dir_x=1.0,
        dir_y=0.0,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_withpb,
    )
    assert ov_withpb.bomb_active is True

    # 3. Space-Jumping straight up (dir_x=-0.10, dir_y=-0.99) past a distant upper-floor
    # bomb block (abs(ddx)=4, yy < by, solid floor at yy+1; Big Pink r8 col 32 pattern)
    # must NOT abort the climb for elevated_pb_wall.
    clip_up = np.zeros((14, 14), dtype=np.uint8)
    bts_up = np.zeros((14, 14), dtype=np.uint8)
    clip_up[0, :] = 0x8
    clip_up[12:, :] = 0x8
    clip_up[:, 0] = 0x8
    clip_up[:, 13] = 0x8
    clip_up[7, 1:7] = 0x8
    clip_up[6, 4] = 0xF
    bts_up[6, 4] = 0x07
    target_up = (2 * 16 + 8, 5 * 16 + 8)
    wram_up = _make_wram(
        width=14,
        height=14,
        samus_x=8 * 16 + 8,
        samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=2,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=2,
    )
    st_up = ram.parse_state(wram_up)
    caps_up = pathfind.inventory_caps_from_state(st_up)
    field_up = rnav.build_live_nav_field(clip_up, bts_up, caps_up, target_up)
    ov_up = rnav._OverlayState()
    _ov_call(
        st_up,
        caps_up,
        field=field_up,
        target_px=target_up,
        dir_x=-0.10,
        dir_y=-0.99,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_up,
    )
    assert ov_up.bomb_active is False


def test_wave5_overhang_precedence_over_spike_air_above() -> None:
    # Space-Jumping horizontally under ceiling spikes (0xA) with a solid overhang wall
    # ahead (Wrecked Ship Main Shaft r84: AA pattern): overhang_ahead takes precedence over
    # spike_air_above so Samus drops cleanly (fall_speed=3 -> A=0 at vy=2) instead of
    # hovering upward (fall_speed=2 -> A=1 at vy=2) into the ceiling spikes.
    h, w = 14, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[13, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[4, 4:8] = 0xA       # ceiling spikes directly above open air
    clip[4:7, 7:10] = 0x8    # solid overhang lip ahead at bx+1..bx+2
    target_px = (11 * 16 + 8, 9 * 16 + 8)

    wram = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=6 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=3,
        pose=0x1B,
        vertical_dir=2,  # falling at vy=2: fall_speed=2 presses A=1, fall_speed=3 keeps A=0
        velocity_y=2,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)
    out = _ov_call(st, caps, field=field, target_px=target_px, dir_x=1.0, dir_y=0.0)
    assert out[BTN["A"]] == 0


def test_wave5_walljump_mt20_adjacency_slope_release_and_ledge_guards() -> None:
    # 1. Pose 0x84 in _WALL_JUMP_MTYPE (20) while flying away in open air (NOT adjacent to
    # right wall) must NOT fire a fake mid-air wall-jump kick; when actually adjacent to a
    # climb wall (bx+1 solid, sx%16 >= 6), it DOES allow the kick.
    h, w = 14, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[1:12, 8] = 0x8  # climbable wall at col 8
    target_px = (5 * 16 + 8, 2 * 16 + 8)

    wram_mid = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,  # 2 tiles left of col 8 wall (open air!)
        samus_y=8 * 16 + 8,
        movement_type=20,    # _WALL_JUMP_MTYPE
        pose=0x84,
        vertical_dir=1,
        velocity_y=3,
    )
    st_mid = ram.parse_state(wram_mid)
    caps = pathfind.inventory_caps_from_state(st_mid)
    field = rnav.build_live_nav_field(clip, None, caps, target_px)
    ov_mid = rnav._OverlayState(wj_kick_cooldown=0)
    _ov_call(st_mid, caps, field=field, target_px=target_px, dir_x=-0.3, dir_y=-0.95, ov=ov_mid)
    assert ov_mid.wj_kick_cooldown == 0

    wram_adj = _make_wram(
        width=w,
        height=h,
        samus_x=7 * 16 + 10,  # directly adjacent to col 8 wall (sx%16 == 10 >= 6)
        samus_y=8 * 16 + 8,
        movement_type=20,
        pose=0x84,
        vertical_dir=1,
        velocity_y=3,
    )
    ov_adj = rnav._OverlayState(wj_kick_cooldown=0)
    _ov_call(
        ram.parse_state(wram_adj),
        caps,
        field=field,
        target_px=target_px,
        dir_x=-0.3,
        dir_y=-0.95,
        ov=ov_adj,
    )
    assert ov_adj.wj_kick_cooldown == 9

    # 2. Floor-slope spin-slide release (mt=3, vd=2, vy=0, floor_slope[by+1, bx]=True,
    # Hi Jump E-Tank / Fish Tank corner trap): releases A/B/Left/Right to land cleanly.
    clip_sl = np.zeros((12, 10), dtype=np.uint8)
    bts_sl = np.zeros((12, 10), dtype=np.uint8)
    clip_sl[0, :] = 0x8
    clip_sl[10:, :] = 0x8
    clip_sl[:, 0] = 0x8
    clip_sl[:, 9] = 0x8
    clip_sl[8, 1] = 0x1
    bts_sl[8, 1] = 0x12  # floor slope directly underfoot at by+1
    wram_sl = _make_wram(
        width=10,
        height=12,
        samus_x=1 * 16 + 6,
        samus_y=7 * 16 + 8,
        movement_type=3,
        pose=0x1A,
        vertical_dir=2,
        velocity_y=0,
    )
    st_sl = ram.parse_state(wram_sl)
    field_sl = rnav.build_live_nav_field(clip_sl, bts_sl, caps, (7 * 16 + 8, 2 * 16 + 8))
    out_sl = _ov_call(
        st_sl,
        caps,
        field=field_sl,
        target_px=(7 * 16 + 8, 2 * 16 + 8),
        dir_x=0.5,
        dir_y=-0.85,
    )
    assert out_sl[BTN["A"]] == 0
    assert out_sl[BTN["Left"]] == 0
    assert out_sl[BTN["Right"]] == 0

    # 3. wall_seek symmetric landing-ledge guards:
    # (a) Wall-jumping left (pose 0x84 -> spin_dir=-1) with wall behind on right and a
    # reachable stepping ledge left (Big Pink n6->n4 r73 pattern): wall_back does NOT
    # reverse Samus right into the right wall.
    clip_lg = np.zeros((14, 14), dtype=np.uint8)
    clip_lg[0, :] = 0x8
    clip_lg[13, :] = 0x8
    clip_lg[:, 0] = 0x8
    clip_lg[:, 13] = 0x8
    clip_lg[1:13, 11] = 0x8  # right shaft wall at col 11
    clip_lg[8, 6:8] = 0x8    # stepping ledge at row 8 cols 6..7
    wram_lg = _make_wram(
        width=14,
        height=14,
        samus_x=9 * 16 + 4,  # bx=9, right wall 2 tiles behind, stepping ledge 2 tiles left
        samus_y=7 * 16 + 8,  # by=7 -> ledge at by+1 (ly=1)
        facing=ram.FACING_RIGHT,  # SNES keeps facing right during 0x84 takeoff!
        movement_type=20,
        pose=0x84,
        vertical_dir=1,
        velocity_y=2,
    )
    st_lg = ram.parse_state(wram_lg)
    field_lg = rnav.build_live_nav_field(clip_lg, None, caps, (5 * 16 + 8, 5 * 16 + 8))
    raw_l = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_l[BTN["Left"]] = 1
    raw_l[BTN["A"]] = 1
    raw_l[BTN["B"]] = 1
    out_lg = _ov_call(
        st_lg,
        caps,
        field=field_lg,
        target_px=(5 * 16 + 8, 5 * 16 + 8),
        dir_x=-0.65,
        dir_y=-0.75,
        raw_action=raw_l,
    )
    assert out_lg[BTN["Right"]] == 0
    assert out_lg[BTN["Left"]] == 1

    # (b) Rising spin-left (pose 0x1A -> spin_dir=-1) with a distant left wall (4 tiles
    # away, > 2 tiles) and compass strongly right (+0.67) toward a reachable landing ledge
    # right (Business Center r63 pattern): wall_spin does NOT drag Samus left away from ledge.
    clip_ws = np.zeros((14, 14), dtype=np.uint8)
    clip_ws[0, :] = 0x8
    clip_ws[13, :] = 0x8
    clip_ws[:, 1] = 0x8       # left wall at col 1 (4 tiles left of bx=5)
    clip_ws[:, 13] = 0x8
    clip_ws[6, 7:10] = 0x8    # reachable upper ledge at row 6 cols 7..9 (by-1, ld=2)
    wram_ws = _make_wram(
        width=14,
        height=14,
        samus_x=5 * 16 + 4,
        samus_y=7 * 16 + 8,
        facing=ram.FACING_LEFT,
        movement_type=3,
        pose=0x1A,
        vertical_dir=1,
        velocity_y=2,
    )
    st_ws = ram.parse_state(wram_ws)
    field_ws = rnav.build_live_nav_field(clip_ws, None, caps, (8 * 16 + 8, 4 * 16 + 8))
    raw_r = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_r[BTN["Right"]] = 1
    raw_r[BTN["A"]] = 1
    raw_r[BTN["B"]] = 1
    out_ws = _ov_call(
        st_ws,
        caps,
        field=field_ws,
        target_px=(8 * 16 + 8, 4 * 16 + 8),
        dir_x=0.67,
        dir_y=-0.74,
        raw_action=raw_r,
    )
    assert out_ws[BTN["Left"]] == 0
    assert out_ws[BTN["Right"]] == 1

    # 4. Grounded ceiling-slope overhang launch (ceiling slope at by-3 so ceil_blocked=False)
    # flips toward the open-sky side instead of jumping into the blocked ceiling-slope lip.
    clip_cs = np.zeros((12, 12), dtype=np.uint8)
    bts_cs = np.zeros((12, 12), dtype=np.uint8)
    clip_cs[0, :] = 0x8
    clip_cs[10:, :] = 0x8
    clip_cs[:, 0] = 0x8
    clip_cs[:, 11] = 0x8
    clip_cs[5, 5:8] = 0x1
    bts_cs[5, 5:8] = 0x92  # ceiling slope at by-3 over cols 5..7 (col 4 is open sky!)
    wram_cs = _make_wram(
        width=12,
        height=12,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 8,
        facing=ram.FACING_RIGHT,
        movement_type=1,
        pose=0x09,
    )
    st_cs = ram.parse_state(wram_cs)
    field_cs = rnav.build_live_nav_field(clip_cs, bts_cs, caps, (6 * 16 + 8, 2 * 16 + 8))
    out_cs = _ov_call(
        st_cs,
        caps,
        field=field_cs,
        target_px=(6 * 16 + 8, 2 * 16 + 8),
        dir_x=0.2,
        dir_y=-0.98,
        ov=rnav._OverlayState(gnd_still_frames=5, prev_samus_x=5 * 16 + 8),
    )
    assert out_cs[BTN["Left"]] == 1
    assert out_cs[BTN["Right"]] == 0


def test_wave6_interior_2wide_scroll_door_and_breakable_grapple_blocks() -> None:
    # 1. 2-wide x 4-tall interior scroll door (0x9 at rows 4..7, cols 5..6) backed by
    # solid 0x8 ceiling/floor at rows 3 and 8 (Green Brinstar Main Shaft / Pants Room
    # pattern) must NOT be flagged non_target_door on its top/bottom rows.
    h, w = 12, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[1:4, 5:7] = 0x8
    clip[4:8, 5:7] = 0x9
    clip[8:11, 5:7] = 0x8

    caps = pathfind.InventoryCaps(space_jump=True, grapple=True)
    field = rnav.build_live_nav_field(
        clip, bts, caps, target_px=(10 * 16 + 8, 6 * 16 + 8), goal_kind="door"
    )
    assert not bool(np.any(field.non_target_door[4:8, 5:7]))
    assert bool(np.all(field.traversable[4:8, 5:7]))
    assert np.isfinite(field.dist_grid[6, 2])

    # 2. Unbreakable 0xE:0x00 swing block is excluded from traversable, while breakable
    # 0xE:0x02 stays traversable with Grapple and triggers _WEAPON_GRAPPLE -> Up+X latch.
    clip_g = np.zeros((12, 12), dtype=np.uint8)
    bts_g = np.zeros((12, 12), dtype=np.uint8)
    clip_g[0, :] = 0x8
    clip_g[11, :] = 0x8
    clip_g[:, 0] = 0x8
    clip_g[:, 11] = 0x8
    clip_g[5, 1:11] = 0x8
    clip_g[5, 5] = 0xE
    bts_g[5, 5] = 0x02  # breakable grapple block
    clip_g[5, 8] = 0xE
    bts_g[5, 8] = 0x00  # unbreakable swing grapple block
    tgt_g = (5 * 16 + 8, 2 * 16 + 8)
    field_g = rnav.build_live_nav_field(clip_g, bts_g, caps, tgt_g)
    assert bool(field_g.traversable[5, 5])
    assert not bool(field_g.traversable[5, 8])

    # Step 2a: beneath (5, 5) with Beam selected -> selects Grapple (Select=1) and
    # weapon-cancel does NOT fight it back to Beam (Y=0).
    wram_sel = _make_wram(
        width=12,
        height=12,
        samus_x=5 * 16 + 8,
        samus_y=7 * 16 + 4,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAPPLE_MASK,
        selected_item=0,
        movement_type=3,
        pose=0x81,
        vertical_dir=2,
        velocity_y=1,
    )
    ov_g = rnav._OverlayState()
    out_sel = _ov_call(
        ram.parse_state(wram_sel),
        caps,
        field=field_g,
        target_px=tgt_g,
        dir_x=0.0,
        dir_y=-1.0,
        upcoming_req=pathfind._REQ_GRAPPLE,
        ov=ov_g,
    )
    assert out_sel[BTN["Select"]] == 1
    assert out_sel[BTN["Y"]] == 0

    # Step 2b: with Grapple selected (4) directly under (5, 5) -> breaks spin with Up+X!
    wram_fire = _make_wram(
        width=12,
        height=12,
        samus_x=5 * 16 + 8,
        samus_y=7 * 16 + 4,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAPPLE_MASK,
        selected_item=4,
        movement_type=3,
        pose=0x81,
        vertical_dir=2,
        velocity_y=1,
    )
    out_fire = _ov_call(
        ram.parse_state(wram_fire),
        caps,
        field=field_g,
        target_px=tgt_g,
        dir_x=0.0,
        dir_y=-1.0,
        upcoming_req=pathfind._REQ_GRAPPLE,
        ov=ov_g,
    )
    assert out_fire[BTN["Up"]] == 1
    assert out_fire[BTN["X"]] == 1
    assert ov_g.grapple_break_ticks == 1

    # Step 2c: while latched (mt=22) -> keeps holding Up+X continuously.
    wram_lat = _make_wram(
        width=12,
        height=12,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 4,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAPPLE_MASK,
        selected_item=4,
        movement_type=22,
        pose=0xB2,
    )
    out_lat = _ov_call(
        ram.parse_state(wram_lat),
        caps,
        field=field_g,
        target_px=tgt_g,
        dir_x=0.0,
        dir_y=-1.0,
        upcoming_req=pathfind._REQ_GRAPPLE,
        ov=ov_g,
    )
    assert out_lat[BTN["Up"]] == 1
    assert out_lat[BTN["X"]] == 1
    assert ov_g.grapple_latched is True


def test_wave6_oum_pit_dodge_wall_hop_and_shutter_early_return() -> None:
    # 1. Oum retreat on pit floor with an intact 0xC wall immediately left (col 3) and
    # an enemy approaching from right (+28, +16): hops RIGHT over the enemy instead of
    # backing into the 0xC wall.
    h, w = 12, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[10:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[7:10, 3] = 0xC  # intact shot wall directly left of col 4
    caps = pathfind.InventoryCaps(space_jump=True, morph=True, bombs=True)
    field = rnav.build_live_nav_field(clip, None, caps, (2 * 16 + 8, 2 * 16 + 8))
    wram_oum = _make_wram(
        width=w,
        height=h,
        samus_x=4 * 16 + 8,
        samus_y=8 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        movement_type=0,
        pose=0x01,
    )
    ov_oum = rnav._OverlayState(
        oum_bait_phase=1,
        oum_bait_slot=0,
        oum_bait_dir=-1,
        oum_corridor_y=5 * 16,
        oum_pit_x=4 * 16 + 8,
    )
    out_oum = _ov_call(
        ram.parse_state(wram_oum),
        caps,
        field=field,
        target_px=(2 * 16 + 8, 2 * 16 + 8),
        dir_x=-1.0,
        dir_y=0.0,
        enemy_rel_px=(28.0, 16.0),
        oum_enemies=((0, 6 * 16, 5 * 16, -1),),
        ov=ov_oum,
    )
    assert out_oum[BTN["Right"]] == 1
    assert out_oum[BTN["Left"]] == 0
    assert out_oum[BTN["A"]] == 1

    # 2. 0xD53F toggleable solid shutter directly ahead while Space-Jumping must return
    # early firing Beam (X=1, A=0) rather than falling through to Space Jump which zeroes X.
    wram_sh = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=6 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x81,
        vertical_dir=2,
        velocity_y=1,
    )
    out_sh = _ov_call(
        ram.parse_state(wram_sh),
        caps,
        field=field,
        target_px=(10 * 16 + 8, 6 * 16 + 8),
        dir_x=1.0,
        dir_y=0.0,
        shutter_blocker_rel_px=(14.0, 0.0),
        step_idx=0,
    )
    assert out_sh[BTN["X"]] == 1
    assert out_sh[BTN["A"]] == 0


def test_wave6_midair_pb_acid_unmorph_and_elevated_tunnel_hysteresis() -> None:
    # 1. Elevated 0xF wall over rising Acid (hazard_y_px=192): midair_pb_now initiates
    # morph+PB at wall height (by=5, bby=5), stays active through mid-air morph transition
    # pose 0x37 (mt=15), and once pb_wait_frames > 0 immediately unmorphs (Up=1) out of Acid.
    h, w = 14, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[13, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 13] = 0x8
    clip[1:5, 7] = 0x8
    clip[5:8, 7] = 0xF
    bts[5:8, 7] = 0x05
    clip[8:13, 7] = 0x8
    caps = pathfind.InventoryCaps(
        space_jump=True, morph=True, bombs=True, power_bombs=True
    )
    tgt = (2 * 16 + 8, 6 * 16 + 8)
    field = rnav.build_live_nav_field(clip, bts, caps, tgt, hazard_y_px=192)

    # Pose 0x37 (mt=15 mid-air morphing) keeps midair_pb_now active instead of aborting.
    wram_37 = _make_wram(
        width=w,
        height=h,
        samus_x=8 * 16 + 6,
        samus_y=6 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=5,
        selected_item=1,
        movement_type=15,
        pose=0x37,
        vertical_dir=2,
        velocity_y=1,
    )
    ov_pb = rnav._OverlayState(bomb_morph_phase=2, initial_pbs=5)
    out_37 = _ov_call(
        ram.parse_state(wram_37),
        caps,
        field=field,
        target_px=tgt,
        dir_x=-1.0,
        dir_y=0.0,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_pb,
    )
    assert out_37[BTN["Select"]] == 1 or out_37[BTN["Down"]] == 1

    # Once pb_wait_frames > 0 while morphed over Acid -> unmorph immediately (Up=1, Down=0).
    wram_wait = _make_wram(
        width=w,
        height=h,
        samus_x=8 * 16 + 6,
        samus_y=11 * 16,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=4,
        selected_item=3,
        movement_type=4,
        pose=0x1E,
    )
    ov_wait = rnav._OverlayState(pb_wait_frames=100, initial_pbs=4)
    out_wait = _ov_call(
        ram.parse_state(wram_wait),
        caps,
        field=field,
        target_px=tgt,
        dir_x=-0.5,
        dir_y=-0.85,
        upcoming_req=pathfind._REQ_BOMB,
        ov=ov_wait,
    )
    assert out_wait[BTN["Up"]] == 1
    assert out_wait[BTN["Down"]] == 0

    # 2. Climbing 4 tiles BELOW an elevated 0xF bomb ceiling (by=9, bby=5) without prior
    # morph commit must NOT trigger midair_in_pb_range / break Space Jump spin.
    clip_up = np.zeros((16, 12), dtype=np.uint8)
    bts_up = np.zeros((16, 12), dtype=np.uint8)
    clip_up[0, :] = 0x8
    clip_up[15, :] = 0x8
    clip_up[:, 0] = 0x8
    clip_up[:, 11] = 0x8
    clip_up[5, 1:11] = 0x8
    clip_up[5, 6] = 0xF
    bts_up[5, 6] = 0x05
    tgt_up = (6 * 16 + 8, 2 * 16 + 8)
    field_up = rnav.build_live_nav_field(clip_up, bts_up, caps, tgt_up)
    wram_far = _make_wram(
        width=12,
        height=16,
        samus_x=6 * 16 + 8,
        samus_y=9 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
        pbs=5,
        movement_type=3,
        pose=0x81,
        vertical_dir=2,
        velocity_y=1,
    )
    out_far = _ov_call(
        ram.parse_state(wram_far),
        caps,
        field=field_up,
        target_px=tgt_up,
        dir_x=0.0,
        dir_y=-1.0,
        upcoming_req=pathfind._REQ_BOMB,
    )
    assert out_far[BTN["Down"]] == 0
    assert out_far[BTN["A"]] == 1


def test_wave6_sj_climbing_polish_and_quicksand_spin_launch() -> None:
    caps = pathfind.InventoryCaps(space_jump=True)

    # 1. Grounded SJ launch already in _RUNNING (mt=1) facing RIGHT at dir_x=-0.22:
    # keeps running RIGHT and launches A=1 instead of aborting into a turnaround ping-pong.
    h, w = 12, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[10:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 11] = 0x8
    field = rnav.build_live_nav_field(clip, None, caps, (5 * 16 + 8, 2 * 16 + 8))
    wram_run = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 5,
        samus_y=8 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=1,
        pose=0x09,
    )
    out_run = _ov_call(
        ram.parse_state(wram_run),
        caps,
        field=field,
        target_px=(5 * 16 + 8, 2 * 16 + 8),
        dir_x=-0.22,
        dir_y=-0.97,
    )
    assert out_run[BTN["Right"]] == 1
    assert out_run[BTN["A"]] == 1

    # 2. Floating floor_slope at k==1 (by-1) nudges shoulder; ceil_slope tile is NOT
    # treated as an open 1-tile chimney by chim_tx.
    clip_sl = np.zeros((12, 12), dtype=np.uint8)
    bts_sl = np.zeros((12, 12), dtype=np.uint8)
    clip_sl[0, :] = 0x8
    clip_sl[11, :] = 0x8
    clip_sl[:, 0] = 0x8
    clip_sl[:, 11] = 0x8
    clip_sl[5, 6] = 0x1
    bts_sl[5, 6] = 0x12  # floating floor_slope at by-1 on right shoulder (col 6)
    field_sl = rnav.build_live_nav_field(clip_sl, bts_sl, caps, (5 * 16 + 8, 2 * 16 + 8))
    wram_sl = _make_wram(
        width=12,
        height=12,
        samus_x=5 * 16 + 12,  # l_sh=5, r_sh=6
        samus_y=6 * 16 + 8,   # by=6 -> floor_slope at (6, 5) = by-1
        collected_items=ram.SPACE_JUMP_MASK,
        movement_type=3,
        pose=0x81,
        vertical_dir=2,
        velocity_y=1,
    )
    out_sl = _ov_call(
        ram.parse_state(wram_sl),
        caps,
        field=field_sl,
        target_px=(5 * 16 + 8, 2 * 16 + 8),
        dir_x=0.0,
        dir_y=-1.0,
    )
    assert out_sl[BTN["Left"]] == 1
    assert out_sl[BTN["Right"]] == 0

    # 3. Bounded sj_enemy_hold tracks sj_enemy_hold_by across overhead bounces so it hits
    # cooldown (>22f) instead of resetting forever when a bouncing enemy rises past dy<-64.
    ov_eh = rnav._OverlayState(sj_enemy_hold_frames=20, sj_enemy_hold_by=6)
    # Enemy briefly bounces high (dy=-70), Samus is still at by=6 -> counter does NOT reset!
    _ov_call(
        ram.parse_state(wram_sl),
        caps,
        field=field,
        target_px=(5 * 16 + 8, 2 * 16 + 8),
        dir_x=0.0,
        dir_y=-1.0,
        enemy_rel_px=(0.0, -70.0),
        ov=ov_eh,
    )
    assert ov_eh.sj_enemy_hold_frames == 20
    # 3 more frames overhead -> trips cooldown (>22)!
    for _ in range(3):
        _ov_call(
            ram.parse_state(wram_sl),
            caps,
            field=field,
            target_px=(5 * 16 + 8, 2 * 16 + 8),
            dir_x=0.0,
            dir_y=-1.0,
            enemy_rel_px=(0.0, -24.0),
            ov=ov_eh,
        )
    assert ov_eh.sj_enemy_hold_cooldown > 0

    # 4. Quicksand SJ launch with dir_x==0 holds horizontal + B + A to enter Spin Jump.
    clip_qs = np.zeros((12, 12), dtype=np.uint8)
    bts_qs = np.zeros((12, 12), dtype=np.uint8)
    clip_qs[0, :] = 0x8
    clip_qs[11, :] = 0x8
    clip_qs[:, 0] = 0x8
    clip_qs[:, 11] = 0x8
    clip_qs[8:11, 2:10] = 0x3
    bts_qs[8:11, 2:10] = 0x80  # quicksand
    field_qs = rnav.build_live_nav_field(clip_qs, bts_qs, caps, (10 * 16 + 8, 4 * 16 + 8))
    wram_qs = _make_wram(
        width=12,
        height=12,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=2,
        pose=0x14,
        vertical_dir=2,
        velocity_y=1,
    )
    out_qs = _ov_call(
        ram.parse_state(wram_qs),
        caps,
        field=field_qs,
        target_px=(10 * 16 + 8, 4 * 16 + 8),
        dir_x=0.0,
        dir_y=-1.0,
    )
    assert out_qs[BTN["Right"]] == 1
    assert out_qs[BTN["B"]] == 1
    assert out_qs[BTN["A"]] == 1


def test_wave6_non_sj_lava_escape_ceil_spike_cut_and_midair_down_guard() -> None:
    caps = pathfind.InventoryCaps(morph=True, power_bombs=True)
    h, w = 14, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[13, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 13] = 0x8
    clip[7, 4:9] = 0xA  # overhead ceiling spikes
    tgt = (2 * 16 + 8, 8 * 16 + 8)
    field = rnav.build_live_nav_field(clip, None, caps, tgt, hazard_y_px=192)

    # 1. Sinking in Lava without Space Jump (mt=24, grounded=False): immediately jumps out!
    wram_lava = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=12 * 16,  # sy+20 = 212 >= 192 (in_hazard_liquid)
        collected_items=ram.MORPH_BALL_MASK,
        movement_type=24,
        pose=0x87,
        vertical_dir=2,
        velocity_y=1,
    )
    out_lava = _ov_call(
        ram.parse_state(wram_lava),
        caps,
        field=field,
        target_px=tgt,
        dir_x=-0.8,
        dir_y=-0.6,
    )
    assert out_lava[BTN["A"]] == 1
    assert out_lava[BTN["Left"]] == 1
    assert out_lava[BTN["Down"]] == 0

    # 2. Rising directly beneath 0xA ceiling spikes over Lava (by=9, spike at row 7)
    # with stray NN A=1 and Down=1: cuts A=0 and strips mid-air Down=0!
    wram_sp = _make_wram(
        width=w,
        height=h,
        samus_x=6 * 16 + 8,
        samus_y=9 * 16 + 4,  # sy=148 >= 192-96, by=9 -> spike at by-2 (row 7)
        collected_items=ram.MORPH_BALL_MASK,
        movement_type=2,
        pose=0x52,
        vertical_dir=1,
        velocity_y=3,
    )
    raw = np.zeros(N_BUTTONS, dtype=np.int8)
    raw[BTN["Left"]] = 1
    raw[BTN["A"]] = 1
    raw[BTN["Down"]] = 1
    out_sp = _ov_call(
        ram.parse_state(wram_sp),
        caps,
        field=field,
        target_px=tgt,
        dir_x=-0.95,
        dir_y=-0.30,
        raw_action=raw,
    )
    assert out_sp[BTN["A"]] == 0
    assert out_sp[BTN["Down"]] == 0


def test_landing_rom_regression_guards() -> None:
    # 1. Approach-side speed_only_mask: 0xB:0x0F block with only 4 open tiles on the
    #    left (target side is right -> approach from left) must stay solid even if the
    #    far right side has 16 open tiles.
    h, w = 8, 28
    clip_sp = np.zeros((h, w), dtype=np.uint8)
    bts_sp = np.zeros((h, w), dtype=np.uint8)
    clip_sp[0, :] = 0x8
    clip_sp[h - 1, :] = 0x8
    clip_sp[:, 0] = 0x8
    clip_sp[:, w - 1] = 0x8
    clip_sp[5:7, 5] = 0xB
    bts_sp[5:7, 5] = 0x0F  # speed block at col 5 standing on row-7 floor: 4 tiles left, 21 tiles right
    caps_spd = pathfind.InventoryCaps(speed_booster=True, gravity=True, hi_jump=True)
    # Target on the right (col 24) -> approaching from left (only 4 tiles) -> masked solid!
    f_from_left = rnav.build_live_nav_field(clip_sp, bts_sp, caps_spd, (24 * 16 + 8, 6 * 16 + 8))
    assert f_from_left.solid_pad[6 + rnav.GRID_CENTER, 5 + rnav.GRID_CENTER] > 0.5
    # Target on the left (col 2) -> approaching from right (21 tiles >= 8) -> traversable!
    f_from_right = rnav.build_live_nav_field(clip_sp, bts_sp, caps_spd, (2 * 16 + 8, 6 * 16 + 8))
    assert f_from_right.solid_pad[6 + rnav.GRID_CENTER, 5 + rnav.GRID_CENTER] < 0.5

    # 2. Pinched 1-tile morph tunnel 0xF:0x01 keeps _REQ_BOMB and screw_mask=False even with
    #    Screw Attack (cannot spin-jump inside a 1-tile ceiling+floor pinch), while an open-above
    #    0xF:0x01 block sets screw_mask=True and req=0.
    clip_sc = np.zeros((10, 12), dtype=np.uint8)
    bts_sc = np.zeros((10, 12), dtype=np.uint8)
    clip_sc[0, :] = 0x8
    clip_sc[9, :] = 0x8
    clip_sc[:, 0] = 0x8
    clip_sc[:, 11] = 0x8
    clip_sc[5, 4:7] = 0x8  # ceiling directly above row 6
    clip_sc[7, 4:7] = 0x8  # floor directly below row 6
    clip_sc[6, 5] = 0xF
    bts_sc[6, 5] = 0x01  # pinched 1-tile tunnel bomb block
    clip_sc[3, 5] = 0xF
    bts_sc[3, 5] = 0x01  # open-above bomb block
    caps_sc = pathfind.InventoryCaps(morph=True, bombs=True, screw_attack=True, space_jump=True)
    f_sc = rnav.build_live_nav_field(clip_sc, bts_sc, caps_sc, (9 * 16 + 8, 6 * 16 + 8))
    assert not bool(f_sc.screw_mask[6, 5])
    assert bool(int(f_sc.req_mask[6, 5]) & pathfind._REQ_BOMB)
    assert bool(f_sc.screw_mask[3, 5])
    assert int(f_sc.req_mask[3, 5]) == 0

    # 3. Bottom-row exterior floor door (row h-1) in Guardrail #8 must not block horizontal
    #    motion on row h-2 above it.
    clip_fd = np.zeros((10, 12), dtype=np.uint8)
    clip_fd[0, :] = 0x8
    clip_fd[9, :] = 0x8
    clip_fd[:, 0] = 0x8
    clip_fd[:, 11] = 0x8
    clip_fd[9, 6:8] = 0x9  # non-target floor door on bottom row
    caps_fd = pathfind.InventoryCaps(hi_jump=True)
    f_fd = rnav.build_live_nav_field(clip_fd, None, caps_fd, (10 * 16 + 8, 2 * 16 + 8))
    wram_fd = _make_wram(
        width=12,
        height=10,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 8,
        facing=ram.FACING_RIGHT,
        movement_type=1,
        pose=0x09,
    )
    raw_r = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_r[BTN["Right"]] = 1
    out_fd = _ov_call(
        ram.parse_state(wram_fd),
        caps_fd,
        field=f_fd,
        target_px=(10 * 16 + 8, 2 * 16 + 8),
        dir_x=1.0,
        dir_y=0.0,
        raw_action=raw_r,
    )
    assert out_fd[BTN["Right"]] == 1

    # 4. Screw-Attack-immune flyer (enemy_screw_immune=True, e.g. Ripper II 0xD47F):
    #    Space Jump climbs sidestep it even with caps.screw_attack=True.
    clip_rp = np.zeros((14, 12), dtype=np.uint8)
    clip_rp[0, :] = 0x8
    clip_rp[13, :] = 0x8
    clip_rp[:, 0:2] = 0x8
    clip_rp[:, 10:12] = 0x8
    f_rp = rnav.build_live_nav_field(clip_rp, None, caps_sc, (5 * 16 + 8, 2 * 16 + 8))
    wram_rp = _make_wram(
        width=12,
        height=14,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x81,
        vertical_dir=1,
        velocity_y=3,
    )
    out_rp = _ov_call(
        ram.parse_state(wram_rp),
        caps_sc,
        field=f_rp,
        target_px=(5 * 16 + 8, 2 * 16 + 8),
        dir_x=0.0,
        dir_y=-1.0,
        enemy_rel_px=(10.0, -24.0),
        enemy_screw_immune=True,
    )
    assert out_rp[BTN["Left"]] == 1
    assert out_rp[BTN["Right"]] == 0

    # 5. Horizontal Space Jump glide cuts rise (A=0 at vy=4) when a non-Screw-Attack enemy
    #    is directly overhead instead of rising straight into its hitbox.
    caps_sj = pathfind.InventoryCaps(space_jump=True, gravity=True)
    wram_oh = _make_wram(
        width=12,
        height=14,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x1B,
        vertical_dir=1,
        velocity_y=4,
    )
    out_oh = _ov_call(
        ram.parse_state(wram_oh),
        caps_sj,
        field=f_rp,
        target_px=(9 * 16 + 8, 11 * 16 + 8),
        dir_x=1.0,
        dir_y=0.05,
        enemy_rel_px=(-2.0, -36.0),
    )
    assert out_oh[BTN["A"]] == 0

    # 6. pb_waiting_over_hazard does NOT unmorph Samus 500px above bottom-of-room Acid
    #    while waiting for a Power Bomb to detonate on a PB floor block!
    clip_pb = np.zeros((44, 12), dtype=np.uint8)
    bts_pb = np.zeros((44, 12), dtype=np.uint8)
    clip_pb[0, :] = 0x8
    clip_pb[43, :] = 0x8
    clip_pb[:, 0] = 0x8
    clip_pb[:, 11] = 0x8
    clip_pb[9, 1:11] = 0x8
    clip_pb[9, 5] = 0xC
    bts_pb[9, 5] = 0x09  # PB floor block at row 9 (y=144), while Acid is at y=688!
    caps_pb = pathfind.InventoryCaps(morph=True, power_bombs=True, space_jump=True)
    f_pb = rnav.build_live_nav_field(
        clip_pb, bts_pb, caps_pb, (5 * 16 + 8, 40 * 16 + 8), hazard_y_px=688
    )
    wram_pb = _make_wram(
        width=12,
        height=44,
        samus_x=5 * 16 + 8,
        samus_y=8 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK,
        pbs=5,
        movement_type=17,
        pose=0x7A,  # morphed on PB floor
    )
    ov_pb = rnav._OverlayState(pb_wait_frames=40, bomb_morph_phase=3)
    out_pb = _ov_call(
        ram.parse_state(wram_pb),
        caps_pb,
        field=f_pb,
        target_px=(5 * 16 + 8, 40 * 16 + 8),
        dir_x=0.0,
        dir_y=1.0,
        ov=ov_pb,
    )
    assert out_pb[BTN["Up"]] == 0  # stays morphed waiting for PB blast!

    # 7. Frame 1 of a non-SJ spin jump off the floor beside a left wall (vd=1, vy=4,
    #    same_x_prev=True, touch_l=True): rising_launch_wj keeps A=1 instead of
    #    cutting the jump to vy=0 via wall-jump release!
    clip_rl = np.zeros((12, 12), dtype=np.uint8)
    clip_rl[0, :] = 0x8
    clip_rl[11, :] = 0x8
    clip_rl[:, 0:2] = 0x8  # left wall cols 0..1
    clip_rl[:, 11] = 0x8
    caps_rl = pathfind.InventoryCaps(wall_jump=True)
    f_rl = rnav.build_live_nav_field(clip_rl, None, caps_rl, (2 * 16 + 8, 4 * 16 + 8))
    wram_rl = _make_wram(
        width=12,
        height=12,
        samus_x=2 * 16 + 5,  # sx%16==5 <= 10 beside left wall col 1
        samus_y=9 * 16 + 8,
        facing=ram.FACING_RIGHT,
        movement_type=3,
        pose=0x19,
        vertical_dir=1,
        velocity_y=4,
    )
    ov_rl = rnav._OverlayState(
        prev_samus_x=2 * 16 + 5, prev_samus_y=9 * 16 + 8, prev_a_held=True
    )
    raw_rl = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_rl[BTN["Left"]] = 1
    raw_rl[BTN["A"]] = 1
    raw_rl[BTN["X"]] = 1
    out_rl = _ov_call(
        ram.parse_state(wram_rl),
        caps_rl,
        field=f_rl,
        target_px=(2 * 16 + 8, 4 * 16 + 8),
        dir_x=-0.4,
        dir_y=-0.92,
        ov=ov_rl,
        raw_action=raw_rl,
    )
    assert out_rl[BTN["A"]] == 1
    assert ov_rl.wj_kick_dir == 0
