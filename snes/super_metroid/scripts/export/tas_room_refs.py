#!/usr/bin/env python3
"""Cut per-room reference traces for the TAS-follow skill out of an lsnes dump.

The dump is ``tas/oracle/run_lsnes_100.sh`` with ``SERIES_STRIDE=1``. Each
output holds one room's frames from its first controlled frame up to the next
room's first controlled frame, as ``routes/skills/tas_follow.py`` reads them.

    uv run python snes/super_metroid/scripts/export/tas_room_refs.py
    uv run python snes/super_metroid/scripts/export/tas_room_refs.py \
      --room 9CB3 --after 36000 --out snes/super_metroid/tas/slices/dachora_4010M
    uv run python snes/super_metroid/scripts/export/tas_room_refs.py \
      --series .../sniq_low_3273M_charge/series.jsonl --movie sniq_low_3273M.lsmv \
      --room 9D19 --after 35721 --out snes/super_metroid/tas/slices/charge_exit_3273M
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from super_metroid.paths import RECORDINGS_DIR
from super_metroid.routes.skills.tas_follow import FIELDS, REF_DIR

# The 100% movie's escape: Tourian Escape Rooms 1-4, and the Climb for the last entry.
ESCAPE_ROOMS = (0xDE4D, 0xDE7A, 0xDEA7, 0xDEDE)
MOVIE = "sniq_100_4010M.lsmv"


def room_frames(series: list[dict], room: int, after: int) -> list[dict]:
    """Rows of the first visit to ``room`` past ``after``, through the next room's control."""
    start = next(
        i for i, r in enumerate(series)
        if r["frame"] >= after and r["room_id"] == room and r["gs"] == 8
    )
    left = next(i for i in range(start, len(series)) if series[i]["room_id"] != room)
    end = next(i for i in range(left, len(series)) if series[i]["gs"] == 8)
    return series[start : end + 1]


def export(
    series_path: Path, out_dir: Path, rooms: tuple[int, ...], after: int, movie: str = MOVIE
) -> list[Path]:
    series = []
    with series_path.open() as handle:
        for line in handle:
            row = json.loads(line)
            if row["frame"] >= after:
                series.append(row)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for room in rooms:
        rows = room_frames(series, room, after)
        path = out_dir / f"{room:04X}.json"
        payload = {
            "movie": movie,
            "room": f"0x{room:04X}",
            "control_frame": rows[0]["frame"],
            "fields": list(FIELDS),
            "frames": [[row[name] for name in FIELDS] for row in rows],
        }
        text = json.dumps(payload, separators=(",", ":"))
        path.write_text(text.replace("],[", "],\n[") + "\n", encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--series", type=Path,
        default=RECORDINGS_DIR / "tas_oracle" / "sniq_100_route" / "series.jsonl",
    )
    parser.add_argument("--out", type=Path, default=REF_DIR)
    parser.add_argument("--after", type=int, default=219_000, help="Ignore movie frames before this")
    parser.add_argument("--room", action="append", type=lambda s: int(s, 16))
    parser.add_argument("--movie", default=MOVIE, help="Movie name recorded in the slice")
    args = parser.parse_args(argv)
    rooms = tuple(args.room or ESCAPE_ROOMS)
    for path in export(args.series, args.out, rooms, args.after, args.movie):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
