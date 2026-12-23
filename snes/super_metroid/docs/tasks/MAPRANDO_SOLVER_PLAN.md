# Map Rando solver: gaps, tools and work order

Written 2026-12-21 from the banked runs of Seeds 1-5 and live v7-v9. Milestones
(M0-M7), the live contract and checkpoints stay in [`../plan.md`](../plan.md);
this file says what to build next and why.
Throughput, the room gym, the solution bank and the 24/7 stream:
[`MAPRANDO_STREAM_PLAN.md`](MAPRANDO_STREAM_PLAN.md).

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
  - **2026-12-22:** Generated and registered **Seed 6** (`random_seed="1006"`, exact Basic preset, `q5wNsCWdP`, no Space Jump until Sphere 4) in `roms/maprando/manifest.json` + `roms/maprando/seed_6/`. End-to-end `SpoilerGuide` simulation clears Seed 6 to Credits (`29 goals, 575 steps, 99 rooms, 27 items`). Live baseline reached `28 steps (23 ok), 13 rooms, 4 upgrades (Gravity, Super, PowerBomb, Morph)` without Space Jump (`seed6_run6.npz`), exposing 7 general bugs carried back to Seeds 1–5. Seeds 7–10 still to generate.

### Phase 1: resources (Seeds 1-4)
1. [x] T2 audit (`maprando/audit.py`), with a test on each banked tape (`tests/test_maprando_audit.py`).
2. [x] Tank as refill (`spoiler_guide.py`, `world.py`): when energy is low, rank a reachable
       ETank against refill stations by route cost; take any safe tank or low-stock pack
       in the current room when the detour is a single hop. Verified on Seed 1 step 71,
       Seed 2 step 105, Seed 4 step 101 (Big Pink n10 -> n11 at 63 E), and Seed 5 step 80.
3. [x] T3 (`world.py`, `spoiler_guide.py`, `runner.py`): record energy loss in
       `ExecutionStats` (mean, p80, pooling via `merge`/`from_files`); use it in route
       cost, the safety check and the dynamic refill trigger (`recommended_refill_threshold`).
4. [x] T1 `farm_kill` infra (`logic.py` `farmCycleDrops` + enemy drop tables, `skills.py`
       active shoot+collect `farm_kill`, planned `goal_kind="farm"` in `spoiler_guide.py`
       and `world.py`, and `runner.py` dispatch). **2026-12-22 live ROM verifications:**
       - Seed 1 fork from step 102 (`seed1_verify.npz`): `Post Crocomire Farming Room`
         gained live HP via `farm_kill:Energy+2` (step 112, then `E:7->57` on step 115),
         unblocking Seed 1 from `E=6` to step 118 with zero `door_transition_timeout`.
       - Seed 3 fork from step 112 (`seed3_pb_verify.npz`): **T1 live PB farm verified!**
         Fixed `0xF345` enemy-drop visibility + 64f spawn-explosion wait (`beam.py`,
         `skills.py`) and post-farm return-safety evaluation (`spoiler_guide.py`): Seed 3
         planned `Viola Farm` (`0xAB07:n3`) directly, gained **`farm_kill:PowerBomb+2` in
         95f with 0 damage (`PB: 0 -> 2`, `E: 254 -> 254`)**, cleared `Green Pirates Shaft`
         (`0x99BD n2->n4`) directly on reactive nav (solid-floor vertical enemy-dodge LOS
         fix), and collected **Bombs** (146f) + **Super** (338f) in `Hi Jump Energy Tank Room`
         (step 125, 18 items, 28 rooms, `<50 E: 4/125 = 3.2%`).
       - Seed 4 fork from step 100 (`seed4_g2_verify.npz`): G2 `tank-refill` + `local-detour`
         collected **both** Big Pink ETanks (`n11` + `n12`), raising HP `63/199 -> 399/399`,
         cutting passed tanks `4 -> 1`, and advancing to step 105 (`Double Chamber`, 10 items).
       - Power-on v2 runs with G4 + T1 + T3 (`--stats-from`, strictly <= 4 cores):
         - Seed 1 (`seed1_v2.npz`): 31/31 ok (0 fail), **0/31 (0.0%) `<50 E`** (down from 50.5%),
           7 upgrades (`SpaceJump, Varia, Morph, Bombs, 2x Missile, Gravity`), 0 tanks passed,
           71.4% damage predicted.
         - Seed 2 (`seed2_v2.npz`): 45 steps (44 ok), **1/45 (2.2%) `<50 E`** (down from 35.9%),
           10 upgrades (incl. `PowerBomb, Gravity, Super, Varia`), live G4 in-search Ship refill
           before `Mission Impossible Room`.
         - Seed 4 (`seed4_v2.npz`): 34 steps (32 ok), 6 upgrades (cleared `Botwoon Energy Tank Room`
           `Super` unlocking green exit `n1`), 0 tanks passed, Refills 2/2.
         - Aggregate new Seeds 1–4 runs: **15/235 (6.4%) `<50 E`** (down from 144/470 = 30.6%).
5. [x] T5 and T6 (`--fork-step` / `--fork-out`, `--ban-edge`, `--stats-from`, `--repro-step`,
       enriched `FailureDiagnostic`), plus a no-progress detector in `runner.py`.
- **Done when** a run from power-on, using the new planner, takes each tank in
  the G2 table or logs why not; T1 gains a PB from the Seed 3 tip; and fewer than
  10% of steps on Seeds 1-4 start below 50 E.
- Resume the current tips only as skill tests. Seeds 1 and 2 are better re-run
  from power-on or an early fork than nursed onward from 6 and 19 E.

### Phase 2: finish M1
- [x] G4 (`spoiler_guide.py`, `logic.py`): capped multi-resource Pareto Dijkstra (`_MAX_LABELS = 3`)
      tracking `(rem_e, rem_m, rem_s, rem_pb)` with push-time domination pruning, in-search
      replenishment transitions (refill stations, uncollected resource pickups, and yield-priced
      `farmCycleDrops` PB spots), unified `_select_best_label` (duplicate PB round-trip checks
      deleted), `_can_return_with_inv` post-item/boss return safety, and `_eval_and` ammo
      monotonicity fix in `logic.py`. Verified **6/6 seeds (Seeds 1–6)** reach Credits in offline
      simulation (`test_maprando_spoiler_guide.py`).
- [ ] Clear Seeds 1-4, each verified with `verify_poweron.py --require-clear`.
- **Done when** 5 of 5 are verified and no tape needed a hand-made fork.

### Phase 3: honest M2 (can run beside Phase 1)
- [x] T4 (`live.py`, `--pace-60hz`): 60 Hz pacing, stall histogram, `dropped_realtime_frames`,
      and strict `live_compliant` gate requiring zero drops and `max_frame_stall_ms <= 16.67`.
- [x] T8 background planner (`maprando/planner_worker.py`, `--bg-planner`): warm-up,
      spawned worker process + dedicated `_nav_worker_main` nav-field worker (2026-12-23),
      versioned speculative arrival/alternative/wrong-door/low-E ready plan table (12 scenarios),
      safe-hold idle frame fallback, `bg_planner` wired through `live_ceiling_hatch`, and cache
      invalidation on `[no-progress]` edge bans.
- [ ] Live farming and the open boss items:
      - **60 Hz real-time compliance — ACHIEVED (2026-12-23):** Paced 60 Hz (`seed5_live_m2_pace60`)
        hit **`max_frame_stall_ms=5.95 ms`**, **`dropped_realtime_frames=0`**, **`live_compliant=True`**
        (3x faster flat-list reverse-Dijkstra, async nav-field wait, post-setup GC freeze, post-boss
        speculative planning). Full unpaced live runs hit `25.9–31.5x` RT with `max_stall=6.97–16.57 ms`,
        `0` drops, `0` restores, `live_compliant=True`.
      - **Bosses (live & offline) — HARDENED (2026-12-23):** Live Boss Gym jumped `29/45 -> 33/45 (73%)`
        and offline reached `34/45 (76%)` with **100% (3/3) `strong` across all 5 endgame bosses**
        (`kraid 9/9 0 dE`, `phantoon 9/9`, `draygon 9/9` incl. `weak 3/3` at 4 dE, `ridley strong 3/3`
        dE 710->463 & 7x faster, `mother_brain strong 3/3` in 2.1s/fight).
      - **Remaining for Seed 5 Live M2 clear:** `Green Pirates Shaft n6`, same-room doors (`GBMS n7<->n9`),
        `Metroid Room 1` (0-dmg verified), and `Aqueduct` main-HP shinespark guard are all fixed. Next
        blocker on `seed5_live_m2_v32` (`--low-energy-threshold 75`, step 95, 14 items) is jumping out of
        the rightmost quicksand basin in `Botwoon Energy Tank Room` (`0xD7E4`, `x=1349..1402, y=195..210`),
        plus improving live Super-farming reliability.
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
| Check seeds 6-10: steps before stalling | Seed 6 baseline: 28 steps (4 upgrades, no early SJ); 7-10 pending | baseline | improving each phase |

### 2026-12-22 Seed 6 Generalization & Carry-Back Notes

Working Seed 6 (no Space Jump until Sphere 4) exposed 7 general fixes that carry directly to Seeds 1–5:
1. `rooms/pathfind.py`: physical jump-arc reachability (`gap_jump_air`, `max_gap_v = max(3, max_jump_tiles - 1)`) so shaft climbs prefer stepping platforms over overhangs (unblocked `Main Street n3->n4` without Hi-Jump/Space Jump).
2. `maprando/logic.py`: `_eval_and` now debits ammo across conjuncts so multiple `enemyKill` clauses stay monotonic (fixes `Lower Norfair Fireflea Room n2->n3` unreachable at `S=1, PB=5` vs reachable at `S=0, PB=5`).
3. `maprando/spoiler_guide.py`: G4 Pareto Dijkstra + yield-aware `_farm_spot_overhead` (prevents 2% `Skultera Farm` beating Ship refill) + `_can_return_with_inv` (fixes Seed 4 Goal 6 `Botwoon ETank Room` where picking up `Super` unlocks green exit `n1`) + `_compute_ship_return_set` door-lock guard.
4. `maprando/reactive_nav.py`: 75f Super-door cooldown, live `0xC` door-cap presence check, and mid-room special-weapon cancel (fixes spending 2 Supers on 1 red/green door).
5. `maprando/runner.py`: door-transition survival verification across `keep=6` final-door beam hits, handoff fallback on `door_transition_timeout` and fast wall-jump depth-1 fails (fixes `Main Street` `door_transition_timeout` on Seed 6 Step 10 & Seed 1 Steps 103–104), local per-leg wall-jump escalation, and shared `_unlock_and_enter_door` for wall-jump final legs.
6. `maprando/skills.py`: grounded/tight landing guard in `_try_closed_loop_walljump_climb`, `goal_grounded=True` on grounded wall-jump region perches (`Hi Jump Boots Room n2->n1` 52f), 6-frame post-hit survival probe across `keep=6` wall-jump hits, and live clip obstacle check on multi-turn wall-jump guide simplification.
7. `maprando/world.py`: added missing `from pathlib import Path` (`ExecutionStats.from_files` / `--stats-from`).

### 2026-12-22 Seed 6 Generalization & Carry-Back Notes (Pass 2)

Six additional general root-cause fixes landed and verified across Seeds 1–6 (all runs `<= 4` cores):
1. `routes/skills/beam.py` + `maprando/skills.py`: added `include_enemy_drops` flag to `sweep_drops` / `_sweep_features` / `_sweep_expand` plus `has_pending_enemy_drop` so regular enemy drops (`$F345`) are detected after their ~35–45f death-explosion animation (`0xED6D..0xED8C`); updated `farm_kill` to wait up to 64f (early-breaking if no pending drop), reposition if 60f of firing deals zero damage, pass `include_enemy_drops=True` to `sweep_drops`, and chase matching drops reactively. Unblocked Seed 3 live PB farm (`farm_kill:PowerBomb+2` in 95f, 0 damage in `Post Crocomire Shaft`).
2. `maprando/spoiler_guide.py`:
   - Evaluated `goal_kind="farm"` against post-farm replenished return safety (using only unreplenished labels), fixing the Seed 3 bug where `Viola Farm` (`0xAB07:n3`, 99.6% PB) failed pre-farm safety and chained onto a distant 4% `Zoa Farm`.
   - Kept `local-detour` ammo packs at `gtier = min(gtier, 1)` (reserving `gtier = 0` for `ETank`/`ReserveTank`) so local ammo packs never preempt core progression upgrades in the same room (Seed 3 `Hi Jump Energy Tank Room` now takes `Bombs` first, then `Super`).
   - Switched `recommended_refill_threshold` call in `choose_next_goal` to `current_room=None` (consistent global threshold while G4 Dijkstra handles per-edge damage), eliminating room-boundary refill ping-pong (`Crab Hole` <-> `Lower Norfair Spring Ball Maze` on Seed 1).
3. `rooms/pathfind.py` + `maprando/runner.py`: added `avoid_px` / `avoid_radius_px=48.0` enemy-avoidance to `snap_split_point_to_ground` and `split_long_guide_legs`, wired live enemy coordinates from `_live_enemy_positions(session)`, and raised the near-fatal (`<=25 HP`) heavy-damage race cap to `45s`. Unblocked Seed 6 `Lower Norfair Fireflea Room n2->n3` leg 0 past the first Fireflea (`(392, 504)`, `85` goal hits, 0 depth-1 deaths).
4. `maprando/reactive_nav.py`: added vertical solid-floor/ceiling LOS checks to `sj_enemy_dodge` and `# 2b` descending enemy-dodge so Samus stops dodging enemies through solid floors/ceilings (unblocked Seed 3 `Green Pirates Shaft n2->n4` directly on Tier-0 reactive nav).
5. `maprando/skills.py`: gated `multi_turn_climb` tighter wall-jump guide simplification (`eff_simplify_eps=24`, clip obstacle preservation) on narrow zigzag shafts (`clipdata.width <= 48` and `x_reversals >= 1`), restoring 1-pass `Landing Site n5->n4` wall-jump clears on Seeds 1 & 2 (0 failures on Seed 1 `seed1_v2`).

Remaining next bottlenecks observed on live ROM:
- Seed 6 (`Lower Norfair Fireflea Room n2->n3` leg 1): at `E=19` (zero hits allowed), leg 1 stalls near `(408, 396)` because wall-jump chords omit shoot buttons even when `strat_names` includes `'Kill Enemies'` (enable shoot chords on wall-jump escalation when enemies sit along the climb or `Kill` is in `strat_names`).
- Seed 1 `seed1_v2` (step 32, `Crab Hole n4->n2`), Seed 2 `seed2_v2` (step 46, `The Worst Room In The Game n1->n2`), Seed 3 `seed3_pb_verify` (step 126, `Red Tower n2->n5` bottom-left morph-bomb tunnel), and Seed 4 `seed4_v2` (step 35, `East Sand Hall n1->n2`): continue extending the v2 power-on tapes with G4 + `--stats-from` toward M1 full clears.

Targets are proposals, not measurements.

## Not now

Reinforcement learning, a rewrite, Medium-tier tech, and more one-room fixes that
no second seed needs.

## First session

T2, then tank-as-refill, tested on Seed 4 step 101 (Big Pink
n10 -> n11 at 63 E) because that tank needs no ammo.
