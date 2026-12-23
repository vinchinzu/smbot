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


def test_is_standing_pose_and_low_state_reject_unmorph_transition() -> None:
    assert skills._is_standing_pose(0x3D) is False
    assert skills._is_standing_pose(0x3E) is False
    assert skills._is_low_state(_make_state(pose=0x3D, movement_type=0)) is True
    assert skills._is_low_state(_make_state(pose=0x01, movement_type=0x05)) is True
    assert skills._is_low_state(_make_state(pose=0x01, movement_type=0x00)) is False


def test_find_elevated_bomb_tunnel_skips_dead_end_backed_by_solid() -> None:
    clip = np.zeros((10, 12), dtype=np.uint8)
    # Real tunnel at (6, 3): solid above/below, open left with no floor below, open right.
    clip[2, 6] = 0x8
    clip[3, 6] = 0xF
    clip[4, 6] = 0x8
    clip[3, 7] = 0x5
    # Closer dead-end at (6, 5): backed by solid 0x8 at (7, 5) -> must be ignored!
    clip[4, 6] = 0x8
    clip[5, 6] = 0xF
    clip[6, 6] = 0x8
    clip[5, 7] = 0x8
    cd = ram.RoomClipdata(width=12, height=10, clip=clip, bts=np.zeros_like(clip))
    found = skills._find_elevated_bomb_tunnel(cd, (32, 96), (176, 96))
    assert found == (6, 3, 1)


def test_find_elevated_bomb_tunnel_accepts_recessed_zigzag_mouth() -> None:
    clip = np.zeros((10, 14), dtype=np.uint8)
    # Recessed 1-tile-tall tunnel: open shaft at x=4, tunnel floor at x=5..7, bomb block at x=8.
    for x in (5, 6, 7, 8):
        clip[3, x] = 0x8
        clip[5, x] = 0x8
    clip[4, 8] = 0xF
    cd = ram.RoomClipdata(width=14, height=10, clip=clip, bts=np.zeros_like(clip))
    # Start on the left of the shaft mouth, target above-left (zig-zag route).
    found = skills._find_elevated_bomb_tunnel(cd, (80, 112), (48, 32))
    assert found == (8, 4, 1)


def test_clear_pb_wall_nearby_selects_pb_morphs_and_opens_wall() -> None:
    env = _FakeEnv(width=20, height=12)
    env.set_tile_clip(10, 6, 0xF)
    pb_fuse = -1

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal pb_fuse
        st = s.state
        if "DOWN" in newly and st.pose not in MORPH_POSES:
            return replace(st, pose=30, movement_type=4)
        if "X" in newly and st.pose in MORPH_POSES and st.selected_item == skills.WEAPON_POWER_BOMB and st.power_bombs > 0:
            pb_fuse = 5
            return replace(st, power_bombs=st.power_bombs - 1)
        if pb_fuse > 0:
            pb_fuse -= 1
            if pb_fuse == 0:
                env.set_tile_clip(10, 6, 0x0)
        if "UP" in btns and st.pose in MORPH_POSES:
            return replace(st, pose=0, movement_type=0)
        return st

    sess = _MockSession(
        _make_state(samus_x=150, samus_y=104, power_bombs=3, max_power_bombs=5, equipped_items=ram.MORPH_BALL_MASK),
        env=env,
        on_step=_on_step,
    )
    used = skills.clear_pb_wall_nearby(sess, (168, 104), wall_check_blk=(10, 6))
    assert used > 0
    assert sess.state.power_bombs == 2
    assert sess.state.selected_item == skills.WEAPON_BEAM
    assert skills._read_cap_clip(sess, (168, 104)) == 0x0


def test_use_refill_station_drops_off_pedestal_and_nudges_missile_pod() -> None:
    env = _FakeEnv(width=16, height=16)
    # Missile refill PLM 0xB6EB at (9, 10) -> px (152, 168).
    env.set_plm(0, 0xB6EB, 9, 10)

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        _ = newly
        st = s.state
        sx, sy = st.samus_x, st.samus_y
        if "RIGHT" in btns:
            sx += 2
        elif "LEFT" in btns:
            sx -= 2
        # Walking past x=178 drops off the pedestal top (y=139) onto the floor (y=171).
        if sx >= 178 and sy < 171:
            sy = 171
        # Trigger refill once on the floor at the right side of the pod.
        if sy >= 168 and 172 <= sx <= 184:
            return replace(st, samus_x=sx, samus_y=sy, missiles=st.max_missiles)
        return replace(st, samus_x=sx, samus_y=sy)

    sess = _MockSession(
        _make_state(room_id=0xA641, samus_x=176, samus_y=139, health=99, max_health=99, missiles=0, max_missiles=5),
        env=env,
        on_step=_on_step,
    )
    ok, frames, detail = skills.use_refill_station(sess, (177, 171), station_kind="missile", max_frames=120)
    assert (ok, detail) == (True, "ok")
    assert frames > 0
    assert sess.state.missiles == 5
    assert sess.state.samus_y == 171


def test_is_morphed_state_covers_spring_ball_movement_types() -> None:
    # Spring Ball airborne morph pose 0x7E (126) is not in MORPH_POSES, only mtype 0x13.
    st_sb = _make_state(pose=0x7E, movement_type=0x13)
    assert skills._is_morphed_state(st_sb) is True
    assert skills._is_low_state(st_sb) is True
    assert skills._is_morphed_state(_make_state(pose=0x01, movement_type=0x00)) is False


def test_board_and_ride_elevator_unmorphs_spring_ball_before_trigger() -> None:
    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        _ = newly
        st = s.state
        if st.movement_type == 0x12 and "UP" in btns:
            return replace(st, pose=0x00, movement_type=0x00)
        if st.movement_type == 0x00 and "DOWN" in btns and st.room_id == 0x9E9F:
            return replace(st, room_id=0x9AD9, pose=0x00, movement_type=0x00)
        return st

    sess = _MockSession(
        _make_state(room_id=0x9E9F, samus_x=1335, samus_y=669, pose=128, movement_type=0x12),
        on_step=_on_step,
    )
    ok, frames, detail = skills.board_and_ride_elevator(sess, (1335, 669), 0x9E9F, direction="DOWN")
    assert (ok, detail) == (True, "ok")
    assert frames > 0
    assert sess.state.room_id == 0x9AD9


def test_aim_buttons_and_open_locked_door_side_hatch_guards() -> None:
    # Close to a top-tile side-hatch PLM (dx=12, dy=-35): must aim RIGHT, never UP.
    st_close = _make_state(samus_x=220, samus_y=1163)
    assert skills._aim_buttons_for_cap(st_close, (232, 1128), "right") == ("right", ("RIGHT",))
    # Beneath a ceiling hatch offset horizontally (dx=-36, dy=-28): must aim UP, never LEFT.
    assert skills._aim_buttons_for_cap(_make_state(samus_x=140, samus_y=68), (104, 40), "up") == ("up", ("UP",))
    # Below the raised door ledge (y=1200 > 1128 + 64): must abort without wasting Missiles.
    env = _FakeEnv(width=20, height=80)
    env.set_tile_clip(14, 70, 0xC)
    env.set_plm(0, 0xC88A, 14, 70)
    sess_low = _MockSession(
        _make_state(samus_x=196, samus_y=1200, missiles=5, super_missiles=0),
        env=env,
    )
    ok, _ = skills.open_locked_door_at_cap(sess_low, (232, 1128), "red", door_direction="right")
    assert ok is False
    assert sess_low.state.missiles == 5


def test_find_pb_morph_chimney_skips_passable_lower_floor_and_exclude() -> None:
    # Mirrors Botwoon Energy Tank Room: cols 11 & 3 blocked on cy+1; col 7 open on cy+1.
    clip = np.zeros((8, 16), dtype=np.uint8)
    clip[:3, :] = 0x8
    clip[6:, :] = 0x8
    # Row 4 walls flanking necks at cols 3, 7, 11
    clip[4, :] = 0x8
    clip[4, 3] = 0x0
    clip[4, 7] = 0x0
    clip[4, 11] = 0x0
    # Upper floor wall blocks between col 3 and 7
    clip[3, 4:7] = 0x8
    # Lower floor wall blocks left of col 11 and col 3, open left of col 7
    clip[5, 10] = 0x8
    clip[5, 2] = 0x8
    cd = SimpleNamespace(clip=clip, width=16, height=8)
    assert skills._find_pb_morph_chimney(cd, (14 * 16 + 8, 5 * 16 + 8), (1 * 16 + 8, 3 * 16 + 8)) == (11, 4, -1)
    assert skills._find_pb_morph_chimney(
        cd, (11 * 16 + 8, 3 * 16 + 8), (1 * 16 + 8, 3 * 16 + 8), exclude={(11, 4)}
    ) == (3, 4, -1)

    # Also accepts a chimney whose lower corridor hits a wall 3 tiles ahead while
    # the upper exit corridor stays open straight to target_bx (like col 54 -> col 50).
    clip2 = np.zeros((8, 12), dtype=np.uint8)
    clip2[:3, :] = 0x8
    clip2[6:, :] = 0x8
    clip2[4, :] = 0x8
    clip2[4, 6] = 0x0
    clip2[5, 3] = 0x8  # wall on lower row; upper row 3 stays open past col 3 to col 2
    cd2 = SimpleNamespace(clip=clip2, width=12, height=8)
    assert skills._find_pb_morph_chimney(cd2, (8 * 16 + 8, 5 * 16 + 8), (2 * 16 + 8, 5 * 16 + 8)) == (6, 4, -1)


def test_climb_pb_morph_chimney_uses_regular_bombs(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import reactive_nav

    monkeypatch.setattr(
        reactive_nav, "run_reactive_nav", lambda *_a, **_kw: SimpleNamespace(reached=True)
    )
    env = _FakeEnv(width=16, height=10)
    # Chimney neck at (8, 4), floor at y=6 -> floor_px=(136, 91), top_y=60, exit_x=120
    laid_bomb = False

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal laid_bomb
        _ = newly
        st = s.state
        if "DOWN" in btns and st.movement_type != 0x04:
            return replace(st, pose=0x1D, movement_type=0x04)
        if st.movement_type == 0x04 and "X" in btns and st.selected_item == skills.WEAPON_BEAM:
            laid_bomb = True
            return st
        if laid_bomb and st.samus_y > 56:
            return replace(st, samus_y=st.samus_y - 10)
        if st.samus_y <= 60 and "LEFT" in btns:
            return replace(st, samus_x=st.samus_x - 4)
        return st

    sess = _MockSession(
        _make_state(
            samus_x=136, samus_y=91, pose=0x1D, movement_type=0x04,
            collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
            equipped_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK,
            power_bombs=0, selected_item=skills.WEAPON_BEAM,
        ),
        env=env,
        on_step=_on_step,
    )
    ok, frames, detail = skills.climb_pb_morph_chimney(sess, (8, 4), -1)
    assert (ok, detail) == (True, "ok")
    assert laid_bomb is True
    assert frames > 0
    assert sess.state.samus_x <= 120
    assert sess.state.samus_y <= 60


def test_find_and_open_green_gate_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import reactive_nav

    monkeypatch.setattr(
        reactive_nav, "run_reactive_nav", lambda *_a, **_kw: SimpleNamespace(reached=True)
    )
    env = _FakeEnv(width=30, height=12)
    env.set_tile_clip(23, 5, 0xC)
    env.set_tile_bts(23, 5, 0x4B)
    for gy in range(6, 10):
        env.set_tile_clip(22, gy, 0xC)
        env.set_tile_bts(22, gy, 0x10)
    env.set_tile_clip(23, 10, 0x8)
    cd = ram.read_room_clipdata(env)
    # Only matches when start is on the switch side (right) and target is across the gate (left).
    assert skills._find_green_gate_switch(cd, (28 * 16, 139), (4 * 16, 139)) == ((23, 5), (22, 6))
    assert skills._find_green_gate_switch(cd, (4 * 16, 139), (28 * 16, 139)) is None

    aim_frames = 0

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal aim_frames
        _ = newly
        st = s.state
        if "UP" in btns and "X" not in btns:
            aim_frames += 1
        if "UP" in btns and "X" in btns and st.selected_item == skills.WEAPON_SUPER and st.super_missiles > 0:
            assert aim_frames >= 4
            for gy in range(6, 10):
                s.env.set_tile_clip(22, gy, 0x0)
            return replace(st, super_missiles=st.super_missiles - 1)
        return st

    sess = _MockSession(
        _make_state(samus_x=23 * 16 + 8, samus_y=139, super_missiles=1, selected_item=skills.WEAPON_BEAM),
        env=env,
        on_step=_on_step,
    )
    ok, frames, detail = skills.open_green_gate_switch(sess, (23, 5), (22, 6))
    assert (ok, detail) == (True, "ok")
    assert frames > 0
    assert sess.state.super_missiles == 0
    assert sess.state.selected_item == skills.WEAPON_BEAM

    # Also verify bts=0x47 gate switch opens with free Beam (0 Supers spent!).
    env.set_tile_bts(23, 5, 0x47)
    for gy in range(6, 10):
        env.set_tile_clip(22, gy, 0xC)
        env.set_tile_bts(22, gy, 0x10)

    def _on_beam_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        _ = newly
        st = s.state
        if "UP" in btns and "X" in btns and st.selected_item == skills.WEAPON_BEAM:
            for gy in range(6, 10):
                s.env.set_tile_clip(22, gy, 0x0)
        return st

    sess_b = _MockSession(
        _make_state(samus_x=23 * 16 + 8, samus_y=139, super_missiles=0, selected_item=skills.WEAPON_BEAM),
        env=env,
        on_step=_on_beam_step,
    )
    ok_b, _, detail_b = skills.open_green_gate_switch(sess_b, (23, 5), (22, 6))
    assert (ok_b, detail_b) == (True, "ok")
    assert sess_b.state.super_missiles == 0


def test_farm_health_or_ammo_approaches_distant_enemy(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import reactive_nav

    nav_targets: list[tuple[int, int]] = []
    sweep_exits: list[int] = []

    def _fake_nav(sess: _MockSession, tgt: tuple[int, int], **_kw: object) -> SimpleNamespace:
        nav_targets.append(tgt)
        sess.state = replace(sess.state, samus_x=780, samus_y=1350)
        sess.frame += 120
        return SimpleNamespace(reached=True)

    def _fake_sweep(_sess: _MockSession, **kw: object) -> int:
        sweep_exits.append(int(kw["exit_x"]))  # type: ignore[arg-type]
        return 90

    monkeypatch.setattr(skills, "enemies_from_ram", lambda _buf: [SimpleNamespace(x=800, y=1353, hp=9)])
    monkeypatch.setattr(reactive_nav, "run_reactive_nav", _fake_nav)
    monkeypatch.setattr(skills.beam, "sweep_drops", _fake_sweep)

    sess = _MockSession(_make_state(room_id=0x9D19, samus_x=42, samus_y=2421, health=30, max_health=199), env=_FakeEnv())
    ok, used, detail = skills.farm_health_or_ammo(sess, rom_path="dummy.sfc")
    assert (ok, detail) == (True, "ok")
    assert nav_targets == [(800, 1353)]
    assert sweep_exits == [780]
    assert used == 210


def test_open_locked_door_down_floor_hatch_hops_and_shoots_down() -> None:
    env = _FakeEnv(width=16, height=20)
    cap_bx, cap_by = 6, 12
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)
    env.set_tile_clip(cap_bx, cap_by, 0xC)
    env.set_plm(0, 0xC896, cap_bx, cap_by)
    assert skills._aim_buttons_for_cap(_make_state(samus_x=136, samus_y=171), cap_px, "down") == ("down", ("DOWN",))

    hopped = False
    shot_down_airborne = False

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal hopped, shot_down_airborne
        _ = newly
        st = s.state
        if "A" in btns and st.vertical_direction == 0:
            hopped = True
            return replace(st, vertical_direction=1, samus_y=st.samus_y - 12)
        if st.vertical_direction != 0 and "DOWN" in btns and "X" in btns and st.selected_item == skills.WEAPON_SUPER:
            shot_down_airborne = True
            s.env.set_tile_clip(cap_bx, cap_by, 0x0)
            s.env.set_plm(0, 0, cap_bx, cap_by)
            return replace(st, super_missiles=st.super_missiles - 1)
        return st

    sess = _MockSession(
        _make_state(samus_x=136, samus_y=171, super_missiles=1, missiles=0, selected_item=skills.WEAPON_BEAM),
        env=env,
        on_step=_on_step,
    )
    ok, frames = skills.open_locked_door_at_cap(sess, cap_px, "red", door_direction="down")
    assert ok is True
    assert hopped is True
    assert shot_down_airborne is True
    assert sess.state.super_missiles == 0
    assert frames > 0


def test_cross_big_boy_room_tolerates_1hp_drain_and_hands_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import reactive_nav

    nav_called: list[tuple[int, int]] = []

    def _fake_nav(sess: _MockSession, tgt: tuple[int, int], **_kw: object) -> SimpleNamespace:
        nav_called.append(tgt)
        sess.state = replace(sess.state, room_id=0xA7DE, samus_x=40)
        return SimpleNamespace(reached=True)

    monkeypatch.setattr(reactive_nav, "run_reactive_nav", _fake_nav)

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        _ = newly
        st = s.state
        hp = 1 if st.samus_x <= 520 else st.health
        nx = st.samus_x - 20 if "LEFT" in btns else st.samus_x
        return replace(st, samus_x=nx, health=hp)

    sess = _MockSession(
        _make_state(room_id=0xDCB1, samus_x=600, samus_y=139, health=284, max_health=399),
        env=_FakeEnv(),
        on_step=_on_step,
    )
    ok, frames, detail = skills.cross_big_boy_room(sess)
    assert (ok, detail) == (True, "ok")
    assert nav_called == [(8, 136)]
    assert sess.state.room_id == 0xA7DE
    assert sess.state.health == 1
    assert frames > 0


def test_open_locked_door_up_ceiling_hatch_aims_up_and_guards_offscreen() -> None:
    env = _FakeEnv(width=16, height=40)
    cap_bx, cap_by = 6, 2
    cap_px = (cap_bx * 16 + 8, cap_by * 16 + 8)
    env.set_tile_clip(cap_bx, cap_by, 0xC)
    env.set_plm(0, 0xC89C, cap_bx, cap_by)

    aim_before_fire = 0
    fired = 0

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal aim_before_fire, fired
        _ = newly
        st = s.state
        if "UP" in btns and "X" not in btns and fired == 0:
            aim_before_fire += 1
        if "UP" in btns and "X" in btns and st.selected_item == skills.WEAPON_MISSILE:
            fired += 1
            if fired == 1:
                assert aim_before_fire >= 2
            # Drop Samus far offscreen after the first shot to verify we abort without burning ammo.
            return replace(st, missiles=st.missiles - 1, samus_y=st.samus_y + 200)
        return st

    sess = _MockSession(
        _make_state(samus_x=128, samus_y=92, missiles=10, super_missiles=0, selected_item=skills.WEAPON_BEAM),
        env=env,
        on_step=_on_step,
    )
    ok, _ = skills.open_locked_door_at_cap(sess, cap_px, "red", door_direction="up")
    assert ok is False
    assert sess.state.missiles >= 8  # never burns remaining Missiles offscreen


def test_search_ceiling_hatch_closed_loop_fast_path_and_beam_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Case A: Fast restore-free closed-loop ascent opens blue ceiling cap at y=2 and enters y=0 door
    # WITHOUT calling beam.beam_search and with ZERO live restores!
    env = _FakeEnv(width=16, height=12)
    for bx in (6, 7, 8, 9):
        env.set_tile_clip(bx, 0, 0x9)
        env.set_tile_clip(bx, 2, 0xC)

    beam_calls = 0

    def _boom_beam(*_a: Any, **_kw: Any) -> list[Any]:
        nonlocal beam_calls
        beam_calls += 1
        return []

    monkeypatch.setattr(beam, "beam_search", _boom_beam)

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        if int(st.room_id) != 0xD5A7:
            return st
        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
        if "UP" in btns and "X" in newly and 96 <= x <= 160:
            for bx in (6, 7, 8, 9):
                s.env.set_tile_clip(bx, 2, 0x0)
        if "RIGHT" in btns:
            x += 4
        elif "LEFT" in btns:
            x -= 4
        if vd == 0 and "A" in newly:
            vd = 1
        if vd == 1 and "A" in btns:
            y -= 8
        elif y < 107:
            y = min(107, y + 4)
            vd = 0 if y >= 107 else 2
        if y <= 24 and 96 <= x <= 160 and int(s.env.wram[ram.ADDR_LEVEL_DATA + 2 * (2 * 16 + 7) + 1] >> 4) == 0:
            return replace(st, room_id=0xD408, samus_x=128, samus_y=2502, game_state=ram.GS_ORDINARY, door_transition=0)
        return replace(st, samus_x=x, samus_y=y, vertical_direction=vd)

    sess = _MockSession(
        _make_state(room_id=0xD5A7, samus_x=120, samus_y=107, equipped_items=ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK),
        env=env,
        on_step=_on_step,
    )
    used = skills.search_ceiling_hatch(sess, (136, 8), rom_path="/tmp/fake.sfc", jobs=1, deadline=None, log=None)
    assert used > 0
    assert beam_calls == 0
    assert sess.env.em.restores == []
    assert sess.state.room_id == 0xD408

    # Case B: When closed-loop cannot exit, restores snapshot and falls back to beam.beam_search.
    env_b = _FakeEnv(width=16, height=12)
    env_b.set_tile_clip(8, 2, 0xC)

    def _fake_beam_ok(*_a: Any, **_kw: Any) -> list[beam.BeamHit]:
        nonlocal beam_calls
        beam_calls += 1
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=99, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_beam_ok)
    monkeypatch.setattr(skills, "_wait_door_transition", lambda *a, **kw: (True, 0))
    sess_b = _MockSession(_make_state(room_id=0xD5A7, samus_x=120, samus_y=107), env=env_b)
    used_b = skills.search_ceiling_hatch(sess_b, (136, 8), rom_path="/tmp/fake.sfc", jobs=1, deadline=None, log=None)
    assert used_b == 2
    assert beam_calls == 1
    assert len(sess_b.env.em.restores) == 1

    # Case C: allow_beam_fallback=False (live mode) NEVER calls set_state or beam.beam_search on fail!
    env_c = _FakeEnv(width=16, height=12)
    env_c.set_tile_clip(8, 2, 0xC)
    beam_calls_before = beam_calls
    sess_c = _MockSession(_make_state(room_id=0xD5A7, samus_x=120, samus_y=107), env=env_c)
    used_c = skills.search_ceiling_hatch(
        sess_c, (136, 8), rom_path="/tmp/fake.sfc", jobs=1, deadline=None, log=None,
        allow_beam_fallback=False,
    )
    assert used_c == 0
    assert beam_calls == beam_calls_before
    assert sess_c.env.em.restores == []


def test_boosted_run_to_delays_door_shots_until_near_exit() -> None:
    shot_xs: list[int] = []

    def _on_step(s: _MockSession, btns: set[str], _newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        if "X" in btns:
            shot_xs.append(int(st.samus_x))
        nx = int(st.samus_x) + (12 if "RIGHT" in btns else 0)
        if nx >= 1780:
            return replace(st, room_id=0x957D, samus_x=40, game_state=ram.GS_ORDINARY, door_transition=0)
        return replace(st, samus_x=nx)

    sess = _MockSession(
        _make_state(room_id=0xD7E4, samus_x=40, samus_y=155, health=299, max_health=299),
        env=_FakeEnv(),
        on_step=_on_step,
    )
    used = skills.boosted_run_to(sess, 1784, short_charge=False, cross_door=True, deadline=None)
    assert used > 0
    assert sess.state.room_id == 0x957D
    assert sess.env.em.restores == []
    # Never fires mid-runway (where Ice Beam freezes enemies); only fires within 220px of target_x.
    assert shot_xs and all(x >= 1784 - 220 for x in shot_xs)


def test_cross_mission_impossible_lower_and_prepare_room_approach_dispatch() -> None:
    env = _FakeEnv(width=32, height=32)
    env.set_tile_clip(2, 26, 0xF)
    env.set_tile_bts(2, 26, 0x04)
    env.set_enemy(0, skills._ENEMY_RISING_SHUTTER, 56, 400, hp=20)
    shutter_y = [400]
    down_edges = [0]

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        x, y, pose, mtype = int(st.samus_x), int(st.samus_y), int(st.pose), int(st.movement_type)
        # Morph / unmorph handling
        if "DOWN" in newly and pose not in MORPH_POSES:
            down_edges[0] += 1
            if down_edges[0] >= 2:
                pose, mtype = 29, 4
        elif "UP" in newly and pose in MORPH_POSES and x >= 448:
            pose, mtype = 0, 0
        # Phase 1: walk left to shutter lip x=69, lift shutter via X bombs, bomb (2,26), drop to y=456!
        if y < 448 and x <= 120:
            if "X" in newly and pose in MORPH_POSES:
                if x <= 60:
                    s.env.set_tile_clip(2, 26, 0x0)
                else:
                    shutter_y[0] = max(360, shutter_y[0] - 20)
                    s.env.set_enemy(0, skills._ENEMY_RISING_SHUTTER, 56, shutter_y[0], hp=20)
            if "LEFT" in btns:
                if x > 69:
                    x = max(69, x - 6)
                    y = 395 if pose not in MORPH_POSES else 409
                elif shutter_y[0] <= 386:
                    c26 = int(s.env.wram[ram.ADDR_LEVEL_DATA + 2 * (26 * 32 + 2) + 1] >> 4)
                    if x > 54:
                        x, y = max(54, x - 6), 425
                    elif c26 == 0:
                        x, y = 37, 456
        else:
            # Phase 2: roll right to x=408, IBJ up chimney to y=392, exit neck to x>=452 and stand!
            if "RIGHT" in btns and (y >= 440 or y <= 396):
                x = min(408, x + 12) if y >= 440 else min(456, x + 8)
            elif "LEFT" in btns and y > 396:
                x = max(408, x - 2)
            if "X" in newly and 404 <= x <= 412 and y > 396:
                y = max(392, y - 24)
        return replace(st, samus_x=x, samus_y=y, pose=pose, movement_type=mtype, vertical_direction=0)

    sess = _MockSession(
        _make_state(
            room_id=0x9E11, samus_x=114, samus_y=368, health=12,
            equipped_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
            collected_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK,
        ),
        env=env,
        on_step=_on_step,
    )
    caps = skills.InventoryCaps(morph=True, bombs=True, space_jump=True)
    name, used = skills.prepare_room_approach(
        sess, (504, 392), goal_kind="door", caps=caps, needs_bomb=True, deadline=None,
    )
    assert name == "mission_impossible_lower"
    assert used > 0
    assert sess.env.em.restores == []
    assert sess.state.samus_x >= 448
    assert sess.state.samus_y <= 406
    assert sess.state.pose == 0
    assert sess.state.health == 12


def test_climb_crab_hole_chute_waits_for_n1_doorway_crabs_when_no_screw(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without Screw Attack heading to n1 (x<=64), wait on the upper-right shelf until crabs clear."""
    from super_metroid.routes import controller_common

    def _fake_fly_gates(session: Any, gates: Any, **_kw: Any) -> None:
        gx, gy = gates[-1]
        session.state = replace(session.state, samus_x=gx, samus_y=gy, vertical_direction=1, velocity_y=3)
        session.frame += 5

    def _fake_stand_fully(session: Any, **_kw: Any) -> ram.SuperMetroidState:
        session.state = replace(session.state, pose=0, movement_type=0, vertical_direction=0)
        return session.state

    monkeypatch.setattr(controller_common, "fly_gates", _fake_fly_gates)
    monkeypatch.setattr(controller_common, "stand_fully", _fake_stand_fully)

    env = _FakeEnv()
    env.set_enemy(0, 0xD77F, 48, 150, hp=200)
    wait_ticks = [0]

    def _on_step(s: _MockSession, btns: set[str], _newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
        if "RIGHT" in btns and "A" in btns:
            return replace(st, samus_x=160, samus_y=190, vertical_direction=0)
        if "A" in btns and "LEFT" in btns:
            return replace(st, samus_x=147, samus_y=148, vertical_direction=1)
        wait_ticks[0] += 1
        if wait_ticks[0] >= 25:
            # Crab climbs to the ceiling, clearing the n1 doorway corridor.
            s.env.set_enemy(0, 0xD77F, 56, 80, hp=200)
        if "RIGHT" in btns:
            return replace(st, samus_x=min(180, x + 8), samus_y=183, vertical_direction=0)
        return replace(st, samus_y=183, vertical_direction=0)

    sess = _MockSession(
        _make_state(
            room_id=0xD21C, samus_x=39, samus_y=373, health=27,
            equipped_items=ram.MORPH_BALL_MASK | ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK,
        ),
        env=env,
        on_step=_on_step,
    )
    used = skills._climb_crab_hole_chute(sess, target_px=(8, 136), deadline=None)
    assert used > 0
    assert wait_ticks[0] >= 25
    assert sess.state.samus_x >= 170
    assert sess.env.em.restores == []

    # With Screw Attack, no waiting occurs even when a crab is in the doorway.
    env2 = _FakeEnv()
    env2.set_enemy(0, 0xD77F, 48, 150, hp=200)
    wait_ticks_screw = [0]

    def _on_step_screw(s: _MockSession, btns: set[str], _newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        if "RIGHT" in btns and "A" in btns:
            return replace(st, samus_x=160, samus_y=190, vertical_direction=0)
        if "A" in btns and "LEFT" in btns:
            return replace(st, samus_x=147, samus_y=148, vertical_direction=1)
        wait_ticks_screw[0] += 1
        return st

    sess2 = _MockSession(
        _make_state(
            room_id=0xD21C, samus_x=39, samus_y=373, health=99,
            equipped_items=ram.MORPH_BALL_MASK | ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK | ram.SCREW_ATTACK_MASK,
        ),
        env=env2,
        on_step=_on_step_screw,
    )
    used2 = skills._climb_crab_hole_chute(sess2, target_px=(8, 136), deadline=None)
    assert used2 > 0
    assert wait_ticks_screw[0] == 3  # only the 3 air-morph frames, zero shelf wait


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


def test_prepare_room_approach_ice_beam_gate_room_without_gravity(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.rooms import pathfind

    calls: list[tuple[Any, ...]] = []

    def fake_boosted(session: Any, target_x: int, *, short_charge: bool, cross_door: bool, deadline: Any, live_mode: bool = False) -> int:
        calls.append((target_x, short_charge, cross_door, live_mode))
        return 139

    monkeypatch.setattr(skills, "boosted_run_to", fake_boosted)
    sess = _MockSession(
        _make_state(
            room_id=0xA815,
            samus_x=1749,
            samus_y=647,
            equipped_items=ram.SPEED_BOOSTER_MASK,
        )
    )
    caps = pathfind.InventoryCaps(speed_booster=True, gravity=False)
    name, used = skills.prepare_room_approach(
        sess, (784, 640), goal_kind="door", caps=caps, needs_bomb=False, deadline=None,
    )
    assert name == "ice_gate_speed_through"
    assert used == 139
    assert calls == [(940, False, False, True)]


def test_break_grapple_block_overhead_restore_free() -> None:
    env = _FakeEnv(width=16, height=16)
    env.set_tile_clip(6, 6, 0xE)
    env.set_tile_bts(6, 6, 0x02)

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        if "SELECT" in newly:
            nxt = (int(st.selected_item) + 1) % 5
            return replace(st, selected_item=nxt)
        if "Y" in newly:
            return replace(st, selected_item=0)
        if int(st.selected_item) == skills.WEAPON_GRAPPLE and "X" in btns and ("R" in btns or "L" in btns):
            env.set_tile_clip(6, 6, 0x0)
            env.set_tile_bts(6, 6, 0x00)
        return st

    sess = _MockSession(
        _make_state(
            room_id=0xD646,
            samus_x=10 * 16 + 4,
            samus_y=10 * 16 + 4,
            equipped_items=ram.GRAPPLE_MASK,
        ),
        env=env,
        on_step=_on_step,
    )
    ok, used, detail = skills.break_grapple_block_overhead(sess, (6 * 16 + 8, 2 * 16 + 8), deadline=None)
    assert ok is True
    assert used > 0
    assert detail == "ok"
    assert sess.state.selected_item == skills.WEAPON_BEAM


def test_aim_shoot_chord_angles_down_for_low_floor_enemies_and_respects_hold_dir() -> None:
    from retro_harness.controls import SNES_L, SNES_LEFT, SNES_RIGHT, SNES_X

    # Floor enemy 17px below Samus (Puyo/Zoa/Choot): must press L (angle down) + X.
    act_move = skills._aim_shoot_chord(-28, 17, fire=True, hold_dir=True)
    assert act_move[SNES_LEFT] == 1 and act_move[SNES_L] == 1 and act_move[SNES_X] == 1
    # Stationary firing stance (hold_dir=False): aims down and fires without walking into contact.
    act_hold = skills._aim_shoot_chord(28, 14, fire=True, hold_dir=False)
    assert act_hold[SNES_RIGHT] == 0 and act_hold[SNES_L] == 1 and act_hold[SNES_X] == 1


def test_climb_wall_jump_leg_multi_turn_caps_lookahead_and_adds_enemy_rewards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[beam.BeamSpec] = []

    def _fake_search(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start, kwargs
        captured.append(spec)
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=19, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search)
    monkeypatch.setattr(skills, "_try_closed_loop_walljump_climb", lambda *a, **kw: (False, 0, "skip"))

    env = _FakeEnv(width=48, height=64)
    env.set_enemy(2, 0xDFBF, 438, 464, hp=20)
    guide = [
        (392, 504), (440, 488), (472, 472), (472, 360),
        (376, 344), (328, 296), (328, 232), (408, 232),
    ]
    sess = _MockSession(_make_state(room_id=0xB6EE, samus_x=369, samus_y=483, health=19), env=env)
    ok, _f, _det = skills.climb_wall_jump_leg(
        sess, guide, (408, 232), goal_kind="region", include_shoot=True,
    )
    assert ok is True
    spec = captured[-1]
    assert spec.lookahead_segs == 2
    assert spec.tube <= 64.0
    assert (skills.ADDR_PROJECTILE_COUNT, 1) in spec.watch
    assert (0x0F78 + 2 * 0x40 + 0x14, 1, 0, 40.0) in spec.reward


def test_detect_overhead_shot_blocks_catches_respawning_plm_and_adds_ux(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bubble Mountain regression: active 0xD064 respawn PLMs with 0x0 clip must still add U+X + reward."""
    captured: list[beam.BeamSpec] = []

    def _fake_search(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start, kwargs
        captured.append(spec)
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=29, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search)
    closed_loop_called = {"n": 0}

    def _spy_cl(*a: Any, **kw: Any) -> tuple[bool, int, str]:
        closed_loop_called["n"] += 1
        return False, 0, "skip"

    monkeypatch.setattr(skills, "_try_closed_loop_walljump_climb", _spy_cl)

    env = _FakeEnv(width=32, height=64)
    # Tiles (28,48) and (29,44) are temporarily broken (clip=0x0) with live 0xD064 respawn PLMs.
    env.set_plm(35, 0xD064, 28, 48, 0xE000)
    env.set_plm(36, 0xD064, 29, 44, 0xE000)
    guide = [(328, 952), (472, 952), (472, 824), (456, 760), (472, 696), (312, 536)]
    sess = _MockSession(_make_state(room_id=0xACB3, samus_x=328, samus_y=955, health=29), env=env)
    ok, _f, _det = skills.climb_wall_jump_leg(sess, guide, (312, 536), goal_kind="region")
    assert ok is True
    assert closed_loop_called["n"] == 0
    spec = captured[-1]
    assert "U+X" in spec.chords
    assert (skills.ADDR_PROJECTILE_COUNT, 1) in spec.watch
    addr_48 = ram.ADDR_LEVEL_DATA + 2 * (48 * 32 + 28)
    addr_44 = ram.ADDR_LEVEL_DATA + 2 * (44 * 32 + 29)
    reward_addrs = {r[0] for r in spec.reward}
    assert addr_48 in reward_addrs and addr_44 in reward_addrs


def test_climb_wall_jump_leg_enables_bounded_shoot_chords_for_kill_strat_or_enemies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[beam.BeamSpec] = []

    def _fake_search(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start, kwargs
        captured.append(spec)
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=19, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search)
    monkeypatch.setattr(skills, "_try_closed_loop_walljump_climb", lambda *a, **kw: (False, 0, "skip"))

    # Case 1: 'Kill' in strat_names enables bounded shoot + air-shoot chords even at full HP.
    env = _FakeEnv(width=32, height=48)
    env.set_enemy(1, 0xDFBF, 420, 380, hp=20)
    guide = [(400, 500), (440, 360), (408, 232)]
    sess = _MockSession(_make_state(room_id=0xB6EE, samus_x=400, samus_y=500, health=99), env=env)
    ok, _, _ = skills.climb_wall_jump_leg(
        sess, guide, (408, 232), goal_kind="region", strat_names=("Kill Enemies",),
    )
    assert ok is True
    spec = captured[-1]
    for c in ("L+X", "R+X", "L+A+X", "R+A+X", "U+X"):
        assert c in spec.chords
    assert (0x0F78 + 1 * 0x40 + 0x14, 1, 0, 40.0) in spec.reward

    # Case 2: Low HP (<=30) with enemy along climb corridor auto-enables shoot chords without explicit flag.
    sess_low = _MockSession(_make_state(room_id=0xB6EE, samus_x=400, samus_y=500, health=19), env=env)
    ok2, _, _ = skills.climb_wall_jump_leg(sess_low, guide, (408, 232), goal_kind="region")
    assert ok2 is True
    spec2 = captured[-1]
    assert "L+A+X" in spec2.chords and "U+X" in spec2.chords


def test_board_and_ride_elevator_waits_for_landing_pose_contact_and_hops_curb() -> None:
    """Elevator must wait out landing pose 0xA5 + $0E16==0, pulse fresh UP edge, and hop over a 1-tile curb."""
    env = _FakeEnv(width=32, height=48)
    env.set_enemy(0, skills._ENEMY_ELEVATOR, 128, 706, hp=0)
    env._write_u16(skills._ADDR_ELEVATOR_PROPERTIES, 0)
    curb_cleared = False
    land_ticks = 0
    ride_ticks = 0

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal curb_cleared, land_ticks, ride_ticks
        st = s.state
        if st.pose == POSE_ELEVATOR:
            ride_ticks += 1
            if ride_ticks == 3:
                return replace(st, room_id=0x962A, game_state=ram.GS_ORDINARY, door_transition=0, pose=0)
            return st
        if not curb_cleared:
            if "A" in btns and "RIGHT" in btns:
                curb_cleared = True
                return replace(st, samus_x=128, samus_y=683, pose=0xA5, velocity_x=0, vertical_direction=0)
            # Blocked horizontally by the 1-tile curb at x=104 until Samus hops!
            return st
        if st.pose == 0xA5:
            land_ticks += 1
            if land_ticks >= 2:
                env._write_u16(skills._ADDR_ELEVATOR_PROPERTIES, 1)
                return replace(st, pose=0x01)
            return st
        # Elevator requires NEWLY pressed UP only after $0E16 != 0 and standing pose.
        if "UP" in newly and env.wram[skills._ADDR_ELEVATOR_PROPERTIES] != 0 and st.pose == 0x01:
            return replace(st, pose=POSE_ELEVATOR)
        return st

    sess = _MockSession(
        _make_state(room_id=0x9E9F, samus_x=104, samus_y=699, velocity_x=0, vertical_direction=0),
        env=env,
        on_step=_on_step,
    )
    ok, frames, detail = skills.board_and_ride_elevator(sess, (128, 690), 0x9E9F, direction="UP", max_align_frames=80)
    assert ok is True
    assert detail == "ok"
    assert curb_cleared is True
    assert sess.state.room_id == 0x962A
    assert frames > 6


def test_farm_kill_keeps_burrowed_sand_foes_and_crouches_for_low_floor_enemies() -> None:
    """Burrowed sand foes (clip=0x8 with air above) are kept and low floor foes trigger crouch-shoot."""
    env = _FakeEnv(width=16, height=16)
    # Row 10 is solid/sand floor (0x8), rows 8..9 are open air (0x0).
    for bx in range(16):
        env.set_tile_clip(bx, 10, 0x8)
    # Slot 0: elevator (must be ignored).
    env.set_enemy(0, skills._ENEMY_ELEVATOR, 64, 150, hp=100)
    # Slot 1: low floor Puyo at (88, 154) — dy=+15 from Samus at (48, 139), dx=+40 -> crouch-shoot!
    env.set_enemy(1, 0xCFBF, 88, 154, hp=40)
    crouch_shots = 0

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal crouch_shots
        _ = newly
        st = s.state
        if "RIGHT" in btns and st.pose != 0x01:
            return replace(st, pose=0x01)
        if "DOWN" in btns and st.pose == 0x01:
            return replace(st, pose=0x27)
        if "UP" in btns and st.pose == 0x27:
            return replace(st, pose=0x01)
        if "X" in btns and st.pose == 0x27:
            crouch_shots += 1
            if crouch_shots >= 2:
                env.set_enemy(1, 0xCFBF, 88, 154, hp=0)
                return replace(st, health=st.health + 20)
        return st

    sess = _MockSession(
        _make_state(room_id=0xD27E, samus_x=48, samus_y=139, pose=0x02, health=50, max_health=99),
        env=env,
        on_step=_on_step,
    )
    ok, frames, detail = skills.farm_kill(sess, resource="Energy", target_gain=1, max_cycles=1, live_mode=True)
    assert ok is True
    assert detail == "farm_kill:Energy+20"
    assert crouch_shots >= 2
    assert frames > 0


def test_clear_landing_site_bomb_wall_space_jump_and_spring_ball_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Space Jump + Spring Ball clears Landing Site bomb wall without calling vanilla ensure_morph."""
    from super_metroid.maprando import reactive_nav

    env = _FakeEnv(width=48, height=48)
    env.set_tile_clip(38, 40, 0xD)

    def _fake_nav(sess: _MockSession, tgt: tuple[int, int], **_kw: object) -> SimpleNamespace:
        if tgt == (1152, 1088):
            sess.state = replace(sess.state, samus_x=1152, samus_y=1088)
        else:
            sess.state = replace(sess.state, samus_x=630, samus_y=631, vertical_direction=1)
        return SimpleNamespace(reached=True, frames=5)

    monkeypatch.setattr(reactive_nav, "run_reactive_nav", _fake_nav)

    bomb_laid = False

    def _on_step(s: _MockSession, btns: set[str], newly: set[str]) -> ram.SuperMetroidState:
        nonlocal bomb_laid
        _ = newly
        st = s.state
        # Simulate Spring Ball morph pose (0x7A, movement_type=19) on DOWN.
        if "DOWN" in btns and not skills._is_morphed_state(st):
            return replace(st, pose=0x7A, movement_type=19)
        if "UP" in btns and skills._is_morphed_state(st):
            return replace(st, pose=0x01, movement_type=0)
        if "X" in btns and skills._is_morphed_state(st):
            bomb_laid = True
            s.env.set_tile_clip(38, 40, 0x0)
        if "LEFT" in btns and skills._is_morphed_state(st) and bomb_laid:
            return replace(st, samus_x=max(440, st.samus_x - 20), samus_y=648)
        return st

    sess = _MockSession(
        _make_state(
            room_id=skills._ROOM_LANDING_SITE,
            samus_x=2261,
            samus_y=1146,
            equipped_items=ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPACE_JUMP_MASK | ram.SPRING_BALL_MASK,
        ),
        env=env,
        on_step=_on_step,
    )
    used = skills.clear_landing_site_bomb_wall(sess, (8, 648))
    assert used > 0
    assert bomb_laid is True
    assert sess.state.samus_x <= 450


def test_clear_corridor_blocker_enemy_supers_and_pb_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Room-agnostic Fune/Namihe blocker detection + destruction with Supers or PB fallback."""
    from super_metroid.maprando import reactive_nav
    from super_metroid.rooms.pathfind import GuideLeg, InventoryCaps

    env = _FakeEnv(width=48, height=64)
    env.set_enemy(4, 0xE6FF, 496, 896, hp=20)
    leg = GuideLeg(
        guide=((296, 904), (520, 904), (680, 1304)),
        ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, goal_x=(656, 704), goal_y=(1280, 1328),
    )

    def _fake_nav(sess: _MockSession, tgt: tuple[int, int], **_kw: object) -> SimpleNamespace:
        sess.state = replace(sess.state, samus_x=tgt[0], samus_y=tgt[1])
        return SimpleNamespace(reached=True, frames=4)

    monkeypatch.setattr(reactive_nav, "run_reactive_nav", _fake_nav)

    # Case 1: Supers available -> kills Fune with Super Missiles and cancels back to Beam.
    super_hits = 0

    def _on_step_super(s: _MockSession, btns: set[str], _newly: set[str]) -> ram.SuperMetroidState:
        nonlocal super_hits
        st = s.state
        if "SELECT" in btns:
            return replace(st, selected_item=skills.WEAPON_SUPER)
        if "Y" in btns:
            return replace(st, selected_item=skills.WEAPON_BEAM)
        if "X" in btns and st.selected_item == skills.WEAPON_SUPER:
            super_hits += 1
            if super_hits >= 2:
                s.env.set_enemy(4, 0xE6FF, 496, 896, hp=0)
            return replace(st, super_missiles=max(0, st.super_missiles - 1))
        return st

    sess1 = _MockSession(
        _make_state(room_id=0xB6EE, samus_x=298, samus_y=904, super_missiles=3, power_bombs=1),
        env=env,
        on_step=_on_step_super,
    )
    assert skills._find_corridor_blocker_enemy(sess1, [leg], (680, 1304)) == (496, 896)
    caps1 = InventoryCaps(morph=True, supers=True, power_bombs=True)
    ok1, used1, detail1 = skills.clear_corridor_blocker_enemy(sess1, (496, 896), caps=caps1)
    assert (ok1, detail1) == (True, "cleared_super")
    assert used1 > 0
    assert sess1.state.selected_item == skills.WEAPON_BEAM

    # Case 2: No Supers -> falls back to Power Bomb.
    env2 = _FakeEnv(width=48, height=64)
    env2.set_enemy(4, 0xE73F, 496, 896, hp=20)

    def _on_step_pb(s: _MockSession, btns: set[str], _newly: set[str]) -> ram.SuperMetroidState:
        st = s.state
        if "SELECT" in btns:
            return replace(st, selected_item=skills.WEAPON_POWER_BOMB)
        if "Y" in btns:
            return replace(st, selected_item=skills.WEAPON_BEAM)
        if "DOWN" in btns:
            return replace(st, pose=0x1D, movement_type=4)
        if "UP" in btns:
            return replace(st, pose=0x01, movement_type=0)
        if "X" in btns and st.selected_item == skills.WEAPON_POWER_BOMB and skills._is_morphed_state(st):
            s.env.set_enemy(4, 0xE73F, 496, 896, hp=0)
            return replace(st, power_bombs=max(0, st.power_bombs - 1))
        return st

    sess2 = _MockSession(
        _make_state(room_id=0xB6EE, samus_x=298, samus_y=904, super_missiles=0, power_bombs=1, equipped_items=ram.MORPH_BALL_MASK),
        env=env2,
        on_step=_on_step_pb,
    )
    caps2 = InventoryCaps(morph=True, supers=False, power_bombs=True)
    ok2, used2, detail2 = skills.clear_corridor_blocker_enemy(sess2, (496, 896), caps=caps2)
    assert (ok2, detail2) == (True, "cleared_pb")
    assert used2 > 0
    assert sess2.state.power_bombs == 0


def test_spark_up_runway_skips_when_main_health_below_shinespark_budget() -> None:
    """Aqueduct vertical shinespark (y=651->112) must not burn HP or frames at 42-49 main HP."""
    env = _FakeEnv(width=80, height=48)
    sess_low = _MockSession(
        _make_state(
            room_id=skills._ROOM_AQUEDUCT,
            samus_x=200,
            samus_y=651,
            health=45,
            max_health=99,
            reserve_health=100,
            equipped_items=ram.GRAVITY_MASK | ram.SPEED_BOOSTER_MASK,
        ),
        env=env,
    )
    used_low = skills.spark_up_runway(
        sess_low,
        store_x=(1105, 1145),
        top_y=112,
        deadline=None,
        live_mode=True,
    )
    assert used_low == 0
    assert sess_low.frame == 0





