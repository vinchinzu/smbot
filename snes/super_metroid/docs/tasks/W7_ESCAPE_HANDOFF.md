# V5-10 W7 escape (R196–R202): handoff, 2026-12-10

Status: **skill code only; nothing banked or re-chained, no row has passed a probe** (load 100–130 on 32 cores: one probe took 20+ min).

## Finding: the any% TAS has our escape loadout
Sniq any% 3653M escapes with Hi-Jump and Speed and no Space Jump, Screw or Spring, as we do. Frames: bank row length.

| Row | Room | Bank v4 | any% TAS | WR #2 e2e | Line the TAS (and WR) take |
|---|---|---:|---:|---:|---|
| R196 | Escape 1 | 280 | 260 | 305 | same line; we enter in a different pose (12 vs 18), so −18 is in the room |
| R197 | Escape 2 | 257 | 257 | 270 | – |
| R198 | Escape 3 | 625 | 441 | 542 | blue run, then wall-jumps up the right shaft through the speed blocks; leaves in a **rising spin** |
| R199 | Escape 4 | 1,585 | 1,029 | 1,149 | single-wall climb of the left shaft (top at f210, ours f330); drops at x 560, not 630; **moonfall** down the column (150f, ours 245f); wall-climbs the column's outer wall (ours wanders mid-room, +240f) |
| R200 | Climb | 579 | 460 | 483 | carries door speed (vx 4, sc 2); we enter standing and lose about 90f charging |
| R201 | Parlor | 745 | 606 | 703 | same route, faster climb |
| R202 | Landing | 944 | ~775 | 890 | arm-pumped blue run, jump at x 842 onto the deck by f130 (ours boards at f304; the cutscene after it is fixed) |

About −1,000f on paper, but only if the rising entry carries: from the bank's *falling* R199 entry the follow stalled at 1/829 and fell back to `room4_nosj`. So chain R198→R202 in one go. WR VOD inputs desync at every offset −25..+25.

## Uncommitted changes
- `combat/escape.py` adds `_play_any_escape` (a TAS-follow with fallback, `door_limit=96`) and these skills:
  - `play_tourian_escape_one_any`, `play_tourian_escape_three_any`, `play_tourian_escape_four_any`, `play_escape_climb_any`, `play_escape_parlor_any`.
  - `play_ship_launch_any`: plays the movie open-loop to f110 when the entry matches the movie's door run, then runs the existing ship search. Otherwise it falls back.
  - The file compiles. No profile uses the new skills yet.
- New `tas/slices/escape_any_3653M/`: `DE4D` `DE7A` `DEA7` `DEDE` `96BA` `92FD`.json (TasRoom format), `91F8_ship.json` and a README.
- `prkd_v5.json` is **not** changed.

## Logs and scratch
- Logs: `recordings/speed_benchmarks/prkd_v5/w7/`. `chainA_199_202.log` is the stalled R199 run. The `env_base_*` baseline was stopped.
- Tools in `snes/super_metroid/recordings/speed_benchmarks/prkd_v5/w7/probes/`: `chain_probe.py FROM TO OFFSET OUTDIR [ENTRY]`, `w7tool.py` (trace, map), `map_*.png`. Pool scripts need a `__main__` guard (spawn re-runs them).
- No W7 background processes are running.

## Next step
1. Chain-probe from the bank R198 entry: `chain_probe.py 198 202 0 OUT`, with `RETRO_SM_MAX_JOBS=8`, on a quieter machine.
2. Check that R198 leaves in the rising spin, and that the R199 any% follow holds.
3. If R199 still stalls, add a `Follow(goal=k)` join, or a short beam to the movie's state near index 30, before the follow.
4. Once R198–R202 chain, switch the `prkd_v5.json` targets for rows 196–202 to `super_metroid.combat.escape:play_*_any`.
5. Check entry offsets 0, 3, 7 and 13, then run `build_v4.py --profile prkd_v5.json --entry-state <v4 R196 entry> --from-row 196 --to-row 202 --row-dir scratch/prkd_v5_rows_w7`.
6. ROM eval owed for `combat/escape.py`: KPDR uses `escape.*`. The fallbacks are unchanged.
