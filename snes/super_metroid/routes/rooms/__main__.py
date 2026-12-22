"""CLI inspector for the room-indexed crossing catalog.

Usage:
    python -m super_metroid.routes.rooms --summary
    python -m super_metroid.routes.rooms --overlaps
    python -m super_metroid.routes.rooms 0xB4AD
"""

from __future__ import annotations

import argparse
import sys

from super_metroid.routes.rooms.catalog import describe_room, load_room_catalog, summarize_overlaps


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inspect constraint-indexed room crossings.")
    ap.add_argument("room", nargs="?", help="Hex room ID (e.g. 0xB4AD) to inspect")
    ap.add_argument("--overlaps", action="store_true", help="List multi-variant crossings")
    ap.add_argument("--summary", action="store_true", help="Print catalog totals")
    args = ap.parse_args(argv)

    if args.room:
        print(describe_room(int(args.room, 0)))
        return 0
    if args.overlaps:
        print(summarize_overlaps())
        return 0
    cat = load_room_catalog()
    multi = sum(1 for vs in cat.values() if len(vs) > 1)
    rooms = len({src for src, _ in cat})
    print(f"Rooms: {rooms} | Unique (from, to) crossings: {len(cat)} | Single-variant: {len(cat) - multi} | Multi-variant: {multi}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
