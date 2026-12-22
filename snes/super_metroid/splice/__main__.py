"""Row banks, route policies and the Clean power-on proof: ``python -m super_metroid.splice``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[3]
_SNES = _ROOT / "snes"
for _p in (_ROOT, _SNES):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from retro_harness.repo import ensure_import_paths  # noqa: E402

ensure_import_paths(root=_ROOT)

from super_metroid.human_tape.product_chain import DEFAULT_BOARD  # noqa: E402
from super_metroid.paths import CLEAN_BASELINE_STEM, CLEAN_MAIN_STEM, GAME_DIR  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    from super_metroid.dev.common import BACKENDS

    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.splice",
        description=(
            "Row banks (import, fork, chain, diff, check, assemble + power-on proof), "
            "route policies (list, show, ab, flatten, build) and the KPDR split benchmark."
        ),
    )
    parser.add_argument("--backend", choices=BACKENDS, help="Emulator for Super Metroid ROM operations")
    sub = parser.add_subparsers(dest="cmd", required=True)
    bank = sub.add_parser("bank", help="Row banks for any route: import, fork, chain, diff, check, assemble + prove")
    bank_sub = bank.add_subparsers(dest="bank_cmd", required=True)
    b_fork = bank_sub.add_parser("fork", help="Copy a bank to a new name before changing rows")
    b_fork.add_argument("src")
    b_fork.add_argument("dst")
    b_chain = bank_sub.add_parser("chain", help="Run rows START..END from the bank's entry for START")
    b_chain.add_argument("bank")
    b_chain.add_argument("start", type=int)
    b_chain.add_argument("end", type=int)
    b_chain.add_argument("--write", action="store_true", help="Store each row and its exit back to the bank")
    reuse = b_chain.add_mutually_exclusive_group()
    reuse.add_argument("--reuse-from", action="append", default=[], metavar="BANK",
                       help="Try banked buttons on rollouts before solving each skill row (repeatable, shortest first)")
    reuse.add_argument("--replay-from", help="Replay a solved span from BANK and verify every boundary before writing")
    b_chain.add_argument("--sync-lag", action="store_true",
                         help="Also race donor inputs adjusted for gameplay lag and late door settles")
    b_chain.add_argument("--reuse-through", type=int, metavar="ROW",
                         help="Stop trying --reuse-from after ROW and solve the remaining rows live")
    b_chain.add_argument("--window-check", action="store_true",
                         help="Dry run with continuous baseline and candidate tape checks and exit deltas")
    b_chain.add_argument("--export-bank", metavar="BANK",
                         help="With --window-check, export verified candidate buttons and metadata to a fresh bank")
    b_chain.add_argument("--offsets", default="0", help="Idle frames before START, comma-separated (a reuse test)")
    b_chain.add_argument("--profile", type=Path, help="Route profile (default: the bank's own, else prkd_v11.json)")
    b_chain.add_argument("--max-delay", type=int, default=12, help="Idle frames a tape row may wait to rejoin")
    b_chain.add_argument("--jobs", type=int, default=12)
    b_race = bank_sub.add_parser("race", help="Race multiple competitive exits across START..END and keep the chained winner")
    b_race.add_argument("bank")
    b_race.add_argument("start", type=int)
    b_race.add_argument("end", type=int)
    b_race.add_argument("--width", type=int, default=4, help="Max diverse branches kept per row")
    b_race.add_argument("--split-rows", default="", help="Comma-separated rows to branch (default: built-in boss rows in span)")
    b_race.add_argument("--reuse-from", action="append", default=[], metavar="BANK",
                        help="Donor banks for non-split rows and split-row comparison")
    b_race.add_argument("--reuse-through", type=int, metavar="ROW",
                        help="Stop trying --reuse-from after ROW")
    b_race.add_argument("--sync-lag", action="store_true")
    b_race.add_argument("--max-slack", type=int, default=550, help="Max frame lag vs leader to retain a diverse branch")
    b_race.add_argument("--write", action="store_true", help="Write verified winning span back to BANK")
    b_race.add_argument("--export-bank", metavar="BANK", help="Export verified winning span and finalist manifest to a fresh bank")
    b_race.add_argument("--profile", type=Path)
    b_race.add_argument("--jobs", type=int, default=12)
    b_sq = bank_sub.add_parser("squeeze", help="Re-chain START..END, hill climbing every row's buttons frame by frame")
    b_sq.add_argument("bank", help="Written row by row; fork it from the record bank first")
    b_sq.add_argument("start", type=int)
    b_sq.add_argument("end", type=int)
    b_sq.add_argument("--reuse-from", action="append", required=True, metavar="BANK",
                      help="Starting tapes; the first is the baseline the frames are compared with")
    b_sq.add_argument("--round-secs", type=float, default=5.0)
    b_sq.add_argument("--max-rounds", type=int, default=10)
    b_sq.add_argument("--max-frames", type=int, default=2600, help="Chain longer rows (bosses) without squeezing")
    b_sq.add_argument("--jobs", type=int, default=28)
    b_imp = bank_sub.add_parser("import", help="Cut a proven stem (NPZ + row report) into a new bank of its route")
    b_imp.add_argument("stem", type=Path, help="Stem path without suffix, e.g. .../v11_tas_f_clean")
    b_imp.add_argument("bank")
    b_imp.add_argument("--profile", type=Path, required=True, help="The route profile that built the stem")
    b_diff = bank_sub.add_parser("diff", help="Frames and exit economy per row: NEW minus OLD, with a running sum")
    b_diff.add_argument("new")
    b_diff.add_argument("old")
    b_diff.add_argument("--rows", help="LO-HI (default: every row)")
    b_diff.add_argument("--all", action="store_true", help="Print rows that did not change too")
    b_diff.add_argument("--no-economy", action="store_true", help="Frames only (no emulator)")
    b_status = bank_sub.add_parser("status", help="Ceres-to-ship total (PRKD: against v8 pass 1 and the WR rooms)")
    b_status.add_argument("bank")
    b_zeni = bank_sub.add_parser("zeni", help="Rank PRKD bank rows vs WR + 14-VOD ShinyZeni spread, stock and VOD clips")
    b_zeni.add_argument("bank")
    b_zeni.add_argument("--rows", help="LO-HI (default: every row)")
    b_zeni.add_argument("--top", type=int, default=25)
    b_zeni.add_argument("--economy", action="store_true", help="Also read exit E/M/S/PB and flag economy gates")
    b_hist = bank_sub.add_parser("history", help="Scan historical PRKD banks for faster compatible row tapes")
    b_hist.add_argument("bank")
    b_hist.add_argument("--rows", help="LO-HI (default: every row)")
    b_hist.add_argument("--donors", action="append", default=[], metavar="BANK",
                        help="Donor banks (repeatable or comma-separated; default: all complete 202-row PRKD banks)")
    b_hist.add_argument("--exclude-prefix", action="append", default=[], metavar="PREFIX",
                        help="Skip auto-discovered donor banks whose name starts with PREFIX (repeatable)")
    b_hist.add_argument("--sync-lag", action="store_true",
                        help="Also test lag-synced / door-trimmed donor tapes")
    b_hist.add_argument("--min-gain", type=int, default=1,
                        help="Minimum frames saved to report as recoverable (default: 1)")
    b_hist.add_argument("--top", type=int, default=40, help="Max compatible rows to print")
    b_hist.add_argument("--json-out", type=Path, help="Optional path to write full JSON scan results")
    b_hist.add_argument("--jobs", type=int, default=4)
    b_check = bank_sub.add_parser("check", help="Replay each row from its entry and compare with the next entry")
    b_check.add_argument("bank")
    b_check.add_argument("--rows", help="LO-HI (default: every row)")
    b_asm = bank_sub.add_parser("assemble", help="Every row into one tape, proven from power-on")
    b_asm.add_argument("bank")
    b_asm.add_argument("name", help="Stem name, e.g. prkd_v11_pass2 (writes NAME_clean*)")
    b_asm.add_argument("--out-dir", type=Path, help="Default recordings/speed_benchmarks/<name up to _pass>")
    b_asm.add_argument("--against", help="Bank to print the total against (the record)")
    b_asm.add_argument("--no-prove", action="store_true", help="Write the tape only")
    chain = sub.add_parser("chain", help="Prove a stem from power-on: buttons only, loads and RAM writes blocked")
    chain.add_argument("--replay", action="store_true", help="Accepted for old commands; chain only replays now")
    chain.add_argument("--stem", type=Path, default=CLEAN_MAIN_STEM, help="Tape stem (NPZ + its row report JSON)")
    chain.add_argument("--through-row", type=int, help="Require the replay to reach this row")
    chain.add_argument("--require-credits", action="store_true", help="Require a verified end-of-credits replay")
    chain.add_argument("--proof-json", action="store_true", help="Print the full proof and its room transitions")

    bench = sub.add_parser(
        "benchmark",
        help="Compare a Clean master tape against the standard 0:56:28.88 KPDR splits and <55:00 goal",
    )
    bench.add_argument("--stem", type=Path, default=CLEAN_MAIN_STEM, help="Tape stem (default: Grapple Skip)")
    bench.add_argument("--board", type=Path, default=DEFAULT_BOARD.parents[1] / "recordings" / "chain_board_clean.json")
    bench.add_argument("--scan", action="store_true", help="Replay the master tape from power-on to extract exact RAM splits")
    bench.add_argument("--save-checkpoints", action="store_true", help="With --scan, save missing rowNNN_leave.state checkpoints")
    bench.add_argument("--overwrite-checkpoints", action="store_true", help="With --save-checkpoints, overwrite existing checkpoints")
    bench.add_argument("--record-history", action="store_true", help="Append result to recordings/speed_benchmarks/history.json")
    bench.add_argument("--label", default="snapshot", help="Label used when recording to benchmark history")
    bench.add_argument("--notes", default="", help="Optional notes for benchmark history")
    bench.add_argument("--top-hotspots", type=int, default=15)
    bench.add_argument("--json", action="store_true", help="Print JSON report only")
    bench.add_argument("--markdown-out", type=Path, help="Also write the Markdown benchmark report to this path")

    pol = sub.add_parser(
        "policy",
        help="List, A/B test, toggle, and build swappable route policies and live Skills",
    )
    pol_sub = pol.add_subparsers(dest="policy_cmd", required=True)
    pol_sub.add_parser("list", help="List available route profiles and registered Skills")
    pol_show = pol_sub.add_parser("show", help="Show a route policy and its rules")
    pol_show.add_argument("policy", help="Policy ID or JSON path")
    pol_show.add_argument("--enable", action="append", default=[], metavar="RULE_ID")
    pol_show.add_argument("--disable", action="append", default=[], metavar="RULE_ID")
    pol_show.add_argument("--use-tape", action="append", default=[], metavar="RULE_ID")
    pol_show.add_argument("--json", action="store_true")

    pol_ab = pol_sub.add_parser("ab", help="Run a local checkpoint A/B comparing one rule vs baseline tape")
    pol_ab.add_argument("policy", help="Policy ID or JSON path")
    pol_ab.add_argument("rule_id", help="Rule ID inside the policy")
    pol_ab.add_argument("--source-stem", type=Path, help="Tape supplying the natural entry and comparison rows")
    pol_ab.add_argument("--follow-rows", type=int, help="Override downstream rows verified after the rule")
    pol_ab.add_argument("--max-delay", type=int, default=24)
    pol_ab.add_argument("--save-npz", type=Path, help="Optional path to save candidate actions NPZ")
    pol_ab.add_argument("--json", action="store_true")

    pol_flat = pol_sub.add_parser(
        "flatten",
        help="Write one self-contained profile: BASE's rules plus the rules that built STEM's later rows",
    )
    pol_flat.add_argument("stem", type=Path, help="Built _clean stem whose ledger names the rules to recover")
    pol_flat.add_argument("--base", help="Profile whose rules win; flattened rules fill the rows it does not cover")
    pol_flat.add_argument("--from-row", type=int, default=0, help="Recover only rules starting at or after this row")
    pol_flat.add_argument("--policy-id", required=True)
    pol_flat.add_argument("--description", default="")
    pol_flat.add_argument("--out", type=Path, required=True)

    pol_build = pol_sub.add_parser("build", help="Materialize and prove a full power-on run from a route policy")
    pol_build.add_argument("policy", help="Policy ID or JSON path")
    pol_build.add_argument("--source-stem", type=Path, help="Tape supplying untouched rows (defaults to the profile's pinned tape, Grapple Skip with --only, or the original chain)")
    pol_build.add_argument("--prefix-stem", type=Path, help="Alternate tape through the predecessor of the first active rule")
    pol_build.add_argument("--only", action="append", default=[], metavar="RULE_ID", help="Apply only the named rules to the source tape (repeatable)")
    pol_build.add_argument("--stem", type=Path, required=True, help="New output _clean stem (never overwrites baseline)")
    pol_build.add_argument("--enable", action="append", default=[], metavar="RULE_ID")
    pol_build.add_argument("--disable", action="append", default=[], metavar="RULE_ID")
    pol_build.add_argument("--use-tape", action="append", default=[], metavar="RULE_ID")
    pol_build.add_argument("--max-delay", type=int, default=24)
    pol_build.add_argument("--through-row", type=int, help="Build and replay a prefix ending at this row")
    pol_build.add_argument("--no-checkpoint-seed", action="store_true", help="Replay untouched prefix from power-on during build instead of seeding from checkpoint")
    pol_build.add_argument("--skip-replay", action="store_true", help="Development only: skip the final loadless power-on replay proof")
    pol_build.add_argument("--checkpoint-row", type=int, action="append", default=[],
                           help="Save a development checkpoint at this settled row (repeatable)")
    return parser
























def main(argv: list[str] | None = None) -> int:
    from super_metroid.dev.common import BACKEND_ENV

    args = _build_parser().parse_args(argv)
    if not args.backend:
        return _dispatch(args)
    previous = os.environ.get(BACKEND_ENV)
    os.environ[BACKEND_ENV] = args.backend
    try:
        return _dispatch(args)
    finally:
        if previous is None:
            os.environ.pop(BACKEND_ENV, None)
        else:
            os.environ[BACKEND_ENV] = previous


def _run_chain(args: argparse.Namespace) -> int:
    from super_metroid.splice.assemble import replay_tape_chain

    proof = replay_tape_chain(stem=args.stem)
    last_row = proof["last_row"]
    reached = args.through_row is None or (last_row is not None and last_row >= args.through_row)
    accepted = bool(proof["success"] and reached and (not args.require_credits or proof["credits_complete"]))
    keys = ("success", "rom_vanilla", "state_loads", "ram_writes", "deaths", "endpoint_matches",
            "all_planned_crossings_match", "transition_timeline_matches", "observed_transition_count",
            "detour_rows", "credits_complete", "credits_tail_frames")
    print(json.dumps({
        "total_frames": proof["total_frames"], "rooms_cleared": proof["rooms_cleared"],
        "last_row": last_row, "requested_row": args.through_row, "accepted": accepted,
        "proof": proof if args.proof_json else {key: proof.get(key) for key in keys},
    }, indent=2))
    return 0 if accepted else 1


def _dispatch(args: argparse.Namespace) -> int:
    if args.cmd == "chain":
        return _run_chain(args)
    if args.cmd == "benchmark":
        return _run_benchmark(args)
    if args.cmd == "policy":
        return _run_policy(args)
    if args.cmd == "bank":
        return _run_bank(args)
    return 2


def _rows(text: str | None) -> tuple[int | None, int | None]:
    if not text:
        return None, None
    lo, _, hi = text.partition("-")
    return int(lo), int(hi or lo)


def _run_bank(args: argparse.Namespace) -> int:
    from super_metroid.paths import RECORDINGS_DIR
    from super_metroid.splice import bank as banks

    if args.bank_cmd == "import":
        banks.import_stem(args.stem, banks.SCRATCH_STATE_DIR / args.bank, args.profile)
    elif args.bank_cmd == "fork":
        banks.fork(banks.bank_dir(args.src), banks.SCRATCH_STATE_DIR / args.dst)
    elif args.bank_cmd == "chain":
        os.environ.setdefault("SUPER_METROID_ROLLOUT_JOBS", str(args.jobs))
        os.environ.setdefault("RETRO_SM_MAX_JOBS", str(args.jobs))
        offsets = tuple(int(x) for x in args.offsets.split(",") if x.strip())
        banks.chain(banks.bank_dir(args.bank), args.start, args.end, write=args.write, offsets=offsets,
                    profile=args.profile, max_delay=args.max_delay, window_check=args.window_check,
                    export_bank=banks.bank_dir(args.export_bank) if args.export_bank else None,
                    replay_from=banks.bank_dir(args.replay_from) if args.replay_from else None,
                    reuse_through=args.reuse_through, sync_lag=args.sync_lag,
                    reuse_from=tuple(banks.bank_dir(src) for src in args.reuse_from))
    elif args.bank_cmd == "race":
        os.environ.setdefault("SUPER_METROID_ROLLOUT_JOBS", str(args.jobs))
        os.environ.setdefault("RETRO_SM_MAX_JOBS", str(args.jobs))
        splits = tuple(int(x) for x in args.split_rows.split(",") if x.strip())
        banks.race_window(
            banks.bank_dir(args.bank), args.start, args.end, profile=args.profile, width=args.width,
            split_rows=splits, reuse_from=tuple(banks.bank_dir(src) for src in args.reuse_from),
            reuse_through=args.reuse_through, sync_lag=args.sync_lag, max_slack=args.max_slack,
            write=args.write, export_bank=banks.bank_dir(args.export_bank) if args.export_bank else None,
        )
    elif args.bank_cmd == "squeeze":
        os.environ.setdefault("SUPER_METROID_ROLLOUT_JOBS", str(args.jobs))
        os.environ.setdefault("RETRO_SM_MAX_JOBS", str(args.jobs))
        banks.squeeze_rows(banks.bank_dir(args.bank), args.start, args.end,
                           reuse_from=tuple(banks.bank_dir(src) for src in args.reuse_from),
                           round_secs=args.round_secs, max_rounds=args.max_rounds, max_frames=args.max_frames, jobs=args.jobs)
    elif args.bank_cmd == "diff":
        lo, hi = _rows(args.rows)
        banks.diff(banks.bank_dir(args.new), banks.bank_dir(args.old), lo or 1, hi,
                   economy=not args.no_economy, all_rows=args.all)
    elif args.bank_cmd == "status":
        banks.status(banks.bank_dir(args.bank))
    elif args.bank_cmd == "zeni":
        lo, hi = _rows(args.rows)
        banks.zeni_gaps(banks.bank_dir(args.bank), lo or 1, hi, top=args.top, economy=args.economy)
    elif args.bank_cmd == "history":
        os.environ.setdefault("SUPER_METROID_ROLLOUT_JOBS", str(args.jobs))
        os.environ.setdefault("RETRO_SM_MAX_JOBS", str(args.jobs))
        lo, hi = _rows(args.rows)
        donor_names = [tok.strip() for item in args.donors for tok in item.split(",") if tok.strip()]
        donors = tuple(banks.bank_dir(name) for name in donor_names)
        banks.scan_historical_best(
            banks.bank_dir(args.bank), lo or 1, hi, donors=donors,
            sync_lag=args.sync_lag, min_gain=args.min_gain, top=args.top,
            exclude_prefixes=tuple(args.exclude_prefix),
            jobs=args.jobs,
            json_out=args.json_out,
        )
    elif args.bank_cmd == "check":
        lo, hi = _rows(args.rows)
        return 1 if banks.check(banks.bank_dir(args.bank), lo, hi) else 0
    elif args.bank_cmd == "assemble":
        series = args.name.split("_pass")[0]
        out_dir = args.out_dir or RECORDINGS_DIR / "speed_benchmarks" / series
        summary = banks.assemble(banks.bank_dir(args.bank), args.name, out_dir,
                                 against=banks.bank_dir(args.against) if args.against else None,
                                 prove=not args.no_prove)
        if not args.no_prove and not summary.get("proven"):
            return 1
    return 0


def _run_benchmark(args: argparse.Namespace) -> int:
    from super_metroid.splice.benchmark import (
        HISTORY_PATH,
        build_benchmark_report,
        format_benchmark_report,
        record_benchmark_history,
        scan_master_splits,
    )

    splits_data = None
    if args.scan:
        splits_data = scan_master_splits(
            args.stem,
            save_checkpoints=bool(args.save_checkpoints),
            overwrite_checkpoints=bool(args.overwrite_checkpoints),
        )
    bench = build_benchmark_report(
        args.stem,
        board=args.board,
        splits_data=splits_data,
        top_hotspots=args.top_hotspots,
    )
    history: list[dict[str, Any]] = []
    if args.record_history:
        history = record_benchmark_history(bench, label=args.label, notes=args.notes)
    elif HISTORY_PATH.is_file():
        history = json.loads(HISTORY_PATH.read_text())

    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(format_benchmark_report(bench, history=history))

    if args.json:
        print(json.dumps(bench, indent=2))
    else:
        print(format_benchmark_report(bench, history=history), end="")
    return 0


def _run_policy(args: argparse.Namespace) -> int:
    from super_metroid.splice.route_policy import (
        ab_test_policy_rule,
        build_policy_chain,
        format_ab_report,
        format_policy_list,
        load_policy,
    )

    if args.policy_cmd == "list":
        print(format_policy_list(), end="")
        return 0
    if args.policy_cmd == "show":
        pol = load_policy(args.policy).with_toggles(
            enable=args.enable, disable=args.disable, use_tape=args.use_tape,
        )
        print(json.dumps(pol.to_dict(), indent=2))
        return 0
    if args.policy_cmd == "flatten":
        from super_metroid.splice.route_policy import RoutePolicy, flatten_lineage

        recovered, problems = flatten_lineage(args.stem, from_row=args.from_row)
        base = load_policy(args.base) if args.base else None
        kept = list(base.rules) if base else []
        covered = [(r.start_row, r.end_row) for r in kept if r.is_active()]
        added = [
            r for r in recovered
            if not any(lo <= r.end_row and r.start_row <= hi for lo, hi in covered)
        ]
        flat = RoutePolicy(
            policy_id=args.policy_id,
            description=args.description or f"Flattened from {args.stem.name}" + (f" over {base.policy_id}" if base else ""),
            route_variant=base.route_variant if base else "early_ice",
            rules=tuple(sorted(kept + added, key=lambda r: (r.start_row, r.rule_id))),
        )
        flat.active_rules()  # raises on overlapping rows
        args.out.write_text(json.dumps(flat.to_dict(), indent=2) + "\n")
        print(f"{args.out}: {len(kept)} base rules + {len(added)} recovered from {args.stem.name}")
        for msg in problems:
            print(f"  unresolved: {msg}")
        return 0
    if args.policy_cmd == "ab":
        pol = load_policy(args.policy)
        default_source = (
            GAME_DIR / pol.leg_plan.source_stem
            if pol.leg_plan and pol.leg_plan.native_movie else CLEAN_MAIN_STEM
        )
        ab = ab_test_policy_rule(
            pol,
            args.rule_id,
            source_stem=args.source_stem or default_source,
            follow_rows=args.follow_rows,
            max_delay=args.max_delay,
            save_npz=args.save_npz,
        )
        if args.json:
            print(json.dumps(ab, indent=2))
        else:
            print(format_ab_report(ab), end="")
        return 0 if ab["verdict"] == "PASS" else 1
    if args.policy_cmd == "build":
        pol = load_policy(args.policy).with_toggles(
            enable=args.enable, disable=args.disable, use_tape=args.use_tape,
        )
        if args.only:
            pol = replace(pol, rules=tuple(pol.rule_by_id(rule_id) for rule_id in dict.fromkeys(args.only)))
        default_source = CLEAN_MAIN_STEM if args.only else CLEAN_BASELINE_STEM
        if pol.leg_plan is not None:
            default_source = GAME_DIR / pol.leg_plan.source_stem
        source_stem = args.source_stem or default_source
        report = build_policy_chain(
            pol,
            source_stem=source_stem,
            prefix_stem=args.prefix_stem,
            out_stem=args.stem,
            max_delay=args.max_delay,
            use_checkpoint_seed=not args.no_checkpoint_seed,
            verify_power_on=not args.skip_replay,
            through_row=args.through_row,
            checkpoint_rows=args.checkpoint_row,
        )
        proof = report.get("proof") or {}
        accepted = bool(proof.get("success") and (args.through_row is not None or proof.get("credits_complete")))
        print(json.dumps({
            "policy_id": pol.policy_id,
            "stem": str(args.stem),
            "backend": report["backend"],
            "checkpoints": report.get("checkpoints", {}),
            "total_frames": report["total_frames"],
            "rooms_cleared": report["rooms_cleared"],
            "accepted": accepted,
            "stopped": report.get("stopped"),
            "rules_applied": report.get("policy_rules_applied"),
            "proof": {k: proof.get(k) for k in (
                "success", "rom_vanilla", "state_loads", "ram_writes", "deaths",
                "endpoint_matches", "credits_complete", "credits_tail_frames",
            )},
        }, indent=2))
        return 0 if accepted else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
