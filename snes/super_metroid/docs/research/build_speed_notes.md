# PRKD v5 Build-Speed Bottlenecks & Fastcore/Search Optimization Notes

> Concrete measurements and codebase audit from the PRKD v5 build pass (32-thread box, `snes9x_fast_libretro.so` PGO v2 built).
> Intended as an actionable reference for the **fastcore/search agent** and **build-tooling** work.

---

## 1. Filtered `--reuse-dir` (10–20× Wall-Clock Win) & `build_v4.py` Cache Gaps

- **Observed:** Running [`build_v4.py`](../../recordings/speed_benchmarks/prkd_v4/build_v4.py) without `--reuse-dir` re-solves ~170 untouched v4 rooms from scratch (**30–60+ min** across 4 windows).
- **Workaround that works today:** Symlinking validated v4 rows into a filtered directory (`prkd_v5_reuse_untouched`) **excluding** the ~28 upgraded v5 rows lets untouched rooms revalidate via `_rejoin_banked_leg` (`build_v4.py:117-160`) in **0.2–1.2 s/row** (automatically falling back to the live skill only if the join shifted or resources regressed) while guaranteeing upgraded rows always run fresh.
- **Why `build_v4.py`'s content-addressed cache misses too often (`build_v4.py:179-191`):**
  1. **Single-file source fingerprint:** `source_digest = _sha(Path(source).read_bytes())` (`build_v4.py:185`) hashes only `inspect.getsourcefile(inspect.unwrap(play))`. Edits to imported helpers (e.g. `routes/kpdr/wave/searched.py`, `routes/skills/beam.py`, `routes/controller_common.py`) do **not** invalidate the cache, forcing manual `--cache-dir` resets.
  2. **Brittle exact-entry key:** `key` (`build_v4.py:188-190`) includes `_sha(entry)` (exact 430 KB entry-state SHA-256). Any 1-frame, RNG, or HP shift upstream causes a cache miss even when old buttons still join cleanly — which is why `--reuse-dir` beats `--cache-dir` across shifted prefixes.

### Actionable Build-Tooling Changes (`recordings/speed_benchmarks/prkd_v4/build_v4.py`)
1. Add `--no-reuse-rows` / `--force-rows` (accepting ranges/lists like `103-104,115-119`) so filtered reuse needs no symlink directory.
2. Emit a per-row manifest (`v4_manifest.json`) alongside the bank recording `(rule_id, target, source_sha, git_tree_or_helper_shas)`; have `--reuse-dir` auto-skip rows whose rule target or skill/helper hash changed.
3. Add `--jobs N` (setting `RETRO_SM_MAX_JOBS=N` before importing/running skills) so multi-window runs cannot accidentally oversubscribe the box.

---

## 2. Worker Contention vs. Hardcoded `jobs=` Under-Utilization

- **Oversubscription (parallel builds):** `rollout_jobs()` (`dev/common.py:172-176`) defaults to `max(1, cpu_count - 4)` = **28 workers** (and `combat/phantoon.py:1136` defaults to `cpu_count - 2` = **30** on legacy fallback). Running 4 unthrottled `build_v4.py` processes concurrently spawns **112–128 workers** on 32 threads, causing **3–5× per-room slowdown** (observed: R195 MB + R196–R202 took **45 min** under 4-way contention vs. **~5 min** uncontended).
- **Existing cap (`RETRO_SM_MAX_JOBS`):** `dev/common.py:175-176` already honors `RETRO_SM_MAX_JOBS`, **except** for legacy callers that bypass `rollout_jobs`:
  - `routes/kpdr/brinstar/spore_spawn.py:316` (`workers=min(24, os.cpu_count() or 8)`)
  - `routes/kpdr/brinstar/big_pink.py:278` (`workers=16`)
- **Opposite bug — hardcoded small `jobs=` + persistent-pool thrash:**
  `retro_harness/fastcore/pool.py:82-89` keys the single persistent pool on `(key, jobs)` and calls **`shutdown_pools()`** whenever `jobs` changes (~1.5–2.0 s spawn tax each time). Many PRKD `BeamSpec`s hardcode tiny `jobs=` values, both starving the 32-core box (3.5–4.7× slower) **and** thrashing the persistent pool mid-room:
  - `routes/kpdr/norfair/prkd_gauntlet.py`: `jobs=8` on almost every leg of R115/R116/R117, plus `jobs=16` (`:141,804,833`) and `jobs=7` (`:166`) — R115 alone transitions `8 → 16 → 7 → 8` (3 pool respawns inside one room!).
  - `routes/kpdr/norfair/lower_norfair_approach.py`: `jobs=6` on both R108 Volcano legs (`:243,253`), `jobs=7`/`3` on Kronic Viola drops (`:295`), `jobs=8`/`16` (`:210,387`).
  - `routes/kpdr/norfair/prkd_escape.py`: `jobs=24` and `jobs=20` throughout (`:52-1254`) — thrashes against default `28`.
  - Other hardcoded caps: `ice/business_to_gate.py:613` (`jobs=4`), `brinstar/charge_return.py:77` (`jobs=4`), `norfair/_to_bat_cave_mid.py:843,896` (`jobs=12`), `norfair/speed_return.py:494,693` (`jobs=16,12`), `kraid/varia_return.py` & `norfair/business_frog.py` (`jobs=24`), `combat/ridley.py:1583` (`jobs=14`).

### Actionable Concurrency Rules
- Prefer **1 sequential `build_v4.py`** with filtered reuse; when running `N` parallel window scouts, set `RETRO_SM_MAX_JOBS=$((28 / N))`.
- Set `jobs=0` on all PRKD `BeamSpec`s (let `rollout_jobs` + `RETRO_SM_MAX_JOBS` govern concurrency uniformly) so the persistent `SearchPool` stays hot at one worker count across the entire build.

---

## 3. Heaviest Single-Room Wall-Clock Bottlenecks (Uncontended, 32 Cores)

| Row | Room / Skill | Observed | Exact Location | Verified Root Cause(s) |
|---|---|---:|---|---|
| **R119** | Metal Pirates (`_plan_echo_kill`) | **564 s (9.4 m)** | `combat/metal_pirates.py:509-913` | 0/56 first-kill candidates found a 2nd kill (now `_FIRST_KILL_CANDIDATES=28` at `:516`). Each worker runs `_room_probe` → `_last_kill` → `_kill_candidates` (2 dirs × 7 `_CHARGE_VARIANTS` × 384–768 `_SPARK_GRID` plans) sequentially; **plus** `blocks[0x7E0000]` 128 KiB WRAM copy on every `_w()`/`:522` & `_pirates()`/`:65` (~900 KiB/frame!), `env.step()` numpy alloc per frame, and `race.py` running `skip_dsp=False` + fresh `Pool`. |
| **R104** | Wave Pickup (`play_wave_pickup_to_double_chamber`) | **465 s (7.8 m)** | `routes/kpdr/wave/wave_to_double.py:152`, `searched.py:87-132` | **`collect_orb()` (`searched.py:114-123`) runs `26 × 3 × 26 = 2,028` rollouts (~200k frames) single-threaded on stock `session.env` (full PPU + DSP!)** with `blocks[0x7E0000]` copies. Plus `_EXIT` runs `smooth=True` (`beam.py:682`) single-threaded on stock `session.env`. |
| **R103** | Double Chamber (`play_double_chamber_to_wave_skip_pack`) | **413 s (6.9 m)** | `routes/kpdr/wave/double_to_wave.py:420-496` | 4 wide `play_beam` legs (`width=400/140/360/200`, `chunk=3`); primary `_DC_SILL` timed out at 300f and retried at `width=500, max_frames=420` (`:490`). **All 4 legs have `smooth=True`**, running `O(N²)` single-threaded smoothing on stock `session.env`. |
| **R117** | Red Kihunter (`play_prkd_red_kihunter`) | **248 s (4.1 m)** | `routes/kpdr/norfair/prkd_gauntlet.py:410-570` | All 4 legs hardcoded to **`jobs=8`** (`:473,506,526,560`) — 3.5× under-parallelized — with 20+ chord palettes. |
| **R108** | Volcano (`play_volcano_to_kronic`) | **226 s (3.8 m)** | `routes/kpdr/norfair/lower_norfair_approach.py:236-265` | Both `_VOLCANO_SHAFT` (`width=240, max_frames=420`) and `_VOLCANO_TUNNEL` (`width=220, max_frames=400`) hardcode **`jobs=6`** (`:243,253`) — 4.7× under-parallelized. |
| **R115** | Worst Room (`play_prkd_worst_room`) | **195 s (3.2 m)** | `routes/kpdr/norfair/prkd_gauntlet.py:44-220` | 5 legs hardcoding **`jobs=8, 16, 7, 8, 8`** (`:64,141,166,189,211`) — 3.5–4× under-parallelized + 3 mid-room pool respawns. |
| **R116** | Amphitheatre (`play_prkd_amphitheatre`) | **172 s (2.9 m)** | `routes/kpdr/norfair/prkd_gauntlet.py:223-408` | 5 legs all hardcoding **`jobs=8`** (`:249,272,351,376,398`) + optional `width=220` retry (`:322`). |
| **R59 / R62** | West Ocean (`89 s`) / Bowling (`72 s`) | **89 s / 72 s** | `routes/kpdr/wrecked_ship/gravity_run.py:438,525` | Wide `chunk=3` beams (`width=240..500`, `max_frames=800..900`) + `smooth=True` on stock `session.env`. |

### Quick Skill-Level Wins (Expected Impact)
- **R104 `collect_orb` (`searched.py:87-132`):** Parallelize over `race_map` (with `skip_dsp=True` + persistent pool) or a fastcore worker using `wram` + `step_mask`: **~400 s → <5 s**.
- **R119 `metal_pirates.py`:** Switch `_w()` / `_pirates()` to `getattr(env, "wram", None) or env.data.memory.blocks[0x7E0000]`, use `em.step_mask` in `_Tally`/`_charge_actions`/`_spark_outcome`, enable `skip_dsp=True` in `_planning_env` & `race.py`, and pre-filter runway / early-exit `_last_kill` or tighten `_SPARK_GRID`: **~564 s → <30 s**.
- **R108 / R115 / R116 / R117:** Drop hardcoded `jobs=6..16` to `jobs=0`: immediate **~3–4.5×** speedup (**~840 s → ~200–250 s** combined).
- **`beam.py:smooth_actions` (`beam.py:682-762`):** Run smoothing on a fastcore worker (e.g. `pool.apply` on the already-warm persistent `SearchPool` with `skip_dsp=True` + `step_read_u16` / `wram`) instead of stock `session.env`. Cuts post-beam smoothing on R103, R104, R59, R62, and every `smooth=True` leg by **~5–10×**.

---

## 4. Fastcore Caller Audit & Hot-Path Analysis (For the Fastcore Agent)

### 4.1 Caller Coverage Matrix

| Caller | Fastcore (`make_search_env`) | `skip_dsp=True` | Persistent `get_pool` | `StateSlots` (shm) | Zero-copy `wram` / `step_mask` | Notes |
|---|:---:|:---:|:---:|:---:|:---:|---|
| `routes/skills/beam.py` (`beam_search`, `sweep_drops`, `clear_room`) | ✅ | ✅ | ✅ | ✅ | ✅ | **Gap:** `smooth_actions()` (`:682`) runs on stock `session.env` with `blocks[0x7E0000]`. Legacy `_init()` (`:380`) lacks `skip_dsp`. |
| `combat/phantoon.py` (`_search_doppler`, exit) | ✅ | ✅ | ✅ | ✅ | ✅ | Legacy `_search_init` (`:1082`) lacks `skip_dsp`, `get_pool`, `StateSlots`. |
| `routes/skills/race.py` (`race`, `race_map`) | ✅ | ❌ | ❌ | ❌ | n/a | Used by `metal_pirates`, `botwoon`, `draygon`. Fresh `Pool` per call (~1.5–2 s overhead) + `skip_dsp=False` (1.67× slower). |
| `combat/metal_pirates.py` | ✅ | ❌ | ❌ | ❌ | ❌ | `_w()`/`:522` & `_pirates()`/`:65` copy 128 KiB `blocks[0x7E0000]` every read; `env.step()` allocates numpy array per frame. |
| `combat/ridley.py:1551-1610` | ✅ | ❌ | ❌ | ❌ | ❌ | Fresh `Pool(jobs=14)` + pickles 430 KB states over IPC pipes. |
| `combat/kraid.py:218-340` | ✅ | ❌ | ❌ | ❌ | ❌ | Fresh `Pool` + `skip_dsp=False` + pickles 430 KB states. |
| `combat/botwoon.py:1461` / `combat/draygon.py:1331,1383` | ✅ | ❌ | ❌ | ❌ | — | Inherits `race.py` (`skip_dsp=False`, fresh `Pool`). |
| `routes/kpdr/tourian/metroid_search.py:175-235` | ✅ | ❌ | ❌ | ❌ | ❌ | Fresh `Pool`, `skip_dsp=False`, pickles 430 KB states, `blocks[0x7E0000]` every frame, `set_button_mask`+`step`. |
| `combat/mother_brain.py` (`:588-1902`, ~20 sites) | ❌ | ❌ | ❌ | ❌ | ⚠️ | All lookaheads (`zeb1_skip`, morph tunnel, MB2 dodge/checkpoints) run single-threaded on stock `session.env` (full PPU+DSP!). |
| `routes/kpdr/wave/searched.py:collect_orb` (`:87`) | ❌ | ❌ | ❌ | ❌ | ❌ | 2,028 rollouts single-threaded on stock `session.env` (~400 s on R104!). |
| `combat/spore_spawn.py:780` & `routes/kpdr/brinstar/big_pink.py:247` | ❌ | ❌ | ❌ | ❌ | ❌ | Still call `make_dev_env()` (stock `stable-retro` with rendering + DSP!) inside worker pools. |

### 4.2 Where Time Goes Inside `beam.py` & `fastcore` (`retro_harness/fastcore/`)

Verified fastcore v2 baseline on this machine (`docs/routes/PRKD_SUB_WR_PLAN.md` at `7952fba`, lines 105–106):
- **Full exact (`skip_dsp=0`):** `1,738 fps` (`575 µs/frame`).
- **Search (`skip_dsp=1`):** `2,894 fps` (`345 µs/frame`), **`fs_restore` = `65 µs`**.
- **Uncompressed snes9x savestate size:** **430,181 bytes (~420 KiB)** per snapshot (`dev_b1_bigpink_entry.state`):
  - `RAM` 131,072 B · `SRA` **131,072 B** *(SM only uses 8 KiB SRAM — 120 KiB is dead padding!)* · `SND` **66,560 B** · `VRA` **65,536 B** · `FIL` 32,768 B · `PPU` 2,649 B · `CPU/REG/DMA/CTL/TIM` 368 B.

On a heavy beam depth (`width=400`, `18` chords, `chunk=3` → **7,200 child rollouts / 21,600 frames per depth**):
1. **Emulator stepping dominates (~75–80% of worker CPU):** `21,600 × 345 µs = 7.45 s` CPU (`~266 ms` wall on 28 workers).
2. **`fs_restore` / `fs_save` overhead (`~6–16%` depending on chunk, worse on `chunk=1/2`):** `7,200 × 65 µs = 468 ms` CPU/depth (`~6%` on `chunk=3`, `~9%` on `chunk=2`, `~16%` on `chunk=1`). `retro_unserialize` (`fastsnes.cpp:214-219`) copies and parses all 420 KiB through `S9xUnfreezeFromStream` (including unused 120 KiB SRAM, 65 KiB `SND` even when `skip_dsp=1`, 64 KiB `VRA`, and post-load PPU/sound fixups).
3. **Python per-frame & IPC overhead in `beam.py:_expand` (`beam.py:469-511`):**
   - `_step_fast` (`beam.py:397-406`) calls `em.step_read_u16` and allocates a **17-key Python `dict`** + float math (`_features_from_words`) on **every frame** `n = 0..chunk-1` of all 7,200 children (21,600 dict allocs/depth), even when `no_damage=False` and `climbing=False`.
   - `fs_rollout_u16` (`fastsnes.cpp:223-243`) already exists in C++ to restore + step a full chunk in one ctypes call, but has **zero callers** in Python.
   - `pool.map(_expand, batch, chunksize=1)` (`beam.py:616`, `:1018`, `:1306`) dispatches 300–500 individual IPC round-trips per depth.

### 4.3 Highest-Leverage Fastcore & Search Engine Targets
1. **Upgrade `race.py` (`routes/skills/race.py`) to `get_pool()` + `skip_dsp=True` + shared-memory start state:** immediately accelerates `metal_pirates`, `botwoon`, `draygon`, and any `race`/`race_map` caller by **1.67× + zero pool-spawn tax**.
2. **Add a slim in-memory search snapshot API (`fs_fast_save` / `fs_fast_restore`) in `fastsnes.cpp`:** for `StateSlots` (internal search-only, never exported), skip dead SRAM tail (120 KiB), skip DSP/sound post-load fixups when `skip_dsp=1`, and skip PPU tile-cache / colour-brightness rebuilds when `render=0` (verify bit-exact on all non-SND blocks with `fastcore verify`). Cuts snapshot footprint from **420 KiB → ~170–230 KiB**, slashing `restore` latency and L2/L3 cache pressure across 28 workers (especially valuable for `chunk=1/2` and adaptive chunking).
3. **Batched C++ chunk expansion (`fs_expand_chords` or adopting `fs_rollout_u16`) in `beam.py:_expand`:** run the `chunk`-frame loop (checking `gs == 8`, `E > 0`, `no_damage`, and optional goal box in C++) and return only final-frame u16 features per chord, eliminating 21,600 Python dict allocations/depth. Also bump `pool.map` `chunksize` to `max(1, len(batch) // (jobs * 2))`.
4. **Eliminate stock-core search loops:** migrate `beam.py:smooth_actions`, `routes/kpdr/wave/searched.py:collect_orb`, `combat/mother_brain.py` lookaheads, `combat/spore_spawn.py:780`, and `routes/kpdr/brinstar/big_pink.py:247` onto `make_search_env(skip_dsp=True)` (plus `wram` + `step_mask`), and wire `skip_dsp=True` + `get_pool()` + `StateSlots` into `ridley.py`, `kraid.py`, and `metroid_search.py`.
