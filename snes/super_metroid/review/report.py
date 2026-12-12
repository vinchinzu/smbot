"""Segment timings and the written review of one tape against a baseline."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Sequence

from super_metroid.review.findings import FPS, Finding, Visit, room_visits
from super_metroid.review.telemetry import Telemetry
from super_metroid.rooms.canonical_names import load_canonical_names
from super_metroid.splice.benchmark import KPDR_REFERENCE_SPLITS, SUB55_BUDGET_FRAMES, format_rta


def clock(frames: float) -> str:
    return format_rta(frames / FPS)


def signed(frames: float | None) -> str:
    if frames is None:
        return ""
    return f"{frames / FPS:+.2f}s"


def names() -> dict[int, str]:
    return load_canonical_names()


def room_label(room: int, table: dict[int, str]) -> str:
    return table.get(room, f"0x{room:04X}")


def target_segments() -> dict[str, float]:
    """Frames per split at 55:00 pace: the 56:28.88 reference run's segments, scaled.

    There is no 55:00 run with splits. A segment is matched by split identity, so
    on another route order the cumulative target is the sum of the segments
    reached so far; at the Ship it is 55:00.
    """
    scale = SUB55_BUDGET_FRAMES / (KPDR_REFERENCE_SPLITS[-1].ref_run_seconds * FPS)
    out, last = {}, 0.0
    for split in KPDR_REFERENCE_SPLITS:
        out[split.id] = (split.ref_run_seconds - last) * FPS * scale
        last = split.ref_run_seconds
    return out


def split_table(t: Telemetry, base: Telemetry | None = None) -> list[dict[str, Any]]:
    """Splits in the order this tape reaches them, with segment and cumulative deltas."""
    ours = t.splits.get("splits", {})
    theirs = base.splits.get("splits", {}) if base else {}
    order = sorted((s for s in KPDR_REFERENCE_SPLITS if s.id in ours), key=lambda s: ours[s.id]["rta_frames"])
    ref_prev: dict[str, float] = {}
    last = 0.0
    for split in KPDR_REFERENCE_SPLITS:
        ref_prev[split.id] = split.ref_run_seconds - last
        last = split.ref_run_seconds
    targets = target_segments()
    ids = [s.id for s in KPDR_REFERENCE_SPLITS]
    ref_before = dict(zip(ids, [None, *ids]))
    out, prev, base_prev, target, last_id = [], 0, 0, 0.0, None
    for split in order:
        frames = int(ours[split.id]["rta_frames"])
        other = theirs.get(split.id)
        other_frames = None if other is None else int(other["rta_frames"])
        target += targets[split.id]
        out.append({
            "id": split.id,
            "label": split.label,
            "frames": frames,
            "segment_frames": frames - prev,
            "ref_frames": split.ref_run_seconds * FPS,
            "ref_segment_frames": ref_prev[split.id] * FPS,
            "delta_ref": frames - split.ref_run_seconds * FPS,
            "target_segment_frames": targets[split.id],
            "delta_target_segment": frames - prev - targets[split.id],
            "delta_target": frames - target,
            # Reached from another split than the reference reaches it from.
            "shifted": last_id != ref_before[split.id],
            "base_frames": other_frames,
            "base_segment_frames": None if other_frames is None else other_frames - base_prev,
            "delta_base": None if other_frames is None else frames - other_frames,
            "row": ours[split.id].get("row"),
        })
        prev, last_id = frames, split.id
        base_prev = other_frames if other_frames is not None else base_prev
    return out


def room_table(t: Telemetry, findings: Sequence[Finding], base: Telemetry | None = None) -> list[dict[str, Any]]:
    """One line per room visit, matched to the baseline by (room, exit, occurrence)."""
    base_visits: dict[tuple[int, int, int], Visit] = (
        {v.key: v for v in room_visits(base)} if base else {}
    )
    by_visit: dict[int, list[Finding]] = defaultdict(list)
    visits = room_visits(t)
    k = 0
    for f in sorted(findings, key=lambda f: f.start):
        while k + 1 < len(visits) and visits[k].end <= f.start:
            k += 1
        by_visit[k].append(f)
    table = names()
    ctrl = int(t.splits.get("ceres_control_frame", 0))
    out = []
    for k, v in enumerate(visits):
        if v.room == 0:
            continue
        # A visit opens on the previous row's door frames, so name its middle.
        row, _off = t.locate((v.start + v.end) // 2)
        other = base_visits.get(v.key)
        own = by_visit.get(k, [])
        total = lambda kind: sum(f.cost for f in own if f.kind == kind and "fanfare" not in f.tags)  # noqa: E731
        out.append({
            "index": k,
            "room": v.room,
            "name": room_label(v.room, table),
            "row": int(row["row"]),
            "method": str(row.get("method", "")),
            "rule": row.get("policy_rule_id") or "",
            "start": v.start,
            "end": v.end,
            "at": clock(max(0, v.start - ctrl)),
            "frames": v.frames,
            "base_frames": other.frames if other else None,
            "delta": v.frames - other.frames if other else None,
            "pause": total("pause") + total("dither"),
            "fell": sum(1 for f in own if f.kind == "fallback"),
            "bombjumps": sum(1 for f in own if f.kind == "bombjump"),
            "damage": sum(int(f.detail.split()[0].lstrip("-")) for f in own if f.kind == "damage"),
        })
    return out


def markdown(
    t: Telemetry,
    findings: Sequence[Finding],
    base: Telemetry | None = None,
    *,
    title: str = "",
    base_label: str = "baseline",
    top: int = 40,
) -> str:
    table = names()
    splits = split_table(t, base)
    rooms = room_table(t, findings, base)
    ctrl = int(t.splits.get("ceres_control_frame", 0))
    out = [f"# Run review: {title or t.stem}", ""]
    out.append(
        f"{len(t):,} frames traced ({clock(max(0, len(t) - ctrl))} after Ceres control). "
        f"Times use 60 frames per second. Baseline: `{base.stem if base else 'none'}`."
    )
    out += [
        "", "## Segments against 55:00", "",
        "55:00 segment: the 56:28.88 reference run's segment scaled by 55:00 / 56:28.88 "
        "(there is no 55:00 run with splits). † is reached from another split than the "
        "reference's, so read those together. Total: our time less the target segments so far.",
        "", "| Split | Time | Segment | 55:00 segment | Segment ± | Total ± | Row |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in splits:
        out.append(
            f"| {s['label']}{' †' if s['shifted'] else ''} | {clock(s['frames'])} | {clock(s['segment_frames'])} "
            f"| {clock(s['target_segment_frames'])} | {signed(s['delta_target_segment'])} "
            f"| {signed(s['delta_target'])} | {s['row']} |"
        )
    out += ["", "## Splits", ""]
    out.append(f"| Split | Time | Segment | Ref segment | Seg vs ref | Total vs ref | Total vs {base_label} | Row |")
    out.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for s in splits:
        out.append(
            f"| {s['label']} | {clock(s['frames'])} | {clock(s['segment_frames'])} | {clock(s['ref_segment_frames'])} "
            f"| {signed(s['segment_frames'] - s['ref_segment_frames'])} | {signed(s['delta_ref'])} "
            f"| {signed(s['delta_base'])} | {s['row']} |"
        )
    totals: dict[str, int] = defaultdict(int)
    counts: dict[str, int] = defaultdict(int)
    for f in findings:
        if "fanfare" in f.tags or "elevator" in f.tags:
            continue
        counts[f.kind] += 1
        totals[f.kind] += f.cost
    out += ["", "## What a viewer sees", "", "| Kind | Count | Time on screen |", "|---|---:|---:|"]
    for kind in ("pause", "dither", "fallback", "bombjump"):
        out.append(f"| {kind} | {counts[kind]} | {totals[kind] / FPS:.1f}s |")
    out.append(f"| damage | {counts['damage']} | {totals['damage'] // 6} energy |")

    ranked = sorted(
        (f for f in findings if not {"fanfare", "elevator"} & set(f.tags)),
        key=lambda f: -f.cost,
    )[:top]
    out += ["", f"## Worst {len(ranked)} moments", "", "| Video time | Room | Row+offset | Kind | What |", "|---:|---|---:|---|---|"]
    for f in ranked:
        tags = f" [{', '.join(f.tags)}]" if f.tags else ""
        out.append(
            f"| {clock(max(0, f.start - t.video_start))} | {room_label(f.room, table)} | r{f.row}+{f.offset} | {f.kind}{tags} | {f.detail} |"
        )
    out += ["", "## Rooms", ""]
    out.append(f"| RTA | Room | Row | Frames | {base_label} | Delta | Pause/tap | Falls | Bomb jumps | Damage | Executor |")
    out.append("|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in rooms:
        out.append(
            f"| {r['at']} | {r['name']} | {r['row']} | {r['frames']} | {r['base_frames'] or ''} | {signed(r['delta'])} "
            f"| {r['pause'] or ''} | {r['fell'] or ''} | {r['bombjumps'] or ''} | {r['damage'] or ''} "
            f"| {r['rule'] or r['method']} |"
        )
    return "\n".join(out) + "\n"


__all__ = ["clock", "markdown", "room_label", "room_table", "signed", "split_table", "target_segments"]
