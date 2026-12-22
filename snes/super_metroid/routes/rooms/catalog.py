"""Constraint-aware room crossing catalog across all routes.

Every room crossing is indexed by ``(from_room, to_room)`` rather than by
route name (PRKD, KPDR, etc.). Multiple variants for the same crossing exist
only when they differ by inventory, resource, or objective constraints (for
example: Space Jump vs wall-jump, Speed Booster vs walk, taking vs skipping a
pickup). Routes supply constraints; rooms supply the best valid crossing.
"""

from __future__ import annotations

import functools
import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from super_metroid.paths import GAME_DIR
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.runtime import ControllerSession

PROFILES_DIR = GAME_DIR / "policies" / "route_profiles"
_CANONICAL_PROFILES: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("prkd_v11.json", 20, ("fast",)),
    ("v11_mainline.json", 10, ("full_gear",)),
)


def _parse_hex(val: Any) -> int:
    if val is None:
        return 0
    return int(val, 0) if isinstance(val, str) else int(val)


@dataclass(frozen=True)
class CrossingVariant:
    """One best-in-class controller for ``(from_room, to_room)`` under constraints."""

    from_room: int
    to_room: int
    target: str
    name: str = ""
    requires_items: int = 0
    forbids_items: int = 0
    requires_beams: int = 0
    min_hp: int = 1
    min_missiles: int = 0
    min_supers: int = 0
    min_pbs: int = 0
    tags: tuple[str, ...] = ()
    priority: int = 0

    def matches(
        self,
        state: Any,
        *,
        require_tags: Iterable[str] = (),
        forbid_tags: Iterable[str] = (),
    ) -> bool:
        """True when ``state`` satisfies this variant's inventory, resource, and tag constraints."""
        items = int(getattr(state, "equipped_items", 0))
        beams = int(getattr(state, "collected_beams", 0))
        if (items & self.requires_items) != self.requires_items:
            return False
        if self.forbids_items and (items & self.forbids_items):
            return False
        if (beams & self.requires_beams) != self.requires_beams:
            return False
        if int(getattr(state, "health", 99)) < self.min_hp:
            return False
        if int(getattr(state, "missiles", 0)) < self.min_missiles:
            return False
        if int(getattr(state, "super_missiles", 0)) < self.min_supers:
            return False
        if int(getattr(state, "power_bombs", 0)) < self.min_pbs:
            return False
        tag_set = set(self.tags)
        if any(t not in tag_set for t in require_tags):
            return False
        if any(t in tag_set for t in forbid_tags):
            return False
        return True

    def load(self) -> Callable[[ControllerSession], SuperMetroidState]:
        """Lazily resolve this variant's callable."""
        from super_metroid.splice.route_policy import resolve_skill

        fn, _ = resolve_skill(self.target)
        return fn

    def constraint_summary(self) -> str:
        parts: list[str] = []
        if self.requires_items:
            parts.append(f"items=0x{self.requires_items:04X}")
        if self.forbids_items:
            parts.append(f"!items=0x{self.forbids_items:04X}")
        if self.requires_beams:
            parts.append(f"beams=0x{self.requires_beams:04X}")
        if self.min_hp > 1:
            parts.append(f"E>={self.min_hp}")
        if self.min_missiles:
            parts.append(f"M>={self.min_missiles}")
        if self.min_supers:
            parts.append(f"S>={self.min_supers}")
        if self.min_pbs:
            parts.append(f"PB>={self.min_pbs}")
        if self.tags:
            parts.append(",".join(self.tags))
        return " ".join(parts) or "unconstrained"


def _canonical_target(target: str) -> str:
    """Resolve skill registry ids to canonical ``module:func`` strings for deduplication."""
    from super_metroid.splice.route_policy import SKILL_REGISTRY, _normalize_module_path

    if target in SKILL_REGISTRY:
        entry = SKILL_REGISTRY[target]
        return f"{_normalize_module_path(entry.module)}:{entry.func}"
    if ":" in target:
        mod, fn = target.split(":", 1)
        return f"{_normalize_module_path(mod)}:{fn}"
    return target


@functools.lru_cache(maxsize=4)
def load_room_catalog(
    profiles_dir: Path = PROFILES_DIR,
) -> dict[tuple[int, int], tuple[CrossingVariant, ...]]:
    """Build the deduplicated ``(from_room, to_room) -> variants`` catalog from route profiles."""
    by_pair: dict[tuple[int, int], list[CrossingVariant]] = defaultdict(list)
    seen: dict[tuple[int, int], set[str]] = defaultdict(set)

    for filename, base_prio, base_tags in _CANONICAL_PROFILES:
        path = profiles_dir / filename
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for rule in data.get("rules", ()):
            if rule.get("mode", "skill") != "skill":
                continue
            target = rule.get("target")
            if not isinstance(target, str) or not target:
                continue
            from_r = _parse_hex(rule.get("from_room"))
            to_r = _parse_hex(rule.get("to_room"))
            if from_r == 0 or to_r == 0:
                continue
            key = (from_r, to_r)
            canon = _canonical_target(target)
            if canon in seen[key]:
                continue
            seen[key].add(canon)

            ec = rule.get("entry_contract") or {}
            req_items = _parse_hex(ec.get("items_mask"))
            forb_items = _parse_hex(ec.get("forbid_items_mask"))
            req_beams = _parse_hex(ec.get("beams_mask"))
            # Infer Space Jump requirement when a full-gear variant uses a Space Jump module.
            low_t = canon.lower()
            if "space_jump" in low_t or "ridley_return:" in low_t or "post_draygon:" in low_t:
                req_items |= 0x0200
            tags = list(base_tags)
            if req_items & 0x0200:
                tags.append("space_jump")
            if "pickup" in low_t or "etank" in low_t or "collect" in low_t:
                tags.append("pickup")
            by_pair[key].append(
                CrossingVariant(
                    from_room=from_r,
                    to_room=to_r,
                    target=canon,
                    name=str(rule.get("name") or ""),
                    requires_items=req_items,
                    forbids_items=forb_items,
                    requires_beams=req_beams,
                    min_hp=max(1, int(ec.get("min_energy") or 1)),
                    min_missiles=int(ec.get("min_missiles") or 0),
                    min_supers=int(ec.get("min_supers") or 0),
                    min_pbs=int(ec.get("min_power_bombs") or 0),
                    tags=tuple(dict.fromkeys(tags)),
                    priority=base_prio,
                )
            )

    return {
        k: tuple(sorted(vs, key=lambda v: (-v.priority, -bin(v.requires_items).count("1"), v.target)))
        for k, vs in by_pair.items()
    }


def select_crossings(
    state: Any,
    to_room: int,
    *,
    require_tags: Iterable[str] = (),
    forbid_tags: Iterable[str] = (),
    catalog: dict[tuple[int, int], tuple[CrossingVariant, ...]] | None = None,
) -> list[CrossingVariant]:
    """Return every registered crossing for ``(state.room_id, to_room)`` valid under live constraints."""
    cat = catalog if catalog is not None else load_room_catalog()
    key = (int(state.room_id), int(to_room))
    return [
        v for v in cat.get(key, ())
        if v.matches(state, require_tags=require_tags, forbid_tags=forbid_tags)
    ]


def play_best_crossing(
    session: ControllerSession,
    to_room: int,
    *,
    require_tags: Iterable[str] = (),
    forbid_tags: Iterable[str] = (),
    cost: Callable[[int, SuperMetroidState, str], float] | None = None,
    race_variants: bool = False,
) -> SuperMetroidState:
    """Execute the best matching crossing for ``(session.state.room_id, to_room)``.

    When ``race_variants=True`` and multiple variants satisfy the current state
    and constraints, races them on isolated rollouts via :func:`race.best_line`.
    """
    eligible = select_crossings(
        session.state, to_room, require_tags=require_tags, forbid_tags=forbid_tags,
    )
    if not eligible:
        raise KeyError(
            f"no matching crossing for 0x{int(session.state.room_id):04X} -> 0x{int(to_room):04X}"
        )
    if race_variants and len(eligible) > 1:
        from super_metroid.routes.skills.race import best_line

        candidates = [(v.target.split(":")[-1], v.load()) for v in eligible]
        res = best_line(
            session,
            candidates,
            cost=cost,
            label=f"room_0x{int(session.state.room_id):04X}_to_0x{int(to_room):04X}",
        )
        return res.state
    return eligible[0].load()(session)


def describe_room(room_id: int) -> str:
    """Format all registered outgoing crossings and their constraints for ``room_id``."""
    cat = load_room_catalog()
    matches = [(k, vs) for k, vs in sorted(cat.items()) if k[0] == room_id]
    if not matches:
        return f"No registered outgoing crossings for room 0x{room_id:04X}"
    lines = [f"Room 0x{room_id:04X} ({len(matches)} outgoing destinations):"]
    for (_, dst), vs in matches:
        lines.append(f"  -> 0x{dst:04X} ({len(vs)} variant{'s' if len(vs) != 1 else ''}):")
        for v in vs:
            short = v.target.removeprefix("super_metroid.")
            lines.append(f"     [p={v.priority:2d}] {short}  ({v.constraint_summary()})")
    return "\n".join(lines)


def summarize_overlaps() -> str:
    """List crossings that currently carry more than one variant (consolidation radar)."""
    cat = load_room_catalog()
    multi = [(k, vs) for k, vs in sorted(cat.items()) if len(vs) > 1]
    single = len(cat) - len(multi)
    lines = [
        f"Room crossing catalog: {len(cat)} unique (from, to) pairs "
        f"({single} single-owner, {len(multi)} multi-variant)",
    ]
    for (src, dst), vs in multi:
        targets = " | ".join(
            f"{v.target.removeprefix('super_metroid.routes.rooms.')} [{v.constraint_summary()}]"
            for v in vs
        )
        lines.append(f"  0x{src:04X} -> 0x{dst:04X}: {targets}")
    return "\n".join(lines)


__all__ = [
    "CrossingVariant",
    "describe_room",
    "load_room_catalog",
    "play_best_crossing",
    "select_crossings",
    "summarize_overlaps",
]
