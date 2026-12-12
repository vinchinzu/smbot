# PRKD Sub-Human World Record Milestone Plan (`< 40:15.00`)

Goal: Drive our Clean power-on **PRKD** speedrun (`0` state loads, `0` RAM writes, `0` deaths, `0` detours, vanilla ROM, ≥2 natural RNG seeds) from **PRKD v3 (`53:19.15`)** below the human Any% world record (**`40:22`**, ShinyZeni) — targeting **`< 40:15.00` Ceres→Ship (`< 144,900f` @ 60fps)** so it beats WR cleanly on both 60.000fps and 60.0988fps NTSC clocks.

Verified results live in [STATUS.md](../STATUS.md). Working board: [plan.md](../plan.md). Room comparison baseline: [PRKD_V2_ROOM_COMPARE.md](PRKD_V2_ROOM_COMPARE.md) / [PRKD_V2_ROOM_COMPARE.csv](PRKD_V2_ROOM_COMPARE.csv).

---

## 1. Baseline, Target & Gap Breakdown

| Benchmark | Frames (60fps) | Time | Notes |
|---|---:|---:|---|
| **PRKD v3 (audited baseline)** | `191,949f` | **`53:19.15`** | `213,908f` power-on→credits, `detour_rows=[192]` |
| **Already-banked v4 wins (not yet chained)** | `~−2,250f` | `~52:41` | Ceres `−449f`, Parlor/Climb/Pit `−274f`, `combat/bomb_torizo.py` `−636f`, Rising Tide probe `−963f` |
| **WR #2 e2e reference (`dbDYK6db_uo`)** | `146,585f` | **`40:43.08`** | ShinyZeni `40:36.63` LiveSplit across 202 rooms |
| **Human Any% WR #1 (ShinyZeni)** | `~145,320f` | **`40:22`** | Speedrun.com |
| **Final Target (PRKD v7)** | **`< 144,900f`** | **`< 40:15.00`** | Strict 0-detour proof on Seed A + Seed B |
| **Total cut needed from PRKD v3** | **`−47,050f`** | **`−13:04`** | `−45,364f` to WR #2 e2e + `−1,686f` margin |

### Exact PRKD v3 Gap vs WR #2 (`+45,364f` net)

| Segment | Rooms | PRKD v3 | WR #2 (e2e) | Gap vs WR #2 | Share |
|---|---:|---:|---:|---:|---:|
| `s01_bombs` | 27 | `21,056f` | `18,805f` | `+2,251f` (+37.5s) | 5.0% |
| `s02_alpha_pb` | 17 | `14,199f` | `12,141f` | `+2,058f` (+34.3s) | 4.5% |
| `s03_gravity` | 19 | `22,549f` | `17,760f` | `+4,789f` (+79.8s) | 10.6% |
| `s04_wave` | 41 | `28,963f` | `21,029f` | `+7,934f` (+132.2s) | 17.5% |
| `s05_ridley` | 17 | `16,708f` | `11,440f` | `+5,268f` (+87.8s) | 11.6% |
| `s06_kraid_varia` | 22 | `25,957f` | `16,698f` | `+9,259f` (+154.3s) | 20.4% |
| `s07_draygon` | 20 | `16,678f` | `11,886f` | `+4,792f` (+79.9s) | 10.6% |
| `s08_g4` | 20 | `16,053f` | `11,654f` | `+4,399f` (+73.3s) | 9.7% |
| `s09_big_boy` | 8 | `6,242f` | `4,981f` | `+1,261f` (+21.0s) | 2.8% |
| `s10_ship` | 11 | `23,544f` | `20,191f` | `+3,353f` (+55.9s) | 7.4% |

- **Tier 1 — Bosses & Combat (8 rooms, `+10,893f` / 24%):** R122 Ridley (`+2,686f`), R53 Phantoon (`+2,618f`), R195 Mother Brain (`+1,251f`), R119 Metal Pirates (`+1,154f`), R163 Draygon (`+991f`), R158 Botwoon (`+957f`), R27 Bomb Torizo (`+817f`, already `~2,310f` in v4), R142 Kraid (`+419f`).
- **Tier 2 — Detours & Resource Farms (7 rooms, `+7,208f` / 16%):** R140 Baby Kraid (`+1,376f`), R172 Mt. Everest farm (`+1,173f`), R178 Landing Site Gunship (`+1,138f`), R191 Big Boy (`+1,054f`) + R192 Seaweed Recharge detour (`+843f`), R100 Bat Cave (`+814f`), R123 LN Farming (`+713f`), R52 WS Basement stock (`+469f`).
- **Tier 3 — Movement Long Tail (187 rooms, `+27,263f` net / 60%):** 131 rooms lose ≥50f, 74 lose ≥150f, 46 lose ≥300f; 25 rooms already beat WR #2 (`−1,768f`).

**Two structural levers:**
1. **174 / 202 directed PRKD room edges already exist in our local TAS atlas** (`recordings/review/zebes_tas_map/traces.json`: Sniq Any% `145/202` + Sniq 100% `164/202`, union `174/202`, plus Sniq Low%, Saturn RBO, Total 13% in `tas/ref/`). We automate movement optimization in batch and harvest **TAS surplus** over human movement to cushion RNG bosses.
2. **Eliminate the 5-hour sync tax:** `build_v3.py` took `302.6 min` pre-fastcore because every call spawns a fresh `multiprocessing.Pool(spawn)`, has no leg cache, only `beam.py` uses `StateSlots`, and the APU (SPC700 + DSP) takes ~45% of every emulated frame in `fastcore`.

---

## 2. Parallel Operating Architecture (No Serial Grinding or Sync Stalls)

1. **10 Decoupled Segment Contracts (`s01_bombs` … `s10_ship`):** Freeze explicit boundary contracts `(entry_state, min_E, min_M, min_S, min_PB, items)` at each split. Lanes optimize segments in parallel against frozen train row states.
2. **Multi-Offset Robustness Gate:** Every promoted skill must pass against `vN_row_NNN_entry.state` across entry offsets `{+0, +3, +7, +13f}` (and `±HP` / `±ammo` for combat/damage rooms) so joins survive upstream changes.
3. **Leg-Cached Incremental Train Builder (`v4 → v5 → v6 → v7`):** Cache solved legs by `(entry_state_sha256, skill_fingerprint)` and run builds from a frozen snapshot (`PYTHONPATH=<frozen>`). Re-stitching only re-solves rows whose entry changed (minutes instead of hours).
4. **Automated Room Factory:** Batch-sweep all 174 TAS-matched edges with upgraded `tas_follow` v2 + `beam` v2 + multi-offset gate, reserving agent time for engine upgrades, bosses, and the ~30 hard bespoke rooms.

---

## 3. Model Allocation (Neon vs Claude Opus vs Codex)

| Model | Role | Owned Workstreams |
|---|---|---|
| **Gemini 4 Neon (High)** | Search Engine Architect, Systems Multiplier & Integrator | • `retro_harness/fastcore` v2: SPC700/APU speedup + C++ batched chunk rollout (`fs_expand_batch`) + persistent worker pool.<br>• `routes/skills/beam.py` & `tas_follow.py` v2: adaptive `chunk=1/3`, macro-chord library (L-pump alternation, mockball, short-charge, moonfall), door-exit kinematics scoring (`DoorKinematics`), 1-frame local trajectory polisher.<br>• Batch Room Factory architecture, 10 segment HP/ammo contracts, train triage. |
| **Claude Opus** | Boss AI & Bespoke Physics/Tech Specialist | • **4 Major Bosses (parallel, disjoint files):** `combat/phantoon.py` (R53), `combat/ridley.py` (R122), `combat/mother_brain.py` (R195), `combat/draygon.py` (R163, 3-spark + high-HP/Blue-Suit exit).<br>• **Minibosses & Combat:** `combat/botwoon.py` (R158), `combat/metal_pirates.py` (R119), `combat/kraid.py` (R142), `combat/bomb_torizo.py` polish.<br>• **Hard Tech Rooms:** No-SJ Big Boy Baby Skip (R191–192), Rising Tide (R94), Escape 3–4 (R198–199), Colosseum Return (R165), Lava Dive (R110), Kronic Boost (R109), Pillar Room (R114), Baby Kraid (R140). |
| **Codex** | Factory Operator, Plumbing, Wiring & Verification | • Port `StateSlots` + persistent pool to `tas_follow`, `phantoon`, `ridley`, `kraid`, `sweep_drops`, `clear_room`.<br>• Multi-offset envelope harness, leg-cached `build_v4.py`, 174-edge TAS slice auto-exporter, `PRKD_V{N}_ROOM_COMPARE` generator.<br>• Run Room Factory batches across `s01–s10`, wire winning skills into `routes/rooms/` and `prkd_v{4..7}.json` (starting with v4 opening/Pit/Bomb Torizo/Rising Tide).<br>• Power-on proofs, independent vanilla ROM audits, Seed A + B checks, KPDR ROM evals, splitting >2k LOC files. |

---

## 4. Milestones

### M0 — Search & Sync Engine v2 (Parallel with M1)
- **Neon:** `fastcore` v2 (APU optimization + C++ batch step + persistent worker pool), `beam.py` v2 (macro-chords, adaptive chunking, door-kinematics scoring), `tas_follow.py` v2 (`StateSlots` + auto-loadout TAS matcher).
- **Codex:** Port `StateSlots` + persistent pool to remaining solvers; build multi-offset robustness harness, leg-cached builder, and 174-edge TAS slice exporter.
- **Gate:** `beam_eval` ≥2× faster than current fastcore (≥5× vs stock); full PRKD rebuild ≤25 min; incremental leg-cached rebuild ≤3 min; `fastcore verify` 100% bit-exact.

### M1 — PRKD v4: Ready Wins + Kill Detours + Boss Pass 1 (`< 49:00`, cut `~15,500f`)
- **Codex:** Wire Ceres + Pit multi-entry (`x=39`/`x=59`) + Morph/CZ + Bomb Torizo (`−636f`) + Rising Tide (`−963f`) into `prkd_v4.json`.
- **Opus (parallel lanes):**
  - No-SJ Big Boy Baby Skip (`R191–192`, `−1,850f`, removes Recharge detour).
  - Phantoon Pass 1 (`R53 ≤ 4,600f`, `−1,870f`).
  - Ridley Pass 1 (`R122 ≤ 4,800f`, `−1,750f`).
  - Draygon high-HP 3-spark (`R163`, `−600f`, `E≥200`) unlocking Everest direct climb (`R172`, `−1,000f`).
  - Escape 3–4 (`R198–199`, `−900f`), Baby Kraid (`R140`, `−1,100f`), Colosseum Return (`R165`, `−900f`), Metal Pirates (`R119`, `−950f`), Botwoon (`R158`, `−650f`), Hi-Jump Return (`R82`, `−800f`).
- **Gate:** Audited power-on PRKD v4 **`< 49:00`** (`< 176,400f`), **`detour_rows=[]`**.

### M2 — PRKD v5: Batch Room Factory Wave (`< 44:00`, cut `~18,000f`)
- **Neon:** Tune Factory auto-heuristics (pickup guards, damage budgets, `watch` templates) on failure clusters.
- **Codex:** Sweep all 174 TAS-matched edges in parallel across `s01–s10`, auto-promoting rooms beating v4 that pass `{+0,+3,+7,+13f}`.
- **Opus:** Eliminate remaining resource farms (`R178` Gunship `−1,138f`, `R100` Bat Cave `−750f`, `R123` LN Farming `−650f`, `R52` WS Basement `−400f`).
- **Gate:** Audited power-on PRKD v5 **`< 44:00`** (`< 158,400f`) on Seed A + Seed B; ≥85% of movement rooms within `+40f` of WR #2.

### M3 — PRKD v6: Boss Mastery + Bespoke Non-TAS Rooms (`< 41:15`, cut `~9,900f`)
- **Opus (4 parallel boss lanes):** Phantoon `≤3,850f`, Ridley `≤3,850f`, Mother Brain `≤14,650f`, Draygon `≤2,950f`, Botwoon `≤1,080f`, Kraid `≤1,395f`, Bomb Torizo `≤2,130f`, Metal Pirates `≤915f`.
- **Opus + Codex:** Close the 28 non-TAS-matched / loadout-mismatched bespoke rooms.
- **Neon:** Build **2-Room Door-Momentum Coupler** and **1-Frame Local Trajectory Polisher** (windowed `chunk=1` re-search).
- **Gate:** Audited power-on PRKD v6 **`< 41:15`** (`< 148,500f`); every boss within `+100f` of WR #2.

### M4 — PRKD v7: Sub-WR Push & Final Proof (`< 40:15.00`, cut `~3,600f+`)
- **Neon + Codex:** Batch-run 1-frame local polisher + 2-room coupler over the top 80 rooms to harvest `2,000–4,000f` TAS surplus over human WR.
- **Codex:** Power-on proof + independent zero-harness vanilla ROM audit on **Seed A and Seed B** (both `< 40:22`, target `< 40:15`), KPDR ROM evals, split >2k LOC files, render final sidebar + WR #2 race MP4, update `STATUS.md`.
- **Gate:** Two independent RNG seeds audited from power-on **`< 40:15.00`** (`< 144,900f`), `0L/0W/0D`, `0` detours.

---

## 5. Progress & Handoff (2026-12-08)

### M0 Core — DONE & VERIFIED
- **`fastcore` v2 (PGO built & verified):** `retro_harness/fastcore/{idle_loop.patch,fastsnes.cpp,__init__.py,__main__.py}`
  - Exact SPC700 timer-wait loop fast-forward (`SMP::enter()`, 2.3M passes skipped over 5,000 verified frames), C++ `fs_step_mask` / `fs_step_read_u16` / `fs_rollout_u16`, and opt-in `skip_dsp` for action-returning searches.
  - Exact full-state mode (`skip_dsp=0`): **`1,738 fps`** (`575 us/frame`, 2.36× stock; `5/5` `verify` bit-exact, `5/5` `test_search_env.py -m rom` PASS).
  - Search `skip_dsp=1` mode: **`2,894 fps`** (`345 us/frame`, 3.87× stock, restore `65 us`; `5/5` `verify --skip-dsp` bit-exact on all non-SND blocks).
- **Persistent worker pool:** `retro_harness/fastcore/pool.py` + `snes/super_metroid/dev/common.py` (`SearchEnvFactory`, `skip_dsp` wiring). *(Important: commit `retro_harness/fastcore/pool.py` together with `beam.py` / `tas_follow.py`.)*
- **Search Engine v2:**
  - `routes/skills/beam.py` (1,169 LOC): persistent pool, `skip_dsp`, `fs_step_read_u16`, `StateSlots` extended to `sweep_drops` & `clear_room`, `with_pumps`, `play_door_leg(exit_bonus=...)`, verified exact on `beam_eval.py` (`247f` / `221f`).
  - `routes/skills/tas_follow.py` (655 LOC): zero-copy `wram` view, `StateSlots`, persistent pool, `skip_dsp`, `chord_cycle` support, plus waypoint hit deduplication and `limit=32` seed materialization cap (~5–8× faster multi-step `Replay+Follow`).
  - `routes/skills/polish.py` (227 LOC): 1-frame local trajectory polisher (`polish_room_tape`); Stage-1 L-pump pass shaved `−54f` across 8/10 sampled PRKD v3 rooms (`R47–R68`).
- **M0 Tooling (Codex):** `scripts/tools/prkd_envelope.py`, `scripts/tools/prkd_tas_export.py` (202 rows indexed; top-30 slices exported to `tas/slices/prkd_auto/`), `scripts/tools/prkd_room_factory.py`, and leg-cached `recordings/speed_benchmarks/prkd_v4/build_v4.py`.
- **Gates:** `compileall` PASS, harness core `512/512` PASS, beam/gravity/tas unit tests `28/28` PASS, ROM `test_search_env.py` `5/5` PASS.

### M1 Lane Snapshot (see `docs/plan.md` for full lane notes)
- **Kept:** R24–R29 Climb/Parlor/Flyway/Bomb Torizo/Flyway/Parlor (`5,209f` chained in `build_v4.py`, `−1,109f` vs v3, `−106f` ahead of WR #2; R24 `761f` `gap=0.0`, R25 `705f` exact TAS, R26 `437f`, all wired in `prkd_v4.json`), R94 Rising Tide (`766–793f` vs `1,833f`, wired in `prkd_v4.json`), R122 Ridley (`5,352–5,365f` vs `6,550f`), R123–R127 post-Ridley (`−362f` chained), R34 stocked Early Supers entry (`−132f`), R197 factory (`274–291f` vs `347f`).
- **Open / Next:** Post-Ridley lane (active in separate Claude session), Phantoon rage-fix follow-up (`lanes/opus_l3_phantoon_pass1.patch`, ammo-bound `M9 S1`), Big Boy Baby Skip (`R191–192`: search lead + wait spot at `x≈582` with 2-tap short charge over `x=309` step), R15 Pit from `x=59`, and running ≤2 concurrent lanes at a time so box load stays healthy.

