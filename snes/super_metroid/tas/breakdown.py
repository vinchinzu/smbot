"""Break down TAS room traces into phases, techniques, and BeamSpec guides.

Instead of replaying TAS button tapes verbatim, use this module to see *why*
the TAS is faster in a room (e.g., skipping an E-Tank until return, killing a
gray-door enemy on pass 1, moonfalling, wall-kicking, closing item boxes on the
first accepted frame) and to extract clean geometric guides for
:class:`super_metroid.routes.skills.beam.BeamSpec`.

CLI::

    uv run python -m super_metroid.tas.breakdown hijump_4010M
    uv run python -m super_metroid.tas.breakdown hijump_4010M/A9E5.json --vs v11_r140_base_clean
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from super_metroid.paths import RECORDINGS_DIR, TAS_SLICE_DIR
from super_metroid.tas.movement_trace import names as pad_names

# Pose groups used to classify movement techniques without ROM-specific hacks.
_ELEVATOR_POSE = 0x9B
_WALL_KICK_POSES = frozenset({0x83, 0x84})
_MORPH_POSES = frozenset({
    0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x37, 0x38, 0x41,
    0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80,
})
_SPIN_POSES = frozenset({0x19, 0x1A, 0x81, 0x82})
_PAD_X = 0x0040
_PAD_SELECT = 0x2000
_PAD_Y = 0x4000
_PAD_DOWN = 0x0400
_PAD_UP = 0x0800
_PAD_L = 0x0020
_PAD_R = 0x0010


def _signed_i16(value: int) -> int:
    return value - 0x10000 if value >= 0x8000 else value


@dataclass(frozen=True)
class TasEvent:
    """One semantic event inside a TAS room slice."""

    frame: int
    kind: str  # item_box | shot | down_shot | up_shot | bomb_lay | weapon_switch | wall_kick | moonfall | mockball
    x: int
    y: int
    detail: str = ""


@dataclass(frozen=True)
class TasPhase:
    """One contiguous semantic segment of a TAS room visit."""

    kind: str  # elevator | item_box | moonfall | morph_roll | climb | descent | move
    start: int
    end: int
    start_xy: tuple[int, int]
    end_xy: tuple[int, int]
    techniques: tuple[str, ...] = ()

    @property
    def frames(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class RoomBreakdown:
    """Structured analysis of a single TAS room slice."""

    source: str
    room: int
    active_frames: int
    total_frames: int
    elevator_frames: int
    box_frames: int
    move_frames: int
    start_xy: tuple[int, int]
    door_xy: tuple[int, int]
    next_xy: tuple[int, int]
    techniques: frozenset[str]
    events: tuple[TasEvent, ...]
    phases: tuple[TasPhase, ...]

    def format_summary(self) -> str:
        techs = ", ".join(sorted(self.techniques)) or "none"
        lines = [
            f"=== {self.source} (room 0x{self.room:04X}) ===",
            f"  frames: total={self.total_frames}f  active={self.active_frames}f  "
            f"(move={self.move_frames}f, box={self.box_frames}f, elev={self.elevator_frames}f, "
            f"door={self.total_frames - self.active_frames}f)",
            f"  path  : {self.start_xy} -> door {self.door_xy} -> next {self.next_xy}",
            f"  tech  : {techs}",
            "  phases:",
        ]
        for ph in self.phases:
            extra = f" [{', '.join(ph.techniques)}]" if ph.techniques else ""
            lines.append(
                f"    {ph.start:4d}..{ph.end:4d} ({ph.frames:3d}f) {ph.kind:<11s} "
                f"{ph.start_xy} -> {ph.end_xy}{extra}"
            )
        if self.events:
            lines.append("  key events:")
            for ev in self.events:
                det = f" ({ev.detail})" if ev.detail else ""
                lines.append(f"    f={ev.frame:4d}: {ev.kind:<14s} @ ({ev.x:4d},{ev.y:4d}){det}")
        return "\n".join(lines)


def load_slice_rows(path: Path) -> tuple[int, list[dict[str, int]]]:
    """Load a ``tas/slices/<group>/<ROOM>.json`` file as ``(room_id, rows)``."""
    data = json.loads(path.read_text(encoding="utf-8"))
    fields = data["fields"]
    rows = [dict(zip(fields, row)) for row in data["frames"]]
    room = int(str(data["room"]), 16)
    return room, rows


def resolve_slice_path(spec: str | Path) -> Path:
    """Resolve a slice file path or ``<group>/<ROOM>`` relative to ``TAS_SLICE_DIR``."""
    p = Path(spec)
    if p.exists():
        return p
    cand = TAS_SLICE_DIR / p
    if cand.exists():
        return cand
    if cand.with_suffix(".json").exists():
        return cand.with_suffix(".json")
    raise FileNotFoundError(f"TAS slice not found: {spec}")


def _detect_frozen_boxes(rows: Sequence[dict[str, int]], door: int, min_len: int = 80) -> list[tuple[int, int]]:
    """Return ``(start, end)`` intervals where Samus is completely frozen (item message box)."""
    boxes: list[tuple[int, int]] = []
    run = 0
    for i in range(1, door):
        a, b = rows[i - 1], rows[i]
        same_pos = (a["x"], a["y"], a["pose"]) == (b["x"], b["y"], b["pose"])
        if same_pos and b["pose"] != _ELEVATOR_POSE:
            run += 1
        else:
            if run >= min_len:
                boxes.append((i - run, i))
            run = 0
    if run >= min_len:
        boxes.append((door - run, door))
    return boxes


def _classify_frame(row: dict[str, int], in_box: bool) -> str:
    if in_box:
        return "item_box"
    pose = row["pose"]
    if pose == _ELEVATOR_POSE:
        return "elevator"
    vy = _signed_i16(row["velocity_y"])
    if vy < 0 and row["vertical_direction"] == 0:
        return "moonfall"
    if pose in _MORPH_POSES:
        return "morph_roll"
    return "move"


def breakdown_slice(path: str | Path) -> RoomBreakdown:
    """Decompose a TAS room slice into phases, techniques, and discrete events."""
    resolved = resolve_slice_path(path)
    room, rows = load_slice_rows(resolved)
    door = next((i for i, r in enumerate(rows) if r["gs"] != 8), len(rows))
    boxes = _detect_frozen_boxes(rows, door)
    box_mask = [False] * door
    for a, b in boxes:
        for i in range(a, b):
            box_mask[i] = True

    events: list[TasEvent] = []
    techniques: set[str] = set()
    for a, b in boxes:
        techniques.add("item_box")
        events.append(TasEvent(a, "item_box", rows[a]["x"], rows[a]["y"], f"{b - a}f"))

    prev_pad = 0
    prev_pose = -1
    saw_moonfall = False
    saw_mockball = False
    arm_pumps = 0
    for i in range(door):
        r = rows[i]
        pad = r["pad"]
        pose = r["pose"]
        new_pad = pad & ~prev_pad
        if not box_mask[i]:
            if pose in _WALL_KICK_POSES and prev_pose not in _WALL_KICK_POSES:
                techniques.add("wall_kick")
                events.append(TasEvent(i, "wall_kick", r["x"], r["y"]))
            vy = _signed_i16(r["velocity_y"])
            if vy < 0 and r["vertical_direction"] == 0:
                techniques.add("moonfall")
                if not saw_moonfall:
                    saw_moonfall = True
                    events.append(TasEvent(i, "moonfall", r["x"], r["y"], f"vy={vy}"))
            if pose in _MORPH_POSES:
                techniques.add("morph_roll")
                if (r["velocity_x"] >= 2 or r["momentum_x"] >= 2) and not saw_mockball:
                    saw_mockball = True
                    techniques.add("mockball")
                    events.append(TasEvent(i, "mockball", r["x"], r["y"], f"vx={r['velocity_x']}"))
            if new_pad & _PAD_SELECT:
                techniques.add("weapon_switch")
                events.append(TasEvent(i, "weapon_switch", r["x"], r["y"], "SELECT"))
            elif new_pad & _PAD_Y:
                techniques.add("weapon_switch")
                events.append(TasEvent(i, "weapon_switch", r["x"], r["y"], "Y_cancel"))
            if new_pad & _PAD_X:
                if pose in _MORPH_POSES:
                    techniques.add("bomb_lay")
                    events.append(TasEvent(i, "bomb_lay", r["x"], r["y"]))
                elif pad & _PAD_DOWN:
                    techniques.add("down_shot")
                    events.append(TasEvent(i, "down_shot", r["x"], r["y"], "+".join(pad_names(pad))))
                elif pad & _PAD_UP:
                    techniques.add("up_shot")
                    events.append(TasEvent(i, "up_shot", r["x"], r["y"], "+".join(pad_names(pad))))
                else:
                    events.append(TasEvent(i, "shot", r["x"], r["y"], "+".join(pad_names(pad))))
            if (new_pad & (_PAD_L | _PAD_R)) and pose in (0x09, 0x0A, 0x0B, 0x0C, 0x0F, 0x10, 0x11, 0x12):
                arm_pumps += 1
        prev_pad = pad
        prev_pose = pose
    if arm_pumps >= 3:
        techniques.add("arm_pump")

    # Segment frames into contiguous phases, merging tiny (<6f) blips into neighbors.
    raw_labels = [_classify_frame(rows[i], box_mask[i]) for i in range(door)]
    spans: list[list[Any]] = []
    for i, kind in enumerate(raw_labels):
        if spans and spans[-1][0] == kind:
            spans[-1][2] = i + 1
        else:
            spans.append([kind, i, i + 1])

    merged: list[list[Any]] = []
    for span in spans:
        if (
            merged
            and span[0] not in ("item_box", "elevator")
            and merged[-1][0] not in ("item_box", "elevator")
            and (span[2] - span[1]) < 8
        ):
            merged[-1][2] = span[2]
        else:
            merged.append(span)

    phases: list[TasPhase] = []
    for kind, a, b in merged:
        sxy = (rows[a]["x"], rows[a]["y"])
        exy = (rows[b - 1]["x"], rows[b - 1]["y"])
        refined = kind
        if kind == "move":
            dy = exy[1] - sxy[1]
            if dy <= -80:
                refined = "climb"
            elif dy >= 80:
                refined = "descent"
        ph_techs = tuple(sorted({
            ev.kind for ev in events if a <= ev.frame < b and ev.kind not in ("item_box",)
        }))
        phases.append(TasPhase(refined, a, b, sxy, exy, ph_techs))

    elev_f = sum(1 for lbl in raw_labels if lbl == "elevator")
    box_f = sum(1 for lbl in raw_labels if lbl == "item_box")
    move_f = door - elev_f - box_f
    try:
        src = str(resolved.relative_to(TAS_SLICE_DIR))
    except ValueError:
        src = resolved.name

    return RoomBreakdown(
        source=src,
        room=room,
        active_frames=door,
        total_frames=len(rows),
        elevator_frames=elev_f,
        box_frames=box_f,
        move_frames=move_f,
        start_xy=(rows[0]["x"], rows[0]["y"]),
        door_xy=(rows[door - 1]["x"], rows[door - 1]["y"]),
        next_xy=(rows[-1]["x"], rows[-1]["y"]),
        techniques=frozenset(techniques),
        events=tuple(events),
        phases=tuple(phases),
    )


def guide_from_slice(
    path: str | Path,
    *,
    start: int = 0,
    end: int | None = None,
    step_px: float = 36.0,
    skip_elevator: bool = True,
    skip_boxes: bool = True,
) -> tuple[tuple[int, int], ...]:
    """Extract a distance-sampled ``(x, y)`` guide polyline for :class:`BeamSpec`.

    Drops elevator and frozen message-box frames so the guide represents pure
    spatial progression rather than stationary waits.
    """
    resolved = resolve_slice_path(path)
    _, rows = load_slice_rows(resolved)
    door = next((i for i, r in enumerate(rows) if r["gs"] != 8), len(rows))
    stop = door if end is None else min(end, door)
    boxes = _detect_frozen_boxes(rows, door) if skip_boxes else []
    box_mask = [False] * door
    for a, b in boxes:
        for i in range(a, b):
            box_mask[i] = True

    pts: list[tuple[int, int]] = []
    last_xy: tuple[int, int] | None = None
    for i in range(max(0, start), stop):
        r = rows[i]
        if skip_elevator and r["pose"] == _ELEVATOR_POSE:
            continue
        if skip_boxes and box_mask[i]:
            continue
        xy = (int(r["x"]), int(r["y"]))
        if not pts:
            pts.append(xy)
            last_xy = xy
        else:
            assert last_xy is not None
            if math.hypot(xy[0] - last_xy[0], xy[1] - last_xy[1]) >= step_px:
                pts.append(xy)
                last_xy = xy
    if stop > start:
        final_xy = (int(rows[stop - 1]["x"]), int(rows[stop - 1]["y"]))
        if not pts or pts[-1] != final_xy:
            pts.append(final_xy)
    return tuple(pts)


@dataclass(frozen=True)
class RunGapBreakdown:
    """Why a room visit in our run is slower than a TAS reference slice."""

    tas_source: str
    room: int
    ours_total: int
    tas_total: int
    ours_active: int
    tas_active: int
    ours_idle_move: int  # stationary non-elevator, non-box frames in our run
    ours_box: int
    tas_box: int
    missing_techniques: tuple[str, ...]

    @property
    def gap(self) -> int:
        return self.ours_total - self.tas_total

    def format_line(self) -> str:
        miss = ",".join(self.missing_techniques) or "-"
        return (
            f"0x{self.room:04X} ({self.tas_source}): ours={self.ours_total}f vs tas={self.tas_total}f "
            f"(gap {self.gap:+d}f) | active {self.ours_active} vs {self.tas_active}, "
            f"box {self.ours_box} vs {self.tas_box}, ours_idle={self.ours_idle_move}f | "
            f"tas_tech_missing=[{miss}]"
        )


def compare_run_to_tas(
    slice_path: str | Path,
    stem: str,
    *,
    occurrence: int = 0,
) -> RunGapBreakdown:
    """Compare one TAS slice against the matching room visit in ``review/<stem>/telemetry.npz``."""
    tb = breakdown_slice(slice_path)
    z = np.load(RECORDINGS_DIR / "review" / stem / "telemetry.npz")
    rooms = z["room"]
    changes = [0] + list(np.flatnonzero(np.diff(rooms.astype(np.int64))) + 1) + [len(rooms)]
    visits = [
        (int(changes[i]), int(changes[i + 1]))
        for i in range(len(changes) - 1)
        if int(rooms[changes[i]]) == tb.room
    ]
    if occurrence >= len(visits):
        raise ValueError(f"Room 0x{tb.room:04X} visit #{occurrence} not in {stem} (found {len(visits)})")
    a, b = visits[occurrence]
    gs = z["gs"][a:b]
    xs = z["x"][a:b]
    ys = z["y"][a:b]
    poses = z["pose"][a:b]
    active_indices = np.flatnonzero(gs == 8)
    ours_active = int(len(active_indices))

    # Count frozen message-box runs (>=80f stationary) and shorter idle/settle frames.
    ours_box = 0
    ours_idle = 0
    run = 0
    prev = None
    for idx in active_indices:
        cur = (int(xs[idx]), int(ys[idx]), int(poses[idx]))
        if cur[2] == _ELEVATOR_POSE:
            if run >= 80:
                ours_box += run
            elif run >= 4:
                ours_idle += run
            run = 0
            prev = cur
            continue
        if prev is not None and cur == prev:
            run += 1
        else:
            if run >= 80:
                ours_box += run
            elif run >= 4:
                ours_idle += run
            run = 0
        prev = cur
    if run >= 80:
        ours_box += run
    elif run >= 4:
        ours_idle += run

    ours_tech: set[str] = set()
    pose_set = {int(p) for p in poses}
    if pose_set & _WALL_KICK_POSES:
        ours_tech.add("wall_kick")
    if pose_set & _MORPH_POSES:
        ours_tech.add("morph_roll")
    if ours_box > 0:
        ours_tech.add("item_box")
    missing = tuple(sorted(tb.techniques - ours_tech))

    return RunGapBreakdown(
        tas_source=tb.source,
        room=tb.room,
        ours_total=b - a,
        tas_total=tb.total_frames,
        ours_active=ours_active,
        tas_active=tb.active_frames,
        ours_idle_move=ours_idle,
        ours_box=ours_box,
        tas_box=tb.box_frames,
        missing_techniques=missing,
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Break down TAS room slices into phases and techniques.")
    parser.add_argument("target", help="Slice file or group folder under tas/slices/")
    parser.add_argument("--vs", help="Review telemetry stem (e.g. v11_r140_base_clean) to diff against")
    parser.add_argument("--guide", action="store_true", help="Also print extracted BeamSpec guide polyline")
    args = parser.parse_args(argv)

    p = resolve_slice_path(args.target)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]
    for f in files:
        bd = breakdown_slice(f)
        print(bd.format_summary())
        if args.guide:
            print("  guide :", guide_from_slice(f))
        if args.vs:
            try:
                gap = compare_run_to_tas(f, args.vs)
                print("  vs run:", gap.format_line())
            except ValueError as err:
                print(f"  vs run: ({err})")
        print()


__all__ = [
    "RoomBreakdown",
    "RunGapBreakdown",
    "TasEvent",
    "TasPhase",
    "breakdown_slice",
    "compare_run_to_tas",
    "guide_from_slice",
    "load_slice_rows",
    "resolve_slice_path",
]

if __name__ == "__main__":
    main()
