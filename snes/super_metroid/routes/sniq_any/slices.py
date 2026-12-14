"""Export and load per-row Sniq #3653M TAS slices and run Clean tas_follow legs.

Unlike single-visit room slices keyed only by room ID, Sniq Any% visits several
rooms multiple times (e.g. ``0x9BC8``, ``0x9AD9``, ``0xA011``, ``0xA253``,
``0xA293``) and has a self-door on row 43 (``0x9AD9 -> 0x9AD9``). Slices are
therefore named ``r{row:03d}_{room:04X}.json`` and cut directly from the
stride-1 oracle series using ``docs/routes/sniq_any_route.json`` frame windows.

Pickup rooms (Reserve Tank, Early Supers, Etecoons, Main Shaft PB, Charge Beam,
X-Ray Scope, Varia Suit) use :func:`follow_pickup_leg`, which splits cleanly
around the 400-frame frozen item message box so lookahead never wastes cycles
expanding frozen frames.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from retro_harness.fastcore.pool import SearchContext, get_pool
from super_metroid.dev.common import SearchEnvFactory, env_rom_path, rollout_jobs, state_backend
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import require_room
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.tas_follow import (
    FIELDS,
    Finish,
    Follow,
    Replay,
    Seed,
    TasRoom,
    _follow,
    _live,
    _through_door,
    _u16,
    _wram,
    cost,
    movie_motion,
    pad_action,
    play_tas_room,
)
from super_metroid.routes.sniq_any import ORACLE_SERIES_PATH, ROUTE_PLAN_PATH, SLICES_DIR

MOVIE_NAME = "sniq_any_3653M.lsmv"
_MASK_LR = (1 << 9) | (1 << 8)
_MASK_UD = (1 << 11) | (1 << 10)
_MASK_SELECT = 1 << 13

# Lean, console-legal chord and shift sets tuned for 4-worker fastcore searches.
FAST_CHORDS: tuple[str, ...] = (
    "-", "L", "R", "L+B", "R+B", "L+A+B", "R+A+B", "A", "D", "X",
    "L+B+X", "R+B+X", "D+A", "R+A", "L+A", "Y", "SELECT",
)
FAST_SHIFTS: tuple[int, ...] = (-3, -1, 0, 1, 3)


def sanitize_pad(word: int) -> int:
    """Clear console-illegal opposing D-pad pairs (L+R, U+D) so tapes stay legal."""
    if (word & _MASK_LR) == _MASK_LR:
        word &= ~_MASK_LR
    if (word & _MASK_UD) == _MASK_UD:
        word &= ~_MASK_UD
    return word


def slice_path(row: int, room: int, slices_dir: Path = SLICES_DIR) -> Path:
    return slices_dir / f"r{row:03d}_{room:04X}.json"


def load_route_plan(plan_path: Path = ROUTE_PLAN_PATH) -> dict[str, Any]:
    return json.loads(plan_path.read_text(encoding="utf-8"))


def export_row_slices(
    rows: Sequence[int],
    *,
    plan_path: Path = ROUTE_PLAN_PATH,
    series_path: Path = ORACLE_SERIES_PATH,
    out_dir: Path = SLICES_DIR,
) -> list[Path]:
    """Cut per-row slices for ``rows`` (1-based leg row numbers) from ``series.jsonl``."""
    plan = load_route_plan(plan_path)
    legs = plan["legs"]
    wanted: dict[int, tuple[int, int, int]] = {}
    min_frame, max_frame = 10**9, -1
    for row in rows:
        leg = legs[row - 1]
        start, end = int(leg["reference_frames"][0]), int(leg["reference_frames"][1])
        room = int(leg["from_room"], 16)
        wanted[row] = (room, start, end)
        min_frame = min(min_frame, start)
        max_frame = max(max_frame, end)

    by_frame: dict[int, dict[str, Any]] = {}
    with series_path.open(encoding="utf-8") as handle:
        for line in handle:
            item = json.loads(line)
            frame = int(item["frame"])
            if frame < min_frame:
                continue
            if frame > max_frame:
                break
            by_frame[frame] = item

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for row in sorted(wanted):
        room, start, end = wanted[row]
        seq = [by_frame[f] for f in range(start, end + 1)]
        if seq[0]["room_id"] != room or seq[0]["gs"] != 8:
            raise ValueError(f"row {row}: frame {start} is not settled in 0x{room:04X}")
        if not any(r["gs"] != 8 for r in seq):
            raise ValueError(f"row {row}: no door transition in [{start}, {end}]")
        path = slice_path(row, room, out_dir)
        payload = {
            "movie": MOVIE_NAME,
            "row": row,
            "room": f"0x{room:04X}",
            "to_room": legs[row - 1]["to_room"],
            "control_frame": start,
            "fields": list(FIELDS),
            "frames": [[r[name] for name in FIELDS] for r in seq],
        }
        text = json.dumps(payload, separators=(",", ":"))
        path.write_text(text.replace("],[", "],\n[") + "\n", encoding="utf-8")
        written.append(path)
    return written


def _clean_ref(ref: TasRoom, *, sanitize: bool, strip_select: bool) -> TasRoom:
    if not sanitize and not strip_select:
        return ref

    def _clean(word: int) -> int:
        if sanitize:
            word = sanitize_pad(word)
        if strip_select:
            word &= ~_MASK_SELECT
        return word

    return replace(
        ref,
        raw_pads=tuple(_clean(p) for p in ref.raw_pads),
        pads=tuple(_clean(p) for p in ref.pads),
        tail=tuple(_clean(p) for p in ref.tail),
    )


def load_slice_rows(row: int, room: int, *, slices_dir: Path = SLICES_DIR) -> list[dict[str, int]]:
    data = json.loads(slice_path(row, room, slices_dir).read_text(encoding="utf-8"))
    return [dict(zip(data["fields"], frame)) for frame in data["frames"]]


def load_row_slice(
    row: int,
    room: int,
    *,
    slices_dir: Path = SLICES_DIR,
    sanitize: bool = True,
    strip_select: bool = False,
) -> TasRoom:
    """Load one exported row slice as a :class:`TasRoom`."""
    rows = load_slice_rows(row, room, slices_dir=slices_dir)
    return _clean_ref(TasRoom.from_rows(room, rows), sanitize=sanitize, strip_select=strip_select)


def detect_message_box(rows: Sequence[dict[str, int]], *, min_len: int = 250) -> tuple[int, int]:
    """Find ``(start_idx, end_idx)`` of the frozen item pickup message box in ``rows``."""
    best_len, best_s, best_e = 0, 0, 0
    s = 0
    for i in range(1, len(rows)):
        same = (
            rows[i]["gs"] == 8
            and (rows[i]["x"], rows[i]["y"], rows[i]["pose"])
            == (rows[s]["x"], rows[s]["y"], rows[s]["pose"])
        )
        if same:
            if i - s + 1 > best_len:
                best_len, best_s, best_e = i - s + 1, s, i
        else:
            s = i
    if best_len < min_len:
        raise ValueError(f"no item message box (>= {min_len}f) found; longest static run={best_len}f")
    return best_s, best_e


def _approach_tas_room(room: int, rows: Sequence[dict[str, int]], *, sanitize: bool, strip_select: bool) -> TasRoom:
    """Build a :class:`TasRoom` for the pre-pickup prefix (no door required)."""
    motions = tuple(movie_motion(r) for r in rows)
    states, pads, frames, prev = [], [], [], None
    for i, r in enumerate(rows):
        key = (motions[i], r["pad"])
        if key == prev:
            continue
        prev = key
        states.append(motions[i])
        pads.append(r["pad"])
        frames.append(i)
    ref = TasRoom(
        room,
        tuple(r["pad"] for r in rows),
        motions,
        tuple(states),
        tuple(pads),
        tuple(frames),
        (),
        motions[-1],
    )
    return _clean_ref(ref, sanitize=sanitize, strip_select=strip_select)


def _has_illegal_dpad(rows: Sequence[dict[str, int]]) -> bool:
    for r in rows:
        p = int(r["pad"])
        if (p & _MASK_LR) == _MASK_LR or (p & _MASK_UD) == _MASK_UD:
            return True
    return False


def _try_direct_replay(
    session: ControllerSession,
    ref: TasRoom,
    dest: int,
    label: str,
    *,
    accept: Callable[[Any], bool] | None = None,
    max_entry_cost: float = 16.0,
) -> bool:
    """Fast reactive path: if live entry closely matches the movie, test sanitized movie pads first."""
    env = getattr(session, "env", None)
    if env is None or not ref.raw_pads:
        return False
    env.data.update_ram()
    m0 = _live(env)[0]
    if cost(m0, ref.states[0]) > max_entry_cost:
        return False
    start = env.em.get_state()
    best = None
    try:
        for shift in (0, 1, -1, 2):
            if shift < 0:
                acts = np.stack([pad_action(ref.raw_pads[0])] * (-shift) + [pad_action(p) for p in ref.raw_pads])
            else:
                if shift >= len(ref.raw_pads):
                    continue
                acts = np.stack([pad_action(p) for p in ref.raw_pads[shift:]])
            got = _through_door(env, start, acts, ref, dest)
            if got is None:
                continue
            if accept is not None:
                env.data.update_ram()
                if not accept(env):
                    continue
            if best is None or got[0] + 2.0 * got[1] < best[0] + 2.0 * best[1]:
                best = got
    finally:
        env.em.set_state(start)
        env.data.update_ram()
    if best is None:
        return False
    frames, gap, buttons = best
    for act in buttons:
        session.step(act, label)
    print(f"[{label}] fast-replay settled at {frames}f, next entry gap {gap:.1f}", flush=True)
    return True


def _illegal_tau_spans(ref: TasRoom, rows: Sequence[dict[str, int]]) -> list[tuple[int, int]]:
    """Return merged ``(start_tau, end_tau)`` ranges around any illegal L+R or U+D frames."""
    bad_frames = [
        i for i, r in enumerate(rows[: len(ref.raw_pads)])
        if (int(r["pad"]) & _MASK_LR) == _MASK_LR or (int(r["pad"]) & _MASK_UD) == _MASK_UD
    ]
    if not bad_frames:
        return []
    spans: list[tuple[int, int]] = []
    n = len(ref.states)
    for bf in bad_frames:
        taus = [t for t, fr in enumerate(ref.frames) if fr >= bf]
        t = taus[0] if taus else n - 1
        lo, hi = max(0, t - 6), min(n - 1, t + 18)
        if spans and lo <= spans[-1][1] + 12:
            spans[-1] = (spans[-1][0], max(spans[-1][1], hi))
        else:
            spans.append((lo, hi))
    return spans


def _hybrid_steps(
    ref: TasRoom,
    rows: Sequence[dict[str, int]],
    *,
    width: int,
    per_cell: int,
    near: float,
    chords: tuple[str, ...],
    shifts: tuple[int, ...],
) -> tuple[Follow | Replay, ...] | None:
    """Build ``Replay -> Follow(bridge) -> Replay`` around illegal D-pad bursts."""
    spans = _illegal_tau_spans(ref, rows)
    if not spans:
        return None
    n = len(ref.states)
    steps: list[Follow | Replay] = []
    cur = 0
    for lo, hi in spans:
        if lo > cur + 15:
            steps.append(Replay(goal=lo, near=16.0))
        if hi >= n - 12:
            steps.append(
                Follow(
                    goal=None, near=max(near, 24.0), chunk=2, width=width, per_cell=per_cell,
                    shifts=shifts, chords=chords, max_frames=(n - cur) + 90, stall=80,
                )
            )
            return tuple(steps)
        steps.append(
            Follow(
                goal=hi, near=max(near, 24.0), chunk=2, width=width, per_cell=per_cell,
                shifts=shifts, chords=chords, max_frames=(hi - cur) + 80, stall=80,
            )
        )
        cur = hi
    if n - 1 > cur + 15:
        steps.append(Replay(goal=n - 10, near=16.0))
    steps.append(
        Follow(
            goal=None, near=max(near, 24.0), chunk=2, width=width, per_cell=per_cell,
            shifts=shifts, chords=chords, max_frames=90, stall=60,
        )
    )
    return tuple(steps)


def follow_sniq_leg(
    session: ControllerSession,
    row: int,
    room: int,
    dest: int,
    label: str,
    *,
    steps: Sequence[Follow | Replay | Finish] | None = None,
    width: int = 80,
    per_cell: int = 8,
    near: float = 22.0,
    chunk: int = 2,
    stall: int = 120,
    extra_max_frames: int = 120,
    pickups: tuple[tuple[int, int, int], ...] = (),
    chords: tuple[str, ...] = FAST_CHORDS,
    shifts: tuple[int, ...] = FAST_SHIFTS,
    strip_select: bool = False,
    gap_weight: float = 2.0,
    join: int = 0,
    door_limit: int = 32,
    door_y: int | None = None,
    retries: tuple[tuple[float, int, int], ...] = ((30.0, 140, 14),),
    accept: Callable[[Any], bool] | None = None,
) -> SuperMetroidState:
    """Run one Sniq #3653M room leg cleanly via ``tas_follow`` with console-legal inputs."""
    require_room(session, room, label)
    rows = load_slice_rows(row, room)
    ref = _clean_ref(TasRoom.from_rows(room, rows), sanitize=True, strip_select=strip_select)
    if steps is None and not pickups and not join:
        if _try_direct_replay(session, ref, dest, label, accept=accept):
            return session.state
        hybrid = _hybrid_steps(
            ref, rows, width=width, per_cell=per_cell, near=near, chords=chords, shifts=shifts,
        )
        if hybrid is not None:
            try:
                play_tas_room(
                    session, ref, hybrid, dest=dest, label=f"{label}_hybrid",
                    gap_weight=gap_weight, join=join, door_limit=door_limit, accept=accept,
                )
                return session.state
            except TimeoutError:
                pass
    if steps is None:
        max_frames = len(ref.raw_pads) + extra_max_frames
        steps = (
            Follow(
                goal=None,
                near=near,
                chunk=chunk,
                width=width,
                per_cell=per_cell,
                shifts=shifts,
                chords=chords,
                max_frames=max_frames,
                stall=stall,
                pickups=pickups,
                door_y=door_y,
                retries=retries,
            ),
        )
    play_tas_room(
        session,
        ref,
        steps,
        dest=dest,
        label=label,
        gap_weight=gap_weight,
        join=join,
        door_limit=door_limit,
        accept=accept,
    )
    return session.state


def follow_pickup_leg(
    session: ControllerSession,
    row: int,
    room: int,
    dest: int,
    label: str,
    *,
    pickup_addr: int,
    pickup_rise: int,
    approach_width: int = 80,
    approach_per_cell: int = 8,
    approach_near: float = 48.0,
    exit_width: int = 80,
    exit_per_cell: int = 8,
    exit_near: float = 24.0,
    chords: tuple[str, ...] = FAST_CHORDS,
    shifts: tuple[int, ...] = FAST_SHIFTS,
    strip_select: bool = False,
    gap_weight: float = 2.0,
    door_limit: int = 32,
    accept: Callable[[Any], bool] | None = None,
) -> SuperMetroidState:
    """Fast 3-phase Clean pickup skill: approach -> skip frozen message box -> exit."""
    require_room(session, room, label)
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: requires an emulator session (.env)")

    rows = load_slice_rows(row, room)
    box_start, box_end = detect_message_box(rows)
    pre_ref = _approach_tas_room(room, rows[: box_start + 1], sanitize=True, strip_select=strip_select)
    goal_tau = len(pre_ref.states) - 1

    start = env.em.get_state()
    backend = state_backend(start)
    env.data.update_ram()
    need = _u16(_wram(env), pickup_addr) + pickup_rise

    # Fast reactive path for pickup approach when live entry matches the movie closely.
    approach_actions: np.ndarray | None = None
    if cost(_live(env)[0], pre_ref.states[0]) <= 16.0:
        for shift in (0, 1, -1, 2):
            env.em.set_state(start)
            pad_seq = (
                [pre_ref.raw_pads[0]] * (-shift) + list(pre_ref.raw_pads)
                if shift < 0 else list(pre_ref.raw_pads[shift:])
            )
            used = []
            for p in pad_seq:
                act = pad_action(p)
                env.em.set_button_mask(act, 0)
                env.em.step()
                used.append(act)
                env.data.update_ram()
                if _u16(_wram(env), pickup_addr) >= need:
                    approach_actions = np.stack(used)
                    break
            if approach_actions is not None:
                break
        env.em.set_state(start)
        env.data.update_ram()

    if approach_actions is None:
        step = Follow(
            goal=goal_tau,
            near=approach_near,
            chunk=2,
            width=approach_width,
            per_cell=approach_per_cell,
            shifts=shifts,
            chords=chords,
            max_frames=len(pre_ref.raw_pads) + 120,
            stall=120,
            pickups=((goal_tau, pickup_addr, need),),
        )
        from super_metroid.dev.common import supports_skip_dsp

        n_jobs = rollout_jobs(backend, 0)
        skip_dsp = supports_skip_dsp(backend)
        rom_path = env_rom_path(env)
        pool_key = (backend, skip_dsp) if rom_path is None else (backend, skip_dsp, rom_path)
        pool, owned = get_pool(
            pool_key,
            n_jobs,
            SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=rom_path),
        )
        hits: list[tuple] = []
        furthest = 0
        try:
            with SearchContext(pre_ref) as (ctx_id, ctx_path):
                seeds = [Seed(start, 0, np.zeros((0, 12), dtype=np.int8))]
                hits, furthest = _follow(pool, ctx_id, ctx_path, seeds, pre_ref, step, backend)
                if not hits:
                    looser = replace(step, near=approach_near + 24.0, width=approach_width + 60, per_cell=approach_per_cell + 6)
                    hits, furthest = _follow(pool, ctx_id, ctx_path, seeds, pre_ref, looser, backend)
        finally:
            if owned:
                pool.close()
                pool.join()
            env.em.set_state(start)
            env.data.update_ram()

        if not hits:
            raise TimeoutError(f"{label}: approach to pickup stalled at {furthest}/{len(pre_ref.states)}")
        approach_actions = hits[0][2]

    # Phase 1 commit: play the best pickup approach on the live session.
    for action in approach_actions:
        session.step(action, f"{label}_approach")
    env.data.update_ram()
    if _u16(_wram(env), pickup_addr) < need:
        raise RuntimeError(f"{label}: approach finished without collecting item (0x{pickup_addr:04X})")

    # Phase 2: step through the ~400f frozen pickup message box holding the movie's resume pad.
    resume_pad = sanitize_pad(rows[box_end + 1]["pad"])
    if strip_select:
        resume_pad &= ~_MASK_SELECT
    resume_action = pad_action(resume_pad)
    x0, y0, p0 = session.state.samus_x, session.state.samus_y, session.state.pose
    for _ in range(470):
        st = session.step(resume_action, f"{label}_msgbox")
        if (st.samus_x, st.samus_y, st.pose) != (x0, y0, p0):
            break
    else:
        raise TimeoutError(f"{label}: pickup message box never cleared")

    # Phase 3: follow the post-message-box slice cleanly to the exit door.
    post_rows = rows[box_end + 1 :]
    post_ref = _clean_ref(
        TasRoom.from_rows(room, post_rows),
        sanitize=True,
        strip_select=strip_select,
    )
    if _try_direct_replay(session, post_ref, dest, f"{label}_exit", accept=accept):
        return session.state
    play_tas_room(
        session,
        post_ref,
        (
            Follow(
                goal=None,
                near=exit_near,
                chunk=2,
                width=exit_width,
                per_cell=exit_per_cell,
                shifts=shifts,
                chords=chords,
                max_frames=len(post_ref.raw_pads) + 140,
                stall=120,
                retries=((exit_near + 12.0, exit_width + 60, exit_per_cell + 6),),
            ),
        ),
        dest=dest,
        label=f"{label}_exit",
        gap_weight=gap_weight,
        join=8,
        door_limit=door_limit,
        accept=accept,
    )
    return session.state


def _parse_rows(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            out.extend(range(int(lo), int(hi) + 1))
        else:
            out.append(int(part))
    return sorted(set(out))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", default="35-71", help="1-based row numbers or ranges, e.g. 35-71")
    parser.add_argument("--out", type=Path, default=SLICES_DIR)
    args = parser.parse_args(argv)
    written = export_row_slices(_parse_rows(args.rows), out_dir=args.out)
    print(f"Exported {len(written)} Sniq Any% slices to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
