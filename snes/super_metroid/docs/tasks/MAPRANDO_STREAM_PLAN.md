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

### Waves 5–16 progress (2026-12-25 – 2026-12-26)

All three unattended full-seed milestones (**M1 Dev 1–5**, **M2 Check 6–10**, **M3 Fresh Unseen 11–20**) passed above 0% with **5 independently verified Clean power-on clears** (`verify_poweron.py --require-clear`, `0` state loads, `0` RAM writes, `0` opposing dpad):

- **Verified Power-On Clears (5 total):**
  1. **M1 #1 — Dev Seed 5** (`seed5_b4_m1/run.npz`): single-shot unattended, `283,276f`, `318/318` boundaries, `307/317` steps ok, `75` rooms, `24` items, `6` bosses, `3.56x` RT.
  2. **M1 #2 — Dev Seed 1** (`seed1_b8_m1/run_m1.npz`): `624,268f`, `852/852` boundaries, `790/851` steps ok, `140` rooms, `48` items, `7` bosses, `2.42x` RT, `1:18` escape left.
  3. **M1 #3 — Dev Seed 4** (`seed4_w15_m1/run.npz`): **single-shot unattended in 29m38s without Space Jump**, `346,435f`, `458/458` boundaries, `437/457` steps ok (`95.6%`), `113` rooms, `38` items (`0` SpaceJump), `6` bosses, `3.91x` RT, `1:33` left, only `2` backtracks.
  4. **M2 #1 — Check Seed 7** (`seed7_b10_m2/run_m2_w16.npz`): `1,134,465f`, `1,775/1,775` boundaries, `1,636/1,774` steps ok, `177` rooms, `63` items, **all 10/10 Zebes bosses**, `2.54x` RT, `0:02` escape left.
  5. **M3 #1 — Fresh Unseen Seed 17** (`seed17_b13_m3/run_m3.npz`): `443,270f`, `597/597` boundaries, `555/596` steps ok, `111` rooms, `30` items, `8` bosses, `2.09x` RT, `0:53` escape left.
- **Strictly Zero-Exposure Blind Holdouts (single-shot 50m, 0 resumes, 0 inspection):**
  - **M4 (`seed_21..25`, Wave 14):** `0/5` (`32` rooms, `12` items, `0` bosses).
  - **M5 (`seed_26..30`, Wave 15):** `0/5` (**`92` rooms (+2.9x), `33` items (+2.75x), `3` bosses**; `seed_28` `51r/19i/2 bosses`, `seed_29` alive full 50m). Re-running `seed_28` on Wave 16 (`seed28_w16_single`, after `0xB283` Golden Torizo `n1->n2` safety fix) jumped to **`136` rooms, `69` items, `666/685` ok (`97.2%`), `4.49x` RT, `4` bosses** in one 50m shot.
  - **M6 (`seed_31..33`, Wave 16):** `0/3` (`50` rooms, `20` items; `seed_31` `1,044/1,076` ok `97.0%`, `36` rooms, `12` items, alive full 50m).
- **Room Gym (`wave15_all4_bank.jsonl` vs pre-swarm baseline, `3,440` shared):** **`+251` fixed, `0` broken** (`+110` fixed / `0` broken vs Wave 7): `space` **`99.5%`** (**`178/178 = 100%`** space items), `early` **`86.6%`**, `morph` **`82.8%`**, `start` **`87.8%`**.
- **Planner, Logic, Nav & Combat Hardening Landed:**
  - `logic.py` / `spoiler_guide.py` / `world.py` / `runner.py` / `tape.py`: 10–15x fast reachability, full cross-room `leaveWithRunway -> comeInRunning` threading, Metroid Rooms 1–4 vanilla gray-lock unlocks, `Maridia Tube` auto-`break_tube` + post-flag return safety, return-leg reliable farm replenishment (`25/25 = 100%` offline clears across `seed_1..25`), bomb-less last-PB 0-PB escape guard, `Golden Torizo (0xB283)` `n1->n2` post-fight node & return safety, critical-energy Ship refill priority over enemy farming, passive item pickup recording on non-`intra_item` steps, blue-door Metroid room-clear trigger, and clean `--resume` boss/Metroid ban reset.
  - `reactive_nav.py` / `skills.py`: exact NTSC single-wall + stepped-shaft wall-jump climber, un-gated non-SpaceJump mid-air morph (`elev_tunnel_ty`), L-shaped non-target door blocking (`0` `wrong_door` in Parlor), quicksand-exit sink guard, ROM `$A0`/`$B4` enemy drop/vulnerability decoding + pipe-spawner `farm_kill` (`6/6` real farm rooms `<= 2.2s`), and `RouteTape` snapshot-frame consistency fix.
  - `combat/*` / `combat_adapter.py`: hardened all 10 bosses + kill rooms + Gunship boarding (incl. `Spore Spawn 0x9DC7 n2` Map Rando open bottom-door pit, `Metroid Room 1 0xDAE1` clear, `Draygon`, `Ridley`, `Golden Torizo`, and no-Plasma `Mother Brain`).
- **Verification Gates (`0` RAM writes in Clean paths, `compileall` PASS):** `535+` non-ROM unit tests passed (`0` failed); **all 9 `-m rom` test files `90/90` non-xfail passed (`11` census xfails, `0` failed)** (`test_maprando_combat.py` `19/19`, `test_maprando_room_combos.py` `26/26`, `test_maprando_runner.py` `4/4`).

### Review of the numbers and the approach (2026-12-26)

Read this before quoting anything from Waves 5-17.

**What the old figures left out.** A rewind truncates the tape, the step log and the world
graph, so speed and "% ok" described only the branch that survived.

- True speed (game time kept / wall time) of W17 blind runs: seed 28 2.65x, seed 31 2.18x,
  seed 33 0.40x, seed 26 0.34x, seed 29 0.17x. The step log said 2.4x-28x.
- Two of the seven clears are one process from power-on: seeds 4 (3.24x) and 5 (2.69x).
  Seeds 1, 2, 7, 17 and 18 were resumed across code changes.
- Blind holdouts are 0/13. The "+97% rooms" came almost entirely from seeds 28 and 31; the median hardly moved.
  Seeds 21-33 had been run in earlier waves and could replay their own bank rows, so they
  are no longer unseen. The next blind figure needs new seeds.
- Gym pass rate does not predict runs: 201 of 229 real failures (88%) were on edges the gym
  marks as cleared. It enters by doors, with good energy and blue doors.

**What was changed.**

- `maprando/ledger.py`: a log that rewinds cannot touch, provenance inside the tape
  (`single_shot` in `verify_poweron.py`), and the entry state of every failed edge.
- Search budget per problem: 15 s, 60 s, then the step cap. 97.5% of 11,193 successful steps
  take under 15 s, while failures ran to the cap and took 73% of the wall time. Edges cut
  short are reopened before a rewind; with nothing left, the cap doubles instead of the run ending.
- Tape and progress writes are limited to about 4% of the time each. Every step rewrote
  everything: 5.7 s a save at step 1,444. A killed process can lose the last couple of
  minutes of a long run; the file on disk is always a complete older tape.
- Tools: `bench --record-dir`, `bench --report`, `gym cases`, `--holdout` (see `AGENTS.md`).

**What it did.** Seeds 3 6 9 11 14 15 16 20, power-on, 20 min, 4 jobs each, same bank snapshot, one run per side:

| | Old | New |
|---|---:|---:|
| Rooms / items / bosses at the end | 116 / 54 / 1 | 114 / 55 / 0 |
| Steps attempted | 1,175 | 1,682 |
| Game time kept | 101 min | 146 min |

More work per hour, no more progress. The runs stop at the same moves whatever the budget,
so **movement skill is the limit, not search time**. Of the failed search time, 61% goes to
moves that end on a higher screen. `gym cases` at the bank tier clears 10 of the 102
recorded failures; 54 of the rest stall and 20 abort on damage.

Seeds 23, 24, 27, 30 and 32 (totals only, 10 min cap): the old code quits four of them after
3 min; the new code uses the whole budget on all five, but those four got no further.

The 102 recorded failures are in `recordings/maprando_bench/walls_2026-12-26/`. Replay them with
`gym cases` to measure a movement fix in about a minute.

### Wave 17 progress (2026-12-26)

Raised independently verified power-on clears from **5 → 7 (`4,671,883f` / ~21.6 h)** (`M1 Dev 4/5 = 80%`, `M2 Check 1/5 = 20%`, `M3 Unseen 2/10 = 20%`), jumped Room Gym `early`/`start`/`morph` by `+2.9..4.5%` (`+91` fixed / `0` broken vs Wave 15), and doubled zero-exposure blind holdout progression across `seed_21..33`:

- **+2 Independently Verified Power-On Clears (`verify_poweron.py --require-clear`, `0` loads/writes/opposing dpad):**
  6. **M3 #2 — Fresh Unseen Seed 18** (`seed18_w15_m3/run_w17.npz`): `786,680f`, `982/982` boundaries, `924/981` steps ok, `114` rooms, `45` items, `7` bosses (`golden_torizo, kraid, phantoon, ridley, crocomire, draygon, mother_brain`), `3.66x` RT, `1:18` escape left, `tape_sha256=4efd5dc76b93e398...`.
  7. **M1 #4 — Dev Seed 2** (`seed2_w15_m1/run_w17_c2.npz`): `1,053,489f`, `1,445/1,445` boundaries, `1,397/1,444` steps ok, `194` rooms, `75` items, **all 10/10 Zebes bosses**, `2.57x` RT, `2:19` escape left, `tape_sha256=44de5949c100d8d4...`.
- **Zero-Exposure Blind Holdouts (`seed_21..33`, single-shot 50m, 0 resumes, 0 inspection):** `0/13` credits within 50m, **`174r/65i/3b` → `342r (+97%) / 144i (+122%) / 10b (+3.3×)`** — `seed_28` hit **`137r/64i/4b` (`96.9%` ok)** and `seed_31` jumped `36r/12i/0b` → **`109r/46i/5b` (`95.7%` ok)**, both alive at the 50m cap; `seed_25` jumped `6r/2i` → `17r/6i` (alive full 50m); `seed_33` jumped `12r/8i` → `23r/10i`.
- **Key Wave 17 Fixes (`combat_adapter.py`, `spore_spawn.py`, `reactive_nav.py`, `runner.py`, `skills.py`, `spoiler_guide.py`, `world.py`):**
  - `0xDAE1` Metroid Room 1 live-RNG acid escape (`"room_clear_acid_escape"` running Spin/Space Jump out of acid), diagonal aim angle gating, and wide-room horizontal Ice focus (`0/12 → 12/12` on Seed 18's `0xDAE1` state at `E=198`, exiting at `E=276..426`).
  - `0x9DC7` Spore Spawn first-visit open-hatch door-settle `RIGHT+B+A` preservation + sealed top-door `n1` (`y < 480`) exclusion in `spoiler_guide.py`, `world.py`, and `runner.py` (unblocked Spore Spawn first-try on both Seed 2 and Seed 13).
  - `0xDCB1` Big Boy Room high-HP `max_frames=3600` (`skills.py`); `_run_boss_step` passive Chozo orb item pickup recording + movement-ban reset (`runner.py`); `reactive_nav.py` non-SJ shaft climbing (`feet_cleared_ledge`, rising-only `trail_tx`/`old_wall_capped` overhang clearance, `facing_away_bl` narrow-ledge spin launch, wall-pinned `by+1` crumble-step hop, leading-hitbox `lead_bx_s` acid-lip backup, and elevated 1-tile morph tunnel alignment).
- **Wave 17b Room Gym (`wave17b_all4_bank.jsonl`, `3,462` attempts):** **`+91` fixed, `0` broken** vs Wave 15 (`+342` fixed, `0` broken vs pre-swarm baseline) — `space` **`99.59%`** (`178/178 = 100%` items), `early` **`91.1%`**, `start` **`90.7%`**, `morph` **`87.1%`** (`Big Pink` `58 → 27`).
- **Verification Gates (`CLEAN_RAM_AUDIT_OK`, `compileall` PASS):** Harness **`533` passed**, Map Rando non-ROM **`528` passed**, all 8 Map Rando `-m rom` files + `test_search_env.py -m rom` **`100` passed / `11` census xfails / `0` failed**.
- **Remaining Work to Reach 15–30% Single-Shot Blind Clear Rate & Live Stream:**
  1. Close remaining `start`/`morph` Sphere-1 walls (`Big Pink`, `Parlor`, `Climb`, `Aqueduct`, `Single Chamber`, `Kronic Boost`, `West Ocean` + overnight bank pre-solve) and trim mid-run search latency so deep blind single-shots (`seed_28`, `seed_31`) clear within 50–90m; fix `Climb n4->n3` for Seed 13.
  2. Build Phase 4 local Rust MapRandomizer seed factory + Phase 7 verified-tape 60 Hz stream queue (12+ hours buffered — 7 verified clears already total ~21.6 h).

### Waves 18–22 & M7–M9 Local Blind Holdouts (2026-12-26 – 2026-12-27)

Built the local Rust `MapRandomizer v123b` seed factory (`maprando/seed_factory.py`, minting `seed_34..53` with `seed_49..53` strictly untouched for M10), attacked the recorded failure frontier directly (`walls_2026-12-26`, M7, M8), aligned `logic.py`/`spoiler_guide.py` with Rust `MapRandomizer` Basic v123, and landed our **first two 100%-blind single-shot power-on clears (`seed_36` & `seed_44`)** under the strict ledger/provenance accounting introduced above (all speeds below are **true realtime = game time kept / wall time**; `holdout: true`, `seen_rows: 0`, zero spoiler reads):

- **+2 Independently Verified 100%-Blind Single-Shot Power-On Clears (`verify_poweron.py --require-clear`, `single_shot: true`, `segments: 1`, `holdout: true`, `seen_rows: 0`, `0` loads/writes/opposing dpad):**
  8. **M7 Blind Clear — `seed_36`** (`blind_m7_s34_38_w20/seed_36/run.npz`): **`28.9m`** wall (`1,735.9s`) for **`123.3m`** game (`443,783f`, `612/612` matched bounds, `code: 68dc32f / 1deb26d690ff0e5c`) = **`4.26x` true RT**, `611/614` steps, only **`1` backtrack**, **`114` rooms / `36` items / `6` bosses** (`phantoon, crocomire, draygon, ridley, kraid, mother_brain`), `1:35` escape left, final HP `765/799`, `tape_sha256=36e298fc0f87f747...`, `rom_sha256=a0daae7d5e261843...`.
  9. **M9 Blind Clear — `seed_44`** (`blind_m9_s44_48_w22/seed_44/run.npz`): **`22.9m`** wall (`1,375.7s`) for **`166.5m`** game (`599,236f`, `876/876` matched bounds, `code: 68dc32f / a46081cac4b3722a`) = **`7.26x` true RT**, `875/925` steps, `11` backtracks, **`0` `step_time_cap` failures**, **`105` rooms / `37` items / `7` bosses** (`kraid, phantoon, crocomire, draygon, ridley, bomb_torizo, mother_brain`), `1:53` escape left, final HP `599/599`, `tape_sha256=cf5fcb38cfc469da...`, `rom_sha256=c08580311b632ce5...`.
  - **Side-by-side full-run showcase (1080p60 H.264 + stereo AAC, `2h 46m 32s`, `599,536f`, power-on → Credits, bit-exact `RetroEmulator` WRAM parity):** `recordings/maprando_bench/blind_side_by_side_seed36_seed44_full.mp4` (`seed_36` clears at `2:03:16` / `37%` and holds while `seed_44` clears at `2:46:27` / `38%`; live boss timestamps, major-upgrade grid, and outer scrolling SNES input rolls).
- **Honest 8-Seed 20m Power-On Dev Bench (`seeds 3,6,9,11,14,15,16,20`, `swarm_8seed_w19`, `8/8` single-shot, `holdout=False`, frozen `14,402`-row bank):**
  - Baseline Old (`116r / 54i / 1b`, `1,175` steps, `101m` kept) & New (`114r / 55i / 0b`, `1,682` steps, `146m` kept) → **W19 `205r (+80%) / 87i (+58%) / 4b`** (`seed_3 kraid`, `seed_9 spore_spawn`, `seed_11 bomb_torizo`, `seed_20 kraid`), `2,005` steps attempted (`1,300` kept, `95` bt), **`207.7m`** kept (`747,621f`, `1.30x` avg true RT).
- **15-Seed Zero-Exposure Local Blind Holdouts (`M7–M9 = seeds 34–48`, 50m single-shot, `--holdout`, `seen_rows=0`, zero spoiler inspection; `seed_49..53` untouched for M10):**

| Campaign (Wave / Frozen Bank) | Seeds | Verified Clears | Rooms / Items / Bosses (per seed) | Highlights & Defects Surfaced |
|---|---|---:|---|---|
| Prior M4–M6 (W14–17, web seeds) | `21..33` (13) | `0/13` | `342 / 144 / 10` (`26.3 / 11.1 / 0.77`) | `seed_28` `137r/64i/4b` (`2.65x`), `seed_31` `109r/46i/5b` (`2.18x`) |
| **M7** (W20, `15,072`-row snap) | `34..38` (5) | **`1/5 (20%)`** | `255 / 103 / 9` (`51.0 / 20.6 / 1.80`) | **`seed_36` CLEAR** (`28.9m`, `4.26x` RT); `seed_37` `61r/27i/1b` (`1.40x`); median `43r/22i/2b` (`seed_35`) |
| **M8** (W21, `16,037`-row snap) | `39..43` (5) | `0/5` | `199 / 82 / 7` (`39.8 / 16.4 / 1.40`) | `seed_40` `112r/40i/4b` (`3.04x`, GT pit trap); `seed_41` 5,000-step loop & `seed_43` 706s overrun (all fixed in W22) |
| **M9** (W22, `16,843`-row snap) | `44..48` (5) | **`1/5 (20%)`** | **`280 / 119 / 11` (`56.0 / 23.8 / 2.20`)** | **`seed_44` CLEAR** (`22.9m`, **`7.26x` RT**); `seed_45` `109r/47i/3b` (`2.58x`); **`0` 5,000-step loops & `0` deadline overruns** |
| **Combined M7–M9 Blind** | **`34..48` (15)** | **`2/15 (13.3%)`** | **`734 / 304 / 27` (`48.9 / 20.3 / 1.80`)** | **`+86%` rooms, `+83%` items, `+134%` bosses vs M4–M6; 4/15 seeds reached `105+` rooms** |

- **Real Failure Replay Scoreboards (`gym cases`, strictly RO bank copies, `0` broken):**
  - `walls_2026-12-26` (`102` cases, `cases_wave22c_bank_live.jsonl`): **`10 → 81/102`** (**`8.1×` baseline**; `59` controller, `22` bank).
  - `blind_m7_s34_38_w20` (`111` cases, honest `0` `seed_34..43` rows): **`86/111 (77.5%)`** (`49` ctrl, `37` bank).
  - `blind_m8_s39_43_w21` (`76` cases, honest `0` `seed_39..53` rows): **`62/76 (81.6%)`** (`38` ctrl, `24` bank).
- **4-Loadout Room Gym (`wave22c_all4_bank.jsonl`, `3,340` attempts):** **`3,255 / 3,340 (97.46%)`** (`+115` fixed, **`0` broken** vs `wave17b` on `3,330` shared; only `85` failures left across 33 rooms) — `space` **`99.84%`** (`1,213/1,215`, `2` fails, `100%` items), `start` **`97.01%`** (`455/469`, `14` fails), `early` **`96.36%`** (`927/962`, `35` fails), `morph` **`95.10%`** (`660/694`, `34` fails, `+8.0%` vs `wave17b`).
- **Solution Bank (`solutions.sqlite`, post-M9 import):** **`18,013`** rows (**`+3,748` / `+26.3%`** net vs pre-swarm `14,265`), **`254`** distinct rooms (`+3`), **`665`** distinct edges (`+3`), **`13,189`** distinct `(edge, entry)` pairs (`+2,695`), `3,105` `origin='gym'` rows (`+142`), `0` blank origins, **`0` rows from untouched `seed_49..53`**; clean backups at `solutions_backup_20261226_pre_swarm.sqlite` (`14,265` rows) and `solutions_backup_20261227_post_swarm.sqlite` (`18,013` rows).
- **Key Wave 18–22 Engineering Landings (all Clean RAM `0` hits):**
  - **Movement & climbing (`reactive_nav.py`, `pathfind.py`):** Non-SJ single-wall & stepped-shaft wall-jump climber, interior 2-wide scroll doors (`Green Brinstar Main Shaft`, `Pants Room`), breakable grapple blocks (`0xE:0x01/0x02`), mid-air PB over rising Acid / elevated shaft tunnels (`Gauntlet`, `Climb`), Oum pit-floor dodge + `0xD53F` shutter return, Space Jump ceiling-slope/quicksand launches (`Botwoon E-Tank`), and non-SJ Lava/Acid jump-out (`32/32` `test_maprando_nav_climb.py`).
  - **Search, bank & runner (`runner.py`, `solution_bank.py`, `skills.py`):** Multi-hop donor stitching + near-cap locked-door unlock, real-run (`live_mode=False`) 15s bank share + bounded `live_recovery+reactive` retry (`40/76` M8 cases on first 15s step, `max_wall_s=15.51s`), escalated budget cap (`<= 240s` & `<= 35%` remaining budget) + exhaustive failure settlement (eliminated `seed_43` `706s`/`1920s` overruns), budget-aware beam width everywhere, locked-door Super/beam watches, and `already_collected_transit` + 3x zero-progress repeat breaker.
  - **Logic, planner & combat (`logic.py`, `world.py`, `spoiler_guide.py`, `combat_adapter.py`):** Full Rust `MapRandomizer` Basic v123 alignment (`heatFrames * 4.0`, unscaled `simpleHeatFrames`, nerfed Gravity `0.5x`, `_BASIC_NOTABLES`, QoL overrides, `acidFrames`/`lavaFrames`/`metroidFrames` 4x), `Big Boy Room 0xDCB1` drain + `Spore Spawn`/`Bomb Torizo` min HP, phantom-refill cascade suppression, `Cosine Room 0xAB3B` collected-item farm collapse (eliminated `seed_41` 4,942-step loop), `Golden Torizo 0xB283:n4` locked-door item check + separate `boss_is_safe` (eliminated `seed_40` 3x pit trap), position-invariant `entry_node` farm-failure check (eliminated `seed_39`/`seed_42` cross-door farm ping-pongs), and **45/45 (100%)** offline `SpoilerGuide` Credits (`seed_1..25` + blind `seed_34..53`).
- **Final Verification Gates (100% GREEN, `0` failed, `0` broken, `0` RAM writes outside `gym.py`/`skill_index.py`, `compileall` PASS):** Harness core **`533/533`**, full SM offline (`-m "not rom and not ml"`) **`2,073/2,073`** (`+102` new offline tests vs pre-swarm `1,971`), and all 10 `-m rom` test files (sequential, clean CPU) **`101/101` passed (`11` census xfails, `0` failed)** (`test_search_env` `11/11`, `test_maprando_seed_factory` `1/1`, `test_maprando_gym` `2/2`, `test_maprando_plumbing` `2/2`, `test_maprando_reactive_nav` `2/2`, `test_maprando_skills` `1/1`, `test_maprando_skill_census` `33` pass / `11` xfail, `test_maprando_runner` `4/4`, `test_maprando_room_combos` `26/26`, `test_maprando_combat` `19/19`).
- **Next-Wave Priorities (Checkpoint → M9 Frontier → M10 `seed_49..53`):**
  1. **Commit verified Wave 22c checkpoint:** Add `**/super_metroid/refs/MapRandomizer/` to `.gitignore`, review diff, and commit cleanly.
  2. **M9 movement walls (`76` cases in `blind_m9_s44_48_w22/seed_*/run.cases/`):** #1 wall non-SJ **`Red Tower n3/n4->n5/n1`** (`1,769s` / `29.5m`, 90 attempts across `step_time_cap` + `leg_1_walljump_no_hit`), then `Screw Attack Room n1->n2` (`691s`), `Plasma Room n2->n1` (`608s`), `Bowling Alley n3->n4` (`565s`), `Climb Supers n1->n3` (`415s`), `Bubble Mountain n1->n6` (`302s`), `Main Street n5->n7` (`283s`), `Metroid Room 3 n2->n1` (`208s`), `Cathedral n2->n1` (`151s`), plus closing the last `2` `space` Room Gym fails (`Worst Room`).
  3. **Endgame budget & M10 blind check:** Give `seed_40`/`seed_45`-class endgame runs a **90m** single-shot budget (and check `leave_door_with_runway` on short 4–5 tile doors like `0xA7DE n1->0xB37A n2`), then evaluate on strictly untouched **`seed_49..53 --holdout`** at 90m.
  4. **Phase 7 24/7 stream queue:** Wire the verified-tape 60 Hz queue player, overlay, and watchdog (`~26.5 h` already verified across 9 clear tapes, incl. 4 true single-shots).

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

| Metric | 2026-12-22 | 2026-12-23 (Wave 4) | 2026-12-26 (Wave 17) | 2026-12-27 (Wave 22 / M7–M9) | 2026-12-27 (Wave 23 Hard + Red Tower) | To go live |
|---|---|---|---|---|---|---|
| Verified clears (`verify_poweron --require-clear`, `0` loads/writes) | 0 (1 assisted: Seed 5) | 0 (1 guided: Seed 5) | **7 total** (2 single-shot: Seeds 4, 5; 5 resumed: Seeds 1, 2, 7, 17, 18); Blind M4–M6 `0/13` | **9 total** (**4 single-shot**): M1–M3 `7/20` + **Blind M7–M9 `2/15 (13.3%)`** (`seed_36` `4.26x`, `seed_44` `7.26x`) | **10 total** (**5 single-shot**): + **1st Hard v123b clear (`hard_seed_3`, `493,785f`, `39.9m`, `3.44x` true RT, `104r/36i/5b`, `0:01` left, `699/699` HP)**; Basic `seed_49..53` & Hard `seed_11..15` untouched | 15–30% blind 1-shot |
| Offline `SpoilerGuide` full-seed clears | — | 10/10 (Seeds 1–10) | 25/25 (100%, Seeds 1–25) | **45/45 Basic (100%)** | **60/60 (100%: `45/45` Basic + `15/15` Hard v123b)** | 100% |
| Gym edges cleared, `early` / `space` loadout (with bank) | 51% / 83%, ctrl only | 73% / 96% (`space` items 95%) | `91.1%` / `99.59%` (`start` `90.7%`, `morph` `87.1%`) | Basic **`96.36%` / `99.84%`** (`3,255/3,340 = 97.46%` overall) | Basic **`97.19%` / `99.75%`** (**`3,268/3,341 = 97.82%`**, `+13/-0`); **Hard 7-loadout `6,662/7,353 = 90.60%`** (`+377` vs baseline `85.64%`; Hard `space` **`99.52%`** / **100% items**, **Red Tower `114/114 = 100%`**) | 97% / 97%, with bank |
| Real failure replay (RO bank) | — | — | `8/102` ctrl / `10/102` bank (`walls`) | `walls` **`81/102`**; M7 `86/111`, M8 `62/76` | `walls` **`81/102`**; M9 **`40/76`** (**Red Tower `17/17`**, **Bowling Alley `4/4`**, **Main Street `2/2`**, total Red Tower **`23/23`**); Hard Sphere-1 **`18/18 (100%)`** | — |
| Solve speed, whole run (true RT = game kept / wall) | 0.58x | 1.3x–7.8x (guided) / 25.9x–31.5x (live) | `2.69x–3.24x` true (Seeds 5, 4) | **`4.26x` (`seed_36`) & `7.26x` (`seed_44`) true RT** | **`3.44x` true RT on Hard v123b clear (`hard_seed_3`)** | over 3x |
| Bosses & ROM regression gate | 0 of 4 measured | 4 of 4 + MB (73% live / 76% offline) | All 10/10 Zebes bosses proven; `100/100` `-m rom` PASS | `533/533` core + `2,073/2,073` SM offline + `101/101` `-m rom` PASS (`11` xfail) | **Boss Gym `54/60 (90%)`** + Hard boss notables; **`533/533` core + `2,129/2,129` SM offline + `184/184` `-m rom` across all 15 suites PASS (`11` xfail, `0` fail)** | 4 of 4 + MB, 0 ROM fails |
| Verified hours in the queue | 0 | 0 | 0 queued (7 tapes = ~21.6 h) | 0 queued (9 tapes = ~26.5 h) | **0 queued** (**10 verified clear tapes = `6,208,687f` / ~28.7 h**, incl. 5 single-shots + 1st Hard v123b clear) | 12 |

"To go live" values are proposals, not forecasts.

## Reproduce

Scripts (gitignored): `recordings/maprando_bench/stream_probe/`. Run `extract.py`
first; the others read its output.
