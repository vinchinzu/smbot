"""PRKD branch collection and downstream ranking contracts."""
from __future__ import annotations

import json

import numpy as np
import pytest

from super_metroid.scripts.tools import prkd_room_factory as factory


def _edge(i, parent, row, *, frames=100, hp=99, failure=None, expanded=True, **kwargs):
    return dict(id=i, row=row, parent=parent, snapshot=str(i), bank="demo",
                entry={}, exit=dict(health=hp, power_bombs=3, super_missiles=4),
                frames=frames, elapsed=frames, expanded=expanded, failure=failure,
                technique="original" if i == 0 else f"trial{i}", **kwargs)


def test_retains_stock_speed_original_and_exploration_at_distinct_snapshots():
    choices = [_edge(i, None, 113, frames=100-i, hp=200 if i == 2 else 99) for i in range(7)]
    choices[5]["snapshot"] = choices[6]["snapshot"]
    choices.append(_edge(7, None, 113, frames=50, failure="death"))
    kept = factory._retain(choices)
    assert len({e["snapshot"] for e in kept}) == 4
    assert [e["id"] for e in kept[:3]] == [0, 6, 2]
    assert kept == factory._retain(choices)


def test_suffix_cost_excludes_prefix_and_pruned_leaves_are_unknown():
    edges = [
        _edge(0, None, 119),
        _edge(1, 0, 120, frames=123),
        _edge(2, 0, 120, frames=10, expanded=False),
        _edge(3, 0, 120, frames=11, expanded=False, failure="death"),
        _edge(4, 0, 120, frames=140, canonical=1, expanded=False),
        _edge(5, 1, 121, frames=400, expanded=False),
    ]
    outcomes = factory._outcomes(edges, 121)
    assert outcomes[0] == {"status": "cleared", "remaining": 523}
    assert outcomes[1] == outcomes[4] == {"status": "cleared", "remaining": 400}
    assert outcomes[2] == {"status": "unknown", "remaining": None}
    assert outcomes[3] == {"status": "failed", "remaining": None}
    assert factory._outcomes(edges, 132)[0]["status"] == "unknown"


def test_retained_dead_end_is_a_failed_search():
    edges = [_edge(0, None, 117), _edge(1, 0, 118, expanded=False, failure="missed exit")]
    assert factory._outcomes(edges, 121)[0] == {"status": "failed", "remaining": None}
    with pytest.raises(ValueError, match="missing successors"):
        factory._outcomes(edges[:1], 121)


def test_family_checks_reject_duplicates_and_disconnected_attempts(tmp_path):
    with pytest.raises(ValueError, match="held-out"):
        factory._prepare_banks(tmp_path, ["prkd_a"], ["prkd_a"], 121)
    manifest = {"wall_s": 1, "roots": {"demo": "root"}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    edge = _edge(0, None, 113, parent_snapshot="wrong")
    (tmp_path / "attempts.jsonl").write_text(json.dumps(edge))
    with pytest.raises(ValueError, match="discontinuous"):
        factory._load_branches(tmp_path)


def test_shifted_fire_keeps_movement_and_no_illegal_directions():
    tape = np.zeros((10, 12), dtype=np.int8)
    tape[:, 7] = 1
    tape[4:6, 9] = 1
    variants = list(factory._variants(tape))
    assert len(variants) == 4
    for _, actions in variants:
        factory._check_inputs(actions)
        assert np.all(actions[:, 7]) and actions[:, 9].sum() == 2
        assert not np.array_equal(actions, tape)
    tape[0, 6] = 1
    with pytest.raises(ValueError, match="opposing"):
        factory._check_inputs(tape)


def test_features_cannot_see_the_future_or_bank_identity():
    from collections import defaultdict

    edge = _edge(0, None, 115)
    edge.update(entry=defaultdict(int), exit=defaultdict(int))
    features = factory._branch_features(edge)
    edge.update(bank="heldout", technique="winner", failure="death", elapsed=9999, remaining=555)
    assert features == factory._branch_features(edge)
    edge["exit"]["rng"] += 1
    assert features != factory._branch_features(edge)


@pytest.mark.rom
def test_fast_pillars_replays_natural_entry():
    from retro_harness.env import read_state_bytes

    bank = factory.SCRATCH_STATE_DIR / "prkd_v9_rows"
    if not (bank / "v4_row_113_entry.state").exists():
        pytest.skip("requires PRKD v9 local bank")
    entry = read_state_bytes(bank / "v4_row_113_entry.state")
    tape = np.load(bank / "v4_row_113.npy")
    result, leave, actions = factory._branch_trial((entry, 0xB3A5, 0xB457, tape))
    assert result["failure"] is None
    assert np.array_equal(tape, actions)
    assert result["snapshot"] == factory._snapshot_id(leave)
    assert result["exit"]["game_state"] == 8
    assert result["snapshot"] == factory._snapshot_id(read_state_bytes(bank / "v4_row_114_entry.state"))


@pytest.mark.ml
def test_offline_training_roundtrip_keeps_whole_starts_apart(tmp_path):
    from collections import defaultdict

    torch = pytest.importorskip("torch")
    banks = {"train": "root1", "test": "root2"}
    edges = []
    for bank, root in banks.items():
        parent, entry = None, root
        for row in range(113, 122):
            i = len(edges)
            edge = _edge(i, parent, row, parent_snapshot=entry, expanded=row < 121)
            edge.update(bank=bank, entry=defaultdict(int), exit=defaultdict(int), technique="original",
                        elapsed=(row - 112) * 100)
            # Materialize every feature expected in the JSONL.
            factory._branch_features(edge)
            edges.append(edge)
            if row == 113:
                other = dict(edge, id=i + 1, snapshot=f"{bank}-bad", technique="different", frames=90)
                dead = dict(edge, id=i + 2, row=114, parent=i + 1, parent_snapshot=other["snapshot"],
                            expanded=False, failure="death")
                edges.extend((other, dead))
            parent, entry = i, edge["snapshot"]
    manifest = dict(roots=banks, holdout=["test"], endpoint=121, wall_s=1)
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "attempts.jsonl").write_text("".join(json.dumps(e) + "\n" for e in edges))
    model = tmp_path / "rank.pt"
    factory._train_ranker(tmp_path, model)
    data = torch.load(model, map_location="cpu", weights_only=True)
    assert data["train_banks"] == ["train"]
    assert data["holdout"] == ["test"]
    assert data["centers"] == {113: 800, 115: 600, 117: 400}
    report = json.loads(model.with_suffix(".json").read_text())
    assert report["train"] == report["test"] == 4
    assert report["train_clears"] == report["test_clears"] == 3
    assert np.isfinite(factory._predict(data, [edges[0]])[0]["score"])
    with pytest.raises(ValueError, match="new model"):
        factory._train_ranker(tmp_path, model)


def test_repair_budget_prioritizes_stranded_speed_and_stock():
    edges = [_edge(i, None, 114, frames=100+i, hp=200 if i == 3 else 85) for i in range(4)]
    groups = {("demo", i): [{"failure": "missed exit"}] for i in range(4)}
    groups["demo", 0].append({"failure": None})
    assert factory._repair_parents(groups, edges, 2) == [1, 3]
    assert factory._repair_parents(groups, edges, 0) == []
    assert factory._repair_parents({("demo", None): [{"failure": "death"}]}, [], 1) == [None]


def test_repair_labels_preserve_the_failure_of_frozen_replay():
    edges = [_edge(0, None, 119),
             _edge(1, 0, 120, failure="missed exit", expanded=False),
             _edge(2, 0, 120, frames=90),
             _edge(3, 2, 121, frames=110, expanded=False)]
    edges[2]["technique"] = "live"
    edges[3]["elapsed"] = 300
    assert factory._outcomes(edges, 121, frozen=True)[0]["status"] == "failed"
    assert factory._outcomes(edges, 121)[0] == {"status": "cleared", "remaining": 200}
    edges[2]["wall_s"] = 5
    stats = factory._entry_stats(edges, {"bank": "demo"})
    assert stats["frozen"] is None and stats["reactive"] == stats["best_r121"] == 300
    assert stats["searches"] == stats["repaired"] == 1


def test_training_uses_verified_entries_and_groups_sibling_starts(tmp_path):
    index = {"holdout": ["test"], "entries": []}
    for i, name in enumerate(("train", "test", "train", "test")):
        shard = tmp_path / f"entry_{i:05d}"
        shard.mkdir()
        root = str(i)
        index["entries"].append(dict(bank=name, snapshot=root))
        if i == 3:  # Still running.
            continue
        (shard / "verified.json").write_text("{}")
        (shard / "manifest.json").write_text(json.dumps(dict(
            wall_s=1, roots={name: root}, holdout=["test"])))
        start = _edge(0, None, 113, parent_snapshot=root, canonical=0)
        start.update(bank=name, snapshot=f"{i}-a")
        end = _edge(1, 0, 114, parent_snapshot=start["snapshot"], expanded=False, failure="death")
        end.update(bank=name)
        (shard / "attempts.jsonl").write_text(json.dumps(start) + "\n" + json.dumps(end))
    (tmp_path / "entries.json").write_text(json.dumps(index))
    meta, edges, labels, _ = factory._training_corpus(tmp_path)
    assert meta["holdout"] == ["entry_00001_test"]
    assert len(meta["roots"]) == len(edges) == len(labels) == 3
    assert [e["canonical"] for e in edges] == [0, 2, 4]
    assert all(lab["status"] == "failed" for lab in labels.values())
    index["holdout"] = ["train"]
    (tmp_path / "entries.json").write_text(json.dumps(index))
    with pytest.raises(ValueError, match="inconsistent"):
        factory._training_corpus(tmp_path)


@pytest.mark.rom
def test_main_hall_natural_variants_settle_and_replay():
    bank = factory.SCRATCH_STATE_DIR / "prkd_v9_rows"
    if not (bank / "v4_row_112_entry.state").exists():
        pytest.skip("requires PRKD v9 local bank")
    tape = np.load(bank / "v4_row_112.npy")
    entry = factory.read_state_bytes(bank / "v4_row_112_entry.state")
    variants = list(factory._hall_variants(tape, 8, 17))
    for _, actions in variants:
        factory._check_inputs(actions)
        assert np.array_equal(tape[:430], actions[:430])
    snapshots = set()
    for _, actions in variants[:2]:
        result, leave, played = factory._branch_trial((entry, 0xB236, 0xB3A5, actions, True))
        assert not result["failure"]
        snapshots.add(result["snapshot"])
        env = factory.make_dev_env(backend="snes9x")
        try:
            replay, _, _ = factory._replay(env, entry, 0, played)
            assert replay.rooms == [0xB236, 0xB3A5] and replay.state.game_state == 8
            assert factory._snapshot_id(env.em.get_state()) == factory._snapshot_id(leave)
        finally:
            env.close()
    assert len(snapshots) == 2
