"""Resource audit for Map Rando banked tapes and progress reports (T2).

Analyzes per-step energy/ammo trajectories, predicted vs actual damage,
reachable Energy/Reserve Tanks walked past in visited rooms, and refill trips.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np

from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.spoiler_guide import SpoilerGuide

_TANK_ITEMS: frozenset[str] = frozenset({"ETank", "ReserveTank"})


@dataclass(frozen=True)
class StepAuditRow:
    """Resource and damage breakdown for one recorded step."""

    step_index: int
    room_id: int
    room_name: str
    from_node: int | None
    to_node: int | None
    action_kind: str
    success: bool
    frames: int
    energy_before: int | None
    energy_after: int | None
    energy_lost: int
    energy_gained: int
    predicted_damage: int
    missiles_before: int | None = None
    missiles_after: int | None = None
    supers_before: int | None = None
    supers_after: int | None = None
    power_bombs_before: int | None = None
    power_bombs_after: int | None = None
    item_collected: str | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PassedTankEvent:
    """An uncollected reachable Energy/Reserve Tank in a room Samus crossed."""

    step_index: int
    room_id: int
    room_name: str
    from_node: int
    tank_node: int
    item_name: str
    energy_before: int | None
    max_energy: int
    ammo_cost: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EdgeDamageSummary:
    """Aggregated observed vs predicted energy loss on one directed room edge."""

    room_id: int
    room_name: str
    from_node: int
    to_node: int
    visits: int
    damaged_visits: int
    losses: tuple[int, ...]
    mean_loss: float
    p80_loss: float
    max_loss: int
    predicted_damage: int

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["losses"] = list(self.losses)
        return d


@dataclass
class TapeResourceAudit:
    """Complete resource audit for a single tape or progress report."""

    source_path: str
    total_steps: int
    successful_steps: int
    failed_steps: int
    total_frames: int
    steps_below_50e: int
    damaged_crossings: int
    zero_predicted_damaged_crossings: int
    total_predicted_damage: int
    total_actual_damage: int
    refill_steps: int
    refill_successes: int
    farm_steps: int
    farm_successes: int
    tanks_collected: int
    tanks_passed: list[PassedTankEvent] = field(default_factory=list)
    edge_damage: list[EdgeDamageSummary] = field(default_factory=list)
    steps: list[StepAuditRow] = field(default_factory=list)

    @property
    def pct_steps_below_50e(self) -> float:
        return (100.0 * self.steps_below_50e / self.total_steps) if self.total_steps > 0 else 0.0

    @property
    def damage_prediction_ratio(self) -> float:
        if self.total_actual_damage <= 0:
            return 1.0
        return min(1.0, self.total_predicted_damage / self.total_actual_damage)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "total_steps": self.total_steps,
            "successful_steps": self.successful_steps,
            "failed_steps": self.failed_steps,
            "total_frames": self.total_frames,
            "steps_below_50e": self.steps_below_50e,
            "pct_steps_below_50e": round(self.pct_steps_below_50e, 2),
            "damaged_crossings": self.damaged_crossings,
            "zero_predicted_damaged_crossings": self.zero_predicted_damaged_crossings,
            "total_predicted_damage": self.total_predicted_damage,
            "total_actual_damage": self.total_actual_damage,
            "damage_prediction_ratio": round(self.damage_prediction_ratio, 4),
            "refill_steps": self.refill_steps,
            "refill_successes": self.refill_successes,
            "farm_steps": self.farm_steps,
            "farm_successes": self.farm_successes,
            "tanks_collected": self.tanks_collected,
            "tanks_passed": [t.to_dict() for t in self.tanks_passed],
            "edge_damage": [e.to_dict() for e in self.edge_damage],
            "steps": [s.to_dict() for s in self.steps],
        }

    def format_summary(self, *, top_edges: int = 10) -> str:
        lines = [
            f"Resource Audit: {self.source_path}",
            f"  Steps: {self.total_steps} ({self.successful_steps} ok, {self.failed_steps} fail), "
            f"frames={self.total_frames}",
            f"  Low energy (<50 E): {self.steps_below_50e}/{self.total_steps} ({self.pct_steps_below_50e:.1f}%)",
            f"  Damage: predicted={self.total_predicted_damage} E vs actual={self.total_actual_damage} E "
            f"({self.damage_prediction_ratio * 100.0:.1f}%), "
            f"damaged_crossings={self.damaged_crossings} "
            f"(zero_predicted={self.zero_predicted_damaged_crossings})",
            f"  Refills: {self.refill_successes}/{self.refill_steps}, "
            f"Farms: {self.farm_successes}/{self.farm_steps}, "
            f"Tanks collected: {self.tanks_collected}, Tanks passed: {len(self.tanks_passed)}",
        ]
        if self.tanks_passed:
            lines.append("  Passed reachable tanks:")
            for ev in self.tanks_passed:
                ammo_s = ", ".join(f"{v} {k}" for k, v in sorted(ev.ammo_cost.items()) if v > 0) or "none"
                lines.append(
                    f"    step {ev.step_index}: {ev.room_name} n{ev.from_node}->n{ev.tank_node} "
                    f"({ev.item_name}) at {ev.energy_before}/{ev.max_energy} E, ammo={ammo_s}"
                )
        damaged_edges = [e for e in self.edge_damage if e.damaged_visits > 0]
        if damaged_edges and top_edges > 0:
            lines.append(f"  Top damaged edges (top {min(top_edges, len(damaged_edges))}):")
            for e in damaged_edges[:top_edges]:
                lines.append(
                    f"    0x{e.room_id:04X} {e.room_name} n{e.from_node}->n{e.to_node}: "
                    f"mean={e.mean_loss:.1f} p80={e.p80_loss:.1f} max={e.max_loss} "
                    f"pred={e.predicted_damage} losses={list(e.losses)}"
                )
        return "\n".join(lines)


def _percentile(values: Sequence[int | float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    pos = max(0.0, min(1.0, q)) * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + frac * (ordered[hi] - ordered[lo])


def _normalize_item_token(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    low = s.lower().replace(" ", "").replace("_", "").replace("-", "")
    mapping = {
        "energytank": "ETank",
        "etank": "ETank",
        "reservetank": "ReserveTank",
        "reserve": "ReserveTank",
        "missile": "Missile",
        "super": "Super",
        "supermissile": "Super",
        "powerbomb": "PowerBomb",
        "morphball": "Morph",
        "morph": "Morph",
        "bombs": "Bombs",
        "bomb": "Bombs",
        "chargebeam": "Charge",
        "charge": "Charge",
        "icebeam": "Ice",
        "ice": "Ice",
        "wavebeam": "Wave",
        "wave": "Wave",
        "spazerbeam": "Spazer",
        "spazer": "Spazer",
        "plasmabeam": "Plasma",
        "plasma": "Plasma",
        "hijumpboots": "HiJump",
        "hijump": "HiJump",
        "spacejump": "SpaceJump",
        "speedbooster": "SpeedBooster",
        "grapplebeam": "Grapple",
        "grapple": "Grapple",
        "xrayscope": "XRayScope",
        "xray": "XRayScope",
        "variasuit": "Varia",
        "varia": "Varia",
        "gravitysuit": "Gravity",
        "gravity": "Gravity",
        "springball": "SpringBall",
        "screwattack": "ScrewAttack",
    }
    return mapping.get(low, s)


def _boss_flag_from_detail(detail: str) -> str | None:
    if not detail.startswith("defeated_"):
        return None
    boss_id = detail[len("defeated_"):].strip().lower()
    table = {
        "bomb_torizo": "f_DefeatedBombTorizo",
        "spore_spawn": "f_DefeatedSporeSpawn",
        "kraid": "f_DefeatedKraid",
        "crocomire": "f_DefeatedCrocomire",
        "phantoon": "f_DefeatedPhantoon",
        "botwoon": "f_DefeatedBotwoon",
        "draygon": "f_DefeatedDraygon",
        "golden_torizo": "f_DefeatedGoldenTorizo",
        "ridley": "f_DefeatedRidley",
        "mother_brain": "f_DefeatedMotherBrain",
    }
    return table.get(boss_id)


def _parse_door_locks_from_world_dict(world_dict: Mapping[str, Any] | None) -> dict[int, dict[int, str]]:
    out: dict[int, dict[int, str]] = defaultdict(dict)
    if not isinstance(world_dict, Mapping):
        return out
    raw_locks = world_dict.get("door_locks")
    if isinstance(raw_locks, Mapping):
        for k, color in raw_locks.items():
            if not isinstance(k, str) or ":n" not in k:
                continue
            r_s, n_s = k.split(":n", 1)
            try:
                rid = int(r_s, 16) if r_s.lower().startswith("0x") else int(r_s)
                nid = int(n_s)
            except ValueError:
                continue
            out[rid][nid] = str(color)
    return out


def _parse_seen_items_from_world_dict(world_dict: Mapping[str, Any] | None) -> dict[tuple[int, int], str]:
    out: dict[tuple[int, int], str] = {}
    if not isinstance(world_dict, Mapping):
        return out
    raw_items = world_dict.get("seen_items")
    if isinstance(raw_items, Mapping):
        for k, name in raw_items.items():
            if not isinstance(k, str) or ":n" not in k:
                continue
            r_s, n_s = k.split(":n", 1)
            try:
                rid = int(r_s, 16) if r_s.lower().startswith("0x") else int(r_s)
                nid = int(n_s)
            except ValueError:
                continue
            norm = _normalize_item_token(str(name))
            if norm:
                out[(rid, nid)] = norm
    return out


def _load_source_payload(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any] | None, list[dict[str, Any]]]:
    """Return ``(steps, world_dict, step_checkpoints)`` from a ``.npz`` tape or ``.json`` progress file."""
    if path.suffix.lower() == ".npz":
        with np.load(path, allow_pickle=False) as data:
            meta = json.loads(data["metadata"].item())
        ckpt = meta.get("checkpoint") or {}
        steps = list(ckpt.get("steps") or ())
        world_dict = ckpt.get("world") if isinstance(ckpt.get("world"), Mapping) else None
        step_ckpts = list(meta.get("step_checkpoints") or ())
        return steps, dict(world_dict) if world_dict is not None else None, step_ckpts
    payload = json.loads(path.read_text(encoding="utf-8"))
    steps = list(payload.get("steps") or ())
    world_dict = payload.get("world") if isinstance(payload.get("world"), Mapping) else None
    return steps, dict(world_dict) if world_dict is not None else None, []


def _infer_spoiler_path(source_path: Path, explicit: Path | None = None) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_file() else None
    # Try matching seedN in parent or filename against repo roms/maprando/seed_N/spoiler.json.
    text = f"{source_path.parent.name}/{source_path.name}".lower()
    for part in text.replace("-", "_").split("/"):
        for idx in range(1, 200):
            if f"seed{idx}_" in part or f"seed_{idx}_" in part or part.endswith(f"seed{idx}"):
                for anc in source_path.resolve().parents:
                    cand = anc / "roms" / "maprando" / f"seed_{idx}" / "spoiler.json"
                    if cand.is_file():
                        return cand
    return None


def _reconstruct_item_map(
    logic: RoomLogicIndex,
    *,
    spoiler_path: Path | None,
    world_dict: Mapping[str, Any] | None,
) -> tuple[dict[tuple[int, int], str], dict[int, dict[int, str]]]:
    items: dict[tuple[int, int], str] = {}
    locks: dict[int, dict[int, str]] = defaultdict(dict)
    if spoiler_path is not None and spoiler_path.is_file():
        guide = SpoilerGuide.from_file(spoiler_path, logic)
        for key, name in guide.item_locations.items():
            norm = _normalize_item_token(name)
            if norm:
                items[key] = norm
        for (rid, nid), color in guide.door_locks.items():
            locks[rid][nid] = color
    for key, name in _parse_seen_items_from_world_dict(world_dict).items():
        items.setdefault(key, name)
    for rid, rlocks in _parse_door_locks_from_world_dict(world_dict).items():
        for nid, color in rlocks.items():
            locks[rid][nid] = color
    return items, locks


def audit_steps(
    steps: Sequence[Mapping[str, Any]],
    *,
    source_path: str = "<memory>",
    logic: RoomLogicIndex | None = None,
    item_locations: Mapping[tuple[int, int], str] | None = None,
    door_locks_by_room: Mapping[int, Mapping[int, str]] | None = None,
    step_checkpoints: Sequence[Mapping[str, Any]] | None = None,
) -> TapeResourceAudit:
    """Audit a sequence of Map Rando step dicts for damage, refills, and passed tanks."""
    idx_logic = logic if logic is not None else RoomLogicIndex.load_default()
    items_map: dict[tuple[int, int], str] = dict(item_locations or {})
    locks_map: dict[int, dict[int, str]] = {
        int(r): dict(m) for r, m in (door_locks_by_room or {}).items()
    }

    ckpt_by_step_count: dict[int, Mapping[str, Any]] = {}
    for snap in step_checkpoints or ():
        if isinstance(snap, Mapping) and "step_count" in snap:
            ckpt_by_step_count[int(snap["step_count"])] = snap

    inv = InventorySnapshot(energy=99, max_energy=99)
    collected_nodes: set[tuple[int, int]] = set()
    rows: list[StepAuditRow] = []
    passed_tanks: list[PassedTankEvent] = []
    edge_losses: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    edge_pred: dict[tuple[int, int, int], int] = {}
    edge_room_name: dict[tuple[int, int, int], str] = {}

    total_steps = 0
    successful_steps = 0
    failed_steps = 0
    total_frames = 0
    steps_below_50e = 0
    damaged_crossings = 0
    zero_predicted_damaged = 0
    total_predicted_damage = 0
    total_actual_damage = 0
    refill_steps = 0
    refill_successes = 0
    farm_steps = 0
    farm_successes = 0
    tanks_collected = 0

    reach_cache: dict[tuple[Any, ...], Any] = {}

    def _get_reach(rid: int, from_n: int, cur_inv: InventorySnapshot, rlocks: Mapping[int, str]) -> Any:
        key = (
            rid,
            from_n,
            cur_inv.items,
            cur_inv.flags,
            cur_inv.energy,
            cur_inv.max_energy,
            cur_inv.missiles,
            cur_inv.supers,
            cur_inv.power_bombs,
            tuple(sorted(rlocks.items())),
        )
        if key not in reach_cache:
            reach_cache[key] = idx_logic.reachable_in_room(
                rid, from_n, cur_inv, door_locks=dict(rlocks) if rlocks else None
            )
        return reach_cache[key]

    steps_list = [s for s in steps if isinstance(s, Mapping)]
    # Pre-index room item nodes that hold tanks.
    room_tank_nodes: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for (rid, nid), item_name in sorted(items_map.items()):
        if item_name in _TANK_ITEMS:
            room_tank_nodes[rid].append((nid, item_name))

    for pos, s in enumerate(steps_list):
        step_index = int(s.get("step_index", pos + 1))
        room_id = int(s.get("room_id", 0))
        room_name = str(s.get("room_name") or f"0x{room_id:04X}")
        from_node = int(s["from_node"]) if s.get("from_node") is not None else None
        to_node = int(s["to_node"]) if s.get("to_node") is not None else None
        action_kind = str(s.get("action_kind") or "")
        success = bool(s.get("success", False))
        frames = max(0, int(s.get("frames", 0) or 0))
        e_before = int(s["energy_before"]) if s.get("energy_before") is not None else None
        e_after = int(s["energy_after"]) if s.get("energy_after") is not None else None
        m_before = int(s["missiles_before"]) if s.get("missiles_before") is not None else None
        m_after = int(s["missiles_after"]) if s.get("missiles_after") is not None else None
        s_before = int(s["supers_before"]) if s.get("supers_before") is not None else None
        s_after = int(s["supers_after"]) if s.get("supers_after") is not None else None
        pb_before = int(s["power_bombs_before"]) if s.get("power_bombs_before") is not None else None
        pb_after = int(s["power_bombs_after"]) if s.get("power_bombs_after") is not None else None
        item_col = _normalize_item_token(s.get("item_collected"))
        detail = str(s.get("detail") or "")

        total_steps += 1
        total_frames += frames
        if success:
            successful_steps += 1
        else:
            failed_steps += 1
        if e_before is not None and e_before < 50:
            steps_below_50e += 1
        if action_kind == "intra_refill":
            refill_steps += 1
            if success:
                refill_successes += 1
        elif action_kind == "farm":
            farm_steps += 1
            if success:
                farm_successes += 1

        # Sync energy and optional ammo into reconstructed inventory before evaluating reachability.
        step_inv = inv
        if e_before is not None:
            new_max_e = max(step_inv.max_energy, e_before)
            step_inv = InventorySnapshot(
                items=step_inv.items,
                flags=step_inv.flags,
                energy=e_before,
                max_energy=new_max_e,
                reserve_energy=step_inv.reserve_energy,
                missiles=m_before if m_before is not None else step_inv.max_missiles,
                max_missiles=step_inv.max_missiles,
                supers=s_before if s_before is not None else step_inv.max_supers,
                max_supers=step_inv.max_supers,
                power_bombs=pb_before if pb_before is not None else step_inv.max_power_bombs,
                max_power_bombs=step_inv.max_power_bombs,
            )

        # Pull room locks at this step from checkpoint if available, else merged locks map.
        step_locks = dict(locks_map.get(room_id, {}))
        snap_before = ckpt_by_step_count.get(pos)
        if snap_before is not None and isinstance(snap_before.get("world"), Mapping):
            snap_locks = _parse_door_locks_from_world_dict(snap_before["world"]).get(room_id)
            if snap_locks:
                step_locks.update(snap_locks)
            for k in snap_before["world"].get("opened_doors", ()):
                if isinstance(k, str) and ":n" in k:
                    r_s, n_s = k.split(":n", 1)
                    try:
                        if int(r_s, 16) == room_id:
                            step_locks[int(n_s)] = "blue"
                    except ValueError:
                        pass

        # Predict logic damage for this step's intra-room crossing.
        predicted_dmg = 0
        reach = None
        if from_node is not None and idx_logic.by_snes_room_id(room_id) is not None:
            reach = _get_reach(room_id, from_node, step_inv, step_locks)
            if reach is not None and to_node is not None and to_node in reach.reachable_nodes:
                nr = reach.reachable_nodes[to_node]
                heat_f = max(0, int(getattr(nr, "min_heat_frames", 0) or 0))
                heat_hp = 0 if (heat_f <= 0 or "Varia" in step_inv.items) else math.ceil(heat_f * 0.25)
                predicted_dmg = heat_hp + max(0, int(getattr(nr, "min_energy_damage", 0) or 0))

        # Compute actual energy lost/gained.
        if e_before is not None and e_after is not None:
            energy_lost = max(0, e_before - e_after)
            energy_gained = max(0, e_after - e_before)
        else:
            energy_lost = 0
            energy_gained = 0

        if success and from_node is not None and to_node is not None and action_kind not in ("intra_refill", "boss", "farm"):
            ekey = (room_id, from_node, to_node)
            edge_losses[ekey].append(energy_lost)
            edge_pred[ekey] = max(edge_pred.get(ekey, 0), predicted_dmg)
            edge_room_name[ekey] = room_name
            if energy_lost > 0:
                damaged_crossings += 1
                total_actual_damage += energy_lost
                total_predicted_damage += predicted_dmg
                if predicted_dmg == 0:
                    zero_predicted_damaged += 1

        # Detect reachable uncollected tanks in the current room that Samus walked past.
        if (
            success
            and reach is not None
            and from_node is not None
            and room_id in room_tank_nodes
            and action_kind != "boss"
        ):
            # Look ahead one step: if the very next step collects the tank in the same room, don't flag it.
            next_step = steps_list[pos + 1] if pos + 1 < len(steps_list) else None
            next_collects_node = (
                int(next_step["to_node"])
                if (
                    next_step is not None
                    and int(next_step.get("room_id", -1)) == room_id
                    and str(next_step.get("action_kind", "")) == "intra_item"
                    and next_step.get("to_node") is not None
                )
                else None
            )
            for tank_nid, tank_name in room_tank_nodes[room_id]:
                if (room_id, tank_nid) in collected_nodes:
                    continue
                if action_kind == "intra_item" and to_node == tank_nid:
                    continue
                if next_collects_node == tank_nid:
                    continue
                nr = reach.reachable_nodes.get(tank_nid)
                if nr is not None:
                    passed_tanks.append(
                        PassedTankEvent(
                            step_index=step_index,
                            room_id=room_id,
                            room_name=room_name,
                            from_node=from_node,
                            tank_node=tank_nid,
                            item_name=tank_name,
                            energy_before=e_before,
                            max_energy=step_inv.max_energy,
                            ammo_cost={k: int(v) for k, v in (nr.min_ammo or {}).items() if int(v) > 0},
                        )
                    )

        rows.append(
            StepAuditRow(
                step_index=step_index,
                room_id=room_id,
                room_name=room_name,
                from_node=from_node,
                to_node=to_node,
                action_kind=action_kind,
                success=success,
                frames=frames,
                energy_before=e_before,
                energy_after=e_after,
                energy_lost=energy_lost,
                energy_gained=energy_gained,
                predicted_damage=predicted_dmg,
                missiles_before=m_before,
                missiles_after=m_after,
                supers_before=s_before,
                supers_after=s_after,
                power_bombs_before=pb_before,
                power_bombs_after=pb_after,
                item_collected=item_col,
                detail=detail,
            )
        )

        # Advance reconstructed inventory & collected set.
        if success:
            if action_kind == "intra_item" and to_node is not None:
                collected_nodes.add((room_id, to_node))
                if item_col:
                    inv = inv.with_item(item_col)
                    if item_col in _TANK_ITEMS:
                        tanks_collected += 1
            elif action_kind == "boss":
                bflag = _boss_flag_from_detail(detail)
                if bflag:
                    inv = inv.with_flag(bflag)
            elif action_kind == "break_tube":
                inv = inv.with_flag("f_MaridiaTubeBroken")
            if e_after is not None:
                inv = InventorySnapshot(
                    items=inv.items,
                    flags=inv.flags,
                    energy=e_after,
                    max_energy=max(inv.max_energy, e_after),
                    reserve_energy=inv.reserve_energy,
                    missiles=m_after if m_after is not None else inv.missiles,
                    max_missiles=inv.max_missiles,
                    supers=s_after if s_after is not None else inv.supers,
                    max_supers=inv.max_supers,
                    power_bombs=pb_after if pb_after is not None else inv.power_bombs,
                    max_power_bombs=inv.max_power_bombs,
                )

    edge_summaries: list[EdgeDamageSummary] = []
    for ekey, losses in edge_losses.items():
        rid, u, v = ekey
        damaged = [x for x in losses if x > 0]
        mean_loss = sum(losses) / len(losses) if losses else 0.0
        p80_loss = _percentile(losses, 0.80)
        edge_summaries.append(
            EdgeDamageSummary(
                room_id=rid,
                room_name=edge_room_name[ekey],
                from_node=u,
                to_node=v,
                visits=len(losses),
                damaged_visits=len(damaged),
                losses=tuple(losses),
                mean_loss=round(mean_loss, 2),
                p80_loss=round(p80_loss, 2),
                max_loss=max(losses) if losses else 0,
                predicted_damage=edge_pred.get(ekey, 0),
            )
        )
    edge_summaries.sort(key=lambda e: (-sum(e.losses), -e.max_loss, e.room_id, e.from_node, e.to_node))

    return TapeResourceAudit(
        source_path=source_path,
        total_steps=total_steps,
        successful_steps=successful_steps,
        failed_steps=failed_steps,
        total_frames=total_frames,
        steps_below_50e=steps_below_50e,
        damaged_crossings=damaged_crossings,
        zero_predicted_damaged_crossings=zero_predicted_damaged,
        total_predicted_damage=total_predicted_damage,
        total_actual_damage=total_actual_damage,
        refill_steps=refill_steps,
        refill_successes=refill_successes,
        farm_steps=farm_steps,
        farm_successes=farm_successes,
        tanks_collected=tanks_collected,
        tanks_passed=passed_tanks,
        edge_damage=edge_summaries,
        steps=rows,
    )


def audit_tape_or_progress(
    path: str | Path,
    *,
    spoiler_path: str | Path | None = None,
    logic: RoomLogicIndex | None = None,
) -> TapeResourceAudit:
    """Audit a banked ``.npz`` RouteTape or ``*_progress.json`` file."""
    src = Path(path)
    idx_logic = logic if logic is not None else RoomLogicIndex.load_default()
    steps, world_dict, step_ckpts = _load_source_payload(src)
    inferred_spoiler = _infer_spoiler_path(src, Path(spoiler_path) if spoiler_path is not None else None)
    item_map, lock_map = _reconstruct_item_map(idx_logic, spoiler_path=inferred_spoiler, world_dict=world_dict)
    return audit_steps(
        steps,
        source_path=str(src),
        logic=idx_logic,
        item_locations=item_map,
        door_locks_by_room=lock_map,
        step_checkpoints=step_ckpts,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando.audit",
        description="Audit resource usage, damage prediction, refills, and passed tanks on Map Rando tapes.",
    )
    parser.add_argument("paths", nargs="+", type=Path, help="One or more .npz tape or *_progress.json paths.")
    parser.add_argument("--spoiler", default=None, type=Path, help="Optional spoiler.json path.")
    parser.add_argument("--top-edges", type=int, default=10, help="Number of top damaged edges to print.")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of human-readable text.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    logic = RoomLogicIndex.load_default()
    audits = [
        audit_tape_or_progress(p, spoiler_path=args.spoiler, logic=logic)
        for p in args.paths
    ]
    if args.json:
        payload = audits[0].to_dict() if len(audits) == 1 else [a.to_dict() for a in audits]
        print(json.dumps(payload, indent=2))
    else:
        for i, audit in enumerate(audits):
            if i > 0:
                print()
            print(audit.format_summary(top_edges=args.top_edges))
    return 0


__all__ = [
    "EdgeDamageSummary",
    "PassedTankEvent",
    "StepAuditRow",
    "TapeResourceAudit",
    "audit_steps",
    "audit_tape_or_progress",
]


if __name__ == "__main__":
    sys.exit(main())
