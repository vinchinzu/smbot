"""Project an ordered room-leg plan onto the splice policy builder's rows."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from super_metroid.paths import GAME_DIR
from super_metroid.ram import SuperMetroidState


@dataclass(frozen=True)
class LegPlan:
    """A room plan with pinned inputs and optional profile-specific entry loadouts."""

    plan: str
    source_stem: str
    source_sha256: str
    prefix_end_frames: tuple[int, ...]
    entry_loadout_overrides: Mapping[int, Mapping[str, Any]] = field(default_factory=dict, hash=False)
    allowed_detour_rooms: Mapping[int, tuple[str, ...]] = field(default_factory=dict, hash=False)

    @property
    def native_movie(self) -> bool:
        return Path(self.source_stem).suffix.lower() == ".lsmv"

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LegPlan:
        return cls(
            plan=str(data["plan"]),
            source_stem=str(data["source_stem"]),
            source_sha256=str(data["source_sha256"]),
            prefix_end_frames=tuple(int(frame) for frame in data.get("prefix_end_frames", ())),
            entry_loadout_overrides={
                int(row): dict(loadout)
                for row, loadout in data.get("entry_loadout_overrides", {}).items()
            },
            allowed_detour_rooms={
                int(row): tuple(str(room) for room in rooms)
                for row, rooms in data.get("allowed_detour_rooms", {}).items()
            },
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "plan": self.plan,
            "source_stem": self.source_stem,
            "source_sha256": self.source_sha256,
            "prefix_end_frames": list(self.prefix_end_frames),
        }
        if self.entry_loadout_overrides:
            out["entry_loadout_overrides"] = {
                str(row): dict(loadout) for row, loadout in self.entry_loadout_overrides.items()
            }
        if self.allowed_detour_rooms:
            out["allowed_detour_rooms"] = {
                str(row): list(rooms) for row, rooms in self.allowed_detour_rooms.items()
            }
        return out

    def project(self, tape_sha256: str, frame_count: int) -> dict[str, Any]:
        """Supply a boot row, one row per crossing, and the final objective."""
        data = json.loads((GAME_DIR / self.plan).read_text())
        if (data.get("schema_kind"), data.get("schema_version")) != ("super_metroid_route_plan", 1):
            raise ValueError(f"unsupported leg plan schema in {self.plan}")
        legs = data["legs"]
        if not legs:
            raise ValueError("leg plan needs at least one leg")
        native = self.native_movie
        if native:
            cuts = (0, *(int(leg["reference_frames"][0]) for leg in legs), frame_count)
        else:
            cuts = (0, *self.prefix_end_frames)
        maximum_cuts = len(legs) + 2
        if (
            not 2 <= len(cuts) <= maximum_cuts
            or any(end <= start for start, end in zip(cuts, cuts[1:]))
            or cuts[-1] > frame_count
        ):
            raise ValueError("leg plan requires increasing cuts within its source tape")
        if self.source_sha256 != tape_sha256:
            raise ValueError(f"{self.plan}: source tape does not match the pinned prefix")
        if native and (
            tape_sha256 != data["source"]["sha256"]
            or frame_count != data["source"]["movie_frames"]
            or any(tuple(leg["reference_frames"]) != cuts[i + 1:i + 3] for i, leg in enumerate(legs))
        ):
            raise ValueError(f"{self.plan}: movie frames disagree with the route plan")
        if any(not 1 <= row <= len(legs) for row in self.entry_loadout_overrides):
            raise ValueError(f"{self.plan}: entry loadout override row outside the route")
        entry_loadouts = [
            {**leg["loadout_on_entry"], **self.entry_loadout_overrides.get(row, {})}
            for row, leg in enumerate(legs, start=1)
        ]
        rows = [{
            "row": 0,
            "room": "0x0000",
            "to_room": legs[0]["from_room"],
            "name": "Power-on to Ceres control",
            "frames": cuts[1],
            "method": "source-prefix",
            "loadout_on_exit": entry_loadouts[0],
        }]
        for index, leg in enumerate(legs):
            row = index + 1
            following = legs[row] if row < len(legs) else None
            if leg["leg_index"] != index or leg["to_room"] != (following and following["from_room"]):
                raise ValueError(f"{self.plan}: discontinuity at leg {index}")
            rows.append({
                "row": row,
                "leg_index": index,
                "room": leg["from_room"],
                "to_room": leg["to_room"],
                "name": leg["from_name"],
                "segment": leg["split_id"],
                "edge_ids": leg["edge_ids"],
                "goal_phase": None if following else "ending_or_credits",
                "frames": cuts[row + 1] - cuts[row] if row + 1 < len(cuts) else 0,
                "method": "source-prefix" if row + 1 < len(cuts) else "unbound",
                "loadout_on_entry": entry_loadouts[index],
                "loadout_on_exit": entry_loadouts[row] if following else data.get(
                    "final_loadout", entry_loadouts[index],
                ),
                **({"allow_zero_energy_on_exit": True} if native and following
                   and following["reference_energy"] == 0 else {}),
                **({"door_on_exit": leg["door_on_exit"]} if "door_on_exit" in leg else {}),
                **({"allowed_detour_rooms": list(self.allowed_detour_rooms[row])}
                   if row in self.allowed_detour_rooms else {}),
            })
        return {"route_id": data["route_id"], "rows": rows, "tape_sha256": tape_sha256}


def check_loadout(expected: Mapping[str, Any], state: SuperMetroidState) -> list[str]:
    """Require the reference's collected gear and ammo capacities at a join."""
    failures = []
    for field, got in (("items", state.collected_items), ("beams", state.collected_beams)):
        want = int(expected[f"{field}_mask"], 16)
        if got != want:
            failures.append(f"{field}=0x{got:04X}, expected 0x{want:04X}")
    for field, got in (
        ("max_energy", state.max_health), ("max_missiles", state.max_missiles),
        ("max_supers", state.max_super_missiles), ("max_power_bombs", state.max_power_bombs),
    ):
        if got != expected[field]:
            failures.append(f"{field}={got}, expected {expected[field]}")
    if "max_reserve" in expected and state.max_reserve_health != expected["max_reserve"]:
        failures.append(f"max_reserve={state.max_reserve_health}, expected {expected['max_reserve']}")
    return failures


def check_leg_leave(row: Mapping[str, Any], state: SuperMetroidState) -> list[str]:
    """Check the planned inventory and, when specified, the destination door."""
    failures = check_loadout(row["loadout_on_exit"], state)
    if "door_on_exit" in row and state.door_def_ptr != int(row["door_on_exit"], 16):
        failures.append(f"door=0x{state.door_def_ptr:04X}, expected {row['door_on_exit']}")
    return failures
