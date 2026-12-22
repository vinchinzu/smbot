"""Unit tests for historical compatible-row scanner, diverse frontier pruning, and milestone regressions."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.splice import __main__ as splice_cli
from super_metroid.splice import bank


def _make_state(
    *,
    room_id: int = 0x91F8,
    e: int = 150,
    m: int = 10,
    s: int = 5,
    pb: int = 2,
    beams: int = 0x1001,
    boss_bits: int = 0,
    event_flags: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        room_id=room_id,
        game_state=8,
        door_transition=0,
        door_def_ptr=0x8800,
        selected_item=0,
        max_health=299,
        max_reserve_health=0,
        max_missiles=15,
        max_super_missiles=10,
        max_power_bombs=5,
        equipped_items=0xF32F,
        collected_items=0xF32F,
        equipped_beams=beams,
        collected_beams=0x100F,
        event_flags=event_flags,
        boss_bits=boss_bits,
        health=e,
        reserve_health=0,
        missiles=m,
        super_missiles=s,
        power_bombs=pb,
    )


def _make_full_bank(root: Path, name: str, *, row_lens: dict[int, int] | None = None, seed: int = 0) -> Path:
    d = root / name
    d.mkdir()
    overrides = row_lens or {}
    for r in range(1, bank.LAST_ROW + 1):
        n = overrides.get(r, 10)
        arr = np.zeros((n, 12), dtype=np.int8)
        if seed and r in overrides:
            arr[0, seed % 4] = 1
        np.save(bank.row_path(d, r), arr)
        bank.entry_path(d, r).write_bytes(f"{name}:R{r:03d}".encode())
    return d


def test_discover_historical_banks_filters_and_ranks(tmp_path: Path) -> None:
    target = _make_full_bank(tmp_path, "prkd_v15_pass2_rows")
    _make_full_bank(tmp_path, "prkd_v15_pass1_rows")
    _make_full_bank(tmp_path, "prkd_v14_pass2_rows")
    _make_full_bank(tmp_path, "prkd_v13_w4_reclaim_rows")
    _make_full_bank(tmp_path, "prkd_v13_pass6_bad_rows")
    _make_full_bank(tmp_path, "prkd_v7_p3_rows")
    _make_full_bank(tmp_path, "prkd_v15_p3_ln_rows")

    # Partial bank (missing rows) should be skipped.
    partial = tmp_path / "prkd_v14_partial_rows"
    partial.mkdir()
    np.save(bank.row_path(partial, 1), np.zeros((5, 12), dtype=np.int8))

    # Window bank should be skipped.
    win = _make_full_bank(tmp_path, "prkd_v14_win_rows")
    (win / bank.WINDOW_MANIFEST).write_text("{}")

    # Imported non-PRKD bank should be skipped.
    imp = _make_full_bank(tmp_path, "kpdr_v11_rows")
    (imp / bank.MANIFEST).write_text("{}")

    found = bank.discover_historical_banks(
        target, scratch_dir=tmp_path, exclude_prefixes=("prkd_v15_p3_",),
    )
    names = [p.name for p in found]
    assert names == ["prkd_v15_pass1_rows", "prkd_v14_pass2_rows", "prkd_v13_w4_reclaim_rows"]


def test_scan_historical_best_filters_progression_resources_gates_and_beams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    # Target bank on R117 (Wasteland gate: E>=100, PB>=1) and R147 (no gate)
    target = _make_full_bank(tmp_path, "prkd_v15_pass2_rows", row_lens={117: 500, 147: 400})
    d_gate_miss = _make_full_bank(tmp_path, "prkd_v13_gate_miss_rows", row_lens={117: 450, 147: 400}, seed=1)
    d_tradeoff = _make_full_bank(tmp_path, "prkd_v13_tradeoff_rows", row_lens={117: 460, 147: 400}, seed=2)
    d_compat = _make_full_bank(tmp_path, "prkd_v14_pass2_rows", row_lens={117: 470, 147: 380}, seed=3)
    d_beam_diff = _make_full_bank(tmp_path, "prkd_v13_pass7_rows", row_lens={117: 500, 147: 375}, seed=1)
    d_prog_bad = _make_full_bank(tmp_path, "prkd_v12_prog_bad_rows", row_lens={117: 440, 147: 360}, seed=2)

    cur = {"st": _make_state(), "ex": bank.Exit(0x91F8, 150, 10, 5, 2, 0x1111)}

    class _DummyEnv:
        def close(self) -> None:
            pass

    def fake_load(_env, state_bytes: bytes) -> None:
        tag = state_bytes.decode()
        if tag == "prkd_v15_pass2_rows:R118":
            cur["st"] = _make_state(e=130, m=5, s=6, pb=2, beams=0x1001)
            cur["ex"] = bank.Exit(0x91F8, 130, 5, 6, 2, 0xAAAA)
        elif tag == "prkd_v15_pass2_rows:R148":
            cur["st"] = _make_state(e=200, m=5, s=8, pb=3, beams=0x1001)
            cur["ex"] = bank.Exit(0x91F8, 200, 5, 8, 3, 0xBBBB)

    def fake_try_reuse(_env, sources, _route, row, *, sync_lag=False):
        src = sources[0]
        if row == 117:
            if src == d_prog_bad:
                cur["st"] = _make_state(e=150, m=5, s=6, pb=2, boss_bits=99)
                cur["ex"] = bank.Exit(0x91F8, 150, 5, 6, 2, 0x1234)
                return np.zeros((440, 12), dtype=np.int8), src.name
            if src == d_gate_miss:
                # Drops HP below 100 -> new missed gate wasteland_kzan_boost
                cur["st"] = _make_state(e=80, m=5, s=6, pb=2)
                cur["ex"] = bank.Exit(0x91F8, 80, 5, 6, 2, 0x1235)
                return np.zeros((450, 12), dtype=np.int8), src.name
            if src == d_tradeoff:
                # Passes gate (E=115 >= 100) but lower HP than target (130)
                cur["st"] = _make_state(e=115, m=5, s=6, pb=2)
                cur["ex"] = bank.Exit(0x91F8, 115, 5, 6, 2, 0x1236)
                return np.zeros((460, 12), dtype=np.int8), src.name
            if src == d_compat:
                cur["st"] = _make_state(e=135, m=5, s=6, pb=2)
                cur["ex"] = bank.Exit(0x91F8, 135, 5, 6, 2, 0x1237)
                return np.zeros((468, 12), dtype=np.int8), f"{src.name} (lag synced)" if sync_lag else src.name
        if row == 147:
            if src == d_prog_bad:
                return None
            if src == d_beam_diff:
                # Faster (375f) and non-worse resources, but different beams (0x1007 vs 0x1001)
                cur["st"] = _make_state(e=200, m=5, s=8, pb=3, beams=0x1007)
                cur["ex"] = bank.Exit(0x91F8, 200, 5, 8, 3, 0xCCCC)
                return np.zeros((375, 12), dtype=np.int8), src.name
            if src == d_compat:
                # Slightly slower (380f) but beam-matching 0x1001 -> preferred over beam mismatch!
                cur["st"] = _make_state(e=210, m=5, s=8, pb=3, beams=0x1001)
                cur["ex"] = bank.Exit(0x91F8, 210, 5, 8, 3, 0xBBBB)
                return np.zeros((380, 12), dtype=np.int8), src.name
        return None

    monkeypatch.setattr(bank, "_env", lambda: _DummyEnv())
    monkeypatch.setattr(bank, "_read_state_bytes", lambda p: p.read_bytes())
    monkeypatch.setattr(bank, "_load", fake_load)
    monkeypatch.setattr(bank, "read_exit", lambda _env: cur["ex"])
    monkeypatch.setattr(bank, "_parse_full_state", lambda _env: cur["st"])
    monkeypatch.setattr(bank, "_try_reuse_row", fake_try_reuse)

    json_path = tmp_path / "hist.json"
    rows_out = bank.scan_historical_best(
        target, 117, 147,
        donors=(d_prog_bad, d_gate_miss, d_tradeoff, d_beam_diff, d_compat),
        sync_lag=True, min_gain=1, top=10, json_out=json_path,
    )
    by_row = {r["row"]: r for r in rows_out}

    r117 = by_row[117]
    assert r117["hist_best_frames"] == 440 and r117["hist_best_bank"] == "prkd_v12_prog_bad_rows"
    assert r117["replay_ok"] is True
    assert r117["replay_bank"] == "prkd_v14_pass2_rows"
    assert r117["replay_mode"] == "sync-lag"
    assert r117["saved_frames"] == 32
    assert r117["beam_match"] is True and r117["rng_diff"] is True
    assert r117["non_worse_resources"] is True and r117["new_missed_gates"] == []
    assert r117["tradeoff"]["replay_bank"] == "prkd_v13_tradeoff_rows"

    r147 = by_row[147]
    assert r147["replay_ok"] is True
    assert r147["replay_bank"] == "prkd_v14_pass2_rows"
    assert r147["beam_match"] is True and r147["rng_diff"] is False
    assert r147["saved_frames"] == 20

    payload = json.loads(json_path.read_text())
    assert payload["compatible_count"] == 2
    assert payload["gross_compatible_saved_frames"] == 52
    out = capsys.readouterr().out
    assert "2 compatible recoveries (-52f gross)" in out
    assert "R117" in out and "R147" in out


def test_cli_bank_history_parser() -> None:
    parser = splice_cli._build_parser()
    args = parser.parse_args([
        "bank", "history", "prkd_v15_pass2_rows",
        "--rows", "147-153", "--donors", "prkd_v13_pass7_rows,prkd_v14_pass2_rows",
        "--sync-lag", "--min-gain", "5", "--top", "20", "--jobs", "4",
    ])
    assert args.cmd == "bank" and args.bank_cmd == "history"
    assert args.bank == "prkd_v15_pass2_rows"
    assert args.rows == "147-153"
    assert args.sync_lag is True and args.min_gain == 5 and args.top == 20 and args.jobs == 4


def test_prune_frontier_preserves_extrema_and_micro_diversity() -> None:
    def _br(
        tag: str, f: int, *, e: int = 150, s: int = 3, pb: int = 1,
        beams: int = 0x1001, bs: int = 0, rng: int = 0x1000, pose: int = 1, sc: int = 0,
    ) -> bank._FrontierBranch:
        return bank._FrontierBranch(
            tags=(tag,), state=tag.encode(), ram_sha=tag, total_frames=f,
            tapes={}, exit_ram={}, row_records=[], boundary_sha={},
            exit_info=bank.Exit(0xD95E, e, 4, s, pb, rng),
            equipped_beams=beams, blue_suit=bs, speed_counter=sc, pose=pose,
        )

    # Even with many intermediate strategic buckets, highest HP, highest S, and highest PB survive!
    branches = [
        _br("fastest", 1000, e=120, s=2, pb=1, beams=0x1001),
        _br("mid_b1", 1010, e=140, s=3, pb=1, beams=0x1001),
        _br("mid_b2", 1020, e=160, s=4, pb=1, beams=0x1001),
        _br("mid_b3", 1030, e=180, s=4, pb=2, beams=0x1001),
        _br("max_hp", 1100, e=280, s=2, pb=1, beams=0x1001),
        _br("max_s", 1120, e=120, s=8, pb=1, beams=0x1001),
        _br("max_pb", 1140, e=120, s=2, pb=5, beams=0x1001),
        _br("too_slow", 1700, e=299, s=10, pb=5, beams=0x1001),
    ]
    kept = bank.prune_frontier(branches, width=4, max_slack=550)
    assert [b.tags[0] for b in kept] == ["fastest", "max_hp", "max_s", "max_pb"]

    # When strategic buckets match, distinct (rng, pose, speed_counter) micro-states are kept before duplicates.
    micro_branches = [
        _br("m_fast", 1000, rng=0x1111, pose=1, sc=0),
        _br("m_same_micro", 1005, rng=0x1111, pose=1, sc=0),
        _br("m_diff_rng", 1020, rng=0x2222, pose=1, sc=0),
        _br("m_diff_pose", 1030, rng=0x1111, pose=25, sc=0),
        _br("m_diff_sc", 1040, rng=0x1111, pose=1, sc=4),
    ]
    kept_micro = bank.prune_frontier(micro_branches, width=4, max_slack=550)
    assert [b.tags[0] for b in kept_micro] == ["m_fast", "m_diff_rng", "m_diff_pose", "m_diff_sc"]


def test_summarize_window_regressions_milestones_and_retained_pct() -> None:
    records = [
        {"row": 52, "delta_frames": -100, "cumulative_delta_frames": -100, "changed_categories": {}},
        {"row": 53, "delta_frames": -50, "cumulative_delta_frames": -150, "changed_categories": {}},
        {"row": 68, "delta_frames": 30, "cumulative_delta_frames": -120, "changed_categories": {}},
        {"row": 83, "delta_frames": 45, "cumulative_delta_frames": -75, "changed_categories": {}},
        {"row": 100, "delta_frames": 0, "cumulative_delta_frames": -75, "changed_categories": {}},
    ]
    summary = bank.summarize_window_regressions(records)
    assert summary["peak_lead_row"] == 53 and summary["peak_lead_frames"] == -150
    assert summary["total_delta_frames"] == -75
    assert summary["retained_lead_pct"] == 50.0
    assert summary["milestones"] == {53: -150, 68: -120, 83: -75, 100: -75}
    formatted = bank._format_regression_summary(summary)
    assert "retained 50.0%" in formatted
    assert "milestones[R053:-150f,R068:-120f,R083:-75f,R100:-75f]" in formatted

    # Never ahead -> retained_lead_pct is None
    slower = [{"row": 122, "delta_frames": 10, "cumulative_delta_frames": 10, "changed_categories": {}}]
    s_none = bank.summarize_window_regressions(slower)
    assert s_none["retained_lead_pct"] is None
    assert s_none["milestones"] == {122: 10}


def test_default_multi_exit_provider_resolves_builtin_rows() -> None:
    for r in bank.DEFAULT_MULTI_EXIT_ROWS:
        assert callable(bank._default_multi_exit_provider(r))
    assert bank._default_multi_exit_provider(999) is None
