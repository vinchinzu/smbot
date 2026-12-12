"""Put full emulator trajectories on a common vanilla room atlas."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Iterable

from PIL import Image

from super_metroid.map_viewer.assets import PACKAGE_VIEWER_DIR, _find_area_png
from super_metroid.map_viewer.coords import (
    AREA_MAP_FILES, MAP_SCREEN_PX, AreaBounds, RoomPlacement, area_bounds, area_slug, load_room_index,
)
from super_metroid.map_viewer.route import _compare
from super_metroid.paths import FULL_ROOM_GRAPH_PATH, MAPRANDO_ROOM_NAMES_PATH, MAPS_DIR, TAS_REF_DIR
from super_metroid.review import telemetry
from super_metroid.review.findings import FPS
from super_metroid.tas.lsmv import parse_lsmv

LANDING_SITE = 0x91F8
CERES_ELEVATOR = 0xDF45
TILE_SIZE = 1024
NATIVE_FPS = 60.0988138974405
SCHEMA = "super_metroid_tas_atlas_v3"
Sample = tuple[int, int, int, float, float]


def _visits(rows: Iterable[Sample], rooms: dict[int, RoomPlacement]) -> list[dict[str, Any]]:
    visits = []
    previous = None
    for index, room_id, game_state, x, y in rows:
        if previous is not None and index != previous + 1:
            raise ValueError(f"Missing trajectory sample at frame {previous + 1}")
        previous = index
        if not visits and (room_id != CERES_ELEVATOR or game_state not in (7, 8)):
            continue
        room = rooms.get(room_id)
        if room is None:
            continue
        if not visits or visits[-1]["room"] != room_id or (
            visits[-1]["start"] + len(visits[-1]["samples"]) != index
        ):
            visits.append({"room": room_id, "start": index, "samples": []})
        in_room = 0 <= x < room.width_px and 0 <= y < room.height_px
        visits[-1]["samples"].append([x, y] if game_state == 8 and in_room else None)
    if not visits or visits[-1]["room"] != LANDING_SITE:
        raise ValueError("Full trajectory must start at Ceres and finish at Landing Site")
    return visits


def _native_run(trace_dir: Path, label: str | None, rooms: dict[int, RoomPlacement]) -> dict[str, Any]:
    oracle = (trace_dir / "proof.json").is_file()
    if oracle:
        proof = json.loads((trace_dir / "proof.json").read_text(encoding="utf-8"))
        launch = json.loads((trace_dir / "meta_launch.json").read_text(encoding="utf-8"))
        if (
            proof["status"] != "GREEN" or proof["reason"] != "movie end"
            or launch["series_stride"] != 1 or "lsnes" not in launch["emulator"]
        ):
            raise ValueError(f"{trace_dir}: incomplete native movie dump")
        movie = Path(launch["movie"])
        last = int(proof["movie_length"]) - 1
    else:
        meta = json.loads((trace_dir / "trace.json").read_text(encoding="utf-8"))
        movie = Path(meta["source"].partition("[")[0])
        if (
            meta["meta"]["backend"] != "lsnes" or meta["meta"]["series_stride"] != 1
            or meta["start_mode"] != "poweron" or movie.suffix.lower() != ".lsmv"
        ):
            raise ValueError(f"{trace_dir}: expected a native power-on .lsmv replay at stride 1")
        last = int(meta["frames_played"])
    movie_frames = len(parse_lsmv(TAS_REF_DIR / movie.name).frames)
    if last not in (movie_frames, movie_frames - 1):
        raise ValueError(f"{trace_dir}: replay does not cover {movie.name} to the end")
    with (trace_dir / "series.jsonl").open(encoding="utf-8") as series:
        state = "gs" if oracle else "game_state"
        visits = _visits((
            (row["frame"], row["room_id"], row[state],
             row["x"] + row["x_sub"] / 65536, row["y"] + row["y_sub"] / 65536)
            for row in map(json.loads, series)
        ), rooms)
    if visits[-1]["start"] + len(visits[-1]["samples"]) != last + 1:
        raise ValueError(f"{trace_dir}: incomplete movie samples")
    return {
        "label": label or movie.stem,
        "source": {"kind": "tas", "backend": "lsnes", "movie": movie.name},
        "fps": NATIVE_FPS, "start": visits[0]["start"], "end": last + 1, "visits": visits,
    }


def _atlas_room(room: RoomPlacement, geometry: dict[str, Any], name: str) -> dict[str, Any]:
    dx, dy = geometry["offsets"][room.area]
    key = f"{room.room_id:04X}"
    grid_x, grid_y = geometry["overrides"].get(key, (room.map_x + dx, room.map_y + dy))
    return {
        "name": name, "area": area_slug(room.area),
        "x": grid_x * MAP_SCREEN_PX, "y": grid_y * MAP_SCREEN_PX,
        "width": room.width_px, "height": room.height_px,
        "mask": geometry["masks"].get(key),
    }


def _tiles(
    bounds: AreaBounds, out: Path, placements: Iterable[RoomPlacement], rooms: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    slug = area_slug(bounds.area)
    placed = [(room, rooms[room.room_id]) for room in placements if room.area == bounds.area]
    ax = min(item["x"] for _, item in placed)
    ay = min(item["y"] for _, item in placed)
    width = max(item["x"] + item["width"] for _, item in placed) - ax
    height = max(item["y"] + item["height"] for _, item in placed) - ay
    area: dict[str, Any] = {
        "name": bounds.area, "x": ax, "y": ay, "width": width, "height": height, "tiles": [],
    }
    source = _find_area_png(AREA_MAP_FILES[bounds.area])
    if source is None:
        raise FileNotFoundError(f"missing editor basemap for {bounds.area}")
    with Image.open(source) as atlas:
        if atlas.size != (bounds.width_px, bounds.height_px):
            raise ValueError(f"{source}: basemap does not match the room grid")
        image = Image.new("RGBA", (width, height))
        screen = MAP_SCREEN_PX
        for room, target in placed:
            sx = (room.map_x - bounds.min_map_x) * screen
            sy = (room.map_y - bounds.min_map_y) * screen
            tx, ty = target["x"] - ax, target["y"] - ay
            if target["mask"] is None:
                image.paste(atlas.crop((sx, sy, sx + room.width_px, sy + room.height_px)), (tx, ty))
                continue
            for j, row in enumerate(target["mask"]):
                for i, cell in enumerate(row):
                    if cell == "1":
                        x, y = sx + i * screen, sy + j * screen
                        image.paste(atlas.crop((x, y, x + screen, y + screen)), (tx + i * screen, ty + j * screen))
        overview = f"{slug}-overview.png"
        image.resize((image.width // 8, image.height // 8), Image.Resampling.BOX).save(out / overview)
        area["overview"] = overview
        for y in range(0, image.height, TILE_SIZE):
            for x in range(0, image.width, TILE_SIZE):
                tile = image.crop((x, y, min(x + TILE_SIZE, image.width), min(y + TILE_SIZE, image.height)))
                if not tile.getbbox():
                    continue
                relative = f"tile-{slug}-{x}-{y}.png"
                tile.save(out / relative)
                area["tiles"].append([ax + x, ay + y, tile.width, tile.height, relative])
    return area


def _elevators(rooms: dict[int, dict[str, Any]]) -> list[tuple[int, int, int, str]]:
    graph = json.loads(FULL_ROOM_GRAPH_PATH.read_text(encoding="utf-8"))
    shafts = []
    for connection in graph["connections"]:
        if connection["connectionType"] != "Elevator":
            continue
        down, up = sorted(connection["endpoints"], key=lambda point: point["orientation"])
        top, bottom = rooms.get(down["roomId"]), rooms.get(up["roomId"])
        if top is None or bottom is None:
            continue
        # The elevator platform spans this block and the next one.
        x = top["x"] + (down["block"][0] + 1) * 16
        other_x = bottom["x"] + (up["block"][0] + 1) * 16
        if x != other_x:
            raise ValueError(f"{connection['connectionId']}: misaligned atlas elevator")
        start = top["y"] + top["height"]
        if start < bottom["y"]:
            shafts.append((x, start, bottom["y"], down["nodeName"]))
        elif top["area"] != bottom["area"]:
            shafts.append((x, start, start, down["nodeName"]))
    return shafts


def _saved_movies(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["schema"] != SCHEMA:
        raise ValueError(f"{path}: expected a full atlas trace export")
    movies = [run for run in data["runs"] if run["source"]["kind"] == "tas"]
    if not movies:
        raise ValueError(f"{path}: no native TAS movie traces")
    return movies


def _tape_run(stem: Path, label: str | None, rooms: dict[int, RoomPlacement]) -> dict[str, Any]:
    try:
        trace = telemetry.load(stem)
    except (FileNotFoundError, ValueError):
        trace = telemetry.trace(stem, checkpoints=False)
    end = trace.splits["ship_abs_frame"]
    if not end:
        trace = telemetry.trace(stem, checkpoints=False)
        end = trace.splits["ship_abs_frame"]
    if not end or end > len(trace):
        raise ValueError(f"{stem}: expected guarded telemetry through ship launch")
    visits = _visits((
        (i, int(trace.room[i]), int(trace.gs[i]), float(trace.x[i]), float(trace.y[i]))
        for i in range(trace.video_start, end)
    ), rooms)
    report, _ = telemetry.load_tape(stem)
    return {
        "label": label or stem.name,
        "source": {"kind": "emulator", "backend": report.get("backend", "snes9x"), "tape": stem.name},
        "fps": FPS, "start": visits[0]["start"], "end": end, "visits": visits,
    }


def export_atlas(
    primary: Path, out: Path, *, label: str | None = None,
    base: Path | None = None, base_label: str | None = None,
    tape: Path | None = None, tape_label: str | None = None,
) -> Path:
    room_index = load_room_index()
    bounds = area_bounds(room_index)
    geometry = json.loads((MAPS_DIR / "atlas_geometry.json").read_text(encoding="utf-8"))
    names = json.loads(MAPRANDO_ROOM_NAMES_PATH.read_text(encoding="utf-8"))["byRoomIdHex"]
    if primary.is_file():
        movies = _saved_movies(primary)
        if base or label or base_label:
            raise ValueError("Movie labels and --base apply to native replay directories")
    else:
        movies = [_native_run(primary, label, room_index)]
        if base:
            movies.append(_native_run(base, base_label, room_index))
    runs = [_tape_run(tape, tape_label, room_index), *movies] if tape else movies
    rooms = {
        room_id: _atlas_room(room, geometry, names.get(f"0x{room_id:04X}", {}).get("name", room.name))
        for room_id, room in room_index.items()
    }
    out.mkdir(parents=True, exist_ok=True)
    data = {
        "schema": SCHEMA,
        "runs": runs,
        "comparisons": [
            [_compare(run, other) if run is not other else [] for other in runs]
            for run in runs
        ],
        "rooms": rooms,
        "elevators": _elevators(rooms),
        "areas": {
            area_slug(name): _tiles(area, out, room_index.values(), rooms)
            for name, area in bounds.items()
        },
    }
    encoded = json.dumps(data, separators=(",", ":"), allow_nan=False)
    (out / "traces.json").write_text(encoded + "\n", encoding="utf-8")
    template = (PACKAGE_VIEWER_DIR / "atlas.html").read_text(encoding="utf-8")
    index = out / "index.html"
    index.write_text(template.replace("__ATLAS_DATA__", encoded.replace("<", "\\u003c")), encoding="utf-8")
    for asset in ("atlas.js", "atlas.css"):
        shutil.copyfile(PACKAGE_VIEWER_DIR / asset, out / asset)
    for source in runs:
        print(f"{source['label']}: frames {source['start']:,}–{source['end'] - 1:,}, {len(source['visits'])} visits")
    return index
