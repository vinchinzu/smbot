"""Live PLM + Samus-projectile snapshots (shot-block hit evidence).

Low WRAM only (``env.get_ram()``). PLM instruction change or ID→0 is the
hit; a spawned projectile is the beam. Differential until a route pins
the exact Wave-block PLM IDs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from super_metroid.combat.enemies.scan import enemies_from_ram
from super_metroid.paths import SCRATCH_STATE_DIR

ADDR_ROOM_WIDTH = 0x07A5
ADDR_ROOM_HEIGHT = 0x07A7
ADDR_PLM_ID = 0x1C37
ADDR_PLM_BLOCK = 0x1C87
ADDR_PLM_INST = 0x1D27
ADDR_PLM_ROOM_ARG = 0x1DC7
ADDR_PLM_VAR = 0x1E17
N_PLMS = 40
ADDR_SAMUS_PROJ_TYPE = 0x0C04
ADDR_SAMUS_PROJ_X = 0x0C18
ADDR_SAMUS_PROJ_Y = 0x0C4A
N_SAMUS_PROJECTILES = 10
NEAR_PX = 80
LIP_SHOT_TRACE = SCRATCH_STATE_DIR / "ws_main_lip_shot.json"
# Wave / shot blocks are clipdata. A hit *spawns* one of these PLMs; they
# are not preloaded ids that go 0. Take02–05 lip UP+X at ~(1223,1860)
# first spawn 0xD080 then 0xD074 / 0xD078.
SHOT_BLOCK_PLM_IDS = frozenset({0xD074, 0xD078, 0xD080})


# Vanilla + Map Rando door cap / lock PLM headers (bank $84).
# Tuple format: (color, direction, lock_kind) where direction is the direction
# the door cap faces into the room ("left" on right wall, "right" on left wall,
# "up" on floor, "down" on ceiling).
DOOR_PLM_TABLE: dict[int, tuple[str, str, str]] = {
    # Gray doors (vanilla + Bomb Torizo / Map Rando custom gray caps)
    0xC842: ("gray", "left", "gray"),
    0xC848: ("gray", "right", "gray"),
    0xC84E: ("gray", "up", "gray"),
    0xC854: ("gray", "down", "gray"),
    0xBAF4: ("gray", "right", "gray"),
    0xFA00: ("gray", "left", "gray"),
    0xFA06: ("gray", "down", "gray"),
    0xFA0C: ("gray", "up", "gray"),
    # Yellow (Power Bomb) doors
    0xC85A: ("yellow", "left", "power_bomb"),
    0xC860: ("yellow", "right", "power_bomb"),
    0xC866: ("yellow", "up", "power_bomb"),
    0xC86C: ("yellow", "down", "power_bomb"),
    # Green (Super Missile) doors
    0xC872: ("green", "left", "super"),
    0xC878: ("green", "right", "super"),
    0xC87E: ("green", "up", "super"),
    0xC884: ("green", "down", "super"),
    # Red (Missile / 5-missile or 1-super) doors
    0xC88A: ("red", "left", "missile"),
    0xC890: ("red", "right", "missile"),
    0xC896: ("red", "up", "missile"),
    0xC89C: ("red", "down", "missile"),
    # Blue closing doors (spawned behind Samus on entry; shot opens with any beam)
    0xC8BA: ("blue", "left", "closing"),
    0xC8BE: ("blue", "right", "closing"),
    0xC8C2: ("blue", "up", "closing"),
    0xC8C6: ("blue", "down", "closing"),
    0xC8CA: ("blue", "left", "closing"),
    # Gadora (boss eye doors: eye + top/bottom cap halves)
    0xDB48: ("gadora", "right", "gadora"),
    0xDB4C: ("gadora", "right", "gadora"),
    0xDB52: ("gadora", "right", "gadora"),
    0xDB56: ("gadora", "left", "gadora"),
    0xDB5A: ("gadora", "left", "gadora"),
    0xDB60: ("gadora", "left", "gadora"),
    # Map Rando custom beam doors (bank $84:FCC0..FCD2; beam bit via $1F76)
    0xFCC0: ("beam", "left", "beam"),
    0xFCC6: ("beam", "right", "beam"),
    0xFCCC: ("beam", "up", "beam"),
    0xFCD2: ("beam", "down", "beam"),
}

# 21 vanilla item PLM families, each in 3 consecutive tables of stride 4:
# visible (0xEED7..0xEF27), chozo (0xEF2B..0xEF7B), hidden (0xEF7F..0xEFCF).
_ITEM_PLM_NAMES: tuple[str, ...] = (
    "energy_tank",
    "missile",
    "super_missile",
    "power_bomb",
    "bombs",
    "charge_beam",
    "ice_beam",
    "hi_jump",
    "speed_booster",
    "wave_beam",
    "spazer_beam",
    "spring_ball",
    "varia_suit",
    "gravity_suit",
    "xray_scope",
    "plasma_beam",
    "grapple_beam",
    "space_jump",
    "screw_attack",
    "morph_ball",
    "reserve_tank",
)

ITEM_PLM_TABLE: dict[int, tuple[str, str]] = {
    **{0xEED7 + 4 * i: (name, "visible") for i, name in enumerate(_ITEM_PLM_NAMES)},
    **{0xEF2B + 4 * i: (name, "chozo") for i, name in enumerate(_ITEM_PLM_NAMES)},
    **{0xEF7F + 4 * i: (name, "hidden") for i, name in enumerate(_ITEM_PLM_NAMES)},
    # Map Rando custom "Nothing" pickup (bank $84:F700)
    0xF700: ("nothing", "visible"),
}


@dataclass(frozen=True)
class DoorPlm:
    """Classified live door PLM slot."""

    slot: int
    plm_id: int
    color: str
    direction: str
    lock_kind: str
    bx: int
    by: int
    px: int
    py: int
    inst: int
    arg: int


@dataclass(frozen=True)
class ItemPlm:
    """Classified live item pickup PLM slot."""

    slot: int
    plm_id: int
    item_name: str
    variant: str
    bx: int
    by: int
    px: int
    py: int
    inst: int
    arg: int


def classify_door_plm(plm_id: int) -> tuple[str, str, str] | None:
    """Classify a door PLM header ID → ``(color, direction, lock_kind)`` or ``None``."""
    return DOOR_PLM_TABLE.get(int(plm_id))


def classify_item_plm(plm_id: int) -> tuple[str, str] | None:
    """Classify an item PLM header ID → ``(item_name, variant)`` or ``None``."""
    return ITEM_PLM_TABLE.get(int(plm_id))


def _u16(ram: np.ndarray, addr: int) -> int:
    if addr + 1 >= len(ram):
        return 0
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def session_ram(session: Any) -> np.ndarray | None:
    env = getattr(session, "env", None)
    if env is None:
        return None
    try:
        ram = env.get_ram()
    except Exception:
        return None
    if ram is None:
        return None
    return np.asarray(ram, dtype=np.uint8)


def plm_block_pixels(
    block: int, room_width_blocks: int
) -> tuple[int, int, int, int]:
    """Map ``$1C87`` to ``(bx, by, px, py)``.

    ``$1C87`` is a byte offset into two-byte level data, not a cell
    index. Bank ``$84`` divides by two before converting to block
    coordinates.
    """
    width = max(int(room_width_blocks), 1)
    cell = int(block) // 2
    bx = cell % width
    by = cell // width
    return bx, by, bx * 16 + 8, by * 16 + 8


def snapshot_plms(ram: np.ndarray, n: int = N_PLMS) -> tuple[dict[str, int], ...]:
    """Active PLM slots: id, instruction pointer, room arg, block index, pixel xy."""
    width = _u16(ram, ADDR_ROOM_WIDTH) or 1
    rows: list[dict[str, int]] = []
    for i in range(n):
        pid = _u16(ram, ADDR_PLM_ID + i * 2)
        if not pid:
            continue
        block = _u16(ram, ADDR_PLM_BLOCK + i * 2)
        inst = _u16(ram, ADDR_PLM_INST + i * 2)
        arg = _u16(ram, ADDR_PLM_ROOM_ARG + i * 2)
        bx, by, px, py = plm_block_pixels(block, width)
        rows.append(
            {
                "i": i,
                "id": pid,
                "inst": inst,
                "arg": arg,
                "block": block,
                "bx": bx,
                "by": by,
                "px": px,
                "py": py,
            }
        )
    return tuple(rows)


def door_plms(ram: np.ndarray) -> tuple[DoorPlm, ...]:
    """Return all live door PLMs in ``ram`` classified by color, direction, and lock kind."""
    out: list[DoorPlm] = []
    for row in snapshot_plms(ram):
        cls = classify_door_plm(row["id"])
        if cls is None:
            continue
        color, direction, lock_kind = cls
        out.append(
            DoorPlm(
                slot=row["i"],
                plm_id=row["id"],
                color=color,
                direction=direction,
                lock_kind=lock_kind,
                bx=row["bx"],
                by=row["by"],
                px=row["px"],
                py=row["py"],
                inst=row["inst"],
                arg=row["arg"],
            )
        )
    return tuple(out)


def item_plms(ram: np.ndarray) -> tuple[ItemPlm, ...]:
    """Return all live item pickup PLMs in ``ram`` classified by item name and variant."""
    out: list[ItemPlm] = []
    for row in snapshot_plms(ram):
        cls = classify_item_plm(row["id"])
        if cls is None:
            continue
        item_name, variant = cls
        out.append(
            ItemPlm(
                slot=row["i"],
                plm_id=row["id"],
                item_name=item_name,
                variant=variant,
                bx=row["bx"],
                by=row["by"],
                px=row["px"],
                py=row["py"],
                inst=row["inst"],
                arg=row["arg"],
            )
        )
    return tuple(out)


def snapshot_projectiles(ram: np.ndarray) -> tuple[dict[str, int], ...]:
    """Live Samus projectiles (type 0 = empty)."""
    rows: list[dict[str, int]] = []
    for slot in range(N_SAMUS_PROJECTILES):
        kind = _u16(ram, ADDR_SAMUS_PROJ_TYPE + slot * 2)
        if not kind:
            continue
        rows.append(
            {
                "slot": slot,
                "type": kind,
                "x": _u16(ram, ADDR_SAMUS_PROJ_X + slot * 2),
                "y": _u16(ram, ADDR_SAMUS_PROJ_Y + slot * 2),
            }
        )
    return tuple(rows)


def diff_plms(
    before: tuple[dict[str, int], ...],
    after: tuple[dict[str, int], ...],
) -> tuple[dict[str, object], ...]:
    """Per-slot id/inst/block changes. Missing after-slot = destroyed (id 0)."""
    prev = {int(row["i"]): row for row in before}
    nxt = {int(row["i"]): row for row in after}
    changes: list[dict[str, object]] = []
    for i in sorted(set(prev) | set(nxt)):
        a = prev.get(i)
        b = nxt.get(i)
        if a == b:
            continue
        hit = b is None or (
            a is not None
            and (int(a["id"]) != int(b["id"]) or int(a["inst"]) != int(b["inst"]))
        )
        changes.append(
            {
                "i": i,
                "before": a,
                "after": b,
                "destroyed": b is None,
                "hit": hit,
            }
        )
    return tuple(changes)


def near_samus(row: dict[str, int], samus_x: int, samus_y: int, slack: int = NEAR_PX) -> bool:
    """True if the PLM pixel is next to or above Samus (UP shot band)."""
    px, py = int(row["px"]), int(row["py"])
    if abs(px - int(samus_x)) > slack:
        return False
    return py <= int(samus_y) + 16


def plms_from_compact(rows: list[list[int]] | tuple[list[int], ...] | None) -> tuple[dict[str, int], ...]:
    """Tape ``plms`` rows ``[i, id, px, py, inst]`` → snapshot dicts."""
    out: list[dict[str, int]] = []
    for row in rows or ():
        if len(row) < 5:
            continue
        out.append(
            {
                "i": int(row[0]),
                "id": int(row[1]),
                "px": int(row[2]),
                "py": int(row[3]),
                "inst": int(row[4]),
                "block": 0,
                "bx": 0,
                "by": 0,
            }
        )
    return tuple(out)


def shot_block_spawns(
    before: tuple[dict[str, int], ...],
    after: tuple[dict[str, int], ...],
) -> tuple[dict[str, int], ...]:
    """New 0xD074 / 0xD078 / 0xD080 ids. Empty ``before`` is a seed, not a hit.

    Take02 adds slots 30/31. Live Main Shaft often *reuses* an existing
    slot index (id 0xC842 → 0xD080). Count id changes, not only new ``i``.
    """
    if not before:
        return ()
    prev_id = {int(row["i"]): int(row["id"]) for row in before}
    spawned: list[dict[str, int]] = []
    for row in after:
        pid = int(row["id"])
        if pid not in SHOT_BLOCK_PLM_IDS:
            continue
        if prev_id.get(int(row["i"])) == pid:
            continue
        spawned.append(row)
    return tuple(spawned)


def nearby_hits(
    changes: tuple[dict[str, object], ...],
    samus_x: int,
    samus_y: int,
) -> tuple[dict[str, object], ...]:
    hits: list[dict[str, object]] = []
    for ch in changes:
        if not ch.get("hit"):
            continue
        loc = ch.get("before") or ch.get("after")
        if not isinstance(loc, dict):
            continue
        if near_samus(loc, samus_x, samus_y):
            hits.append(ch)
    return tuple(hits)


def append_shot_event(
    session: Any,
    before_plms: tuple[dict[str, int], ...],
    before_projs: tuple[dict[str, int], ...],
    trace: list[dict[str, object]],
    *,
    buttons: tuple[str, ...],
    samus_x: int,
    samus_y: int,
) -> bool:
    """Diff after a step. Returns True when a nearby PLM was hit."""
    ram = session_ram(session)
    if ram is None:
        return False
    after_plms = snapshot_plms(ram)
    after_projs = snapshot_projectiles(ram)
    changes = diff_plms(before_plms, after_plms)
    hits = nearby_hits(changes, samus_x, samus_y)
    beam = bool(after_projs) or bool(before_projs)
    if not changes and not after_projs and not before_projs:
        return False
    trace.append(
        {
            "frame": int(getattr(session, "frame", 0)),
            "buttons": list(buttons),
            "xy": [int(samus_x), int(samus_y)],
            "beam": beam,
            "projectiles": [
                {**p, "type_hex": f"0x{int(p['type']):04X}"} for p in after_projs
            ],
            "plm_changes": [
                {
                    "i": c["i"],
                    "destroyed": c["destroyed"],
                    "hit": c["hit"],
                    "id_before": (
                        f"0x{int(c['before']['id']):04X}" if c["before"] else None
                    ),
                    "id_after": (
                        f"0x{int(c['after']['id']):04X}" if c["after"] else None
                    ),
                    "inst_before": (
                        f"0x{int(c['before']['inst']):04X}" if c["before"] else None
                    ),
                    "inst_after": (
                        f"0x{int(c['after']['inst']):04X}" if c["after"] else None
                    ),
                    "px": (c["before"] or c["after"] or {}).get("px"),
                    "py": (c["before"] or c["after"] or {}).get("py"),
                    "near": c in hits,
                }
                for c in changes
            ],
        }
    )
    return bool(hits)


def coverage_trace(ram: np.ndarray | None) -> dict[str, list[list[int]]]:
    """Compact per-frame enemies / PLMs / Samus projectiles for human tapes.

    Lists stay small (live slots only) so 4–5 takes can be diffed for missing
    skills: shoot-up (``projs``), block breaks (``plms`` id/inst), Atomic
    pathing (``enemies``).
    """
    if ram is None or len(ram) < ADDR_PLM_ID:
        return {"enemies": [], "plms": [], "projs": []}
    buf = np.asarray(ram, dtype=np.uint8)
    enemies = enemies_from_ram(buf)
    return {
        "enemies": [
            [e.slot, e.enemy_id, e.x, e.y, e.hp, e.freeze_timer] for e in enemies
        ],
        "plms": [
            [p["i"], p["id"], p["px"], p["py"], p["inst"]] for p in snapshot_plms(buf)
        ],
        "projs": [
            [p["slot"], p["type"], p["x"], p["y"]] for p in snapshot_projectiles(buf)
        ],
    }


def dump_shot_trace(
    trace: list[dict[str, object]],
    *,
    path: Path | None = None,
    extra: dict[str, object] | None = None,
) -> Path | None:
    """Overwrite the named scratch JSON. No-op on an empty trace."""
    if not trace:
        return None
    dest = path or LIP_SHOT_TRACE
    dest.parent.mkdir(parents=True, exist_ok=True)
    beam_frames = sum(1 for row in trace if row.get("beam"))
    near_hits = sum(
        1
        for row in trace
        for ch in row.get("plm_changes", [])
        if isinstance(ch, dict) and ch.get("near") and ch.get("hit")
    )
    payload = {
        "kind": "ws_main_lip_shot",
        "beam_frames": beam_frames,
        "near_plm_hits": near_hits,
        "events": trace,
    }
    if extra:
        payload.update(extra)
    dest.write_text(json.dumps(payload, indent=2) + "\n")
    print(
        f"[LIP SHOT] beam_frames={beam_frames} near_plm_hits={near_hits} -> {dest}"
    )
    return dest


__all__ = [
    "ADDR_PLM_BLOCK",
    "ADDR_PLM_ID",
    "ADDR_PLM_INST",
    "ADDR_PLM_ROOM_ARG",
    "ADDR_PLM_VAR",
    "ADDR_ROOM_HEIGHT",
    "ADDR_ROOM_WIDTH",
    "ADDR_SAMUS_PROJ_TYPE",
    "ADDR_SAMUS_PROJ_X",
    "ADDR_SAMUS_PROJ_Y",
    "DOOR_PLM_TABLE",
    "DoorPlm",
    "ITEM_PLM_TABLE",
    "ItemPlm",
    "LIP_SHOT_TRACE",
    "N_PLMS",
    "NEAR_PX",
    "SHOT_BLOCK_PLM_IDS",
    "append_shot_event",
    "classify_door_plm",
    "classify_item_plm",
    "coverage_trace",
    "diff_plms",
    "door_plms",
    "dump_shot_trace",
    "item_plms",
    "near_samus",
    "nearby_hits",
    "plm_block_pixels",
    "plms_from_compact",
    "session_ram",
    "shot_block_spawns",
    "snapshot_plms",
    "snapshot_projectiles",
]
