"""Mother Brain lab: hacked fight conditions, phase splits against WR #2, parallel sweeps.

LAB ONLY. ``sweep`` writes RAM (RNG, energy, ammo) into checkpoint copies to map
which entry conditions decide the fight and to grade MB2 controllers on many
conditions at once. Nothing here feeds a tape or a row bank: the Clean row is
still built by ``build_v4.py`` from the real entry with no writes.

    # WR #2 and banked-tape phase splits (frames from room entry)
    uv run python snes/super_metroid/scripts/probe/mb_lab.py phases
    # play zeb skip + MB1 live from the R195 entry, bank the MB2-start checkpoint
    uv run python snes/super_metroid/scripts/probe/mb_lab.py checkpoint
    # grade an MB2 controller on hacked RNG / energy (one worker per condition)
    uv run python snes/super_metroid/scripts/probe/mb_lab.py sweep --rng 0:16 --energy 399
    # a full-room skill from the real entry, no writes, split like ``phases``
    uv run python snes/super_metroid/scripts/probe/mb_lab.py room --skill MODULE:FUNC
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import statistics
import time
from importlib import import_module
from pathlib import Path

import numpy as np

from retro_harness.env import read_state_bytes
from super_metroid.paths import GAME_DIR, SCRATCH_STATE_DIR

BANK = SCRATCH_STATE_DIR / "prkd_v4_rows_chain"
LAB = SCRATCH_STATE_DIR / "mb_lab"
WR_LEG = GAME_DIR / "refs/yt_reference/dbDYK6db_uo/dataset/per_leg/leg_194_0xDD58.npz"
ROOM_MB = 0xDD58
HEAD = 0x0F78 + 0x40  # MB head enemy slot
ADDR = {"rng": 0x05E5, "energy": 0x09C2, "max_energy": 0x09C4, "missiles": 0x09C6, "supers": 0x09CA}
DEFAULT_CONTROLLER = "super_metroid.combat.mother_brain:play_mb2_adaptive"
WR_CADENCE = 64  # WR #2 releases a charged shot every 62-68f through MB2


def _u16(env, addr: int) -> int:
    w = env.data.memory.blocks[0x7E0000]
    return int(w[addr]) | (int(w[addr + 1]) << 8)


def poke(env, addr: int, value: int) -> None:
    """LAB write (fast core or stock). Never called on a Clean path."""
    if hasattr(env, "wram"):
        env.wram[addr], env.wram[addr + 1] = value & 0xFF, (value >> 8) & 0xFF
    else:
        from super_metroid.ram import write_wram_u16

        write_wram_u16(env, addr, value)


class LabSession:
    """ControllerSession over a lab env that logs MB head HP and Samus energy per frame."""

    def __init__(self, env) -> None:
        from super_metroid.ram import parse_env_state

        self._parse = parse_env_state
        self.env, self.frame = env, 0
        self.state = parse_env_state(env, mode="nav")
        self.actions: list[np.ndarray] = []
        self.head_hp: list[int] = []
        self.energy: list[int] = []

    def step(self, action, reason: str = ""):
        self.env.step(action)
        self.frame += 1
        self.actions.append(np.asarray(action, dtype=np.int8).copy())
        self.state = self._parse(self.env, mode="nav")
        self.head_hp.append(_u16(self.env, HEAD + 0x14))
        self.energy.append(self.state.health)
        return self.state


def _resolve(target: str):
    mod, _, name = target.partition(":")
    return getattr(import_module(mod), name)


# ---------------------------------------------------------------- phase splits

def tape_phases(head_hp: list[int], energy: list[int], missiles: list[int], supers: list[int], rooms: list[int]) -> dict:
    """Phase boundaries (frames from room entry) from per-frame logs of one MB room visit."""
    n = len(head_hp)
    f = lambda pred, start=0: next((i + 1 for i in range(start, n) if pred(i)), None)  # noqa: E731
    first = f(lambda i: missiles[i] < missiles[0] or supers[i] < supers[0])
    mb1 = f(lambda i: head_hp[i] == 0, first or 0)
    spawn = f(lambda i: head_hp[i] > 3000, mb1 or 0)
    hits = [i + 1 for i in range((spawn or n), n) if head_hp[i] < head_hp[i - 1]]
    mb2 = f(lambda i: head_hp[i] == 0, hits[0] if hits else n)
    rainbow = f(lambda i: energy[i] < energy[i - 1], mb2 or n)
    leave = f(lambda i: rooms[i] != ROOM_MB)
    return {"first_shot": first, "mb1_dead": mb1, "mb2_first_hit": hits[0] if hits else None, "mb2_dead": mb2,
            "rainbow": rainbow, "leave": leave, "mb2_hits": len([h for h in hits if mb2 is None or h <= mb2]),
            "mb2_excess": int(np.clip(np.diff(hits[: hits.index(mb2) + 1] if mb2 in hits else hits) - WR_CADENCE, 0, None).sum()) if hits else None}


def wr_phases() -> dict:
    """WR #2 splits from its HUD (ammo, energy) and pad (charged-shot releases)."""
    d = np.load(WR_LEG, allow_pickle=True)
    order = [str(x) for x in d["harness_order"]]
    m, s, e = d["missiles"], d["supers"], d["energy_total"]
    x = d["harness_buttons"][:, order.index("X")].astype(bool)
    first = int(np.argmax((m < m[0]) | (s < s[0])))
    last_mb1_super = max(i for i in range(1, 1200) if s[i] < s[i - 1])
    releases = [i for i in range(1, len(x)) if x[i - 1] and not x[i]]
    holds = {}
    start = None
    for i, v in enumerate(x):
        if v and start is None:
            start = i
        elif not v and start is not None:
            holds[i] = i - start
            start = None
    rainbow = next(i for i in range(last_mb1_super, len(e)) if e[i] < e[i - 1])  # WR took no MB2 hit
    charged = [r for r in releases if holds.get(r, 0) >= 58 and last_mb1_super < r < rainbow]
    return {"first_shot": first, "mb1_dead": last_mb1_super, "mb2_first_hit": charged[0], "mb2_dead": charged[-1],
            "rainbow": rainbow, "leave": int(d["rta_frames"][0]), "mb2_hits": len(charged),
            "mb2_excess": int(np.clip(np.diff(charged) - WR_CADENCE, 0, None).sum())}


def bank_phases(bank: Path, stem: str) -> dict:
    from super_metroid.dev.common import make_search_env

    env = make_search_env()
    env.em.set_state(read_state_bytes(bank / f"{stem}_row_195_entry.state"))
    logs: dict[str, list[int]] = {k: [] for k in ("hp", "e", "m", "s", "room")}
    for a in np.load(bank / f"{stem}_row_195.npy"):
        env.step(a)
        for k, addr in (("hp", HEAD + 0x14), ("e", 0x09C2), ("m", 0x09C6), ("s", 0x09CA), ("room", 0x079B)):
            logs[k].append(_u16(env, addr))
    return tape_phases(logs["hp"], logs["e"], logs["m"], logs["s"], logs["room"])


def cmd_phases(args) -> None:
    rows = {"WR #2": wr_phases()}
    for label, bank, stem in (("v3", SCRATCH_STATE_DIR / "prkd_v3_rows", "v3"), ("v4", BANK, "v4")):
        if (bank / f"{stem}_row_195.npy").exists():
            rows[label] = bank_phases(bank, stem)
    keys = list(rows["WR #2"])
    print(f"{'phase':<14}" + "".join(f"{k:>10}" for k in rows))
    for k in keys:
        print(f"{k:<14}" + "".join(f"{(r.get(k) if r.get(k) is not None else '-'):>10}" for r in rows.values()))
    wr = rows["WR #2"]
    for label, r in rows.items():
        if label == "WR #2":
            continue
        legs = [("entry->shot", "first_shot", None), ("MB1", "mb1_dead", "first_shot"),
                ("MB2 rise", "mb2_first_hit", "mb1_dead"), ("MB2 fire", "mb2_dead", "mb2_first_hit"),
                ("kill->exit", "leave", "mb2_dead")]
        parts = []
        for name, end, beg in legs:
            ours = r[end] - (r[beg] if beg else 0)
            theirs = wr[end] - (wr[beg] if beg else 0)
            parts.append(f"{name} {ours - theirs:+d}")
        print(f"{label} vs WR: " + ", ".join(parts))


# ---------------------------------------------------------------- checkpoints

def cmd_checkpoint(args) -> None:
    """Play zeb skip and MB1 live from the bank entry; save the MB2-start checkpoint."""
    from super_metroid.combat import mother_brain as mb
    from super_metroid.dev.common import make_search_env

    env = make_search_env()
    entry = read_state_bytes(BANK / "v4_row_195_entry.state")
    env.em.set_state(entry)
    s = LabSession(env)
    t0 = time.time()
    mb.play_zeb_skip_to_mb_ledge(s)
    ledge = s.frame
    LAB.mkdir(parents=True, exist_ok=True)
    (LAB / "ledge.state").write_bytes(env.em.get_state())
    mb.play_mb1_standing_r(s)
    (LAB / "mb2_start.state").write_bytes(env.em.get_state())
    meta = {"entry": str(BANK / "v4_row_195_entry.state"), "ledge_frame": ledge, "mb2_start_frame": s.frame,
            "E": s.state.health, "M": s.state.missiles, "S": s.state.super_missiles,
            "rng": _u16(env, ADDR["rng"]), "wall_s": round(time.time() - t0, 1)}
    (LAB / "checkpoints.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta))


# ---------------------------------------------------------------- sweeps

def _run_condition(job: dict) -> dict:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from super_metroid.dev.common import make_search_env

    env = make_search_env()
    env.em.set_state((LAB / f"{job['checkpoint']}.state").read_bytes())
    for key, value in job["hacks"].items():
        poke(env, ADDR[key], value)
    s = LabSession(env)
    play = _resolve(job["controller"])
    t0 = time.time()
    out = {**job, "ok": True}
    try:
        play(s)
    except Exception as exc:  # a lab row records the failure and moves on
        out.update(ok=False, error=f"{type(exc).__name__}: {exc}"[:160])
    hp = s.head_hp
    hits = [i + 1 for i in range(1, len(hp)) if hp[i] < hp[i - 1] and hp[i - 1] > 0]
    dead = next((i + 1 for i in range(len(hp)) if hits and i + 1 > hits[0] and hp[i] == 0), None)
    gaps = np.diff([h for h in hits if dead is None or h <= dead]) if len(hits) > 1 else np.array([])
    out.update(frames=s.frame, first_hit=hits[0] if hits else None, dead=dead,
               fire=(dead - hits[0]) if dead and hits else None, hits=len(hits),
               excess=int(np.clip(gaps - WR_CADENCE, 0, None).sum()) if gaps.size else None,
               worst_gap=int(gaps.max()) if gaps.size else None,
               damage=(s.energy[0] - min(s.energy[: dead or len(s.energy)])) if s.energy else None,
               end_E=s.state.health, wall_s=round(time.time() - t0, 1))
    if job.get("save_actions"):
        np.save(Path(job["save_actions"]), np.asarray(s.actions, dtype=np.int8))
    return out


def _parse_values(spec: str | None) -> list[int | None]:
    if not spec:
        return [None]
    if ":" in spec:
        a, b = spec.split(":")
        return list(range(int(a, 0), int(b, 0)))
    return [int(v, 0) for v in spec.split(",")]


def cmd_sweep(args) -> None:
    base = json.loads((LAB / "checkpoints.json").read_text())
    jobs = []
    for rng_i in _parse_values(args.rng):
        for energy in _parse_values(args.energy):
            hacks = {}
            if rng_i is not None:
                # Spread seeds over the 2280-roll cycle from the real checkpoint seed.
                from super_metroid.ram import rng1_advance

                hacks["rng"] = base["rng"] if rng_i == 0 else rng1_advance(base["rng"], rng_i * args.rng_stride)
            if energy is not None:
                hacks["energy"] = energy
                hacks["max_energy"] = max(energy, 399)
            for c in args.controller:
                jobs.append({"checkpoint": args.checkpoint, "controller": c, "hacks": hacks, "rng_i": rng_i})
    print(f"[mb_lab] {len(jobs)} jobs on {min(args.workers, len(jobs))} workers", flush=True)
    rows = []
    with mp.get_context("spawn").Pool(min(args.workers, len(jobs))) as pool:
        for r in pool.imap_unordered(_run_condition, jobs):
            rows.append(r)
            print(json.dumps({k: r[k] for k in ("controller", "rng_i", "hacks", "ok", "fire", "excess", "worst_gap",
                                                  "damage", "frames", "end_E", "wall_s") if k in r}
                             | ({"error": r["error"]} if not r["ok"] else {})), flush=True)
    out = Path(args.out) if args.out else LAB / f"sweep_{int(time.time())}.jsonl"
    out.write_text("\n".join(json.dumps(r) for r in rows))
    for c in args.controller:
        fires = [r["fire"] for r in rows if r["controller"] == c and r["ok"] and r["fire"]]
        fails = sum(1 for r in rows if r["controller"] == c and not r["ok"])
        if fires:
            print(f"[mb_lab] {c.rsplit(':', 1)[-1]}: MB2 fire n={len(fires)} fail={fails} "
                  f"min {min(fires)} median {statistics.median(fires):.0f} max {max(fires)} (WR #2 ~{wr_phases()['mb2_dead'] - wr_phases()['mb2_first_hit']})")
    print(f"[mb_lab] wrote {out}")


def cmd_room(args) -> None:
    """Play a full-room skill from the real bank entry (no writes) and split it like ``phases``."""
    from super_metroid.dev.common import make_search_env
    from super_metroid.ram import GameplayPhase

    env = make_search_env()
    env.em.set_state(read_state_bytes(BANK / "v4_row_195_entry.state"))
    s = LabSession(env)
    logs: dict[str, list[int]] = {k: [] for k in ("m", "s", "room")}
    step = s.step

    def logged(action, reason=""):
        st = step(action, reason)
        logs["m"].append(st.missiles)
        logs["s"].append(st.super_missiles)
        logs["room"].append(_u16(env, 0x079B))
        return st

    s.step = logged  # type: ignore[method-assign]
    t0 = time.time()
    result = _resolve(args.skill)(s)
    # settle into the next room the way the builder's leave check expects
    for _ in range(400):
        if s.state.room_id != ROOM_MB and s.state.game_state == 8 and s.state.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            break
        s.step(np.zeros(12, dtype=np.int8), "settle")
    ph = tape_phases(s.head_hp, s.energy, logs["m"], logs["s"], logs["room"])
    ph.update(frames=s.frame, end_E=s.state.health, wall_s=round(time.time() - t0, 1))
    LAB.mkdir(parents=True, exist_ok=True)
    stem = args.skill.rsplit(":", 1)[-1]
    np.save(LAB / f"room_{stem}.npy", np.asarray(s.actions, dtype=np.int8))
    (LAB / f"room_{stem}.json").write_text(json.dumps({"skill": args.skill, "phases": ph,
                                                       "result": getattr(result, "to_dict", lambda: None)()}, indent=1))
    print(json.dumps(ph))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("phases")
    sub.add_parser("checkpoint")
    rm = sub.add_parser("room")
    rm.add_argument("--skill", default="super_metroid.combat.mother_brain:play_mother_brain_full_wide")
    sw = sub.add_parser("sweep")
    sw.add_argument("--checkpoint", default="mb2_start")
    sw.add_argument("--controller", action="append", default=None)
    sw.add_argument("--rng", default="0:16", help="seed indices, a:b or a,b,c (0 = the real seed)")
    sw.add_argument("--rng-stride", type=int, default=137, help="rolls between seed indices")
    sw.add_argument("--energy", default=None, help="energy values, e.g. 399,699")
    sw.add_argument("--workers", type=int, default=15)
    sw.add_argument("--out", default=None)
    args = p.parse_args()
    if args.cmd == "sweep" and not args.controller:
        args.controller = [DEFAULT_CONTROLLER]
    {"phases": cmd_phases, "checkpoint": cmd_checkpoint, "sweep": cmd_sweep, "room": cmd_room}[args.cmd](args)


if __name__ == "__main__":
    main()
