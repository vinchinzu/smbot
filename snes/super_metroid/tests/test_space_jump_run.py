"""Searched Space Jump Room to Colosseum legs and the settle-ranked door leg: no emulator."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from super_metroid.routes import controller_common
from super_metroid.routes.rooms.maridia import space_jump_run
from super_metroid.routes.skills import beam
from super_metroid.routes.skills.beam import BeamHit, BeamSpec


def test_legs_are_door_goals_that_start_at_the_room_entry() -> None:
    entries = {
        "SPACE_JUMP_EXIT": (86, 157),
        "ARENA_EXIT": (39, 395),
        "PRECIOUS_CLIMB": (39, 645),
    }
    for name, (x, y) in entries.items():
        for spec in getattr(space_jump_run, name):
            assert spec.goal == "door"
            gx, gy = spec.guide[0]
            assert abs(gx - x) <= 8 and abs(gy - y) <= 8, name
            last_x, last_y = spec.guide[-1]
            assert spec.goal_y[0] <= last_y <= spec.goal_y[1], name
            # Every run chord can also shoot the blue hatch open.
            assert any("X" in c for c in spec.chords)


def test_door_leg_plays_the_hit_that_settles_first(monkeypatch) -> None:
    early = BeamHit(frames=2, actions=np.zeros((2, 12), np.int8), energy=99, features={})
    late = BeamHit(frames=3, actions=np.ones((3, 12), np.int8), energy=99, features={})
    monkeypatch.setattr(beam, "beam_search", lambda *_a, **_k: [early, late])
    monkeypatch.setattr(beam, "start_footing", lambda _f: None)
    monkeypatch.setattr(beam, "_features", lambda _env: {})

    class Trial:
        def __init__(self, env) -> None:
            self.env, self.frame, self.last = env, 0, None

        def step(self, action, _reason) -> None:
            self.frame += 1
            self.last = int(action[0])

    def settle(session, _dest, *, settle_frames, label):
        # The earlier door arrives off height and the camera realigns longer.
        session.frame += 30 if getattr(session, "last", 1) == 0 else 5
        return "settled"

    monkeypatch.setattr(beam, "RolloutSession", Trial)
    monkeypatch.setattr(controller_common, "wait_ordinary_room", settle)
    loads: list[bytes] = []
    env = SimpleNamespace(
        em=SimpleNamespace(get_state=lambda: b"start", set_state=loads.append),
        data=SimpleNamespace(update_ram=lambda: None),
    )
    played: list[int] = []
    session = SimpleNamespace(env=env, frame=0, state="entry", step=lambda a, _r: played.append(int(a[0])))
    spec = BeamSpec(room=1, guide=((0, 0), (1, 0)), chords=("-",), goal="door", goal_x=(0, 1), goal_y=(0, 1))

    assert beam.play_door_leg(session, (spec,), 2, label="t") == "settled"
    assert played == [1, 1, 1]
    assert loads and loads[-1] == b"start"  # the live emulator is back at the entry before playing


def test_metroid_default_plan_keeps_the_old_weapon_rule() -> None:
    from super_metroid.routes.rooms.tourian.metroid_rooms import DEFAULT_PLAN, MetroidPlan, use_super_on

    for s_cur in range(0, 11):
        for m_cur in range(0, 26):
            for prefer in (False, True):
                old = (s_cur >= 10) or (prefer and s_cur >= 14) or (m_cur < 8 and s_cur > 0)
                assert use_super_on(DEFAULT_PLAN, s_cur, 10, m_cur, prefer_supers=prefer) == (old and s_cur > 0)
    lean = MetroidPlan(missile_floor=5, spend_full=False)
    assert not use_super_on(lean, 9, 10, 6, prefer_supers=False)  # one Missile kill left: use it
    assert use_super_on(lean, 9, 10, 4, prefer_supers=False)  # too few Missiles for a kill
