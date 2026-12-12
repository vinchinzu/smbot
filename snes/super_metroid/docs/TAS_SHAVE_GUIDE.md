# Super Metroid TAS Frame-Shaving Guide (`bsnes_v085` / `.lsmv`)

Lessons, working recipes, and dead ends from shaving **2 verified frames (`-2f`)** off Sniq's published Any% TAS (`sniq_any_3653M.lsmv`, TASVideos #3653M: `129,712` → `129,710` frames, ship boarding `f129711`, takeoff `f130351`, credits `f130367`) natively on the in-process `bsnes_v085` (`libsnes`) core.

---

## 1. Environment & Tooling Setup (Critical Traps)

- **Core location:** In-process `bsnes_v085` (`libsnes`) and `.lsmv` export live on branch `multicore` (`/home/v/01_projects/11_games/super_metroid-multicore`), not yet on `main`.
- **Import path trap:** If `.venv` is symlinked to `main`, `.venv` `.pth` entries resolve to `main`. Always run scripts from the `multicore` worktree with:
  ```bash
  PYTHONPATH=$PWD:$PWD/snes QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy .venv/bin/python ...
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
- **Verified `#3653M` results:**
  - **Escape 1 (`0xDE4D`, 16 play lags):** 17 different 1-frame `Y` (`0x002`, item cancel) toggles eliminated 1 lag frame with **zero RNG shift** (`Parlor slot 5 = 27` exact match) and synced cleanly to credits at `-1f`. Accepted edit: `idx=126559` (`f126560`: `['B','LEFT']` → `['B','Y','LEFT']`), deleting lag `f126569`.
  - **Climb (`0x96BA`, 3 play lags):** 1-frame `R` (`0x800`) toggle at `idx=128545` (orig `128546`, `f128547`: `['RIGHT']` → `['RIGHT','R']`) eliminated lag `f128548` (orig `f128549`) right before shinespark launch, stacking cleanly to **`-2f` (`129,710` frames)** with zero desync.

### B. Exact Subpixel Re-Convergence & Movement Shaves (Worked Locally, Blocked Only by Escape Fire-Jet RNG)
- In **Escape 4 (`0xDEDE`)**, skipping Sniq's `y=443` walljump (`f127600..f127630`) eliminated 7–8 lag frames and saved **`-1f` to `-2f`** locally while re-converging to **bit-exact subpixel `(171.FFFF, 263)`** and staying bit-exact for 615 straight frames.
- Adding 2 single-frame `R` lag dodges (`k=4`, `k=48`) and removing 1 redundant `A` frame on Climb shinespark launch (`f128550`) + 1 frame `clear_RIGHT` at Climb top (`f128776`) delivered a verified **`-1f` Parlor entry (`f128975`) at exact subpixel `x=358.B000, pose=001A`**, staying bit-exact for 286 straight frames into Parlor (`k=0..285`).
- **Takeaway for next time:** Movement shaves that change the count of *non-lag* frames work great in rooms **without** downstream RNG-seeded hazards, or when paired with an upstream RNG manipulation point.

### C. Exporting & Verifying `.lsmv` Archives
- Preserve original movie metadata (`rom.sha256`, `rom.hint`, `coreversion = "bsnes v085 (Compatibility core)"`, `starttime.*`) and **always set `strip_opposing_dpad=False`** when editing existing TASes (e.g., Sniq intentionally holds `LEFT+RIGHT` during Climb top jump `f128789..f128798`!).
- Verify three layers after export:
  1. `parse_lsmv(out)` bit-exact round-trip.
  2. Full cold power-on replay (`env.reset()` → frame `0` through `gs=0x27`) on `bsnes_v085` directly from the exported `.lsmv` file.
  3. Boot the exported `.lsmv` directly in standalone `lsnes` (`make_dev_env(backend="lsnes", movie=...)`) and assert 128 KiB WRAM `diff_bytes == 0` vs `bsnes_v085`.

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

## 4. Highest-Value Targets for Next Session (Going Beyond `-2f`)

The **Zero-RNG-Shift Lag-Dodge** sweep only tested 2 escape rooms (`Escape 1` and `Climb`, plus 1 pass on `Escape 4`). Sniq's full 129,710-frame run has **199 room segments** and hundreds of gameplay lag frames across Crateria, Brinstar, Norfair, Wrecked Ship, Maridia, and Tourian:
1. **Scan `trace.npy` (`$05B6` stalls while `gs == 0x08`) across all 199 rooms** to rank rooms by play-lag count.
2. **Run the zero-RNG-shift lag-dodge sweeper backwards from Tourian → Maridia → Norfair → Brinstar → Crateria:**
   - Start near the end of the run first so full-run verification is fast (seconds instead of minutes) and downstream boss-AI sensitivity is minimized.
   - Expand the button set beyond single-frame `Y`/`SELECT`/`L`/`R`/`X` to include 2-frame toggles and pairs (`Y+SELECT`, `L+R`, `B` release during air/idle, etc.).
3. **Check `Escape 1` round 2 (`15` remaining play lags) & `Escape 4` (`10` play lags)** with 2-frame toggles / button pairs (`dur=2, 3` or `Y+L`, `Y+R`, `SELECT+Y`) — `stack_zero_rng_shaves.py` only tested 1-frame single buttons!
4. **Revisit the Escape 4 walljump skip (`-1f` to `-2f`)** only if paired with a clean upstream RNG re-roll (or an Escape 4 variant whose net non-lag count matches a safe Parlor fire-jet phase where `slot 5`..`slot 15` are all off when Samus passes).
