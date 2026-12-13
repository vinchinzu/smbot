# Super Metroid TAS Frame-Shaving Guide (`bsnes_v085` / `.lsmv`)

Lessons, working recipes, and dead ends from shaving **6 verified frames (`-6f`, `-99.836 ms`)** off Sniq's published Any% TAS (`sniq_any_3653M.lsmv`, TASVideos #3653M: `129,712` → `129,706` frames, `35:58.312` → `35:58.212`, ship boarding `f129707`, takeoff `f130347`, credits `f130363`) natively on the in-process `bsnes_v085` (`libsnes`) core.

---

## 1. Environment & Tooling Setup (Critical Traps)

- **Tooling & Core location:** Reproducible tooling lives on `main` in `snes/super_metroid/tas/shave.py` (`diff`, `export`, `verify`, `cross-core`, lag sweep/repair, E1 profiler parser) and auto-loads `retro_harness/{cores,libretro}.py` from the sibling `multicore` worktree (`/home/v/01_projects/11_games/super_metroid-multicore`) without touching `main`'s `fastcore`. Run directly from repo root:
  ```bash
  QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy .venv/bin/python -m super_metroid.tas.shave diff snes/super_metroid/tas/ref/sniq_any_3653M.lsmv snes/super_metroid/recordings/sniq_any_3653M_shaved_minus6f.lsmv
  ```
- **Throughput:** Single-threaded `env.em.rollout_u16(0, masks_ptr, n, n, addrs_ptr, n_addrs, out_ptr)` runs at **~340–360 f/s** on `bsnes_v085` (~6 min for a full 129k cold power-on trace). Fanning out across `ProcessPoolExecutor(max_workers=16)` gives **~5,000+ f/s** aggregate — essential for lag-dodge and trajectory sweeps.
- **Always dump checkpoints first:** Run one full baseline trace saving:
  1. A compact WRAM trace (`room_id`, `game_state`, `x`, `x_sub`, `y`, `pose`, `vx`, `vx_sub`, `vy`, `speed_counter`, `frame_cnt $05B6`, `rng $05E5`, `timer $0943`).
  2. Savestates every 1,000 frames plus at every room's gameplay start (`gs == 0x08`).
- **True ending verification:** `pose == 0x00E0` is only crouching/landing on the ship, **not** boarding. Always run `+700` idle frames past the final movie input and assert:
  - `+1f`: `pose == 0x009B` (ship boarding; requires `DOWN` pressed while grounded inside `1148 <= x <= 1160`)
  - `+641f`: `game_state == 0x26` (ship takeoff)
  - `+657f`: `game_state == 0x27` (Zebes explosion / credits)

---

## 2. What Worked (Winning Playbook)

### A. Zero-RNG-Shift Lag Dodging (Highest-ROI Technique — Delivered Both `-2f` Saves)
- **Why it works:** On a lag frame, the game loop does not execute, so neither `$05B6` (frame counter) nor `$05E5` (`RandomNumber` LCG) advances. If a 1-frame button toggle eliminates 1 lag frame and you delete that 1 frame from the input stream:
  - Real-time movie length drops by **`-1f`**.
  - Total executed **non-lag** frames stay **identical (`+0` RNG calls)**.
  - `$05E5` RNG downstream stays **100% bit-exact** to the reference TAS — meaning escape fire jets (`0xE1FF`), enemy patterns, and room transitions stay completely synchronized all the way to credits!
- **How to find them fast:**
  1. Identify every gameplay lag frame (`$05B6[i] == $05B6[i-1]` while `gs == 0x08`) in a target room.
  2. For each lag frame `L`, fuzz 1-frame XOR toggles of low-side-effect buttons (`Y`, `SELECT`, `L`, `R`, `X`, `UP`) at offsets `L - 1 .. L - 9`, deleting frame `L` from the stream.
  3. Filter fast inside the room on `door_exit_frame (gs == 0x09) < baseline_exit_frame`.
  4. Immediately verify hits all the way to ship boarding (`pose == 0x009B`) and credits (`gs == 0x27`).
  5. Repeat greedily in rounds across lag-heavy rooms.
- **Verified `#3653M` results (`-6f` total, `129,706` frames, `35:58.212`):**
  - **Escape 1 (`0xDE4D`, 16 play lags → 11 remaining):** Stacked **5 zero-RNG-shift lag dodges (`-5f`)** using 1-frame `Y` (`0x002`, Item Cancel) toggles:
    - Round 1 (`-1f`): `edit=f126560 Y`, `del=f126569` → synced cleanly to credits.
    - Round 2 (`-3f` w/ Climb): `edit=f126549 Y`, `del=f126551` → stayed bit-exact for 2,000f, then popped 1 extra downstream lag at Climb `f128534`; **repaired** with 1-frame `Y` toggle at `f128531` → synced cleanly to credits (`129,709f`).
    - Rounds 3+4 (`-5f` total): Round 3 (`-4f`) alone hit the Escape 3 → Escape 4 **mod-3 door fade-out boundary** (`gs=0x0B` at `f127317`, adding `+2` extra non-lag frames/RNG calls), but **stacking Round 4 right on top of Round 3 (`-2f` at once)** jumped cleanly across the mod-3 fade boundary, hitting exact Escape 4 entry (`fcnt=39309, rng=0x0297`) and syncing straight to credits (`129,707f`) with zero repairs.
    - Round 5 (`-6f` total): Stacked one more `Y` dodge in Escape 1 (`e4_play` `-3f` exact, `fcnt=39309, rng=0x0297`), then auto-repaired 1 downstream Climb lag (`div@128531`, repaired with 1-frame `X` at `128528`) → **`129,706` frames (`-6f`, `35:58.212`)**, takeoff `f130347`, credits `f130363`.
    - Deep 232-pattern scan confirmed Escape 1's remaining 11 lags yield `0` further single-lag dodges.
  - **Climb (`0x96BA`, 3 play lags → 2 remaining):** 1-frame `R` (`0x800`) toggle (`orig f128547`: `['RIGHT']` → `['RIGHT','R']`) eliminated lag `orig f128549` right before shinespark launch (`-1f`, stacked cleanly with all 5 Escape 1 shaves to `-6f`).
- **Key Lessons — Cascaded Downstream Lag Repair & Door-Fade / SPC700 Boundaries:**
  1. **Always auto-repair single downstream lag frames:** A local zero-RNG lag dodge shifts real time by `-1f`, which can shift SNES NMI/DMA phase 2,000+ frames later and cause 1 harmless extra lag frame downstream (e.g., Climb `f128534`/`f128531`). Toggling a single `Y`/`X`/`L`/`R` frame 1–15 frames before that downstream lag snaps the run right back onto the exact rail.
  2. **Step past mod-3 door-fade boundaries with multi-frame stacking:** If `-1f` hits a door fade-out boundary (`gs=0x0B` adding `+1`–`+2` frames/RNG calls), don't abandon it — stack a 2nd lag dodge in the same room (`-2f` at once) to jump across the fade cadence.
  3. **SPC700 music-upload absorption upstream of Escape:** Full 199-room backwards sweep of all 524 real non-elevator gameplay lag frames (excluding `pose=0x9B` and `pose=0x00` elevators) found exact `+300f` 17/17 zero-RNG lag dodges in **Tourian Baby Metroid (`0xDCB1`, `edit=114981 L, del=114983`)** and **Ridley (`0xB32E`, `edit=66167 dur=2 Y, del=66171`)**. They stayed bit-exact for **2,167 frames** and **13,813 frames** respectively before hitting the **MB1→MB2 music upload (`f117115`)** and **Maridia area music upload (`f79984`, `room=0xCF80`)**, where the asynchronous SNES SPC700 audio handshake stretched by `+1f` and absorbed the single `-1f` save. Crossing an SPC700 music upload cleanly requires stacking `>= 2f` upstream within the same music-upload interval (or finding a multi-frame movement shave).

### B. Exact Subpixel Re-Convergence & Movement Shaves (Worked Locally, Blocked Only by Escape Fire-Jet RNG)
- In **Escape 4 (`0xDEDE`)**, skipping Sniq's `y=443` walljump (`f127600..f127630`) eliminated 7–8 lag frames and saved **`-1f` to `-2f`** locally while re-converging to **bit-exact subpixel `(171.FFFF, 263)`** and staying bit-exact for 615 straight frames.
- Adding 2 single-frame `R` lag dodges (`k=4`, `k=48`) and removing 1 redundant `A` frame on Climb shinespark launch (`f128550`) + 1 frame `clear_RIGHT` at Climb top (`f128776`) delivered a verified **`-1f` Parlor entry (`f128975`) at exact subpixel `x=358.B000, pose=001A`**, staying bit-exact for 286 straight frames into Parlor (`k=0..285`).
- **Takeaway for next time:** Movement shaves that change the count of *non-lag* frames work great in rooms **without** downstream RNG-seeded hazards, or when paired with an upstream RNG manipulation point.

### C. Exporting & Verifying `.lsmv` Archives
- Always export via `super_metroid.tas.shave export` (`export_patched_lsmv`), which clones the base `.lsmv` zip preserving `rrdata` (`20,601` bytes) verbatim, keeps `rom.sha256`, `rom.hint`, `coreversion = "bsnes v085 (Compatibility core)"`, `starttime.*`, sets human `authors` (e.g., `"Sniq, vinchinzu"`), preserves Sniq's `rerecords` (`369385`, reporting search rollouts separately), strips `subtitles` for sharing, and **never strips opposing D-pad** (`711` L+R, `2` U+D intact — Sniq intentionally holds `LEFT+RIGHT` during Climb top jump `f128789..f128798`).
- Verify four layers after export:
  1. `shave.py diff <base> <edited>` confirms `metadata_issues == []` and `rrdata_bytes.identical == True`.
  2. Cold power-on replay (`env.reset()` → frame `0` through `gs=0x27`) on both `bsnes v085` Compatibility AND `bsnes v085` Accuracy (`-DPROFILE_ACCURACY`; verified exact `-6f` gap and bit-identical 128 KiB WRAM SHA-256 `490b3391...`).
  3. Cross-core sanity check on `snes9x_libretro` and `mesen_s` (both movies desync identically at `0xDF8D`).
  4. Boot the exported `.lsmv` directly in standalone `lsnes rr2-β25` (`make_dev_env(backend="lsnes", movie=...)`) and assert 8 KiB Low WRAM `diff_bytes == 0` vs `bsnes_v085` (`f250`: `fcnt=150`, `sha=efd57a31f77e7a4c`).

---

## 3. What Did NOT Work (Dead Ends & Traps to Avoid)

| Area / Idea | Why It Failed | Lesson for Next Time |
|---|---|---|
| **Movement shave in Escape 4 (`-1f` / `-2f`) → Parlor fire jets (`0xE1FF`)** | Skipping Sniq's 8 walljump lag frames added `+7` non-lag frames (`+6` net `RandomNumber` calls). Parlor's 16 fire-jet timers (`enemy +0x36`, e.g. `$10EE`) are seeded sequentially from `$05E5` on room load: `MOD slot 0..9 == SNIQ slot 6..15`. Slot 5 (`x=623, y=192`) shifted from `27` (off) to `13` (firing at `k=286`, knockback `pose=0x0053`). | Any edit that alters *non-lag frame count* shifts `$05E5` along the LCG chain. Prefer **zero-RNG-shift lag dodges** during Escape, or pair movement shaves with an RNG shift. |
| **RNG manipulation via Hyper Beam (`X`), bombs, jump dust, or skids during Escape / MB3 wait** | Hyper Beam shots into empty air, landing dust, skids, and regular morph bombs do **not** call `$80:8111` (`RandomNumber`) during escape/MB3 wait; `$05E5` stayed bit-exact (`0x30F0` / `0x6294`). | Don't fuzz `X` shots in empty rooms expecting `$05E5` changes. Confirm `$05E5` actually diverges on a 2-second test before launching 16-worker sweeps. |
| **RNG manipulation via X-Ray Scope (`hud_item=5`) during MB3 death wait (`f125065..126305`)** | Opening X-Ray Scope (`pose=0x00D6`) *does* change `$05E5` and adds lag frames, **but** X-Ray freezes Mother Brain's death timer, delaying the escape timer (`$0943`) by `+30f`. | X-Ray Scope is not free during Mother Brain's death wait. |
| **RNG manipulation in MB2 fight (`f119000..f119384`)** | Toggling `X` at `f119035`/`f119045` changed `$05E5`, but MB2's AI reads `$05E5` and immediately changes attack patterns, killing Samus. | If manipulating RNG upstream, choose a room/cutscene where no subsequent boss AI breaks before the target room. |
| **MB3 final Hyper Beam 1 frame earlier (`f125062` → kill `f125063`)** | Breaks Sniq's fast Mother Brain death-cutscene alignment, incurring a **`+353f` penalty** (`$0943` timer starts at `f126715` vs `f126362`). | Never touch MB3's kill frame without re-aligning the death-cutscene phase. |
| **MB2 kill 13 frames earlier (`f119371` vs `f119384`)** | Hits Mother Brain's fixed walk-cycle / Baby Metroid cutscene lock (`pose=0xE9` pinned at `f120229`, walljump-out `pose=0xCC` pinned at `f120227`). `0f` net gain. | Check for hard cutscene locks before optimizing boss DPS. |
| **Landing Site direct shave (`f129580..f129712`)** | Sniq's arm-pumping on `f129581..f129672` is already pixel-optimal (`+0.0000 px` left via beam search). Delaying the jump past `f129673` gains ground speed temporarily (`+16.4 px` by `f129680`) but triggers **4–13 rain/ship lag frames**, arriving slower. Single-button fuzzing around `f129683` lag also yielded 0 hits. | Sniq's Landing Site is tight; don't spend time micro-optimizing `f129580..f129712` unless entering earlier or dodging `f129683` with multi-frame changes. |
| **Parlor arm-pump early exit (`f129381` vs `f129383`, `-2f`)** | Enters Landing Site at `vx=2.0` instead of `2.2`, causing Samus to hit the `x=161` fire jet before Speed Booster invincibility activates. Early unmorph is blocked by the low morph tunnel ceiling until `x=1091` (`f129340`). | Door-exit velocity (`vx`, `sc`) into Landing Site is a hard constraint for clearing `x=161`. |
| **Escape 3 early exit (`f127308` vs `f127317`, `-9f`)** | Entering the right door lower (`y=139`) adds `+18f` of vertical door scroll into Escape 4 (`+9f` net loss). | Always measure door-transition + next-room `gs == 0x08` play-start frame, never just `gs == 0x09` exit frame! |
| **Climb early unspin door trigger (`f128806 xor X`)** | Un-spinning raises Samus's hitbox so she triggers the top door 1f earlier (`f128808`) at `y=31` instead of `y=25`, which adds `+4f` of vertical door scroll into Parlor (`+2f` net loss). | Same rule: measure `next_room gs == 0x08`, not `prev_room gs == 0x09`. |
| **Escape 1 airborne mockball (`f126368`, `vx=2.7`)** | Slower than Sniq's accelerating run (`vx=3.6`) due to heavy explosion lag and lower block geometry at `x=373`. | Verify lag count, not just theoretical horizontal velocity. |
| **Searching blind before inspecting 1 divergence frame** | Multi-minute 16-worker sweeps wasted time when a 2-second frame-by-frame print immediately revealed the exact cause (e.g., `x=359` vs `358`, `s5_t=13` vs `27`, or wrong `(x,y)` filter). | **Rule:** Always write a 2-second diagnostic print first; only fan out across 16 workers once the exact failure frame and RAM cause are known. |

---

## 4. Highest-Value Targets for Next Session (Going Beyond `-6f`)

The ordered experiment plan (E0–E6), updated TASVideos rules check, E0–E6 execution results, and RNG-reset window table are in [plan.md](plan.md#sniq-any-3653m-6f-shave-rules-check-and-experiment-plan-2026-12-12). The cleaned `-6f` file has three Escape 1 `Y` presses, not five, and passes all TASVideos metadata and cross-core checks.

1. **Finish the `-8f` Ridley stack (`f65,653 + f66,167`, closest to credits):** Already verified bit-exact at `-2f` across Bubble Mountain (`xor@72632 Yx1`), Maridia music upload (0 repairs), Botwoon, Precious (`xor@89230 X`), Draygon, and `0xD340` (`xor@95446 X`) to Wrecked Ship (`0x94FD`, `m6=98,530`), and at `-7f` cleanly through the entire Phantoon fight (`0xCD13`) up to Wrecked Ship power-on (`m6=103,411`). Repair the `0.02L` `0x94FD` `FadeInScreen` edge via a `FadeOutScreen` toggle (`m6=98,250..98,350`), then cross `m6=103,411` and `f117,115` to board at `129,704` (`-8f`).
2. **E3 Escape 4 walljump skip → Climb short-charge search (`-1f` to `-4f`):** Parameterized `y=395` landings already reached Climb entry `-1f` earlier (`f128,510` vs `f128,511`, `x=47.2FFF`); search Climb short-charge + Parlor/Landing Site inputs scored directly by ship boarding (`pose == 0x009B`).
3. **E6 `sniq_any_v1` R37 Early Supers `-1f` on `bsnes_v085`:** Already proved `901f` vs `902f` with exact subpixel & Beetom RNG re-convergence across 7 rooms (~9,000f) to Brinstar `f39,384`; repair the `0x9CB3 → 0xA293` transition and chain forward.
4. **Multi-lag simultaneous / 2–3 frame sequences in Escape 4 / Climb / Landing Site:** E1 profiler showed Escape 1's remaining 11 lags are `>= 1.84L` (and E2's 1,092 aim/HUD toggles gave `0` hits), while Escape 4 has tighter `3.67L` / `5.71L` targets (`f127,605`, `f127,615`).
