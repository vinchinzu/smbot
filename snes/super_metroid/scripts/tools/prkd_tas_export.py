"""Index PRKD TAS visits and extract the highest-loss movement references."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from super_metroid.paths import GAME_DIR, RECORDINGS_DIR, TAS_REF_DIR, TAS_SLICE_DIR
from super_metroid.routes.skills.tas_follow import FIELDS
from super_metroid.scripts.export.tas_room_refs import room_frames
from super_metroid.tas.lsmv import parse_lsmv

ROUTE = GAME_DIR / "docs/routes/prkd_route.json"
COMPARE_CSV = GAME_DIR / "docs/routes/PRKD_V2_ROOM_COMPARE.csv"
TRACES = RECORDINGS_DIR / "review/zebes_tas_map/traces.json"
MOVIES = ("sniq_any_3653M.lsmv", "sniq_100_4010M.lsmv")
LOW_MOVIE = "sniq_low_3273M.lsmv"
LOW_SERIES = RECORDINGS_DIR / "tas_oracle/sniq_low_3273M_charge/series.jsonl"
OUTPUT = TAS_SLICE_DIR / "prkd_auto/manifest.json"
FRAME_FIELDS = set(FIELDS)
ANY_SERIES = RECORDINGS_DIR / "speed_benchmarks/sniq_any_lsnes/oracle/series.jsonl"
HUNDRED_SERIES = RECORDINGS_DIR / "tas_oracle/sniq_100_route/series.jsonl"
# Ceres Ridley and the campaign's Tier 1 and Tier 2 rows.
NON_MOVEMENT_ROWS = frozenset({
    6, 27, 52, 53, 100, 119, 122, 123, 140, 142, 158, 163, 172, 178, 191, 192, 195,
})


def _room(value: int) -> str:
    return f"0x{value:04X}"


def _slice_files(slice_dir: Path) -> tuple[dict, dict]:
    frame_slices, input_slices = defaultdict(list), defaultdict(list)
    for path in sorted(slice_dir.rglob("*.json")):
        if path.name == "manifest.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        movie = Path(data.get("movie", "")).name
        if not movie:
            continue
        name = path.relative_to(slice_dir).as_posix()
        if FRAME_FIELDS.issubset(data.get("fields", ())) and data.get("frames"):
            fields = data["fields"]
            frames = data["frames"]
            if any(len(frame) != len(fields) for frame in frames):
                raise ValueError(f"{path}: invalid frame column count")
            gs = fields.index("gs")
            if frames[0][gs] != 8 or frames[-1][gs] != 8 or all(f[gs] == 8 for f in frames):
                continue  # A TAS-follow slice includes a controlled frame on both sides.
            start = int(data["control_frame"])
            room = _room(int(data["room"], 16))
            frame_slices[movie, room].append({
                "path": name, "start_frame": start, "end_frame_exclusive": start + len(frames),
            })
        elif data.get("format") == "snes12_rle":
            input_slices[movie].append({
                "path": name, "start_frame": int(data["movie_start_index"]),
                "end_frame_exclusive": int(data["movie_end_index"]),
            })
    return frame_slices, input_slices


def _atlas_visits(run: dict, frame_slices: dict, input_slices: dict) -> list[tuple[tuple, dict]]:
    visits = run["visits"]
    movie = run["source"]["movie"]
    found = []
    for i, visit in enumerate(visits):
        room = _room(visit["room"])
        start = visit["start"]
        end = start + len(visit["samples"])
        previous = _room(visits[i - 1]["room"]) if i else None
        following = visits[i + 1] if i + 1 < len(visits) else None
        dest = _room(following["room"]) if following else None
        if following and (following["start"] != end or room == dest):
            continue
        refs = []
        if following:
            next_end = end + len(following["samples"])
            for ref in frame_slices[movie, room]:
                if start <= ref["start_frame"] < end < ref["end_frame_exclusive"] <= next_end:
                    refs.append(ref)
        found.append(((room, dest), {
            "movie": movie, "match_kind": "room_transition" if following else "movie_end",
            "visit_index": i, "previous_room": previous, "start_frame": start,
            "end_frame_exclusive": end, "frames": end - start, "frame_slices": refs,
            "next_end_frame_exclusive": next_end if following else None,
            "input_slices": [
                ref for ref in input_slices.get(movie, ())
                if ref["start_frame"] <= start and end <= ref["end_frame_exclusive"]
            ],
        }))
    return found


def _native_visits(movie: str, source: Path, frame_slices: dict) -> list[tuple[tuple, dict]]:
    """Index directed visits in the contiguous portion of a supplemental native dump."""
    runs = []
    visits = []
    current = None
    with source.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            frame = row["frame"]
            if current is None or frame != current["start"] + len(current["samples"]):
                visits = []
                runs.append(visits)
                current = None
            if current is None or row["room_id"] != current["room"]:
                current = {"room": row["room_id"], "start": frame, "samples": []}
                visits.append(current)
            current["samples"].append(None)
    return [
        match for visits in runs
        for match in _atlas_visits({"source": {"movie": movie}, "visits": visits}, frame_slices, {})
        if match[1]["match_kind"] == "room_transition"
    ]


def build_manifest(
    route_path: Path = ROUTE,
    traces_path: Path = TRACES,
    ref_dir: Path = TAS_REF_DIR,
    slice_dir: Path = TAS_SLICE_DIR,
    low_series: Path | None = None,
) -> dict:
    route = json.loads(route_path.read_text(encoding="utf-8"))
    atlas = json.loads(traces_path.read_text(encoding="utf-8"))
    runs = {
        run["source"]["movie"]: run for run in atlas["runs"]
        if run["source"].get("kind") == "tas" and run["source"].get("backend") == "lsnes"
    }
    movie_info, matches = {}, defaultdict(list)
    frame_slices, input_slices = _slice_files(slice_dir)
    for name in MOVIES:
        path = ref_dir / name
        movie = parse_lsmv(path)
        run = runs[name]
        if run["end"] not in (movie.num_frames, movie.num_frames + 1):
            raise ValueError(f"{traces_path}: trace end does not match {path} input length")
        movie_info[name] = {
            "file": str(path), "input_frames": movie.num_frames,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for edge, visit in _atlas_visits(run, frame_slices, input_slices):
            matches[edge].append(visit)
    supplement = low_series if low_series is not None else (LOW_SERIES if LOW_SERIES.is_file() else None)
    if supplement is not None:
        for edge, visit in _native_visits(LOW_MOVIE, supplement, frame_slices):
            matches[edge].append(visit)
            movie_info[LOW_MOVIE] = {"file": str(ref_dir / LOW_MOVIE), "series": str(supplement)}

    edges = []
    previous = None
    for leg in route["legs"]:
        visits = sorted(
            matches[leg["from_room"], leg["to_room"]],
            key=lambda visit: (
                visit["movie"] == LOW_MOVIE,
                previous is None or visit["previous_room"] != previous,
                visit["frames"], visit["movie"], visit["start_frame"],
            ),
        )
        frame_refs = [ref for visit in visits for ref in visit["frame_slices"]]
        if frame_refs:
            status = "frame_slice_ready"
        elif visits:
            status = "needs_lsnes_extraction"
        else:
            status = "no_tas_match"
        edges.append({
            "row": leg["leg_index"] + 1, "segment": leg["split_id"],
            "from_room": leg["from_room"], "to_room": leg["to_room"] or "Ship",
            "from_name": leg["from_name"], "to_name": leg["to_name"],
            "status": status, "best_visit": visits[0] if visits else None,
            "visits": visits, "frame_slices": frame_refs,
        })
        previous = leg["from_room"]
    counts = Counter(edge["status"] for edge in edges)
    return {
        "schema_version": 1, "route_id": route["route_id"], "traces": str(traces_path),
        "slice_root": str(slice_dir), "movies": movie_info, "edge_count": len(edges),
        "counts": {status: counts[status] for status in
                   ("frame_slice_ready", "needs_lsnes_extraction", "no_tas_match")},
        "edges": edges,
    }


def ranked_movement_edges(manifest: dict, compare_csv: Path) -> list[dict]:
    """Rank directed TAS matches by their end-to-end loss to WR #2."""
    with compare_csv.open(newline="", encoding="utf-8") as handle:
        comparison = {int(row["row"]): row for row in csv.DictReader(handle)}
    ranked = []
    for edge in manifest["edges"]:
        number = edge["row"]
        row = comparison.get(number)
        if number in NON_MOVEMENT_ROWS or not edge["visits"] or not row:
            continue
        if (row["from_room"], row["to_room"] or "Ship") != (edge["from_room"], edge["to_room"]):
            raise ValueError(f"{compare_csv}: row {number} disagrees with the manifest edge")
        if edge["to_room"] != "Ship" and row["delta_vod2_f"]:
            ranked.append({
                **edge, "delta_vod2_f": int(row["delta_vod2_f"]),
                "wr2_frames": int(row["vod2_e2e_f"]),
            })
    return sorted(ranked, key=lambda edge: (-edge["delta_vod2_f"], edge["row"]))


def _read_windows(path: Path, windows: list[tuple[int, int]]) -> dict[int, dict]:
    """Read only the requested frame windows in one pass over a native dump."""
    merged: list[tuple[int, int]] = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    ranges = iter(merged)
    start, end = next(ranges)
    frames = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            frame = row["frame"]
            while frame >= end:
                window = next(ranges, None)
                if window is None:
                    return frames
                start, end = window
            if frame >= start:
                frames[frame] = row
    return frames


def _visit_window(visit: dict) -> tuple[int, int]:
    return visit["start_frame"], visit["next_end_frame_exclusive"]


def _extract_visit(edge: dict, visit: dict, series: dict[int, dict]) -> list[dict]:
    start, stop = _visit_window(visit)
    crossing = visit["end_frame_exclusive"]
    room, dest = int(edge["from_room"], 16), int(edge["to_room"], 16)
    # Stop at the successor's first controlled frame. An intervening room or
    # a discontinuity identifies an incompatible or strided dump.
    excerpt = []
    for frame in range(start, stop):
        row = series[frame]
        if row["room_id"] != (room if frame < crossing else dest):
            raise ValueError(f"frame {frame} disagrees with the atlas room")
        excerpt.append(row)
        if frame >= crossing and row["gs"] == 8:
            break
    rows = room_frames(excerpt, room, start)
    if not any(row["gs"] != 8 for row in rows):
        raise ValueError("slice contains no door transition")
    return rows


def extract_missing(
    selected: list[dict], sources: dict[str, Path], out_dir: Path, *, row_slices: bool = False,
) -> tuple[list[Path], dict[int, str]]:
    def name(edge: dict) -> str:
        return f"r{edge['row']:03d}_{edge['from_room'][2:]}_{edge['to_room'][2:]}.json"

    pending = [
        edge for edge in selected
        if not edge["frame_slices"] or (row_slices and not any(
            ref["path"] == f"{out_dir.name}/{name(edge)}" for ref in edge["frame_slices"]
        ))
    ]
    windows = defaultdict(list)
    for edge in pending:
        for visit in edge["visits"]:
            if visit["match_kind"] == "room_transition" and visit["movie"] in sources:
                windows[visit["movie"]].append(_visit_window(visit))
    series, source_errors = {}, {}
    for movie, ranges in windows.items():
        try:
            series[movie] = _read_windows(sources[movie], ranges)
        except (OSError, ValueError) as exc:
            source_errors[movie] = str(exc)
    written, failures = [], {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for edge in pending:
        errors = []
        for visit in edge["visits"]:
            movie = visit["movie"]
            if visit["match_kind"] != "room_transition" or movie not in sources:
                continue
            if movie in source_errors:
                errors.append(source_errors[movie])
                continue
            try:
                rows = _extract_visit(edge, visit, series[movie])
                payload = {
                    "movie": movie, "room": edge["from_room"], "to_room": edge["to_room"],
                    "control_frame": rows[0]["frame"], "fields": list(FIELDS),
                    "frames": [[row[name] for name in FIELDS] for row in rows],
                }
            except (KeyError, StopIteration, ValueError) as exc:
                errors.append(f"{movie} visit {visit['visit_index']}: {type(exc).__name__}: {exc}")
                continue
            path = out_dir / name(edge)
            compact = json.dumps(payload, separators=(",", ":"))
            path.write_text(compact.replace("],[", "],\n[") + "\n", encoding="utf-8")
            written.append(path)
            break
        else:
            failures[edge["row"]] = "; ".join(errors) or "no native series for this edge"
    return written, failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", type=Path, default=ROUTE)
    parser.add_argument("--traces", type=Path, default=TRACES)
    parser.add_argument("--ref-dir", type=Path, default=TAS_REF_DIR)
    parser.add_argument("--slice-dir", type=Path, default=TAS_SLICE_DIR)
    parser.add_argument("--low-series", type=Path, help="Sniq Low%% dump for supplemental slices")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--extract", action="store_true", help="Export missing frame-level slices")
    parser.add_argument("--top", type=int, default=30, help="Ranked movement rows to cover (default: 30)")
    parser.add_argument("--loss-band", type=int, nargs=2, metavar=("MIN", "MAX"),
                        help="Only rank rows in this inclusive loss range against WR #2")
    parser.add_argument("--row-slices", action="store_true", help="Export a dedicated file for each selected row")
    parser.add_argument("--compare-csv", type=Path, default=COMPARE_CSV)
    parser.add_argument("--any-series", type=Path, default=ANY_SERIES)
    parser.add_argument("--hundred-series", type=Path, default=HUNDRED_SERIES)
    args = parser.parse_args(argv)
    if args.top < 1:
        parser.error("--top must be positive")
    if args.loss_band and args.loss_band[0] > args.loss_band[1]:
        parser.error("--loss-band must be ascending")
    failures = {}
    try:
        manifest_args = args.route, args.traces, args.ref_dir, args.slice_dir, args.low_series
        manifest = build_manifest(*manifest_args)
        if args.extract:
            selected = ranked_movement_edges(manifest, args.compare_csv)
            if args.loss_band:
                minimum, maximum = args.loss_band
                selected = [edge for edge in selected if minimum <= edge["delta_vod2_f"] <= maximum]
            selected = selected[:args.top]
            sources = dict(zip(MOVIES, (args.any_series, args.hundred_series)))
            if LOW_MOVIE in manifest["movies"]:
                sources[LOW_MOVIE] = Path(manifest["movies"][LOW_MOVIE]["series"])
            written, failures = extract_missing(
                selected, sources, args.slice_dir / "prkd_auto", row_slices=args.row_slices,
            )
            manifest = build_manifest(*manifest_args)
            covered = {
                edge["row"] for edge in manifest["edges"] if any(
                    not args.row_slices or ref["path"].startswith(f"prkd_auto/r{edge['row']:03d}_")
                    for ref in edge["frame_slices"]
                )
            }
            for edge in selected:
                if edge["row"] not in covered:
                    failures.setdefault(edge["row"], "exported slice did not match the atlas")
            extraction = {
                "comparison": str(args.compare_csv),
                "native_series": {name: str(path) for name, path in sources.items()},
                "selected": [{"row": e["row"], "delta_vod2_f": e["delta_vod2_f"]} for e in selected],
                "failures": failures,
            }
            if args.loss_band:
                previous = json.loads(args.out.read_text(encoding="utf-8")) if args.out.is_file() else {}
                if "extraction" in previous:
                    manifest["extraction"] = previous["extraction"]
                manifest["extractions"] = previous.get("extractions", {})
                manifest["extractions"][f"{minimum}-{maximum}"] = extraction
            else:
                manifest["extraction"] = extraction
            print(f"Extracted {len(written)} new slices for {len(selected)} ranked movement rows")
            for row, error in failures.items():
                print(f"  R{row:03d}: {error}")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{args.out} — {manifest['edge_count']} PRKD rows")
    for status, count in manifest["counts"].items():
        print(f"  {status}: {count}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
