# Ember lane + W4 handoff for Codex (2026-12-10, evening)

Claude ran out of budget mid-session. Committed: `ecfe0da` (R136 891f, −105f to Kraid; reviewed
ember edits). This file is what is still open, and what to review before you trust ember output.

## The ember lane

- Model: `openrouter/meta/muse-ember-1.1:free` through opencode. The `opencode/` free route
  refuses with "Reconnect OpenCode Console". The model is about Intelligence Index 40: give it
  contained cards with exact commands, never open design work.
- Cards, logs and helpers live in `docs/tasks/logs/ember/` (gitignored): `_preamble.md` (hard rules:
  no git writes, edit only listed files, `nohup` + poll for long runs, honest REPORT.md),
  `launch.sh CARD`, `resume.sh SESSION_ID NAME "msg"`. Sessions: `opencode session list`.
- Outputs: `custom_integrations/SuperMetroid-Snes/scratch/ember/<card>/REPORT.md`.
- Workers often end their session right after starting a background job and before the report.
  Resume them with `resume.sh` once the job ends.
- V5-03 boss runs spawn cpu_count−4 workers each. `/tmp/claude-1000/s/852705217414/scratchpad/renice_envelopes.sh`
  keeps them at nice 15 until about 23:20. Load reached 100+ on 32 cores.

## Card status and what to review

| Card | State | Review |
|---|---|---|
| V5-01 owed ROM evals | done | Only `test_search_env.py` has ROM tests (5/5 pass). Beam, Ceres, early spine, Draygon, Tourian, Metal Pirates and Frog fallback have **no** ROM test. The "owed evals" have to be row replays from KPDR states. Still owed. |
| V5-02 compare | done, committed | Labels and window/TAS columns are fine. Its note: the committed `PRKD_V2_ROOM_COMPARE.csv` has 5 stale `prkd_skill` cells (rows 42, 69, 122, 163, 195). Section-3 prose in the V4 md is legacy. |
| V5-41 hygiene | done, partly kept | Kept: the ridley.py trim (1,989 LOC). I restored the `_intro_volley` docstring and reverted its `lower_norfair_approach.py` comment squeeze (still 1,083 against a 1,000-line test; needs a real split). |
| V5-12-W6 factory | first pass: every row "no TAS slice" | `prkd_room_factory.py` prefix fix was reviewed, simplified and committed. Exited 0; its driver is no longer running. |
| V5-12-W6b | **never launched** | W6 exited 0, but the chain waiter's `pgrep -f prkd_room_factory` matched its own command line and looped. It was killed at 21:25. Start it by hand: `logs/ember/launch.sh V5-12-W6b`. It exports TAS row slices to `tas/slices/prkd_auto/` (manifest + `rNNN_*.json`, **tracked**), then runs the factory on W5/W6 short rows into `recordings/speed_benchmarks/prkd_v5/factory_w56`. Review the manifest diff before committing, and check winners against the resource contract (no lower E/M/S/PB). |
| V5-03 envelopes | running (R195; the worker's `timeout 240m` ends about 23:08; the renice loop stops on its own) | `scratch/ember/v5_03_envelopes/rNNN.json`. Check every boss row finished. The REPORT's min/median/max must come from PASS offsets only. |
| V5-12-triage | REPORT written, **unreviewed**; its follow-up resume never fired (same pgrep self-match, waiter killed). To send it: `logs/ember/resume.sh ses_d9d55473affeINnsy6cHHQjdR9 V5-12-triage "..."` | Spot-check 3 rows of `results.csv` against `probes/trace_rows.py`. Its rules are heuristics, so the "reason" column is a lead, not a fact. |
| V5-12-guides | done (EXIT:0, `logs/ember/V5-12-guides_191952.log`); proposes promoting R189c/R82c and re-capturing 21 timeout rows | Captures each row's first beam spec and its distance from our entry, then tests guide variants. Treat its gains as probes: re-test any win as a skill at offsets 0/3/7/13 before it enters a profile. |

Rule for all ember output: nothing it reports is banked until a build replays it from the
real entry, it passes offsets 0/3/7/13, and the window is re-chained through its boss (plan.md V5 rules).

## Claude's open W4 work (`recordings/speed_benchmarks/prkd_v5/`, gitignored)

- **R133 TAS leg** (`tas_rooms.UN_FARM`, `play_un_farm_tas`, committed but not in the profile).
  `probes/farm_chain.py` baseline matches the bank (R133–R136 1,885f). The `tas133` variant is
  still running → `farm_chain_off0.log`. If R133+R134+R135 beat 314+377+198=889f, set
  prkd_v5.json row 133 to `super_metroid.routes.kpdr.tas_rooms:play_un_farm_tas` and re-chain
  R133→R142 (`run_w4_r136.sh` pattern: new rows live, then `--reuse-dir` for the rest).
- **`unmorph` on running poses** (`routes/controller_common.py:210` lists poses 9/10, which are
  running poses): it spends 26f (Up×8, A×8, idle×10). Bank signature rows: R72 R74 R80 R84 R97
  R109 R113 R140 R170. `probes/unmorph_fix.py` (patched in memory, no source change):
  **R84 440f → 402f (−38f), R140 440f → 388f (−52f, W4, same leave E125 M10 S5 PB1)**; 7 rows still running → `unmorph_fix.log`. If they hold up, drop
  9/10 from the shared tuple, then run KPDR/V11 evals for rows that call `unmorph` (shared code).
- `combat/escape.py` and `tas/slices/escape_any_3653M/` are the Claude sub-agent's W7 escape
  lane (V5-10), uncommitted. Its handoff: `docs/tasks/W7_ESCAPE_HANDOFF.md` (if written).

## Next actions, in order

1. Read `farm_chain_off0.log` and `unmorph_fix.log`; act as above.
2. Review W6b's manifest diff and factory winners; then V5-03 → fill the boss envelope table in plan.md.
3. Review the W7 handoff; re-chain R196–R202 if it banked a gain.

**W7 escape (V5-10):** the sub-agent left uncommitted TAS-follow skills in `combat/escape.py` and slices in `tas/slices/escape_any_3653M/`. Nothing is banked or in the profile yet. TAS bank gap is about −1,000f (R198 −184, R199 −556, R200 −119, R201 −139). Next: `recordings/speed_benchmarks/prkd_v5/w7/probes/chain_probe.py` R198–R202 on a quiet machine. Read `docs/tasks/W7_ESCAPE_HANDOFF.md`.

**Late results (after shutdown):**
- R133 TAS leg wins: `farm_chain_off0.log` tas133 gives R133 285f, R134 362f, R135 201f = 848f against 889f (**−41f**), leave E131 M10 S2 PB1 unchanged. Next: set prkd_v5.json row 133 to `super_metroid.routes.kpdr.tas_rooms:play_un_farm_tas`, check offsets 0/3/7/13, then re-chain R133→R142 (R133–R135 live, R136 live with the new climb skill, R137+ `--reuse-dir prkd_v5_rows`).
- unmorph running-pose fix (`unmorph_fix.log`): R84 −38, R140 −52, R97 −28; R72, R74, R80, R109, R113, R170 no change. Total −118f across R84, R97 and R140 (R140 is W4).
