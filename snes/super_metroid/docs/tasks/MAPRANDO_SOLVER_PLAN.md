# Map Rando solver: gaps, tools and work order

Written 2026-12-21 from the banked runs of Seeds 1-5 and live v7-v9. Milestones
(M0-M7), the live contract and checkpoints stay in [`../plan.md`](../plan.md);
this file says what to build next and why.

## Diagnosis

Movement is no longer the main limit. Most steps clear on the reactive tier.
Seeds 1-4 stall because the solver manages **energy and ammo** badly:

| Seed | Tip | State at tip | Steps entered below 50 E |
|---|---|---|---|
| 1 | Etecoon E-Tank Room n3 | 6/99 E, no tank in 111 steps | 56 of 111 |
| 2 | Wrecked Ship Main Shaft n1 | 19/99 E, 0 S, 0 PB, no E-Tank in 145 steps | 52 of 145 |
| 3 | Indiana Jones Room n3 | 262/299 E, **0 PB**, `no_reachable_goals` | 4 of 112 |
| 4 | Double Chamber n2 | 62/199 E | 32 of 102 |
| 5 | Credits | 499/499 E | 11 of 263 |

Seed 5, the one clear, is the seed that collected four E-Tanks.

## Gaps, by evidence

### G1. Farming cannot produce a drop (blocks Seed 3)

`skills.farm_health_or_ammo` wraps `beam.sweep_drops`, which was written for
boss drops. It idles until a drop already exists, returns 0 if none does, and
its action set (`_SWEEP_CHORDS`) has **no fire button**. It never kills anything.
The logs hold 20 farm misses, 16 of them `no_drops`. The only recorded success, in any progress file,
is Grapple Tutorial Room 3 in `seed4_poweron_v1`.

- One-hop farming already exists in `runner.py` and missed twice at the Seed 3
  tip. **More hops will not help until the farm skill kills enemies**, so this
  replaces the "add multi-hop PB farming" next action.
- Farming runs only when no goal is left, and is off in live mode.
- sm-json-data has 330 strats with `farmCycleDrops` across 134 rooms, plus drop
  tables per enemy. Nothing in `maprando/` reads `farmCycleDrops`.

### G2. The planner walks past Energy Tanks while nearly dead

A tank pickup refills Samus: Seed 4 went 15 -> 199, Seed 5 46 -> 199. The planner
ranks tanks in goal tier 3 (2 at high risk) behind core items, and never treats
one as a refill. Uncollected tanks our own logic called reachable, in rooms the
run was already crossing:

| Seed, step | Room | Energy | Cost to take it |
|---|---|---|---|
| 1, 71 and 92 | Cathedral n3 | 17, 49 | 1 Super |
| 2, 105 | Etecoon E-Tank Room n5 | 42 | none |
| 4, 101 | Big Pink n11 | 63 | none |
| 5, 80 | Botwoon E-Tank Room n5 (Reserve) | 28 | none |

This check assumed full ammo and ignored live door locks, so replay each case
before relying on it. The cost shows in Seed 1: 42 logged steps in
`run*.log` were spent heading for an energy refill station.

### G3. Damage is almost invisible to the planner

Across Seeds 1-5, 135 successful room crossings lost energy. The logic predicted
**zero damage for 126 of them**: 168 E predicted, 2,484 E lost. `ExecutionStats`
records success and time but not damage, so repeat visits teach it nothing.
Repeat offenders (loss per visit):

- Etecoon E-Tank Room n3->n4: 30, 87, 43, 13
- Kassiuz Room n2->n1: 40, 0, 40, 40
- Main Street n3->n4: 20, 50, 20
- Plasma Spark Room n2->n1: 25, 20, 40
- East Sand Hall n2->n1: 25, 25, 25
- Green Bubbles Tunnel n2->n1: 15, 15, 15, 15, 30, 30

Refills also trigger at a fixed 40 E, whatever the next rooms cost.

### G4. The route search keeps one resource outcome per node

`choose_next_goal` is a Dijkstra storing one `(heat, damage, M, S, PB)` tuple per
state. A cheap route that spends a Power Bomb hides a slightly longer one that
keeps it. Refills and pickups along the way are not credited either, so "refill,
then cross" exists only as two separate decisions. Round-trip PB checks are
patched on in two places.

### G5. Live mode is not yet proven at 1x

`live_compliant` checks average speed only. Live v7 is marked compliant, yet
117 of its 140 steps had a gap longer than one frame (16.7 ms), the worst
**1,665 ms** (Spring Ball Maze, step 95). At true 1x the game would freeze or
Samus would stand idle for 100 frames. Nothing paces the emulator to 60 Hz, so
the 16x average hides it. M2 as written would pass without meeting its contract.

Measured cause (this machine, 2026-12-21, one frame = 16.7 ms):

| Work done between frames | Time |
|---|---|
| `choose_next_goal`, cold reach cache (new inventory or energy bucket) | 777-1,048 ms |
| `choose_next_goal`, warm | about 20 ms |
| `build_live_nav_field`, five saved rooms | 4-13 ms |

The planner misses a frame even when warm, so caching alone is not enough. It
has to leave the frame loop: see **Background planner** below.

### G6. Getting unstuck is done by hand

- 40 `*_bak.npz` tapes sit in the bench folders. `RouteTape.fork()` can branch at
  a boundary, but the CLI has no option for it.
- Seed 5 burned steps 238-257 (20 failures in a row) in Big Pink during the
  escape. Retries are capped per edge, with no check for lack of progress.
- `FailureDiagnostic` has no seed, frame, tape boundary or state, so it is not
  reproducible as `plan.md` requires. States are extracted by hand.

### G7. No evidence beyond five seeds

`bench.py` accepts `discovery` and `holdout`, but only five ROMs exist and all
five are being debugged. The newest blind benchmark found is from 2026-12-12.

### G8. Movement gaps (rank after G7 gives counts)

From `MAPRANDO_SKILL_CENSUS.md`, Basic tier first: Speed Booster blocks (128
rooms, no skill), frozen-enemy platforms (22), shinespark (15, works but not
dispatched), grapple swing (14). Also from the logs: `wrong_exit` 9 times (Yoink,
Post Crocomire Farming, Bubble Mountain), `no_grid_path` on Warehouse Zeela n3,
and slow or failed searches in Etecoon n4->n3, Spring Ball Maze and Main Street
n1->n4. IBJ, gravity jump and mid-air Spring Ball are Medium tier: not now.

## Tools to build

| Tool | What it does | Closes |
|---|---|---|
| **T1 `farm_kill`** | Pick a spot from `farmCycleDrops` and drop tables, kill, collect, re-enter, repeat to a target | G1 |
| **T2 resource audit** | Per tape: E/M/S/PB per step, predicted vs lost, tanks passed, refill trips | G2, G3 |
| **T3 damage model** | Mean and high-percentile loss per edge, pooled across seeds, fed to the planner | G3 |
| **T4 real-time gate** | 60 Hz pacer plus stall histogram and dropped-frame count | G5 |
| **T5 `--fork-step` / `--ban-edge`** | Branch a tape from the CLI; the runner backtracks by itself on a dead end | G6 |
| **T6 `repro`** | Turn any failed step into a state plus a one-edge replay command | G6 |
| **T8 background planner** | Works out the next moves, and the likely alternatives, while Samus is still crossing the current room | G5 |
| **T7 local seed generator** | Build Basic seeds offline into `roms/maprando/` with a manifest | G7 |

T1 should reuse `beam.clear_room` / `play_room_clear_combat` for the kill and
`sweep_drops` for the pickup. T2 starts from the two throwaway scripts behind
the tables above. T7: the MapRandomizer README describes a Rust CLI meant for
development, with options hard-coded and about 2 GB of data to download. Check
first that it can produce our Basic preset and a `spoiler.json`.

## Background planner (T8)

Goal: when Samus arrives anywhere, the next move is already chosen. Live v7
averaged about 830 frames (14 s) per step against about 1 s for a cold plan, so
there is time to prepare several options per room.

1. **Separate process, not a thread.** The planner is pure Python and would hold
   the interpreter lock while the game needs its next frame.
2. **Warm up before power-on**: load the logic and fill the reach cache.
3. **Plan ahead during each crossing.** Send the worker a small versioned snapshot
   (room, target, inventory, flags, locks, collected, failures, damage stats). It
   returns a table of ready plans, most likely first:
   - arrived as planned, at the expected energy and at a low energy;
   - item collected, with the new inventory;
   - this edge failed: best alternative from the start node and nearby nodes;
   - came out of the wrong door: one plan per other exit;
   - energy or ammo fell below the refill line: route to the nearest tank,
     station or farm spot.
4. **Prebuild nav fields** for the next one or two rooms and each alternative
   exit. Check against live clipdata on arrival and rebuild only on a mismatch.
   Refreshes inside a room (broken blocks) also go to the worker while the
   controller keeps using the old field.
5. **On arrival, look up, never compute.** Use a plan only if its snapshot still
   matches on room, node, items, flags and energy band.
6. **If nothing matches, keep moving safely**: continue along the last valid route
   if its next edge is still legal, otherwise hold a safe spot (no enemy, heat or
   acid) until the worker answers. Count those frames as idle.

This uses the room graph only, with no background emulator, so it fits the live
contract. Offline runs use the same interface, so the two modes cannot drift.
Do it after T3 and tank-as-refill if both touch `choose_next_goal`: moving it out
of the loop is easier once its inputs are settled.

**Done when** Seed 5 live, paced at 60 Hz, has no gap over one frame, at least 95%
of arrivals find a ready plan, and idle frames are under 1% of the run.

## Seeds: how many

**Add 5 now, for 10 in total.** Seeds 6-10 are a *check set*: run them at each
phase end, read the failure class, fix the general cause, and never bank or
hand-fork their tapes. Seeds 1-5 stay the debugging set.

- Why not more yet: Seeds 1-4 already stall on known causes (G1-G3). More seeds
  would mostly repeat them until those are fixed.
- Why not fewer: all five current seeds are being debugged, so today nothing tells
  a general fix from a seed-specific one.
- Ten seeds will show repeated failures but cannot prove an 80% clear rate. That
  still needs the larger sets in Phase 4.
- Once a check seed gets debugged directly, move it to the debugging set and
  replace it.
- Get these five the way Seeds 1-5 were made (maprando.com, same Basic preset,
  next random seeds 1006-1010) and add them to `roms/maprando/manifest.json`. The
  local generator (T7) can wait for Phase 4.

## Work order

### Phase 0: protect the work
- [x] Commit the tree, including `maprando/live.py` and `maprando/spoiler_guide.py`,
      which were untracked.
- [x] Move `verify_poweron.py`, our proof tool, from gitignored `recordings/` to
      `maprando/verify_poweron.py`. A local symlink keeps the old path working.
- [ ] Add Seeds 6-10 (see above) and record a baseline run of each.

### Phase 1: resources (Seeds 1-4)
1. [ ] T2 audit, with a test on each banked tape.
2. [ ] Tank as refill: when energy is low, rank a reachable tank against refill
       stations by route cost. Take any safe tank or needed pack in the current
       room when the detour is small.
3. [ ] T3: record energy loss in `ExecutionStats`; use it in route cost, the
       safety check and the refill trigger (replacing the fixed 40 E).
4. [ ] T1 `farm_kill`, offline first, then as a planned goal instead of a last
       resort. First case: get 1 PB at the Seed 3 tip.
5. [ ] T5 and T6, plus a no-progress detector (same room, N failures, no state
       change -> replan or fork).
- **Done when** a run from power-on, using the new planner, takes each tank in
  the G2 table or logs why not; T1 gains a PB from the Seed 3 tip; and fewer than
  10% of steps on Seeds 1-4 start below 50 E.
- Resume the current tips only as skill tests. Seeds 1 and 2 are better re-run
  from power-on or an early fork than nursed onward from 6 and 19 E.

### Phase 2: finish M1
- [ ] G4: keep several non-dominated resource outcomes per node (small cap), with
      refills and pickups as transitions. Delete the duplicate PB round-trip code.
- [ ] Clear Seeds 1-4, each verified with `verify_poweron.py --require-clear`.
- **Done when** 5 of 5 are verified and no tape needed a hand-made fork.

### Phase 3: honest M2 (can run beside Phase 1)
- [ ] T4, then make `live_compliant` require it: 60 Hz pacing, no gap over one frame.
- [ ] T8 background planner, in this order: warm-up, worker process, arrival plans,
      alternative plans, prebuilt nav fields. Then re-measure the 117 stalls.
- [ ] Live farming and the open boss items (Kraid across entry RNG, Mother Brain
      glass: 16 of 18 shots).
- **Done when** Seed 5 reaches credits live, paced at 60 Hz.

### Phase 4: generalize (M4/M5)
- [ ] T7: grow from 10 to 15 regression and 80 discovery seeds, then 100 holdout nobody debugs on.
- [ ] Run discovery in guided mode with a fixed budget; rank failures by seeds
      blocked. That ranking, not the census, orders G8.
- [ ] Re-run the blind benchmark at each phase end.
- [ ] Replace room-specific skills (Crab Hole, Spring Ball Maze, Mission
      Impossible, Big Boy, Red Tower, Main Street) with general maneuvers when
      discovery shows the same shape elsewhere.
- **Done when** 20 unseen seeds reach 80% live completion.

## Scoreboard (record at each phase end)

| Metric | Now | Phase 1 | Phase 2 |
|---|---|---|---|
| Guided seeds cleared, verified | 1 of 5 | 1 of 5 | 5 of 5 |
| Damage predicted / lost | 168 / 2,484 E (7%) | over 60% | over 80% |
| Steps started below 50 E, Seeds 1-4 | 144 of 470 (31%) | under 10% | under 5% |
| Farm attempts that gain the target | 1 recorded success ever | over 70% | over 85% |
| Live steps with a gap over one frame | 117 of 140 | not gated | 0 (Phase 3) |
| Check seeds 6-10: steps before stalling | not run | baseline | improving each phase |

Targets are proposals, not measurements.

## Not now

Reinforcement learning, a rewrite, Medium-tier tech, and more one-room fixes that
no second seed needs.

## First session

T2, then tank-as-refill, tested on Seed 4 step 101 (Big Pink
n10 -> n11 at 63 E) because that tank needs no ammo.
