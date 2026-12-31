"""Clean chain runner, power-on builder, and RBO/HELL auditor for Super Norfair RBO.

Runs rules from ``policies/route_profiles/super_norfair_rbo_v1.json`` on the
``SuperMetroid-SuperNorfair-Snes`` integration, banking each verified leave
state in ``scratch/super_norfair_rbo_v1/`` and verifying:
- Zero RAM writes (``_guard_writes``)
- Zero console-illegal opposing D-pad frames (L+R, U+D)
- ``HEAT: HELL`` preset intact (``$09EC == 7``) on every row after boot
- Strict RBO boss order (Ridley -> Draygon -> Phantoon -> Kraid) on every row
- Bit-exact loadless replay per row and from power-on (``build``)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from retro_harness.actions import idle_action
from retro_harness.env import read_state_bytes, write_state_bytes
from super_metroid.combat.escape import play_credits_tail
from super_metroid.dev.common import endpoint_digest
from super_metroid.paths import SUPER_NORFAIR_ROM
from super_metroid.ram import (
    ADDR_EVENT_FLAGS,
    ADDR_GAME_STATE,
    EVENT_MOTHER_BRAIN_DEFEATED,
    GameplayPhase,
    SuperMetroidState,
    credits_complete,
    parse_env_state,
    phase_for_game_state,
    read_bank7e_wram,
    read_wram_u16,
)
from super_metroid.routes.leg_plan import check_leg_leave
from super_metroid.routes.super_norfair_rbo import (
    PROFILE_PATH,
    RBO_BOSS_ORDER,
    RECORDING_DIR,
    ROUTE_PLAN_PATH,
    SCRATCH_DIR,
    make_super_norfair_env,
)
from super_metroid.routes.super_norfair_rbo.boot import (
    HEAT_PRESET_HELL,
    read_heat_preset,
)
from super_metroid.splice.assemble import _guard_writes
from super_metroid.splice.route_policy import load_policy, resolve_skill

# Area boss bit flags in bank $7E ($7E:D828..$7E:D82F):
# bit 0 = main area boss (1=Kraid in Brinstar, 2=Ridley in Norfair,
# 3=Phantoon in Wrecked Ship, 4=Draygon in Maridia).
_BOSS_AREA_OFFSETS: dict[str, int] = {
    "kraid": 0xD829,     # Brinstar (area 1) bit 0
    "ridley": 0xD82A,    # Norfair (area 2) bit 0
    "phantoon": 0xD82B,  # Wrecked Ship (area 3) bit 0
    "draygon": 0xD82C,   # Maridia (area 4) bit 0
}
# Mother Brain defeat / Zebes escape event 0x0E in bank $7E ($7E:D821 bit 6).
_MB_EVENT_ADDR = ADDR_EVENT_FLAGS + (EVENT_MOTHER_BRAIN_DEFEATED >> 3)
_MB_EVENT_MASK = 1 << (EVENT_MOTHER_BRAIN_DEFEATED & 7)
_DEATH_CHECK_STRIDE = 16


class _LiveSession:
    """Minimal read-only ControllerSession capturing every committed SNES-12 action."""

    def __init__(self, env: Any) -> None:
        self.env = env
        self.frame = 0
        self.actions: list[np.ndarray] = []
        env.data.update_ram()
        self.state: SuperMetroidState = parse_env_state(env, mode="nav")

    def step(self, action: np.ndarray, reason: str = "") -> SuperMetroidState:
        row = np.asarray(action, dtype=np.int8).copy()
        self.env.em.set_button_mask(row, 0)
        self.env.em.step()
        self.env.data.update_ram()
        self.actions.append(row)
        self.frame += 1
        self.state = parse_env_state(self.env, mode="nav")
        return self.state


def read_boss_flags(env: Any) -> dict[str, bool]:
    """Read the 4 major boss defeat flags from high WRAM ($7E:D829..$7E:D82C)."""
    wram = read_bank7e_wram(env)
    return {
        name: bool(wram[addr] & 0x01)
        for name, addr in _BOSS_AREA_OFFSETS.items()
    }


def mother_brain_defeated(env: Any) -> bool:
    """Return True when Mother Brain defeat event 0x0E ($7E:D821 & 0x40) is set."""
    wram = read_bank7e_wram(env)
    return bool(wram[_MB_EVENT_ADDR] & _MB_EVENT_MASK)


def check_rbo_boss_order(bosses: dict[str, bool]) -> list[str]:
    """Return any RBO boss-order violations (must defeat Ridley->Draygon->Phantoon->Kraid)."""
    errs: list[str] = []
    if bosses["draygon"] and not bosses["ridley"]:
        errs.append("RBO violation: Draygon defeated before Ridley")
    if bosses["phantoon"] and (not bosses["ridley"] or not bosses["draygon"]):
        errs.append("RBO violation: Phantoon defeated before Ridley/Draygon")
    if bosses["kraid"] and (not bosses["ridley"] or not bosses["draygon"] or not bosses["phantoon"]):
        errs.append("RBO violation: Kraid defeated before Ridley/Draygon/Phantoon")
    return errs


def row_state_path(row: int, scratch_dir: Path = SCRATCH_DIR) -> Path:
    return scratch_dir / f"row{row:03d}_leave.state"


def row_actions_path(row: int, scratch_dir: Path = SCRATCH_DIR) -> Path:
    return scratch_dir / f"row{row:03d}_actions.npy"


def _plan_rows(plan_path: Path = ROUTE_PLAN_PATH) -> dict[int, dict[str, Any]]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    legs = plan["legs"]
    out: dict[int, dict[str, Any]] = {}
    for leg in legs:
        row = int(leg["row"])
        out[row] = leg
    return out


def _assert_legal_actions(actions: np.ndarray, row: int) -> None:
    if len(actions) == 0:
        raise RuntimeError(f"row {row}: skill emitted zero frames")
    lr = int(np.sum((actions[:, 6] == 1) & (actions[:, 7] == 1)))
    ud = int(np.sum((actions[:, 4] == 1) & (actions[:, 5] == 1)))
    if lr or ud:
        raise RuntimeError(f"row {row}: illegal opposing D-pad frames (L+R={lr}, U+D={ud})")


def _replay_actions_checked(
    env: Any,
    actions: np.ndarray,
    *,
    row: int,
    frame_offset: int = 0,
    death_check_stride: int = _DEATH_CHECK_STRIDE,
) -> None:
    """Step ``actions`` on ``env`` while rejecting any death/game-over game state."""
    last_idx = len(actions) - 1
    for idx, act in enumerate(actions):
        env.em.set_button_mask(act, 0)
        env.em.step()
        if idx == last_idx or (idx % death_check_stride) == 0:
            env.data.update_ram()
            gs = read_wram_u16(env, ADDR_GAME_STATE)
            if phase_for_game_state(gs) is GameplayPhase.DEATH_OR_GAME_OVER:
                raise RuntimeError(
                    f"replay hit death/game-over state (gs={gs}) at row {row} frame {frame_offset + idx + 1}"
                )


def _check_leg_contract(meta: dict[str, Any], st: SuperMetroidState, env: Any) -> list[str]:
    errs: list[str] = []
    goal_phase = meta.get("goal_phase")
    to_room_raw = meta.get("to_room")
    want_room = int(to_room_raw if to_room_raw is not None else meta["from_room"], 16)
    is_ending = goal_phase == GameplayPhase.ENDING_OR_CREDITS.value
    if is_ending:
        if st.room_id != want_room or st.phase is not GameplayPhase.ENDING_OR_CREDITS:
            errs.append(
                f"bad ending leave room=0x{st.room_id:04X} gs={st.game_state} "
                f"phase={st.phase.value}, expected 0x{want_room:04X} ending_or_credits"
            )
    elif st.room_id != want_room or st.game_state != 8 or st.door_transition:
        errs.append(
            f"bad leave room=0x{st.room_id:04X} gs={st.game_state} "
            f"door_tr={st.door_transition}, expected 0x{want_room:04X} settled"
        )
    if read_heat_preset(env) != HEAT_PRESET_HELL:
        errs.append(f"HEAT preset $09EC={read_heat_preset(env)}, expected {HEAT_PRESET_HELL} (HELL)")
    if st.health <= 0:
        errs.append(f"Samus died (E={st.health})")
    bosses = read_boss_flags(env)
    errs.extend(check_rbo_boss_order(bosses))
    if is_ending:
        missing = [name for name in RBO_BOSS_ORDER if not bosses.get(name)]
        if missing:
            errs.append(f"ending missing RBO bosses: {', '.join(missing)}")
        if not mother_brain_defeated(env):
            errs.append("ending missing Mother Brain defeat event 0x0E ($D821 & 0x40)")
    if meta.get("loadout_on_exit") or meta.get("door_on_exit"):
        errs.extend(check_leg_leave(meta, st))
    req_items = meta.get("require_items_mask")
    if req_items is not None:
        mask = int(req_items, 16) if isinstance(req_items, str) else int(req_items)
        if (st.collected_items & mask) != mask:
            errs.append(f"items 0x{st.collected_items:04X} missing 0x{mask:04X}")
    req_beams = meta.get("require_beams_mask")
    if req_beams is not None:
        mask = int(req_beams, 16) if isinstance(req_beams, str) else int(req_beams)
        if (st.collected_beams & mask) != mask:
            errs.append(f"beams 0x{st.collected_beams:04X} missing 0x{mask:04X}")
    for field, attr in (
        ("min_max_health", "max_health"),
        ("min_max_missiles", "max_missiles"),
        ("min_max_supers", "max_super_missiles"),
        ("min_max_power_bombs", "max_power_bombs"),
        ("min_max_reserve", "max_reserve_health"),
    ):
        want = meta.get(field)
        if want is not None and getattr(st, attr) < int(want):
            errs.append(f"{attr}={getattr(st, attr)} < {want}")
    return errs


def run_chain(
    start_row: int,
    end_row: int,
    *,
    policy_path: Path = PROFILE_PATH,
    plan_path: Path = ROUTE_PLAN_PATH,
    scratch_dir: Path = SCRATCH_DIR,
) -> list[dict[str, Any]]:
    """Run skills for ``[start_row, end_row]`` (row 0 = power-on HELL boot)."""
    policy = load_policy(policy_path)
    rules_by_row = {r.start_row: r for r in policy.rules if r.enabled and r.start_row == r.end_row}
    meta_by_row = _plan_rows(plan_path)

    env = make_super_norfair_env()
    results: list[dict[str, Any]] = []
    try:
        env.reset()
        if start_row > 0:
            entry_path = row_state_path(start_row - 1, scratch_dir)
            if not entry_path.is_file():
                raise FileNotFoundError(f"Missing predecessor leave state: {entry_path}")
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

            # Bit-exact loadless replay check on the stock snes9x core.
            # Never call set_state() at frame 0 (row 0): snes9x's frame-0
            # save/restore shifts SPC700 audio phase relative to a true
            # power-on reset, which can desync door lag frames downstream.
            if row > 0:
                env.em.set_state(entry_blob)
                _replay_actions_checked(env, actions, row=row)
            env.data.update_ram()
            st = parse_env_state(env, mode="nav")
            errs = _check_leg_contract(meta, st, env)
            if errs:
                raise RuntimeError(f"row {row} ({rule.rule_id}): {'; '.join(errs)}")

            leave_blob = env.em.get_state()
            scratch_dir.mkdir(parents=True, exist_ok=True)
            write_state_bytes(row_state_path(row, scratch_dir), leave_blob)
            np.save(row_actions_path(row, scratch_dir), actions)

            bosses = read_boss_flags(env)
            rec = {
                "row": row,
                "rule_id": rule.rule_id,
                "from_room": meta["from_room"],
                "to_room": meta["to_room"],
                "frames": int(len(actions)),
                "elapsed_s": round(elapsed, 2),
                "energy": int(st.health),
                "max_energy": int(st.max_health),
                "missiles": int(st.missiles),
                "max_missiles": int(st.max_missiles),
                "supers": int(st.super_missiles),
                "max_supers": int(st.max_super_missiles),
                "power_bombs": int(st.power_bombs),
                "max_power_bombs": int(st.max_power_bombs),
                "reserve": int(st.reserve_health),
                "max_reserve": int(st.max_reserve_health),
                "items_hex": f"0x{st.collected_items:04X}",
                "beams_hex": f"0x{st.collected_beams:04X}",
                "heat_preset": read_heat_preset(env),
                "bosses": bosses,
                "xy": [int(st.samus_x), int(st.samus_y)],
                "pose": int(st.pose),
            }
            results.append(rec)
            print(
                f"[PASS] R{row:03d} {rule.rule_id:34s} {len(actions):4d}f "
                f"E={st.health:3d}/{st.max_health} M={st.missiles}/{st.max_missiles} "
                f"S={st.super_missiles}/{st.max_super_missiles} PB={st.power_bombs}/{st.max_power_bombs} "
                f"R={st.reserve_health}/{st.max_reserve_health} "
                f"xy=({st.samus_x},{st.samus_y}) [{elapsed:.1f}s]",
                flush=True,
            )
    finally:
        env.close()
    return results


def build_power_on_tape(
    through_row: int,
    *,
    stem: Path | None = None,
    plan_path: Path = ROUTE_PLAN_PATH,
    policy_path: Path = PROFILE_PATH,
    scratch_dir: Path = SCRATCH_DIR,
) -> tuple[Path, Path]:
    """Assemble rows ``0..through_row`` and verify bit-exact power-on replay."""
    policy = load_policy(policy_path)
    rules_by_row = {r.start_row: r for r in policy.rules if r.enabled and r.start_row == r.end_row}
    meta_by_row = _plan_rows(plan_path)

    chunks: list[np.ndarray] = []
    for row in range(0, through_row + 1):
        p = row_actions_path(row, scratch_dir)
        if not p.is_file():
            raise FileNotFoundError(f"Missing row {row} actions: {p}")
        arr = np.load(p).astype(np.int8)
        _assert_legal_actions(arr, row)
        chunks.append(arr)
    full_tape = np.concatenate(chunks, axis=0)

    env = make_super_norfair_env()
    rows_report: list[dict[str, Any]] = []
    credits_tail_frames = 0
    credits_done = False
    try:
        env.reset()
        writes = [0]
        undo = _guard_writes(env, writes)
        try:
            cursor = 0
            for row, arr in enumerate(chunks):
                _replay_actions_checked(env, arr, row=row, frame_offset=cursor)
                cursor += len(arr)
                env.data.update_ram()
                st = parse_env_state(env, mode="nav")
                meta = meta_by_row[row]
                errs = _check_leg_contract(meta, st, env)
                if errs:
                    raise RuntimeError(f"power-on replay failed at row {row}: {'; '.join(errs)}")
                row_entry: dict[str, Any] = {
                    "row": row,
                    "rule_id": rules_by_row[row].rule_id,
                    "from_room": meta["from_room"],
                    "to_room": meta["to_room"],
                    "frames": int(len(arr)),
                    "end_frame": int(cursor),
                    "energy": int(st.health),
                    "max_energy": int(st.max_health),
                    "missiles": int(st.missiles),
                    "max_missiles": int(st.max_missiles),
                    "supers": int(st.super_missiles),
                    "max_supers": int(st.max_super_missiles),
                    "power_bombs": int(st.power_bombs),
                    "max_power_bombs": int(st.max_power_bombs),
                    "items_hex": f"0x{st.collected_items:04X}",
                    "beams_hex": f"0x{st.collected_beams:04X}",
                    "heat_preset": read_heat_preset(env),
                    "bosses": read_boss_flags(env),
                }
                if meta.get("goal_phase") is not None:
                    row_entry["goal_phase"] = meta["goal_phase"]
                rows_report.append(row_entry)

            if meta_by_row[through_row].get("goal_phase") == GameplayPhase.ENDING_OR_CREDITS.value:
                tail = np.asarray(play_credits_tail(env), dtype=np.int8)
                if len(tail) > 0:
                    full_tape = np.concatenate([full_tape, tail], axis=0)
                    credits_tail_frames = int(len(tail))
                env.data.update_ram()
                credits_done = bool(credits_complete(env))
                if not credits_done:
                    raise RuntimeError(
                        "power-on replay finished credits tail without credits_complete(env)"
                    )
        finally:
            undo()
        if writes[0]:
            raise RuntimeError(f"power-on replay recorded {writes[0]} RAM writes")
        env.data.update_ram()
        final_state = parse_env_state(env, frame=int(len(full_tape))).to_dict()
        end_digest = endpoint_digest(env)
    finally:
        env.close()

    out_stem = stem or (RECORDING_DIR / f"super_norfair_rbo_r{through_row:03d}_clean")
    out_stem.parent.mkdir(parents=True, exist_ok=True)
    npz_path = out_stem.with_suffix(".npz")
    json_path = out_stem.with_suffix(".json")
    np.savez_compressed(npz_path, actions=full_tape)
    tape_sha256 = hashlib.sha256(full_tape.tobytes()).hexdigest()
    rom_sha1 = (
        hashlib.sha1(SUPER_NORFAIR_ROM.read_bytes()).hexdigest()
        if SUPER_NORFAIR_ROM.is_file()
        else None
    )
    payload = {
        "route": "super_norfair_rbo_v1",
        "rom": "SuperMetroid_SuperNorfair.sfc (v1.1)",
        "rom_sha1": rom_sha1,
        "heat_preset": "HELL ($09EC=7)",
        "through_row": through_row,
        "total_frames": int(len(full_tape)),
        "total_seconds": round(len(full_tape) / 60.0988, 2),
        "sha256": tape_sha256,
        "tape_sha256": tape_sha256,
        "endpoint_sha256": end_digest,
        "credits_complete": credits_done,
        "credits_tail_frames": credits_tail_frames,
        "deaths": 0,
        "zero_ram_writes": True,
        "zero_state_loads": True,
        "final_state": final_state,
        "rows": rows_report,
    }
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    credits_tag = f" CREDITS_COMPLETE (+{credits_tail_frames}f tail)" if credits_done else ""
    print(
        f"[BUILD OK] rows 0..{through_row} total={len(full_tape)}f "
        f"({len(full_tape)/60.0988:.2f}s) E={rows_report[-1]['energy']}/{rows_report[-1]['max_energy']}"
        f"{credits_tag} -> {npz_path}",
        flush=True,
    )
    return npz_path, json_path


def sweep_row(
    row: int,
    offsets: Sequence[int] = (0, 3, 7, 13),
    *,
    policy_path: Path = PROFILE_PATH,
    plan_path: Path = ROUTE_PLAN_PATH,
    scratch_dir: Path = SCRATCH_DIR,
) -> list[dict[str, Any]]:
    """Test a single row skill across entry idle offsets."""
    policy = load_policy(policy_path)
    rule = next(r for r in policy.rules if r.enabled and r.start_row == row and r.end_row == row)
    meta = _plan_rows(plan_path)[row]
    skill, _ = resolve_skill(rule.target)
    base_blob = read_state_bytes(row_state_path(row - 1, scratch_dir))

    env = make_super_norfair_env()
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
                errs = _check_leg_contract(meta, session.state, env)
                if writes[0]:
                    errs.append(f"writes={writes[0]}")
                if errs:
                    err = "; ".join(errs)
                else:
                    ok = True
            except Exception as exc:
                err = str(exc)
            finally:
                undo()
            dt = time.perf_counter() - t0
            out.append({"row": row, "rule_id": rule.rule_id, "offset": offset, "ok": ok, "frames": frames, "elapsed_s": round(dt, 2), "error": err})
            print(f"[SWEEP {'PASS' if ok else 'FAIL'}] R{row:03d} {rule.rule_id} offset={offset:2d}f -> {frames:4d}f ({dt:.1f}s) {err}", flush=True)
    finally:
        env.close()
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_chain = sub.add_parser("chain", help="Chain live skills across [start_row, end_row]")
    p_chain.add_argument("--start", type=int, required=True)
    p_chain.add_argument("--end", type=int, required=True)

    p_build = sub.add_parser("build", help="Verify power-on replay of banked rows 0..through")
    p_build.add_argument("--through", type=int, required=True)
    p_build.add_argument("--stem", type=Path, default=None)

    p_sweep = sub.add_parser("sweep", help="Run entry-offset sweep on one or more rows")
    p_sweep.add_argument("--rows", type=int, nargs="+", required=True)
    p_sweep.add_argument("--offsets", type=int, nargs="+", default=[0, 3, 7, 13])

    args = parser.parse_args(argv)
    if args.cmd == "chain":
        run_chain(args.start, args.end)
    elif args.cmd == "build":
        build_power_on_tape(args.through, stem=args.stem)
    elif args.cmd == "sweep":
        for row in args.rows:
            sweep_row(row, args.offsets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
