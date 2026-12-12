"""Collect aligned Super Metroid movement states from a native movie or a power-on tape."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from hashlib import sha1, sha256
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np

from retro_harness.controls import SNES_BUTTON_NAMES
from super_metroid.paths import INTEGRATION_DIR, VANILLA_ROM_SHA1
from super_metroid.ram import read_bank7e_wram
from super_metroid.tas.lsmv import parse_lsmv
from super_metroid.tas.skill_windows import Frame, find_visits, load_tape, resources

# WRAM names follow sm_disassembly/src/memory.asm. Legacy oracle names for
# $0B42 and $0B46 are normalized at import; their meanings are extra and base.
WORDS = {
    "pad": 0x008B, "pad_new": 0x008F,
    "room_id": 0x079B, "door": 0x078D, "door_transition": 0x0797, "gs": 0x0998,
    "items": 0x09A4, "beams": 0x09A8, "energy": 0x09C2, "missiles": 0x09C6,
    "selected_item": 0x09D2, "pose": 0x0A1C,
    "animation_timer": 0x0A94, "animation_frame": 0x0A96,
    "x": 0x0AF6, "x_sub": 0x0AF8, "y": 0x0AFA, "y_sub": 0x0AFC,
    "x_radius": 0x0AFE, "y_radius": 0x0B00, "collision_direction": 0x0B02,
    "velocity_y": 0x0B2E, "velocity_y_sub": 0x0B2C, "vertical_direction": 0x0B36,
    "speed_flag": 0x0B3C, "x_extra": 0x0B42, "x_extra_sub": 0x0B44,
    "x_base": 0x0B46, "x_base_sub": 0x0B48,
    "projectile_count": 0x0CCE, "projectile_cooldown": 0x0CCC,
    "x_collision": 0x0DCE, "solid_collision": 0x0DD0,
    "invincibility_timer": 0x18A8, "knockback_timer": 0x18AA,
}
BYTES = {
    "area": 0x079F, "facing": 0x0A1E, "movement_type": 0x0A1F,
    "last_movement_type": 0x0A27, "speed_counter": 0x0B3F,
    "vertical_collision": 0x0DC6, "down_collision": 0x0DC7,
}
NATIVE_ALIASES = {
    "velocity_x": "x_extra", "velocity_x_sub": "x_extra_sub",
    "momentum_x": "x_base", "momentum_x_sub": "x_base_sub",
}
CLIMB_EDGE = (0x975C, 0x96BA, 0x92FD)
UNIT = 65536


def word(ram, addr: int) -> int:
    return int(ram[addr]) | int(ram[addr + 1]) << 8


def mask(action) -> int:
    return sum(int(pressed) << (15 - i) for i, pressed in enumerate(action))


def names(pad: int) -> list[str]:
    return [button for i, button in enumerate(SNES_BUTTON_NAMES) if pad & (0x8000 >> i)]


def room_frame(row: dict) -> Frame:
    return Frame(**{key: row[key] for key in Frame.__dataclass_fields__ if key in row})


def settled(row: dict) -> bool:
    return row["gs"] == 8 and row["door_transition"] == 0


def fixed(row: dict, field: str) -> int:
    return row[field] * UNIT + row[field + "_sub"]


def native_samples(series: Path) -> list[dict]:
    rows = []
    with series.open() as stream:
        for line in stream:
            source = json.loads(line)
            for old, new in NATIVE_ALIASES.items():
                source[new] = source.pop(old)
            row = {key: source[key] for key in ("frame", *WORDS, *BYTES)}
            if "ceiling_tiles" in source:
                row["ceiling_tiles"] = source["ceiling_tiles"]
            rows.append(row)
    return rows


def tile_map(ram, count: int) -> list[list[int]]:
    return [[word(ram, 0x10002 + i * 2), int(ram[0x16402 + i])] for i in range(count)]


def assemble(rows: list[dict], actions: list[int], *, offset: int, edge: tuple,
             provenance: dict, geometry: dict | None) -> dict:
    """Pair input at f+offset with states at f and f+1."""
    if len(rows) != len(actions) + 1 or len(rows) < 2:
        raise ValueError("need one more state than input")
    rows = [dict(row) for row in rows]
    visits = find_visits([room_frame(row) for row in rows], edge)
    checks = {"both_settled": [0, 0], "settled_post": [0, 0]}
    room_checks = [0, 0]
    changes = []
    last_tiles = None
    for row in rows:
        tiles = row.pop("ceiling_tiles", None)
        if tiles is not None and last_tiles is not None:
            for i, (old, new) in enumerate(zip(last_tiles, tiles, strict=True)):
                if old != new:
                    changes.append({"frame": row["frame"], "index": i, "before": old, "after": new})
        if tiles is not None:
            last_tiles = tiles
    inputs = []
    for before, after, buttons in zip(rows[:-1], rows[1:], actions, strict=True):
        matches = (after["pad"] & 0xFFF0) == buttons
        if settled(after):
            checks["settled_post"][0] += matches
            checks["settled_post"][1] += 1
            if settled(before):
                checks["both_settled"][0] += matches
                checks["both_settled"][1] += 1
        if len(visits) == 1 and visits[0].start.frame <= before["frame"] < visits[0].end.frame and settled(after):
            room_checks[0] += matches
            room_checks[1] += 1
        same_room = before["room_id"] == after["room_id"] and settled(before) and settled(after)
        sampled = settled(after) or (settled(before) and after["gs"] == 9)
        inputs.append({
            "input_index": before["frame"] + offset,
            "before": before["frame"], "after": after["frame"], "mask": buttons,
            "sample_matches": matches if sampled else None,
            "dx_16_16": fixed(after, "x") - fixed(before, "x") if same_room else None,
            "dy_16_16": fixed(after, "y") - fixed(before, "y") if same_room else None,
        })
    return {
        "schema": 1, "provenance": provenance, "edge": edge, "offset": offset,
        "alignment": {**checks, "visit_settled_post": room_checks},
        "visits": [visit.report() for visit in visits],
        "geometry": geometry, "ceiling_tile_changes": changes,
        "states": rows, "inputs": inputs,
    }


def native_trace(movie: Path, series: Path, start: int, stop: int, edge: tuple,
                 offset: int = -1) -> dict:
    rows = [row for row in native_samples(series) if start <= row["frame"] <= stop]
    if not rows or (rows[0]["frame"], rows[-1]["frame"]) != (start, stop):
        raise ValueError("native series does not contain the requested frame window")
    parsed = parse_lsmv(movie)
    if parsed.has_subframes or not 0 <= start + offset < stop + offset <= len(parsed.frames):
        raise ValueError("movie does not contain frame-aligned inputs for this interval")
    if any(parsed.resets[start + offset:stop + offset]):
        raise ValueError("trace interval contains a reset")
    geometry_path = series.with_name("geometry.json")
    geometry = json.loads(geometry_path.read_text()) if geometry_path.exists() else None
    provenance = {
        "core": parsed.meta["coreversion"], "emulator": "lsnes rr2-beta23",
        "boot": "power-on movie", "rom_sha256": parsed.meta["rom.sha256"],
        "movie_sha256": sha256(movie.read_bytes()).hexdigest(),
        "input_sha256": sha256(np.asarray(parsed.frames, dtype=np.uint8).tobytes()).hexdigest(),
        "series_sha256": sha256(series.read_bytes()).hexdigest(),
    }
    result = assemble(rows, [mask(a) for a in parsed.frames[start + offset:stop + offset]],
                      offset=offset, edge=edge, provenance=provenance, geometry=geometry)
    matches, samples = result["alignment"]["both_settled"]
    if not samples or matches != samples:
        raise ValueError(f"native input offset {offset} failed settled WRAM alignment: {matches}/{samples}")
    return result


def tape_trace(stem: Path, first_row: int, last_row: int, edge: tuple,
               *, replacement: np.ndarray | None = None, overlay: dict | None = None,
               overlay_after: int | None = None) -> dict:
    from super_metroid.dev.common import make_dev_env

    report, actions = load_tape(stem)
    rom_sha1 = sha1((INTEGRATION_DIR / "rom.sfc").read_bytes()).hexdigest()
    if rom_sha1 != VANILLA_ROM_SHA1 or report.get("rom_sha1", rom_sha1) != rom_sha1:
        raise ValueError("expected the master tape's vanilla ROM")
    bounds = {}
    frame = 0
    for row in report["rows"]:
        bounds[int(row["row"])] = (frame, frame + int(row["frames"]))
        frame += int(row["frames"])
    start, stop = bounds[first_row][0], bounds[last_row][1]
    prefix, body = actions[:start], actions[start:stop]
    if replacement is not None:
        body = replacement
    if overlay is not None:
        if overlay_after is None or not 0 <= overlay_after < len(body):
            raise ValueError("overlay requires a valid number of predecessor frames")
        if tuple(overlay["edge"]) != edge or len(overlay["visits"]) != 1:
            raise ValueError("expected one visit on the same edge")
        visit = overlay["visits"][0]
        actions_by_frame = {row["before"]: row["mask"] for row in overlay["inputs"]}
        authored = [[int(bool(actions_by_frame[frame] & (0x8000 >> i))) for i in range(12)]
                    for frame in range(visit["start"]["frame"], visit["end"]["frame"])]
        body = np.concatenate((body[:overlay_after], np.asarray(authored, dtype=body.dtype)))
    if body.ndim != 2 or body.shape[1] != len(SNES_BUTTON_NAMES) or not np.isin(body, (0, 1)).all():
        raise ValueError("expected binary SNES-12 actions")
    geometry = None
    rows = []
    env = make_dev_env()
    try:
        env.reset()
        for action in prefix:
            env.step(action)
        for i in range(len(body) + 1):
            ram = env.get_ram()
            row = {"frame": start + i,
                   **{key: word(ram, value) for key, value in WORDS.items()},
                   **{key: int(ram[value]) for key, value in BYTES.items()}}
            if row["room_id"] == edge[1] and settled(row):
                full = read_bank7e_wram(env)
                width, height = word(full, 0x07A5), word(full, 0x07A7)
                if geometry is None:
                    geometry = {"frame": row["frame"], "room_id": edge[1], "width": width,
                                "height": height, "tiles": tile_map(full, width * height)}
                row["ceiling_tiles"] = tile_map(full, 4 * width)
            rows.append(row)
            if i < len(body):
                env.step(body[i])
        endpoint = resources(env)
    finally:
        env.close()
    provenance = {
        "core": "Snes9x", "emulator": "stable-retro", "version": version("stable-retro"),
        "boot": "power-on tape", "rom_sha1": rom_sha1, "tape_sha256": report["tape_sha256"],
        "played_sha256": sha256(prefix.tobytes() + body.tobytes()).hexdigest(),
        "source_rows": [first_row, last_row],
        "replacement": replacement is not None, "endpoint_resources": endpoint,
    }
    if overlay is not None:
        provenance["overlay"] = {"after_predecessor_frames": overlay_after,
                                 "source": overlay["provenance"], "visit": overlay["visits"][0]}
    return assemble(rows, [mask(a) for a in body], offset=0, edge=edge,
                    provenance=provenance, geometry=geometry)


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edge", nargs=3, type=lambda v: int(v, 0), default=CLIMB_EDGE)
    sub = parser.add_subparsers(dest="source", required=True)
    native = sub.add_parser("native")
    native.add_argument("movie", type=Path)
    native.add_argument("series", type=Path)
    native.add_argument("out", type=Path)
    native.add_argument("--frames", nargs=2, type=int, required=True)
    native.add_argument("--offset", type=int, default=-1)
    tape = sub.add_parser("tape")
    tape.add_argument("stem", type=Path)
    tape.add_argument("out", type=Path)
    tape.add_argument("--rows", nargs=2, type=int, required=True)
    tape.add_argument("--replacement", type=Path)
    tape.add_argument("--overlay", type=Path, help="Substitute another trace's measured visit inputs")
    tape.add_argument("--overlay-after", type=int, help="Predecessor frames to keep before the overlay")
    args = parser.parse_args()
    edge = tuple(args.edge)
    if args.source == "native":
        result = native_trace(args.movie, args.series, *args.frames, edge, args.offset)
    else:
        replacement = None
        if args.replacement:
            with np.load(args.replacement) as archive:
                replacement = archive["actions"]
        if (args.overlay is None) != (args.overlay_after is None):
            parser.error("--overlay and --overlay-after must be used together")
        overlay = json.loads(args.overlay.read_text()) if args.overlay else None
        result = tape_trace(args.stem, *args.rows, edge, replacement=replacement,
                            overlay=overlay, overlay_after=args.overlay_after)
    write_json(args.out, result)
    print(json.dumps({"visits": result["visits"], "alignment": result["alignment"]}))


if __name__ == "__main__":
    main()
