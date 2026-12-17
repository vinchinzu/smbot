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
