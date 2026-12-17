"""Compare PRKD against ShinyZeni's 40:22.010 with --wr (requires review trace).
Without --wr, retain the legacy second-run and KPDR V11 / TAS comparison.

Usage:
    uv run python snes/super_metroid/scripts/tools/prkd_room_compare.py --wr --stem PATH --check
    uv run python snes/super_metroid/scripts/tools/prkd_room_compare.py \
        --stem snes/super_metroid/recordings/speed_benchmarks/prkd_v2/prkd_v2_credits_clean
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

GAME_DIR = Path(__file__).resolve().parents[2]
DEFAULT_STEM = GAME_DIR / "recordings/speed_benchmarks/prkd_v2/prkd_v2_credits_clean"
DEFAULT_PROFILE = GAME_DIR / "policies/route_profiles/prkd_v2.json"
V1_STEM = GAME_DIR / "recordings/speed_benchmarks/prkd_v1/prkd_v1_credits_clean"
V11_STEM = GAME_DIR / "recordings/speed_benchmarks/v11_wip/v11_r339_fast9_clean"
V11_PROFILE = GAME_DIR / "policies/route_profiles/v11_mainline.json"
VOD2_SPLITS = GAME_DIR / "refs/yt_reference/dbDYK6db_uo/dataset/room_splits.json"
OUT_MD = GAME_DIR / "docs/routes/PRKD_V2_ROOM_COMPARE.md"
OUT_CSV = GAME_DIR / "docs/routes/PRKD_V2_ROOM_COMPARE.csv"
TAS_MANIFEST = GAME_DIR / "tas/slices/prkd_auto/manifest.json"
SNIQ_ANY_MOVIE = "sniq_any_3653M.lsmv"

# PRKD row -> window (W0..W7), per V5-02 card.
WINDOW_RANGES: tuple[tuple[int, int, str], ...] = (
    (1, 11, "W0"),
    (12, 27, "W1"),
    (28, 53, "W2"),
    (54, 122, "W3"),
    (123, 142, "W4"),
    (143, 163, "W5"),
    (164, 195, "W6"),
    (196, 202, "W7"),
)


def _window_for_row(row: int) -> str:
    for lo, hi, label in WINDOW_RANGES:
        if lo <= row <= hi:
            return label
    raise ValueError(f"row {row} outside 1..202")


def _load_tas_frames(manifest_path: Path = TAS_MANIFEST) -> dict[int, int]:
    """Per-row Sniq any% TAS visit frames from the prkd_auto manifest.

    Manifest structure: {"edges": [{"row": N, "from_room": ..., "visits":
    [{"movie": "sniq_any_3653M.lsmv", "previous_room": ..., "start_frame": ...,
    "frames": ...}, ...], ...}, ...]}. Prefer the any% visit whose
    previous_room matches the predecessor edge's from_room (route context);
    for repeated edges, earlier rows take the earlier unused visit. Rows
    with no sniq_any visit are absent (empty in output).
    """
    if not manifest_path.exists():
        return {}
    manifest = json.loads(manifest_path.read_text())
    edges = sorted(manifest.get("edges", []), key=lambda e: int(e["row"]))
    out: dict[int, int] = {}
    used_starts: set[int] = set()
    for idx, edge in enumerate(edges):
        row = int(edge["row"])
        prev_from = edges[idx - 1]["from_room"] if idx > 0 else None
        candidates = [
            v
            for v in edge.get("visits", [])
            if v.get("movie") == SNIQ_ANY_MOVIE and v.get("frames") is not None
        ]
        if not candidates:
            continue
        pref = [v for v in candidates if v.get("previous_room") == prev_from]
        pool = sorted(pref or candidates, key=lambda v: int(v.get("start_frame", 0)))
        chosen = next(
            (v for v in pool if int(v.get("start_frame", -1)) not in used_starts),
            pool[0],
        )
        start = chosen.get("start_frame")
        if start is not None:
            used_starts.add(int(start))
        out[row] = int(chosen["frames"])
    return out


def _fmt_time(frames: int) -> str:
    sign = "-" if frames < 0 else ""
    f = abs(frames)
    secs = f / 60.0
    m = int(secs // 60)
    s = secs - m * 60
    if m > 0:
        return f"{sign}{m}:{s:05.2f}"
    return f"{sign}{s:.2f}s"


def _fmt_delta(frames: int) -> str:
    sign = "+" if frames > 0 else ("-" if frames < 0 else "")
    return f"{sign}{abs(frames)}f ({sign}{abs(frames)/60.0:.2f}s)"


def _load_v11_entries(v11_rep: dict[str, Any], v11_prof: dict[str, Any]) -> list[dict[str, Any]]:
    rules_by_start = {int(r["start_row"]): r for r in v11_prof.get("rules", [])}
    rows = v11_rep["rows"][1:]  # skip boot row 1
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(rows):
        r = rows[i]
        rule = rules_by_start.get(int(r["row"]), {})
        if (
            i + 1 < len(rows)
            and (r["to_room"] is None or r["to_room"] == r["room"])
            and rows[i + 1]["room"] == r["room"]
        ):
            r2 = rows[i + 1]
            rule2 = rules_by_start.get(int(r2["row"]), {})
            out.append(
                {
                    "v11_rows": f"r{r['row']}+{r2['row']}",
                    "start_row": int(r["row"]),
                    "end_row": int(rule2.get("end_row", r2["row"])),
                    "room": r["room"],
                    "to_room": r2["to_room"],
                    "frames": int(r["frames"]) + int(r2["frames"]),
                    "target": f"{rule.get('target', r.get('method'))} + {rule2.get('target', r2.get('method'))}",
                    "rule_id": f"{rule.get('rule_id', '')}+{rule2.get('rule_id', '')}",
                }
            )
            i += 2
        else:
            end_r = int(rule.get("end_row", r["row"]))
            out.append(
                {
                    "v11_rows": f"r{r['row']}" if end_r == int(r["row"]) else f"r{r['row']}..{end_r}",
                    "start_row": int(r["row"]),
                    "end_row": end_r,
                    "room": r["room"],
                    "to_room": r["to_room"],
                    "frames": int(r["frames"]),
                    "target": rule.get("target") or r.get("method"),
                    "rule_id": rule.get("rule_id") or "",
                }
            )
            i += 1
    return out


# Explicit disambiguation for rooms visited multiple times in different contexts
# or bundled into a multi-room V11 rule.
# Maps PRKD build row (1..202) -> (v11_start_row, note)
V11_EXPLICIT_ROW: dict[int, tuple[int | None, str]] = {
    # Ceres multi-room bundled in V11 r3 (rows 2..8)
    2: (None, "bundled in V11 r3 (3,709f for R2-R8)"),
    3: (None, "bundled in V11 r3"),
    4: (None, "bundled in V11 r3"),
    5: (None, "bundled in V11 r3"),
    6: (None, "bundled in V11 r3"),
    7: (None, "bundled in V11 r3"),
    8: (None, "bundled in V11 r3"),
    # Landing site first visit vs Tourian visit vs Escape
    12: (13, ""),
    178: (307, "V11 Gunship refill"),
    202: (339, ""),
    # Early Climb return (R22-R24 bundled in V11 r26..28 = 1,686f TAS return)
    22: (None, "bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f)"),
    23: (None, "bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f)"),
    24: (26, "V11 TAS climb return r26..28 (1,686f for R22-R24 vs 3,281f)"),
    # Parlor visits: R13 outbound, R25 to Flyway, R29 to Terminator, R179 to Terminator (Tourian), R201 escape
    13: (14, ""),
    25: (29, "V11 parlor_climb_to_flyway"),
    29: (34, "V11 parlor_alcatraz_beam"),
    179: (308, ""),
    201: (338, ""),
    # Terminator visits: R30 early, R180 Tourian
    30: (35, ""),
    180: (309, ""),
    # Green Pirates / Lower Mushrooms / Green Brinstar Elevator (R31-33 bundled in V11 r36..38)
    31: (None, "bundled in V11 r36..38 (1,538f vs 1,538f)"),
    32: (None, "bundled in V11 r36..38"),
    33: (36, "V11 r36..38 (1,538f for R31-R33)"),
    # Green Brinstar Main Shaft / Early Supers (V11 r39 is full 4,093f loop incl. Bridge Missile)
    34: (None, "V11 r39 bundles Early Supers + Bridge Missile"),
    35: (None, "V11 takes Bridge Missile"),
    36: (None, "V11 r39 bundles Main Shaft -> Dachora"),
    # Big Pink Charge: V11 r41..47 skips Big Pink Missile (took Bridge Missile instead)
    38: (41, "V11 charge_fast (1,770f; skips Big Pink Missile, PRKD needs +Missile)"),
    # Red Tower first ascent (no HJ/Speed) vs V11 r127 (has HJ/Speed) vs r297 (has SJ)
    41: (None, "PRKD climbs Red Tower with no HJ/Speed (V11 r127 has HJ/Speed)"),
    # Hellway -> Caterpillar: V11 r128 has Speed Booster
    42: (128, "V11 r128 uses Speed Booster (PRKD has no Speed yet)"),
    # Caterpillar -> Alpha PB: V11 r129
    43: (129, "V11 moonfall"),
    # Alpha PB collect+return: V11 r130+131
    44: (130, "V11 alpha_pb collect+return"),
    # Caterpillar -> Elevator (first visit R45 vs Maridia exit R174)
    45: (132, "V11 r132 has no Cacatac Super farm"),
    174: (303, "V11 r303 has SJ (PRKD enters from Red Fish)"),
    # Red Brinstar Elevator -> Kihunter (R46 first visit, R175 Tourian)
    46: (133, ""),
    175: (304, ""),
    # Kihunter -> Moat -> West Ocean (PRKD has no Speed Booster; V11 r134..136 shinesparks)
    47: (None, "V11 r134..136 shinesparks across Moat/Ocean (PRKD has no Speed yet)"),
    48: (None, "PRKD CWJ Moat Missile (no Speed)"),
    49: (None, "PRKD West Ocean floor run (no Speed)"),
    # Below Spazer -> West Tube (R74): V11 enters from lower west floor (skipped Spazer)
    74: (162, "V11 enters from lower west floor (skipped Spazer); PRKD drops from Spazer"),
    # Business -> Hi-Jump -> Business (R79-82): V11 r84 bundles entire HJ loop (4,446f)
    79: (None, "V11 r84 bundles Business->HJ->Cathedral (4,446f)"),
    80: (None, "bundled in V11 r84"),
    81: (None, "bundled in V11 r84"),
    82: (None, "bundled in V11 r84"),
    # Ice Beam Snake + Ice + Return (R86-90): V11 r114..115 (848f) and r116..119 (1,419f)
    86: (114, "V11 r114..115 (848f for Snake+Ice pickup)"),
    87: (None, "bundled in V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f)"),
    88: (None, "bundled in V11 r116..119"),
    89: (None, "bundled in V11 r116..119"),
    90: (116, "V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f)"),
    # Speed Booster Hall + Room + Return (R97-99): V11 r96 (1,716f) + r97..98 (964f)
    97: (96, "V11 r96 (1,716f for Hall+Speed pickup vs PRKD R97+R98 = 2,095f)"),
    98: (None, "bundled in V11 r96 (collect) + r97..98 (exit)"),
    99: (97, "V11 r97..98 (964f for Speed exit+Hall return)"),
    # Double Chamber -> Wave -> Double (R103-104): V11 r102..103 (1,576f) + r104 (259f)
    103: (102, "V11 r102..103 includes Wave pickup (1,576f vs PRKD R103+R104 = 1,488f)"),
    104: (104, "V11 r104 exit only (259f; pickup in r102..103)"),
    # Single Chamber -> Bubble Mountain (R131): V11 r283 (from Three Musketeers), NOT r106 (from Double Chamber)
    131: (283, "V11 r283 LN escape return (has SJ)"),
    # Business Center -> Warehouse (R136): V11 r120 (813f, no SJ!) or r290 (1,204f)
    136: (120, "V11 r120 business_super_to_warehouse_search (no SJ!)"),
    # Kraid + Varia (R142-143)
    142: (73, "V11 kraid.adaptive_kill (needs Supers for quick-kill)"),
    143: (74, "V11 varia_collect + varia_to_kraid"),
    # Kraid return TAS skills! (R145-147)
    145: (77, "V11 TAS follow: kraid.eye_to_baby_tas"),
    146: (78, "V11 TAS follow: kraid.baby_kraid_return_tas"),
    147: (79, "V11 TAS follow: kraid.kihunter_return_tas"),
    # Warehouse -> Boyon (R149)
    149: (291, "V11 red_tower.warehouse_return"),
    # Maridia Tube -> Main Street (R151)
    151: (164, "V11 tube_direct breaks glass too; PRKD glass already broken"),
    # Botwoon E-Tank -> Halfie -> Colosseum -> Precious (R159-161): V11 r206..208 (2,184f vs PRKD 2,136f)
    159: (None, "bundled in V11 r206..208 (2,184f vs PRKD R159-R161 = 2,136f)"),
    160: (None, "bundled in V11 r206..208"),
    161: (206, "V11 r206..208 (2,184f for R159-R161 vs PRKD 2,136f)"),
    # Draygon (R163): V11 r210 (3,746f -> Space Jump door), NOT r213 (exit only)
    163: (210, "V11 draygon_clean exits to SJ room; PRKD exits back to Precious"),
    # Metroid rooms 1-4 (R185-188): V11 r316..319 (2,128f vs PRKD 2,064f)
    185: (None, "bundled in V11 r316..319 (2,128f vs PRKD R185-R188 = 2,064f)"),
    186: (None, "bundled in V11 r316..319"),
    187: (None, "bundled in V11 r316..319"),
    188: (316, "V11 r316..319 (2,128f for R185-R188 vs PRKD 2,064f)"),
    # Seaweed Room (R192): PRKD detours into Recharge; V11 r324+r325+r326 = 1,132f
    192: (326, "V11 r326 is direct (259f); with Recharge r324+325+326 = 1,132f"),
    # Mother Brain (R195): V11 r331+332 (13,799f with Plasma)
    195: (331, "V11 r331+332 has Plasma Beam (PRKD has Spazer)"),
    # Escape Climb (R200): V11 r337 (498f)
    200: (337, "V11 escape.climb_spark"),
}


WR_TABLE = GAME_DIR / "docs/routes/PRKD_WR_ROOMS.csv"
WR_STEM = GAME_DIR / "recordings/speed_benchmarks/prkd_v8/prkd_v8_pass1_clean"


def wr_reference() -> list[dict[str, str]]:
    """One observation per directed visit, including the last run to the ship."""
    with WR_TABLE.open(newline="", encoding="utf-8") as handle:
        refs = list(csv.DictReader(handle))
    legs = json.loads((GAME_DIR / "docs/routes/prkd_route.json").read_text())["legs"]
    previous = 275  # Ceres fade-in, NmMx9s-77Qo at 60 fps
    for i, (leg, ref) in enumerate(zip(legs, refs, strict=True), 1):
        got = (int(ref["row"]), ref["from_room"], ref["to_room"], ref["segment"])
        if got != (leg["leg_index"] + 1, leg["from_room"], leg["to_room"] or "Ship", leg["split_id"]):
            raise ValueError(f"WR R{i} disagrees with prkd_route.json")
        end = int(ref["wr_end"])
        if int(ref["wr_start"]) != previous or end <= previous or end - previous != int(ref["wr_f"]):
            raise ValueError(f"WR R{i} has inconsistent frame boundaries")
        previous = end
    if len(refs) != 202 or previous != 145356:
        raise ValueError("expected 202 visits ending at the WR boarding frame")
    return refs


def timed_visits(stem: Path, refs: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Re-cut at the first settled frame. A skill can run deep into the next room."""
    import hashlib

    import numpy as np

    from super_metroid.review import telemetry

    trace = telemetry.load(stem)
    if (len(trace.rows) != len(refs) + 1 or trace.rows[0]["row"] != 0
            or len(trace) != trace.splits["total_frames"]
            or hashlib.sha256(trace.actions.tobytes()).hexdigest() != trace.splits["tape_sha256"]):
        raise ValueError(f"{stem.name}: need a complete matching PRKD tape and trace")
    settled = (trace.gs == 8) & (trace.door == 0)
    start = trace.splits["ceres_control_frame"]
    if not settled[start - 1] or trace.rows[0]["frames"] != start:
        raise ValueError(f"{stem.name}: inconsistent Ceres start")

    def stock(frame: int) -> str:
        return "/".join(str(int(trace.cols[k][frame - 1])) for k in ("energy", "missiles", "supers", "pbs"))

    out = []
    for ref, (lo, hi, row) in zip(refs, trace.row_bounds()[1:], strict=True):
        i = int(ref["row"])
        source = int(ref["from_room"], 16)
        if (row["row"], row["room"], row["to_room"] or "Ship", row["segment"]) != (
            i, ref["from_room"], ref["to_room"], ref["segment"]
        ) or trace.room[start - 1] != source or hi - lo != row["frames"]:
            raise ValueError(f"{stem.name}: route mismatch at R{i}")
        if row["to_room"]:
            target = int(row["to_room"], 16)
            hits = settled[lo:hi] & (trace.room[lo:hi] == target)
        else:
            # The ledger ends in gs=38. The human timer stops at the forward-facing pose.
            hits = settled[lo:hi] & (trace.room[lo:hi] == source) & (trace.pose[lo:hi] == 0x9B)
        found = np.flatnonzero(hits)
        if not len(found):
            raise ValueError(f"{stem.name}: missing settled exit or boarding at R{i}")
        end = lo + int(found[0]) + 1
        room = trace.room[start - 1:end - 1]
        if np.any(room[settled[start - 1:end - 1]] != source):
            raise ValueError(f"{stem.name}: extra settled room in R{i}")
        # The first frame of the final uninterrupted transition ends room play.
        last = start - 1 + int(np.flatnonzero(settled[start - 1:end - 1])[-1])
        dwell = last + 2 - start
        dx = np.diff(trace.x[start - 1:last + 1])
        dy = np.diff(trace.y[start - 1:last + 1])
        # Elevator shafts can cross y=0 (e.g. 65531 means -5).
        for delta in (dx, dy):
            delta -= np.rint(delta / 65536) * 65536
        travel = round(float(np.hypot(dx, dy).sum()))
        moving = int(np.count_nonzero((dx != 0) | (dy != 0)))
        out.append({
            "row": i, "name": row["name"], "segment": ref["segment"],
            "start": start, "end": end, "frames": end - start, "ledger_f": row["frames"],
            "dwell_f": dwell, "transition_f": end - start - dwell,
            "still_f": len(dx) - moving, "moving_f": moving, "travel_px": travel,
            "moving_px_per_f": round(travel / moving, 2) if moving else 0.0,
            "entry": stock(start), "exit": stock(end), "rng": f"0x{trace.rng[start - 1]:04X}",
        })
        start = end
    return out


def compare_wr(stem: Path, baseline: Path, csv_path: Path, md_path: Path, check: bool) -> None:
    """Report both gross regressions and net time. Keep interpretations tied to v8p1."""
    refs = wr_reference()
    current = timed_visits(stem, refs)
    base = current if stem == baseline else timed_visits(baseline, refs)
    segments: dict[str, int] = {}
    for r, prev, ref in zip(current, base, refs, strict=True):
        r.update(wr_f=int(ref["wr_f"]), delta_wr_f=r["frames"] - int(ref["wr_f"]),
                 base_f=prev["frames"], delta_base_f=r["frames"] - prev["frames"],
                 base_moving_px_per_f=prev["moving_px_per_f"],
                 delta_moving_f=r["moving_f"] - prev["moving_f"],
                 delta_transition_f=r["transition_f"] - prev["transition_f"],
                 delta_still_f=r["still_f"] - prev["still_f"], delta_px=r["travel_px"] - prev["travel_px"],
                 base_entry=prev["entry"], base_exit=prev["exit"], wr_entry=ref["wr_entry"],
                 wr_exit=ref["wr_exit"], wr_start=ref["wr_start"],
                 v8_review=ref["review"], required_skills=ref["required_skills"])
        name = r["segment"]
        segments[name] = segments.get(name, 0) + r["delta_base_f"]
    total = sum(r["frames"] for r in current)
    net = sum(r["delta_base_f"] for r in current)
    cost = sum(max(0, r["delta_base_f"]) for r in current)
    gap = sum(r["delta_wr_f"] for r in current)
    losses = sorted((r for r in current if r["delta_base_f"] >= 60), key=lambda r: -r["delta_base_f"])
    lines = [
        f"# {stem.name} vs ShinyZeni and {baseline.name}", "",
        "Ceres control to boarding, including doors, at 60 fps. Positive means slower. "
        "Human splits are video estimates from [40:22.010](https://youtu.be/NmMx9s-77Qo).",
        "", f"**{_fmt_time(total)}** ({total:,}f), WR gap {_fmt_delta(gap)}. "
        f"Against baseline {_fmt_delta(net)} net, {cost:,}f lost and {cost - net:,}f gained.",
        "", "## Changes by segment vs baseline", "",
        *(f"- {name} {_fmt_delta(delta)}" for name, delta in segments.items()),
        "", "## Visit regressions of at least one second", "",
    ]
    for r in losses:
        lines.append(f"- R{r['row']} {r['name']} +{r['delta_base_f']}f, "
                     f"leave E/M/S/PB {r['base_exit']} → {r['exit']}")
    if not losses:
        lines.append("None.")
    lines.extend(["", "## All visits", "", "Review notes describe v8 pass 1. Verify each on the candidate.", "",
                  "| Row | Visit | Tape | WR | Δ WR | Δ base | Exit E/M/S/PB | v8 review |",
                  "|---:|---|---:|---:|---:|---:|---|---|"])
    for r in current:
        lines.append(f"| {r['row']} | {r['name']} | {r['frames']} | {r['wr_f']} | "
                     f"{r['delta_wr_f']:+} | {r['delta_base_f']:+} | {r['exit']} | {r['v8_review']} |")
    for path in (csv_path, md_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(current[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(current)
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:lines.index("## All visits")]))
    print(f"Wrote {md_path} and {csv_path}")
    if check and (net > 0 or losses or any(delta >= 60 for delta in segments.values())):
        raise SystemExit("Review slower total or visit/segment losses of at least 60f")


GAP_TEMPLATE = Path(__file__).with_name("prkd_gap_template.html")


def write_gap_html(stem: Path, baseline: Path, profile: Path, gaps: Path, out: Path) -> None:
    """Interactive 202-visit gap report: running gap, causes and one diagnosis per visit.

    ``gaps`` is a JSON file with ``meta`` (title, intro, labels, footer), ``families``
    (key, title, summary, next) and ``notes`` (row -> [family, note]).
    """
    import numpy as np

    from super_metroid.review import telemetry
    from super_metroid.splice.route_policy import resolve_skill

    refs = wr_reference()
    current, base = timed_visits(stem, refs), timed_visits(baseline, refs)
    energy = telemetry.load(stem).cols["energy"].astype(int)
    spec = json.loads(gaps.read_text())
    notes = spec["notes"]
    keys = {f["key"] for f in spec["families"]}
    rules = {}
    for rule in json.loads(profile.read_text())["rules"]:
        for rn in range(int(rule["start_row"]), int(rule["end_row"]) + 1):
            rules[rn] = rule
    visits, cum, base_cum = [], 0, 0
    for r, b, ref in zip(current, base, refs, strict=True):
        i = r["row"]
        family, note = notes[str(i)]
        if family not in keys:
            raise ValueError(f"R{i}: unknown cause {family!r}")
        wr_f = int(ref["wr_f"])
        cum += r["frames"] - wr_f
        base_cum += b["frames"] - wr_f
        fn, _ = resolve_skill(rules[i]["target"])
        e = energy[r["start"] - 1:r["end"]]
        wr_e = [int(ref["wr_entry"].split("/")[0]), int(ref["wr_exit"].split("/")[0])]
        visits.append({
            "row": i, "name": r["name"], "to": ref["to"], "segment": r["segment"],
            "f": r["frames"], "wr_f": wr_f, "gap_f": r["frames"] - wr_f, "cum_f": cum,
            "base_f": b["frames"], "delta_base_f": r["frames"] - b["frames"], "base_cum_f": base_cum,
            "family": family, "note": note,
            "entry": r["entry"], "exit": r["exit"], "base_entry": b["entry"], "base_exit": b["exit"],
            "wr_entry": ref["wr_entry"], "wr_exit": ref["wr_exit"],
            "dmg": int(-np.minimum(np.diff(e), 0).sum()), "wr_dmg": max(0, wr_e[0] - wr_e[1]),
            "moving_f": r["moving_f"], "still_f": r["still_f"], "transition_f": r["transition_f"],
            "travel_px": r["travel_px"], "moving_px_per_f": r["moving_px_per_f"],
            "base_moving_px_per_f": b["moving_px_per_f"], "delta_moving_f": r["moving_f"] - b["moving_f"],
            "delta_still_f": r["still_f"] - b["still_f"],
            "delta_transition_f": r["transition_f"] - b["transition_f"],
            "delta_px": r["travel_px"] - b["travel_px"], "rng": r["rng"],
            "start": r["start"], "end": r["end"], "wr_start": int(ref["wr_start"]),
            "wr_end": int(ref["wr_end"]), "wr_video_s": round(int(ref["wr_start"]) / 60, 2),
            "owner": fn.__module__.removeprefix("super_metroid.").replace(".", "/") + ".py:" + fn.__name__,
            "required_skills": ref["required_skills"],
        })
    total = sum(v["f"] for v in visits)
    meta = dict(spec["meta"], families=spec["families"], gap_f=cum,
                delta_base_f=total - sum(v["base_f"] for v in visits), time=_fmt_time(total))

    def blob(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    html = GAP_TEMPLATE.read_text(encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html.replace("__DATA__", blob(visits)).replace("__META__", blob(meta)), encoding="utf-8")
    print(f"Wrote {out} ({total:,}f, WR gap {cum:+,}f)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stem", type=Path)
    parser.add_argument("--html", type=Path, help="with --wr, cause and notes JSON for prkd_gap.html")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--baseline-stem", type=Path)
    parser.add_argument("--label", default="v2", help="label for the main tape (default: v2)")
    parser.add_argument("--baseline-label", default="v1", help="label for the baseline tape (default: v1)")
    parser.add_argument("--out-md", type=Path)
    parser.add_argument("--out-csv", type=Path)
    parser.add_argument("--wr", action="store_true", help="compare settled visits to the 40:22.010 VOD")
    parser.add_argument("--check", action="store_true", help="with --wr, flag slower total or any +60f visit/segment")
    args = parser.parse_args()
    if args.wr:
        stem = (args.stem or WR_STEM).resolve()
        baseline = (args.baseline_stem or WR_STEM).resolve()
        if args.check and stem == baseline:
            parser.error("--check needs distinct candidate and baseline stems")
        folder = GAME_DIR / "recordings/review" / stem.name
        if args.html:
            write_gap_html(stem, baseline, args.profile.resolve(), args.html.resolve(), folder / "prkd_gap.html")
            return
        compare_wr(stem, baseline,
                   args.out_csv or folder / "prkd_wr.csv", args.out_md or folder / "prkd_wr.md", args.check)
        return
    if args.check:
        parser.error("--check requires --wr")
    args.stem = args.stem or DEFAULT_STEM
    args.baseline_stem = args.baseline_stem or V1_STEM
    args.out_csv = args.out_csv or OUT_CSV
    args.out_md = args.out_md or OUT_MD
    # Accept relative stems (as in the docstring example) as well as defaults.
    for _attr in ("stem", "profile", "baseline_stem", "out_md", "out_csv"):
        setattr(args, _attr, getattr(args, _attr).resolve())
    label = args.label
    baseline_label = args.baseline_label
    baseline_key = f"{baseline_label}_f"
    delta_key = f"delta_{baseline_label}_f"
    tas_by_row = _load_tas_frames()

    prkd = json.loads(args.stem.with_suffix(".json").read_text())
    prkd_prof = json.loads(args.profile.read_text())
    v1_rep = json.loads(args.baseline_stem.with_suffix(".json").read_text())
    v11_rep = json.loads(V11_STEM.with_suffix(".json").read_text())
    v11_prof = json.loads(V11_PROFILE.read_text())
    vod2 = json.loads(VOD2_SPLITS.read_text())

    prkd_rows = prkd["rows"][1:]
    v1_rows = v1_rep["rows"][1:]
    vod_rooms = vod2["rooms"]
    assert len(prkd_rows) == 202 and len(v1_rows) == 202 and len(vod_rooms) == 202

    prkd_rules = {}
    for rule in prkd_prof.get("rules", []):
        for rn in range(int(rule["start_row"]), int(rule["end_row"]) + 1):
            prkd_rules[rn] = rule

    v11_entries = _load_v11_entries(v11_rep, v11_prof)
    v11_by_start = {e["start_row"]: e for e in v11_entries}
    v11_by_pair: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for e in v11_entries:
        v11_by_pair.setdefault((e["room"], e["to_room"]), []).append(e)

    records: list[dict[str, Any]] = []
    seg_stats: dict[str, dict[str, int]] = {}

    for i in range(202):
        row_num = i + 1
        pr = prkd_rows[i]
        vr = vod_rooms[i]
        if i < 201:
            vod_e2e = round((vod_rooms[i + 1]["vod_enter_s"] - vr["vod_enter_s"]) * 60.0)
        else:
            vod_e2e = round((vr["vod_exit_s"] - vr["vod_enter_s"]) * 60.0)
        vod_rta = int(vr["rta_frames"])
        wr_rta = round(float(vr["wr_rta_s"]) * 60.0) if vr.get("wr_rta_s") is not None else None
        pf = int(pr["frames"])
        v1f = int(v1_rows[i]["frames"])
        delta_v1 = pf - v1f
        delta_vod = pf - vod_e2e

        rule = prkd_rules.get(row_num)
        pr_skill = rule["target"] if rule else f"prefix:{pr.get('method', 'v11')}"

        # Find apples-to-apples V11 match
        v11_match = None
        v11_note = ""
        if row_num in V11_EXPLICIT_ROW:
            sr, v11_note = V11_EXPLICIT_ROW[row_num]
            if sr is not None:
                v11_match = v11_by_start.get(sr)
        else:
            pair = (pr["room"], pr["to_room"])
            cands = v11_by_pair.get(pair, [])
            if cands:
                # pick single-row match with minimum frames
                single = [c for c in cands if ".." not in c["v11_rows"]]
                pool = single or cands
                v11_match = min(pool, key=lambda c: c["frames"])

        v11_f = v11_match["frames"] if v11_match else None
        v11_rows = v11_match["v11_rows"] if v11_match else ""
        v11_skill = v11_match["target"] if v11_match else ""
        # Only compute single-room V11 delta when it isn't a multi-room bundle mismatch
        v11_comparable = (
            v11_match is not None
            and ".." not in v11_rows
            and row_num not in (38, 86, 97, 99, 103, 104, 151, 163, 192, 195)
        )
        v11_save = (pf - v11_f) if (v11_comparable and v11_f is not None) else None

        seg = vr["split_id"]
        st = seg_stats.setdefault(seg, {"rooms": 0, "v1": 0, "prkd": 0, "vod": 0})
        st["rooms"] += 1
        st["v1"] += v1f
        st["prkd"] += pf
        st["vod"] += vod_e2e

        records.append(
            {
                "row": row_num,
                "leg": i,
                "window": _window_for_row(row_num),
                "segment": seg,
                "from_room": pr["room"],
                "to_room": pr["to_room"] or "Ship",
                "name": pr["name"],
                baseline_key: v1f,
                "prkd_f": pf,
                delta_key: delta_v1,
                "vod2_e2e_f": vod_e2e,
                "vod2_rta_f": vod_rta,
                "wr1_rta_f": wr_rta,
                "tas_f": tas_by_row.get(row_num, ""),
                "delta_vod2_f": delta_vod,
                "prkd_skill": pr_skill,
                "v11_rows": v11_rows,
                "v11_f": v11_f,
                "v11_save_f": v11_save,
                "v11_skill": v11_skill,
                "note": v11_note,
            }
        )

    # Write CSV
    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_csv.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    # Write Markdown report
    tot_v1 = sum(r[baseline_key] for r in records)
    tot_prkd = sum(r["prkd_f"] for r in records)
    tot_dv1 = tot_prkd - tot_v1
    tot_vod = sum(r["vod2_e2e_f"] for r in records)
    tot_delta = tot_prkd - tot_vod
    r0_v2 = int(prkd["rows"][0]["frames"])
    r0_v1 = int(v1_rep["rows"][0]["frames"])
    tot_poweron_v2 = int(prkd["total_frames"])
    tot_poweron_v1 = int(v1_rep["total_frames"])

    lines: list[str] = []
    lines.append(f"# PRKD {label} vs PRKD {baseline_label} vs ShinyZeni #2 WR (`dbDYK6db_uo`, 40:36.63) & KPDR V11/TAS")
    lines.append("")
    lines.append(
        f"- **PRKD {label} tape:** `{args.stem.relative_to(GAME_DIR)}` (**`{_fmt_time(tot_prkd)}`** / `{tot_prkd:,}f` Ceres→Ship across 202 rooms; `{tot_poweron_v2:,}f` power-on→credits, boot `{r0_v2:,}f`)"
    )
    lines.append(
        f"- **PRKD {baseline_label} baseline:** `{args.baseline_stem.relative_to(GAME_DIR)}` (`{_fmt_time(tot_v1)}` / `{tot_v1:,}f` Ceres→Ship; `{tot_poweron_v1:,}f` power-on→credits, boot `{r0_v1:,}f`)"
    )
    lines.append(
        f"- **PRKD {label} gain vs {baseline_label}:** **`{_fmt_delta(tot_dv1)}`** Ceres→Ship (**`{_fmt_delta(tot_poweron_v2 - tot_poweron_v1)}`** power-on→credits)"
    )
    lines.append(
        f"- **WR #2 reference:** ShinyZeni `dbDYK6db_uo` (40:36.63 LiveSplit; `{_fmt_time(tot_vod)}` / `{tot_vod:,}f` entry-to-entry across 202 rooms, including door transitions)"
    )
    lines.append(
        f"- **Remaining gap vs WR #2:** **`{_fmt_delta(tot_delta)}`** (`+{_fmt_time(tot_delta)}`)"
    )
    lines.append(
        f"- **KPDR V11 reference:** `{V11_STEM.relative_to(GAME_DIR)}` (`v11_mainline.json`, 1:00:31 Ceres→Ship)"
    )
    lines.append("")
    lines.append(
        "> **Timing method:** `PRKD` frames count settled-entry of room N to settled-entry of room N+1 (including the outgoing door transition). "
        "`WR#2 (e2e)` uses `vod_enter_s[N+1] - vod_enter_s[N]` from `dbDYK6db_uo/dataset/room_splits.json` so every room is apples-to-apples. "
        "`WR#2 RTA` is the raw AutoSplitter room-only time without doors."
    )
    lines.append("")

    # Segment summary
    lines.append("## 1. Segment Summary (10 LiveSplit Splits)")
    lines.append("")
    lines.append(f"| Segment | Rooms | PRKD {baseline_label} | PRKD {label} | Δ {label}−{baseline_label} | WR #2 (e2e) | Gap vs WR #2 | Share of Gap |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for seg, st in seg_stats.items():
        dv1 = st["prkd"] - st["v1"]
        d = st["prkd"] - st["vod"]
        pct = 100.0 * d / tot_delta if tot_delta else 0.0
        lines.append(
            f"| `{seg}` | {st['rooms']} | {_fmt_time(st['v1'])} | {_fmt_time(st['prkd'])} (`{st['prkd']:,}f`) | {_fmt_delta(dv1)} | {_fmt_time(st['vod'])} (`{st['vod']:,}f`) | {_fmt_delta(d)} | {pct:.1f}% |"
        )
    lines.append(
        f"| **Total** | **202** | **{_fmt_time(tot_v1)}** | **{_fmt_time(tot_prkd)}** (`{tot_prkd:,}f`) | **{_fmt_delta(tot_dv1)}** | **{_fmt_time(tot_vod)}** (`{tot_vod:,}f`) | **{_fmt_delta(tot_delta)}** | **100.0%** |"
    )
    lines.append("")

    # Top 40 biggest losses vs WR #2
    lines.append(f"## 2. Top 40 Biggest Room Losses of PRKD {label} vs WR #2 (Next Work Priority Hit-List)")
    lines.append("")
    lines.append(f"| Rank | Row | Window | Segment | Room | PRKD {label} | Δ {label}−{baseline_label} | WR #2 (e2e) | Loss vs WR #2 | Best V11/TAS | PRKD {label} Skill / Note |")
    lines.append("|---:|---:|---|---|---|---:|---:|---:|---:|---:|---|")
    top40 = sorted(records, key=lambda r: r["delta_vod2_f"], reverse=True)[:40]
    top40_sum = sum(r["delta_vod2_f"] for r in top40)
    for rank, r in enumerate(top40, 1):
        v11_col = f"`{r['v11_f']}f` ({r['v11_rows']})" if r["v11_f"] is not None else "—"
        sk = r["prkd_skill"].split(":")[-1]
        note = f" — {r['note']}" if r["note"] else ""
        dv1_s = f"{r[delta_key]:+d}f" if r[delta_key] else "0f"
        lines.append(
            f"| {rank} | R{r['row']} | {r['window']} | `{r['segment']}` | {r['name']} (`{r['from_room']}→{r['to_room']}`) | {r['prkd_f']}f | {dv1_s} | {r['vod2_e2e_f']}f | **+{r['delta_vod2_f']}f** (+{r['delta_vod2_f']/60:.1f}s) | {v11_col} | `{sk}`{note} |"
        )
    lines.append("")
    lines.append(
        f"Top 40 rooms account for **`+{top40_sum:,}f` (`+{_fmt_time(top40_sum)}`, {100.0*top40_sum/tot_delta:.1f}% of the remaining gap to WR #2)**."
    )
    lines.append("")

    # Section 3: Ported V11/TAS upgrades realized in v2 + Remaining port candidates
    lines.append(f"## 3. KPDR V11 / TAS Upgrades Ported in PRKD {label} vs Remaining Port Candidates")
    lines.append("")
    lines.append(f"| PRKD Row(s) | Room(s) | PRKD {baseline_label} | PRKD {label} | Realized Δ | V11 / TAS | Status / Notes |")
    lines.append("|---|---|---:|---:|---:|---:|---|")
    port_groups = [
        ("R0–33", "Opening (Ceres → Early Supers prefix)", r0_v1 + sum(records[i][baseline_key] for i in range(33)), r0_v2 + sum(records[i]["prkd_f"] for i in range(33)), 33250, "**DONE in v2** — V11/TAS Climb Return, Parlor→Flyway, Bomb Torizo, Parlor Alcatraz"),
        ("R37", "Dachora Room", records[36][baseline_key], records[36]["prkd_f"], 955, "**DONE in v2** — `brinstar.dachora_to_big_pink_fast` (+20 HP)"),
        ("R38", "Big Pink (Missile + Charge Beam)", records[37][baseline_key], records[37]["prkd_f"], 1770, "**DONE in v2** — `play_dachora_entry_missile_charge_fast` (0 dmg, `-2,208f`!)"),
        ("R45", "Caterpillar → Red Brinstar Elevator", records[44][baseline_key], records[44]["prkd_f"], 1221, "**DONE in v2** — `play_caterpillar_to_elevator_searched` (skips Cacatac farm via R40 Supers)"),
        ("R58", "Wrecked Ship Attic", records[57][baseline_key], records[57]["prkd_f"], 1322, "**DONE in v2** — cascade from R40/R53 Supers (`-555f`)"),
        ("R62", "Bowling Alley → Gravity", records[61][baseline_key], records[61]["prkd_f"], 2597, "**DONE in v2** — `+52f` off WR #2 (`-248f` vs v1)"),
        ("R72", "Below Spazer → Spazer", records[71][baseline_key], records[71]["prkd_f"], 863, "**DONE in v2** — reactive `play_prkd_below_spazer_to_spazer` (`-428f`)"),
        ("R83", "Business Center → Ice Gate", records[82][baseline_key], records[82]["prkd_f"], 403, "**DONE in v2** — cascade skips Zeela farm (**3f faster than WR #2!**)"),
        ("R136", "Business Center → Warehouse", records[135][baseline_key], records[135]["prkd_f"], 813, "**DONE in v2** — `norfair.business_super_to_warehouse_search` (`-73f`)"),
        ("R142", "Kraid Room → Varia", records[141][baseline_key], records[141]["prkd_f"], 1796, "**DONE in v2** — 4-Super quick-kill (`1,807f`, `-1,323f` vs v1!)"),
        ("R145–147", "Kraid Return TAS (Eye→Baby→Kihunter)", sum(records[i][baseline_key] for i in (144, 145, 146)), sum(records[i]["prkd_f"] for i in (144, 145, 146)), 1164, "**DONE in v2** — all 3 TAS skills (`1,108f`, `-1,896f` vs v1, 15f off WR #2!)"),
        ("R154–173", "Maridia + Botwoon + Draygon + Red Fish", sum(records[i][baseline_key] for i in range(153, 173)), sum(records[i]["prkd_f"] for i in range(153, 173)), 0, "**DONE in v2** — low-HP Everest, Botwoon `-206f`, Draygon `-152f`, Everest Return `-219f`, Red Fish `-246f`"),
        ("R53", "Phantoon's Room", records[52][baseline_key], records[52]["prkd_f"], 5311, "**NEXT (v2.1)** — faster 2-round / fast-pattern Phantoon (`+5,049f` vs WR #2)"),
        ("R94", "Rising Tide → Bubble Mountain", records[93][baseline_key], records[93]["prkd_f"], 963, "**NEXT (v2.1)** — adapt Bubble climb with Gravity+HJ (no-HJ skill & 4010M TAS mismatched)"),
        ("R149", "Warehouse Entrance → Boyon Gate", records[148][baseline_key], records[148]["prkd_f"], 330, "**NEXT (v2.1)** — no-SJ beam/TAS climb (`warehouse_return` needs SJ)"),
        ("R196–202", "Tourian Escape 1–4 + Climb + Parlor + Ship", sum(records[i][baseline_key] for i in range(195, 202)), sum(records[i]["prkd_f"] for i in range(195, 202)), 4295, "**NEXT (v2.1)** — hybrid no-SJ `DEA7`/`DEDE` TAS run + wall-jump shafts (`~1,270f` left)"),
    ]
    for rlbl, desc, v1f_g, v2f_g, vf, note in port_groups:
        # Legacy v1/v2 annotations in the notes above follow the requested labels.
        note = (
            note.replace("DONE in v2", f"DONE in {label}")
            .replace("NEXT (v2.1)", f"NEXT ({label}.1)")
            .replace("vs v1", f"vs {baseline_label}")
        )
        dv = v2f_g - v1f_g
        vf_s = f"{vf:,}f" if vf else "—"
        dv_s = f"**{dv:+,}f** ({dv/60:+.1f}s)" if dv != 0 else "0f"
        lines.append(f"| {rlbl} | {desc} | {v1f_g:,}f | {v2f_g:,}f | {dv_s} | {vf_s} | {note} |")
    lines.append("")

    # Complete 202-room table
    lines.append(f"## 4. Complete 202-Room Comparison (PRKD {baseline_label} vs PRKD {label} vs WR #2 `dbDYK6db_uo` vs Best V11/TAS)")
    lines.append("")
    lines.append(f"| Row | Window | Seg | Room (`from→to`) | PRKD {baseline_label} | PRKD {label} | Δ {label}−{baseline_label} | WR #2 (e2e) | WR #2 RTA | TAS (Sniq any%) | Gap vs WR #2 | V11 / TAS | PRKD {label} Skill | Notes |")
    lines.append("|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|")
    for r in records:
        v11_s = f"{r['v11_f']}f ({r['v11_rows']})" if r["v11_f"] is not None else "—"
        sk = r["prkd_skill"].split(":")[-1]
        dv1 = r[delta_key]
        dv1_s = f"**{dv1:+d}f**" if dv1 <= -100 else (f"{dv1:+d}f" if dv1 != 0 else "0f")
        d = r["delta_vod2_f"]
        d_str = f"**+{d}f**" if d >= 300 else (f"+{d}f" if d > 0 else f"{d}f")
        tas_s = f"{r['tas_f']}f" if r["tas_f"] != "" else "—"
        lines.append(
            f"| {r['row']} | {r['window']} | `{r['segment']}` | {r['name']} (`{r['from_room']}→{r['to_room']}`) | {r[baseline_key]}f | {r['prkd_f']}f | {dv1_s} | {r['vod2_e2e_f']}f | {r['vod2_rta_f']}f | {tas_s} | {d_str} | {v11_s} | `{sk}` | {r['note']} |"
        )

    args.out_md.write_text("\n".join(lines) + "\n")
    print(f"Wrote {args.out_md} and {args.out_csv}")
    print(f"PRKD {baseline_label}: {_fmt_time(tot_v1)} ({tot_v1}f) | PRKD {label}: {_fmt_time(tot_prkd)} ({tot_prkd}f) | Gain: {_fmt_delta(tot_dv1)}")
    print(f"WR #2 e2e: {_fmt_time(tot_vod)} ({tot_vod}f) | Remaining gap: {_fmt_delta(tot_delta)}")


if __name__ == "__main__":
    main()
