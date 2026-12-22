"""Row-bank bookkeeping that needs no emulator (splice/bank.py)."""

from pathlib import Path

import numpy as np
import pytest

from super_metroid.splice import bank


def _bank(root: Path, name: str, lengths: dict[int, int]) -> Path:
    d = root / name
    d.mkdir()
    for row, n in lengths.items():
        np.save(bank.row_path(d, row), np.zeros((n, 12), dtype=np.int8))
    return d


def test_diff_sums_row_deltas(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    new = _bank(tmp_path, "new", {1: 100, 2: 250, 3: 40})
    old = _bank(tmp_path, "old", {1: 100, 2: 260, 3: 30})
    assert bank.diff(new, old, 1, 3, economy=False) == 0
    out = capsys.readouterr().out
    assert "R002 " in out and "R003 " in out and "R001 " not in out
    assert bank.diff(new, old, 2, 2, economy=False) == -10
    assert bank.bank_lengths(new, 3) == {1: 100, 2: 250, 3: 40}


def test_bank_dir_takes_names_or_paths(tmp_path: Path) -> None:
    assert bank.bank_dir("prkd_v11_rows") == bank.SCRATCH_STATE_DIR / "prkd_v11_rows"
    assert bank.bank_dir(tmp_path) == tmp_path


def test_check_dpad_rejects_opposite_directions() -> None:
    seq = np.zeros((3, 12), dtype=np.int8)
    bank.check_dpad(seq, "ok")
    seq[1, 6] = seq[1, 7] = 1
    with pytest.raises(ValueError, match="L\\+R=1"):
        bank.check_dpad(seq, "bad")
    with pytest.raises(ValueError, match="empty"):
        bank.check_dpad(np.zeros((0, 12), dtype=np.int8), "empty")


def test_reference_covers_every_row() -> None:
    ref = bank.load_reference()
    assert set(ref) >= set(range(1, bank.LAST_ROW + 1))
    assert all(r["wr"] > 0 for r in ref.values())


def test_zeni_gaps_ranks_rows_without_emulator(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b = _bank(tmp_path, "prkd_test", {52: 769, 92: 450, 158: 1573, 202: 814})
    scored = bank.zeni_gaps(b, 50, 202, top=5, economy=False)
    assert [d["row"] for d in scored][:2] == [158, 52]
    r202 = next(d for d in scored if d["row"] == 202)
    assert r202["frames"] == 174 and r202["gap"] == 0  # 814 - 640 launch cutscene == WR 174
    out = capsys.readouterr().out
    assert "R158" in out and "R052" in out and "zeni:" in out and "WR" in out


def test_replay_rejects_conflicting_options(tmp_path):
    with pytest.raises(ValueError, match="offset"):
        bank.chain(tmp_path, 1, 2, offsets=(1,), replay_from=tmp_path)
    with pytest.raises(ValueError, match="separate source"):
        bank.chain(tmp_path, 1, 2, write=True, reuse_from=(tmp_path,))
    with pytest.raises(ValueError, match="cannot combine"):
        bank.chain(tmp_path, 1, 2, reuse_from=(tmp_path,), replay_from=tmp_path)


def test_reuse_tries_shortest_first_and_can_decline(tmp_path, monkeypatch):
    a = _bank(tmp_path, "a", {1: 20})
    b = _bank(tmp_path, "b", {1: 12})
    route = bank.Route({1: {"to_room": 42}, 2: {}}, {1: {"mode": "skill"}}, tmp_path)
    calls = []

    def probe(env, source, route, row, nxt, acts):
        calls.append((source, len(acts)))
        return None

    monkeypatch.setattr(bank, "_reuse_candidate", probe)
    assert bank._try_reuse(None, (a, b), route, 1) is None
    assert calls == [(b, 12), (a, 20)]


def test_reuse_inherited_deficit_and_progression():
    from copy import copy
    from unittest.mock import Mock

    initial = Mock(health=84)
    live = Mock(health=83)
    old_exit = Mock(health=212)
    for field in ("reserve_health", "missiles", "super_missiles", "power_bombs"):
        for st in (initial, live, old_exit):
            setattr(st, field, 0)

    end = copy(old_exit)
    end.health = 211
    assert bank._reuse_miss(end, old_exit, start=live, old=initial) is None
    end.health = 210
    assert bank._reuse_miss(end, old_exit, start=live, old=initial) == "health"
    end.boss_bits = (1,)
    assert bank._reuse_miss(end, old_exit, start=live, old=initial) == "boss_bits"


@pytest.mark.rom
def test_replay_checks_last_boundary_before_writing(tmp_path):
    import shutil

    original = bank.bank_dir("prkd_v11b_rows")
    if not bank.entry_path(original, 121).exists():
        pytest.skip("requires PRKD v11b")
    donor = _bank(tmp_path, "donor", {})
    dest = _bank(tmp_path, "dest", {119: 1, 120: 1})
    for r in (119, 120):
        shutil.copy(bank.entry_path(original, r), bank.entry_path(donor, r))
        shutil.copy(bank.row_path(original, r), bank.row_path(donor, r))
    shutil.copy(bank.entry_path(original, 119), bank.entry_path(dest, 119))
    shutil.copy(bank.entry_path(original, 120), bank.entry_path(donor, 121))
    with pytest.raises(RuntimeError, match="R121 entry RAM"):
        bank.chain(dest, 119, 120, replay_from=donor, write=True)
    assert bank.bank_lengths(dest) == {119: 1, 120: 1}
    assert not bank.entry_path(dest, 120).exists()
    shutil.copy(bank.entry_path(original, 121), bank.entry_path(donor, 121))
    assert bank.chain(dest, 119, 120, replay_from=donor, write=True) == sum(bank.bank_lengths(donor).values())
    assert bank.check(dest, 119, 120) == []


@pytest.mark.rom
def test_reuse_across_lag_change_and_miss_preserves_recorder():
    from retro_harness.env import read_state_bytes

    source = bank.bank_dir("prkd_echo_v2_rows")
    dest = bank.bank_dir("prkd_worst_replay_rows")
    if not all(bank.entry_path(d, 122).exists() for d in (source, dest)):
        pytest.skip("requires both echo and left-wall banks")
    route = bank.route_of(dest)
    env = bank._env()
    try:
        bank._load(env, read_state_bytes(bank.entry_path(dest, 119)))
        for row in (119, 120):
            assert bank._try_reuse(env, (source,), route, row) is not None
        before = env.em.get_state()
        assert bank._try_reuse(env, (source,), route, 121) is None
        assert env.em.get_state() == before
    finally:
        env.close()


@pytest.mark.rom
def test_reuse_compares_resource_cost_from_same_live_entry():
    from retro_harness.env import read_state_bytes

    source = bank.bank_dir("prkd_v8_p1_rows")
    baseline = bank.bank_dir("prkd_v11b_rows")
    dest = bank.bank_dir("prkd_v12_rows")
    if not all(bank.entry_path(d, 131).exists() for d in (source, baseline, dest)):
        pytest.skip("requires local PRKD return banks")
    env = bank._env()
    try:
        bank._load(env, read_state_bytes(bank.entry_path(dest, 130)))
        if bank.read_exit(env).rng != 0xF84E:
            pytest.skip("requires v12's v8 Spring Ball exit")
        route = bank.route_of(dest)
        assert bank._try_reuse(env, (source,), route, 130) is None
        acts = bank._try_reuse(env, (baseline, source), route, 130)
        assert len(acts) == 1150
        assert bank.read_exit(env).e == 65
    finally:
        env.close()


@pytest.mark.parametrize("opts", [{"write": True}, {"offsets": (0, 1)}, {"replay_from": Path("x")}])
def test_window_check_only_compares_same_entry_dry_runs(tmp_path, opts):
    with pytest.raises(ValueError, match="--window-check"):
        bank.chain(tmp_path, 176, 178, window_check=True, **opts)


def test_window_check_rejects_intermediate_divergence(monkeypatch):
    from types import SimpleNamespace

    ram = np.zeros(1, dtype=np.uint8)
    env = SimpleNamespace(get_ram=lambda: ram)
    monkeypatch.setattr(bank, "_load", lambda env, state: ram.fill(0))
    monkeypatch.setattr(bank, "_press", lambda env, acts: ram.fill(acts[0]))
    with pytest.raises(RuntimeError, match="R176"):
        bank._verify_window(env, b"", {176: np.array([1]), 177: np.array([2])},
                            {176: bytes([0]), 177: bytes([2])})


@pytest.mark.rom
@pytest.mark.parametrize("version,limit", [(5, 1106), (6, 1110)])
def test_kihunter_to_ship_skip_window(version, limit, capsys):
    source = bank.bank_dir(f"prkd_v13_pass{version}_rows")
    if not bank.entry_path(source, 179).exists():
        pytest.skip("requires local PRKD v13 bank")
    assert bank.chain(source, 176, 178, window_check=True) <= limit
    output = capsys.readouterr().out
    assert "reproduced every RAM boundary" in output
    assert "!GATE" not in output
    if version == 6:
        assert "missiles=1->0" in output
        assert "speed_counter=0->3" in output


@pytest.mark.rom
def test_window_rejects_stale_donor_before_running_skills(tmp_path, monkeypatch):
    import shutil

    source = bank.bank_dir("prkd_v13_pass6_rows")
    if not bank.entry_path(source, 177).exists():
        pytest.skip("requires local PRKD v13 pass 6")
    donor = _bank(tmp_path, "stale", {})
    shutil.copy(bank.row_path(source, 176), bank.row_path(donor, 176))
    for r in (176, 177):
        shutil.copy(bank.entry_path(source, 176), bank.entry_path(donor, r))
    monkeypatch.setattr(bank, "run_row", lambda *a, **kw: pytest.fail("ran skill before preflight"))
    with pytest.raises(RuntimeError, match="stale R176 tape: R177 entry RAM"):
        bank.chain(source, 176, 176, window_check=True, reuse_from=(donor,))


@pytest.mark.parametrize("donors,last", [((), 118), ((Path("donor"),), 120)])
def test_reuse_through_requires_donor_and_valid_cutoff(tmp_path, donors, last):
    with pytest.raises(ValueError, match="--reuse-through"):
        bank.chain(tmp_path, 116, 119, reuse_from=donors, reuse_through=last)


@pytest.mark.rom
def test_checked_prefix_solves_next_row_live(tmp_path, monkeypatch, capsys):
    import shutil

    source = bank.bank_dir("prkd_v13_pass6_rows")
    if not bank.entry_path(source, 178).exists():
        pytest.skip("requires local PRKD v13 pass 6")
    donor = _bank(tmp_path, "prefix", {})
    for r in (176, 177):
        shutil.copy(bank.entry_path(source, r), bank.entry_path(donor, r))
    shutil.copy(bank.row_path(source, 176), bank.row_path(donor, 176))
    solved = []
    run_row = bank.run_row

    def record(env, route, row, folder, **kwargs):
        solved.append(row)
        return run_row(env, route, row, folder, **kwargs)

    monkeypatch.setattr(bank, "run_row", record)
    bank.chain(source, 176, 177, reuse_from=(donor,), reuse_through=176, window_check=True)
    assert solved == [177]
    assert "R176 reused prefix" in capsys.readouterr().out


def test_export_bank_option_validation(tmp_path):
    existing = _bank(tmp_path, "existing", {176: 10})
    with pytest.raises(ValueError, match="--export-bank requires --window-check"):
        bank.chain(existing, 176, 176, export_bank=tmp_path / "fresh")
    with pytest.raises(FileExistsError, match="exists"):
        bank.chain(existing, 176, 176, window_check=True, export_bank=existing)
    with pytest.raises(ValueError, match="distinct"):
        bank.chain(existing, 176, 176, window_check=True, export_bank=tmp_path / "fresh",
                   reuse_from=(tmp_path / "fresh",))


def test_faster_donor_spending_stock_loses_to_stocked_donor(tmp_path, monkeypatch):
    from types import SimpleNamespace

    fast = _bank(tmp_path, "fast_spend", {117: 10})
    safe = _bank(tmp_path, "safe_stock", {117: 15})
    route = bank.Route({117: {"to_room": 0xB585}, 118: {}}, {117: {"mode": "skill"}}, tmp_path)
    ram = np.zeros(4, dtype=np.uint8)
    pressed = []

    def make_state(hp, s):
        return SimpleNamespace(
            room_id=0xB585, game_state=8, door_transition=0, door_def_ptr=0, selected_item=0,
            max_health=299, max_reserve_health=0, max_missiles=15, max_super_missiles=10,
            max_power_bombs=5, equipped_items=1, collected_items=1, equipped_beams=0x1007,
            collected_beams=0x1007, event_flags=0, boss_bits=0,
            health=hp, reserve_health=0, missiles=3, super_missiles=s, power_bombs=3,
        )

    fast_ram = np.array([1, 0, 0, 0], dtype=np.uint8)
    safe_ram = np.array([2, 0, 0, 0], dtype=np.uint8)

    def probe(_env, source, _route, _row, _nxt, _acts):
        if source == fast:
            return make_state(95, 6), fast_ram, "super_missiles"
        return make_state(110, 8), safe_ram, None

    env = SimpleNamespace(get_ram=lambda: ram)
    monkeypatch.setattr(bank, "_reuse_candidate", probe)
    monkeypatch.setattr(bank, "_press", lambda _env, acts: (pressed.append(len(acts)), ram.__setitem__(slice(None), safe_ram)))
    monkeypatch.setattr(bank, "_validate_row", lambda *a, **kw: None)

    reused = bank._try_reuse_row(env, (fast, safe), route, 117)
    assert reused is not None
    acts, chosen = reused
    assert chosen == "safe_stock" and len(acts) == 15 and pressed == [15]

    # When only the stock-spending donor is offered, reuse declines so the row solves live.
    assert bank._try_reuse_row(env, (fast,), route, 117) is None


def test_verify_window_entry_rejects_out_of_bounds_and_tampered_ram(tmp_path, monkeypatch):
    import hashlib
    import json
    from types import SimpleNamespace

    cand = tmp_path / "cand"
    cand.mkdir()
    good_ram = np.array([7, 8, 9, 10], dtype=np.uint8)
    bad_ram = np.array([7, 8, 9, 99], dtype=np.uint8)
    good_sha = hashlib.sha256(good_ram.tobytes()).hexdigest()
    (cand / bank.WINDOW_MANIFEST).write_text(json.dumps({
        "verified_start": 105,
        "verified_end": 109,
        "successor_row": 110,
        "boundary_ram_sha256": {"105": good_sha, "110": good_sha},
    }))
    current = {"ram": good_ram}
    env = SimpleNamespace(get_ram=lambda: current["ram"])
    monkeypatch.setattr(bank, "_load", lambda _env, state: current.__setitem__("ram", good_ram if state == b"ok" else bad_ram))

    assert bank._verify_window_entry(env, cand, 110, b"ok")["verified_end"] == 109
    with pytest.raises(RuntimeError, match="outside verified window"):
        bank._verify_window_entry(env, cand, 111, b"ok")
    with pytest.raises(RuntimeError, match="entry RAM mismatch"):
        bank._verify_window_entry(env, cand, 110, b"stale")


def test_gate_changes_detects_new_miss_and_fixed_gate():
    from types import SimpleNamespace

    good = SimpleNamespace(health=120, missiles=3, super_missiles=8, power_bombs=2)
    low_hp = SimpleNamespace(health=80, missiles=3, super_missiles=8, power_bombs=2)
    missed, new_missed, fixed = bank._gate_changes(117, good, low_hp)
    assert missed == ["wasteland_kzan_boost"]
    assert new_missed == ["wasteland_kzan_boost"]
    assert fixed == []
    missed2, new_missed2, fixed2 = bank._gate_changes(117, low_hp, good)
    assert missed2 == [] and new_missed2 == [] and fixed2 == ["wasteland_kzan_boost"]


@pytest.mark.rom
def test_checked_export_records_metadata_resumes_and_rejects_stale_boundary(tmp_path, monkeypatch):
    import json
    import shutil

    source = bank.bank_dir("prkd_v13_pass6_rows")
    if not bank.entry_path(source, 179).exists():
        pytest.skip("requires local PRKD v13 pass 6")

    # Export R176 live from Pass 6: R176 changes exit (M 1->0, sc 0->3, vx 1->4).
    exported = tmp_path / "cand_176"
    assert bank.chain(source, 176, 176, window_check=True, export_bank=exported) == 394
    assert bank.bank_lengths(exported) == {176: 394}
    # Never inherit prefix or suffix outside verified bounds.
    assert not bank.row_path(exported, 175).exists()
    assert not bank.row_path(exported, 177).exists()
    assert not bank.entry_path(exported, 178).exists()
    assert bank.entry_path(exported, 176).exists() and bank.entry_path(exported, 177).exists()

    meta = json.loads((exported / bank.WINDOW_MANIFEST).read_text())
    assert meta["source_bank"] == "prkd_v13_pass6_rows"
    assert meta["verified_start"] == 176 and meta["verified_end"] == 176 and meta["successor_row"] == 177
    assert meta["delta_frames"] == -100
    assert meta["first_changed_gate"] is None
    assert set(meta["boundary_ram_sha256"]) == {"176", "177"}
    assert meta["entry_ram_sha256"] == meta["boundary_ram_sha256"]["176"]
    assert meta["exit_ram_sha256"] == meta["boundary_ram_sha256"]["177"]
    r176 = meta["rows"][0]
    assert r176["executor"].startswith("skill:")
    assert r176["cumulative_delta_frames"] == -100
    assert r176["economy"] == {"e": 77, "m": 0, "s": 2, "pb": 2}
    assert r176["speed_counter"] == 3
    assert r176["equipped_beams"] == 0x1001 and r176["rng_hex"] == "0x30F0"
    assert bank.check(exported) == []

    # Resume R177..R178 from the changed R177 entry with reuse_through=177:
    # R177 reuses Pass 6 (275f, losing sc=2->0), then R178 solves live from that shifted exit.
    resumed = tmp_path / "cand_177_178"
    assert bank.chain(exported, 177, 178, window_check=True, reuse_from=(source,),
                      reuse_through=177, export_bank=resumed) == 275 + 558
    meta_res = json.loads((resumed / bank.WINDOW_MANIFEST).read_text())
    assert meta_res["source_bank"] == "prkd_v13_pass6_rows"
    assert meta_res["parent_window"] == "cand_176"
    assert meta_res["verified_start"] == 177 and meta_res["verified_end"] == 178
    assert meta_res["rows"][0]["executor"] == "reuse:prkd_v13_pass6_rows"
    assert meta_res["rows"][1]["executor"].startswith("skill:")
    assert bank.check(resumed) == []

    # Deliberately stale boundary on resume: tamper R177 entry and verify rejection before skill runs.
    shutil.copy(bank.entry_path(source, 177), bank.entry_path(exported, 177))
    monkeypatch.setattr(bank, "run_row", lambda *a, **kw: pytest.fail("ran skill on mismatched resume entry"))
    with pytest.raises(RuntimeError, match="entry RAM mismatch"):
        bank.chain(exported, 177, 177, window_check=True)
    with pytest.raises(RuntimeError, match="outside verified window"):
        bank.chain(exported, 178, 178, window_check=True)


def test_sync_lag_requires_donor(tmp_path):
    with pytest.raises(ValueError, match="--sync-lag needs --reuse-from"):
        bank.chain(tmp_path, 127, 129, sync_lag=True)


@pytest.mark.rom
def test_sync_lag_recovers_kihunter_jump_and_late_fireflea_door(tmp_path):
    """R127 shifts lag without changing length. R128 needs one extra door frame."""
    src = bank.bank_dir("prkd_v13_pass7_rows")
    donor = bank.bank_dir("prkd_v13_w3_r127_rows")
    if not all(bank.entry_path(d, 130).exists() for d in (src, donor)):
        pytest.skip("requires local v13 Lower Norfair banks")

    dest = tmp_path / "return"
    assert bank.chain(src, 127, 129, reuse_from=(donor,), sync_lag=True,
                      window_check=True, export_bank=dest) == 2184
    assert not np.array_equal(bank._read_tape(dest, 127), bank._read_tape(donor, 127))
    assert len(bank._read_tape(dest, 128)) == len(bank._read_tape(donor, 128)) + 1
    assert np.array_equal(bank._read_tape(dest, 129), bank._read_tape(donor, 129))
    end = bank.read_window_manifest(dest)["rows"][-1]
    assert not end["new_missed_gates"]


@pytest.mark.rom
def test_sync_lag_trims_early_door_without_losing_bubble_mountain_jump():
    from retro_harness.env import read_state_bytes
    from super_metroid.ram import parse_env_state

    src = bank.bank_dir("prkd_v14_return_rows")
    donor = bank.bank_dir("prkd_v13_pass4_rows")
    if not all(bank.entry_path(d, 132).exists() for d in (src, donor)):
        pytest.skip("requires local Single Chamber entries")
    env = bank._env()
    try:
        bank._load(env, read_state_bytes(bank.entry_path(src, 131)))
        if bank.read_exit(env).rng != 0xDA6E:
            pytest.skip("requires the v14 Three Musketeers exit")
        result = bank._try_reuse_row(env, (donor,), bank.route_of(src), 131, sync_lag=True)
        assert result is not None
        acts, _ = result
        assert np.array_equal(acts, bank._read_tape(donor, 131)[:-6])
        assert parse_env_state(env, mode="full").samus_x == 472
    finally:
        env.close()


def test_regression_summary_exposes_three_known_downstream_losses():
    """Fixtures matching R012-013 (+80f), R040-058 (+257f), and R073-083 (+432f) regressions."""
    r12_13 = [
        {"row": 12, "delta_frames": -23, "cumulative_delta_frames": -23,
         "changed_categories": {"pose": ["pose=10->25"], "rng": ["RNG=0x0001->0x0002"]}},
        {"row": 13, "delta_frames": 80, "cumulative_delta_frames": 57,
         "changed_categories": {"pose": ["pose=9->25"]}},
    ]
    s1 = bank.summarize_window_regressions(r12_13)
    assert s1["peak_lead_row"] == 12 and s1["peak_lead_frames"] == -23
    assert s1["first_lead_erased_row"] == 13
    assert s1["largest_giveback_row"] == 13 and s1["largest_giveback_frames"] == 80
    assert s1["first_changed"]["pose"]["row"] == 12 and s1["first_changed"]["rng"]["row"] == 12

    r40_58 = [
        {"row": 40, "delta_frames": -33, "cumulative_delta_frames": -33,
         "changed_categories": {"inventory": ["health=94->74"]}},
        {"row": 52, "delta_frames": -180, "cumulative_delta_frames": -213,
         "changed_categories": {"inventory": ["super_missiles=2->1"]}},
        {"row": 58, "delta_frames": 257, "cumulative_delta_frames": 44,
         "changed_categories": {"gates": ["NEW-MISS=attic_no_r66_farm"]}},
    ]
    s2 = bank.summarize_window_regressions(r40_58)
    assert s2["peak_lead_row"] == 52 and s2["peak_lead_frames"] == -213
    assert s2["first_lead_erased_row"] == 58 and s2["largest_giveback_frames"] == 257
    assert s2["first_changed"]["inventory"]["row"] == 40
    assert s2["first_changed"]["gates"]["row"] == 58

    r73_83 = [
        {"row": 73, "delta_frames": -10, "cumulative_delta_frames": -10,
         "changed_categories": {"pose": ["pose=10->18"]}},
        {"row": 82, "delta_frames": -20, "cumulative_delta_frames": -30,
         "changed_categories": {"inventory": ["super_missiles=1->0"], "gates": ["NEW-MISS=ice_gate_super"]}},
        {"row": 83, "delta_frames": 432, "cumulative_delta_frames": 402,
         "changed_categories": {}},
    ]
    s3 = bank.summarize_window_regressions(r73_83)
    assert s3["peak_lead_row"] == 82 and s3["peak_lead_frames"] == -30
    assert s3["first_lead_erased_row"] == 83 and s3["largest_giveback_frames"] == 432
    assert s3["first_changed"]["inventory"]["row"] == 82 and s3["first_changed"]["gates"]["row"] == 82


def test_prune_frontier_retains_diverse_resource_and_beam_branches():
    def _br(tag: str, f: int, e: int, s: int, pb: int, beams: int, bs: int = 0):
        return bank._FrontierBranch(
            tags=(tag,), state=tag.encode(), ram_sha=tag, total_frames=f,
            tapes={}, exit_ram={}, row_records=[], boundary_sha={},
            exit_info=bank.Exit(0xD95E, e, 4, s, pb, 0x1234),
            equipped_beams=beams, blue_suit=bs, speed_counter=0,
        )

    branches = [
        _br("fast_low_s", 1100, 180, 3, 1, 0x1007),
        _br("fast_dup_bucket", 1120, 185, 3, 1, 0x1007),
        _br("wave_sba_stocked", 1210, 195, 6, 2, 0x1001),
        _br("too_slow", 1800, 299, 8, 4, 0x1001),
        _br("bluesuit_high_e", 1250, 248, 3, 2, 0x1001, bs=4),
    ]
    kept = bank.prune_frontier(branches, width=3, max_slack=550)
    assert [b.tags[0] for b in kept] == ["fast_low_s", "wave_sba_stocked", "bluesuit_high_e"]


def test_ice_gate_super_economy_gate():
    from super_metroid.routes import economy

    assert economy.gate_cost(82, (150, 5, 0, 2)) == 432.0
    assert economy.gate_cost(82, (150, 5, 1, 2)) == 0.0
    assert any("ice_gate_super" in w for w in economy.gate_warnings(82, 150, 5, 0, 2))
