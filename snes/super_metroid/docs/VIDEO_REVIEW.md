# Video review pipeline

Package `super_metroid.review`. It turns a Clean tape into segment timings, a
ranked list of what looks bad, and video with a split sidebar and captions.
Everything is read-only against the ROM; none of it is a Clean proof (that
stays `scripts/tools/audit_master_tape.py`).

Prefix headless commands with
`QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`.
A stem is a tape's path without `.json` / `.npz`; paths under `recordings/`
may be given relative to it. Outputs land in `recordings/review/<stem name>/`.

## Loop

```bash
R="uv run python -m super_metroid.review"
SB=snes/super_metroid/recordings/speed_benchmarks
NEW=$SB/v11_wip/NAME_clean
OLD=$SB/v10_mainline/v10_mainline_credits_clean

# 1. One power-on replay: telemetry, splits, row-leave checkpoints (~4 min full run)
$R trace $NEW            # --through-row N for a partial look
$R trace $OLD

# 2. Written review: splits vs reference and baseline, per-room timings, worst moments
$R report $NEW --base $OLD --base-label V10        # -> review.md + findings.json

# 3. Look at a moment (contact sheet PNG)
$R sheet $NEW --row 127                            # or --at 29:08.95 --window 6

# 4. Watch it
$R video $NEW --base $OLD --through-row 137 --commentary FILE.json --out OUT.mp4
$R clips $NEW --max-row 137 --top 20 --out reel.mp4        # captioned highlight reel
$R compare $OLD $NEW --rows 34 --labels V10,V11 --out ab.mp4  # side by side
```

`build` checkpoints are the same files `trace` writes, so a traced stem also
seeds `splice policy build --prefix-stem`.

## What gets flagged

| Kind | Meaning |
|---|---|
| `pause` | Samus holds still in ordinary play for 24+ frames (`fanfare`, `elevator`, `boss` are tagged) |
| `dither` | D-pad tapping or reversing without getting anywhere |
| `fallback` | in a climbing room Samus drops 56+ px and must regain it: a missed jump |
| `bombjump` | a bomb blast lifts the morph ball |
| `damage` | energy lost (`drain` for heat or acid) |

Thresholds live in `review/findings.py`. A finding is a lead, not a verdict:
open the sheet before changing a controller.

## Commentary

The sidebar video draws captions from a JSON list anchored to ledger rows, so
notes survive upstream frame shifts:

```json
[{"row": 34, "offset": 0, "frames": 300, "kind": "fix", "text": "Chute rebuilt on beam legs: no retried jumps"}]
```

`kind` colours the tag: `note`, `fix`, `pause`, `fallback`, `bombjump`,
`damage`. `--auto-captions` adds the detected findings.

To review by watching: write one line per thought with the video time shown
by the player, then resolve the lines into commentary entries (and a contact
sheet for each).

```bash
cat > notes.txt <<'EOF'
9:01 chute wall jumps miss twice
29:09 Red Tower climb stalls on the rippers
EOF
$R notes $OLD notes.txt --out notes.json --sheets
$R video $OLD --through-row 34 --commentary notes.json --out noted.mp4
```

**Every `video` render starts at Ceres entry** (the first frame Ceres Station
is on screen); excerpts come from `clips`, `compare` and `sheet`. Video time,
in notes, `sheet --at` and the report, is seconds after that frame. The sidebar
clock is the speedrun clock from first Ceres control, about half a second
later.

The deliverable video is this one. `audit_master_tape.py --video` starts at
power-on and has no segment clock.

`video` renders in `--workers N` processes (default 12; 1 = one emulator in
order). The run is cut at the row-leave checkpoints `review trace` wrote, so
trace first. Every frame is kept at 60 fps; the pieces are joined with the video
copied and the audio encoded once. Composition, not emulation, was the cost
(37 fps for one process with everything redrawn per frame; now about 150 fps):
only the game, run clock, segment clock, room timer and pad are drawn per frame,
and the rest is redrawn every `SLOW` (30) frames, so the bottom bar shows video
time to the second and no frame number.

## Sidebar

Left: the game at 4x with captions below. Right, top to bottom:

- run clock (stops at the Ship) and segment clock since the last split;
- all 23 splits: time, segment (gold when it beats the target), the 55:00
  target segment, segment and total differences, and the total against the
  baseline tape when one is given;
- the last split: segment time, segment difference and total difference;
- current room timer against the baseline's same visit (red once over) and the
  last room;
- the controller.

Under the game, an info bar: the split in progress (n/23) with its segment time
against the 55:00 target, the last split's lead over 55:00 and the baseline, a
progress bar with all 23 split ticks, the ledger row and its name, a
`CLEAN 0L/0W/0D` badge when the tape's proof shows no loads, RAM writes or
deaths, position and room id. HP, ammo and items are not repeated: the game's own
HUD shows them. Captions replace the top of the bar while they show.

The 55:00 target is the 56:28.88 reference run's segments scaled by
55:00 / 56:28.88 (`report.target_segments`): there is no 55:00 run with splits.
† marks a split reached from another split than the reference's (early Ice:
read Ice, First Power Bomb and Ridley together). The total difference adds up
the targets of the splits reached so far, so it ends as our time less 55:00.

---

## VOD Path Tracer & Pose/Button Classifier (PRKD WR)

Modules `super_metroid.review.vod_model` and `super_metroid.review.vod_trace`.
Extracts Samus's room-coordinate trajectory `(x, y)`, distance, semantic pose,
and offset-aligned SNES-12 buttons from downloaded ShinyZeni PRKD YouTube VODs,
compares them against our bot's emulator replay on the same room mosaic, exports
beam-search guide polylines (`beam_guide_xy`), and runs controlled ROM A/B tests.

### Pipeline & Methods

1. **Focus-room finder (`focus`)**: compares all 202 PRKD rows (`prkd_v5` / `prkd_v4`)
   against ShinyZeni WR (`dbDYK6db_uo` 40:36.63 and `NmMx9s-77Qo` 40:22.01, plus
   optional `#54/#92` OCR CSV) and isolates every room >10% slower, grouped by
   RNG window (`W0..W7`) and category (`movement_short`, `movement_long`, `boss`,
   `farm_detour`). Current baseline (`prkd_v5_w4_escape_first_clean`): **113 / 202
   rooms** (>10% diff) = **`+31,889f`** (**99.6%** of the total gap).
2. **Ground-truth dataset & two-stage GPU classifier (`dataset`, `train`)**:
   - Renders 24,400 labeled 5-frame clips across all 202 PRKD rooms and all three
     suits directly from our saved row entry states (exact WRAM screen coords
     `sx = $0AF6 - $0911`, `sy = $0AFA - $0915`, 12 coarse poses from `$0A1F`/`$0A1C`,
     top-48 fine `$0A1C` poses, facing `$0A1E`, velocity, and SNES-12 buttons).
   - Trains with YouTube capture augmentation (brightness/contrast/gamma/saturation
     jitter, 4:2:0 blur, noise):
     - **`SamusLocatorNet`** (3-frame 96×128 playfield + motion diffs → 24×32
       soft-argmax heatmap): **2.50 px median / 5.40 px mean** error on unseen
       held-out rooms.
     - **`PoseButtonNet`** (5-frame 48×48 tight + 112×112 wide Samus crops):
       **81.2% coarse pose** (up to **70.4% fine `$0A1C`**, **88.4% facing**,
       **0.585 macro button F1**, **1.61 px velocity**).
3. **Universal VOD adapter & lag calibration (`calibrate-offset`)**:
   - Decodes via `ffmpeg` (H.264, VP9, AV1) into calibrated 256×224 SNES frames
     (`auto_calibrate_game_box` matches the invariant `ENERGY` HUD strip on any
     new layout).
   - Cross-correlates visually predicted buttons against overlay-decoded buttons
     over `Δt ∈ [-15..+15]` frames to auto-correct capture/OBS lag:
     - `dbDYK6db_uo` (1080p60 schematic): **`0f` lag** (zero-shot `Left` 77.1%,
       `Right` 72.1%, `A` 63.7%; Red Tower `corr=0.527`).
     - `NmMx9s-77Qo` (720p60 AV1 piano roll): **`-2f` lag** (zero-shot `Left`
       74.2%, `Right` 69.7%, `A` 68.6%; Red Tower `corr=0.480`).
4. **Room-mosaic camera tracker & comparator (`trace`, `ab-test`)**:
   - Stitches a Samus-free 2D room background mosaic from our emulator replay.
   - Tracks frame-to-frame integer camera scroll via Samus-masked gradient phase
     correlation + local SAD refinement, re-anchored periodically to the mosaic
     plus entry/exit doors (achieves **4.5–10.8 px** mean path divergence on
     matching routes such as `R041` Red Tower, `R100` Bat Cave, `R051` dark
     Wrecked Ship Main Shaft, and `R035` Early Supers).
   - Exports `trace.npz`, `comparison.json` (with `beam_guide_xy`, diagnosis
     tags, pose/button diffs), overlay PNGs (`recordings/review/vod_traces/plots/`),
     and `*_bot_report.md`.

### Commands

```bash
VT="QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python -m super_metroid.review.vod_trace"

$VT focus --min-pct 10                                          # >10% focus list
$VT dataset --stride 6 --max-per-row 220 --workers 12           # emulator training clips
$VT train --loc-epochs 14 --pose-epochs 18 --batch-size 128     # GPU checkpoint -> models/vod_pose_btn/
$VT calibrate-offset --vod dbDYK6db_uo                          # auto-detect input-display lag
$VT trace --vod dbDYK6db_uo --category movement_short --top 20  # trace + plots + beam guides
$VT ab-test --vod dbDYK6db_uo --rows 139,162 --width 96 --chunk 6 --jobs 8
```

### Verified Findings & Focused ROM A/B Results (2026-12-11)

- **R139 Warehouse Kihunter Room** (incumbent `623f`, took `-5E` damage):
  - `straight` (no guide): `MISS`.
  - `ours_guide`: **`436f` (`-187f` / `-3.12s`, `E130` zero damage; `183f` door beats Zeni's `197f` play time)**.
  - `zeni_guide` (VOD-traced): **`541f` (`-82f` at off=0), `459f` (`-164f` at off=3), `472f` (`-151f` at off=7)**, **4/4 offsets PASS** with `E130` zero damage.
- **R162 The Precious Room** (incumbent `1,023f`, `E235/M1/S4/PB4`):
  - **`zeni_guide` cleared in `499f` (`-524f` / `-8.73s` vs incumbent)** — beating both `straight` (`546f`, 82s) and `ours_guide` (`546f`, 53s) while searching 2.3× faster (35.7s). The initial generic run spent 2 pre-selected Supers (`S4 -> S2`); switching to Missiles (`SE`/`Y` + `goal_words` Super guard, or a 1-frame `Y` prefix per `AGENTS.md`) is the immediate next step to lock in the ~`-500f` gain cleanly.
- **Visual route diagnoses immediately surfaced by the tracer**:
  - **R165 Colosseum (`+794f`)**: Zeni shinesparks straight across the upper corridor (`2,782px`, `334f`) while our bot bounces across pillars (`3,820px`, `1,128f`). Needs a cross-room carried charge (`R164 -> R165`) or in-room short-charge search (`shinespark_plans.py`), not a single-room cold beam.
  - **R100 Bat Cave (`+796f`)**: Same geometry (`8.2px` div), revealed as a hidden drop farm (`+38E/+16M/+3S/+1PB`) in our incumbent; skip only when downstream ammo accounting allows.
  - **R051 Wrecked Ship Main Shaft (`+411f`)**: Our bot spends ~500f morphed at the bottom; Zeni drops and bombs straight through.
  - **R148 / R154 / R165 generic beam misses**: single-room generic chords without climbing `max_drop`/`footing` or cross-room speed carry miss multi-screen vertical/spark rooms — use the tracer's `beam_guide_xy` inside room-specific climb/spark specs (`play_climb`, `shinespark_plans.py`).

### Scaling to More Online ShinyZeni VODs (20+ Available): When & How

Downloading more VODs is **not** needed for Samus localization (emulator ground truth already gives 2.5 px median across all 202 rooms), but **is** high-leverage for **two specific goals**:

1. **Variance, RNG envelopes, and best-of-N reference selection (10–20 VODs — highest ROI)**:
   - Run lightweight ticker OCR (`scripts/tools/zeni_ocr/`) across 10–20 VODs first (minutes, not hours) to build a 20-run per-room time distribution (`min`, `p25`, `median`, `std`) extending `docs/research/zeni_room_times.md`.
   - Separate **low-variance deterministic movement rooms** (high-confidence bot targets) from **high-variance enemy/boss RNG rooms** (targets for cue-gated fallbacks).
   - Run `vod_trace` only on the **fastest 1–2 clips per focus room** plus **1–2 recovery/backup clips** where Zeni misses a trick (gives our bot both the optimal line and a proven backup line without tracing 20 full 45-minute videos).
2. **Button-classifier (IDM) domain adaptation (3–5 diverse VODs)**:
   - Fine-tune `PoseButtonNet`'s button head on offset-calibrated (`calibrate-offset`) real VOD clips from 3–5 runs covering different capture layouts, bridging the human-vs-bot action prior gap (`B` Dash duty ~69% in Zeni vs ~35% in our bot; `L`/`R` arm-pump ~10% vs ~1.7%) while retaining emulator pose/velocity supervision.
   - To add any new VOD: drop its `.mp4` + a 10-line JSON manifest (`video_rel`, `fps`, `game_box` from `auto_calibrate_game_box`, `splits_mode`, `button_mode`) under `refs/yt_reference/<id>/`, run `calibrate-offset`, then `trace`.
`report` writes the same table as "Segments against 55:00".
