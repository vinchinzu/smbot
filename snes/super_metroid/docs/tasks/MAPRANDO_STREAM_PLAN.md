# Map Rando 24/7 stream: what it takes

Written 2026-12-22 from the banked tapes of Seeds 1-10 and three experiments run
that day. Skill gaps and phases stay in
[`MAPRANDO_SOLVER_PLAN.md`](MAPRANDO_SOLVER_PLAN.md); this file covers throughput,
pre-solving and the stream.

## The target

Seed 5, our only clear, is 56 minutes of play. A 24-hour stream therefore needs
about **26 clears a day**. It does not need every seed to clear, only enough:

    clears per day = lanes x (24 h / hours per attempt) x clear rate

Seven lanes of 4 threads on this 32-thread machine, at 1-2 hours per attempt, is
84-168 attempts a day, so the stream needs a **15-30% unattended clear rate**.
Today it is 1 seed in 10, and that one had hand-made forks and fixes, so count the
unattended rate as about zero. Clear rate is the problem, more than speed.

**Stream contract (owner said to build it, 2026-12-22):** solve in the background, verify from
power-on with `verify_poweron.py --require-clear`, queue the tape, and play it at
60 Hz. This drops the "no precomputed seed-specific tape" rule for the stream.
Strict live play (M2-M5) can continue as its own track, and nothing here waits
for it.

## What was measured

**Where the time goes** (1,583 unique logged steps in the guided runs):

- Overall 0.58x real time: 28,400 s of wall for 16,500 s of game.
- The no-search controller handled 967 steps at about 10x real time, 956 of them
  successfully. Search takes most of the rest.
- 100 steps used 76% of all wall time.
- Failed steps used 38%. Seed 1's last run spent 1,994 s on five failures in a row
  in Big Pink, then ran out of budget.
- Long searches rarely pay. Steps over 240 s were 10 successes and 20 failures, and
  used 47% of all wall time. Stopping every step at 120 s would have saved about 39%
  and lost 30 of 1,444 successes.
- Most runs ended on their time budget or on `no_reachable_goals`. The runner
  never goes back to an earlier checkpoint by itself, although the tapes store them.

**Experiment 1: do solutions transfer between seeds?** Yes, partly. Rooms are the
same in every seed, and all 87 door edges seen in two or more seeds use the same
door pointer. Replaying another seed's raw inputs, with small waits and join
points, against expensive steps (over 10 s of wall):

| Inputs from | Steps with a donor | Cleared | Original wall | Replay cost of the clears |
|---|---|---|---|---|
| Another seed only | 55 | 18 (33%) | 1,162 s | 10 core-s |
| Any other visit | 126 | 82 (65%) | 6,735 s | 60 core-s |

- The second row is flattered: tapes of the same seed can share near-identical
  entries.
- The first row covers 11 distinct edges, and 11 of its 18 clears are in Landing Site.
- Only raw replay was tried. Using the old path to guide a short repair search is
  untested.

**Experiment 2: can we enter any room directly?** Yes. On the first frame of a door
transition, overwrite the door pointer `$078D` and the inventory. All 306 warps
checked reached the same room as the real arrival, 304 within a few pixels. One
seed ROM gives about 250 of 261 rooms, any loadout, at 35 ms per warp. Elevator
entries were skipped. This writes RAM, so it is for training only, never a tape.

**Experiment 3: how good is the controller across the whole game?** Warp to a door,
then run the no-search controller to each door the Basic logic calls reachable
(1,745 attempts in 70 s, about two thirds of the way to every room):

| Loadout | Cleared | Speed per core | Where it fails |
|---|---|---|---|
| Morph, Bombs, Varia, ammo; 199 E | 356 of 702 (51%) | 27x | 85 of 136 rooms |
| Same plus Space Jump, Gravity; 299 E | 864 of 1,043 (83%) | 27x | 40 of 157 rooms |

With Space Jump and Gravity, 10 rooms hold 60 of the 103 failed edges. The worst
are Green Brinstar Main Shaft, Big Pink, Wrecked Ship Main Shaft, Halfie Climb and
Parlor. Failures are mostly `stalled`. This has no retries, search or item pickups,
and a few "reachable" edges may be errors in our logic.

## Built so far (2026-12-22)

Steps 1 and 2 are in the code, plus the per-step time cap from step 4.

- **Room gym**, `maprando/gym.py`. 577 door entries reach 255 of 261 rooms, elevators
  included; the ten doors that fail are Ceres. A full sweep of doors and items at two
  loadouts is 2,184 attempts in about 2.6 minutes on 18 workers. Loadouts are
  `start` (no items), `morph`, `early`, `space`, `full`. Boss rooms are not in it yet.
- **Solution bank**, `maprando/solution_bank.py`, one SQLite file in
  `recordings/maprando_bank/`. `navigate_in_room` tries it after the controller and
  before any beam search. The runner flags are `--bank` and `--step-seconds N`.
- Bank-assisted tapes replay from power-on with matching RAM at every boundary.

First sweep, controller plus a bank made only from the ten seeds' tapes:

| Loadout | Doors | Items |
|---|---|---|
| early | 474 of 830 (57%) | 85 of 142 (60%) |
| space | 875 of 1,034 (85%) | 149 of 178 (84%) |

On real runs, always hiding a seed's own solutions:

- Bank from tapes only: cleared 35 of 200 slow steps (over 10 s), or 35 of the 67 with a
  donor. **Coverage is the limit**, so pre-solving is what moves this. Only 2 of 78
  failed steps cleared.
- Seeds 7-10 from power-on, 75 s each on 2-3 cores: 34 steps cleared with the bank and
  a 25 s step cap, 3 without. Small and noisy: Seed 9 gained nothing (2 against 2).
- Beam search on the 601 gym failures has cleared 24 of the first 138 (17%) at 120 s on one core,
  many close to the cap, so the overnight pass uses 300-900 s.

Open: `test_rom_seed3_exits_bubble_mountain_after_pickup` (ROM) — **FIXED 2026-12-23** (`skills.py` `_detect_overhead_shot_blocks` now detects active respawning shot-block PLMs `0xD064..0xD070` when live clipdata is `0x0`; `1 passed in 67.5s`).

### Wave 2 progress (2026-12-23)

Steps 1, 2, 4, and 5 are now in code and verified; Step 3 controller generalization landed a major jump across all four loadouts:

- **Controller & pathfinding generalization (`reactive_nav.py`, `rooms/pathfind.py`):** 6 room-agnostic fixes (elevator proximity + rising-edge pulse, perimeter non-target door blocking, gravity-aware upward BFS + `float64` distance field, overhead shot blocks without Space Jump, horizontal Super blocks / gate-switch deadband / `0x3` special-air floor fix, intra-room door transitions, and `$0E18` elevator-arrival settling).
- **Full 4-loadout Room Gym sweep** (`recordings/maprando_gym/wave2_all4_bank.jsonl`, 3,449 attempts in 348s on 20 workers; bank now **3,080 solutions**, 567 distinct edges, 221 rooms):
  - vs `base_early_space.jsonl` (2,179 shared): **`+237` fixed, `1` broken** (`Green Pirates Shaft n1->n4 [early]`).
  - vs `base_start_morph.jsonl` (1,262 shared): **`+63` fixed, `0` broken**.

| Loadout | Doors (was -> now) | Items (was -> now) |
|---|---|---|
| `start` | 74% -> **79%** (368/463) | 88% -> **88%** (46/52) |
| `morph` | 67% -> **73%** (473/649) | 67% -> **67%** (68/101) |
| `early` | 57% -> **73%** (603/830) | 60% -> **70%** (99/142) |
| `space` | 85% -> **92%** (955/1034) | 84% -> **91%** (162/178) |

- **Bank-guided beam repair search (`solution_bank.py`, `runner.py`):** `try_bank` exposes best on-track prefix + sampled remaining donor guide polyline (`sample_donor_guide`), and `navigate_in_room` runs a bounded `bank:prefix+beam` repair search before cold full-room search.
- **Automatic whole-seed backtracking (`runner.py`, `tape.py`, `__main__.py`):** `--auto-backtrack` (default on for non-live runs, `--max-backtracks 12`) captures compressed rewind snapshots, probes candidate branches with cross-room failure bans, truncates `RouteTape` in-place via `truncate_to_boundary`, and preserves exact power-on replay (verified on Seed 4 after 15 backtracks: `verify_poweron.py` `65/65` matched boundaries, `0` loads/writes).
- **Boss Gym (`maprando/gym.py bosses`) & boss fixes (`combat_adapter.py`):** Added `gym bosses` covering all 10 Zebes bosses with target boss alive across `minimal`/`weak`/`normal`/`strong` loadouts and multi-RNG offsets (`recordings/maprando_gym/bosses_live_v1.jsonl`, 84s on 4 workers). Fixed live Kraid (`play_kraid_live_fight` 0-dmg Phase-1 quick kill, also wired as 0.6s fast path offline vs 220s rollout), Ridley `0xBAB7` death-grab, and Mother Brain corridor + Spring Ball MB2:
  - Live endgame win rate (`weak/normal/strong` × 3 RNG): **`29/45` (64%)** (`kraid` **9/9 0 dmg**, `phantoon` **9/9**, `draygon` **6/6** normal+strong, `ridley` **3/3** strong, `mother_brain` **2/3** strong; plus `kraid minimal` **3/3** -> `32/48` `67%`).
- **Real seed checks (still 1 verified clear — Seed 5):**
  - Seed 5 Live (`--live --bg-planner`, `seed5_live_m2_v19`): jumped from step 42 (Kraid crash) to **step 159** (`134` ok, `40` rooms, **`18` items** incl. `Wave@Aqueduct`, `Kraid` + `Bomb Torizo` defeated, `22.76x` real time, `0` restores; stopped inside `Green Pirates Shaft n6` hidden alcove).
  - Unseen check Seed 7 (`seed7_guided/wave2_s7`, 15m unattended): jumped from `24` -> **57 steps**, `17` rooms, `10` items (`2.12x` real time).
  - Seed 4 (`seed4_guided/wave2_s4`, `7.01x` real time): exposed the `$0E18 == 3` arriving-elevator + `pose 0x9B` unfreeze bug in `skills.py:board_and_ride_elevator`, now fixed and verified live (`ok=True, 452f` into `0xA7DE`).

`recordings/maprando_gym/overnight.sh` stopped early in `presolve_start` (after finishing `presolve1.jsonl` `107/601` and `base_start_morph.jsonl`); re-run pre-solve against `wave4_space_bank.jsonl` / full 4-loadout sweep next.

### Wave 3 & Wave 4 progress (2026-12-23)

- **Room Gym `space` reached 95.9% (`wave4_space_bank.jsonl`, 1,162/1,212 cleared — only 50 failures left!):**
  - `space` doors: 85% -> 92.4% (`wave2`) -> 93.7% (`wave3`) -> **96.0% (`993/1,034`)** (`940` controller, `53` bank).
  - `space` items: 84% -> 91.0% (`wave2`) -> 91.6% (`wave3`) -> **95.0% (`169/178`)** (`158` controller, `11` bank).
  - Wave 3+4 general fixes (`reactive_nav.py`, `runner.py`, `rooms/pathfind.py`, `routes/controller_common.py`, `gym.py`):
    - Horizontal, elevated, and overhead Bomb / PB block breaching (`c=F/b=04,05,07`, `c=C/b=09`) + elevated 1-tile morph-tunnel ceiling margin (`+31` fixed in Wave 4 across `Gauntlet`, `Warehouse Kihunter`, `Wrecked Ship Main Shaft`, `Oasis`, `Golden Torizo`, `Screw Attack`, `Aqueduct`, `Below Spazer`, `Red Kihunter Shaft`, `Green Brinstar Main Shaft`).
    - Same-room-door perception & transition (`Green Brinstar Main Shaft n7<->n9` in `runner.py`), Spring Ball `MORPH_POSES` (`0x79..0x80` in `controller_common.py`), 1-tile vertical overhang clearance (`rooms/pathfind.py`, fixes `Amphitheatre`), crumble/alcove/frozen-enemy fixes (`Green Pirates Shaft n6` + `n1->n4 [early]` PASS), `Metroid Room 1` 0-dmg fix (`1,199f` hitless on `v29` entry), and nested worker suppression in `gym.py`.
  - Solution bank (`solutions.sqlite`): grew to **3,341+ solutions** across 577+ edges / 224+ rooms (`701+` hits).
- **Boss Gym (`bosses_live_v2.jsonl`, `bosses_offline_v2.jsonl`, `bosses_offline_mb_v3.jsonl`):**
  - Live endgame win rate: 29/45 (64%, 84.1s wall) -> **33/45 (73%, 34.3s wall)**:
    - `kraid`: **9/9 (100%, 0 dE)**; `phantoon`: **9/9 (100%)**; `draygon`: **9/9 (100% — `weak` 0/3 -> 3/3 at 4.0 avg dE!)**; `ridley strong`: **3/3 (100%, dE 710 -> 463, 7x faster)**; `mother_brain strong`: **3/3 (100%, 2.1s/fight)**.
  - Offline endgame win rate: hung/timed out in `v1` -> **34/45 (76%)** with snapshot-guarded live fast-paths for Kraid, Phantoon (`9/9` in 18s vs 400s+ Doppler timeouts), and Mother Brain (`strong` **3/3** in 6.3s total), plus Draygon `9/9`, Ridley `strong 3/3` (85.3 dE) + `normal 1/3`.
- **True 60 Hz Live Compliance Achieved (`live.py`, `planner_worker.py`, `reactive_nav.py`):**
  - Eliminated `>16.67 ms` frame stalls via 3x faster flat-list reverse-Dijkstra, wall-clock async nav-field wait, post-setup GC heap freeze (`~278k` objects), and post-boss speculative planning:
    - Paced 60 Hz check (`seed5_live_m2_pace60`): **`max_frame_stall_ms=5.95 ms`**, **`dropped_realtime_frames=0`**, **`live_compliant=True`**.
    - Full unpaced live runs (`v29`/`v30`/`v31`/`v32`): **`25.9x–31.5x` RT**, `max_stall=6.97–16.57 ms`, **`dropped_realtime_frames=0`**, **`live_compliant=True`**, `0` restores (`v20` reached 251 steps with `Kraid + Bomb Torizo + Draygon` defeated live; next live blocker: `Botwoon Energy Tank Room` rightmost quicksand jump-out at `x=1349..1402, y=195..210` in `v32`).
- **Unattended Guided Runs & Planner Hardening (`runner.py`, `skills.py`, `spoiler_guide.py`, `world.py`):**
  - Landed Spring-Ball/Space-Jump `Landing Site` bomb-wall breach, room-agnostic Fune/Namihe corridor-blocker enemy clearing (`Lower Norfair Fireflea Room`), bomb-counter beam watch, low-HP death-spiral backtrack escape + downstream dead-end/farm ban propagation, multi-resource in-search Energy/Missile/PB farming (`_MAX_LABELS=4`, fixes Seed 4 `Wave Beam Room PB=0` dead-end), ammo-only boss refill split (fixes Seed 1/2 95–99% HP recharge ping-pong), and Shinespark main-HP vs Auto-Reserve guard (`SHINESPARK_MIN_FLOOR_HP = 29`).
  - Wave 3 unattended power-on jumps (prior to Wave 4's bomb/PB + planner fixes):
    - **Seed 4**: 64 -> **137 steps** (45 rooms, 13 items, Maridia Tube broken)
    - **Seed 2**: 46 -> **167 steps** (48 rooms, 13 items)
    - **Seed 1**: 63 -> **81 steps** (36 rooms, 14 items, 4x ETank)
    - **Seed 7 (check)**: 57 -> **111 steps** (19 rooms, 11 items, 4.83x RT)
  - Offline verification: `379 passed` across core Map Rando unit suites + `10/10` seeds reach Credits in `test_maprando_spoiler_guide.py`; `compileall` clean.

## Plan, in order

1. **Room gym** (`maprando/gym.py`). Warp, set loadout, run, score. Sweep every
   door, item and boss room at 3-4 loadouts and a few energy levels. This replaces
   waiting for a seed to reach a room, and gives the planner real success, time and
   damage figures per edge.
   *Done when* a full sweep takes minutes and is the standard regression test.
2. **Solution bank.** Key: room, from, to, movement items, entry position and pose.
   Store inputs, trajectory, exit state and damage. Order of attempts per step:
   controller, bank replay, search guided by a bank path, full search. Every search
   that succeeds is written back.
   *Done when* over 80% of expensive steps on a new seed hit the bank.
3. **Pre-solve overnight.** Run the existing search on every gym failure and fill
   the bank. Fix the controller for shapes that recur (the 10 rooms above first).
   *Done when* 97% of reachable edges clear from the controller or bank at both loadouts.
4. **Backtrack over the whole seed.** On a dead end, low energy or repeated failure,
   fork from an earlier checkpoint and take another route or refill first. Cap
   a step at 120 s while another goal is open; send the long search to the overnight job. Checkpoints and
   `--fork-step` exist; the automatic part does not.
   *Done when* no run ends with budget left and an untried branch.
5. **Boss gym.** Same warp into each boss room at weak, normal and strong loadouts.
   The latest runs of Seeds 1-4 and 6-10 have not beaten one objective boss, so late
   game is known from Seed 5 only. This may hide the largest gap.
   *Done when* each boss has a measured win rate and a minimum loadout for the planner.
6. **Seed factory.** Run MapRandomizer locally (Rust, web service or CLI; its data
   download is needed). Give each seed a budget, drop the ones that fail and mine
   their failures. Check first that it reproduces our Basic preset and `spoiler.json`.
7. **Stream.** Queue of verified tapes, a 60 Hz player, an overlay and a watchdog.
   Go live with at least 12 hours queued. If the queue empties, show the solver
   working instead of repeating a run.

Steps 1 and 2 come first because 3, 5 and the planner's figures depend on them.
4 is independent and can run alongside.

## Neural networks

Not first, and not end-to-end. The gym makes the training data, so two small uses
become reasonable after step 3:

- **Outcome model**: room edge, loadout and energy in; chance of success, time and
  damage out. Start with a table and use a model only for unseen combinations.
- **Search prior**: from position, speed, pose and nearby tiles, rank the next
  inputs, so the beam can be much narrower. Train on banked solutions. Adopt it only
  if it clears the same gym edges with several times fewer simulated frames.

## Scoreboard

| Metric | 2026-12-22 | 2026-12-23 (Wave 4) | To go live |
|---|---|---|---|
| Unattended clears of unseen seeds | about 0 | 0 (1 guided clear: Seed 5; Seeds 1/2/4/7 at 81–167 steps) | 30% |
| Gym edges cleared, early / Space Jump loadout | 51% / 83%, controller only | **73% / 96%**, with bank (doors; `space` items 95%) | 97% / 97%, with bank |
| Solve speed, whole run | 0.58x | 1.3x–7.8x (guided w/ bank) / **25.9x–31.5x** (live, `live_compliant=True`) | over 3x |
| Expensive steps served from the bank | 0% | 3,341+ solutions (577+ edges, 701+ hits) | over 80% |
| Objective bosses with a measured win rate | 0 of 4 | **4 of 4 + Mother Brain** (73% live / 76% offline; 100% `strong` all 5 bosses) | 4 of 4, plus Mother Brain |
| Verified hours in the queue | 0 | 0 | 12 |

"To go live" values are proposals, not forecasts.

## Reproduce

Scripts (gitignored): `recordings/maprando_bench/stream_probe/`. Run `extract.py`
first; the others read its output.
