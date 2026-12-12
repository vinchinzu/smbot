#!/usr/bin/env python3
"""Survey which PRKD legs have a result, from the result files on disk.

Reads the per-leg result JSON that the three coverage probes leave under
``recordings/speed_benchmarks/prkd_v1/{norfair,gravity,late}_coverage/`` and
compares each with ``docs/routes/prkd_route.json`` (202 legs). It only reads
files; it never starts the emulator.

Status words:
  banked    leg is on the power-on tape (rows 1..N of the newest banked stem)
  covered   a probe crossed the leg from a pin or from the previous leg's leave
  open      no passing result

``chained`` means the leg's source state is the leave state of the previous
leg's result (or the banked tape's leave for the first covered leg). A covered
leg that is not chained started from a practice or V10 pin, so it is a
candidate, not progress (AGENTS.md: count progress from power-on).

``kit`` compares the entry loadout with the plan: ``exact``, ``capacity``
(only max energy/ammo differ) or ``items`` (item or beam masks differ).

Usage (repo root, no emulator needed):
  python3 snes/super_metroid/scripts/tools/prkd_coverage.py          # summary
  python3 snes/super_metroid/scripts/tools/prkd_coverage.py --legs   # per leg
  python3 snes/super_metroid/scripts/tools/prkd_coverage.py --write  # ledger JSON
"""

from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
from pathlib import Path

GAME_DIR = Path(__file__).resolve().parents[2]
BENCH = GAME_DIR / "recordings/speed_benchmarks/prkd_v1"
STATES = GAME_DIR / "custom_integrations/SuperMetroid-Snes/scratch"
PLAN = GAME_DIR / "docs/routes/prkd_route.json"
VOD = GAME_DIR / "refs/yt_reference/dbDYK6db_uo/dataset/room_splits.json"
LEDGER = GAME_DIR / "docs/routes/prkd_coverage.json"
DIRS = ("norfair_coverage", "gravity_coverage", "late_coverage")
BANK_STEM = "prkd_v1_west_ocean_clean"  # newest banked tape (legs 0-47)
BANK_LEGS = 48

# Why a leg without a passing result is still open (checked 2026-12-02).
OPEN_NOTES = {
    102: "double_to_wave_prkd ran past the missile pack (gravity_coverage/un_speed_94_103.log)",
    109: "two attempts in norfair_coverage/traversal.py, no passing result",
    110: "no attempt",
    152: "fishtank_up_beam timed out (late_coverage/p_fish152.log)",
}


def room(value) -> int:
    if isinstance(value, int):
        return value
    return int(value, 16) if isinstance(value, str) else -1


def state_sha(path: Path) -> str | None:
    """sha256 of the gunzipped state, the digest the probes record."""
    if path is None or not path.exists():
        return None
    data = path.read_bytes()
    try:
        data = gzip.decompress(data)
    except OSError:
        pass
    return hashlib.sha256(data).hexdigest()


def find_state(name: str | None) -> Path | None:
    if not name:
        return None
    for folder in sorted(STATES.glob("prkd_*")) + [STATES]:
        if (folder / name).exists():
            return folder / name
    return None


def resources(snap: dict) -> tuple[int, int, int, int]:
    """(energy, missiles, supers, power bombs) from any of the snapshot layouts."""
    def now(*keys):
        for key in keys:
            if key in snap:
                value = snap[key]
                return value[0] if isinstance(value, list) else value
        return -1
    return (now("hp", "energy"), now("missiles"), now("supers"), now("pbs", "power_bombs"))


def normalise(path: Path, data: dict) -> dict | None:
    """One record from any of the three result layouts, or None."""
    if "leg" not in data:
        return None
    if "exit" in data:  # norfair_coverage
        entry, leave = data["entry"], data["exit"]
        leave_name = Path(data.get("leave", "")).name
        diffs = (data.get("entry_loadout_diff") or []) + (data.get("exit_loadout_diff") or [])
        out = dict(hp=leave["hp"], executor=data.get("method"), credits=False)
    elif "leave_state" in data:  # gravity_coverage
        entry, leave = data["entry"], data["leave"]
        leave_name = Path(data["leave_state"]).name
        kit = data.get("kit_differences") or {}
        diffs = [f"{k}:{v}" for k, v in kit.items()] if isinstance(kit, dict) else list(kit)
        out = dict(hp=leave["hp"], executor=data.get("executor"), credits=False)
    elif "leave_pin" in data:  # late_coverage
        entry, leave = data["entry"], data["leave"]
        leave_name = Path(data["leave_pin"]).name
        diffs = (data.get("entry_loadout_mismatch") or []) + (data.get("leave_loadout_mismatch") or [])
        out = dict(hp=leave["energy"][0], executor=data.get("controller"),
                   credits=leave.get("phase") == "ENDING_OR_CREDITS")
    else:
        return None
    kit = "exact"
    if diffs:
        kit = "items" if any(("items" in str(d) or "beams" in str(d)) for d in diffs) else "capacity"
    out.update(leg=data["leg"], entry_room=room(entry["room"]), leave_room=room(leave["room"]),
               entry_res=resources(entry), leave_res=resources(leave),
               frames=data.get("frames"), kit=kit, source_sha=data.get("source_sha256"),
               leave_name=leave_name, result=f"{path.parent.name}/{path.name}",
               mtime=path.stat().st_mtime)
    return out


def load_records(legs: list[dict]) -> dict[int, list[dict]]:
    by_leg: dict[int, list[dict]] = collections.defaultdict(list)
    for folder in DIRS:
        for path in sorted((BENCH / folder).glob("*.json")):
            rec = normalise(path, json.loads(path.read_text()))
            if rec is None:
                continue
            plan = legs[rec["leg"]]
            rec["crossed"] = rec["credits"] or (
                rec["entry_room"] == room(plan["from_room"]) and rec["leave_room"] == room(plan["to_room"]))
            rec["leave_sha"] = state_sha(find_state(rec["leave_name"]))
            if rec["crossed"]:
                by_leg[rec["leg"]].append(rec)
    return by_leg


def survey() -> list[dict]:
    legs = json.loads(PLAN.read_text())["legs"]
    vod = {}
    if VOD.exists():
        raw = json.loads(VOD.read_text())
        rows = raw if isinstance(raw, list) else raw.get("legs") or raw.get("rooms") or []
        vod = {r["leg_index"]: r["vod_exit_frame"] for r in rows}
    by_leg = load_records(legs)
    leaves: dict[int, set[str]] = collections.defaultdict(set)
    for leg, recs in by_leg.items():
        leaves[leg].update(r["leave_sha"] for r in recs if r["leave_sha"])
    bank = state_sha(STATES / f"{BANK_STEM}.state")
    if bank:
        leaves[BANK_LEGS - 1].add(bank)

    def chained(rec):
        return rec["source_sha"] in leaves.get(rec["leg"] - 1, set())

    rank = {"exact": 0, "capacity": 1, "items": 2}
    ledger = []
    for i, plan in enumerate(legs):
        row = dict(leg=i, from_room=plan["from_room"], from_name=plan["from_name"], to_room=plan["to_room"],
                   to_name=plan["to_name"], split=plan["split_id"])
        if i < BANK_LEGS:
            row.update(status="banked", stem=BANK_STEM)
        elif i in by_leg:
            best = min(by_leg[i], key=lambda r: (rank[r["kit"]], not chained(r), -r["mtime"]))
            row.update(status="covered", kit=best["kit"], chained=chained(best), frames=best["frames"],
                       hp_out=best["hp"], executor=best["executor"], result=best["result"])
            if i in vod and i - 1 in vod:
                row["vod_frames"] = vod[i] - vod[i - 1]
            prev = by_leg.get(i - 1)
            if not row["chained"] and prev:
                # how far the pin's resources sit from the previous leg's real leave
                before = min(prev, key=lambda r: (rank[r["kit"]], -r["mtime"]))["leave_res"]
                row["handoff_delta"] = [a - b for a, b in zip(best["entry_res"], before)]
        else:
            row.update(status="open", note=OPEN_NOTES.get(i, ""))
        ledger.append(row)
    return ledger


def summary(ledger: list[dict]) -> str:
    out = []
    count = collections.Counter(r["status"] for r in ledger)
    out.append(f"{len(ledger)} legs: banked {count['banked']}, covered {count['covered']}, open {count['open']}")
    kit = collections.Counter(r["kit"] for r in ledger if r["status"] == "covered")
    out.append("covered by entry kit: " + ", ".join(f"{k} {kit[k]}" for k in ("exact", "capacity", "items")))
    runs, run = [], []
    for r in ledger:
        if r["status"] != "covered":
            if run:
                runs.append(run)
            run = []
        elif r["chained"] and run:
            run.append(r["leg"])
        else:  # starts from a pin (or from the banked leave): a new run
            if run:
                runs.append(run)
            run = [r["leg"]]
    if run:
        runs.append(run)
    longest = max(runs, key=len)
    starts = sum(1 for r in ledger if r["status"] == "covered" and not r["chained"])
    out.append(f"covered legs form {len(runs)} runs of back-to-back leaves; {starts} runs start from a pin, "
               f"not the previous leg's leave. Longest: legs {longest[0]}-{longest[-1]} ({len(longest)}); "
               f"the run from the banked tape: legs 48-{next(x for x in runs if x[0] == 48)[-1]}")
    gaps = [r["handoff_delta"] for r in ledger if "handoff_delta" in r]
    same = sum(1 for d in gaps if all(v == 0 for v in d))
    rich = sum(1 for d in gaps if any(v > 0 for v in d))
    out.append(f"pin starts that follow a covered leg: {len(gaps)}; entry resources equal the previous leave "
               f"(energy, M, S, PB): {same}; pin richer in at least one: {rich}")
    out.append("open: " + ", ".join(f"{r['leg']} ({r['from_name']} -> {r['to_name']})"
                                    for r in ledger if r["status"] == "open"))
    out.append("")
    out.append(f"{'split':<17} {'legs':>4} {'banked':>6} {'covered':>7} {'exact':>5} {'open':>4}")
    splits: dict[str, collections.Counter] = collections.OrderedDict()
    for r in ledger:
        c = splits.setdefault(r["split"], collections.Counter())
        c["legs"] += 1
        c[r["status"]] += 1
        c["exact"] += r.get("kit") == "exact"
    for name, c in splits.items():
        out.append(f"{name:<17} {c['legs']:>4} {c['banked']:>6} {c['covered']:>7} {c['exact']:>5} {c['open']:>4}")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--legs", action="store_true", help="print one line per leg")
    parser.add_argument("--write", action="store_true", help=f"write {LEDGER.relative_to(GAME_DIR)}")
    args = parser.parse_args()
    ledger = survey()
    if args.legs:
        for r in ledger:
            tail = (f"{r.get('kit', ''):8} {'chain' if r.get('chained') else 'pin':5} {r.get('frames')}f "
                    f"hp {r.get('hp_out')}" + (f" pin-vs-leave {r['handoff_delta']}" if r.get("handoff_delta") else "")
                    if r["status"] == "covered" else r.get("note", ""))
            print(f"{r['leg']:3d} {r['status']:8} {r['from_name']} -> {r['to_name']}  {tail}")
        print()
    print(summary(ledger))
    if args.write:
        LEDGER.write_text(json.dumps(ledger, indent=1) + "\n")
        print(f"wrote {LEDGER}")


if __name__ == "__main__":
    main()
