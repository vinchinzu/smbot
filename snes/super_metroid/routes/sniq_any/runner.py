"""Iterative Clean chain runner and entry-offset sweep harness for Sniq Any% (#3653M).

Runs rules from ``policies/route_profiles/sniq_any_v1.json`` from a saved row
entry state, verifying zero RAM writes, exact ``sniq_any_route.json`` exit
loadout & door pointers, banking each verified leave in ``scratch/sniq_any_v1/``,
and reporting per-row splits against Sniq's #3653M TAS WR.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from retro_harness.actions import idle_action
from retro_harness.env import read_state_bytes, write_state_bytes
from super_metroid.dev.common import make_dev_env
from super_metroid.ram import SuperMetroidState, parse_env_state
from super_metroid.routes.leg_plan import check_leg_leave
from super_metroid.routes.sniq_any import PROFILE_PATH, ROUTE_PLAN_PATH, SCRATCH_DIR
from super_metroid.splice.assemble import _guard_writes
from super_metroid.splice.route_policy import load_policy, resolve_skill


class _LiveSession:
    """Minimal read-only ControllerSession capturing every committed SNES-12 action."""

    def __init__(self, env: Any) -> None:
        self.env = env
        self.frame = 0
        self.actions: list[np.ndarray] = []
        env.data.update_ram()
        self.state: SuperMetroidState = parse_env_state(env, mode="nav")

    def step(self, action: np.ndarray, reason: str) -> SuperMetroidState:
        row = np.asarray(action, dtype=np.int8).copy()
        self.env.em.set_button_mask(row, 0)
        self.env.em.step()
        self.env.data.update_ram()
        self.actions.append(row)
        self.frame += 1
        self.state = parse_env_state(self.env, mode="nav")
        return self.state


def row_state_path(row: int, scratch_dir: Path = SCRATCH_DIR) -> Path:
    return scratch_dir / f"row{row:03d}_leave.state"


def row_actions_path(row: int, scratch_dir: Path = SCRATCH_DIR) -> Path:
    return scratch_dir / f"row{row:03d}_actions.npy"


def bank_row_from_tape(
    tape_npz: Path,
    tape_json: Path,
    row: int,
    *,
    scratch_dir: Path = SCRATCH_DIR,
) -> Path:
    """Replay a verified power-on tape up to ``row`` and bank its settled leave state."""
    report = json.loads(tape_json.read_text(encoding="utf-8"))
    tape = np.load(tape_npz)["actions"]
    end_frame = sum(int(r["frames"]) for r in report["rows"] if int(r["row"]) <= row)
    env = make_dev_env(backend="snes9x")
    try:
        env.reset()
        for act in tape[:end_frame]:
            env.em.set_button_mask(act, 0)
            env.em.step()
        env.data.update_ram()
        st = parse_env_state(env, mode="nav")
        out = row_state_path(row, scratch_dir)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_state_bytes(out, env.em.get_state())
        print(
            f"[bank] row {row:03d} leave @ f={end_frame} room=0x{st.room_id:04X} "
            f"xy=({st.samus_x},{st.samus_y}) E={st.health}/{st.max_health} "
            f"M={st.missiles}/{st.max_missiles} S={st.super_missiles}/{st.max_super_missiles} "
            f"PB={st.power_bombs}/{st.max_power_bombs} R={st.reserve_health}/{st.max_reserve_health} "
            f"-> {out}",
            flush=True,
        )
        return out
    finally:
        env.close()


def _plan_rows() -> dict[int, dict[str, Any]]:
    plan = json.loads(ROUTE_PLAN_PATH.read_text(encoding="utf-8"))
    legs = plan["legs"]
    out: dict[int, dict[str, Any]] = {}
    for idx, leg in enumerate(legs):
        row = idx + 1
        nxt = legs[row] if row < len(legs) else None
        out[row] = {
            "row": row,
            "from_room": leg["from_room"],
            "to_room": leg["to_room"],
            "from_name": leg["from_name"],
            "ref_frames": int(leg["reference_frames"][1]) - int(leg["reference_frames"][0]),
            "door_on_exit": leg.get("door_on_exit"),
            "loadout_on_exit": nxt["loadout_on_entry"] if nxt else plan["final_loadout"],
        }
    return out


def _assert_legal_actions(actions: np.ndarray, row: int) -> None:
    if len(actions) == 0:
        raise RuntimeError(f"row {row}: skill emitted zero frames")
    lr = int(np.sum((actions[:, 6] == 1) & (actions[:, 7] == 1)))
    ud = int(np.sum((actions[:, 4] == 1) & (actions[:, 5] == 1)))
    if lr or ud:
        raise RuntimeError(f"row {row}: illegal opposing D-pad frames (L+R={lr}, U+D={ud})")


def run_chain(
    start_row: int,
    end_row: int,
    *,
    policy_path: Path = PROFILE_PATH,
    scratch_dir: Path = SCRATCH_DIR,
) -> list[dict[str, Any]]:
    """Run skills for ``[start_row, end_row]`` starting from ``row{start_row-1}_leave.state``."""
    policy = load_policy(policy_path)
    rules_by_row = {r.start_row: r for r in policy.rules if r.enabled and r.start_row == r.end_row}
    meta_by_row = _plan_rows()

    entry_path = row_state_path(start_row - 1, scratch_dir)
    if not entry_path.is_file():
        raise FileNotFoundError(f"Missing predecessor leave state: {entry_path}")

    env = make_dev_env(backend="snes9x")
    results: list[dict[str, Any]] = []
    try:
        env.reset()
        env.em.set_state(read_state_bytes(entry_path))
        env.data.update_ram()
        for row in range(start_row, end_row + 1):
            rule = rules_by_row.get(row)
            if rule is None:
                raise KeyError(f"No enabled single-row rule for row {row} in {policy_path.name}")
            meta = meta_by_row[row]
            skill, _ = resolve_skill(rule.target)
            entry_blob = env.em.get_state()
            t0 = time.perf_counter()
            writes = [0]
            undo = _guard_writes(env, writes)
            try:
                session = _LiveSession(env)
                skill(session)
            finally:
                undo()
            elapsed = time.perf_counter() - t0
            if writes[0]:
                raise RuntimeError(f"row {row}: non-zero RAM writes ({writes[0]})")
            actions = np.stack(session.actions).astype(np.int8)
            _assert_legal_actions(actions, row)

            # Bit-exact loadless replay check on the same stock snes9x core
            env.em.set_state(entry_blob)
            for act in actions:
                env.em.set_button_mask(act, 0)
                env.em.step()
            env.data.update_ram()
            st = parse_env_state(env, mode="nav")
            want_room = int(meta["to_room"], 16)
            if st.room_id != want_room or st.game_state != 8 or st.door_transition:
                raise RuntimeError(
                    f"row {row}: bad leave room=0x{st.room_id:04X} gs={st.game_state} "
                    f"door_tr={st.door_transition}, expected 0x{want_room:04X} settled"
                )
            errs = check_leg_leave(meta, st)
            if errs:
                raise RuntimeError(f"row {row}: leave contract failed: {'; '.join(errs)}")

            leave_blob = env.em.get_state()
            scratch_dir.mkdir(parents=True, exist_ok=True)
            write_state_bytes(row_state_path(row, scratch_dir), leave_blob)
            np.save(row_actions_path(row, scratch_dir), actions)

            ref_f = meta["ref_frames"]
            delta = len(actions) - ref_f
            rec = {
                "row": row,
                "rule_id": rule.rule_id,
                "from_room": meta["from_room"],
                "to_room": meta["to_room"],
                "frames": int(len(actions)),
                "ref_frames": ref_f,
                "delta": int(delta),
                "elapsed_s": round(elapsed, 2),
                "energy": int(st.health),
                "max_energy": int(st.max_health),
                "missiles": int(st.missiles),
                "supers": int(st.super_missiles),
                "power_bombs": int(st.power_bombs),
                "reserve": int(st.max_reserve_health),
                "xy": [int(st.samus_x), int(st.samus_y)],
                "pose": int(st.pose),
            }
            results.append(rec)
            print(
                f"[PASS] R{row:03d} {rule.rule_id:32s} {len(actions):4d}f (ref {ref_f:4d}f, {delta:+4d}f) "
                f"E={st.health:3d}/{st.max_health} M={st.missiles}/{st.max_missiles} "
                f"S={st.super_missiles}/{st.max_super_missiles} PB={st.power_bombs}/{st.max_power_bombs} "
                f"R={st.max_reserve_health} xy=({st.samus_x},{st.samus_y}) [{elapsed:.1f}s]",
                flush=True,
            )
    finally:
        env.close()
    return results


def sweep_row(
    row: int,
    offsets: Sequence[int] = (0, 3, 7, 13),
    *,
    policy_path: Path = PROFILE_PATH,
    scratch_dir: Path = SCRATCH_DIR,
) -> list[dict[str, Any]]:
    """Test a single row skill across entry idle offsets (default 0/3/7/13)."""
    policy = load_policy(policy_path)
    rule = next(r for r in policy.rules if r.enabled and r.start_row == row and r.end_row == row)
    meta = _plan_rows()[row]
    skill, _ = resolve_skill(rule.target)
    base_blob = read_state_bytes(row_state_path(row - 1, scratch_dir))
    want_room = int(meta["to_room"], 16)

    env = make_dev_env(backend="snes9x")
    out: list[dict[str, Any]] = []
    idle = idle_action()
    try:
        env.reset()
        for offset in offsets:
            env.em.set_state(base_blob)
            for _ in range(offset):
                env.em.set_button_mask(idle, 0)
                env.em.step()
            env.data.update_ram()
            t0 = time.perf_counter()
            writes = [0]
            undo = _guard_writes(env, writes)
            ok = False
            frames = 0
            err = ""
            try:
                session = _LiveSession(env)
                skill(session)
                actions = np.stack(session.actions).astype(np.int8)
                _assert_legal_actions(actions, row)
                frames = int(len(actions))
                st = session.state
                errs = check_leg_leave(meta, st)
                if writes[0]:
                    errs.append(f"writes={writes[0]}")
                if st.room_id != want_room or st.game_state != 8 or st.door_transition:
                    errs.append(f"bad leave 0x{st.room_id:04X} gs={st.game_state}")
                if errs:
                    err = "; ".join(errs)
                else:
                    ok = True
            except Exception as exc:
                err = str(exc)
            finally:
                undo()
            dt = time.perf_counter() - t0
            rec = {"row": row, "rule_id": rule.rule_id, "offset": offset, "ok": ok, "frames": frames, "elapsed_s": round(dt, 2), "error": err}
            out.append(rec)
            status = "PASS" if ok else "FAIL"
            print(f"[SWEEP {status}] R{row:03d} {rule.rule_id} offset={offset:2d}f -> {frames:4d}f ({dt:.1f}s) {err}", flush=True)
    finally:
        env.close()
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bank = sub.add_parser("bank", help="Bank a row leave state from a verified power-on tape")
    p_bank.add_argument("--stem", type=Path, required=True)
    p_bank.add_argument("--row", type=int, required=True)

    p_chain = sub.add_parser("chain", help="Chain live skills across [start_row, end_row]")
    p_chain.add_argument("--start", type=int, required=True)
    p_chain.add_argument("--end", type=int, required=True)

    p_sweep = sub.add_parser("sweep", help="Run entry-offset sweep on one or more rows")
    p_sweep.add_argument("--rows", type=int, nargs="+", required=True)
    p_sweep.add_argument("--offsets", type=int, nargs="+", default=[0, 3, 7, 13])

    args = parser.parse_args(argv)
    if args.cmd == "bank":
        bank_row_from_tape(args.stem.with_suffix(".npz"), args.stem.with_suffix(".json"), args.row)
    elif args.cmd == "chain":
        run_chain(args.start, args.end)
    elif args.cmd == "sweep":
        for row in args.rows:
            sweep_row(row, args.offsets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
