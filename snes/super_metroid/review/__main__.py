"""CLI for the review pipeline. See ``docs/VIDEO_REVIEW.md``.

    uv run python -m super_metroid.review trace STEM --through-row 140
    uv run python -m super_metroid.review report STEM --base BASE_STEM
    uv run python -m super_metroid.review sheet STEM --row 28
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from super_metroid.review import findings as findings_mod
from super_metroid.review import report as report_mod
from super_metroid.review import telemetry


def _stem(text: str) -> Path:
    path = Path(text)
    if path.suffix in (".json", ".npz"):
        path = path.with_suffix("")
    if not path.with_suffix(".json").is_file():
        from super_metroid.paths import GAME_DIR

        alt = GAME_DIR / "recordings" / path
        if alt.with_suffix(".json").is_file():
            path = alt
    if not path.with_suffix(".json").is_file():
        raise argparse.ArgumentTypeError(f"no tape report at {path}.json")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m super_metroid.review", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("trace", help="replay from power-on, cache telemetry + row checkpoints")
    p.add_argument("stem", type=_stem)
    p.add_argument("--through-row", type=int)

    p = sub.add_parser("report", help="splits, room timings and findings as markdown")
    p.add_argument("stem", type=_stem)
    p.add_argument("--base", type=_stem)
    p.add_argument("--base-label", default="baseline")
    p.add_argument("--title", default="")
    p.add_argument("--out", type=Path)
    p.add_argument("--top", type=int, default=40)

    p = sub.add_parser("sheet", help="contact sheet PNG of a row or frame range")
    p.add_argument("stem", type=_stem)
    p.add_argument("--row", type=int)
    p.add_argument("--rows", help="a-b")
    p.add_argument("--frames", help="a-b absolute frames")
    p.add_argument("--at", help="video time m:ss[.cc] (add --window)")
    p.add_argument("--window", type=float, default=4.0, help="seconds around --at")
    p.add_argument("--every", type=int, default=0)
    p.add_argument("--out", type=Path)

    p = sub.add_parser("video", help="MP4 from Ceres entry with split sidebar and commentary captions")
    p.add_argument("stem", type=_stem)
    p.add_argument("--base", type=_stem)
    p.add_argument("--base-label", default="V10")
    p.add_argument("--title", default="Super Metroid any% Clean")
    p.add_argument("--through-row", type=int, help="stop after this row (excerpts: use clips or compare)")
    p.add_argument("--commentary", type=Path)
    p.add_argument("--auto-captions", action="store_true", help="caption the detected findings")
    p.add_argument("--workers", type=int, default=12, help="render processes (1 = one emulator, in order)")
    p.add_argument("--out", type=Path, required=True)

    p = sub.add_parser("clips", help="highlight reel of the worst findings, captioned")
    p.add_argument("stem", type=_stem)
    p.add_argument("--base", type=_stem)
    p.add_argument("--base-label", default="V10")
    p.add_argument("--top", type=int, default=12)
    p.add_argument("--kind", action="append", help="only these finding kinds")
    p.add_argument("--max-row", type=int)
    p.add_argument("--pad", type=float, default=2.0)
    p.add_argument("--out", type=Path, required=True)

    p = sub.add_parser("compare", help="side-by-side video of the same rooms on two tapes")
    p.add_argument("before", type=_stem)
    p.add_argument("after", type=_stem)
    p.add_argument("--rows", required=True, help="a-b rows of the BEFORE tape")
    p.add_argument("--after-rows", help="a-b rows of the AFTER tape (default: same)")
    p.add_argument("--labels", default="before,after")
    p.add_argument("--out", type=Path, required=True)

    p = sub.add_parser("race", help="full synchronized side-by-side race MP4 of two Clean completions")
    p.add_argument("seed_a", type=_stem)
    p.add_argument("seed_b", type=_stem)
    p.add_argument("--labels", default="SEED A,SEED B")
    p.add_argument("--title", default="SUPER METROID ANY% PRKD")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--out", type=Path, required=True)

    p = sub.add_parser("notes", help="resolve 'm:ss comment' review notes into commentary entries")
    p.add_argument("stem", type=_stem)
    p.add_argument("notes", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sheets", action="store_true", help="also write a contact sheet per note")

    args = ap.parse_args(argv)

    if args.cmd == "trace":
        t = telemetry.trace(args.stem, through_row=args.through_row)
        print(f"traced {len(t):,} frames -> {telemetry.review_dir(args.stem)}")
        return 0

    if args.cmd == "report":
        t = telemetry.load(args.stem)
        base = telemetry.load(args.base) if args.base else None
        found = findings_mod.find_all(t)
        text = report_mod.markdown(t, found, base, title=args.title, base_label=args.base_label, top=args.top)
        out_dir = telemetry.review_dir(args.stem)
        out = args.out or out_dir / "review.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        (out_dir / "findings.json").write_text(json.dumps([f.to_dict() for f in found], indent=1) + "\n")
        print(out)
        return 0

    from super_metroid.review import video as video_mod

    def span(text: str) -> tuple[int, int]:
        a, _, b = text.partition("-")
        return int(a), int(b or a)

    if args.cmd == "race":
        from super_metroid.review import race as race_mod

        ta = telemetry.load(args.seed_a)
        tb = telemetry.load(args.seed_b)
        la, lb = (args.labels.split(",", 1) + ["SEED B"])[:2]
        print(race_mod.render_race_parallel(
            ta, tb, args.out, labels=(la.strip(), lb.strip()), title=args.title, workers=args.workers,
        ))
        return 0

    t = telemetry.load(args.before if args.cmd == "compare" else args.stem)

    if args.cmd == "sheet":
        if args.row is not None or args.rows:
            first, last = span(args.rows) if args.rows else (args.row, args.row)
            start, end = video_mod.row_span(t, first, last)
            name = f"r{first}" if first == last else f"r{first}-{last}"
        elif args.at:
            mid = t.video_start + video_mod.parse_clock(args.at)
            pad = int(args.window * 60 / 2)
            start, end = max(0, mid - pad), min(len(t), mid + pad)
            name = f"at_{args.at.replace(':', 'm')}"
        elif args.frames:
            start, end = span(args.frames)
            name = f"f{start}-{end}"
        else:
            ap.error("sheet needs --row, --rows, --frames or --at")
        out = args.out or telemetry.review_dir(args.stem) / "sheets" / f"{name}.png"
        print(video_mod.contact_sheet(t, start, end, out, every=args.every))
        return 0

    if args.cmd == "video":
        base = telemetry.load(args.base) if args.base else None
        start, end = t.video_start, len(t)
        if args.through_row:
            end = video_mod.row_span(t, args.through_row, args.through_row)[1]
        captions = video_mod.load_captions(t, args.commentary, auto=args.auto_captions)
        if args.workers > 1:
            print(video_mod.render_parallel(
                t, start, end, args.out, base=base, base_label=args.base_label,
                title=args.title, captions=captions, workers=args.workers,
            ))
            return 0
        print(video_mod.render(
            t, [(start, end)], args.out, base=base, base_label=args.base_label,
            title=args.title, captions=captions,
        ))
        return 0

    if args.cmd == "clips":
        base = telemetry.load(args.base) if args.base else None
        print(video_mod.highlight_reel(
            t, args.out, base=base, base_label=args.base_label, top=args.top,
            kinds=args.kind, max_row=args.max_row, pad=args.pad,
        ))
        return 0

    if args.cmd == "compare":
        after = telemetry.load(args.after)
        first, last = span(args.rows)
        a_first, a_last = span(args.after_rows) if args.after_rows else (first, last)
        print(video_mod.side_by_side(
            t, video_mod.row_span(t, first, last), after, video_mod.row_span(after, a_first, a_last),
            args.out, labels=tuple(args.labels.split(",", 1)),
        ))
        return 0

    if args.cmd == "notes":
        entries = video_mod.notes_to_commentary(t, args.notes.read_text())
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(entries, indent=2) + "\n")
        if args.sheets:
            for e in entries:
                mid = t.row_start(e["row"]) + e["offset"]
                path = telemetry.review_dir(args.stem) / "sheets" / f"note_r{e['row']}_{e['offset']}.png"
                video_mod.contact_sheet(t, max(0, mid - 120), min(len(t), mid + 180), path)
        print(f"{args.out} ({len(entries)} notes)")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
