# Super Metroid plan

## Map Rando Insane+ v123b · Wave 24 Verified (**All 10 Presets + 15/15 Seeds + 4 Insane+ Skill Modules + 23-Trick Showcase v2 MP4!**) · 2026-12-30

**Verified Milestone Progress (`0` RAM writes outside `gym.py`/`skill_index.py`, `0` opposing D-pad, `compileall` PASS, live `solutions.sqlite` untouched):**
Bumped Map Rando end-to-end across all 10 **MapRandomizer v123b** presets up through **`Insane+`** (`231+9=240` active techs, `432` notables, `13`/`14`-tile short charge, `15`-tile speedball, `1.0x` resource multiplier, `1.03x` escape timer, `1.0` all-5 boss proficiencies, `flash/blue_suit_distance=255`), minted & verified **15/15 local `Insane+` seeds**, built 4 modular Clean-RAM Insane+ solver suites (`insane_movement_solvers.py`, `insane_speed_solvers.py`, `insane_glitch_solvers.py`, `insane_exotic_solvers.py`) wired into `runner.py` via `insane_registry.py`, lifted Insane+ RoomGym by **`+8.8 pp` (`+92` fixed)** and live `seed_1..5` bench pass rate by **`+5.2 pp` (`+8` steps, `+2` items)**, and shipped our **23-trick Insane+ Showcase v2 master MP4** (100% plain-English destination clips replayed clean on stock `stable-retro` snes9x).

- **Preset Parity & Seeds (`roms/maprando_insane_plus/seed_1..15`):** Exact `Insane+.json` parity verified across `logic.py`, `seed_factory.py`, `skill_index.py`, `gym.py`, `bench.py`, `spoiler_guide.py`, `world.py`, `combat_adapter.py`, `runner.py`, and `__main__.py` (incl. active `f_HaveFlashSuit`/`f_HaveBlueSuit` gating and Reverse MB back-door unsealing). **15/15 `Insane+` seeds PASS** ROM boot (`gs=8`, `0x91F8`, `hp=99`) + offline `SpoilerGuide` Credits (`seed_1..10` `dev_insane_plus`; **`roms/maprando_insane_plus/seed_11..15` (`holdout_insane_plus`), `roms/maprando_hard/seed_11..15`, and `roms/maprando/seed_49..53` remain strictly untouched blind holdouts**).
- **4-Module Insane+ Solvers & Registry (`insane_registry.py` → `runner._try_hard_room_solvers`):** All 4 modules auto-discovered cleanly (`insane_glitch`, `insane_exotic`, `insane_speed`, `insane_movement`) with zero RAM writes and `jobs <= 4`; target-aware Insane+ solvers run ahead of Hard fallbacks and recover cleanly after lethal live recovery (`allow_hard_solvers=True`, strictly skipped under `LiveGuardEnv`).
- **Insane+ 3-Loadout Room Gym (`insane_plus_final_4mod_bank.jsonl` vs `insane_plus_baseline_bank.jsonl`, RO `sqlite3.backup()` copy, `--preset "Insane+" --tier bank --readonly-bank --loadouts insane_low,insane_mid,insane_cf --sample 0.25 --jobs 4`):**
  - Jumped **`709/1,004 (70.6%) → 796/1,002 (79.4%)`** (**`+8.8 pp`**, **`+92` fixed** / net `+87` across `1,000` shared edges; wall time `979s → 865s`, **`-114s` faster**): `insane_cf` **`62.8% → 74.1% (+11.3 pp)`**, `insane_low` **`70.2% → 79.8% (+9.5 pp)`**, `insane_mid` **`77.0% → 83.2% (+6.2 pp)`**.
  - Top rooms crushed: `Mt. Everest` `21→0`, `West Ocean` `33→20`, `Etecoon ETank` `7→1`, `Main Street` `12→5`, `Crocomire Speedway` `11→5`, `Parlor & Alcatraz` `5→0`, `Aqueduct` `16→11`, `Crocomire Escape` `8→4`, `Dachora` `3→0`, `Red Brinstar Fireflea` `3→0`, `Climb` `2→0`, `Botwoon ETank` `2→0`, `Red Fish` `3→0`, `Ice Beam Snake` `2→0`, `LN Farming` `2→0`.
- **Insane+ Live Bench Probe (`insane_plus_final_4mod_s1_5.json` vs `insane_plus_baseline_s1_5.json`, `dev_insane_plus` `seed_1..5`, 20 steps, 150s timeout, `--jobs 4 --parallel 2`):**
  - Steps succeeded **`58/73 (79.5%) → 66/78 (84.6%)`** (**`+8` steps**, **`+5.2 pp`**, `-3` failures); items **`11 → 13`** (`Sphere 1` `5/5`, `Sphere 2` **`4/6 → 5/6`**, `Sphere 3` **`2/6 → 3/6`**; `seed_2` `70% → 80%`, `seed_3` `78% → 93%`, `9 → 14` steps, `2 → 4` items).
- **23-Trick Insane+ Clean Showcase v2 (`maprando/showcase.py`, `recordings/insane_showcase/`):**
  - Master v2 MP4 **`insane_plus_20_tricks_showcase.mp4`** (`110 MB`, `1280×896 @ 60/1 fps` H.264 + AAC stereo `32 kHz`, `374.45s`, `23/23` curated plain-English destination clips: `6` movement + `6` speed + `6` glitch + `5` exotic, `0` RAM writes, `0` opposing D-pad, `jargon_warnings=0`, `WHY IT'S IMPOSSIBLE` + `GOAL` HUD & `✓ GOAL REACHED` badge, scrolling input roll, no drawn pad); v1 archived at `insane_plus_showcase_v1.mp4` (`92 MB`).

**Remaining Insane+ Work (Priority Order):**
1. **Close top remaining Insane+ RoomGym & live `seed_1..5` walls:**
   - Top remaining RoomGym rooms: `West Ocean` (20 — Moonfall / Super Block Clip), `Green Pirates Shaft` (12 — Beetom X-Ray Climb / G-Mode PLM overload), `Single Chamber` (11 — G-Mode / heat climbs), `Aqueduct` (11 — G-Mode PLM overload / suitless), `Fish Tank` (9 — underwater UWJ / climb), `Green Brinstar Main Shaft` (6), `Crocomire Speedway` (5 — G-Mode/suitless), `Double Chamber` (5), `Main Street` (5), `Big Pink` (5).
   - Live `seed_1..5` walls: `Landing Site n4/n5→n1` SpeedBooster horizontal/midair shinespark into Gauntlet without Space Jump (`seed_4`), `Colosseum n2→n1` lock-color-aware traversal (`seed_1`), `Landing Site n1/n2→n3` (`seed_2`).
2. **Full single-shot power-on Insane+ clears:** Run 40–60m power-on campaigns on `dev_insane_plus` `seed_1..5`, close mid/endgame Insane+ boss & `1.03x` tight escape walls, then evaluate strictly untouched blind `holdout_insane_plus` (`roms/maprando_insane_plus/seed_11..15 --preset "Insane+" --holdout`).

## Map Rando Hard v123b & Red Tower · Wave 23 Verified (**10 total clears — 5 single-shot, incl. 1st Hard v123b Clear!**) · 2026-12-27

**Verified Milestone Progress (`verify_poweron.py --require-clear`, `0` state loads, `0` RAM writes, `0` opposing dpad):**
Bumped Map Rando end-to-end to **MapRandomizer v123b Hard** (`61+9=70` techs, `38` notables, `1.75x` resource multiplier, `20`/`24`-tile short charge, `35`-tile speedball, `1.6x` escape timer, `0.3–0.5` boss proficiencies), built 4 modular Clean-RAM Hard/Red-Tower solver suites (`red_tower.py`, `hard_climb_solvers.py`, `hard_speed_solvers.py`, `hard_glitch_solvers.py`) + upgraded `combat_adapter.py` behind the single `runner.navigate_in_room` dispatcher, conquered Red Tower (`0xA253`), and landed our **first independently verified single-shot power-on Map Rando Hard v123b clear (`hard_seed_3`)** — bringing total verified power-on clear tapes to **10 (`6,208,687` frames / ~28.7 hours, 5 single-shots)**!

| Milestone | Verified Clears | Independently Proven Tapes (`verify_poweron --require-clear`) / Honest `bench --report` |
|---|---|---|
| **Hard v123b (`hard_w23b_s1_5`, `dev_hard` `seed_1..5`, 40m 1-shot)** | **1 / 5 (20%)** | **`hard_seed_3` HARD CLEAR (`single_shot: true`, `segments: 1`, `seen_rows: 0`)**: **`493,785f` (`2h 17m 09s` game in `39.9m` wall = `3.44x` true RT, `667/667` matched bounds, `104r/36i/5b` `[draygon, phantoon, kraid, ridley, mother_brain]`, `18` bt, Hard `1.6x` 69s escape boarded with `0:01` left, `699/699` HP, `tape_sha256=736a27f9…`, `rom_sha256=b1b56cbe…`)**. 5-seed Hard batch jumped from Wave-23 initial `19r/12i/0b` (`29,202f`, `0.12x` RT) → **`135r (+7.1×) / 54i (+4.5×) / 5b`** (`557,846f`, `1.92x` RT) after closing **18/18 (100%)** Sphere-1 Hard failure `.npz` cases (`0.1s–2.8s` at `controller` tier). **`roms/maprando_hard/seed_11..15` (`holdout_hard`) & `roms/maprando/seed_49..53` (M10 Basic) remain strictly untouched.** |
| **Basic M1–M3 (`seed_1..20`)** | **7 / 20 (35%)** | **Dev 4/5**: Seeds 5 (1-shot `2.69x`), 4 (1-shot `3.24x`), 1, 2 (10/10 bosses); **Check 1/5**: Seed 7 (10/10 bosses); **Unseen 2/10**: Seeds 17, 18. |
| **Basic Blind M7–M9 (`seed_34..48`, `--holdout`, `seen_rows=0`)** | **2 / 15 (13.3%)** | **M7 `seed_36`** (`443,783f`, `28.9m`, `4.26x` true RT, `114r/36i/6b`); **M9 `seed_44`** (`599,236f`, `22.9m`, `7.26x` true RT, `105r/37i/7b`). |

**Verified Wave 23 Hard + Red Tower Scoreboards (`0` RAM writes outside `gym.py`/`skill_index.py`, `compileall` PASS, live `solutions.sqlite` untouched):**
- **Red Tower (`0xA253`) Conquered (`maprando/red_tower.py`):** **23/23 (100%)** real failure `.npz` cases (`17/17` M9 `seed_46,48` in `1.82s` avg down from `1,769s` / 29.5m incl. `E=36` exiting `34/36` HP; `5/5` `walls_2026-12-26`; `1/1` M7 `seed_37`), **114/114 (100%)** Hard Room Gym (`36 → 0` fails across all 7 loadouts), **84/84 (100%)** 9-loadout `RoomGym` matrix.
- **Hard 7-Loadout Room Gym (`hard_wave23c_bank.jsonl` vs `hard_baseline_bank.jsonl`, RO bank copy, `7,353` attempts):** Jumped **`6,299/7,355 (85.64%) → 6,662/7,353 (90.60%)`** (**`+377` fixed**, `+4.96 pp`): `space` **`99.52%`** (`1,243/1,249`, **`182/182 = 100%` Hard space items!**), `start` **`93.22%`**, `early` **`91.59%`**, `morph` **`89.17%`**, `speed` **`88.88%`**, `ice` **`88.36%`**, `suitless` **`84.40%`** (`+6.0 pp`). Former top rooms crushed: `Red Tower` `36→0`, `Bubble Mountain` `82→8`, `Double Chamber` `28→0`, `Landing Site` `23→2`, `Big Pink` `52→14`, `Pants Room` `12→0`, `Early Supers` `8→0`, `Screw Attack` `8→0`, `Halfie Climb` `25→13`, `Aqueduct` `43→30`.
- **Basic 4-Loadout Room Gym (`basic_wave23b_bank.jsonl` vs `wave22c_all4_bank.jsonl`, RO bank copy, `3,341` attempts):** **`3,268 / 3,341 (97.82%)`** — **`+13` fixed, `0` broken** (`space` `1,213/1,216` / `100%` items, `start` `97.44%`, `early` `97.19%`, `morph` `95.53%`).
- **Real Failure Replays (`gym cases`, RO bank):**
  - `hard_w23_s1_5` Sphere-1 Hard (`18` cases): **`18/18 (100%)`** at `controller` tier (`0.1s–2.8s` each).
  - `blind_m9_s44_48_w22` (`76` cases): **`40/76 (52.6%)`** (`31` ctrl, `9` bank — `Red Tower 17/17`, `Bowling Alley 4/4`, `Main Street 2/2`, `Screw Attack 2/3`; plus `Plasma Room 3/3` 0-dmg & `Metroid Room 3` `54→47 HP` in `0.24s` via `play_room_clear_combat`).
  - `walls_2026-12-26` (`102` cases): **`81/102 (79.4%)`** (`60` ctrl, `21` bank, `0` regressions).
- **Hard Bosses & Boss Gym (`combat_adapter.py`, `hard_bosses_verify.jsonl`):** **`54/60 (90.0%)`** (`28/30 = 93.3%` offline, `26/30 = 86.7%` live; `8/10` bosses `100%` across `weak/normal/strong`); added Draygon 0-ammo suitless Grapple Kill, Suitless & Back-Side Wave/Microwave Botwoon, Golden Torizo Safe Spot (`40/399 dE` weak), Mother Brain Ice/Speed Zebetite Skips & Reverse MB (`n1`), Tourian Escape 4 Dodge Climb (`21 dE`), and Hard `ready_boss_rooms(preset="Hard")`.
- **Offline `SpoilerGuide` Credits (`100%`):** **`15/15` Hard v123b seeds** (`roms/maprando_hard/seed_1..15`, `15/15` ROM boot `gs=8` + `15/15` offline Credits, `seed_11..15` `--blind --verify`) + **`25/25` Basic seeds** (`40/40` tested here; `60/60` combined with Basic `seed_34..53`).
- **Final Verification Gates (100% GREEN, `0` failed, `0` RAM writes outside `gym.py`/`skill_index.py`):** Harness core **`533/533`**, full SM offline (`-m "not rom and not ml"`) **`2,129/2,129`** (`+56` new offline tests vs Wave 22c), and **all 15 `-m rom` suites (sequential, clean CPU) `184/184` passed (`+83` new real-ROM tests, `11` census xfails, `0` failed)** (`test_search_env` `11/11`, `seed_factory` `1/1`, `gym` `2/2`, `plumbing` `2/2`, `reactive_nav` `2/2`, `skills` `1/1`, `skill_census` `33/11xf`, `runner` `4/4`, `room_combos` `26/26`, `combat` `19/19`, `red_tower` `5/5`, `hard_climb` `22/22`, `hard_speed` `28/28`, `hard_glitches` `21/21`, `hard_bosses` `7/7`).

**Remaining Map Rando Work (Priority Order):**
1. **Close Wave-23b Hard mid-game walls & push Hard clear rate to 20–40%+:**
   - Top `hard_w23b_s1_5` walls: `Bowling Alley n3->n5` (`2,280s`, 24x), `Plasma Spark Room n2->n1` (`1,528s`, 21x), `Aqueduct n2->n6` (`848s`, 6x) & `n8->n4` (`460s`, 6x), `Ridley's Room n2->n2 boss_error:RuntimeError` (`324s`, 4x — investigate!), `Post Crocomire Farming Room n3->n1` (`342s`, 5x), plus top remaining Hard Gym rooms `West Ocean` (63), `Post Crocomire` (33), `Aqueduct` (30), `Mt. Everest` (27), `Climb` (23).
2. **Run strictly untouched blind holdouts:**
   - **Basic M10 (`roms/maprando/seed_49..53 --holdout`, 90m budget)** with Red Tower + M9 fixes live.
   - **Hard Blind H1 (`roms/maprando_hard/seed_11..15 --preset Hard --holdout`, 60–90m budget)** once `hard_w23b_s1_5` mid-game walls are closed.
3. **24/7 verified stream queue (Phase 7):** Build the verified-tape queue (`~28.7 h` already verified across 10 clear tapes, incl. 5 single-shots and our first Hard v123b clear), 60 Hz player, overlay, and watchdog targeting 12+ verified hours queued.

## Map Rando Basic · Waves 5–22 Verified Clears (**9 total, 4 single-shot — incl. 2 zero-exposure blind clears**) · 2026-12-27

**Verified Milestone Progress (`verify_poweron.py --require-clear`, `0` state loads, `0` RAM writes, `0` opposing dpad):**
Four of the nine clears are true single-shot runs from power-on (`single_shot: true`, `segments: 1`): Dev Seeds 4 & 5 plus **zero-exposure local blind holdout clears `seed_36` (M7) and `seed_44` (M9)** (`--holdout`, `seen_rows=0`, zero spoiler inspection). The other five (Seeds 1, 2, 7, 17, 18) were resumed across code changes. M7–M9 speeds below are **true realtime** (`game time kept / wall time`, inclusive of all rewinds per "Review of the numbers" in [`MAPRANDO_STREAM_PLAN.md`](tasks/MAPRANDO_STREAM_PLAN.md)). Together all `9` verified power-on clear tapes total **`5,714,902` frames (~26.5 hours)** of verified gameplay:

| Milestone | Verified Clears | Independently Proven Tapes (`verify_poweron --require-clear`) / Honest `bench --report` |
|---|---|---|
| **M1 (Dev 1–5)** | **4 / 5 (80%)** | **Seed 5** (`283,276f`, 318 bounds, 6 bosses, 1-shot `2.69x` true RT); **Seed 1** (`624,268f`, 852 bounds, 7 bosses, `1:18` left); **Seed 4** (`346,435f`, 458 bounds, 6 bosses, `1:33` left, **1-shot 29m38s `3.24x` true RT**); **Seed 2** (`1,053,489f`, 1,445 bounds, **10/10 Zebes bosses**, `2:19` left) |
| **M2 (Check 6–10)** | **1 / 5 (20%)** | **Seed 7** (`1,134,465f`, 1,775 bounds, **10/10 Zebes bosses**, `0:02` left) |
| **M3 (Unseen 11–20)** | **2 / 10 (20%)** | **Seed 17** (`443,270f`, 597 bounds, 8 bosses, `0:53` left); **Seed 18** (`786,680f`, 982 bounds, 7 bosses, `1:18` left) |
| **Blind M4–M6 (`seed_21..33`, W14–17)** | **0 / 13** | 1-shot 50m (prior web seeds, now spent): W17 reached `342r/144i/10b` (`26.3r/11.1i/0.77b` avg; `seed_28` `137r/64i/4b` `2.65x` true RT, `seed_31` `109r/46i/5b` `2.18x` true RT). |
| **Blind M7–M9 (`seed_34..48`, W20–22, `--holdout`, `seen_rows=0`, local Rust v123b)** | **2 / 15 (13.3%)** *(M7 `1/5`, M8 `0/5`, M9 `1/5`)* | **M7 `seed_36`**: **`443,783f` (`28.9m` wall, `4.26x` true RT, 612 bounds, `114r/36i/6b`, `1` bt, `1:35` left, `765/799` HP, `tape_sha256=36e298fc…`)**; **M9 `seed_44`**: **`599,236f` (`22.9m` wall, `7.26x` true RT, 876 bounds, `105r/37i/7b`, `11` bt, `0` step caps, `1:53` left, `599/599` HP, `tape_sha256=cf5fcb38…`)**; plus endgame near-clears `seed_40` (`112r/40i/4b`, `3.04x` RT) & `seed_45` (`109r/47i/3b`, `2.58x` RT). Combined 15-seed avg: **`48.9r (+86%) / 20.3i (+83%) / 1.80b (+134%)`** (`734r/304i/27b`; M9 reached **`56.0r/23.8i/2.20b`** with `0` 5,000-step loops & `0` deadline overruns). **`seed_49..53` remain strictly untouched for M10.** Side-by-side 1080p60 full-run video (`seed_36` & `seed_44`, power-on frame `0` → Credits, `2h 46m 32s`, `599,536f`): `recordings/maprando_bench/blind_side_by_side_seed36_seed44_full.mp4`. |

**Verified Wave 22c Code, Bank & ROM Gates (`0` RAM writes outside `gym.py`/`skill_index.py`, `compileall` PASS, `0` stray processes):**
- **Local Rust Seed Factory (`maprando/seed_factory.py`):** Wired local `MapRandomizer v123b` Basic seed generation + `spoiler.json` byte-exact parity (`seed_34..53`; `seed_49..53` untouched for M10).
- **8-Seed 20m Power-On Dev Bench (`seeds 3,6,9,11,14,15,16,20`, `swarm_8seed_w19`, `8/8` single-shot):** Jumped from `114r / 55i / 0b` (`146 min` kept) to **`205r (+80%) / 87i (+58%) / 4b`** (`207.7 min` kept, `1.30x` avg true RT).
- **Real Failure Replay Scoreboards (`gym cases`, strictly RO bank copies):**
  - `walls_2026-12-26` (`102` cases, `cases_wave22c_bank_live.jsonl`): **`10 → 81/102`** (**`8.1×` baseline**; `59` controller, `22` bank).
  - `blind_m7_s34_38_w20` (`111` cases, `0` `seed_34..43` rows): **`86/111 (77.5%)`** (`49` ctrl, `37` bank).
  - `blind_m8_s39_43_w21` (`76` cases, `0` `seed_39..53` rows): **`62/76 (81.6%)`** (`38` ctrl, `24` bank).
- **4-Loadout Room Gym (`wave22c_all4_bank.jsonl`, `3,340` attempts):** **`3,255 / 3,340 (97.46%)`** — **`+115` fixed, `0` broken** vs `wave17b_all4_bank.jsonl` (`3,330` shared; only `85` failures left across 33 rooms) — `space` **`99.84%`** (`1,213/1,215`, `2` fails, `100%` items), `start` **`97.01%`** (`455/469`, `14` fails), `early` **`96.36%`** (`927/962`, `35` fails), `morph` **`95.10%`** (`660/694`, `34` fails, `+8.0%` vs `wave17b`).
- **Solution Bank (`solutions.sqlite`):** **`18,013`** rows (`+3,748` / `+26.3%` net vs pre-swarm `14,265`), `254` rooms (`+3`), `665` edges (`+3`), `13,189` `(edge, entry)` pairs (`+2,695`), `3,105` `gym` rows (`+142`), `0` blank origins, **`0` rows from untouched `seed_49..53`**; verified `sqlite3.backup()` snapshots at `solutions_backup_20261226_pre_swarm.sqlite` and `solutions_backup_20261227_post_swarm.sqlite`.
- **Offline `SpoilerGuide` Credits:** **`45 / 45 (100%)`** (`25/25` `seed_1..25` + `20/20` blind `seed_34..53 --blind --verify-only`, zero spoiler inspection).
- **Final ROM & Regression Gates (100% GREEN, `0` failed, `0` broken):** Harness core **`533/533`**, full SM offline (`-m "not rom and not ml"`) **`2,073/2,073`** (`+102` new offline tests vs pre-swarm `1,971`), and **all 10 `-m rom` test files (sequential, clean CPU) `101/101` passed (`11` census xfails, `0` failed)** (`test_search_env` `11/11`, `test_maprando_seed_factory` `1/1`, `test_maprando_gym` `2/2`, `test_maprando_plumbing` `2/2`, `test_maprando_reactive_nav` `2/2`, `test_maprando_skills` `1/1`, `test_maprando_skill_census` `33` pass / `11` xfail, `test_maprando_runner` `4/4`, `test_maprando_room_combos` `26/26`, `test_maprando_combat` `19/19`).

**Remaining Map Rando Work (Priority Order):**
1. **Review & commit this verified Wave 22c checkpoint:** Add `**/super_metroid/refs/MapRandomizer/` to `.gitignore`, review diff, and commit cleanly before starting the next wave.
2. **Close M9's remaining movement walls (`76` cases in `blind_m9_s44_48_w22/seed_*/run.cases/`) & final `space` Gym gaps:**
   - **#1 M9 wall:** non-SJ **`Red Tower n3/n4->n5/n1`** (`1,769s` / `29.5m`, 90 attempts across `step_time_cap` + `leg_1_walljump_no_hit`).
   - Next M9 walls: `Screw Attack Room n1->n2` (`691s`, 6x), `Plasma Room n2->n1` (`608s`, 13x), `Bowling Alley n3->n4` (`565s`, 12x), `Climb Supers n1->n3` (`415s`, 8x), `Bubble Mountain n1->n6` (`302s`, 8x), `Main Street n5->n7` (`283s`, 6x), `Metroid Room 3 n2->n1` (`208s`, 4x), `Cathedral n2->n1` (`151s`, 4x).
   - Close the last **2** `space` Room Gym fails (`Worst Room` → `100%` `space`) and remaining `83` non-`space` fails (`start 14`, `early 35`, `morph 34`).
3. **Push single-shot blind clear rate solidly into 20–30%+ & evaluate M10 (`seed_49..53 --holdout` at 90m budget):**
   - Test a **90m single-shot budget** for deep endgame runs (`seed_40` `112r/40i/4b` and `seed_45` `109r/47i/3b` both ran alive to the 50m cap on the doorstep of Credits), plus check `leave_door_with_runway` fallback on short 4–5 tile doors (`0xA7DE n1->0xB37A n2` in `seed_42`).
   - Run **M10 zero-exposure blind holdout** on strictly untouched `seed_49..53` (`--holdout`, `seen_rows=0`, 90m budget) after closing the M9 frontier.
4. **24/7 verified stream queue (Phase 7):** Build the verified-tape queue (`verify_poweron.py --require-clear` gate — already **~26.5 h** across 9 verified clear tapes, incl. 4 true single-shots), 60 Hz player, overlay, and watchdog targeting 12+ verified hours queued.

## PRKD v17 · VERIFIED SUB-40:22 RECORD **`40:21.68`** (Pass 1) · 2026-12-22

**Verified Record:** [PRKD v17 pass 1](STATUS.md) · **40:21.68** matched Ceres control → boarding (`145,301f` matched / `145,941f` ledger **`40:32.35`** — **`-289f` / `-4.82s` vs v16 pass 1 `40:26.50`**, `v15 pass 3 -1,181f`, `v8 pass 1 -7,574f`, WR rooms **`+220f` matched / `+860f` ledger**). Power-on proof (`167,900f`, `credits_complete: true`, `proof_success: true`, `proven: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v17/proof_v17_pass1.log` + `audit_v17_pass1.log`, snapshot `7122ac2d91f7…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons, full `bank check R001..R202` `0` diffs). Immutable record bank `prkd_v17_pass1_rows` (forked from `prkd_v16_p2_end_rows`), stem `speed_benchmarks/prkd_v17/prkd_v17_pass1_clean`. Strictly below the **WR room sum** (`145,081f`, `40:22.010` matched) now needs only **`-221f` (`-3.68s`)**!

**Key breakthroughs landed in `prkd_v17_pass1_rows`:**
- **R053 Phantoon → R080/R083/R093/R095/R096 cascade recovery (`-230f` net through R114):**
  - Death-wait / late-fight drop roll on `R053` Phantoon (`2,702f`, `+1f`) raised exit stock from `E92/M2/S3/PB5` to **`E142/M4/S3/PB5`** (`+50 HP, +2M`), unlocking `R058` Attic `pb_s4_r0` (`1,102f`, `-15f`, `E199/S3/PB3`, clearing `!GATE R066 attic_no_r66_farm` and `!GATE R066 kihunter_direct`) and `R059` West Ocean (`849f`, `-32f`, `-52f` vs WR).
  - Rolled `+1 Super` on `R080` (`915f`, `+6f`, `S=2`) + `M=0` 1-select adjustment on `R083` (`488f`, `-72f`, `S=3`), `R092..R093` (`545f`, `-68f`, `Y` cancel @f=358), `R095` (`590f`, `-50f`), `R096` (`424f`, `-163f`, clearing `!GATE R096 bat_cave_skip_farm`), plus `R084..R091` squeeze (`-22f`), `R102` (`-22f`), `R104` (`693f`, `-14f`, WR tie), `R106` (`379f`, `-8f`), `R107` (`547f`, `-12f`), and `R109` (`488f`, `PB=4` via `M=0` 2-select).
- **R115..R122 Lower Norfair + Ridley (`0x1001` Wave-only):** `R117` (`1,165f`, `-85f`), `R118` (`1,092f` via `M=0` select fix), `R121` `p417_d5` (`685f`, `RNG=0xD2FE`, 6-Super intro `rHP=14,100`) → `2,954f` Ridley kill + `0xC5DA` `(d1=29, d2=0)` pause delay → **`4,477f` (`E=171/M=4/S=3/PB=4`, `eq=0x1001`)**, followed by `R124` (`354f`, `-71f`, `-38f` vs WR) and `R142..R146` (`R143 -9f`, `R145 -13f`, `R146 436f -12f`, `E=144/S=10/PB=5`).
- **R158 Botwoon (`1,068f`, `-205f` vs v16 pass 1!) + R163 Draygon (`2,923f`, BS4):** `R157` `p100_d2` (`541f`, `RNG=0xD15F`) hit zero-pause 1-cycle Wave SBA `R158` Botwoon at **`1,068f`** (`E=132/M=2/S=5/PB=3`, only `+43f` off WR `1,025f`!), followed by squeezed `R159` (`1,154f`), `R162` `p185_d5` (`442f`) → `2,923f` 2-swoop Blue-Suit Draygon (`E=215/S=3/PB=1`), `R169` (`444f`, `-21f`, `-9f` vs WR), `R173` Red Fish (`576f`, `-60f`, `-73f` vs WR!), `R181` (`561f` via `M=0` 1-select), and `R185` (`582f`, `-21f`).
- **R195 Mother Brain (`14,405f`, `-71f` vs v16 pass 1 / `-359f` vs WR!):** Squeezed `R186..R194` (`R192 280f -3f`, `R194 337f -4f`, `E=385`) rolled `14,405f` (`mb2=4,528f, mb3=7,628f, E=399`) on `d=0`, followed by `R201` Parlor (`659f`, `-11f`, `-82f` vs WR) and `R202` (`813f`).

| Span | vs v16 p1 | Highlight |
|---|---:|---|
| R001..R051 Ceres → WS entry | +0 | Untouched |
| R052..R064 Wrecked Ship + Phantoon | -42 | R053 +1f (`E142/M4/S3/PB5`), R058 -15f, R059 -32f (`849f`) |
| R065..R085 Ocean return → Ice Beam | +27 | R083 -72f (`488f, S=3`), R079 -7f; R070 +31f, R067 +15f unsqueezed |
| R086..R114 Upper Norfair → Wave / Speed | -215 | R096 -163f (`424f`), R093 -68f (`545f`), R095 -50f (`590f`), R102 -22f, R104 -14f |
| R115..R122 Lower Norfair + Ridley | +74 | R117 -85f (`1,165f`); R115 +75f unsqueezed, R122 +52f (`E=171`) |
| R123..R141 LN escape → Kraid entry | +52 | R124 -71f (`354f`); R126 +94f (`1,068f`) unsqueezed |
| R142..R157 Kraid + Maridia approach | +45 | R145 -13f, R146 -12f (`436f`), R143 -9f; R148 +23f, R151 +28f |
| R158..R163 Botwoon + Draygon | -182 | R158 -205f (`1,068f`, `E132/S5/PB3`), R163 `2,923f` BS4 |
| R164..R194 Maridia return + Tourian | +20 | R173 -60f (`576f`), R169 -21f (`444f`), R185 -21f (`582f`); R188 +55f, R186 +25f |
| R195 Mother Brain | -71 | `14,405f` (`E=399`, `-359f` vs WR) |
| R196..R202 Escape → Boarding | +3 | R201 -11f (`659f`), R196 -2f, R200 -2f; R202 +9f |
| **Total (R001..R202)** | **-289** | **`40:21.68` matched / `40:32.35` ledger (SUB-40:22!)** |

**Next toward beating the WR room sum (`-221f` / `-3.68s` from v17 pass 1; `~40:18.0` target):**
1. **Unsqueezed movement backlog in `prkd_v17_pass1_rows` (`-350..-450f` sitting on the table!):**
   - `R126` Wasteland (`1,068f`, `+94f` vs v16 pass 1 / `+167f` vs WR)
   - `R115..R116` Worst Room + Amphitheatre (`997f/1,033f`, `+101f` vs v16 pass 1)
   - `R067..R070` (`+59f`), `R092..R099` (unsqueezed `v15_pass3` tapes, `-50..70f`), `R108` (`+37f`), `R148..R151` (`+63f`), `R170` (`+25f`), `R174` (`+18f`), `R186/R188` (`+80f`), `R202` (`+9f`).
2. **Automate `M=0` SELECT-count adaptation in `splice/bank.py` `_reuse_miss` / reuse candidate transform** (when donor has `M>=1` and live entry has `M=0`, strip the 1st SELECT pulse of close multi-press groups; already proved `-72f` R083, `-68f` R093, `-82f` R109, `-265f` R118, `-69f` R121, `-36f` R181).
3. **Top remaining `bank zeni prkd_v17_pass1_rows` gaps:** `R122` Ridley (`+337f`), `R058` Attic (`+231f`, `1,102f`), `R052` Basement (`+209f`, `767f`), `R066` Kihunter (`+171f`, `650f`), `R126` Wasteland (`+167f`).

## PRKD v16 squeeze · VERIFIED RECORD **`40:26.50`** (Pass 1, SUB-40:27!) · 2026-12-22

**Verified Record:** [PRKD v16 pass 1](STATUS.md) · **40:26.50** matched Ceres control → boarding (`145,590f` matched / `146,230f` ledger **`40:37.17`** — **`-892f` / `-14.87s` vs v15 pass 3 `40:41.37`**, `v8 pass 1 -7,285f`, WR rooms **`+509f` matched / `+1,149f` ledger**). Power-on proof (`168,189f`, `credits_complete: true`, `proven: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v16/proof_v16_pass1.log` + `audit_v16_pass1.log`, snapshot `19b4789669e0…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons, full `bank check R001..R202` `0` diffs). Immutable record bank `prkd_v16_pass1_rows` (forked from `prkd_v16_sq_rows`), stem `speed_benchmarks/prkd_v16/prkd_v16_pass1_clean`. Strictly below **`40:22.00`** now needs only `≤145,319f` matched (**`-271f` / `-4.52s`** from v16 pass 1!).

**Method (`bank squeeze` + Boss RNG recipe).** Frame-by-frame hill climbing (`splice/bank.py:squeeze_rows`, `routes/skills/squeeze.py`) trimmed ~1,970f gross off movement rows from their real entries while preserving resources, progression, and stored shinesparks. Upstream frame changes re-rolled every boss, solved via the Boss RNG recipe:
- **R052..R053 Phantoon**: `-101f` (`2,701f`, `E92/M2/S3/PB5`) via `R052` `+11f` wait-60 scan + kill timing.
- **R119..R122 Ridley**: mid-energy grab (`E=22→62`) in R119 Metal Pirates unlocked `S=9` (`S=8` into Ridley), then `R121` `p417_d7` (`681f, -68f`) + `0xC5DA` pause delay `d1+89` rolled **`E=154/M=2/S=3/PB=4`** in **`4,425f`** (`R121+R122 = -57f`).
- **R141..R142 Kraid**: `R141` `p173_d8` (`355f`) + `pit_eye=False` (`1,505f`, `E=139/M=4/S=5/PB=4`) carried `E=71/M=1/S=7/PB=3` through the `460f` `R154` shinespark into Botwoon at `-644f` through R157.
- **R157..R158 Botwoon**: `R157` `p280_d1` (`538f, -41f`) + zero-pause `wx=218` Wave SBA (`1,273f`, `E=171/M=7/S=5/PB=3`, zero low-HP bias).
- **R162..R163 Draygon**: `R162` `p185_d5` (`438f`) hit early-swoop Blue Suit `sc=4` **`2,919f`** (`R162+R163 = -4f`, exact `E=216/M=2/S=3/PB=1`).
- **R194..R195 Mother Brain**: `R194` `p116_d5` (`341f`) rolled **`14,476f`** (`-103f`, `mb2=4,440f`), followed by `-35f` squeezed escape (`R202 = 804f`, `-17f`).

| Span | vs v15 p3 | Note |
|---|---:|---|
| R001..R011 Ceres | +0 | left alone; -5f broke R009 RNG |
| R012..R051 Crateria/Brinstar/WS entry | -255 | best rows R045 -38, R041 -30, R038 -28 |
| R052..R064 Wrecked Ship + Phantoon | -57 | Phantoon -101, Attic +144 |
| R065..R085 Ocean return → Ice Beam | +7 | R083 +84 after M0/S2 entry |
| R086..R114 Upper Norfair → Wave/Speed | +96 | R096 +164, R093 +66, R095 +50; R100 -48, R103 -50 |
| R115..R122 Lower Norfair + Ridley | +28 | R117 +80, R119 +100; R121 -68, R122 +11 (E154) |
| R123..R141 LN escape → Kraid entry | -221 | R128 -61, R138 -47, R130 -42, R126 -22 |
| R142..R157 Kraid + Maridia approach | -234 | R152 -81, R157 -49, R148 -36, R149 -22, R151 -20 |
| R158..R163 Botwoon + Draygon | +119 | R158 +192 (1,273f), R159..R162 -80, R163 +7 |
| R164..R194 Maridia return + Tourian | -237 | R172 -46, R186 -35, R192 -32, R181 -31, R170 -27 |
| R195 Mother Brain | -103 | 14,476f (mb2=4,440f) via R194 p116_d5 |
| R196..R202 Escape → Boarding | -35 | R202 804f (-17), R199 -11, R196 -7 |
| **Total (R001..R202)** | **-892** | **`40:26.50` matched / `40:37.17` ledger** |

**Code fixes landed (`533/533` harness + `1,785/1,785` SM offline tests + `compileall` green):**
- `routes/skills/squeeze.py` & `splice/bank.py`: preserve stored shinesparks in `_same_stance` and `_reuse_miss`; skip mid-room split rows in `_prepare` (R089); align `_prepare` guard cap `+8` with `_follow` (R101).
- `wrecked_ship/ocean_return.py`, `kraid/collect_hijump.py`, `norfair/prkd_gauntlet.py`, `combat/metal_pirates.py`, `maridia/entry.py`, `combat/botwoon.py`, `combat/kraid.py`, `kraid/varia_return.py`: low-HP R066 hatch/PB fixes, R079 drop fallback fix, R115 ceiling fall probe, R119 mid-energy grab (`E>=50`), R142 `E>=145` ledge fallback & `E>=165` drop tier, R154 `>=137` spark gate, R158 `sr=0..3` zero-pause grid + opt-in `post_kill_pause`.

**Next toward sub-40:22 (`-271f` / `-4.52s` needed; top `bank zeni prkd_v16_pass1_rows` gaps):**
1. **R158 Botwoon (`1,273f`, `+192f` vs v15 p3 / `+248f` vs WR) — fastest `-100..-200f` win:** Fork `prkd_v16_pass1_rows`, squeeze `R158` (`1,273f` is unsqueezed!) or roll `S>=4` on the `1,171f` `p280_d1`/`p280_d3` lines (`-100f` alone) / recover `E>=93` into Botwoon for `1,063f` 1-cycle (`-210f`), then reuse `R159..R202`.
2. **R058 Attic (`+144f` / `+246f` vs WR) → R083 (`+84f`) → R093 (`+66f`) → R096 (`+164f`) = `+458f` cascade:** Re-rolling `R052..R053` Phantoon for `E>=157, PB=5, S>=3` (or fixing Attic + Upper Norfair entry ammo) eliminates the biggest remaining deterministic block in the entire run (`R096 +219f`, `R052 +209f`, `R066 +171f`, `R083 +167f` vs WR).
3. **R117 (`+80f`) + R119 (`+100f`) + R122 (`+285f` vs WR):** Promote the Boss RNG pre-roll step into `splice/bank.py` (prototype scripts from Phantoon in `snes/super_metroid/logs/v16_phantoon_probe/`).

## PRKD v15 · below 40:22 · 2026-12-21 (Verified **`40:41.37`** record — Pass 3, SUB-40:42!)

**Verified Record:** [PRKD v15 pass 3](STATUS.md) · **40:41.37** matched Ceres control → boarding (`146,482f` matched / `147,122f` ledger **`40:52.03`** — **`-122f` / `-2.03s` vs v15 pass 2**, **`-471f` / `-7.85s` vs v15 pass 1**, **`-600f` / `-10.00s` vs v14 pass 2**, `v8 pass 1 -6,393f`, WR rooms `+1,401f` matched / `+2,041f` ledger). Power-on proof (`169,081f`, `credits_complete: true`, `proven: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v15/proof_v15_pass3.log` + `audit_v15_pass3.log`, snapshot `c9d9f63d3412…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons, full `bank check R001..R202` `0` diffs). Bank `prkd_v15_pass3_rows`, stem `speed_benchmarks/prkd_v15/prkd_v15_pass3_clean`. Strictly below `40:22.00` needs `≤145,319f` (**`-1,163f` / `-19.38s`** from v15 pass 3; sub-40:40 needs `-83f`).

### Pass 3 landed wins & infrastructure (`533` harness + `1,764` SM offline tests passing, `compileall` clean)

- **Banked in `prkd_v15_pass3_rows` (`R158..R202`, `-122f` verified through credits; peaked `-196f` at `R184` and `-159f` at `R201`):**
  - `R158` Botwoon (`combat/botwoon.py`): added zero-pause stay-at-SBA configs (`wall_x=open_x=sx_s`) + `fast_wall_exit=True`, mixed earliest cooldown-ready timings (`cd0_f`) with lowest-HP hits in `_find_wave_sba_zero_pause_timings`, and priced the `S>=6` → 2-swoop Draygon cliff in `_botwoon_rank` → **`1,081f`** (**`-133f` vs Pass 2**, only `+56f` vs WR `1,025f`, drops completely out of top 15 WR gaps!).
  - `R159` Botwoon E-Tank: **`1,183f`** (**`-45f`**, `-65f` vs WR); `R163` Draygon **`2,912f`** (`-2f`, `-54f` vs WR, 2-swoop Blue-Suit `E216/M2/S3/PB1`).
  - `R171–R173` Return (`routes/rooms/maridia/prkd_return.py`): grounded `L` arm-pump in `R171` (`400f`, `-2f`), fixed continuous-`UP` unmorph bug to alternating rising edges in `R173`/`R174` + grounded `to_ledge_fast` + rollout-probed `_sprint_door` → **`R173` Red Fish `602f`** (**`-17f`, `-47f` vs WR**, zero-farm `E92/S3/PB1`; `R172+R173 = 1,140f`, `-19f` vs Pass 2 / `-160f` vs Pass 1).
  - `R188` Metroid 4 **`508f`** (`-31f`), `R190` Dust Torizo (`tourian/searched.py`), **`R193` Eye Door `620f`** (**`-27f`**, `_eye_mockball_approach` + pre-jump Gadora shots), `R194` Rinka Shaft rollout probe (`tourian/metroid_rooms.py`), and **`R195` Mother Brain `14,579f`** (**`-61f`, `-185f` vs WR**, `E=379`).
- **Infra & frontier tooling landed (`splice/bank.py`, `splice/__main__.py`, `tests/test_bank_history_and_frontier.py`):**
  - Added `bank history` (`discover_historical_banks` + `scan_historical_best`, parallel `--sync-lag` compatible historical row scanner; scanned 92 banks against Pass 2 → 28 compatible recoveries `-347f` gross, saved to `docs/research/prkd_v15_pass2_history_scan.json`).
  - Enhanced `prune_frontier` (fastest + HP/Super/PB extrema + strategic + `(rng, pose, speed_counter)` micro-diversity), added `MILESTONE_CHECKPOINTS` + `retained_lead_pct` to `summarize_window_regressions`, fixed `_sync_lag` item-fanfare truncation bug (`len(acts)-len(out)>24`), and wired Wrecked Ship providers (`R052, R053, R058`) into `_MULTI_EXIT_PROVIDERS`.
- **Additional regional skill wins landed in code & verified in scratch banks (ready for Pass 4 full re-chain):**
  - **Lower Norfair & Main Street (`combat/ridley.py`, `norfair/prkd_escape.py`, `maridia/main_street.py`, scratch bank `prkd_v15_p3_final_rows`):**
    - `R122` Ridley `0x1001_c5da`: fused east walljump exit (`-50f`) + lowered pre-drop floor (`E>=48`) → **`4,354f` (`-60f`, `E150/M4/S5/PB4/0x1001`)**.
    - `R128` Fireflea (`chunk=3`, `L+B+l` unspin, widened `leg3_top`): **`614f` (`-56f`)**, `R129` hardened (`R128..R151 = -85f` chained incl. `R130..131 -57f` and `R142` Kraid `1,427f` `-58f` `E169/S8/PB4`).
    - `R152` Main Street (`unspin-land + c23 wall-kick`): **`378f` (`-71f`, `-2f` FASTER THAN WR!)** + fixed `R153` `r23` `FastEnv` depth-1 bug. Combined chain `prkd_v15_p3_final_rows` (`R128..R202`, `bank check` 0 diffs) reached **`-237f` ahead of Pass 2 at `R184`** (`R158 1,156f`, `R163 2,906f` `-60f` vs WR, `R173 601f`) before `+103f` Metroid RNG shift (`PB=0` entry) + `+41f` Big Boy feeding (`E=399`) reduced final net to `-117f`.
  - **Wrecked Ship (`wrecked_ship/{ws_basement,gravity_run,alpha_pb_escape,ocean_return}.py`, `combat/phantoon.py`, scratch bank `prkd_v15_p3_ws_rows`):**
    - Cracked `ws2` `E=117` Phantoon cap: `R052` Super-eye `591f` (`-193f`) + `R053` `2,806f` (`E=172`, `+15 HP` over Pass 2) → **`-119f` at `R053`** and **`-77f` through `R079`** (`R054` `wf=0..5` fix `529f`, `R059` `860f` `-17f`), plus integrated `_attic_pb_volley`, fused `R066` moonfall+PB (`-13f`), and exposed `play_ws_basement_candidates` / `play_phantoon_candidates` / `play_attic_candidates`. Blocked only at `R080–R083` because `R053` exited `PB=3` (`-2 PB`) and `R074` missed a Super drop (`S=1`).
- **Next for v15 pass 4 (top remaining `bank zeni prkd_v15_pass3_rows` gaps: `R122 +274f`, `R052 +226f`, `R066 +130f`, `R053 +120f`, `R100 +112f`, `R115 +107f`, `R131 +106f`, `R058 +102f`, `R128 +98f`, `R092 +97f`, `R126 +95f`, `R130 +92f`, `R074 +87f`, `R083 +83f`, `R132 +81f`):**
  1. **Bank the `-237f` `R128..R184` lead (`prkd_v15_p3_final_rows`) for instant sub-40:40 (`-200..-280f`):** Pair `prkd_v15_p3_final_rows`'s `-133f` `R128..R157` prefix with an `S>=6, PB>=3` `R158` exit (so `R163` exits `PB>=1` and `R185–R188` avoids the `+103f` `PB=0` Metroid RNG penalty) + add `R122` `-60f` `0x1001` Ridley once `R123` re-matches fast exit pose.
  2. **Wrecked Ship `bank race R052..R068` (`-200..-350f`):** Run the newly wired `R052`/`R053`/`R058` multi-exit providers to pick a `PB>=4..5, E>=165` Phantoon exit so the `-95f..-230f` Wrecked Ship win carries cleanly past `R080–R083` without tripping `ice_gate_super`.
  3. **Mid-Game Deterministic Movement (`R070–R100`, `-200..-350f`):** Fix `R092` `cathedral_entrance_fast_door` grounded `p=9 f=8` exit (unlocks `-24f` `R092` without `+79f` `R093` regression), grounded `R093` exit (`-33f` in `R094`), `R094` `U`-unspin+shot exit (`-35..45f`), `R070` grounded exit into `R071` (`354f -> ~315f`), `R079` `search_moonfall_start(..., play_drift=True)`, and `R132` pre-chute Geemer Wave shot (`-35..45f`).

## PRKD v15 · below 40:22 · 2026-12-21 (Verified **`40:43.40`** record — Pass 2, SUB-40:45!)

**Verified Record:** [PRKD v15 pass 2](STATUS.md) · **40:43.40** matched Ceres control → boarding (`146,604f` matched / `147,244f` ledger **`40:54.07`** — first sub-40:45 matched and first sub-40:55 raw ledger!, **`-349f` / `-5.82s` vs v15 pass 1**, **`-478f` / `-7.97s` vs v14 pass 2**, `v8 pass 1 -6,271f`, WR rooms `+1,523f` matched / `+2,163f` ledger). Power-on proof (`169,203f`, `credits_complete: true`, `proven: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v15/proof_v15_pass2.log` + `audit_v15_pass2.log`, snapshot `2f7d92e65b27…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons). Bank `prkd_v15_pass2_rows`, stem `speed_benchmarks/prkd_v15/prkd_v15_pass2_clean`. Strictly below `40:22.00` needs `≤145,319f` (**`-1,285f` / `-21.42s`** from v15 pass 2).

### Pass 2 landed wins (`R122..R202` `0x1001` chain, **`-349f` vs v15 pass 1**; `533` harness + `1,750` SM offline tests passing, `compileall` clean)

- **Ridley `0x1001` carry + HP preservation through Kraid/Maridia (`R122–R157`, `+81f` investment buying `E=108, S=8, PB=4, 0x1001` into Botwoon):**
  - `R126` Wasteland (`routes/rooms/norfair/prkd_escape.py`): added `c27_mode="hop8"` + `keep=5` loop → **`996f`** (`-12f`, `E=119` preserved, `+40 HP` over `ridley_wo`).
  - `R127` Red Kihunter (`prkd_escape.py`): extended `_try_r127_fast_tunnel` `jstart` to `46` (`1,180f`).
  - `R130` Three Musketeers (`prkd_escape.py`): raised `boost_floor` `100 -> 135` → **`1,017f`** (`-33f`, preserves `E=107` into Kraid).
  - `R140` Baby Kraid (`routes/rooms/kraid/from_kraid.py`): fixed `0x1001` Missile timing (`x>=880/920/975`, `m_fired`) + straight-right east door Wave pulse → `384f, sc=4` handoff (`R141` `347f`).
  - `R142` Kraid (`combat/kraid.py`): gated drop-RNG early-break on `has_e150` (`key[5]`) → **`1,485f`** (`-5f`, exits `E=174, M=5, S=6, PB=5`).
  - `R152` Main Street (`routes/rooms/maridia/main_street.py`): added `wide_climb` fallback before skipping `sc=4` corridor probe (`R153` `398f`).
- **1-cycle zero-pause `0x1001` Botwoon + `S>=3` 2-swoop Blue-Suit Draygon → zero-farm Red Fish (`R158–R184`, `-283f` net vs v15 pass 1):**
  - `R158` Botwoon (`combat/botwoon.py`): widened `_find_wave_sba_zero_pause_timings` to `sf=0..84` up to `f=420` (discovering 4-orb `sf=6, sx=130` with `cd=0` at `f=356`), added `sr=3` to the zero-pause grid, and fixed the post-kill mid-air jump bug (`sx >= 165`) → **`1,214f`** (**`-139f`** vs v15 pass 1, `E=268, M=5, S=5, PB=4`, `0x1001` zero-pause).
  - `R163` Draygon (`combat/draygon.py`): replaced broken hop `draygon_intro_tr_m` with standing diagonal 3-Missile `TR` break at `tx=260` (0 jump, 0 dmg, done by `fa4=525`) and fixed `intro_sba_x` positioning coast (`momentum_x` instead of `velocity_x`) so Samus fires SBA1 cleanly at `x=338` → **`2,914f`** (**`-52f` vs WR**, 2-swoop Blue-Suit **keeping `S=3, E=215, PB=2`** -> `R165` exits `E=91, S=3`, clearing `!GATE draygon_post_stock`).
  - `R169` Botwoon Hallway (`routes/rooms/maridia/prkd_return.py`): stopped `boost_west` at `x <= 220` (`225 -> 220`) → **`448f`** (`-83f` recovered, `-5f` vs WR).
  - `R171–R173` Return (`-186f` net vs v15 pass 1): `R171` **`402f`** (`-45f`), `R172` `540f` (zero-HP skip), **`R173` Red Fish `619f`** (**`-244f` vs v15 pass 1, `-30f` vs WR!**).
  - `R176` Crateria Kihunter (`routes/rooms/tourian/entry.py`): added zero-ammo rapid-Wave sprint (`sprint_wave`) to the right-wall climb → **`393f`** (**`-21f` vs WR**, `0` Missiles spent, `sc=3` speed carry into `R177–R178`).
- **Tourian & Escape (`R185–R202`, `-147f` net vs v15 pass 1):**
  - `R185–R188` Metroids: **`-86f`** (`613f / 368f / 562f / 539f`).
  - `R189` Tourian Hopper (`routes/rooms/tourian/searched.py`): capped `HOPPER_WEST` `max_frames` (`260/240/220`) and set `energy_weight=0.0, max_damage=60` on guide 3 (since `R191` Big Boy refills HP) → **`285f`** (`-74f` vs prior `wo3`, 70s runtime vs 477s).
  - `R191` Big Boy **`1,527f`** (`-29f`, `-10f` vs WR), `R195` Mother Brain **`14,640f`** (`-124f` vs WR, `E=359`), `R197–R202` Escape **`-56f`** (`R197 260f`, `R199 1,036f`, `R201 667f`, `R202 784f`).
- **Wrecked Ship findings (`R045–R068`, `ws_basement.py`, `gravity_run.py`):**
  - Reverted `R047` floor-PB gate back to `PB>=5` (`PB>=4` cost `+128f` + starved Phantoon); fixed `R057` `_enter_attic_facing_right` ranking (`len(buf) + (12 if f8 else 0)`) so it never pays `+42f` just for facing-R.
  - Note: `S=2` Super-eye `R052` saves `-136f..-193f` locally (`591–648f`) but on `ws2` (`RNG=0x7232`) Phantoon capped at `E=117`, forcing `+139f` Energy farm in `R058`; unlocking `R045–R068` net requires either `E>=157` Phantoon seed or integrating `_attic_pb_volley` (`<=871f`) in `_plan_prkd_attic_fast`.
- **Next for v15 pass 3 (top remaining `bank zeni prkd_v15_pass2_rows` gaps: `R122 +274f`, `R052 +226f`, `R158 +189f`, `R066 +130f`, `R053 +120f`, `R100 +112f`, `R115 +107f`, `R131 +106f`, `R058 +102f`, `R128 +98f`, `R092 +97f`, `R074 +87f`, `R083 +83f`):**
  1. **Deterministic Mid-Game Campaign (`R070–R100`, `+559f` WR gaps across 7 deterministic rooms):** Attack `R100` Bat Cave (`+112f`, 1-cycle), `R092–R093` Cathedral Entrance + Cathedral (`+97f` + `+56f`), `R074` Below Spazer (`+87f`), `R083` Business Center (`+83f`, protecting `ice_gate_super`), `R070–R071` Red Tower + Skree Boost (`+65f` + `+59f`).
  2. **Wrecked Ship Coupled Campaign (`R045–R068`, `+578f` WR gaps):** Wire `_attic_pb_volley` (`gravity_run.py`) into `_plan_prkd_attic_fast` (`R058 +102f`) + pair with `R052 +226f` / `R053 +120f` / `R066 +130f` (checking full `R045–R068` net).
  3. **Lower Norfair & Ridley Polish (`R115–R132`):** Trim `R122` Ridley `0x1001` (`4,414f -> ~4,250f`, `-160f`), `R115` Worst Room (`+107f`), `R131` Single Chamber (`+106f`), `R128` Fireflea (`+98f`), and `R152–R153` (`+69f/+65f`, fix `prkd_fish_tank_to_everest_r23` depth-1 fail) while preserving `E>=105, S>=8, 0x1001` into `R158`.

## PRKD v15 · below 40:22 · 2026-12-21 (Verified **`40:49.22`** record — Pass 1, SUB-40:50!)

**Verified Record:** [PRKD v15 pass 1](STATUS.md) · **40:49.22** matched Ceres control → boarding (`146,953f` matched / `147,593f` ledger **`40:59.88`** — first sub-40:50 matched and first sub-41:00 raw ledger!, **`-129f` / `-2.15s` vs v14 pass 2**, **`-454f` vs v14 pass 1**, `v8 pass 1 -5,922f`, WR rooms `+1,872f` matched / `+2,512f` ledger). Power-on proof (`169,552f`, `credits_complete: true`, `proven: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v15/proof_v15_pass1.log` + `audit_v15_pass1.log`, snapshot `8790356fa40f…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons). Bank `prkd_v15_pass1_rows`, stem `speed_benchmarks/prkd_v15/prkd_v15_pass1_clean`. Strictly below `40:22.00` needs `≤145,319f` (**`-1,634f` / `-27.23s`** from v15 pass 1).

### Pass 1 landed infrastructure & coupled R122–R178 findings (`533` harness + `1,713` SM tests passing, `compileall` clean)

- **Multi-exit frontier racing & automated regression detection (`splice/bank.py`, `splice/__main__.py`, Items #3–#5):**
  - Added `bank race` (`race_window` + `prune_frontier`) to retain up to `width` diverse competitive exits across configurable decision rows (`122, 142, 158, 163`), race them through the downstream endpoint, verify continuous RAM reproduction, and export finalists.
  - Added `summarize_window_regressions` (peak lead, first row erasing the lead, largest giveback, and first inventory/beam/pose/RNG/gate divergence) wired into `--window-check`, `bank race`, and `window.json` (unit-tested against the `+80f` `R012–013`, `+257f` `R040–058`, and `+432f` `R073–083` fixtures).
  - Exposed multi-exit candidate providers reusing existing rollout sweeps in `combat/botwoon.py` (`play_botwoon_candidates`, adding `sba_s4_fast` + dynamic zero-pause `0x1001` 4-orb SBA scan + fixing the `f>=760` early-abort bug), `combat/draygon.py` (`play_draygon_candidates`, fixing `use_m_turrets` blocking fast Super TR+BR clears on 2-swoop setups and widening `sba_f` to `(1162, 1166, 1170, 1174)`), `combat/ridley.py` (`play_ridley_candidates`, raising `free_drops` pre-drop floor to `E>=105` and `target_supers=3` for `0xC5DA`), and `kraid/varia_return.py` (`play_kraid_candidates`).
  - Added `R082 -> R083` `ice_gate_super` (`S>=1`, `432f`) gate in `routes/economy.py` (Item #6).
- **Banked `v15 pass 1` wins (`R158..R202`, `-129f` vs `v14 pass 2`):**
  - `R158` Botwoon: **`1,353f`** (`-142f` vs v14 pass 2 `1,495f`, `sba_s4_fast` `E255/M3/S4/PB3, 0x1001`).
  - `R163` Draygon: **`2,916f`** (`-50f` vs WR, 2-swoop Blue-Suit, `E214/M4/S0/PB1` — preserved `PB=1` into Tourian!).
  - `R165` Colosseum: **`507f`** (`-3f` vs WR; isolated `_colosseum_bluesuit_spark` on `session.env` with explicit state save/restore).
  - `R169` Botwoon Hallway: **`445f`** (`-23f`, `-8f` vs WR); `R172` Mt. Everest: **`437f`** (`-3f`, `-37f` vs WR).
  - `R173` Red Fish Room: upgraded `_topup_red_fish_pipe` (`prkd_return.py`) to a parallel fastcore 2-stage `(wait_f, shoot_x, period)` sweep via `race_map` (recovering `-112f` from `975f -> 863f` on `S 0->3, E 29->84`). Also routed `S>=3, 68<=E<130` through the zero-HP `R171–R173` line (verified **`-197f` net**: `R171 405f` `-38f`, `R172 525f`, `R173 586f` `-244f` / `-63f` vs WR).
  - Tourian & Escape (`R189–R202`): `R189` `286f` (`-6f`), `R195` Mother Brain **`14,641f`** (`-59f`, `E=379`), `R201–202` **`-15f`**.
- **Verified findings on Item #2 (Ridley `0xC5DA` `0x1001` death-pause, saved in `prkd_v15_ridley_wo_rows`):**
  - All 36 rooms `R122–R157` now clear cleanly on `0x1001` (`R122` `4,414f` `+183f` exiting `E155/M4/S5/PB5`, `R123` `491f` `-31f`, `R124` `362f` `-85f`, `R151` `331f` `-25f`).
  - Zero-pause `0x1001` Botwoon (`sx=140, sf=60`) killed at **`frame 746`** (`~1,056f` total room time, ~`-300f` faster than v15 pass 1 `1,353f`), but died 30f later / rolled Energy-only drops (`E 23->243`) because `R124` bottom acid (`-36E`) + `R126` (`-47E`) + `R154` (`-57E`) left only `E=53` entering `R158`.
- **Next for v15 pass 2 (top remaining `bank zeni prkd_v15_pass1_rows` gaps: `R158 +328f`, `R052 +226f`, `R173 +214f`, `R066 +130f`, `R130 +125f`, `R053 +120f`, `R100 +112f`, `R115 +107f`, `R126 +107f`, `R058 +102f`, `R092 +97f`):**
  1. **Unlock `~1,056f` zero-pause `0x1001` Botwoon + `S>=3` 2-swoop Draygon (`-350f to -500f`):** From `prkd_v15_ridley_wo_rows` `R124` (`E=162, S=5, 0x1001`), keep `E>=130` through `R124`/`R126` (or `R142` `E>=150`) and recover `R128/131/132/141/152-153` on `0x1001`, so `R158` enters `E>=95, S>=6..8, 0x1001`, survives the `746f` kill with `S>=5..6`, and feeds `S>=3` 2-swoop Draygon → `586f` zero-farm Red Fish (`R173 -277f`!).
  2. **Early/Mid coupled campaign (Items #6–#10):** Attack `R045–R068` together (`R052 +226f` Basement/Phantoon scout, `R058 +102f` Attic early-PB enemy unlock, `R066 +130f` 0-PB blue hatch), `R070–R094` (`R074 +87f`, `R082–R083 +83f` protecting `ice_gate_super`, `R092–094 +153f`), and `R095–R100` (`R100 +112f` 1-cycle Bat Cave).

## PRKD v14 · below 40:22 · 2026-12-20 (Verified **`40:51.37`** record — Pass 2)

**Verified Record:** [PRKD v14 pass 2](STATUS.md) · **40:51.37** matched Ceres control → boarding (`147,082f` matched / `147,722f` ledger `41:02.03`, **`-325f` / `-5.42s` vs v14 pass 1**, `v8 pass 1 -5,793f`, WR rooms `+2,001f` matched / `+2,641f` ledger). Power-on proof (`169,681f`, `credits_complete: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v14/proof_v14_pass2.log` + `audit_v14_pass2.log`, snapshot `d8d488c93888…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons). Bank `prkd_v14_w3_pass2_rows`, stem `speed_benchmarks/prkd_v14/prkd_v14_pass2_clean`. Strictly below `40:22.00` needs `≤145,319f` (`-1,763f` from pass 2).

### Pass 2 bake-in summary (`prkd_v14_w3_pass2_rows`, `-325f` vs v14 pass 1; `533` harness + `1,690` SM tests passing)

- **Banked Wave 1–3 wins on real continuous entries (`R095..R202`, peaking `-621f` ahead of v14 at `R168`):**
  - **Upper Norfair / Speed / Wave (`R095–R105`, `-277f`):** `R095` `590f` (`-21f`), `R096` `423f` (`-22f`), `R097–R099` `715f/725f/538f` (`-46f`), `R100` `680f` (`-124f`), `R103` `730f` (`-20f`), `R104` **`693f` (EXACT WR TIE, `-41f`)**, `R105` `502f` (`-15f`).
  - **Lower Norfair (`R106–R136`, `-107f`):** `R118` `1,103f` (`-11f`), `R119` `867f` (`-6f`, `E195/S10`), `R120` `361f` (`-22f`), `R122` Ridley `4,231f` (`-25f`, `E150/M4/S3/PB5`), `R126` Wasteland Return **`1,008f` (`-66f`, `E=130`)** via clean `c27+dodge+blue_tunnel` (kept `R124` top route so `R126` stays `E=130` for `R142` Kraid `pit_eye`).
  - **Kraid / Varia / Maridia / 2-Swoop Draygon (`R142–R168`, `-237f` net):** `R142–R144` `1,490f/812f/287f` (`-37f`, `S=4/E=176` -> `R146` `S=8` -> `R158` `S=6`), `R158` `1,495f` (`+119f`, `0x1001`), `R159` `1,155f` (`-21f`), **`R163` 2-swoop Blue-Suit Draygon `2,910f` (`-254f`, `-56f` vs WR, `E=215`)**, `R165` **`507f` (`-25f`, `-3f` vs WR)**, `R166` `339f` (`-33f`), `R167` `396f` (`-12f`).
  - **Tourian & Escape (`R169–R202`, `+296f` giveback vs pass 1):** `R182` **`350f` (`-25f`, `-10f` vs WR)** and `R194` **`338f` (`-17f`)** banked; giveback came from `R173` Red Fish `+133f` (`E=29` post-crab-spark top-up), `R185–R188` `+34f`, `R195` Mother Brain `+89f` (`14,700f`), and `R201–R202` `+67f`.
- **Chain robustness fixes landed during Pass 2:**
  - `ice/business_to_gate.py`: raised `_MAX_DROP_DELAY` `24 -> 64` for Zeela Super drop robustness.
  - `combat/botwoon.py`: raised Wave SBA `max_fight_frames` `1_380 -> 1_650` so slower-entry SBA kills still exit in `0x1001`.
  - `combat/draygon.py`: generalized `can_2swoop_clear` (`st.super_missiles >= 2`, `keep_s = max(0, S - 2)`, `min_exit_missiles = 0`) so `S=3, M=5` clears all three turrets (`TR+BR+BL`) and fires the `2,910f` 2-swoop Blue-Suit kill (`-215f`).
  - `maridia/prkd_return.py`: tightened `R169` `drop_c44` `goal_x=(734, 760)` and beam cadence `f % 2 == 0` so `0x1001` Wave-only never misses the `c36` shot block (`-214f`).

## PRKD v14 pass 3 follow-up · 2026-12-20

**Choose the fastest route through the next expensive decision.** Keep a few different exits alive until we can measure what each buys. A room record earns a trial. Only elapsed frames from the same natural entry through the same downstream endpoint count toward the run. (Note: Pass 2 resolved experiment #1 below—reaching `R146 S=8`, `R158 S=6 0x1001` at `1,495f`, and transferring the `2,910f` 2-swoop Blue-Suit Draygon kill through credits—leaving `R173 +133f`, `R195 +89f`, `R201–202 +67f`, and the remaining experiments below as the Pass 3 / Wave 4 levers.)

### Ten experiments in priority order

1. **Recover the eighth Super at R146.** Fork the candidate at the real R142 entry. Race Kraid drop collection and Baby Kraid pickup paths through R159 with the same beam policy. Log the pickup cost, R157 stock and R158 kill versus harvest frames. Advance the best S≥6 Botwoon entry alongside the current S5 control through R178. Charge every pickup frame.
2. **Move the beam change upstream.** Cross the two stock paths with the existing Ridley death-pause option in `combat/ridley.py` and the current beam policy. Start at R122, verify actual equipped beams at R123, R158 and R163, then compare through R178 including menu time. Log missing combinations if natural drops differ. The [VOD review](research/zeni_multivod_strats.md) suggests this timing, but a free pause on the split timer still needs emulator verification.
3. **Let Botwoon return multiple viable finishes.** In `combat/botwoon.py`, retain the quickest clear, Wave SBA clear and stocked exit from the existing search. Its ranking gives Wave a 320f bonus and accepts a two-Super tier despite the three-Super comment. Replay finalists through Draygon and Red Fish. Use actual downstream costs to revise the ranking, including any R159 delay.
4. **Make the return decide the Draygon winner.** Race the two-swoop setup from `BrtygvDbT_A` against the best stocked clear. Check Blue Suit through R165, R166 exit pose and speed, E≥88 into R172, then compare Red Fish skip, one wave and refill through R178 with E≥65 and S≥2. Count the full R163–177 delta once.
5. **Automate the three known regressions.** Extend `splice/bank.py` window checks with configurable downstream endpoints. Use R012–013, R040–058 and R073–083 as fixtures. Report the first changed inventory, pose, beam or RNG state and the first row that erases the lead. Keep the baseline plus up to three distinct exits. Require the report to expose the +80f, +257f and +432f downstream losses from the session notes.
6. **Protect the Ice gate Super.** In `routes/economy.py`, flag an empty R082 exit and price it using the actual Zeela fallback in `ice/business_to_gate.py`. Compare carrying a Super from Below Spazer against replacing it near Business Center. Keep the fastest R073–084 path that clears the green door and preserves the next room. All 28 ledger R083 entries had a Super.
7. **Search Basement and Phantoon together.** R052 was +226f vs WR with just 9.28f standard deviation in the [pass 1 report](research/v14_all_rooms_report.md). In `ws_basement.py`, sample distinct eye-door timings inside the eight-candidate scout budget. Take the best few through Phantoon and R058 on both Noob Bridge entries. Compare time and PB stock through R066 before accepting.
8. **Optimize Attic for the last enemy unlock.** From R057 facing right, compare the early PB near frame 18 in `2YkZrf-i4zU`, frame 44 plus a diagonal missile, and the later four-kill control. In `gravity_run.py`, log slot 7 unlock and door-ready times separately. Keep only improvements through Kihunter that still fund R083.
9. **Buy one fewer Bat Cave cycle.** R100 ledger medians were 4.86s with S≥4 (23 samples) and 6.375s below it (4 samples). Test carrying extra stock through R095–099 while preserving blue speed. Compare one and two cycles through Wave Beam, then Ridley. Reject any saving lost to replacement farming or a slower fight.
10. **Batch small handoff wins.** Start with grounded R093→094, R115→116 moonfall and R152→153 grounded pink exit. In each existing skill, race the fastest door against the best successor pose. Test offsets 0, 3, 7 and 13 for reuse, then re-chain winners from the real predecessor through R100, R118 and R158 respectively. Re-rank remaining low-variance rooms against the new bank after each pass.

Use forked banks and dry windows for experiments. Record entry, strategy, total frames, exit stock, beams and first lost lead. VOD split times exclude transitions, so use them to choose trials and matched bank frames to score them. Promote only after the full chain, bank check, power-on assembly through credits and independent vanilla audit.

## PRKD v14 · below 40:22 · 2026-12-20 (Verified **`40:56.78`** record — Pass 1)

**Verified Record:** [PRKD v14 pass 1](STATUS.md) · **40:56.78** matched Ceres control → boarding (`147,407f` matched / `148,047f` ledger `41:07.45`, **`-141f` / `-2.35s` vs v13 pass 7**, `v8 pass 1 -5,468f`, WR rooms `+2,326f` matched). Power-on proof (`170,005f`, `credits_complete: true`, exact `640f` launch tail) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v14/proof_v14_pass1.log` + `audit_v14_pass1.log`, snapshot `f35dab5324f9…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons). Bank `prkd_v14_mb6813_rows`, stem `speed_benchmarks/prkd_v14/prkd_v14_pass1_clean`. Strictly below `40:22.00` needs `≤145,319f` (`-2,088f` from pass 1).

### Subagent wave 3: 2-Swoop Blue-Suit Draygon + Speed-Carry Contracts + LN/WS/Red-Cath Sprint (2026-12-20, `compileall` clean, `533` harness + `1,621` SM tests passing, `0` RAM writes)

1. **Maridia Bosses & Return (`R163–R167`, `v14_w3_maridia_rows`, `bank check --rows 163-167` PASS — `-327f` verified chained!):**
   - **`R163` Draygon (`combat/draygon.py`):** Landed the **2-swoop 2-PB Wave SBA Blue-Suit kill** at **`2,906f`** (`-258f` vs v14 `3,164f`, **`-60f` vs WR `2,966f`!**), `dmgs=3450+2550`, kill `@1,979f`, `E214/M1/S0/PB2`, `0x1001`, **`bs=4` preserved** (`intro_sba_x`, `fast_mid_sba`, `precharge_sba` during Spark #1 fall, relaxed `goop_r` `130 -> 110` when `max_goop_bx >= 450`, BL turret walk fix).
   - **Continuous Blue-Suit survival chain (`R163–R167`):** `R164` `334f` (`+0f`, `bs=4`) -> `R165` Colosseum **`507f`** (`-25f`, **`-3f` vs WR**, `E=90`) -> `R166` Halfie Climb Return **`340f`** (`-32f`, `prkd_return.py` raised Mochtroid scoop gate `E<115` when `S<3` + enforced **`pose=10, mx=2`** exit) -> `R167` Botwoon E-Tank Return **`396f`** (`-12f`, `E90/M1/S0/PB2`).

2. **Item-Room Predecessor Speed-Carry Contracts + Early/Tourian Polish (`v14_w3_contracts_rows`, `bank check` PASS — `-275f` vs v14 bank / `-123f` incremental vs Wave 2):**
   - **`R097–R099` Speed Booster (`norfair/to_speed.py`, `-56f` chained):** `R097` `720f` (`-1f`, unspin + 1f dash-carry band) -> **`R098` `713f` (`-36f`, EXACT WR TIE!)** -> **`R099` `535f` (`-19f`, `-4f` vs WR!)**, `E256/M1/S0/PB2`.
   - **`R103–R104` Wave Beam (`wave/double_to_wave.py`, `-39f` chained):** `R103` `752f` (`+2f`, airborne Super pre-select + Y-cancel grounded `sel=0, vx=1, mx=2` run-in) -> **`R104` `693f` (`-41f`, EXACT WR TIE!)**, `E295/M3/S7/PB4`.
   - **`R142–R144` Kraid → Varia (`kraid/varia_return.py`, `-133f` chained):** `R142` `1,392f` (`-106f`, **`-66f` vs WR**, grounded rear-sill run-out) -> `R143` `814f` (`-12f`) -> `R144` `287f` (`-15f`, **`-19f` vs WR**), `E104/M5/S4/PB4`.
   - **`R040–R041` Noob Bridge (`brinstar/ghz_to_red.py`, `-30f` chained):** **`R040` `592f`** (`-33f`, **`-8f` vs WR**, mid-air Super X gate `1290 -> 1230`, both Cacatac Supers preserved `E94/M5/S4/PB0`) -> `R041` `647f` (`+3f`).
   - **`R194` Rinka Shaft (`tourian/metroid_rooms.py`, `-17f`):** **`338f`** (widened mid-air diagonal-down Super + grounded arm-pump, `E399/M15/S7/PB5`).

3. **Lower Norfair (`v14_w3_ln_rows`):**
   - **`R126` Wasteland Return (`prkd_escape.py`):** **`1,008f`** (`-66f` vs v14 `1,074f`) with **`E=123` (`+40 HP` vs v14 `E=83`!, `M2/S2/PB3`)** via clean `c27` ledge clear + `no_damage=True` morph-dodge past `0xDA3F` + blue-tunnel + acid braking.
   - **`R130` Three Musketeers (`prkd_escape.py`):** **`1,036f`** (`-15f`, `E=57`) with `boost_floor=100` unlocked on the `R126–R130` chain (`R128` `leg3_top` hole trap fixed to `goal_x=(310, 368), goal_y=(95, 142)`, recovering `~107f` -> `~595f`).
   - **`R118` Wasteland (`prkd_gauntlet.py`):** **`1,103f`** (`-11f`, `E88/M3/S6/PB1` preserved; tighter `kzan_top`, `e9` landing, early unmorph + pre-selected Super).
   - **`R116` Amphitheatre (`prkd_gauntlet.py`):** Landed carried door-moonfall drop handler (`-62f` drop / `-42f` net when `R115` exits moonfalling). `R109` E0 skip tested & reverted (concurrent with 62f fall + free `+1 PB`).
   - **`R132` Bubble Return (`business_frog.py`):** Added `standing_bonus=12.0` to take standing exits into `R133` (`-14f` in `R133`) whenever net-positive.

4. **Wrecked Ship & Red Tower → Cathedral (`v14_w3_attic_rows`, `v14_w3_red_cath_rows`):**
   - **`R057` Facing-RIGHT Attic Handoff (`wrecked_ship/gravity_run.py`):** Fixed Wave 2's left-approach failure via `_enter_attic_facing_right` (rollout `R+A` turn-back `1..8f` before door) + widened `_SHAFT_E1_FAST`; verified **`986f` (`0f` overhead, `facing=8`)** on real v14 `R057`.
   - **Attic PB & `R047`/`R052` Exact Physics Mapped:** Proved 0-shot, 0-damage 4-enemy PB wipe (`{s0,s10,s4,s6}` dead at `x=1248..1251, f=62..75`, `S=9->7`); identified why PB@f=66 delays `s7` unlock (`f=300..320`, vs fixed `293f` door) so `<=871f` needs either `2YkZrf-i4zU`'s `f~18` PB + `s4/s6` handling or `f=44` PB + diagonal `s6` Missile + `R053 E>=165`; mapped `R047` `chunk=3` climb fix (`696f -> ~625f`) and `R052` `ws_basement.py:663` 8-candidate doppler scout cap.
   - **`R073–R074` (`spazer/collect.py`, `spazer/drop.py`, `bank check R70–74` PASS):** **`-6f` net chained** (`R073` `687f` `-10f` grounded `c29` handoff; `r74_top` `-64f`, `S=2` preserved).
   - **`R079` Business Center (`kraid/collect_hijump.py`):** `940f` (`-2f`; mapped `search_moonfall_start(..., play_drift=True)` for the full `-45..60f` elevator moonfall).
   - **`R092–R094` (`norfair/rising_tide.py`):** Re-verified `R092=535f` (`-24f`, grounded `p=9`); proved grounded `R093` exit immediately cuts `R094` Lava Tunnel from `709f -> 676f` (`-33f`, with another `-35f` in `exit_1` unspin-shoot at `x=1180`, keeping `cathedral_fast_h2` `max_damage=45`).

5. **Cumulative Verified Room Savings Now in Code (Real v14 / Chained Entries):**
   - **~-1,160f+ (~19.3s) already landed on real v14 entries** without Attic PB or `0x1001` Botwoon (`R012 -23f`, `R040–41 -30f`, `R073–74 -6f`, `R092 -24f`, `R095 -21f`, `R096 -32f`, `R097–99 -56f`, `R100 -162f`, `R103–104 -39f`, `R114 -44f`, `R118 -11f`, `R120 -10f`, `R124 -85f`, `R126 -66f`, `R130 -15f`, `R142–146 -161f`, `R151–154 -47f`, `R163–167 -327f`, `R182 -25f`, `R194 -17f`), ready for a **PRKD v14 Pass 2 full re-chain (`R012..R202`)** targeting **~40:37–40:40**, followed by Wave 4 (Attic PB `<=871f` + `0x1001` Botwoon `<=1,025f` + `R079`/`R093–94`/`R115→116`/`R152→153` surgical levers) to break **40:22**!

### Subagent wave 2: Item-pickup ROM/VOD proof + All-Rooms Match/Beat Sprint (2026-12-20, `compileall` clean, `1,621 passed, 0 failed`)

1. **Item Pickup Dismissal — Proven in `rom.sfc` & WR VOD (`NmMx9s-77Qo`):**
   - Disassembled `$85:8490..$85:84B4` in `rom.sfc`: every item message box runs an **unconditional 360f loop** (`LDX #$0168` / `DEX` / `BNE $8493`) with **zero controller reads** (`+20f` open + `19f` close = **399–400f**, matching Zeni's WR ticker `Lag: 400'`). At `$85:84AA`, it reads raw held `JOY1` (`$4218/$4219`), so holding any button closes on the exact first frame (mashing does not shorten the 399f box or 165f suit sequence).
   - **Landed shared fix:** `controller_common.py:wait_item_box` now holds continuously (no 1f odd-frame miss from 2f tapping) and accepts `suit_buttons` (and `basic_moves.py:dismiss_item_box` accepts `suit_buttons`) so suit animations exit facing the exit door (`pose=37` instead of `pose=155`).
   - **Real cause of the +187f across the 5 item rooms** (entry speed carry + immediate orb shot + pre-pickup turnaround) — **proved & landed:**
     - `R104` Wave Beam (`wave_to_double.py`): `734f -> 716f` (`-18f` real v14) and **`693f` (EXACT WR TIE!)** with grounded running-right beam entry from `R103`.
     - `R098` Speed Booster (`speed_return.py`): `749f -> 740f` (`-9f` real, `-55f` vs prior code) and **`704f` (-9f vs WR, beats Gold!)** with dash carry from `R097`.
     - `R143` Varia Suit (`varia_return.py`): `826f -> 821f` (`-5f` real) and **`806f`** (`+4f` vs WR) with grounded running-right entry from `R142`.

2. **Verified Landed Room Wins (Real v14 / Chained / Target-Entry):**
   - **Early / Kraid / Tourian (`-184f` real+chained / `-352f` w/ R183 `0x1007`):**
     - `R012` Landing Site (`early_spine.py`): **`1,046f`** (`-23f` vs v14, **`-10f` vs WR**, beats Gold!).
     - `R142` Kraid (`combat/kraid.py`): **`1,390f`** (`-108f` vs v14, **`-68f` vs WR**, **`-9f` vs Gold!**), `E104/M5/S4/PB4`.
     - `R145 → R146` Kraid Eye → Baby Kraid Return (`tas_rooms.py`): **`316f`** (`-4f`, standing exit) → **`437f`** (`-24f`, **EXACT WR TIE!**).
     - `R182` Statues Hallway (`tourian/entry.py`): **`350f`** (`-25f` vs v14, **`-10f` vs WR**, **`-8f` vs Gold!**).
     - `R183` Statues Room: **`3,197f`** (`-168f`, **`-136f` vs WR**) once entering with `beams=0x1007`.
   - **Lower Norfair (`-129f` real, both beating Gold!):**
     - `R114` Pillar Room (`lower_norfair_approach.py`): **`378f`** (`-44f` vs v14, **`-19f` vs WR**, **`-11f` vs Gold!**).
     - `R124` Plowerhouse Return (`prkd_escape.py`): **`363f`** (`-85f` vs v14, **`-29f` vs WR**, **`-3f` vs Gold!**), `E104/M2/S2/PB4`.
   - **Maridia (`-114f` chained / `-135f` w/ R166 `mx=2` handoff):**
     - `R151` Maridia Tube (`maridia/entry.py`): **`337f`** (`-20f`).
     - `R153` Fish Tank (`maridia/main_street.py`): **`357f`** (`-38f`, door hit `145f` beating WR `149f`; works on both `0x1007` & `0x1001`).
     - `R154` Mt. Everest (`maridia/entry.py`): **`469f`** (`-3f` chained from new `R153`).
     - `R165` Colosseum Return (`maridia/prkd_return.py`): **`507f`** (`-25f`, **`-3f` vs WR**).
     - `R166` Halfie Climb Return (`maridia/prkd_return.py`): **`325f`** standalone (`-47f`, **`-9f` vs WR**), `339f` chained.
     - `R167` Botwoon E-Tank Return (`maridia/prkd_return.py`): `399f` (`-9f` dead-stop) / **`378f`** (`-30f` chained from R166 `pose=10, mx=2`; `R166+R167 = 703f` vs WR `702f`).
   - **Red Tower / Business / Wrecked Ship:**
     - `R083` Business Center → Ice Gate (`ice/business_to_gate.py`): **`382f`** (`-94f` vs v14, **`-11f` vs WR!**) when entering with Zeni stock `S>=4`.
     - `R092` Cathedral Entrance (`rising_tide.py`): verified **`535f`** (`-24f`, grounded `p=9 f=8` exit).
     - `R095` Bubble Mountain (`_to_bat_cave_mid.py`): **`590f`** real `S=1` (`-21f`) / **`583f` (EXACT WR TIE!)** with Zeni `S=6`.
     - `R044` Alpha PB (`~818f` when `E>=70`), `R052` WS Basement (`587f/591f` on `S>=2`, `-193f`), `R057` facing-right Attic handoff (`ready=_attic_facing_right`), `R068` 0-PB blue-door drop (`ocean_return.py`) landed (R047 regressed 2-leg split reverted back to single-leg `climb_spec`).

3. **Key Predecessor Contracts & Remaining High-ROI Targets Before Re-Chaining:**
   - **Wrecked Ship / Attic PB (`R044–R068`):** Verify `R057` `f=8` exit (`<=986f`), build `R058` Attic 1-PB + 1-shot `s6` wipe (`<=871f`, `S>=7` exit — unlocks `R083` `382f`, `R095` `583f`, `R074`, `R092`, `R096`, `R100`), verify `R052` final tightening (`~570–587f`), and trim `R047` floor-PB wait.
   - **Red Tower → Cathedral (`R070–R094`):** Fix `R070` moonfall clip (`-65f`) + right-speed exit unlocking `R071` (`-50f`); `R073` grounded `c26` handoff unlocking `R074` (`-80f`); `R079` left-side drop (`-50f`); `R082` plinth unmorph (`-40f`); `R093` hitless + grounded exit (`-55f`); `R094` upper-platform beam (`-60f`).
   - **Lower Norfair (`R106–R133`):** `R109` skip E0 when `PB>=4` (`-45f`); `R116` moonfall entry (`-40f`); `R118` faster entry + pre-selected Super on `e9` (`-85f`; proved `e9` 112f timer is solid — cannot fall morphed through it); `R126` Stage 0 `0xDA3F` dodge (`-80f + 40 HP`, unlocking `R130` `boost_floor=100` for `-150f`!); `R132` standing exit (`-12f` into `R133`).
   - **Maridia & Bosses (`R152–R174`):** `R152→R153` grounded `y=651` pink handoff (`-40f`); `R158` zero-pause `0x1001` Botwoon (`1,135f -> <=1,025f`); `R163` 2-swoop Draygon closeout (`~2,860f`, `-300f`); `R166` enforce `pose=10, mx>=2` selection (`-21f` in `R167`).
   - **Entry speed contracts for item rooms:** `R097 -> R098` (`vx>=1.5` -> `704f`), `R103 -> R104` (grounded `sel=0, vx>=1.5` -> `693f`), `R142 -> R143` (grounded `vx>=1.5` -> `806f`).
   - **Tourian / Early finish (`R026/R035/R036/R040/R042/R189/R191–194`):** `R194` mid-air Super (`-30f`), `R189` right-facing Hopper boost (`-20f`), `R192–193` pre-selected Super & explode-shoot (`-45f`), `R026` beam intro (`-25f`), `R036/R040` mid-air Supers (`-50f`).

### Subagent wave 1 findings & landed code (2026-12-20, `compileall` clean, `1,622 passed, 0 failed`)

1. **Attic PB Route & Early Economy (`R044–R068`, `v14_sub_attic_pb_rows`, `bank check R44–51` PASS):**
   - **Root cause of why Attic PB previously failed (1,051f vs Zeni 836–871f):**
     1. In `v14_mb6813_rows`, `R057` WS Main Shaft exits into `R058` Attic **facing LEFT (`facing=4`, `cam_x=1024`, right edge `1280 < 1423`)**, leaving `s6 (x=1423)` **asleep off-screen** until the PB hits it at `f=185`. In ShinyZeni's `9.09s` Gold (`2YkZrf-i4zU`), he enters **facing RIGHT**, wakes `s6` immediately so `s6` flies west into the PB blast, tags `s4`/`s6` with 1 shot during the `f=49..78` fire window (before the `f=80..254` projectile lock), and **ALL FOUR east/center enemies (`s0, s10, s4, s6`) die to the single PB** while Zeni is already sprinting west (`f=240` at `s7` → `~836f` total, **-35f vs WR**).
     2. `gravity_run.py:1246` previously hardcoded `res_pb = min(4, pb0)` (forbidding PB spend) AND `alpha_pb_escape.py:175` gated `R047` floor-hatch unlock (`$D8B1 & 0x40`) at `power_bombs >= 5` instead of `>= 4` (never firing because R046 spends 1 PB!).
     3. Confirmed `R051` pit blocks `((67,106)..(75,112))` are all `0xC` shootable blocks: Zeni uses 1 regular bomb at `(74,109)` + down shots (**0 PB**).
   - **Landed:** Lowered `R047` hatch unlock to `PB>=4` (`alpha_pb_escape.py`), unlocked `res_pb = min(2, pb0)` when hatch unlocked (`gravity_run.py`), strengthened `E>=165` Phantoon scoring (`ws_basement.py`, `combat/phantoon.py`).
   - **Next (highest priority):** Make `R057` (`play_prkd_west_super_to_attic`) enter Attic facing **RIGHT**; implement the `1 PB + 1 shot` 4-enemy east wipe + tight west sprint (`≤871f`, target `~838f`) in `_plan_prkd_attic_fast`; trim `R047` floor-PB climb (`696f -> ~612f`); finish chaining `v14_sub_attic_pb_rows` `R052–R068` (`R052` Super-eye `-180..226f`, `R058` PB Attic `-100..135f`, `R066` 0-PB blue hatch `-130f`) and check `R069–R094`.

2. **Upper/Lower Norfair & Wasteland Return (`R095–R126`, `v14_sub_norfair_rows`, `bank check R95–126` PASS):**
   - **Landed & verified in code (`-278f` standalone):**
     - `R126` Wasteland Return (`prkd_escape.py`): **`1,000f` vs `1,074f` (`-74f`)**, exact same `E83/M2/S2/PB3` exit (`trigger_e11` split, `r16` fuse-probe pre-jump, fast blue-tunnel exit at `x>=1326` + immediate unmorph Wave Beam `direct_door` cutting door leg `122f -> 63f`). Chains continuously through `R158` at **`-80f` cumulative** (`prkd_v14_p2_try_rows`, keeping `585f` `R157`).
     - `R100` Bat Cave (`speed_return.py`): **`642f` vs `804f` (`-162f`)** (2-wave PB-prioritized farm, `E281/M1/S7/PB3`).
     - `R096` Bat Cave (`speed_return.py`): **`413f` vs `445f` (`-32f`)** (+2 HP cleaner).
     - `R120` Plowerhouse (`prkd_gauntlet.py`): **`373f` vs `383f` (`-10f`)** (earlier Wave door shot).
     - `R115` Worst Room (`prkd_gauntlet.py`): fixed `_worst_left_open` uncaught `TimeoutError` inside `race_map`.
   - **Next:** Re-chain `R096–R126` to bank the `-278f` through Ridley; dodge/shoot `0xDA3F` in `R126` Stage 0 (`-60..80f` more + 40 HP); fix `R118` `kzan_boost` early unmorph (`y < 604`, `-80..90f`).

3. **Maridia Zero-Pause Botwoon & 2-Swoop Draygon (`R137–R175`, `v14_sub_maridia_rows`, `bank check R137–175` PASS):**
   - **Landed:**
     - `R153` Fish Tank (`main_street.py`): fixed `enemy0_x > 114` for `0x1001` non-Ice (`456f` 0-damage on `0x1001`, `394f` on `0x1007`).
     - `R158` Botwoon (`combat/botwoon.py`): fixed `harvest_after_wall=False` early exit & expanded `0x1001` zero-pause grid → **`1,135f` (`-241f`!)** when entering with `0x1001` from Ridley death-pause.
     - `R163` Draygon (`combat/draygon.py`): fixed Blue-Suit ledge pre-shoot (`3,156f`, **`-8f`**, `E=221`, Blue Suit preserved). Proved exact 2-swoop 2-PB physics (`sba1@(290, 1140)` → `hp1=3,150, ccc=0`, simultaneous short-charge + SBA keeps `sp=142` armed, down to `900 HP` left).
   - **Next:** Raise `R166` Mochtroid scoop gate in `prkd_return.py:279` from `E<88` to `E<115` when `S<3` (avoids `+108f` `R173` refill penalty); enable `0x1001` death-pause in `ridley.py` + chain `R122–R158` (`-241f` in Botwoon); close final `900 HP` on 2-swoop Draygon (`-260..-320f`).

4. **Red Tower → Ice → Cathedral (`R069–R094`, `v14_sub_ice_cath_rows`):**
   - `R092` Cathedral Entrance (`rising_tide.py`) shaved **`-24f`** (`535f`, `PB=2`) and `R094` shaved **`-8f`** (`701f`), but `R092` exited spinning (`pose=25`), regressing `R093` Cathedral `+79f`. Fix `cathedral_entrance_fast_door` to exit grounded, then tackle deterministic `R070/R071/R074/R083` (`+294f`).

### Pass 1 summary (`prkd_v14_mb6813_rows`, `-141f` vs v13 pass 7)

- R127–132 gained 239f with lag-synced reuse and a six-frame door trim at Single Chamber. Kept the 585f R157 hallway for Botwoon. Red Fish supplied two Supers for the ship skip. Tourian began 259f ahead with zero missiles. R188 exited 237f ahead at E399/M15/S10/PB5. Dust Torizo and Big Boy cost 34f.
- R195 won with a **9f** safe dodge at tx=212, dx=214 in the 29-way race (14,611f, +78f vs pass 7), leaving 125f in hand. R196–202 gained another 16f. Clip at `recordings/speed_benchmarks/prkd_v14/return_comparison.mp4`.

## PRKD v13 · below 40:22 · 2026-12-19 (Verified **SUB-41 `40:59.13`** record — Pass 7)

**Verified Record:** [PRKD v13 pass 7](STATUS.md) · **40:59.13** matched Ceres control → boarding (`147,548f` matched / `148,188f` ledger `41:09.80`, **`-357f` / `-5.95s` vs v13 pass 6**, `v8 pass 1 -5,327f`, WR rooms `+2,467f` matched / `+3,107f` ledger). Power-on proof (`170,147f`, `credits_complete: true`) and independent vanilla ROM audit BOTH **PASS** (`recordings/speed_benchmarks/prkd_v13/proof_and_audit_v13_pass7.log`, snapshot `8e2af317cf7c…`, `0L/0W/0D`, `0` detours, `202/202` skill rows, `0f` stored buttons). Bank `prkd_v13_pass7_rows`, stem `speed_benchmarks/prkd_v13/prkd_v13_pass7_clean`, MP4 `recordings/speed_benchmarks/prkd_v13/prkd_v13_pass7_clean.mp4`.

| Ceres control → first boarding pose, nominal 60 fps | Frames | Saving from v13 pass 7 |
|---|---:|---:|
| [Verified v13 pass 7](STATUS.md) · **40:59.13 (SUB-41)** | 147,548 | — |
| Strictly below 40:22.00 | ≤145,319 | ≥2,229 |
| Beat the matched Zeni video estimate | ≤145,080 | ≥2,468 |

### Pass 7 landed fixes (`-357f` vs Pass 6, re-chained continuously `R105–202`)

- **Lower Norfair (`R105–122`, `-126f`):** `R105–109` reclaim (`-123f`), live `R116` (`-78f`), `prkd_gauntlet.py` deeper `R117` `upper_hunter` handoff (`goal_y=(528, 558)` recovering `118f` -> `1170f`, `-2f`), Pass 6 `R118` reuse (`+0f`), and a 3f `R121` door phase wait aligning Ridley RNG (`R122` `4256f`, `+8f`).
- **LN Escape → Maridia (`R123–175`, `+50f` -> `-76f` cumulative):** Capped `R124` Plowerhouse `max_damage=10` when `E<165` and tightened `R130` `exit_floor=50` + `p32/p40` clean phase shifts (`prkd_escape.py`, `-108f` on `R130`); added grounded-exit bonus + dip guide to `R131` (`business_frog.py`, unlocking `644f` `R132` and Pass 6 reuse across `R133–141` & `R144–153`); added `M>=5` drop scoring in `combat/kraid.py`; fixed `R154` Mt. Everest west-spark takeoff (`entry.py`, `-8f`, `470f`) and `R167` `rollout_env` `NameError` (`prkd_return.py`); tuned `combat/botwoon.py` (`R158` `-6f`) and removed `S>=3` gating on `E>=183/210` in `combat/draygon.py` (recovering `236f` across `R163–175`, exiting `E77/M2/S2/PB2`).
- **Tourian → Ship (`R176–202`, `-281f` -> `-357f` total):** `R176–184` (`-138f`, entering `R185` with `M=1` preserved), `R185–188` (`+49f`, full `E399/M15/S10/PB5`), `HOPPER_WEST` arm-pumps in `tourian/searched.py` (`R189` `292f` `+0f`, `R190` `-9f`, `R191` Big Boy **`-114f`** `1528f`), expanded `combat/mother_brain.py` MB2 race to 24 stances (`R195` **`14,533f`**, **`-28f`**, WR `-231f`), live `R196` (`-7f`) + Pass 6 `R197` (`+0f`) + wider `R198` `escape_room3_any` (`combat/escape.py`, `444f`), `R201` (`-8f`, `660f`), and `R202` Landing Site (`-51f`, `776f`).

### Earlier Gemini continuation trials · 2026-12-19 (superseded by Pass 7)

**Pass 6 remains untouched at 41:05.08.** Checked candidate export (`--export-bank` / `window.json`), `metroid_search.py` `rollout_env` + `zero_missiles` single-`SELECT` combos, and `prkd_gauntlet.py` `_drop_race_cost` landed and passed (`compileall` clean, `1,621` game unit tests, `8` bank ROM tests). All continuations below were verified continuously with `--window-check --export-bank` into `scratch/p7_*_rows` (logs under `snes/super_metroid/logs/p7_probe/`).

| Consumer-verified window (from Pass 6 entry) | Net vs Pass 6 | Checked scratch bank(s) & key outcome |
|---|---:|---|
| **Ridley (`R105–122`, S7 + live R119)** | **−55f** | `p7_r105_109_reclaim_rows` (−123f) → `p7_r110_118_p6donor_rows` (+38f: `R110–115 +0f`, `R116 −78f`, `R117 +116f`) → `p7_r119_122_s7_live119_rows` (+30f: live `R119 +19f` restores `S10/M5`, `R122` Ridley **−34f** `4214f`, `E168/M2/S2/PB5`). Escape `R123–127` (`p7_r123_127_from_s7_rows`): `+18f` → **−37f across `R105–127`** (`E88/M2/S2/PB4`). |
| Ridley (`R105–122`, S7 + Pass 6 R119 donor) | +203f | `p7_r119_122_from_p6donor_rows`: Pass 6 `R119` tape exited `S9` → `S8` into Ridley (`R122 +280f`, `4528f`). Rejected. |
| Ridley (`R105–122`, S8 before R118) | +40f | `p7_r117_122_s8_rows`: `_drop_race_cost` took the 8f `S8` drop at `R117` (`+7f`), exiting `R118` at `RNG=0x3E88`; `R119` rolled `+100 HP / S9` instead of `S10/M5` (`R122 +97f`, `4345f`, `E191/M2/S1/PB5`). |
| Ridley (`R116–122`, Norfair donor ≤R118) | **−52f** | `p7_r116_122_norfair_rows`: from Pass 6 `R116`, Norfair donor gave `R116 −74f`, `R117 +7f` (`1179f`, **109f faster** than live `R117`), `R118 +0f` (`E89/S6/RNG=0x2821`), then live `R119–122` killed Ridley in `4198f` (**−50f**, `E134/M4/S3/PB4`). Did not stack on `R105–109` because live `R115` shifted `samus_y 386→381` (`p7_r116_122_from_r105_norfair_rows`). |
| **Kraid → Botwoon (`R128–158`)** | **−61f** | `p7_r128_131_reclaim_rows` (−150f; live `R131` = donor `1020f` `+46f` because `door_boost` missed, exiting `pose=82`) → `p7_r132_146_live142_rows` (+103f: `R132 +56f`, `R133–141 +0f`, `R142 +37f`, `R143 +12f`, `R146 −2f`, **`E156/M2/S8/PB4`**, 0 gate misses → **−47f** at `R146`) → `p7_r147_158_from_live142_rows` (**−14f**: `R147–157 +0f` with `S6/PB3` verified at `R157`, live `R158` Botwoon **−14f** `1362f`, `E239/M4/S4/PB2`). |
| **Tourian (`R176–188`, `zero_missiles` fix)** | **−119f** | `p7_r176_184_live_rows` (**−139f**, `M 1→0` confirmed required by 0-Missile probe, beams restored `0x1001→0x1007` at `R183` in `230f`) → `p7_r185_188_zm_rows` (`+20f` vs `+115f` before `zero_missiles` single-`SELECT` combos — **95f recovered**: `R185 +33f`, `R186 +8f`, `R187 +6f`, `R188 −27f`, exiting **`E376/M15/S10/PB5`**). |

**Why no Pass 7 chain yet (and the two surgical unlocks for sub-41):**
- Across all three consumers, the best independent continuations sum to **−235f** (`−55f` Ridley + `−61f` Kraid/Botwoon + `−119f` Tourian; `−217f` including `R123–127` `+18f`) — **71–89f short** of the **306f** needed for sub-41.
- Two local regressions inside these exact windows account for **~211f**; fixing either one clears sub-41 before even starting the `R045–094` (+1,292f) campaign:
  1. **Lower Norfair `R115/R117` (~109f):** either keep `R115`'s exit at `samus_y=386` so Norfair's `R116–118` (`1179f` `R117`) stacks on top of `R105–109` (`~−165..−175f` across `R105–122`), or tighten live `R117` (`1288f` → `~1179f`).
  2. **Single Chamber / Bubble `R131–132` (~102f):** recover `R131` `door_boost` (`+46f`) and a grounded exit (instead of `pose=82`, which broke Pass 6's `R132` donor for `+56f`), raising `R128–158` from `−61f` to `~−163f`.

### Gemini handoff · 2026-12-19 · start with checked windows

**Pass 6 remains the record.** At nominal 60 fps, matched Ceres control → boarding needs **306f** to break 41:00 and **2,586f** to break 40:22. A 305f gain ties 41:00. Keep the raw ledger and matched clock separate. No new bank or full run was made here.

#### Reproduce the short comparisons

Run at repo root. These are dry runs. Logs from the probes are local under `snes/super_metroid/logs/p7_probe/`.

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
B="uv run python -m super_metroid.splice bank"
P=prkd_v13_pass6_rows
W=prkd_v13_w4_reclaim_rows
N=prkd_v13_w4_norfair_rows
$B chain "$P" 105 109 --window-check --reuse-from "$W" --reuse-from "$P"
$B chain "$P" 128 131 --window-check --reuse-from "$W" --reuse-from "$P"
$B chain "$P" 176 178 --window-check
$B chain "$P" 176 185 --window-check --jobs 8
$B chain "$P" 116 119 --window-check --reuse-from "$N" --reuse-from "$P" --reuse-through 118
$B diff prkd_v13_pass6_bad_rows "$P" --rows 100-158
```

`splice/bank.py` now checks that the baseline and requested donor ranges replay continuously through the successor entry before solving. `--reuse-through` bounds the donor range and forces live solving after it. Omit reuse when measuring the skill itself. `--window-check` also replays the candidate buttons from the same start and compares RAM with its own recorded exit at **every** row. A mismatch raises. Check cumulative frame deltas, lost stock, changed equipment, speed, pose, RNG and NEW-MISS warnings separately. A passing replay can still be slower or leave a worse state. Use exact PRKD spans ending before R202, offset zero, no writes. For robustness, repeat from other banks and use ordinary `chain --offsets` separately.

| Pass 6 natural entry | Local result vs Pass 6 | Decision |
|---|---:|---|
| R105–109, reclaim + Pass 6 donors | −123f | E277/M3/S7/PB5, RNG changed. Solving all skills saved 125f but left E265. Prefer the 12 HP until tested through R118. |
| R128–131, same donors | −150f | R130 showed −196f cumulative, then R131 returned 46f. E83/M2/S1/PB3 matched, movement and RNG changed. Score through Kraid. |
| R176–185, live skills | −89f | R176 494→394f, R177 −16f, R178 −11f with speed counter 4 and ship skip. The lead reached 139f at R184. Metroid 1 gave 50f back and exited E79/M4/S7/PB5 vs E74/M11/S5/PB2. Test R186–188 on this exit. |
| R116–119, reuse through R118 only | −47f | At R118 the lead was 67f with +21 HP and −1 Super. Live Metal Pirates paid 20f to restore S10 and leave E216/M5/S10/PB1 (+41 HP). Check R120–122 before including. |

**Sub-41 first.** The first three independent windows total 362f of local savings, leaving only 56f of tolerance if combined. This is a screening budget. Each starts from a different Pass 6 state. Do not add R183 twice or count a speculative pause saving. In `routes/rooms/tourian/entry.py` the new R176 right-wall race tests three upward shot timings and three west door timings. Pass 6 wins at +1f and door frame 10 with a Missile on frame 40. The west sprint now uses isolated rollouts. R176–178 alone saved 127f on Pass 6 with the last Missile spent, and 1f on Pass 5 with R176 still at 394f. Preserve the beam search for missed entries.

**Limit Norfair reuse to verified rows.** `bank check prkd_v13_w4_norfair_rows --rows 115-121` found **246 RAM bytes** different at R119→120. Its R115 tape is 992f. The current live skill produced 962f and then R116 took 1,026f. This ordinary R115–118 dry run saved 82f and ended at E89/M3/S6/PB1, RNG 0x2821. Repeat with `--window-check` through R122 to test the full cost. Only reuse this donor through R118 from that interval. R108 and R130 reclaim tapes individually missed their target rooms from the unmodified Pass 6 entries, yet both worked after their actual donor prefixes. This is why the check covers groups.

#### Implementation order for Gemini

1. **Protect the R105 and R128 gains.** In `splice/bank.py`, let a checked dry run export its per-row results and candidate buttons to a fresh scratch bank with explicit verified bounds. Never inherit a stale suffix as verified. Include the source bank, entry RAM identity, donor or skill used, cumulative delta, economy, equipped beams, speed counter, RNG and first changed gate. Reject mismatched entries on resume. Test a deliberately stale boundary, a faster donor that spends stock and a changed entry that requires live solving. Until then use existing bank forks and verify each partial write with `bank check`.
2. **Compare continuations from the same entry.** Race donor and live skill alternatives through the next resource consumer, retaining both when one is faster and the other leaves better stock. Start R105–118, R128–146 and R176–188 separately. Preserve R117 E≥100/PB≥1. Compare S8 before R118 with the S7 line that recovers at R119. Include R115–116 only if the continuation through R122 beats the protected line. Inspect `prkd_gauntlet.py` drop scoring. On R176 check the last Missile trade through Metroid 1 and restore beams by R185. Move remaining live restore probes in `metroid_search.py` onto `rollout_env`. Keep the 89 catalog overlaps until comparisons demonstrate equivalent progression and exit quality for their actual loadouts.
3. **Enforce stock where the route spends it.** The bad bank gains 125f at R100 but loses 273f at Ridley. R100 M3/S9 and R142 S4 are new warning-only checkpoints in `routes/economy.py`. R146 now targets **S8** because R149 and R155 each spend one. The failed bank goes 3→7→6→5 at R142/146/149/155 and enters R158 one short. Pass 6 goes 4→8→7→6. Test alternate farming at R142/146 and actual S6 at R157. If the spending changes, update the budget. These warnings describe linked risks, so avoid summing estimated penalties.
4. **Budget the second target by contiguous spans.** Reproduce with `$B zeni "$P" --rows 45-94 --top 10` and change the bounds. The matched gaps vs WR are R001–044 −661f, R045–094 +1,292f, R095–131 +1,725f, R132–175 +1,041f, R176–202 −573f. The middle loses 4,058f net. Recovering 2,586f there would require about 64% while holding both ends. These are reference gaps, not guaranteed savings. After the sub-41 trials prioritize R045–068 Super-eye and Attic together (+609f), then the overlooked R069–094 (+683f, especially R092/074/083/070/071), Lower Norfair and R147–158 (+574f). Compare the **whole** Ridley pause → Fish Tank → Botwoon trade, including the measured 168–171f Ridley pause cost. Require a new Draygon line to survive R165. Defer broad seed scans until the skills handle multiple real entries.
5. **Promotion stays separate.** Once the short comparisons hold, use a fresh fork for the eventual continuous chain. Only a matching power-on proof through credits and independent vanilla audit can move STATUS. No changes to the record bank.

### Wave 4 Session Results (Landed Code + Verified Specialist Banks)

All 5 Wave 4 tracks landed clean code (`<= 2,000 LOC` per file, `compileall` clean, `533` harness + `1,602` game unit tests pass):
- **Promoted in `prkd_v13_pass6_rows` (`-245f` vs pass 5):** `R158` Botwoon 1-cycle `0x1001` Wave SBA **`-208f`** (`1,376f` incl. `246f` pause), `R159` **`-29f`**, `R172` Everest crab spark **`-88f`**, `R179` Parlor **`-198f`** (preserved `sc=4` out of `R178`), `R180` **`-26f`**, `R181` **`-18f`**, `R185` **`-32f`**, `R186` Metroid 2 **`-77f`** (`WR -1f`), `R195` MB **`-102f`**, `R202` Landing Site **`-41f`** (fixed `R201` corridor crouch/debris entry).
- **Wave 4 local candidates outside Pass 6. See the donor bounds above before reusing them.**
  - `prkd_v13_w4_reclaim_rows`: `R105` Double Chamber **`-51f`** (`517f`), `R107` **`-5f`**, `R108` Volcano **`-67f`** (`635f`), `R128` Fireflea **`-59f`** (`651f`), `R129` **`-5f`**, `R130` Three Musketeers **`-132f`** (`1,068f`, `E>=35/85` guard protecting Kraid `E>=31`).
  - `prkd_v13_w4_norfair_rows`: `R071` Skree **`-12f`**, `R074` Below Spazer **`-14f`** (`+1S`), `R095` Bubble **`-21f`**, `R096` Bat Cave **`-30f`**, `R100` Bat Cave **`-125f`** (`679f`), `R115` Worst Room live skill **`-30f`** (`962f`, bank tape `992f`), `R116` Amphitheatre **`-74f`** (`1,019f`).
  - `prkd_v13_w4_early_econ_rows`: `R045` Caterpillar 1-Missile Cacatac Super (`+15f`, `S 3→4`) → **`R052` Super-eye `-180..-193f` (`591–604f`)**; `R066` fixed 2-leg unlocked blue-hatch descent (`-67f` when `$D8B1 & 0x40` open).
  - `prkd_v13_w4_ridley_rows` (`ridley.py`, `wave_only=False` default / opt-in `True`): exact SNES hardware pause physics verified (`0xC5DA` death-explosion pause = `+168..171f` net vs `+231f` normal pause due to 61f fade overlap, plus zero-extra-frame `d in 0..47` drop-RNG manipulation).

### Follow-up experiments after the checked windows

1. **Measure the remaining beam switch cost.** R183 took 3,365f from Pass 6 with a 230f menu, 168f slower than the earlier fully equipped 3,197f entry. Test switching during Statues lowering, R173 or R163 death. Compare through R185 with the same equipped beams. The 3,197f Statues tape tried on Pass 6 exits with 0x1001 and cannot replace the switch on its own.
2. **Unlock Early Economy (`R045..R068`, `~-200..-350f` net) + `R051` 0-PB Skip:**
   - In `ws_basement.py` `PHANTOON ALIGN` (and `combat/phantoon.py`), ensure `R053` exits **`E >= 160`** (not `E=92`, which caused `+191f` in `R058` Attic), AND audit `R091–R093` so arriving with `M=8..10` takes a *faster* line instead of `+166f` slower!
   - Check if `R051` WS Main Shaft can skip its PB spend (like Zeni) → lowers `R047`'s floor-hatch gate to `PB>=4`, unlocking `R066`'s 0-PB blue-hatch descent (`-130f`).
3. **Zero-Pause Maridia (`R122` `0x1001` + `R153` Fish Tank fix) + 2-Swoop Draygon (`~-400..-600f`):**
   - Fix `main_street.py:500` (`R153` Fish Tank) to clear `enemy0_x > 114` without Ice Beam so `ridley.py` `wave_only=True` works cleanly through `R157` (saving `-246f` inside `R158` Botwoon → `~1,130f`!).
   - Push `combat/draygon.py` (`R163`, `+189f` vs WR / `+637f` vs Zeni Gold `LtkdQ0GGi-M` `41.96s`) to land the true **2-swoop 2-PB Blue-Suit kill** (`~2,750–2,850f`, `-300..-400f`).
4. **Remaining Deterministic Tightening + Track 4 Clean Seed Scanning (`~-800..-1,200f`):**
   - Top remaining `bank zeni prkd_v13_pass6_rows` gaps: `R158` (`+351f`), `R130` (`+275f`), `R100` (`+236f`), `R052` (`+226f`), `R163` (`+189f`), `R126` (`+146f`), `R116` (`+139f`), `R128` (`+138f`), `R066` (`+130f`), `R053` (`+120f`), `R115` (`+108f`), `R122` (`+108f`), `R191` (`+105f`), `R058` (`+102f`), `R092` (`+97f`), `R105` (`+92f`), `R127` (`+91f`), `R108` (`+90f`), `R074` (`+87f`), `R118` (`+87f`).
   - Run **Clean boot-seed scanning** (`gs=4` waits, zero RAM writes) once `pass7` clears sub-40:45 to stack favorable Phantoon/Ridley/Botwoon/Draygon cycles on top of any-seed-robust skills.

*(Wave 4 specialist banks preserved on disk: `prkd_v13_w4_reclaim_rows`, `prkd_v13_w4_norfair_rows`, `prkd_v13_w4_maridia_boss_rows`, `prkd_v13_w4_early_econ_rows`, `prkd_v13_w4_ridley_rows`, `prkd_v13_w4_econ6_rows`, `prkd_v13_pass6_bad_rows`.)*

### 28-VOD ShinyZeni Research Corpus & Multi-VOD `bank zeni`

Widened the local ShinyZeni sub-41 Any% VOD corpus from **14 → 28 distinct runs** (`refs/yt_reference/zeni_sub41_catalog.json`, `docs/research/zeni_ammo_ledger.{csv,md}`, 5,609 rows), produced two comprehensive multi-VOD reports, and upgraded `routes/economy.py` + `splice/bank.py` (`bank zeni`):
- [`research/zeni_rng_variance.md`](research/zeni_rng_variance.md): Across 28 VODs, Zeni's **Sum-of-Best (Golds)** is **`1,724.35s`** vs **Median `1,792.41s`** vs **40:22 WR `1,793.48s`** — **`69.13s` (`~4,148f`) of proven human Gold time faster than 40:22 WR**. Just 3 boss rooms gave 40:22 WR `-14.18s` of luck (`R053` Phantoon `-8.88s`, `R122` Ridley `-2.58s`, `R195` MB `~-2.72s`); outside them WR is **`+15.26s` slower** than Zeni's median. Four boss segments hold `88.9%` of total variance (`W5 LN 27.4%`, `W3 WS 25.2%`, `W8 Tourian 23.8%`, `W7 Maridia 12.6%`).
- [`research/zeni_multivod_strats.md`](research/zeni_multivod_strats.md): Multi-VOD visual strat inspection (fastest vs WR vs slowest, including the 28-VOD Gold clips):
  - **`R202` Landing Site "+633f gap" debunked:** `v4_row_202.npy` includes the 640f trailing launch cutscene while `PRKD_WR_ROOMS.csv` stops at boarding (`pass5` active `228f` vs `174f` WR = `+54f`; `pass4` was `167f = -7f`). Fixed in `bank zeni` via `settle_offset` (`R073/74 ±30f`, `R086/87 ±446f`, `R089/90 ±48f`, `R202 -640f`).
  - **Zero-RTA-cost `0x1001` beam toggle for Maridia:** Zeni switches to `0x1001` (Charge+Wave) before Lower Norfair, equips `0x1007` mid-Ridley (`+22s`), and **un-equips back to `0x1001` for `0.00s` RTA cost during Ridley's death explosion**, keeping `0x1001` armed through BOTH **Botwoon (`R158`, `13.03s`)** and **Draygon (`R163`, `41.96s` in `LtkdQ0GGi-M`, 2-swoop 2-PB Blue-Suit kill running straight through Draygon's corpse)** with zero Maridia pauses!
  - **Ridley (`R122`, `57.11s` Gold in `kt4jb4tWI8o` = `-403f` vs WR!):** Chains all 5 Wave SBAs (`4.9..20.6s`) + `10M` + `3S` in `0x1001`, pauses to `0x1007` at `+22.7s`, dumps remaining `8M+7S` + 11s Charge finish (`S=10, PB=5` averages `63.2s` vs `70.9s` for `S<10`, `r=-0.59`).
  - **Bat Cave (`R100`, `3.49s` Gold in `Xuwvx3DljqA` = `-185f` vs WR!):** Active blue-speed from `R099` (NOT stored spark); 3-tier model: **0-cycle straight-through `3.49s` (`M≥7, S≥7`)**, **1-cycle `4.64–4.90s` (`S=4–6`)**, **2-cycle `6.20–6.57s` (`S≤3` or `M=0`)**.
  - **Bubble Mountain (`R095`, `4.39s` in `-ip4LDwDpeo` = `-156f` vs WR):** With `S≥6`, skips left-door farm completely and climbs straight up the right wall.
  - **Three Musketeers (`R130`, `9.30s` = `-137f` vs WR):** Single controlled `-50` red Ki-Hunter boost straight left (vs WR's double-hit `-106` dmg).
- **`bank zeni` upgraded** (`routes/economy.py`, `splice/bank.py`): Uses robust `p90–p10` trimmed spread across all 28 VODs, displays `WR-med` luck delta, and applies exact matched settlement offsets (`net +3,069f matched vs WR`, `+2,888f` deterministic `p90–p10 ≤ 1s` losses).

Earlier PRKD working archives: [`research/plan_prkd_v12_archive.md`](research/plan_prkd_v12_archive.md) (v12 – v13 pass 5) · [`research/plan_prkd_v11_archive.md`](research/plan_prkd_v11_archive.md) (v11) · [`research/plan_prkd_v2_v10_archive.md`](research/plan_prkd_v2_v10_archive.md) (v2 – v10) · [`research/plan_v5_v9_archive.md`](research/plan_v5_v9_archive.md) (V5 – V9).

## Start here next session

For Clean PRKD, follow the v13 plan at the top. The projects below have separate goals.

### Super Norfair v1.1 — HELL Mode RBO: finish plan (2026-12-30)

**Goal: one power-on tape to Credits. No shaving until it exists.** Not finished: Acts 4 and 5A.

| Part | State | Evidence |
|---|---|---|
| R0–R195 → `0xAF14` | Power-on proven | `super_norfair_rbo_r195_clean.npz`, 186,161f; leaves `E=639/799 R=200 M=45/45 S=15/15 PB=18/20` |
| Act 4 (33 steps) | **Red at step 6, Worst Room** | Only ever run from synthetic fixtures (740 E, item bits 0, max M 50). From the real `row195` it died at step 3; fixed, now clears steps 1–5 |
| Act 5A (tube → Botwoon) | **Red** | Drain is above the 1,199 HP carried; see below |
| Act 5B–5D, Acts 6–8 | Pass from synthetic entries | 5B states assume max S 20 / max M 40; the real run has 15 / 45. Re-run from the real predecessor |
| v2 shave R0–R126 | Proven, parked | −30,059f; splice only after Credits |

**What was being missed: carry a Blue Suit, not a Flash Suit.** 5A carries a Flash Suit from Beta PB to Draygon, and a
Crystal Flash deletes it, so 5A could never heal. The Precious Room exit already needs only a Blue Suit
(`$0B3F == 4`), and that survives a Crystal Flash. Probes on the Super Norfair ROM, 2026-12-30:
- Crystal Flash in Aqueduct: Flash Suit lost; Blue Suit kept, 795/799 + 200 R.
- `execute_crystal_spark(pb_hold_frame=154, spin_frames=5, float_wait=7, ignite_frames=45, demo=False)` at Landing Site,
  E=30–45, R=0: 999/999 + 200 R and a Blue Suit in 567f, bit-exact replay. It costs 10 M, 10 S, 11 PB; the Gunship is in the same room.
- The current 5A Crab Shaft and Aqueduct skills kept the Blue Suit for 2,949f.
- **Not solved:** Draygon drops a blue Samus at once, so the electrocution kill fails without a spark (step 3).

**Work order. One worker; start each step from the previous step's real leave state.**
1. **Worst Room (`play_sn_worst_room_to_amphitheatre`).** Not an energy problem: it also fails with 684 E. The scripted
   opening fits one enemy phase, and 10 entry waits (0–36f) all failed. Waits 9 and 20 get through the ceiling, then
   fail at `_ledge`. Make the opening and ledge tolerate the enemy phase. Done when it clears from the real step-5 leave.
2. **Act 4 steps 7–14.** This is a shortage, not a "50 HP knife-edge": the synthetic chain reached LN Farming at
   `E=36 R=0 S=6 PB=5`, too little for another Crystal Flash, while the Ridley fixture assumes 770 E + 200 R, 15 S.
   Measure steps 6–13 from the real chain first. If still short, add one E-Tank in Act 3B (this re-chains R127+), rather
   than tuning farm loops further.
3. **Draygon with a Blue Suit.** From `b03_precious_dray.state` with `$0B3F=4, $0A68=0`. Storing a spark right before the
   jump keeps the suit but launches past Draygon; tune the store and jump timing so the grab interrupts the spark. Fallback:
   store a spark from the Blue Suit and take a Colosseum spike hit for a fresh Flash Suit, then use the proven fight.
4. **Act 5-Pre.** Replace the Beta PB Flash Suit leg with Caterpillar → Landing Site → Crystal Spark → Gunship refill →
   back to `0xCEFB`, never dashing (B) on land. Arrive with E ≤ 50, R=0. So Act 4's exit no longer needs E ≥ 550 at
   `0xCEFB`; stop farming for it.
5. **Act 5A.** Keep a01, a03–a06, a08. Finish a02 Main Street and a07 Botwoon, with a Crystal Flash allowed
   (needs 10 M / 10 S / 11 PB; check what is left for Draygon's turrets and death-wait flash).
6. **Chain R196 → Credits**, then `runner.py build` for the power-on proof. Then splice the v2 shave.

Do step 3 before 4 and 5: if neither Draygon route works, the Blue Suit plan falls back to the Flash Suit.

**Rule for workers:** a fixture is only for writing a skill. A row counts as done when it clears from the real predecessor
state; report the real entry numbers.

#### Earlier (2026-12-13)

- **Setup & verified 4 MiB ROM:** Installed updated `Super Norfair-v1.1.ips` (`1,186,425` bytes, `sha1=c0675641...`) into `roms/patches/Super_Norfair-v1.1.ips`, rebuilt `roms/SuperMetroid_SuperNorfair.sfc` (`4,194,304` bytes / 4 MiB, `sha1=3bf91061c853398951cf12f5aaaf5f5e9266d57c`), and updated [setup_super_norfair_rom.py](../scripts/setup_super_norfair_rom.py) and [super_norfair_rbo_route.json](routes/super_norfair_rbo_route.json). Verified updated GT Code at `$AA:FA00` / SMEDIT-editable table `$AA:FA80` (`items=0xF336`, no longer grants Varia Suit `0x0001` or Screw Attack `0x0008`).
- **Verified power-on Clean tape (rows 0–46, `34,235f` / `569.65s`):** `recordings/speed_benchmarks/super_norfair_rbo_v1/super_norfair_rbo_r046_clean.{npz,json}` — `0` RAM writes, `0` state loads, `0` illegal opposing D-pad, `HEAT: HELL ($09EC=7)` and strict RBO boss order (`Ridley -> Draygon -> Phantoon -> Kraid`, `0` bosses killed) verified bit-exact from power-on. Completes Act 1 Crateria/Blue Brinstar (Morph, 10M, Gunship refill, Bomb Torizo/Bombs, Terminator E-Tank `199 HP`), Act 2 Brinstar (Early Supers `5S`, Charge Beam, GHZ Zebbo `+20E`, hitless Noob Bridge Cacatac bounce Super refill to `5/5 S`, Sloaters Energy Recharge `199/199 HP`, Bat → Below Spazer → Glass Tube → Warehouse Elevator), and opens Act 3 Upper Norfair (Business Center Sova `#1` `+20E` lookahead harvest, Hi-Jump E-Tank `299 HP`, Hi-Jump Boots `0x0100`, Hi-Jump Missile Pack `M=5/15`, returning to Business Center `0xA7DE` at `E=77/299`, `M=5/15`, `S=1/5`).
- **Next:** From `row046_leave.state` (`0xA7DE`, `E=77/299`, `M=5/15`, `S=1/5`, Hi-Jump Boots), climb Business Center to **Ice Beam** (`0xA815` green door using `S=1` -> `0xA890`, or Sloaters refill / Sova `+20E` harvest as needed), then Upper Norfair (**Speed Booster** with 0-energy shinesparks, **Wave Beam**, **Norfair Reserve**, **Crocomire E-Tank + Power Bombs** or Red Tower Alpha/Beta PB + Spazer) and Acts 4–8 (Ridley → Draygon → Phantoon → Kraid Last → Tourian; remember to **freeze Baby Metroid for free Baby Skip and never kill it**). Details: [ROUTE_SUPER_NORFAIR_RBO.md](routes/ROUTE_SUPER_NORFAIR_RBO.md).

### Map Rando — Real-Time Basic Player Plan (updated 2026-12-22)

**Next work order (2026-12-22): [`tasks/MAPRANDO_SOLVER_PLAN.md`](tasks/MAPRANDO_SOLVER_PLAN.md).**
- **Landed (2026-12-22):** Added Basic **Seed 6** (`random_seed="1006"`, no Space Jump until Sphere 4), implemented **G4 multi-resource Pareto Dijkstra** (`spoiler_guide.py`) + `_eval_and` ammo monotonicity (`logic.py`) + yield-aware farm pricing + `_can_return_with_inv` (all **6/6 seeds** now clear to Credits in offline simulation), fixed `ExecutionStats.from_files` (`world.py`), shaft stepping-platform reachability (`pathfind.py`), Super-door double-spend (`reactive_nav.py`), door-transition survival / handoff fallback / wall-jump locked doors (`runner.py`), and wall-jump landing/handoff survival (`skills.py`). Carry-back live ROM verifications passed on **Seed 1** (`seed1_verify.npz`: `farm_kill:Energy+2` -> `E:5->57`, unblocked `111 -> 118` steps, 0 `door_transition_timeout`), **Seed 3** (`seed3_t1_verify.npz`: unblocked `112 -> 118` steps), **Seed 4** (`seed4_g2_verify.npz`: both Big Pink ETanks collected `63/199 -> 399/399`, passed tanks `4 -> 1`, `102 -> 105` steps), and **Seed 6** (`seed6_run6.npz`: 28 steps, 4 upgrades without early Space Jump).
- **Remaining:** Fix `Post Crocomire Shaft n2->n3` `region_reached` before `farm` (Seed 3 PB farm), avoid enemy-occupied split-leg handoffs / widen heavy-damage race budget for `Lower Norfair Fireflea Room` (Seed 6), generate Seeds 7–10, re-run Seeds 1–4 from power-on/early fork toward M1 (5/5 verified clears), and finish M2 live 60 Hz Seed 5 clear (`Kraid` RNG + `MB1` 18/18 glass shots).

**Primary success metric:** *Maximize the percentage of unseen Basic seeds completed autonomously at native game speed (~60 Hz).*
Supporting metrics: solved seed counts, verified power-on tapes, maneuver coverage, search/controller cost breakdown, unrecoverable failure rate, and room regressions.

#### Architecture & two-system split

Treat the codebase as **two coupled systems** sharing one execution library (evolving `world.py`, `spoiler_guide.py`, `runner.py`, `skills.py`, `reactive_nav.py` — no wholesale rewrite):
- **Live player (the product):** `World Model (inventory, doors, objectives) → Route Planner (completion probability, safety tiers, measured execution stats, extra E-Tank & early Space Jump value, return reliability) → Room Planner (geometry + sm-json-data maneuver sequence) → Skill Executor (continuous non-blocking contract: applicable / next_action / succeeded / stalled / recover) → Live Emulator (~60 Hz)`.
- **Offline development system (permanent skill-discovery & test harness):** fastcore rollouts, beam search, snapshot restoration, bounded failure mining across seeds, regression suites, and later selective local-policy distillation (only once telemetry shows a large recurring class of expensive traversals reactive nav cannot solve; never start with end-to-end RL). Every successful expensive search should become an opportunity to improve a permanent fast controller.
- **Maneuver-level generalization + first-class Recovery:** the unit of reuse is a *maneuver* with explicit entry conditions and an observable success condition (room-specific data selects the maneuver sequence; shared controllers own execution). Because a ~300-maneuver run at 99.5% per-maneuver reliability still has only 22.2% flawless clears, **live recovery** (`detect failure/fall → identify platform → re-establish launch position → retry with adjusted alignment → try alternative maneuver → abandon edge & replan`) is a first-class capability; track **unrecoverable failure rate**.
- **Four execution modes sharing one skill library:** `Guided offline` (can it solve?) → `Guided live` (can it execute known-world in real time?) → `Blind offline` (unknown-world reasoning) → `Blind live` (autonomous Map Rando). Keep spoiler-guided active to isolate movement/execution from exploration, and keep periodic blind benchmarks so exploration does not regress. Resist expanding to Intermediate (`Medium`) until Basic live execution is dependable.

#### Milestones (M0–M7) & strict live contract

Start **M2 immediately alongside M0/M1** — do not wait for five offline clears before enforcing real-time constraints.

| Milestone | Acceptance gate | Purpose |
|---|---|---|
| **M0** | One guided Basic seed reaches credits | Prove complete game integration |
| **M1** | Five guided seeds verified from power-on | Expose major missing mechanics |
| **M2** | One guided seed played **live at 1×** | Prove real-time architecture |
| **M3** | Five guided seeds played live without intervention | Prove repeatability |
| **M4** | 20 unseen Basic seeds, ≥80% live completion | Prove generalization |
| **M5** | 100 unseen Basic seeds, ≥95% live completion | Establish reliability |
| **M6** | Blind Basic completion at comparable reliability | Prove autonomous exploration |
| **M7** | Intermediate (`Medium`) and harder presets | Expand capability |

**Strict live execution contract (M2+):** power-on start; continuous native game speed including rendering; **zero** live emulator rewinds or state loads; **zero** RAM writes; **zero** human intervention; **zero** precomputed seed-specific input tape; no pausing while the solver thinks; verified objectives, Mother Brain, escape, and credits; independently replayable input tape afterward (RAM observations allowed; separate background-sim category only if the live emulator never waits).

#### 100-seed corpus & failure mining (`bench.py`, `skill_index.py`)

Split the seed pool into **5 Dev** (hands-on debugging & full clears), **15 Regression** (CI/comparison), **80 Discovery** (bounded-budget automated failure mining — runs need not finish), and **100 Holdout** (final unseen evaluation). Every failure emits a reproducible diagnostic (`room`, `src/dst node`, `predecessor state`, `inventory/resources`, `intended strat`, `attempted controller`, `failure class`, `search cost`, `recovery outcome`) aggregated by underlying mechanic to rank P0/P1/P2 skill work by seeds blocked.

#### Priority execution queue (updated 2026-12-21 — **M0 Credits VERIFIED**, M2 v7 140 steps verified)

1. **[DONE] Instrument execution costs & strict `--live` mode (`live.py`, `runner.py`, `__main__.py`):** `LiveGuardEnv` blocks all `set_state`/RAM writes (`LiveRestoreViolation`), tracks `controller_wall_s`, `search_wall_s`, `simulated_frames`, `state_restores`, `realtime_ratio`, `max_frame_stall_ms` (excluding offline `.npz`/progress disk I/O via `suspend_timing()`), `recovery_attempts`/`recovery_succeeded`, `FailureDiagnostic`, and continuous `Skill` protocol.
2. **[DONE] General live recovery & `ExecutionStats` feedback (`live.py`, `runner.py`, `world.py`, `spoiler_guide.py`):** restore-free `run_live_recovery_maneuver` + adjusted live retry proven on live ROM (`0x9F64 n1→n3` recovered `82.9px` with `0` restores); `ExecutionStats` wired live into `choose_next_goal` (risk penalties + E-Tank/Space Jump safety boosts).
3. **[DONE] Eliminated all 11 measured Seed 5 search bottlenecks (`754.2s → 8.16s`, `92.4×` faster, `0` restores, `0` damage) + live maneuvers:**
   - `Aqueduct ceiling_hatch` (`n5→n6`, `n7→n6`): `80.4s / 86.3s` → **`0.87s / 0.54s`** (`allow_beam_fallback=False` live-safe); `Aqueduct n2→n7` vertical shinespark `store_x=(1105, 1145)` hits shaft dead-center (`239f`, `0` restores).
   - `Landing Site` (`n1↔n3`, with/without Bombs): `61.2s–80.9s` → **`0.88s–2.20s` (`0` restores)**; `Gauntlet E-Tank Room n1→n3` (`0xF` bomb wall + hitbox-wide standing headroom check + morphed vertical-opening centering): **`0.62s–1.12s` (`0` restores)**.
   - `West Ocean n1→n11` (`78.8s` → **`0.80s`**), `n5→n1` (live suitless FX1 water avoidance → **`0.71s`**), `n1→n4` (aerial flush-wall door + `_is_floor_hatch_cap` → **`0.78s–1.14s`**), `n6→n1` (morphed 1-tile bomb step-up + Super Missile `0xC:0A` floor shot + vertical jog morph → **`1,188f / 0.8s`**, replacing 660s failed search).
   - `Mt. Everest` (`n1↔n4`): `51.5s–66.4s` → **`0.76s–0.95s`**; `Pants Room n1→n2` (`break_grapple_block_overhead` restore-free): **`360s FAIL → 1.07s`**; `Ice Beam Gate Room n4→n2` (`ice_gate_speed_through` without Gravity): **`392f / 0.35s` (`0` restores)**.
   - `Botwoon E-Tank Room n1→n4` (`plm_item_tiles` excluded from `crumble_mask`, slow-sand `0x3:81` cost penalty, aerial morph `4c`) & `n1→n5` (`593f / 0.45s`); `Red Kihunter Shaft n4→n2` (`0.89s`); `Crab Maze n1→n2` (`0.79s–1.38s`); `Blue Brinstar E-Tank n3→n4` (`0.18s`); Seed 1 `Mission Impossible n3→n2` (`0.20s`) & `Crab Hole n2→n1` (`0.21s`).
   - **Hyper Beam escape (`pathfind.py`, `reactive_nav.py`):** `InventoryCaps.hyper_beam` (`timer_type in (4, 6)`) treats `0xC:08..09` Power Bomb blocks, `0xC:0A..0B` Super blocks, `0xF` Bomb blocks, and all escape doors as beam-shootable (`Big Pink n4` escape unblocked cleanly with 0 ammo).
4. **[DONE] 5/5 Basic seeds clear to Credits in offline `SpoilerGuide` simulation + Discovery bench (`spoiler_guide.py`, `world.py`, `bench.py`):** `seed_1` (324 steps), `seed_2` (468), `seed_3` (470), `seed_4` (632), `seed_5` (433) all reach Credits offline. `bench.py` supports `--seed-set {dev,regression,discovery,holdout}`, `--live`, `--spoiler-dir`, real-time/cost totals, and `aggregate_failures_by_mechanic`.
5. **[DONE] Restore-free live boss suite + Map Rando Mother Brain (`combat_adapter.py`, `combat/mother_brain.py`):** added `play_draygon_grapple_fight` (`1.85s`, `38.6×` RT, `0` restores), `play_kraid_live_fight` (`0.66s–1.23s`, `E=99/99` on v4), `_drop_into_golden_torizo_pit` + live GT kill (`0.61s`, `0` restores, `E=495/499`), and fixed Map Rando Mother Brain (`play_zeb1_skip` `jx=(952,942,936,920,900)`, `play_mb1_standing_r` waiting for full 18-hit glass shatter `$7E:D820 & 0x04` before MB2 spawn -> full MB1/MB2/MB3/Escape exit in `6,564f / 3.03s`, `36.1×` RT, `E=293/499`).
6. **[DONE — M0] Seed 5 Guided reached M0 CREDITS and passed `verify_poweron.py --require-clear` (`clear_verified=true`, `0` loads / `0` writes / `0` opposing D-pad)!**
7. **[NEXT — M2] Push Seed 5 strict `--live` (`0` restores, `0.00s` search) from 140 steps (`v7`) to M2 Live Credits:** harden Phase-2 Kraid eye-pop/missile-farm across entry RNG (`seed5_kraid_live_v9.state`) and tune `play_mb1_standing_r(live_mode=True)` 18-hit glass shot accuracy (currently 16/18 live vs 18/18 guided), then run `seed5_live_m2_v10` from power-on to Credits.
8. **[IN PROGRESS — M1] Advance Seeds 1–4 guided power-on runs toward M1 (5/5 power-on verified clears):** all 4 seeds now have power-on verified tapes past 100+ steps (`Seed 1`: 111 steps / 34 rooms; `Seed 2`: 145 steps / 37 rooms; `Seed 3`: 112 steps / 24 rooms / 16 pickups; `Seed 4`: 102 steps / 23 rooms / Bomb Torizo + Maridia Tube broken). General reactive/planner fixes landed during M1 batches:
   - **Reactive nav (`reactive_nav.py`, `pathfind.py`):** narrow-pit plain-jump completion (`Mickey Mouse n3→n2` `247s → 0.41s`); 1-tile/2-tile morph chimney bounce with Bombs/PB/Spring Ball (`Botwoon E-Tank n4→n1` `600s → 0.75s`); latched leech-enemy shake-off (`1b`), 2-tile tunnel `going_horiz` retention & yellow-door `Up=0` (`Etecoon n4→n3` `870s → 0.78s`); Reserve Tank HP in `start_health`/`cur_health`; pinched ceiling-slope exclusion (`Parlor n1→n4` `0.51s`, `0 dmg`); 1-tile pit unmorph (`(sx±7)//16`), closed-gate + BTS-decoded Blue/Red/Green/Yellow gate-switch overlay (`4e`, `Boyon Gate Hall n3→n1` `900s → 0.53s`, `Upper Norfair Farming Room 0xAF72` Blue Gate at `S=0` `0.36s`); direction-aware vertical enemy filtering (`Fast Pillars n4→n4` `261f`) and vertical-only `sj_enemy_dodge` (`Morph Ball Room n3→n1` `0.94s`, `0 dmg`); 2-tile corridor `_REQ_MORPH` + Blue-Gate-switch `0xC:0x10` beam traversal in `pathfind.py`.
   - **Planner & runner (`spoiler_guide.py`, `logic.py`, `runner.py`, `combat_adapter.py`):** deterministic & PB-preserving weapon ranking in `logic.py`; exact PB/energy key in `_reach_cache` (fixes refill cache poisoning); round-trip PB check + bomb-less PB cushion in both main & fallback loops + PB-weighted Dijkstra; `execution_stats=None` feasibility fallback so soft risk penalties cannot prune the only resource-feasible path; unreachable objective bosses no longer trigger chip-damage refill yo-yos (plus `150 HP` travel buffer for Kraid/Phantoon); cleared mandatory-room gray doors & post-`room_clear` `tracked_node` re-sync; absent non-boss item PLMs marked `already_collected`; descending bomb-leg footing fix (`Worst Room n1→n2`).
9. **[NEXT — M4/M5] Generate/ingest the 100-seed corpus (`5 Dev / 15 Regression / 80 Discovery` + `100 Holdout`), run bounded discovery via `bench.py --seed-set discovery --live`, and rank remaining P0/P1 mechanics by seeds blocked.**

#### Verified checkpoints (2026-12-21, `343/343` offline `test_maprando_*.py` + `test_pathfind_inventory.py` + `compileall` PASS)

- **Seed 5 guided — M0 CREDITS VERIFIED (`recordings/maprando_bench/seed5_guided/seed5_clean.npz`, backup `seed5_clean_M0_CREDITS.npz`, `verify_poweron.py --require-clear` PASS, `0L/0W/0D`, `clear_verified=true`):** **`201,577` power-on frames** (`56.0` min gameplay, `1.09×` RT overall), **`266/266` RAM boundaries**, `263` steps (`230` ok), **`69` rooms**, **`23` pickups**, **4/4 objective bosses verified in WRAM** (`Kraid @31,837`, `Draygon @88,764`, `Ridley @147,452`, `Phantoon @167,519`, plus `Bomb Torizo` + `Golden Torizo`), **`Mother Brain @183,547`**, **`Escape started @183,679` (`1:16`)**, **`Ship boarded @187,873` (`0:34` left, `E=499/499`)**, **`Credits verified @201,577`**.
- **Seed 5 strict `--live` M2 v7 (`recordings/maprando_bench/seed5_live_m2_v7/live.npz`, `verify_poweron.py` PASS, `0L/0W/0D`, `0` restores, `0.00s` search, `live_compliant=True`):** **`117,267` power-on frames** (`32.6` min gameplay in `119.24s` wall = **`16.26×` RT**), **`141/141` RAM boundaries**, `140` steps (`126` ok), **`37` rooms**, **`16` pickups** (`space_jump`, `morph_ball`, `screw_attack`, `varia_suit`, `gravity_suit`, `missile` ×2, `super_missile`, `bombs`, `ice_beam`, `grapple_beam`, `reserve_tank` ×2, `charge_beam`, `energy_tank`, `speed_booster`), **live zero-restore boss kills: Kraid (`@36,250`) + Bomb Torizo**; tip `Ice Beam Gate Room (0xA815) n4` (`E=194/199`, now unblocked live alongside `Aqueduct n2→n7` and `Botwoon E-Tank n1→n4`).
- **Seed 1 guided M1 (`recordings/maprando_bench/seed1_guided/seed1_clean.npz`, `verify_poweron.py` PASS, `0L/0W/0D`):** **`69,675` power-on frames**, **`115/115` RAM boundaries**, `111` steps (`104` ok), **`34` rooms**, `9` pickups (`space_jump`, `varia_suit`, `morph_ball`, `bombs`, `missile`, `gravity_suit`, `super_missile`, `speed_booster`, `power_bomb`); tip `Etecoon Energy Tank Room (0xA011) n3` (`E=6/99`).
- **Seed 2 guided M1 (`recordings/maprando_bench/seed2_guided/seed2_clean.npz`, `verify_poweron.py` PASS, `0L/0W/0D`):** **`94,767` power-on frames**, **`146/146` RAM boundaries**, `145` steps (`133` ok), **`37` rooms**, `12` pickups (`space_jump`, `morph_ball`, `bombs`, `hi_jump`, `spring_ball`, `gravity_suit`, `missile` ×2, `super_missile`, `power_bomb`, `varia_suit`, `reserve_tank`); cleared `The Worst Room In The Game` & `Upper Norfair Farming Room` Blue Gate, tip `Wrecked Ship Main Shaft` n1 (`E=19/99`).
- **Seed 3 guided M1 (`recordings/maprando_bench/seed3_guided/seed3_clean.npz`, `verify_poweron.py` PASS, `0L/0W/0D`):** **`70,460` power-on frames**, **`113/113` RAM boundaries**, `112` steps (`105` ok), **`24` rooms**, **`16` pickups** (`space_jump`, `morph_ball`, `varia_suit`, `power_bomb`, `missile` ×6, `super_missile`, `gravity_suit`, `energy_tank`, `spring_ball`, `hi_jump`, `reserve_tank`); cleared `Mickey Mouse`, `Botwoon E-Tank`, `Boyon Gate Hall`, `Pit Room` (`f_ClearedPitRoom`), tip `Indiana Jones Room (0xAB8F) n3` (`E=262/299`, `PB=0/5`, 1 PB drop away from Landing Site refill & `Bombs`).
- **Seed 4 guided M1 (`recordings/maprando_bench/seed4_guided/seed4_clean.npz`, `verify_poweron.py` PASS, `0L/0W/0D`):** **`62,743` power-on frames**, **`103/103` RAM boundaries**, `102` steps (`97` ok), **`23` rooms**, `8` pickups (`space_jump`, `morph_ball`, `power_bomb`, `varia_suit`, `gravity_suit`, `super_missile`, `energy_tank`, `missile`) + **`Bomb Torizo` defeated** + **`Maridia Tube` broken**; tip `Double Chamber (0xADAD) n2` (`E=62/199`).

#### Five-seed clear milestone (2026-12-16)

- Use fastcore beam search during development to solve missing room legs from their actual predecessor states. Bank the verified input sequence and its entry and exit conditions. Turn recurring maneuvers into shared skills and verify them across legal entries, inventories, and room layouts.
- Save a route and input tape for each solved seed, tied to the seed ROM. Run known routes with verified inputs or reusable skills. Keep the viewer at real time or faster, including rendering, with no live beam search required for a verified replay.
- First finish Basic seeds 1–5 from power-on through objectives, Mother Brain, escape, and credits. Verify each whole route from power-on without state loads. Then expand the shared skill library across Basic, Intermediate, and the remaining Map Rando techniques, prioritizing gaps that unblock new rooms and seeds.
- Seed 1 banks committed inputs from power-on in `recordings/maprando_bench/seed1_poweron_v2/route.npz`. The tape stores the ROM digest, step log, and RAM digests at step boundaries. A resumed run replays the prefix and restores the exploration graph before searching the next leg. The Landing Site wall-jump handoff now replays its selected reactive prefix before starting the beam.
- The longer Seed 1 branch replayed 40,821 frames with zero opposing D-pad presses and matched all 81 power-on RAM boundaries. It logged 80 attempts, 72 successes, 27 rooms, and 13 pickups, including Gravity Suit, Speed Booster, and Ice Beam. It stopped in Green Pirates Shaft n4 at 24 HP while routing back to the ship. The last search exhausted its time budget on the climb to n2.
- Both Landing Site bomb-wall directions reuse the Gauntlet approach. The elevator skill targets the live platform and waits for standing to register. The blue floor-hatch skill returned from Lower Norfair Spring Ball Maze to Post Crocomire Shaft after resetting that edge's exhausted retries. Aqueduct's vertical shinespark and the Botwoon Energy Tank Room sand crossing ran from banked predecessor inputs.
- The alternate refill branch turned back at 58 HP in Colosseum using a 60 HP refill threshold for development. It cleared Green Pirates Shaft, the eastbound Botwoon sand run, and Aqueduct's top hatch. Its latest tape, `refill_ceiling.npz`, replayed 40,348 frames across 76 RAM boundaries with zero opposing D-pad presses. It ends at Crab Hole n2 with 25 HP after 75 attempts, 68 successes, and 13 pickups. The next unsolved leg is the Crab Hole return climb from n2 to n4 through the morph chute. Seed 1 still needs its four objectives, Mother Brain, escape, and credits.

#### Cleanup handoff

- Preserve both tape branches. Resume the refill branch from a copy of `refill_ceiling.npz`. Use its matching `refill_ceiling_progress.json` and `refill_ceiling.log` to reproduce the climb. The longer branch remains at Green Pirates Shaft n4. Local probe scripts and intermediate tapes are under the same recordings directory.
- Consolidate the room-specific staging in `maprando/skills.py` as more real entries prove reuse. Keep goal geometry, capability checks, and postconditions close to the skill. Add ROM regressions for the elevator's standing transition and the floor and ceiling hatches. The existing opening regression covers record, resume, and input-only replay.
- Preserve a forkable checkpoint at each accepted step, including the world graph and committed frame offset. The current tape verifies every step boundary and stores the planner checkpoint only at the tip. Earlier-refill experiments currently require saved copies. Use actual round-trip health costs when choosing a refill branch.
- For the five-seed gate, finish and audit seed 1 before repeating the workflow on seeds 2–5. Record objective flags, Mother Brain, escape start, ship boarding, and credits as explicit replay conditions. Keep development probes and search off the viewer path. Expand technique coverage after five complete replays, using recurring blockers from those runs to choose what to generalize.

```bash
R=roms/maprando/seed_1/maprando_basic_seed1.sfc
D=snes/super_metroid/recordings/maprando_bench/seed1_poweron_v2
uv run python -m super_metroid.maprando --rom "$R" --replay "$D/route.npz"
uv run python -m super_metroid.maprando --rom "$R" --replay "$D/route.npz" --headed
uv run python -m super_metroid.maprando --rom "$R" --resume "$D/route.npz" \
  --steps 120 --width 160 --jobs 16 --max-seconds 480 \
  --progress-file "$D/progress.json" --save-graph "$D/graph.json"
```

#### Basic seeds 2–5 power-on checkpoints (2026-12-16)

Tapes and their ROM-boundary audits are under `recordings/maprando_bench/`.
All four seeds reached new banked power-on checkpoints. The five-clear gate
remains at **0/5**.

| Seed | Directory and tape | Frames | RAM boundaries | Rooms | Pickups | Endpoint |
|---|---|---:|---:|---:|---:|---|
| 2 | `seed2_poweron_v1/route.npz` | 6,044 | 11 | 4 | 4 | Landing Site n3, 99 HP |
| 3 | `seed3_poweron_v1/yellow_staged.npz` | 13,187 | 22 | 8 | 6 | Bubble Mountain n2, 194 HP |
| 4 | `seed4_poweron_v1/gravity_branch.npz` | 20,755 | 34 | 6 | 5 | Landing Site n5, 99 HP, Bomb Torizo defeated |
| 5 | `seed5_poweron_v1/gauntlet_screw.npz` | 13,808 | 25 | 11 | 4 | Metal Pirates Room n2, 199 HP |
| 5 | `seed5_poweron_v1/pillar_grid.npz` | 14,513 | 29 | 9 | 5 | Wave Gate Energy Tank Room n2, Gravity Suit and 85 HP |

Each tape replayed with zero state loads, zero direct RAM writes, and zero
opposing D-pad presses.

- The Seed 1 refill continuation is `seed1_poweron_v2/refill_crab_turn.npz`.
  It matched all 82 RAM boundaries across 43,255 frames, cleared Crab Hole
  n2 → n4 at 25 HP, refilled at the ship to 199 HP, and entered Lower
  Norfair Spring Ball Maze again. Resume from that tape to solve the maze's
  n1 → n2 exit. The shared approach was reproduced separately on
  `refill_crab_shared_skill.npz`.
- Seed 5's Screw Attack breaks clip `0xF` BTS `0x07` blocks. Pathfinding
  now accounts for this in both traversal and footing checks. The Gauntlet
  branch crossed Landing Site n4 → n1 and reached Metal Pirates Room.
  The gray doors are locked and Samus has the Power Beam and zero ammo.
  The Pillar Room branch took 114 HP on its way to Gravity Suit. A return
  needs a faster crossing or more energy to reopen that frontier.
- Seed 2 cleared Landing Site n3 → n1 at 99 HP. Run off the east runway
  onto the ship floor and use the existing bomb-jump climb to enter the
  wall on a bounce. The direct midair morph at (640, 617) fell below the
  wall before the bomb sequence. The route collected Spring Ball in
  Wrecked Ship West Super Room. The elevator from Forgotten Highway now
  waits for control to return in Caterpillar Room before planning an exit.
- Seed 2 reached Gravity Suit at Main Street n7 in `gravity_pickup.npz`.
  Bomb the approaching crab from the lower passage, then use Spring Ball
  to enter the item tunnel. The pickup branch retains 99 HP and can be
  resumed from the settled item checkpoint.
- Seed 2's `kraid_refill.npz` continuation collected its first Missile pack
  in Spore Spawn Super Room and recharged from 24 to 99 HP at Kraid
  Recharge Station n2. The tape matched all 38 RAM boundaries across
  18,911 power-on frames, with 16 rooms and seven pickups. The runner now
  approaches the recharge pod from its left side. `recharge.npz` carries
  the refill forward to Main Street n4 with 99 HP and five Missiles. Resume
  there and split the n4 → n2 descent into shorter legs. The whole descent
  search reached its time budget before opening the bottom-right red hatch.
- Seed 3 opened Bubble Mountain's yellow hatch by landing before laying a
  Power Bomb. It went through Boyon Gate Hall and then the red hatch into
  Skree Boost Room. The guns are empty. Resume the ship route via Bubble
  Mountain n6 to replenish missiles and Power Bombs.
- Seed 4 cleared Kassiuz in both directions, acquired Gravity Suit in Green
  Bubbles Tunnel, and refilled at the ship from 21 HP. The next plan goes
  from Landing Site n5 to n1.

#### AGY implementation checkpoint (2026-12-13)

Unblocked all four ranked priorities from `agy_20261212T221928Z_60.json`, added Morph+Bombs tunneling, live Power-Beam Bomb Torizo defeat + gray-door unlock, `bts=0x44` door-cap pathfinding, Space Jump controlled descent + transient door-cap guard, and scaled low-HP Tier-0 abort (all `maprando/*.py` remain `<2,000` LOC: `reactive_nav.py` 1,988, `runner.py` 1,976, `world.py` 1,976, `logic.py` 1,771, `bench.py` 1,639, `skills.py` 1,630, `combat_adapter.py` 1,058):

- **Morph + Bombs / PB tunneling & hidden item clearing (`reactive_nav.py`, `runner.py`):** Added Tier-0 Morph+Bomb/PB block clearing for `0xF` walls/floors and `0xC` PB/hidden-item blocks inside 2-tile-tall morph passages (`seed_2` `Brinstar Reserve Tank Room n3→n4 HiJump` cleared pure Tier 0 in `417f` / `0.31s` + `n4→n1` exit in `478f` / `0.30s`; `seed_3` also cleared all 3 `Brinstar Reserve Tank Room` pickups via Power Bomb). Included `leg.needs_bomb` in `runner.py` `needs_morph` + footing rule (`max_drop=64`) for Tier-1 beam fallback.
- **First live blind boss defeat (`bomb_torizo` on `seed_4`) + gray-door unlock & `bts=0x44` fix (`combat_adapter.py`, `runner.py`, `world.py`, `rooms/pathfind.py`, `combat/enemies/scan.py`):** Enabled Power-Beam + Space Jump readiness and dedicated grounded/cross-over kite for Bomb Torizo (`0xEEFF`) with left-wall wakeup trigger and extended boss-death wait (`empty_limit=720`, beating `seed_4` Bomb Torizo with Power Beam only in `2.59s` at `71 HP`); deferred `ROOM_BOMB_TORIZO` auto-fight until the room item is collected; classified open/unlocked `0xBAF4` and post-boss gray doors as `"blue"` in `perceive_room` and upgraded previously one-way links back to bidirectional in `world.observe_room`; fixed `scan.ram_from` + `runner.py:1764` `list_enemies(session)`; widened `rooms/pathfind.py` shootable `0xC` BTS from `<= 0x43` to `>= 0x40` so locked yellow/green/red/Bomb-Torizo door caps (`bts=0x44`) and hidden item blocks (`bts=0x45`) no longer abort with `no_grid_path`.
- **Space Jump controlled descent, flush-wall doors & low-HP Tier-0 (`reactive_nav.py`, `skills.py`):** Fixed `space_jump_want_a` controlled descent (`cut_vy=6`, `fall_speed=3` for `dir_y >= 0.50`) so Samus descends under overhangs/pillars instead of climbing upward; guarded `clip_refresh_interval` against transient `0x8` door-opening animation frames; aligned flush-wall mid-air blue-door shots to `gun_by` + horizontal push (`West Ocean n1→n4` cleared pure Tier 0 in `1,336f` / `1.57s`); added `shot_below` downward `0xC` floor shot-block clearing; scaled low-HP Tier-0 abort floor (`min(15, max(1, start_health // 3))`); fixed `skills._try_closed_loop_walljump_climb` `kick_cooldown == 0` guard, early-stall abort, and half-chimney single-wall transition.

**Verified gates & matched 60-step benchmark (`agy_20261213T003600Z_60.json` vs `agy_20261212T221928Z_60.json`, host load ~75–90):**
- Offline suite: **220 passed** (`test_maprando_*.py`, `test_pathfind_inventory.py`, `test_beam*.py`), `compileall` clean.
- ROM verification: `test_maprando_plumbing.py` (**2/2 passed**), `test_maprando_skills.py` (**1/1 passed**), `test_rom_seed3_exits_bubble_mountain_after_pickup` verified `ok=True` (`0xB482`, `E8`; took `199.3s` vs `180s` timeout under ~88 host load), live `seed_2` `0x9C07` `n3→n4→n1`, live `seed_4` Bomb Torizo kill + exit, and live `seed_5` `West Ocean n1→n4` all verified. Note: `test_rom_seed3_safe_return_opening_and_ship_refill` now finishes `Bubble Mountain n7→n8` healthier (`E>=40`), exploring `Plowerhouse` before returning to Landing Site instead of triggering an emergency Ship refill on step 6.
- Matched 5-seed 60-step (`agy_20261213T003600Z_60.json`, `--timeout 600 --save-graphs agy_20261213T003600Z_60_graphs` vs `agy_20261212T221928Z_60.json`): **5/5 usable reports (`0` exhausted frontiers, `0` hard timeouts), 75/79 (`95%`, `+0.20%`, 4F), 29 rooms (`+6`), 48 doors (`+13`), 48 traversed exits (`+17`), 18 pickups (`+6`), 1 boss defeated (`+1`, `bomb_torizo`), `S1=6/6 (100%), S2=5/6 (+1), S3=6/9 (+3), S4=1/9 (+1)`**:
  - `seed_1`: 13/60 (`100%`, 0F), 5 rooms, `space_jump, varia_suit, morph_ball`
  - `seed_2`: 10/60 (`100%`, 0F, `F-2`), 4 rooms, `space_jump, morph_ball, bombs, hi_jump` (**Spheres 1–4 cleared**)
  - `seed_3`: 19/60 (`100%`, 0F), 7 rooms (`+4`), 12 doors (`+8`), `space_jump, power_bomb, morph_ball, varia_suit, energy_tank, missile` (**+4 items; opened Landing Site yellow door + cleared Robot Assembly Line**)
  - `seed_4`: 16/60 (`94%`), 5 rooms, 8 exits, `space_jump`, **defeated `bomb_torizo`** (exited cleanly back to Landing Site; no longer `exhausted_frontier`)
  - `seed_5`: 21/60 (`86%`), 8 rooms (`+2`), 14 doors (`+4`), `space_jump, morph_ball, screw_attack, energy_tank` (**cleared Sphere 1 `ETank@Ice Beam Room`**; hit `no_grid_path(3)` on `Landing Site n4→n1` Screw Attack blocks)

**Next session priorities (ranked by spheres/seeds unblocked from `agy_20261213T003600Z_60.json`):**
1. **`Landing Site n4→n1` Screw Attack blocks (`seed_5` `no_grid_path(3)`):** Inspect `0x91F8 n4→n1` clipdata/BTS in `seed_5` (with `ScrewAttack` equipped) to fix `no_grid_path` and unlock `seed_5` Spheres 4–6 (`Spore Spawn Super Room`, `East Sand Pit`, `Big Pink`).
2. **Speed up opening / return legs on `seed_1`, `seed_2`, `seed_4` & check `Ridley Tank Room` (`seed_1` Sphere 4 `Bombs`):** All 5 seeds now hit `time_budget_reached` (0 exhausted frontiers!) with `seed_1` visiting `Ridley Tank Room` without attempting `Bombs`, `seed_2` still in `Landing Site` after Spheres 1–4, and `seed_4` returning to `Landing Site` right before `Brinstar Reserve Tank Room` (Spheres 2–4). Profile which steps consume the 600s budget (opening wall-jump climbs + `Bubble Mountain n3→n6`) and verify `seed_1` `Ridley Tank Room` item visibility/reachability.
3. **Update `test_rom_seed3_safe_return_opening_and_ship_refill` & run 120–150 step / 900s benchmark under idle CPU:** Re-check `test_rom_seed3_safe_return_opening_and_ship_refill` (now that `seed_3` stays healthy on `n7→n8` and visits `Plowerhouse` before `0x9C07`), keep `test_rom_seed3_ship_refill_from_return_tape` pinning the Ship refill path, and push seeds 1–5 into Spheres 4–6 and first objective bosses (Kraid/Phantoon/Draygon/Ridley).

#### AGY implementation checkpoint (2026-12-12)

Completed §§1a, 1b, 1c, 2, 3, and initial §4 Space Jump + wall-jump/beam speedups on the working checkout (all `maprando/*.py` modules remain `<2,000` LOC: `runner.py` 1,965, `world.py` 1,972, `logic.py` 1,771, `reactive_nav.py` 1,756, `bench.py` 1,639, `skills.py` 1,548, `combat_adapter.py` 1,011):

- **Integrated & verified patches (§1b, §1c) + 30 Hz Save-box fix:** Applied `bubble_shots.patch` and `ship_refill.patch`, pinned `test_rom_seed3_exits_bubble_mountain_after_pickup` to `n6→n8→n3`, added `test_rom_seed3_ship_refill_from_return_tape` and `test_rom_seed3_safe_return_opening_and_ship_refill`. Live ROM tracing on seed 2 uncovered a 30 Hz polling bug in Super Metroid's Save? message box (`$85:8080`): 1-frame `B` every 4 frames missed 50% of entry parities forever; fixed to 2-frame `B` + 3-frame gap (period 5) plus blocked-hull hop and dock retry in `skills.use_refill_station`.
- **Safe-return ranking & P0/P1 planner/executor fixes (§1a, §3):** Added `return_to_entry`, `return_exit_nodes`, and `min_energy_damage` to `NodeReach` (`logic.py`); preserved actual `room_entry_node` across intra-room hops, ranked `safety_tier` (0 proven entry/verified-loop return < 1 unverified exit < 2 one-way) before `goal_tier`, carried multi-room cumulative heat/damage/ammo budgets, enforced directed retry limits on existing `door_links` and goal candidates, added `"intra_waypoint"` for junctions, unified `FLAG_MOTHER_BRAIN = "f_DefeatedMotherBrain"` + `boss_ready_rooms` gating (`world.py`, `combat_adapter.py`). In `runner.py`/`reactive_nav.py`/`skills.py`: collapsed `intra_door + cross_door`, executed uncollapsed `intra_door`/`intra_waypoint` as in-room waypoints, verified target `$7E:D870` item bits/PLM slots (including `byte_off == 31`) and preserved item goals through wall-jump legs, added wrong-exit & unknown-arrival guards (never fabricating `n1` or clobbering arrival locks), threaded `elevator_direction` (`UP`/`DOWN`/`None`), and fixed boss rollback frame accounting.
- **Benchmark accounting & monotonic deadlines (§2):** Threaded `deadline: float | None` through `runner.py`, `reactive_nav.py`, `skills.py`, and `routes/skills/beam.py` (`beam_search`, `sweep_drops`, `clear_room`); added `--progress-file` atomic writes and process-group reaping (`start_new_session=True`, `os.killpg`) with partial-progress recovery; separated process outcome from gameplay outcome (`completed_horizon`, `budget_stop`, `exhausted_frontier`, `hard_timeout`), full pre-truncation failure aggregation, `batch_wall_s` vs `sum_wall_s`, `traversed_exits`, spheres 1–6, and comparability warnings in `bench.py`.
- **Space Jump & wall-jump speedups (§4):** Fixed `reactive_nav.py` Space Jump takeoff (`mt == 1` `_RUNNING` guard + wall-unpin + preserving `mt == 20` wall-jumps), slope-blocking in `_reverse_distance_field`/compass, flat-ground/ceiling gating, overhead `0xC` shot blocks, and controlled descent (`Landing Site n5→n3` dropped from `65.9s` to `0.58s`; `Hi Jump Boots Room n2→n1` dropped from `>150s` to `0.87s`; `Landing Site n2→n3` cleared in `6.5s` pure Tier 0). Added Tier-0.5 closed-loop wall-latch climber, narrow-tall-shaft obstacle-aware RDP (`eps=20` for `width<=24, dy>=400`, clearing Seed 4 Kassiuz Room Attempt 1 in `665f`, `E61`), `+3.0` overhang pathfind penalty (`rooms/pathfind.py`), and footing-aware stall resets + batched `pool.map` IPC + raw `_FEAT_BUF` stepping (`routes/skills/beam.py`).

**Verified gates & benchmarks (local artifacts under `recordings/maprando_bench/`):**
- Offline suite: **212 passed** (`test_maprando_*.py`, `test_pathfind_inventory.py`, `test_beam*.py`), `compileall` clean.
- ROM regression suite (**10/10 passed**): `test_maprando_plumbing.py` (**2 passed**), `test_maprando_skills.py` (**1 passed**, ship refill), Group 2 (`test_pathfind_inventory`, `test_maprando_reactive_nav`, `test_maprando_runner`: **7 passed**, including Spazer Space Jump exit, pinned Bubble Mountain `n6→n8→n3`, and full 8-step Seed 3 safe-return + ship refill).
- Matched 2-seed 8-step (`agy_20261212T213953Z_8.json` vs `ab_hybrid_s12.json`): **16/16 (`100%`, 0F), 8 rooms, 12 doors, 4 pickups (`S1=2/2, S2=2/2`), `78.7s` sum / `40.6s` batch (`-181.23s`, 3.3× faster)**.
- Matched 5-seed 20-step (`agy_20261212T214044Z_20.json` vs `v3_hybrid.json`): **5/5 usable reports (`0` hard timeouts), 30/31 (`97%`, `+13.44%`), 17 rooms (`+4`), 24 doors (`+6`), 8 pickups (`+5`), `S1=4/6, S2=3/6, S3=1/9`** (note: host had 20–70 background load from concurrent sessions).
- First 5-seed 60-step baseline (`agy_20261212T221928Z_60.json`, `--timeout 600 --save-graphs agy_20261212T221928Z_60_graphs`, host load ~53–70): **5/5 usable reports (`0` hard timeouts), 54/57 (`95%`, 3F), 23 rooms, 35 doors, 31 exits, 12 pickups (`S1=5/6, S2=4/6, S3=3/9`)**:
  - `seed_1`: 15/60 (`100%`), 5 rooms, `space_jump, varia_suit, morph_ball` (reached Lower Norfair Spring Ball Maze)
  - `seed_2`: 13/60 (`85%`), 4 rooms, `space_jump, morph_ball, bombs` (failed `HiJump@Brinstar Reserve Tank Room` `leg_0_no_hit(2)`)
  - `seed_3`: 5/60 (`100%`), 3 rooms, `space_jump, power_bomb` (slow Bubble Mountain `n8→n6` return at E19 after Ripper damage)
  - `seed_4`: 14/60 (`93%`), 5 rooms, `space_jump` (cleared Kassiuz Room + Bomb Torizo Room; stopped `exhausted_frontier` with `Landing Site` reporting `SpeedBooster` blocker)
  - `seed_5`: 10/60 (`100%`), 6 rooms, `space_jump, morph_ball, screw_attack` (cleared West Ocean + Blue Brinstar Energy Tank Room)

**Next session priorities (ranked by spheres/seeds unblocked from `agy_20261212T221928Z_60.json`):**
1. **Morph + Bombs tunneling (`seed_2` Sphere 4 `HiJump@Brinstar Reserve Tank Room`, `seed_1` `Bombs@Ridley Tank Room`):** Inspect `leg_0_no_hit(2)` in `Brinstar Reserve Tank Room` and add Morph+Bomb block clearing to `reactive_nav.py` / `skills.py`.
2. **Inspect `seed_4` `exhausted_frontier` graph (`agy_20261212T221928Z_60_graphs`):** Check why `Landing Site` reported `SpeedBooster` blocker after `seed_4` already acquired `SpaceJump` in Bomb Torizo Room (unblocks Sphere 2–4 on seed 4).
3. **Bubble Mountain `n8→n6` E19 Space Jump return (`seed_3`) & West Ocean `n1→n4` Tier-0 finish (`seed_5`):** Keep Space Jump Tier 0 alive past Ripper contact at low HP in Bubble Mountain and under West Ocean's rock pillar without falling back to a long beam search.
4. **Wall-jump speed gate (§4):** Tune Tier-0.5 closed-loop wall-latch climber (`skills._try_closed_loop_walljump_climb`) on Bubble Mountain `n6→n7` and Landing Site east spire so opening climbs finish in `<5s` under idle CPU load, then re-run matched 20-step and 60-step baselines (`--compare agy_20261212T221928Z_60.json`) and advance to 150-step / first boss + complete blind run.
5. **Skill Census & Gap Closure ([`MAPRANDO_SKILL_CENSUS.md`](MAPRANDO_SKILL_CENSUS.md), `maprando/skill_index.py`):** 261-room Basic (`Implicit+Basic`, 14 skills, 2,296 strats) + Intermediate (`Medium`, 17 skills, 3,960 strats) index + 33 mock saves + 43-scenario live ROM census (`32 PASS / 0 FAIL / 11 tracked GAP`). Remaining skill work ranked by room impact:
   - **Basic wiring & gaps:** wire existing ROM-passing `canShinespark` (15 Basic / 112 Intermediate rooms) and `canMidAirMorph` (38 rooms) into `maprando/runner.py` & `skills.py`; build `canUseFrozenEnemies` / `canTrivialUseFrozenEnemies` (22 / 4 rooms), `canUseGrapple` swinging (14 rooms), `mech_speed_booster_blocks` (128 rooms), and `canSpecialBeamAttack` (1 room).
   - **Intermediate (`Medium`) logic + gaps:** parameterize `RoomLogicIndex` (`maprando/logic.py`) for `Medium` tier; wire ROM-passing `canShinechargeMovement` (123 rooms), `canDownGrab` (42), `canSpeedyJump` (42), `canCrouchJump` (37), `canMidairShinespark` (30), and `canHorizontalShinespark` (20); build general `canIBJ` (49 rooms), `canDisableEquipment` (25 rooms — prerequisite for `canSpringBallJumpMidAir` [80] and `canGravityJump` [20]), `canBombHorizontally` (10), and `canSpaceJumpWaterBounce` (8).

**AGY, start with the return check in `maprando/logic.py`.** A blind seed 3
experiment changed the opening from 2/5 successes to 5/5 and gained Space
Jump before Power Bomb. Test the new ranking through the ship refill.
Keep the shot-block fallback for forced climbs and fix timeout accounting
before longer runs. Two tested candidate patches are local and unapplied.
The opening smoke check is to leave the first pickup room on seeds 1–5
and survive the next leg. The five-seed milestone requires full verified
clears through objectives, Mother Brain, timed escape, and credits.

Keep `run_blind_maprando` as the single runner. It calls
`BlindWorldGraph.choose_next_goal` and `navigate_in_room`.
Use sm-json-data for known room logic and live RAM
for inventory, clipdata, BTS, locks and transitions. Let the Tier-0
`DirectWeightReactiveNet` handle easy movement and offer a grounded prefix.
Tier 1 owns exact goal checks, deterministic skills and bounded ROM search.
Only the offline evaluator may open spoilers, after all blind workers exit.
Keep seed IDs, room-specific button strings and known destinations in tests.
Use the existing skill owners and fold duplicate runner branches as needed
(`runner.py` was 1,934 lines at review). All new evidence below lives under
`snes/super_metroid/recordings/maprando_bench/agy_20261212/` on this machine.

**Existing components to reuse** — `rooms/pathfind.py` provides inventory-aware
gravity, jump reach, wall adjacency, `split_long_guide_legs` and
`compute_distance_field`. `maprando/reactive_nav.py` uses the live corridor
compass, Space Jump, ammo-door, Chozo-orb and elevator controls with
`models/direct_weights/reactive_circuit_net.pt`. `maprando/skills.py` owns
door caps, elevators, climbs, refills, room clears and farming.
The original short-room measurements (0.05–0.38s) are a useful target for
easy legs. Profile full decisions including handoff, retries and settlement.

#### What the current reports measure

Saved reports live in `snes/super_metroid/recordings/maprando_bench/` locally.
`v3_hybrid.json` used 20 steps, 180 seconds per seed, width 160, 25 jobs and
5 concurrent seeds. **Four reports returned, zero seeds reached 20 steps.**
20/24 recorded attempts succeeded (83.3%). Only 24 of 100 requested steps
were reported. The four failures all say `leg_0_walljump_no_hit`. Fresh
traces reproduced that label in two rooms, including a misrouted junction.
The timeout lost its history.

| Seed | Successful / recorded | Stop in v3 | What to test next |
|---|---:|---|---|
| 1 | 6/6 | Budget, The Moat | Retain Space Jump and reach Varia within 8 steps. |
| 2 | 7/7 | Budget, Brinstar Reserve Tank Room | Retain Space Jump and reach Morph within 8 steps. |
| 3 | 2/5 | No goals, Bubble Mountain | Test the return to the ship with both pickups. |
| 4 | 5/6 | Budget, Fast Pillars Setup Room | Make the Kassiuz Room return work on attempt one. |
| 5 | Unknown | Hard timeout at 180s | Preserve partial progress and time Space Jump traversal separately. |

The v3 totals are 13 room visits summed across seeds, 18 directed links
(including inferred reverses), three pickups and zero bosses. Sphere 1 was
2/4 and sphere 2 was 1/5 over the four available reports. In the separate
8-step run with **8 workers per seed**, `ab_hybrid_s12.json` reached 16/16,
8 rooms, 12 links, 4 pickups and both early spheres on seeds 1–2.
`ab_noreactive_s12.json` returned 2/5 successful attempts, 2 rooms, 2 links,
0 pickups, one unsupported utility action and one timeout. The recorded
259.9s and 320.1s sum per-seed times. Re-run both modes on one revision
before assigning a speedup to the NN.

#### 1a. Keep a route back to the ship

**Reproduction** — At seed 3 frame 915, compare n7 and n8 from Bubble Mountain n6.
`RoomLogicIndex._can_return_from` accepts *any* open exit for a pickup or
junction. The graph treats that as a route back. n8 (Power Bomb) can reach
n3 but needs Space Jump to get back to n6. The movement patch below reaches
Plowerhouse via n3, then `seed3_followup.json` stops at `no_reachable_goals`.
At E28 the heated leftward route reports ETank/Varia blockers. Even an
offline inventory check at E99 found no plan. The live reactive attempt
back through the right door aborted on damage after 52 frames.

**Controlled test** — In a diagnostic run, I set `require_entry_only=True` for
all calls to `_can_return_from` in `reachable_in_room`. The run started from
`boot_landing.state` at width 160 with five jobs and a five-step limit.
The bot chose n7 at E99, discovered Wave Gate Energy Tank Room,
collected Space Jump, came back to Bubble Mountain and took Power Bomb at E19.
`seed3_policy_only.json` records 5/5 successes on the original movement code.
The experiment used only live observations and known room logic.

**The next failure** — With that rule and the movement patch,
`seed3_strict_return.json` recorded 7/8 successes. Step 6 returned to Landing
Site n2 with E19. Step 7 timed out refilling. Step 8 technically succeeded
by entering Brinstar Reserve Tank Room at E19, even though its plan still
called for the ship. The run took 190.7s on a 155s soft budget.

- [ ] In `logic.py` track whether the bot can reach its actual entrance,
  a different verified route back to a safe room, or only an unexplored
  exit. Preserve the original entrance across intermediate junctions.
  In `world.py` prefer proven returns before item priority. Keep one-way
  progress available when a blind rollout proves it viable. Forcing every
  pickup to return to the same door permanently would hide legal routes.
- [ ] Add tests for a misleading alternate exit, a safe detour, a useful
  one-way item and a pickup that unlocks its own return. Carry expected
  energy and ammo costs across the plan. In `runner.py` re-evaluate after
  the real pickup. Save an earlier viable decision point for dead ends.
  Retain observed links and discard speculative inventory on rollback.
- [ ] Require a natural seed 3 opening with both pickups, a return through
  n6 to Landing Site, a live refill and a new frontier decision. Also
  compare the other four seeds before adopting the new ranking.
- [ ] Fix the door waypoint mismatch in `world.py` and `runner.py`. After one
  failed n2 → n5 refill, the planner routes n2 → n3 → n5 within Landing Site.
  The runner executes `intra_door` to n3 as a crossing. Approach a door
  without crossing unless the plan calls for `cross_door`. Collapse a
  matching approach and crossing into one execution when both are intended.
  Test the failed refill case and require Samus to stay in Landing Site.

#### 1b. Restore control after the ship refill

- [ ] Review `ship_refill.patch` in the evidence directory. On the original
  movement code with the return check enabled, six steps reached Landing Site
  at frame 3,852. Tier 0 reached the ship at frame 4,792. With E19, ordinary
  play and normal input (`$0A42 = $E695`), the last message ID (`$1C1F`)
  still read 4. `skills.use_refill_station` pressed B for the whole timeout.
  Doubling the limit to 600 frames did not help.
- [ ] Gate dismissal on lost control. Require full resources **and** restored
  control before success, including at the frame limit. The candidate refilled
  E19 → E99 in 118 frames with PB5. Message ID 28 persisted after undocking.
  Holding right and run for 42 frames moved Samus from x1152 to x1255.
  Both stale-ID and still-docked tests failed on the original and passed
  with the candidate. Recheck ordinary energy and missile stations separately.
- [ ] For a fast ROM test, load `seed3_return_buttons.npy` and replay the first
  4,792 rows from the seed 3 boot save, then call
  `use_refill_station(session, (1152, 1088), station_kind="ship")`.
  The rest of that tape is the failed attempt.
  `seed3_return.json` contains the trace. `seed3_refilled_buttons.npy` and
  `ship_refill.json` hold the 4,952-frame replay and control check. A fresh
  replay matched the final WRAM hash. Run the
  integrated planner from the ship start through a useful eighth step
  before claiming a longer clear.

#### 1c. Keep a fallback for forced Bubble Mountain climbs

- [ ] From repo root, inspect `$A/bubble_shots.patch` using the paths below.
  It applies to the in-progress files on this machine and includes a
  regression test. The patch is a local artifact. Check it against current
  edits and exercise it with the original planner before changing the route.
- [ ] In `runner._execute_legs_tier1`, trace the original guide over **fresh**
  `$7F` before `skills._anchor_guide` simplifies it. For ascending
  `needs_shoot` legs, pass overhead shot-block addresses to `climb_wall_jump_leg`.
  Keep other block types separate. Add `U+X`, watch projectile count
  (`$0CCE`) and reward each block's clip nibble becoming zero, as in
  `_build_leg_spec`. Leave plain climbs alone. Test ordinary walls, ammo-only
  blocks and shot blocks together.
- [ ] Use the regression from `boot_landing.state`. Require the intended
  n3 door, ordinary play in Plowerhouse n2, health and inventory retained.
  Once the planner changes, pin this skill test to the same natural n6 → n8
  pickup and n8 → n3 request. Test goal selection separately so the movement
  test stays valid when the planner chooses n7.

**Evidence** — The original run entered Bubble Mountain n6, took Power Bomb
at n8 (E39, no Morph) and failed on n8 → n3. Its 218-frame reactive prefix
ended at (473,955), E29. Two shot blocks at tile (28,48) and (29,44)
had regenerated. The guide had both `needs_wall_jump` and `needs_shoot`.
The region climb had no shot button. Skipping the prefix failed, and adding
only `U+X` also failed. The candidate passed the same test that failed on
the original. Its 950-frame return comprised 218 reactive frames, 274
searched frames and 458 reactive frames. Both blocks cleared at frames
2,173 and 2,221 from the boot save. The last ordinary frame in the source
room was (21,651). The exit settled at `0xB482` with E28 and PB5.

`seed3_result.json` and `seed3_buttons.npy` beside the patch hold the report,
hashes and 2,794 SNES-12 frames. Replaying the inputs from the boot save
matched the final WRAM hash. The return still took 32s in one timed run.
This is a single-seed development result. The live checkout still needs the fix.

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
G=snes/super_metroid
T=$G/tests
A=$G/recordings/maprando_bench/agy_20261212
S=roms/maprando/seed_3
git apply --check "$A/bubble_shots.patch"
git apply --check "$A/ship_refill.patch"
.venv/bin/python -m super_metroid.maprando --rom "$S/maprando_basic_seed3.sfc" \
  --state "$S/boot_landing.state" --steps 3 --width 160 --jobs 5 --json
# After integrating the movement candidates, before changing planner priorities
.venv/bin/python -m pytest -q -m rom "$T/test_maprando_runner.py::test_rom_seed3_exits_bubble_mountain_after_pickup"
.venv/bin/python -m pytest -q "$T/test_maprando_skills.py" -k 'ship or refill'
```

#### 2. Stop counting partial reports as finished seeds

- [ ] In `maprando/bench.py`, keep process outcome separate from gameplay.
  Track requested, attempted, succeeded, failed and interrupted steps,
  completed horizons, seed victories, stop reasons and missing reports.
  `_build_seed_result_from_report` labels every parsed run `ok`.
  `compute_totals` sums elapsed times and takes already truncated failure lists.
  Measure batch elapsed time separately. Aggregate all failure counts before
  truncating for display. Count traversed exits separately from graph links.
- [ ] Pass a monotonic deadline through `runner.py` to skills and the depth
  loop in `routes/skills/beam.py`. Stop before another retry, wide search or
  merge. On interruption, restore the last committed leave and return partial
  results. Keep a per-seed progress file updated atomically after every
  decision, including the active goal. Read it after a hard timeout and reap
  the worker pool. A killed worker's missing history is unknown.
- [ ] Keep `nav_meta` and `_wj_detail` in `StepRecord`. Log source, target,
  observed exit, required techniques, retry, tier, reactive stop, handoff,
  search depth, elapsed time and before/after resources. Separate committed
  inputs from discarded rollouts. Today a door timeout and a failed wall
  search can both become `leg_0_walljump_no_hit`.
- [ ] Acceptance tests should classify the five v3 rows as three budget stops,
  one exhausted frontier and one hard timeout. Simulate a deadline mid-search
  and a subprocess dying after two steps. Retain both steps with no fabricated
  failure. Reject or label comparisons with different seeds, starts, budgets,
  worker counts or widths. The planned 60-step run needs its own baseline.

**Why now** — With five jobs, a separate seed 5 trace picked up Space Jump
on step 2. Step 4 reached West Ocean after a long Landing Site n2 → n3
search. Step 5 used two ordinary beam searches in West Ocean. The runner
checked its 160s limit again at 210.7s. This explains how the 25s grace
window can be lost. The original v3 timeout has no trace to recover.

#### 3. Fix planner and executor disagreements

Add regressions in `tests/test_maprando_{world,runner,reactive_nav,combat}.py`
at the caller that uses each result. The first two cases reproduce with the
real logic index and no ROM.

| Priority | Reproduction | Change and acceptance |
|---|---|---|
| P0 | In `0xACB3` at n8 with PB5, E39, n1 yellow, n2 red and n8 collected, mark n8→n3 and n3→n3 failed once. With two retries the next plan begins `intra_door` to n9 (Main Junction). The live runner tried to change rooms at (213,555). | `world._intra_step_kind` defaults to a door. Collapse internal junctions into their route or execute a region waypoint. Only traversable doors can originate a transition. Charge each failed approach once and keep the crossing eligible from other approaches. |
| P0 | Link Landing Site n2 to Spazer Room n1, collect n2 there and record two failed n1→n1 crossings. `choose_next_goal(max_retries=2)` still picks that known crossing. | Check directed retry counts when expanding existing links. Pick an alternative or stop with a blocker. Reset affected attempts on real capability or resource changes. |
| P0 | A forced successful region hit on the final wall-jump item leg returned `ok` with the Power Bomb still visible and capacity zero in a controlled test. `_is_item_collected` also accepts unrelated gains. | Validate the target collection bit or a specific inventory change before committing. Preserve the item goal through the climb. Test adjacent pickups, duplicates and Nothing. Roll back mismatches without credit or resetting retries. |
| P0 | Tier 0 accepts any settled room change. `runner.py` records the requested door, substitutes n1 for an unknown arrival and assumes a reverse link. | Check the outgoing cap/position against the intended source before recording the observed arrival. Replan on wrong exits. Treat unverified reverse links and one-way doors conservatively. Test an accidental exit and unknown arrival. |
| P1 | A call with `elevator_direction="UP"` omitted `elevator_dir` on the reactive path, which defaults to DOWN. | Thread direction through the first and post-leg reactive calls and verify both directions from rest through a settled destination. |
| P1 | With all four objectives and the adapter's `f_BeatSuperMetroid`, `world._is_boss_room_active` still selects Mother Brain. It checks `f_DefeatedMotherBrain`. | Unify flag mapping, objective checks and combat readiness. Count one decision per step. After a failed boss rollout, restore frames and state, back off and replan. Test the actual adapter flag through the planner. |

#### 4. Make movement fast enough for a long run

- [ ] **Wall jumps** — In `maprando/skills.py`, use the unsimplified corridor
  and live tiles to distinguish a straight wall, a change of side, a ledge and
  a regenerating block. Search short approach, spin, release, kick and landing
  sequences from the current snapshot. Try both directions using
  `routes/skills/walljump.precise_walljump_once` and the common pulse helpers.
  Check actual contact, renewed ascent and gained footing. Re-read the tiles
  after shots. Replay only the best prefix and replan at the next obstacle.
  Reject death, excess damage, wrong doors and lost height. On a stall restore
  the best viable footing and use the bounded beam fallback.
- [ ] **Separate the hard cases** — Compare the original and reactive handoff
  states with their actual energy and momentum. Seed 4 reaches Kassiuz n1 at
  (39,898), E62 from Green Bubbles Tunnel. At width 160 both simplification
  tolerances (52 and 20 px) failed, at depths 93 and 95. The full retry at
  width 224 with the other escalations did reach Fast Pillars in 633 frames,
  E61, then Landing Site in 244 frames, E36. Keep those successor checks.
  Test the Landing Site spire without Space Jump and the mixed Bubble shaft
  separately. Only consider infinite bomb jumps with Morph and Bombs.
- [ ] **Space Jump** — For seed 5, trace the 1,400-frame reactive cap on
  Landing Site n2 → n3 and the stall in West Ocean n1 → n4. Try intermediate
  ledges and release/repress timing from live spin and vertical velocity.
  Compare the same leave through the following room. Keep search fallback.
- [ ] **Proposed speed gate** — Run each case from its real predecessor and
  several varied test entries. Preserve the successor, ammo and health floor.
  Measure median and p95 solve time, fallback share and committed frames.
  Aim for a median below 5s on already-solvable climbs at five jobs, with no
  fewer clears. Entry offsets are test inputs only. Defer training until
  telemetry shows where a learned action prior would reduce search cost.

#### 5. Go from exploration to a finish

1. **Matched 8 and 20 steps.** Preserve the 16 successes and 4 pickups in
   the two-seed smoke run. At the v3 settings target five usable reports,
   no hard timeout, at least one real pickup and a successful subsequent exit
   on each seed. Report per-seed progress and stalls. A repeated walk between
   known rooms adds no discovery. Log unique locations, traversed doors,
   objectives and longest interval with no new information.
2. **60 then 150 steps.** Extend post-run sphere scoring to steps 3–6
   (`evaluate_against_spoiler` and `compute_totals` currently summarize 1–2).
   Count unevaluated seeds explicitly. Prioritize the earliest missed reachable
   progression item, then test refills, elevators, gray doors, combat and
   post-fight drops with live entry resources. Verify the first boss flag and
   a subsequent useful exit before scaling up. Rank the next fixes by seeds
   unblocked and seconds recovered.
3. **One complete blind seed, then unseen seeds.** Read the allowed objectives
   from the run configuration, gate Mother Brain, detect the live escape event
   and route through observed connections under the timer. Reuse room skills
   from `combat/escape.py` where applicable. Its fixed vanilla room order
   cannot determine randomized destinations. Confirm ship boarding and
   credits. Record committed SNES-12 actions including boot and replay from
   power-on with zero restores or RAM writes. Audit before a Clean claim.
   Freeze settings and report every attempted held-out seed including losses.

#### Reproduce and compare from repo root

Use the headless exports and `G`, `T` above. Always give a candidate a fresh
output name. The current offline suite passed 154 tests. With both patches
in an isolated copy, 155 offline tests passed. Run the seven existing
ROM cases in two processes. Combining them failed when Fastcore tried to
switch from seed 3 to seed 1 in one process. The two groups passed 2 and 5.

```bash
.venv/bin/python -m pytest -q "$T"/test_maprando_*.py "$T"/test_pathfind_inventory.py "$T"/test_beam*.py -m "not rom and not ml"
.venv/bin/python -m pytest -q -m rom "$T"/test_maprando_plumbing.py
.venv/bin/python -m pytest -q -m rom "$T"/test_pathfind_inventory.py "$T"/test_maprando_reactive_nav.py "$T"/test_maprando_runner.py
.venv/bin/python -m compileall -q "$G"/{maprando,rooms,routes/skills}

tag=$(date -u +%Y%m%dT%H%M%SZ)
bench=super_metroid.maprando.bench
.venv/bin/python -m "$bench" --seeds 1-2 --steps 8 --width 160 --jobs 16 --parallel 2 \
  --timeout 180 --compare ab_hybrid_s12.json --out "agy_${tag}_8.json" --spoiler-eval
.venv/bin/python -m "$bench" --seeds 1-5 --steps 20 --width 160 --jobs 25 --parallel 5 \
  --timeout 180 --compare v3_hybrid.json --out "agy_${tag}_20.json" --spoiler-eval
# First long baseline. Use this output as --compare for later matched 60-step runs.
.venv/bin/python -m "$bench" --seeds 1-5 --steps 60 --width 160 --jobs 25 --parallel 5 \
  --timeout 600 --out "agy_${tag}_60.json" --spoiler-eval \
  --save-graphs "$G/recordings/maprando_bench/agy_${tag}_60_graphs"
```

For a new A/B pair, repeat the same command with `--no-reactive` and its own
output name. Report the checkout and patch hashes, start states, model,
per-seed stops, first failed goal, verified pickups, budgets and next test.
Only compare like settings. Keep the v3 and two-seed files intact.

### Sniq any% 3653M −6f shave: rules check and experiment plan (2026-12-12)

The shaved movie is `recordings/sniq_any_3653M_shaved_minus6f.lsmv` (method in
the [TAS shave guide](TAS_SHAVE_GUIDE.md); tools on the `multicore` branch).
This is a separate tape track. It does not count as Clean or PRKD progress,
because it edits a published tape on bsnes v085 and keeps Sniq's 713
opposing-D-pad frames, which Clean forbids. Report it as a TAS edit only.

**Rules check against [TASVideos MovieRules](https://tasvideos.org/MovieRules), read 2026-12-12.**

| Rule | Finding | Status |
|---|---|---|
| Start from power-on, no savestate | The archive has no savestate or SRAM. ROM SHA-256 and `coreversion` (`bsnes v085 (Compatibility core)`) match the published file | Pass |
| Input changes only, no memory writes | Frames 0–126,540 and the last 1,164 frames match `tas/ref/sniq_any_3653M.lsmv`. Escape 1 adds three one-frame Y presses and drops five held `B+Left` frames. The guide and the movie's subtitle say five Y toggles, but the file has three. Climb adds `Y+X` to one frame and `R` to another, and drops one `A` frame. No new opposing-D-pad frames | Pass |
| Timing runs from power-on to the final necessary input | Independent power-on replay on the in-process bsnes v085 host: the ship is boarded (`pose 0x9B`) after input frame 129,706, against 129,712 for the original. Takeoff (`gs 0x26`) and credits (`gs 0x27`) also come exactly 6 frames earlier (130,346/130,362 vs 130,352/130,368). This session did not repeat the standalone lsnes run | Pass on this core |
| The improvement must be in gameplay; there is no minimum size | From f126,220 to boarding both movies run 2,981 game-loop frames, so `$05E5` and `$05B6` stay in step. Escape stalls drop from 30 to 24 (Escape 1 16→11, Climb 3→2; Escape 4 10 and Landing Site 1 unchanged). Lag is the main loop overrunning the frame. That is console behaviour, not a glitch | Pass |
| Time saved only because of emulation accuracy does not count | **E0 + E1 passed:** replayed both movies cold from power-on on `bsnes v085` **Accuracy** (`-DPROFILE_ACCURACY`, built from `lsnes/bsnes`): `orig` boards at `129,712` (`takeoff 130,352`, `credits 130,368`), `-6f` boards at `129,706` (`takeoff 130,346`, `credits 130,362`, exact `-6f` gap AND bit-identical 128 KiB WRAM SHA-256 `490b3391...` to Compatibility). On `snes9x_libretro` and `mesen_s`, both movies desync identically (`0xDF8D`, `(173,159)`). E1 `WaitForNMI` profiler confirmed real slack (`+0.22L` to `+3.49L`) on all dodged frames | Pass |
| Credit anyone whose input file you work from | Fixed: `authors` now reads `Sniq, vinchinzu` | Fixed |
| Movie metadata is honest | Fixed via `tas/shave.py export`: `rrdata` restored verbatim (`20,601` bytes, identical to `#3653M`), `rerecords` set back to `369,385` (search rollouts reported separately), `subtitles` stripped (`0` lines), `metadata_issues: []`. Booted cleanly in standalone `lsnes rr2-β25` (`0` WRAM diff bytes vs `bsnes_v085` at `f250`) | Fixed |

In spirit this is a real, input-only gameplay improvement on the original
emulator, now verified on both `bsnes v085` Compatibility and Accuracy cores.
It is still 6 frames out of 129,712, and nearly all the input is Sniq's. The
fair use is to post it in the Super Metroid TAS thread for the next
improvement rather than submit an obsoletion on its own. That decision belongs
to the owner. Reproducible tooling now lives in `snes/super_metroid/tas/shave.py`
(`tests/test_tas_shave.py`).

**What the decompiled C and the replay trace show** (`snes_editor/super_metroid_rl/sm_rev/src/`;
trace from the bsnes replay above):

- The main loop calls `NextRandom` (`$80:8111`) once per game-loop frame
  (`RunOneFrameOfGameInner`). Enemies and projectiles add more calls. On a lag
  frame `Vector_NMI` skips the loop. So a lag dodge leaves `$05E5` and `$05B6`
  unchanged, and a shave of N game-loop frames shifts RNG by at least N calls.
- Enemy init resets RNG to a constant: Sidehopper 37, Beetom 23, Lavaquake
  rocks 17, two Roach states 11. Lava and acid rooms byte-swap it
  (`room_fx_hdma.c`). Sniq's run resets RNG 18 times at room load. A reset
  removes the RNG drift left by any earlier time save. `$05B6` parity and SPC
  phase still carry through. These are the RNG windows that contain a boss:

  | Window (movie frames) | Opens | Closes | RNG reads inside |
  |---|---|---|---|
  | 0–26,474 | power-on | Green Pirates Shaft (Beetom) | Ceres Ridley f9,978, Bomb Torizo f23,905 |
  | 41,338–50,143 | Red Tower | Cathedral Entrance (Sidehopper) | Kraid f45,019 |
  | 61,730–68,313 | Wasteland | Wasteland, on the way back | Ridley f64,390 |
  | 78,554–106,756 | Ice Beam Gate Room | Green Pirates Shaft | Draygon f89,317, Phantoon f101,024 |
  | 113,201–end | Tourian Hopper Room | none | Mother Brain f116,224, escape |

  The stretches between them (Brinstar 26,474–41,338, Norfair 50,143–61,730
  and 68,313–78,554, Tourian 106,756–113,201) have no boss.
  All 18 resets:
  Green Pirates Shaft ×2, Early Supers ×2, Green Brinstar Beetom, Etecoon
  E-Tank ×2, Big Pink, Green Hill Zone, Red Tower ×2, Cathedral Entrance,
  Wasteland ×2, Frog Speedway, Ice Beam Gate ×2, Tourian Hopper.
- Escape explosions. On even `$05B6` frames `RoomCode_GenRandomExplodes_Nonblank`
  picks a random screen position and spawns an explosion sprite if the tile
  there is not blank. The `_4th` variant does this every fourth frame. Escape
  lag therefore depends on RNG and frame parity at room entry, and Parlor's
  fire-jet timers are seeded from `$05E5` when the room loads.
- Music. `DoorTransition_WaitForMusicToClear` holds the door until the music
  queue is empty, and then the new song set goes over the APU handshake. The SPC
  runs on its own clock, so the upload can end a frame later. This is where the
  Ridley and Baby −1f dodges were absorbed.
- These routines read bits of `$05B6`: Phantoon (8 sites), Draygon (3),
  Ki-Hunter projectiles (3), Ceres Ridley and Samus drawing. An odd shift flips
  their mod-2 checks. Mod-4 and mod-8 checks need a shift that is a multiple of 4 or 8.
- The compare CSV's apparent R6/R12 wins over the TAS (−58f, −61f) are an
  artifact of different boundaries. From first control to the door the TAS
  takes 1,611f in Ceres Ridley and 857f in Landing Site (WR RTA 1,610f and
  913f). The only same-loadout, same-boundary bot room ahead of the TAS is
  `sniq_any_v1` R37 Early Supers return, 901f vs 902f, on snes9x.

**Experiments, in order.** Run them on the in-process `bsnes_v085` host from
per-room states. A candidate counts only after a power-on replay reaches
boarding and `gs 0x27`, and the movie syncs in standalone lsnes.

| # | Experiment | Evidence | Method and gate | Ceiling |
|---|---|---|---|---|
| E0 | Commit the tools; check a second core | Saves that come only from emulation accuracy are discounted. No search script is in the repo | Add one `tas/shave.py` (sweep, repair, verify, export) to the existing `tas/` package. Replay both movies on the bsnes v085 accuracy core in lsnes and, through the `.bk2` export, on BizHawk bsnes. Pass if the gap stays 6, or if both movies desync at the same place | Protects −6f |
| E1 | Lag-slack profiler | 232 blind patterns found no further dodge among Escape 1's 11 stalls | Port `fastcore/idle_loop.patch` to the libsnes host as a logger. Record the scanline when the CPU first reaches the `WaitForNMI` loop (`$80:8343`), and time per ROM bank. List frames that overrun by under ~2 scanlines and the bank that dominates each one (`$A0`–`$B3` enemies, `$86` enemy projectiles, `$90`/`$91` Samus, `$8F` room code, `$B4` sprite objects such as escape explosions) | Target list for E2/E3 |
| E2 | Drop inputs before near-lag frames | The guide found that Hyper Beam shots into empty air do not call RNG, but every shot costs projectile and sprite time | For each E1 target, drop X presses whose shots hit nothing and aim presses that change no outcome. `$05E5` and `$05B6` must match at the next door | The 24 stalls left in the escape |
| E3 | Search the whole escape at once | No music upload after f126,220. The Escape 4 walljump skip saved 1–2f locally and failed only on Parlor fire-jet slot 5 | Beam search over discrete escape edits (walljump skip, door heights, shot timing, E2 drops), scored by boarding frame. Each evaluation is ~3,500 frames (~10 s), so 16 workers try ~100 candidates a minute. RNG, explosion lag and fire jets are all part of the score | −1 to −2f known, plus stalls |
| E4 | Recover the frames music uploads absorb | The Ridley dodge (edit f66,167) stayed bit-exact for 13,813 frames and the Baby dodge (edit f114,981) for 2,167. The uploads at f79,984 and f117,115 then gave the frame back | On the dodge branch, try one-frame low-impact presses in the ~60 frames before the door that queues the music, so the upload starts on a different cycle. Accept when the state after the upload equals the original shifted by −1. Repeat at each later upload | −1f per dodge; −2f found |
| E5 | Movement shaves inside an RNG window | Movement shaves failed only on RNG | Choose shaves whose RNG drift ends at a reset in the table above with no RNG read in between. Keep the shift a multiple of 2 (4 or 8 where the table's routines run). Shift the rest of the movie and repair any desync with `routes/skills/tas_follow.py`. Use E4 at each music upload | Per room |
| E6 | Move the bot's R37 win onto bsnes | `sniq_any_v1` R37 is 901f vs 902f with the same entry and loadout. Its RNG drift ends at the Beetom reset at f31,424, which comes before any boss | Replay the R37 skill on bsnes from Sniq's row-37 entry (movie inputs `[29754, 30656)`). Shift the rest of the movie by −1 and check up to the first music upload. Then apply E4. Use the same recipe for later bot rooms that beat the TAS on matched boundaries | −1f |

Do E0 first. E1 feeds E2 and E3, which are self-contained because the escape
has no music upload. E4 is what lets any save before f117,115 reach the
finish, so build it before E5 or E6.

**Execution results (2026-12-12):**

- **E0 — Done (`tas/shave.py`, `tests/test_tas_shave.py`):**
  - Added `snes/super_metroid/tas/shave.py` (`diff`, `export`, `verify`, `cross-core`, `sweep_room_lags`, `repair_downstream_lag`, E1 profile parser) and `tests/test_tas_shave.py` (20/20 passed with `test_tas_movies.py`; `compileall` clean).
  - Re-exported `recordings/sniq_any_3653M_shaved_minus6f.lsmv` preserving Sniq's 20,601-byte `rrdata` verbatim, `rerecords=369385`, `authors="Sniq, vinchinzu"`, `0` subtitles, `711` L+R / `2` U+D unchanged (`metadata_issues: []`). Verified standalone `lsnes rr2-β25` boot (`diff_bytes=0`, `fcnt=150`, `sha=efd57a31f77e7a4c` at `f250`).
  - Cross-core cold power-on checks: `bsnes v085` Compatibility `-6f` (`board 129,706`, `takeoff 130,346`, `credits 130,362`, WRAM `490b3391...`); `bsnes v085` Accuracy (`-DPROFILE_ACCURACY`) `orig` `129,712` (`149c15e0...`) vs `-6f` `129,706` (`490b3391...`, exact `-6f` gap & bit-identical WRAM); `snes9x_libretro` & `mesen_s` both desync identically (`0xDF8D`, `(173,159)`).
- **E1 — Done (instrumented `bsnes v085` `WaitForNMI` profiler):**
  - Hooked `$80:8338` (`WaitForNMI` entry), NMI lag flag (`$05B4 == 0`), and per-ROM-bank master clocks (`$80..$BF`); bit-exact WRAM vs stock `bsnes_v085`.
  - All dodged frames in `-6f` have positive margin (`+0.22L` to `+3.49L`: Escape 1 `f126542 +3.49L`, `f126546 +0.46L`, `f126548 +0.40L`, `f126556 +1.35L`; Climb `f128530 +0.22L`, `f128541 +0.39L`, `f128542 +0.77L`).
  - Tightest remaining Escape lags: Escape 1 `f126554` (`1.84L`), `f126562` (`2.09L`), `f126573` (`2.28L`); Escape 4 `f127605` (`3.67L`), `f127615` (`5.71L`); Climb `f128537` (`17.17L`), `f128533` (`34.67L`); Landing Site `f129675` (`18.90L`). Dominant banks on every Escape lag are `$A0` (`enemies_mgr`, 20–39%) and `$81` (OAM spritemaps `$81:89AE`, 15–27%).
- **E2 — Done (Escape 1 OAM/aim/HUD sweep):**
  - 1,092 single/multi-frame `L/R/UP/DOWN/Y/SELECT/X` toggles/holds across Escape 1's tightest lags yielded `0` hits (`e2_play < 373`), confirming Escape 1's remaining 11 lags (`>= 1.84L`) resist single-room aim/HUD dodges.
- **E3 — Partial (Escape 4 walljump-skip sweep):**
  - Found 35 parameterized `y=395` walljump-skip landings `-1f` to `-4f` earlier (`f127622..127625`, 5 distinct RNG seeds, `dfcnt=+1..+6`). Best branch (`d-2f_L5_tL0_tU24 cut+0`, `rng=0x9CC1`) reached Climb play entry **`-1f` earlier (`f128510` vs `f128511`)** at `x=47.2FFF` (vs `m6` `x=39.8FFF`); needs a Climb short-charge re-alignment (or `(171.FFFF, 263)` re-convergence) to evaluate Parlor/Landing Site boarding.
- **E4 — Breakthrough (root cause & `-2f` Ridley stack to Wrecked Ship / Phantoon):**
  - E1 profiler showed Maridia (`0xA6A1 → 0xCF80`) absorption was a **`0.097L` (`132` master clocks)** `FadeOutScreen` (`$82:E2DB`) lag edge, NOT an unavoidable SPC wait. A 1-frame `FadeOutScreen` toggle (`xor@79843 A`) carried Ridley `-1f` bit-exact for **32,363 frames** (past Maridia, Botwoon, Draygon, Crateria) to Wrecked Ship `0x94FD` `FadeInScreen` (`0.02L` = `28` master clocks over VBlank).
  - Stacking a 2nd zero-RNG Ridley dodge (`lag@65657 xor@65653 Yx2` + `lag@66171 xor@66167 Yx2` = **`-8f` candidate**) + Bubble Mountain repair (`xor@72632 Yx1`) + Precious→Draygon repair (`xor@89230 X`) + `0xD340` `FadeOutScreen` repair (`xor@95446 X`) **crossed Maridia with ZERO repairs**, cleared **Draygon 100% bit-exact at `-2f` (`-8f` total)**, and reached Wrecked Ship (`0x94FD`, `m6=98,530`). Accepting `+1f` at `0x94FD` (`-7f` total) then cleared the **entire Phantoon fight (`0xCD13`) 100% bit-exact** up to the Wrecked Ship power-on music upload (`0xCD13 → 0xCC6F`, `m6=103,411`).
  - Baby Metroid (`f114,981 L`) upload runs `f117,113..117,149` (`$80:808B..9F`), overrunning VBlank by `10.50L` at `f117,149`; single-frame toggles in `f117,090..117,149` yielded `0` hits.
- **E6 — Proved locally on `bsnes_v085`:**
  - Replaying `sniq_any_v1_r044_clean.npz` `[33022:33923]` from Sniq's R37 entry (`f29,753`) on `bsnes_v085` cleared in **901f vs 902f (`-1f`)** with bit-exact subpixel re-convergence (`216.8000, 1163.FFFF`), exact Beetom RNG re-convergence (`1749/1749` frames), and stayed bit-exact `-1f` across **7 rooms / ~9,000 frames** (`f30,654 → f39,384`) before diverging at the Brinstar transition (`0x9CB3 → 0xA293`).
- **Next actions to land `-7f` / `-8f`:**
  1. **Finish the `-8f` Ridley stack (closest to credits):** Repair the `0.02L` Wrecked Ship `FadeInScreen` edge from `m8x_f98250.state` (`0x94FD` `FadeOutScreen` `m6=98,250..98,350` toggle) so `m8x` enters Wrecked Ship and Phantoon at `-2f`, then cross the Phantoon exit (`m6=103,411`) and MB1→MB2 (`f117,115`) music uploads (either `-2f` jump or `FadeOutScreen` toggle) to board at `129,704` (`-8f`).
  2. **E3 Escape 4 → Climb short-charge search:** From the `-1f` Climb entry (`f128,510`, `x=47.2FFF`), search Climb short-charge + Parlor/Landing Site inputs scored directly by ship boarding (`pose == 0x009B`).
  3. **E6 R37 `-1f` forward chain:** Repair the Brinstar `f39,384` transition (`0x9CB3 → 0xA293`) via `FadeOutScreen` toggle and chain past downstream music uploads.

## KPDR on the bank tools · 2026-12-17 (paused mid-chain)

Goal from the owner: the old KPDR route runs on today's skills and chains end
to end. The slow spots are in [routes/KPDR_GAPS.md](routes/KPDR_GAPS.md), with
the per-leg table in `routes/KPDR_GAPS.csv`.

- **Record:** `kpdr_v11_rows` (v11 1:05:46.22, 236,773f). It is proven from
  power-on through the bank (`recordings/speed_benchmarks/kpdr_v11/`).
- **Work bank:** `kpdr_v12_rows`. It is the record, with these changes in its
  `profile.json` (each one has a dated note):
  - 54 PRKD skill swaps that keep items, ammo and energy.
  - PRKD skills in place of the stored buttons on rows 20, 121, 122 and 163.
  - Row 36 plays PRKD rows 31–33 as a list of skills.
  - Rows 88 and 94 moved to PRKD skills.
- **Chain state:** written through R035 at −2,397f against the record. R036 was
  checked alone and clears in 1,284f (−253f). Rows from R036 on in the bank are
  stale (an older partial run). Logs are in
  `recordings/speed_benchmarks/kpdr_v12/chain_*.log`.

**Resume, in order:**

1. Chain the rest:

   ```bash
   splice bank chain kpdr_v12_rows 36 339 --write --jobs 12
   ```

   On a failure at row N: try PRKD's skill for the same rooms (KPDR_GAPS.csv
   `prkd_skill`), or another registry variant. Point the rule at it in
   `profile.json` (a list of targets plays one skill per room), then resume
   from N.
2. Rows already known to fail from the record's own entry:
   - 102: Double Chamber; PRKD `play_double_chamber_to_wave_skip_pack` skips the
     pack.
   - 133: elevator Power Bomb.
   - 164: Maridia Tube; PRKD breaks the tube in an earlier room.
   - 331: Mother Brain 1–2; PRKD plays the whole room with
     `play_mother_brain_full_wide`.
3. `splice bank assemble kpdr_v12_rows kpdr_v12 --out-dir recordings/speed_benchmarks/kpdr_v12`
   runs the power-on proof. Then `bank status kpdr_v12_rows`.
4. Next gains (KPDR_GAPS.md):
   - Early Supers as PRKD's three skills: −1,713f, but it costs a Super.
   - Big Boy skip, budgeted against Mother Brain's energy.
   - The Bat Cave and Red Tower farms.
   - Ice Snake, Escape room 4 and Mt. Everest.

## Process and cleanup · 2026-12-16

The owner reset the rules for the frame-shaving stage (no more entry-delay
ban; see `AGENTS.md`, "How work gets done here"): the chained total is the
measure, waits and drop fishing are allowed when the chain pays for them,
alternatives are chosen by rollout, skills stay robust to entry, and economy
thresholds are route data. PRKD v2–v10 plan history moved to
[`research/plan_prkd_v2_v10_archive.md`](research/plan_prkd_v2_v10_archive.md);
the R52 luck probe moved to [`RNG.md`](RNG.md).

**Done.** `python -m super_metroid.splice bank fork|chain|diff|status|check|assemble`
(`splice/bank.py`) replaces the per-version scripts that lived only in the
gitignored `recordings/` tree (`prkd_v7..v9/chain_v*.py`,
`prkd_v10/check_bank.py`, `prkd_v10..v11/assemble_v*.py`; left on disk,
nothing imports them). `bank diff` prints frames and exit E/M/S/PB per row
against another bank. 26 functions nothing referenced were deleted from
`routes/kpdr` and `combat`.

**Done (second sitting, 2026-12-16): KPDR on the bank tools.**
- `bank` takes any route. A bank with `bank.json` + `profile.json` carries its
  own rows and rules; `bank import STEM BANK --profile P` cuts a proven stem
  into one. Rows without a rule replay their banked buttons through
  `route_policy._retime_saved_row` (the idle retime the old build used).
  `bank status` prints skill rows against stored buttons.
- The KPDR v11 record (`v11_tas_f_clean`, 1:05:46.22, in `../retro`) is bank
  `kpdr_v11_rows`: 225 rows, 197 skill rows (87.7% of Ceres→ship frames),
  27 tape rows (29,097f). `bank check` replays every row after the boot into
  the next entry; a dry `bank chain kpdr_v11_rows 13 21` is +0f on every row.
  R002 f203 and R003 f26 pressed LEFT+RIGHT; LEFT was dropped (same RAM at the
  next entry), so the bank is D-pad legal.
- The same frame was the reason PRKD R001's skill (`ceres/outbound.py`,
  `CERES_FIRST_TAS_PAD`) no longer re-chained since the 12-14 beam change: the
  pad is now RIGHT only and the skill reproduces the banked R001 byte for byte
  (dry `bank chain prkd_v11b_rows 1 4`: +0f).
- Deleted: the `splice chain` board search (`solve_tape_chain`), the Scaffold
  pipeline (`splice/{cards,credits,grade,lanes,leases,manifest,preflight,
  prepare,ranges,tapes,select,schema,errors}.py` and the `preflight`, `cards`,
  `prepare`, `grade`, `assemble`, `range`, `assemble-range`, `credits`
  commands), `tape_census.py`, `build_product_chain_board.py`,
  `prkd_envelope.py`, `legacy/`, `scripts/tools/zeni_ocr/`, 12 per-room probe
  CLIs in `scripts/probe/`, and the Draygon research scripts under `docs/`.
  `splice chain --replay --stem STEM` still proves a stem.

**Done (third sitting, 2026-12-18): consolidation & 14-VOD ShinyZeni integration.**
- **One chooser (`routes/skills/race.py`):** added `RecordingRolloutSession`, `LineResult`, and `best_line(session, candidates, cost=...)` to play alternatives on separate rollouts and replay the lowest-cost winner's exact buttons without restoring the recording session (`tests/test_economy_and_race.py`).
- **Economy table & 14-VOD loader (`routes/economy.py`):** centralized PRKD economy gates (`PRKD_GATES`, `gate_warnings`, `gate_cost`) and the 14-VOD ShinyZeni ledger loader (`load_zeni_ledger`). Wired gates into `gravity_run.py`, `ocean_return.py`, `prkd_return.py`, `tourian/entry.py`, and `splice/bank.py` (`bank chain` and `bank diff` now flag `!GATE` violations automatically; new `splice bank zeni BANK` ranks gaps against 14-VOD spread, median exit stock, and fastest VOD clip timestamps).
- **Full-run Zeni ledger & farm atlas:** upgraded `review/vod_ledger.py` (default `--rows 2-202`, `--from-csv`, `--ours`, deterministic-vs-variable ranked gap table), `scripts/farm_atlas.py` (14-VOD farm frequencies + full R12–R202 left-drop scan on `prkd_v12_pass3_rows`), and `review/vod_trace.py` (defaults to `prkd_v12_pass3_clean` and attaches 14-VOD ledger fields).
- **File size & registry hygiene (`CODING_STANDARDS.md`):** consolidated `gravity_run.py` (2,118→1,993), `maprando/runner.py` (2,065→1,996), `prkd_return.py` (2,035→1,993), and `vod_trace.py` (2,026→1,948) so **zero source files exceed 2,000 LOC**; pruned 33 completely unreferenced `_SKILL_SPECS` entries in `splice/route_policy.py`.

**Done (fourth sitting, 2026-12-19): room-first `routes/rooms/` architecture & helper consolidation.**
- **Room-first layout (`routes/rooms/`):** moved all 17 room area packages/modules (`ceres`, `crateria`, `gauntlet`, `brinstar`, `red_tower`, `spazer`, `kraid`, `norfair`, `wave`, `ice`, `wrecked_ship`, `maridia`, `tourian`, `guides`, `data`, `room_ids.py`, `rooms.py`, `tas_rooms.py`) out of `routes/kpdr/` into `routes/rooms/`, leaving only the legacy assisted-Phantoon continuous spine table + transparent compatibility redirect in `routes/kpdr/` (and `splice/route_policy.py` normalizes legacy `routes.kpdr.<area>` strings from local `scratch/` bank profiles).
- **Constraint-aware crossing catalog (`routes/rooms/catalog.py`, `python -m super_metroid.routes.rooms`):** indexed all 249 unique `(from_room, to_room)` crossings across 151 rooms with `CrossingVariant` inventory/resource/tag constraints, `select_crossings`, `play_best_crossing` (with optional `race.best_line` racing), and `--overlaps` inspection (160 single-variant, 89 multi-variant consolidation targets).
- **Shared rollout & pause-menu primitives:** added singleton-safe `rollout_env` + `replay_actions` + `.actions` on `RecordingRolloutSession` (`routes/skills/race.py`), guarding `best_line` and `R105`/`R108`/`R109` against nested fastcore aliasing, migrating `R166`/`R167` (`prkd_return.py`) off live-session `set_state` probes, and deleting 11 duplicate `RolloutSession` recorder subclasses across 7 files. Unified the three separate pause-menu beam toggle loops (`combat/ridley.py`, `combat/botwoon.py`, `tourian/entry.py`) into `set_pause_beams` / `equip_beams_via_pause` (`routes/controller_common.py`), deduplicated 5 Wave `_play_rle` helpers into `routes/rooms/wave/geometry.py`, and consolidated 10 duplicate `_u16` copies onto `ram.ram_u16`.
- **Dead-code & doc hygiene:** pruned 21 unreferenced functions (~670 LOC across 13 files), deleted 39 orphan `.pyc` / empty `zeni_ocr/` artifacts and unused `prkd_v6.json`, and archived completed PRKD v12 / v13 pass 4–5 notes into `docs/research/plan_prkd_v12_archive.md`.

**Next, in order:**

1. **Review the 89 multi-variant room overlaps** (`python -m super_metroid.routes.rooms --overlaps`). Merge equivalents into constraint-adaptive room skills after checking their exits (starting with the active Pass 7 rooms: `R105/108/115/116/128/130`, `R158/163`, `R176/183`).
2. **Adopt `rollout_env` + `race.best_line` incrementally** as rooms are touched, replacing legacy `env.em.set_state` live-session probes and `try/except TimeoutError` chains.
3. **Adopt `routes/economy.py` thresholds** in the remaining Norfair/boss modules (`combat/phantoon.py`, `ws_basement.py`, `business_to_gate.py`, `cathedral.py`, `_to_bat_cave_mid.py`, `prkd_gauntlet.py`) as they are edited.
4. **Owner decisions on inactive packages:** `generalist/` (ADR 0009, 2.9k LOC), unused `direct_weights` scripts (`circuit_compiler` is live), legacy human-tape recording tools in `scripts/tools/`, `dev/*_dev.py`, `demo/`, and the 48 unreferenced `play_*` functions in `routes/super_norfair_rbo/`.

## Commands

The bank loop, proof and audit: `AGENTS.md` → Commands. A script that starts
a beam search (directly or through a skill) must guard its body with
`if __name__ == "__main__":`; the pool uses `spawn` and an unguarded probe
respawns itself until the box hits load 100.
