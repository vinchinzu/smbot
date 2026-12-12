"""Ridley lab: hacked ammo/energy/RNG at the real R122 entry, phase splits, AI-family time.

LAB ONLY. ``sweep`` writes RAM (ammo, energy, RNG) into the banked R122 entry to
measure what each entry condition is worth and to grade Ridley skills on many
conditions. Nothing here feeds a tape or a row bank: the Clean row is still
built by ``build_v4.py`` from the real entry with no writes.

    # banked tapes (proven, echo) split by phase and by Ridley AI family, plus WR #2's HUD
    uv run python snes/super_metroid/scripts/probe/ridley_lab.py phases
    # one skill on hacked conditions: ammo M:S:PB[:E], RNG seed indices
    uv run python snes/super_metroid/scripts/probe/ridley_lab.py sweep --ammo 11:5:0,20:10:0,20:10:4 --rng 0:3
    # a full-room skill from the real entry, no writes
    uv run python snes/super_metroid/scripts/probe/ridley_lab.py room --skill MODULE:FUNC

Facts this lab was built on (``sm_rev/src/enemy_ridley.c``, ``enemy_shot.c``, ROM ``$B4:F1B2``):
- Ridley 18,000 HP. Missile 100, Super 600, charged beam 300 a projectile, Power Bomb
  200 a hit; uncharged beams, spark, screw and speed do nothing. Only Plasma and
  Power Bombs set his invincibility timer (16f / 48f), and that blocks every weapon.
- Tangible from the fixed f268 after the door (``CeresRidley_Func_5``) at (96,394).
- ``Ridley_Func_4`` picks the next attack: spin-jumping Samus -> follow (Func_14), which
  turns into the pogo when she lands; HP >= 14,400 and Samus at y >= 352 -> pogo;
  HP < 14,400 -> pogo or the long swoop (Func_8), 50/50 on ``NextRandom``.
- The pogo ends at once when Samus is above y 352 (``Ridley_Func_22``).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import statistics
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib import import_module
from pathlib import Path

import numpy as np

from retro_harness.env import read_state_bytes
from super_metroid.paths import GAME_DIR, SCRATCH_STATE_DIR

BANKS = {
    "proven": SCRATCH_STATE_DIR / "prkd_v4_rows_chain",
    "echo": SCRATCH_STATE_DIR / "prkd_v4_rows_chain_r119echo",
    "steer": SCRATCH_STATE_DIR / "prkd_v4_rows_chain_ridley",
    "finish": SCRATCH_STATE_DIR / "prkd_v4_rows_chain_ridley_finish",
}
LAB = SCRATCH_STATE_DIR / "ridley_lab"
WR_LEG = GAME_DIR / "refs/yt_reference/dbDYK6db_uo/dataset/per_leg/leg_121_0xB32E.npz"
ROW = 122
ROOM_RIDLEY = 0xB32E
ADDR = {"rng": 0x05E5, "energy": 0x09C2, "max_energy": 0x09C4, "missiles": 0x09C6, "supers": 0x09CA,
        "pbs": 0x09CE, "max_pbs": 0x09D0}
LOG = {
    "rhp": 0x0F8C, "ai": 0x0FA8, "E": 0x09C2, "M": 0x09C6, "S": 0x09CA, "PB": 0x09CE,
    "room": 0x079B, "boss_bits": 0xD82A,
}
FAMILY = {
    "pogo": (0xB6A7, 0xB6DD, 0xB70E, 0xB7B9),
    "swoop": (0xB441, 0xB455, 0xB493, 0xB4D1, 0xB516, 0xB554, 0xB594),
    "hover": (0xB3EC, 0xB3F8),
    "grab": (0xBAB7, 0xBB8F, 0xBBC4, 0xBBF1, 0xBC2E),
    "follow": (0xB5C4, 0xB5E5, 0xB613, 0xB68B),
    "pb_flee": (0xBD4E,),
}
AI_FAMILY = {ai: fam for fam, ais in FAMILY.items() for ai in ais}
DEFAULT_SKILL = "super_metroid.combat.ridley:play_ridley_steer"


def _u16(env, addr: int) -> int:
    w = env.data.memory.blocks[0x7E0000]  # re-fetch: a cached fast-core view goes stale
    return int(w[addr]) | (int(w[addr + 1]) << 8)


def poke(env, addr: int, value: int) -> None:
    """LAB write (fast core or stock). Never called on a Clean path."""
    if hasattr(env, "wram"):
        env.wram[addr], env.wram[addr + 1] = value & 0xFF, (value >> 8) & 0xFF
    else:
        from super_metroid.ram import write_wram_u16

        write_wram_u16(env, addr, value)


def _resolve(target: str):
    mod, _, name = target.partition(":")
    return getattr(import_module(mod), name)


class LabSession:
    """ControllerSession over a lab env that logs Ridley and Samus resources per frame."""

    def __init__(self, env) -> None:
        from super_metroid.ram import parse_env_state

        self._parse = parse_env_state
        self.env, self.frame = env, 0
        self.state = parse_env_state(env, mode="nav")
        self.actions: list[np.ndarray] = []
        self.log: dict[str, list[int]] = {k: [] for k in LOG}

    def step(self, action, reason: str = ""):
        self.env.step(action)
        self.frame += 1
        self.actions.append(np.asarray(action, dtype=np.int8).copy())
        self.state = self._parse(self.env, mode="nav")
        for k, a in LOG.items():
            self.log[k].append(_u16(self.env, a))
        return self.state


def split(log: dict[str, list[int]]) -> dict:
    """Phases (frames from room entry), damage by size and Ridley-AI time for one visit."""
    rhp, ai, n = log["rhp"], log["ai"], len(log["rhp"])
    hits = [(i + 1, rhp[i - 1] - rhp[i]) for i in range(1, n) if rhp[i] < rhp[i - 1] and rhp[i - 1] <= 18000]
    first = hits[0][0] if hits else None
    dead = next((i + 1 for i in range(first or n, n) if rhp[i] == 0), None)
    death_start = next((i + 1 for i, state in enumerate(ai) if state in (0xC538, 0xC551)), None)
    release = next((i + 1 for i, state in enumerate(ai) if state == 0xC5A8), None)
    boss_bit = next((i + 1 for i, bits in enumerate(log["boss_bits"]) if bits & 1), None)
    spent = [i + 1 for i in range(1, n) if any(log[k][i] < log[k][i - 1] for k in ("M", "S", "PB"))]
    ammo_end = max((f for f in spent if dead is None or f <= dead), default=None)
    leave = next((i + 1 for i in range(n) if log["room"][i] != ROOM_RIDLEY), None)
    charged = [f for f, d in hits if d == 300 and (dead is None or f <= dead)]
    gaps = np.diff(charged) if len(charged) > 1 else np.array([], dtype=int)
    fight = range(first or 0, dead or n)
    fam = Counter(AI_FAMILY.get(ai[i], "other") for i in fight)
    hit_fam = Counter(AI_FAMILY.get(ai[f - 1], "other") for f, _ in hits if dead is None or f <= dead)
    return {
        "first_hit": first, "ammo_end": ammo_end, "dead": dead, "leave": leave, "frames": n,
        "death_start": death_start, "release": release, "boss_bit": boss_bit,
        "damage": dict(sorted(Counter(d for f, d in hits if dead is None or f <= dead).items())),
        "charged": len(charged), "charged_median_gap": float(np.median(gaps)) if gaps.size else None,
        "stall": int(np.clip(gaps - 64, 0, None).sum()) if gaps.size else None,
        "ai_frames": dict(fam.most_common()), "ai_hits": dict(hit_fam.most_common()),
        "min_E": min(log["E"][: dead or n]) if n else None,
        "end": {k: log[k][-1] for k in ("E", "M", "S", "PB")} if n else None,
    }


# ---------------------------------------------------------------- phases

def wr_phases() -> dict:
    """WR #2 from its HUD and pad: ammo dump, charged releases, leave (no Ridley HP on a VOD)."""
    d = np.load(WR_LEG, allow_pickle=True)
    order = [str(x) for x in d["harness_order"]]
    m, s, pb = d["missiles"], d["supers"], d["power_bombs"]
    x = d["harness_buttons"][:, order.index("X")].astype(bool)
    spent = [i for i in range(1, 3000) if m[i] < m[i - 1] or s[i] < s[i - 1] or pb[i] < pb[i - 1]]
    rel, start, holds = [], None, []
    for i, v in enumerate(x):
        if v and start is None:
            start = i
        elif not v and start is not None:
            holds.append((i, i - start))
            start = None
    charged = [i for i, h in holds if h >= 58 and i < 3000]
    gaps = np.diff(charged)
    return {"first_ammo": spent[0], "ammo_end": spent[-1], "charged": len(charged),
            "charged_median_gap": float(np.median(gaps)), "last_charged": charged[-1], "leave": int(d["rta_frames"][0]),
            "spent": {"M": int(m[0] - m.min()), "S": int(s[0] - s.min()), "PB": int(pb[0] - pb.min())},
            "entry": {"E": int(d["energy_total"][0]), "M": int(m[0]), "S": int(s[0]), "PB": int(pb[0])}}


def bank_phases(bank: Path) -> dict:
    from super_metroid.dev.common import make_search_env

    env = make_search_env()
    env.em.set_state(read_state_bytes(bank / f"v4_row_{ROW}_entry.state"))
    log: dict[str, list[int]] = {k: [] for k in LOG}
    for a in np.load(bank / f"v4_row_{ROW}.npy"):
        env.step(a)
        for k, addr in LOG.items():
            log[k].append(_u16(env, addr))
    return split(log)


def cmd_phases(args) -> None:
    print("WR #2", json.dumps(wr_phases()))
    for label, bank in BANKS.items():
        if (bank / f"v4_row_{ROW}.npy").exists():
            print(label, json.dumps(bank_phases(bank)))


# ---------------------------------------------------------------- sweeps

def _run_condition(job: dict) -> dict:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from super_metroid.dev.common import make_search_env

    env = make_search_env()
    env.em.set_state(read_state_bytes(Path(job["entry"])))
    for key, value in job["hacks"].items():
        poke(env, ADDR[key], value)
    s = LabSession(env)
    t0 = time.time()
    out = {**job, "ok": True}
    try:
        _resolve(job["skill"])(s)
    except Exception as exc:  # a lab row records the failure and moves on
        out.update(ok=False, error=f"{type(exc).__name__}: {exc}"[:200])
    out.update(split(s.log), wall_s=round(time.time() - t0, 1))
    if job.get("save"):
        np.save(Path(job["save"]), np.asarray(s.actions, dtype=np.int8))
    return out


def _parse_values(spec: str | None) -> list[int | None]:
    if not spec:
        return [None]
    if ":" in spec:
        a, b = spec.split(":")
        return list(range(int(a, 0), int(b, 0)))
    return [int(v, 0) for v in spec.split(",")]


def _ammo_hacks(spec: str) -> dict:
    parts = [int(v) for v in spec.split(":")]
    hacks = {"missiles": parts[0], "supers": parts[1], "pbs": parts[2], "max_pbs": max(parts[2], 5)}
    if len(parts) > 3:
        hacks.update(energy=parts[3], max_energy=max(parts[3], 299))
    return hacks


def cmd_sweep(args) -> None:
    from super_metroid.ram import rng1_advance

    entry = BANKS[args.bank] / f"v4_row_{ROW}_entry.state"
    from super_metroid.dev.common import make_search_env

    env = make_search_env()
    env.em.set_state(read_state_bytes(entry))
    base_rng = _u16(env, ADDR["rng"])
    del env
    jobs = []
    for ammo in (args.ammo.split(",") if args.ammo else [None]):
        for rng_i in _parse_values(args.rng):
            hacks = _ammo_hacks(ammo) if ammo else {}
            if rng_i:
                hacks["rng"] = rng1_advance(base_rng, rng_i * args.rng_stride)
            for skill in args.skill:
                tag = f"{skill.rsplit(':', 1)[-1]}_{(ammo or 'real').replace(':', '-')}_r{rng_i or 0}"
                jobs.append({"entry": str(entry), "skill": skill, "hacks": hacks, "ammo": ammo or "real",
                             "rng_i": rng_i or 0, "tag": tag, "save": str(LAB / f"{tag}.npy") if args.save else None})
    LAB.mkdir(parents=True, exist_ok=True)
    os.environ["RETRO_SM_MAX_JOBS"] = str(args.inner_jobs)
    print(f"[ridley_lab] {len(jobs)} jobs, {args.workers} at a time x {args.inner_jobs} inner jobs", flush=True)
    rows = []
    keys = ("tag", "ok", "first_hit", "ammo_end", "dead", "death_start", "release", "boss_bit",
            "leave", "charged", "charged_median_gap", "stall",
            "min_E", "end", "ai_frames", "wall_s")
    # Executor workers are not daemonic, so a skill may open its own search pool.
    with ProcessPoolExecutor(max(1, min(args.workers, len(jobs))), mp_context=mp.get_context("spawn"),
                             max_tasks_per_child=1) as pool:
        for fut in as_completed([pool.submit(_run_condition, j) for j in jobs]):
            r = fut.result()
            rows.append(r)
            print(json.dumps({k: r.get(k) for k in keys} | ({"error": r["error"]} if not r["ok"] else {})), flush=True)
    out = Path(args.out) if args.out else LAB / f"sweep_{int(time.time())}.jsonl"
    out.write_text("\n".join(json.dumps(r) for r in rows))
    print(f"{'skill':<34}{'ammo':<12}{'n':>3}{'fail':>5}{'dead min/med/max':>22}{'leave med':>11}")
    for skill in args.skill:
        for ammo in sorted({r["ammo"] for r in rows}):
            sel = [r for r in rows if r["skill"] == skill and r["ammo"] == ammo]
            ok = [r for r in sel if r["ok"] and r["dead"]]
            dead = [r["dead"] for r in ok]
            leave = [r["leave"] for r in ok if r["leave"]]
            print(f"{skill.rsplit(':', 1)[-1]:<34}{ammo:<12}{len(sel):>3}{len(sel) - len(ok):>5}"
                  + (f"{min(dead):>8}{statistics.median(dead):>7.0f}{max(dead):>7}" if dead else f"{'-':>22}")
                  + (f"{statistics.median(leave):>11.0f}" if leave else f"{'-':>11}"))
    print(f"[ridley_lab] wrote {out}")


def cmd_room(args) -> None:
    """Play a full-room skill from the real bank entry (no writes) and split it like ``phases``."""
    job = {"entry": str(BANKS[args.bank] / f"v4_row_{ROW}_entry.state"), "skill": args.skill, "hacks": {},
           "save": str(LAB / f"room_{args.skill.rsplit(':', 1)[-1]}_{args.bank}.npy")}
    LAB.mkdir(parents=True, exist_ok=True)
    r = _run_condition(job)
    print(json.dumps({k: v for k, v in r.items() if k not in ("entry", "hacks")}))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("phases")
    rm = sub.add_parser("room")
    rm.add_argument("--skill", default=DEFAULT_SKILL)
    rm.add_argument("--bank", choices=sorted(BANKS), default="echo")
    sw = sub.add_parser("sweep")
    sw.add_argument("--skill", action="append", default=None)
    sw.add_argument("--bank", choices=sorted(BANKS), default="echo")
    sw.add_argument("--ammo", default=None, help="comma list of M:S:PB[:E] hacks (default: the real entry)")
    sw.add_argument("--rng", default="0:1", help="seed indices, a:b or a,b,c (0 = the real seed)")
    sw.add_argument("--rng-stride", type=int, default=137, help="rolls between seed indices")
    sw.add_argument("--workers", type=int, default=2, help="conditions at a time")
    sw.add_argument("--inner-jobs", type=int, default=14, help="RETRO_SM_MAX_JOBS for each condition's search pool")
    sw.add_argument("--save", action="store_true", help="keep each condition's buttons in the lab folder")
    sw.add_argument("--out", default=None)
    args = p.parse_args()
    if args.cmd == "sweep" and not args.skill:
        args.skill = [DEFAULT_SKILL]
    {"phases": cmd_phases, "sweep": cmd_sweep, "room": cmd_room}[args.cmd](args)


if __name__ == "__main__":
    main()
