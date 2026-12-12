"""Find and verify faster PRKD room tapes against saved v3 entry states.

    python -m super_metroid.scripts.tools.prkd_room_factory --rows 196-197
    python -m super_metroid.scripts.tools.prkd_room_factory --top 30
    python -m super_metroid.scripts.tools.prkd_room_factory --auto-slices --polish
    python -m super_metroid.scripts.tools.prkd_room_factory --verify-summary factory/rows_197-197.json

Each offset is an independent idle perturbation of the entry. Saved SNES-12
tapes start after the perturbation. The offset-zero tape is the natural entry.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from retro_harness.actions import idle_action
from retro_harness.env import read_state_bytes
from super_metroid.dev.common import endpoint_digest, make_dev_env, state_backend
from super_metroid.paths import RECORDINGS_DIR, SCRATCH_STATE_DIR
from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.skills.polish import polish_room_tape
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.routes.skills.tas_follow import Follow, TasRoom, pad_action, play_tas_room
from super_metroid.scripts.tools.prkd_tas_export import COMPARE_CSV, ranked_movement_edges
from super_metroid.scripts.tools.prkd_tas_export import OUTPUT as MANIFEST
from super_metroid.splice.assemble import _LOAD_NAMES, _guard_loads, _guard_writes
from super_metroid.splice.errors import AssembleError

OUT_DIR = RECORDINGS_DIR / "speed_benchmarks/prkd_v4/factory"
ENTRY_DIR = SCRATCH_STATE_DIR / "prkd_v3_rows"
OFFSETS = (0, 3, 7, 13)
JOBS = 8
RETRY_WIDTH = 180
AMMO = ("missiles", "supers", "power_bombs")
CAPACITIES = ("max_health", "max_reserve_health", "max_missiles", "max_super_missiles", "max_power_bombs")


@dataclass(frozen=True)
class FactorySettings:
    width: int
    max_damage: int
    allow_ammo_spend: bool
    polish: bool
    jobs: int = JOBS


@dataclass(frozen=True)
class ExitContract:
    initial: dict[str, int]
    loadout: SuperMetroidState
    min_hp: int
    allow_ammo_spend: bool


class RoomSession(RolloutSession):
    """Record the skill's buttons and observe the rooms the tape crosses."""

    def __init__(self, env: Any) -> None:
        super().__init__(env)
        self.actions: list[np.ndarray] = []
        self.rooms = [self.state.room_id]

    def step(self, action: np.ndarray, reason: str) -> SuperMetroidState:
        self.actions.append(np.asarray(action, dtype=np.int8).copy())
        state = super().step(action, reason)
        if state.room_id != self.rooms[-1]:
            self.rooms.append(state.room_id)
        if state.phase is GameplayPhase.DEATH_OR_GAME_OVER or state.health <= 0:
            raise RuntimeError("Samus died")
        return state


class ReplayCore:
    """Expose the emulator without its load APIs during verification."""

    def __init__(self, core: Any) -> None:
        self.core = core

    def __getattr__(self, name: str) -> Any:
        if name in _LOAD_NAMES:
            raise AttributeError(name)
        return getattr(self.core, name)


def _resources(state: SuperMetroidState) -> dict[str, int]:
    return {
        "hp": state.health, "reserve_hp": state.reserve_health, "missiles": state.missiles,
        "supers": state.super_missiles, "power_bombs": state.power_bombs,
    }


def _boot(env: Any, entry: bytes) -> RoomSession:
    env.reset()
    env.em.set_state(entry)
    env.data.update_ram()
    return RoomSession(env)


def _replay(
    env: Any, entry: bytes, offset: int, actions: np.ndarray,
    *, stop_room: int | None = None,
) -> tuple[RoomSession, str, str]:
    session = _boot(env, entry)
    core = env.em
    env.em = ReplayCore(core)
    restore_writes = _guard_writes(env)
    try:
        restore_loads = _guard_loads(session)
        try:
            for _ in range(offset):
                session.step(idle_action(), "factory:offset")
            if session.rooms != session.rooms[:1] or session.state.game_state != 8 or session.state.door_transition:
                raise ValueError("offset did not leave a controlled frame in the source room")
            entry_digest = endpoint_digest(env)
            for action in actions:
                session.step(action, "factory:replay")
                if (session.state.room_id == stop_room and session.state.game_state == 8
                        and not session.state.door_transition):
                    break
            return session, entry_digest, endpoint_digest(env)
        finally:
            restore_loads()
    finally:
        restore_writes()
        env.em = core


def _verify_tape(
    env: Any, entry: bytes, room: int, dest: int, offset: int, actions: np.ndarray,
    contract: ExitContract, expected: tuple[str, str],
) -> dict:
    replay, start_digest, finish_digest = _replay(env, entry, offset, actions)
    final = _resources(replay.state)
    initial = contract.initial
    state = replay.state
    checks = {
        "exit_room": state.room_id == dest and state.game_state == 8 and not state.door_transition,
        "direct_crossing": replay.rooms == [room, dest],
        "exit_hp": final["hp"] >= contract.min_hp,
        "reserve_hp_preserved": final["reserve_hp"] >= initial["reserve_hp"],
        "ammo_preserved_or_allowed": contract.allow_ammo_spend
        or all(final[name] >= initial[name] for name in AMMO),
        "loadout_preserved": (
            state.collected_items & contract.loadout.collected_items == contract.loadout.collected_items
            and state.collected_beams & contract.loadout.collected_beams == contract.loadout.collected_beams
            and all(getattr(state, key) >= getattr(contract.loadout, key) for key in CAPACITIES)
        ),
        "bit_exact_loadless_replay": expected == (start_digest, finish_digest),
    }
    return {
        "offset": offset, "passed": all(checks.values()), "checks": checks, "frames": len(actions),
        "exit_room": f"0x{replay.state.room_id:04X}",
        "rooms": [f"0x{room:04X}" for room in replay.rooms],
        "entry_resources": initial, "exit_resources": final, "min_exit_hp": contract.min_hp,
        "entry_snapshot_sha256": start_digest, "exit_snapshot_sha256": expected[1],
        "replay_exit_snapshot_sha256": finish_digest,
        "tape_sha256": hashlib.sha256(actions.tobytes()).hexdigest(),
    }


def _try_polish(
    env: Any, entry: bytes, ref: TasRoom, dest: int, offset: int, actions: np.ndarray,
    result: dict, contract: ExitContract,
) -> tuple[dict, np.ndarray]:
    try:
        start = _boot(env, entry)
        restore_writes = _guard_writes(env)
        try:
            for _ in range(offset):
                start.step(idle_action(), "factory:offset")
            polished, _ = polish_room_tape(
                env, env.em.get_state(), actions, dest, run_window_pass=False,
            )
        finally:
            restore_writes()
        if len(polished) >= len(actions):
            result["polish_saved_frames"] = 0
            return result, actions
        if polished.shape != (len(polished), 12) or not np.isin(polished, (0, 1)).all():
            raise ValueError("polisher returned invalid SNES-12 inputs")
        _, start_digest, finish_digest = _replay(env, entry, offset, polished)
        candidate = _verify_tape(
            env, entry, ref.room, dest, offset, polished, contract,
            (start_digest, finish_digest),
        )
        if candidate["passed"]:
            candidate["polish_saved_frames"] = len(actions) - len(polished)
            return candidate, polished
        result["polish_rejected"] = [name for name, passed in candidate["checks"].items() if not passed]
    except (AssembleError, OSError, RuntimeError, ValueError) as exc:
        result["polish_rejected"] = f"{type(exc).__name__}: {exc}"
    result["polish_saved_frames"] = 0
    return result, actions


def _trial(
    env: Any, entry: bytes, ref: TasRoom, dest: int, offset: int, label: str, step: Follow,
    settings: FactorySettings, baseline: int | None, v3_exit: SuperMetroidState | None,
    candidates: dict[str, np.ndarray],
) -> tuple[dict, np.ndarray | None]:
    result = {"offset": offset, "passed": False}
    try:
        setup = _boot(env, entry)
        initial = _resources(setup.state)
        if setup.state.room_id != ref.room:
            raise ValueError(f"entry is in 0x{setup.state.room_id:04X}, expected 0x{ref.room:04X}")
        contract = ExitContract(
            initial, v3_exit or setup.state, max(50, initial["hp"] - settings.max_damage),
            settings.allow_ammo_spend,
        )
        for source, tape in candidates.items():
            try:
                replay, start_digest, finish_digest = _replay(env, entry, offset, tape, stop_room=dest)
                actions = np.asarray(replay.actions[offset:], dtype=np.int8)
                if replay.rooms != [ref.room, dest] or (baseline is not None and len(actions) >= baseline):
                    continue
                candidate = _verify_tape(
                    env, entry, ref.room, dest, offset, actions, contract, (start_digest, finish_digest),
                )
                if candidate["passed"]:
                    if settings.polish and baseline is not None:
                        candidate, actions = _try_polish(env, entry, ref, dest, offset, actions, candidate, contract)
                    candidate["source"] = source
                    return candidate, actions
            except (AssembleError, OSError, RuntimeError, ValueError):
                continue

        setup = _boot(env, entry)
        restore_writes = _guard_writes(env)
        try:
            for _ in range(offset):
                setup.step(idle_action(), "factory:offset")
            session = RoomSession(env)
            if setup.rooms != [ref.room] or session.state.game_state != 8 or session.state.door_transition:
                raise ValueError("offset did not leave a controlled frame in the source room")
            start_digest = endpoint_digest(env)
            run = play_tas_room(
                session, ref, (step,), dest=dest, label=label, jobs=settings.jobs, gap_weight=0.0, door_limit=48,
            )
            finish_digest = endpoint_digest(env)
        finally:
            restore_writes()

        actions = np.asarray(session.actions, dtype=np.int8)
        if actions.shape != (run.frames, 12) or not np.isin(actions, (0, 1)).all():
            raise ValueError("skill did not produce the reported number of binary SNES-12 inputs")
        if session.rooms != [ref.room, dest]:
            raise ValueError("skill took an indirect route to the destination")
        result = _verify_tape(
            env, entry, ref.room, dest, offset, actions, contract, (start_digest, finish_digest),
        )
        result["source"] = "tas_follow"
        if settings.polish and result["passed"] and baseline is not None and len(actions) < baseline:
            result, actions = _try_polish(env, entry, ref, dest, offset, actions, result, contract)
            result["source"] = "tas_follow"
        return result, actions
    except (AssembleError, OSError, RuntimeError, ValueError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result, None


def _load_ref(edge: dict, slice_root: Path) -> tuple[TasRoom, Path]:
    room = int(edge["from_room"], 16)
    errors = []
    for entry in edge["frame_slices"]:
        path = slice_root / entry["path"]
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            dest = payload.get("to_room", edge["to_room"])
            if int(payload["room"], 16) != room or dest != edge["to_room"]:
                raise ValueError("slice endpoints differ from the manifest edge")
            if payload["control_frame"] != entry["start_frame"]:
                raise ValueError("slice control frame differs from the manifest visit")
            frames = [dict(zip(payload["fields"], values, strict=True)) for values in payload["frames"]]
            if len(frames) != entry["end_frame_exclusive"] - entry["start_frame"]:
                raise ValueError("slice frame count differs from the manifest visit")
            return TasRoom.from_rows(room, frames), path
        except (OSError, ValueError, IndexError, KeyError, StopIteration) as exc:
            errors.append(f"{path}: {exc}")
    raise ValueError("; ".join(errors) or "no frame-level TAS slice in the manifest")


def _entry_paths(entries: Path, row: int) -> tuple[Path, Path]:
    """Return the (entry state, tape) pair for ``row`` in the entry bank.

    Files are named ``v*_row_NNN_entry.state`` / ``v*_row_NNN.npy``; the
    version prefix varies by bank generation, so match it rather than
    assuming a specific one. Raise a clear error unless exactly one entry
    state matches.
    """
    matches = sorted(entries.glob(f"v*_row_{row:03d}_entry.state"))
    if not matches:
        raise FileNotFoundError(
            f"expected exactly one v*_row_{row:03d}_entry.state in {entries}, found none"
        )
    if len(matches) > 1:
        raise ValueError(
            f"expected exactly one v*_row_{row:03d}_entry.state in {entries}, "
            f"found {len(matches)}: {[match.name for match in matches]}"
        )
    entry = matches[0]
    tape = entry.with_name(entry.name.removesuffix("_entry.state") + ".npy")
    return entry, tape


def _v3_exit(env: Any, entries: Path, row: int, dest: int) -> SuperMetroidState | None:
    try:
        successor, _ = _entry_paths(entries, row + 1)
    except FileNotFoundError:
        return None
    state = _boot(env, read_state_bytes(successor)).state
    if state.room_id == dest:
        return state
    return None


def _verify_saved_summary(
    path: Path, entries: Path, compare_csv: Path, settings: FactorySettings,
) -> int:
    """Replay the saved winners against the original snapshots and the current v3 tapes."""
    summary = json.loads(path.read_text(encoding="utf-8"))
    with compare_csv.open(newline="", encoding="utf-8") as handle:
        comparison = {int(row["row"]): row for row in csv.DictReader(handle)}
    failures = 0
    for row in summary["rows"]:
        if row["status"] != "winner":
            continue
        number = row["row"]
        room, dest = int(row["from_room"], 16), int(row["to_room"], 16)
        wr2 = int(comparison[number]["vod2_e2e_f"])
        entry_path, baseline_path = _entry_paths(entries, number)
        entry = read_state_bytes(entry_path)
        baseline = len(np.load(baseline_path, mmap_mode="r"))
        if (baseline != row["v3_frames"] or hashlib.sha256(entry).hexdigest() != row["entry_state_sha256"]
                or tuple(trial["offset"] for trial in row["trials"]) != OFFSETS):
            raise ValueError(f"R{number:03d}: saved proof disagrees with the v3 baseline or offset set")
        env = make_dev_env(backend=state_backend(entry))
        try:
            initial_state = _boot(env, entry).state
            initial = _resources(initial_state)
            contract = ExitContract(
                initial, _v3_exit(env, entries, number, dest) or initial_state,
                max(50, initial["hp"] - settings.max_damage), settings.allow_ammo_spend,
            )
            for trial in row["trials"]:
                offset = trial["offset"]
                tape = path.parent / trial["tape"]
                with np.load(tape) as payload:
                    actions = payload["actions"]
                if (actions.dtype != np.int8 or actions.shape != (trial["frames"], 12)
                        or not np.isin(actions, (0, 1)).all()
                        or hashlib.sha256(actions.tobytes()).hexdigest() != trial["tape_sha256"]):
                    raise ValueError(f"{tape}: saved buttons disagree with the recorded proof")
                match = (trial["entry_snapshot_sha256"], trial["exit_snapshot_sha256"])
                checked = _verify_tape(env, entry, room, dest, offset, actions, contract, match)
                saved = baseline - len(actions)
                passed = checked["passed"] and saved > 0 and checked["exit_resources"] == trial["exit_resources"]
                failures += not passed
                print(json.dumps({
                    "row": number, "name": row["name"], "tape": str(tape), "v3_frames": baseline,
                    "wr2_frames": wr2, "saved_frames_v3": saved, "delta_wr2_frames": len(actions) - wr2,
                    **checked, "passed": passed,
                }), flush=True)
        finally:
            env.close()
    return int(failures != 0)


def _run_row(edge: dict, slice_root: Path, entries: Path, out: Path, settings: FactorySettings) -> dict:
    number = edge["row"]
    result = {
        "row": number, "name": edge["from_name"], "from_room": edge["from_room"],
        "to_room": edge["to_room"], "entry_state": str(entries / f"v*_row_{number:03d}_entry.state"),
        "status": "unavailable",
    }
    print(f"[factory:r{number:03d}] {edge['from_name']}", flush=True)
    try:
        entry_path, baseline_path = _entry_paths(entries, number)
    except (FileNotFoundError, ValueError) as exc:
        missing = isinstance(exc, FileNotFoundError)
        result.update(status="skipped_missing_entry" if missing else "unavailable", error=str(exc))
        print(f"  {'skipped' if missing else 'unavailable'}: {exc}", flush=True)
        return result
    result["entry_state"] = str(entry_path)
    try:
        ref, ref_path = _load_ref(edge, slice_root)
        entry = read_state_bytes(entry_path)
        baseline = len(np.load(baseline_path, mmap_mode="r")) if baseline_path.is_file() else None
        backend = state_backend(entry)
        dest = int(edge["to_room"], 16)
        env = make_dev_env(backend=backend)
    except (OSError, ValueError, RuntimeError) as exc:
        result["error"] = str(exc)
        print(f"  unavailable: {exc}", flush=True)
        return result

    result.update(
        slice=str(ref_path), backend=backend, v3_frames=baseline,
        wr2_frames=edge.get("wr2_frames"),
        entry_state_sha256=hashlib.sha256(entry).hexdigest(), trials=[],
    )
    max_frames = max(520, len(ref.raw_pads) * 2)
    if baseline is not None:
        max_frames = min(max_frames, baseline - 1)
    follow = Follow(width=settings.width, max_frames=max_frames, stall=72)
    if settings.width < RETRY_WIDTH:
        follow = Follow(width=follow.width, max_frames=follow.max_frames,
                        retries=((follow.near, RETRY_WIDTH, follow.per_cell),), stall=follow.stall)
    raw = np.asarray([pad_action(pad) for pad in ref.raw_pads + ref.tail] + [idle_action()] * 24)
    candidates = {"tas_inputs": raw, "tas_inputs_shifted": raw[1:]}
    tapes = {}
    try:
        v3_exit = _v3_exit(env, entries, number, dest)
        for offset in OFFSETS:
            label = f"factory:r{number:03d}+{offset}"
            trial, actions = _trial(
                env, entry, ref, dest, offset, label, follow, settings, baseline, v3_exit, candidates,
            )
            if baseline is not None and "frames" in trial:
                trial["saved_frames_v3"] = baseline - trial["frames"]
            if result["wr2_frames"] is not None and "frames" in trial:
                trial["delta_wr2_frames"] = trial["frames"] - result["wr2_frames"]
            result["trials"].append(trial)
            if trial["passed"]:
                tapes[offset] = actions
            details = trial.get("error") or ", ".join(
                name for name, passed in trial.get("checks", {}).items() if not passed
            )
            print(f"[{label}] {'pass' if trial['passed'] else 'fail'} "
                  f"{trial.get('frames', '')} {details}".rstrip(), flush=True)
            if not trial["passed"] or trial.get("saved_frames_v3", 1) <= 0:
                # Once a row loses on one offset, it cannot pass the multi-offset gate.
                break
            candidates = {f"offset_{offset:02d}_tape": actions, **candidates}
    finally:
        env.close()

    frames = result["trials"][0].get("frames")
    savings = baseline - frames if baseline is not None and frames is not None else None
    result["factory_frames"] = frames
    result["saved_frames_v3"] = savings
    result["delta_wr2_frames"] = result["trials"][0].get("delta_wr2_frames")
    result["all_offsets_passed"] = len(tapes) == len(OFFSETS)
    if not all(trial["passed"] for trial in result["trials"]):
        result["status"] = "failed"
    elif savings is None:
        result["status"] = "missing_v3_baseline"
    elif any(trial["saved_frames_v3"] <= 0 for trial in result["trials"]):
        result["status"] = "no_speedup"
    else:
        result["status"] = "winner"
        for trial in result["trials"]:
            offset = trial["offset"]
            # The tape hash keeps previous verified summaries valid across reruns.
            digest = trial["tape_sha256"][:12]
            path = out / f"r{number:03d}_offset{offset:02d}_{digest}.npz"
            np.savez_compressed(path, actions=tapes[offset])
            trial["tape"] = path.name
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selectors = parser.add_mutually_exclusive_group(required=True)
    selectors.add_argument("--rows", metavar="N-M", help="Inclusive route row range")
    selectors.add_argument("--top", type=int, metavar="K", help="Top K TAS-matched movement rows by WR #2 gap")
    selectors.add_argument("--auto-slices", action="store_true", help="Use the row-specific slices in prkd_auto")
    selectors.add_argument("--verify-summary", type=Path, help="Replay and check the winners in a factory summary")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--compare-csv", type=Path, default=COMPARE_CSV)
    parser.add_argument("--entry-dir", type=Path, default=ENTRY_DIR)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--jobs", type=int, default=JOBS, help="Rollout workers for this process (default: 8)")
    parser.add_argument("--width", type=int, default=96, help="TAS-follow beam width (default: 96, retry: 180)")
    parser.add_argument("--max-damage", type=int, default=20, metavar="N",
                        help="Maximum net HP loss at exit (default: 20, exit HP floor: 50)")
    parser.add_argument("--allow-ammo-spend", action="store_true", help="Allow lower ammo counts at exit")
    parser.add_argument("--polish", action="store_true", help="Run the L-pump pass on faster verified tapes")
    args = parser.parse_args(argv)
    if args.width < 1 or (args.top is not None and args.top < 1):
        parser.error("--width and --top must be positive")
    if args.max_damage < 0:
        parser.error("--max-damage must be nonnegative")
    if not 1 <= args.jobs <= JOBS:
        parser.error(f"--jobs must be in 1..{JOBS}")
    os.environ["RETRO_SM_MAX_JOBS"] = str(JOBS)
    settings = FactorySettings(args.width, args.max_damage, args.allow_ammo_spend, args.polish, args.jobs)
    try:
        if args.verify_summary:
            return _verify_saved_summary(args.verify_summary, args.entry_dir, args.compare_csv, settings)
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        slice_root = Path(manifest["slice_root"])
        ranked = ranked_movement_edges(manifest, args.compare_csv)
        if args.top is not None:
            selected = ranked[:args.top]
            tag = f"top_{args.top}"
        elif args.auto_slices:
            selected = []
            for edge in ranked:
                prefix = f"prkd_auto/r{edge['row']:03d}_"
                refs = [ref for ref in edge["frame_slices"] if ref["path"].startswith(prefix)]
                if refs:
                    selected.append({**edge, "frame_slices": refs})
            if not selected:
                raise ValueError("no row-specific prkd_auto slices in the manifest")
            tag = "auto_slices"
        else:
            start, end = (int(part) for part in args.rows.split("-"))
            edges = {edge["row"]: edge for edge in manifest["edges"]}
            edges.update({edge["row"]: edge for edge in ranked})
            if not (0 < start <= end <= max(edges)):
                raise ValueError("--rows must be an ascending range within the route")
            selected = [edges[number] for number in range(start, end + 1)]
            for index, edge in enumerate(selected):
                prefix = f"prkd_auto/r{edge['row']:03d}_"
                refs = sorted(edge["frame_slices"], key=lambda ref: not ref["path"].startswith(prefix))
                selected[index] = {**edge, "frame_slices": refs}
            tag = f"rows_{start:03d}-{end:03d}"
        args.out.mkdir(parents=True, exist_ok=True)
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))

    summary = {
        "schema_version": 2, "manifest": str(args.manifest), "offsets": list(OFFSETS),
        "max_jobs": JOBS, "rollout_jobs": args.jobs, "follow_width": args.width, "retry_width": RETRY_WIDTH,
        "max_damage": args.max_damage, "allow_ammo_spend": args.allow_ammo_spend,
        "polish": args.polish,
        "selected_rows": [edge["row"] for edge in selected], "rows": [],
    }
    path = args.out / f"{tag}.json"
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    results = summary["rows"]
    for edge in selected:
        results.append(_run_row(edge, slice_root, args.entry_dir, args.out, settings))
        temp.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)
    wins = sum(row["status"] == "winner" for row in results)
    print(f"{path} — {wins}/{len(results)} movement wins", flush=True)
    return int(any(row["status"] in ("failed", "unavailable") for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
