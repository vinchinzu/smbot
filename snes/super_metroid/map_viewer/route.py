"""Export a room-by-room trajectory review from guarded emulator telemetry."""

from __future__ import annotations

import json
import math
import shutil
from collections import Counter
from itertools import groupby
from pathlib import Path
from typing import Any

from super_metroid.map_viewer.assets import PACKAGE_VIEWER_DIR, _find_area_png
from super_metroid.map_viewer.coords import (
    AREA_MAP_FILES,
    RoomPlacement,
    area_bounds,
    area_slug,
    load_room_index,
    to_area,
)
from super_metroid.review import telemetry
from super_metroid.review.findings import FPS

SCHEMA = "super_metroid_room_trace_v1"
RED_TOWER = 0xA253


def _through_row(stem: Path, stop_room: int) -> int:
    report, _ = telemetry.load_tape(stem)
    for row in report["rows"]:
        if int(row["room"], 16) == stop_room and row["to_room"] != row["room"]:
            return int(row["row"])
    raise ValueError(f"{stem.name} has no exit from room 0x{stop_room:04X}")


def _load_through(stem: Path, row: int) -> telemetry.Telemetry:
    try:
        trace = telemetry.load(stem)
        if any(int(entry["row"]) == row for _, _, entry in trace.row_bounds()):
            return trace
    except (FileNotFoundError, ValueError):
        pass
    return telemetry.trace(stem, through_row=row, checkpoints=False)


def _run(
    stem: Path, label: str, stop_room: int, rooms: dict[int, RoomPlacement],
) -> tuple[dict[str, Any], telemetry.Telemetry]:
    row_num = _through_row(stem, stop_room)
    trace = _load_through(stem, row_num)
    _, row_end, _ = next(
        span for span in trace.row_bounds() if int(span[2]["row"]) == row_num
    )
    frame = trace.video_start
    visits = []
    for room_id, frames in groupby(
        range(frame, row_end), key=lambda i: int(trace.room[i]),
    ):
        room = rooms.get(room_id)
        if room is None:
            raise ValueError(f"{stem.name}: unmapped room 0x{room_id:04X} at frame {frame}")
        samples = []
        for i in frames:
            x, y = float(trace.x[i]), float(trace.y[i])
            # A room header can switch before the camera and Samus settle.
            if trace.gs[i] == 8 and 0 <= x < room.width_px and 0 <= y < room.height_px:
                samples.append([x, y])
            else:
                samples.append(None)
        visits.append({"room": room_id, "start": frame, "samples": samples})
        frame += len(samples)
        if room_id == stop_room:
            break
    if not visits or visits[-1]["room"] != stop_room or frame == row_end:
        raise ValueError(f"{stem.name}: could not verify the exit from 0x{stop_room:04X}")
    return {
        "label": label,
        "source": {"kind": "emulator", "tape": stem.name},
        "fps": FPS,
        "start": trace.video_start,
        "end": frame,
        "visits": visits,
    }, trace


def _visit_keys(visits: list[dict[str, Any]]) -> list[tuple[int | None, ...]]:
    rooms = [None, *(visit["room"] for visit in visits), None]
    counts: Counter[tuple[int | None, ...]] = Counter()
    keys = []
    for i in range(len(visits)):
        key = tuple(rooms[i:i + 3])
        counts[key] += 1
        keys.append((*key, counts[key]))
    return keys


def _compare(run: dict[str, Any], base: dict[str, Any]) -> list[dict[str, Any] | None]:
    """Pair matching room passages and measure separation at equal room time."""
    matches = dict(zip(_visit_keys(base["visits"]), range(len(base["visits"]))))
    compared = []
    for key, visit in zip(_visit_keys(run["visits"]), run["visits"]):
        idx = matches.get(key)
        if idx is None:
            compared.append(None)
            continue
        current = visit["samples"]
        prior = base["visits"][idx]["samples"]
        peak = None
        for i, point in enumerate(current):
            j = math.floor(i * base["fps"] / run["fps"] + 0.5)
            if j >= len(prior):
                break
            other = prior[j]
            if point is None or other is None:
                continue
            distance = math.hypot(point[0] - other[0], point[1] - other[1])
            if peak is None or distance > peak["px"]:
                peak = {"offset": i, "px": distance}
        compared.append({
            "visit": idx,
            "delta": len(current) / run["fps"] - len(prior) / base["fps"],
            "peak": peak,
        })
    return compared


def _reference(path: Path, rooms: dict[int, RoomPlacement]) -> dict[str, Any]:
    """Read calibrated room-local video samples in the same form as a tape trace."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"{path}: expected schema {SCHEMA}")
    run = data["run"]
    fps = run["fps"]
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError(f"{path}: invalid reference frame rate")
    next_frame = run["start"]
    if not isinstance(next_frame, int) or next_frame < 0 or not run["visits"]:
        raise ValueError(f"{path}: expected a nonempty reference with a frame index")
    for visit in run["visits"]:
        room = rooms.get(visit["room"])
        if room is None or visit["start"] != next_frame or not visit["samples"]:
            raise ValueError(f"{path}: unknown room or discontinuous visit at frame {next_frame}")
        for point in visit["samples"]:
            if point is not None and not (
                isinstance(point, list) and len(point) == 2
                and 0 <= point[0] < room.width_px and 0 <= point[1] < room.height_px
            ):
                raise ValueError(f"{path}: center outside room 0x{room.room_id:04X} at frame {next_frame}")
            next_frame += 1
    if run["end"] != next_frame:
        raise ValueError(f"{path}: exclusive end does not match the sample count")
    return {key: run[key] for key in ("label", "source", "fps", "start", "end", "visits")}


def _render_replay(trace: telemetry.Telemetry, start: int, end: int, out: Path) -> None:
    from itertools import chain

    from retro_harness.video import FrameVideoWriter
    from super_metroid.review.video import Replayer

    rep = Replayer()
    temp = out.with_name(f".{out.name}")
    try:
        frames = rep.frames(trace, start, end)
        first = next(frames)
        h, w = first[1].shape[:2]
        with FrameVideoWriter(
            temp, width=w, height=h, fps=FPS, scale=1, crf=18,
            preset="veryfast", audio_rate=rep.audio_rate(FPS),
        ) as writer:
            for _, obs, audio in chain((first,), frames):
                writer.write(obs, audio=audio)
        temp.replace(out)
    finally:
        rep.close()
        temp.unlink(missing_ok=True)


def export_route(
    stem: Path, out: Path, *, label: str, stop_room: int = RED_TOWER,
    base: Path | None = None, base_label: str | None = None, video: bool = False,
    base_trace: Path | None = None,
) -> Path:
    assets = ("route.js", "route.css")
    template = (PACKAGE_VIEWER_DIR / "route.html").read_text(encoding="utf-8")
    static = {asset: (PACKAGE_VIEWER_DIR / asset).read_bytes() for asset in assets}
    rooms = load_room_index()
    run, trace = _run(stem, label, stop_room, rooms)
    baseline = _run(base, base_label or base.name, stop_room, rooms)[0] if base else None
    if base_trace:
        baseline = _reference(base_trace, rooms)
        if base_label:
            baseline["label"] = base_label
    included = {visit["room"] for item in (run, baseline) if item for visit in item["visits"]}
    bounds = area_bounds(rooms)
    data: dict[str, Any] = {
        "schema": SCHEMA,
        "run": run,
        "baseline": baseline,
        "comparison": _compare(run, baseline) if baseline else [],
        "rooms": {},
        "areas": {},
    }
    out.mkdir(parents=True, exist_ok=True)
    for room_id in sorted(included):
        room = rooms[room_id]
        area = bounds[room.area]
        slug = area_slug(room.area)
        x, y = to_area(room, area, 0, 0)
        data["rooms"][room_id] = {
            "name": room.name, "area": slug, "x": x, "y": y,
            "width": room.width_px, "height": room.height_px,
        }
        if slug in data["areas"]:
            continue
        tile = {"name": room.area, "width": area.width_px, "height": area.height_px}
        image = _find_area_png(AREA_MAP_FILES[room.area])
        if image:
            filename = f"{slug}.png"
            shutil.copyfile(image, out / filename)
            tile["image"] = filename
        data["areas"][slug] = tile
    if video:
        print(f"Rendering {run['end'] - run['start']:,} emulator frames…", flush=True)
        _render_replay(trace, run["start"], run["end"], out / "replay.mp4")
        run["video"] = "replay.mp4"
    encoded = json.dumps(data, separators=(",", ":"), allow_nan=False)
    (out / "trace.json").write_text(encoded + "\n", encoding="utf-8")
    index = out / "index.html"
    index.write_text(template.replace("__ROUTE_DATA__", encoded.replace("<", "\\u003c")), encoding="utf-8")
    for asset, content in static.items():
        (out / asset).write_bytes(content)
    print(f"{label}: {len(run['visits'])} visits, {run['end'] - run['start']:,} frames")
    return index
