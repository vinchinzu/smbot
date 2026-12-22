"""Generate a complete all-202-rooms report vs PRKD WR and the 28-VOD ShinyZeni corpus.

Compares a PRKD bank (default: ``prkd_v14_mb6813_rows``) against:
  - ``PRKD_WR_ROOMS.csv`` (exact matched frame count per room, faster & slower than WR)
  - ``zeni_ammo_ledger.csv`` (all 28 ShinyZeni sub-41 VODs: N, mean, sample std dev,
    min/Gold, median, p10, p90, max, WR-vs-mean luck delta, matched gap vs Zeni mean &
    Gold, z-score, and exit economy deltas).

Writes both a Markdown report and a full CSV.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from super_metroid.dev.common import make_search_env
from super_metroid.paths import SCRATCH_STATE_DIR
from super_metroid.routes.economy import WR_VOD_ID, ZENI_LEDGER_CSV
from super_metroid.splice.bank import load_reference

ROOT = Path(__file__).resolve().parents[2]
WR_CSV = ROOT / "docs/routes/PRKD_WR_ROOMS.csv"
DEFAULT_MD = ROOT / "docs/research/v14_all_rooms_report.md"
DEFAULT_CSV = ROOT / "docs/research/v14_all_rooms_report.csv"


@dataclass
class RowReport:
    row: int
    name: str
    segment: str
    raw_f: int
    settle_offset: int
    ours_f: int
    wr_f: int
    vs_wr_f: int
    zeni_n: int
    zeni_mean_s: float | None
    zeni_std_s: float | None
    zeni_med_s: float | None
    zeni_min_s: float | None
    zeni_p10_s: float | None
    zeni_p90_s: float | None
    zeni_max_s: float | None
    wr_rta_s: float | None
    wr_minus_mean_f: float | None
    vs_zeni_mean_f: float | None
    vs_zeni_gold_f: float | None
    z_score: float | None
    ours_out: tuple[int, int, int, int] | None
    zeni_out_med: tuple[float, float, float, float] | None
    zeni_spent_med: tuple[float, float, float] | None
    zeni_got_med: tuple[float, float, float, float] | None
    fastest_vod: str
    owner: str


def _pct(vals: list[float], p: float) -> float:
    idx = (len(vals) - 1) * p
    lo = int(idx)
    hi = min(len(vals) - 1, lo + 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (idx - lo)


def _read_bank_exit_stocks(bank_path: Path, rows: list[int]) -> dict[int, tuple[int, int, int, int]]:
    """Read exit E/M/S/PB for row r from row r+1's entry state (exact, no stepping)."""
    env = make_search_env()
    out: dict[int, tuple[int, int, int, int]] = {}
    try:
        for r in rows:
            nxt = bank_path / f"v4_row_{r + 1:03d}_entry.state"
            if not nxt.exists():
                continue
            env.em.set_state(gzip.decompress(nxt.read_bytes()))
            ram = env.get_ram()
            e = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
            m = int(ram[0x09C6]) | (int(ram[0x09C7]) << 8)
            s = int(ram[0x09CA]) | (int(ram[0x09CB]) << 8)
            pb = int(ram[0x09CE]) | (int(ram[0x09CF]) << 8)
            out[r] = (e, m, s, pb)
    finally:
        env.close()
    return out


def _load_wr_meta() -> dict[int, dict[str, str]]:
    meta: dict[int, dict[str, str]] = {}
    with WR_CSV.open(newline="") as fh:
        for rec in csv.DictReader(fh):
            meta[int(rec["row"])] = rec
    return meta


def _load_zeni_raw() -> tuple[int, dict[int, list[dict[str, str]]]]:
    by_row: dict[int, list[dict[str, str]]] = defaultdict(list)
    vods: set[str] = set()
    with ZENI_LEDGER_CSV.open(newline="") as fh:
        for rec in csv.DictReader(fh):
            vods.add(rec["vod"])
            if rec.get("prev_matched") == "1":
                by_row[int(rec["row"])].append(rec)
    return len(vods), by_row


def build_report(bank_name: str) -> tuple[int, list[RowReport]]:
    bank_path = SCRATCH_STATE_DIR / bank_name
    if not bank_path.is_dir():
        raise FileNotFoundError(f"Bank not found: {bank_path}")
    ref = load_reference()
    wr_meta = _load_wr_meta()
    n_vods, zeni_raw = _load_zeni_raw()
    rows = sorted(ref)
    exits = _read_bank_exit_stocks(bank_path, rows)

    reports: list[RowReport] = []
    for r in rows:
        npy = bank_path / f"v4_row_{r:03d}.npy"
        raw_f = int(len(np.load(npy)))
        settle_offset = int(ref[r].get("settle_offset", 0))
        ours_f = raw_f + settle_offset
        wr_f = int(ref[r]["wr"])
        vs_wr_f = ours_f - wr_f
        meta = wr_meta.get(r, {})
        seg = meta.get("segment", "")
        owner = meta.get("owner", "")

        grp = zeni_raw.get(r, [])
        rtas = sorted(float(x["rta_s"]) for x in grp if x.get("rta_s"))
        zeni_n = len(rtas)
        zeni_mean_s = statistics.mean(rtas) if rtas else None
        zeni_std_s = statistics.stdev(rtas) if len(rtas) >= 2 else (0.0 if rtas else None)
        zeni_med_s = statistics.median(rtas) if rtas else None
        zeni_min_s = rtas[0] if rtas else None
        zeni_p10_s = _pct(rtas, 0.10) if rtas else None
        zeni_p90_s = _pct(rtas, 0.90) if rtas else None
        zeni_max_s = rtas[-1] if rtas else None

        wr_rta_s = next(
            (float(x["rta_s"]) for x in grp if x["vod"] == WR_VOD_ID and x.get("rta_s")),
            None,
        )
        wr_minus_mean_f: float | None = None
        vs_zeni_mean_f: float | None = None
        vs_zeni_gold_f: float | None = None
        z_score: float | None = None
        if wr_rta_s is not None and zeni_mean_s is not None and zeni_min_s is not None:
            wr_minus_mean_f = (wr_rta_s - zeni_mean_s) * 60.0
            # ours_f - wr_f + (wr_rta_s - zeni_mean_s)*60 = ours - zeni_mean on the same frame scale
            vs_zeni_mean_f = vs_wr_f + wr_minus_mean_f
            vs_zeni_gold_f = vs_wr_f + (wr_rta_s - zeni_min_s) * 60.0
            if zeni_std_s is not None and zeni_std_s > 1e-6:
                z_score = vs_zeni_mean_f / (zeni_std_s * 60.0)

        zeni_out_med = None
        zeni_spent_med = None
        zeni_got_med = None
        if grp:
            med = lambda k: float(statistics.median(int(x[k]) for x in grp))  # noqa: E731
            zeni_out_med = (med("out_E"), med("out_M"), med("out_S"), med("out_PB"))
            zeni_spent_med = (med("spent_M"), med("spent_S"), med("spent_PB"))
            zeni_got_med = (med("got_E"), med("got_M"), med("got_S"), med("got_PB"))

        fastest_vod = ""
        timed = [(x["vod"], float(x["vod_t"]), float(x["rta_s"])) for x in grp if x.get("rta_s")]
        if timed:
            v, vt, rt = min(timed, key=lambda t: t[2])
            fastest_vod = f"{v}@{vt:.0f}s({rt:.2f}s)"

        reports.append(
            RowReport(
                row=r,
                name=str(ref[r]["name"]),
                segment=seg,
                raw_f=raw_f,
                settle_offset=settle_offset,
                ours_f=ours_f,
                wr_f=wr_f,
                vs_wr_f=vs_wr_f,
                zeni_n=zeni_n,
                zeni_mean_s=zeni_mean_s,
                zeni_std_s=zeni_std_s,
                zeni_med_s=zeni_med_s,
                zeni_min_s=zeni_min_s,
                zeni_p10_s=zeni_p10_s,
                zeni_p90_s=zeni_p90_s,
                zeni_max_s=zeni_max_s,
                wr_rta_s=wr_rta_s,
                wr_minus_mean_f=wr_minus_mean_f,
                vs_zeni_mean_f=vs_zeni_mean_f,
                vs_zeni_gold_f=vs_zeni_gold_f,
                z_score=z_score,
                ours_out=exits.get(r),
                zeni_out_med=zeni_out_med,
                zeni_spent_med=zeni_spent_med,
                zeni_got_med=zeni_got_med,
                fastest_vod=fastest_vod,
                owner=owner,
            )
        )
    return n_vods, reports


def _fmt_f(val: float | None, signed: bool = True) -> str:
    if val is None:
        return "n/a"
    return f"{val:+.0f}f" if signed else f"{val:.0f}f"


def _fmt_s(val: float | None) -> str:
    return "n/a" if val is None else f"{val:.2f}s"


def _fmt_std(val: float | None) -> str:
    if val is None:
        return "n/a"
    return f"{val:.2f}s ({val * 60.0:.0f}f)"


def _fmt_z(val: float | None) -> str:
    return "n/a" if val is None else f"{val:+.2f}σ"


def _fmt_stock(st: tuple[float, float, float, float] | tuple[int, int, int, int] | None) -> str:
    if st is None:
        return "n/a"
    return "/".join(f"{v:g}" for v in st)


def _row_line(x: RowReport) -> str:
    return (
        f"| R{x.row:03d} | {x.name} | {x.ours_f} | {x.wr_f} | **{x.vs_wr_f:+d}f** | "
        f"{x.zeni_n} | {_fmt_s(x.zeni_mean_s)} | {_fmt_std(x.zeni_std_s)} | {_fmt_s(x.zeni_min_s)} | "
        f"{_fmt_f(x.wr_minus_mean_f)} | {_fmt_f(x.vs_zeni_mean_f)} | {_fmt_f(x.vs_zeni_gold_f)} | "
        f"{_fmt_z(x.z_score)} | `{_fmt_stock(x.ours_out)}` | `{_fmt_stock(x.zeni_out_med)}` |"
    )


_TABLE_HDR = (
    "| Row | Room | Ours (f) | WR (f) | vs WR | N | Zeni Mean | Zeni Std (s/f) | Zeni Min | "
    "WR−Mean | vs Mean | vs Gold | z-score | Ours Exit | Zeni Med Exit |\n"
    "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|"
)


def write_outputs(bank_name: str, n_vods: int, rows: list[RowReport], md_path: Path, csv_path: Path) -> None:
    # Write full CSV first
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([
            "row", "name", "segment", "raw_f", "settle_offset", "ours_f", "wr_f", "vs_wr_f",
            "zeni_n", "zeni_mean_s", "zeni_std_s", "zeni_std_f", "zeni_med_s", "zeni_min_s",
            "zeni_p10_s", "zeni_p90_s", "zeni_max_s", "wr_rta_s", "wr_minus_mean_f",
            "vs_zeni_mean_f", "vs_zeni_gold_f", "z_score",
            "ours_out_E", "ours_out_M", "ours_out_S", "ours_out_PB",
            "zeni_med_out_E", "zeni_med_out_M", "zeni_med_out_S", "zeni_med_out_PB",
            "fastest_vod", "owner",
        ])
        for x in rows:
            oo = x.ours_out or ("", "", "", "")
            zo = x.zeni_out_med or ("", "", "", "")
            w.writerow([
                x.row, x.name, x.segment, x.raw_f, x.settle_offset, x.ours_f, x.wr_f, x.vs_wr_f,
                x.zeni_n,
                f"{x.zeni_mean_s:.4f}" if x.zeni_mean_s is not None else "",
                f"{x.zeni_std_s:.4f}" if x.zeni_std_s is not None else "",
                f"{x.zeni_std_s * 60.0:.2f}" if x.zeni_std_s is not None else "",
                f"{x.zeni_med_s:.4f}" if x.zeni_med_s is not None else "",
                f"{x.zeni_min_s:.4f}" if x.zeni_min_s is not None else "",
                f"{x.zeni_p10_s:.4f}" if x.zeni_p10_s is not None else "",
                f"{x.zeni_p90_s:.4f}" if x.zeni_p90_s is not None else "",
                f"{x.zeni_max_s:.4f}" if x.zeni_max_s is not None else "",
                f"{x.wr_rta_s:.4f}" if x.wr_rta_s is not None else "",
                f"{x.wr_minus_mean_f:.2f}" if x.wr_minus_mean_f is not None else "",
                f"{x.vs_zeni_mean_f:.2f}" if x.vs_zeni_mean_f is not None else "",
                f"{x.vs_zeni_gold_f:.2f}" if x.vs_zeni_gold_f is not None else "",
                f"{x.z_score:.3f}" if x.z_score is not None else "",
                *oo, *zo, x.fastest_vod, x.owner,
            ])

    slower = sorted([x for x in rows if x.vs_wr_f > 0], key=lambda x: -x.vs_wr_f)
    tied = [x for x in rows if x.vs_wr_f == 0]
    faster = sorted([x for x in rows if x.vs_wr_f < 0], key=lambda x: x.vs_wr_f)

    total_ours = sum(x.ours_f for x in rows)
    total_wr = sum(x.wr_f for x in rows)
    net_vs_wr = sum(x.vs_wr_f for x in rows)
    sum_slower = sum(x.vs_wr_f for x in slower)
    sum_faster = sum(x.vs_wr_f for x in faster)

    anchored = [x for x in rows if x.vs_zeni_mean_f is not None]
    net_vs_mean = sum(x.vs_zeni_mean_f for x in anchored if x.vs_zeni_mean_f is not None)
    net_vs_gold = sum(x.vs_zeni_gold_f for x in anchored if x.vs_zeni_gold_f is not None)
    sum_slower_mean = sum(x.vs_zeni_mean_f for x in anchored if x.vs_zeni_mean_f is not None and x.vs_zeni_mean_f > 0)
    sum_faster_mean = sum(x.vs_zeni_mean_f for x in anchored if x.vs_zeni_mean_f is not None and x.vs_zeni_mean_f < 0)

    # Hidden discoveries
    # 1. "False leads": we beat or tie WR, yet we are STILL slower than Zeni's 28-VOD mean (or Gold by >= 15f)!
    false_leads_mean = sorted(
        [x for x in anchored if x.vs_wr_f <= 0 and x.vs_zeni_mean_f is not None and x.vs_zeni_mean_f >= 5.0],
        key=lambda x: -(x.vs_zeni_mean_f or 0.0),
    )
    false_leads_gold = sorted(
        [
            x for x in anchored
            if x.vs_wr_f <= 0 and x.vs_zeni_gold_f is not None and x.vs_zeni_gold_f >= 15.0
            and x not in false_leads_mean
        ],
        key=lambda x: -(x.vs_zeni_gold_f or 0.0),
    )

    # 2. Small deterministic bleeders: +8f..+65f vs WR (often overlooked outside top-15) with tight std <= 0.6s (36f)
    small_det = sorted(
        [
            x for x in rows
            if 8 <= x.vs_wr_f <= 65 and x.zeni_std_s is not None and x.zeni_std_s <= 0.60
        ],
        key=lambda x: (-(x.z_score if x.z_score is not None else -999.0), -x.vs_wr_f),
    )

    # 3. Extreme positive z-scores (our bot is >= +2.0 sigma slower than ShinyZeni's 28-run mean!)
    extreme_z = sorted(
        [x for x in anchored if x.z_score is not None and x.z_score >= 2.0 and (x.vs_zeni_mean_f or 0) >= 10.0],
        key=lambda x: -(x.z_score or 0.0),
    )

    # 4. Rooms where we already beat Zeni Gold (min across all 28 VODs!)
    beat_gold = sorted(
        [x for x in anchored if x.vs_zeni_gold_f is not None and x.vs_zeni_gold_f < 0],
        key=lambda x: x.vs_zeni_gold_f or 0.0,
    )

    # 5. Stock divergence rooms (Super diff <= -2 or PB diff <= -2 or E diff <= -40)
    stock_div = [
        x for x in rows
        if x.ours_out is not None and x.zeni_out_med is not None and (
            (x.ours_out[2] - x.zeni_out_med[2]) <= -3
            or (x.ours_out[3] - x.zeni_out_med[3]) <= -2
            or (x.ours_out[0] - x.zeni_out_med[0]) <= -50
        )
    ]

    # Segment summary
    spans = [
        ("Opening (Ceres -> Alpha PB)", 1, 44),
        ("Wrecked Ship + Attic + Gravity", 45, 68),
        ("Red Tower + Spazer + Ice + Cathedral", 69, 94),
        ("Upper/Lower Norfair + Ridley + Wasteland", 95, 126),
        ("LN Return + Kraid + Maridia", 127, 175),
        ("Tourian + Mother Brain + Escape", 176, 202),
    ]

    lines: list[str] = []
    lines.append(f"# PRKD v14 All-202-Rooms Statistical Report (`{bank_name}`)")
    lines.append("")
    lines.append(
        f"Complete room-by-room comparison of `{bank_name}` (**{total_ours:,}f** matched Ceres control → boarding, "
        f"**`{total_ours // 3600}:{(total_ours % 3600) / 60:05.2f}`**) "
        f"against **PRKD WR** (`NmMx9s-77Qo`, **{total_wr:,}f**) and all **{n_vods} ShinyZeni sub-41 VODs** "
        f"(`zeni_ammo_ledger.csv`, sample mean & sample std dev across matched splits)."
    )
    lines.append("")
    lines.append(
        "> **Calibration note:** `zeni_ammo_ledger.csv` records AutoSplitter `rta_s` (excluding door transition frames), "
        "whereas `Ours (f)` and `WR (f)` include exact matched door transitions (`settle_offset` applied). "
        "For the **193/202** rows where WR (`NmMx9s-77Qo`) is timed in the ledger, we compute exact apples-to-apples "
        "frame deltas via `vs Mean = (Ours − WR) + (WR_rta − Zeni_mean) × 60`, `vs Gold = (Ours − WR) + (WR_rta − Zeni_min) × 60`, "
        "and `z-score = vs Mean / (Zeni_std × 60)`. Positive `WR−Mean` means WR itself was *slower* than Zeni's 28-run average "
        "(so beating WR in that room can hide easy gains!)."
    )
    lines.append("")
    lines.append("## Executive Summary")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---:|")
    lines.append(f"| Bank matched total (R001–R202) | **{total_ours:,}f** (`{total_ours // 3600}:{(total_ours % 3600) / 60:05.2f}`) |")
    lines.append(f"| PRKD WR total (R001–R202) | **{total_wr:,}f** (`{total_wr // 3600}:{(total_wr % 3600) / 60:05.2f}`) |")
    lines.append(f"| Net gap vs WR (all 202 rooms) | **{net_vs_wr:+d}f** ({net_vs_wr / 60:+.2f}s) |")
    lines.append(f"| Rooms **slower** than WR (`gap > 0`) | **{len(slower)} rooms**, total **+{sum_slower:,}f** (+{sum_slower / 60:.2f}s) |")
    lines.append(f"| Rooms **tied** with WR (`gap == 0`) | **{len(tied)} rooms** |")
    lines.append(f"| Rooms **faster** than WR (`gap < 0`) | **{len(faster)} rooms**, total **{sum_faster:,}f** ({sum_faster / 60:.2f}s) |")
    lines.append(f"| Net gap vs **Zeni 28-VOD Mean** (193 WR-anchored rows) | **{net_vs_mean:+.0f}f** ({net_vs_mean / 60:+.2f}s) — slower sum `+{sum_slower_mean:.0f}f`, faster sum `{sum_faster_mean:.0f}f` |")
    lines.append(f"| Net gap vs **Zeni 28-VOD Gold (Min)** (193 WR-anchored rows) | **{net_vs_gold:+.0f}f** ({net_vs_gold / 60:+.2f}s) |")
    lines.append(f"| Rooms where we already **beat Zeni Gold** (all 28 VODs) | **{len(beat_gold)} rooms** |")
    lines.append(f"| Small deterministic bleeders (`+8..+65f`, `std ≤ 0.60s`) | **{len(small_det)} rooms**, total **+{sum(x.vs_wr_f for x in small_det):,}f** (+{sum(x.vs_wr_f for x in small_det) / 60:.2f}s) |")
    lines.append(f"| **False leads** (≤ WR yet slower than Zeni Mean by ≥5f) | **{len(false_leads_mean)} rooms**, total **+{sum(x.vs_zeni_mean_f or 0 for x in false_leads_mean):.0f}f** vs Mean |")
    lines.append("")

    lines.append("## Macro Segment Breakdown")
    lines.append("")
    lines.append("| Span | Rows | Slower (# / f) | Faster (# / f) | Net vs WR | Net vs Zeni Mean | Net vs Zeni Gold | Small Det (`+8..65f, std≤0.6s`) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for label, lo, hi in spans:
        sub = [x for x in rows if lo <= x.row <= hi]
        sl = [x for x in sub if x.vs_wr_f > 0]
        fa = [x for x in sub if x.vs_wr_f < 0]
        anc = [x for x in sub if x.vs_zeni_mean_f is not None]
        sd = [x for x in sub if 8 <= x.vs_wr_f <= 65 and x.zeni_std_s is not None and x.zeni_std_s <= 0.60]
        net_wr = sum(x.vs_wr_f for x in sub)
        net_m = sum(x.vs_zeni_mean_f or 0 for x in anc)
        net_g = sum(x.vs_zeni_gold_f or 0 for x in anc)
        lines.append(
            f"| {label} | R{lo:03d}–R{hi:03d} | {len(sl)} / +{sum(x.vs_wr_f for x in sl)}f | "
            f"{len(fa)} / {sum(x.vs_wr_f for x in fa)}f | **{net_wr:+d}f** | {net_m:+.0f}f | {net_g:+.0f}f | "
            f"{len(sd)} / +{sum(x.vs_wr_f for x in sd)}f |"
        )
    lines.append("")

    # Hidden Hint 1: False Leads
    lines.append("## Hidden Gains #1 — \"False Leads\" (Currently ≤ WR, Yet Slower Than Zeni Mean / Gold)")
    lines.append("")
    lines.append("These rooms look green against WR (`vs WR <= 0`), so they don't show up in WR-gap lists — **but WR lost time there**, and ShinyZeni's 28-run mean/Gold reveals free frames sitting on the table:")
    lines.append("")
    lines.append("### 1A. Beating/Tying WR, yet Slower than Zeni 28-VOD Mean (≥ +5f)")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in false_leads_mean:
        lines.append(_row_line(x))
    lines.append("")

    lines.append("### 1B. Beating/Tying WR & Mean, yet ≥ +15f Behind Zeni Gold (Min)")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in false_leads_gold:
        lines.append(_row_line(x))
    lines.append("")

    # Hidden Hint 2: Small deterministic bleeders
    lines.append(f"## Hidden Gains #2 — Small Deterministic Bleeders (`+8f..+65f` vs WR, Zeni `std ≤ 0.60s`) — **{len(small_det)} rooms, +{sum(x.vs_wr_f for x in small_det)}f ({sum(x.vs_wr_f for x in small_det)/60:.2f}s)**")
    lines.append("")
    lines.append("Low-variance rooms where ShinyZeni executes tightly every run (tiny std dev), ranked by z-score (how far outside human execution distribution we are). Nearly every frame here is deterministic movement/door-entry optimization:")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in small_det:
        lines.append(_row_line(x))
    lines.append("")

    # Hidden Hint 3: Extreme Z-score outliers
    lines.append(f"## Hidden Gains #3 — Extreme Statistical Outliers (`z ≥ +2.0σ` slower than Zeni Mean, ≥ +10f) — **{len(extreme_z)} rooms**")
    lines.append("")
    lines.append("Rooms where our bot is **more than 2 standard deviations slower** than ShinyZeni's 28-run distribution — almost guaranteed structural/strat/economy bugs rather than RNG:")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in extreme_z:
        lines.append(_row_line(x))
    lines.append("")

    # Hidden Hint 4: Economy/Stock Divergences
    lines.append(f"## Hidden Gains #4 — Major Exit Economy Divergences vs Zeni Median (`ΔE ≤ -50`, `ΔS ≤ -3`, or `ΔPB ≤ -2`)")
    lines.append("")
    lines.append("| Row | Room | vs WR | vs Mean | Ours Exit `E/M/S/PB` | Zeni Med Exit | ΔE / ΔM / ΔS / ΔPB |")
    lines.append("|---|---|---:|---:|---|---|---|")
    for x in stock_div:
        oo = x.ours_out
        zo = x.zeni_out_med
        assert oo is not None and zo is not None
        de, dm, ds, dpb = oo[0] - zo[0], oo[1] - zo[1], oo[2] - zo[2], oo[3] - zo[3]
        lines.append(
            f"| R{x.row:03d} | {x.name} | {x.vs_wr_f:+d}f | {_fmt_f(x.vs_zeni_mean_f)} | "
            f"`{_fmt_stock(oo)}` | `{_fmt_stock(zo)}` | `{de:+.0f} / {dm:+.0f} / {ds:+.0f} / {dpb:+.0f}` |"
        )
    lines.append("")

    # Section 1: ALL rooms slower than WR
    lines.append(f"## All Rooms SLOWER Than WR ({len(slower)} rooms, total `+{sum_slower:,}f` / `+{sum_slower/60:.2f}s`)")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in slower:
        lines.append(_row_line(x))
    lines.append("")

    # Section 2: ALL rooms faster than or tied with WR
    lines.append(f"## All Rooms FASTER Than or Tied With WR ({len(faster)} faster + {len(tied)} tied, total `{sum_faster:,}f` / `{sum_faster/60:.2f}s`)")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in faster + tied:
        lines.append(_row_line(x))
    lines.append("")

    # Section 3: Complete Chronological Table (R001-R202)
    lines.append("## Complete Chronological Table (R001–R202)")
    lines.append("")
    lines.append(_TABLE_HDR)
    for x in rows:
        lines.append(_row_line(x))
    lines.append("")

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines) + "\n")
    print(f"Wrote {md_path} ({len(lines)} lines) and {csv_path}")
    print(f"Summary ({bank_name}): {total_ours}f vs WR {total_wr}f ({net_vs_wr:+d}f) | "
          f"slower={len(slower)} (+{sum_slower}f) tied={len(tied)} faster={len(faster)} ({sum_faster}f) | "
          f"vs Zeni Mean={net_vs_mean:+.0f}f | vs Zeni Gold={net_vs_gold:+.0f}f")
    print(f"False leads (>=+5f vs Mean while <=WR): {len(false_leads_mean)} rooms (+{sum(x.vs_zeni_mean_f or 0 for x in false_leads_mean):.0f}f)")
    print(f"Small deterministic bleeders (+8..65f, std<=0.6s): {len(small_det)} rooms (+{sum(x.vs_wr_f for x in small_det)}f)")
    print(f"Extreme outliers (z >= +2.0 sigma): {len(extreme_z)} rooms")
    print(f"Rooms beating Zeni Gold (all 28 VODs): {len(beat_gold)} rooms")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", default="prkd_v14_mb6813_rows")
    ap.add_argument("--md", type=Path, default=DEFAULT_MD)
    ap.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    args = ap.parse_args()
    n_vods, rows = build_report(args.bank)
    write_outputs(args.bank, n_vods, rows, args.md, args.csv)


if __name__ == "__main__":
    main()
