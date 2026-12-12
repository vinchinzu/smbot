"""Summarize observed jumps, contact, motion and button runs from movement traces."""

from __future__ import annotations

import argparse
from itertools import groupby
import json
from pathlib import Path

from super_metroid.tas.movement_trace import UNIT, fixed, names, settled, write_json

SPIN = 3
KICK = 20
GROUNDED = 0
RISING = 1
FALLING = 2
JUMP_MASK = 0x0080
EVENT_FIELDS = (
    "room_id", "gs", "door_transition", "door", "x", "x_sub", "y", "y_sub",
    "velocity_y", "velocity_y_sub", "vertical_direction", "x_base", "x_base_sub",
    "x_extra", "x_extra_sub", "pose", "movement_type", "facing", "x_radius", "y_radius",
    "animation_frame", "x_collision", "vertical_collision", "energy",
    "knockback_timer", "projectile_count", "projectile_cooldown", "selected_item",
)
LAUNCHES = ("wall_kick", "launch", "damage_launch", "ungrounded_launch", "rise_restart")
BOUNDARIES = {*LAUNCHES, "landing", "door_trigger", "drop"}
GROUND_POSES = {0, 1, 5, 14, 15, 16, 17, 18, 19, 23, 24, 26, 27}


def direction(value: int | None) -> int:
    return (value > 0) - (value < 0) if value is not None else 0


def phase(before: dict, after: dict) -> str:
    if before["room_id"] == after["room_id"] and settled(before) and settled(after):
        return "control"
    if settled(before) and after["gs"] == 9:
        return "door_trigger"
    if settled(after):
        return "settle"
    return "transition_or_other"


def grounded(row: dict) -> bool:
    return (settled(row) and row["vertical_direction"] == GROUNDED
            and row["movement_type"] in GROUND_POSES and fixed(row, "velocity_y") == 0)


def events(trace: dict) -> list[dict]:
    """Identify transitions in movement state; flags are post-frame samples."""
    result = []
    previous_dx = 0
    geometry = trace["geometry"]
    changed_at = {entry["frame"] for entry in trace["ceiling_tile_changes"]}
    previous_action = None
    for before, after, inp in zip(trace["states"][:-1], trace["states"][1:], trace["inputs"], strict=True):
        current = inp["mask"]
        previous_y = before["vertical_direction"]
        old_pose, pose = before["movement_type"], after["movement_type"]
        current_y = after["vertical_direction"]
        sample_phase = phase(before, after)
        found = {}
        if sample_phase == "door_trigger":
            found["door_trigger"] = after["door"]
        if before["room_id"] != after["room_id"]:
            found["room_flip"] = after["room_id"]
        if sample_phase == "settle":
            found["first_control"] = after["room_id"]
        if after["frame"] in changed_at:
            found["ceiling_tile_change"] = None
        if sample_phase in {"control", "door_trigger"}:
            if pose == KICK and old_pose != KICK:
                found["wall_kick"] = None
            elif current_y == RISING and previous_y != RISING:
                if pose == 10 or after["knockback_timer"]:
                    found["damage_launch"] = None
                elif grounded(before):
                    found["launch"] = None
                elif previous_y != GROUNDED:
                    found["rise_restart"] = None
                else:
                    found["ungrounded_launch"] = None
            if grounded(after) and not grounded(before):
                found["landing"] = None
            elif current_y == FALLING and grounded(before):
                found["drop"] = None
            if old_pose != pose and (SPIN in (old_pose, pose) or KICK in (old_pose, pose)):
                found["spin_pose_change"] = [old_pose, pose]
            if pose in (SPIN, KICK) and before["animation_frame"] < 11 <= after["animation_frame"]:
                found["wall_ready_animation"] = "Animation threshold. Check nearby geometry."
            if after["x_collision"] and not before["x_collision"]:
                found["x_collision_flag"] = after["x_collision"]
            if current_y == FALLING and previous_y == RISING:
                found["rise_ends"] = None
            if after["energy"] < before["energy"]:
                found["damage"] = before["energy"] - after["energy"]
            if (after["projectile_count"] > before["projectile_count"]
                    or after["projectile_cooldown"] > before["projectile_cooldown"]):
                found["projectile_or_cooldown_increase"] = None
            if after["selected_item"] != before["selected_item"]:
                found["item_selection"] = after["selected_item"]
            dx = direction(inp["dx_16_16"])
            if dx and previous_dx and dx != previous_dx:
                found["horizontal_reversal"] = "right" if dx > 0 else "left"
            if dx:
                previous_dx = dx
        else:
            previous_dx = 0
        if current != previous_action:
            found["button_edge"] = {
                "press": names(current & ~previous_action) if previous_action is not None else None,
                "release": names(previous_action & ~current) if previous_action is not None else None,
            }
        previous_action = current
        if found:
            row = {"frame": after["frame"], "input_index": inp["input_index"], "events": found}
            if geometry and after["room_id"] == geometry["room_id"]:
                if "wall_ready_animation" in found or "wall_kick" in found:
                    row["nearby_wall_blocks"] = wall_blocks(geometry, before, after, current)
                if "landing" in found:
                    row["support"] = support(after, geometry)
            result.append(row)
    return result


def tile_candidates(geometry: dict, x0: int, x1: int, y0: int, y1: int) -> list[dict]:
    width, height = geometry["width"], geometry["height"]
    tiles = geometry["tiles"]
    result = []
    for row in range(max(0, y0 // 16), min(height, y1 // 16 + 1)):
        for col in range(max(0, x0 // 16), min(width, x1 // 16 + 1)):
            block, bts = tiles[row * width + col]
            if block >> 12:
                result.append({"col": col, "row": row, "type": block >> 12, "bts": bts})
    return result


def wall_blocks(geometry: dict, before: dict, after: dict, pad: int) -> dict | None:
    if not pad & 0x0300:
        return None
    # $90:9D6B checks Left first and probes to the right for that input.
    right_wall = bool(pad & 0x0200)
    side = 1 if right_wall else -1
    edge = after["x"] + side * after["x_radius"]
    a, b = sorted((edge, edge + side * 8))
    radius = before["y_radius"]
    return {"probe_side": "right" if right_wall else "left", "probe_distance_limit_px": 8,
            "tiles": tile_candidates(geometry, a, b, after["y"] - radius, after["y"] + radius)}


def support(row: dict, geometry: dict) -> dict:
    # Landing animation can reduce the sample's radius from 21 to 19.
    # Search both possible foot positions and expose the underlying BTS.
    x, y, radius = row["x"], row["y"], row["x_radius"]
    tiles = tile_candidates(geometry, x - radius, x + radius, y + row["y_radius"], y + 22)
    overlaps = [[tile["col"] * 16 - radius, (tile["col"] + 1) * 16 + radius]
                for tile in tiles if tile["type"] in {1, 5, 8, 13}]
    return {"tiles": tiles, "possible_x_overlap_pixels": overlaps,
            "sample_only": True}


def runs(trace: dict, start: int, stop: int) -> list[dict]:
    """Controller runs, split also at room/control boundaries. Includes neutral."""
    origin = trace["states"][0]["frame"]
    drafts = trace["inputs"][start - origin:stop - origin]
    rows = trace["states"]

    def key(inp):
        before = rows[inp["before"] - origin]
        after = rows[inp["after"] - origin]
        return inp["mask"], before["room_id"], phase(before, after)

    result = []
    previous_pad = trace["inputs"][start - origin - 1]["mask"] if start > origin else None
    for (pad, room, control), group in groupby(drafts, key):
        chunk = list(group)
        first, last = chunk[0], chunk[-1]
        result.append({
            "start": first["before"], "stop": last["after"], "input_start": first["input_index"],
            "input_stop": last["input_index"] + 1, "mask": pad, "buttons": names(pad),
            "press": names(pad & ~previous_pad) if previous_pad is not None else None,
            "release": names(previous_pad & ~pad) if previous_pad is not None else None,
            "room_id": room, "phase": control,
            "dx_16_16": sum(p["dx_16_16"] or 0 for p in chunk) if control == "control" else None,
            "dy_16_16": sum(p["dy_16_16"] or 0 for p in chunk) if control == "control" else None,
            "pad_mismatches": sum(p["sample_matches"] is False for p in chunk),
        })
        previous_pad = pad
    return result


def button_spans(trace: dict, start: int, stop: int, bit: int) -> list[list[int]]:
    origin = trace["states"][0]["frame"]
    return [[part[0]["before"], part[-1]["after"]]
            for active, group in groupby(trace["inputs"][start - origin:stop - origin],
                                         lambda step: bool(step["mask"] & bit))
            if active and (part := list(group))]


def jumps(trace: dict, movement_events: list[dict]) -> list[dict]:
    rows = {s["frame"]: s for s in trace["states"]}
    room = trace["edge"][1]
    visit = trace["visits"][0] if trace["visits"] else None
    control = (visit["start"]["frame"] if visit else
               next((r["frame"] for r in trace["states"] if r["room_id"] == room and settled(r)), None))
    end_frame = visit["end"]["frame"] if visit else max(rows)
    origin = trace["states"][0]["frame"]
    result = []
    for room_id in trace["edge"][:2]:
        selected = [e for e in movement_events if rows[e["frame"] - 1]["room_id"] == room_id
                    and e["frame"] <= end_frame and BOUNDARIES.intersection(e["events"])]
        if room_id == room and control is not None and rows[control]["vertical_direction"]:
            selected.insert(0, {"frame": control, "events": {"carried_entry": None}})
        for i, source in enumerate(selected):
            kind = next((term for term in ("carried_entry", *LAUNCHES)
                         if term in source["events"]), None)
            if kind is None:
                continue
            launch = source["frame"]
            end = selected[i + 1] if i + 1 < len(selected) else None
            stop = end["frame"] if end else end_frame
            # Avoid transition relocation when looking for the apex.
            body = [rows[f] for f in range(launch, stop + 1) if rows[f]["room_id"] == room_id]
            geometry = trace["geometry"]
            entry = launch if kind == "carried_entry" else launch - 1
            splice = end and set(LAUNCHES).intersection(end["events"])
            before_stop = stop - bool(splice)
            entry_motion = trace["inputs"][entry - origin - 1] if entry > origin else {}
            holds = button_spans(trace, entry, before_stop, JUMP_MASK)
            releases = [b for _, b in holds if b < before_stop]
            result.append({
                "room_id": room_id,
                "kind": kind, "launch": launch, "entry": entry,
                "entry_grounded": grounded(rows[entry]),
                "entry_dx_16_16": entry_motion.get("dx_16_16"),
                "entry_state": {key: rows[entry][key] for key in EVENT_FIELDS},
                "apex": min(body, key=lambda r: fixed(r, "y"))["frame"],
                "outcome": end, "outcome_frame": stop,
                "outcome_state": {key: rows[stop][key] for key in EVENT_FIELDS},
                "a_held": holds, "a_release_before": releases,
                "wall_probe": source.get("nearby_wall_blocks"),
                "landing_tiles": support(rows[stop], geometry)
                if end and "landing" in end["events"] and geometry and room_id == room else None,
            })
    return result


def describe_run(run: dict, relevant: list[dict], before: dict, after: dict) -> dict:
    terms = {key for event in relevant for key in event["events"]}
    buttons = run["buttons"]
    kind = run["phase"]
    if kind in {"transition_or_other", "settle"}:
        return {"observed": "Transition or settle. Locomotion effects unresolved here."}
    if not buttons:
        return {"observed": "Released controller. Existing motion and collision logic continue."}
    reasons = {}
    for button in buttons:
        if button == "A":
            if terms & {"launch", "wall_kick"}:
                explanation = "Jump launch or wall kick observed."
            elif "spin_pose_change" in terms:
                explanation = "Held during a spin/pose change. Marginal effect unresolved."
            else:
                explanation = "Jump held. See signed vertical motion. Marginal effect unresolved."
        elif button in {"LEFT", "RIGHT"}:
            dx = run["dx_16_16"]
            if {"LEFT", "RIGHT"} <= set(buttons):
                explanation = "Both directions held. See travel direction and wall-ready samples."
            elif "wall_kick" in terms or "wall_ready_animation" in terms:
                explanation = "Direction held during a kick or wall-ready animation."
            elif dx:
                explanation = f"Travel {'right' if dx > 0 else 'left'}. See pose and reversal events."
            else:
                explanation = "No net horizontal displacement in this run. Specific effect unresolved."
        elif button == "B":
            explanation = "Run held. Compare base/extra speed. Marginal effect unresolved."
        elif button == "X":
            if "projectile_or_cooldown_increase" in terms:
                explanation = "Projectile count or shot cooldown increased."
            else:
                explanation = "No new projectile or cooldown increase observed during this run."
        elif button in {"UP", "DOWN", "L", "R"}:
            explanation = (f"Pose {before['pose']:02X}→{after['pose']:02X}. Aim or pose effect inferred."
                           if before["pose"] != after["pose"] else "No net pose change. Specific effect unresolved.")
        elif "item_selection" in terms:
            explanation = "Selected item changed."
        else:
            explanation = "Specific effect unresolved."
        reasons[button] = explanation
    if run["pad_mismatches"]:
        reasons["sampling"] = "WRAM pad differs from submitted mask. See per-frame input records."
    return reasons


def analyze(trace: dict) -> dict:
    movement_events = events(trace)
    event_frames = {e["frame"]: e for e in movement_events}
    rows = {row["frame"]: row for row in trace["states"]}
    controller_runs = runs(trace, min(rows), max(rows))
    for run in controller_runs:
        start, stop = run["start"], run["stop"]
        relevant = [event_frames[f] for f in range(start + 1, stop + 1) if f in event_frames]
        run["annotations"] = describe_run(run, relevant, rows[start], rows[stop])
    return {
        "provenance": trace["provenance"], "alignment": trace["alignment"], "visits": trace["visits"],
        "events": movement_events, "jumps": jumps(trace, movement_events), "button_runs": controller_runs,
    }


def xy(row: dict) -> str:
    return f"{row['x']}+{row['x_sub']:04X} {row['y']}+{row['y_sub']:04X}"


def speed(row: dict) -> str:
    y_sign = {RISING: "−", FALLING: "+"}.get(row["vertical_direction"], "")
    return (f"{row['x_base']}+{row['x_base_sub']:04X}/{row['x_extra']}+{row['x_extra_sub']:04X} "
            f"{y_sign}{row['velocity_y']}+{row['velocity_y_sub']:04X}")


def markdown(trace: dict, result: dict, name: str) -> str:
    rows = {row["frame"]: row for row in trace["states"]}
    lines = [
        f"# {name} movement", "",
        f"{trace['provenance']['emulator']} with {trace['provenance']['core']}. "
        "Each run [a, b) feeds inputs into states a+1 through b. "
        "Frames in the event and jump tables are sampled post-input.",
        "",
        "Coordinates use decimal pixels plus hexadecimal fractions over 65536. "
        "Speed lists raw X base/extra magnitude followed by signed Y. "
        "Measured signed horizontal displacement is in the controller table. "
        "Pose is hexadecimal. Landing support tiles are candidates from the entry tilemap.",
        "",
        "## Jumps", "",
        "| Room | Start → outcome | Entry x y · speeds · pose | Apex | A intervals | Outcome and target x y |",
        "|---|---|---|---|---|---|",
    ]
    for jump in result["jumps"]:
        entry = rows[jump["entry"]]
        stop = jump["outcome_frame"]
        target = rows[stop]
        outcome = ", ".join(sorted(BOUNDARIES.intersection(jump["outcome"]["events"]))) if jump["outcome"] else "trace ends"
        intervals = ", ".join(f"[{a}, {b})" for a, b in jump["a_held"])
        geometry = jump["landing_tiles"] or (jump["outcome"] or {}).get("nearby_wall_blocks")
        tiles = "" if not geometry else " · " + ", ".join(
            f"({tile['col']},{tile['row']}) {tile['type']:X}/{tile['bts']:02X}"
            for tile in geometry["tiles"])
        lines.append(f"| {jump['room_id']:04X} | {jump['kind']} {jump['launch']} → {stop} | "
                     f"{xy(entry)} · {speed(entry)} · {entry['pose']:02X} | "
                     f"{jump['apex']} ({xy(rows[jump['apex']])}) | {intervals} | {outcome} · {xy(target)}{tiles} |")
    lines.extend(("", "## Controller runs", "",
                  "| Frame interval | Input indices | Buttons | Press / release | Phase | From → to x y | Δx, Δy | Observed or unresolved |",
                  "|---|---|---|---|---|---|---|---|"))
    for run in result["button_runs"]:
        start, stop = run["start"], run["stop"]
        dx, dy = run["dx_16_16"], run["dy_16_16"]
        delta = f"{dx / UNIT:+.3f}, {dy / UNIT:+.3f}" if dx is not None else "—"
        edges = " / ".join("+".join(run[edge] or []) or "—" for edge in ("press", "release"))
        explanation = " ".join(f"{k} {v}" for k, v in run["annotations"].items())
        lines.append(f"| [{start}, {stop}) | [{run['input_start']}, {run['input_stop']}) | "
                     f"{'+'.join(run['buttons']) or 'neutral'} | {edges} | {run['phase']} | "
                     f"{xy(rows[start])} → {xy(rows[stop])} | {delta} | {explanation} |")
    lines.extend(("", "## Observed events", "", "| Frame | Input index | Event | x y · speeds · pose |",
                  "|---|---|---|---|"))
    for entry in result["events"]:
        frame = entry["frame"]
        terms = [k for k in entry["events"] if k != "button_edge"]
        if terms:
            lines.append(f"| {frame} | {entry['input_index']} | {', '.join(terms)} | "
                         f"{xy(rows[frame])} · {speed(rows[frame])} · {rows[frame]['pose']:02X} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("out", type=Path, help="Output stem for JSON and Markdown")
    args = parser.parse_args()
    trace = json.loads(args.trace.read_text())
    result = analyze(trace)
    write_json(args.out.with_suffix(".json"), result)
    args.out.with_suffix(".md").write_text(markdown(trace, result, args.trace.stem))


if __name__ == "__main__":
    main()
