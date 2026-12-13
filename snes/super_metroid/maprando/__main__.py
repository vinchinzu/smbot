"""CLI entrypoint for the live blind Map Rando runner."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from super_metroid.maprando.runner import run_blind_maprando


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando",
        description="Run the blind Map Rando exploration solver on a live Super Metroid Map Rando ROM.",
    )
    parser.add_argument("--rom", required=True, type=Path, help="Path to the Map Rando .sfc ROM.")
    parser.add_argument(
        "--state",
        default=None,
        type=Path,
        help="Optional save state (.state) to start from instead of booting from power-on.",
    )
    parser.add_argument("--steps", type=int, default=10, help="Maximum exploration steps to execute (default: 10).")
    parser.add_argument("--width", type=int, default=160, help="Beam search frontier width (default: 160).")
    parser.add_argument("--jobs", type=int, default=0, help="Worker processes for beam search (0 = auto).")
    parser.add_argument(
        "--no-reactive",
        action="store_true",
        help="Disable Tier-0 DirectWeightReactiveNet navigator (use deterministic skills + beam search only).",
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=0.0,
        help="Graceful wall-clock budget in seconds (0 = unlimited; exits cleanly with full report).",
    )
    parser.add_argument(
        "--save-graph",
        default=None,
        type=Path,
        help="Optional JSON output path for the discovered BlindWorldGraph.",
    )
    parser.add_argument(
        "--progress-file",
        default=None,
        type=Path,
        help="Optional JSON path atomically updated after each step with partial progress.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full MapRandoRunReport as JSON on stdout.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    log_fn = None if args.json else (lambda line: print(line, flush=True))

    report = run_blind_maprando(
        args.rom,
        start_state_path=args.state,
        max_steps=args.steps,
        search_width=args.width,
        jobs=args.jobs,
        use_reactive=not args.no_reactive,
        max_seconds=args.max_seconds,
        save_graph_path=args.save_graph,
        progress_file=args.progress_file,
        log=log_fn,
    )

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(
            f"[maprando] done ({report.stopped_reason}): "
            f"steps={report.steps_executed}/{report.steps_requested} "
            f"frames={report.total_frames} "
            f"rooms={len(report.rooms_visited)} "
            f"doors={report.doors_discovered} "
            f"items={len(report.items_collected)} "
            f"final=0x{report.final_room_id:04X} ({report.final_room_name}) n{report.final_node_id}",
            flush=True,
        )
        if report.items_collected:
            items_str = ", ".join(
                f"{it['item']}@{it['room_name']}({it['frames']}f)" for it in report.items_collected
            )
            print(f"[maprando] collected: {items_str}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
