"""Unit tests for deterministic Map Rando execution skills."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from retro_harness.actions import pressed_snes_buttons
from super_metroid import plm, ram
from super_metroid.maprando import skills
from super_metroid.maprando.logic import RoomLogicIndex
from super_metroid.routes.controller_common import CROUCH_POSES, MORPH_POSES, POSE_ELEVATOR
from super_metroid.routes.skills import beam


# ---------------------------------------------------------------------------
# Lightweight deterministic mock session / emulator
# ---------------------------------------------------------------------------


def _make_state(**overrides: Any) -> ram.SuperMetroidState:
    base = dict(
        frame=0,
        game_state=ram.GS_ORDINARY,
        phase=ram.GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=0x91F8,
        area_index=0,
        door_transition=0,
        transition_direction=0,
        samus_x=100,
        samus_y=200,
        velocity_x=0,
        velocity_y=0,
        pose=0,
        health=99,
        max_health=99,
        reserve_health=0,
        max_reserve_health=0,
        missiles=10,
        max_missiles=10,
        super_missiles=5,
        max_super_missiles=5,
        power_bombs=5,
        max_power_bombs=5,
        selected_item=0,
        equipped_items=ram.MORPH_BALL_MASK,
        collected_items=ram.MORPH_BALL_MASK,
        equipped_beams=0,
        collected_beams=0,
        timer_type=0,
        escape_timer_frames=0,
        escape_timer_seconds=0,
        escape_timer_minutes=0,
        num_enemies=0,
        enemies_killed=0,
        enemy0_x=0,
        enemy0_y=0,
        enemy0_hp=0,
        enemy0_spritemap=0,
        event_flags=(0,) * 8,
        boss_bits=(0,) * 8,
        facing=ram.FACING_RIGHT,
        vertical_direction=0,
        momentum_x=0,
    )
    base.update(overrides)
    return ram.SuperMetroidState(**base)


def _pressed(action: np.ndarray) -> set[str]:
    return set(pressed_snes_buttons(action))


class _FakeEm:
    def __init__(self, initial: bytes = b"snap0") -> None:
        self.blob = initial
        self.restores: list[bytes] = []

    def get_state(self) -> bytes:
        return self.blob

    def set_state(self, blob: bytes) -> bool:
        self.blob = blob
        self.restores.append(blob)
        return True


class _FakeEnv:
    def __init__(self, *, width: int = 32, height: int = 16, rom_path: str = "/tmp/fake.sfc") -> None:
        self.em = _FakeEm()
        self.rom_path = rom_path
        self.wram = bytearray(0x20000)
        # Room dimensions in blocks ($07A5 / $07A7) + level data size ($7F:0000)
        self._write_u16(ram.ADDR_ROOM_WIDTH, width)
        self._write_u16(ram.ADDR_ROOM_HEIGHT, height)
        self._write_u16(ram.ADDR_LEVEL_DATA_SIZE, width * height * 2)
        self._write_u16(0x0A42, 0xE695)  # normal Samus input handler
        self._write_u16(0x1C1F, 0x0000)  # no message box

    def _write_u16(self, addr: int, val: int) -> None:
        self.wram[addr] = val & 0xFF
        self.wram[addr + 1] = (val >> 8) & 0xFF

    def set_tile_clip(self, bx: int, by: int, clip_nibble: int) -> None:
        width = self.wram[ram.ADDR_ROOM_WIDTH] | (self.wram[ram.ADDR_ROOM_WIDTH + 1] << 8)
        addr = ram.ADDR_LEVEL_DATA + 2 * (by * width + bx)
        self._write_u16(addr, (clip_nibble & 0xF) << 12)

    def set_tile_bts(self, bx: int, by: int, bts_val: int) -> None:
        width = self.wram[ram.ADDR_ROOM_WIDTH] | (self.wram[ram.ADDR_ROOM_WIDTH + 1] << 8)
        self.wram[ram.ADDR_BTS_DATA + by * width + bx] = bts_val & 0xFF

    def set_plm(self, slot: int, plm_id: int, bx: int, by: int, inst: int = 0xC000, arg: int = 0) -> None:
        width = self.wram[ram.ADDR_ROOM_WIDTH] | (self.wram[ram.ADDR_ROOM_WIDTH + 1] << 8)
        block = 2 * (by * width + bx)
        self._write_u16(plm.ADDR_PLM_ID + 2 * slot, plm_id)
        self._write_u16(plm.ADDR_PLM_BLOCK + 2 * slot, block)
        self._write_u16(plm.ADDR_PLM_INST + 2 * slot, inst)
        self._write_u16(plm.ADDR_PLM_ROOM_ARG + 2 * slot, arg)

    def set_enemy(self, slot: int, enemy_id: int, x: int, y: int, hp: int = 20) -> None:
        base = 0x0F78 + slot * 0x40
        self._write_u16(base, enemy_id)
        self._write_u16(base + 0x02, x)
        self._write_u16(base + 0x06, y)
        self._write_u16(base + 0x14, hp)

    def get_ram(self) -> np.ndarray:
        return np.frombuffer(self.wram[:0x2000], dtype=np.uint8)


class _MockSession:
    """Programmable session for testing deterministic micro-skills."""

    def __init__(
        self,
        state: ram.SuperMetroidState,
        *,
        env: _FakeEnv | None = None,
        on_step: Any = None,
    ) -> None:
        self.state = state
        self.env = env if env is not None else _FakeEnv()
        self.frame = 0
        self.on_step = on_step
        self.history: list[set[str]] = []
        self._prev_buttons: set[str] = set()

    def sync_state(self) -> ram.SuperMetroidState:
        return self.state

    def _next_select_slot(self, st: ram.SuperMetroidState) -> int:
        available = [0]
        if st.missiles > 0:
            available.append(1)
        if st.super_missiles > 0:
            available.append(2)
        if st.power_bombs > 0:
            available.append(3)
        if st.grapple:
            available.append(4)
        if st.xray:
            available.append(5)
        cur = st.selected_item
        for slot in available:
            if slot > cur:
                return slot
        return available[0]

    def step(self, action: np.ndarray, reason: str = "") -> ram.SuperMetroidState:
        _ = reason
        btns = _pressed(action)
        newly_pressed = btns - self._prev_buttons
        self.history.append(btns)
        self.frame += 1

        st = self.state
        # Default weapon-select edge behavior matching SNES hardware.
        if "Y" in newly_pressed and st.selected_item != 0:
            st = replace(st, selected_item=0)
        elif "SELECT" in newly_pressed:
            st = replace(st, selected_item=self._next_select_slot(st))

        # Default facing updates.
        if "RIGHT" in btns and "LEFT" not in btns:
            st = replace(st, facing=ram.FACING_RIGHT)
        elif "LEFT" in btns and "RIGHT" not in btns:
            st = replace(st, facing=ram.FACING_LEFT)

        self.state = replace(st, frame=self.frame)
        if self.on_step is not None:
            self.state = self.on_step(self, btns, newly_pressed)
        self._prev_buttons = set(btns)
        return self.state


# ---------------------------------------------------------------------------
# 1. Weapon selection tests
# ---------------------------------------------------------------------------


def test_ensure_weapon_selected_already_selected_is_zero_frames() -> None:
    sess = _MockSession(_make_state(selected_item=2, super_missiles=3))
    ok, frames = skills.ensure_weapon_selected(sess, skills.WEAPON_SUPER)
    assert ok is True
    assert frames == 0
    assert sess.history == []


def test_ensure_weapon_selected_uses_y_to_return_to_beam() -> None:
    sess = _MockSession(_make_state(selected_item=3, power_bombs=2))
    ok, frames = skills.ensure_weapon_selected(sess, skills.WEAPON_BEAM)
    assert ok is True
    assert frames == 1
    assert sess.state.selected_item == 0
    assert sess.history == [{"Y"}]


def test_ensure_weapon_selected_checks_ammo_before_pulsing() -> None:
    sess = _MockSession(_make_state(missiles=0, super_missiles=0, power_bombs=0))
    for weapon in (skills.WEAPON_MISSILE, skills.WEAPON_SUPER, skills.WEAPON_POWER_BOMB, skills.WEAPON_GRAPPLE, skills.WEAPON_XRAY):
        ok, frames = skills.ensure_weapon_selected(sess, weapon)
        assert (ok, frames) == (False, 0)
    assert sess.history == []
    assert skills.ensure_weapon_selected(sess, -1) == (False, 0)
    assert skills.ensure_weapon_selected(sess, 6) == (False, 0)


def test_ensure_weapon_selected_skips_empty_slots_and_resets_past_target() -> None:
    # Start on Power Bombs (3), want Missiles (1), Supers empty (0): Y resets to 0, SELECT lands on 1.
    sess = _MockSession(_make_state(selected_item=3, missiles=5, super_missiles=0, power_bombs=2))
    ok, frames = skills.ensure_weapon_selected(sess, skills.WEAPON_MISSILE)
    assert ok is True
    assert sess.state.selected_item == 1
    assert frames <= 5
    assert {"Y"} in sess.history
    assert {"SELECT"} in sess.history


def test_ensure_weapon_selected_cycles_to_power_bomb_and_respects_budget() -> None:
    sess = _MockSession(_make_state(selected_item=0, missiles=5, super_missiles=5, power_bombs=2))
    ok, frames = skills.ensure_weapon_selected(sess, skills.WEAPON_POWER_BOMB, max_frames=20)
    assert ok is True
    assert sess.state.selected_item == 3
    assert frames <= 6

    # Tight budget fails cleanly without overshooting max_frames.
    sess_tight = _MockSession(_make_state(selected_item=0, missiles=5, super_missiles=5, power_bombs=2))
    ok2, frames2 = skills.ensure_weapon_selected(sess_tight, skills.WEAPON_POWER_BOMB, max_frames=2)
    assert ok2 is False
    assert frames2 == 2


# ---------------------------------------------------------------------------
# 2. Door unlock dispatch tests
# ---------------------------------------------------------------------------


def test_open_locked_door_blue_deselects_ammo_faces_and_opens() -> None:
    env = _FakeEnv()
    cap_bx, cap_by = 10, 5
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)
    env.set_tile_clip(cap_bx, cap_by, 0xC)

    shots = []

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        if "X" in newly:
            shots.append((s.state.selected_item, s.state.facing))
            if s.state.selected_item == 0 and s.state.facing == ram.FACING_RIGHT:
                s.env.set_tile_clip(cap_bx, cap_by, 0x0)
        return s.state

    # Start facing LEFT with Supers selected!
    sess = _MockSession(
        _make_state(samus_x=100, samus_y=cap_px[1], facing=ram.FACING_LEFT, selected_item=2),
        env=env,
        on_step=_on_step,
    )
    ok, frames = skills.open_locked_door_at_cap(sess, cap_px, "blue")
    assert ok is True
    assert frames > 0
    assert shots == [(0, ram.FACING_RIGHT)]


def test_open_locked_door_charge_requires_charge_and_holds_x() -> None:
    env = _FakeEnv()
    cap_bx, cap_by = 12, 5
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)
    env.set_tile_clip(cap_bx, cap_by, 0xC)

    # Without Charge Beam -> immediate failure, 0 frames.
    sess_no = _MockSession(_make_state(collected_beams=0), env=env)
    assert skills.open_locked_door_at_cap(sess_no, cap_px, "charge") == (False, 0)

    # With Charge Beam -> holds X for >=60f then releases to open cap.
    hold_streak = 0
    released_after_charge = False

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal hold_streak, released_after_charge
        _ = newly
        if "X" in btns:
            hold_streak += 1
        else:
            if hold_streak >= 60:
                released_after_charge = True
                s.env.set_tile_clip(cap_bx, cap_by, 0x0)
            hold_streak = 0
        return s.state

    sess = _MockSession(
        _make_state(samus_x=120, samus_y=cap_px[1], collected_beams=ram.CHARGE_BEAM_MASK),
        env=env,
        on_step=_on_step,
    )
    ok, frames = skills.open_locked_door_at_cap(sess, cap_px, "charge")
    assert ok is True
    assert released_after_charge is True
    assert 60 < frames < 120


def test_open_locked_door_red_prefers_super_else_five_missiles_without_overspend() -> None:
    cap_bx, cap_by = 12, 5
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)

    # Case A: Super available -> 1 Super opens it.
    env_a = _FakeEnv()
    env_a.set_tile_clip(cap_bx, cap_by, 0xC)
    env_a.set_plm(0, 0xC88A, cap_bx, cap_by)

    def _on_super(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        _ = btns
        if "X" in newly and s.state.selected_item == skills.WEAPON_SUPER and s.state.super_missiles > 0:
            s.env.set_tile_clip(cap_bx, cap_by, 0x0)
            s.env.set_plm(0, 0, cap_bx, cap_by)
            return replace(s.state, super_missiles=s.state.super_missiles - 1)
        return s.state

    sess_a = _MockSession(_make_state(samus_x=120, samus_y=cap_px[1], missiles=10, super_missiles=2), env=env_a, on_step=_on_super)
    ok_a, _ = skills.open_locked_door_at_cap(sess_a, cap_px, "red")
    assert ok_a is True
    assert sess_a.state.super_missiles == 1
    assert sess_a.state.missiles == 10

    # Case B: No Supers, 8 Missiles -> fires exactly 5 Missiles (never overspends!).
    env_b = _FakeEnv()
    env_b.set_tile_clip(cap_bx, cap_by, 0xC)
    env_b.set_plm(0, 0xC88A, cap_bx, cap_by)
    hits = 0

    def _on_missile(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal hits
        _ = btns
        if "X" in newly and s.state.selected_item == skills.WEAPON_MISSILE and s.state.missiles > 0:
            hits += 1
            if hits >= 5:
                s.env.set_tile_clip(cap_bx, cap_by, 0x0)
                s.env.set_plm(0, 0, cap_bx, cap_by)
            return replace(s.state, missiles=s.state.missiles - 1)
        return s.state

    sess_b = _MockSession(_make_state(samus_x=120, samus_y=cap_px[1], missiles=8, super_missiles=0), env=env_b, on_step=_on_missile)
    ok_b, _ = skills.open_locked_door_at_cap(sess_b, cap_px, "red")
    assert ok_b is True
    assert hits == 5
    assert sess_b.state.missiles == 3

    # Case C: Already-open door cap returns (True, 0) without spending ammo.
    sess_open = _MockSession(_make_state(missiles=4, super_missiles=0), env=env_b)
    assert skills.open_locked_door_at_cap(sess_open, cap_px, "red") == (True, 0)

    # Case D: Closed red door + insufficient ammo (<5 missiles and 0 supers) -> fails immediately with 0 spent.
    env_d = _FakeEnv()
    env_d.set_tile_clip(cap_bx, cap_by, 0xC)
    env_d.set_plm(0, 0xC88A, cap_bx, cap_by)
    sess_d = _MockSession(_make_state(missiles=4, super_missiles=0), env=env_d)
    assert skills.open_locked_door_at_cap(sess_d, cap_px, "red") == (False, 0)


def test_open_locked_door_yellow_morphs_lays_pb_waits_blast_and_unmorphs() -> None:
    env = _FakeEnv()
    cap_bx, cap_by = 12, 5
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)
    env.set_tile_clip(cap_bx, cap_by, 0xC)
    env.set_plm(0, 0xC85A, cap_bx, cap_by)

    down_edges = 0
    pb_fuse = -1

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal down_edges, pb_fuse
        st = s.state
        if "DOWN" in newly and st.pose not in MORPH_POSES:
            down_edges += 1
            if down_edges == 1:
                st = replace(st, pose=39)  # crouch
            elif down_edges >= 2:
                st = replace(st, pose=29)  # morph ball
        elif "UP" in newly and st.pose in MORPH_POSES:
            st = replace(st, pose=0)  # unmorph
        if "X" in newly and st.pose in MORPH_POSES and st.selected_item == skills.WEAPON_POWER_BOMB and pb_fuse < 0:
            pb_fuse = 120
            st = replace(st, power_bombs=st.power_bombs - 1)
        if pb_fuse > 0:
            pb_fuse -= 1
            if pb_fuse == 0:
                s.env.set_tile_clip(cap_bx, cap_by, 0x0)
                s.env.set_plm(0, 0, cap_bx, cap_by)
        return st

    sess = _MockSession(
        _make_state(samus_x=120, samus_y=cap_px[1], power_bombs=3, collected_items=ram.MORPH_BALL_MASK),
        env=env,
        on_step=_on_step,
    )
    ok, frames = skills.open_locked_door_at_cap(sess, cap_px, "yellow", max_frames=240)
    assert ok is True
    assert sess.state.power_bombs == 2
    assert sess.state.pose == 0  # cleanly unmorphed after blast
    assert frames >= 120


def test_open_locked_door_gadora_waits_for_eye_open_and_opens_blue_shell() -> None:
    env = _FakeEnv()
    cap_bx, cap_by = 12, 5
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)
    env.set_tile_clip(cap_bx, cap_by, 0xC)
    # Closed Gadora body PLM on right wall (0xDB56, inst 0xD800 closed -> 0xD846 open at frame 25).
    env.set_plm(0, 0xDB56, cap_bx, cap_by, inst=0xD800)

    gadora_alive = True
    shots_when_closed = 0

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal gadora_alive, shots_when_closed
        _ = btns
        if gadora_alive and s.frame >= 25:
            s.env.set_plm(0, 0xDB56, cap_bx, cap_by, inst=0xD846)  # eye opens
        if "X" in newly:
            if gadora_alive:
                if s.frame < 25:
                    shots_when_closed += 1
                elif s.state.selected_item == skills.WEAPON_SUPER:
                    gadora_alive = False
                    s.env.set_plm(0, 0, cap_bx, cap_by)  # Gadora defeated, blue shell remains (clip 0xC)
                    return replace(s.state, super_missiles=s.state.super_missiles - 1)
            else:
                # Blue shell opened with beam.
                s.env.set_tile_clip(cap_bx, cap_by, 0x0)
        return s.state

    sess = _MockSession(_make_state(samus_x=120, samus_y=cap_px[1], super_missiles=2, missiles=5), env=env, on_step=_on_step)
    ok, _ = skills.open_locked_door_at_cap(sess, cap_px, "gadora", max_frames=160)
    assert ok is True
    assert shots_when_closed == 0
    assert sess.state.super_missiles == 1


# ---------------------------------------------------------------------------
# 3. Elevator detection & riding tests
# ---------------------------------------------------------------------------


def test_is_elevator_node_and_direction_on_real_sm_json_data() -> None:
    logic = RoomLogicIndex.load_default()
    morph_room = logic.by_snes_room_id(0x9E9F)
    warehouse = logic.by_snes_room_id(0xA6A1)
    maridia_elev = logic.by_snes_room_id(0xD30B)
    landing = logic.by_snes_room_id(0x91F8)

    assert skills.is_elevator_node(morph_room, 2) is True
    assert skills.elevator_direction_for_node(morph_room, 2) == "UP"

    assert skills.is_elevator_node(warehouse, 2) is True
    assert skills.elevator_direction_for_node(warehouse, 2) == "DOWN"

    # Real elevator node True, G-mode junction mentioning "Elevator" False!
    assert skills.is_elevator_node(maridia_elev, 3) is True
    assert skills.is_elevator_node(maridia_elev, 4) is False

    # Normal door False, missing room False.
    assert skills.is_elevator_node(landing, 4) is False
    assert skills.is_elevator_node(None, 1) is False


def test_board_and_ride_elevator_waits_for_rest_and_auto_detects_up_vs_down() -> None:
    # Upward elevator: DOWN while at rest crouches Samus; UP starts the elevator!
    pad_x = 128
    ride_ticks = 0
    down_while_moving = False

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal ride_ticks, down_while_moving
        _ = newly
        st = s.state
        if st.pose == POSE_ELEVATOR:
            ride_ticks += 1
            if ride_ticks == 5:
                return replace(st, game_state=11, door_transition=1)
            if ride_ticks == 12:
                return replace(st, room_id=0x9AD9, game_state=ram.GS_ORDINARY, door_transition=0, pose=0)
            return st

        if "RIGHT" in btns:
            return replace(st, samus_x=st.samus_x + 4, velocity_x=2)
        if "LEFT" in btns:
            return replace(st, samus_x=st.samus_x - 4, velocity_x=-2)
        if st.velocity_x != 0:
            if "DOWN" in btns:
                down_while_moving = True
            return replace(st, velocity_x=0)
        if "DOWN" in btns:
            return replace(st, pose=39, samus_y=205)  # DOWN crouches without starting the upward ride.
        if "UP" in btns and st.pose in CROUCH_POSES:
            return replace(st, pose=0, samus_y=200)
        if "UP" in btns and st.pose == 0 and abs(st.samus_x - pad_x) <= 6:
            return replace(st, pose=POSE_ELEVATOR)
        return st

    sess = _MockSession(
        _make_state(room_id=0x9E9F, samus_x=108, samus_y=200, velocity_x=0),
        on_step=_on_step,
    )
    ok, frames, detail = skills.board_and_ride_elevator(sess, (pad_x, 200), 0x9E9F, max_align_frames=80, max_ride_frames=60)
    assert ok is True
    assert detail == "ok"
    assert down_while_moving is False
    assert sess.state.room_id == 0x9AD9
    assert frames > 12


def test_board_and_ride_elevator_respects_explicit_up_direction() -> None:
    pressed_down = False
    ticks = 0

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal pressed_down, ticks
        _ = newly
        if "DOWN" in btns:
            pressed_down = True
        st = s.state
        if st.room_id == 0x962A:
            if st.samus_y == 120:
                s.env._write_u16(0x0A42, 0xE695)
                return st
            return replace(st, samus_y=st.samus_y + 10)
        if st.pose == POSE_ELEVATOR:
            ticks += 1
            if ticks >= 4:
                s.env._write_u16(0x0A42, 0xE713)
                return replace(st, room_id=0x962A, game_state=ram.GS_ORDINARY, door_transition=0, pose=0, samus_y=20)
            return st
        if "UP" in btns:
            return replace(st, pose=POSE_ELEVATOR)
        return st

    sess = _MockSession(_make_state(room_id=0xA322, samus_x=128, samus_y=683), on_step=_on_step)
    ok, _frames, detail = skills.board_and_ride_elevator(sess, (128, 683), 0xA322, direction="UP")
    assert ok is True
    assert detail == "ok"
    assert pressed_down is False
    assert sess.state.room_id == 0x962A
    assert sess.state.samus_y == 120


# ---------------------------------------------------------------------------
# 4. Wall-jump chord construction & climb helper tests
# ---------------------------------------------------------------------------


def test_wall_jump_chords_include_spin_and_kick_rhythms_and_parse() -> None:
    base = skills.build_wall_jump_chords()
    for required in (
        "-",
        "L",
        "R",
        "A",
        "L+A",
        "R+A",
        "L+B+A",
        "R+B+A",
        "R+A/L+A/L+A",
        "L+A/R+A/R+A",
        "R/L+A/L+A",
        "L/R+A/R+A",
    ):
        assert required in base
    for c in base:
        cyc = beam.chord_cycle(c)
        assert cyc.shape[1] == 12

    with_shoot = skills.build_wall_jump_chords(include_shoot=True)
    assert "R+X" in with_shoot
    assert "L+B+X" in with_shoot
    assert len(with_shoot) == len(set(with_shoot))


def test_climb_wall_jump_leg_spec_and_snapshot_restore(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_specs: list[beam.BeamSpec] = []

    def _fake_search_ok(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start, kwargs
        captured_specs.append(spec)
        actions = np.zeros((4, 12), dtype=np.int8)
        return [beam.BeamHit(frames=4, actions=actions, energy=99, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search_ok)
    sess = _MockSession(_make_state(room_id=0x91F8, samus_x=1500, samus_y=1209))
    ok, frames, detail = skills.climb_wall_jump_leg(
        sess,
        [(1608, 1080), (1640, 664)],
        (1750, 648),
        rom_path="/tmp/test.sfc",
        width=200,
        max_frames=600,
        jobs=4,
    )
    assert (ok, frames, detail) == (True, 4, "ok")
    assert len(captured_specs) == 1
    spec = captured_specs[0]
    assert spec.segment_climbing is True
    assert spec.max_drop == 80
    assert spec.miss_cost == 25.0
    assert spec.footing_quota == 0.25
    assert spec.tube == 96.0
    assert spec.chunk == 3
    # Guide anchored at start_px and extended to target_px.
    assert spec.guide[0] == (1500, 1209)
    assert spec.guide[-1] == (1750, 648)

    # Failure restores snapshot cleanly.
    monkeypatch.setattr(beam, "beam_search", lambda *a, **kw: [])
    sess2 = _MockSession(_make_state(room_id=0x91F8, samus_x=1500, samus_y=1209))
    ok2, frames2, detail2 = skills.climb_wall_jump_leg(sess2, [(1500, 1209), (1750, 648)], (1750, 648))
    assert (ok2, frames2, detail2) == (False, 0, "wall_jump_no_hit")
    assert len(sess2.env.em.restores) == 1


def test_segment_hits_obstacle_and_obstacle_aware_simplify_guide() -> None:
    clip = np.zeros((16, 16), dtype=np.uint8)
    bts = np.zeros((16, 16), dtype=np.uint8)
    # Open air (0x0), door (0x9), shot block (0xC), bomb block (0xF), and floor slope (0x1 bts=0x12) are clear.
    clip[4, 4] = 0x9
    clip[4, 5] = 0xC
    clip[4, 6] = 0xF
    clip[4, 7] = 0x1
    bts[4, 7] = 0x12  # floor slope (bit 7 == 0)
    assert skills._segment_hits_obstacle(clip, bts, (3 * 16 + 8, 4 * 16 + 8), (9 * 16 + 8, 4 * 16 + 8)) is False

    # Solid block (0x8) counts as an obstacle.
    clip[6, 6] = 0x8
    assert skills._segment_hits_obstacle(clip, bts, (4 * 16 + 8, 6 * 16 + 8), (8 * 16 + 8, 6 * 16 + 8)) is True

    # Ceiling slope (0x1 with bit 7 set) MUST count as an obstacle.
    clip[8, 6] = 0x1
    bts[8, 6] = 0x92  # ceiling slope (bts & 0x80 != 0)
    assert skills._segment_hits_obstacle(clip, bts, (4 * 16 + 8, 8 * 16 + 8), (8 * 16 + 8, 8 * 16 + 8)) is True
    # Without bts, clip 0x1 defaults to floor slope (not obstacle).
    assert skills._segment_hits_obstacle(clip, None, (4 * 16 + 8, 8 * 16 + 8), (8 * 16 + 8, 8 * 16 + 8)) is False

    # Obstacle-aware _simplify_guide preserves pillar-weaving waypoints instead of collapsing through solid/ceiling.
    clip_p = np.zeros((20, 16), dtype=np.uint8)
    bts_p = np.zeros((20, 16), dtype=np.uint8)
    clip_p[6:14, 7] = 0x8  # central pillar at col 7, rows 6..13
    clip_p[5, 7] = 0x1
    bts_p[5, 7] = 0x80  # ceiling slope cap
    weave_pts = [
        (7 * 16 + 8, 16 * 16 + 8),
        (9 * 16 + 8, 13 * 16 + 8),
        (9 * 16 + 8, 8 * 16 + 8),
        (9 * 16 + 8, 4 * 16 + 8),
        (7 * 16 + 8, 2 * 16 + 8),
    ]
    # Without clip, eps=52 collapses the 32px-offset detour straight into 2 endpoints!
    assert len(skills._simplify_guide(weave_pts, eps=52.0)) == 2
    # With clip+bts, obstacle-aware RDP preserves the weave around the pillar.
    preserved = skills._simplify_guide(weave_pts, eps=52.0, clip=clip_p, bts=bts_p)
    assert len(preserved) >= 3
    for a, b in zip(preserved, preserved[1:]):
        assert skills._segment_hits_obstacle(clip_p, bts_p, a, b) is False


def test_climb_wall_jump_leg_topology_aware_params_and_compact_door_chords(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[beam.BeamSpec] = []

    def _fake_search(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start, kwargs
        captured.append(spec)
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=99, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search)

    # Complex multi-pillar shaft: obstacle-aware anchoring keeps >= 6 waypoints -> relaxed climbing params.
    env_c = _FakeEnv(width=20, height=32)
    for row in (6, 12, 18, 24):
        env_c.set_tile_clip(8, row, 0x8)
        env_c.set_tile_clip(9, row, 0x1)
        env_c.set_tile_bts(9, row, 0x80)
    guide_c = [
        (8 * 16 + 8, 28 * 16 + 8),
        (11 * 16 + 8, 24 * 16 + 8),
        (7 * 16 + 8, 21 * 16 + 8),
        (11 * 16 + 8, 18 * 16 + 8),
        (7 * 16 + 8, 15 * 16 + 8),
        (11 * 16 + 8, 12 * 16 + 8),
        (7 * 16 + 8, 9 * 16 + 8),
        (11 * 16 + 8, 6 * 16 + 8),
        (8 * 16 + 8, 3 * 16 + 8),
    ]
    # Prevent Tier-0.5 closed-loop from short-circuiting so we inspect the BeamSpec.
    monkeypatch.setattr(skills, "_try_closed_loop_walljump_climb", lambda *a, **kw: (False, 0, "skip"))
    sess_c = _MockSession(_make_state(room_id=0xD387, samus_x=8 * 16 + 8, samus_y=28 * 16 + 8), env=env_c)
    ok_c, _, _ = skills.climb_wall_jump_leg(
        sess_c, guide_c, (8 * 16 + 8, 3 * 16 + 8), goal_kind="region", max_drop=80, tube=96.0, stall_depths=55,
    )
    assert ok_c is True
    spec_c = captured[-1]
    assert len(spec_c.guide) >= 6
    assert spec_c.max_drop >= 144
    assert spec_c.miss_cost <= 15.0
    assert spec_c.footing_quota >= 0.4
    assert spec_c.tube >= 112.0
    assert spec_c.stall_depths >= 65

    # Simple spire (< 6 waypoints) keeps default tight parameters.
    sess_s = _MockSession(_make_state(room_id=0x91F8, samus_x=120, samus_y=220))
    ok_s, _, _ = skills.climb_wall_jump_leg(
        sess_s, [(120, 220), (120, 60)], (120, 60), goal_kind="region", max_drop=80, tube=96.0, stall_depths=55,
    )
    assert ok_s is True
    spec_s = captured[-1]
    assert len(spec_s.guide) < 6
    assert spec_s.max_drop == 80
    assert spec_s.miss_cost == 25.0
    assert spec_s.footing_quota == 0.25

    # Compact door shoot chords: east door appends ONLY R+X; west door ONLY L+X; centered L+X and R+X.
    monkeypatch.setattr(skills, "_wait_door_transition", lambda *a, **kw: (True, 0))
    for tgt_x, expect_in, expect_out in (
        (220, ("R+X",), ("L+X", "L+B+X", "R+B+X")),
        (40, ("L+X",), ("R+X", "L+B+X", "R+B+X")),
        (125, ("L+X", "R+X"), ("L+B+X", "R+B+X")),
    ):
        sess_d = _MockSession(_make_state(room_id=0x91F8, samus_x=120, samus_y=220))
        ok_d, _, _ = skills.climb_wall_jump_leg(
            sess_d, [(120, 220), (120, 60)], (tgt_x, 60), goal_kind="door",
        )
        assert ok_d is True
        spec_d = captured[-1]
        for c in expect_in:
            assert c in spec_d.chords
        for c in expect_out:
            assert c not in spec_d.chords


def test_closed_loop_walljump_tier05_succeeds_without_beam_and_restores_on_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Build a 12x16 chimney room with walls at col 2 (x=32..47) and col 6 (x=96..111).
    env = _FakeEnv(width=12, height=16)
    for y in range(16):
        env.set_tile_clip(2, y, 0x8)
        env.set_tile_clip(6, y, 0x8)

    # Toy wall-jump physics: grounded spin jump rises, wall-latch pose kicks up 40px each latch.
    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        x, y, pose, vdir = int(st.samus_x), int(st.samus_y), int(st.pose), int(st.vertical_direction)
        if vdir == 0:
            if "A" in newly and ("LEFT" in btns or "RIGHT" in btns):
                return replace(st, samus_y=y - 16, pose=0x1A if "LEFT" in btns else 0x19, vertical_direction=1, velocity_y=4)
            if "LEFT" in btns:
                return replace(st, samus_x=max(56, x - 4), velocity_x=-2)
            if "RIGHT" in btns:
                return replace(st, samus_x=min(88, x + 4), velocity_x=2)
            return replace(st, velocity_x=0)
        # In-air spinning: approach wall, enter latch on release, kick upward on away+A!
        if pose in (0x83, 0x84):
            if (pose == 0x83 and "RIGHT" in btns and "A" in btns) or (pose == 0x84 and "LEFT" in btns and "A" in btns):
                nx = x + 6 if pose == 0x83 else x - 6
                return replace(st, samus_x=nx, samus_y=max(48, y - 36), pose=0x19 if pose == 0x83 else 0x1A, vertical_direction=1, velocity_y=4)
            return replace(st, samus_y=y + 2, pose=0x19, vertical_direction=2)
        if "LEFT" in btns and "A" in btns:
            nx = max(56, x - 8)
            return replace(st, samus_x=nx, samus_y=max(48, y - 4), pose=0x1A, vertical_direction=1)
        if "RIGHT" in btns and "A" in btns:
            nx = min(88, x + 8)
            return replace(st, samus_x=nx, samus_y=max(48, y - 4), pose=0x19, vertical_direction=1)
        # Release without A against left or right wall enters 0x83 / 0x84!
        if x <= 56 and "RIGHT" in btns and "A" not in btns:
            return replace(st, pose=0x83, vertical_direction=2)
        if x >= 88 and "LEFT" in btns and "A" not in btns:
            return replace(st, pose=0x84, vertical_direction=2)
        return replace(st, samus_y=y + 2, vertical_direction=2)

    beam_called = False

    def _never_beam(*_a: Any, **_kw: Any) -> list[beam.BeamHit]:
        nonlocal beam_called
        beam_called = True
        return []

    monkeypatch.setattr(beam, "beam_search", _never_beam)
    meta: dict[str, Any] = {}
    sess = _MockSession(_make_state(room_id=0xD387, samus_x=72, samus_y=200), env=env, on_step=_on_step)
    ok, frames, detail = skills.climb_wall_jump_leg(
        sess, [(72, 200), (72, 64)], (72, 64), goal_kind="region", nav_meta=meta,
    )
    assert ok is True
    assert detail == "ok"
    assert frames > 0
    assert beam_called is False
    assert meta.get("wj_tier") == "closed_loop"

    # When closed-loop cannot climb (static mock), it restores snapshot and falls through to beam_search.
    sess_fail = _MockSession(_make_state(room_id=0xD387, samus_x=72, samus_y=200), env=env)
    ok_f, frames_f, detail_f = skills.climb_wall_jump_leg(
        sess_fail, [(72, 200), (72, 64)], (72, 64), goal_kind="region", max_frames=30,
    )
    assert (ok_f, frames_f, detail_f) == (False, 0, "wall_jump_no_hit")
    assert beam_called is True
    assert sess_fail.frame == 0


# ---------------------------------------------------------------------------
# 5. Refill station tests
# ---------------------------------------------------------------------------


def test_is_refill_node_on_real_sm_json_data() -> None:
    logic = RoomLogicIndex.load_default()
    landing = logic.by_snes_room_id(0x91F8)
    sloaters = logic.by_snes_room_id(0xA618)
    gb_missile = logic.by_snes_room_id(0x9C89)
    crateria_save = logic.by_snes_room_id(0x93D5)

    assert skills.is_refill_node(landing, 5) is True
    assert skills.is_refill_node(sloaters, 2) is True
    assert skills.is_refill_node(gb_missile, 2) is True
    assert skills.is_refill_node(crateria_save, 2) is False
    assert skills.is_refill_node(landing, 4) is False


def test_use_refill_station_already_full_and_ship_dock_exit() -> None:
    # Already full returns immediately.
    sess_full = _MockSession(_make_state(room_id=0x91F8, samus_x=1152, samus_y=1088, health=99, max_health=99, missiles=10, max_missiles=10, super_missiles=5, max_super_missiles=5, power_bombs=5, max_power_bombs=5))
    assert skills.use_refill_station(sess_full, (1152, 1088)) == (True, 0, "already_full")

    # Damaged on Gunship: aligns, presses DOWN, refills, dismisses Save? prompt with B.
    env = _FakeEnv()
    env._write_u16(0x1C1F, 4)  # Stale Power Bomb pickup ID on the real approach.
    dock_tick = 0

    def _on_ship(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal dock_tick
        st = s.state
        if dock_tick == 0:
            if "RIGHT" in btns:
                return replace(st, samus_x=st.samus_x + 4)
            if "DOWN" in btns and abs(st.samus_x - 1152) <= 6:
                dock_tick = 1
                s.env._write_u16(0x0A42, 0xE713)  # docked input handler
                return st
            return st
        dock_tick += 1
        if dock_tick == 6:
            st = replace(st, health=st.max_health, missiles=st.max_missiles, super_missiles=st.max_super_missiles, power_bombs=st.max_power_bombs)
            s.env._write_u16(0x1C1F, 0x001C)  # Save? message box
        elif dock_tick > 6 and "B" in newly:
            # The ship prompt ID stays nonzero after the handler returns.
            s.env._write_u16(0x0A42, 0xE695)
        return st

    sess = _MockSession(
        _make_state(room_id=0x91F8, samus_x=1136, samus_y=1088, health=40, max_health=99, missiles=2, max_missiles=10),
        env=env,
        on_step=_on_ship,
    )
    ok, frames, detail = skills.use_refill_station(sess, (1152, 1088), max_frames=80)
    assert ok is True
    assert detail == "ok"
    assert sess.state.health == 99
    assert sess.state.missiles == 10
    assert frames < 40


def test_full_ship_tanks_while_still_docked_are_not_a_success() -> None:
    sess = _MockSession(_make_state(samus_x=1152, samus_y=1088))
    sess.env._write_u16(0x0A42, 0xE713)
    sess.env._write_u16(0x1C1F, 0x001C)
    assert skills.use_refill_station(sess, (1152, 1088), station_kind="ship", max_frames=8) == (
        False, 8, "refill_timeout",
    )


def test_use_refill_station_30hz_save_box_both_parities() -> None:
    """Message-box input polls at 30Hz (every 2 frames); both even and odd parities must dismiss."""
    for poll_parity in (0, 1):
        env = _FakeEnv()
        env._write_u16(0x0A42, 0xE713)
        env._write_u16(0x1C1F, 0x001C)
        tick = 0

        def _on_30hz(s: _MockSession, btns: set[str], _newly: set[str], *, _p: int = poll_parity) -> ram.SuperMetroidState:
            nonlocal tick
            tick += 1
            if tick >= 10 and (tick % 2 == _p) and "B" in btns:
                s.env._write_u16(0x0A42, 0xE695)
            return s.state

        sess = _MockSession(
            _make_state(room_id=0x91F8, samus_x=1152, samus_y=1088, health=99, max_health=99),
            env=env,
            on_step=_on_30hz,
        )
        ok, frames, detail = skills.use_refill_station(sess, (1152, 1088), station_kind="ship", max_frames=40)
        assert (ok, detail) == (True, "ok"), f"parity={poll_parity} failed: {(ok, frames, detail)}"


def test_use_refill_station_hops_over_blocked_hull() -> None:
    """If walking horizontally stalls against a hull lip, use_refill_station hops onto the pad."""
    env = _FakeEnv()
    hopped = False

    def _on_lip(s: _MockSession, btns: set[str], _newly: set[str]) -> ram.SuperMetroidState:
        nonlocal hopped
        st = s.state
        if "A" in btns and "RIGHT" in btns:
            hopped = True
            return replace(st, samus_x=1152, samus_y=1088)
        if hopped and "DOWN" in btns and abs(st.samus_x - 1152) <= 6:
            return replace(st, health=st.max_health)
        return st

    sess = _MockSession(
        _make_state(room_id=0x91F8, samus_x=1127, samus_y=1088, health=19, max_health=99),
        env=env,
        on_step=_on_lip,
    )
    ok, frames, detail = skills.use_refill_station(sess, (1152, 1088), station_kind="ship", max_frames=40)
    assert hopped is True
    assert (ok, detail) == (True, "ok")


def test_use_refill_station_timeout() -> None:
    sess = _MockSession(_make_state(room_id=0xA618, samus_x=128, samus_y=150, health=30, max_health=99))
    ok, frames, detail = skills.use_refill_station(sess, (128, 150), station_kind="energy", max_frames=12)
    assert ok is False
    assert frames == 12
    assert detail == "refill_timeout"


# ---------------------------------------------------------------------------
# 6. Gray-door room clear & drop farming wrapper tests
# ---------------------------------------------------------------------------


def test_clear_gray_door_room_forwards_rom_and_restores_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _FakeEnv(rom_path="/tmp/seed.sfc")
    env.set_enemy(0, 0xDCFF, 200, 150, hp=20)
    env.set_enemy(1, 0xDCFF, 260, 150, hp=20)
    env._write_u16(0x0E52, 2)

    seen: list[tuple[beam.ClearSpec, str | None]] = []

    def _fake_clear_ok(session: Any, spec: beam.ClearSpec, *, label: str, rom_path: str | None = None) -> ram.SuperMetroidState:
        _ = label
        seen.append((spec, rom_path))
        session.frame += 45
        session.state = replace(session.state, room_id=0x9999)
        return session.state

    monkeypatch.setattr(beam, "clear_room", _fake_clear_ok)
    sess = _MockSession(_make_state(room_id=0x92FD), env=env)
    ok, frames, detail = skills.clear_gray_door_room(sess, exit_x=480, rom_path="/tmp/custom.sfc")
    assert (ok, frames, detail) == (True, 45, "ok")
    assert seen[0][0].targets == (0xDCFF,)
    assert seen[0][1] == "/tmp/custom.sfc"

    # Failure restores snapshot cleanly.
    def _fake_clear_fail(*args: Any, **kwargs: Any) -> None:
        raise TimeoutError("no clear")

    monkeypatch.setattr(beam, "clear_room", _fake_clear_fail)
    sess2 = _MockSession(_make_state(room_id=0x92FD), env=env)
    ok2, frames2, detail2 = skills.clear_gray_door_room(sess2, exit_x=480)
    assert ok2 is False
    assert frames2 == 0
    assert detail2 == "clear_failed:TimeoutError"
    assert len(sess2.env.em.restores) == 1


def test_farm_health_or_ammo_forwards_rom_and_restores_on_no_drops(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_rom: list[str | None] = []

    def _fake_sweep_ok(session: Any, **kwargs: Any) -> int:
        _ = session
        seen_rom.append(kwargs.get("rom_path"))
        return 36

    monkeypatch.setattr(beam, "sweep_drops", _fake_sweep_ok)
    sess = _MockSession(_make_state(samus_x=220))
    ok, frames, detail = skills.farm_health_or_ammo(sess, rom_path="/tmp/seed.sfc")
    assert (ok, frames, detail) == (True, 36, "ok")
    assert seen_rom == ["/tmp/seed.sfc"]

    # Zero drops restores snapshot.
    monkeypatch.setattr(beam, "sweep_drops", lambda *a, **kw: 0)
    sess2 = _MockSession(_make_state(samus_x=220))
    ok2, frames2, detail2 = skills.farm_health_or_ammo(sess2)
    assert (ok2, frames2, detail2) == (False, 0, "no_drops")
    assert len(sess2.env.em.restores) == 1


def test_climb_wall_jump_leg_preserves_item_goal_and_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    captured: list[tuple[beam.BeamSpec, dict[str, Any]]] = []

    def _fake_search(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start
        captured.append((spec, kwargs))
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=99, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search)
    sess = _MockSession(_make_state(room_id=0xACB3, samus_x=200, samus_y=600))
    future = time.monotonic() + 30.0
    ok, frames, detail = skills.climb_wall_jump_leg(
        sess,
        [(200, 600), (200, 300)],
        (200, 300),
        goal_kind="item",
        goal="power_bombs",
        goal_items=5,
        goal_words=((0xD872, 1, 0x0004),),
        include_shoot=True,
        rom_path="/tmp/test.sfc",
        deadline=future,
    )
    assert (ok, frames, detail) == (True, 2, "ok")
    assert len(captured) == 1
    spec, kw = captured[0]
    assert spec.goal == "power_bombs"
    assert spec.goal_items == 5
    assert spec.goal_words == ((0xD872, 1, 0x0004),)
    assert "X" in spec.chords
    assert "R+X" in spec.chords
    assert (skills.ADDR_PROJECTILE_COUNT, 1) in spec.watch
    assert kw.get("deadline") == future

    # Expired deadline returns immediately without invoking beam_search.
    called = False

    def _never(*_a: Any, **_kw: Any) -> list[beam.BeamHit]:
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(beam, "beam_search", _never)
    ok2, frames2, detail2 = skills.climb_wall_jump_leg(
        sess, [(200, 600), (200, 300)], (200, 300), deadline=time.monotonic() - 1.0
    )
    assert (ok2, frames2, detail2) == (False, 0, "deadline_exceeded")
    assert called is False


def test_skills_respect_deadline_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    past = time.monotonic() - 1.0
    sess = _MockSession(_make_state(room_id=0x91F8, samus_x=1152, samus_y=1088, health=30, max_health=99))
    assert skills.use_refill_station(sess, (1152, 1088), station_kind="ship", deadline=past) == (False, 0, "deadline_exceeded")
    assert skills.board_and_ride_elevator(sess, (1152, 1088), 0x91F8, deadline=past) == (False, 0, "deadline_exceeded")
    assert skills.open_locked_door_at_cap(sess, (128, 128), "red", deadline=past) == (False, 0)
    assert skills.clear_gray_door_room(sess, exit_x=480, deadline=past) == (False, 0, "deadline_exceeded")
    assert skills.farm_health_or_ammo(sess, deadline=past) == (False, 0, "deadline_exceeded")


@pytest.mark.rom
def test_rom_seed3_ship_refill_from_return_tape() -> None:
    """Fast ROM regression: replay seed3_return_buttons.npy[:4792] and refill at Gunship."""
    import json
    from pathlib import Path
    import subprocess
    import sys
    from retro_harness import fastcore

    if not fastcore.available():
        pytest.skip("fast core not built")
    root = Path(__file__).resolve().parents[3]
    rom = root / "roms" / "maprando" / "seed_3" / "maprando_basic_seed3.sfc"
    state = root / "roms" / "maprando" / "seed_3" / "boot_landing.state"
    tape = root / "snes" / "super_metroid" / "recordings" / "maprando_bench" / "agy_20261212" / "seed3_return_buttons.npy"
    if not (rom.is_file() and state.is_file() and tape.is_file()):
        pytest.skip("seed 3 ROM, boot state, or seed3_return_buttons.npy not present")

    script = f"""
if __name__ == "__main__":
    import json
    from pathlib import Path
    import numpy as np
    from retro_harness.actions import buttons
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.runner import MapRandoSession
    from super_metroid.maprando import skills

    rom = Path({str(rom)!r}).resolve()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(read_state_bytes(Path({str(state)!r})))
    sess = MapRandoSession(env)
    arr = np.load(Path({str(tape)!r}))[:4792]
    for row in arr:
        sess.step(row, "replay")
    hp_before = int(sess.state.health)
    ok, frames, detail = skills.use_refill_station(sess, (1152, 1088), station_kind="ship")
    x_after = int(sess.state.samus_x)
    hp_after = int(sess.state.health)
    max_hp = int(sess.state.max_health)
    pb_after = int(sess.state.power_bombs)
    max_pb = int(sess.state.max_power_bombs)
    # Confirm control is restored after undocking by running right for 42 frames.
    run_r = buttons("RIGHT", "B")
    for _ in range(42):
        sess.step(run_r, "control_check")
    x_moved = int(sess.state.samus_x)
    print(json.dumps({{
        "hp_before": hp_before,
        "ok": ok,
        "frames": frames,
        "detail": detail,
        "hp_after": hp_after,
        "max_hp": max_hp,
        "pb_after": pb_after,
        "max_pb": max_pb,
        "x_after": x_after,
        "x_moved": x_moved,
    }}))
"""
    proc = subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True, timeout=60)
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["ok"] is True, out
    assert out["hp_after"] == out["max_hp"]
    assert out["pb_after"] == out["max_pb"]
    assert out["x_moved"] > out["x_after"] + 40
