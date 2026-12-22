"""CLI entrypoint for the live blind Map Rando runner."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from retro_harness.headed import add_headed_flag, attach_headed
from super_metroid.dev.common import make_maprando_env
from super_metroid.maprando.runner import run_blind_maprando
from super_metroid.maprando.tape import RouteTape


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando",
        description="Run the blind Map Rando exploration solver on a live Super Metroid Map Rando ROM.",
    )
    parser.add_argument("--rom", required=True, type=Path, help="Path to the Map Rando .sfc ROM.")
    tape_mode = parser.add_mutually_exclusive_group()
    tape_mode.add_argument("--record", type=Path, help="Create a power-on route tape and bank each completed step.")
    tape_mode.add_argument("--resume", type=Path, help="Replay a banked prefix and continue to the total --steps limit.")
    tape_mode.add_argument("--replay", type=Path, help="Verify a banked tape from power-on using only its inputs.")
    add_headed_flag(parser, help="Show --replay at 2x by default. Use [ and ] to change speed.")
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
        "--low-energy-threshold",
        type=int,
        default=40,
        help="Energy threshold below which the planner detours to refill stations (default: 40).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Maximum failed attempts per edge before backing off (default: 2).",
    )
    parser.add_argument(
        "--spoiler",
        default=None,
        type=Path,
        help="Optional Map Rando spoiler.json for lookahead/routed goal planning (clean power-on execution).",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Strict real-time live mode (forbids live state restores, RAM writes, and offline beam search).",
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
    if args.state is not None and (args.record or args.resume or args.replay):
        parser.error("Tape modes require power-on. Remove --state.")
    if args.headed and args.replay is None:
        parser.error("--headed requires --replay")
    if args.replay is not None:
        tape = RouteTape(args.replay, args.rom)
        tape.load()
        env = make_maprando_env(args.rom, skip_dsp=True, render=args.headed)
        viewer = None
        try:
            if args.headed:
                if hasattr(env, "enable_video"):
                    env.enable_video()
                viewer = attach_headed(env, title="Map Rando replay", scale=2, speed=2.0)
            tape.replay(env)
        except KeyboardInterrupt:
            return 130
        finally:
            if viewer is not None:
                viewer.quit()
            env.close()
        print(f"[maprando] replay verified {len(tape.frames)} frames at {len(tape.boundaries)} boundaries")
        return 0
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
        tape_path=args.resume or args.record,
        resume=args.resume is not None,
        low_energy_threshold=args.low_energy_threshold,
        max_retries=args.max_retries,
        spoiler_path=args.spoiler,
        live_mode=args.live,
        log=log_fn,
    )

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        summary = report.execution_summary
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
        if summary:
            print(
                f"[maprando] exec: live={report.live_mode} "
                f"compliant={summary.get('live_compliant', False)} "
                f"realtime={summary.get('realtime_ratio', 0.0):.2f}x "
                f"ctrl={summary.get('controller_wall_s', 0.0):.2f}s "
                f"search={summary.get('search_wall_s', 0.0):.2f}s "
                f"restores={summary.get('state_restores', 0)} "
                f"max_stall={summary.get('max_frame_stall_ms', 0.0):.2f}ms",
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
