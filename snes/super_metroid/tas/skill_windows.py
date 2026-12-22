"""Extract an authored TAS room visit and test button splices on a Clean tape."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from super_metroid.ram import (
    ADDR_DOOR_DEF_PTR,
    ADDR_DOOR_TRANSITION,
    ADDR_GAME_STATE,
    ADDR_ROOM_ID,
    ADDR_SAMUS_POSE,
    ADDR_SAMUS_X,
    ADDR_SAMUS_Y,
    ADDR_VERTICAL_DIRECTION,
    parse_env_state,
)
from super_metroid.routes.rooms.ceres.spine import TAS_CLOCK_SETTLED_GS8
from super_metroid.tas.rle import FORMAT, expand_snes12_rle, frames_to_snes12_rle_payload
from super_metroid.tas.slice import load_movie_frames


@dataclass(frozen=True)
class Frame:
    frame: int
    room_id: int
    gs: int
    x: int
    y: int
    pose: int
    door_transition: int = 0
    door: int | None = None
    vertical_direction: int | None = None
    pad: int | None = None
    pad_input_lag: int = 0

    @property
    def settled(self) -> bool:
        return self.gs == 8 and self.door_transition == 0

    def distance(self, other: Frame) -> int:
        return abs(self.x - other.x) + abs(self.y - other.y)

    def aligns(self, other: Frame) -> bool:
        return (
            (self.room_id, self.gs, self.pose, self.door_transition)
            == (other.room_id, other.gs, other.pose, other.door_transition)
            and (self.door is None or other.door is None or self.door == other.door)
            and (self.vertical_direction is None or other.vertical_direction is None
                 or self.vertical_direction == other.vertical_direction)
        )


@dataclass(frozen=True)
class Visit:
    entry_flip: Frame
    start: Frame
    door_start: Frame
    exit_flip: Frame
    end: Frame

    def report(self) -> dict[str, Any]:
        return {
            "clock": TAS_CLOCK_SETTLED_GS8,
            "frames": self.end.frame - self.start.frame,
            "dwell_frames": self.door_start.frame - self.start.frame,
            "transition_frames": self.end.frame - self.door_start.frame,
            **asdict(self),
        }


def find_visits(trace: Sequence[Frame], edge: Sequence[int]) -> list[Visit]:
    """Identify consecutive predecessor, room and successor runs."""
    if any(b.frame != a.frame + 1 for a, b in zip(trace, trace[1:])):
        raise ValueError("room extraction requires a contiguous per-frame trace")
    flips = [i for i in range(1, len(trace)) if trace[i].room_id != trace[i - 1].room_id]
    stops = [*flips, len(trace)]
    visits = []
    for entry, leave, next_leave in zip(stops, stops[1:], stops[2:]):
        if (trace[entry - 1].room_id, trace[entry].room_id, trace[leave].room_id) != tuple(edge):
            continue
        start = next((p for p in trace[entry:leave] if p.settled), None)
        end = next((p for p in trace[leave:next_leave] if p.settled), None)
        door = next((p for p in reversed(trace[entry:leave]) if p.settled), None)
        if start is not None and end is not None and door is not None and door.frame + 1 <= trace[leave].frame:
            visits.append(Visit(trace[entry], start, trace[door.frame + 1 - trace[0].frame], trace[leave], end))
    return visits


def read_trace(path: Path) -> list[Frame]:
    result = []
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            result.append(Frame(
                row["frame"], row["room_id"], row["gs"] if "gs" in row else row["game_state"],
                row["x"], row["y"], row["pose"],
                door_transition=row.get("door_transition", 0),
                door=row.get("door"),
                vertical_direction=row.get("vertical_direction"), pad=row.get("pad"),
                pad_input_lag=row.get("pad_input_lag", 0),
            ))
    return result


def extract(movie: Path, series: Path, edge: Sequence[int], occurrence: int, offset: int) -> dict:
    trace = read_trace(series)
    visits = find_visits(trace, edge)
    if occurrence < 0 or occurrence >= len(visits):
        raise ValueError(f"visit {occurrence} absent for {tuple(map(hex, edge))}; found {len(visits)}")
    visit = visits[occurrence]
    # State at f precedes input index f + offset. The ending state is exclusive.
    start, stop = visit.start.frame + offset, visit.end.frame + offset
    if movie.suffix.lower() == ".lsmv":
        from super_metroid.tas.lsmv import parse_lsmv

        parsed = parse_lsmv(movie)
        if parsed.has_subframes:
            raise ValueError("room extraction requires a frame-aligned LSMV")
        frames = parsed.frames
        resets = parsed.resets
    else:
        frames = load_movie_frames(movie)
        resets = []
    if not 0 <= start < stop <= len(frames):
        raise ValueError(f"invalid input window [{start}, {stop}) for {len(frames)} inputs")
    if any(resets[start:stop]):
        raise ValueError("TAS window contains a reset")
    poses = trace[visit.start.frame - trace[0].frame : visit.end.frame - trace[0].frame + 1]
    pad_samples = []
    for frame_index, point in enumerate(poses[1:], start=start):
        pad_index = frame_index - point.pad_input_lag
        if point.settled and point.pad is not None and 0 <= pad_index < len(frames):
            expected_pad = sum(button << (15 - i) for i, button in enumerate(frames[pad_index]))
            pad_samples.append((point.pad & 0xFFF0, expected_pad))
    name = "-".join(f"{r:04x}" for r in edge)
    return frames_to_snes12_rle_payload(
        frames[start:stop], route_id=f"{movie.stem}-{name}-{occurrence}", source=movie.name,
        extra={
            "movie_sha256": hashlib.sha256(movie.read_bytes()).hexdigest(),
            "trace_sha256": hashlib.sha256(series.read_bytes()).hexdigest(),
            "edge": list(edge),
            "input_window": [start, stop],
            "input_offset": offset,
            "timing": visit.report(),
            "pad_clock_check": {
                "matches": sum(actual == expected for actual, expected in pad_samples),
                "samples": len(pad_samples),
            },
            "poses": [asdict(p) for p in poses],
        },
    )


def alignment(live: Sequence[Frame], authored: Sequence[Frame], limit: int = 20) -> list[dict]:
    """Rank prospective joins. Both frame offsets count toward elapsed time."""
    matches = []
    for lead, state in enumerate(live):
        for skip, target in enumerate(authored):
            if state.aligns(target):
                matches.append((state.distance(target), lead - skip, lead, skip))
    return [
        {"lead": lead, "skip": skip, "distance": distance,
         "live": asdict(live[lead]), "tas": asdict(authored[skip])}
        for distance, _, lead, skip in sorted(matches)[:limit]
    ]


def observe(ram: np.ndarray, index: int) -> Frame:
    def word(addr: int) -> int:
        return int(ram[addr]) | int(ram[addr + 1]) << 8

    return Frame(
        index, word(ADDR_ROOM_ID), word(ADDR_GAME_STATE), word(ADDR_SAMUS_X), word(ADDR_SAMUS_Y),
        word(ADDR_SAMUS_POSE), word(ADDR_DOOR_TRANSITION), word(ADDR_DOOR_DEF_PTR),
        word(ADDR_VERTICAL_DIRECTION),
    )


def load_tape(stem: Path) -> tuple[dict, np.ndarray]:
    report = json.loads(stem.with_suffix(".json").read_text())
    with np.load(stem.with_suffix(".npz")) as tape:
        actions = tape["actions"]
    if actions.ndim != 2 or actions.shape[1] != 12 or not np.isin(actions, [0, 1]).all():
        raise ValueError("master tape must contain binary SNES-12 actions")
    if report.get("total_frames", len(actions)) != len(actions):
        raise ValueError("master tape length disagrees with its report")
    if hashlib.sha256(actions.tobytes()).hexdigest() != report["tape_sha256"]:
        raise ValueError("master tape digest mismatch")
    return report, actions


def resources(env: Any) -> dict:
    state = parse_env_state(env)
    fields = (
        "health", "max_health", "reserve_health", "max_reserve_health", "missiles",
        "max_missiles", "super_missiles", "max_super_missiles", "power_bombs",
        "max_power_bombs", "collected_items", "equipped_items", "collected_beams",
        "equipped_beams", "event_flags", "boss_bits",
    )
    return {field: getattr(state, field) for field in fields}


def same_progress(baseline: dict, candidate: dict) -> bool:
    stock = {"health", "reserve_health", "missiles", "super_missiles", "power_bombs"}
    return all(candidate[key] >= value if key in stock else candidate[key] == value
               for key, value in baseline.items())


def replay(env: Any, actions: np.ndarray, frame: Frame, *, stop_room: int | None = None,
           on_frame: Callable[[Frame], None] | None = None) -> list[Frame]:
    trace = [frame]
    for i, action in enumerate(actions, frame.frame + 1):
        env.step(action)
        point = observe(env.get_ram(), i)
        trace.append(point)
        if 0x13 <= point.gs <= 0x1A:
            raise ValueError(f"death state during replay at frame {i}")
        if on_frame is not None:
            on_frame(point)
        if point.room_id == stop_room and point.settled:
            break
    return trace


def crossings(trace: Sequence[Frame]) -> list[tuple[int, int, int | None]]:
    return [(a.room_id, b.room_id, b.door) for a, b in zip(trace, trace[1:])
            if a.room_id != b.room_id]


def verify(
    stem: Path, row: int, seed: dict | None, lead: int, skip: int, *,
    through_row: int | None = None, replace_from: int | None = None,
    replace_through: int | None = None, settle_tail: int = 0, alignment_frames: int = 120,
) -> tuple[dict, np.ndarray | None]:
    """Replay the baseline and replacement independently from power-on."""
    from super_metroid.dev.common import endpoint_digest, make_dev_env, tape_backend
    from super_metroid.paths import INTEGRATION_DIR, VANILLA_ROM_SHA1

    report, actions = load_tape(stem)
    backend = tape_backend(report)
    rom_sha1 = hashlib.sha1((INTEGRATION_DIR / "rom.sfc").read_bytes()).hexdigest()
    if rom_sha1 != VANILLA_ROM_SHA1 or report.get("rom_sha1", rom_sha1) != rom_sha1:
        raise ValueError("expected the master tape's vanilla ROM")
    bounds = {}
    frame = 0
    for record in report["rows"]:
        bounds[int(record["row"])] = (frame, frame + int(record["frames"]), record)
        frame += int(record["frames"])
    replace_from = row if replace_from is None else replace_from
    replace_through = row if replace_through is None else replace_through
    through_row = max(bounds) if through_row is None else through_row
    required_rows = (replace_from, row, replace_through, through_row)
    if any(n not in bounds for n in required_rows) or not replace_from <= row <= replace_through < through_row:
        raise ValueError("replacement must include the measured row and leave at least one successor row")
    if settle_tail < 0:
        raise ValueError("settle tail must be nonnegative")
    first, last, record = bounds[row]
    if not record.get("to_room"):
        raise ValueError("the measured row must cross a room door")
    edge_rooms = (int(record["room"], 16), int(record["to_room"], 16))
    cut_start, cut_end = bounds[replace_from][0], bounds[replace_through][1]
    frontier_end = bounds[through_row][1]
    # Keep the predecessor's transition in the baseline trace, including its room flip.
    preceding = next((start for start, end, _ in bounds.values() if end == first), None)
    if preceding is None:
        raise ValueError("the measured row needs a predecessor")
    trace_start = min(preceding, cut_start)
    env = make_dev_env(backend=backend)
    try:
        env.reset()
        for action in actions[:trace_start]:
            env.step(action)
        baseline = replay(env, actions[trace_start:cut_start], observe(env.get_ram(), trace_start))
        prefix_digest = endpoint_digest(env)
        baseline.extend(replay(env, actions[cut_start:last], baseline[-1])[1:])
        base_end = baseline[-1]
        entries = crossings(baseline[preceding - trace_start:])
        if len(entries) != 2 or entries[0][1] != edge_rooms[0] or entries[1][:2] != edge_rooms:
            raise ValueError(f"baseline row is not a single room traversal: {entries}")
        edge = (entries[0][0], *edge_rooms)
        visits = find_visits(baseline, edge)
        visits = [v for v in visits if v.end == base_end]
        if len(visits) != 1 or visits[0].start.frame < first:
            raise ValueError("master row must end at the destination's first settled frame")
        visit = visits[0]
        base_stock = resources(env)
        baseline.extend(replay(env, actions[last:cut_end], base_end)[1:])
        base_cut_stock = resources(env)
        baseline_suffix = replay(env, actions[cut_end:frontier_end], baseline[-1])
        base_frontier_stock = resources(env)
        digest_match = None
        if frontier_end == len(actions):
            digest_match = endpoint_digest(env) == report["endpoint_sha256"]
            if not digest_match:
                raise ValueError("power-on baseline endpoint digest mismatch")
        result = {
            "stem": stem.name, "tape_sha256": report["tape_sha256"], "rom_sha1": rom_sha1,
            "prefix_snapshot_sha256": prefix_digest,
            "row": row, "through_row": through_row, "edge": list(edge),
            "replace_rows": [replace_from, replace_through],
            "baseline": visit.report(), "baseline_stock": base_stock,
            "baseline_endpoint_match": digest_match, "baseline_replacement_frames": cut_end - cut_start,
            "baseline_frontier": asdict(baseline_suffix[-1]),
            "baseline_frontier_stock": base_frontier_stock,
        }
    finally:
        env.close()
    if seed is None:
        return result, None
    if seed.get("format") != FORMAT:
        raise ValueError(f"expected {FORMAT} seed")
    if "edge" in seed and (tuple(seed["edge"]) != edge or (replace_from, replace_through) != (row, row)):
        raise ValueError("an authored window must match the predecessor, room and successor of one route row")
    source_body = np.asarray(expand_snes12_rle(seed), dtype=actions.dtype)
    if source_body.shape != (seed["num_frames"], actions.shape[1]):
        raise ValueError("invalid skill button sequence")
    if "poses" in seed:
        start = visit.start.frame
        live = baseline[start - trace_start : min(last - trace_start, start - trace_start + alignment_frames)]
        authored = [Frame(**p) for p in seed["poses"][:alignment_frames]]
        result["aligned_joins"] = alignment(live, authored)
        result["tas_reference"] = seed["timing"]
    # Extracted movies begin at first control. Adapted skills begin at their route row boundary.
    origin = visit.start.frame if "edge" in seed else cut_start
    if not 0 <= lead < cut_end - origin or not 0 <= skip < len(source_body):
        raise ValueError("lead or skip leaves the input window")
    body = np.concatenate((actions[cut_start:origin + lead], source_body[skip:]))
    env = make_dev_env(backend=backend)
    try:
        env.reset()
        for action in actions[:cut_start]:
            env.step(action)
        entry = observe(env.get_ram(), cut_start)
        if endpoint_digest(env) != prefix_digest:
            raise ValueError("candidate did not reproduce the baseline splice state")
        candidate_stock = None

        def sample_exit(point: Frame) -> None:
            nonlocal candidate_stock
            if candidate_stock is None and point.room_id == edge[2] and point.settled:
                candidate_stock = resources(env)

        # A single room seed stops on settle. A multi-room body declares its full input length.
        stop = edge[2] if replace_from == replace_through else None
        candidate = replay(env, body, entry, stop_room=stop, on_frame=sample_exit)
        exit_state = candidate[-1]
        result["attempt"] = {
            "lead": lead, "skip": skip, "end": asdict(exit_state),
            "crossings": crossings(candidate),
        }
        candidate_crossings = crossings(candidate)
        expected_crossings = crossings(baseline[cut_start - trace_start:])
        if candidate_crossings != expected_crossings:
            result["outcome"] = "different or incomplete route crossings"
            return result, None
        if not exit_state.settled or exit_state.room_id != baseline[-1].room_id:
            result["outcome"] = "did not settle at the replacement exit"
            return result, None
        prelude = baseline[:cut_start - trace_start]
        live_visits = find_visits([*prelude, *candidate], edge)
        if len(live_visits) != 1 or candidate_stock is None:
            result["outcome"] = "missing settled timing boundaries"
            return result, None
        result["candidate"] = live_visits[0].report()
        result["saved_frames"] = result["baseline"]["frames"] - result["candidate"]["frames"]
        result["candidate_replacement_frames"] = exit_state.frame - cut_start
        result["net_saved_frames"] = cut_end - exit_state.frame
        result["candidate_stock"] = candidate_stock
        result["candidate_replacement_stock"] = resources(env)
        if not (
            same_progress(base_stock, candidate_stock)
            and same_progress(base_cut_stock, result["candidate_replacement_stock"])
        ):
            result["outcome"] = "reduced resources or different progression at handoff"
            return result, None
        suffix = replay(env, actions[cut_end:frontier_end], exit_state)
        base_tail = baseline_suffix[-1]
        end = suffix[-1]
        if settle_tail and end.room_id == base_tail.room_id and end.gs in (9, 11):
            idle = np.zeros((settle_tail, actions.shape[1]), dtype=actions.dtype)
            suffix.extend(replay(env, idle, end, stop_room=base_tail.room_id)[1:])
        result["successor_settle_tail"] = suffix[-1].frame - end.frame
        result["frontier_saved_frames"] = base_tail.frame - suffix[-1].frame
        result["candidate_frontier"] = asdict(suffix[-1])
        result["candidate_frontier_stock"] = resources(env)
        cand_tail = suffix[-1]
        if (
            crossings(suffix) != crossings(baseline_suffix)
            or replace(cand_tail, frame=base_tail.frame) != base_tail
            or not same_progress(base_frontier_stock, result["candidate_frontier_stock"])
        ):
            result["outcome"] = "unchanged successor inputs diverged"
            return result, None
        result["outcome"] = "verified"
        result["candidate_endpoint_sha256"] = hashlib.sha256(env.em.get_state()).hexdigest()
        return result, body[:len(candidate) - 1]
    finally:
        env.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pull = commands.add_parser("extract", help="extract a settled-to-settled TAS visit")
    pull.add_argument("movie", type=Path)
    pull.add_argument("series", type=Path)
    pull.add_argument("--edge", nargs=3, type=lambda value: int(value, 0), required=True,
                      metavar=("PREDECESSOR", "ROOM", "SUCCESSOR"))
    pull.add_argument("--occurrence", type=int, default=0)
    pull.add_argument("--input-offset", type=int, required=True)
    pull.add_argument("--out", type=Path, required=True)
    check = commands.add_parser("verify", help="replay the route and optionally test a skill splice")
    check.add_argument("stem", type=Path)
    check.add_argument("--row", type=int, required=True)
    check.add_argument("--through-row", type=int)
    check.add_argument("--replace-from-row", type=int)
    check.add_argument("--replace-through-row", type=int)
    check.add_argument("--settle-tail", type=int, default=0,
                       help="cap additional idle frames while the frontier door finishes")
    check.add_argument("--seed", type=Path)
    check.add_argument("--lead", type=int, default=0)
    check.add_argument("--skip", type=int, default=0)
    check.add_argument("--out", type=Path, required=True)
    check.add_argument("--override-out", type=Path)
    args = parser.parse_args()
    if args.command == "extract":
        payload = extract(args.movie, args.series, args.edge, args.occurrence, args.input_offset)
        args.out.write_text(json.dumps(payload, separators=(",", ":")) + "\n")
        return 0
    seed = json.loads(args.seed.read_text()) if args.seed else None
    result, body = verify(args.stem, args.row, seed, args.lead, args.skip,
                          through_row=args.through_row, replace_from=args.replace_from_row,
                          replace_through=args.replace_through_row, settle_tail=args.settle_tail)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"baseline {result['baseline']['frames']}f, candidate "
          f"{result.get('candidate', {}).get('frames', '—')}f, {result.get('outcome', 'baseline')}")
    if body is not None and args.override_out:
        np.savez_compressed(args.override_out, actions=body)
    return int(seed is not None and body is None)


if __name__ == "__main__":
    raise SystemExit(main())
