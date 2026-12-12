"""Unit tests for blue/gray door-exit and morph-bomb skills (no emulator)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from super_metroid.ram import parse_state
from super_metroid.routes.skills import door_exit as de
from super_metroid.routes.skills import morph_bomb as mb


class _FakeSession:
    def __init__(self, state: Any, transitions: list[Any] | None = None) -> None:
        self.state = state
        self.frame = int(getattr(state, "frame", 0))
        self._transitions = list(transitions or [])
        self._step_i = 0

    def step(self, action: np.ndarray, reason: str = "") -> Any:
        del action, reason
        self.frame += 1
        if self._step_i < len(self._transitions):
            self.state = self._transitions[self._step_i]
            self._step_i += 1
        else:
            self.state = replace(self.state, frame=self.frame)
        return self.state


def _state(**kwargs: Any) -> Any:
    base = parse_state(np.zeros(0x10000, dtype=np.uint8))
    return replace(base, **kwargs)


def test_jump_enter_default_windows() -> None:
    assert de.JUMP_ENTER_PERIOD == 30
    assert de.JUMP_ENTER_JUMP_END == 4
    assert de.JUMP_ENTER_SPIN_END == 10
    assert de.JUMP_ENTER_RESHOT_END == 14


def test_lip_stage_and_beam_open(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession(_state(samus_x=120, frame=0))
    calls: list[tuple[int, tuple[str, ...], str]] = []

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        calls.append((frames, buttons, reason))
        for _ in range(frames):
            sess.step(np.zeros(12, dtype=np.int8), "tick")
        return sess.state

    monkeypatch.setattr(de, "hold", _hold)
    de.lip_stage(
        session,
        label="eye_to_baby",
        settle_frames=8,
        backoff_frames=8,
        face_frames=8,
        release_frames=6,
    )
    de.beam_open_door(session, label="eye_to_baby", shots=2, shot_frames=4, fuse_frames=14)
    reasons = [c[2] for c in calls]
    assert "eye_to_baby_approach_settle" in reasons
    assert "eye_to_baby_lip_backoff" in reasons
    assert "eye_to_baby_face" in reasons
    assert "eye_to_baby_door_shot" in reasons
    assert "eye_to_baby_door_fuse" in reasons
    assert calls.count((4, ("X",), "eye_to_baby_door_shot")) == 2


def test_period_exit_push_reaches_target(monkeypatch: pytest.MonkeyPatch) -> None:
    start = _state(room_id=0xA56B, frame=0)
    mid = _state(room_id=0xA56B, frame=1, door_transition=1)
    done = _state(room_id=0xA521, frame=2, door_transition=0)
    session = _FakeSession(start, transitions=[mid, done])
    calls: list[str] = []

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        del frames, buttons
        calls.append(reason)
        return sess.step(np.zeros(12, dtype=np.int8), reason)

    monkeypatch.setattr(de, "hold", _hold)
    out = de.period_exit_push(
        session,
        0xA521,
        label="eye_to_baby",
        max_frames=10,
        period=30,
        windows=(
            (4, ("LEFT", "A"), "jump"),
            (30, ("LEFT", "B"), "exit"),
        ),
        transition_drain=5,
    )
    assert out.room_id == 0xA521
    assert any(r.endswith("_jump") or r.endswith("_exit") for r in calls)


def test_align_x_walks_toward_band(monkeypatch: pytest.MonkeyPatch) -> None:
    # Start left of band; after a few RIGHT steps land in band.
    xs = [370, 372, 375, 376]
    states = [_state(samus_x=x, frame=i) for i, x in enumerate(xs)]
    session = _FakeSession(states[0], transitions=states[1:])
    dirs: list[str] = []

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        del frames, reason
        if buttons:
            dirs.append(buttons[0])
        return sess.step(np.zeros(12, dtype=np.int8), "tick")

    monkeypatch.setattr(mb, "hold", _hold)
    out = mb.align_x(session, x_lo=374, x_hi=380, label="hole", max_frames=10)
    assert out.samus_x >= 374
    assert dirs and all(d == "RIGHT" for d in dirs)


def test_period_exit_push_empty_windows_raises() -> None:
    session = _FakeSession(_state())
    with pytest.raises(ValueError, match="requires at least one window"):
        de.period_exit_push(
            session,
            1,
            label="t",
            max_frames=1,
            period=10,
            windows=(),
        )


def test_short_hop_rule_matching() -> None:
    rule = de.ShortHopRule((100, 140), min_y=150, max_y=190, release_y=122)
    assert rule.matches(_state(samus_x=120, samus_y=170))
    assert not rule.matches(_state(samus_x=99, samus_y=170))
    assert not rule.matches(_state(samus_x=120, samus_y=149))
    assert not rule.matches(_state(samus_x=120, samus_y=191))


def test_dash_exit_horizontal_short_hop_aim_shot_and_carry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from super_metroid.door_kinematics import DoorExitTrace
    from super_metroid.ram import FACING_LEFT, GameplayPhase

    base = _state(
        room_id=0x9879,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        health=99,
        facing=FACING_LEFT,
        movement_type=1,
        pose=10,
        samus_x=190,
        samus_y=187,
        velocity_x=2,
        momentum_x=2,
    )
    transitions = [
        # Frame 1: aim prime R
        replace(base, frame=1, samus_x=185, samus_y=187),
        # Frame 2: aim+X shot fired
        replace(base, frame=2, samus_x=135, samus_y=187),
        # Frame 3: launch short-hop in (100, 140)
        replace(base, frame=3, samus_x=120, samus_y=150, vertical_direction=1, velocity_y=4),
        # Frame 4: hits release_y <= 122 -> early A release!
        replace(base, frame=4, samus_x=100, samus_y=120, vertical_direction=1, velocity_y=2),
        # Frame 5: lands on door sill
        replace(base, frame=5, samus_x=50, samus_y=139, vertical_direction=0, velocity_y=0),
        # Frame 6: door trigger (gs=9)
        replace(base, frame=6, samus_x=22, samus_y=139, game_state=9, door_transition=1),
        # Frame 7: room flip (still transitioning)
        replace(base, frame=7, room_id=0x92FD, samus_x=22, samus_y=139, game_state=11, door_transition=1),
        # Frame 8: exact first settled control frame!
        replace(base, frame=8, room_id=0x92FD, samus_x=984, samus_y=651, game_state=8, door_transition=0),
    ]
    session = _FakeSession(base, transitions=transitions)
    recorded: list[tuple[tuple[str, ...], str]] = []

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        for _ in range(frames):
            recorded.append((buttons, reason))
            sess.step(np.zeros(12, dtype=np.int8), reason)
        return sess.state

    monkeypatch.setattr(de, "hold", _hold)
    traces: list[DoorExitTrace] = []
    cfg = de.HorizontalDoorExitConfig(
        direction="LEFT",
        hop_rules=(de.ShortHopRule((100, 140), min_y=152, release_y=122, max_hold_frames=16, label="west_step"),),
        shoot_x_range=(20, 200),
        shoot_y_range=(110, 195),
        shoot_aim="R",
        shoot_every=0,
        carry_momentum=True,
        timeout=30,
    )
    out = de.dash_exit_horizontal(session, 0x92FD, cfg, label="fw_unit", trace_out=traces)
    assert out.room_id == 0x92FD
    assert out.game_state == 8 and out.door_transition == 0
    assert len(traces) == 1
    tr = traces[0]
    assert tr.shots_fired == 1
    assert tr.door_trigger_frame == 6
    assert tr.room_flip_frame == 7
    assert tr.settled_frame == 8
    assert len(tr.jumps) == 1
    assert tr.jumps[0].release_reason == "y_threshold"
    # Aim primed on tick 0, shot with R+X on tick 1, carried LEFT+B across door ticks.
    assert "R" in recorded[0][0] and "X" not in recorded[0][0]
    assert "R" in recorded[1][0] and "X" in recorded[1][0]
    door_calls = [btns for btns, reason in recorded if reason == "fw_unit_door"]
    assert door_calls and all(btns == ("LEFT", "B") for btns in door_calls)


def test_dash_exit_horizontal_guards_and_cutscene_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from super_metroid.ram import FACING_LEFT, GameplayPhase

    def _hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        for _ in range(frames):
            sess.step(np.zeros(12, dtype=np.int8), reason)
        return sess.state

    monkeypatch.setattr(de, "hold", _hold)
    cfg = de.HorizontalDoorExitConfig(direction="UP")
    with pytest.raises(ValueError, match="direction must be"):
        de.dash_exit_horizontal(_FakeSession(_state(health=99)), 0x92FD, cfg, label="bad_dir")

    dead = _state(room_id=0x91F8, health=0, phase=GameplayPhase.DEATH_OR_GAME_OVER)
    with pytest.raises(RuntimeError, match="Samus died"):
        de.dash_exit_horizontal(_FakeSession(dead), 0x92FD, de.HorizontalDoorExitConfig(direction="LEFT"), label="dead")

    wrong = _state(room_id=0x96BA, health=99, facing=FACING_LEFT, game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY)
    with pytest.raises(RuntimeError, match="unexpected room"):
        de.dash_exit_horizontal(
            _FakeSession(wrong),
            0x92FD,
            de.HorizontalDoorExitConfig(direction="LEFT", allowed_rooms=(0x91F8, 0x92FD)),
            label="wrong_rm",
        )

    # Cutscene wait counts wait_cutscene_frames separately from active input_frames.
    from super_metroid.door_kinematics import DoorExitTrace

    c0 = _state(room_id=0x91F8, health=99, pose=0, samus_x=1152, game_state=8, facing=FACING_LEFT, phase=GameplayPhase.ORDINARY_GAMEPLAY)
    seq = [
        replace(c0, frame=1),
        replace(c0, frame=2, pose=10, samus_x=1148),
        replace(c0, frame=3, room_id=0x92FD, game_state=8, door_transition=0),
    ]
    tr_list: list[DoorExitTrace] = []
    out = de.dash_exit_horizontal(
        _FakeSession(c0, transitions=seq),
        0x92FD,
        de.HorizontalDoorExitConfig(direction="LEFT", wait_cutscene_pose0=True, timeout=10),
        label="cut",
        trace_out=tr_list,
    )
    assert out.room_id == 0x92FD
    assert tr_list[0].wait_cutscene_frames == 2
    assert tr_list[0].first_control_frame == 2
    assert tr_list[0].input_frames == 1
