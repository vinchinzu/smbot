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

import contextlib
import csv
import hashlib
import importlib
import io
import json
import re
import shutil
import time
from concurrent.futures import ProcessPoolExecutor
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
WINDOW_MANIFEST = "window.json"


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
                "settle_offset": int(r["v8_f"]) - int(r["v8_ledger_f"]),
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
    if env.em.set_state(state) is False:
        raise RuntimeError("could not restore bank state")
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
    _validate_row(env, route, row, acts)
    return acts


def _validate_row(env: Any, route: Route, row: int, acts: np.ndarray) -> None:
    from super_metroid.ram import GS_ORDINARY, parse_env_state

    if row > route.boot:
        check_dpad(acts, f"R{row:03d}")
    st = parse_env_state(env, mode="full")
    expected_to = route.to_room(row)
    if expected_to is not None and st.room_id != expected_to:
        raise RuntimeError(f"R{row:03d}: expected exit room 0x{expected_to:04X}, got 0x{st.room_id:04X} ({st})")
    if expected_to is not None and (st.game_state != GS_ORDINARY or st.door_transition):
        raise RuntimeError(f"R{row:03d}: exit not settled gs={st.game_state} door={st.door_transition} ({st})")


def _vs_reference(meta: dict[str, Any], n: int) -> str:
    if "v8_ledger" not in meta:
        return ""
    return f" | v8 {n - meta['v8_ledger']:+5d}f | WR {n - meta['wr']:+5d}f"


def _store_row(bank: Path, row: int, acts: np.ndarray, nxt: int | None, leave: bytes) -> None:
    from retro_harness.env import write_state_bytes

    np.save(row_path(bank, row), acts)
    if nxt is not None:
        write_state_bytes(entry_path(bank, nxt), leave)


def _ram_sha256(ram: Any) -> str:
    return hashlib.sha256(np.asarray(ram).tobytes()).hexdigest()


def read_window_manifest(bank: Path) -> dict[str, Any] | None:
    path = bank / WINDOW_MANIFEST
    return json.loads(path.read_text()) if path.exists() else None


def _verify_window_entry(env: Any, bank: Path, row: int, state: bytes) -> dict[str, Any] | None:
    """Reject out-of-bounds or tampered entries when resuming from an exported window bank."""
    meta = read_window_manifest(bank)
    if meta is None:
        return None
    boundaries = meta.get("boundary_ram_sha256") or {}
    if str(row) not in boundaries:
        raise RuntimeError(
            f"{bank.name}: R{row:03d} is outside verified window "
            f"R{meta['verified_start']:03d}..R{meta['verified_end']:03d} "
            f"(successor R{meta['successor_row']:03d})"
        )
    _load(env, state)
    got = _ram_sha256(env.get_ram())
    if got != boundaries[str(row)]:
        raise RuntimeError(f"{bank.name}: R{row:03d} entry RAM mismatch vs verified window manifest")
    return meta


def _executor_label(route: Route, row: int, reused_from: str | None) -> str:
    if reused_from is not None:
        return f"reuse:{reused_from}"
    rule = route.rules.get(row)
    if rule is None:
        return "tape"
    if rule["mode"] == "skill":
        targets = rule["target"] if isinstance(rule["target"], list) else [rule["target"]]
        return "skill:" + ",".join(str(t) for t in targets)
    return f"{rule['mode']}:{rule['target']}"


def _boundaries(env: Any, source: Path, route: Route, rows: list[int]) -> dict[int, bytes]:
    """Read donor RAM before starting the continuous replay. Never load donor states mid-run."""
    from retro_harness.env import read_state_bytes

    successor = route.next_row(rows[-1])
    if rows[0] <= route.boot or successor is None:
        raise ValueError("replay needs post-boot rows with a successor entry")
    boundaries = [*rows, successor]
    if route_of(source).span(rows[0], successor) != boundaries:
        raise ValueError("replay source has different row boundaries")
    meta = read_window_manifest(source)
    if meta is not None and (rows[0] < int(meta["verified_start"]) or rows[-1] > int(meta["verified_end"])):
        raise RuntimeError(
            f"{source.name}: R{rows[0]:03d}..R{rows[-1]:03d} outside verified window "
            f"R{meta['verified_start']:03d}..R{meta['verified_end']:03d}"
        )
    expected = {}
    for r in boundaries:
        _load(env, read_state_bytes(entry_path(source, r)))
        ram_bytes = np.asarray(env.get_ram()).tobytes()
        if meta is not None:
            want_sha = (meta.get("boundary_ram_sha256") or {}).get(str(r))
            if want_sha != hashlib.sha256(ram_bytes).hexdigest():
                raise RuntimeError(f"{source.name}: R{r:03d} entry RAM mismatch vs verified window manifest")
        expected[r] = ram_bytes
    return expected


def _verify_entry(env: Any, row: int, expected: dict[int, bytes]) -> None:
    if np.asarray(env.get_ram()).tobytes() != expected[row]:
        raise RuntimeError(f"R{row:03d} entry RAM differs from replay source")


def _read_tape(source: Path, row: int) -> np.ndarray:
    acts = np.load(row_path(source, row))
    if acts.ndim != 2 or acts.shape[1] != 12 or not np.isin(acts, (0, 1)).all():
        raise ValueError(f"R{row:03d}: expected binary SNES-12 tape")
    acts = acts.astype(np.int8, copy=False)
    check_dpad(acts, f"R{row:03d}")
    return acts


_RESOURCES = ("health", "reserve_health", "missiles", "super_missiles", "power_bombs")


def _reuse_miss(end: Any, want: Any, *, start: Any = None, old: Any = None) -> str | None:
    """Allow inherited resource deficits, but never add to one or miss progression."""
    for field in ("room_id", "game_state", "door_transition", "door_def_ptr", "selected_item",
                  "max_health", "max_reserve_health", "max_missiles", "max_super_missiles",
                  "max_power_bombs", "equipped_items", "collected_items", "equipped_beams",
                  "collected_beams", "event_flags", "boss_bits"):
        if getattr(end, field) != getattr(want, field):
            return field
    for field in _RESOURCES:
        deficit = 0 if start is None else max(0, getattr(old, field) - getattr(start, field))
        if getattr(end, field) < getattr(want, field) - deficit:
            return field
    want_spark = getattr(want, "shinespark_timer", 0)
    end_spark = getattr(end, "shinespark_timer", 0)
    if isinstance(want_spark, int) and want_spark > 0 and isinstance(end_spark, int) and end_spark == 0:
        return "shinespark_timer"
    return None


def _sync_lag(env: Any, source: Path, row: int, acts: np.ndarray) -> list[np.ndarray]:
    """Retarget a donor's gameplay inputs to the live NMI cadence on a rollout.

    When $05B4 is clear the main loop hasn't requested its next NMI yet.
    Skip those donor frames and repeat the pending input on live lag frames.
    Only ordinary gameplay is eligible. Menus and door animations retain their
    original inputs. Match the final door settle if it shifts a few frames.
    """
    from retro_harness.env import read_state_bytes
    from super_metroid.ram import ADDR_DOOR_TRANSITION, ADDR_GAME_STATE, GS_ORDINARY, read_wram_u8, read_wram_u16
    from super_metroid.routes.skills.race import RolloutSession, rollout_env

    with rollout_env(RolloutSession(env)) as (trial, live):
        def lag() -> bool:
            return read_wram_u16(trial, ADDR_GAME_STATE) == GS_ORDINARY and not read_wram_u8(trial, 0x05B4)

        _load(trial, read_state_bytes(entry_path(source, row)))
        inputs = []
        final_door = False
        for i, action in enumerate(acts):
            if i == len(acts) - 1:
                final_door = bool(read_wram_u16(trial, ADDR_DOOR_TRANSITION))
            if not lag():
                inputs.append(action)
            trial.step(action)

        def retime(seq: list[np.ndarray] | np.ndarray, sync: bool) -> np.ndarray | None:
            _load(trial, live)
            out = []
            # Only trim a final transition we actually saw on the live rollout.
            in_door = False
            for i, action in enumerate(seq):
                if final_door and len(seq) - i <= 13:
                    door = bool(read_wram_u16(trial, ADDR_DOOR_TRANSITION))
                    if in_door and not door:
                        break
                    in_door = door
                while sync and lag():
                    if len(out) >= len(acts) + 12:
                        return None
                    out.append(action)
                    trial.step(action)
                out.append(action)
                trial.step(action)
            if not out or len(acts) - len(out) > 24:
                return None
            while len(out) < len(acts) + 12 and read_wram_u16(trial, ADDR_DOOR_TRANSITION):
                out.append(acts[-1])
                trial.step(acts[-1])
            return np.asarray(out, dtype=np.int8)

        variants = []
        # Gameplay sync can change a successful approach. Also race the
        # original approach with only its final transition retimed.
        for seq, sync in ((acts, False), (inputs, True)):
            tape = retime(seq, sync)
            if tape is not None and not any(np.array_equal(tape, prev) for prev in (acts, *variants)):
                variants.append(tape)
        return variants


def _try_reuse_row(env: Any, sources: tuple[Path, ...], route: Route, row: int, *,
                   sync_lag: bool = False) -> tuple[np.ndarray, str] | None:
    nxt = route.next_row(row)
    if nxt is None or route.to_room(row) is None or route.rules.get(row, {}).get("mode") != "skill":
        return None
    originals = [(source, _read_tape(source, row)) for source in sources]
    candidates = [(source, acts, False) for source, acts in originals]
    if sync_lag:
        for source, acts in originals:
            for synced in _sync_lag(env, source, row, acts):
                candidates.append((source, synced, True))
    alternatives = []
    for source, acts, synced_lag in sorted(candidates, key=lambda pair: len(pair[1])):
        result = _reuse_candidate(env, source, route, row, nxt, acts)
        if result is None:
            continue
        end, ram, miss = result
        if miss:
            # A deficit vs the donor can still beat a qualifying tape on this live entry.
            alternatives.append((source, acts, end, ram, synced_lag))
            continue
        for other, tape, leave, memory, adjusted in alternatives:
            if _reuse_miss(leave, end) is None:
                source, acts, ram, synced_lag = other, tape, memory, adjusted
                break
        _press(env, acts)
        _validate_row(env, route, row, acts)
        if not np.array_equal(env.get_ram(), ram):
            raise RuntimeError(f"R{row:03d}: reuse rollout disagrees with recording RAM")
        origin = source.name + (" (lag synced)" if synced_lag else "")
        print(f"  R{row:03d} reused {origin}", flush=True)
        return acts, origin
    return None


def _try_reuse(env: Any, sources: tuple[Path, ...], route: Route, row: int) -> np.ndarray | None:
    reused = _try_reuse_row(env, sources, route, row)
    return None if reused is None else reused[0]


def _reuse_candidate(env: Any, source: Path, route: Route, row: int, nxt: int,
                     acts: np.ndarray) -> tuple[Any, np.ndarray, str | None] | None:
    """Test on a separate rollout. A missed door or pickup must never touch the recorder."""
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_search_env
    from super_metroid.ram import GS_ORDINARY, parse_env_state

    trial = make_search_env()
    try:
        _load(trial, read_state_bytes(entry_path(source, row)))
        old = parse_env_state(trial, mode="full")
        _load(trial, read_state_bytes(entry_path(source, nxt)))
        want = parse_env_state(trial, mode="full")
        start = parse_env_state(env, mode="full")
        _load(trial, env.em.get_state())
        _press(trial, acts)
        end = parse_env_state(trial, mode="full")
        miss = _reuse_miss(end, want, start=start, old=old)
        if (start.room_id != old.room_id or end.health <= 0 or end.room_id != route.to_room(row)
                or end.game_state != GS_ORDINARY or end.door_transition or (miss and miss not in _RESOURCES)):
            print(f"  R{row:03d} {source.name} missed {miss or 'exit'}", flush=True)
            return None
        if miss:
            print(f"  R{row:03d} {source.name} needs live comparison for {miss}", flush=True)
        return end, np.array(trial.get_ram(), copy=True), miss
    finally:
        trial.close()


def _gate_changes(row: int, before: Any, after: Any) -> tuple[list[str], list[str], list[str]]:
    from super_metroid.routes.economy import missed_gates

    def misses(st: Any) -> set[str]:
        return {g.name for g in missed_gates(row, st.health, st.missiles, st.super_missiles, st.power_bombs)}

    old_m, new_m = misses(before), misses(after)
    return sorted(new_m), sorted(new_m - old_m), sorted(old_m - new_m)


def _window_delta_categories(row: int, before: Any, after: Any, *, rng_before: int | None = None,
                             rng_after: int | None = None) -> dict[str, list[str]]:
    """Classify per-row baseline-vs-candidate state differences for regression summaries."""
    cats: dict[str, list[str]] = {"inventory": [], "beams": [], "pose": [], "rng": [], "gates": []}
    for field in (*_RESOURCES, "max_health", "max_missiles", "max_super_missiles", "max_power_bombs"):
        if hasattr(before, field) and hasattr(after, field):
            old, new = getattr(before, field), getattr(after, field)
            if old != new:
                cats["inventory"].append(f"{field}={old}->{new}")
    for field in ("equipped_beams", "collected_beams", "equipped_items", "collected_items"):
        if hasattr(before, field) and hasattr(after, field):
            old, new = getattr(before, field), getattr(after, field)
            if old != new:
                cats["beams"].append(f"{field}=0x{int(old):04X}->0x{int(new):04X}")
    for field in ("selected_item", "speed_counter", "samus_x", "samus_y", "pose", "velocity_x", "velocity_y"):
        if hasattr(before, field) and hasattr(after, field):
            old, new = getattr(before, field), getattr(after, field)
            if old != new:
                cats["pose"].append(f"{field}={old}->{new}")
    if rng_before is not None and rng_after is not None and rng_before != rng_after:
        cats["rng"].append(f"RNG=0x{rng_before:04X}->0x{rng_after:04X}")
    _, new_missed, fixed = _gate_changes(row, before, after)
    cats["gates"].extend(f"NEW-MISS={name}" for name in new_missed)
    cats["gates"].extend(f"FIXED={name}" for name in fixed)
    return {k: v for k, v in cats.items() if v}


MILESTONE_CHECKPOINTS: tuple[int, ...] = (53, 68, 83, 100, 118, 122, 142, 158, 163, 173, 178, 188, 195, 202)


def summarize_window_regressions(row_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize peak lead, first row that erases it, largest giveback, milestones, and first state changes."""
    peak_lead_row: int | None = None
    peak_lead_frames = 0
    first_erased_row: int | None = None
    largest_giveback_row: int | None = None
    largest_giveback_frames = 0
    first_changed: dict[str, dict[str, Any]] = {}
    checkpoint_set = set(MILESTONE_CHECKPOINTS)
    milestones: dict[int, int] = {}
    for rec in row_records:
        r = int(rec["row"])
        delta = int(rec.get("delta_frames", 0))
        cum = int(rec.get("cumulative_delta_frames", 0))
        if r in checkpoint_set:
            milestones[r] = cum
        if cum < peak_lead_frames:
            peak_lead_frames = cum
            peak_lead_row = r
        elif peak_lead_row is not None and first_erased_row is None and cum >= 0:
            first_erased_row = r
        if peak_lead_row is not None and delta > largest_giveback_frames:
            largest_giveback_frames = delta
            largest_giveback_row = r
        changed = rec.get("changed_categories") or {}
        for cat in ("inventory", "beams", "pose", "rng", "gates"):
            if cat not in first_changed and changed.get(cat):
                first_changed[cat] = {"row": r, "changes": list(changed[cat])}
    total_delta = int(row_records[-1]["cumulative_delta_frames"]) if row_records else 0
    retained_lead_pct = (
        round(((-total_delta) / (-peak_lead_frames)) * 100.0, 1)
        if peak_lead_frames < 0
        else None
    )
    return {
        "total_delta_frames": total_delta,
        "peak_lead_row": peak_lead_row,
        "peak_lead_frames": peak_lead_frames,
        "retained_lead_pct": retained_lead_pct,
        "first_lead_erased_row": first_erased_row,
        "largest_giveback_row": largest_giveback_row,
        "largest_giveback_frames": largest_giveback_frames,
        "milestones": milestones,
        "first_changed": first_changed,
    }


def _format_regression_summary(summary: dict[str, Any]) -> str:
    parts = [f"net {summary['total_delta_frames']:+d}f"]
    if summary["peak_lead_row"] is not None:
        ret = summary.get("retained_lead_pct")
        ret_str = f", retained {ret:.1f}%" if ret is not None else ""
        parts.append(f"peak R{summary['peak_lead_row']:03d} ({summary['peak_lead_frames']:+d}f{ret_str})")
    if summary["first_lead_erased_row"] is not None:
        parts.append(f"erased@R{summary['first_lead_erased_row']:03d}")
    if summary["largest_giveback_row"] is not None:
        parts.append(f"max_giveback R{summary['largest_giveback_row']:03d} (+{summary['largest_giveback_frames']}f)")
    ms = summary.get("milestones") or {}
    if ms:
        m_tags = [f"R{int(k):03d}:{int(v):+d}f" for k, v in sorted(ms.items(), key=lambda kv: int(kv[0]))]
        parts.append("milestones[" + ",".join(m_tags) + "]")
    fc = summary.get("first_changed") or {}
    if fc:
        tags = [f"{k}@R{v['row']:03d}" for k, v in fc.items()]
        parts.append("first_diff[" + ",".join(tags) + "]")
    return " | ".join(parts)


def _window_delta(row: int, before: Any, after: Any) -> str:
    changes = []
    for field in (*_RESOURCES, "equipped_beams", "equipped_items", "collected_beams", "collected_items",
                  "boss_bits", "event_flags", "selected_item", "speed_counter",
                  "samus_x", "samus_y", "pose", "velocity_x", "velocity_y"):
        old, new = getattr(before, field), getattr(after, field)
        if old != new:
            changes.append(f"{field}={old}->{new}")
    _, new_missed, _ = _gate_changes(row, before, after)
    changes.extend(f"NEW-MISS={name}" for name in new_missed)
    return " ".join(changes)


def _window_baseline(env: Any, bank: Path, route: Route, rows: list[int], start: bytes) -> dict[int, Any]:
    """Reject stale seams before comparing against a bank's ledger."""
    from super_metroid.ram import parse_env_state, read_wram_u16

    expected = _boundaries(env, bank, route, rows)
    _load(env, start)
    baseline = {}
    for row in rows:
        acts = _read_tape(bank, row)
        _press(env, acts)
        _validate_row(env, route, row, acts)
        nxt = route.next_row(row)
        assert nxt is not None
        try:
            _verify_entry(env, nxt, expected)
        except RuntimeError as exc:
            raise RuntimeError(f"{bank.name} R{row:03d} tape: {exc}") from exc
        baseline[row] = (parse_env_state(env, mode="full"), read_wram_u16(env, RAM_RNG))
    return baseline


def _verify_window(env: Any, start: bytes, tapes: dict[int, np.ndarray], exits: dict[int, bytes]) -> dict[int, bytes]:
    """Replay recorded buttons continuously, without restoring intermediate exits."""
    em = getattr(env, "em", None)
    states: dict[int, bytes] = {}
    _load(env, start)
    for row, acts in tapes.items():
        _press(env, acts)
        if np.asarray(env.get_ram()).tobytes() != exits[row]:
            raise RuntimeError(f"R{row:03d}: recorded buttons diverge from candidate exit RAM")
        if em is not None:
            states[row] = em.get_state()
    return states


def _export_window_bank(
    dest: Path,
    *,
    source_bank: Path,
    parent_window: str | None,
    route: Route,
    start_state: bytes,
    rows: list[int],
    donors: tuple[Path, ...],
    reuse_through: int | None,
    tapes: dict[int, np.ndarray],
    verified_states: dict[int, bytes],
    row_records: list[dict[str, Any]],
    boundary_sha: dict[str, str],
    baseline_total: int,
    candidate_total: int,
    first_changed_gate: dict[str, Any] | None,
    extra_manifest: dict[str, Any] | None = None,
) -> Path:
    """Write a fresh scratch bank containing only the verified span and its manifest."""
    from retro_harness.env import write_state_bytes

    successor = route.next_row(rows[-1])
    assert successor is not None
    dest.mkdir(parents=True, exist_ok=False)
    write_state_bytes(entry_path(dest, rows[0]), start_state)
    for r in rows:
        nxt = route.next_row(r)
        assert nxt is not None
        np.save(row_path(dest, r), tapes[r])
        write_state_bytes(entry_path(dest, nxt), verified_states[r])
    manifest = {
        "schema_version": 1,
        "source_bank": source_bank.name,
        "source_bank_path": str(source_bank.resolve()),
        "parent_window": parent_window,
        "verified_start": rows[0],
        "verified_end": rows[-1],
        "successor_row": successor,
        "entry_ram_sha256": boundary_sha[str(rows[0])],
        "exit_ram_sha256": boundary_sha[str(successor)],
        "donors": [d.name for d in dict.fromkeys(donors)],
        "reuse_through": reuse_through,
        "baseline_frames": baseline_total,
        "total_frames": candidate_total,
        "delta_frames": candidate_total - baseline_total,
        "first_changed_gate": first_changed_gate,
        "regression_summary": summarize_window_regressions(row_records),
        "boundary_ram_sha256": boundary_sha,
        "rows": row_records,
    }
    if extra_manifest:
        manifest.update(extra_manifest)
    (dest / WINDOW_MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    return dest


def _prune_unverified_suffix(bank: Path, last_row: int, successor: int | None) -> None:
    """Remove any rows/states after ``last_row`` so a window bank never carries a stale suffix."""
    for p in bank.glob("v4_row_[0-9][0-9][0-9].npy"):
        if int(p.stem[-3:]) > last_row:
            p.unlink()
    cutoff = last_row if successor is None else successor
    for p in bank.glob("v4_row_[0-9][0-9][0-9]_entry.state"):
        if int(p.name[7:10]) > cutoff:
            p.unlink()


def chain(bank: Path, start: int, end: int, *, profile: Path | None = None, write: bool = False,
          offsets: tuple[int, ...] = (0,), max_delay: int = 12, replay_from: Path | None = None,
          reuse_from: tuple[Path, ...] = (), reuse_through: int | None = None, sync_lag: bool = False,
          window_check: bool = False, export_bank: Path | None = None) -> int:
    """Run rows ``start..end`` from the bank's entry for ``start``; with ``write``, store each row and exit.

    ``window_check`` verifies the bank and all requested donors, then the candidate buttons.
    With ``export_bank``, writes the verified span and per-row metadata to a fresh scratch bank.
    ``offsets`` idles that many frames before ``start`` (a reuse test, never part of the route).
    """
    from retro_harness.env import read_state_bytes
    from super_metroid.routes.controller_common import hold
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.splice.assemble import _guard_writes

    if export_bank is not None and not window_check:
        raise ValueError("--export-bank requires --window-check")
    if window_check and (write or tuple(offsets) != (0,) or replay_from is not None):
        raise ValueError("--window-check needs a dry run at offset 0 without --replay-from")
    if sync_lag and not reuse_from:
        raise ValueError("--sync-lag needs --reuse-from")
    if reuse_from and replay_from is not None:
        raise ValueError("--reuse-from cannot combine with --replay-from")
    if write and any(bank.resolve() == source.resolve() for source in reuse_from):
        raise ValueError("--reuse-from needs a separate source when writing")
    if export_bank is not None:
        if export_bank.exists():
            raise FileExistsError(f"{export_bank} exists; pick a fresh scratch bank name")
        if any(export_bank.resolve() == src.resolve() for src in (bank, *reuse_from)):
            raise ValueError("--export-bank must be a fresh scratch bank distinct from source and donors")
    if replay_from is not None and tuple(offsets) != (0,):
        raise ValueError("--replay-from requires offset 0")
    if write and tuple(offsets) != (0,):
        raise ValueError("--write only with offset 0")
    route = route_of(bank, profile)
    rows = route.span(start, end)
    if not rows:
        raise ValueError(f"{bank.name} has no rows in {start}..{end}")
    if reuse_through is not None and (not reuse_from or reuse_through not in rows):
        raise ValueError("--reuse-through needs --reuse-from and a row in the requested span")
    reuse_rows = route.span(start, reuse_through) if reuse_through is not None else rows
    if window_check and (route.imported or rows[0] != start or rows[-1] != end):
        raise ValueError("--window-check needs an exact PRKD span")
    bank_meta = read_window_manifest(bank)
    if bank_meta is not None and str(rows[0]) not in (bank_meta.get("boundary_ram_sha256") or {}):
        raise RuntimeError(
            f"{bank.name}: R{rows[0]:03d} is outside verified window "
            f"R{bank_meta['verified_start']:03d}..R{bank_meta['verified_end']:03d} "
            f"(successor R{bank_meta['successor_row']:03d})"
        )
    baseline_bank = bank
    if bank_meta is not None and not all(row_path(bank, r).exists() for r in rows):
        src_path = Path(bank_meta["source_bank_path"]) if bank_meta.get("source_bank_path") else None
        baseline_bank = src_path if src_path is not None and src_path.exists() else bank_dir(bank_meta["source_bank"])
    base = bank_lengths(baseline_bank)
    prkd = not route.imported
    prior = sum(base[r] - route.rows[r]["v8_ledger"] for r in route.span(1, rows[0] - 1) if prkd and r in base)
    start_state = read_state_bytes(entry_path(bank, rows[0]))
    env = _env()
    restore_writes = _guard_writes(env)
    total = 0
    try:
        _verify_window_entry(env, bank, rows[0], start_state)
        if window_check:
            from super_metroid.ram import parse_env_state

            baseline_start = (start_state if baseline_bank.resolve() == bank.resolve()
                              else read_state_bytes(entry_path(baseline_bank, rows[0])))
            baseline = _window_baseline(env, baseline_bank, route, rows, baseline_start)
            for donor in dict.fromkeys(reuse_from):
                if donor.resolve() != baseline_bank.resolve():
                    _window_baseline(env, donor, route, reuse_rows, read_state_bytes(entry_path(donor, start)))
            tapes: dict[int, np.ndarray] = {}
            candidate_ram: dict[int, bytes] = {}
            row_records: list[dict[str, Any]] = []
            boundary_sha: dict[str, str] = {}
            first_changed_gate: dict[str, Any] | None = None
            delta = 0
        pending = []
        expected = {}
        if replay_from is not None:
            expected = _boundaries(env, replay_from, route, rows)
            print(f"Replaying {replay_from.name} with RAM checks at every boundary", flush=True)
        for off in offsets:
            _load(env, start_state)
            if expected:
                _verify_entry(env, rows[0], expected)
            if off:
                hold(RolloutSession(env), off, reason=f"offset_{off}")
            print(f"\n=== R{rows[0]:03d}..R{rows[-1]:03d} (offset={off}, entry 0x{read_exit(env).room:04X} "
                  f"{read_exit(env).text()}) ===", flush=True)
            if window_check:
                boundary_sha[str(rows[0])] = _ram_sha256(env.get_ram())
            cum, total = prior, 0
            for r in rows:
                t0 = time.monotonic()
                nxt = route.next_row(r)
                entry_sha = _ram_sha256(env.get_ram()) if window_check else ""
                reused_from: str | None = None
                if replay_from is None:
                    reused = (_try_reuse_row(env, reuse_from, route, r, sync_lag=sync_lag)
                              if reuse_from and r in reuse_rows else None)
                    if reused is not None:
                        acts, reused_from = reused
                    else:
                        acts = run_row(env, route, r, bank, max_delay=max_delay)
                else:
                    acts = _read_tape(replay_from, r)
                    _press(env, acts)
                    _validate_row(env, route, r, acts)
                    assert nxt is not None
                    _verify_entry(env, nxt, expected)
                leave = env.em.get_state()
                n = len(acts)
                total += n
                meta = route.rows[r]
                if prkd:
                    cum += n - meta["v8_ledger"]
                was = base.get(r)
                vs_bank = f"bank {n - was:+5d}f" if was is not None else "bank   new"
                cum_text = f" | CumV8 {cum:+6d}f" if prkd else ""
                ex = read_exit(env)
                warn = ""
                if prkd:
                    from super_metroid.routes.economy import gate_warnings

                    hits = gate_warnings(r, ex.e, ex.m, ex.s, ex.pb)
                    if hits:
                        warn = "  " + " ".join(hits)
                print(f"  R{r:03d} {route.name(r)[:26]:26s} {n:5d}f ({vs_bank}{_vs_reference(meta, n)}{cum_text}) "
                      f"{ex.text()} [{time.monotonic() - t0:.1f}s]{warn}", flush=True)
                if window_check:
                    tapes[r] = acts.copy()
                    exit_ram = np.asarray(env.get_ram()).tobytes()
                    exit_sha = hashlib.sha256(exit_ram).hexdigest()
                    candidate_ram[r] = exit_ram
                    assert nxt is not None
                    boundary_sha[str(nxt)] = exit_sha
                    delta += n - base[r]
                    after = parse_env_state(env, mode="full")
                    before, rng = baseline[r]
                    missed, new_missed, fixed = _gate_changes(r, before, after)
                    if first_changed_gate is None and (new_missed or fixed):
                        first_changed_gate = {"row": r, "new_missed": new_missed, "fixed": fixed}
                    changed_cats = _window_delta_categories(r, before, after, rng_before=rng, rng_after=ex.rng)
                    row_records.append({
                        "row": r,
                        "name": route.name(r),
                        "executor": _executor_label(route, r, reused_from),
                        "frames": n,
                        "baseline_frames": base[r],
                        "delta_frames": n - base[r],
                        "cumulative_delta_frames": delta,
                        "entry_ram_sha256": entry_sha,
                        "exit_ram_sha256": exit_sha,
                        "economy": {"e": ex.e, "m": ex.m, "s": ex.s, "pb": ex.pb},
                        "equipped_beams": int(after.equipped_beams),
                        "equipped_beams_hex": f"0x{after.equipped_beams:04X}",
                        "speed_counter": int(after.speed_counter),
                        "rng": int(ex.rng),
                        "rng_hex": f"0x{ex.rng:04X}",
                        "missed_gates": missed,
                        "new_missed_gates": new_missed,
                        "fixed_gates": fixed,
                        "changed_categories": changed_cats,
                    })
                    diff_text = _window_delta(r, before, after)
                    if rng != ex.rng:
                        diff_text += f" RNG=0x{rng:04X}->0x{ex.rng:04X}"
                    print(f"    window {delta:+d}f {diff_text.strip()}".rstrip(), flush=True)
                if write:
                    if replay_from is not None or bank_meta is not None:
                        pending.append((r, acts, nxt, leave))
                    else:
                        _store_row(bank, r, acts, nxt, leave)
            if window_check:
                verified_states = _verify_window(env, start_state, tapes, candidate_ram)
                reg_summary = summarize_window_regressions(row_records)
                print(f"  Regression summary: {_format_regression_summary(reg_summary)}", flush=True)
                print("  Baseline and candidate buttons reproduced every RAM boundary (local only)")
                if export_bank is not None:
                    was_total = sum(base.get(r, 0) for r in rows)
                    _export_window_bank(
                        export_bank,
                        source_bank=baseline_bank,
                        parent_window=bank.name if bank_meta is not None else None,
                        route=route,
                        start_state=start_state,
                        rows=rows,
                        donors=reuse_from,
                        reuse_through=reuse_through,
                        tapes=tapes,
                        verified_states=verified_states,
                        row_records=row_records,
                        boundary_sha=boundary_sha,
                        baseline_total=was_total,
                        candidate_total=total,
                        first_changed_gate=first_changed_gate,
                    )
                    print(f"  Exported verified R{rows[0]:03d}..R{rows[-1]:03d} to {export_bank}", flush=True)
            if pending:
                if bank_meta is not None:
                    check_tapes = {r: acts for r, acts, _nxt, _leave in pending}
                    check_ram = {}
                    for r, _acts, _nxt, leave in pending:
                        _load(env, leave)
                        check_ram[r] = np.asarray(env.get_ram()).tobytes()
                    _verify_window(env, start_state, check_tapes, check_ram)
                    _prune_unverified_suffix(bank, rows[-1], route.next_row(rows[-1]))
                for item in pending:
                    _store_row(bank, *item)
                if bank_meta is not None:
                    updated_boundaries = {
                        k: v for k, v in (bank_meta.get("boundary_ram_sha256") or {}).items()
                        if int(k) <= rows[0]
                    }
                    _load(env, start_state)
                    updated_boundaries[str(rows[0])] = _ram_sha256(env.get_ram())
                    for r, acts, nxt, _leave in pending:
                        _press(env, acts)
                        if nxt is not None:
                            updated_boundaries[str(nxt)] = _ram_sha256(env.get_ram())
                    succ = route.next_row(rows[-1])
                    bank_meta = dict(
                        bank_meta,
                        verified_end=rows[-1],
                        successor_row=succ,
                        exit_ram_sha256=updated_boundaries[str(succ)] if succ is not None else None,
                        boundary_ram_sha256=updated_boundaries,
                    )
                    (bank / WINDOW_MANIFEST).write_text(json.dumps(bank_meta, indent=2) + "\n")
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


# ---------------------------------------------------------------- frontier race


DEFAULT_MULTI_EXIT_ROWS: tuple[int, ...] = (122, 142, 158, 163)

# Registry of (module_path, callable_name) for decision rows; extend here when adding
# new multi-exit providers (e.g. Wrecked Ship R052/R053/R058) without eager imports.
_MULTI_EXIT_PROVIDERS: dict[int, tuple[str, str]] = {
    52: ("super_metroid.routes.rooms.wrecked_ship.ws_basement", "play_ws_basement_candidates"),
    53: ("super_metroid.combat.phantoon", "play_phantoon_candidates"),
    58: ("super_metroid.routes.rooms.wrecked_ship.gravity_run", "play_attic_candidates"),
    122: ("super_metroid.combat.ridley", "play_ridley_candidates"),
    142: ("super_metroid.routes.rooms.kraid.varia_return", "play_kraid_candidates"),
    158: ("super_metroid.combat.botwoon", "play_botwoon_candidates"),
    163: ("super_metroid.combat.draygon", "play_draygon_candidates"),
}


SQUEEZE_LOG = "squeeze.json"
_GUARD_MAX = 1300  # a longer next room is a boss: its fight is re-solved, so its tape is no guard


def squeeze_rows(bank: Path, start: int, end: int, *, reuse_from: tuple[Path, ...], round_secs: float = 5.0,
                 max_rounds: int = 10, max_frames: int = 2600, jobs: int = 28) -> int:
    """Re-chain ``start..end`` into ``bank``, hill climbing every row's buttons from its real entry.

    Each row starts from the shortest ``reuse_from`` tape that still clears, or
    from its skill when none does (a boss after an RNG change). Rows longer than
    ``max_frames`` are chained but not squeezed. ``squeeze.json`` in the bank
    records every row: where its tape came from and the frames taken off. A
    squeezed tape fits its entry only: the skill alone does not reproduce it.
    Rows are stored as they finish, so a stopped run resumes at the next row.
    """
    from retro_harness.env import read_state_bytes
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.skills.squeeze import squeeze
    from super_metroid.splice.assemble import _guard_writes

    if any(bank.resolve() == source.resolve() for source in reuse_from):
        raise ValueError("squeeze writes the bank: --reuse-from needs a separate source")
    route = route_of(bank)
    old = bank_lengths(reuse_from[0])
    log_path = bank / SQUEEZE_LOG
    log: dict[str, Any] = json.loads(log_path.read_text()) if log_path.exists() else {}
    env = _env()
    restore_writes = _guard_writes(env)
    cum = 0
    try:
        _load(env, read_state_bytes(entry_path(bank, start)))
        for r in route.span(start, end):
            t0, live, nxt = time.monotonic(), env.em.get_state(), route.next_row(r)
            reused = _try_reuse_row(env, reuse_from, route, r, sync_lag=True)
            acts, origin = reused if reused is not None else (run_row(env, route, r, bank), "skill")
            dest, solved, guarded = route.to_room(r), len(acts), False
            if nxt is not None and dest is not None and len(acts) <= max_frames:
                want = parse_env_state(env, mode="full")
                ahead = _read_tape(reuse_from[0], nxt)
                follow = ahead if route.to_room(nxt) is not None and len(ahead) <= _GUARD_MAX else None
                res = squeeze(live, acts, dest, follow=follow, follow_dest=route.to_room(nxt), jobs=jobs,
                              round_secs=round_secs * min(4.0, max(1.0, len(acts) / 700)), max_rounds=max_rounds,
                              seed=r)
                guarded = res is not None and res.follow is not None
                if res is not None and res.after < len(acts):
                    _load(env, live)
                    _press(env, res.actions)
                    miss = _reuse_miss(parse_env_state(env, mode="full"), want)
                    if miss is None:
                        acts = res.actions
                    else:  # the recording core has the last word
                        print(f"  R{r:03d} squeezed tape missed {miss}; keeping {origin}", flush=True)
                        _load(env, live)
                        _press(env, acts)
            _validate_row(env, route, r, acts)
            _store_row(bank, r, acts, nxt, env.em.get_state())
            log[str(r)] = {"origin": origin, "solved": solved, "squeezed": len(acts), "guarded": guarded}
            log_path.write_text(json.dumps(log, indent=1) + "\n")
            cum += len(acts) - old[r]
            print(f"R{r:03d} {route.rows[r].get('name', '')[:24]:24s} {len(acts):5d}f ({len(acts) - old[r]:+5d} cum "
                  f"{cum:+6d}) solved {solved} via {origin}{'' if guarded else ' unguarded'} | {read_exit(env).text()} | {time.monotonic() - t0:.0f}s",
                  flush=True)
    finally:
        restore_writes()
        env.close()
    return cum


def _default_multi_exit_provider(row: int) -> Any | None:
    """Resolve the built-in multi-exit candidate generator for a PRKD decision row."""
    spec = _MULTI_EXIT_PROVIDERS.get(row)
    if spec is None:
        return None
    mod_name, attr_name = spec
    return getattr(importlib.import_module(mod_name), attr_name)


@dataclass
class _FrontierBranch:
    """One live candidate path through a multi-room window."""

    tags: tuple[str, ...]
    state: bytes
    ram_sha: str
    total_frames: int
    tapes: dict[int, np.ndarray]
    exit_ram: dict[int, bytes]
    row_records: list[dict[str, Any]]
    boundary_sha: dict[str, str]
    exit_info: Exit
    equipped_beams: int
    blue_suit: int
    speed_counter: int
    pose: int = 0


def _branch_diversity_key(b: _FrontierBranch) -> tuple[int, int, int, int, int]:
    """Strategic state bucket: beams, Super tier, PB tier, HP bucket, Blue Suit."""
    return (
        b.equipped_beams,
        min(b.exit_info.s, 8),
        min(b.exit_info.pb, 4),
        b.exit_info.e // 20,
        1 if b.blue_suit == 4 else 0,
    )


def _branch_micro_key(b: _FrontierBranch) -> tuple[int, int, int]:
    """Micro-state bucket: RNG, Samus pose, speed counter."""
    return (b.exit_info.rng, b.pose, b.speed_counter)


def prune_frontier(
    branches: list[_FrontierBranch],
    *,
    width: int = 4,
    max_slack: int = 550,
) -> list[_FrontierBranch]:
    """Deduplicate identical exits and retain fastest, resource-extrema, strategic, and micro-diverse branches."""
    if not branches:
        return []
    by_ram: dict[str, _FrontierBranch] = {}
    for b in branches:
        prev = by_ram.get(b.ram_sha)
        if prev is None or b.total_frames < prev.total_frames:
            by_ram[b.ram_sha] = b
    ordered = sorted(by_ram.values(), key=lambda b: b.total_frames)
    best_f = ordered[0].total_frames
    eligible = [b for b in ordered if b.total_frames - best_f <= max_slack]
    kept: list[_FrontierBranch] = []
    kept_shas: set[str] = set()
    seen_buckets: set[tuple[int, int, int, int, int]] = set()
    seen_micro: set[tuple[int, int, int]] = set()

    def _add(b: _FrontierBranch) -> None:
        if len(kept) >= width or b.ram_sha in kept_shas:
            return
        kept.append(b)
        kept_shas.add(b.ram_sha)
        seen_buckets.add(_branch_diversity_key(b))
        seen_micro.add(_branch_micro_key(b))

    # Pass 0: always keep fastest local exit.
    _add(eligible[0])

    # Pass 1: explicitly preserve highest useful HP, Super, and PB stock within max_slack.
    extrema: list[_FrontierBranch] = []
    for attr in ("e", "s", "pb"):
        leader_val = getattr(eligible[0].exit_info, attr)
        best_res = max(eligible, key=lambda b, a=attr: (getattr(b.exit_info, a), -b.total_frames))
        if getattr(best_res.exit_info, attr) > leader_val and best_res.ram_sha not in {x.ram_sha for x in extrema}:
            extrema.append(best_res)
    for b in sorted(extrema, key=lambda x: x.total_frames):
        _add(b)

    # Pass 2: best branch per distinct strategic (beams, S, PB, HP//20, BS) bucket.
    for b in eligible[1:]:
        if len(kept) >= width:
            break
        if b.ram_sha not in kept_shas and _branch_diversity_key(b) not in seen_buckets:
            _add(b)

    # Pass 3: distinct RNG / pose / speed_counter micro-states when width permits.
    for b in eligible[1:]:
        if len(kept) >= width:
            break
        if b.ram_sha not in kept_shas and _branch_micro_key(b) not in seen_micro:
            _add(b)

    # Pass 4: fill any remaining slots by fastest frames overall within max_slack.
    for b in eligible[1:]:
        if len(kept) >= width:
            break
        _add(b)

    return sorted(kept, key=lambda b: b.total_frames)


def race_window(
    bank: Path,
    start: int,
    end: int,
    *,
    profile: Path | None = None,
    width: int = 4,
    split_rows: tuple[int, ...] = (),
    reuse_from: tuple[Path, ...] = (),
    reuse_through: int | None = None,
    sync_lag: bool = False,
    max_delay: int = 12,
    max_slack: int = 550,
    write: bool = False,
    export_bank: Path | None = None,
    providers: dict[int, Any] | None = None,
) -> dict[str, Any]:
    """Race multiple competitive exits across ``start..end`` and select the true chained winner."""
    from retro_harness.env import read_state_bytes
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.economy import gate_cost
    from super_metroid.splice.assemble import _guard_writes

    if export_bank is not None and export_bank.exists():
        raise FileExistsError(f"{export_bank} exists; pick a fresh scratch bank name")
    if write and any(bank.resolve() == src.resolve() for src in reuse_from):
        raise ValueError("--reuse-from needs a separate source when writing")
    route = route_of(bank, profile)
    rows = route.span(start, end)
    if not rows:
        raise ValueError(f"{bank.name} has no rows in {start}..{end}")
    reuse_rows = set(route.span(start, reuse_through) if reuse_through is not None else rows)
    active_splits = set(split_rows) if split_rows else (set(DEFAULT_MULTI_EXIT_ROWS) & set(rows))
    if providers:
        active_splits |= (set(providers) & set(rows))
    base = bank_lengths(bank)
    start_state = read_state_bytes(entry_path(bank, rows[0]))
    env = _env()
    restore_writes = _guard_writes(env)
    try:
        baseline = _window_baseline(env, bank, route, rows, start_state)
        _load(env, start_state)
        entry_sha = _ram_sha256(env.get_ram())
        st0 = parse_env_state(env, mode="full")
        ex0 = read_exit(env)
        frontier: list[_FrontierBranch] = [
            _FrontierBranch(
                tags=(),
                state=start_state,
                ram_sha=entry_sha,
                total_frames=0,
                tapes={},
                exit_ram={},
                row_records=[],
                boundary_sha={str(rows[0]): entry_sha},
                exit_info=ex0,
                equipped_beams=int(st0.equipped_beams),
                blue_suit=int(env.get_ram()[0x0B3F]),
                speed_counter=int(st0.speed_counter),
                pose=int(st0.pose),
            )
        ]
        print(
            f"\n=== RACE R{rows[0]:03d}..R{rows[-1]:03d} (width={width}, splits={sorted(active_splits)}, "
            f"entry 0x{ex0.room:04X} {ex0.text()} beams=0x{st0.equipped_beams:04X}) ===",
            flush=True,
        )
        for r in rows:
            t0 = time.monotonic()
            nxt = route.next_row(r)
            assert nxt is not None
            next_frontier: list[_FrontierBranch] = []
            provider = (providers or {}).get(r) if providers and r in providers else (
                _default_multi_exit_provider(r) if r in active_splits else None
            )
            for bi, br in enumerate(frontier):
                cands: list[tuple[str, np.ndarray, bytes]] = []
                if provider is not None:
                    _load(env, br.state)
                    try:
                        cands.extend(provider(env, max_candidates=width))
                    except TypeError:
                        cands.extend(provider(env))
                    # At split rows, also race any qualifying donor tape alongside live candidates.
                    if reuse_from and r in reuse_rows:
                        _load(env, br.state)
                        reused = _try_reuse_row(env, reuse_from, route, r, sync_lag=sync_lag)
                        if reused is not None:
                            acts_r, origin_r = reused
                            cands.append((f"reuse:{origin_r}", acts_r, env.em.get_state()))
                else:
                    _load(env, br.state)
                    reused = (_try_reuse_row(env, reuse_from, route, r, sync_lag=sync_lag)
                              if reuse_from and r in reuse_rows else None)
                    if reused is not None:
                        acts_r, origin_r = reused
                        cands.append((f"reuse:{origin_r}", acts_r, env.em.get_state()))
                    else:
                        try:
                            acts_l = run_row(env, route, r, bank, max_delay=max_delay)
                            cands.append((_executor_label(route, r, None), acts_l, env.em.get_state()))
                        except (RuntimeError, TimeoutError) as exc:
                            print(f"  [R{r:03d} branch {bi} failed: {exc}]", flush=True)
                            continue
                for tag, acts, leave in cands:
                    _load(env, leave)
                    try:
                        _validate_row(env, route, r, acts)
                    except (RuntimeError, ValueError):
                        continue
                    exit_ram = np.asarray(env.get_ram()).tobytes()
                    exit_sha = hashlib.sha256(exit_ram).hexdigest()
                    ex = read_exit(env)
                    after = parse_env_state(env, mode="full")
                    before, rng_b = baseline[r]
                    missed, new_missed, fixed = _gate_changes(r, before, after)
                    changed_cats = _window_delta_categories(r, before, after, rng_before=rng_b, rng_after=ex.rng)
                    n = len(acts)
                    was = base[r]
                    prev_cum = br.row_records[-1]["cumulative_delta_frames"] if br.row_records else 0
                    cum_delta = prev_cum + (n - was)
                    rec = {
                        "row": r,
                        "name": route.name(r),
                        "executor": tag,
                        "frames": n,
                        "baseline_frames": was,
                        "delta_frames": n - was,
                        "cumulative_delta_frames": cum_delta,
                        "entry_ram_sha256": br.ram_sha,
                        "exit_ram_sha256": exit_sha,
                        "economy": {"e": ex.e, "m": ex.m, "s": ex.s, "pb": ex.pb},
                        "equipped_beams": int(after.equipped_beams),
                        "equipped_beams_hex": f"0x{after.equipped_beams:04X}",
                        "speed_counter": int(after.speed_counter),
                        "rng": int(ex.rng),
                        "rng_hex": f"0x{ex.rng:04X}",
                        "missed_gates": missed,
                        "new_missed_gates": new_missed,
                        "fixed_gates": fixed,
                        "changed_categories": changed_cats,
                    }
                    next_frontier.append(
                        _FrontierBranch(
                            tags=(*br.tags, f"R{r:03d}:{tag}") if provider is not None else br.tags,
                            state=leave,
                            ram_sha=exit_sha,
                            total_frames=br.total_frames + n,
                            tapes={**br.tapes, r: acts.copy()},
                            exit_ram={**br.exit_ram, r: exit_ram},
                            row_records=[*br.row_records, rec],
                            boundary_sha={**br.boundary_sha, str(nxt): exit_sha},
                            exit_info=ex,
                            equipped_beams=int(after.equipped_beams),
                            blue_suit=int(env.get_ram()[0x0B3F]),
                            speed_counter=int(after.speed_counter),
                            pose=int(after.pose),
                        )
                    )
            if not next_frontier:
                raise RuntimeError(f"race_window: all branches failed at R{r:03d}")
            frontier = prune_frontier(next_frontier, width=width, max_slack=max_slack)
            best_b = frontier[0]
            base_cum = sum(base[x] for x in rows if x <= r)
            print(
                f"  R{r:03d} {route.name(r)[:24]:24s} kept {len(frontier)}/{len(next_frontier)} "
                f"best={best_b.total_frames}f ({best_b.total_frames - base_cum:+d}f) "
                f"{best_b.exit_info.text()} 0x{best_b.equipped_beams:04X} [{time.monotonic() - t0:.1f}s]",
                flush=True,
            )
            if len(frontier) > 1 and r in active_splits:
                for fi, fb in enumerate(frontier):
                    print(
                        f"    #{fi + 1}: {fb.total_frames}f ({fb.total_frames - base_cum:+d}f) "
                        f"{fb.exit_info.text()} 0x{fb.equipped_beams:04X} BS={fb.blue_suit} "
                        f"{' -> '.join(fb.tags)}",
                        flush=True,
                    )

        was_total = sum(base[r] for r in rows)
        end_row = rows[-1]
        scored = sorted(
            frontier,
            key=lambda b: (
                b.total_frames + int(gate_cost(end_row, (b.exit_info.e, b.exit_info.m, b.exit_info.s, b.exit_info.pb))),
                b.total_frames,
                -(b.exit_info.e + 15 * b.exit_info.s + 10 * b.exit_info.pb),
            ),
        )
        print(f"\n=== FINALISTS R{rows[0]:03d}..R{end_row:03d} (baseline {was_total}f) ===", flush=True)
        finalist_summaries: list[dict[str, Any]] = []
        for idx, b in enumerate(scored):
            reg = summarize_window_regressions(b.row_records)
            gc = int(gate_cost(end_row, (b.exit_info.e, b.exit_info.m, b.exit_info.s, b.exit_info.pb)))
            finalist_summaries.append({
                "rank": idx + 1,
                "tags": list(b.tags),
                "total_frames": b.total_frames,
                "delta_frames": b.total_frames - was_total,
                "end_gate_cost": gc,
                "exit": {
                    "e": b.exit_info.e, "m": b.exit_info.m, "s": b.exit_info.s, "pb": b.exit_info.pb,
                    "beams": f"0x{b.equipped_beams:04X}", "bs": b.blue_suit, "rng": f"0x{b.exit_info.rng:04X}",
                },
                "regression_summary": reg,
            })
            print(
                f"  #{idx + 1}: {b.total_frames}f ({b.total_frames - was_total:+d}f, gate_pen={gc}f) "
                f"{b.exit_info.text()} 0x{b.equipped_beams:04X} | {_format_regression_summary(reg)} | "
                f"{' -> '.join(b.tags) or 'default'}",
                flush=True,
            )

        winner = scored[0]
        verified_states = _verify_window(env, start_state, winner.tapes, winner.exit_ram)
        print("  Winner continuous button replay verified at every RAM boundary", flush=True)
        first_changed_gate = None
        for rec in winner.row_records:
            if rec["new_missed_gates"] or rec["fixed_gates"]:
                first_changed_gate = {
                    "row": rec["row"],
                    "new_missed": rec["new_missed_gates"],
                    "fixed": rec["fixed_gates"],
                }
                break
        if export_bank is not None:
            _export_window_bank(
                export_bank,
                source_bank=bank,
                parent_window=None,
                route=route,
                start_state=start_state,
                rows=rows,
                donors=reuse_from,
                reuse_through=reuse_through,
                tapes=winner.tapes,
                verified_states=verified_states,
                row_records=winner.row_records,
                boundary_sha=winner.boundary_sha,
                baseline_total=was_total,
                candidate_total=winner.total_frames,
                first_changed_gate=first_changed_gate,
                extra_manifest={"race_finalists": finalist_summaries, "race_split_rows": sorted(active_splits)},
            )
            print(f"  Exported verified race winner to {export_bank}", flush=True)
        if write:
            for r in rows:
                nxt = route.next_row(r)
                _store_row(bank, r, winner.tapes[r], nxt, verified_states[r])
            print(f"  Wrote verified race winner R{rows[0]:03d}..R{end_row:03d} to {bank}", flush=True)
        return {
            "baseline_frames": was_total,
            "winner_frames": winner.total_frames,
            "delta_frames": winner.total_frames - was_total,
            "winner_tags": list(winner.tags),
            "finalists": finalist_summaries,
        }
    finally:
        restore_writes()
        env.close()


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
    route = route_of(new)
    names = route.rows
    prkd = not route.imported
    gate_warnings_fn = None
    if prkd and economy:
        from super_metroid.routes.economy import gate_warnings as gate_warnings_fn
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
                if gate_warnings_fn is not None:
                    now_bad = set(gate_warnings_fn(r, ea[r].e, ea[r].m, ea[r].s, ea[r].pb))
                    old_bad = set(gate_warnings_fn(r, eb[r].e, eb[r].m, eb[r].s, eb[r].pb))
                    for tag in sorted(now_bad):
                        eco += f"  {tag}" + (" [NEW]" if tag not in old_bad else "")
                    for tag in sorted(old_bad - now_bad):
                        eco += f"  [FIXED {tag[1:]}]"
            name = str(names.get(r, {}).get("name") or "")
            print(f"R{r:03d} {name[:24]:24s} {a[r]:5d} was {b[r]:5d} {d:+5d}  cum {cum:+6d}{eco}")
    ta = sum(a.get(r, 0) for r in range(lo, hi + 1))
    print(f"R{lo:03d}..R{hi:03d}: {ta}f ({ta / 60:.2f}s) vs {ta - cum}f: {cum:+d}f ({cum / 60:+.2f}s)")
    return cum


def zeni_gaps(bank: Path, lo: int = 1, hi: int | None = None, *, top: int = 25,
              economy: bool = False) -> list[dict[str, Any]]:
    """Rank PRKD bank rows against WR + multi-VOD ShinyZeni spread, WR-luck, stock & fastest clips."""
    from super_metroid.routes.economy import gate_warnings, load_zeni_ledger

    route, lens, ledger = route_of(bank), bank_lengths(bank), load_zeni_ledger()
    if route.imported:
        raise ValueError(f"{bank.name}: zeni gap view applies to PRKD banks")
    ex: dict[int, Exit] = {}
    if economy:
        env = _env()
        try:
            ex = exits(env, bank, route)
        finally:
            env.close()
    rows = route.span(lo, hi)
    scored: list[dict[str, Any]] = []
    max_runs = max((st.runs for st in ledger.values()), default=0)
    for r in rows:
        if r not in lens or "wr" not in route.rows[r]:
            continue
        matched = lens[r] + route.rows[r].get("settle_offset", 0)
        gap = matched - route.rows[r]["wr"]
        st = ledger.get(r)
        fast = st.fastest_vod() if st else None
        rec = {
            "row": r,
            "name": route.name(r),
            "frames": matched,
            "raw_frames": lens[r],
            "wr": route.rows[r]["wr"],
            "gap": gap,
            "runs": st.runs if st else 0,
            "spread_s": st.rta_trimmed_spread_s if st else None,
            "full_spread_s": st.rta_spread_s if st else None,
            "wr_luck_s": st.wr_luck_s if st else None,
            "class": st.variability if st else "-",
            "zeni_exit": st.stock_str("out") if st else "-",
            "clip": f"{fast[0]}@{fast[1]:.0f}s({fast[2]:.2f}s)" if fast else "-",
            "exit": ex.get(r),
        }
        scored.append(rec)
    scored.sort(key=lambda d: d["gap"], reverse=True)
    net = sum(d["gap"] for d in scored)
    det_loss = sum(d["gap"] for d in scored if d["gap"] > 0 and d["class"] == "deterministic")
    det_n = sum(1 for d in scored if d["gap"] > 0 and d["class"] == "deterministic")
    print(f"{bank.name} R{rows[0]:03d}..R{rows[-1]:03d} ({max_runs}-VOD Zeni): net {net:+d}f matched vs WR "
          f"(det p90-10<=1s losses: +{det_loss}f across {det_n} rows)")
    for d in scored[:top]:
        sp = f"±{d['spread_s']:4.1f}s" if d["spread_s"] is not None else "   n/a"
        lk = f"WR{d['wr_luck_s']:+5.1f}s" if d["wr_luck_s"] is not None else "WR  n/a"
        ex_str = ""
        if d["exit"] is not None:
            e = d["exit"]
            warns = gate_warnings(d["row"], e.e, e.m, e.s, e.pb)
            ex_str = f"  ours {e.e}/{e.m}/{e.s}/{e.pb}" + (f" {' '.join(warns)}" if warns else "")
        print(f"R{d['row']:03d} {d['name'][:22]:22s} {d['gap']:+5d}f ({d['frames']:4d}/{d['wr']:4d}) "
              f"p90 {sp} {d['class'][:5]:5s} {lk} zeni:{d['zeni_exit']:14s} {d['clip']}{ex_str}")
    return scored


_RELEASE_BANK_RE = re.compile(r"^prkd_v(\d+)(?:_(?:pass|p)(\d+)|([bc]))?_rows$")
_PRKD_VER_RE = re.compile(r"^prkd_v(\d+)")
_PROGRESSION_FIELDS: tuple[str, ...] = (
    "room_id", "game_state", "door_transition", "door_def_ptr",
    "max_health", "max_reserve_health", "max_missiles", "max_super_missiles", "max_power_bombs",
    "equipped_items", "collected_items", "collected_beams", "event_flags", "boss_bits",
)


def _donor_canonical_rank(path: Path) -> tuple[int, int, int, str]:
    """Prefer newest canonical release/pass banks over scratch forks when deduplicating identical tapes."""
    name = path.name
    m = _RELEASE_BANK_RE.match(name)
    if m:
        ver = int(m.group(1))
        sub = int(m.group(2)) if m.group(2) else ({"b": 1, "c": 2}.get(m.group(3) or "", 0))
        return (0, -ver, -sub, name)
    m2 = _PRKD_VER_RE.match(name)
    if m2:
        return (1, -int(m2.group(1)), 0, name)
    if name.startswith("v14_"):
        return (1, -14, 0, name)
    return (2, 0, 0, name)


def discover_historical_banks(
    target_bank: Path,
    *,
    scratch_dir: Path | None = None,
    min_version: int = 8,
    exclude_prefixes: tuple[str, ...] = (),
) -> tuple[Path, ...]:
    """Auto-discover complete 202-row PRKD donor banks under ``scratch_dir``."""
    root = scratch_dir or SCRATCH_STATE_DIR
    target_resolved = target_bank.resolve()
    found: list[Path] = []
    if not root.is_dir():
        return ()
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.resolve() == target_resolved:
            continue
        if (d / MANIFEST).exists() or (d / WINDOW_MANIFEST).exists():
            continue
        name = d.name
        if "bad" in name.lower():
            continue
        if any(name.startswith(pref) for pref in exclude_prefixes):
            continue
        m = _PRKD_VER_RE.match(name)
        if m and int(m.group(1)) < min_version:
            continue
        lens = bank_lengths(d, LAST_ROW)
        if len(lens) != LAST_ROW:
            continue
        if not all(entry_path(d, r).exists() for r in range(1, LAST_ROW + 1)):
            continue
        found.append(d)
    found.sort(key=_donor_canonical_rank)
    return tuple(found)


def _progression_compatible(cand: Any, target: Any) -> bool:
    return all(getattr(cand, field) == getattr(target, field) for field in _PROGRESSION_FIELDS)


def _read_state_bytes(path: Path) -> bytes:
    from retro_harness.env import read_state_bytes

    return read_state_bytes(path)


def _parse_full_state(env: Any) -> Any:
    from super_metroid.ram import parse_env_state

    return parse_env_state(env, mode="full")


def _exit_dict(ex: Exit, st: Any) -> dict[str, Any]:
    return {
        "e": int(ex.e),
        "m": int(ex.m),
        "s": int(ex.s),
        "pb": int(ex.pb),
        "beams": int(st.equipped_beams),
        "beams_hex": f"0x{int(st.equipped_beams):04X}",
        "rng": int(ex.rng),
        "rng_hex": f"0x{int(ex.rng):04X}",
    }


def _scan_historical_chunk(
    bank: Path,
    profile: Path | None,
    donor_list: tuple[Path, ...],
    rows: list[int],
    *,
    sync_lag: bool,
    min_gain: int,
) -> list[dict[str, Any]]:
    """Scan a slice of rows in a single emulator process."""
    route = route_of(bank, profile)
    target_lens = bank_lengths(bank, LAST_ROW)
    donor_lens: dict[Path, dict[int, int]] = {d: bank_lengths(d, LAST_ROW) for d in donor_list}
    max_trim = 13 if sync_lag else 0
    out: list[dict[str, Any]] = []
    env = _env()
    try:
        for r in rows:
            tlen = target_lens[r]
            hist_candidates = [
                (donor_lens[d][r], d) for d in donor_list if r in donor_lens[d]
            ]
            hist_candidates.sort(key=lambda pair: (pair[0], _donor_canonical_rank(pair[1])))
            hist_best_len, hist_best_bank = (hist_candidates[0] if hist_candidates else (tlen, bank))

            rec: dict[str, Any] = {
                "row": r,
                "name": route.name(r),
                "target_frames": tlen,
                "hist_best_frames": hist_best_len,
                "hist_best_bank": hist_best_bank.name,
                "hist_best_delta": hist_best_len - tlen,
                "replay_ok": False,
                "replay_mode": None,
                "replay_bank": None,
                "replay_frames": None,
                "delta_frames": 0,
                "saved_frames": 0,
                "target_exit": None,
                "replay_exit": None,
                "beam_match": None,
                "rng_diff": None,
                "non_worse_resources": None,
                "new_missed_gates": [],
                "fixed_gates": [],
                "tradeoff": None,
            }

            nxt = route.next_row(r)
            if nxt is None or route.to_room(r) is None or not entry_path(bank, r).exists() or not entry_path(bank, nxt).exists():
                out.append(rec)
                continue

            cutoff = tlen - min_gain + max_trim
            eligible_donors = [(flen, d) for flen, d in hist_candidates if flen <= cutoff]
            if not eligible_donors:
                out.append(rec)
                continue

            # Deduplicate identical tape payloads (keeping canonical bank name per SHA-256).
            target_sha = hashlib.sha256(row_path(bank, r).read_bytes()).hexdigest()
            seen_tapes: set[str] = {target_sha}
            unique_donors: list[tuple[int, Path]] = []
            for flen, d in eligible_donors:
                if not entry_path(d, r).exists() or not entry_path(d, nxt).exists():
                    continue
                sha = hashlib.sha256(row_path(d, r).read_bytes()).hexdigest()
                if sha in seen_tapes:
                    continue
                seen_tapes.add(sha)
                unique_donors.append((flen, d))

            if not unique_donors:
                out.append(rec)
                continue

            entry_bytes = _read_state_bytes(entry_path(bank, r))
            _load(env, _read_state_bytes(entry_path(bank, nxt)))
            target_ex = read_exit(env)
            target_st = _parse_full_state(env)
            rec["target_exit"] = _exit_dict(target_ex, target_st)

            best_compat: tuple[tuple[int, int], dict[str, Any]] | None = None
            best_tradeoff: tuple[int, dict[str, Any]] | None = None

            for flen, d in unique_donors:
                # Prune once we already have a beam-matching strict recovery no remaining donor can beat.
                if best_compat is not None and best_compat[0][0] == 0:
                    if flen - max_trim >= best_compat[0][1]:
                        break
                _load(env, entry_bytes)
                with contextlib.redirect_stdout(io.StringIO()):
                    reused = _try_reuse_row(env, (d,), route, r, sync_lag=sync_lag)
                if reused is None:
                    continue
                acts, origin = reused
                n = len(acts)
                saved = tlen - n
                if saved < min_gain:
                    continue
                cand_ex = read_exit(env)
                cand_st = _parse_full_state(env)
                if not _progression_compatible(cand_st, target_st):
                    continue
                _, new_missed, fixed = _gate_changes(r, target_st, cand_st)
                non_worse = all(getattr(cand_st, f) >= getattr(target_st, f) for f in _RESOURCES)
                beam_match = int(cand_st.equipped_beams) == int(target_st.equipped_beams)
                rng_diff = int(cand_ex.rng) != int(target_ex.rng)
                mode = "sync-lag" if "(lag synced)" in origin else "direct"
                cand_info = {
                    "replay_mode": mode,
                    "replay_bank": d.name,
                    "replay_frames": n,
                    "delta_frames": n - tlen,
                    "saved_frames": saved,
                    "replay_exit": _exit_dict(cand_ex, cand_st),
                    "beam_match": beam_match,
                    "rng_diff": rng_diff,
                    "non_worse_resources": non_worse,
                    "new_missed_gates": new_missed,
                    "fixed_gates": fixed,
                }
                if non_worse and not new_missed:
                    rank_key = (0 if beam_match else 1, n)
                    if best_compat is None or rank_key < best_compat[0]:
                        best_compat = (rank_key, cand_info)
                elif not new_missed:
                    if best_tradeoff is None or n < best_tradeoff[0]:
                        best_tradeoff = (n, cand_info)

            if best_compat is not None:
                rec["replay_ok"] = True
                rec.update(best_compat[1])
            if best_tradeoff is not None:
                rec["tradeoff"] = best_tradeoff[1]
            out.append(rec)
    finally:
        env.close()
    return out


def scan_historical_best(
    bank: Path,
    lo: int = 1,
    hi: int | None = None,
    *,
    donors: tuple[Path, ...] = (),
    sync_lag: bool = False,
    min_gain: int = 1,
    top: int = 40,
    profile: Path | None = None,
    scratch_dir: Path | None = None,
    exclude_prefixes: tuple[str, ...] = (),
    jobs: int = 1,
    json_out: Path | None = None,
) -> list[dict[str, Any]]:
    """Scan historical PRKD banks for faster compatible row tapes replayed from ``bank``'s live entries."""
    route = route_of(bank, profile)
    if route.imported:
        raise ValueError(f"{bank.name}: historical scanner applies to PRKD banks")
    donor_list = (
        tuple(dict.fromkeys(donors))
        if donors
        else discover_historical_banks(bank, scratch_dir=scratch_dir, exclude_prefixes=exclude_prefixes)
    )
    target_lens = bank_lengths(bank, LAST_ROW)
    donor_lens: dict[Path, dict[int, int]] = {d: bank_lengths(d, LAST_ROW) for d in donor_list}
    rows = [r for r in route.span(lo, hi) if r > route.boot and r in target_lens]
    if not rows:
        return []

    n_workers = max(1, min(int(jobs), len(rows)))
    if n_workers == 1:
        results = _scan_historical_chunk(
            bank, profile, donor_list, rows, sync_lag=sync_lag, min_gain=min_gain,
        )
    else:
        max_trim = 13 if sync_lag else 0
        # Balance worker chunks by estimated candidate frames (longest-processing-time first).
        weights = []
        for r in rows:
            cutoff = target_lens[r] - min_gain + max_trim
            w = sum(donor_lens[d][r] for d in donor_list if r in donor_lens[d] and donor_lens[d][r] <= cutoff)
            weights.append((w, r))
        weights.sort(reverse=True)
        buckets: list[list[int]] = [[] for _ in range(n_workers)]
        loads = [0] * n_workers
        for w, r in weights:
            idx = min(range(n_workers), key=loads.__getitem__)
            buckets[idx].append(r)
            loads[idx] += max(w, 1)
        results = []
        with ProcessPoolExecutor(max_workers=n_workers) as pool:
            futs = [
                pool.submit(
                    _scan_historical_chunk, bank, profile, donor_list, sorted(b),
                    sync_lag=sync_lag, min_gain=min_gain,
                )
                for b in buckets if b
            ]
            for fut in futs:
                results.extend(fut.result())
        results.sort(key=lambda d: d["row"])

    compat = sorted([r for r in results if r["replay_ok"]], key=lambda d: (-d["saved_frames"], d["row"]))
    tradeoffs = sorted(
        [r for r in results if not r["replay_ok"] and r["tradeoff"] is not None],
        key=lambda d: (-d["tradeoff"]["saved_frames"], d["row"]),
    )
    gross_compat = sum(d["saved_frames"] for d in compat)
    gross_hist = sum(-d["hist_best_delta"] for d in results if d["hist_best_delta"] < 0)
    print(
        f"{bank.name} R{rows[0]:03d}..R{rows[-1]:03d} vs {len(donor_list)} historical banks "
        f"(sync_lag={sync_lag}, min_gain={min_gain}f): "
        f"{len(compat)} compatible recoveries (-{gross_compat}f gross), "
        f"{len(tradeoffs)} resource-tradeoff replays, "
        f"fastest-ever ceiling -{gross_hist}f",
        flush=True,
    )
    for d in compat[:top]:
        te, re_ = d["target_exit"], d["replay_exit"]
        bm = "beam=OK" if d["beam_match"] else f"beam={te['beams_hex']}->{re_['beams_hex']}"
        rng_s = f"RNG:{te['rng_hex']}->{re_['rng_hex']}" if d["rng_diff"] else "RNG=same"
        fix_s = f" FIXED={','.join(d['fixed_gates'])}" if d["fixed_gates"] else ""
        print(
            f"  R{d['row']:03d} {d['name'][:22]:22s} {d['delta_frames']:+5d}f "
            f"({d['replay_frames']:4d} was {d['target_frames']:4d}) [{d['replay_mode']:8s}] "
            f"{d['replay_bank'][:28]:28s} "
            f"E/M/S/PB {re_['e']}/{re_['m']}/{re_['s']}/{re_['pb']} "
            f"(was {te['e']}/{te['m']}/{te['s']}/{te['pb']}) {bm} {rng_s}{fix_s}",
            flush=True,
        )
    if tradeoffs:
        print(f"  --- Resource-tradeoff replays (zero new gate misses, lower E/M/S/PB): {len(tradeoffs)} ---", flush=True)
        for d in tradeoffs[:min(15, top)]:
            tr = d["tradeoff"]
            te, re_ = d["target_exit"], tr["replay_exit"]
            bm = "beam=OK" if tr["beam_match"] else f"beam={te['beams_hex']}->{re_['beams_hex']}"
            print(
                f"  R{d['row']:03d} {d['name'][:22]:22s} {tr['delta_frames']:+5d}f "
                f"({tr['replay_frames']:4d} was {d['target_frames']:4d}) [{tr['replay_mode']:8s}] "
                f"{tr['replay_bank'][:28]:28s} "
                f"E/M/S/PB {re_['e']}/{re_['m']}/{re_['s']}/{re_['pb']} "
                f"(was {te['e']}/{te['m']}/{te['s']}/{te['pb']}) {bm}",
                flush=True,
            )

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "bank": bank.name,
            "rows": [rows[0], rows[-1]],
            "donor_count": len(donor_list),
            "donors": [d.name for d in donor_list],
            "sync_lag": sync_lag,
            "min_gain": min_gain,
            "compatible_count": len(compat),
            "gross_compatible_saved_frames": gross_compat,
            "tradeoff_count": len(tradeoffs),
            "fastest_ever_ceiling_frames": gross_hist,
            "compatible": compat,
            "tradeoffs": tradeoffs,
            "all_rows": results,
        }
        json_out.write_text(json.dumps(payload, indent=2) + "\n")
    return results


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
    meta = read_window_manifest(bank)
    if meta is not None and lo is None and hi is None:
        lo, hi = int(meta["verified_start"]), int(meta["verified_end"])
    rows = [r for r in route.span(lo, hi) if r > route.boot]
    if meta is not None and (rows[0] < int(meta["verified_start"]) or rows[-1] > int(meta["verified_end"])):
        raise RuntimeError(
            f"{bank.name}: R{rows[0]:03d}..R{rows[-1]:03d} outside verified window "
            f"R{meta['verified_start']:03d}..R{meta['verified_end']:03d}"
        )
    env = _env()
    bad: list[tuple[int, int]] = []
    try:
        boundaries = (meta.get("boundary_ram_sha256") or {}) if meta is not None else {}
        for r in rows:
            nxt = route.next_row(r)
            if nxt is None:
                break
            _load(env, read_state_bytes(entry_path(bank, nxt)))
            want = np.array(env.get_ram(), copy=True)
            if meta is not None and boundaries.get(str(nxt)) != _ram_sha256(want):
                raise RuntimeError(f"{bank.name}: R{nxt:03d} entry RAM mismatch vs verified window manifest")
            _load(env, read_state_bytes(entry_path(bank, r)))
            if meta is not None and boundaries.get(str(r)) != _ram_sha256(env.get_ram()):
                raise RuntimeError(f"{bank.name}: R{r:03d} entry RAM mismatch vs verified window manifest")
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
