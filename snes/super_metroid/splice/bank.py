"""Row banks: a Clean run as one tape per room row, chained, compared and proven.

A bank is a folder under ``custom_integrations/SuperMetroid-Snes/scratch/``
holding ``v4_row_NNN.npy`` (the buttons for row NNN) and
``v4_row_NNN_entry.state`` (the state that row starts from, which is the
previous row's settled exit). A version of the run is a bank. The work loop:

1. ``fork`` the record bank.
2. ``chain --write`` from the earliest changed row to the last. Each row's
   skill runs from the real previous exit and its buttons and exit are stored.
3. ``diff`` against the record: frames per row and the economy each row
   leaves (energy, ammo, RNG), cumulative.
4. ``assemble``: concatenate the rows, then prove the tape from power-on (zero
   loads, zero RAM writes). Audit it with ``scripts/tools/audit_master_tape.py``
   before claiming it.

A bank's route is the PRKD route (rows 1-202, ``prkd_v11.json``, the WR room
table) unless the bank carries its own ``bank.json`` and ``profile.json``.
``import`` writes those when it cuts a proven stem into rows, so any route
(the KPDR ``v11`` run, a Sniq route) uses the same loop. A row with a rule
runs its skill; a row without one replays its banked buttons, retimed by a few
idle frames when its entry moved (``route_policy._retime_saved_row``).

Skills run through a :class:`Recorder`, so a chain records exactly the frames
it plays; the proof replays only buttons and runs no skill code. RAM writes
raise during a chain (``_guard_writes``).
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from super_metroid.paths import GAME_DIR, RECORDINGS_DIR, SCRATCH_STATE_DIR

PROFILE = GAME_DIR / "policies/route_profiles/prkd_v11.json"
WR_CSV = GAME_DIR / "docs/routes/PRKD_WR_ROOMS.csv"
LAST_ROW = 202
# Power-on to Ceres control: the same 8,542 frames in every PRKD version.
BOOT_TAPE = RECORDINGS_DIR / "speed_benchmarks/prkd_v9/prkd_v9_pass1_clean.npz"
BOOT_FRAMES = 8542
RAM_RNG = 0x05E5
MANIFEST = "bank.json"
BANK_PROFILE = "profile.json"


def bank_dir(bank: str | Path) -> Path:
    """A bank name under ``scratch/`` or a path."""
    p = Path(bank)
    return p if p.is_absolute() or p.exists() else SCRATCH_STATE_DIR / str(bank)


def row_path(bank: Path, row: int) -> Path:
    return bank / f"v4_row_{row:03d}.npy"


def entry_path(bank: Path, row: int) -> Path:
    return bank / f"v4_row_{row:03d}_entry.state"


def load_reference() -> dict[int, dict[str, Any]]:
    """PRKD room names, exit rooms, the v8 ledger and the WR room times per row."""
    ref: dict[int, dict[str, Any]] = {}
    with WR_CSV.open() as f:
        for r in csv.DictReader(f):
            ref[int(r["row"])] = {
                "name": r["name"],
                "to_room": int(r["to_room"], 0) if r["to_room"].startswith("0x") else None,
                "v8_ledger": int(r["v8_ledger_f"]),
                "wr": int(r["wr_f"]),
            }
    return ref


def _room(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value, 16) if isinstance(value, str) else int(value)


@dataclass(frozen=True)
class Route:
    """What a bank's rows are: their order, names and exit rooms, and the rules that play them.

    ``boot`` is the last row before Ceres control (0 for PRKD, whose boot is
    row 0; the KPDR report counts its boot as row 1). Totals start after it.
    """

    rows: dict[int, dict[str, Any]]
    rules: dict[int, dict[str, Any]]
    profile: Path
    boot: int = 0
    imported: bool = False

    @property
    def order(self) -> list[int]:
        return sorted(self.rows)

    def span(self, lo: int | None = None, hi: int | None = None) -> list[int]:
        return [r for r in self.order if (lo is None or r >= lo) and (hi is None or r <= hi)]

    def next_row(self, row: int) -> int | None:
        later = [r for r in self.order if r > row]
        return later[0] if later else None

    def name(self, row: int) -> str:
        return str(self.rows.get(row, {}).get("name") or "")

    def to_room(self, row: int) -> int | None:
        return _room(self.rows.get(row, {}).get("to_room"))


def route_of(bank: Path, profile: Path | None = None) -> Route:
    """The route a bank holds: its own ``bank.json`` if it has one, else PRKD."""
    manifest = bank / MANIFEST
    if manifest.exists():
        m = json.loads(manifest.read_text())
        rows = {int(r["row"]): dict(r) for r in m["rows"]}
        prof, boot, imported = profile or bank / BANK_PROFILE, int(m.get("boot", 0)), True
    else:
        rows, prof, boot, imported = load_reference(), profile or PROFILE, 0, False
    rules = {
        int(rule["start_row"]): rule
        for rule in json.loads(Path(prof).read_text())["rules"]
        if rule.get("enabled", True)
    }
    return Route(rows=rows, rules=rules, profile=Path(prof), boot=boot, imported=imported)


def bank_lengths(bank: Path, last: int | None = None) -> dict[int, int]:
    """Frames per row file in the bank, rows 1..``last`` (row 0 is the PRKD boot)."""
    out: dict[int, int] = {}
    for p in bank.glob("v4_row_[0-9][0-9][0-9].npy"):
        r = int(p.stem[-3:])
        if r >= 1 and (last is None or r <= last):
            out[r] = len(np.load(p, mmap_mode="r"))
    return dict(sorted(out.items()))


def check_dpad(seq: np.ndarray, label: str) -> None:
    if len(seq) == 0:
        raise ValueError(f"{label}: empty action sequence")
    ud = int(np.sum((seq[:, 4] == 1) & (seq[:, 5] == 1)))
    lr = int(np.sum((seq[:, 6] == 1) & (seq[:, 7] == 1)))
    if ud or lr:
        raise ValueError(f"{label}: illegal dpad U+D={ud} L+R={lr}")


def _env() -> Any:
    from super_metroid.dev.common import make_dev_env

    env = make_dev_env()
    env.reset()
    return env


def _load(env: Any, state: bytes) -> None:
    env.em.set_state(state)
    env.data.update_ram()


def _press(env: Any, actions: np.ndarray) -> None:
    for a in actions:
        env.em.set_button_mask(a, 0)
        env.em.step()
    env.data.update_ram()


@dataclass(frozen=True)
class Exit:
    """What a row leaves for the next: the economy the rooms after it pay with."""

    room: int
    e: int
    m: int
    s: int
    pb: int
    rng: int

    def text(self) -> str:
        return f"E={self.e:3d} M={self.m:2d} S={self.s:2d} PB={self.pb:2d} RNG=0x{self.rng:04X}"


def read_exit(env: Any) -> Exit:
    from super_metroid.ram import parse_env_state, read_wram_u16

    st = parse_env_state(env, mode="full")
    return Exit(st.room_id, st.health, st.missiles, st.super_missiles, st.power_bombs,
                read_wram_u16(env, RAM_RNG))


# ---------------------------------------------------------------- chain


def _recorder(env: Any) -> Any:
    from super_metroid.ram import GameplayPhase
    from super_metroid.routes.skills.race import RolloutSession

    class Recorder(RolloutSession):
        """The recording session: every press it steps goes on the row's tape."""

        def __init__(self) -> None:
            super().__init__(env)
            self.actions: list[np.ndarray] = []

        def step(self, action: np.ndarray, reason: str = "") -> Any:
            arr = np.asarray(action, dtype=np.int8)
            self.actions.append(arr.copy())
            st = super().step(arr, reason)
            if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or st.health <= 0:
                raise RuntimeError(f"Samus died at frame {len(self.actions)} ({reason})")
            return st

    return Recorder()


def run_row(env: Any, route: Route, row: int, bank: Path, *, max_delay: int = 12) -> np.ndarray:
    """Play one row from the live state and return its buttons; raise unless it settles in its exit room.

    A rule plays its skill, or its list of skills in order (or an override tape). A row without one replays all
    the bank's buttons for it, delayed or trimmed by up to ``max_delay`` frames.
    """
    from super_metroid.ram import GS_ORDINARY, parse_env_state
    from super_metroid.splice.route_policy import _retime_saved_row, resolve_skill

    rule = route.rules.get(row)
    if rule is None:
        meta = route.rows[row]
        if meta.get("to_room") is None and meta.get("room") is None:
            raise ValueError(f"R{row:03d}: no rule and no exit room to replay its tape against")
        tape = np.asarray(np.load(row_path(bank, row)), dtype=np.int8)
        acts, method, _ = _retime_saved_row(env, tape, meta, max_delay=max_delay, whole=True)
        if acts is None:
            raise RuntimeError(f"R{row:03d}: banked buttons no longer reach 0x{route.to_room(row) or 0:04X} "
                               f"within {max_delay} idle frames; give the row a skill")
        acts = np.asarray(acts, dtype=np.int8)
        _press(env, acts)
        if method != "saved+idle:0":
            print(f"  R{row:03d} tape retimed: {method}", flush=True)
    elif rule["mode"] == "override":
        path = Path(rule["target"])
        acts = np.asarray(np.load(path if path.is_absolute() else GAME_DIR / path)["actions"], dtype=np.int8)
        _press(env, acts)
    elif rule["mode"] == "skill":
        rec = _recorder(env)
        targets = rule["target"] if isinstance(rule["target"], list) else [rule["target"]]
        for target in targets:  # a list plays one skill per room of a row that spans several
            resolve_skill(target)[0](rec)
        acts = np.asarray(rec.actions, dtype=np.int8)
    else:
        raise ValueError(f"R{row:03d}: unsupported rule mode {rule['mode']!r}")
    if row > route.boot:
        check_dpad(acts, f"R{row:03d}")
    st = parse_env_state(env, mode="full")
    expected_to = route.to_room(row)
    if expected_to is not None and st.room_id != expected_to:
        raise RuntimeError(f"R{row:03d}: expected exit room 0x{expected_to:04X}, got 0x{st.room_id:04X} ({st})")
    if expected_to is not None and (st.game_state != GS_ORDINARY or st.door_transition):
        raise RuntimeError(f"R{row:03d}: exit not settled gs={st.game_state} door={st.door_transition} ({st})")
    return acts


def _vs_reference(meta: dict[str, Any], n: int) -> str:
    if "v8_ledger" not in meta:
        return ""
    return f" | v8 {n - meta['v8_ledger']:+5d}f | WR {n - meta['wr']:+5d}f"


def chain(bank: Path, start: int, end: int, *, profile: Path | None = None, write: bool = False,
          offsets: tuple[int, ...] = (0,), max_delay: int = 12) -> int:
    """Run rows ``start..end`` from the bank's entry for ``start``; with ``write``, store each row and exit.

    ``offsets`` idles that many frames before ``start`` (a reuse test, never part of the route).
    """
    from retro_harness.env import read_state_bytes, write_state_bytes
    from super_metroid.routes.controller_common import hold
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.splice.assemble import _guard_writes

    if write and tuple(offsets) != (0,):
        raise ValueError("--write only with offset 0")
    route = route_of(bank, profile)
    rows = route.span(start, end)
    if not rows:
        raise ValueError(f"{bank.name} has no rows in {start}..{end}")
    base = bank_lengths(bank)
    prkd = not route.imported
    prior = sum(base[r] - route.rows[r]["v8_ledger"] for r in route.span(1, rows[0] - 1) if prkd and r in base)
    start_state = read_state_bytes(entry_path(bank, rows[0]))
    env = _env()
    restore_writes = _guard_writes(env)
    total = 0
    try:
        for off in offsets:
            _load(env, start_state)
            if off:
                hold(RolloutSession(env), off, reason=f"offset_{off}")
            print(f"\n=== R{rows[0]:03d}..R{rows[-1]:03d} (offset={off}, entry 0x{read_exit(env).room:04X} "
                  f"{read_exit(env).text()}) ===", flush=True)
            cum, total = prior, 0
            for r in rows:
                t0 = time.monotonic()
                acts = run_row(env, route, r, bank, max_delay=max_delay)
                leave = env.em.get_state()
                n = len(acts)
                total += n
                meta = route.rows[r]
                if prkd:
                    cum += n - meta["v8_ledger"]
                was = base.get(r)
                vs_bank = f"bank {n - was:+5d}f" if was is not None else "bank   new"
                cum_text = f" | CumV8 {cum:+6d}f" if prkd else ""
                print(f"  R{r:03d} {route.name(r)[:26]:26s} {n:5d}f ({vs_bank}{_vs_reference(meta, n)}{cum_text}) "
                      f"{read_exit(env).text()} [{time.monotonic() - t0:.1f}s]", flush=True)
                if write and off == 0:
                    np.save(row_path(bank, r), acts)
                    nxt = route.next_row(r)
                    if nxt is not None:
                        write_state_bytes(entry_path(bank, nxt), leave)
            was_total = sum(base.get(r, 0) for r in rows)
            cum_text = f" | CumV8 {cum:+d}f" if prkd else ""
            print(f"  TOTAL R{rows[0]:03d}..R{rows[-1]:03d}: {total}f (bank before {total - was_total:+d}f"
                  f"{cum_text})", flush=True)
            if write and off == 0:
                print(f"  Wrote R{rows[0]:03d}..R{rows[-1]:03d} to {bank}", flush=True)
    finally:
        restore_writes()
        env.close()
    return total


# ---------------------------------------------------------------- compare


def exits(env: Any, bank: Path, route: Route | None = None) -> dict[int, Exit]:
    """Row r's exit economy, read from the entry state of the row after it."""
    from retro_harness.env import read_state_bytes

    route = route or route_of(bank)
    out: dict[int, Exit] = {}
    for r in route.order:
        nxt = route.next_row(r)
        if nxt is not None and entry_path(bank, nxt).exists():
            _load(env, read_state_bytes(entry_path(bank, nxt)))
            out[r] = read_exit(env)
    return out


def diff(new: Path, old: Path, lo: int = 1, hi: int | None = None, *, economy: bool = True,
         all_rows: bool = False) -> int:
    """Per-row frames of ``new`` minus ``old`` with a running sum; rows that differ unless ``all_rows``."""
    a, b = bank_lengths(new), bank_lengths(old)
    hi = max([*a, *b, lo]) if hi is None else hi
    ea = eb = {}
    if economy:
        env = _env()
        try:
            ea, eb = exits(env, new), exits(env, old)
        finally:
            env.close()
    names = route_of(new).rows
    cum = 0
    for r in range(lo, hi + 1):
        if r not in a or r not in b:
            continue
        d = a[r] - b[r]
        cum += d
        moved = r in ea and r in eb and (ea[r].e, ea[r].m, ea[r].s, ea[r].pb) != (eb[r].e, eb[r].m, eb[r].s, eb[r].pb)
        if d or all_rows or moved:
            eco = ""
            if r in ea and r in eb:
                eco = f"  E/M/S/PB {ea[r].e}/{ea[r].m}/{ea[r].s}/{ea[r].pb} was {eb[r].e}/{eb[r].m}/{eb[r].s}/{eb[r].pb}"
            name = str(names.get(r, {}).get("name") or "")
            print(f"R{r:03d} {name[:24]:24s} {a[r]:5d} was {b[r]:5d} {d:+5d}  cum {cum:+6d}{eco}")
    ta = sum(a.get(r, 0) for r in range(lo, hi + 1))
    print(f"R{lo:03d}..R{hi:03d}: {ta}f ({ta / 60:.2f}s) vs {ta - cum}f: {cum:+d}f ({cum / 60:+.2f}s)")
    return cum


def _clock(frames: int) -> str:
    return f"{frames // 3600:02d}:{(frames % 3600) / 60:05.2f}"


def status(bank: Path) -> None:
    """The bank's Ceres-to-ship ledger; PRKD banks also against v8 pass 1 and the WR room times."""
    route, lens = route_of(bank), bank_lengths(bank)
    rows = route.span(route.boot + 1)
    missing = [r for r in rows if r not in lens]
    for r in missing:
        print(f"R{r:03d} missing")
    tot = sum(lens[r] for r in rows if r in lens)
    line = f"R{rows[0]:03d}..R{rows[-1]:03d}: {tot}f ({_clock(tot)})"
    if not route.imported:
        v8 = sum(route.rows[r]["v8_ledger"] for r in rows if r in lens)
        wr = sum(route.rows[r]["wr"] for r in rows if r in lens)
        line += f" | v8 pass 1 {tot - v8:+d}f | WR rooms {tot - wr:+d}f"
    print(line)
    skill = [r for r in rows if r in lens and route.rules.get(r, {}).get("mode") == "skill"]
    skill_f = sum(lens[r] for r in skill)
    print(f"skill rows {len(skill)}/{len(rows)} ({skill_f}f, {skill_f / max(tot, 1):.1%}); "
          f"stored buttons (override or banked tape) {tot - skill_f}f")


def check(bank: Path, lo: int | None = None, hi: int | None = None) -> list[tuple[int, int]]:
    """Replay each row from its entry; list rows whose RAM differs from the next row's entry.

    Boot rows are left to the power-on proof: a state saved at power-on does
    not restore the same WRAM noise.
    """
    from retro_harness.env import read_state_bytes

    route = route_of(bank)
    rows = [r for r in route.span(lo, hi) if r > route.boot]
    env = _env()
    bad: list[tuple[int, int]] = []
    try:
        for r in rows:
            nxt = route.next_row(r)
            if nxt is None or not entry_path(bank, nxt).exists():
                break
            _load(env, read_state_bytes(entry_path(bank, nxt)))
            want = np.array(env.get_ram(), copy=True)
            _load(env, read_state_bytes(entry_path(bank, r)))
            _press(env, np.load(row_path(bank, r)))
            n = int(np.count_nonzero(np.array(env.get_ram()) != want))
            if n:
                bad.append((r, n))
                print(f"R{r:03d}: {n} RAM bytes differ", flush=True)
    finally:
        env.close()
    print(f"{bank.name} R{rows[0]:03d}..R{rows[-1]:03d}: {len(bad)} rows do not replay", flush=True)
    return bad


def fork(src: Path, dst: Path) -> None:
    if dst.exists():
        raise FileExistsError(f"{dst} exists; pick a new bank name")
    shutil.copytree(src, dst)
    print(f"forked {src.name} -> {dst}")


def import_stem(stem: Path, bank: Path, profile: Path) -> Route:
    """Cut a proven stem (``STEM.npz`` + its row report ``STEM.json``) into a new bank.

    Replays the tape once from power-on, writing each report row's buttons and
    the state it starts from. The bank keeps the report rows (``bank.json``)
    and a copy of ``profile`` (the rules that built the stem), so the bank
    loop runs that route from then on. Frames after the last row (the credits
    tail) are not kept; the proof plays them again.
    """
    from retro_harness.env import write_state_bytes

    if bank.exists():
        raise FileExistsError(f"{bank} exists; pick a new bank name")
    report = json.loads(stem.with_suffix(".json").read_text())
    with np.load(stem.with_suffix(".npz")) as z:
        acts = np.asarray(z["actions"], dtype=np.int8)
    if hashlib.sha256(acts.tobytes()).hexdigest() != report["tape_sha256"]:
        raise ValueError(f"{stem}: tape does not match its report's tape_sha256")
    rows = report["rows"]
    boot = max((int(r["row"]) for r in rows if r.get("room") == "0x0000"), default=0)
    bank.mkdir(parents=True)
    env = _env()
    off = 0
    try:
        for meta in rows:
            r, n = int(meta["row"]), int(meta["frames"])
            write_state_bytes(entry_path(bank, r), env.em.get_state())
            seg = acts[off:off + n]
            np.save(row_path(bank, r), seg)
            _press(env, seg)
            off += n
            want = _room(meta.get("to_room"))
            room = read_exit(env).room
            if want is not None and room != want:
                raise RuntimeError(f"R{r:03d}: tape leaves 0x{room:04X}, report says 0x{want:04X}")
    finally:
        env.close()
    shutil.copyfile(profile, bank / BANK_PROFILE)
    (bank / MANIFEST).write_text(json.dumps({
        "source_stem": str(stem),
        "source_tape_sha256": report["tape_sha256"],
        "profile_source": str(profile),
        "backend": report.get("backend"),
        "board": report.get("board"),
        "boot": boot,
        "credits_tail_frames": len(acts) - off,
        "rows": rows,
    }, indent=1) + "\n")
    route = route_of(bank)
    ceres = sum(int(m["frames"]) for m in rows if int(m["row"]) > boot)
    print(f"imported {stem.name} -> {bank}: {len(rows)} rows, boot R{boot:03d}, Ceres->ship {ceres}f "
          f"({_clock(ceres)}), credits tail {len(acts) - off}f, {len(route.rules)} rules", flush=True)
    return route


# ---------------------------------------------------------------- prove


def _tape(bank: Path, route: Route) -> tuple[np.ndarray, list[int]]:
    """The bank's buttons from power-on and the frame each row ends on."""
    if route.imported:
        chunks: list[np.ndarray] = []
    else:
        boot_row = row_path(bank, 0)
        boot = (np.load(boot_row) if boot_row.exists()
                else np.asarray(np.load(BOOT_TAPE)["actions"], dtype=np.int8)[:BOOT_FRAMES])
        chunks = [np.asarray(boot, dtype=np.int8)]
    for r in route.order:
        arr = np.asarray(np.load(row_path(bank, r)), dtype=np.int8)
        if arr.ndim != 2 or arr.shape[1] != 12:
            raise ValueError(f"R{r:03d} bad shape {arr.shape}")
        if r > route.boot:
            check_dpad(arr, f"R{r:03d}")
        chunks.append(arr)
    ends = list(np.cumsum([len(c) for c in chunks]))
    return np.concatenate(chunks, axis=0), [int(e) for e in ends]


def assemble(bank: Path, name: str, out_dir: Path, *, against: Path | None = None, prove: bool = True) -> dict[str, Any]:
    """Write ``out_dir/NAME_clean_inputs.npz`` (every row from power-on) and prove it into ``NAME_clean``."""
    from super_metroid.splice.route_policy import build_policy_chain, load_policy

    route = route_of(bank)
    acts, ends = _tape(bank, route)
    lens = bank_lengths(bank)
    total = sum(lens[r] for r in route.span(route.boot + 1))
    sha = hashlib.sha256(acts.tobytes()).hexdigest()
    out_dir.mkdir(parents=True, exist_ok=True)
    inputs = out_dir / f"{name}_clean_inputs"
    np.savez_compressed(f"{inputs}.npz", actions=acts)
    prof = json.loads(route.profile.read_text())
    prof["policy_id"] = name
    prof["description"] = f"Clean speedrun from bank {bank.name}"
    prof["rules"] = []
    inputs_report: dict[str, Any] = {"tape_sha256": sha, "bank": bank.name}
    if route.imported:
        # No leg plan: the proof replays the rows of this report, one tape slice each.
        m = json.loads((bank / MANIFEST).read_text())
        inputs_report.update(kind="clean_tape_chain", schema_version=1, backend=m.get("backend"), board=m.get("board"),
                             rows=[dict(route.rows[r], frames=lens.get(r, len(np.load(row_path(bank, r)))))
                                   for r in route.order])
    else:
        rel = inputs.relative_to(GAME_DIR) if inputs.is_relative_to(GAME_DIR) else inputs
        prof["leg_plan"] = dict(prof["leg_plan"], source_stem=str(rel), source_sha256=sha, prefix_end_frames=ends)
    Path(f"{inputs}.json").write_text(json.dumps(inputs_report) + "\n")
    prof_path = out_dir / f"{name}_clean_inputs_profile.json"
    prof_path.write_text(json.dumps(prof, indent=2) + "\n")

    vs = ""
    if against is not None:
        ag = route_of(against)
        old = sum(n for r, n in bank_lengths(against).items() if r > ag.boot)
        vs = f"; {against.name} {total - old:+d}f"
    first = route.span(route.boot + 1)[0]
    line = f"R{first}-R{route.order[-1]}: {total}f ({_clock(total)}){vs}; SHA-256 {sha}"
    print(line, flush=True)
    summary: dict[str, Any] = {"total_frames_ceres_to_ship": total, "tape_sha256": sha}
    if prove:
        t0 = time.monotonic()
        report = build_policy_chain(load_policy(prof_path), source_stem=inputs, out_stem=out_dir / f"{name}_clean",
                                    use_checkpoint_seed=False, verify_power_on=True)
        proof = report.get("proof") or {}
        summary.update({k: report.get(k) for k in ("stopped", "credits_complete", "total_frames", "endpoint_sha256")})
        summary["proven_tape_sha256"] = report.get("tape_sha256")
        summary["proof_success"] = bool(proof.get("success"))
        summary["proven"] = summary["proof_success"] and bool(report.get("credits_complete")) and not report.get("stopped")
        print(f"proof {time.monotonic() - t0:.0f}s {json.dumps(summary, default=str)}", flush=True)
    (out_dir / f"assemble_{name}.log").write_text(f"{line}\n{json.dumps(summary, default=str)}\n")
    return summary
