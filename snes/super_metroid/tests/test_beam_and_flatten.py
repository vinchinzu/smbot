"""ROM-free checks for the beam kit and lineage flattening."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from super_metroid.routes.skills import beam
from super_metroid.routes.skills.beam import (
    NO_FOOTING,
    BeamSpec,
    chord,
    follow,
    is_goal,
    start_footing,
)
from super_metroid.splice.route_policy import flatten_lineage


def test_chord_uses_snes12_order() -> None:
    assert chord("-").tolist() == [0] * 12
    row = chord("L+B+A")
    assert [i for i, v in enumerate(row) if v] == [0, 6, 8]  # B, LEFT, A
    assert [i for i, v in enumerate(chord("l+r+SE")) if v] == [2, 10, 11]


def _spec(**kw) -> BeamSpec:
    base = dict(room=0xA7DE, guide=((0, 0), (10, 0)), chords=("L",), goal_x=(40, 90), goal_y=(880, 935))
    return BeamSpec(**(base | kw))


def _feat(**kw) -> dict:
    return {"x": 60.0, "y": 920.0, "gs": 8, "room": 0xA7DE, "vdir": 0, "yspd": 0.0} | kw


def test_region_goal_needs_room_box_and_optionally_ground() -> None:
    assert is_goal(_spec(), _feat())
    assert not is_goal(_spec(), _feat(x=120.0))
    assert not is_goal(_spec(), _feat(room=0xA815))
    assert is_goal(_spec(), _feat(vdir=2, yspd=1.5))
    assert not is_goal(_spec(goal_grounded=True), _feat(vdir=2, yspd=1.5))


def test_door_goal_needs_transition_state() -> None:
    assert not is_goal(_spec(goal="door"), _feat())
    assert is_goal(_spec(goal="door"), _feat(gs=9))
    assert not is_goal(_spec(goal="door", goal_grounded=True), _feat(gs=9, vdir=2, yspd=1))


def test_first_power_bomb_goal_uses_capacity_in_the_room() -> None:
    spec = _spec(goal="power_bombs")
    assert not is_goal(spec, _feat(max_power_bombs=0))
    assert not is_goal(spec, _feat(room=0xA815, max_power_bombs=5))
    assert is_goal(spec, _feat(x=12, max_power_bombs=5))


def test_beam_and_missile_pickup_goals_read_ram_not_position() -> None:
    wave = _spec(goal="beam", goal_items=0x0001)
    assert not is_goal(wave, _feat(beams=0x1000))
    assert is_goal(wave, _feat(x=12, beams=0x1001))
    assert not is_goal(wave, _feat(room=0xA815, beams=0x1001))
    pack = _spec(goal="missiles", goal_items=20)
    assert not is_goal(pack, _feat(max_missiles=15))
    assert is_goal(pack, _feat(x=12, max_missiles=20))
    assert not is_goal(pack, _feat(room=0xA815, max_missiles=20))


def test_energy_tank_goal_reads_capacity_not_position() -> None:
    tank = _spec(goal="energy", goal_items=499)
    assert not is_goal(tank, _feat(max_energy=399))
    assert is_goal(tank, _feat(x=12, max_energy=499))
    assert not is_goal(tank, _feat(room=0xA815, max_energy=499))


def test_no_damage_rejects_energy_loss_within_a_chunk(monkeypatch) -> None:
    entry = _feat(x=12, E=99, pose=2)
    frames = [_feat(x=20, E=98, pose=2), _feat(E=99, pose=2)]
    env = SimpleNamespace(em=SimpleNamespace(set_state=lambda _: None), get_ram=lambda: None)
    monkeypatch.setattr(beam, "_u16", lambda *_: entry["E"])

    for no_damage in (False, True):
        spec = _spec(chunk=2, no_damage=no_damage)
        monkeypatch.setattr(beam, "_WORKER", dict(env=env, spec=spec, chords=[chord("L")]))
        trial = iter(frames)
        monkeypatch.setattr(beam, "_step", lambda *_: next(trial).copy())
        job = (0, b"entry", None, start_footing(entry), 0, (None, 0, None), None)
        _, _, _, hits, cands = beam._expand(job)
        # A child that lost energy is neither a hit nor a node.
        assert [hit for _, hit, _, _ in hits] == ([] if no_damage else [2])
        assert cands == []


def _climb(frames: list[tuple[int, int, int]], **spec_kw):
    """Feed ``(y, vdir, pose)`` frames to the footing rule; return it and whether all held."""
    spec = _spec(max_drop=32, **spec_kw)
    footing = start_footing(_feat(y=900.0, pose=1))
    held = True
    for y, vdir, pose in frames:
        footing, ok = follow(spec, footing, _feat(y=float(y), vdir=vdir, yspd=float(vdir > 0), pose=pose))
        held &= ok
    return footing, held


def test_footing_counts_a_jump_that_lands_no_higher() -> None:
    wasted, held = _climb([(870, 1, 25), (850, 1, 25), (880, 2, 25), (900, 0, 1)])
    assert held and wasted.misses == 1 and wasted.y == 900
    gained, held = _climb([(860, 1, 25), (820, 2, 25), (840, 0, 1)])
    assert held and gained.misses == 0 and gained.y == 840


def test_footing_counts_a_failed_climb_even_when_it_lands_elsewhere() -> None:
    spec = _spec(max_drop=32)
    for rise, misses in ((150, 1), (60, 0)):
        footing = start_footing(_feat(x=60.0, y=900.0, pose=1))
        for x, y, vdir in ((80, 900 - rise, 1), (110, 900, 0)):
            footing, held = follow(spec, footing, _feat(x=float(x), y=float(y), vdir=vdir, yspd=float(vdir), pose=25))
            assert held
        assert footing.misses == misses


def test_footing_drops_a_fall_and_moves_up_on_wall_kicks() -> None:
    _fell, held = _climb([(870, 1, 25), (940, 2, 25)])
    assert not held
    kicked, held = _climb([(860, 1, 25), (840, 1, 0x83), (839, 1, 0x83), (800, 1, 0x84)])
    assert held and kicked.misses == 0 and kicked.wall and kicked.y == 840
    # A second kick off the same height is wasted; one held pose counts once.
    again, _held = _climb([(840, 1, 0x83), (820, 1, 25), (845, 2, 25), (845, 1, 0x84), (844, 1, 0x84)])
    assert again.misses == 1


def test_footing_is_open_until_samus_first_stands() -> None:
    footing = start_footing(_feat(vdir=2, yspd=2.0, pose=25))
    assert footing.y == NO_FOOTING
    footing, held = follow(_spec(max_drop=32), footing, _feat(y=1400.0, vdir=2, yspd=3.0, pose=25))
    assert held
    assert not _spec().climbing and _spec(miss_cost=60.0).climbing


def _write_stem(tmp: Path, rows: list[dict]) -> Path:
    actions = np.zeros((sum(r["frames"] for r in rows), 12), dtype=np.int8)
    stem = tmp / "fake_clean"
    np.savez_compressed(stem.with_suffix(".npz"), actions=actions)
    report = {"rows": rows, "tape_sha256": hashlib.sha256(actions.tobytes()).hexdigest()}
    stem.with_suffix(".json").write_text(json.dumps(report))
    return stem


def test_flatten_recovers_only_rows_whose_executor_ran(tmp_path: Path) -> None:
    skill = "super_metroid.routes.skills.beam:chord"  # any importable callable stands in for a skill
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    rule = lambda rid, row, target: {  # noqa: E731
        "rule_id": rid, "start_row": row, "end_row": row, "from_room": "0x0001", "to_room": "0x0002",
        "mode": "skill", "target": target,
    }
    (profiles / "old.json").write_text(json.dumps({"policy_id": "old", "rules": [
        rule("ran", 5, skill), rule("copied", 6, skill), rule("later", 9, skill),
    ]}))
    stem = _write_stem(tmp_path, [
        {"row": 5, "frames": 3, "method": "room-controller", "policy_rule_id": "ran", "controller_id": skill},
        {"row": 6, "frames": 2, "method": "saved+idle:0", "policy_rule_id": "copied", "controller_id": skill},
        {"row": 7, "frames": 2, "method": "tape+idle:0"},
        {"row": 9, "frames": 2, "method": "room-controller", "policy_rule_id": "later", "controller_id": skill},
    ])
    rules, problems = flatten_lineage(stem, search_dirs=(profiles,))
    assert [r.rule_id for r in rules] == ["ran", "later"]
    assert not problems
    rules, _ = flatten_lineage(stem, from_row=8, search_dirs=(profiles,))
    assert [r.rule_id for r in rules] == ["later"]
