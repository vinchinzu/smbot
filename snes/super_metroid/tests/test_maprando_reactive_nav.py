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
