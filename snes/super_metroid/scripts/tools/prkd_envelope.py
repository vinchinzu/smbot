"""Benchmark a PRKD skill from independent, offset copies of a saved entry.

    uv run --no-sync python -m super_metroid.scripts.tools.prkd_envelope --row 42
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Callable, Iterable
from contextlib import nullcontext, redirect_stdout
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from retro_harness.actions import idle_action
from retro_harness.env import read_state_bytes
from super_metroid.dev.common import make_dev_env, state_backend
from super_metroid.paths import GAME_DIR, SCRATCH_STATE_DIR
from super_metroid.ram import GameplayPhase
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.splice.assemble import _guard_writes
from super_metroid.splice.route_policy import StateContract, _state_summary, load_policy, resolve_skill

COMPARE_CSV = GAME_DIR / "docs/routes/PRKD_V2_ROOM_COMPARE.csv"
PROFILE = GAME_DIR / "policies/route_profiles/prkd_v3.json"
ENTRY_DIR = SCRATCH_STATE_DIR / "prkd_v3_rows"
OFFSETS = (0, 3, 7, 13)


def comparison_rows(path: Path = COMPARE_CSV) -> dict[int, dict[str, str]]:
    """Read the per-row WR #2 end-to-end reference and route endpoints."""
    with path.open(newline="", encoding="utf-8") as handle:
        return {int(row["row"]): row for row in csv.DictReader(handle)}


@dataclass(frozen=True)
class EnvelopeResult:
    row: int
    target: str
    offset: int
    frames: int
    target_room: str
    exit_room: str
    energy: int
    missiles: int
    supers: int
    power_bombs: int
    wr2_frames: int
    delta_wr2_frames: int
    failures: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.failures


class _ProbeSession(RolloutSession):
    def step(self, action, reason=""):
        state = super().step(action, reason)
        if state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError("Samus died")
        return state


def benchmark_row(
    row: int,
    *,
    target: str | Callable | None = None,
    state_path: Path | None = None,
    offsets: Iterable[int] = OFFSETS,
    target_room: int | None = None,
    min_energy: int | None = None,
    min_missiles: int | None = None,
    min_supers: int | None = None,
    min_power_bombs: int | None = None,
    profile: Path = PROFILE,
    compare_csv: Path = COMPARE_CSV,
) -> list[EnvelopeResult]:
    """Run a row skill from each independent offset and assess the exit.

    Frame counts and WR #2 deltas exclude the injected idle. Explicit floors
    override the profile exit contract, with defaults of 1 E and 0 ammo.
    """
    offsets = tuple(offsets)
    if not offsets or any(offset < 0 for offset in offsets):
        raise ValueError("provide at least one nonnegative offset")
    rows = comparison_rows(compare_csv)
    if row not in rows:
        raise ValueError(f"R{row} is absent from {compare_csv}")
    ref = rows[row]
    wr2_frames = int(ref["vod2_e2e_f"])
    rule = next(
        (rule for rule in load_policy(profile).active_rules() if rule.start_row == row),
        None,
    )
    if target is None:
        if rule is None or rule.mode != "skill" or not rule.target:
            raise ValueError(f"R{row} has no skill in {profile}; supply --target")
        target = rule.target
    if isinstance(target, str):
        play, label = resolve_skill(target)
    else:
        play = target
        label = getattr(target, "__qualname__", type(target).__qualname__)

    ending = target_room is None and ref["to_room"] == "Ship"
    contract = (rule and rule.exit_contract) or StateContract(require_settled=False)
    room = contract.room or (rule and rule.to_room)
    if room is None:
        room = ref["from_room"] if ref["to_room"] == "Ship" else ref["to_room"]
    floors = {}
    for name, explicit, default in (
        ("min_energy", min_energy, 1),
        ("min_missiles", min_missiles, 0),
        ("min_supers", min_supers, 0),
        ("min_power_bombs", min_power_bombs, 0),
    ):
        floor = explicit if explicit is not None else getattr(contract, name)
        if floor is not None and floor < 0:
            raise ValueError(f"{name} must be nonnegative")
        floors[name] = floor if floor is not None else default
    room = f"0x{(int(room, 16) if target_room is None else target_room):04X}"
    contract = replace(contract, room=room, **floors)
    entry = read_state_bytes(state_path or ENTRY_DIR / f"v3_row_{row:03d}_entry.state")
    env = make_dev_env(backend=state_backend(entry))
    results = []
    try:
        env.reset()
        restore = _guard_writes(env)
        try:
            idle = idle_action()
            for offset in offsets:
                env.em.set_state(entry)
                env.data.update_ram()
                warmup = _ProbeSession(env)
                session = None
                failures = []
                try:
                    for _ in range(offset):
                        warmup.step(idle, "envelope entry offset")
                    session = _ProbeSession(env)
                    play(session)
                except Exception as exc:
                    failures.append(f"{type(exc).__name__}: {exc}")
                env.data.update_ram()
                leave = _state_summary(env)
                failures.extend(contract.check(leave))
                live = session if session is not None else warmup
                if ending and live.state.phase is not GameplayPhase.ENDING_OR_CREDITS:
                    failures.append("gunship ending did not start")
                frames = session.frame if session is not None else 0
                results.append(EnvelopeResult(
                    row, label, offset, frames, room, leave["room"], leave["energy"],
                    leave["missiles"], leave["supers"], leave["power_bombs"],
                    wr2_frames, frames - wr2_frames, tuple(failures),
                ))
        finally:
            restore()
    finally:
        env.close()
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--row", type=int, required=True)
    parser.add_argument("--target", help="Override the profile skill with an alias or module:function")
    parser.add_argument("--profile", type=Path, default=PROFILE)
    parser.add_argument("--state", type=Path, help="Override the saved v3 entry state")
    parser.add_argument("--offsets", type=int, nargs="+", default=OFFSETS, metavar="N")
    parser.add_argument("--to-room", type=lambda value: int(value, 16), metavar="HEX")
    for resource in ("energy", "missiles", "supers", "power-bombs"):
        parser.add_argument(f"--min-{resource}", type=int)
    parser.add_argument("--compare-csv", type=Path, default=COMPARE_CSV)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr) if args.json else nullcontext():
            results = benchmark_row(
                args.row, target=args.target, state_path=args.state, offsets=args.offsets,
                target_room=args.to_room, min_energy=args.min_energy, min_missiles=args.min_missiles,
                min_supers=args.min_supers, min_power_bombs=args.min_power_bombs,
                profile=args.profile, compare_csv=args.compare_csv,
            )
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps([dict(asdict(result), passed=result.passed) for result in results], indent=2))
    else:
        for result in results:
            status = "PASS" if result.passed else "FAIL"
            print(
                f"R{result.row} +{result.offset:2d}f {status} {result.frames}f "
                f"(WR #2 {result.wr2_frames}f, {result.delta_wr2_frames:+d}f) "
                f"-> {result.exit_room} (target {result.target_room}) "
                f"E={result.energy} M={result.missiles} S={result.supers} PB={result.power_bombs} "
                f"[{result.target}]"
            )
            for failure in result.failures:
                print(f"  {failure}")
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
