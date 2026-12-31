"""CLI entrypoint for the live blind Map Rando runner."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Sequence

from retro_harness.headed import add_headed_flag, attach_headed
from super_metroid.dev.common import make_maprando_env
from super_metroid.maprando.logic import normalize_preset_name
from super_metroid.maprando.runner import run_blind_maprando
from super_metroid.maprando.solution_bank import DEFAULT_BANK_PATH
from super_metroid.maprando.tape import RouteTape
from super_metroid.maprando.world import parse_edge_spec


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando",
        description="Run the blind Map Rando exploration solver on a live Super Metroid Map Rando ROM.",
    )
    parser.add_argument("--rom", required=True, type=Path, help="Path to the Map Rando .sfc ROM.")
    parser.add_argument(
        "--preset",
        default="Basic",
        help="Map Rando skill-assumption preset: Basic, Medium, Hard, Very Hard, Expert, Expert+, Extreme, Extreme+, Insane, or Insane+ (default: Basic).",
    )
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
        "--pace-60hz",
        action="store_true",
        help="Pace live-mode emulation to true 60 Hz (16.67 ms/frame) for real-time compliance checks.",
    )
    parser.add_argument(
        "--bg-planner",
        action="store_true",
        help="Run route planning in a separate background worker process (T8) to avoid frame stalls.",
    )
    parser.add_argument(
        "--fork-step",
        type=int,
        default=None,
        help="Fork the --resume tape at this step count (writes a new tape) before continuing (or exiting if --steps 0).",
    )
    parser.add_argument(
        "--fork-out",
        type=Path,
        default=None,
        help="Destination path for --fork-step (default: <tape>_fork_s<N>.npz beside the source tape).",
    )
    parser.add_argument(
        "--ban-edge",
        action="append",
        default=[],
        metavar="ROOM:FROM:TO",
        help="Ban an edge from planning (repeatable; e.g. 0x9D19:10:8 or 0x9D19:n10->n8).",
    )
    parser.add_argument(
        "--stats-from",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help="Pool ExecutionStats (risk + damage model) from .npz tapes, progress JSONs, or stats JSONs (repeatable).",
    )
    parser.add_argument(
        "--repro-step",
        type=int,
        default=None,
        help="With --replay TAPE, dump entry .state and a 1-edge repro command for step N (-1 = last failed step).",
    )
    parser.add_argument(
        "--repro-out",
        type=Path,
        default=None,
        help="Output directory for --repro-step artifacts (default: parent directory of the tape).",
    )
    parser.add_argument(
        "--bank",
        nargs="?",
        const=DEFAULT_BANK_PATH,
        default=None,
        type=Path,
        metavar="PATH",
        help="Try stored room solutions before searching, and store new ones (default file: %(const)s).",
    )
    parser.add_argument(
        "--holdout",
        action="store_true",
        help="Blind measurement: one process from power-on, hiding bank rows this seed already has.",
    )
    parser.add_argument(
        "--step-seconds",
        type=float,
        default=0.0,
        help="Cap one step's wall time so the planner tries another route (0 = no cap; try 120).",
    )
    parser.add_argument(
        "--auto-backtrack",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Automatically rewind to an earlier checkpoint on dead ends/stalls (default: enabled for non-live runs).",
    )
    parser.add_argument(
        "--max-backtracks",
        type=int,
        default=12,
        help="Maximum automatic whole-seed backtracks per run (default: 12).",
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
    try:
        canonical_preset = normalize_preset_name(args.preset)
    except ValueError as exc:
        parser.error(str(exc))
    if args.state is not None and (args.record or args.resume or args.replay):
        parser.error("Tape modes require power-on. Remove --state.")
    if args.live and args.bank is not None:
        parser.error("--bank needs rollback, which --live forbids")
    if args.live and args.auto_backtrack is True:
        parser.error("--auto-backtrack needs rollback, which --live forbids")
    if args.holdout and (args.resume or args.state is not None):
        parser.error("--holdout is one process from power-on: use --record, not --resume or --state")
    if args.headed and args.replay is None:
        parser.error("--headed requires --replay")
    if args.fork_step is not None and args.resume is None:
        parser.error("--fork-step requires --resume TAPE")
    if args.repro_step is not None and args.replay is None:
        parser.error("--repro-step requires --replay TAPE")
    if args.replay is not None:
        tape = RouteTape(args.replay, args.rom)
        tape.load()
        env = make_maprando_env(args.rom, skip_dsp=True, render=args.headed)
        viewer = None
        try:
            if args.repro_step is not None:
                out_dir = args.repro_out if args.repro_out is not None else args.replay.parent
                info = tape.extract_step_repro(
                    env,
                    args.repro_step,
                    out_dir,
                    rom_path=args.rom,
                    spoiler_path=args.spoiler,
                )
                if args.json:
                    print(json.dumps(info, indent=2))
                else:
                    print(
                        f"[maprando] repro step {info['step_index']} "
                        f"({info['room_hex']} {info['room_name']} n{info['from_node']}->n{info['to_node']}, "
                        f"detail={info['detail']})"
                    )
                    print(f"[maprando] state: {info['state_path']}")
                    print(f"[maprando] cmd:   {info['command']}")
                return 0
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

    active_tape_path = args.resume or args.record
    if args.fork_step is not None and args.resume is not None:
        src_tape = RouteTape(args.resume, args.rom)
        src_tape.load()
        boundary_idx = src_tape.find_boundary_for_step(args.fork_step)
        fork_dest = (
            args.fork_out
            if args.fork_out is not None
            else args.resume.with_name(f"{args.resume.stem}_fork_s{args.fork_step}.npz")
        )
        forked = src_tape.fork(fork_dest, boundary_index=boundary_idx)
        active_tape_path = forked.path
        if args.steps <= 0:
            print(
                f"[maprando] forked {args.resume} at step {args.fork_step} "
                f"(boundary {boundary_idx}, {len(forked.frames)} frames) -> {forked.path}"
            )
            return 0

    parsed_bans = [parse_edge_spec(spec) for spec in args.ban_edge]
    log_fn = None if args.json else (lambda line: print(line, flush=True))
    auto_backtrack = (not args.live) if args.auto_backtrack is None else bool(args.auto_backtrack)

    prev_preset_env = os.environ.get("MAPRANDO_PRESET")
    os.environ["MAPRANDO_PRESET"] = canonical_preset
    try:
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
            tape_path=active_tape_path,
            resume=args.resume is not None,
            low_energy_threshold=args.low_energy_threshold,
            max_retries=args.max_retries,
            spoiler_path=args.spoiler,
            live_mode=args.live,
            stats_paths=args.stats_from or None,
            banned_edges=parsed_bans or None,
            pace_realtime=args.pace_60hz,
            use_background_planner=args.bg_planner,
            bank_path=args.bank,
            step_seconds=args.step_seconds,
            holdout=args.holdout,
            auto_backtrack=auto_backtrack,
            max_backtracks=max(0, int(args.max_backtracks)),
            preset=canonical_preset,
            log=log_fn,
        )
    finally:
        if prev_preset_env is None:
            os.environ.pop("MAPRANDO_PRESET", None)
        else:
            os.environ["MAPRANDO_PRESET"] = prev_preset_env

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
                f"attempts={summary.get('attempts', 0)} effort={summary.get('effort_level', 0)} "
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
