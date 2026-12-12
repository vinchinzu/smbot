"""What looks bad on a tape: pauses, dithering, damage, bomb jumps, lost height.

Pure functions over :class:`review.telemetry.Telemetry` columns, so they run
without a ROM. Each finding carries the ledger row and the offset inside it,
which survive upstream frame shifts better than absolute frames.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterator

import numpy as np

from super_metroid.review.telemetry import Telemetry

FPS = 60.0
GS_PLAY = 8
POSE_ELEVATOR = 155
MORPH_POSES = frozenset({29, 30, 31, 32, 49, 50, 65, 66})
BOSS_ROOMS = frozenset({0xE0B5, 0x9804, 0xA59F, 0xCD13, 0xD95E, 0xDA60, 0xB32E, 0xDD58})
# SNES-12 button columns.
_B, _UP, _DOWN, _LEFT, _RIGHT, _A, _X = 0, 4, 5, 6, 7, 8, 9


@dataclass(frozen=True)
class Visit:
    """One stay in a room: from the first frame of its id to the next id."""

    room: int
    start: int
    end: int
    next_room: int
    nth: int  # occurrence of (room, next_room) on this tape

    @property
    def frames(self) -> int:
        return self.end - self.start

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.room, self.next_room, self.nth)


@dataclass(frozen=True)
class Finding:
    kind: str  # pause | dither | damage | bombjump | fallback
    start: int
    end: int
    room: int
    row: int
    offset: int
    cost: int  # frames a viewer sits through; damage uses energy * 6
    detail: str
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def room_visits(t: Telemetry) -> list[Visit]:
    room = t.room
    if not len(room):
        return []
    edges = [0, *(np.flatnonzero(np.diff(room)) + 1).tolist(), len(room)]
    seen: dict[tuple[int, int], int] = {}
    out = []
    for start, end in zip(edges, edges[1:]):
        rid = int(room[start])
        nxt = int(room[end]) if end < len(room) else 0
        nth = seen.get((rid, nxt), 0)
        seen[(rid, nxt)] = nth + 1
        out.append(Visit(rid, start, end, nxt, nth))
    return out


def ordinary_mask(t: Telemetry) -> np.ndarray:
    return (t.gs == GS_PLAY) & (t.door == 0) & (t.room != 0)


def _runs(mask: np.ndarray) -> Iterator[tuple[int, int]]:
    padded = np.concatenate(([False], mask, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    for start, end in zip(edges[::2], edges[1::2]):
        yield int(start), int(end)


def _merge(runs: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in runs:
        if out and start - out[-1][1] <= gap:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out


def _step_distance(t: Telemetry) -> np.ndarray:
    dist = np.zeros(len(t), dtype="f4")
    dist[1:] = np.abs(np.diff(t.x)) + np.abs(np.diff(t.y))
    dist[1:][np.diff(t.room.astype(np.int32)) != 0] = 99.0
    return dist


def _pickup_frames(t: Telemetry) -> np.ndarray:
    """Frames where an item, beam or tank count went up."""
    hit = np.zeros(len(t), dtype=bool)
    for name in ("items", "beams", "max_missiles", "max_supers", "max_pbs", "max_energy"):
        col = t.cols[name].astype(np.int32)
        hit[1:] |= np.diff(col) > 0
    return np.flatnonzero(hit)


class _Maker:
    def __init__(self, t: Telemetry) -> None:
        self.t = t
        self.bounds = t.row_bounds()
        self.starts = np.array([b[0] for b in self.bounds])

    def __call__(self, kind: str, start: int, end: int, cost: int, detail: str, tags: tuple[str, ...] = ()) -> Finding:
        i = int(np.searchsorted(self.starts, start, side="right")) - 1
        row_start, _end, row = self.bounds[i]
        return Finding(kind, start, end, int(self.t.room[start]), int(row["row"]), start - row_start, cost, detail, tags)


def pauses(t: Telemetry, *, min_frames: int = 24) -> list[Finding]:
    """Samus holds still in ordinary gameplay. Pickup fanfares are tagged."""
    still = ordinary_mask(t) & (_step_distance(t) < 0.2)
    make, pickups, out = _Maker(t), _pickup_frames(t), []
    for start, end in _merge(list(_runs(still)), gap=3):
        n = end - start
        if n < min_frames:
            continue
        tags = []
        if len(pickups) and np.any((pickups >= start - 480) & (pickups <= end)):
            tags.append("fanfare")
        if int(t.pose[start]) in (0, POSE_ELEVATOR):
            tags.append("elevator")
        if int(t.room[start]) in BOSS_ROOMS:
            tags.append("boss")
        held = float(t.actions[start:end].any(axis=1).mean())
        what = "stuck pushing buttons" if held > 0.6 else "standing idle"
        out.append(make("pause", start, end, n, f"{what} {n / FPS:.2f}s at ({int(t.x[start])},{int(t.y[start])})", tuple(tags)))
    return out


def dithers(t: Telemetry, *, window: int = 90, min_edges: int = 7, max_travel: float = 48.0) -> list[Finding]:
    """Tapping or reversing the D-pad without getting anywhere."""
    side = t.actions[:, _RIGHT].astype(np.int8) - t.actions[:, _LEFT].astype(np.int8)
    edge = np.zeros(len(t), dtype=np.int32)
    edge[1:] = (side[1:] != side[:-1]) & (side[1:] != 0)
    total = np.concatenate(([0], np.cumsum(edge)))
    ok = ordinary_mask(t)
    bad = np.zeros(len(t), dtype=bool)
    for end in range(window, len(t), 3):
        start = end - window
        if total[end] - total[start] < min_edges or not ok[start:end].all():
            continue
        if np.ptp(t.x[start:end]) <= max_travel and np.ptp(t.y[start:end]) <= max_travel:
            bad[start:end] = True
    make = _Maker(t)
    return [
        make("dither", s, e, e - s, f"{int(total[e] - total[s])} direction taps in {(e - s) / FPS:.1f}s near ({int(t.x[s])},{int(t.y[s])})",
             ("boss",) if int(t.room[s]) in BOSS_ROOMS else ())
        for s, e in _merge(list(_runs(bad)), gap=12)
    ]


def damage(t: Telemetry, *, group: int = 90) -> list[Finding]:
    energy = t.energy.astype(np.int32)
    drop = np.zeros(len(t), dtype=np.int32)
    drop[1:] = np.maximum(energy[:-1] - energy[1:], 0)
    drop[t.gs != GS_PLAY] = 0
    hits = np.flatnonzero(drop)
    if not len(hits):
        return []
    make, out = _Maker(t), []
    for start, end in _merge([(int(i), int(i) + 1) for i in hits], gap=group):
        lost = int(drop[start:end].sum())
        if lost < 5:
            continue
        drain = int(drop[start:end].max()) <= 2
        out.append(make("damage", start, end, lost * 6, f"-{lost} energy ({'heat/acid drain' if drain else 'hit'}) at ({int(t.x[start])},{int(t.y[start])})",
                        ("drain",) if drain else ()))
    return out


def bomb_jumps(t: Telemetry, *, min_rise: float = 6.0) -> list[Finding]:
    """A bomb blast lifts the morph ball."""
    morph = np.isin(t.pose, list(MORPH_POSES))
    bomb_near = np.zeros(len(t), dtype=bool)
    for i in np.flatnonzero(t.bombs):
        bomb_near[i : i + 8] = True
    rising = morph & (t.vdir == 1) & bomb_near & ordinary_mask(t) & ((t.items & 0x1000) != 0)
    make, out = _Maker(t), []
    for start, end in _merge(list(_runs(rising)), gap=2):
        rise = float(t.y[max(start - 1, 0)] - t.y[start:end].min())
        if rise < min_rise:
            continue
        placed = np.flatnonzero(np.diff(t.bombs[max(start - 90, 0) : start].astype(np.int32)) > 0)
        first = max(start - 90, 0) + (int(placed[0]) if len(placed) else 0)
        out.append(make("bombjump", first, end, end - first, f"bomb jump, {int(rise)} px rise at ({int(t.x[start])},{int(t.y[start])})",
                        ("boss",) if int(t.room[start]) in BOSS_ROOMS else ()))
    return out


def fallbacks(t: Telemetry, *, depth: float = 56.0, climb: float = 150.0) -> list[Finding]:
    """In a climbing room Samus drops and has to regain height: a missed jump."""
    ok = ordinary_mask(t)
    make, out = _Maker(t), []
    for visit in room_visits(t):
        idx = np.flatnonzero(ok[visit.start : visit.end]) + visit.start
        if len(idx) < 60 or visit.room == 0:
            continue
        y = t.y[idx]
        # A climb ends well above where it started, wherever the low point was.
        if y[: len(y) // 3 + 1].max() - y[-len(y) // 4 - 1 :].min() < climb:
            continue
        top = float(y[0])
        top_at = 0
        low = top
        for k in range(1, len(idx)):
            value = float(y[k])
            if value <= top + 8:
                if low - top >= depth:
                    lost = int(idx[k] - idx[top_at])
                    out.append(make("fallback", int(idx[top_at]), int(idx[k]), lost,
                                    f"fell {int(low - top)} px from y={int(top)}, {lost / FPS:.1f}s to get back"))
                top, top_at, low = min(top, value), k if value <= top else top_at, value
            else:
                low = max(low, value)
    return out


def find_all(t: Telemetry) -> list[Finding]:
    out = [*pauses(t), *dithers(t), *damage(t), *bomb_jumps(t), *fallbacks(t)]
    return sorted(out, key=lambda f: f.start)


__all__ = [
    "BOSS_ROOMS", "Finding", "Visit", "bomb_jumps", "damage", "dithers", "fallbacks",
    "find_all", "ordinary_mask", "pauses", "room_visits",
]
