"""Find and verify PRKD room tapes and collect Lower Norfair branch costs.

    python -m super_metroid.scripts.tools.prkd_room_factory --rows 196-197
    python -m super_metroid.scripts.tools.prkd_room_factory --top 30
    python -m super_metroid.scripts.tools.prkd_room_factory --auto-slices --polish
    python -m super_metroid.scripts.tools.prkd_room_factory --verify-summary factory/rows_197-197.json

The v3 offset tests independently perturb the entry. Saved SNES-12
tapes start after the perturbation. The offset-zero tape is the natural entry.
Use --seed-entries to race Main Hall variants, --search-entry to test one
natural leave with live repairs, and --train-ranker to fit the verified set.
The original --collect-branches command remains a frozen-input baseline.
See docs/plan.md for commands and the per-family evaluation split.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import multiprocessing
import os
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from retro_harness.actions import idle_action
from retro_harness.env import read_state_bytes
from super_metroid.dev.common import endpoint_digest, make_dev_env, state_backend
from super_metroid.paths import GAME_DIR, RECORDINGS_DIR, SCRATCH_STATE_DIR
from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.skills.polish import polish_room_tape
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.routes.skills.tas_follow import Follow, TasRoom, pad_action, play_tas_room
from super_metroid.scripts.tools.prkd_tas_export import COMPARE_CSV, ranked_movement_edges
from super_metroid.scripts.tools.prkd_tas_export import OUTPUT as MANIFEST
from super_metroid.splice.assemble import _LOAD_NAMES, AssembleError, _guard_loads, _guard_writes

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


class RoomDeath(RuntimeError):
    pass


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
            raise RoomDeath("Samus died")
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
    if env.em.set_state(entry) is False:
        raise RuntimeError("failed to restore room entry")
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


# Search data comes from complete room attempts. A continuation always starts
# at its parent's actual exit, even when its buttons came from another bank.
FORKS = (113, 115, 117)
PRKD_PROFILE = GAME_DIR / "policies/route_profiles/prkd_v9.json"


def _snapshot_id(blob: bytes) -> str:
    from retro_harness.fastcore.__main__ import render_flag_offset

    offset = render_flag_offset(blob)
    return hashlib.sha256(blob[:offset] + blob[offset + 1:]).hexdigest()


def _observe(env: Any) -> dict:
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.ram import parse_env_state, read_wram_u16

    return dict(asdict(parse_env_state(env, mode="full")), rng=read_wram_u16(env, 0x05E5),
                enemies=[enemy._asdict() for enemy in list_enemies(env)])


def _check_inputs(actions: np.ndarray) -> None:
    if not len(actions) or actions.shape != (len(actions), 12) or not np.isin(actions, (0, 1)).all():
        raise ValueError("expected nonempty binary SNES-12 inputs")
    if np.any(actions[:, 4] * actions[:, 5]) or np.any(actions[:, 6] * actions[:, 7]):
        raise ValueError("opposing D-pad inputs")


def _variants(tape: np.ndarray):
    """Move individual fire presses while keeping the movement and entry intact."""
    starts = np.flatnonzero(np.diff(np.r_[0, tape[:, 9]]) == 1)
    for start in starts[-3:]:
        end = int(start) + 1
        while end < len(tape) and tape[end, 9]:
            end += 1
        for shift in (-2, -1, 1, 2):
            if start + shift <= 0 or end + shift >= len(tape):
                continue
            changed = tape.copy()
            changed[start:end, 9] = 0
            if changed[start + shift - 1:end + shift + 1, 9].any():
                continue
            changed[start + shift:end + shift, 9] = 1
            yield f"fire@{start}{shift:+d}", changed


def _shaft_variants(tape: np.ndarray):
    # Vary the release of the first long left press during the PB descent.
    left = np.diff(np.r_[0, tape[:, 6], 0])
    for start, end in zip(np.flatnonzero(left == 1), np.flatnonzero(left == -1), strict=True):
        if end - start < 40:
            continue
        for extra in (2, 4, 6, 8, 9, 10):
            if end + extra < len(tape) and not tape[end:end + extra].any():
                changed = tape.copy()
                changed[end:end + extra, 6] = 1
                yield f"shaft@{end}+{extra}", changed
        break


def _branch_trial(job):
    from super_metroid.dev.common import make_search_env

    entry, source, dest, tape = job[:4]
    stop_at_settle = len(job) == 5 and job[4]
    wall, cpu = time.monotonic(), time.process_time()
    _check_inputs(tape)
    env = make_search_env(backend="snes9x")
    try:
        session = _boot(env, entry)
        if session.state.room_id != source or session.state.game_state != 8 or session.state.door_transition:
            raise ValueError(f"wrong or unsettled entry for {source:04X}")
        before = _observe(env)
        restore = _guard_writes(env)
        guard = _guard_loads(session)
        failure = None
        try:
            for action in tape:
                session.step(action, "factory:branch")
                if session.rooms not in ([source], [source, dest]):
                    failure = "detour"
                    break
                if (stop_at_settle and session.state.room_id == dest
                        and session.state.game_state == 8 and not session.state.door_transition):
                    break
            # A shifted crossing can end mid-fade. Only extend a forced transition.
            for _ in range(120):
                if failure or session.state.room_id != dest or session.state.game_state != 11:
                    break
                session.step(tape[-1], "factory:door")
        except RoomDeath:
            failure = "death"
        finally:
            guard()
            restore()
        st = session.state
        if not failure and (st.room_id != dest or st.game_state != 8 or st.door_transition):
            failure = "missed exit" if st.room_id != dest else "unsettled"
        leave = env.em.get_state()
        result = dict(entry=before, exit=_observe(env), frames=session.frame, failure=failure,
                      snapshot=_snapshot_id(leave), rooms=session.rooms,
                      cpu_s=time.process_time() - cpu, wall_s=time.monotonic() - wall)
        return result, leave if not failure else None, np.asarray(session.actions, dtype=np.int8)
    finally:
        env.close()


def _stock_key(edge: dict) -> tuple:
    st = edge["exit"]
    return (st["health"] < 64, st["power_bombs"] < 3, -st["health"],
            -st["power_bombs"], -st["super_missiles"], edge["elapsed"])


def _retain(siblings: list[dict]) -> list[dict]:
    """Keep the bank, speed and stock lines plus a reproducible exploration slot."""
    distinct = {}
    for edge in sorted(siblings, key=lambda e: e["elapsed"]):
        if not edge["failure"]:
            distinct.setdefault(edge["snapshot"], edge)
    if not distinct:
        return []
    choices = list(distinct.values())
    kept = []
    for edge in (next((e for e in choices if e["technique"] == "original"), None),
                 choices[0], min(choices, key=_stock_key)):
        if edge and edge not in kept:
            kept.append(edge)
    rest = [e for e in choices if e not in kept]
    if rest:
        explore = min(rest, key=lambda e: e["snapshot"])
        kept.extend([e for e in rest if e is not explore][:3 - len(kept)])
        kept.append(explore)
    return kept


def _prepare_banks(out: Path, banks: list[str], holdout: list[str], endpoint: int):
    """Freeze roots and buttons before workers start. No held-out tape is a training proposal."""
    from retro_harness.env import write_state_bytes

    if not set(holdout) < set(banks) or not holdout:
        raise ValueError("choose at least one held-out bank and one training bank")
    roots, tapes, seen = {}, {}, set()
    for bank in banks:
        if Path(bank).name != bank or not bank.startswith("prkd_"):
            raise ValueError(f"expected a PRKD scratch bank name, got {bank}")
        folder = SCRATCH_STATE_DIR / bank
        entry = read_state_bytes(folder / "v4_row_113_entry.state")
        family = _snapshot_id(entry)
        if family in seen:
            raise ValueError(f"{bank} duplicates another R113 entry")
        seen.add(family)
        roots[bank] = entry
        tapes[bank] = {}
        for row in range(113, endpoint + 1):
            tape = np.load(folder / f"v4_row_{row:03d}.npy", allow_pickle=False)
            _check_inputs(tape)
            tapes[bank][row] = tape.astype(np.int8)
    out.mkdir(parents=True, exist_ok=False)
    state_dir = SCRATCH_STATE_DIR / "prkd_training" / out.name
    state_dir.mkdir(parents=True, exist_ok=False)
    for bank, entry in roots.items():
        write_state_bytes(state_dir / f"{bank}.state", entry)
    return roots, tapes, state_dir


def _hall_variants(tape: np.ndarray, count: int, seed: int):
    """Change actual running, firing and jumping in Main Hall after the ride."""
    yield "original", tape
    yield from _variants(tape)
    rng = np.random.default_rng(seed)
    active = np.flatnonzero(tape.any(axis=1))
    if not len(active):
        return
    # The long unbroken direction at the start includes the elevator animation.
    changes = np.flatnonzero(np.diff(tape, axis=0).any(axis=1)) + 1
    changes = changes[(changes > 440) & (changes < active[-1])]
    runs = np.flatnonzero((tape[:, 7] == 1) & (np.arange(len(tape)) > 440))
    if not len(changes) or not len(runs):
        return
    for i in range(count):
        buttons = tape.copy()
        for _ in range(int(rng.integers(1, 5))):
            if rng.random() < 0.35:
                # Pump the arm, change the dash or shoot while running right.
                buttons[rng.choice(runs), rng.choice([0, 9, 10])] ^= 1
            else:
                # Shift a chord boundary, keeping the total input budget fixed.
                j = int(rng.choice(changes))
                n = int(rng.integers(1, 7))
                if rng.random() < 0.5 and buttons[j - 1].any():
                    buttons[j:j + n] = buttons[j - 1]
                elif buttons[j].any():
                    buttons[j - n:j] = buttons[j]
        yield f"motion-{i}", buttons


def _seed_entries(out, banks, holdout, endpoint, jobs, profile, count):
    """Freeze bank inputs and materialize distinct natural R112 leaves for independent searches."""
    from retro_harness.env import write_state_bytes

    roots, tapes, folder = _prepare_banks(out, banks, holdout, endpoint)
    (out / "profile.json").write_bytes(profile.read_bytes())
    candidates = {}
    with multiprocessing.get_context("spawn").Pool(jobs) as pool, (out / "hall.jsonl").open("x") as log:
        for bank in banks:
            source = SCRATCH_STATE_DIR / bank
            entry = read_state_bytes(source / "v4_row_112_entry.state")
            write_state_bytes(folder / f"{bank}_112.state", entry)
            tape = np.load(source / "v4_row_112.npy", allow_pickle=False).astype(np.int8)
            np.savez_compressed(out / f"{bank}.npz", **{str(r): t for r, t in tapes[bank].items()}, **{"112": tape})
            variants = {}
            for name, actions in _hall_variants(tape, count, 17):
                variants.setdefault(actions.tobytes(), (name, actions))
            tasks = [(entry, 0xB236, 0xB3A5, actions, True) for _, actions in variants.values()]
            distinct = {}
            for (name, _), (result, leave, played) in zip(variants.values(), pool.imap(_branch_trial, tasks), strict=True):
                st = result["exit"]
                info = dict(bank=bank, variant=name, frames=len(played), rng=st["rng"], health=st["health"],
                            snapshot=result["snapshot"], failure=result["failure"])
                print(json.dumps(info), file=log)
                if name == "original" and result["snapshot"] != _snapshot_id(roots[bank]):
                    raise ValueError(f"R112 did not reproduce {bank}")
                if leave is None:
                    continue
                key = tuple(st[k] for k in ("rng", "health", "pose", "samus_x", "samus_x_sub",
                                             "samus_y", "samus_y_sub", "velocity_x", "velocity_y", "speed_counter"))
                if key in distinct:
                    continue
                pin = result["snapshot"]
                write_state_bytes(folder / f"{pin}.state", leave)
                np.save(out / f"{pin}.npy", played)
                distinct[key] = info
            candidates[bank] = list(distinct.values())
            log.flush()
            print(f"{bank} {len(variants)} attempts, {len(distinct)} distinct R113 starts", flush=True)
    # Round-robin, so short runs still cover the full set of predecessors.
    entries = [group[i] for i in range(max(map(len, candidates.values())))
               for group in candidates.values() if i < len(group)]
    if len({e["snapshot"] for e in entries}) != len(entries):
        raise ValueError("duplicate R113 starts across banks")
    meta = dict(banks=banks, holdout=holdout, endpoint=endpoint, state_dir=str(folder),
                variants=count, entries=entries)
    (out / "entries.json").write_text(json.dumps(meta, indent=2))


def _live_trial(entry, rule):
    """Search with the route skill, then independently check its buttons without loads."""
    from super_metroid.dev.common import make_search_env
    from super_metroid.splice.route_policy import resolve_skill

    play, _ = resolve_skill(rule.target)
    env = make_search_env(backend="snes9x")
    wall, cpu = time.monotonic(), time.process_time()
    try:
        session = _boot(env, entry)
        before = _observe(env)
        restore = _guard_writes(env)
        try:
            play(session)
            failure = None
        except (RuntimeError, TimeoutError) as exc:
            if "forbids RAM writes" in str(exc):
                raise
            failure = f"{type(exc).__name__}: {exc}"
        finally:
            restore()
        actions = np.asarray(session.actions, dtype=np.int8).reshape(-1, 12)
        snapshot = _snapshot_id(env.em.get_state())
        result = dict(entry=before, exit=_observe(env), frames=session.frame, failure=failure,
                      snapshot=snapshot, rooms=session.rooms)
    finally:
        env.close()
    leave = None
    if len(actions):
        _check_inputs(actions)
    if not failure:
        result, leave, actions = _branch_trial((entry, int(rule.from_room, 16), int(rule.to_room, 16), actions))
        if result["snapshot"] != snapshot:
            raise ValueError(f"{rule.rule_id} live search did not replay")
    # Wall includes worker search. CPU here counts only this process, excluding the beam pool.
    result.update(wall_s=time.monotonic() - wall, cpu_s=time.process_time() - cpu)
    return result, leave, actions


def _repair_parents(groups, edges, budget):
    """Try fastest and best stocked stranded prefixes before slower ones."""
    stranded = [p for (_, p), group in groups.items() if all(e["failure"] for e in group)]
    if None in stranded or not stranded:
        return stranded[:budget]
    fast = sorted(stranded, key=lambda i: edges[i]["elapsed"])
    stocked = min(stranded, key=lambda i: _stock_key(edges[i]))
    return list(dict.fromkeys([fast[0], stocked, *fast]))[:budget]


def _search_entry(directory: Path, index: int, jobs: int, repairs: int):
    from retro_harness.env import write_state_bytes

    dataset = json.loads((directory / "entries.json").read_text())
    if not 0 <= index < len(dataset["entries"]):
        raise ValueError(f"index outside 0..{len(dataset['entries']) - 1}")
    start = dataset["entries"][index]
    bank = start["bank"]
    folder = Path(dataset["state_dir"])
    root = read_state_bytes(folder / f"{start['snapshot']}.state")
    if _snapshot_id(root) != start["snapshot"]:
        raise ValueError("wrong saved R113 entry")
    tapes = {}
    for name in dataset["banks"]:
        with np.load(directory / f"{name}.npz", allow_pickle=False) as source:
            tapes[name] = {int(r): source[r] for r in source.files}
    out = directory / f"entry_{index:05d}"
    out.mkdir()
    states = folder / out.name
    states.mkdir()
    write_state_bytes(states / f"{bank}.state", root)
    _expand_branches(out, {bank: root}, tapes, states, dataset["holdout"], dataset["endpoint"],
                     jobs, directory / "profile.json", repairs)
    meta, edges = _load_branches(out)
    _branch_report(out, meta, edges)
    _verify_branches(out, None)
    status = out / "verified.tmp"
    status.write_text(json.dumps(_entry_stats(edges, start), indent=2))
    status.replace(out / "verified.json")


def _entry_stats(edges, start):
    repairs = [e for e in edges if e["technique"] == "live"]
    live_path = set()
    for e in edges:
        if e["technique"] == "live" or e["parent"] in live_path:
            live_path.add(e["id"])
    finishes = [e for e in edges if e["row"] == 121 and not e["failure"]]

    def fastest(group):
        return min((e["elapsed"] for e in group), default=None)

    return dict(**start, attempts=len(edges), settled=sum(not e["failure"] for e in edges),
                searches=len(repairs), repaired=sum(not e["failure"] for e in repairs),
                search_wall_s=sum(e["wall_s"] for e in repairs),
                original=_policy_frames(edges, start["bank"], "original"),
                frozen=fastest(e for e in finishes if e["id"] not in live_path),
                reactive=fastest(e for e in finishes if e["id"] in live_path),
                best_r121=fastest(finishes),
                best_r132=fastest(e for e in edges if e["row"] == 132 and not e["failure"]))


def _collect_branches(out: Path, banks: list[str], holdout: list[str], endpoint: int, jobs: int,
                      profile: Path) -> None:
    roots, tapes, state_dir = _prepare_banks(out, banks, holdout, endpoint)
    _expand_branches(out, roots, tapes, state_dir, holdout, endpoint, jobs, profile, 0)


def _expand_branches(out, roots, tapes, state_dir, holdout, endpoint, jobs, profile, repairs):
    from super_metroid.splice.route_policy import load_policy

    frozen = out / "profile.json"
    frozen.write_bytes(profile.read_bytes())
    rules = {rule.start_row: rule for rule in load_policy(frozen).active_rules()}
    meta = dict(schema=1, endpoint=endpoint, jobs=jobs, repairs=repairs, holdout=holdout, state_dir=str(state_dir),
                roots={bank: _snapshot_id(blob) for bank, blob in roots.items()})
    (out / "manifest.json").write_text(json.dumps(meta, indent=2))
    started = time.monotonic()
    frontier = [(bank, None, entry, 0) for bank, entry in roots.items()]
    edges, inputs = [], {}
    with multiprocessing.get_context("spawn").Pool(jobs) as pool, (out / "attempts.jsonl").open("w") as log:
        for row in range(113, endpoint + 1):
            rule = rules[row]
            if rule.end_row != row:
                raise ValueError(f"R{row} requires a single-room rule")
            tasks, descriptions = [], []
            for bank, parent, entry, elapsed in frontier:
                original = tapes[bank][row]
                donor = edges[parent]["donor"] if parent is not None else bank
                choices = [("original", original)]
                if row == 113 and "prkd_v9_rows" in tapes and "prkd_v9_rows" not in holdout:
                    choices.extend(_shaft_variants(tapes["prkd_v9_rows"][row]))
                if row in FORKS:
                    choices.extend((other, rows[row]) for other, rows in tapes.items()
                                   if other != bank and other not in holdout)
                    choices.extend(_variants(original))
                elif donor != bank and row <= 121:
                    choices.append((donor, tapes[donor][row]))
                unique = set()
                parent_snapshot = _snapshot_id(entry)
                for technique, tape in choices:
                    digest = hashlib.sha256(tape.tobytes()).hexdigest()
                    if digest in unique:
                        continue
                    unique.add(digest)
                    tasks.append((entry, int(rule.from_room, 16), int(rule.to_room, 16), tape))
                    descriptions.append(dict(bank=bank, parent=parent, parent_snapshot=parent_snapshot,
                                             row=row, rule=rule.rule_id, technique=technique,
                                             donor=technique if technique in tapes else donor,
                                             elapsed=elapsed, fallback=False))
            groups = defaultdict(list)
            leaves = {}

            def record(edge, trial):
                result, leave, played = trial
                if len(played):
                    _check_inputs(played)
                edge.update(result, id=len(edges), tape=hashlib.sha256(played.tobytes()).hexdigest())
                inputs[edge["tape"]] = played
                edge["elapsed"] += edge["frames"]
                edges.append(edge)
                groups[edge["bank"], edge["parent"]].append(edge)
                if leave is not None:
                    leaves[edge["id"]] = leave

            for edge, trial in zip(descriptions, pool.imap(_branch_trial, tasks), strict=True):
                record(edge, trial)
            if repairs and row <= 121:
                # Reactive runs have a single root. A failed frozen group retains
                # its attempts even if a skill recovers the very same prefix.
                for parent in _repair_parents(groups, edges, repairs):
                    bank, _, entry, elapsed = next(node for node in frontier if node[1] == parent)
                    original = groups[bank, parent][0]
                    edge = dict(bank=bank, parent=parent, parent_snapshot=original["parent_snapshot"],
                                row=row, rule=rule.rule_id, technique="live", donor=original["donor"],
                                elapsed=elapsed, fallback=True)
                    print(f"R{row} searching from {parent} ({elapsed}f)", flush=True)
                    record(edge, _live_trial(entry, rule))
                    descriptions.append(edge)
                    print(f"R{row} live {edge['failure'] or 'settled'} {edge['frames']}f "
                          f"({edge['wall_s']:.1f}s)", flush=True)
            frontier = []
            for (bank, parent), siblings in groups.items():
                kept = _retain(siblings)
                if row not in FORKS and kept:
                    # Try a donor's successor as a fallback only if the bank could not settle.
                    kept = [min(kept, key=lambda e: e["technique"] != "original")]
                    kept[0]["fallback"] = kept[0]["technique"] != "original"
                for edge in kept:
                    frontier.append((bank, edge["id"], leaves[edge["id"]], edge["elapsed"]))
            # Keep the original, fastest and best stocked Ridley entries per start.
            if row == 121 and endpoint > row:
                finalists = set()
                for bank in roots:
                    group = [edges[i] for b, i, _, _ in frontier if b == bank]
                    if group:
                        finalists.add(min(group, key=lambda e: e["elapsed"])["id"])
                        finalists.add(min(group, key=_stock_key)["id"])
                        finalists.update(e["id"] for e in group if _original_path(edges, e))
                frontier = [node for node in frontier if node[1] in finalists]
            # Identical full snapshots have identical futures under the same
            # continuation policy. Keep the cheapest prefix and link aliases.
            canonical = {}
            for node in sorted(frontier, key=lambda node: (node[3], node[1])):
                bank, i, _, _ = node
                edge = edges[i]
                key = bank, edge["donor"], edge["snapshot"]
                edge["canonical"] = canonical.setdefault(key, node)[1]
            frontier = list(canonical.values())
            expanded = {i for _, i, _, _ in frontier}
            for edge in descriptions:
                edge["expanded"] = row < endpoint and edge["id"] in expanded
                print(json.dumps(edge), file=log)
            log.flush()
            np.savez_compressed(out / "buttons.npz", **inputs)
            print(f"R{row} {len(descriptions)} attempts, {len(leaves)} settled, {len(frontier)} retained "
                  f"({time.monotonic() - started:.1f}s)", flush=True)
            if not frontier:
                break
    meta.update(wall_s=time.monotonic() - started, cpu_s=sum(e["cpu_s"] for e in edges))
    (out / "manifest.json").write_text(json.dumps(meta, indent=2))


def _original_path(edges, edge):
    while edge["technique"] == "original":
        if edge["parent"] is None:
            return True
        edge = edges[edge["parent"]]
    return False


def _load_branches(directory: Path) -> tuple[dict, list[dict]]:
    meta = json.loads((directory / "manifest.json").read_text())
    if "wall_s" not in meta:
        raise ValueError("incomplete rollout batch")
    edges = [json.loads(line) for line in (directory / "attempts.jsonl").read_text().splitlines()]
    for i, edge in enumerate(edges):
        parent = edge["parent"]
        if edge["id"] != i or (parent is not None and not 0 <= parent < i):
            raise ValueError(f"invalid attempt ID or parent at {i}")
        if parent is None:
            expected = meta["roots"][edge["bank"]]
        else:
            prev = edges[parent]
            if prev["bank"] != edge["bank"] or prev["row"] + 1 != edge["row"]:
                raise ValueError(f"broken family at attempt {i}")
            expected = prev["snapshot"]
        if edge["parent_snapshot"] != expected:
            raise ValueError(f"discontinuous branch at attempt {i}")
    return meta, edges


def _outcomes(edges: list[dict], endpoint: int, *, frozen: bool = False) -> dict[int, dict]:
    """Back up observed costs only. Failure means this bounded search failed.

    Never give an unexpanded leaf a negative label. An alias shares only
    the suffix cost with its canonical exit, not the prefix time.
    """
    children = defaultdict(list)
    for edge in edges:
        if not frozen or edge["technique"] != "live":
            children[edge["parent"]].append(edge)
    outcomes = {}

    def visit(i):
        if i in outcomes:
            return outcomes[i]
        edge = edges[i]
        cost, status = None, "unknown"
        if edge["failure"]:
            status = "failed"
        elif edge["row"] == endpoint:
            cost, status = 0, "cleared"
        elif edge.get("canonical", i) != i:
            return visit(edge["canonical"])
        elif edge["expanded"]:
            attempts = children[i]
            if not attempts:
                raise ValueError(f"missing successors for expanded attempt {i}")
            viable = [c for c in attempts if not c["failure"]]
            selected = [c for c in viable if c["expanded"] or "canonical" in c or c["row"] == endpoint]
            suffixes = [(c["frames"], visit(c["id"])) for c in selected]
            costs = [frames + label["remaining"] for frames, label in suffixes if label["status"] == "cleared"]
            if costs:
                cost, status = min(costs), "cleared"
            elif not viable or (suffixes and all(label["status"] == "failed" for _, label in suffixes)):
                status = "failed"
        return dict(status=status, remaining=cost)

    for edge in reversed(edges):
        if edge["row"] <= endpoint:
            outcomes[edge["id"]] = visit(edge["id"])
    return outcomes


def _branch_features(edge: dict) -> dict[str, float]:
    """Only fields available on settling the door. Exclude tape and family identity."""
    st = edge["exit"]
    features = {f"r{row}": float(edge["row"] == row) for row in FORKS}
    features["local_frames"] = edge["frames"]
    for key in ("health", "missiles", "super_missiles", "power_bombs"):
        features["delta_" + key] = st[key] - edge["entry"][key]
    for key in ("health", "reserve_health", "missiles", "super_missiles", "power_bombs",
                "selected_item", "equipped_items", "equipped_beams", "pose", "movement_type",
                "samus_x", "samus_y", "samus_x_sub", "samus_y_sub", "velocity_x", "velocity_y",
                "velocity_x_sub", "velocity_y_sub", "momentum_x", "momentum_x_sub",
                "invincibility_timer", "knockback_timer", "shinespark_timer", "speed_counter",
                "vertical_direction", "enemy0_x", "enemy0_y", "enemy0_hp", "rng"):
        features[key] = st[key]
    return features


def _policy_frames(edges: list[dict], bank: str, policy: str, scores=None, trace=None) -> int | None:
    """Walk one retained branch per fork, counting the actual buttons on that path."""
    parent, total = None, 0
    for row in range(113, 122):
        group = [e for e in edges if e["row"] == row and e["bank"] == bank and e["parent"] == parent]
        if policy == "original":
            options = [e for e in group if e["technique"] == "original" and not e["failure"]]
        else:
            options = [e for e in group if not e["failure"] and
                       (e["expanded"] or "canonical" in e or row == 121)]
        if not options:
            return None
        if row in FORKS and policy == "stock":
            choice = min(options, key=_stock_key)
        elif row in FORKS and policy == "ranker":
            choice = min(options, key=lambda e: round(scores[e["id"]], 2))
        else:
            choice = min(options, key=lambda e: e["frames"])
        if trace is not None:
            trace.append(choice["id"])
        total += choice["frames"]
        parent = choice.get("canonical", choice["id"])
    return total


def _branch_report(directory: Path, meta: dict, edges: list[dict]) -> dict:
    outcomes = {r: _outcomes(edges, r) for r in {121, meta["endpoint"]}}
    frozen = _outcomes(edges, 121, frozen=True) if meta.get("repairs") else {}
    with (directory / "labels.jsonl").open("w") as handle:
        for edge in edges:
            i = edge["id"]
            labels = {f"r{r}": table[i] for r, table in outcomes.items() if i in table}
            if i in frozen:
                labels["frozen_r121"] = frozen[i]
            print(json.dumps(dict(id=i, **labels)), file=handle)
    report = {}
    for bank in meta["roots"]:
        stats = {policy: _policy_frames(edges, bank, policy) for policy in ("original", "greedy", "stock")}
        for r in outcomes:
            finishes = [e["elapsed"] for e in edges if e["bank"] == bank and e["row"] == r and not e["failure"]]
            stats[f"best_r{r}"] = min(finishes, default=None)
        report[bank] = stats
    (directory / "baseline.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return outcomes[121]


def _ranker(input_size: int):
    from torch import nn

    return nn.Sequential(nn.Linear(input_size, 24), nn.ReLU(), nn.Linear(24, 12),
                         nn.ReLU(), nn.Linear(12, 2))


def _training_corpus(directory):
    """Combine only finished searches. A predecessor and all of its variants stay on one side."""
    if not (directory / "entries.json").is_file():
        meta, edges = _load_branches(directory)
        labels = _branch_report(directory, meta, edges)
        return meta, edges, labels, hashlib.sha256((directory / "attempts.jsonl").read_bytes()).hexdigest()

    index = json.loads((directory / "entries.json").read_text())
    meta = dict(roots={}, holdout=[], searches={})
    edges, labels, splits = [], {}, {}
    digest = hashlib.sha256()
    offset = 0
    for done in sorted(directory.glob("entry_*/verified.json")):
        shard = done.parent
        start = index["entries"][int(shard.name.split("_")[1])]
        bank = start["bank"]
        key = f"{shard.name}_{bank}"
        part, attempts = _load_branches(shard)
        if (part["roots"] != {bank: start["snapshot"]} or part["holdout"] != index["holdout"]
                or any(e["bank"] != bank for e in attempts)):
            raise ValueError(f"inconsistent entry or split at {key}")
        meta["roots"][key] = start["snapshot"]
        meta["searches"][key] = dict(json.loads(done.read_text()), id_offset=offset)
        held = bank in index["holdout"]
        if held:
            meta["holdout"].append(key)
        outcomes = _outcomes(attempts, 121)
        digest.update((shard / "attempts.jsonl").read_bytes())
        for e in attempts:
            if e["row"] > 121 or e["failure"]:
                continue
            if splits.setdefault(e["snapshot"], held) != held:
                raise ValueError("shared snapshots across splits")
            if not e["expanded"] and "canonical" not in e and e["row"] != 121:
                continue
            labels[e["id"] + offset] = outcomes[e["id"]]
            e["bank"] = key
            for field in ("id", "parent", "canonical"):
                if e.get(field) is not None:
                    e[field] += offset
            edges.append(e)
        offset += len(attempts)
    return meta, edges, labels, digest.hexdigest()


def _train_ranker(directory: Path, checkpoint: Path) -> None:
    """Compare policies offline on the same retained options in one batch or verified shards."""
    import torch
    from torch.nn import functional as F

    if checkpoint.exists() or checkpoint.with_suffix(".json").exists():
        raise ValueError("choose a new model and report path")
    meta, edges, labels, digest = _training_corpus(directory)
    rows = [e for e in edges if e["row"] in FORKS and e["expanded"]
            and labels[e["id"]]["status"] != "unknown"]
    train = [e for e in rows if e["bank"] not in meta["holdout"]]
    test = [e for e in rows if e["bank"] in meta["holdout"]]
    if not train or not test:
        raise ValueError("need measured training and held-out continuations")
    train_ids = {e[field] for e in train for field in ("parent_snapshot", "snapshot")}
    if any(e[field] in train_ids for e in test for field in ("parent_snapshot", "snapshot")):
        raise ValueError("shared snapshots across splits")

    torch.set_num_threads(1)
    torch.manual_seed(17)
    feature_names = list(_branch_features(train[0]))

    x = torch.tensor([list(_branch_features(e).values()) for e in train], dtype=torch.float32)
    mean, scale = x.mean(0), x.std(0, unbiased=False).clamp_min(1)
    x = ((x - mean) / scale).clamp(-5, 5)
    remaining = [labels[e["id"]]["remaining"] for e in train]
    clears = torch.tensor([cost is not None for cost in remaining])
    if clears.all() or not clears.any():
        raise ValueError("need both successful and unsuccessful continuations")
    centers = {}
    for row in FORKS:
        costs = [cost for e, cost in zip(train, remaining) if e["row"] == row and cost is not None]
        if not costs:
            raise ValueError(f"no successful training suffix at R{row}")
        centers[row] = float(np.mean(costs))
    # Center separately by horizon. Failed and untried exits have no time target.
    target = torch.tensor([((cost or 0) - centers[e["row"]]) / 600 for e, cost in zip(train, remaining)])
    model = _ranker(len(feature_names))
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.005)
    for _ in range(120):
        logits, times = model(x).unbind(1)
        loss = (F.binary_cross_entropy_with_logits(logits, clears.float())
                + F.smooth_l1_loss(times[clears], target[clears]))
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()

    # Rank by expected cost, charging one full training window for a failed attempt.
    penalty = max(e["elapsed"] for e in edges if e["row"] == 121 and e["bank"] not in meta["holdout"])
    data = dict(state_dict=model.state_dict(), features=feature_names, mean=mean, scale=scale,
                centers=centers, time_scale=600, failure_cost=penalty, endpoint=121,
                train_banks=sorted(set(meta["roots"]) - set(meta["holdout"])), holdout=meta["holdout"],
                corpus_sha256=digest)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint.open("xb") as output:
        torch.save(data, output)
    data = torch.load(checkpoint, map_location="cpu", weights_only=True)
    predictions = _predict(data, test)
    scores = {e["id"]: p["score"] for e, p in zip(test, predictions)}
    aliases = [e for e in edges if e["bank"] in meta["holdout"] and e["row"] in FORKS
               and e.get("canonical", e["id"]) != e["id"]]
    if aliases:
        scores.update({e["id"]: p["score"] for e, p in zip(aliases, _predict(data, aliases))})
    paths = {bank: [] for bank in meta["holdout"]}
    results = {bank: _policy_frames(edges, bank, "ranker", scores, paths[bank]) for bank in paths}
    report = dict(train=len(train), train_clears=int(clears.sum()), test=len(test),
                  test_clears=sum(labels[e["id"]]["status"] == "cleared" for e in test),
                  held_out=results, chosen_attempts=paths)
    errors = [abs(p["remaining"] - labels[e["id"]]["remaining"]) for e, p in zip(test, predictions)
              if labels[e["id"]]["status"] == "cleared"]
    report["time_mae_clears"] = float(np.mean(errors)) if errors else None
    report["brier"] = float(np.mean([(p["clear"] - (labels[e["id"]]["status"] == "cleared")) ** 2
                                     for e, p in zip(test, predictions)]))
    if "searches" in meta:
        report["searches"] = meta["searches"]
        report["baselines"] = {name: {policy: _policy_frames(edges, name, policy)
                                      for policy in ("original", "greedy", "stock")} for name in paths}
        for name, path in paths.items():
            report["chosen_attempts"][name] = [i - meta["searches"][name]["id_offset"] for i in path]
    checkpoint.with_suffix(".json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "searches"}, indent=2))


def _predict(data: dict, options: list[dict]) -> list[dict]:
    """Score sibling exits without access to their continuations."""
    import torch

    model = _ranker(len(data["features"]))
    model.load_state_dict(data["state_dict"])
    model.eval()
    values = [_branch_features(edge) for edge in options]
    x = torch.tensor([[v[key] for key in data["features"]] for v in values], dtype=torch.float32)
    with torch.no_grad():
        logits, times = model(((x - data["mean"]) / data["scale"]).clamp(-5, 5)).unbind(1)
    output = []
    for edge, prob, time_delta in zip(options, logits.sigmoid().tolist(), times.tolist()):
        remaining = max(0, data["centers"][edge["row"]] + time_delta * data["time_scale"])
        score = edge["frames"] + prob * remaining + (1 - prob) * data["failure_cost"]
        output.append(dict(clear=prob, remaining=remaining, score=score))
    return output


def _verify_branches(directory: Path, banks: list[str] | None) -> None:
    """Independently replay fastest observed windows on stable-retro with no intermediate loads."""
    meta, edges = _load_branches(directory)
    env = make_dev_env(backend="snes9x")
    try:
        with np.load(directory / "buttons.npz", allow_pickle=False) as inputs:
            for bank in banks or meta["roots"]:
                entry = read_state_bytes(Path(meta["state_dir"]) / f"{bank}.state")
                if _snapshot_id(entry) != meta["roots"][bank]:
                    raise ValueError(f"wrong saved entry for {bank}")
                prefix = np.empty((0, 12), dtype=np.int8)
                if (directory.parent / "entries.json").exists() and directory.name.startswith("entry_"):
                    # Prove the natural predecessor as well, including on starts with no R121 finish.
                    folder = Path(meta["state_dir"]).parent
                    entry = read_state_bytes(folder / f"{bank}_112.state")
                    prefix = np.load(directory.parent / f"{meta['roots'][bank]}.npy", allow_pickle=False)
                    _check_inputs(prefix)
                    _replay(env, entry, 0, prefix)
                    if _snapshot_id(env.em.get_state()) != meta["roots"][bank]:
                        raise ValueError(f"{bank} R112 replay mismatch")
                for row in sorted({121, meta["endpoint"]}):
                    best = min((e for e in edges if e["bank"] == bank and e["row"] == row and not e["failure"]),
                               key=lambda e: e["elapsed"], default=None)
                    if best is None:
                        print(f"{bank} R{row} no clear")
                        continue
                    path, edge = [], best
                    while edge is not None:
                        tape = inputs[edge["tape"]]
                        if hashlib.sha256(tape.tobytes()).hexdigest() != edge["tape"]:
                            raise ValueError(f"corrupt buttons for attempt {edge['id']}")
                        tape = tape[:edge["frames"]]
                        _check_inputs(tape)
                        path.append(tape)
                        edge = edges[edge["parent"]] if edge["parent"] is not None else None
                    actions = np.concatenate([prefix, *path[::-1]])
                    replay, _, _ = _replay(env, entry, 0, actions)
                    if replay.frame - len(prefix) != best["elapsed"] or _snapshot_id(env.em.get_state()) != best["snapshot"]:
                        raise ValueError(f"{bank} R{row} replay mismatch")
                    print(f"{bank} R{row} verified {replay.frame - len(prefix)}f (attempt {best['id']})", flush=True)
    finally:
        env.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selectors = parser.add_mutually_exclusive_group(required=True)
    selectors.add_argument("--rows", metavar="N-M", help="Inclusive route row range")
    selectors.add_argument("--top", type=int, metavar="K", help="Top K TAS-matched movement rows by WR #2 gap")
    selectors.add_argument("--auto-slices", action="store_true", help="Use the row-specific slices in prkd_auto")
    selectors.add_argument("--verify-summary", type=Path, help="Replay and check the winners in a factory summary")
    selectors.add_argument("--search-entry", type=Path, metavar="DIR", help="Search and verify one seeded R113 start")
    parser.add_argument("--index", type=int, help="Zero-based position in entries.json")
    parser.add_argument("--repairs", type=int, default=2, help="Live searches per stranded row through R121")
    selectors.add_argument("--seed-entries", type=Path, metavar="NEW_DIR", help="Collect natural Main Hall leaves")
    parser.add_argument("--variants", type=int, default=256, help="Randomized R112 proposals per bank")
    selectors.add_argument("--collect-branches", type=Path, metavar="NEW_DIR")
    selectors.add_argument("--branch-report", type=Path, metavar="DIR")
    selectors.add_argument("--train-ranker", type=Path, metavar="DIR")
    selectors.add_argument("--verify-branches", type=Path, metavar="DIR")
    parser.add_argument("--checkpoint", type=Path, help="New .pt file for the offline R121 ranker")
    parser.add_argument("--banks", nargs="+", help="PRKD scratch bank names, including the held-out starts")
    parser.add_argument("--holdout", nargs="+", help="Banks reserved before generating proposals")
    parser.add_argument("--through", choices=(121, 132), type=int, default=132)
    parser.add_argument("--profile", type=Path, default=PRKD_PROFILE)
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
        if args.verify_branches:
            _verify_branches(args.verify_branches, args.banks)
            return 0
        if args.train_ranker:
            if not args.checkpoint or args.checkpoint.suffix != ".pt":
                parser.error("--train-ranker needs a new --checkpoint FILE.pt")
            _train_ranker(args.train_ranker, args.checkpoint)
            return 0
        if args.branch_report:
            _branch_report(args.branch_report, *_load_branches(args.branch_report))
            return 0
        if args.search_entry:
            if args.index is None or args.index < 0 or args.repairs < 0:
                parser.error("search needs nonnegative --index and --repairs")
            os.environ["RETRO_SM_MAX_JOBS"] = str(args.jobs)
            _search_entry(args.search_entry, args.index, args.jobs, args.repairs)
            return 0
        if args.seed_entries:
            if not args.banks or not args.holdout or args.variants < 1:
                parser.error("entry generation needs --banks, --holdout and positive --variants")
            _seed_entries(args.seed_entries, args.banks, args.holdout, args.through, args.jobs, args.profile, args.variants)
            return 0
        if args.collect_branches:
            if not args.banks or not args.holdout:
                parser.error("branch collection requires --banks and --holdout")
            _collect_branches(args.collect_branches, args.banks, args.holdout, args.through, args.jobs, args.profile)
            return 0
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
