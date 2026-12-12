"""Compare deterministic LSMV button edits using their independently replayed WRAM series."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from retro_harness.controls import SNES_BUTTON_NAMES
from super_metroid.tas.movement_inputs import ButtonEdit
from super_metroid.tas.movement_report import BOUNDARIES, events
from super_metroid.tas.movement_trace import (
    BYTES, WORDS, mask, names, native_trace, settled, write_json,
)


def difference(a: dict, b: dict, fields) -> dict:
    return {field: [a[field], b[field]] for field in fields if a[field] != b[field]}


def summarize(reference: dict, variant: dict, edits: list[ButtonEdit]) -> dict:
    if (tuple(reference["edge"]) != tuple(variant["edge"])
            or reference["provenance"]["core"] != variant["provenance"]["core"]):
        raise ValueError("causal comparison requires the same core and room edge")
    state_keys = sorted((WORDS.keys() | BYTES.keys()) - {"pad", "pad_new"})
    ref_states, var_states = reference["states"], variant["states"]
    ref_actions, var_actions = reference["inputs"], variant["inputs"]
    if [s["frame"] for s in ref_states] != [s["frame"] for s in var_states]:
        raise ValueError("counterfactual states must cover the same frame interval")
    edit_frames = [
        {"input_index": a["input_index"], "before": a["before"], "after": a["after"],
         "reference": names(a["mask"]), "variant": names(b["mask"]),
         "verified_in_wram": a["sample_matches"] is True and b["sample_matches"] is True}
        for a, b in zip(ref_actions, var_actions, strict=True) if a["mask"] != b["mask"]
    ]
    if not edit_frames or not all(e["verified_in_wram"] for e in edit_frames):
        raise ValueError("trial requires observed changes to ordinary controller samples")
    # Independently apply the declared edits to the aligned reference masks.
    first_index = ref_actions[0]["input_index"]
    actions = np.asarray([[int(bool(a["mask"] & (0x8000 >> i))) for i in range(len(SNES_BUTTON_NAMES))]
                          for a in ref_actions], dtype=np.uint8)
    for edit in edits:
        ButtonEdit(edit.button, edit.start - first_index, edit.stop - first_index,
                   edit.shift, edit.press).apply(actions)
    if any(mask(a) != b["mask"] for a, b in zip(actions, var_actions, strict=True)):
        raise ValueError("variant movie disagrees with the declared input edits")
    first_difference = next(
        ({"frame": a["frame"], "fields": fields}
         for a, b in zip(ref_states, var_states, strict=True)
         if (fields := difference(a, b, state_keys))), None)
    if first_difference and first_difference["frame"] < edit_frames[0]["after"]:
        raise ValueError("variant diverged before its first edited input")
    ref_tile_changes = reference["ceiling_tile_changes"]
    var_tile_changes = variant["ceiling_tile_changes"]
    start = edit_frames[0]["before"] - ref_states[0]["frame"]
    interesting = BOUNDARIES | {"ceiling_tile_change", "projectile_or_cooldown_increase"}
    sampled = []
    for trace in (reference, variant):
        movement = events(trace)
        states = {r["frame"]: r for r in trace["states"]}
        landmarks = [
            {"frame": e["frame"], "kinds": sorted(interesting.intersection(e["events"])),
             **{k: states[e["frame"]][k] for k in ("x", "x_sub", "y", "y_sub", "pose")}}
            for e in movement if e["frame"] >= edit_frames[0]["after"] and interesting.intersection(e["events"])
        ]
        entry = trace["states"][start]
        successor = next((s["frame"] for s in trace["states"][start:]
                          if s["room_id"] == trace["edge"][-1] and settled(s)), None)
        sampled.append({"entry": entry, "landmarks": landmarks, "successor_control": successor,
                        "endpoint": trace["states"][-1]})
    return {
        "provenance": variant["provenance"], "declared_edits": [edit.__dict__ for edit in edits],
        "edit_samples": edit_frames,
        "first_state_difference": first_difference,
        "equal_on_sampled_state_and_ceiling": first_difference is None and ref_tile_changes == var_tile_changes,
        "ceiling_changes_equal": ref_tile_changes == var_tile_changes,
        "reference": sampled[0], "variant": sampled[1],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Reference movement trace")
    parser.add_argument("trials", type=Path, help="Declared edits")
    parser.add_argument("movies", type=Path, help="Directory with generated LSMV files")
    parser.add_argument("runs", type=Path, help="Directory with per-case oracle outputs")
    parser.add_argument("out", type=Path)
    parser.add_argument("--cases", nargs="+", help="Limit to specified case names")
    args = parser.parse_args()
    base = json.loads(args.reference.read_text())
    cases = json.loads(args.trials.read_text())
    start, stop = base["states"][0]["frame"], base["states"][-1]["frame"]
    results = {}
    for name in args.cases or cases:
        run = args.runs / name
        movie = args.movies / f"{name}.lsmv"
        trace = native_trace(movie, run / "series.jsonl", start, stop, tuple(base["edge"]), base["offset"])
        results[name] = summarize(base, trace, [ButtonEdit(**edit) for edit in cases[name]])
    write_json(args.out, {"schema": 1, "reference": base["provenance"], "trials": results})


if __name__ == "__main__":
    main()
