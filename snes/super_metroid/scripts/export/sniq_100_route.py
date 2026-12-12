"""Convert a native Sniq RAM series into a splice leg plan."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from super_metroid.paths import FULL_ROOM_GRAPH_PATH, GAME_DIR


MOVIE = GAME_DIR / "tas/ref/sniq_100_4010M.lsmv"
MOVIE_SHA256 = "1bd065d89b70c16efb6f9276e82b1c07fd57ec40095f030cc6efe6663458929c"
MOVIE_FRAMES = 222788
FIRST_CONTROL = 8538
OUTPUT = GAME_DIR / "docs/routes/sniq_100_route.json"

ITEMS = {
    0x0001: "Varia Suit", 0x0002: "Spring Ball", 0x0004: "Morph Ball",
    0x0008: "Screw Attack", 0x0020: "Gravity Suit", 0x0100: "Hi-Jump Boots",
    0x0200: "Space Jump", 0x1000: "Bombs", 0x2000: "Speed Booster",
    0x4000: "Grapple Beam", 0x8000: "X-Ray Scope",
}
BEAMS = {1: "Wave Beam", 2: "Ice Beam", 4: "Spazer Beam", 8: "Plasma Beam", 0x1000: "Charge Beam"}
EXPANSIONS = {
    "max_energy": ("Energy Tank", 100, 14),
    "max_missiles": ("Missile", 5, 46),
    "max_supers": ("Super Missile", 5, 10),
    "max_power_bombs": ("Power Bomb", 5, 10),
    "max_reserve": ("Reserve Tank", 100, 4),
}
# Boundaries identify visits by their native settled entries, including repeated rooms.
SPLITS = (
    ("ceres", 0xDF45, FIRST_CONTROL),
    ("crateria_opening", 0x91F8, 15000),
    ("green_pink_brinstar", 0x9AD9, 27000),
    ("xray_kraid", 0xA253, 46000),
    ("upper_norfair", 0xA7DE, 59000),
    ("lower_norfair_ridley", 0xB656, 75000),
    ("crocomire_ice_spazer", 0xAF14, 96000),
    ("wrecked_ship", 0x962A, 121000),
    ("west_maridia", 0xA322, 144400),
    ("sand_pits_plasma", 0xD5A7, 154500),
    ("draygon_maridia_exit", 0xD72A, 167900),
    ("brinstar_crateria_cleanup", 0xA408, 180700),
    ("tourian", 0xDAAE, 204000),
)


@dataclass(frozen=True)
class Reference:
    movie: Path
    sha256: str
    frames: int
    first_control: int
    submission: str
    publication: str
    bosses: tuple[str, ...]
    splits: tuple[tuple[str, int, int], ...]
    output: Path
    pickup_count: int
    all_items: bool = False


REFERENCES = {
    "100": Reference(
        MOVIE, MOVIE_SHA256, MOVIE_FRAMES, FIRST_CONTROL, "6381S", "4010M",
        ("Kraid", "Ridley", "Phantoon", "Draygon", "Mother Brain"), SPLITS, OUTPUT, 100,
        all_items=True,
    ),
    "any": Reference(
        GAME_DIR / "tas/ref/sniq_any_3653M.lsmv",
        "e53b1ce15b3f01516eb64c68a6db2911f91bd97197eb05960779561be5c7cbe9",
        129712, 8538, "5833S", "3653M",
        ("Kraid", "Ridley", "Draygon", "Phantoon", "Mother Brain"),
        (
            ("ceres", 0xDF45, 8500),
            ("crateria_opening", 0x91F8, 15000),
            ("green_pink_brinstar", 0x9AD9, 27000),
            ("xray", 0xA253, 38000),
            ("kraid", 0xA6A1, 42500),
            ("upper_norfair", 0xA7DE, 49000),
            ("lower_norfair_ridley", 0xB656, 58000),
            ("hi_jump_ice", 0xA7DE, 73000),
            ("suitless_maridia", 0xD21C, 80000),
            ("forgotten_highway", 0xD30B, 96000),
            ("wrecked_ship", 0xCBD5, 98500),
            ("tourian_approach", 0x93FE, 104000),
            ("tourian", 0xDAAE, 110000),
            ("escape", 0xDE4D, 126000),
        ),
        GAME_DIR / "docs/routes/sniq_any_route.json", 21,
    ),
}


def addr(value: int) -> str:
    return f"0x{value:04X}"


def loadout(row: dict) -> dict:
    return {"items_mask": addr(row["items"]), "beams_mask": addr(row["beams"]),
            **{key: row[key] for key in EXPANSIONS}}


def pickup_names(before: dict, after: dict) -> list[str]:
    gained = []
    for field, names in (("items", ITEMS), ("beams", BEAMS)):
        new_bits = after[field] ^ before[field]
        if new_bits & before[field] or new_bits & ~sum(names):
            raise ValueError(f"unexpected {field} change at movie frame {after['frame']}")
        gained.extend(name for bit, name in names.items() if new_bits & bit)
    for field, (name, amount, _) in EXPANSIONS.items():
        count, remainder = divmod(after[field] - before[field], amount)
        if count < 0 or remainder:
            raise ValueError(f"unexpected {field} change at movie frame {after['frame']}")
        gained.extend([name] * count)
    return gained


def read_visits(series: Path, reference: Reference) -> tuple[list[dict], list[dict], dict]:
    visits, pickups = [], []
    previous = None
    with series.open() as stream:
        for line in stream:
            row = json.loads(line)
            if row["frame"] < reference.first_control:
                continue
            if row["frame"] != (previous["frame"] + 1 if previous else reference.first_control):
                raise ValueError("expected a contiguous per-frame series from first Ceres control")
            settled = row["gs"] == 8 and not row["door_transition"]
            if settled and (not visits or (row["room_id"], row["door"]) != (
                visits[-1]["room_id"], visits[-1]["door"],
            )):
                visits.append(row)
            if previous is not None:
                pickups.extend({"frame": row["frame"], "room": addr(row["room_id"]),
                                "item": name, "x": row["x"], "y": row["y"]}
                               for name in pickup_names(previous, row))
            previous = row
    if previous is None or (previous["frame"], previous["room_id"]) != (reference.frames - 1, 0x91F8):
        raise ValueError(f"expected the complete #{reference.publication} series through the final ship approach")
    if len(pickups) != reference.pickup_count:
        raise ValueError(f"expected {reference.pickup_count} pickups for #{reference.publication}, found {len(pickups)}")
    if reference.all_items:
        expected = Counter({name: 1 for name in (*ITEMS.values(), *BEAMS.values())})
        expected.update({name: count for name, _, count in EXPANSIONS.values()})
        if Counter(p["item"] for p in pickups) != expected:
            raise ValueError("native trace does not account for all 100 items")
    return visits, pickups, previous


def make_plan(series: Path, category: str = "100") -> dict:
    reference = REFERENCES[category]
    if sha256(reference.movie.read_bytes()).hexdigest() != reference.sha256:
        raise ValueError(f"expected the published #{reference.publication} movie")
    visits, pickups, final = read_visits(series, reference)
    graph = json.loads(FULL_ROOM_GRAPH_PATH.read_text())
    names = {room["roomIdHex"]: room["name"] for room in graph["rooms"]}
    edges = defaultdict(list)
    for edge in graph["edges"]:
        pair = edge["source"]["roomIdHex"], edge["target"]["roomIdHex"]
        edges[pair].append(edge["connectionId"])

    starts = [next(i for i, row in enumerate(visits)
                   if row["room_id"] == room and row["frame"] >= earliest)
              for _, room, earliest in reference.splits]
    if starts != sorted(set(starts)):
        raise ValueError("expected strictly ordered chunk starts")
    splits, legs = [], []
    for (split, _, _), first, stop in zip(reference.splits, starts, [*starts[1:], len(visits)], strict=True):
        splits.append({"split_id": split, "first_row": first + 1, "last_row": stop})
        for index in range(first, stop):
            row = visits[index]
            successor = visits[index + 1] if index + 1 < len(visits) else None
            source = addr(row["room_id"])
            target = addr(successor["room_id"]) if successor else None
            end = successor["frame"] if successor else reference.frames
            leg_pickups = [p for p in pickups if row["frame"] <= p["frame"] < end]
            if any(p["room"] != source for p in leg_pickups):
                raise ValueError(f"pickup outside its source room at leg {index}")
            edge_ids = sorted(set(edges[source, target]))
            if target and not edge_ids:
                raise ValueError(f"reference leg {index} has no graph edge for {source} → {target}")
            legs.append({
                "leg_index": index, "split_id": split, "from_room": source,
                "from_name": names[source], "to_room": target,
                "to_name": names[target] if target else "Gunship (Credits)",
                "edge_ids": edge_ids, "reference_frames": [row["frame"], end],
                "reference_position": [row["x"], row["y"]], "reference_energy": row["energy"],
                "loadout_on_entry": loadout(row), "pickups": leg_pickups,
                **({"door_on_exit": addr(successor["door"])} if successor else {}),
            })
    return {
        "schema_version": 1,
        "schema_kind": "super_metroid_route_plan",
        "route_id": f"sniq_{category}_{reference.publication.lower()}",
        "route_family": "".join(boss[0] for boss in reference.bosses[:-1]),
        "status": "reference_plan",
        "source": {"submission": f"https://tasvideos.org/{reference.submission}",
                   "publication": f"https://tasvideos.org/{reference.publication}",
                   "runner": "Sniq", "movie": str(reference.movie.relative_to(GAME_DIR)),
                   "sha256": reference.sha256, "emulator": "lsnes rr2-beta23 / bsnes v085 Compatibility",
                   "movie_frames": reference.frames},
        "boss_order": list(reference.bosses),
        "pickup_count": len(pickups),
        "final_loadout": loadout(final),
        "splits": splits,
        "legs": legs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path, help="native lsnes per-frame series.jsonl")
    parser.add_argument("--category", choices=REFERENCES, default="100")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    plan = make_plan(args.series, args.category)
    # One line per crossing keeps room lookups and changes easy to scan.
    legs = plan.pop("legs")
    header = json.dumps(plan, indent=2).removesuffix("\n}")
    lines = ",\n".join("    " + json.dumps(leg) for leg in legs)
    out = args.out or REFERENCES[args.category].output
    out.write_text(f'{header},\n  "legs": [\n{lines}\n  ]\n}}\n')


if __name__ == "__main__":
    main()
