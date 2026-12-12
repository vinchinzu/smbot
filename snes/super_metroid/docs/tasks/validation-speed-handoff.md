# Handoff: make builds and checks fast (2026-11-30)

Owner: "why is testing and validation so slow.. handoff to speed it up.. i dont
want to wait that long between session". Do this before more route work. Nothing
below is implemented yet.

## Owner decisions (2026-11-30)

- Iterate from saved states until the whole run is being proven.
- The second audit runs only when proving the whole run, not while iterating on
  V11.

Both are in [`AGENTS.md`](../../AGENTS.md#rules). Committing the changed audit
script has not been decided.

## Where the time went

Building `v11_tas_f_clean` from row 224 took 57 minutes. Pytest is not the
problem (1,427 tests in about 30s).

| Part | Time | Source |
|---|---:|---|
| Escape rooms, rows 335, 336, 338: one core, the rest idle | **15.2 min** (203 + 526 + 184s) | row re-run |
| Tourian beam rows 320–327 and ship run 339 | 10.0 min | row re-run |
| Metroid rooms 316–319 | 9.5 min | build log `t=` |
| Ridley and Mother Brain (3 rules) | 4.9 min | row re-run |
| Plasma Room, row 224 | 4.7 min | build log `t=` |
| Final power-on proof | 3.6 min | file times |
| About 70 other rules, plus replaying each live row into the tape | 2.7 min | row re-run, frame count |
| Prefix replay to row 223 | 2.1 min | frame count |
| Not accounted; my arrival tests ran beside the first 29 min | 4.3 min | remainder |

After the build, the same 258,731-frame tape was replayed from power-on five
more times (`chain --replay`, the audit, the committed audit, `benchmark
--scan`, `review trace`), about 3.6 min each. Side by side that is about 4 min,
plus 3.5 min to repeat the committed audit, which had no X display.

## This box (Ryzen 9 5900XT, 16 cores, 32 threads)

| Measure | Value |
|---|---|
| `em.step` / `env.step` / `env.step` + parsed state | 2,068 / 1,328 / 1,230 frames/s per core |
| Pool throughput at 16 / 28 / 32 workers | 23,600 / 24,200 / 25,700 frames/s |
| Save state: size, get, set | 420 KiB, 188µs, 69µs |
| Shipping one 250-node layer through the pool | 129ms, against 445ms of emulation for a 3-frame-chunk beam leg |
| Pool start | under 1s (not worth fixing) |

Hyperthreads add almost nothing, so two searches at once only share the cores.
Do not run probes beside a build.

**Rows are reproducible from saved states.** 89 of 89 rules (every enabled rule
from row 225 except the Metroid search) re-run from the row states that `review
trace` saves produced the tape's buttons exactly. A code change can be checked
row by row, without a rebuild.

## Do, in this order

1. **Run the long gate unattended.** One script: build, its proof, the audit on
   `Xvfb`, the split scan, then a short `SUMMARY.json`. Start it detached
   (`systemd-run --user`) at the end of a session; the next session reads the
   summary. Nobody waits. Done when it finishes after the session is closed.
2. **Parallelize `combat/escape.py:_search_exit_path`.** Today each restore runs
   in the parent with `env.step` and `get_ram` (about 5.5ms; 96,258 restores in
   row 336). Follow `beam.py`: send each parent state and its last macro to a
   worker, step with `em.step`, merge in parent-then-button order so ties resolve
   as now. Estimate: 15 min becomes 1–2. Done when rows 335, 336 and 338 from
   saved states give identical buttons; then no rebuild is needed.
3. **Iterate from saved states.** Drop `--no-checkpoint-seed` from dev builds
   (the final proof still runs from power-on); the row states for
   `v11_tas_f_clean` already exist. Use `--through-row`, `--skip-replay` and
   `splice policy ab` while changing a row; prove once at the end.
4. **Stop repeating the replay.** The build's proof is already a loadless
   power-on replay, so `chain --replay` straight after it adds nothing. Let
   `benchmark` read what `review trace` writes, or run neither by default. The
   unattended gate of item 1 runs both audits only for a whole-run proof.
5. **Log wall time per rule** in `policy_rules_applied`, so the next profile is
   free.
6. **Add `splice policy verify STEM --rows A-B`:** re-run rules from saved states
   and report identical or different; single-core rules 12 at a time, pool rules
   one at a time. By hand today: 9 min for 81 rules (nearly all escape room 4),
   then 10 min for the 8 beam rules.
7. **Cache search results** by entry-state hash, target and a hash of the skill
   and `beam.py` source. It helps probe-then-build (the Plasma search ran twice,
   230s and 281s) and power-on rebuilds. It cannot help rows whose arrival
   changed.
8. Smaller: keep beam states in the workers or shared memory; in `play_door_leg`
   stop a guide once it is well past the best door frame (check outputs); cap
   pool workers at 16.

Narrower beams would be faster but change the buttons, which re-rolls every row
after them. A/B any such change.

## Expected

| Job | Today | After |
|---|---|---|
| Full resume from row 224 | 57 min, waited on | about 43 min, unattended (items 1, 2) |
| Change at row 335, with proof | about 23 min | about 6 min (items 2, 3) |
| "Did my code change alter any row?" | a rebuild | minutes, per affected row (item 6) |

The "after" figures and the 23 minutes are estimates, not timed runs.

## Reproduce

`recordings/speed_benchmarks/validation_profile_20261130/` (local, gitignored):
`profile_row.py` (one rule from its saved state; checked on row 251),
`rows.json` (all 89 timings), `single_core_rules.txt`, `bench.py`, `ipc.py`.
