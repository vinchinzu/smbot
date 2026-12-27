"""Offline unit tests and live ROM verification for Map Rando Tier 0 reactive_nav."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np
import pytest
import torch

from retro_harness import fastcore
from retro_harness.controls import SNES_BUTTON_NAMES
from super_metroid import plm, ram
from super_metroid.direct_weights.circuit_compiler import (
    BTN,
    GRID_CENTER,
    GRID_CHANNELS,
    GRID_SIZE,
    HIDDEN_STATE_DIM,
    N_BUTTONS,
    SC,
    SCALAR_DIM,
    SNES12_NAMES,
    DirectWeightReactiveNet,
)
from super_metroid.maprando import reactive_nav as rnav
from super_metroid.maprando.runner import MapRandoSession
from super_metroid.rooms import pathfind
from super_metroid.routes.controller_common import POSE_ELEVATOR


def _put_u16(buf: np.ndarray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


def _set_clip(
    wram: np.ndarray, width: int, bx: int, by: int, clip_nibble: int, bts: int = 0
) -> None:
    idx = by * width + bx
    _put_u16(wram, ram.ADDR_LEVEL_DATA + 2 * idx, (clip_nibble & 0xF) << 12)
    wram[ram.ADDR_BTS_DATA + idx] = bts & 0xFF


def _add_plm(
    wram: np.ndarray,
    width: int,
    slot: int,
    plm_id: int,
    bx: int,
    by: int,
    arg: int = 0,
) -> None:
    _put_u16(wram, plm.ADDR_PLM_ID + 2 * slot, plm_id)
    _put_u16(wram, plm.ADDR_PLM_BLOCK + 2 * slot, (by * width + bx) * 2)
    _put_u16(wram, plm.ADDR_PLM_INST + 2 * slot, 0xE000)
    _put_u16(wram, plm.ADDR_PLM_ROOM_ARG + 2 * slot, arg)


def _make_corridor_wram(
    *,
    room_id: int = 0x91F8,
    width: int = 32,
    height: int = 12,
    samus_x: int = 40,
    samus_y: int = 104,
    health: int = 99,
    collected_items: int = 0,
    missiles: int = 0,
    supers: int = 0,
    pbs: int = 0,
    selected_item: int = 0,
) -> np.ndarray:
    """Create a synthetic flat corridor WRAM (solid ceiling y=0..2, floor y=8..11)."""
    wram = np.zeros(0x20000, dtype=np.uint8)
    _put_u16(wram, ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
    _put_u16(wram, ram.ADDR_ROOM_ID, room_id)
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
    wram[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    _put_u16(wram, rnav._ADDR_SAMUS_INPUT_HANDLER, rnav._SAMUS_INPUT_NORMAL)
    for y in range(height):
        for x in range(width):
            is_wall = y <= 2 or y >= 8 or x == 0 or x == width - 1
            _set_clip(wram, width, x, y, 0x8 if is_wall else 0x0)
    return wram


class _SimEnv:
    """In-memory WRAM simulator with customizable per-step physics hook."""

    def __init__(
        self,
        wram: np.ndarray,
        on_step: Callable[[np.ndarray, np.ndarray, int], None] | None = None,
    ) -> None:
        self.wram = wram
        self.on_step = on_step
        self.step_count = 0
        self.em = self
        self.data = SimpleNamespace(
            memory=SimpleNamespace(blocks={ram.SNES_WRAM_BANK: self.wram}),
            update_ram=lambda: None,
        )

    def get_ram(self) -> np.ndarray:
        return self.wram[:0x2000]

    def get_state(self) -> bytes:
        return bytes(self.wram)

    def set_state(self, blob: bytes) -> None:
        self.wram[:] = np.frombuffer(blob, dtype=np.uint8)

    def step(
        self, action: np.ndarray
    ) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        self.step_count += 1
        if self.on_step is not None:
            self.on_step(self.wram, np.asarray(action, dtype=np.int8), self.step_count)
        return np.zeros((1, 1, 3), dtype=np.uint8), 0.0, False, False, {}


# ---------------------------------------------------------------------------
# Offline unit tests
# ---------------------------------------------------------------------------


def test_button_order_matches_retro_harness() -> None:
    assert len(SNES12_NAMES) == N_BUTTONS == 12
    assert tuple(n.upper() for n in SNES12_NAMES) == SNES_BUTTON_NAMES


def test_load_reactive_net_cached_and_fallback(tmp_path: Path) -> None:
    net1 = rnav.load_reactive_net()
    net2 = rnav.load_reactive_net()
    assert isinstance(net1, DirectWeightReactiveNet)
    assert net1 is net2
    assert not net1.training

    # Fallback to compile_reactive_weights when path does not exist
    missing = tmp_path / "does_not_exist.pt"
    net_fb = rnav.load_reactive_net(missing)
    assert isinstance(net_fb, DirectWeightReactiveNet)
    assert not net_fb.training

    grid = torch.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE), dtype=torch.float32)
    scalars = torch.zeros((1, SCALAR_DIM), dtype=torch.float32)
    h0 = net_fb.init_hidden(1)
    assert h0.shape == (1, HIDDEN_STATE_DIM)
    with torch.no_grad():
        probs, h1, _l1, _l2 = net_fb(grid, scalars, h0)
    assert probs.shape == (1, N_BUTTONS)
    assert h1.shape == (1, HIDDEN_STATE_DIM)


def test_build_live_nav_field_clip_bts_and_capability_gating() -> None:
    # 16x8 room with:
    # - normal shot block 0xC (bts=0) at (4, 4)
    # - Chozo orb 0xC (bts=0x45) at (6, 4)
    # - Super block 0xC (bts=0x0A) at (8, 4)
    # - Bomb block 0xF (bts=0x00) at (10, 4)
    # - Door tile 0x9 at (15, 4) and V-ext 0xD at (14, 5) pointing up (-1=0xFF) to 0xC cap at (14, 4)
    h, w = 8, 16
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[4, 4] = 0xC
    bts[4, 4] = 0x00
    clip[4, 6] = 0xC
    bts[4, 6] = 0x45  # Chozo orb
    clip[4, 8] = 0xC
    bts[4, 8] = 0x0A  # Super block
    clip[4, 10] = 0xF
    bts[4, 10] = 0x00  # Bomb block
    clip[4, 14] = 0xC
    bts[4, 14] = 0x40  # Door cap
    clip[5, 14] = 0xD
    bts[5, 14] = 0xFF  # -1 vertical extension -> (14, 4)
    clip[4, 15] = 0x9  # Door transition tile

    pad = GRID_CENTER
    # Without supers or bombs
    caps_none = pathfind.InventoryCaps()
    f_door = rnav.build_live_nav_field(
        clip, bts, caps_none, (15 * 16 + 8, 4 * 16 + 8), goal_kind="door"
    )
    assert f_door.has_breakables_on_grid is True
    # Shot block, Chozo orb, door cap, V-ext of door cap, and door tile are in door_pad
    assert f_door.door_pad[pad + 4, pad + 4] == 1.0
    assert f_door.door_pad[pad + 4, pad + 6] == 1.0
    assert f_door.door_pad[pad + 4, pad + 14] == 1.0
    assert f_door.door_pad[pad + 5, pad + 14] == 1.0
    assert f_door.door_pad[pad + 4, pad + 15] == 1.0
    # Super block & Bomb block are SOLID (not door_pad) without caps
    assert f_door.solid_pad[pad + 4, pad + 8] == 1.0
    assert f_door.door_pad[pad + 4, pad + 8] == 0.0
    assert f_door.solid_pad[pad + 4, pad + 10] == 1.0
    assert f_door.door_pad[pad + 4, pad + 10] == 0.0

    # With supers and bombs -> both become shootable/breakable and traversable
    caps_all = pathfind.InventoryCaps(supers=True, bombs=True)
    f_all = rnav.build_live_nav_field(
        clip, bts, caps_all, (15 * 16 + 8, 4 * 16 + 8), goal_kind="door"
    )
    assert f_all.door_pad[pad + 4, pad + 8] == 1.0
    assert f_all.solid_pad[pad + 4, pad + 8] == 0.0
    assert f_all.door_pad[pad + 4, pad + 10] == 1.0
    assert f_all.solid_pad[pad + 4, pad + 10] == 0.0

    # With goal_kind="item": 0x9 doors excluded from door_pad, Chozo orb kept!
    f_item = rnav.build_live_nav_field(
        clip, bts, caps_none, (6 * 16 + 8, 4 * 16 + 8), goal_kind="item"
    )
    assert f_item.door_pad[pad + 4, pad + 15] == 0.0
    assert f_item.door_pad[pad + 4, pad + 6] == 1.0


def test_live_bfs_compass_morph_hint_and_wall_detour() -> None:
    # 12x8 room with a 1-tile-tall morph tunnel at row 5, cols 5..7
    h, w = 8, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    # Barrier across cols 5..7 except row 5
    for y in range(1, h - 1):
        if y != 5:
            clip[y, 5:8] = 0x8
    clip[6, :] = 0x8

    target = (9 * 16 + 8, 5 * 16 + 8)
    f_no_morph = rnav.build_live_nav_field(
        clip, None, pathfind.InventoryCaps(morph=False), target
    )
    _dx, _dy, hint_no, dist_no, _req = rnav.live_bfs_compass(
        f_no_morph, 3 * 16 + 8, 5 * 16 - 4, target
    )
    assert not np.isfinite(dist_no)
    assert hint_no == 0.0

    f_morph = rnav.build_live_nav_field(
        clip, None, pathfind.InventoryCaps(morph=True), target
    )
    dx, _dy, hint_yes, dist_yes, req = rnav.live_bfs_compass(
        f_morph, 3 * 16 + 8, 5 * 16 - 4, target
    )
    assert np.isfinite(dist_yes)
    assert dx > 0.5
    assert hint_yes == 1.0
    assert bool(req & pathfind._REQ_MORPH)


def test_build_live_observation_shapes_enemy_and_chozo_flag() -> None:
    wram = _make_corridor_wram(samus_x=64, samus_y=104)
    # Place a Chozo orb at (8, 6)
    _set_clip(wram, 32, 8, 6, 0xC, bts=0x45)
    # Place one living enemy at (96, 104) with HP=20 in enemy slot 0
    _put_u16(wram, 0x0F78, 0xDCFF)  # enemy_id != 0
    _put_u16(wram, 0x0F7A, 96)      # x
    _put_u16(wram, 0x0F7E, 104)     # y
    _put_u16(wram, 0x0F8C, 20)      # hp

    env = _SimEnv(wram)
    st = ram.parse_env_state(env)
    cd = ram.read_room_clipdata(env)
    field = rnav.build_live_nav_field(
        cd.clip, cd.bts, pathfind.InventoryCaps(), (8 * 16 + 8, 6 * 16 + 8), goal_kind="item"
    )
    grid_t, sc_t, dx, _dy, dist, _req = rnav.build_live_observation(
        env, st, field, (8 * 16 + 8, 6 * 16 + 8), goal_kind="item"
    )
    assert tuple(grid_t.shape) == (1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE)
    assert tuple(sc_t.shape) == (1, SCALAR_DIM)
    assert dx > 0.5
    assert np.isfinite(dist)
    # Enemy rendered in channel 2 at dx=+2 tiles -> col GRID_CENTER + 2
    assert float(grid_t[0, 2, GRID_CENTER, GRID_CENTER + 2]) == 1.0
    assert float(sc_t[0, SC["enemy_present"]]) == 1.0
    assert float(sc_t[0, SC["enemy_close"]]) == 1.0
    # Because Chozo orb is still intact, goal_is_item is 0 so NN shoots it
    assert float(sc_t[0, SC["goal_is_item"]]) == 0.0

    # Once Chozo orb breaks to air (0x0), goal_is_item becomes 1.0
    _set_clip(wram, 32, 8, 6, 0x0, bts=0x00)
    cd2 = ram.read_room_clipdata(env)
    field2 = rnav.build_live_nav_field(
        cd2.clip, cd2.bts, pathfind.InventoryCaps(), (8 * 16 + 8, 6 * 16 + 8), goal_kind="item"
    )
    _g2, sc2, *_ = rnav.build_live_observation(
        env, st, field2, (8 * 16 + 8, 6 * 16 + 8), goal_kind="item"
    )
    assert float(sc2[0, SC["goal_is_item"]]) == 1.0


def test_overlay_space_jump_cadence() -> None:
    wram = _make_corridor_wram(
        samus_x=100, samus_y=120, collected_items=ram.SPACE_JUMP_MASK
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)  # falling
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 2)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    ov = rnav._OverlayState(prev_a_held=False)

    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["X"]] = 1  # should be suppressed far from door to preserve spin jump
    out = rnav._apply_overlays(
        act.copy(),
        st,
        caps,
        dir_x=0.2,
        dir_y=-0.95,
        target_px=(120, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=ov,
    )
    assert out[BTN["A"]] == 1
    assert out[BTN["X"]] == 0
    assert out[BTN["Right"]] == 1

    # When A was held on previous frame, Space Jump releases A for clean re-tap
    ov.prev_a_held = True
    out2 = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8),
        st,
        caps,
        dir_x=0.2,
        dir_y=-0.95,
        target_px=(120, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=1,
        ov=ov,
    )
    assert out2[BTN["A"]] == 0


def test_overlay_ammo_doors_and_blue_beam_cancel() -> None:
    # Red door -> Select toward missiles (1), suppressing X while switching
    wram = _make_corridor_wram(samus_x=200, samus_y=104, missiles=10, selected_item=0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    ov = rnav._OverlayState()
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["X"]] = 1
    out = rnav._apply_overlays(
        act.copy(),
        st,
        caps,
        dir_x=1.0,
        dir_y=0.0,
        target_px=(248, 104),
        goal_kind="door",
        lock_color="red",
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=ov,
    )
    assert out[BTN["Select"]] == 1
    assert out[BTN["X"]] == 0

    # Green door with supers -> Select toward supers (2)
    wram_g = _make_corridor_wram(samus_x=200, samus_y=104, supers=5, selected_item=1)
    st_g = ram.parse_state(wram_g)
    out_g = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_g,
        pathfind.inventory_caps_from_state(st_g),
        dir_x=1.0,
        dir_y=0.0,
        target_px=(248, 104),
        goal_kind="door",
        lock_color="green",
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(),
    )
    assert out_g[BTN["Select"]] == 1

    # Blue door when missiles are accidentally selected -> Y to cancel to beam
    wram_b = _make_corridor_wram(samus_x=200, samus_y=104, missiles=10, selected_item=1)
    st_b = ram.parse_state(wram_b)
    out_b = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_b,
        pathfind.inventory_caps_from_state(st_b),
        dir_x=1.0,
        dir_y=0.0,
        target_px=(248, 104),
        goal_kind="door",
        lock_color="blue",
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(),
    )
    assert out_b[BTN["Y"]] == 1

    # Yellow door when morphed + PB selected -> presses X to lay Power Bomb
    wram_y = _make_corridor_wram(
        samus_x=200,
        samus_y=104,
        collected_items=ram.MORPH_BALL_MASK,
        pbs=5,
        selected_item=3,
    )
    wram_y[ram.ADDR_MOVEMENT_TYPE] = 0x04  # morphed
    st_y = ram.parse_state(wram_y)
    out_y = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_y,
        pathfind.inventory_caps_from_state(st_y),
        dir_x=1.0,
        dir_y=0.0,
        target_px=(248, 104),
        goal_kind="door",
        lock_color="yellow",
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(initial_pbs=5),
    )
    assert out_y[BTN["X"]] == 1
    assert out_y[BTN["Left"]] == 0
    assert out_y[BTN["Right"]] == 0


def test_overlay_elevator_pad_holds_down_and_idles_when_riding() -> None:
    wram = _make_corridor_wram(samus_x=124, samus_y=104)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    act = np.ones(N_BUTTONS, dtype=np.int8)
    out = rnav._apply_overlays(
        act.copy(),
        st,
        caps,
        dir_x=0.0,
        dir_y=1.0,
        target_px=(128, 108),
        goal_kind="door",
        lock_color=None,
        is_elevator=True,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(),
    )
    assert out[BTN["Down"]] == 1
    assert int(out.sum()) == 1  # only Down pressed

    # Once riding (POSE_ELEVATOR), outputs clean idle
    _put_u16(wram, ram.ADDR_SAMUS_POSE, POSE_ELEVATOR)
    st_ride = ram.parse_state(wram)
    out_ride = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8),
        st_ride,
        caps,
        dir_x=0.0,
        dir_y=1.0,
        target_px=(128, 108),
        goal_kind="door",
        lock_color=None,
        is_elevator=True,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=1,
        ov=rnav._OverlayState(),
    )
    assert int(out_ride.sum()) == 0


def test_run_reactive_nav_region_door_item_and_no_path() -> None:
    # 1. No path -> returns reason="no_path" immediately
    wram_blocked = _make_corridor_wram(samus_x=40, samus_y=104)
    for y in range(12):
        _set_clip(wram_blocked, 32, 10, y, 0x8)  # full vertical wall
    env_b = _SimEnv(wram_blocked)
    sess_b = MapRandoSession(env_b)
    res_b = rnav.run_reactive_nav(sess_b, (20 * 16, 104), goal_kind="region")
    assert res_b.reached is False
    assert res_b.reason == "no_path"
    assert res_b.frames == 0

    # 2. Region goal reached smoothly
    wram_r = _make_corridor_wram(samus_x=40, samus_y=104)

    def _sim_walk(buf: np.ndarray, act: np.ndarray, _step: int) -> None:
        sx = int(buf[ram.ADDR_SAMUS_X]) | (int(buf[ram.ADDR_SAMUS_X + 1]) << 8)
        if act[BTN["Right"]]:
            sx += 4
        elif act[BTN["Left"]]:
            sx = max(16, sx - 4)
        _put_u16(buf, ram.ADDR_SAMUS_X, sx)

    env_r = _SimEnv(wram_r, on_step=_sim_walk)
    sess_r = MapRandoSession(env_r)
    res_r = rnav.run_reactive_nav(sess_r, (200, 104), goal_kind="region")
    assert res_r.reached is True
    assert res_r.reason == "region_reached"
    assert res_r.actions.shape == (res_r.frames, 12)
    assert res_r.actions.dtype == np.int8
    assert res_r.damage_taken == 0

    # 3. Door goal -> room_id switches, waits through door_transition == 1 -> 0
    wram_d = _make_corridor_wram(room_id=0x91F8, samus_x=160, samus_y=104)
    for y in range(4, 8):
        _set_clip(wram_d, 32, 31, y, 0x9)
    trans_left = {"n": 0}

    def _sim_door(buf: np.ndarray, act: np.ndarray, _step: int) -> None:
        if trans_left["n"] > 0:
            trans_left["n"] -= 1
            if trans_left["n"] == 0:
                _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 0)
            return
        cur_room = int(buf[ram.ADDR_ROOM_ID]) | (int(buf[ram.ADDR_ROOM_ID + 1]) << 8)
        if cur_room != 0x91F8:
            return
        sx = int(buf[ram.ADDR_SAMUS_X]) | (int(buf[ram.ADDR_SAMUS_X + 1]) << 8)
        if act[BTN["Right"]]:
            sx += 6
        _put_u16(buf, ram.ADDR_SAMUS_X, sx)
        if sx >= 480:
            _put_u16(buf, ram.ADDR_ROOM_ID, 0x95FF)
            _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 1)
            trans_left["n"] = 4

    env_d = _SimEnv(wram_d, on_step=_sim_door)
    sess_d = MapRandoSession(env_d)
    res_d = rnav.run_reactive_nav(sess_d, (31 * 16 + 8, 104), goal_kind="door")
    assert res_d.reached is True
    assert res_d.reason == "door_entered"
    assert sess_d.state.room_id == 0x95FF
    assert sess_d.state.door_transition == 0

    # 4. Item goal -> flips collected_items + dismisses fanfare via Y pulses
    wram_i = _make_corridor_wram(samus_x=40, samus_y=104)
    _add_plm(wram_i, 32, 39, 0xEF1B, 14, 6, arg=10)  # SpaceJump visible
    fanfare = {"ticks": 0}

    def _sim_item(buf: np.ndarray, act: np.ndarray, _step: int) -> None:
        if fanfare["ticks"] > 0:
            fanfare["ticks"] -= 1
            if fanfare["ticks"] == 0:
                igt = int(buf[rnav._ADDR_GAME_CLOCK_FRAMES]) | (
                    int(buf[rnav._ADDR_GAME_CLOCK_FRAMES + 1]) << 8
                )
                _put_u16(buf, rnav._ADDR_GAME_CLOCK_FRAMES, igt + 1)
            return
        sx = int(buf[ram.ADDR_SAMUS_X]) | (int(buf[ram.ADDR_SAMUS_X + 1]) << 8)
        if act[BTN["Right"]]:
            sx += 5
        _put_u16(buf, ram.ADDR_SAMUS_X, sx)
        if sx >= 14 * 16:
            _put_u16(buf, ram.ADDR_COLLECTED_ITEMS, ram.SPACE_JUMP_MASK)
            _put_u16(buf, plm.ADDR_PLM_ID + 2 * 39, 0)
            fanfare["ticks"] = 5

    env_i = _SimEnv(wram_i, on_step=_sim_item)
    sess_i = MapRandoSession(env_i)
    res_i = rnav.run_reactive_nav(
        sess_i,
        (14 * 16 + 8, 6 * 16 + 8),
        goal_kind="item",
        item_plm_slot=39,
        item_name="space_jump",
    )
    assert res_i.reached is True
    assert res_i.reason == "item_collected"
    assert bool(sess_i.state.collected_items & ram.SPACE_JUMP_MASK)


def test_run_reactive_nav_stall_best_snapshot_and_restore_on_fail() -> None:
    # Samus walks 8 tiles right while grounded+safe, then hits an invisible ceiling/wall
    # and stalls while airborne/hurt to verify best_snapshot only captures grounded+safe state!
    wram = _make_corridor_wram(samus_x=40, samus_y=104)
    start_x = 40

    def _sim_progress_then_stall(buf: np.ndarray, act: np.ndarray, step: int) -> None:
        sx = int(buf[ram.ADDR_SAMUS_X]) | (int(buf[ram.ADDR_SAMUS_X + 1]) << 8)
        if sx < 200 and act[BTN["Right"]]:
            sx = min(200, sx + 4)
            _put_u16(buf, ram.ADDR_SAMUS_X, sx)
            _put_u16(buf, ram.ADDR_VERTICAL_DIRECTION, 0)
            _put_u16(buf, ram.ADDR_INVINCIBILITY_TIMER, 0)
        elif step == 45:
            # Move slightly closer while HURT & AIRBORNE -> must NOT overwrite best_snapshot!
            _put_u16(buf, ram.ADDR_SAMUS_X, 232)
            _put_u16(buf, ram.ADDR_VERTICAL_DIRECTION, 2)
            _put_u16(buf, ram.ADDR_INVINCIBILITY_TIMER, 30)

    env = _SimEnv(wram, on_step=_sim_progress_then_stall)
    sess = MapRandoSession(env)
    res = rnav.run_reactive_nav(
        sess,
        (29 * 16, 104),
        goal_kind="region",
        stall_frames=30,
        restore_on_fail=True,
    )
    assert res.reached is False
    assert res.reason == "stalled"
    assert res.best_snapshot is not None
    assert res.best_actions_prefix_len > 0
    assert res.best_dist_tiles < res.start_dist_tiles - 4.0
    # Caller env restored to start_snapshot because restore_on_fail=True
    assert sess.state.samus_x == start_x
    # Inspecting best_snapshot confirms it saved the grounded, unhurt x<=200 state (not x=232 hurt!)
    snap_state = ram.parse_state(np.frombuffer(res.best_snapshot, dtype=np.uint8))
    assert snap_state.samus_x <= 200
    assert snap_state.vertical_direction == 0
    assert snap_state.invincibility_timer == 0


def test_run_reactive_nav_damage_abort() -> None:
    wram = _make_corridor_wram(samus_x=40, samus_y=104, health=99)

    def _sim_hurt(buf: np.ndarray, _act: np.ndarray, step: int) -> None:
        if step >= 5:
            _put_u16(buf, ram.ADDR_HEALTH, 60)

    env = _SimEnv(wram, on_step=_sim_hurt)
    sess = MapRandoSession(env)
    res = rnav.run_reactive_nav(
        sess,
        (28 * 16, 104),
        goal_kind="region",
        max_damage=20,
        restore_on_fail=True,
    )
    assert res.reached is False
    assert res.reason == "damage_abort"
    assert res.damage_taken == 39
    assert sess.state.health == 99  # restored cleanly


def test_run_reactive_nav_refreshes_clipdata_when_block_breaks() -> None:
    # Corridor has a 0xC shot-block wall at col 10; Samus shoots it at step 8,
    # clearing the block to air so she walks through to the target region.
    wram = _make_corridor_wram(samus_x=40, samus_y=104)
    for y in range(3, 8):
        _set_clip(wram, 32, 10, y, 0xC, bts=0x00)
    broken = {"done": False}

    def _sim_breakable(buf: np.ndarray, act: np.ndarray, step: int) -> None:
        sx = int(buf[ram.ADDR_SAMUS_X]) | (int(buf[ram.ADDR_SAMUS_X + 1]) << 8)
        if not broken["done"] and (act[BTN["X"]] or step >= 20):
            for y in range(3, 8):
                _set_clip(buf, 32, 10, y, 0x0, bts=0x00)
            broken["done"] = True
        if act[BTN["Right"]]:
            nxt = sx + 5
            if not broken["done"]:
                nxt = min(nxt, 10 * 16 - 12)
            _put_u16(buf, ram.ADDR_SAMUS_X, nxt)

    env = _SimEnv(wram, on_step=_sim_breakable)
    sess = MapRandoSession(env)
    res = rnav.run_reactive_nav(
        sess,
        (16 * 16 + 8, 104),
        goal_kind="region",
        clip_refresh_interval=10,
    )
    assert broken["done"] is True
    assert res.reached is True
    assert res.reason == "region_reached"


def test_is_item_collected_rejects_room_change_and_unrelated_gain() -> None:
    wram = _make_corridor_wram(room_id=0xACB3, samus_x=40, samus_y=104, missiles=5)
    _add_plm(wram, 32, 39, 0xEEDF, 14, 6, arg=18)  # Power Bomb at slot 39, item bit 18
    env = _SimEnv(wram)
    st0 = ram.parse_env_state(env)
    base = rnav._capture_item_baseline(env, st0, item_plm_slot=39, item_name="power_bomb")

    # 1. Unrelated adjacent pickup (max_missiles +5) while target PLM & bit untouched -> False!
    _put_u16(wram, ram.ADDR_MAX_MISSILES, 10)
    assert rnav._is_item_collected(env, ram.parse_env_state(env), base) is False

    # 2. Accidental room exit clears PLM table -> MUST return False!
    _put_u16(wram, ram.ADDR_ROOM_ID, 0x91F8)
    _put_u16(wram, plm.ADDR_PLM_ID + 2 * 39, 0)
    assert rnav._is_item_collected(env, ram.parse_env_state(env), base) is False

    # 3. Same room + target PLM cleared -> True!
    _put_u16(wram, ram.ADDR_ROOM_ID, 0xACB3)
    assert rnav._is_item_collected(env, ram.parse_env_state(env), base) is True

    # 4. Same room + target PLM still nonzero but $7E:D870 item bit flipped -> True!
    _put_u16(wram, plm.ADDR_PLM_ID + 2 * 39, 0xEEDF)
    wram[ram.ADDR_ITEM_BITS + (18 >> 3)] |= 1 << (18 & 7)
    assert rnav._is_item_collected(env, ram.parse_env_state(env), base) is True


def test_run_reactive_nav_aborts_on_accidental_room_change_for_item_and_region() -> None:
    for gkind in ("item", "region"):
        wram = _make_corridor_wram(room_id=0xACB3, samus_x=40, samus_y=104)
        _add_plm(wram, 32, 39, 0xEEDF, 20, 6, arg=18)

        def _sim_exit(buf: np.ndarray, _act: np.ndarray, step: int) -> None:
            if step == 4:
                _put_u16(buf, ram.ADDR_ROOM_ID, 0x91F8)
                _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 1)
                _put_u16(buf, plm.ADDR_PLM_ID + 2 * 39, 0)

        env = _SimEnv(wram, on_step=_sim_exit)
        sess = MapRandoSession(env)
        sess.frame = 100
        res = rnav.run_reactive_nav(
            sess,
            (20 * 16 + 8, 6 * 16 + 8),
            goal_kind=gkind,
            item_plm_slot=39 if gkind == "item" else None,
            item_name="power_bomb" if gkind == "item" else None,
            restore_on_fail=True,
        )
        assert res.reached is False
        assert res.reason == "accidental_room_change"
        assert sess.state.room_id == 0xACB3
        assert sess.frame == 100


def test_run_reactive_nav_wrong_door_and_last_in_room_px() -> None:
    wram = _make_corridor_wram(room_id=0x91F8, samus_x=64, samus_y=104)
    for y in range(4, 8):
        _set_clip(wram, 32, 0, y, 0x9)
        _set_clip(wram, 32, 31, y, 0x9)

    def _sim_wrong_exit(buf: np.ndarray, _act: np.ndarray, step: int) -> None:
        if step == 3:
            _put_u16(buf, ram.ADDR_SAMUS_X, 20)
        elif step == 4:
            _put_u16(buf, ram.ADDR_ROOM_ID, 0x95FF)
            _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 0)

    env = _SimEnv(wram, on_step=_sim_wrong_exit)
    sess = MapRandoSession(env)
    res = rnav.run_reactive_nav(
        sess,
        (31 * 16 + 8, 104),
        goal_kind="door",
        restore_on_fail=True,
    )
    assert res.reached is False
    assert res.reason == "wrong_door"
    assert res.last_in_room_px == (20, 104)
    assert sess.state.room_id == 0x91F8  # rolled back


def test_overlay_elevator_up_none_and_rest_gating() -> None:
    wram = _make_corridor_wram(samus_x=124, samus_y=104)
    st_rest = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_rest)

    # Explicit UP at rest -> presses Up only.
    out_up = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_rest, caps,
        dir_x=0.0, dir_y=-1.0, target_px=(128, 108), goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir="UP",
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
    )
    assert out_up[BTN["Up"]] == 1 and int(out_up.sum()) == 1

    # None elevator_dir -> safe alternation (Down at step 0, Up at step 12) without AttributeError.
    out_none_0 = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_rest, caps,
        dir_x=0.0, dir_y=0.0, target_px=(128, 108), goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
    )
    out_none_12 = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_rest, caps,
        dir_x=0.0, dir_y=0.0, target_px=(128, 108), goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir=None,
        upcoming_req=0, step_idx=12, ov=rnav._OverlayState(),
    )
    assert out_none_0[BTN["Down"]] == 1 and int(out_none_0.sum()) == 1
    assert out_none_12[BTN["Up"]] == 1 and int(out_none_12.sum()) == 1

    # Grounded but still braking (velocity_x != 0) -> outputs idle so Samus never crouches.
    _put_u16(wram, ram.ADDR_VELOCITY_X, 2)
    st_moving = ram.parse_state(wram)
    out_brake = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_moving, caps,
        dir_x=0.0, dir_y=1.0, target_px=(128, 108), goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir="DOWN",
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
    )
    assert int(out_brake.sum()) == 0


def test_run_reactive_nav_deadline_exceeded() -> None:
    import time

    wram = _make_corridor_wram(samus_x=40, samus_y=104)
    env = _SimEnv(wram)
    sess = MapRandoSession(env)
    sess.frame = 50
    res = rnav.run_reactive_nav(
        sess, (200, 104), goal_kind="region", deadline=time.monotonic() - 1.0
    )
    assert res.reached is False
    assert res.reason == "deadline_exceeded"
    assert res.frames == 0
    assert sess.frame == 50


def test_overlay_space_jump_grounded_takeoff_requires_running_and_clean_turn() -> None:
    wram = _make_corridor_wram(
        samus_x=100, samus_y=120, collected_items=ram.SPACE_JUMP_MASK
    )
    wram[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)  # grounded
    wram[ram.ADDR_MOVEMENT_TYPE] = 0  # standing (NOT _RUNNING)
    st_stand = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_stand)
    ov = rnav._OverlayState()

    # 1. Standing (mt=0) facing target -> run-up frame: Right + B, A=0 (never plain-jumps!)
    out_runup = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8),
        st_stand,
        caps,
        dir_x=0.5,
        dir_y=-0.9,
        target_px=(140, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=ov,
    )
    assert out_runup[BTN["Right"]] == 1
    assert out_runup[BTN["Left"]] == 0
    assert out_runup[BTN["B"]] == 1
    assert out_runup[BTN["A"]] == 0
    assert out_runup[BTN["Up"]] == 0
    assert out_runup[BTN["Down"]] == 0
    assert out_runup[BTN["L"]] == 0
    assert out_runup[BTN["R"]] == 0
    assert out_runup[BTN["X"]] == 0

    # 2. Once running (mt=1) -> launches real Spin Jump: Right + B + A!
    wram[ram.ADDR_MOVEMENT_TYPE] = 1
    _put_u16(wram, ram.ADDR_SAMUS_X, 102)
    st_run = ram.parse_state(wram)
    out_launch = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_run,
        caps,
        dir_x=0.5,
        dir_y=-0.9,
        target_px=(140, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=1,
        ov=ov,
    )
    assert out_launch[BTN["Right"]] == 1
    assert out_launch[BTN["B"]] == 1
    assert out_launch[BTN["A"]] == 1

    # 3. Turn frame (facing RIGHT, dir_x < -0.02) -> steer-only Left, B=0, A=0!
    out_turn = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8),
        st_run,
        caps,
        dir_x=-0.5,
        dir_y=-0.9,
        target_px=(60, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=2,
        ov=rnav._OverlayState(),
    )
    assert out_turn[BTN["Left"]] == 1
    assert out_turn[BTN["Right"]] == 0
    assert out_turn[BTN["B"]] == 0
    assert out_turn[BTN["A"]] == 0

    # 4. Crouched grounded -> un-crouch first with Up only
    wram[ram.ADDR_MOVEMENT_TYPE] = 0x05  # crouched
    st_crouch = ram.parse_state(wram)
    out_crouch = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8),
        st_crouch,
        caps,
        dir_x=0.5,
        dir_y=-0.9,
        target_px=(140, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=3,
        ov=rnav._OverlayState(),
    )
    assert out_crouch[BTN["Up"]] == 1
    assert int(out_crouch.sum()) == 1


def test_overlay_space_jump_wall_unpin_sequence() -> None:
    wram = _make_corridor_wram(
        samus_x=100, samus_y=120, collected_items=ram.SPACE_JUMP_MASK
    )
    wram[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 21  # wall-pinned
    st_pin = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_pin)
    ov = rnav._OverlayState()

    # Initiation frame: mt=21 facing RIGHT -> unpin Left, ticks=9, Left only
    out0 = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8),
        st_pin,
        caps,
        dir_x=0.4,
        dir_y=-0.9,
        target_px=(140, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=ov,
    )
    assert ov.unpin_dir == "Left"
    assert ov.unpin_ticks == 14
    assert out0[BTN["Left"]] == 1
    assert int(out0.sum()) == 1

    # Active ticks 13..10 -> Left only (turn away from wall)
    wram[ram.ADDR_MOVEMENT_TYPE] = 0
    wram[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    st_turn = ram.parse_state(wram)
    for expected_ticks in (13, 12, 11, 10):
        out = rnav._apply_overlays(
            np.ones(N_BUTTONS, dtype=np.int8),
            st_turn,
            caps,
            dir_x=0.4,
            dir_y=-0.9,
            target_px=(140, 20),
            goal_kind="door",
            lock_color=None,
            is_elevator=False,
            elevator_dir="DOWN",
            upcoming_req=0,
            step_idx=1,
            ov=ov,
        )
        assert ov.unpin_ticks == expected_ticks
        assert out[BTN["Left"]] == 1
        assert out[BTN["B"]] == 0
        assert out[BTN["A"]] == 0

    # Active ticks 9..4 -> Left + B (run away from wall)
    for i, expected_ticks in enumerate((9, 8, 7, 6, 5, 4)):
        _put_u16(wram, ram.ADDR_SAMUS_X, 98 - 2 * i)
        out = rnav._apply_overlays(
            np.zeros(N_BUTTONS, dtype=np.int8),
            ram.parse_state(wram),
            caps,
            dir_x=0.4,
            dir_y=-0.9,
            target_px=(140, 20),
            goal_kind="door",
            lock_color=None,
            is_elevator=False,
            elevator_dir="DOWN",
            upcoming_req=0,
            step_idx=3 + i,
            ov=ov,
        )
        assert ov.unpin_ticks == expected_ticks
        assert out[BTN["Left"]] == 1
        assert out[BTN["B"]] == 1
        assert out[BTN["A"]] == 0

    # Tick 3 while mt != 1 -> still Left + B (no A yet)
    out_wait = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        ram.parse_state(wram),
        caps,
        dir_x=0.4,
        dir_y=-0.9,
        target_px=(140, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=6,
        ov=ov,
    )
    assert ov.unpin_ticks == 3
    assert out_wait[BTN["Left"]] == 1
    assert out_wait[BTN["B"]] == 1
    assert out_wait[BTN["A"]] == 0

    # Tick 2 once mt == 1 (_RUNNING) -> Left + B + A and clears unpin_ticks!
    wram[ram.ADDR_MOVEMENT_TYPE] = 1
    out_go = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        ram.parse_state(wram),
        caps,
        dir_x=0.4,
        dir_y=-0.9,
        target_px=(140, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=7,
        ov=ov,
    )
    assert out_go[BTN["Left"]] == 1
    assert out_go[BTN["B"]] == 1
    assert out_go[BTN["A"]] == 1
    assert ov.unpin_ticks == 0

    # Stalled x for >= 6 grounded frames (mt=0, facing LEFT) triggers unpin Right
    wram[ram.ADDR_MOVEMENT_TYPE] = 0
    wram[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    _put_u16(wram, ram.ADDR_SAMUS_X, 64)
    st_stall = ram.parse_state(wram)
    ov_s = rnav._OverlayState()
    for step in range(7):
        out_s = rnav._apply_overlays(
            np.zeros(N_BUTTONS, dtype=np.int8),
            st_stall,
            caps,
            dir_x=-0.3,
            dir_y=-0.9,
            target_px=(40, 20),
            goal_kind="door",
            lock_color=None,
            is_elevator=False,
            elevator_dir="DOWN",
            upcoming_req=0,
            step_idx=step,
            ov=ov_s,
        )
    assert ov_s.unpin_dir == "Right"
    assert ov_s.unpin_ticks == 14
    assert out_s[BTN["Right"]] == 1
    assert int(out_s.sum()) == 1


def test_overlay_space_jump_non_spin_airborne_cuts_plain_jump() -> None:
    wram = _make_corridor_wram(
        samus_x=100, samus_y=120, collected_items=ram.SPACE_JUMP_MASK
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 2  # plain jump (NOT spin jump)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)  # rising
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 4)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)

    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["A"]] = 1
    out = rnav._apply_overlays(
        act.copy(),
        st,
        caps,
        dir_x=0.03,  # tight chimney steer (x_dead=0.015 for dir_y < -0.7)
        dir_y=-0.95,
        target_px=(120, 20),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(),
    )
    assert out[BTN["A"]] == 0
    assert out[BTN["Right"]] == 1
    assert out[BTN["Left"]] == 0


def test_reverse_distance_field_blocks_ceiling_and_floor_slopes() -> None:
    # 1. Wall-to-wall ceiling slope arch (clip=0x1, bts=0x92 -> bit 7 set) at row 5
    h, w = 10, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[5, 1 : w - 1] = 0x1
    bts[5, 1 : w - 1] = 0x92  # ceiling slope (bts & 0x80 != 0)

    caps = pathfind.InventoryCaps()
    f_ceil_up = rnav.build_live_nav_field(
        clip, bts, caps, (6 * 16 + 8, 2 * 16 + 8)
    )
    assert bool(f_ceil_up.ceil_slope[5, 6]) is True
    assert bool(f_ceil_up.floor_slope[5, 6]) is False
    # Below ceiling slope arch cannot route straight UP through it
    assert not np.isfinite(f_ceil_up.dist_grid[7, 6])

    f_ceil_down = rnav.build_live_nav_field(
        clip, bts, caps, (6 * 16 + 8, 8 * 16 + 8)
    )
    # Above ceiling slope arch cannot route straight DOWN through it
    assert not np.isfinite(f_ceil_down.dist_grid[2, 6])

    # 2. Opening a gap at col 10 forces BFS + compass to detour right around the arch
    clip_gap = clip.copy()
    bts_gap = bts.copy()
    clip_gap[5, 10] = 0x0
    bts_gap[5, 10] = 0x0
    f_gap = rnav.build_live_nav_field(
        clip_gap, bts_gap, caps, (6 * 16 + 8, 2 * 16 + 8)
    )
    assert np.isfinite(f_gap.dist_grid[7, 5])
    # Must detour via col 10: |10-5| + |2-7| + |6-10| = 14 tiles (not direct 5 tiles!)
    assert float(f_gap.dist_grid[7, 5]) >= 12.0
    dx, dy, _mh, dist, _req = rnav.live_bfs_compass(
        f_gap, 5 * 16 + 8, 7 * 16 - 4, (6 * 16 + 8, 2 * 16 + 8)
    )
    assert np.isfinite(dist)
    assert dx > 0.3  # points right toward the gap, not straight up into the ceiling slope

    # 3. Wall-to-wall floor slope barrier (clip=0x1, bts=0x12 -> bit 7 clear) at row 5
    bts_floor = np.zeros((h, w), dtype=np.uint8)
    bts_floor[5, 1 : w - 1] = 0x12  # floor slope (bts & 0x80 == 0)
    f_fl_up = rnav.build_live_nav_field(
        clip, bts_floor, caps, (6 * 16 + 8, 2 * 16 + 8)
    )
    assert bool(f_fl_up.floor_slope[5, 6]) is True
    assert bool(f_fl_up.ceil_slope[5, 6]) is False
    assert not np.isfinite(f_fl_up.dist_grid[7, 6])

    f_fl_down = rnav.build_live_nav_field(
        clip, bts_floor, caps, (6 * 16 + 8, 8 * 16 + 8)
    )
    assert not np.isfinite(f_fl_down.dist_grid[2, 6])


def test_overlay_space_jump_flat_ground_and_ceiling_gating() -> None:
    # Low-ceiling flat corridor: solid ceiling y=0..4, flat floor y=8..11.
    # Samus at (100, 104) -> bx=6, by=6, so by-2=4 is solid (ceil_blocked) and by+2=8 is floor.
    h, w = 12, 32
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[:5, :] = 0x8
    clip[8:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    target = (28 * 16 + 8, 40)  # higher than samus_y=104, dist > 64

    wram = _make_corridor_wram(
        samus_x=100, samus_y=104, collected_items=ram.SPACE_JUMP_MASK
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 1  # _RUNNING
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st_run = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_run)
    field_flat = rnav.build_live_nav_field(clip, None, caps, target)

    # Flat ground under low ceiling: should NOT force Space Jump takeoff!
    out_flat = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_run,
        caps,
        dir_x=1.0,
        dir_y=0.0,
        target_px=target,
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(),
        field=field_flat,
    )
    assert out_flat[BTN["A"]] == 0

    # Spin Jump over flat ground (floor_close_below, no pit/wall) -> want_sj_glide is False
    wram[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 2)
    out_flat_glide = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        ram.parse_state(wram),
        caps,
        dir_x=1.0,
        dir_y=0.0,
        target_px=target,
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=1,
        ov=rnav._OverlayState(),
        field=field_flat,
    )
    assert out_flat_glide[BTN["A"]] == 0

    # Open ceiling + pit ahead at (bx+1=7, by+2=8) -> SHOULD launch & glide Space Jump!
    clip_pit = clip.copy()
    clip_pit[3:5, :] = 0x0  # high ceiling
    clip_pit[8:, 7:12] = 0x0  # pit ahead
    field_pit = rnav.build_live_nav_field(clip_pit, None, caps, target)

    out_pit_takeoff = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_run,
        caps,
        dir_x=1.0,
        dir_y=0.0,
        target_px=target,
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=2,
        ov=rnav._OverlayState(),
        field=field_pit,
    )
    assert out_pit_takeoff[BTN["A"]] == 1
    assert out_pit_takeoff[BTN["B"]] == 1


def test_overlay_space_jump_overhead_shot_block_and_chimney_controls() -> None:
    # Vertical shaft with breakable 0xC shot block 2 tiles directly above Samus (bx=4, by=6 -> y=4)
    h, w = 12, 10
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    clip[4, 4] = 0xC  # breakable overhead shot block
    clip[6, 5] = 0xC  # breakable aligned shot block ahead

    wram = _make_corridor_wram(
        samus_x=4 * 16 + 8, samus_y=6 * 16 + 8, collected_items=ram.SPACE_JUMP_MASK
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)  # rising
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 2)
    st_rise = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_rise)
    field = rnav.build_live_nav_field(clip, bts, caps, (4 * 16 + 8, 2 * 16 + 8))

    # Overhead 0xC shot block while climbing (dir_y < -0.3) -> Up + X + A + fine steer
    out_shot = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_rise,
        caps,
        dir_x=0.03,
        dir_y=-0.95,
        target_px=(4 * 16 + 8, 2 * 16 + 8),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=pathfind._REQ_SHOOT,
        step_idx=0,
        ov=rnav._OverlayState(),
        field=field,
    )
    assert out_shot[BTN["Up"]] == 1
    assert out_shot[BTN["Down"]] == 0
    assert out_shot[BTN["X"]] == 1
    assert out_shot[BTN["A"]] == 1
    assert out_shot[BTN["Right"]] == 1

    # Pulse off on step_idx=2
    out_shot2 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_rise,
        caps,
        dir_x=0.03,
        dir_y=-0.95,
        target_px=(4 * 16 + 8, 2 * 16 + 8),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=pathfind._REQ_SHOOT,
        step_idx=2,
        ov=rnav._OverlayState(),
        field=field,
    )
    assert out_shot2[BTN["Up"]] == 1
    assert out_shot2[BTN["X"]] == 0

    # Without overhead block: verify climbing cadence (fall_speed=1) vs level glide (fall_speed=2),
    # tight chimney deadzone (0.015), B dash (>0.15), and shot_aligned_ahead keeping X!
    clip_no_top = clip.copy()
    clip_no_top[4, 4] = 0x0
    field_ahead = rnav.build_live_nav_field(
        clip_no_top, bts, caps, (4 * 16 + 8, 2 * 16 + 8)
    )
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)  # falling
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 1)
    st_fall1 = ram.parse_state(wram)

    # Climbing: vy=1 triggers A=1 (fall_speed=1), dir_x=0.03 steers Right with B=0, aligned shot keeps X=1
    act_x = np.zeros(N_BUTTONS, dtype=np.int8)
    act_x[BTN["X"]] = 1
    out_climb = rnav._apply_overlays(
        act_x.copy(),
        st_fall1,
        caps,
        dir_x=0.03,
        dir_y=-0.95,
        target_px=(4 * 16 + 8, 1 * 16 + 8),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=pathfind._REQ_SHOOT,
        step_idx=0,
        ov=rnav._OverlayState(),
        field=field_ahead,
    )
    assert out_climb[BTN["A"]] == 1
    assert out_climb[BTN["Right"]] == 1
    assert out_climb[BTN["B"]] == 0
    assert out_climb[BTN["X"]] == 1  # preserved because shot_aligned_ahead

    # Level glide (not climbing): vy=1 does NOT trigger A (fall_speed=2); dir_x=0.3 sets B=1
    out_glide1 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        st_fall1,
        caps,
        dir_x=0.3,
        dir_y=0.0,
        target_px=(9 * 16 + 8, 6 * 16 + 8),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=0,
        ov=rnav._OverlayState(),
        field=None,
    )
    assert out_glide1[BTN["A"]] == 0
    assert out_glide1[BTN["Right"]] == 1
    assert out_glide1[BTN["B"]] == 1

    # Level glide with vy=2 -> triggers A=1
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 2)
    out_glide2 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8),
        ram.parse_state(wram),
        caps,
        dir_x=0.0,
        dir_y=0.0,
        target_px=(9 * 16 + 8, 6 * 16 + 8),
        goal_kind="door",
        lock_color=None,
        is_elevator=False,
        elevator_dir="DOWN",
        upcoming_req=0,
        step_idx=1,
        ov=rnav._OverlayState(),
        field=None,
    )
    assert out_glide2[BTN["A"]] == 1
    assert out_glide2[BTN["Left"]] == 0
    assert out_glide2[BTN["Right"]] == 0
    assert out_glide2[BTN["B"]] == 0


def test_run_reactive_nav_space_jump_stall_allowance() -> None:
    wram = _make_corridor_wram(
        samus_x=40, samus_y=104, collected_items=ram.SPACE_JUMP_MASK
    )
    env = _SimEnv(wram)
    sess = MapRandoSession(env)
    res = rnav.run_reactive_nav(
        sess,
        (28 * 16, 104),
        goal_kind="region",
        stall_frames=30,
        max_frames=300,
    )
    assert res.reached is False
    assert res.reason == "stalled"
    # With Space Jump, eff_stall_frames = max(30, 210) = 210
    assert res.frames >= 210


# ---------------------------------------------------------------------------
# Live ROM verification tests (@pytest.mark.rom, subprocess-isolated)
# ---------------------------------------------------------------------------


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@pytest.mark.rom
def test_rom_reactive_nav_landing_site_n5_to_n2() -> None:
    """Live ROM: Landing Site n5 -> n2 to The Moat via Tier 0 reactive NN + action replay."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed1_rom = root / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    boot_state = root / "roms" / "maprando" / "seed_1" / "boot_landing.state"
    if not (seed1_rom.is_file() and boot_state.is_file()):
        pytest.skip("roms/maprando/seed_1 ROM or boot_landing.state not present")

    script = f"""
if __name__ == "__main__":
    import json, time
    from pathlib import Path
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.runner import MapRandoSession
    from super_metroid.maprando.reactive_nav import load_reactive_net, run_reactive_nav

    rom = Path({str(seed1_rom)!r}).resolve()
    blob = read_state_bytes(Path({str(boot_state)!r}))
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(blob)
    sess = MapRandoSession(env)
    net = load_reactive_net()
    t0 = time.perf_counter()
    res = run_reactive_nav(sess, (8, 1160), goal_kind="door", net=net)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    end_room = int(sess.state.room_id)
    end_pos = [int(sess.state.samus_x), int(sess.state.samus_y)]

    # Verify recorded actions replay deterministically to the same room & position
    env.em.set_state(blob)
    sess2 = MapRandoSession(env)
    for row in res.actions:
        sess2.step(row, "replay")
    replay_room = int(sess2.state.room_id)
    replay_pos = [int(sess2.state.samus_x), int(sess2.state.samus_y)]

    print(json.dumps({{
        "reached": res.reached,
        "reason": res.reason,
        "frames": res.frames,
        "elapsed_ms": round(elapsed_ms, 1),
        "damage_taken": res.damage_taken,
        "end_room": end_room,
        "end_pos": end_pos,
        "replay_room": replay_room,
        "replay_pos": replay_pos,
    }}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script], check=True, capture_output=True, text=True
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["reached"] is True
    assert payload["reason"] == "door_entered"
    assert payload["end_room"] == 0x95FF  # The Moat
    assert payload["damage_taken"] == 0
    assert payload["replay_room"] == payload["end_room"]
    assert payload["replay_pos"] == payload["end_pos"]


@pytest.mark.rom
def test_rom_reactive_nav_spazer_collect_spacejump_and_exit() -> None:
    """Live ROM: Spazer Room collect SpaceJump (Chozo orb) + exit back to Landing Site."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed1_rom = root / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    spazer_state = root / "roms" / "maprando" / "seed_1" / "room2_from_right.state"
    if not (seed1_rom.is_file() and spazer_state.is_file()):
        pytest.skip("roms/maprando/seed_1 ROM or room2_from_right.state not present")

    script = f"""
if __name__ == "__main__":
    import json, time
    from pathlib import Path
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.logic import RoomLogicIndex
    from super_metroid.maprando.runner import MapRandoSession, perceive_room
    from super_metroid.maprando.reactive_nav import load_reactive_net, run_reactive_nav

    rom = Path({str(seed1_rom)!r}).resolve()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(read_state_bytes(Path({str(spazer_state)!r})))
    sess = MapRandoSession(env)
    logic = RoomLogicIndex.load_default()
    perc = perceive_room(env, logic)
    nid = next(iter(perc.visible_items))
    net = load_reactive_net()

    t0 = time.perf_counter()
    res_item = run_reactive_nav(
        sess,
        perc.item_positions_px[nid],
        goal_kind="item",
        item_plm_slot=perc.item_plm_slots[nid],
        item_name=perc.visible_items[nid],
        net=net,
    )
    t1 = time.perf_counter()
    items_after = int(sess.state.collected_items)

    res_exit = run_reactive_nav(
        sess,
        perc.door_positions_px[1],
        goal_kind="door",
        net=net,
    )
    t2 = time.perf_counter()

    print(json.dumps({{
        "item_reached": res_item.reached,
        "item_reason": res_item.reason,
        "item_frames": res_item.frames,
        "item_ms": round((t1 - t0) * 1000.0, 1),
        "items_after": items_after,
        "exit_reached": res_exit.reached,
        "exit_reason": res_exit.reason,
        "exit_frames": res_exit.frames,
        "exit_ms": round((t2 - t1) * 1000.0, 1),
        "end_room": int(sess.state.room_id),
        "damage_total": res_item.damage_taken + res_exit.damage_taken,
    }}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script], check=True, capture_output=True, text=True
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["item_reached"] is True
    assert payload["item_reason"] == "item_collected"
    assert payload["items_after"] & ram.SPACE_JUMP_MASK
    assert payload["exit_reached"] is True
    assert payload["exit_reason"] == "door_entered"
    assert payload["end_room"] == 0x91F8  # Back in Landing Site
    assert payload["damage_total"] == 0


def test_overlay_morph_bomb_wall_and_controlled_sj_descent_and_low_hp_floor() -> None:
    # 1. Standing right beside a 2-tile-tall 0xF bomb wall -> suppresses SJ and pulses Down to morph.
    wram = _make_corridor_wram(
        samus_x=9 * 16 + 8, samus_y=6 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    for y in (6, 7):
        _set_clip(wram, 32, 10, y, 0xF, bts=0x07)
    _set_clip(wram, 32, 9, 8, 0x8)
    _set_clip(wram, 32, 10, 8, 0x8)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (14 * 16 + 8, 7 * 16 + 8), goal_kind="item")
    ov = rnav._OverlayState()
    out_m = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 7 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_BOMB, step_idx=0, ov=ov, field=field,
    )
    assert ov.bomb_active is True
    assert out_m[BTN["Down"]] == 1
    assert out_m[BTN["A"]] == 0

    # 2. Controlled Space Jump descent when dir_y=+1.00 over open air uses cut_vy=6 (releases A on rise vy=4).
    wram_sj = _make_corridor_wram(samus_x=100, samus_y=48, collected_items=ram.SPACE_JUMP_MASK)
    wram_sj[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram_sj, ram.ADDR_VERTICAL_DIRECTION, 1)  # rising
    _put_u16(wram_sj, ram.ADDR_VELOCITY_Y, 4)
    st_sj = ram.parse_state(wram_sj)
    caps_sj = pathfind.inventory_caps_from_state(st_sj)
    out_desc = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_sj, caps_sj,
        dir_x=0.0, dir_y=1.0, target_px=(200, 120), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=rnav._OverlayState(), field=field,
    )
    assert out_desc[BTN["A"]] == 0  # cuts ascent immediately so Samus actually descends!

    # 3. Low-HP floor scales down at E19 (floor=6) so a 6-HP graze to E13 does NOT abort Tier 0.
    wram_hp = _make_corridor_wram(samus_x=40, samus_y=104, health=19)

    def _sim_graze_and_reach(buf: np.ndarray, act: np.ndarray, step: int) -> None:
        if step == 3:
            _put_u16(buf, ram.ADDR_HEALTH, 13)
        sx = int(buf[ram.ADDR_SAMUS_X]) | (int(buf[ram.ADDR_SAMUS_X + 1]) << 8)
        if act[BTN["Right"]]:
            _put_u16(buf, ram.ADDR_SAMUS_X, sx + 6)

    sess_hp = MapRandoSession(_SimEnv(wram_hp, on_step=_sim_graze_and_reach))
    res_hp = rnav.run_reactive_nav(sess_hp, (12 * 16 + 8, 104), goal_kind="region", restore_on_fail=False)
    assert res_hp.reached is True
    assert res_hp.reason == "region_reached"


def test_overlay_yellow_waits_for_ground_and_red_conserves_scarce_missiles() -> None:
    # 1. Airborne yellow door approach suppresses Down/X so Samus lands cleanly before morphing.
    wram_y = _make_corridor_wram(
        samus_x=200, samus_y=84,
        collected_items=ram.MORPH_BALL_MASK, pbs=2, selected_item=3,
    )
    _put_u16(wram_y, ram.ADDR_VERTICAL_DIRECTION, 2)  # falling
    st_y = ram.parse_state(wram_y)
    act_y = np.zeros(N_BUTTONS, dtype=np.int8)
    act_y[BTN["Right"]] = 1
    act_y[BTN["Down"]] = 1
    act_y[BTN["X"]] = 1
    out_y = rnav._apply_overlays(
        act_y, st_y, pathfind.inventory_caps_from_state(st_y),
        dir_x=1.0, dir_y=0.2, target_px=(248, 104), goal_kind="door",
        lock_color="yellow", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(initial_pbs=2),
    )
    assert out_y[BTN["Down"]] == 0
    assert out_y[BTN["X"]] == 0
    assert out_y[BTN["Right"]] == 1

    # 2. Red door with 5/5 Missiles and 0 Supers suppresses X while falling / misaligned.
    wram_r = _make_corridor_wram(samus_x=200, samus_y=70, missiles=5, supers=0, selected_item=1)
    _put_u16(wram_r, ram.ADDR_VERTICAL_DIRECTION, 2)  # falling
    st_r = ram.parse_state(wram_r)
    act_r = np.zeros(N_BUTTONS, dtype=np.int8)
    act_r[BTN["X"]] = 1
    out_r_air = rnav._apply_overlays(
        act_r.copy(), st_r, pathfind.inventory_caps_from_state(st_r),
        dir_x=0.6, dir_y=0.8, target_px=(248, 104), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
    )
    assert out_r_air[BTN["X"]] == 0

    # Once grounded and vertically aligned on step_idx % 12 == 0, it fires cleanly.
    _put_u16(wram_r, ram.ADDR_SAMUS_Y, 104)
    _put_u16(wram_r, ram.ADDR_VERTICAL_DIRECTION, 0)
    st_r_g = ram.parse_state(wram_r)
    out_r_g = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_r_g, pathfind.inventory_caps_from_state(st_r_g),
        dir_x=1.0, dir_y=0.0, target_px=(248, 104), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=12, ov=rnav._OverlayState(),
    )
    assert out_r_g[BTN["X"]] == 1


def test_overlay_morphed_vertical_shaft_bombs_shot_block_below() -> None:
    wram = _make_corridor_wram(
        samus_x=10 * 16 + 8, samus_y=4 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    # 1-tile-wide vertical shaft around x=10 with 0xC shot block at (10, 6).
    for y in (3, 4, 5, 6):
        _set_clip(wram, 32, 9, y, 0x8)
        _set_clip(wram, 32, 11, y, 0x8)
        _set_clip(wram, 32, 10, y, 0x0)
    _set_clip(wram, 32, 10, 6, 0xC, bts=0x04)
    wram[ram.ADDR_MOVEMENT_TYPE] = 0x04  # morphed
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (10 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    ov = rnav._OverlayState()
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["Up"]] = 1
    out = rnav._apply_overlays(
        act, st, caps,
        dir_x=0.0, dir_y=1.0, target_px=(10 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=ov, field=field,
    )
    assert out[BTN["Up"]] == 0
    assert out[BTN["X"]] == 1
    assert ov.bomb_active is True


def test_overlay_space_jump_hops_over_enemy_ahead_when_headroom_open() -> None:
    wram = _make_corridor_wram(
        width=32, height=16, samus_x=100, samus_y=120,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    # Open air above Samus so ceiling isn't blocked.
    for x in range(1, 31):
        for y in range(1, 14):
            _set_clip(wram, 32, x, y, 0x0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)  # falling
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 1)  # only climbs with fall_speed=1 (not horizontal fall_speed=2!)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (28 * 16, 120), goal_kind="door")

    # Without enemy ahead -> horizontal glide waits until vy>=2 (A=0 at vy=1).
    out_no_e = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(28 * 16, 120), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(prev_a_held=False),
        field=field, enemy_rel_px=None,
    )
    assert out_no_e[BTN["A"]] == 0

    # With enemy ahead at (+24, +4) -> climbs immediately at vy=1 (A=1) to arc over it!
    out_e = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(28 * 16, 120), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(prev_a_held=False),
        field=field, enemy_rel_px=(24.0, 4.0),
    )
    assert out_e[BTN["A"]] == 1


def test_build_live_nav_field_crumble_blocks_are_downward_only() -> None:
    h, w = 8, 8
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    # Horizontal wall across row 4 except a crumble block at (3, 4).
    clip[4, :] = 0x8
    clip[4, 3] = 0xB
    caps = pathfind.InventoryCaps()

    # Going UP from (3, 5) to (3, 2) must be blocked by the crumble block.
    f_up = rnav.build_live_nav_field(clip, None, caps, (3 * 16 + 8, 2 * 16 + 8), goal_kind="door")
    assert not np.isfinite(float(f_up.dist_grid[5, 3]))

    # Going DOWN from (3, 2) to (3, 5) must be passable.
    f_dn = rnav.build_live_nav_field(clip, None, caps, (3 * 16 + 8, 5 * 16 + 8), goal_kind="door")
    assert np.isfinite(float(f_dn.dist_grid[2, 3]))


def test_overlay_crouched_under_low_ceiling_morphs_even_with_stale_vdir() -> None:
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=7 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK,
    )
    # 2-tile-tall tunnel ahead (solid at y=5, open at y=6..7).
    _set_clip(wram, 16, 7, 5, 0x8)
    _set_clip(wram, 16, 7, 6, 0x0)
    _set_clip(wram, 16, 7, 7, 0x0)
    _put_u16(wram, ram.ADDR_SAMUS_POSE, 40)  # crouched facing left
    wram[ram.ADDR_MOVEMENT_TYPE] = 0x05
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)  # stale falling flag from landing crouched
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 2)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (2 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["Left"]] = 1
    out = rnav._apply_overlays(
        act, st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Down"]] == 1
    assert out[BTN["Left"]] == 0


def test_overlay_descending_enemy_dodge_covers_normal_fall() -> None:
    wram = _make_corridor_wram(
        width=24, height=24, samus_x=12 * 16 + 8, samus_y=6 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 23):
        for y in range(1, 22):
            _set_clip(wram, 24, x, y, 0x0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 6  # normal fall (not spin jump)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (12 * 16 + 8, 20 * 16), goal_kind="door")

    # Enemy slightly to the right and directly below (+15, +24) -> dodge LEFT.
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.0, dir_y=1.0, target_px=(12 * 16 + 8, 20 * 16), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
        enemy_rel_px=(15.0, 24.0),
    )
    assert out[BTN["Left"]] == 1
    assert out[BTN["Right"]] == 0


def test_overlay_grounded_overhead_pb_block_triggers_morph_after_shot_blocks_clear() -> None:
    wram = _make_corridor_wram(
        width=16, height=16, samus_x=7 * 16 + 8, samus_y=12 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK, pbs=5,
    )
    for x in range(1, 15):
        for y in range(1, 14):
            _set_clip(wram, 16, x, y, 0x0)
    # Place PB block (0xC, bts=0x09) 6 tiles overhead at (7, 6) and a floor at y=13.
    _set_clip(wram, 16, 7, 6, 0xC, bts=0x09)
    _set_clip(wram, 16, 7, 13, 0x8)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)  # grounded
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (7 * 16 + 8, 2 * 16 + 8), goal_kind="door")
    ov = rnav._OverlayState(initial_pbs=5)
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.0, dir_y=-1.0, target_px=(7 * 16 + 8, 2 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov, field=field,
    )
    assert ov.bomb_active is True
    assert out[BTN["Down"]] == 1
    assert out[BTN["A"]] == 0


def test_overlay_crumble_ahead_unmorphs_in_stride_for_space_jump() -> None:
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=6 * 16 + 8, samus_y=7 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 8):
            _set_clip(wram, 16, x, y, 0x0)
    _set_clip(wram, 16, 6, 8, 0x8)  # solid underfoot
    _set_clip(wram, 16, 7, 8, 0xB, bts=0x01)  # crumble bridge ahead
    wram[ram.ADDR_MOVEMENT_TYPE] = 0x04  # morphed
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (13 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["Right"]] = 1
    out = rnav._apply_overlays(
        act, st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(13 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Up"]] == 1
    assert out[BTN["Right"]] == 1


def test_overlay_spike_ahead_above_blocks_space_jump_climb() -> None:
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=7 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 9):
            _set_clip(wram, 16, x, y, 0x0)
    _set_clip(wram, 16, 6, 5, 0xA)  # ceiling spike 2 tiles ahead & above
    wram[ram.ADDR_MOVEMENT_TYPE] = 0x00  # grounded
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (2 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
        enemy_rel_px=(-40.0, 20.0),
    )
    assert out[BTN["A"]] == 0


def test_overlay_ammo_door_protects_scarce_supers_and_yields_to_shot_above() -> None:
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=3 * 16 + 8, samus_y=8 * 16 + 8,
    )
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, 2)
    _put_u16(wram, ram.ADDR_MISSILES, 0)
    _put_u16(wram, ram.ADDR_SELECTED_ITEM, 2)
    for x in range(1, 15):
        for y in range(1, 10):
            _set_clip(wram, 16, x, y, 0x0)
    # 1. Below a red door (dist_px=80..95, dy_t=-48) with S=2 already selected: base policy X must be suppressed!
    wram[ram.ADDR_MOVEMENT_TYPE] = 2  # airborne
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    st_low = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_low)
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["X"]] = 1
    out_low = rnav._apply_overlays(
        act.copy(), st_low, caps,
        dir_x=-0.5, dir_y=-0.8, target_px=(8, 80), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
    )
    assert out_low[BTN["X"]] == 0

    # 2. Shot block directly above while approaching red door: cancel to Beam (Y) instead of firing Super!
    _set_clip(wram, 16, 3, 6, 0xC, bts=0x00)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (8, 80), goal_kind="door")
    out_sb = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_low, caps,
        dir_x=-0.2, dir_y=-0.95, target_px=(8, 80), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_sb[BTN["Y"]] == 1


def test_overlay_blue_door_cancels_non_beam_at_any_distance() -> None:
    wram = _make_corridor_wram(
        width=24, height=12, samus_x=20 * 16 + 8, samus_y=7 * 16 + 8,
    )
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, 1)
    _put_u16(wram, ram.ADDR_SELECTED_ITEM, 2)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["X"]] = 1
    out = rnav._apply_overlays(
        act.copy(), st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
    )
    assert out[BTN["Y"]] == 1
    assert out[BTN["X"]] == 0


def test_build_live_nav_field_excludes_speed_blocks_and_marks_screw_blocks() -> None:
    h, w = 10, 14
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    # Horizontal floor at y=5 with a speed-booster pit B0E at (4,5) and an open drop on the right at (10,5).
    clip[5, 1:10] = 0x8
    clip[5, 4] = 0xB
    bts[5, 4] = 0x0E  # speed-booster floor block
    clip[5, 11:w - 1] = 0x8
    # Screw-attack breakable blocks: 0xF/0x07 + H-ext 0x5 at (6..7, 3) and 0xC/0x0E at (8, 3).
    clip[3, 6] = 0xF
    bts[3, 6] = 0x07
    clip[3, 7] = 0x5
    bts[3, 7] = 0xFF
    clip[3, 8] = 0xC
    bts[3, 8] = 0x0E

    caps_spd = pathfind.InventoryCaps(speed_booster=True, screw_attack=True, morph=True)
    field = rnav.build_live_nav_field(clip, bts, caps_spd, (4 * 16 + 8, 7 * 16 + 8), goal_kind="region")
    # Speed-only B0E must be excluded from reactive traversable & marked solid so we route around via col 10!
    assert bool(field.traversable[5, 4]) is False
    assert float(field.solid_pad[5 + GRID_CENTER, 4 + GRID_CENTER]) == 1.0
    assert np.isfinite(field.dist_grid[4, 4])
    # Compass from (4, 4) points RIGHT toward the open drop at col 10, NOT down through B0E!
    dx, dy, _mh, _d, _req = rnav.live_bfs_compass(field, 4 * 16 + 8, 4 * 16 - 4, (4 * 16 + 8, 7 * 16 + 8))
    assert dx > 0.5
    assert abs(dy) < 0.5
    # Screw-attack mask covers anchor F07, its 0x5 H-ext, and C0E.
    assert field.screw_mask is not None
    assert bool(field.screw_mask[3, 6]) is True
    assert bool(field.screw_mask[3, 7]) is True
    assert bool(field.screw_mask[3, 8]) is True

    # Without Screw Attack, screw_mask is all False.
    field_no_sa = rnav.build_live_nav_field(
        clip, bts, pathfind.InventoryCaps(speed_booster=True, screw_attack=False), (4 * 16 + 8, 7 * 16 + 8),
    )
    assert field_no_sa.screw_mask is not None
    assert not bool(np.any(field_no_sa.screw_mask))


def test_overlay_overhang_descent_and_screw_attack_spin_through() -> None:
    # 1. Hanging stalactite/overhang ahead at x=9, y=1..5 (open underneath at y=6..8):
    # Space Jump must DESCEND (cut_vy=6 -> A=0 on rising vy=4) instead of climbing into the wall!
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=5 * 16 + 6,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 9):
            _set_clip(wram, 16, x, y, 0x0)
    for y in range(1, 6):
        _set_clip(wram, 16, 9, y, 0x8)
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)  # rising
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 4)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (14 * 16 + 8, 5 * 16 + 8), goal_kind="door")
    out_oh = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.99, dir_y=0.08, target_px=(14 * 16 + 8, 5 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_oh[BTN["A"]] == 0  # cuts ascent immediately to duck under overhang!

    # 2. Screw Attack spin-through: standing running toward 0xF/0x07 wall launches Spin Jump with X=0!
    wram_sa = _make_corridor_wram(
        width=16, height=12, samus_x=7 * 16 + 8, samus_y=6 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK | ram.MORPH_BALL_MASK,
    )
    for x in range(1, 15):
        for y in range(2, 8):
            _set_clip(wram_sa, 16, x, y, 0x0)
    for y in (4, 5, 6, 7):
        _set_clip(wram_sa, 16, 9, y, 0xF, bts=0x07)
    wram_sa[ram.ADDR_MOVEMENT_TYPE] = 1  # running right
    _put_u16(wram_sa, ram.ADDR_VERTICAL_DIRECTION, 0)
    st_sa = ram.parse_state(wram_sa)
    caps_sa = pathfind.inventory_caps_from_state(st_sa)
    cd_sa = ram.read_room_clipdata(_SimEnv(wram_sa))
    field_sa = rnav.build_live_nav_field(cd_sa.clip, cd_sa.bts, caps_sa, (14 * 16 + 8, 6 * 16 + 8), goal_kind="door")
    act_in = np.zeros(N_BUTTONS, dtype=np.int8)
    act_in[BTN["X"]] = 1
    out_sa = rnav._apply_overlays(
        act_in, st_sa, caps_sa,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 6 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_sa,
    )
    assert out_sa[BTN["A"]] == 1
    assert out_sa[BTN["B"]] == 1
    assert out_sa[BTN["Right"]] == 1
    assert out_sa[BTN["X"]] == 0

    # 3. Crouched with stale vd==2 under a 2-tile screw_mask ceiling -> pulses DOWN to morph out!
    _set_clip(wram_sa, 16, 7, 5, 0xF, bts=0x07)  # 2 tiles above by=7
    _put_u16(wram_sa, ram.ADDR_SAMUS_Y, 7 * 16 + 2)
    wram_sa[ram.ADDR_MOVEMENT_TYPE] = 5  # crouched
    _put_u16(wram_sa, ram.ADDR_VERTICAL_DIRECTION, 2)  # stale vd==2!
    st_cr = ram.parse_state(wram_sa)
    cd_cr = ram.read_room_clipdata(_SimEnv(wram_sa))
    field_cr = rnav.build_live_nav_field(cd_cr.clip, cd_cr.bts, caps_sa, (14 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    out_cr = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_cr, caps_sa,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_cr,
    )
    assert out_cr[BTN["Down"]] == 1
    assert out_cr[BTN["A"]] == 0


def test_overlay_elevated_morph_tunnel_shoot_hop_and_post_tunnel_unmorph() -> None:
    # Elevated 1-tile morph tunnel at row 6 (cols 4..6) with floor at row 7 under tunnel and row 8 at col 7!
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=7 * 16 + 8, samus_y=6 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 8):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(3, 7):
        _set_clip(wram, 16, x, 5, 0x8)  # tunnel roof
        _set_clip(wram, 16, x, 7, 0x8)  # tunnel floor (1 tile above row 8!)
    for y in range(1, 5):
        _set_clip(wram, 16, 6, y, 0x8)  # wall above tunnel so shortest path goes through row 6!
    _set_clip(wram, 16, 6, 6, 0xC, bts=0x01)  # C01 shot block at mouth
    wram[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (2 * 16 + 8, 6 * 16 + 8), goal_kind="item")
    ov = rnav._OverlayState()

    # 1. With C01 intact: suppresses Space Jump (A=0) and shoots X facing Left!
    out_shoot = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-0.76, dir_y=-0.65, target_px=(2 * 16 + 8, 6 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH | pathfind._REQ_SHOOT, step_idx=0, ov=ov, field=field,
    )
    assert out_shoot[BTN["A"]] == 0
    assert out_shoot[BTN["X"]] == 1

    # 2. Once C01 breaks to air (0x0): grounded plain-hops vertically (A=1, Left=0, Right=0),
    # then mid-air morphs with pure vertical DOWN+A (phase 1) and pure A gap (phase 2)!
    _set_clip(wram, 16, 6, 6, 0x0, bts=0x00)
    cd2 = ram.read_room_clipdata(_SimEnv(wram))
    field2 = rnav.build_live_nav_field(cd2.clip, cd2.bts, caps, (2 * 16 + 8, 6 * 16 + 8), goal_kind="item")
    out_hop = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-0.76, dir_y=-0.65, target_px=(2 * 16 + 8, 6 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=1, ov=ov, field=field2,
    )
    assert out_hop[BTN["A"]] == 1
    assert out_hop[BTN["Left"]] == 0 and out_hop[BTN["Right"]] == 0

    # Airborne rising at row 5 (by=5 -> cand_ty=6=by+1!): phase 1 -> DOWN+A, phase 2 -> A only!
    _put_u16(wram, ram.ADDR_SAMUS_Y, 5 * 16 + 13)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)
    st_air = ram.parse_state(wram)
    out_p1 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_air, caps,
        dir_x=-0.9, dir_y=0.1, target_px=(2 * 16 + 8, 6 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=2, ov=ov, field=field2,
    )
    assert out_p1[BTN["Down"]] == 1 and out_p1[BTN["A"]] == 1 and out_p1[BTN["Left"]] == 0
    out_p2 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_air, caps,
        dir_x=-0.9, dir_y=0.1, target_px=(2 * 16 + 8, 6 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=3, ov=ov, field=field2,
    )
    assert out_p2[BTN["Down"]] == 0 and out_p2[BTN["A"]] == 1 and out_p2[BTN["Left"]] == 0

    # 3. Post-tunnel unmorph near blue door with open ceiling -> presses UP!
    wram_d = _make_corridor_wram(
        width=16, height=12, samus_x=2 * 16 + 8, samus_y=7 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK,
    )
    for x in range(1, 15):
        for y in range(2, 8):
            _set_clip(wram_d, 16, x, y, 0x0)
    wram_d[ram.ADDR_MOVEMENT_TYPE] = 4  # morphed
    st_m = ram.parse_state(wram_d)
    cd_m = ram.read_room_clipdata(_SimEnv(wram_d))
    field_m = rnav.build_live_nav_field(cd_m.clip, cd_m.bts, pathfind.inventory_caps_from_state(st_m), (8, 7 * 16 + 8), goal_kind="door")
    out_unm = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_m, pathfind.inventory_caps_from_state(st_m),
        dir_x=-1.0, dir_y=0.0, target_px=(8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_m,
    )
    assert out_unm[BTN["Up"]] == 1


def test_wave2_suitless_water_avoidance_and_enemy_above_guard() -> None:
    # 1. build_live_nav_field penalizes submerged rows when Gravity is missing, routing above water.
    h, w = 12, 16
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[h - 1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, w - 1] = 0x8
    caps_no_grav = pathfind.InventoryCaps(space_jump=True, gravity=False)
    f_suitless = rnav.build_live_nav_field(
        clip, None, caps_no_grav, (14 * 16 + 8, 5 * 16 + 8), goal_kind="door", water_row=7,
    )
    assert f_suitless.water_y_px == 7 * 16
    assert float(f_suitless.dist_grid[8, 6]) > float(f_suitless.dist_grid[6, 6]) + 10.0

    # 2. Near suitless water surface (sy = 100 < 112 = water_y): climbs when no enemy above,
    #    holds level when an overhead flying enemy sits directly above (without Screw Attack),
    #    and disables Space Jump once submerged (sy >= water_y).
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=100,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 11):
            _set_clip(wram, 16, x, y, 0x0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)  # falling
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 1)  # only climbs with fall_speed=1 (not level fall_speed=2)
    st = ram.parse_state(wram)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(
        cd.clip, cd.bts, caps_no_grav, (2 * 16 + 8, 80), goal_kind="door", water_y_px=112,
    )
    out_climb = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps_no_grav,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 80), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_climb[BTN["A"]] == 1  # climbs away from suitless water!

    out_bird = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps_no_grav,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 80), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
        enemy_rel_px=(-20.0, -40.0),
    )
    assert out_bird[BTN["A"]] == 0  # does NOT climb up into overhead flying enemy!

    _put_u16(wram, ram.ADDR_SAMUS_Y, 130)  # submerged (>= water_y=112)
    st_sub = ram.parse_state(wram)
    out_sub = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_sub, caps_no_grav,
        dir_x=-1.0, dir_y=-0.9, target_px=(2 * 16 + 8, 80), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_sub[BTN["A"]] == 0  # Space Jump suppressed underwater without Gravity!


def test_wave2_screw_spin_defense_floor_hatch_and_item_commit() -> None:
    # 1. Descending with Screw Attack + Space Jump + enemy nearby: grounded running launches Spin Jump!
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=6 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK | ram.GRAVITY_MASK,
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 1  # running
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st_run = ram.parse_state(wram)
    caps_sa = pathfind.inventory_caps_from_state(st_run)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps_sa, (8 * 16 + 8, 10 * 16 + 8), goal_kind="door")
    out_sa = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_run, caps_sa,
        dir_x=0.2, dir_y=0.95, target_px=(8 * 16 + 8, 10 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
        enemy_rel_px=(24.0, 56.0),
    )
    assert out_sa[BTN["A"]] == 1 and out_sa[BTN["B"]] == 1

    # 2. Descending over open air WITHOUT Screw Attack + side enemy: enemy_ahead_hop does NOT force climbing_up (A=0 on vy=4)!
    wram_ns = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=4 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 11):
            _set_clip(wram_ns, 16, x, y, 0x0)
    wram_ns[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram_ns, ram.ADDR_VERTICAL_DIRECTION, 1)  # rising
    _put_u16(wram_ns, ram.ADDR_VELOCITY_Y, 4)
    st_ns = ram.parse_state(wram_ns)
    caps_ns = pathfind.inventory_caps_from_state(st_ns)
    cd_ns = ram.read_room_clipdata(_SimEnv(wram_ns))
    field_ns = rnav.build_live_nav_field(cd_ns.clip, cd_ns.bts, caps_ns, (12 * 16 + 8, 10 * 16 + 8), goal_kind="item")
    out_desc = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_ns, caps_ns,
        dir_x=0.77, dir_y=0.64, target_px=(12 * 16 + 8, 10 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_ns,
        enemy_rel_px=(40.0, 20.0),
    )
    assert out_desc[BTN["A"]] == 0  # controlled descent, never stuck hovering above side enemy!

    # 3. Red floor hatch below Samus with Supers selected: fires DOWN+X without 4d cancelling to Beam (Y=0)!
    wram_fh = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=6 * 16 + 11,
        supers=2, selected_item=2,
    )
    _set_clip(wram_fh, 16, 8, 8, 0xC, bts=0x44)  # floor hatch cap at y=8
    _set_clip(wram_fh, 16, 8, 9, 0x0)
    _set_clip(wram_fh, 16, 8, 10, 0x9)
    wram_fh[ram.ADDR_MOVEMENT_TYPE] = 2  # airborne hop
    _put_u16(wram_fh, ram.ADDR_VERTICAL_DIRECTION, 2)
    st_fh = ram.parse_state(wram_fh)
    caps_fh = pathfind.inventory_caps_from_state(st_fh)
    cd_fh = ram.read_room_clipdata(_SimEnv(wram_fh))
    field_fh = rnav.build_live_nav_field(cd_fh.clip, cd_fh.bts, caps_fh, (8 * 16 + 8, 10 * 16 + 8), goal_kind="door")
    out_fh = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_fh, caps_fh,
        dir_x=0.0, dir_y=1.0, target_px=(8 * 16 + 8, 10 * 16 + 8), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field_fh,
    )
    assert out_fh[BTN["Down"]] == 1
    assert out_fh[BTN["X"]] == 1
    assert out_fh[BTN["Y"]] == 0  # never cancels Super back to Beam!

    # 4. 0xB/0x45 PLM item tile is traversable and 3b direct item commit steers straight onto pickup!
    wram_it = _make_corridor_wram(width=16, height=12, samus_x=10 * 16 + 4, samus_y=6 * 16 + 8)
    _set_clip(wram_it, 16, 12, 6, 0xB, bts=0x45)
    st_it = ram.parse_state(wram_it)
    cd_it = ram.read_room_clipdata(_SimEnv(wram_it))
    field_it = rnav.build_live_nav_field(cd_it.clip, cd_it.bts, pathfind.InventoryCaps(), (12 * 16 + 8, 6 * 16 + 8), goal_kind="item")
    assert bool(field_it.traversable[6, 12]) is True
    act_left = np.zeros(N_BUTTONS, dtype=np.int8)
    act_left[BTN["Left"]] = 1  # NN trying to shy left from enemy under pedestal
    out_it = rnav._apply_overlays(
        act_left, st_it, pathfind.InventoryCaps(),
        dir_x=1.0, dir_y=0.0, target_px=(12 * 16 + 8, 6 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_it,
        enemy_rel_px=(20.0, 40.0),
    )
    assert out_it[BTN["Right"]] == 1 and out_it[BTN["Left"]] == 0


def test_wave3_flush_wall_aerial_door_shoots_only_on_upswing_with_a_held() -> None:
    # Flush-wall right door at (14, 5) with open air all the way down (floor_close_below=False).
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=12 * 16 + 4, samus_y=5 * 16 + 12,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 14):
        for y in range(1, 11):
            _set_clip(wram, 16, x, y, 0x0)
    for y in range(4, 8):
        _set_clip(wram, 16, 14, y, 0xC, bts=0x40)
        _set_clip(wram, 16, 15, y, 0x9)
    caps = pathfind.InventoryCaps(space_jump=True)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    tgt = (15 * 16 + 8, 5 * 16 + 8)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, tgt, goal_kind="door")

    # 1. Falling (vd=2, vy=1) while spinning over open air: MUST suppress X (never break spin while falling!).
    wram[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 1)
    st_fall = ram.parse_state(wram)
    act_x = np.zeros(N_BUTTONS, dtype=np.int8)
    act_x[BTN["X"]] = 1
    out_fall = rnav._apply_overlays(
        act_x.copy(), st_fall, caps,
        dir_x=1.0, dir_y=0.0, target_px=tgt, goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_fall[BTN["X"]] == 0

    # 2. Fresh upswing (vd=1, vy=4) while spinning near flush-wall door: shoots X AND holds A=1!
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 4)
    st_rise = ram.parse_state(wram)
    out_rise = rnav._apply_overlays(
        act_x.copy(), st_rise, caps,
        dir_x=1.0, dir_y=0.0, target_px=tgt, goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_rise[BTN["X"]] == 1
    assert out_rise[BTN["A"]] == 1

    # 3. After unspinning (mt=2, vd=1) near flush-wall door: Section 3 keeps holding A=1 + Right!
    wram[ram.ADDR_MOVEMENT_TYPE] = 2
    st_unspin = ram.parse_state(wram)
    out_unspin = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_unspin, caps,
        dir_x=1.0, dir_y=0.0, target_px=tgt, goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_unspin[BTN["A"]] == 1
    assert out_unspin[BTN["Right"]] == 1


def test_crouched_under_adjacent_f07_overhang_morphs_instead_of_standing_stall() -> None:
    """Samus crouched with right shoulder under adjacent column's 2-tile F07/DFF must morph."""
    # Corridor floor at y=10 (solid y>=10), ceiling at y=5.
    # Col 8..9 have intact upper 2x2 F07 at y=6..7 (y=8..9 already cleared).
    # Samus crouched at x=7*16+15=127 (bx=7, right hitbox edge 135 -> col 8!), y=9*16=144.
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=7 * 16 + 15, samus_y=9 * 16,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(16):
        _set_clip(wram, 16, x, 5, 0x8)
        _set_clip(wram, 16, x, 10, 0x8)
    _set_clip(wram, 16, 8, 6, 0xF, bts=0x07)
    _set_clip(wram, 16, 9, 6, 0x5, bts=0xFF)
    _set_clip(wram, 16, 8, 7, 0xD, bts=0xFF)
    _set_clip(wram, 16, 9, 7, 0xD, bts=0xFF)
    _put_u16(wram, ram.ADDR_SAMUS_POSE, 39)  # crouched
    wram[ram.ADDR_MOVEMENT_TYPE] = 5
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)  # stale vd=2 after landing crouched

    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    tgt = (14 * 16 + 8, 8 * 16 + 8)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, tgt, goal_kind="door")

    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Down"]] == 1
    assert out[BTN["Up"]] == 0


def test_morphed_vertical_opening_centers_away_from_wall_and_unmorphs_ignoring_pocket() -> None:
    """Under a 2-tile vertical opening beside a 1-tile dead-end pocket, center then unmorph."""
    # Floor at y=10; ceiling at y=8 except open 2-tile shaft at cols 6..7 (y=4..8).
    # Col 8 at y=9 is a 1-tile-tall dead-end pocket (solid at y=8 and col 9).
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=7 * 16 + 10, samus_y=9 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(16):
        _set_clip(wram, 16, x, 10, 0x8)
        if x not in (6, 7):
            _set_clip(wram, 16, x, 8, 0x8)
    _set_clip(wram, 16, 9, 9, 0x8)
    _put_u16(wram, ram.ADDR_SAMUS_POSE, 29)  # morph ball
    wram[ram.ADDR_MOVEMENT_TYPE] = 4

    caps = pathfind.InventoryCaps(morph=True, bombs=True, space_jump=True)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    tgt = (14 * 16 + 8, 6 * 16 + 8)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, tgt, goal_kind="door")

    # 1. At x=7*16+10 (right hitbox edge 7*16+18 -> col 8 solid ceiling): roll Left, Up=0.
    st_edge = ram.parse_state(wram)
    out_edge = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_edge, caps,
        dir_x=0.2, dir_y=-0.95, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_edge[BTN["Left"]] == 1
    assert out_edge[BTN["Up"]] == 0

    # 2. Centered at x=7*16+4 (hitbox cols 6..7 both open above): stop rolling & pulse Up!
    _put_u16(wram, ram.ADDR_SAMUS_X, 7 * 16 + 4)
    st_clear = ram.parse_state(wram)
    out_clear = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_clear, caps,
        dir_x=0.2, dir_y=-0.95, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_clear[BTN["Up"]] == 1
    assert out_clear[BTN["Left"]] == 0 and out_clear[BTN["Right"]] == 0


def test_hyper_beam_escape_blocks_and_doors_and_slow_sand_plm_item_nav() -> None:
    """Hyper Beam escape breaks PB/Super/Bomb blocks & doors; PLM 0xB:45 isn't crumble; slow sand penalized."""
    # 1. Hyper Beam escape (timer_type == 6) with 0 ammo makes C:09 PB, C:0A Super, and F:00 Bomb shootable!
    wram = _make_corridor_wram(width=16, height=12, samus_x=3 * 16 + 8, samus_y=6 * 16 + 8)
    wram[ram.ADDR_TIMER_TYPE] = 6
    _put_u16(wram, ram.ADDR_MISSILES, 0)
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, 0)
    _put_u16(wram, ram.ADDR_POWER_BOMBS, 0)
    _set_clip(wram, 16, 6, 6, 0xC, bts=0x09)  # Power Bomb block
    _set_clip(wram, 16, 7, 6, 0xC, bts=0x0A)  # Super Missile block
    _set_clip(wram, 16, 8, 6, 0xF, bts=0x00)  # Bomb block
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    assert caps.hyper_beam is True
    assert rnav._desired_door_weapon("yellow", st) == rnav._WEAPON_BEAM
    assert rnav._desired_door_weapon("green", st) == rnav._WEAPON_BEAM
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (12 * 16 + 8, 6 * 16 + 8), goal_kind="door")
    for col in (6, 7, 8):
        assert bool(field.traversable[6, col]) is True
        assert int(field.req_mask[6, col]) & pathfind._REQ_SHOOT

    # 2. PLM item tile 0xB:45 is passable upward (not crumble-blocked), and non-traversable 0xB:0F is solid.
    wram2 = _make_corridor_wram(width=16, height=12, samus_x=3 * 16 + 8, samus_y=6 * 16 + 8)
    _set_clip(wram2, 16, 6, 6, 0xB, bts=0x45)  # PLM item pedestal
    _set_clip(wram2, 16, 7, 6, 0xB, bts=0x0F)  # Speed Booster wall (without Speed Booster)
    _set_clip(wram2, 16, 5, 7, 0x3, bts=0x81)  # slow quicksand
    cd2 = ram.read_room_clipdata(_SimEnv(wram2))
    caps2 = pathfind.InventoryCaps(morph=True, bombs=True, space_jump=True)
    f2 = rnav.build_live_nav_field(cd2.clip, cd2.bts, caps2, (6 * 16 + 8, 3 * 16 + 8), goal_kind="door")
    assert bool(f2.traversable[6, 6]) is True
    assert np.isfinite(f2.dist_grid[6, 5])  # can enter (6,6) and go up to (6,3)
    assert float(f2.solid_pad[6 + rnav.GRID_CENTER, 7 + rnav.GRID_CENTER]) > 0.5


def test_morph_step_up_and_super_floor_block_below() -> None:
    """Morphed under low ceiling steps up 1 tile via bomb; standing above C:0A selects Super."""
    # 1. Morphed at (6, 8) under solid ceiling (6, 6), 1-tile step at (5, 8) -> open (5, 7)
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=6 * 16 + 6, samus_y=8 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(16):
        _set_clip(wram, 16, x, 6, 0x8)
        _set_clip(wram, 16, x, 9, 0x8)
    _set_clip(wram, 16, 5, 8, 0x8)
    _put_u16(wram, ram.ADDR_SAMUS_POSE, 29)  # morph ball
    wram[ram.ADDR_MOVEMENT_TYPE] = 4
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    tgt = (2 * 16 + 8, 7 * 16 + 8)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, tgt, goal_kind="door")
    ov = rnav._OverlayState()
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-1.0, dir_y=-0.2, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov, field=field,
    )
    assert ov.bomb_active is True
    assert out[BTN["X"]] == 1
    assert out[BTN["Up"]] == 0

    # 2. Standing above 0xC:0A Super Missile floor block selects Super Missile!
    wram_s = _make_corridor_wram(width=16, height=12, samus_x=6 * 16 + 8, samus_y=5 * 16 + 4)
    _put_u16(wram_s, ram.ADDR_SUPER_MISSILES, 5)
    _put_u16(wram_s, ram.ADDR_MAX_SUPER_MISSILES, 5)
    for x in range(1, 15):
        _set_clip(wram_s, 16, x, 6, 0x8)
    _set_clip(wram_s, 16, 6, 6, 0xC, bts=0x0A)
    _put_u16(wram_s, ram.ADDR_VERTICAL_DIRECTION, 0)
    st_s = ram.parse_state(wram_s)
    caps_s = pathfind.inventory_caps_from_state(st_s)
    cd_s = ram.read_room_clipdata(_SimEnv(wram_s))
    tgt_s = (6 * 16 + 8, 9 * 16 + 8)
    f_s = rnav.build_live_nav_field(cd_s.clip, cd_s.bts, caps_s, tgt_s, goal_kind="door")
    out_s = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_s, caps_s,
        dir_x=0.0, dir_y=1.0, target_px=tgt_s, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SUPER, step_idx=0, ov=rnav._OverlayState(), field=f_s,
    )
    assert out_s[BTN["Select"]] == 1


def test_narrow_pit_plain_jump_holds_a_past_lip() -> None:
    """Plain jump launched from a 1-tile pit holds A until peak so Samus clears the lip."""
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=6 * 16 + 8, samus_y=8 * 16 + 10,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    # 1-tile pit at x=6, y=9 with walls at (5,9), (7,9), and (7,8)
    for x in range(16):
        _set_clip(wram, 16, x, 10, 0x8)
    _set_clip(wram, 16, 5, 9, 0x8)
    _set_clip(wram, 16, 7, 9, 0x8)
    _set_clip(wram, 16, 7, 8, 0x8)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 0
    st0 = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st0)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    tgt = (13 * 16 + 8, 2 * 16 + 8)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, tgt, goal_kind="door")
    ov = rnav._OverlayState()
    out0 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st0, caps,
        dir_x=0.6, dir_y=-0.8, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov, field=field,
    )
    assert out0[BTN["A"]] == 1
    assert ov.pit_jump_active is True

    # Rising above (5,8)/(7,8) while feet are still clearing the lip: must still hold A!
    _put_u16(wram, ram.ADDR_SAMUS_Y, 7 * 16 + 12)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)
    wram[ram.ADDR_MOVEMENT_TYPE] = 2  # plain jump
    st1 = ram.parse_state(wram)
    out1 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st1, caps,
        dir_x=0.6, dir_y=-0.8, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=ov, field=field,
    )
    assert out1[BTN["A"]] == 1
    assert ov.pit_jump_active is True

    # Once falling (vd=2), pit_jump_active clears.
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    st2 = ram.parse_state(wram)
    rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st2, caps,
        dir_x=0.6, dir_y=-0.8, target_px=tgt, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=2, ov=ov, field=field,
    )
    assert ov.pit_jump_active is False


def test_morphed_stays_morphed_entering_2tile_tunnel() -> None:
    """Morphed Samus entering a 2-tile-tall tunnel keeps Up=0 even when floor tile has _REQ_MORPH cost."""
    wram = _make_corridor_wram(
        width=20, height=12, samus_x=10 * 16 + 8, samus_y=8 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 19):
            _set_clip(wram, 20, x, y, 0x0)
    for x in range(20):
        _set_clip(wram, 20, x, 9, 0x8)
    # 2-tile-tall tunnel to the left (x=2..9, open rows y=7,8; solid ceiling y=6)
    for x in range(2, 10):
        _set_clip(wram, 20, x, 6, 0x8)
    wram[ram.ADDR_MOVEMENT_TYPE] = 4  # morphed
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    tgt = (2 * 16 + 8, 7 * 16 + 8)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, tgt, goal_kind="door")
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["Up"]] = 1
    out = rnav._apply_overlays(
        act, st, caps,
        dir_x=-0.9, dir_y=-0.3, target_px=tgt, goal_kind="door",
        lock_color="yellow", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Up"]] == 0


def test_yellow_door_suppresses_up_while_morphing() -> None:
    """Yellow door PB overlay zeroes Up on non-Down pulse frames so raw policy Up cannot cancel morph."""
    wram = _make_corridor_wram(
        samus_x=56, samus_y=104,
        collected_items=ram.MORPH_BALL_MASK, pbs=5, selected_item=3,
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 5  # crouched
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    ov = rnav._OverlayState(initial_pbs=5, yellow_morph_phase=3)
    act = np.zeros(N_BUTTONS, dtype=np.int8)
    act[BTN["Up"]] = 1
    out = rnav._apply_overlays(
        act, st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(8, 104), goal_kind="door",
        lock_color="yellow", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov,
    )
    assert out[BTN["Up"]] == 0
    assert out[BTN["Left"]] == 0
    assert out[BTN["Right"]] == 0


def test_latched_leech_enemy_triggers_morph_bomb_shakeoff() -> None:
    """An enemy staying latched on Samus for 12+ frames triggers morph + bomb shake-off."""
    wram = _make_corridor_wram(
        samus_x=120, samus_y=104,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 4  # morphed
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    ov = rnav._OverlayState(latched_frames=12)
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(8, 104), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov, enemy_rel_px=(2.0, -4.0),
    )
    assert out[BTN["X"]] == 1
    assert out[BTN["Up"]] == 0


def test_pinched_ceiling_slope_above_bomb_block_excluded() -> None:
    """Ceiling slope directly above a 0xF bomb block is excluded from traversable so BFS routes through 0xF."""
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=4 * 16 + 8, samus_y=8 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(16):
        _set_clip(wram, 16, x, 10, 0x8)
    # Wall at x=8: solid top (y=1..5), ceiling slope (0x1, bts=0x93) at y=6, bomb blocks 0xF at y=7..9
    for y in range(1, 6):
        _set_clip(wram, 16, 8, y, 0x8)
    _set_clip(wram, 16, 8, 6, 0x1, bts=0x93)
    for y in (7, 8, 9):
        _set_clip(wram, 16, 8, y, 0xF, bts=0x00)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (13 * 16 + 8, 8 * 16 + 8), goal_kind="door")
    assert bool(field.traversable[6, 8]) is False
    assert bool(field.traversable[8, 8]) is True


def test_closed_gate_overlay_shoots_ceiling_switch_with_super() -> None:
    """Approaching a closed gate (0xC:0x10) with a ceiling switch (0xC:0x4B) aims Up and fires Super."""
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=9 * 16 + 4, samus_y=8 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK, supers=5, selected_item=2,
    )
    for y in range(6, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(16):
        _set_clip(wram, 16, x, 5, 0x8)
        _set_clip(wram, 16, x, 10, 0x8)
    # Closed gate body at x=8, y=6..9; switch at x=9, y=5
    for y in range(6, 10):
        _set_clip(wram, 16, 8, y, 0xC, bts=0x10)
    _set_clip(wram, 16, 9, 5, 0xC, bts=0x4B)
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 0
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (2 * 16 + 8, 8 * 16 + 8), goal_kind="door")
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 8 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Up"]] == 1
    assert out[BTN["X"]] == 1


def test_morphed_in_1tile_pit_unmorphs_without_bombs() -> None:
    """Morphed Samus centered in a 1-tile vertical pit (sx=bx*16+8) unmorphs upward without Bombs."""
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=6 * 16 + 8, samus_y=9 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(16):
        _set_clip(wram, 16, x, 10, 0x8)
    for y in (7, 8, 9):
        _set_clip(wram, 16, 5, y, 0x8)
        _set_clip(wram, 16, 7, y, 0x8)
    wram[ram.ADDR_MOVEMENT_TYPE] = 4  # morphed
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, (2 * 16 + 8, 4 * 16 + 8), goal_kind="door")
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.0, dir_y=-1.0, target_px=(2 * 16 + 8, 4 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Up"]] == 1



def test_bg_fetch_nav_field_submits_on_miss_returns_hit_and_swallows_errors() -> None:
    clip = np.zeros((8, 8), dtype=np.uint8)
    clip[7, :] = 0x8
    bts = np.zeros((8, 8), dtype=np.uint8)
    cd = SimpleNamespace(clip=clip, bts=bts)
    caps = pathfind.InventoryCaps()
    real = rnav.build_live_nav_field(clip, bts, caps, (40, 100), goal_kind="region")

    class _Planner:
        def __init__(self) -> None:
            self.ready: Any = None
            self.submits: list[dict[str, Any]] = []

        def lookup_nav_field(self, room_id: int, target_px: Any, clip: Any, **kw: Any) -> Any:
            assert kw["caps_kwargs"]["morph"] is False
            return self.ready

        def submit_nav_field(self, **kw: Any) -> str:
            self.submits.append(kw)
            return "k"

    p = _Planner()
    miss = rnav._bg_fetch_nav_field(
        p, 0x91F8, (40, 100), cd, caps, goal_kind="region", allow_spikes=False, water_y_px=None, submit=True,
    )
    assert miss is None and len(p.submits) == 1 and p.submits[0]["room_id"] == 0x91F8
    # Poll without re-submitting.
    rnav._bg_fetch_nav_field(
        p, 0x91F8, (40, 100), cd, caps, goal_kind="region", allow_spikes=False, water_y_px=None, submit=False,
    )
    assert len(p.submits) == 1
    p.ready = real
    hit = rnav._bg_fetch_nav_field(
        p, 0x91F8, (40, 100), cd, caps, goal_kind="region", allow_spikes=False, water_y_px=None, submit=True,
    )
    assert hit is real and len(p.submits) == 1

    class _Broken:
        def lookup_nav_field(self, *a: Any, **kw: Any) -> Any:
            raise RuntimeError("worker gone")

    assert rnav._bg_fetch_nav_field(
        _Broken(), 1, (0, 0), cd, caps, goal_kind="door", allow_spikes=False, water_y_px=None, submit=True,
    ) is None


def test_elevator_far_from_pad_keeps_space_jump_and_pulses_on_pad() -> None:
    # Far below elevator pad: goal_is_elevator scalar is 0 and Space Jump climbs normally.
    wram = _make_corridor_wram(
        width=16, height=32, samus_x=128, samus_y=24 * 16,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for y in range(1, 30):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 2)
    env = _SimEnv(wram)
    st = ram.parse_env_state(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(st)
    target = (128, 8 * 16)
    field = rnav.build_live_nav_field(cd.clip, cd.bts, caps, target, goal_kind="door")

    _g, sc, *_ = rnav.build_live_observation(env, st, field, target, goal_kind="door", is_elevator=True)
    assert float(sc[0, SC["goal_is_elevator"]]) == 0.0

    out_far = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.0, dir_y=-1.0, target_px=target, goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir="UP",
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_far[BTN["A"]] == 1

    # On elevator pad at rest: pulses Up with neutral standing gaps (so rising-edge check fires).
    _put_u16(wram, ram.ADDR_SAMUS_Y, target[1] - 4)
    wram[ram.ADDR_MOVEMENT_TYPE] = 0
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 0)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 0)
    st_pad = ram.parse_env_state(env)
    _g2, sc2, *_ = rnav.build_live_observation(env, st_pad, field, target, goal_kind="door", is_elevator=True)
    assert float(sc2[0, SC["goal_is_elevator"]]) == 1.0
    out_on = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_pad, caps,
        dir_x=0.0, dir_y=0.0, target_px=target, goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir="UP",
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    out_gap = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_pad, caps,
        dir_x=0.0, dir_y=0.0, target_px=target, goal_kind="door",
        lock_color=None, is_elevator=True, elevator_dir="UP",
        upcoming_req=0, step_idx=6, ov=rnav._OverlayState(), field=field,
    )
    assert out_on[BTN["Up"]] == 1 and int(out_on.sum()) == 1
    assert int(out_gap.sum()) == 0


def test_non_target_exterior_door_excluded_while_interior_door_preserved() -> None:
    h, w = 12, 20
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[-1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    # Non-target exterior door on left perimeter (x=0, y=4..7) + cap at (1, 4..7)
    clip[4:8, 0] = 0x9
    clip[4:8, 1] = 0xC
    bts[4:8, 1] = 0x41
    # Interior intra-room scroll door at x=10, y=4..7
    clip[4:8, 10] = 0x9
    # Target exterior door on right perimeter (x=19, y=4..7) + cap at (18, 4..7)
    clip[4:8, 19] = 0x9
    clip[4:8, 18] = 0xC
    bts[4:8, 18] = 0x40

    pad = GRID_CENTER
    field = rnav.build_live_nav_field(
        clip, bts, pathfind.InventoryCaps(), (19 * 16 + 8, 5 * 16 + 8), goal_kind="door"
    )
    # Non-target exterior door & cap are blocked and excluded from door_pad
    assert bool(field.traversable[5, 0]) is False
    assert bool(field.traversable[5, 1]) is False
    assert field.door_pad[pad + 5, pad + 0] == 0.0
    assert field.door_pad[pad + 5, pad + 1] == 0.0
    assert field.solid_pad[pad + 5, pad + 0] == 1.0
    # Interior scroll door and target door remain traversable
    assert bool(field.traversable[5, 10]) is True
    assert bool(field.traversable[5, 18]) is True
    assert bool(field.traversable[5, 19]) is True
    assert field.door_pad[pad + 5, pad + 19] == 1.0


def test_gravity_upward_compass_routes_to_platforms_and_handles_long_dist() -> None:
    # Wide tall shaft (16x16): bottom floor y=14, stepping platforms on right at y=10 and y=6,
    # target at top-center (7, 2). Without Space Jump, compass at (7, 14) routes right to the
    # stepping platforms instead of straight up impossible open mid-air.
    h, w = 16, 16
    clip = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[-1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    clip[11, 10:15] = 0x8  # right platform 1 (4 tiles up from floor y=14)
    clip[7, 10:15] = 0x8   # right platform 2 (4 tiles above platform 1)
    clip[3, 6:10] = 0x8    # top ledge under target

    target = (7 * 16 + 8, 2 * 16 + 8)
    field_no_sj = rnav.build_live_nav_field(
        clip, None, pathfind.InventoryCaps(space_jump=False), target, goal_kind="region"
    )
    dx, dy, _mh, dist, _req = rnav.live_bfs_compass(
        field_no_sj, 7 * 16 + 8, 14 * 16 - 4, target
    )
    assert np.isfinite(dist)
    assert dx > 0.3  # steers right toward stepping platforms instead of straight up empty air!

    # Long corridor > 256 weighted distance must NOT truncate due to float32 ULP rounding.
    long_clip = np.zeros((5, 300), dtype=np.uint8)
    long_clip[0, :] = 0x8
    long_clip[-1, :] = 0x8
    long_clip[:, 0] = 0x8
    long_clip[:, -1] = 0x8
    long_field = rnav.build_live_nav_field(
        long_clip, None, pathfind.InventoryCaps(), (298 * 16 + 8, 3 * 16 + 8), goal_kind="region"
    )
    assert np.isfinite(long_field.dist_grid[3, 2])
    assert float(long_field.dist_grid[3, 2]) > 280.0


def test_shot_above_without_space_jump_and_super_block_crouch_and_3_46_air() -> None:
    # 1. Overhead shot block 4 tiles above Samus WITHOUT Space Jump -> Up + X, no Left/Right.
    h, w = 12, 12
    clip = np.zeros((h, w), dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[-1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    clip[3, 5] = 0xC  # 4 tiles above by=7

    wram = _make_corridor_wram(
        width=w, height=h, samus_x=5 * 16 + 8, samus_y=7 * 16 + 8, supers=5, selected_item=0
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, bts, caps, (5 * 16 + 8, 1 * 16 + 8), goal_kind="region")
    out_sa = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.05, dir_y=-0.95, target_px=(5 * 16 + 8, 1 * 16 + 8), goal_kind="region",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_sa[BTN["Up"]] == 1
    assert out_sa[BTN["X"]] == 1
    assert out_sa[BTN["Left"]] == 0 and out_sa[BTN["Right"]] == 0

    # 2. Horizontal floor-level Super Missile block (0xC:0x0B) inside 1-tile morph tunnel:
    # selects Super Missile first, then crouches (without morphing) and fires X!
    clip_sb = np.zeros((10, 12), dtype=np.uint8)
    bts_sb = np.zeros((10, 12), dtype=np.uint8)
    clip_sb[0, :] = 0x8
    clip_sb[8:, :] = 0x8  # solid floor at y=8
    clip_sb[:, 0] = 0x8
    clip_sb[:, -1] = 0x8
    clip_sb[1:7, 1:5] = 0x8  # solid ceiling above morph tunnel y=7
    clip_sb[7, 4] = 0xC
    bts_sb[7, 4] = 0x0B  # Super block at (4, 7)
    wram_sb = _make_corridor_wram(
        width=12, height=10, samus_x=6 * 16 + 8, samus_y=6 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK, supers=5, selected_item=2,
    )
    wram_sb[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    st_sb = ram.parse_state(wram_sb)
    caps_sb = pathfind.inventory_caps_from_state(st_sb)
    field_sb = rnav.build_live_nav_field(
        clip_sb, bts_sb, caps_sb, (2 * 16 + 8, 7 * 16 + 8), goal_kind="door"
    )
    # Standing -> presses Down to crouch (not Left/Right)
    out_crouch = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_sb, caps_sb,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SUPER | pathfind._REQ_MORPH, step_idx=0,
        ov=rnav._OverlayState(), field=field_sb,
    )
    assert out_crouch[BTN["Down"]] == 1 and out_crouch[BTN["Y"]] == 0
    # Once crouched -> releases Down and fires Super Missile (X=1)!
    wram_sb[ram.ADDR_MOVEMENT_TYPE] = 0x05  # crouched
    st_sb_c = ram.parse_state(wram_sb)
    out_fire = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_sb_c, caps_sb,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SUPER | pathfind._REQ_MORPH, step_idx=0,
        ov=rnav._OverlayState(), field=field_sb,
    )
    assert out_fire[BTN["X"]] == 1 and out_fire[BTN["Down"]] == 0

    # 3. Special-air 0x3:0x46 in a 3-tile-tall corridor must NOT trigger low_tunnel_ahead morph!
    clip_346 = np.zeros((10, 12), dtype=np.uint8)
    bts_346 = np.zeros((10, 12), dtype=np.uint8)
    clip_346[:4, :] = 0x8  # ceiling at y=3
    clip_346[7:, :] = 0x8  # floor at y=7 -> 3-tile-tall open corridor y=4..6
    clip_346[:, 0] = 0x8
    clip_346[:, -1] = 0x8
    clip_346[6, 5] = 0x3
    bts_346[6, 5] = 0x46  # special-air scroll tile, NOT a floor!
    wram_346 = _make_corridor_wram(
        width=12, height=10, samus_x=6 * 16 + 4, samus_y=5 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK,
    )
    wram_346[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    st_346 = ram.parse_state(wram_346)
    caps_346 = pathfind.inventory_caps_from_state(st_346)
    field_346 = rnav.build_live_nav_field(
        clip_346, bts_346, caps_346, (2 * 16 + 8, 6 * 16 + 8), goal_kind="door"
    )
    raw_l = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_l[BTN["Left"]] = 1
    out_346 = rnav._apply_overlays(
        raw_l.copy(), st_346, caps_346,
        dir_x=-1.0, dir_y=0.0, target_px=(2 * 16 + 8, 6 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_346,
    )
    assert out_346[BTN["Down"]] == 0 and out_346[BTN["Left"]] == 1


def test_same_room_door_transition_target_vs_intermediate() -> None:
    # 1. Target intra-room door: door_transition 0 -> 1 -> 0 near target completes reached=True!
    wram = _make_corridor_wram(room_id=0x9AD9, samus_x=200, samus_y=104)
    _set_clip(wram, 32, 15, 6, 0x9)
    phase = {"t": 0}

    def _sim_intra_target(buf: np.ndarray, _act: np.ndarray, step: int) -> None:
        if step == 3:
            _put_u16(buf, ram.ADDR_SAMUS_X, 240)
            _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 1)
            phase["t"] = 3
        elif phase["t"] > 0:
            phase["t"] -= 1
            if phase["t"] == 0:
                _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 0)
                _put_u16(buf, ram.ADDR_SAMUS_X, 280)

    env = _SimEnv(wram, on_step=_sim_intra_target)
    sess = MapRandoSession(env)
    res = rnav.run_reactive_nav(sess, (248, 104), goal_kind="door", max_frames=30)
    assert res.reached is True and res.reason == "door_entered"

    # 2. Intermediate intra-room door far from target: does NOT abort wrong_door, continues to real exit!
    wram2 = _make_corridor_wram(room_id=0x9AD9, samus_x=100, samus_y=104)
    _set_clip(wram2, 32, 8, 6, 0x9)
    _set_clip(wram2, 32, 31, 6, 0x9)
    st_mid = {"trans": 0}

    def _sim_intra_mid(buf: np.ndarray, _act: np.ndarray, step: int) -> None:
        if step == 2:
            _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 1)
            st_mid["trans"] = 2
        elif st_mid["trans"] > 0:
            st_mid["trans"] -= 1
            if st_mid["trans"] == 0:
                _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 0)
                _put_u16(buf, ram.ADDR_SAMUS_X, 460)
        elif step == 7:
            _put_u16(buf, ram.ADDR_SAMUS_X, 496)
            _put_u16(buf, ram.ADDR_ROOM_ID, 0xA2CE)
            _put_u16(buf, ram.ADDR_DOOR_TRANSITION, 0)

    env2 = _SimEnv(wram2, on_step=_sim_intra_mid)
    sess2 = MapRandoSession(env2)
    res2 = rnav.run_reactive_nav(sess2, (31 * 16 + 8, 104), goal_kind="door", max_frames=30)
    assert res2.reached is True and res2.reason == "door_entered"
    assert sess2.state.room_id == 0xA2CE


def test_crumble_alcove_compass_and_corner_safe_los_and_frozen_blocker() -> None:
    # 1. Hidden alcove beside a vertical crumble column (0xB): compass must climb OVER
    # the crumble column instead of steering sideways into the solid side of 0xB blocks,
    # and once on top of the crumble floor (dir_y > 0.35), Space Jump must not jump off it.
    h, w = 14, 12
    clip = np.full((h, w), 0x8, dtype=np.uint8)
    bts = np.zeros((h, w), dtype=np.uint8)
    clip[2:8, 1:6] = 0x0      # left alcove
    clip[2:4, 6:8] = 0x0      # open entry above crumble column
    clip[4:10, 6:8] = 0xB     # crumble column (enterable only from directly above)
    bts[4:10, 6:8] = 0x05
    clip[10:13, 6:10] = 0x0   # lower shaft below crumble column
    clip[11, 10] = 0x9        # target door

    caps = pathfind.InventoryCaps(space_jump=True, screw_attack=True)
    target = (10 * 16 + 8, 11 * 16 + 8)
    field = rnav.build_live_nav_field(clip, bts, caps, target, goal_kind="door")

    # At bottom of alcove beside crumble wall (tile 5, 7): must point UP, never sideways into (6, 7)!
    dx, dy, _mh, dist, _req = rnav.live_bfs_compass(field, 5 * 16 + 8, 7 * 16 - 4, target)
    assert np.isfinite(dist)
    assert dy < -0.5

    # Once directly above the crumble floor at (6, 3) with dir_y > 0.35, Space Jump does not jump off.
    wram_top = _make_corridor_wram(
        width=w, height=h, samus_x=6 * 16 + 8, samus_y=3 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    st_top = ram.parse_state(wram_top)
    out_top = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_top, caps,
        dir_x=0.1, dir_y=0.99, target_px=target, goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_top[BTN["A"]] == 0

    # 2. Corner-safe diagonal LOS: dropping past a solid floor lip must not cut horizontally
    # through the solid floor corner, while 45-deg floor slopes stay open.
    tr = np.ones((6, 6), dtype=bool)
    tr[2, 0:3] = False  # solid floor lip ending at x=2; drop hole at x=3..4
    assert rnav._has_los(tr, 4, 2, 1, 3) is False  # cannot cut through solid corner (2, 2)
    assert rnav._has_los(tr, 4, 2, 3, 3) is True   # open drop into (3, 3)
    # 45-deg floor slope going up-right: (1, 3) -> (2, 2) with solid below (2, 3) stays open
    tr_sl = np.ones((6, 6), dtype=bool)
    tr_sl[3, 2] = False
    assert rnav._has_los(tr_sl, 1, 3, 2, 2) is True

    # 3. Frozen enemy blocking path: breaks Screw Attack spin jump and fires Beam!
    wram_fz = _make_corridor_wram(
        samus_x=80, samus_y=104,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK,
    )
    wram_fz[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram_fz, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_fz, ram.ADDR_VELOCITY_Y, 2)
    st_fz = ram.parse_state(wram_fz)
    caps_fz = pathfind.inventory_caps_from_state(st_fz)
    out_fz = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_fz, caps_fz,
        dir_x=1.0, dir_y=0.0, target_px=(240, 104), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(),
        enemy_rel_px=(24.0, 4.0), frozen_enemy_rel_px=(24.0, 4.0),
    )
    assert out_fz[BTN["X"]] == 1
    assert out_fz[BTN["A"]] == 0

    # 4. Intangible overlapping enemy (e.g. Wrecked Ship ghost): leech shake-off triggers
    # during 6..75 frames, then backs off on cooldown so Samus keeps moving instead of
    # bombing in place forever.
    wram_gh = _make_corridor_wram(
        samus_x=80, samus_y=104,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram_gh[ram.ADDR_MOVEMENT_TYPE] = 0x04  # morphed
    st_gh = ram.parse_state(wram_gh)
    caps_gh = pathfind.inventory_caps_from_state(st_gh)
    ov_gh = rnav._OverlayState()
    raw_left = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_left[BTN["Left"]] = 1
    for f_i in range(90):
        out_gh = rnav._apply_overlays(
            raw_left.copy(), st_gh, caps_gh,
            dir_x=-1.0, dir_y=0.0, target_px=(16, 104), goal_kind="item",
            lock_color=None, is_elevator=False, elevator_dir=None,
            upcoming_req=0, step_idx=f_i, ov=ov_gh, enemy_rel_px=(1.0, 0.0),
        )
        if f_i == 10:
            assert out_gh[BTN["Left"]] == 0  # shake-off active
    # After >85 morphed frames with 0 HP lost, cooldown activates and Left movement resumes!
    assert ov_gh.leech_cooldown > 0
    assert out_gh[BTN["Left"]] == 1

    # HP-draining leech (Metroid/Beetom) must NOT go on cooldown while HP is dropping.
    ov_met = rnav._OverlayState()
    for f_i in range(95):
        _put_u16(wram_gh, ram.ADDR_HEALTH, max(20, 99 - f_i // 2))
        st_met = ram.parse_state(wram_gh)
        out_met = rnav._apply_overlays(
            raw_left.copy(), st_met, caps_gh,
            dir_x=-1.0, dir_y=0.0, target_px=(16, 104), goal_kind="item",
            lock_color=None, is_elevator=False, elevator_dir=None,
            upcoming_req=0, step_idx=f_i, ov=ov_met, enemy_rel_px=(1.0, 0.0),
        )
    assert ov_met.leech_cooldown == 0
    assert ov_met.bomb_active
    assert out_met[BTN["Left"]] == 1  # steers clear once bombs begin detonating (>=40f)

    # 5. Solid floor above a 0xC shot block / door cap must NOT trigger shot_below hopping.
    clip_sf = np.zeros((10, 10), dtype=np.uint8)
    bts_sf = np.zeros((10, 10), dtype=np.uint8)
    clip_sf[0, :] = 0x8
    clip_sf[-1, :] = 0x8
    clip_sf[:, 0] = 0x8
    clip_sf[:, -1] = 0x8
    clip_sf[6, 1:6] = 0x8     # solid floor under Samus at (4, 6)
    clip_sf[7, 4] = 0xC       # shot block / door cap underneath solid floor
    bts_sf[7, 4] = 0x41
    wram_sf = _make_corridor_wram(width=10, height=10, samus_x=4 * 16 + 8, samus_y=4 * 16 + 11)
    st_sf = ram.parse_state(wram_sf)
    caps_sf = pathfind.inventory_caps_from_state(st_sf)
    field_sf = rnav.build_live_nav_field(
        clip_sf, bts_sf, caps_sf, (8 * 16 + 8, 8 * 16 + 8), goal_kind="door"
    )
    raw_r = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_r[BTN["Right"]] = 1
    out_sf = rnav._apply_overlays(
        raw_r.copy(), st_sf, caps_sf,
        dir_x=0.7, dir_y=0.7, target_px=(8 * 16 + 8, 8 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_sf,
    )
    assert out_sf[BTN["Right"]] == 1
    assert out_sf[BTN["A"]] == 0

    # 6. PLM hidden-item block (0xB bts>=0x40) inside a morph shaft flags _REQ_SHOOT
    # so Morph Ball bombs through it; quicksand (3/81) triggers immediate A jump-out.
    clip_b45 = np.full((8, 8), 0x8, dtype=np.uint8)
    bts_b45 = np.zeros((8, 8), dtype=np.uint8)
    clip_b45[2:6, 3] = 0x0
    clip_b45[4, 3] = 0xB
    bts_b45[4, 3] = 0x45
    clip_b45[5, 1:6] = 0x0
    wram_b45 = _make_corridor_wram(
        width=8, height=8, samus_x=3 * 16 + 8, samus_y=3 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram_b45[ram.ADDR_MOVEMENT_TYPE] = 0x04  # morphed
    st_b45 = ram.parse_state(wram_b45)
    caps_b45 = pathfind.inventory_caps_from_state(st_b45)
    field_b45 = rnav.build_live_nav_field(
        clip_b45, bts_b45, caps_b45, (1 * 16 + 8, 5 * 16 + 8), goal_kind="door"
    )
    assert bool(int(field_b45.req_mask[4, 3]) & pathfind._REQ_SHOOT)
    out_b45 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_b45, caps_b45,
        dir_x=0.0, dir_y=1.0, target_px=(1 * 16 + 8, 5 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field_b45,
    )
    assert out_b45[BTN["X"]] == 1

    # Quicksand (3/81) jump-out without needing _RUNNING_MTYPE
    clip_qs = np.zeros((8, 10), dtype=np.uint8)
    bts_qs = np.zeros((8, 10), dtype=np.uint8)
    clip_qs[0, :] = 0x8
    clip_qs[:, 0] = 0x8
    clip_qs[:, -1] = 0x8
    clip_qs[6:, 1:9] = 0x3
    bts_qs[6:, 1:9] = 0x81
    wram_qs = _make_corridor_wram(
        width=10, height=8, samus_x=5 * 16 + 8, samus_y=5 * 16 + 12,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    wram_qs[ram.ADDR_MOVEMENT_TYPE] = 15  # sinking in quicksand (not _RUNNING)
    st_qs = ram.parse_state(wram_qs)
    caps_qs = pathfind.inventory_caps_from_state(st_qs)
    field_qs = rnav.build_live_nav_field(
        clip_qs, bts_qs, caps_qs, (1 * 16 + 8, 4 * 16 + 8), goal_kind="door"
    )
    out_qs = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_qs, caps_qs,
        dir_x=-1.0, dir_y=0.0, target_px=(1 * 16 + 8, 4 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_qs,
    )
    assert out_qs[BTN["A"]] == 1
    assert out_qs[BTN["Left"]] == 1

    # 7. _reverse_distance_field must NEVER seed across a 1-tile solid wall into an
    # unrelated chamber (e.g. Botwoon Energy Tank Room n5 behind a 1-tile wall).
    clip_w = np.full((6, 8), 0x0, dtype=np.uint8)
    clip_w[0, :] = 0x8
    clip_w[-1, :] = 0x8
    clip_w[:, 0] = 0x8
    clip_w[:, -1] = 0x8
    clip_w[1:5, 4] = 0x8  # solid 1-tile wall separating left (x=1..3) and right (x=5..6)
    field_w = rnav.build_live_nav_field(
        clip_w, None, pathfind.InventoryCaps(), (3 * 16 + 8, 3 * 16 + 8), goal_kind="item"
    )
    assert np.isfinite(field_w.dist_grid[3, 3])
    assert np.isinf(field_w.dist_grid[3, 5])  # 2 tiles away across solid wall -> unreachable!

    # 8. Floor hatch weapon firing waits for mid-air straight-down aim pose (0x17/0x18),
    # never firing scarce Super Missiles horizontally on jump frame 0 (pose 0x15).
    wram_fd = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=6 * 16 + 11,
        supers=1, selected_item=2,
    )
    _set_clip(wram_fd, 16, 8, 8, 0xC, bts=0x44)
    _set_clip(wram_fd, 16, 8, 9, 0x0)
    _set_clip(wram_fd, 16, 8, 10, 0x9)
    wram_fd[ram.ADDR_MOVEMENT_TYPE] = 2
    _put_u16(wram_fd, ram.ADDR_VERTICAL_DIRECTION, 1)
    _put_u16(wram_fd, ram.ADDR_SAMUS_POSE, 0x0015)  # normal jump, not yet aiming down
    st_fd0 = ram.parse_state(wram_fd)
    caps_fd = pathfind.inventory_caps_from_state(st_fd0)
    cd_fd = ram.read_room_clipdata(_SimEnv(wram_fd))
    field_fd = rnav.build_live_nav_field(
        cd_fd.clip, cd_fd.bts, caps_fd, (8 * 16 + 8, 10 * 16 + 8), goal_kind="door"
    )
    out_fd0 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_fd0, caps_fd,
        dir_x=0.0, dir_y=1.0, target_px=(8 * 16 + 8, 10 * 16 + 8), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field_fd,
    )
    assert out_fd0[BTN["Down"]] == 1 and out_fd0[BTN["X"]] == 0
    _put_u16(wram_fd, ram.ADDR_SAMUS_POSE, 0x0017)  # now aiming straight down!
    st_fd1 = ram.parse_state(wram_fd)
    out_fd1 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_fd1, caps_fd,
        dir_x=0.0, dir_y=1.0, target_px=(8 * 16 + 8, 10 * 16 + 8), goal_kind="door",
        lock_color="red", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field_fd,
    )
    assert out_fd1[BTN["Down"]] == 1 and out_fd1[BTN["X"]] == 1


def test_overhead_midair_pb_and_direct_pb_wall_and_elevated_morph_ceiling() -> None:
    # 1. Overhead 0xC:09 PB ceiling while airborne Space-Jumping (no floor within 8 tiles):
    # mid-air morph + PB selection engages instead of Space-Jumping into the ceiling forever.
    clip = np.zeros((20, 12), dtype=np.uint8)
    bts = np.zeros((20, 12), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[-1, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    clip[5, 1:11] = 0xC
    bts[5, 1:11] = 0x09  # PB ceiling 2 tiles above Samus; floor is at y=19 (14 tiles down)
    wram = _make_corridor_wram(
        width=12, height=20, samus_x=6 * 16 + 8, samus_y=7 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
    )
    _put_u16(wram, ram.ADDR_POWER_BOMBS, 5)
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 1)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(clip, bts, caps, (6 * 16 + 8, 2 * 16 + 8), goal_kind="door")
    ov = rnav._OverlayState(initial_pbs=5)
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=0.0, dir_y=-1.0, target_px=(6 * 16 + 8, 2 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_PB, step_idx=0, ov=ov, field=field,
    )
    assert ov.bomb_active
    assert out[BTN["A"]] == 0
    assert out[BTN["Down"]] == 1  # mid-air morph begins immediately

    # 2. Direct horizontal 0xC:09 wall ahead with upcoming_req == 0 (1-tile gap underneath):
    # still activates bomb_target_blk so Samus morphs & PBs instead of walking into the wall.
    clip2 = np.zeros((10, 12), dtype=np.uint8)
    bts2 = np.zeros((10, 12), dtype=np.uint8)
    clip2[0, :] = 0x8
    clip2[-1, :] = 0x8
    clip2[:, 0] = 0x8
    clip2[:, -1] = 0x8
    clip2[6:8, 6:9] = 0xC
    bts2[6:8, 6:9] = 0x09  # PB wall at chest/head height; y=8 is open air above y=9 floor
    wram2 = _make_corridor_wram(
        width=12, height=10, samus_x=5 * 16 + 8, samus_y=7 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
    )
    _put_u16(wram2, ram.ADDR_POWER_BOMBS, 5)
    st2 = ram.parse_state(wram2)
    caps2 = pathfind.inventory_caps_from_state(st2)
    field2 = rnav.build_live_nav_field(clip2, bts2, caps2, (10 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    ov2 = rnav._OverlayState(initial_pbs=5)
    out2 = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st2, caps2,
        dir_x=1.0, dir_y=0.0, target_px=(10 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov2, field=field2,
    )
    assert ov2.bomb_active
    assert out2[BTN["Down"]] == 1









def test_gate_tile_count_sees_gate_retraction() -> None:
    from super_metroid.maprando.reactive_nav import _gate_tile_count

    clip = np.zeros((6, 6), dtype=np.uint8)
    bts = np.zeros((6, 6), dtype=np.uint8)
    clip[1:5, 3] = 0xC
    bts[1:5, 3] = 0x10
    clip[0, 2], bts[0, 2] = 0xC, 0x46  # the switch is not part of the gate
    closed = SimpleNamespace(clip=clip, bts=bts)
    opened_clip = clip.copy()
    opened_clip[4, 3] = 0
    assert _gate_tile_count(closed) == 4
    assert _gate_tile_count(SimpleNamespace(clip=opened_clip, bts=bts)) == 3
    assert _gate_tile_count(None) == 0


def test_quicksand_0x80_to_0x85_cost_and_pulse() -> None:
    clip = np.zeros((8, 10), dtype=np.uint8)
    bts = np.zeros((8, 10), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    clip[6:, 1:9] = 0x3
    bts[6:, 1:9] = 0x83  # Maridia fast quicksand variant (0x80..0x85)
    wram = _make_corridor_wram(
        width=10, height=8, samus_x=5 * 16 + 8, samus_y=5 * 16 + 12,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK,
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump sinking in sand
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 1)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(
        clip, bts, caps, (1 * 16 + 8, 4 * 16 + 8), goal_kind="door"
    )
    # 0x3:0x83 must incur quicksand penalty in dist_grid compared to air row y=4
    assert field.dist_grid[6, 5] > field.dist_grid[4, 5] + 4.0
    ov = rnav._OverlayState(prev_a_held=False)
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-1.0, dir_y=0.0, target_px=(1 * 16 + 8, 4 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov, field=field,
    )
    assert out[BTN["A"]] == 1
    assert out[BTN["Left"]] == 1


def test_super_block_floor_row_open_conserves_super_and_morphs() -> None:
    # Floor row (y=6) already broken (0x0); intact Super block (0xC:0x0A) sits above at y=5.
    # Samus with Morph must NOT spend a second Super — she should keep Beam and morph through.
    clip = np.zeros((9, 12), dtype=np.uint8)
    bts = np.zeros((9, 12), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[7:, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    clip[1:5, 7] = 0x8
    clip[5, 7] = 0xC
    bts[5, 7] = 0x0A  # upper Super block still intact
    clip[6, 7] = 0x0  # lower floor-row Super block already cleared!
    wram = _make_corridor_wram(
        width=12, height=9, samus_x=6 * 16 + 4, samus_y=5 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK, supers=5, selected_item=0,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(
        clip, bts, caps, (10 * 16 + 8, 6 * 16 + 8), goal_kind="door"
    )
    ov = rnav._OverlayState(gnd_still_frames=3)
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(10 * 16 + 8, 6 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=0, ov=ov, field=field,
    )
    assert out[BTN["Select"]] == 0
    assert out[BTN["X"]] == 0
    assert out[BTN["Down"]] == 1


def test_leech_filter_prevents_phantom_pb_drain() -> None:
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16, samus_y=8 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK,
    )
    _put_u16(wram, ram.ADDR_POWER_BOMBS, 5)
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    ov = rnav._OverlayState(initial_pbs=5)
    for i in range(10):
        out = rnav._apply_overlays(
            np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
            dir_x=1.0, dir_y=0.0, target_px=(14 * 16, 8 * 16), goal_kind="door",
            lock_color=None, is_elevator=False, elevator_dir=None,
            upcoming_req=0, step_idx=i, ov=ov, field=None,
            enemy_rel_px=(4.0, 0.0), leech_enemy_rel_px=None, leech_filter_active=True,
        )
    assert ov.latched_frames == 0
    assert out[BTN["Down"]] == 0
    assert out[BTN["Select"]] == 0

    # True leech (Metroid/Beetom) DOES trigger shake-off after 6 frames
    for i in range(9):
        out_l = rnav._apply_overlays(
            np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
            dir_x=1.0, dir_y=0.0, target_px=(14 * 16, 8 * 16), goal_kind="door",
            lock_color=None, is_elevator=False, elevator_dir=None,
            upcoming_req=0, step_idx=i, ov=ov, field=None,
            enemy_rel_px=(4.0, 0.0), leech_enemy_rel_px=(4.0, 0.0), leech_filter_active=True,
        )
    assert ov.latched_frames >= 6
    assert out_l[BTN["Down"]] == 1


def test_corridor_blocker_ids_and_rising_shutter_toggle() -> None:
    # Fune (0xE6FF) & Namihe (0xE73F) are killable corridor blockers; Mushroom (0xE7FF) is NOT.
    assert 0xE6FF in rnav._CORRIDOR_BLOCKER_ENEMY_IDS
    assert 0xE73F in rnav._CORRIDOR_BLOCKER_ENEMY_IDS
    assert 0xE7FF not in rnav._CORRIDOR_BLOCKER_ENEMY_IDS

    # Rising shutter (0xD53F): morphed lays Bomb immediately when stationary, stops bombing
    # and pushes through once shutter_moving=True.
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=10 * 16 + 11, samus_y=11 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 0x04
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    ov = rnav._OverlayState()
    out_bomb = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16, 6 * 16), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=17, ov=ov, field=None,
        shutter_blocker_rel_px=(13.0, -25.0), shutter_moving=False,
    )
    assert out_bomb[BTN["X"]] == 1
    assert ov.shutter_bomb_cooldown == 90

    out_move = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16, 6 * 16), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=18, ov=ov, field=None,
        shutter_blocker_rel_px=(13.0, -10.0), shutter_moving=True,
    )
    assert out_move[BTN["X"]] == 0
    assert out_move[BTN["Right"]] == 1


def test_elevated_2tile_morph_tunnel_and_1tile_pit_drop_consistency() -> None:
    # 1. Elevated 1-tile morph tunnel at (2, 4) two tiles above floor (3, 7) with dir_y=-0.98
    # (X-Ray Scope Room left shaft geometry): must hop up to mid-air morph into (2, 4).
    clip = np.full((10, 8), 0x8, dtype=np.uint8)
    clip[4:9, 1] = 0x0
    clip[4, 2] = 0x0  # 1-tile morph mouth
    clip[4:7, 3:6] = 0x0  # room chamber with solid ceiling y=3 and floor y=7
    wram = _make_corridor_wram(
        width=8, height=10, samus_x=3 * 16 + 8, samus_y=5 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(
        clip, None, caps, (1 * 16 + 8, 8 * 16 + 8), goal_kind="door"
    )
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=-0.20, dir_y=-0.98, target_px=(1 * 16 + 8, 8 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["A"]] == 1

    # 2. 1-tile vertical pit at (4, 8) below floor row y=8: BOTH standing (sy=107) and
    # crouching (sy=112) must press Down to complete the morph instead of crouch-stand looping.
    clip2 = np.full((12, 10), 0x8, dtype=np.uint8)
    clip2[4:8, 2:5] = 0x0
    clip2[8:10, 4] = 0x0
    clip2[9, 5:9] = 0x0
    wram2 = _make_corridor_wram(
        width=10, height=12, samus_x=3 * 16 + 15, samus_y=107,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
    )
    st_stand = ram.parse_state(wram2)
    caps2 = pathfind.inventory_caps_from_state(st_stand)
    field2 = rnav.build_live_nav_field(
        clip2, None, caps2, (8 * 16 + 8, 9 * 16 + 8), goal_kind="door"
    )
    out_st = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_stand, caps2,
        dir_x=0.26, dir_y=0.96, target_px=(8 * 16 + 8, 9 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=0, ov=rnav._OverlayState(gnd_still_frames=4), field=field2,
    )
    assert out_st[BTN["Down"]] == 1 and out_st[BTN["Up"]] == 0

    _put_u16(wram2, ram.ADDR_SAMUS_Y, 112)
    _put_u16(wram2, ram.ADDR_SAMUS_POSE, 0x0027)
    wram2[ram.ADDR_MOVEMENT_TYPE] = 5
    st_cr = ram.parse_state(wram2)
    out_cr = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_cr, caps2,
        dir_x=0.26, dir_y=0.96, target_px=(8 * 16 + 8, 9 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_MORPH, step_idx=0, ov=rnav._OverlayState(gnd_still_frames=5), field=field2,
    )
    assert out_cr[BTN["Down"]] == 1 and out_cr[BTN["Up"]] == 0


def test_crumble_bridge_sprint_and_non_spacejump_wall_jump() -> None:
    # 1. Grounded on 0xB crumble blocks under spike ceiling -> sprint B + Right with A=0.
    clip = np.zeros((10, 12), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[3, 1:11] = 0xA  # ceiling spikes
    clip[6, 1:11] = 0xB  # crumble bridge
    clip[:, 0] = 0x8
    clip[:, -1] = 0x8
    wram = _make_corridor_wram(
        width=12, height=10, samus_x=4 * 16 + 8, samus_y=5 * 16 - 5,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    st = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st)
    field = rnav.build_live_nav_field(
        clip, None, caps, (10 * 16 + 8, 5 * 16), goal_kind="door"
    )
    out = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st, caps,
        dir_x=1.0, dir_y=0.0, target_px=(10 * 16 + 8, 5 * 16), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out[BTN["Right"]] == 1 and out[BTN["B"]] == 1 and out[BTN["A"]] == 0

    # 2. Non-Space-Jump wall-jump latch pose 0x83 kicks right with A=1 and B=0 (tight single-wall arc).
    wram_wj = _make_corridor_wram(width=12, height=12, samus_x=3 * 16, samus_y=7 * 16)
    wram_wj[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_wj, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_wj, ram.ADDR_SAMUS_POSE, 0x0083)
    st_wj = ram.parse_state(wram_wj)
    caps_wj = pathfind.inventory_caps_from_state(st_wj)
    field_wj = rnav.build_live_nav_field(
        np.zeros((12, 12), dtype=np.uint8), None, caps_wj, (6 * 16, 2 * 16), goal_kind="door"
    )
    out_wj = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_wj, caps_wj,
        dir_x=0.0, dir_y=-1.0, target_px=(6 * 16, 2 * 16), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_wj,
    )
    assert out_wj[BTN["Right"]] == 1 and out_wj[BTN["B"]] == 0 and out_wj[BTN["A"]] == 1


def test_fx1_acid_lava_hazard_reader_and_cost() -> None:
    class _FakeEnv:
        def __init__(self, kind: int, hy: int, ly: int = 0xFFFF) -> None:
            self.wram = bytearray(0x2000)
            self.wram[0x196E] = kind & 0xFF
            self.wram[0x196F] = (kind >> 8) & 0xFF
            self.wram[0x1962] = hy & 0xFF
            self.wram[0x1963] = (hy >> 8) & 0xFF
            self.wram[0x195E] = ly & 0xFF
            self.wram[0x195F] = (ly >> 8) & 0xFF

    caps_plain = pathfind.InventoryCaps()
    caps_grav = pathfind.InventoryCaps(gravity=True)
    # Acid (0x0004) damages even with Gravity Suit!
    assert rnav._read_live_hazard_liquid_y(_FakeEnv(0x0004, 163), 16, caps_plain) == 163
    assert rnav._read_live_hazard_liquid_y(_FakeEnv(0x0004, 163), 16, caps_grav) == 163
    # Lava (0x0002) damages suitless, safe with Gravity Suit.
    assert rnav._read_live_hazard_liquid_y(_FakeEnv(0x0002, 433), 32, caps_plain) == 433
    assert rnav._read_live_hazard_liquid_y(_FakeEnv(0x0002, 433), 32, caps_grav) is None
    # Water (0x0006) is not a damaging hazard liquid.
    assert rnav._read_live_hazard_liquid_y(_FakeEnv(0x0006, 691, 691), 64, caps_plain) is None

    # Distance field penalizes tiles below hazard_y_px so paths stay above acid/lava.
    clip = np.zeros((16, 16), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[15, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 15] = 0x8
    field = rnav.build_live_nav_field(
        clip, None, pathfind.InventoryCaps(space_jump=True), (14 * 16 + 8, 6 * 16 + 8),
        hazard_y_px=163,
    )
    assert field.hazard_y_px == 163
    assert float(field.dist_grid[12, 8]) > float(field.dist_grid[6, 8]) + 20.0


def test_horiz_high_air_penalty_and_non_sj_acid_wj_mechanics() -> None:
    # 1. Without Space Jump, high open sky is penalized horizontally so wide rooms do not
    #    prefer levitating across open air over dropping down to the floor.
    clip = np.zeros((30, 60), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[29, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 59] = 0x8
    clip[14, 1:5] = 0x8  # left cliff
    clip[14, 55:59] = 0x8  # right cliff
    caps_no_sj = pathfind.InventoryCaps(wall_jump=True)
    field = rnav.build_live_nav_field(clip, None, caps_no_sj, (2 * 16 + 8, 13 * 16 + 8))
    # High open sky (row 13, col 40) routes down to the floor (>84) instead of levitating (38).
    assert float(field.dist_grid[13, 40]) > float(field.dist_grid[28, 40])
    assert float(field.dist_grid[13, 40]) > 75.0

    # 2. Grounded in Acid without Space Jump -> immediately jumps out (A=1, B=1, X=0).
    wram = _make_corridor_wram(width=16, height=16, samus_x=6 * 16 + 8, samus_y=155)
    st_acid = ram.parse_state(wram)
    clip_a = np.zeros((16, 16), dtype=np.uint8)
    clip_a[0, :] = 0x8
    clip_a[11:, :] = 0x8
    clip_a[:, 0] = 0x8
    clip_a[:, 15] = 0x8
    field_a = rnav.build_live_nav_field(clip_a, None, caps_no_sj, (14 * 16 + 8, 8 * 16 + 8), hazard_y_px=163)
    out_acid = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_acid, caps_no_sj,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 8 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_a,
    )
    assert out_acid[BTN["A"]] == 1 and out_acid[BTN["B"]] == 1 and out_acid[BTN["X"]] == 0

    # 3. Wall-jump pose 0x83 rising fast (vd=1, vy=4) keeps holding A=1 even when prev_a_held=True.
    wram_wj = _make_corridor_wram(width=12, height=12, samus_x=3 * 16, samus_y=7 * 16)
    wram_wj[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_wj, ram.ADDR_VERTICAL_DIRECTION, 1)
    _put_u16(wram_wj, ram.ADDR_VELOCITY_Y, 4)
    _put_u16(wram_wj, ram.ADDR_SAMUS_POSE, 0x0083)
    st_wj = ram.parse_state(wram_wj)
    field_wj = rnav.build_live_nav_field(
        np.zeros((12, 12), dtype=np.uint8), None, caps_no_sj, (6 * 16, 2 * 16), goal_kind="door"
    )
    out_wj = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_wj, caps_no_sj,
        dir_x=0.0, dir_y=-1.0, target_px=(6 * 16, 2 * 16), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=rnav._OverlayState(prev_a_held=True), field=field_wj,
    )
    assert out_wj[BTN["A"]] == 1 and out_wj[BTN["Right"]] == 1 and out_wj[BTN["B"]] == 0


def test_wave7_downward_slope_run_sj_shoulder_nudge_and_suitless_water() -> None:
    # 1. Downward slope run (mtype=1 _RUNNING_MTYPE with vdir=2, vy=1) is treated as grounded
    #    and preserves B + launches lip jump across a wide gap (The Moat entry slope).
    clip_m = np.zeros((12, 16), dtype=np.uint8)
    clip_m[0, :] = 0x8
    clip_m[11, :] = 0x8
    clip_m[:, 0] = 0x8
    clip_m[:, 15] = 0x8
    clip_m[6, 1:4] = 0x1  # downward slope lip at x=1..3; wide pit at x=4..12
    clip_m[6, 13:15] = 0x8
    wram_m = _make_corridor_wram(width=16, height=12, samus_x=3 * 16 + 10, samus_y=5 * 16 - 5)
    wram_m[ram.ADDR_MOVEMENT_TYPE] = 1  # _RUNNING_MTYPE on downward slope
    _put_u16(wram_m, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_m, ram.ADDR_VELOCITY_Y, 1)
    _put_u16(wram_m, ram.ADDR_VELOCITY_X, 2)
    st_m = ram.parse_state(wram_m)
    caps_m = pathfind.inventory_caps_from_state(st_m)
    field_m = rnav.build_live_nav_field(
        clip_m, None, caps_m, (14 * 16 + 8, 5 * 16), goal_kind="item"
    )
    out_m = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_m, caps_m,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 5 * 16), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_m,
    )
    assert out_m[BTN["Right"]] == 1 and out_m[BTN["B"]] == 1 and out_m[BTN["A"]] == 1

    # 2. Space Jump shoulder nudge: rising with right shoulder clipping ceiling overhang at
    #    (6, 3) while left shoulder at (5, 3) is open air nudges Left cleanly (0xCAF6 row 80).
    clip_sj = np.zeros((10, 12), dtype=np.uint8)
    clip_sj[0, :] = 0x8
    clip_sj[9, :] = 0x8
    clip_sj[:, 0] = 0x8
    clip_sj[:, 11] = 0x8
    clip_sj[3, 6:11] = 0x8  # ceiling overhang on right shoulder
    wram_sj = _make_corridor_wram(
        width=12, height=10, samus_x=5 * 16 + 14, samus_y=5 * 16 + 4,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    wram_sj[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_sj, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_sj, ram.ADDR_VELOCITY_Y, 1)
    st_sj = ram.parse_state(wram_sj)
    caps_sj = pathfind.inventory_caps_from_state(st_sj)
    field_sj = rnav.build_live_nav_field(
        clip_sj, None, caps_sj, (6 * 16 + 8, 1 * 16 + 8), goal_kind="door"
    )
    out_sj = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_sj, caps_sj,
        dir_x=0.0, dir_y=-1.0, target_px=(6 * 16 + 8, 1 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_sj,
    )
    assert out_sj[BTN["Left"]] == 1 and out_sj[BTN["Right"]] == 0

    # 3. Suitless underwater physics: slope-aware uw_air_height penalizes deep open ocean
    #    vertical levitation (+200) while allowing mound-top (4 tiles above slope) step climbs,
    #    and mid-ascent spin jump underwater commits to its launch direction instead of reversing.
    clip_uw = np.zeros((16, 20), dtype=np.uint8)
    clip_uw[0, :] = 0x8
    clip_uw[14:, :] = 0x8
    clip_uw[:, 0] = 0x8
    clip_uw[:, 19] = 0x8
    clip_uw[10, 1:6] = 0x8  # target ledge at y=10
    clip_uw[13, 10:13] = 0x8  # mound base
    clip_uw[12, 10:13] = 0x1  # mound slope top at y=12 (4 tiles below y=8, 3 below y=9)
    caps_uw = pathfind.InventoryCaps(morph=True, bombs=True, space_jump=True, gravity=False)
    field_uw = rnav.build_live_nav_field(
        clip_uw, None, caps_uw, (2 * 16 + 8, 9 * 16 + 8), goal_kind="door", water_y_px=4 * 16,
    )
    # Deep open water column x=16 (floor y=14) pays +200 climbing past y=9; mound col x=11 does not.
    assert float(field_uw.dist_grid[12, 11]) < float(field_uw.dist_grid[12, 16])
    assert float(field_uw.dist_grid[9, 11]) < float(field_uw.dist_grid[9, 16]) - 40.0

    # Mid-ascent spin jump left (pose 0x1A) underwater holds Left+A+B even if compass flips +dir_x.
    wram_uw = _make_corridor_wram(
        width=20, height=16, samus_x=8 * 16 + 4, samus_y=9 * 16 + 4,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
    )
    wram_uw[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_uw, ram.ADDR_SAMUS_POSE, 0x001A)
    _put_u16(wram_uw, ram.ADDR_VERTICAL_DIRECTION, 1)
    st_uw = ram.parse_state(wram_uw)
    out_uw = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_uw, caps_uw,
        dir_x=0.60, dir_y=-0.80, target_px=(2 * 16 + 8, 9 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_uw,
    )
    assert out_uw[BTN["Left"]] == 1 and out_uw[BTN["Right"]] == 0 and out_uw[BTN["A"]] == 1


def test_wave8_drop_chute_crumble_item_guard_and_bomb_shelf_clearance() -> None:
    # 1. Descending 1-tile vertical drop chute (Three Musketeers): suppresses Space Jump
    #    (A=0, B=0) and centers on bx*16+8 even with Screw Attack & nearby enemy.
    clip_dc = np.full((10, 10), 0x8, dtype=np.uint8)
    clip_dc[1:3, 2:8] = 0x0
    clip_dc[3:6, 5] = 0x0  # 1-tile drop chute at x=5, y=3..5
    clip_dc[6:9, 2:8] = 0x0
    wram_dc = _make_corridor_wram(
        width=10, height=10, samus_x=5 * 16 + 12, samus_y=4 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK,
    )
    wram_dc[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_dc, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_dc, ram.ADDR_VELOCITY_Y, 2)
    st_dc = ram.parse_state(wram_dc)
    caps_dc = pathfind.inventory_caps_from_state(st_dc)
    field_dc = rnav.build_live_nav_field(
        clip_dc, None, caps_dc, (5 * 16 + 8, 8 * 16 + 8), goal_kind="item"
    )
    out_dc = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_dc, caps_dc,
        dir_x=0.05, dir_y=0.99, target_px=(5 * 16 + 8, 8 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_dc,
        enemy_rel_px=(16.0, 24.0),
    )
    assert out_dc[BTN["A"]] == 0 and out_dc[BTN["B"]] == 0 and out_dc[BTN["Left"]] == 1

    # 2. Direct item pickup commit (3b) must NOT steer horizontally into a 0xB crumble wall
    #    when BFS routes over the wall (dist > 6, Three Musketeers n3).
    clip_cb = np.zeros((10, 12), dtype=np.uint8)
    clip_cb[0, :] = 0x8
    clip_cb[9, :] = 0x8
    clip_cb[:, 0] = 0x8
    clip_cb[:, 11] = 0x8
    clip_cb[4:9, 5] = 0xB  # vertical crumble wall at x=5; open air above at y=1..3
    wram_cb = _make_corridor_wram(
        width=12, height=10, samus_x=6 * 16 + 4, samus_y=7 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    st_cb = ram.parse_state(wram_cb)
    caps_cb = pathfind.inventory_caps_from_state(st_cb)
    field_cb = rnav.build_live_nav_field(
        clip_cb, None, caps_cb, (4 * 16 + 8, 7 * 16 + 8), goal_kind="item"
    )
    out_cb = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_cb, caps_cb,
        dir_x=0.05, dir_y=-0.99, target_px=(4 * 16 + 8, 7 * 16 + 8), goal_kind="item",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_cb,
    )
    assert out_cb[BTN["Left"]] == 0  # must NOT push left into the crumble wall!

    # 3. 0xF bomb shelf over open air (Red Tower F05) adds lateral lip clearance so upward
    #    routes keep a 1-tile margin past the shelf corner, and sj_shoulder_nudge clears 0xF.
    clip_rt = np.zeros((12, 12), dtype=np.uint8)
    bts_rt = np.zeros((12, 12), dtype=np.uint8)
    clip_rt[0, :] = 0x8
    clip_rt[11, :] = 0x8
    clip_rt[:, 0] = 0x8
    clip_rt[:, 11] = 0x8
    clip_rt[5, 8:11] = 0xF
    bts_rt[5, 8:11] = 0x05  # non-screw respawning bomb shelf over open air
    caps_rt = pathfind.InventoryCaps(morph=True, bombs=True, space_jump=True, screw_attack=True)
    field_rt = rnav.build_live_nav_field(
        clip_rt, bts_rt, caps_rt, (9 * 16 + 8, 2 * 16 + 8), goal_kind="door"
    )
    # Column x=7 scrapes (8, 5) lip -> costs more upward than clear column x=6!
    assert float(field_rt.step_cost[5, 7]) > float(field_rt.step_cost[5, 6])
    assert float(field_rt.step_cost[5, 8]) > float(field_rt.step_cost[5, 6]) + 10.0

    wram_rt = _make_corridor_wram(
        width=12, height=12, samus_x=7 * 16 + 10, samus_y=7 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK,
    )
    wram_rt[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_rt, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_rt, ram.ADDR_VELOCITY_Y, 1)
    st_rt = ram.parse_state(wram_rt)
    out_rt = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_rt, caps_rt,
        dir_x=0.0, dir_y=-1.0, target_px=(9 * 16 + 8, 2 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_rt,
    )
    assert out_rt[BTN["Left"]] == 1 and out_rt[BTN["Right"]] == 0


def test_mask_unreachable_closed_gates_respects_side_and_wave() -> None:
    clip = np.zeros((10, 12), dtype=np.uint8)
    bts = np.zeros((10, 12), dtype=np.uint8)
    clip[4:8, 6] = 0xC
    bts[4:8, 6] = 0x10  # closed gate body at x=6
    clip[3, 5] = 0xC
    bts[3, 5] = 0x46  # blue gate switch on the LEFT (x=5)

    caps_plain = pathfind.InventoryCaps(wave=False, supers=True)
    caps_wave = pathfind.InventoryCaps(wave=True, supers=True)

    # Samus on the RIGHT (x=9) without Wave -> gate masked solid (0x8) so BFS detours around.
    m_far = rnav._mask_unreachable_closed_gates(clip, bts, caps_plain, (9 * 16 + 8, 6 * 16))
    assert np.all(m_far[4:8, 6] == 0x8)

    # Samus on the RIGHT (x=9) WITH Wave -> blue switch (0x46) shootable through gate -> unmasked.
    m_wave = rnav._mask_unreachable_closed_gates(clip, bts, caps_wave, (9 * 16 + 8, 6 * 16))
    assert m_wave is clip

    # Samus on the LEFT (x=3, same side as switch) without Wave -> unmasked.
    m_same = rnav._mask_unreachable_closed_gates(clip, bts, caps_plain, (3 * 16 + 8, 6 * 16))
    assert m_same is clip

    # Green gate switch (0x4B) on the far side is unreachable even WITH Wave Beam!
    bts[3, 5] = 0x4B
    m_green = rnav._mask_unreachable_closed_gates(clip, bts, caps_wave, (9 * 16 + 8, 6 * 16))
    assert np.all(m_green[4:8, 6] == 0x8)

    # Right-facing blue gate switch (0x47, e.g. Pink Brinstar Wave Gate 0xA130) on the RIGHT (x=7):
    # masked solid from the LEFT (x=3) without Wave, unmasked WITH Wave!
    clip2 = np.zeros((10, 12), dtype=np.uint8)
    bts2 = np.zeros((10, 12), dtype=np.uint8)
    clip2[4:8, 6] = 0xC
    bts2[4:8, 6] = 0x10
    clip2[3, 7] = 0xC
    bts2[3, 7] = 0x47
    m_far_r = rnav._mask_unreachable_closed_gates(clip2, bts2, caps_plain, (3 * 16 + 8, 6 * 16))
    assert np.all(m_far_r[4:8, 6] == 0x8)
    m_wave_r = rnav._mask_unreachable_closed_gates(clip2, bts2, caps_wave, (3 * 16 + 8, 6 * 16))
    assert m_wave_r is clip2


def test_wave10_far_side_wave_gate_beam_immune_frozen_and_overhang_descent() -> None:
    # 1. Far-side blue Wave gate (0xC:0x47 across 0xC:0x10, Pink Brinstar Wave Gate 0xA130):
    #    - Below diagonal ray -> Space Jump climbs up (does NOT get wiped by #4e!).
    #    - Aligned on diagonal ray in spin jump -> breaks spin cleanly with R alone (no X!).
    #    - Aligned on diagonal ray in aiming pose -> fires R + X toward the switch!
    clip = np.zeros((12, 12), dtype=np.uint8)
    bts = np.zeros((12, 12), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[11, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 11] = 0x8
    clip[3, 6] = 0x8
    clip[8:11, 6:9] = 0x8
    clip[4:8, 6] = 0xC
    bts[4:8, 6] = 0x10
    clip[3, 7] = 0xC
    bts[3, 7] = 0x47  # right-facing blue switch at (7,3) -> center (120, 56)
    caps_w = pathfind.InventoryCaps(space_jump=True, wave=True)
    field_w = rnav.build_live_nav_field(
        clip, bts, caps_w, (10 * 16 + 8, 7 * 16 + 8), goal_kind="door"
    )
    # 1a. Below ray (sx=91, sy=120 -> dx_sw=29, beam_y=(120-26)-0.75*15=82.75 > 56+7):
    #     must climb in Space Jump (A=1 at vy=1) instead of #4e clearing A!
    wram_lo = _make_corridor_wram(
        width=12, height=12, samus_x=91, samus_y=120,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    wram_lo[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_lo, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_lo, ram.ADDR_VELOCITY_Y, 1)
    wram_lo[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    st_lo = ram.parse_state(wram_lo)
    out_lo = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_lo, caps_w,
        dir_x=0.9, dir_y=-0.1, target_px=(10 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(prev_a_held=False), field=field_w,
    )
    assert out_lo[BTN["A"]] == 1 and out_lo[BTN["R"]] == 0

    # 1b. Aligned on ray (sx=91, sy=94 -> beam_y=(94-26)-11.25=56.75 vs sw_y=56) in spin jump:
    #     must break spin with R=1, X=0 (avoiding Plasma 17f cooldown waste!).
    _put_u16(wram_lo, ram.ADDR_SAMUS_Y, 94)
    st_spin = ram.parse_state(wram_lo)
    out_spin = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_spin, caps_w,
        dir_x=0.9, dir_y=-0.1, target_px=(10 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_w,
    )
    assert out_spin[BTN["R"]] == 1 and out_spin[BTN["X"]] == 0 and out_spin[BTN["A"]] == 0

    # 1c. Same aligned position after spin broken (normal fall mtype=6): fires R=1, X=1!
    wram_lo[ram.ADDR_MOVEMENT_TYPE] = 6
    st_aim = ram.parse_state(wram_lo)
    out_aim = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_aim, caps_w,
        dir_x=0.9, dir_y=-0.1, target_px=(10 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_w,
    )
    assert out_aim[BTN["R"]] == 1 and out_aim[BTN["X"]] == 1 and out_aim[BTN["Right"]] == 1

    # 2. Beam-immune frozen obstacles (Wrecked Ship Work Robot 0xEB3F, Rippers, Metroids)
    #    are listed in _BEAM_IMMUNE_FROZEN_IDS, and enemy_ahead_hop hops over frozen
    #    obstacles (A=1 at vy=1) when frozen_blocking_ahead is inactive.
    assert 0xEB3F in rnav._BEAM_IMMUNE_FROZEN_IDS
    wram_fz = _make_corridor_wram(
        width=16, height=12, samus_x=80, samus_y=120,
        collected_items=ram.SPACE_JUMP_MASK,
    )
    for x in range(1, 15):
        for y in range(1, 10):
            _set_clip(wram_fz, 16, x, y, 0x0)
    wram_fz[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_fz, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_fz, ram.ADDR_VELOCITY_Y, 1)
    st_fz = ram.parse_state(wram_fz)
    caps_fz = pathfind.inventory_caps_from_state(st_fz)
    cd_fz = ram.read_room_clipdata(_SimEnv(wram_fz))
    field_fz = rnav.build_live_nav_field(
        cd_fz.clip, cd_fz.bts, caps_fz, (14 * 16, 120), goal_kind="door"
    )
    out_fz = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_fz, caps_fz,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16, 120), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(prev_a_held=False),
        field=field_fz, enemy_rel_px=None, frozen_enemy_rel_px=(52.0, 8.0),
    )
    assert out_fz[BTN["A"]] == 1 and out_fz[BTN["X"]] == 0

    # 3. Overhang descent under 1-tile stalactite lip (East Cactus Alley 0xDA2B):
    #    when Samus's head still clips (ax, by-1) and the passage below (ax, by) is
    #    strictly shorter than above, overhang_ahead stays True even at dir_y=-0.06
    #    so Space Jump does NOT fire at vy=1 and bounce endlessly into the lip!
    clip_ov = np.zeros((12, 12), dtype=np.uint8)
    clip_ov[0, :] = 0x8
    clip_ov[11, :] = 0x8
    clip_ov[:, 0] = 0x8
    clip_ov[:, 11] = 0x8
    clip_ov[2:7, 4:6] = 0x8  # pillar with 1-tile overhang lip at (6, 6); passage below at y=7..10
    clip_ov[6, 6] = 0x8
    caps_ov = pathfind.InventoryCaps(space_jump=True, gravity=True)
    field_ov = rnav.build_live_nav_field(
        clip_ov, None, caps_ov, (1 * 16 + 8, 3 * 16 + 8), goal_kind="door"
    )
    wram_ov = _make_corridor_wram(
        width=12, height=12, samus_x=7 * 16 + 5, samus_y=7 * 16,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK,
    )
    wram_ov[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_ov, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_ov, ram.ADDR_VELOCITY_Y, 1)
    st_ov = ram.parse_state(wram_ov)
    out_ov = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_ov, caps_ov,
        dir_x=-1.0, dir_y=-0.06, target_px=(1 * 16 + 8, 3 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(prev_a_held=False), field=field_ov,
    )
    assert out_ov[BTN["A"]] == 0 and out_ov[BTN["Left"]] == 1


def test_wave11_wasteland_shaft_ws_pb_and_hidden_item_overlays() -> None:
    # 1. Morphed PB-only (NO Bombs) under a 2-tile ceiling over a 0xC shot block
    #    (Wrecked Ship Main Shaft 0xCAF6 -> n7): uses Power Bomb instead of trying to unmorph.
    wram_pb = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=5 * 16 + 8,
        collected_items=ram.MORPH_BALL_MASK | ram.GRAVITY_MASK,
        pbs=5, selected_item=3,  # Power Bomb already selected
    )
    for y in range(1, 11):
        for x in range(1, 15):
            _set_clip(wram_pb, 16, x, y, 0x0)
    # 2-tile ceiling at y=3 above (8,5) so Samus cannot stand up (y=4..5 is 2 tiles tall)
    for x in range(6, 11):
        _set_clip(wram_pb, 16, x, 3, 0x8)
        _set_clip(wram_pb, 16, x, 6, 0x8)
    _set_clip(wram_pb, 16, 8, 6, 0xC, bts=0x04)  # shot block directly below morphed Samus
    wram_pb[ram.ADDR_MOVEMENT_TYPE] = 0x04  # morphed
    st_pb = ram.parse_state(wram_pb)
    caps_pb = pathfind.inventory_caps_from_state(st_pb)
    assert not caps_pb.bombs and caps_pb.power_bombs
    cd_pb = ram.read_room_clipdata(_SimEnv(wram_pb))
    field_pb = rnav.build_live_nav_field(
        cd_pb.clip, cd_pb.bts, caps_pb, (8 * 16 + 8, 9 * 16 + 8), goal_kind="door",
    )
    ov_pb = rnav._OverlayState(initial_pbs=5)
    out_pb = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_pb, caps_pb,
        dir_x=0.0, dir_y=1.0, target_px=(8 * 16 + 8, 9 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=ov_pb, field=field_pb,
    )
    assert out_pb[BTN["X"]] == 1 and out_pb[BTN["Up"]] == 0
    assert ov_pb.pb_wait_frames >= 120

    # 2. Hidden item 0xB:0x45 directly underfoot (Wasteland 0xB5D5 n3):
    #    standing on top of the hidden-item block hops (A=1), then shoots down (Down+X) while airborne.
    wram_hi = _make_corridor_wram(
        width=16, height=12, samus_x=7 * 16 + 8, samus_y=7 * 16 + 4,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK,
    )
    for y in range(1, 10):
        for x in range(1, 15):
            _set_clip(wram_hi, 16, x, y, 0x0)
    _set_clip(wram_hi, 16, 7, 8, 0xB, bts=0x45)
    _set_clip(wram_hi, 16, 7, 9, 0x8)
    st_hi = ram.parse_state(wram_hi)
    caps_hi = pathfind.inventory_caps_from_state(st_hi)
    cd_hi = ram.read_room_clipdata(_SimEnv(wram_hi))
    field_hi = rnav.build_live_nav_field(
        cd_hi.clip, cd_hi.bts, caps_hi, (7 * 16 + 8, 8 * 16 + 8), goal_kind="item",
    )
    out_hi_g = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_hi, caps_hi,
        dir_x=0.0, dir_y=0.1, target_px=(7 * 16 + 8, 8 * 16 + 8), goal_kind="item",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_hi,
    )
    assert out_hi_g[BTN["A"]] == 1 and out_hi_g[BTN["Down"]] == 0
    _put_u16(wram_hi, ram.ADDR_VERTICAL_DIRECTION, 1)  # airborne after hop
    wram_hi[ram.ADDR_MOVEMENT_TYPE] = 2
    st_hi_air = ram.parse_state(wram_hi)
    out_hi_air = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_hi_air, caps_hi,
        dir_x=0.0, dir_y=0.1, target_px=(7 * 16 + 8, 8 * 16 + 8), goal_kind="item",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_hi,
    )
    assert out_hi_air[BTN["Down"]] == 1 and out_hi_air[BTN["X"]] == 1

    # 3. 2-tile spike-lined vertical shaft pinch + solid shaft piston (Wasteland 0xB5D5):
    #    a) Airborne descent off-center (x=135 vs seam x=128) nudges gently toward seam with B=0.
    #    b) Riding down on a shaft piston next to an open non-spike alcove steps onto the alcove
    #       (ov.piston_wait=True), and while grounded in the alcove waits until piston rises above sy-44.
    clip_sp = np.full((16, 16), 0x8, dtype=np.uint8)
    clip_sp[2:14, 7:9] = 0x0   # 2-tile shaft at x=7..8 (seam at x=8*16=128)
    clip_sp[3:12, 6] = 0xA     # left spike wall
    clip_sp[3:12, 9] = 0xA     # right spike wall
    clip_sp[6:9, 9:12] = 0x0   # safe right alcove at y=6..8 with solid floor at y=9
    clip_sp[9, 9:12] = 0x8
    caps_sp = pathfind.InventoryCaps(space_jump=True, gravity=True, varia=True, screw_attack=True)
    field_sp = rnav.build_live_nav_field(
        clip_sp, None, caps_sp, (7 * 16 + 8, 13 * 16 + 8), goal_kind="door", allow_spikes=True,
    )
    # 3a: Airborne descent off-center right (x=135, y=4*16=64) -> gentle Left, B=0.
    wram_sp = _make_corridor_wram(
        width=16, height=16, samus_x=135, samus_y=64,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK | ram.VARIA_MASK | ram.SCREW_ATTACK_MASK,
    )
    wram_sp[ram.ADDR_MOVEMENT_TYPE] = 2  # falling
    _put_u16(wram_sp, ram.ADDR_VERTICAL_DIRECTION, 2)
    st_sp_air = ram.parse_state(wram_sp)
    out_sp_air = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_sp_air, caps_sp,
        dir_x=0.0, dir_y=1.0, target_px=(7 * 16 + 8, 13 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_sp,
    )
    assert out_sp_air[BTN["Left"]] == 1 and out_sp_air[BTN["B"]] == 0

    # 3b: Riding piston (p_ey=154) right at alcove mouth (sy=122, sx=128) -> steps Right into alcove!
    _put_u16(wram_sp, ram.ADDR_SAMUS_X, 128)
    _put_u16(wram_sp, ram.ADDR_SAMUS_Y, 122)
    _put_u16(wram_sp, ram.ADDR_VERTICAL_DIRECTION, 0)
    wram_sp[ram.ADDR_MOVEMENT_TYPE] = 0
    st_sp_ride = ram.parse_state(wram_sp)
    ov_sp = rnav._OverlayState()
    out_sp_step = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_sp_ride, caps_sp,
        dir_x=0.0, dir_y=1.0, target_px=(7 * 16 + 8, 13 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_sp, field=field_sp,
        shaft_piston_px=(128, 154),
    )
    assert out_sp_step[BTN["Right"]] == 1 and ov_sp.piston_wait is True

    # 3c: Standing safely in right alcove (sx=156, sy=122) while piston rises (p_ey=100 >= 122-44=78):
    #     waits calmly (suppressing Left=1 -> Left=0, Right=0, A=0) until piston clears sy-44!
    _put_u16(wram_sp, ram.ADDR_SAMUS_X, 156)
    st_sp_alc = ram.parse_state(wram_sp)
    act_want_left = np.zeros(N_BUTTONS, dtype=np.int8)
    act_want_left[BTN["Left"]] = 1
    out_sp_wait = rnav._apply_overlays(
        act_want_left.copy(), st_sp_alc, caps_sp,
        dir_x=-0.6, dir_y=0.8, target_px=(7 * 16 + 8, 13 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_sp, field=field_sp,
        shaft_piston_px=(128, 100),
    )
    assert out_sp_wait[BTN["Left"]] == 0 and out_sp_wait[BTN["Right"]] == 0 and out_sp_wait[BTN["A"]] == 0
    assert ov_sp.piston_wait is True

    # 3d: Once piston has risen safely above head (p_ey=70 < 122-44=78), piston_wait clears
    #     and Samus walks Left back into the shaft!
    out_sp_go = rnav._apply_overlays(
        act_want_left.copy(), st_sp_alc, caps_sp,
        dir_x=-0.6, dir_y=0.8, target_px=(7 * 16 + 8, 13 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=ov_sp, field=field_sp,
        shaft_piston_px=(128, 70),
    )
    assert ov_sp.piston_wait is False and out_sp_go[BTN["Left"]] == 1


def test_wave12_shin_shot_ahead_crouch_and_fire() -> None:
    # Floor/shin-level 0xC shot block at (9, 5) with (9, 4) already cleared (Botwoon Hallway (15,5) pattern).
    wram = _make_corridor_wram(
        width=16, height=12, samus_x=8 * 16 + 8, samus_y=4 * 16 + 11,
        collected_items=ram.GRAVITY_MASK | ram.SPEED_BOOSTER_MASK,
    )
    for y in range(2, 6):
        for x in range(1, 15):
            _set_clip(wram, 16, x, y, 0x0)
    for x in range(1, 15):
        _set_clip(wram, 16, x, 6, 0x8)
    _set_clip(wram, 16, 9, 5, 0xC, bts=0x04)  # shin-level shot block ahead
    st_stand = ram.parse_state(wram)
    caps = pathfind.inventory_caps_from_state(st_stand)
    cd = ram.read_room_clipdata(_SimEnv(wram))
    field = rnav.build_live_nav_field(
        cd.clip, cd.bts, caps, (13 * 16 + 8, 5 * 16), goal_kind="region",
    )

    # 1. Standing at (8, 4) facing right: crouches (Down=1, X=0, Right=0) instead of shooting over (9, 5).
    out_crouch = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_stand, caps,
        dir_x=1.0, dir_y=0.0, target_px=(13 * 16 + 8, 5 * 16), goal_kind="region",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_crouch[BTN["Down"]] == 1 and out_crouch[BTN["X"]] == 0 and out_crouch[BTN["Right"]] == 0

    # 2. Once crouched (pose=0x27, sy=86 -> by=5), stays crouched (Down=0) and fires X=1!
    _put_u16(wram, ram.ADDR_SAMUS_Y, 5 * 16 + 6)
    wram[ram.ADDR_MOVEMENT_TYPE] = 5  # crouched
    _put_u16(wram, ram.ADDR_SAMUS_POSE, 0x27)
    st_crouch = ram.parse_state(wram)
    out_fire = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_crouch, caps,
        dir_x=1.0, dir_y=0.0, target_px=(13 * 16 + 8, 5 * 16), goal_kind="region",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=pathfind._REQ_SHOOT, step_idx=0, ov=rnav._OverlayState(), field=field,
    )
    assert out_fire[BTN["Down"]] == 0 and out_fire[BTN["X"]] == 1 and out_fire[BTN["Right"]] == 0


def test_wave13_oum_bait_sample_wall_guard_chimney_deadband_and_volcano_drop() -> None:
    # 1. _sample_tile_dist must NEVER jump across a solid wall from an open traversable
    #    disconnected tile to sample a reachable tile on the far side.
    clip_w = np.full((8, 12), 0x8, dtype=np.uint8)
    clip_w[3:6, 2:5] = 0x0   # isolated left pocket (x=2..4)
    clip_w[3:6, 6:10] = 0x0  # reachable right room (x=6..9); solid wall at x=5!
    caps_w = pathfind.InventoryCaps(morph=True, gravity=True)
    field_w = rnav.build_live_nav_field(
        clip_w, None, caps_w, (9 * 16 + 8, 5 * 16 + 8), goal_kind="door",
    )
    d_disc, bx_d, by_d = rnav._sample_tile_dist(field_w, 4 * 16 + 8, 5 * 16 - 4, morphed=True)
    assert not np.isfinite(d_disc) and (bx_d, by_d) == (4, 5)

    # 2. _mask_solid_obstacle_enemies skips Oum (0xD37F) so roaming Oums never seal corridors.
    wram_o = _make_corridor_wram(
        width=16, height=12, samus_x=4 * 16 + 8, samus_y=6 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.GRAVITY_MASK,
    )
    for y in range(4, 7):
        for x in range(1, 15):
            _set_clip(wram_o, 16, x, y, 0x0)
    for x in range(1, 15):
        _set_clip(wram_o, 16, x, 3, 0x8)
        _set_clip(wram_o, 16, x, 7, 0x8)
    _set_clip(wram_o, 16, 3, 7, 0x0)  # 1-tile drop pit at x=3 behind Samus
    _set_clip(wram_o, 16, 3, 8, 0x0)
    _set_clip(wram_o, 16, 3, 9, 0x0)
    _set_clip(wram_o, 16, 3, 10, 0x8)
    # Place live Oum (0xD37F, props=0xA800, hp=300, rad=16x16) at x=9*16, y=6*16
    eb = 0x0F78
    _put_u16(wram_o, eb, 0xD37F)
    _put_u16(wram_o, eb + 0x02, 9 * 16)
    _put_u16(wram_o, eb + 0x06, 6 * 16)
    _put_u16(wram_o, eb + 0x0A, 16)
    _put_u16(wram_o, eb + 0x0C, 16)
    _put_u16(wram_o, eb + 0x0E, 0xA800)
    _put_u16(wram_o, eb + 0x14, 300)
    env_o = _SimEnv(wram_o)
    cd_o = ram.read_room_clipdata(env_o)
    masked_o = rnav._mask_solid_obstacle_enemies(env_o, cd_o.clip, cd_o.bts)
    assert masked_o is cd_o.clip

    # 3. Oum (#1d) bait-and-retreat state machine:
    #    a) Stationary Oum 40px ahead -> gentle walk Right (A=0, B=0, X=0).
    #    b) Rolling Oum moving Left (vx=-1) -> enters phase=1 and retreats Left to pit x=3*16+8=56.
    #    c) Safely below corridor (sy >= oum_y + 36) -> waits idle until Oum bounces past pit+28.
    #    d) Trailing an Oum rolling away (vx=+1) within 44px -> holds still (never rear-ends!).
    st_o = ram.parse_state(wram_o)
    caps_o = pathfind.inventory_caps_from_state(st_o)
    field_o = rnav.build_live_nav_field(
        cd_o.clip, cd_o.bts, caps_o, (14 * 16 + 8, 6 * 16), goal_kind="door",
    )
    ov_o = rnav._OverlayState()
    _put_u16(wram_o, ram.ADDR_SAMUS_X, 9 * 16 - 40)
    st_o_app = ram.parse_state(wram_o)
    out_app = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_o_app, caps_o,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 6 * 16), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_o, field=field_o,
        oum_enemies=((0, 9 * 16, 6 * 16, 0),),
    )
    assert out_app[BTN["Right"]] == 1 and out_app[BTN["A"]] == 0 and out_app[BTN["B"]] == 0 and ov_o.oum_bait_phase == 0

    out_ret = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_o_app, caps_o,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 6 * 16), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=ov_o, field=field_o,
        oum_enemies=((0, 9 * 16 - 1, 6 * 16, -1),),
    )
    assert ov_o.oum_bait_phase == 1 and ov_o.oum_pit_x == 3 * 16 + 8
    assert out_ret[BTN["Left"]] == 1 and out_ret[BTN["B"]] == 1 and out_ret[BTN["A"]] == 0

    _put_u16(wram_o, ram.ADDR_SAMUS_X, 3 * 16 + 8)
    _put_u16(wram_o, ram.ADDR_SAMUS_Y, 6 * 16 + 40)
    st_o_pit = ram.parse_state(wram_o)
    out_wait = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_o_pit, caps_o,
        dir_x=0.0, dir_y=-1.0, target_px=(14 * 16 + 8, 6 * 16), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=2, ov=ov_o, field=field_o,
        oum_enemies=((0, 4 * 16, 6 * 16, -1),),
    )
    assert int(out_wait.sum()) == 0 and ov_o.oum_bait_phase == 1

    # Once Oum bounces Right past pit_x + 28 (56 + 28 = 84), bait phase clears.
    rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_o_pit, caps_o,
        dir_x=0.0, dir_y=-1.0, target_px=(14 * 16 + 8, 6 * 16), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=3, ov=ov_o, field=field_o,
        oum_enemies=((0, 3 * 16 + 8 + 32, 6 * 16, 1),),
    )
    assert ov_o.oum_bait_phase == 0

    # Trailing a rolling Oum within 44px holds still (all buttons 0).
    out_trail = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_o_app, caps_o,
        dir_x=1.0, dir_y=0.0, target_px=(14 * 16 + 8, 6 * 16), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=4, ov=ov_o, field=field_o,
        oum_enemies=((0, (9 * 16 - 40) + 30, 6 * 16, 1),),
    )
    assert int(out_trail.sum()) == 0

    # 4. chimney_climb open-left deadband: morphed at sx = cx + 3 with open left tunnel
    #    and solid right wall holds still (Left=0) and lays IBJ bomb instead of rolling back out!
    clip_ch = np.full((10, 10), 0x8, dtype=np.uint8)
    clip_ch[2:8, 5] = 0x0      # 1-tile chimney at x=5
    clip_ch[7, 2:5] = 0x0      # open left morph tunnel at y=7
    clip_ch[2:4, 6:9] = 0x0    # upper exit corridor
    wram_ch = _make_corridor_wram(
        width=10, height=10, samus_x=5 * 16 + 11, samus_y=7 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.GRAVITY_MASK,
    )
    wram_ch[ram.ADDR_MOVEMENT_TYPE] = 4  # morphed
    st_ch = ram.parse_state(wram_ch)
    caps_ch = pathfind.inventory_caps_from_state(st_ch)
    field_ch = rnav.build_live_nav_field(
        clip_ch, None, caps_ch, (8 * 16 + 8, 3 * 16 + 8), goal_kind="door",
    )
    out_ch = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_ch, caps_ch,
        dir_x=-0.04, dir_y=-1.0, target_px=(8 * 16 + 8, 3 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_ch,
    )
    assert out_ch[BTN["Left"]] == 0 and out_ch[BTN["Right"]] == 0 and out_ch[BTN["X"]] == 1

    # 5. Volcano Room grounded drop-lip seam & airborne drop_into_door:
    #    a) Grounded at drop lip with dir_y=0.97 and distant Screw enemy (-96, -3) suppresses
    #       screw_enemy_near so #2c steers off the lip (A=0) instead of turnaround ping-pong!
    #    b) Airborne in spin jump 30px above side exit door suppresses Space Jump A=1!
    clip_v = np.zeros((12, 12), dtype=np.uint8)
    clip_v[0, :] = 0x8
    clip_v[-1, :] = 0x8
    clip_v[:, 0] = 0x8
    clip_v[:, -1] = 0x8
    clip_v[6, 1:5] = 0x8  # left ledge at x=1..4; open drop at x=5!
    wram_v = _make_corridor_wram(
        width=12, height=12, samus_x=5 * 16, samus_y=4 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK | ram.GRAVITY_MASK,
    )
    wram_v[ram.ADDR_MOVEMENT_TYPE] = 14  # turnaround on tile seam
    wram_v[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    st_v = ram.parse_state(wram_v)
    caps_v = pathfind.inventory_caps_from_state(st_v)
    field_v = rnav.build_live_nav_field(
        clip_v, None, caps_v, (1 * 16 + 8, 9 * 16 + 8), goal_kind="door",
    )
    out_v_lip = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_v, caps_v,
        dir_x=-0.24, dir_y=0.97, target_px=(1 * 16 + 8, 9 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_v,
        enemy_rel_px=(-96.0, -3.0),
    )
    assert out_v_lip[BTN["A"]] == 0 and out_v_lip[BTN["Right"]] == 1

    # 5b: Airborne spin jump hovering 30px above exit door (target=(24, 152), samus=(52, 122)):
    _put_u16(wram_v, ram.ADDR_SAMUS_X, 52)
    _put_u16(wram_v, ram.ADDR_SAMUS_Y, 122)
    wram_v[ram.ADDR_MOVEMENT_TYPE] = 3
    _put_u16(wram_v, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram_v, ram.ADDR_VELOCITY_Y, 1)
    st_v_air = ram.parse_state(wram_v)
    raw_a = np.zeros(N_BUTTONS, dtype=np.int8)
    raw_a[BTN["A"]] = 1
    out_v_air = rnav._apply_overlays(
        raw_a.copy(), st_v_air, caps_v,
        dir_x=-0.70, dir_y=0.71, target_px=(24, 152), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=rnav._OverlayState(), field=field_v,
        enemy_rel_px=(30.0, 68.0),
    )
    assert out_v_air[BTN["A"]] == 0


def test_wave14_wasteland_upward_piston_pd_centering_and_vertical_overhang_guard() -> None:
    # 2-tile spike-lined piston shaft (x=7..8, seam at x=8*16=128) with alternating alcoves:
    # right alcove at y=6..8, left spike wall at x=6 (y=6..8), right spike wall at x=9 (y=10..12).
    clip_w = np.full((16, 16), 0x8, dtype=np.uint8)
    clip_w[2:14, 7:9] = 0x0   # 2-tile shaft at x=7..8
    clip_w[6:9, 6] = 0xA      # left spikes
    clip_w[6:9, 9:12] = 0x0   # right safe alcove (floor at y=9)
    clip_w[9, 9:12] = 0x8
    clip_w[10:13, 9] = 0xA    # right spikes below
    clip_w[10:13, 4:7] = 0x0  # left safe alcove (floor at y=13)
    clip_w[13, 4:7] = 0x8
    caps_w = pathfind.InventoryCaps(space_jump=True, gravity=True, varia=True, screw_attack=True)
    field_w = rnav.build_live_nav_field(
        clip_w, None, caps_w, (7 * 16 + 8, 2 * 16 + 8), goal_kind="door", allow_spikes=True,
    )

    # 1. Climbing UP (dir_y=-0.99) while airborne beside an alcove roof (y=10, bx=7, dir_x=-0.09):
    #    must NOT trigger overhang_ahead controlled descent (A=1 preserved!) and predictive PD
    #    centering brakes rightward momentum (prev_x=125 -> sx=127 -> sx_pred=133 > 131 -> Left=1, B=0).
    wram = _make_corridor_wram(
        width=16, height=16, samus_x=127, samus_y=10 * 16 + 8,
        collected_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK | ram.VARIA_MASK | ram.SCREW_ATTACK_MASK,
    )
    wram[ram.ADDR_MOVEMENT_TYPE] = 3  # spin jump
    _put_u16(wram, ram.ADDR_VERTICAL_DIRECTION, 2)
    _put_u16(wram, ram.ADDR_VELOCITY_Y, 1)
    st_up = ram.parse_state(wram)
    ov_up = rnav._OverlayState(prev_samus_x=125)
    out_up = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_up, caps_w,
        dir_x=-0.09, dir_y=-0.99, target_px=(7 * 16 + 8, 2 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_up, field=field_w,
    )
    assert out_up[BTN["A"]] == 1  # full climb, not cut by overhang_ahead!
    assert out_up[BTN["Left"]] == 1 and out_up[BTN["B"]] == 0  # PD brake before right wall!

    # 2. Climbing UP with piston directly overhead (p_ey = sy - 36) while airborne beside the
    #    left safe alcove (y=10..12): releases A and steers Left into the alcove (piston_wait=True).
    ov_p = rnav._OverlayState(prev_samus_x=128)
    _put_u16(wram, ram.ADDR_SAMUS_X, 128)
    st_p = ram.parse_state(wram)
    out_p = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_p, caps_w,
        dir_x=0.0, dir_y=-1.0, target_px=(7 * 16 + 8, 2 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=ov_p, field=field_w,
        shaft_piston_px=(128, 10 * 16 + 8 - 36),
    )
    assert ov_p.piston_wait is True and out_p[BTN["A"]] == 0 and out_p[BTN["Left"]] == 1

    # 3. Piston directly BELOW Samus inside shaft (p_ey = sy + 20) does NOT set piston_wait!
    out_below = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_p, caps_w,
        dir_x=0.0, dir_y=-1.0, target_px=(7 * 16 + 8, 2 * 16 + 8), goal_kind="door",
        lock_color="blue", is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=2, ov=ov_p, field=field_w,
        shaft_piston_px=(128, 10 * 16 + 8 + 20),
    )
    assert ov_p.piston_wait is False and out_below[BTN["A"]] == 1


def test_wave15_lshape_doors_pedestal_quicksand_pistons_morph_unstuck_and_farm_meta() -> None:
    from super_metroid.maprando import skills

    # 1. Interior L-shaped exterior 0x9 door backed by 0x8 (e.g. Parlor (16,38)) is excluded
    #    from traversable, while true intra-room scroll doors (open on both sides) stay traversable.
    clip_d = np.zeros((16, 24), dtype=np.uint8)
    bts_d = np.zeros((16, 24), dtype=np.uint8)
    clip_d[0, :] = 0x8
    clip_d[-1, :] = 0x8
    clip_d[:, 0] = 0x8
    clip_d[:, -1] = 0x8
    # Interior L-shape screen-edge exterior door at x=8, y=4..7 backed by solid 0x8 on x=7
    clip_d[4:8, 7] = 0x8
    clip_d[4:8, 8] = 0x9
    clip_d[4:8, 9] = 0xC
    bts_d[4:8, 9] = 0x41
    # Intra-room scroll door at x=16, y=4..7 (open on both x=15 and x=17)
    clip_d[4:8, 16] = 0x9
    # Target door on right perimeter x=23, y=4..7
    clip_d[4:8, 23] = 0x9
    field_d = rnav.build_live_nav_field(
        clip_d, bts_d, pathfind.InventoryCaps(), (23 * 16 + 8, 5 * 16 + 8), goal_kind="door",
    )
    assert not bool(field_d.traversable[5, 8])  # L-shaped exterior door blocked
    assert not bool(field_d.traversable[5, 9])  # adjacent non-target door cap blocked
    assert bool(field_d.traversable[5, 16])     # intra-room scroll door preserved

    # 2. crumble_mask marks real 0xB:0x00..0x07 crumble tiles but excludes 0xB:0x45 item pedestals!
    clip_c = np.zeros((10, 12), dtype=np.uint8)
    bts_c = np.zeros((10, 12), dtype=np.uint8)
    clip_c[0, :] = 0x8
    clip_c[-1, :] = 0x8
    clip_c[:, 0] = 0x8
    clip_c[:, -1] = 0x8
    clip_c[7, 4] = 0xB
    bts_c[7, 4] = 0x00  # real crumble block
    clip_c[7, 6] = 0xB
    bts_c[7, 6] = 0x45  # solid PLM item pedestal (Early Supers)
    field_c = rnav.build_live_nav_field(
        clip_c, bts_c, pathfind.InventoryCaps(), (10 * 16 + 8, 6 * 16 + 8), goal_kind="door",
    )
    assert field_c.crumble_mask is not None
    assert bool(field_c.crumble_mask[7, 4])
    assert not bool(field_c.crumble_mask[7, 6])

    # 3. Horizontal crushing piston (#2b3): sprints cleanly under overhead piston (A=0, B=1)
    #    and waits safely outside crush zone without backing onto 0xA floor spikes.
    clip_p = np.zeros((12, 20), dtype=np.uint8)
    clip_p[0, :] = 0x8
    clip_p[9:, :] = 0x8
    clip_p[:, 0] = 0x8
    clip_p[:, -1] = 0x8
    clip_p[9, 13] = 0xA  # floor spike directly behind Samus when heading left
    wram_p = _make_corridor_wram(width=20, height=12, samus_x=12 * 16 + 4, samus_y=8 * 16 + 0)
    st_p = ram.parse_state(wram_p)
    caps_p = pathfind.InventoryCaps(morph=True, bombs=True)
    field_p = rnav.build_live_nav_field(
        clip_p, None, caps_p, (1 * 16 + 8, 8 * 16 + 8), goal_kind="door", allow_spikes=True,
    )
    ov_p = rnav._OverlayState()
    # Overhead piston (hp_ahead=0): sprint left with A=0, B=1
    out_under = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_p, caps_p,
        dir_x=-1.0, dir_y=0.0, target_px=(1 * 16 + 8, 8 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_p, field=field_p,
        shaft_piston_px=(12 * 16 + 4, 8 * 16 - 40),
    )
    assert ov_p.piston_wait is False and out_under[BTN["A"]] == 0 and out_under[BTN["Left"]] == 1 and out_under[BTN["B"]] == 1
    # Piston 34px ahead descending (hp_ahead=34 < 40) with spike at col 13 behind: wait in place (no Right step onto spike!)
    out_wait = rnav._apply_overlays(
        np.ones(N_BUTTONS, dtype=np.int8), st_p, caps_p,
        dir_x=-1.0, dir_y=0.0, target_px=(1 * 16 + 8, 8 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=ov_p, field=field_p,
        shaft_piston_px=(12 * 16 + 4 - 34, 8 * 16 - 30),
    )
    assert ov_p.piston_wait is True and out_wait[BTN["A"]] == 0 and out_wait[BTN["Right"]] == 0 and out_wait[BTN["Left"]] == 0

    # 4. Morphed slope-corner bomb-hop (morph_unstuck_ticks): holds morphed and drops bomb without unmorphing.
    clip_m = np.zeros((10, 14), dtype=np.uint8)
    clip_m[0, :] = 0x8
    clip_m[8:, :] = 0x8
    clip_m[:, 0] = 0x8
    clip_m[:, -1] = 0x8
    clip_m[7, 5] = 0x1  # slope lip ahead
    wram_m = _make_corridor_wram(
        width=14, height=10, samus_x=6 * 16 + 4, samus_y=7 * 16 + 9,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram_m[ram.ADDR_MOVEMENT_TYPE] = 4
    _put_u16(wram_m, ram.ADDR_SAMUS_POSE, 0x1E)
    st_m = ram.parse_state(wram_m)
    caps_m = pathfind.inventory_caps_from_state(st_m)
    field_m = rnav.build_live_nav_field(clip_m, None, caps_m, (1 * 16 + 8, 7 * 16 + 8), goal_kind="door")
    ov_m = rnav._OverlayState(prev_samus_x=6 * 16 + 4, gnd_still_frames=12)
    out_m = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_m, caps_m,
        dir_x=-1.0, dir_y=0.0, target_px=(1 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_m, field=field_m,
    )
    assert ov_m.morph_unstuck_ticks == 68
    assert out_m[BTN["Up"]] == 0 and out_m[BTN["Left"]] == 1 and out_m[BTN["X"]] == 1

    # 5. skills ROM enemy drop/vulnerability helpers (pure unit checks, no ROM required).
    assert skills._read_rom_enemy_meta(None, 0xF193) is None
    assert skills._read_rom_enemy_meta("/nonexistent/rom.sfc", 0xF193) is None
    assert skills._enemy_drop_weight((1, 100, 0, 0, 0, 154), "PowerBomb") == 154
    assert skills._enemy_drop_weight((80, 30, 70, 70, 5, 0), "PowerBomb") == 0
    assert skills._enemy_drop_weight((20, 65, 30, 0, 120, 20), "Energy") == 85
    assert skills._enemy_drop_weight((20, 65, 30, 0, 120, 20), "Super") == 120
    # Kago (0xE7FF) is custom-beam-farmable even when $B4 vuln[0]==0
    kago_vuln = tuple(2 if i == 15 else 0 for i in range(22))
    assert skills._enemy_beam_vuln(kago_vuln, 0, 0xE7FF) is True
    # Metallic Zoomer (0xDD3F): immune to plain Power Beam, vulnerable to Plasma (bit 3) and Bombs (idx 14)
    mzoom_vuln = tuple(2 if i in (8, 9, 10, 11, 14, 15, 18) else 0 for i in range(22))
    assert skills._enemy_beam_vuln(mzoom_vuln, 0, 0xDD3F) is False
    assert skills._enemy_beam_vuln(mzoom_vuln, 0x0008, 0xDD3F) is True
    assert skills._enemy_bomb_vuln(mzoom_vuln, ram.MORPH_BALL_MASK | ram.BOMBS_MASK) is True
    assert skills._enemy_bomb_vuln(mzoom_vuln, ram.MORPH_BALL_MASK) is False


def test_wave17_wall_pinned_crumble_hop_overhang_edge_and_narrow_ledge_turn() -> None:
    """Wave 17 movement guards: wall-pinned crumble-step hop (Early Supers),
    leading-hitbox overhang_edge backup (GauntletEnt/CrateriaPB), and 1-frame
    turn guard on narrow wall-side ledges (Big Pink)."""
    # 1. Wall-pinned against a raised crumble block (by+1=7) while by=6 is air:
    #    crumble-bridge sprint must NOT clear A=0; 1-tile pedestal hop must press A=1!
    clip = np.zeros((12, 12), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[8, 5:] = 0x8
    clip[7, 4] = 0xB  # crumble block at foot/leg row (by+1)
    clip[2:12, 3] = 0x8
    bts = np.zeros_like(clip)
    wram_pin = _make_corridor_wram(
        width=12, height=12, samus_x=5 * 16 + 5, samus_y=6 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram_pin[ram.ADDR_MOVEMENT_TYPE] = rnav._WALL_PINNED_MTYPE
    wram_pin[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    _put_u16(wram_pin, ram.ADDR_SAMUS_POSE, 0x8A)
    st_pin = ram.parse_state(wram_pin)
    caps_early = pathfind.inventory_caps_from_state(st_pin)
    field = rnav.build_live_nav_field(clip, bts, caps_early, (4 * 16 + 8, 10 * 16 + 8))
    ov_pin = rnav._OverlayState(gnd_still_frames=14)
    out_pin = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_pin, caps_early,
        dir_x=-0.65, dir_y=-0.75, target_px=(4 * 16 + 8, 10 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_pin, field=field,
    )
    assert out_pin[BTN["A"]] == 1 and out_pin[BTN["Left"]] == 1

    # 2. Leading-hitbox overhang_edge near acid: at x=6*16+1 (left edge x-8 in tile 5 air!),
    #    overhang_edge must keep steering RIGHT onto solid floor instead of turning back left.
    clip_g = np.zeros((16, 16), dtype=np.uint8)
    clip_g[9, 6:10] = 0x8  # solid platform at tiles 6..9, cliff at tile 5
    bts_g = np.zeros_like(clip_g)
    wram_g = _make_corridor_wram(
        width=16, height=16, samus_x=6 * 16 + 1, samus_y=7 * 16 + 11,
        collected_items=ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram_g[ram.ADDR_MOVEMENT_TYPE] = 0
    wram_g[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    _put_u16(wram_g, ram.ADDR_SAMUS_POSE, 0x01)
    st_g = ram.parse_state(wram_g)
    caps_sj = pathfind.inventory_caps_from_state(st_g)
    field_g = rnav.build_live_nav_field(
        clip_g, bts_g, caps_sj, (1 * 16 + 8, 7 * 16 + 8), hazard_y_px=208,
    )
    ov_g = rnav._OverlayState()
    out_g = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_g, caps_sj,
        dir_x=-0.95, dir_y=0.0, target_px=(1 * 16 + 8, 7 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_g, field=field_g,
    )
    assert out_g[BTN["Right"]] == 1 and out_g[BTN["Left"]] == 0 and out_g[BTN["B"]] == 1

    # 3. Narrow ledge against right wall (blocked_launch & not safe_back_floor) while facing right:
    #    must execute a clean 1-frame turn away (Left only, A=0, B=0) before Spin Jump launch.
    clip_bp = np.zeros((16, 12), dtype=np.uint8)
    clip_bp[4:14, 7] = 0x8  # solid wall on right (x=7)
    clip_bp[11, 6] = 0x8    # 1-tile standing ledge at (6, 11); tile (5, 11) is air
    bts_bp = np.zeros_like(clip_bp)
    wram_bp = _make_corridor_wram(
        width=12, height=16, samus_x=6 * 16 + 6, samus_y=9 * 16 + 11,
        collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
    )
    wram_bp[ram.ADDR_MOVEMENT_TYPE] = 0
    wram_bp[ram.ADDR_SAMUS_FACING] = ram.FACING_RIGHT
    _put_u16(wram_bp, ram.ADDR_SAMUS_POSE, 0x01)
    st_bp = ram.parse_state(wram_bp)
    field_bp = rnav.build_live_nav_field(clip_bp, bts_bp, caps_early, (4 * 16 + 8, 4 * 16 + 8))
    ov_bp = rnav._OverlayState(gnd_still_frames=5)
    out_bp_turn = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_bp, caps_early,
        dir_x=0.10, dir_y=-0.95, target_px=(4 * 16 + 8, 4 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=0, ov=ov_bp, field=field_bp,
    )
    assert out_bp_turn[BTN["Left"]] == 1 and out_bp_turn[BTN["A"]] == 0 and out_bp_turn[BTN["B"]] == 0

    wram_bp[ram.ADDR_SAMUS_FACING] = ram.FACING_LEFT
    _put_u16(wram_bp, ram.ADDR_SAMUS_POSE, 0x02)
    st_bp_left = ram.parse_state(wram_bp)
    out_bp_jump = rnav._apply_overlays(
        np.zeros(N_BUTTONS, dtype=np.int8), st_bp_left, caps_early,
        dir_x=0.10, dir_y=-0.95, target_px=(4 * 16 + 8, 4 * 16 + 8), goal_kind="door",
        lock_color=None, is_elevator=False, elevator_dir=None,
        upcoming_req=0, step_idx=1, ov=ov_bp, field=field_bp,
    )
    assert out_bp_jump[BTN["Left"]] == 1 and out_bp_jump[BTN["A"]] == 1 and out_bp_jump[BTN["B"]] == 1










