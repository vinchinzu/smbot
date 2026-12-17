> **Archive (2026-12-16).** PRKD v2–v10 plan sections moved verbatim out of
> [`../plan.md`](../plan.md) when the run reached its frame-shaving stage. Relative links
> resolve from `docs/`, not from here.

# PRKD v2–v10 plan archive

## PRKD v10 pass 1 proof and gap report · 2026-12-16

- **v10 pass 1 — 41:58.35 matched / 42:09.02 ledger (PASS).** Bank `prkd_v10_rows` (v9 R1–R164 + re-chained R165–R202), assembled by `recordings/speed_benchmarks/prkd_v10/assemble_v10.py --bank prkd_v10_rows --name prkd_v10_pass1`. Power-on proof: 173,700f to credits, 0 loads, 0 RAM writes, 0 deaths, no detours, every leave matches. Independent vanilla audit (`audit_prkd_v10_pass1.log`) PASS, snapshot `eb02fba8be92…`. WR gap +6,020f (+100.33s), −270f vs v9 pass 1, no visit regression ≥60f. Video: `prkd_v10/prkd_v10_pass1_clean.mp4` (vs v9 pass 1).
- **Gap report:** `prkd_room_compare.py --wr --stem STEM --baseline-stem BASE --profile PROFILE --html docs/routes/PRKD_V10_GAPS.json` writes `recordings/review/STEM/prkd_gap.html` from `scripts/tools/prkd_gap_template.html`. The JSON holds one cause and diagnosis per visit. On v10 pass 1: 143s lost in 96 visits (movement lines 47.7s/60 rooms, economy 33.4s/14, missing techniques 32.6s/10, fights 27.9s/9, doors 1.3s/3), 42.6s won back in 39, 67 at par.
- **R115 Worst Room fixed to zero damage (`prkd_gauntlet.py`).** The left launch line meets the left-wall Ninja Pirate's leap at (67,1130), ~115f in (−50 HP). A right-side launch (no_damage beam, guide via x≈160–180) reaches the launch box in 98–101f clean from both the v9 and p3b entries. After the PB the fall must steer **left**: steering right, straight or not falling all hit the right-wall pirate at (207,1155). From the p3b entry the room is 990f at E115→115 (was 1006f at −100 HP; v9 996f at −50).
- **R118 Wasteland Kzan boost (E≥100 only).** VOD: the record drops onto the upper Kzan's spikes at E17 and takes the hit (reserve refill to E67). The knockback carries it past both crushers to the bottom in ~150f. We rode both Kzans down (510f, three stands: 90f/150f/60f). The Kzans (slots 9–12, x=384, tops y=348/604) stay put while Samus is above them. New two-leg line: `_kzan_top` (clean, 107f onto the upper Kzan), then `_kzan_boost` (max_damage 55, goal x≤370 y≥612 so Samus is clear of the lower Kzan, whose spikes drain a stalled Samus; 232f). From the v10b entry: **1165f vs 1359f, E115→65**. Fallback: the single fast_shaft beam widened (360/360f) when healthy, then the ride. Below E100 the path is unchanged.
- **R126 Wasteland return, speedball not built yet.** VOD: the record crosses both r09 tunnels as a blue speedball (Speed Booster breaks the c61/c80 bomb blocks) and lays its PB ~2s sooner; we bomb-crawl (~4.5s vs ~2s). A probe (`scratchpad r126/probe.py`, swapping `_sprint_east` for one beam to x≈1320 with goal c80 broken, morph chords added, width 400, 300f) found 0 goal hits from the v10b entry. Next: a scripted leg, blue run along the r11 floor (watch `ADDR_SPEED_COUNTER`), then a jump-and-morph (mockball) into the tunnel mouth at x≈940; beam only the mockball timing.
- **Trap: never roll back a recording session.** `chain_v9.Recorder` appends every stepped action, so `env.em.set_state(snap)` after stepping the real session leaves dead frames in the banked row. The chain keeps going from the right emulator state, so nothing looks wrong until the power-on proof fails. Found in R146 `_play_baby_kraid_speed_reactive`: when the Speed Booster run missed its 340f budget it restored and fell back to the TAS follow, so v10b/v10c banked 340 dead frames (805f rows; RAM off by ~16.7k bytes at R147). Banks repaired by keeping the last 465/462 frames (exact RAM match), and the reactive run is now tried on a `RolloutSession` first, then replayed. The R118 shaft no longer restores after a leg has played (it rides from where it is). Check a bank with `recordings/speed_benchmarks/prkd_v10/check_bank.py BANK LO HI` (replays each row against the next entry's RAM).
- **R142 Kraid quick kill: pit lookahead, then ledge.** v10b reached Kraid at E74 (pass 1: E42). E≥56 takes the spike-pit rise (`_kraid_lag_reduced_rise(pit_eye=True)`), and from that eye position no volley exists. The quick kill raised mid-fight and stopped the chain; the S<3 Charge line also fails from there (p2 hit, 850f). `play_prkd_kraid_to_varia` now runs the quick kill on a throwaway `RolloutSession` with `pit_eye=True`, then `False`, and plays the first one that works (Charge line last). `play_prkd_kraid_quick_kill` gained `pit_eye`, and the volley search a third tier (`wide=2`: 48/36f windows, frontier 5) after the existing two. v10b R142: 1444f (pass 1 1521f). The lookahead doubles Kraid's search time (~170s).
- **Wasteland door Super was held, not tapped:** `_dsuper` held X every frame, so a press made during the landing pose never fired (the ride happened to land before its first press). Now X is tapped on alternate frames. The ride path is identical (1359f).
- **Outcome: neither re-chain beats v10 pass 1, which stays the best (41:58.35 proven).** Both stopped. **v10b** (`prkd_v10b_rows`; p3b R1–R112, R115 fix, chained R115→): about −100f vs pass 1 on R113–R127, then R130 Three Musketeers damage (E75), Kraid needing the ledge fix, R146 +356f (the rollback dead frames, since trimmed), and a failure at R154 Everest (low-HP lip beam, E58, no line in 220f). **v10c** (`prkd_v10c_rows`; v10b R1–R117 + R118 Kzan boost, chained R118→R158): −245f at R151 after the R146 trim, then Maridia +481f (R152 Main Street +80, R153 Fish Tank +160, R154 Everest low-HP branch at E76 +241) and R158 Botwoon +481f, so about +720f by R158. Cause: both banks reach R130 Three Musketeers with less and take damage there (v10c E31). They enter Kraid below the drop-table override line (E<30 turns all 16 drops to Energy) or without supers, and leave with S1–S2 PB2–4 where pass 1 left with S6 PB4. Maridia (Everest `health >= 86`, Botwoon) then pays. The R118 boost's −50 was refilled by R119 drops (E192), so it is not the cause. **Next:** (1) R130 Three Musketeers at zero damage (it decides the Kraid economy); (2) carry E≥86 and S≥4 into R152 (or make the Everest low-HP branch competitive); (3) then re-chain from R113 on p3b with the R115/R118/Kraid/R146 fixes.
- **agy R115 edit reverted:** the quota-cut agy session left a clean-first rewrite of `play_prkd_worst_room` that failed from both entries (door leg timed out clean and fallback). It was restored to the original before the fix above.

## PRKD v10 resource economy & bank bootstrap · 2026-12-16

**Strategy & decision tree:** [`routes/PRKD_V10_ECONOMY_TREE.md`](routes/PRKD_V10_ECONOMY_TREE.md). Full damage audit of audited v9 pass 1 (`151,371f` / `42:02.85` matched, `152,011f` / `42:13.52` ledger) vs ShinyZeni WR (`145,081f`): total HP lost across the run is almost identical (`-1,413 HP` v9 vs `-1,440 HP` WR), but v9 tanks unnecessary early/mid damage (R31 `-60`, R39 `-40`, R94 `-24`, R115 `-50`, R120 `-69`, R172 `-30`) while skipping on-the-way enemy kills/drops, triggering downstream slow lines/farms (`+1,314f+` Cascade A across R44–R100, `+880f+` Cascade C across R115–R122, `+357f+` Cascade D across R163–R173).

- **First continuous `prkd_v10_rows` bank (`policies/route_profiles/prkd_v10.json`, `prkd_v9_rows` untouched):** Folded and live-chained R165–R202 from v9's R165 entry (including R182 Statues Hallway `x >= 1020` door-shot fix in `tourian/entry.py`, dropping R182 `391f → 377f`). **R1..R202 ledger: `151,741f` (`42:09.02` ledger / `~41:58.35` matched, `CumV8 -1,774f`, `-270f` / `-4.50s` vs v9 pass 1)** — R165–R185 saved `-343f` vs v9 pass 1 (`R185 571f` exiting `E=153 S=5`) and Mother Brain R195 improved to `14,655f` (`-22f` vs v9, `WR -109f`). Not yet power-on proofed/audited.
- **Wave 1 early-economy proof (R39 0-dmg → R44 fast → R53 Phantoon, live read-only chain):** Intentionally slowing R39 Green Hill Zone for 0 damage (`926f`, `E=129`, `+40 HP` vs v9's `E=89`) unlocked R44 Alpha PB's fast `-20 HP` line (`814f`, **`-197f` vs v9, `WR -9f`**) exiting `E=77` (above Phantoon's `E<50` `low_entry_hp` gate) → R53 Phantoon killed in **`2,853f` (`-122f` vs v9, `-527f` vs agy's `E=37` line)** exiting **`E=117 M=3 S=4 PB=5`** (`+15 HP` richer than v9, meeting the `S>=4, PB>=3` Norfair bar). **Net R39–R53: `12,395f` vs v9 `12,500f` (`-105f` net even with rough `926f` R39).**
- **R31 Green Pirates Shaft (monotone 6-floor Missile probe):** Cleared all 5 floors with **0 damage (`E=199`, `+60 HP` saved)** in `753f` (and Pirate 1 dropped `+2 M`, refilling `M=4 → 5`); beam-canceling before the door cut `49f` and preserved Missiles. Next: skip non-blocking Pirates 1/3 or grab one more `+2 M` drop to target `~600–650f, E=199, M=3..5`.
- **R113 Fast Pillars 0-damage fix (`norfair/lower_norfair_gauntlet.py`):** Replaced fixed `x < 68` prep with a zero-idle `dash_x`/`fuse_x` search preferring `(0 dmg, PB+1, -frames)`. Verified **8/8 clean 0-damage (`E 182→182`, `PB 3→4`, `spark=True`)** across offsets `0, 3, 7, 13` on both `prkd_v9_rows` (`609/605/605/604f`) and `prkd_v9_p3b_rows` (`593/607/590/600f`, `-16f` vs v9). Dry-chaining `p3b` R113–R121 exposed the next leak: R115 Worst Room `upper_b` fell back and took `-99 HP` (`115 → 15`); fixing R115 to 0 damage unlocks R116–R119 + R118 fast damage shaft.
- **LOC fix:** Deduplicated `_arm_pump_board_elevator` in `norfair/lower_norfair_approach.py` (`1,042 → 994` LOC; `test_new_controller_modules_stay_under_1000_loc` now passes).

**Next actions for v10 (toward sub-41:00 matched `≤147,599f`):**
1. Tighten 0-damage `+2M` R39 (`926f → ~760f`) and wire it into `early_brinstar.py`, then chain R34–R101 (including R44 `-197f`, R53 `-122f`, R57–R69 Gravity/Hellway `-290f`) into `prkd_v10_rows` (`~-500f to -700f` net).
2. Fix R115 Worst Room `upper_b` to 0 damage (`E=115` out of R115) so our 0-damage R113 unlocks R117 2-PB (`-359f`) + R118 fast damage shaft (`-332f`), and optimize R127 from attempt 420's R126 exit.
3. Combine with R31 0-damage (`E=199`, `+60 HP`) → R45 Super drop → R52 Super-eye (`-213f`) → R66 direct crossing (`-202f`), plus Botwoon/Draygon `S>=3` exit + R172 0-damage Everest to clear sub-41:00.

## PRKD sub-40 experiment · 2026-12-15

**First measure what a room exit costs downstream.** Keep the existing skills
and ROM search. Collect alternatives and their consequences now. Train a small
model to choose which ones to simulate only after testing a simple baseline.
Keep the [Clean rules](CLEAN_TRACK.md) and [leg owners](adr/0010-route-of-legs-compiled-to-a-tape.md).

### Lower Norfair training pilot · 2026-12-15

**Keep the model offline.** The [PRKD room factory](../scripts/tools/prkd_room_factory.py)
tested saved inputs, retimed shots and shaft steering on nine distinct R113
snapshots. The local batch `recordings/speed_benchmarks/prkd_training/ln02/`
contains 2,659 room attempts, including 1,246 settled exits, in 119.5 s wall
time and 906.7 worker CPU seconds with eight workers. These are saved-state
experiments. No route change or speed gain.

- The factory kept up to four distinct exits per parent at R113, R115 and
  R117, including the original, local speed, stock and exploration choices.
  It tried the bank's successor inputs and a donor fallback where available.
  Stable-retro reproduced all nine best R121 windows and all seven R132
  clears without intermediate loads. Pass 2 and pass 3 died on the banked
  Ridley inputs. The best pass 1 R113–121 was 7,829f and R113–132 was 19,859f.
- Offline R121 selection on the retained options gave 9/9 original clears,
  3/9 greedy and 3/9 stock. These are replay comparisons on saved starts,
  with the original inputs available. The full tree found no faster R121
  finish on any start. The fixed follow-ups make a poor test of adaptability.
- The two-output MLP in `models/prkd_training/ln02_pilot.pt` learned to
  predict whether the retained search cleared R121 and the best observed
  remaining frames on clears. Eight families supplied 219 measured exits
  (140 clears). The excluded v9 pass 3 family supplied 33 exits (22 clears).
  This is **one** held-out start. Greedy and stock tied the original at
  7,916f. The model picked R115 attempt 347 and exhausted the R117 options
  after attempt 759. A separate live R117 search took 1,535f and recovered
  the chain to R121 in 8,002f (+86f), verified on stable-retro.
  `repair_759.{json,npz}` stays outside training and the original evaluation.
- On pass 2, extending the first long left press by 8f on the pass 1 shaft
  line gave E182 in 610f vs E132 in 576f. Both lines cleared R114.
  From the healthier leave (attempt 255, E114), all 19 R115 tape attempts
  failed and the live R115 beam missed its first goal. Both repair entries
  are under `scratch/prkd_training/ln02/repair_{255,759}/` in the integration.

Run from the repository root with the ML extra installed. Use a fresh batch
name and checkpoint. The v9 profile, ROM and listed row banks must be local.

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
game=snes/super_metroid
batch=$game/recordings/speed_benchmarks/prkd_training/ln_next
factory=super_metroid.scripts.tools.prkd_room_factory
.venv/bin/python -m "$factory" --collect-branches "$batch" --jobs 8 --through 132 \
  --banks prkd_{v9,v9_p2,v8_p1,v8,v7,v7_p2,v7_p3,v6,v9_p3}_rows --holdout prkd_v9_p3_rows
.venv/bin/python -m "$factory" --branch-report "$batch"
.venv/bin/python -m "$factory" --verify-branches "$batch"
.venv/bin/python -m "$factory" --train-ranker "$batch" --checkpoint "$game/models/prkd_training/ln_next.pt"
```

`manifest.json` records roots, split and timing. The batch copies its profile
and stores roots under the integration's scratch directory. Join
`attempts.jsonl` to `labels.jsonl` by ID. Follow parent IDs to the root
and read the exact SNES-12 arrays by tape hash in `buttons.npz`. Failure
means the tried continuation failed under this search budget. Pruned exits
have unknown cost. Remaining frames exclude the current room. R132 labels
cover finalists only. The pilot trains on R121 labels.

### Lower Norfair overnight CPU run · 2026-12-15

The offline experiment `ln03` starts one room earlier. From 11 saved R112
entries, 4,441 ROM attempts settled 1,969 times. The collector retained 351
starts after grouping within each bank by RNG, health, pose, position,
velocity and speed counter. It changes actual Main Hall inputs and stops
at the first settled R113 frame. There is no idle entry offset.

- The **334 queued starts** come from ten banks and cover 98 distinct RNG
  values. Both phases of `prkd_v9_p3b_rows` matched the inspected
  `prkd_v9_p3_rows`. I excluded the latter from the queue and donor pool
  before launching. The working split is 260 training starts and 74 held
  out. Report `prkd_v5_int_rows` (57) and `prkd_v9_p3b_rows` (17)
  separately. The latter is related to the pilot. Variants within each
  family are correlated. No held-out buttons are donated to another bank.
- The factory replays the frozen candidates first. Where none settle,
  it calls the current skill from the real leave for up to two stranded
  parents per row through R121, favoring speed and stock. Live buttons
  must reproduce the exit without loads. R122–132 still use frozen inputs
  for finalists. Stable-retro checks the R112 prefix and fastest observed
  R121 and R132 finishes, if any. A verified search can have zero clears.
- Each `entry_NNNNN/` records attempts, buttons, labels and baselines.
  Compare `frozen_r121` and `r121` on the **same exit**. The former
  disallows further live repairs. The latter includes the searches actually
  tried. `technique=live` records the attempt, wall time and failure reason.
  Beam subprocess CPU time is excluded from the per-attempt CPU counter.
  `verified.json` is written last. Only finished searches enter training.
- The separate `ln03_control` ran the first v9, v9 p3b, v5 int and a shifted
  v9 entry without repairs through R121. Original clears took 7,829f, 7,909f
  and 8,413f. The shifted entry stalled at R114. The small control model
  (26 training examples, 34 held out) failed both held-out starts. Keep
  these results separate from the growing reactive corpus.

On the first finished start (`entry_00000`, v9), stable-retro reproduced
**7,812f through R121** from R113 vs 7,829f original. Attempt 420 took
v8 pass 1 inputs at R115–116 and R118, with a 1,408f live R117 repair.
The R115 exit (52) changes from frozen failure to 5,776f remaining.
Ridley entry had E121 and eight Supers vs E161 and seven. All seven
distinct training-bank R122 tapes died from that leave. The original
chain still won R132 at 19,859f. This 17f window gain came from search.
No full-route improvement has been established.

A paired offline check used only the first v9 training start. Both
`models/prkd_training/ln03_matched_{frozen,reactive}.pt` checkpoints
faced the same 34 frozen examples from the two held-out starts. Training
with repairs yielded 28 examples (19 clears) vs 22 (15 clears).
Mean absolute error on the 17 held-out clears fell from 559 to 308 frames,
but Brier score worsened from 0.357 to 0.412 and both models went 0/2.
Both original lines cleared. This small test does not justify promotion.

The local service `prkd-ln03` started at 21:23 Central with three groups of
eight CPU workers, a 36 GiB memory ceiling and a 07:00 Central cutoff on
Dec 16. It inhibits sleep while running. With other CPU jobs active, the
three groups share a cap of ten logical CPUs. A separate two-CPU probe
(`prkd-ln03-ridley`, up to two hours) tries live R122–132 from attempt 420,
outside training. Its results go to `ln03/check_420/`. The frozen source,
launch files and logs are in `logs/prkd_training/ln03/`. Each main search
has a 40-minute limit. The fit skips incomplete directories. The first fit
needs measured examples on both sides and clears at all three training
forks. Subsequent fits run after six more finished starts and at shutdown.
No checkpoint is promoted. This is a saved-state experiment.

From the game directory, inspect the run or stop it early with
`systemctl --user stop prkd-ln03 prkd-ln03-ridley`. The progress summary appears after
the first finished search and the model pointer after the first fit.

```bash
systemctl --user status prkd-ln03 --no-pager
tail logs/prkd_training/ln03/{night,repair_420}.log
cat recordings/speed_benchmarks/prkd_training/ln03/progress.json
cat models/prkd_training/ln03/latest.txt
```

To repeat the working split in a **new** directory, run from the game
directory with the headless variables above. Search each chosen index
once. The example covers two training and two held-out entries.

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=
py=../../.venv/bin/python
factory=super_metroid.scripts.tools.prkd_room_factory
batch=$PWD/recordings/speed_benchmarks/prkd_training/ln_next_live
"$py" -m "$factory" --seed-entries "$batch" --variants 400 --jobs 8 --through 132 \
  --banks prkd_{v9,v9_p3b,v8_p1,v9_p2,v5_int,v7_p2,v8,v7,v7_p3,v6}_rows \
  --holdout prkd_v9_p3b_rows prkd_v5_int_rows
for i in 0 1 4 10; do
  "$py" -m "$factory" --search-entry "$batch" --index "$i" --jobs 8 --repairs 2
done
"$py" -m "$factory" --train-ranker "$batch" --checkpoint models/prkd_training/ln_next_live.pt
```

#### Morning results · 2026-12-16

The run finished at 06:58 Central. Of 334 queued starts, 61 started, 24
timed out and 37 finished. The original inputs cleared R121 on 7/37.
Search cleared 14/37, recovering seven starts and saving time on six of
the original seven. All seven fastest R132 finishes in the batch used
original inputs throughout.

Attempt 420's separate live continuation beat Ridley. Times below start
at R113 after the same 927f Main Hall prefix. Positive savings favor 420.

| Through | Original v9 | Attempt 420 | Frames saved |
|---|---:|---:|---:|
| R121 | 7,829 | 7,812 | 17 |
| R122 (Ridley) | 12,158 | 12,094 | 64 |
| R126 | 14,722 | 14,586 | 136 |
| R127 | 16,052 | 16,029 | 23 |
| R132 | 19,859 | 19,870 | −11 |

Stable-retro reproduced both R132 exits from the saved R112 start without
intermediate loads. The candidate had 23 energy and five Supers versus
46 and two.
The saved inputs are in `ln03/check_420/verified_113_132.npy`.

The final checkpoint `r121_0037_1797425890.pt` trained on 330 fork
examples and scored 123 held-out examples. R121 clears on the same
retained choices were as follows.

| Held-out starts | Original | Greedy | Stock | Model | Best found by search |
|---|---:|---:|---:|---:|---:|
| v5 int | 1/6 | 2/6 | 2/6 | 1/6 | 3/6 |
| v9 p3b | 0/5 | 0/5 | 0/5 | 1/5 | 1/5 |

The model tied the original at 8,413f on entry 4 and recovered entry 51
in 8,001f. Greedy and stock recovered entry 34 instead. On the two fixed
`ln03_control` held-out starts the final model cleared v5 int only (1/2,
up from 0/2). Original inputs cleared both. Keep the model offline.

**Next action** — Search R127 from attempt 420's R126 exit. It lost 113f
there and another 34f in R132. Compare elapsed time and stock through
R132 before considering a route change.

### Budget from the audited v9 pass 1 tape

Use nominal 60 fps. Count a strict win by at least one frame. The matched
interval starts at Ceres control and ends at the first boarding pose. The
internal ledger ends at ship state 38. Measure both on every candidate.

| Clock | v9 frames | Time | Save for sub-41 | Save for sub-40 |
|---|---:|---:|---:|---:|
| Matched | 151,371 | 42:02.85 | 3,772 | 7,372 |
| Ledger | 152,011 | 42:13.52 | 4,412 | 8,012 |

I used `wr_reference()` and `timed_visits()` in
[prkd_room_compare.py](../scripts/tools/prkd_room_compare.py) on the v7 pass 3,
v8 pass 1 and v9 pass 1 traces. The fastest time per visit across those tapes
sums to **149,456f (41:30.93)** even ignoring incompatible entries and pickup
orders. Reusing old buttons alone has little headroom. New lines are essential.

| Visits | v9 minus [matched reference](routes/PRKD_SUB_WR_PLAN.md) | First comparison |
|---|---:|---|
| 1–44 | −379f | Preserve the lead and price any extra ammo through Phantoon |
| 45–63 | +1,203f | Eye timing, loot, Attic and Gravity |
| 64–78 | +578f | Exit speed and damage through the ocean return |
| 79–104 | +921f | Hi-Jump pickup loop and Bat Cave stock through Wave |
| 105–132 | +2,392f | Health and PBs through both Kihunter visits and Ridley |
| 133–158 | +906f | Supers into Botwoon and its drops |
| 159–178 | +1,114f | Draygon, Blue Suit, spark, refill and ship skip |
| 179–202 | −445f | Preserve the finish and test Baby Skip |

Matching R45–178 while retaining both ends saves 7,114f and gives **40:04.28**
matched. Find at least another 258f. Prioritize windows, then revisit the
smaller losses. The ten largest v9 visit deficits total just 3,043f. Video
cuts are estimates and adjacent visits can exchange time.

### Experiments in order

1. **Price the R113 exit through R121, then R132.** Use a copied v9 profile
   and separate bank. Pass 2 won 33f at Fast Pillars but lost 50 energy.
   R116 started at E14 vs E64 and R113–121 took 8,506f vs 7,829f. Those
   entries also differ in ammo and RNG. Race damage and no-damage lines from
   *each identical start* on pass 1 and pass 2, plus fresh upstream leaves.
   Include the original line. Compare one local winner against up to four
   distinct exits at R113, R115 and R117. Retain options for E≥64 at R116,
   PB≥3 at R117 and a healthier Ridley entry. Treat these as hypotheses.
   Re-run the successors from each actual leave. Rank by total frames through
   R121, then test finalists through Ridley, drops and R132. Reject any
   gain that disappears downstream. Log search CPU and wall time separately.
2. **Try a lucky run.** Keep several first-window, movement and stock options
   from R52. Re-solve R53 on each, including the matched door pair above.
   Score kill, loot and exit through R58, then finalists through R101. The
   Super-eye chain was 193f ahead through R95 and 702f behind through R101.
   Compare earliest door, current timer rule and full fight search at equal
   compute. Repeat where measured variation warrants it at Botwoon and
   Draygon, carrying the cost to R178. Report best reachable result and
   worst result separately. Credit waits only for a measured net benefit.
3. **Collect training examples during both tests.** Use the existing
   [beam](../routes/skills/beam.py), combat and [policy](../splice/route_policy.py)
   owners. Save parent snapshot ID, exact input sequence, visit and doors,
   pose, subpixels, velocity, resources, equipment, timers, RNG, enemy state,
   technique, fallback, failure and actual frames through the chosen endpoint.
   Keep losing siblings. Mark untried continuations unknown. Deduplicate
   identical snapshots and preserve alternate outcomes even at identical XY.
   Use [VOD traces](VIDEO_REVIEW.md#vod-path-tracer--posebutton-classifier-prkd-wr)
   for paths, rhythms and recoveries. The local 12-video sub-41 catalog
   lists `button_mode=none` throughout. Check bindings, overlay lag and
   dropped frames before using controller displays. The local 24,400-sample
   emulator dataset's saved `pose_btn_val` reports 0.513 macro button F1.
   Trust exact emulator inputs for labels. Retest promising human moves in ROM.
4. **Test learning at fixed cost.** Compare current search, simple stock and
   speed rules with four exits, then a small shared neural network that ranks
   sibling exits by predicted completion and remaining frames. Supply only
   information available at selection. Reserve one slot for exploration.
   Split by upstream trajectory before generating siblings, keeping whole
   families out of training. Add examples where the model chose poorly.
   If no candidate beats the current route, expand techniques and guides
   first. A ranking model cannot select an absent move. Proposed gate on
   held-out starts at equal wall time and worker count is zero lost clears,
   no worse worst-case frames and a lower median versus the best simple
   method. Also test whether it halves search time at equal route quality.
   Consider predicting short button sequences only if expansion remains costly.
5. **Prove speed and consistency separately.** Target sub-41, then sub-40
   on the matched clock, then sub-40 on the ledger. For one TAS, reproduce
   the same power-on tape and credits hash. For reactive reuse, freeze the
   policy and budget, preselect 20 unseen legal upstream variants, count
   every attempt including timeouts and report clears, median, worst and
   fallback count. Require all 20 under target for that test set. This gives
   no universal guarantee. Use +0/3/7/13 only for stress tests. For any full
   result require the [power-on proof and independent audit](routes/PRKD_SUB_WR_PLAN.md#what-must-pass)
   with zero loads, writes, deaths, detours or illegal directions.

Research leads include [Go-Explore](https://arxiv.org/abs/1901.10995) for
returning to promising states, [policy-guided search](https://arxiv.org/abs/2103.11505)
for allocating search effort and [DAgger](https://proceedings.mlr.press/v15/ross11a.html)
for learning from states reached by the current policy.

## PRKD record comparison · 2026-12-14

Use the [v8 → record plan](routes/PRKD_SUB_WR_PLAN.md) and [all 202 visits](routes/PRKD_WR_ROOMS.csv). Matched Ceres to boarding at 60 fps gives **42:27.92 vs ≈40:18.02** (+7,794f) on v8 pass 1.

### PRKD v9 pass 1 proof — **42:13.52 ledger / 42:02.85 matched** (PASS, 2026-12-15)

- **Milestone 1 cleared (`≤152,100f` / `42:15`):** `recordings/speed_benchmarks/prkd_v9/prkd_v9_pass1_clean.{npz,json}` (`policies/route_profiles/prkd_v9.json`, bank `custom_integrations/SuperMetroid-Snes/scratch/prkd_v9_rows/`): **`152,011f` (`42:13.52`)** internal ledger Ceres→Ship (**`-1,504f` / `-25.07s` vs v8 pass 1**), **`151,371f` (`42:02.85`)** matched Ceres→boarding (WR gap reduced from `+129.90s` to **`+104.83s` / `+6,290f`**), `173,970f` power-on→credits.
- **Proof & audit:** Guarded power-on proof (`assemble_v9_pass1.py`, `use_checkpoint_seed=False`, `verify_power_on=True`) + independent vanilla ROM audit (`audit_master_tape.py`, `da957f0d…`, `RESULT PASS`, matching snapshot SHA-256 `6128ebbfd8a37764ad36c32906e7ab83b229e82549e238018dbb3b80907fb6a1`, final credits verified in WRAM, `0L/0W/0D`, `0` illegal D-pad, `detour_rows=[]`, `max_missiles=15`).
- **Key gains vs v8 pass 1:** `s04_wave -764f` (R79 `-72f`, outbound Hi-Jump E-Tank R80–R82 `-128f` net, stocked R96 Bat Cave `420f / -518f`, R97 Speed Hall `711f / -157f`, 1-Super Wave door R103 `-37f`), `s05_ridley -236f` (zero-damage merged `zig23` R117 `-9f`, R118 `-37f`, R120 `-130f`, R121 `-37f`), LN escape wins (R123 `-68f`, R127 `-113f`, R130 `-81f`, R132 `-48f`), `s07_draygon -424f` (reactive Speed Booster R146 `446f` 8/8 across both natural entries + offsets conserving `S=10`, R147 `307f / -86f`, R152–R153 blue-speed Fish Tank `407f / -49f`, R158 Botwoon `1,386f / -311f` exiting `S=5`, R163 Draygon Stage 2/3 HP fix `E=188 bs=1` → R165 Colosseum `533f`), `s08_g4 -209f` (R171 `-87f`, R173 fixed Red Fish pipe `821f / -105f` → R178 direct Gunship skip `467f / -47f`), `s10_ship -90f` (12-stance R195 Mother Brain `14,677f / -30f`, tight first-cycle R200 Climb `468f / -31f`, R201 `-21f`, R202 `-19f`).
- **Four documented `>=60f` visit exceptions (`recordings/review/prkd_v9_pass1_clean/prkd_wr.md`):** R80 `+463f` (deliberate outbound E-Tank order swap; R80–R82 net `-128f`), R100 `+131f` (stocking `S=8 PB=3` from `M=0`; R96–R100 net `-544f`), R122 `+219f` (entering `S=7 E=161` vs `S=9 E=189` after R120 `-130f`, exiting richer `E=203 PB=5`; R122–R132 net `-91f`), R142 `+109f` (entering `E=42` after R130 `-81f` + R132 `-48f` and scooping `E=103 M=13 S=6 PB=4`; R130–R142 net `-20f`).
- **Next (toward Milestone 2 `≤148,500f` / `41:15`, `-3,511f` to go):** (1) Remove R80's Sova/unlock wait (`~-250f` across R80–R82 using R82 mid-shaft PB), (2) push Lower Norfair (R117 2-PB descent, R118 earlier PB + damage shaft, R126–R127 Wasteland/Kihunter return, and `S=9 E>=180` Ridley recovery), (3) Wrecked Ship / Phantoon / Attic (R44–R58, `+1,203f` vs WR), and (4) Botwoon (`~1,050f`) + Draygon (`~3,000f`) + R172 `430f` Everest crab hspark (`E>=88` out of R166/R171). Keep the internal ledger goal under 40:15.

### PRKD v9 pass 3 — early rooms and the Phantoon Super line (2026-12-15, in progress)

Banks: `scratch/prkd_v9_p3_rows/` (default line, R34–R101 chained green) and `scratch/prkd_v9_p3s_rows/` (Super line R34–R101, +702f vs v9 by R101).

**p3 default chain R34–R101: 47,521f vs v9 47,617f (−96f)**, leaving R101 richer (E297 M12 S9 PB3 vs v9's M2 S8). Through R52: −144f (R34 −27, R35 −76, R45 −44). Phantoon +165f (no drop fishing; roll wait +2f; drops S4 PB3). Pass-2 rows land in the chain (R57 −51, R59 −167), as do the Attic −79f and Bubble Mountain R095 −55f. Bat Cave R100 is +224f because it stocks M12 instead of M2. Rows after R101 are not re-chained.

- **R34/R35 Early Supers (`brinstar/early_supers.py`):** R34 runs and jumps through the hatch as the fifth Missile opens it (searched run-up, 25f), so R35 enters rising. R35 then does the airborne mockball, and its climb ends standing (`goal_grounded`, best of widths 360/600). R34 827–840f, R35 1123–1131f across offsets 0/3/7/13. **−104f through R52** with the same resources (E57 M7 S1 PB1 into Phantoon). Flyway is not a real loss: −1f door to door. Its WR row boundary closes mid-fade.
- **R45 Caterpillar (`wrecked_ship/alpha_pb_escape.py`):** the fast lower guide misses from the live entry, so the base lower leg now runs first and the ledge-Cacatac Super grab still happens. The grab uses beam shots; Missile lines never got the drop. 1229f with S+1; without the grab, 1162f.
- **R52 Basement (`wrecked_ship/ws_basement.py`):** no Phantoon-drop scouting. Takes the earliest legal blue-shell exit unless a later one opens Phantoon's first eye window sooner (exit frames + `$0FE8`, read in WRAM; prints `ROLL WAIT`). With S2, Supers the eye: **594f vs 769f**.
- **R53 Phantoon (`combat/phantoon.py`):** `PhantoonSearchConfig.drop_wait` (default 60) = frames searched past the first clean kill for better death drops. On the Super line, 480 gives S4 M13 but costs +365f in the room. Not worth it.
- **Super line R52+R53 = 3,645f** (Phantoon exit E152 M5 **S2** PB4), against 3,858f (R45 Super, Missile eye: S5 M13 E72) and 3,900f (old). The p3s chain clears every room R53–R101 but is **+702f vs v9 by R101**: −193f through R95, then Bat Cave R096 +780f (enters S0 PB0, so it farms; v9 entered S1 PB2), R097 +166f, plus the Attic +106f and Cathedral +109f. The WR can Super the eye because it carries M12–13 into Norfair; we run on stocked Supers and PBs. So `take_super` on `play_caterpillar_to_elevator_searched` is **off by default** until the ammo plan changes. The p3s bank stays for reference.
- **Ammo plan before the Super eye returns:** carry Missiles like the WR (R38 +2, R39 Green Hill E/M trade, R45 Caterpillar drops, R48 Moat), or make Bat Cave R096 fast from an empty entry. Then re-chain with `take_super=True` and the Basement Super eye.
- **Still open before Phantoon:** R44 Alpha PB (+188f; WR takes 20 damage on a fast contact line, so arrive with more HP: R39 trades 40 HP for −105f), R40 Noob Bridge +47f, R42 Hellway +20f, R37 Dachora, R23 Pit.

### PRKD v9 pass 3 chained to Ridley entry (2026-12-15, after the agy lane)

Two clean chains from power-on into Ridley's room (R1–R33 are the proven v9 rows byte for byte; R34 entry identical). No proof or audit yet.

| Bank | R1–R101 | R1–R121 (Ceres→Ridley entry) | vs v9 pass 1 | vs WR rows |
|---|---:|---:|---:|---:|
| `prkd_v9_rows` (pass 1, proven) | 68,820 | 83,239f (23:07.32) | — | +3,546f |
| **`prkd_v9_p3b_rows`** (p3 default line R34–R101 + R102–R121 chained 2026-12-15) | 68,724 | **83,188f (23:06.47)** | **−51f** | +3,495f |
| `prkd_v9_p3_rows` (agy line R40–R81 + this session R70–R121) | 68,819 | 83,295f (23:08.25) | +56f | +3,602f |

Logs: `recordings/speed_benchmarks/prkd_v9/chain_v9p3b_r102_r121.log`, `chain_v9p3_r070_r121.log`, `chain_v9p3_r083_r121.log`. agy's own bank before this session: `prkd_v9_p3_agy_rows` (red at R82).

- **The agy line's movement gains are real** (R44 Alpha PB fast damage line −197f, R69 Hellway −55f, R59/R60/R63 −235f, R80 −43f), **but its ammo loses them.** agy's `low_entry_hp` Phantoon gating (`combat/phantoon.py`, E<50 entries) killed at fight f1960 instead of f1668 (R53 3,380f vs 3,181f ungated) and exited S2 PB5 M14 instead of S4 PB2 M4. The R79–R97 doors (R79/R92 red, R83/R93/R97 green) then run two Supers short. The ungated line is one PB short instead: R56, R66 (hatch, then crab drops back to 2), R68 and R76 all spend one, and R66's farm can't get back to PB2. Fix Phantoon's drop ranking for both (S≥4 and PB≥3 is the `_dkey` "ok" bar), not the doors.
- **R70 Red Tower (`red_tower/red_stack.py`):** Spazer re-fires every ~16f, and a down-left shot from the run lands ~60px ahead. Fire only from x≤182 and stop the run by x≤156 so the first shot opens r10 c7–8 and Samus brakes at x≥145 for the moonwalk. 834–837f at offsets 0/3/7/13 from agy's airborne Hellway entry (was the 1,169f fallback); 847f from the old ground entry (was 841f). Still a scripted rule. A snapshot search over fire frame and brake would be sturdier.
- **R80–R82 Hi-Jump:** agy's PB Sova skip is off (`collect_hijump.R80_PB_SOVA_SKIP = False`). The Sova respawns at (359,184) on R82's load and had crawled to y≈350 before the PB at c13 went off, so the gray door stayed locked. Re-enable only with an R82 kill that tracks the Sova from RAM (WR R80 881f vs our 1,121f). R81's sweep (`return_hijump._prkd_hj_room_sweep`) now waits for movement type 0/1 before its timed run: a morphed door entry (pose 0x3E crouch-to-stand, 6f) made it fall back at 890f; now 759f.
- **R83 Business Center (`ice/business_to_gate.py`):** farms Zeela Super drops up to `3 + (M<5)` for the R83/R92/R93/R97 doors and prints why, stopping early if a drop isn't found (R96 farms Gamets if still short). On the agy line that is +188f at offset 0 (two drops); one drop is +47f. p3b's R83 predates this rule (it entered S5 and would not farm).
- **R79 Business Center:** the long-Super door now needs S≥4 (agy had S≥3), so it doesn't burn a Super the green doors need.
- **R113 Fast Pillars (`norfair/lower_norfair_gauntlet.py`), next fix, both banks:** from the R112 leave that both new lines share (pose 9, running), every sink plan takes 50 damage at frame 95. Samus waits morphed at (121,409), is bounced up and hit before the plans branch. v9's entry (pose 17) arrives ~32f later and takes none. R113 is −33f, but Lower Norfair then runs at E14: on p3b R116 +56f, R118 +38f, R119 +117f vs v9, and Ridley is entered at E100 instead of E161. R113–R121 is +80f vs v9 on p3b. Search the prep timing from the live snapshot with the 0-damage key.
- **Also open:** R93 Cathedral fast beam finds nothing from the farmed entry (702f fallback vs 603–610f); R100 Bat Cave stock +83f; the current code no longer reproduces p3b's R40–R101 (agy's skill edits take the R44 damage line and gated Phantoon), so the bank is the artifact for those rows.

### PRKD v9 pass 2 — movement rows found, not chained (2026-12-15)

Single-row `chain_v9.py --start R --end R --offsets 0,3,7,13` from the v9 pass-1 bank entries (no `--write`; bank untouched). Frames per offset vs the v9 bank row (off 0); "base" = pre-change skill at the same offset.

| Row | Room | v9 | new (off 0/3/7/13) | Owner |
|---|---|---|---|---|
| R057 | WS Main Shaft climb | 1037 | 1018 / 975 / 982 / 980 | `wrecked_ship/gravity_run.py` (arm-pump legs, upper row-30 barrier, high hatch seat) |
| R059 | West Ocean | 1027 | 860 / 871 / 922 / 922 | `wrecked_ship/gravity_run.py` (hill, one-bomb dip, exit) |
| R099 | Speed Booster Hall | 575 | 558 / 555 / 555 / 555 | `norfair/speed_return.py` |
| R101 | Bubble Mountain | 350 | 347 / 330 / 330 / 360 (base 353/353/356) | `wave/bubble_to_single.py` |
| R105 | Double Chamber | 568 | 568 / 592 / 535 / 560 (base 592/535/569) — neutral | `wave/double_to_single.py` |
| R106 | Single Chamber | 387 | 339 / 382 / 328 / 390 (base 382/376/375) | `norfair/lower_norfair_approach.py` |
| R110 | Lava Dive | 628 | 605 / 1248 / 1244 / 1243 (base 1246/1242/1241: off 3+ was already broken) | `norfair/lower_norfair_approach.py` |
| R156 | Aqueduct | 657 | 599 / 645 / 633 / 620 | `maridia/entry.py` |
| R170 | Aqueduct return | 501 | 461 / 458 / 454 / 448 | `maridia/prkd_return.py` |
| R174 | Caterpillar | 937 | 882 / 884 / 884 / 883 | `maridia/prkd_return.py` |

Off-0 sum: `-430f` (`-7.17s`). Rejected and restored to the pre-lane code: R128 `prkd_escape.py` (TimeoutError at off 0), R131 `business_frog.py` (`+34f` and `-12 E` at off 0). No gain: R054 hatch guide, R057 lower leg alone.

Open before chaining: (1) R059's new exit costs R060 `+18f` and R061 `+11f` (dry chain, off 0); rank R059's door hits by carry speed (`play_door_leg(exit_bonus=...)`) or re-search R060. (2) R110 off 3/7/13 takes the slow fallback (`+615f`) in both old and new code. (3) `norfair/lower_norfair_approach.py` is 1,042 lines; `test_new_controller_modules_stay_under_1000_loc` fails. (4) `maridia/prkd_return.py` is 2,012 lines (soft max). (5) Rows not started: R054–R056, R060, R063 (WS), R094, R104, R108, R112 (Norfair), R151–R154, R157, R167 (Maridia).

### PRKD v9 pass 2 chain to Ridley entry (2026-12-15)

Bank `scratch/prkd_v9_p2_rows` (pass-1 rows R1–R58, chained R059–R121 from pass-1 R059 entry; log `recordings/speed_benchmarks/prkd_v9/chain_v9p2_r059_r121.log`). All rows clear. Ceres→Ridley entry: p2 `83,754f` vs pass 1 `83,239f` vs WR `79,693f` (p2 `+4,061f`, pass 1 `+3,546f`).
- p2 is `-188f` vs pass 1 through R115, then `+703f` over R116–R119. Cause: R113 Fast Pillars (`576f`, `-33f`) takes 50 damage (E 182→132), so R116–R119 enter at E=14 instead of 64 and R117 takes the safe line (`2,006f`, `+506f`). Fix R113 to zero damage (or E≥64 into R116), then re-chain R113–R121.
- R057's new skill gives Attic a worse entry (`1,611f` vs `1,153f`), so p2 keeps pass-1 R057/R058.
- Montage: `recordings/speed_benchmarks/prkd_v9/wr_montage.py` (bot vs 40:22.01 VOD, per-room sync, `--all` for uncut).
- Chain speed (profiled R059–R121, 2,180s): 58% beam maps (workers 80% busy, 83% of worker time in `fastcore.step_read_u16`); 42% serial parent, mostly the stable-retro main env stepping with video+audio (`compute_step` ≈490s); 12 pool respawns from per-spec `jobs` (6/7/8/12/16). Levers: no-render main env, one pool size at ~28–30 workers, smaller `pool.map` chunks, fail-fast Attic plan cascade. Bench: scratchpad `bench_row.py ROW JOBS CHUNK [force]` (not yet run).

### PRKD v9 Baby Kraid → Draygon → G4 movement pass (2026-12-16)

Pure reactive movement optimizations (zero RNG/economy changes; preserves or improves E/M/S/PB) across R140–R183, verified read-only against `prkd_v9_rows` (`chain_v9.py` without `--write`) across entry offsets `0, 3, 7, 13` and chained live on real predecessor leaves. **Total verified chained savings: `-276f` (`-4.60s`)** (`-228f` chained R165–R181: `8,304f → 8,076f`, plus `-19f` R145 and `-29f` R157), exiting R181 with **`+4 HP` (`E=82` vs `78`) and `+1 Power Bomb` (`PB=3` vs `2`)**.

| Row | Room | v9 / Pre-edit | New (off 0 / 3 / 7 / 13) | Chained | Delta | Module |
|---|---|---:|---|---:|---:|---|
| R145 | Kraid Eye Door return | 334 | 315 / 318 / 347 / 316 | 315 (R146 449f, S=10) | -19f | `tas_rooms.py` (`chunk=2` spike-boost `play_door_leg`, `width=280`, TAS fallback) |
| R157 | Botwoon Hallway | 583 (597 entry) | 552 / 559 / 579 / 573 | 554 (from R156 599f) | -29f | `maridia/entry.py` (live `a_cut_y` probe, fast-tail B short-charge breaking `c36` on the run, early `R+X` `c62` open) |
| R167 | Botwoon E-Tank return | 394 | 382 / 392 / 460 / 458 | 382 (R168 254f `sc=4`) | -12f | `maridia/prkd_return.py` (live-verified post-boost arm-pumping, `shot_x=460`, preserves blue spin-jump; also fixed R170 pedestal jump at `x>=98`) |
| R175 | Red Brinstar Elevator | 351 | 300 / 297 / 293 / 287 | 300 (`WR -11f`, `PB=3`) | -51f | `wrecked_ship/alpha_pb_escape.py` (Wave+Hi-Jump ceiling shot + left-side `play_door_leg`, saves 1 PB) |
| R176 | Crateria Kihunter return | 492 | 432 / 429 / 480 / 461 | 394 (`WR -20f`, R177 260f, R178 501f) | -98f | `tourian/entry.py` (shaft footing rule `208f→154f` + fast grounded `west_fast` carry into R177/R178) |
| R180 | Terminator Room | 423 | 404 / 400 / 393 / 387 | 404 (`E=87`) | -19f | `tourian/entry.py` (`chunk=2, width=260, speed_weight=10`, door cap watch, `keep=8`) |
| R181 | Green Pirates Shaft | 636 (618 entry) | 604 / 604 / 592 / 568 | 610 (`E=82`, `S=1`, `PB=3`) | -26f | `tourian/entry.py` (live-probed `turn_dy` + midair Super firing fix on `pose not in (135, 136)`) |

- **Tests:** `QT_QPA_PLATFORM=offscreen uv run pytest snes/super_metroid/tests -m "not rom and not ml"` → **1,712 passed** (1 known pre-existing failure: `norfair/lower_norfair_approach.py` 1,042-line cap); `compileall` clean.
- **Open follow-ups in R140–R183:** (1) `R182 Statues Hallway` ran `391f` (vs `352f` v8) from R181's exit — tune `play_statues_hallway_sprint` entry pickup/run. (2) `R153 Fish Tank` (`407f` vs WR `333f`) still lands on `c12` before wall-kicking into `r02 c06..09`; a direct mid-air `R+X` kick from `ky≈175..190` without landing on `c12` could save `~50–70f`. (3) `R154 Mt. Everest` (`478f` vs WR `451f`): partial arm-pumping (`pump<460`, `wr=4`) shaved `-7f` (`471f`, `E=42`) in probe — verify across offsets before landing. (4) `maridia/prkd_return.py` is at 2,035 LOC (just over 2,000 soft max) — trim unused fallback duplication on next touch.

### PRKD v8 pass-1 proof — 42:38.58 PASS (2026-12-14)

**42:38.58 Ceres→Ship (`153,515f` for R1–R202; `175,475f` power-on→credits), `−1,466f` (`−24.43s`) faster than audited PRKD v7 pass 3 (`43:03.02`), `−2,261f` (`−37.68s`) faster than v7 pass 2 (`43:16.27`), and `−15,127f` (`−4:12.12`) faster than PRKD v6 (`46:50.70`), with ZERO detours and ZERO illegal D-pad inputs.**
- **Stem & video:** `recordings/speed_benchmarks/prkd_v8/prkd_v8_pass1_clean` (bank: `scratch/prkd_v8_p1_rows/`; profile: `policies/route_profiles/prkd_v8.json`; room compare: `PRKD_V8_PASS1_ROOM_COMPARE.{csv,md}`; review trace: `recordings/review/prkd_v8_pass1_clean/`; sidebar video: `recordings/speed_benchmarks/prkd_v8/prkd_v8_pass1_clean.mp4`).
- **Verification:** Guarded power-on proof (`prkd_v8_pass1_clean.json`: `stopped=None`, `rooms_cleared=201`, `total_frames=175,475`, `credits_complete=True`, `proof.success=True`, `endpoint_matches=True`, `all_leaves_match=True`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `detour_rows=[]`) and independent zero-harness vanilla-ROM audit (`audit_prkd_v8_pass1.log`: `vanilla=True`, `final credits screen verified in WRAM: True`, `frames 175475  RESULT PASS`) both match endpoint `666767afca38c1a42a7852e59059244300b6691a0c1769c6746bc3d4751652bd` (`E=193/399`, `max_missiles=15`, `items=0x3125`, `beams=0x1007`, `gs=39`). **73/202 rows ≤ WR #2**; peaked at **`−1,236f` (`−20.60s`) lead through R53 Phantoon**; beat WR #2 on 6/7 escape rooms R196–R202 (`−306f` combined); final trail vs WR #2 **`+6,930f`** (down from `+8,396f`).
- **Top banked wins vs v7 pass 3:** R165 Colosseum `−573f` (`533f`, full Blue Suit spark, `WR +26f`), R163 Draygon `−448f` (`3,313f`, `E=150, bs=1`), R058 Attic `−376f` (`1,153f`), R158 Botwoon `−362f` (`1,697f`), R169 Botwoon Hallway `−230f` (`458f`, `WR +14f`), R100 Bat Cave `−175f` (`598f`), R119 Metal Pirates `−154f` (`831f`, `WR −84f`), R066 Crateria Kihunter `−145f` (`681f`), R195 Mother Brain `−131f` (`14,707f`, `WR +40f`), R062 Bowling Alley `−90f` (`2,529f`), R103 Double Chamber `−87f` (`738f`, `WR −193f`), R116 Amphitheatre `−63f` (`1,054f`), R153 Fish Tank `−54f` (`456f`), R124 Plowerhouse `−51f` (`409f`), R132 Bubble Mountain `−48f` (`707f`).
- **Pass-2 fixes landed in-tree (ready for next v8 pass-2 chain toward `~42:15`):**
  - `R079..R141` already banked **`−674f` vs pass 1** in `scratch/prkd_v8_rows/` (recovering R096 Bat Cave `938→425f`, R097 Speed Booster Hall `868→721f`, R120 Plowerhouse `497→357f`, R127 Red Kihunter `1,443→1,293f`, R079 Business Center `1,028→956f`).
  - `combat/kraid.py`: fixed drop-RNG guard to score real HP reach (`20*bigE + 5*smE`) and prioritize `E >= 96` on low-HP entries (exiting `E=128` for fast R154 `472f`, R158 Botwoon `1,473f`, R163 Draygon `3,332f E=173 bs=1`, R165 `533f`, R173 `674f`).
  - `combat/botwoon.py`, `combat/draygon.py`, `routes/kpdr/maridia/prkd_return.py`, `routes/kpdr/tas_rooms.py`: required `accept_tier = 2` (`s_out >= 3`) on Botwoon, gated Draygon's Blue Suit bonus on `E >= 118` (full at `E >= 152`) and required valid Stage 2/3 hits to supersede relaxed Stage 1 hits, guarded `_colosseum_bluesuit_spark` on `E >= 118`, and relaxed `baby_kraid_return_tas` `wide_guard`.

**PRKD v8 pass 2 and beyond** · [timings, code owners and promotion rules](routes/PRKD_SUB_WR_PLAN.md)

- [ ] Start with R93–100. Supply S≥1 or M≥5 at R96, compare from the real R93 entry through the return farm and verify the PB budget at R117 and drops at R123. R96 ROM probes reproduced 938f vs 425f on the two natural banks. Race the R80 tank order separately. R86–87 combined already beat the record by about 36f.
- [ ] Use the [Oatsngoats 40:36.7 farming windows](../refs/yt_reference/TBj_CkoK0Nc/README.md) to seed the R96 and R100 drop sweeps. At R100 he goes from M4 to M15 in 5.26s and leaves with S5. Compare the acquisition time and the cost through Wave and R117 from the same natural predecessor. Use the two R121 and R123 HUD windows to measure which PB pickups carry through Ridley and the escape.
- [ ] Repair R146 on the later E124 M7 S1 entry. Both attempts restore correctly and stall at 284/287. Inspect final shots and gray door. Retain the Super drops across R146–147 and test a stocked R158 through the Blue Suit spark. The later Botwoon gains 224f but R146 fallback costs 1,439f.
- [ ] Score R170–185 together. Leaving R173 at M2 needs S4 to spend one in R174 and still skip Gunship at E≥65 S≥3. The alternative is E≥65 M≥5 S≥2 at R178. The later R173 saves 252f and loses 1,001f at R178.
- [ ] Target 42:15 on the ledger, then 41:15 with Lower Norfair PB routing, return movement and Wrecked Ship stock. Measure the matched boarding gap separately. Run `prkd_room_compare.py --wr --stem "$CANDIDATE" --check` after each full trace. For the final <40:15 target prove two distinct natural RNG trajectories from power-on with independent audits.

### PRKD v7 pass-3 proof — 43:03.02 PASS (2026-12-14)

**43:03.02 Ceres→Ship (`154,981f` for R1–R202; `176,939f` power-on→credits), `−795f` (`−13.25s`) faster than audited PRKD v7 pass 2 (`43:16.27`), `−6,704f` (`−1:51.73`) faster than pass 1 (`44:54.75`), and `−13,661f` (`−3:47.68`) faster than PRKD v6 (`46:50.70`), with ZERO detours and ZERO illegal D-pad inputs.**
- **Stem:** `recordings/speed_benchmarks/prkd_v7/prkd_v7_pass3_clean` (bank: `scratch/prkd_v7_p3_rows/`; preserved `prkd_v7_p2_rows/` and `prkd_v7_pass2_clean` untouched).
- **Verification:** Guarded power-on proof (`prkd_v7_pass3_clean.json`: `stopped=None`, `rooms_cleared=201`, `total_frames=176,939`, `credits_complete=True`, `proof.success=True`, `endpoint_matches=True`, `all_leaves_match=True`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `detour_rows=[]`) and independent zero-harness vanilla-ROM audit (`audit_prkd_v7_pass3.log`: `vanilla=True`, `final credits screen verified in WRAM: True`, `frames 176939  RESULT PASS`) both match endpoint `b9f586d77a90d08d15112557ba735cfa87f334fdce372b0627469b79fe78e0bf` (`E=33/399`, `max_missiles=15`, `items=0x3125`, `beams=0x1007`, `gs=39`). **78/202 rows ≤ WR #2** (up from 76/202 in pass 2); peaked at **`−1,236f` (`−20.60s`) lead through R53 Phantoon**; beat WR #2 on all 7 escape rooms R196–R202 (`−356f` combined); final trail vs WR #2 **`+8,396f`** (down from `+9,191f`). All `combat/*.py` files now strictly `< 2,000` LOC (`mother_brain.py` `1,956` LOC).
- **Integration fixes landed during pass-3 chaining (R130–R202 resume):**
  - `routes/kpdr/tas_rooms.py`: allowed spending 1 Super in `play_baby_kraid_return_tas` when entering with `< 5` Missiles (`M=3` after `1,398f` Kraid), dropping R146 from `1,374f` Charge fallback to `450f` (`TAS −1f`) and preserving `E=121` into R154 Mt. Everest (`475f`).
  - `routes/kpdr/maridia/main_street.py`: dropped `with_pumps` chord bloat and widened `spec_grounded` `max_frames` `240 → 270` in `play_prkd_main_street_to_fish_tank` (`527f → 476f`).
  - `combat/escape.py`: rejected `hp <= 0` / `gs != 8` candidates in `_play_ship_blue_hop` and added a `20f` blue-run handoff backoff retry when the initial run overshoots the `x=805` launch ramp, dropping R202 from `977f → 862f` (`WR −28f`).
- **Top banked wins vs pass 2:** R122 Ridley `−642f` (`4,142f`, `WR +278f`), R065 Moat `−325f` (`340f`, `WR +3f`), R195 Mother Brain `−307f` (`14,838f`, `WR +171f`), R096 Bat Cave `−218f` (`398f`), R173 Red Fish `−177f` (`823f`), R142 Kraid `−172f` (`1,398f`, `WR +3f`), R130 Three Musketeers `−169f` (`1,099f`), R159 Botwoon E-Tank `−114f` (`1,194f`), R089 Trippers `−100f` (`386f`), R103 Double Chamber `−96f` (`825f`, `WR −106f`), R053 Phantoon `−84f` (`2,975f`, `WR −877f`), R126 Wasteland `−76f` (`1,186f`), R102 Single Chamber `−67f` (`422f`), R171 Crab Shaft `−62f` (`407f`), R138 Zeela `−57f` (`497f`).
- **Top remaining PRKD v7 pass-4 targets toward sub-42:00 / ~41:00 (`+8,396f` remaining vs WR #2):**
  1. **R158 Botwoon (`2,059f`, `+979f` vs WR `1,080f`, `+442f` vs pass 2):** Entered at `S=0` because R146 left `S=3` without scooping Mini-Kraid's Super drops; arriving with `S>=5` recovers `~−450..800f`.
  2. **R163 Draygon (`3,761f`, `+783f` vs WR `2,978f`) & R165 Colosseum (`1,106f`, `+599f` vs WR `507f`):** Recover `~3,100f` Draygon + Blue Suit carry into `~510f` Colosseum (`~−1,100f`).
  3. **R058 Attic (`1,529f`, `+600f` vs WR `929f`, `+334f` vs pass 2) & R066 Crateria Kihunter (`826f`, `+317f`, `+209f` vs pass 2):** Recover both pass-3 regressions (`~−540f` -> cleanly sub-42:55).
  4. **R169 Botwoon Hallway (`688f`, `+244f`, `+232f` vs pass 2) & R172 Mt. Everest (`660f`, `+188f`, `+230f` vs pass 2):** `~−460f` direct recovery.
  5. **R082 Hi-Jump E-Tank (`993f`, `+505f`), R086 Ice Snake (`817f`, `+457f`), R118 Wasteland (`1,397f`, `+359f`), R127 Red Kihunter (`1,367f`, `+283f`), R122 Ridley (`4,142f`, `+278f`).**

### PRKD v7 pass-2 proof — 43:16.27 PASS (2026-12-13)

**43:16.27 Ceres→Ship (`155,776f` for R1–R202; `177,735f` power-on→credits), `−5,909f` (`−1:38.48`) faster than audited PRKD v7 pass 1 (`44:54.75`) and `−12,866f` (`−3:34.43`) faster than audited PRKD v6 (`46:50.70`), smashing sub-44:00 by 43.73s with ZERO detours and ZERO illegal D-pad inputs.**
- **Stem:** `recordings/speed_benchmarks/prkd_v7/prkd_v7_pass2_clean` (bank: `scratch/prkd_v7_p2_rows/`; profile: `policies/route_profiles/prkd_v7.json` with `max_missiles=15` overrides on R104–R202; preserved `prkd_v7_rows/` and `prkd_v7_pass1_clean` untouched).
- **Verification:** Guarded power-on proof (`prkd_v7_pass2_clean.json`: `stopped=None`, `rooms_cleared=201`, `total_frames=177,735`, `credits_complete=True`, `proof.success=True`, `endpoint_matches=True`, `all_leaves_match=True`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `detour_rows=[]`) and independent zero-harness vanilla-ROM audit (`audit_prkd_v7_pass2.log`: `vanilla=True`, `final credits screen verified in WRAM: True`, `frames 177735  RESULT PASS`) both match endpoint `076a9cdeb973a8daeaf41ce6b4aa16b83641aed93d6f31364897fc38fa63a330` (`E=133/399`, `max_missiles=15`, `items=0x3125`, `beams=0x1007`, `gs=39`). **76/202 rows ≤ WR #2** (up from 58/202 in pass 1); peaked at **`−1,021f` (`−17.02s`) lead through R53 Phantoon**; beat WR #2 on every escape room R196–R202 (`−314f` combined); final trail vs WR #2 **`+9,191f`** (down from `+15,100f`).
- **Integration fixes landed during pass-2 chaining:**
  - `routes/kpdr/norfair/_to_bat_cave_mid.py`: reverted broken R095 left-wall walk to `HEAD` and pulsed `X` on alternating frames + `130<=y<=144` in `_open_bat_door` (fixed R095 `pose=137` Super misfire).
  - `routes/kpdr/wave/double_to_wave.py`: reverted `_DC_GATE` timeout edit and added widened `TimeoutError` retry (`width=480, tube=115, energy_weight=4.0, max_damage=60`).
  - `combat/botwoon.py`: added `zwm=True` high-stock `sr=4/5/6` lines and `min_e = min(45, max(18, st0.health))` so `E=29, S=8` entries clear in `1,617f` (`−774f` vs legacy fallback, exiting `E=145, S=5`).
  - `routes/kpdr/maridia/halfie_climb.py`: added 0.01s save/restore `(run_f, jmp_f)` takeoff probe in `play_colosseum_spark_to_precious` so lower entries clear the doorway ceiling before unspinning; restored `_POSES_PER_SEAT = 2`.
  - `routes/kpdr/maridia/prkd_return.py`: added 2-stage `over_c10` + floor-hatch `TimeoutError` fallback on R169 `play_prkd_botwoon_hallway_return`; reverted `maridia/main_street.py` `+28f` R152 regression.
  - `routes/kpdr/tourian/entry.py`: gated R178 Landing Site arm-pumping to `650 < x < 1850` + periodic `x<=650` Wave door shot (`783f → 505f`, `sb=True`, plus R179 `529f → 461f`).
  - `combat/mother_brain.py`: waited for in-flight Missile/Super (`0x0100`/`0x0200`) before raising `out of ammo` in `play_mb1_standing_r`, making `M=15, S=7` (`3,600 HP` exact for Glass + MB1) pass cleanly.
  - `combat/escape.py`: added rising-edge `UP` stand-up in `_play_ship_blue_hop` for crouched/landing Parlor exits (`pose 62 → 40`), dropping R202 from `965f → 858f` (`WR −32f`).
- **Top banked wins vs pass 1:** R082 Hi-Jump E-Tank `−488f` (`970f`, Missile pack skipped), R131 Single Chamber `−462f` (`1,008f`), R122 Ridley `−409f` (`4,784f`, 0 dmg), R126 Wasteland `−277f` (`1,262f`), R097 Speed Hall `−268f` (`717f`, `WR −42f`), R172 Mt. Everest `−234f` (`430f`, `WR −42f`), R072 Below Spazer `−213f` (`563f`), R132 Bubble Mountain `−193f` (`708f`), R147 Warehouse Kihunter `−191f` (`329f`, `WR −11f`), R120 Plowerhouse `−184f` (`359f`), R123 LN Farming `−174f` (`507f`, `WR −68f`, `TAS −1f`), R112 Main Hall `−160f`, R127 Red Kihunter `−155f`, R149 Warehouse Entrance `−142f` (`WR −2f`), R117 Red Kihunter `−139f`, R095 Bubble Mountain `−127f`, R027 Bomb Torizo `−124f`, R184 Tourian First Room `−115f` (`772f`, `TAS −17f`), R186 Metroid 2 `−115f` (`366f`, `WR −13f`).
- **Top remaining PRKD v7 pass-3 targets toward sub-42:00 / ~41:00 (`+9,191f` remaining vs WR #2):**
  1. **R122 Ridley (`4,784f`, `+920f` vs WR `3,864f`):** Entered with `S=4` (R119 Metal Pirates dropped E instead of Supers); arriving with `S=7` + wider opener shaves `~−400..500f`.
  2. **R163 Draygon (`3,542f`, `+564f` vs WR `2,978f`) & R165 Colosseum (`1,005f`, `+498f` vs WR `507f`):** Recover `3,108f` Draygon (`−434f`) and carry **Blue Suit** out of Draygon for `~510f` Colosseum (`−490f`).
  3. **R158 Botwoon (`1,617f`, `+537f` vs WR `1,080f`) & R159 Botwoon E-Tank (`1,308f`, `+153f`):** Push `sr=0/1` fast kills and restore `1,162f` stutter charge on R159 (`~−350..500f`).
  4. **R195 Mother Brain (`15,145f`, `+478f` vs WR `14,667f`):** Re-hit the `14,795f` MB2 RNG/Rainbow cadence (`−350f`); also trim `combat/mother_brain.py` (`2,072` LOC) under 2,000 LOC.
  5. **R053 Phantoon (`3,059f` vs `2,788f` 2-round), R065 Moat return (`665f`, `+328f` vs WR `337f`), R173 Red Fish (`1,000f`, `+345f`), R103 Double Chamber (`921f` vs `764f`), R082/R086/R118/R130:** `~−1,500f+` direct recovery.

### PRKD v7 pass-1 proof — 44:54.75 PASS (2026-12-12)

**44:54.75 Ceres→Ship (`161,685f` for R1–R202; `183,645f` power-on→credits), `−6,957f` (`−1:55.95`) faster than audited PRKD v6 (`46:50.70`), smashing the sub-45:00 gate with ZERO detours and ZERO illegal D-pad inputs.**
- **Stem:** `recordings/speed_benchmarks/prkd_v7/prkd_v7_pass1_clean` (bank: `scratch/prkd_v7_rows/`; profile: `policies/route_profiles/prkd_v7.json`; preserved `prkd_v6` untouched).
- **Verification:** Guarded power-on proof (`prkd_v7_pass1_clean.json`: `stopped=None`, `proof.success=True`, `credits_complete=True`, `state_loads=0`, `ram_writes=0`, `deaths=0`, `detour_rows=[]`, `rooms_cleared=201`) and independent zero-harness vanilla-ROM audit (`audit_prkd_v7_pass1.log`: `vanilla=True`, `final credits screen verified in WRAM: True`, `frames 183645  RESULT PASS`) both match endpoint `fe94e0e097683250640c2f724f80c0565d23c1403536fe80fb27393c5b0ca6e4`. **58/202 rows ≤ WR #2** (up from 46/202 in v6); peaked at **`−531f` (−8.9s)** ahead of WR #2 at R32 and held **`−98f` (−1.6s) lead through R53 Phantoon**; final trail vs WR #2 `+15,100f` (down from `+22,057f`).
- **Top banked wins vs v6:** R100 Bat Cave `−1,793f` (`629f`, 2-shot Ice+Spazer freeze/shatter Gamet swarm RNG scout), R122 Ridley `−496f` (`5,193f`, 6-Super intro volley), R158 Botwoon `−492f` (`1,730f`, `sr=3,4` fast grid + `e_out>=45`), R163 Draygon `−423f` (`3,184f`), R035 Early Supers `−360f` (`1,214f`), R096 Bat Cave `−352f` (`601f`), R173 Red Fish `−290f` (`890f`, `chunk=2` climb + 2-shot pipe RNG scout), R058 Attic `−275f` (`1,169f`), R115 Worst Room `−239f` (`1,088f`), R070 Red Tower `−210f` (`954f`), R103 Double Chamber `−201f` (`764f`, `WR −167f`), R130 Three Musketeers `−193f` (`1,145f`), R062 Bowling Alley `−167f`, R039 GHZ `−162f` (`788f`), R083 Business Center `−145f`, R059 West Ocean `−138f`, R040 Noob Bridge `−114f`, R200 Climb `−112f`, R127 Red Kihunter Return `−98f`, R197 Escape 2 `−91f`.
- **Top remaining PRKD v7 pass-2 targets (~−4,500f toward sub-44:00):**
  1. **R122 Ridley (`5,193f`, `+1,329f` vs WR `3,864f`):** Enter with `S=9..10` or widen Ridley fight search (`width=48, chunk=8`) + trim `438f` exit climb.
  2. **R082 Hi-Jump E-Tank (`1,458f`, `+970f` vs WR `488f`):** Evaluate skipping the Hi-Jump Missile pack (`+400f` fanfare) once Ridley/MB ammo margin is verified.
  3. **R158 Botwoon (`1,730f`, `+650f` vs WR `1,080f`), R131 Single Chamber Return (`1,470f`, `+601f`), R165 Colosseum Return (`1,082f`, `+575f`), R126 Wasteland Return (`1,539f`, `+559f`), R118 Wasteland (`1,496f`, `+458f`), R127 Red Kihunter Return (`1,499f`, `+415f`), R195 Mother Brain (`15,041f`, `+374f`).**
  4. **R147 Warehouse Kihunter Return (`520f`, `+193f` vs v6 `327f`):** Fix `kihunter_return_tas` `sel=1`/`SELECT` divergence or lay the floor-hatch bomb immediately at `f=0` inside `play_kihunter_return_clean`.

### PRKD v6 pass-1 proof — 46:50.70 PASS (2026-12-12)

**46:50.70 Ceres→Ship (`168,642f` for R1–R202; `190,601f` power-on→credits), `−2,412f` (`−40.20s`) faster than audited PRKD v5 (`47:30.90`), breaking 47:00 with ZERO detours.**
- **Stem:** `recordings/speed_benchmarks/prkd_v6/prkd_v6_pass1_clean` (bank: `scratch/prkd_v6_rows/`; profile: `policies/route_profiles/prkd_v6.json`).
- **Verification:** Guarded power-on proof (`assemble_v6_pass1.log`: `Stopped None; credits True; proof True; detours None`) and independent zero-harness vanilla-ROM audit (`audit_prkd_v6_pass1.log`: `vanilla=True`, `final credits screen verified in WRAM: True`, `frames 190601  RESULT PASS`) both match endpoint `5773b4d4f63e1d84d24c4d463d13fe41a871786723c02c3bcf2a6f19d483f549`, `0L/0W/0D`, `46/202` rows `<= WR #2`, trail vs WR #2 `+22,057f` (down from `+24,469f`).
- **Integration fixes landed in-tree during pass 1:**
  - `routes/kpdr/wrecked_ship/gravity_run.py`: added `width=320, max_frames=1000` `TimeoutError` fallback on `OCEAN_TUNNEL` in `play_ocean_to_pancakes` (R59 cleared in `1,168f`).
  - `routes/kpdr/spazer/drop.py`: tightened morph alignment over the 1-tile column-8 shaft in `play_spazer_top_to_west_fast` from `132..140` to `135..136` so Samus no longer perches on the column-7 lip after bombing `r7 c8` (R74 cleared in `642f`).
- **Biggest banked wins vs v5:** R178 Landing Site `−1,044f` (`475f`), R53 Phantoon `−1,004f` (`2,740f`, `WR #2 −1,112f`), R110 Lava Dive `−610f` (`628f`, ≤ WR #2), R199 Escape 4 `−501f` (`1,073f`, `WR #2 −76f`), R154 Mt. Everest `−451f` (`545f`), R195 Mother Brain `−342f` (`15,060f`), R51 WS Main `−325f` (`883f`), R138 Zeela `−261f` (`554f`), R137 Warehouse→Zeela `−235f` (`540f`, ≤ WR #2), R165 Colosseum return `−223f` (`1,082f`), R179 Parlor→Terminator `−210f` (`470f`, ≤ WR #2), R162 Precious `−198f` (`471f`), R151 `−167f`, R156 `−162f`, R155 `−153f`.
- **Top remaining pass-2 targets (~−4,000f+ directly on the table):**
  1. **R100 Bat Cave (`2,422f`, `+1,591f` vs v5 / `+2,056f` vs `366f` auto-skip):** Investigate why `play_prkd_bat_cave_return_ridley_stock` farmed instead of skipping even though R58 arrived with `S=8`.
  2. **R158 Botwoon (`2,222f`, `+641f` vs v5 `1,581f`):** Recover the 1,581f or faster kill from the new v6 Maridia entry.
  3. **R122 Ridley (`5,689f`, `+206f` vs v5 `5,483f`):** Check why v6 Ridley ran slow and target the ~4,100f range (`~−1,500f`).
  4. **R115 Worst Room (`1,327f`, `+291f`), R96 (`953f`, `+198f`), R173 (`1,180f`, `+171f`).**

### PRKD v5 integrated proof — 47:30.90 PASS (2026-12-11)

**47:30.90 Ceres→Ship (`171,054f` for R1–R202; `193,013f` power-on→credits), `−8,822f` (`−2:27.03`) faster than audited PRKD v4 (`49:57.93`), clearing the 48:00 gate by 29.10s with ZERO detours.**
- **Stem:** `recordings/speed_benchmarks/prkd_v5/prkd_v5_integrated_clean` (bank: `scratch/prkd_v5_int_rows/`; profile promoted to `policies/route_profiles/prkd_v5.json`).
- **Verification:** Guarded power-on proof (`Stopped None; credits True; proof True`) and independent zero-harness vanilla-ROM audit (`audit_prkd_v5_integrated.log`, `vanilla=True`, `final credits screen verified in WRAM: True`, `RESULT PASS`) both match endpoint `936361d8311ac74928f76dd37e181cfabd6251dd14fb96bdde355024e6eaa8f5`, `0L/0W/0D`, `detour_rows=[]`, **45/202 rows ≤ WR #2** (up from 36/202), trail vs WR #2 `+24,469f` (down from `+33,291f`).
- **Integration fixes landed cleanly in-tree:**
  - `routes/skills/beam.py`: `clear_room` no longer advances `floor` or awards `+4000` to an unexitable `killed >= need` state below `exit_min_energy` / `reserve` (fixed R58 Attic deadlock).
  - `routes/kpdr/wrecked_ship/gravity_run.py`: `ATTIC_CLEAR_PRKD` preserves `reserve=(5, 1, 1), keep=(5, 1, 1)` so R79 Business Center opens its 5-Missile door without farming.
  - `routes/kpdr/spazer/approach.py` & `routes/kpdr/brinstar/early_brinstar.py`: removed aim-up chords from R72 sill and normalized facing before firing Super at green door.
  - `routes/kpdr/wave/double_to_wave.py`: added zero-`speed_weight` fallback on `_DC_SILL` timeout (R103 cleared in `802f`, −129f vs WR #2).
  - `combat/metal_pirates.py`: kept fastest clean 1st echo kill when direct 2nd kill misses, added 20/40/60f runway shift away from surviving pirate (R119 cleared in `919f`, WR #2 +4f, zero Supers spent), and trimmed `_FIRST_KILL_CANDIDATES` 56→28.
  - `routes/kpdr/maridia/halfie_climb.py`: stopped holding `LEFT` during 3-Missile Gadora cooldown/wait (`58 <= x <= 74`; R162 cleared in `669f`, −354f vs v4).
  - `routes/kpdr/maridia/prkd_return.py`: routed R173 Red Fish chimney climb strictly east of the `x <= 639` overhang (`r12..13`) + 2-stage fallback (`121f` climb, 0 wasted jumps).
  - `routes/kpdr/tourian/searched.py`: `_runs_west` takes 1 turn frame of bare `LEFT` before `LEFT+B` so right-facing arrivals don't moonwalk into closing hatches.
  - `docs/research/build_speed_notes.md`: build-speed & fastcore optimization notes captured for the fastcore agent.
- **Biggest banked wins vs v4:** R53 Phantoon `−2,014f` (`3,744f`), R158 Botwoon `−943f` (`1,581f`), R191 Baby Skip `−867f` (`1,711f`), R192 Seaweed direct `−844f` (`314f`), R195 Mother Brain `−696f` (`15,402f`), R100 Bat Cave `−530f` (`831f`), R163 Draygon `−499f` (`3,485f`), R142 Kraid `−403f` (`1,451f`), R172 Everest `−397f` (`684f`), R162 Precious `−354f` (`669f`), R139 Kihunter `−213f` (`410f`), R198 Escape 3 `−177f` (`448f`), R117 `−170f`, R52 `−156f`, R103 `−132f`, R189 `−123f`, R202 Ship `−122f` (`822f`, −68f vs WR #2).
- **Highest-ROI next reassess targets (~−3,000f+ easily available toward ~46:00–46:30):**
  1. **R122 Ridley (`5,483f`, +340f vs v4) + R58 Attic (`1,391f`, +110f):** Land Ridley upgrades (`chunk=12`, moonwalk/X-drop fixes, `chg_bonus=14`, `sim_c538_duration`) + dedicated R58 combat (`S>=6` -> R100 auto-skip to ~366f + ~4,100f Ridley).
  2. **R53 Phantoon (`3,744f` 3-round vs `2,962f` 2-round):** Re-align Fast-R1 blue-shell offset for 2-round kill (`~−780f`).
  3. **R198–R202 Escape (`R199 1,574f` vs `1,196f` / `1,029f` TAS):** Add `door_y=5` rising-spin exit to R198 and enable `play_tourian_escape_four_any` / `play_escape_climb_any` / `play_escape_parlor_any` (`~−500..700f`).
  4. **R163 Draygon → R173 Red Fish (`+247f`):** Leave Draygon with `S>=2` so R173 skips its `+325f` pipe top-up (`−325f`).
  5. **Ready prototypes:** W4 R138/R141 (`−280f`), W6 R165 Colosseum (`−250f`) + R179 (`−90f`), shared `unmorph` poses 9/10 fix (`−118f`), and short-room factory wave (target ≥60 rows ≤ WR #2 and short-room gap ≤ +3,500f).

### PRKD v5 escape candidate (2026-12-11)

**49:28.35 to Ship (178,101f), 503f faster than the audited 49:36.73 pass.**
The complete local input bank is `scratch/prkd_v5_escape_finish/`. R0–R197 match
`prkd_v5_w4_escape_first_clean` byte for byte. From that R198 entry, the guarded
ROM replay matched all five new leaves exactly. This candidate needs its own
power-on proof and audit before promotion. Keep STATUS and the audited tape intact.

- R198–R202 took 454 / 1,196 / 498 / 802 / 821f. R199 saves 378f and R200
  saves 85f. R201 costs 83f and R202 saves 123f. The new inputs have no
  simultaneous opposite directions. Ship boarding leaves E233.
- R199 follows the two wall climbs on gameplay ticks (`$05B6`), drops upright
  near x220 and steers right below y1120. The earliest tested safe wall jump
  used a 30f pause at the bottom to avoid contact. Shorter starts were hit.
  R200 uses the live spark. R201 reuses the first 414f of the audited climb
  before searching the corridor. The ship search found boarding at 181f.
- Local work lives in `recordings/speed_benchmarks/prkd_v5/join/` (race.log,
  win.log, climb.log, final.log). Use the bank with `assemble_first_pass.py`
  and a fresh stem for the proof. The profile alone does not reproduce the splice.
- Separate Brinstar build paused at R127. Use `scratch/prkd_v5_join/` through
  R121 and `scratch/prkd_v5_join_stock/` for R122–R126. The Ridley grab trial
  (`end_rid.py stock 0 R+B 10 beam`) left E154/M10/S2/PB4, avoiding the failed
  R123 farm. That prefix is 503f ahead of v4 through R126. Its gains are
  excluded from the escape candidate until the two chains join.

The [V5-24 Baby skip](#v5-24-big-boy-and-seaweed) is a separate room candidate.
It saves 1,713f through the R195 entry. The 49:28.35 bank is unchanged.

### PRKD v5 Phantoon & R52 fast entry (2026-12-11)

Dynamic Doppler / `$D65C` / analytical-RNG Phantoon search (`combat/phantoon.py`,
`routes/kpdr/wrecked_ship/phantoon_fight.py`) plus fast R52 entry
(`routes/kpdr/wrecked_ship/ws_basement.py:play_ws_basement_fast_entry`, wired into
`policies/route_profiles/prkd_v5.json` row 52). Local candidate tapes/states live in
`scratch/prkd_v5_phantoon/chain_r52_r58/`; banked saves and tapes are untouched.

- **R52 Basement → Phantoon (`0xCC6F → 0xCD13`):** `play_ws_basement_fast_entry`
  clears in **870f** at offset 0 (**−154f** vs v4 `1,024f`) and **858f** at offset 3,
  preserving `E18 M9 S1 PB2` (3-Missile Gadora keeps the Super for Phantoon's `$D65C`
  window) and aligning Phantoon Round 1 to Fast (`60f`) via worker-pool lookahead over
  legal blue-shell shot timings (`off=0..9`, verified across entry offsets 0, 3, 7, 13).
- **R53 Phantoon (`0xCD13 → 0xCC6F`):**
  - From R52 fast entry (`E18 M9 S1`, Fast R1): **2,962f** (2-round kill at `f=1,343`,
    **−2,796f / −46.60s** vs v4 `5,758f`; **−890f / −14.83s** faster than WR #2 `3,852f`),
    exiting with `E95 M8 S3 PB5`. Combined R52+R53 = **3,832f** vs v4 `6,782f`
    (**−2,950f / −49.17s**) and vs WR #2 `4,406f` (**−574f**).
  - Unmodified v4 Mid-R1 entry (`w=360`, `E18 M9 S1`): **2,998f** (`E133 M10 S4 PB5`,
    **−2,760f** vs v4, **−854f** vs WR #2) on the earlier `$D60D` tuning, **3,520f**
    (`E143 M10 S5 PB5`) on the final tuning.
  - Varied legal entries (6/6 passed): `r52_3msl_fast_r1` `2,933f`, `kpdr_high_ammo`
    (`E299 M15 S5`, Slow R1) `3,948f` (`E259 M10 S5 PB5`), `v9_low_msl` (`E154 M5 S1`)
    `3,573f`, `ws_extreme_low` (`E34 M2 S0`, Slow R1) `3,504f` (`E139 M18 S1 PB5`).
- **R54–R57 chain (`scratch/prkd_v5_phantoon/chain_r52_r58/`):** R54 `600f` (+3f),
  R55 `682f` (+124f), R56 `778f` (−12f), R57 `1,425f` (+167f), arriving at R58 Attic
  with `E95 M8 S8 PB4` (vs v4 `E78 M9 S10 PB4`).
- **Follow-up tasks:**
  1. **Guarantee `S >= 4` (ideally `S=5, E>=125`) out of R53 on `r52_fast_off0`** so R58
     Attic enters with `S=9–10` and `E>=125` (allowing Attic's primary clear to pass without
     falling into `prkd_attic_fb` and skipping health farming). Options: vary the blue-shell
     offset among the two Fast-R1 offsets (`w=60` hits 2 of every 8 frames) and score both
     through Phantoon's 16 death drops, or widen the death-drop RNG search (e.g. test 1–2
     frames of position/shot variation during the `1,035f` death wait).
  2. **Re-verify R58 Attic → R59 West Ocean** once R53 leaves `S >= 4` (confirming R59
     entry contract `E >= 158, M >= 9, S >= 1, PB >= 4`), and check why R55 (+124f) and
     R57 (+167f) ran slower than v4 from the new R54 entry.
  3. **Optional R52 PB-tunnel check:** test laying a PB around `x=860..920` (after
     dropping to the floor) to shave ~60f off `R52_TUNNEL` (`296f → ~230f`), keeping `PB=1`
     since Phantoon refills `PB=5/5`.
  4. **Mid-R1 & Slow-R1 1-round / 2-round polish:** check why `v4_unmod_mid_r1` went from
     `2,998f` (2 rounds) to `3,520f` (3 rounds) after gating `urgent_vuln` on `bt <= 28`,
     and explore 1-round `$D65C` Super + Doppler stun-lock for high-ammo KPDR entries.
  5. **Bank splice & gate proof:** once R52–R58 passes the R59 resource contract cleanly,
     splice into the PRKD v5 bank and include in the single 48:00 gate power-on proof.

### PRKD v5 multi-window wins, cleanup & TAS WR (`sniq_any_v1`) handoff (2026-12-11)

All PRKD v5 skills below were upgraded **in place** (no `prkd_v5.json` target edits needed; zero RAM writes; stock `snes9x` loadless replay verified; all modified files strictly `< 2,000` LOC; `compileall` PASS; full unit suite **1,479 passed, 0 failed**). Together with the Phantoon R52–R53 pass (`-2,950f`) and earlier banked v5 wins (`-2,200f`), in-tree gains total **~-10,500f to -11,500f** off audited v4 (`49:57.93` / `179,876f`), projecting well under the **48:00** (`172,800f`) gate once re-chained.

| Window / Ticket | Rooms & Skill Targets (upgraded in place) | Verified Gain | Key Result & Contract |
|---|---|---:|---|
| **W5 `V5-21`** | R158 `botwoon:play_botwoon_stocked`, R162 `halfie_climb:play_precious_room_keep_super`, R163 `draygon:play_draygon_to_precious` | **−2,336f** chained | R158 `2,524→1,563f` (`-961f`), R162 `1,023→472f` (`-551f`, 7/7 offsets, +17f vs WR), R163 `3,984→3,160f` (`-824f`, 3-spark + blue-suit fast WJ). Chained R158→R163 leaves `E107 M2 S1 PB5` (`S>=1` for R174, beats v4 `E69 M0 PB4`). States/harness: `recordings/speed_benchmarks/prkd_v5/w5_bosses/bench_w5.py`, `scratch/prkd_v5_w5_bosses/`. |
| **W6 `V5-30` / `V5-32`** | R178 `tourian/entry:play_prkd_landing_site_gunship_refill`, R172/R173/R167/R168/R170 in `maridia/prkd_return.py` | **−1,378f** chained (**−1,691f** stocked) | R178 blue-speed run under Gunship `1,601→492f` (`-1,109f`, 4/4 offsets; auto-fallback `1,548f` when `< E65/S3`), R172 `1,081→670f` (`-411f`, 4/4 offsets), R173 conditional `0xF1D3` pipe top-up (`+212f` only if `S<4` or `E<70`, `+0f` stocked), R167 `437f`/`528f`, R168 `331f` (`-23f`), R170 `537f` (`-60f`). Harness: `recordings/speed_benchmarks/prkd_v5/w6_route/verify_{chain,offsets}_w6.py`. |
| **W6 `V5-22`** | R195 `mother_brain:play_mother_brain_full_wide` (1,975 LOC) | **−1,056f** v4 / **−783f** Baby | v4 `16,098→15,042f` (**7/7 PASS**, median `15,045f`, MB2 `3,835f` is **42f faster than WR #2**); V5-24 Baby-Skip entry `15,789→15,006f` (**4/4 PASS**, 0 MB2 dmg, `E_end=289`). Fixes offset-13 Zeb1 skip timeout and `x=229` acid pit. Logs: `recordings/speed_benchmarks/prkd_v5/w6_mb/sweep_v5_final.json`. |
| **W4 `V5-25`** | R142 `varia_return:play_prkd_kraid_to_varia` → `kraid:play_prkd_kraid_quick_kill`, R139 `varia_return:play_prkd_kihunter_to_baby_kraid` | **−585f** | R142 `1,854→1,483f` (`-371f`, **1/7→7/7 PASS** `1,470–1,493f`, lag-reduced rise + 3S+1M Phase-1 kill, leaves **`S=3`** vs v4 `S=0`). R139 `623→409f` (`-214f`, **14f faster than WR #2**, 4/4 offsets, damageless). Logs/prototypes: `recordings/speed_benchmarks/prkd_v5/w4_kraid/`. |
| **W3 `V5-31` / `V5-32`** | R100 `speed_return:play_prkd_bat_cave_return_ridley_stock`, R82 `return_hijump:play_hj_shaft_to_business_fast` | **−582f** direct (**−705f** w/ joins) | R100 `1,361→850f` (`-511f`, 4/4 offsets, R101 `-11f`; shot-block descent replaces morph bombs; auto-skips to `~366f` once R58 arrives with `S>=6`). R82 `1,490→1,419f` (`-71f`, 4/4 offsets, R83 `-112f`). Logs: `recordings/speed_benchmarks/prkd_v5/w3_econ/`. |
| **Cleanup `V5-41`** | `splice/route_policy.py`, `routes/kpdr/norfair/lower_norfair_approach.py`, `policies/route_profiles/`, `recordings/speed_benchmarks/` | **−12.8 GB**, **−1,430 LOC** | `route_policy.py` `3,293→1,955 LOC` (compact `_SKILL_SPECS` table), `lower_norfair_approach.py` `1,083→991 LOC`, 28 obsolete profiles removed (6 active kept), `recordings/speed_benchmarks/` `13G→266M` (kept `prkd_v5/`, `prkd_v4/` legs/builder/sub-50 baseline, `v11_r339_fast9_clean` boot prefix, TAS routes, and all `*phantoon*` assets). |
| **TAS WR (`sniq_any_v1`)** | New package `routes/sniq_any/` (all files `<600` LOC) + `policies/route_profiles/sniq_any_v1.json` | **R000–R044 power-on PASS** | Clean snes9x KRDP route matching Sniq `#3653M` (`39,229f` power-on→Dachora, `E=251/299` exact WR match, 0 RAM writes, 0 illegal L+R): R36 Reserve Tank `+4f`, R37 Early Supers return **−1f vs TAS WR**, live R38 Stored Fall Speed (`vy=-17`) PB-floor clip, R43 Main Shaft PB bridging 16 L+R frames. Stem: `recordings/speed_benchmarks/sniq_any_v1/sniq_any_v1_r044_clean`, states in `scratch/sniq_any_v1/`. |

- **Next session priority order (PRKD v5 → sub-48:00 gate & push toward WR):**
  1. **Land ready prototypes & close remaining high-ROI rooms before full re-chain:**
     - **W4 R138 & R141** (`recordings/speed_benchmarks/prkd_v5/w4_kraid/test_r138_r141_v2.py`): R138 already prototyped at `632f` (`-183f`, pushable to `~550f`), R141 `_follow` crosses in `~95f` vs `191f` (skips 89f eye wait); sweep 4 offsets, promote into `varia_return.py` / `to_kraid.py`, and chain R138→R142.
     - **W3 R58 Attic & R122 Ridley** (`gravity_run.py`, `ridley.py`): Replace generic 10f-chunk `clear_room` in R58 with a targeted 4–6f combat routine (`S=8/10` already proved feasible -> unlocks R100 `~366f` + `~500f` at Ridley); in `ridley.py` (trim ~40 verbose lines first to stay `< 2,000` LOC) apply `chunk=12`, fix moonwalk macros 1–2 / X-drop macros 5–6, raise `chg_bonus` `5→14`, rank kills by `sim_c538_duration`, and cut post-`boss_bit` exit (`<= 4,650f` on S5, `~4,100–4,200f` on S9–10).
     - **W6 R165 Colosseum & R179 Parlor + full W6 chain check**: Run `verify_chain_w6.py` + `verify_offsets_w6.py` (`R165→R188`); re-add verified `p1+p2+c34` sub-legs in R165 (`-200..300f`) and fix R179 bomb x `<= 258` (`-90f`).
     - **Shared `unmorph` fix (`routes/controller_common.py:210`)**: Exclude running poses `9, 10` (`-118f` across R84/R97/R140) and run KPDR/V11 row evals.
     - **W5 polish**: Run fresh 7-offset sweeps on final `botwoon.py` / `draygon.py` (`bench_w5.py`); optional Wave-SBA 1-cycle Botwoon (`<= 1,420f`) and `S=6` wall-wait drop harvest so R164 enters W6 fully stocked (`+0f` at R173).
     - **Short-room factory wave**: Run `prkd_room_factory.py` on Terra's exported W5/W6 manifest (`scratch/terra/w56_export/slices/prkd_auto/manifest.json`) for R150/R160/R161/R175/R177/R187/R193, plus W4 R126/R127/R131 TAS slices.
  2. **Re-chain PRKD v5 end-to-end & prove the sub-48:00 gate:** Combine Phantoon R52–R53 (once R53 guarantees `S>=4` into R58), W3/W4/W5/W6 wins, V5-24 Baby Skip (`remove allowed_detour_rooms` for R192), and W7 Escape; run the single power-on proof + independent zero-harness vanilla ROM audit (`audit_master_tape.py`) once the banked total is cleanly under `172,800f` (expecting `~46:30–47:15`).
  3. **Continue TAS WR (`sniq_any_v1`)**: Run offset sweep (`runner sweep --rows 34 35 36 37`) and resume chaining from `scratch/sniq_any_v1/row044_leave.state` (`runner chain --start 45 --end 65`) through Dachora → Big Pink Charge → Red Tower → X-Ray Scope → Kraid Quick Kill.

### PRKD v5 board (planned 2026-12-10)

**Baseline.** PRKD v4 sub-50 runs **49:57.93**: 179,876f for rows 1–202. The stem is `speed_benchmarks/prkd_v4/prkd_v4_opus_sub50_clean`.
- The power-on proof and the independent audit passed on 2026-12-10. The endpoint is `d166334e9ede…`, with detour row R192.
- [STATUS.md](STATUS.md) records the audited v4 result.
- Handoff: `prkd_v4/prkd_v4_opus_handoff.md`. Row bank: `scratch/prkd_v4_rows_chain_ridley_finish/`, which has an entry state for every row.

**Gate (owner, 2026-12-10):** a power-on proof and an independent audit under **48:00**, which is 172,800f (−7,076f). The owner wants steady shaving, not a greedy target: no stretch goal. Prove once, at the gate, and not after each window. No video unless asked.
- At least 60 rows at or under WR #2. Today 36 rows are, for −1,933f together.
- At least 8 rows at or under the Sniq any% TAS with the same loadout. Today 4 are: R25, R28, R32 and R90.
- Short rooms lose +6,583f against WR #2 today. Bring that to +3,500f or less.

**Where the gap is.** Rows 1–202 against WR #2 e2e. WR #2 takes 146,585f, so we are +33,291f behind.

| Room length | Rows | Our frames | Behind WR | Ahead of WR | Rows at/under WR |
|---|---:|---:|---:|---:|---:|
| ≤450f | 68 | 24,361 | +2,254 | −968 | 21 |
| 451–700f | 47 | 27,290 | +4,329 | −535 | 7 |
| 701–1,500f | 68 | 66,220 | +15,882 | −362 | 6 |
| >1,500f | 19 | 62,005 | +12,759 | −68 | 2 |

Short rooms (≤700f) make up 115 rows and lose +6,583f.
- 30 of them are within 40f of WR, +672f together. This is the flip list.
- 57 are more than 40f behind, +5,911f together.
- The biggest single rows are still bosses and farms: Phantoon +1,906, Botwoon +1,444, Mother Brain +1,431, Ridley +1,279, the Landing Site refill +1,140, Big Boy +1,051, Draygon +1,006, the Hi Jump E-Tank room +1,002 and the Seaweed detour +851.

**Rule: a short-room win must not cost a boss.**
- Any change in frames re-rolls `$05E5` for every boss after it. Draygon has taken 3,501f, 3,817f and 4,414f from different entries.
- Ammo is the other way to lose. R58 Attic buys its speed with Supers, and Ridley loses about 100f for each Super spent.
- Work in RNG windows (table below). Bank all of a window's short-room wins, re-chain once through the window's boss, and count the gain there: the rooms plus the boss. Never count a gain room by room.
- Resource contract: every new leave keeps E, M, S and PB at or above the current leave. Run `prkd_room_factory.py --max-damage 0` without `--allow-ammo-spend`. The only exception is when a refill comes before the next row that spends that resource.
- Put the win in the skill, as a spec, guide, chord set or TAS-follow steps, so it re-solves from a new entry. A polished tape on its own counts only in a room without RNG enemies, and only if it passes entry offsets 0, 3, 7 and 13.
- Before each boss, keep the best few leaves of the room before it and score each one through the boss.
  - **Allowed (owner, 2026-12-10):** the build may take a line a few frames slower than that room's best when the boss gains more. It adds no idle frames, and the build prints the choice.
- After a re-chain, compare each boss to its envelope (V5-03). A result inside the envelope is RNG noise. A result outside it means: revert the window's batch, or fix the boss first.
- Ceres (W0) comes before every boss. Do its TAS work only in the final full re-chain.

**RNG windows.** Short rooms are those of 700f or less. Gaps are against WR #2.

| Window | Rows | Bosses | Window vs WR | Flip list (≤40f behind) | Short rooms >40f behind |
|---|---|---|---:|---|---|
| W7 escape | R196–R202 | none, so every frame is a gain | +673 | – | R200 Climb +96, R198 Escape 3 +83. Not short: R199 Escape 4 +436 (1,585f) |
| W6 | R164–R195 | Big Boy R191, MB R195 | +7,409 | R169 +37, R193 +37, R187 +33, R175 +27, R177 +26, R190 +3 (+163) | R179 Parlor +208, R170 Aqueduct +201, R167 Botwoon E-Tank +170, R194 Rinka +151, R189 Hopper +142, R176 Crateria Kihunter +113, R186 Metroid 2 +106, R168 +101, R171 +64, R180 +45 (+1,301) |
| W5 | R143–R163 | Botwoon R158, Draygon R163 | +5,541 | R150 +37, R145 +19, R160 +18, R144 +4, R146 +4 (+82) | R151 Maridia Tube +228, R148 Zeela +191, R155 Crab Shaft +186, R149 Warehouse Entrance +178, R161 Colosseum +120, R152 +47 (+950) |
| W4 | R123–R142 | Kraid R142 | +4,347 | R123 +26, R125 +26 (+52) | R139 Warehouse Kihunter +200, R141 Kraid Eye Door +145, R124 Plowerhouse +109, R129 +71, R140 +68, R135 +67, R134 +47, R133 +43 (+750) |
| W3 | R54–R122 | Metal Pirates R119, Ridley R122 | +11,111 | R74 +32, R88 +24, R106 +20, R61 +18, R77 +16, R114 +4 (+114) | R83 Business Center +200, R120 Plowerhouse +176, R89 Trippers +159, R105 Double Chamber +144, R55 WS Main Shaft +133, R111 LN Elevator +125, R109 Kronic +113, R92 +108, R78 +102, R54 +100, and 16 more at 41–89f (+2,395) |
| W2 | R28–R53 | Phantoon R53 | +4,366 | R47 +38, R33 +32, R42 +17, R41 +10 (+97) | R43 Caterpillar +99, R36 Main Shaft +93, R50 WS Entrance +45 (+237) |
| W1 | R12–R27 | Bomb Torizo R27 | −36 | R20 +32, R13 +28, R19 +26, R26 +24, R14 +20, R22 +1 (+131) | R23 Pit +54, R16 Elevator +45 (+99) |
| W0 Ceres | R1–R11 | Ceres Ridley R6, then every boss | −120 | R10 +33 | TAS chase against Sniq any%: R2 +3, R4 +2, R7 +4, R8 +4, R3 +14, R9 +13 |

The TAS numbers are the Sniq any% 3653M atlas visits (`tas/slices/prkd_auto/manifest.json`).
- That route collects items in its own order, so it is a fair yardstick only where the loadout matches. It does in all of Ceres; check each room elsewhere.
- Bridge its illegal L+R frames, as R24 does.

#### PRKD v5 experiment backlog — mine `sm_rev` for route-wide gains

Use the decompiled C to identify input-edge checks, state transitions, and update-order quirks; use vanilla-ROM replays to establish whether they save time on this route. These experiments feed the existing v5 tickets and 48:00 gate. They are not booked savings or an extra execution lane.

1. **First: arm-pump census.** Scan the banked route for grounded acceleration/runway windows. On the same entry, compare incumbent, no pumping, and a bounded sweep of press/release phases. Trace sampled inputs, subpixel position, base/extra speed, and the next takeoff or door. Test both open runways and short jump/door approaches before scaling up. Keep a reusable state-triggered rule with explicit no-pump guards; rank visits by net savings, not peak speed.
2. **First: shinespark magic-frame atlas.** Start with the working V5-04 R134→R135 Frog line. Map the C handlers and sweep around charge, crouch-to-store, launch, collision/crash, and first controllable frame. Compare shorter runways, storage/launch timing, and faster recovery against the best non-spark line. Record the earliest/latest tested input, required pose/velocity, failure mode, and whether the trigger transfers to other visits. Count the Frog result through R142 and do not credit V5-04's existing gain again.
3. **Door pairs that carry movement.** Compare incumbent and loadout-matched TAS at door trigger, room flip, and first settled control. Look for jumps, falls, turns, or carried speed set up before the door. Time each candidate through the successor maneuver, checking subpixels, velocity, pose, and contact instead of assuming matching coordinates mean equivalent entry.
4. **Interaction overlap.** Check which handlers still update during approach, landing, pickup, or death: pre-aim/charge, shoot a door from farther out, grab drops on the movement line, or leave before an enemy finishes dying. Find repeated handlers first; replay one positive and one negative case before expanding a rule across rooms.
5. **Delete resource stops.** At R172 Mt. Everest → Red Fish, improve the farm fallback for low-energy arrivals and compare cheaper movement lines on the current direct route. Trace the resources from R163 Draygon through the R174 Super gate and R178 ship refill. Apply the same accounting to R178→R181 and V5-31.
6. **Discover unnamed TAS tricks.** Scan aligned Sniq inputs for short motifs preceding speed/pose/contact changes the incumbent misses. Align by game state, not absolute frame. Remove, shift, or shorten the decisive input at matched loadout, then test on natural PRKD arrivals and record tolerances or why it fails to transfer.
7. **RNG branches (Codex scouting).** Rank non-boss paths, attacks, collisions, and drops by the net payoff of a fast line with a reliable fallback. Use only cues available before committing; separate live cue-gated branches from offline candidate selection, timer/entry-motion confounds, and downstream boss seed sensitivity. Report incidence only over the tested legal arrivals, not as a universal probability. Try paired pilots on an enemy-path visit and a farm. No deliberate idle in the production strategy.

**Shared experiment record.** Use the v4 sub-50 row bank and the latest verified candidate where a visit changed; start with `scripts/tools/prkd_room_factory.py`, `scripts/tools/prkd_room_compare.py`, `routes/skills/tas_follow.py`, and `routes/skills/shinespark_plans.py` before inventing more tooling. For each candidate log row/incoming door, baseline tape and controller, C handler/state cue, legal input variant, tested arrivals, settled-exit and next-join frames, E/M/S/PB, fallback, and any first broken join. Keep raw traces and unsuccessful probes in scratch. A saved-state replay is local evidence only: promote reusable triggers after varied legal arrivals, respect the resource contract, count each winner once through its RNG window, and use the existing power-on proof plus independent audit at the 48:00 gate.

#### Survey and handoff checkpoint (2026-12-10)

Terra survey output is under `custom_integrations/SuperMetroid-Snes/scratch/terra/`.
Use the reports there to reproduce candidates from their incoming state before
editing a shared skill or re-chaining its window.

| Work | Evidence and next check |
|---|---|
| Arm-pump census | Terra found **681 grounded run windows** of at least six frames across the 202-row v4 bank and matched the banked inputs to the audited master prefix. In fixed-suffix pilots, R4 took 267f with the incumbent or its matching pump phase, 268f with the other phase, and missed the door with pumping removed. R179 (680f) and R198 (625f) missed the fixed suffix when pumps were added. Next, search the takeoff or door join from live pose and subpixels for R179 and R198. Keep the incumbent when the live cue or exit contract fails. Artifacts in `scratch/terra/arm_pump/`. |
| Shinespark atlas | The V5-04 bank carries blue speed R134→R135. On its natural R134 entry, a Down press stored charge at local f78–90 and failed at f70–77. Jumps 1–3f after store failed to launch; 4, 6 and 10f launched vertically. For f78/+4, the ceiling crash cost 2 E and the first observed directional response was +110f. Next, sweep horizontal launch on the natural chain, compare to the banked blue run, and require a gain through R142. Artifacts in `scratch/terra/spark/`. |
| Door pairs | R123 already carries a rightward run through the door in the v4 sub-50 bank. Trigger/flip/settle are f431/480/601. Six variants holding Right through the join leave R124 at 479f with one 5 E hit. The TAS control sample differs in x subpixel and base speed despite matching pose and run momentum. Next, recover the native TAS boundary and inventory, then test its opening maneuver through the R125 join on the natural arrival. Artifacts in `scratch/terra/door_pairs/`. |
| R133 TAS, W4 | The live skill clears R133 in **285/282/278/276f** at offsets 0/3/7/13 with E131/M10/S2/PB1. The fixed 285f tape misses the door at 3/7/13. At natural entry R133–R135 save 41f; R136 gives back 29f. The copied-profile chain replays bit-exact through R142 in **6,710f vs 6,723f**, but first misses the resource floor at R138 (M10 vs M12). Kraid leaves E170/M12/S2/PB5 vs E220/M14/S1/PB5 in v5. Candidate only. Repair the R138 Missile deficit and Kraid exit energy before another W4 re-chain. Artifacts in `scratch/terra/r133/`. |
| W6 factory → W6b | W6 tried 16 rows. Ten lacked a frame slice and the other six produced zero winning tapes. W6b and the triage resume never launched because the old waiter matched its own process. This session exported 29 slices in a copied tree plus seven targeted slices. New references cover R175/R177/R187/R190/R193 in W6 and R150/R160/R161 in W5. R167/R168/R169/R170/R171 lack a directed TAS match. At widths 96 and 180, R190 ran 266/266/278f and 265/266/278f at offsets 0/3/7 against 277f banked. Both stopped at offset 7 and recorded zero wins. Run R175/R177/R187/R193, then the newly covered W5 rows with `scratch/terra/w56_export/slices/prkd_auto/manifest.json` and the v4 bank. |
| Ember triage and guides | Triage is a lead list for 52 rows. Confirm each proposed wait has no door, pickup, or enemy dependency before shortening it. The guide survey flagged 0 of 107 captured first searches and left 21 race-first timeouts. Its best goal-only leads are R189c (−83f), R57b (−40f) and R82c (−26f). Check settled exits and E/M/S/PB at offsets 0/3/7/13 before re-chaining. |
| Unmorph guard | In-memory exclusion of running poses 9/10 saved 38f at R84, 28f at R97 and 52f at R140. Six other rows were unchanged. Test the shared fix separately from R133, with KPDR and V11 row evals, then count each result through its own boss. |
| W7 escape | Review the existing candidate code and start the probe at R198 to give R199 its rising-spin entry. Stop at the first failed join. The bank's falling R199 entry stalled the TAS follow. See [W7 handoff](tasks/W7_ESCAPE_HANDOFF.md). |
| Interaction overlap | Spot checks reproduced Ember's stands at R76 glass (191f), R141 eye door (89f) and R170 Aqueduct (59f). Three R76 roll or wait-deletion variants settle in 301–306f but leave the glass intact, blocking the R151 climb. The existing `fast_select_weapon` preserves glass and E62/M9/S0/PB1 across offsets 0/3/7/13 in a probe. At natural entry R76 takes 448f against 491f. The banked successors validate through R82 with a 44f gain, and R83 is the first broken join. Resume with the live skill from `scratch/terra/r76/v4_row_083_entry.state` and count through Ridley R122. Probe R141's shot approach or R170's moving shots separately. |
| Resource stops | The current R172 bank already skips the farm. It enters at E54, spends 23 E on the diagonal spark and makes it through the R174 Super gate to R178 at E31. Deleting one R172 shot saved 1f to Red Fish and broke the R173 join, where Samus died in the recorded suffix. Next, search a cheaper R172 line and replay through R178. Keep the farm as a fallback below its threshold. Artifacts in `scratch/terra/resource_stops/`. |
| Zeni VOD path tracer | `python -m super_metroid.review.vod_trace` (`vod_model.py` + `vod_trace.py`; docs in [VIDEO_REVIEW.md](VIDEO_REVIEW.md#vod-path-tracer--posebutton-classifier-prkd-wr)) finds **113/202** PRKD rooms >10% slower than ShinyZeni WR (`+31,889f` / 99.6% of gap), runs GPU `SamusLocatorNet` (2.5 px med val) + `PoseButtonNet`, auto-calibrates input-display lag (`dbDYK6db_uo`: `0f`, `NmMx9s-77Qo`: `-2f`), traces room paths on emulator mosaics, and exports `beam_guide_xy` + comparison plots under `recordings/review/vod_traces/`. **Focused ROM A/B results:** `R139` Warehouse Kihunter cut `623f -> 436f` (`-187f`, `E130` zero dmg, `ours_guide`; `straight` missed; `zeni_guide` cleared `541f` / `459f` off3 / `472f` off7, **4/4 offsets PASS**); `R162` Precious Room `zeni_guide` cleared `1,023f -> 499f` (`-524f`, beating both `straight` & `ours_guide` at `546f` in 2.3× less search time, pending 1-frame `Y`/`SE` Super-preservation prefix); `R100` Bat Cave revealed as hidden farm (`+38E/+16M/+3S/+1PB`); `R165` Colosseum traced Zeni's upper shinespark (`334f` vs `1,128f`). **Next:** (1) add a 1-frame `Y` item-cancel prefix to lock in `R162` (`-524f`) with `S4` intact and test `R139`/`R162` through their W4/W5 bosses; (2) wire `R165` (`R164->R165` speed carry), `R051` WS Main Shaft, and `R154/R172` Mt. Everest traced guides into `play_climb` / `shinespark_plans.py`; (3) retrain `PoseButtonNet` with the balanced multi-task checkpoint score + 3–5 offset-calibrated Zeni VODs for human Dash/arm-pump button priors; (4) run `zeni_ocr` across 10–20 online Zeni VODs to map per-room variance (deterministic vs RNG) and trace only the best-of-N clips + backup strats per focus room. |
| Other surveys | The TAS-motif and cue-gated RNG pilots are queued behind these first candidates. |

See the [Ember handoff](tasks/EMBER_HANDOFF.md) for the original probes. The five
search-env ROM tests passed. V5-01 still needs the named KPDR row evals.

**V5-03 boss offset results.** PRKD v4 row bank, idle test offsets
0/1/2/3/5/7/13, timed skill frames after the perturbation. The ranges below
use passing offsets only. A perturbation can change motion and timers along
with RNG. Kraid, Metal Pirates and Mother Brain need fallback coverage
for failed arrivals.

| Row | Boss | Banked f | Min | Median | Max | Passes |
|---|---|---:|---:|---:|---:|---:|
| R6 | Ceres Ridley | 1,784 | 1,771 | 1,781 | 1,784 | 7/7 |
| R27 | Bomb Torizo | 2,279 | 2,279 | 2,395 | 2,405 | 7/7 |
| R53 | Phantoon | 5,758 | 5,758 | 6,056 | 7,480 | 7/7 |
| R119 | Metal Pirates | 913 | 901 | 910 | 913 | 6/7 |
| R122 | Ridley | 5,143 | 5,130 | 5,140 | 5,143 | 7/7 |
| R142 | Kraid | 1,854 | 1,854 | 1,854 | 1,854 | 1/7 |
| R158 | Botwoon | 2,524 | 2,511 | 2,521 | 2,524 | 7/7 |
| R163 | Draygon | 3,984 | 3,911 | 3,979 | 3,984 | 7/7 |
| R191 | Big Boy | 2,578 | 2,573 | 2,579 | 2,585 | 7/7 |
| R195 | Mother Brain | 16,098 | 15,467 | 15,904 | 16,098 | 6/7 |

R119 offset 1 timed out with a live pirate. R142 offsets 1/2/3/5/7/13
all left Kraid alive. R195 offset 13 timed out at the first Zebetite skip.
The raw JSON and logs are in `scratch/ember/v5_03_envelopes/`.

**Tickets.** Agent time goes to bosses and route rows. The factory works the short rooms on the machine alongside, with at most two lanes at once.

| ID | Ticket | Expected | Done when |
|---|---|---:|---|
| V5-01 | v4 is recorded in STATUS at 49:57.93. Finish the owed ROM evals for `beam.py`, `fastcore`, `ceres/searched.py`, `early_spine.py`, the KPDR Draygon guard and Tourian thresholds, and the Metal Pirates beam-fight path | 0f | committed, evals logged |
| V5-02 | **Done 2026-12-10.** `PRKD_V4_ROOM_COMPARE.{md,csv}` has version labels and TAS/window columns. Use the v4 bank explicitly with factory `--entry-dir` | 0f | compare in `docs/routes/` |
| V5-03 | **Done 2026-12-10.** Boss envelopes from the v4 bank at offsets 0/1/2/3/5/7/13. See the table above for timings and failed arrivals | 0f | min/median/max per boss written here |
| V5-04 | **Done 2026-12-10, −155f through Kraid (see below).** Frog Speedway R134 (419f, WR 372, TAS 367) and Frog Savestation R135 (281f, WR 214, TAS 209). The candidate shoots the Speedway door early and carries blue speed into the save-pod hop | −110f | R134+R135 ≤ WR, net through R142 |
| V5-10 | W7 escape, R196–R202. No boss follows, so every frame saved is a gain. R199's east shaft needs a line | −300…−500f | rows re-chained to the credits |
| V5-11 | Flip list, one window at a time from W6 upward: 30 rows within 40f of WR (+672f) | −500f, +20 rows ≤WR | ≥20 rows flipped after re-chain |
| V5-12 | Short rooms more than 40f behind: 57 rows, +5,911f. First sort each into movement, a door or ammo wait, or a damage-free detour | −2,000…−3,000f | each window re-chained through its boss with a net gain |
| V5-13 | TAS chase on rows already ahead of WR: Ceres R2, R3, R4, R7, R8 and R9 in the final re-chain, plus R15, R31, R182 and escape R196–R197 | −30…−80f, +4 rows ≤TAS | ≥8 rows at or under TAS with the same loadout |
| V5-20 | Phantoon R53: 5,758f, WR 3,852f. Use a lab and steering, as for Ridley. Ammo limits it (M9 S1), and a Super that hits during the swoop starts a rage (`lanes/opus_l3_phantoon_pass1.patch`) | −1,000f | ≤4,750f from the real entry |
| V5-21 | Botwoon R158 (2,524f, WR 1,080f) and Draygon R163 (3,984f, WR 2,978f) as a pair, because Botwoon's ammo decides Draygon | −1,200f | R158+R163 ≤5,300f |
| V5-22 | Mother Brain R195: 16,098f, WR 14,667f. Deal with the MB1 Rinka at f639, the entry acid (+93f) and kill to exit (+213f) | −500f | ≤15,600f |
| V5-23 | Ridley R122: 5,143f, WR 3,864f. Work after the kill: rank the death grabs, time the hop to the grab, and start climbing during `C5DA` | −400f | ≤4,750f, and R123 still needs no farm |
| V5-24 | [Big Boy and Seaweed](#v5-24-big-boy-and-seaweed) cleared without the drain or Recharge. Local gain of 1,713f through R194 | −1,200f | Recheck R195 and prove the run with no detour |
| V5-25 | Kraid R142: 1,854f, WR 1,395f | −250f | ≤1,600f |
| V5-30 | Landing Site refill R178: 1,601f, WR 461f. R181 needs the Supers it refills, so find them on the way or arrive with them | −800f | R178 ≤800f and R181 still opens |
| V5-31 | Super economy across R58, R100 and R122. R58 spends 9 Supers, the R100 farm refills to only S3, and Ridley gains about 100f per extra Super. Study it jointly with V5-23 | −300…−600f | net gain measured through R122 |
| V5-32 | Route rows: R82 Hi Jump E-Tank +1,002, R100 Bat Cave +814, R165 Colosseum +798, R127 Red Kihunter +639, R110 Lava Dive +609, Everest R172 +609 and R154 +541 | −1,500f | each re-chained |
| V5-33 | Factory wave on mid-length rows (701–1,500f): 68 rows, +15,882f, same contract as V5-12 | −1,000…−2,000f | re-chained window by window |
| V5-40 | v5 build. Copy `prkd_v4.json` to `prkd_v5.json` and promote the winners. Run the full re-chain with Ceres last, then the proof and audit at the gate | – | 48:00 gate passed |
| V5-41 | Hygiene: `ridley.py` is 2,002 LOC, `mother_brain.py` 1,990 and `route_policy.py` 3,293. Turn the registry into a table. **2026-12-10:** ridley.py at 1,989 (dead `play_prkd_ridley` alias and banners cut). `lower_norfair_approach.py` (1,083) fails `test_new_controller_modules_stay_under_1000_loc`; every function has a registry or profile user, so it needs a real split or merge, not trimming | 0f | every file under 2,000 LOC |

The tickets add up to about −12,000f on paper: bosses −4,500, route −2,700, short rooms −3,300, mid-length rows −1,500. Lane claims have shrunk at re-chain before (v3), so the gate is 48:00.

**Order:**
1. V5-02, V5-03 and V5-04 are complete. Finish V5-01's named row evals. The v4 STATUS row and commit are already in place.
2. Then two lanes:
   - The factory takes the short rooms: V5-10 first, then V5-11 and V5-12 one window at a time from W6 upward.
   - The agent takes one boss or route row at a time: V5-20, V5-21, V5-24, V5-30, and so on.
3. When a window's short rooms and its boss are both done, re-chain the window and record its net gain here.
4. Last: V5-13 for Ceres, then the full re-chain. Run the proof once the banked total is under 172,800f.

**V5-04 Frog rooms, done (2026-12-10).** R134 and R135 now follow the Sniq any% 3653M movie (`tas_rooms.play_frog_speedway_tas`, `play_frog_save_tas`; slices in `tas/slices/frog_any_3653M/`). Both legs drop the movie's Select presses and cut any node that spends a Missile or a Super (`TasLeg.keep_ammo`). The profile is `prkd_v5.json`.
- **Speedway, what changed:** the old run reached full blue speed, then hit the shut west door at x 37, stopped, shot it at f252, and entered the save room at speed 0. The movie fires its beam early in the run, so the door is already open. Samus keeps blue speed (vx 7) through the door, hops the save pod, and crosses the save room in the air. The WR VOD shows the same line.
- **W4 re-chain from the banked R134 entry** (`prkd_v5/build_v5_w4_frog.log`, bank `scratch/prkd_v5_rows/`): R134–R142 take **6,514f against 6,669f, −155f through Kraid**.
  - R134: 377f (−42; WR #2 +5, TAS +10).
  - R135: 198f (−83; **WR #2 −16, TAS −11**).
  - R136 Business Center: +15f. The old buttons fail from the blue entry, and the live search found 996f.
  - R137–R141: +3f.
  - Kraid: 1,806f (−48). That is RNG from the new entry, not skill.
- **Leave after Kraid (R143):** E215 M18 S1 PB3, against E210 M14 S0 PB5. PB is 2 lower, but v4 spends only 2 PBs before the R178 refill (around R158 and at R177).
- **Reuse:** entry offsets 0/3/7/13 give R134 377/386/384/384f and R135 198/200/200/201f. Every offset enters the save room blue, and no ammo is spent.
- **Fallback:** `business_frog.play_frog_save_return` timed out from a blue entry, stuck in the save-pod recess at (69,171). Its hop window now starts at x 56. From the blue entry it clears in 224f; from the old walking entry it still takes 281f. It is shared with KPDR, so a KPDR ROM eval is owed (V5-01).
- **Next in W4:** R136 Business Center (996f, WR 901). The WR wall-jumps the shaft and uses a Super for an energy drop. R133 Upper Norfair Farming (314f, WR 271, TAS 259; slice `frog_any_3653M/AF72.json`): the movie enters the Speedway already moving (vx 2).

**V5-12 W4 R136 Business Center, done (2026-12-10): 891f, WR #2 −10f, −105f through Kraid.**
- **What was wrong:** the row ran `business_super_to_warehouse_search`, a V11 skill whose guide starts at (40, 907). The Frog door delivers Samus running at (212, 1419), pose 0x0A, and `unmorph` reads poses 9/10 as a crouch: 26f of Up, A and idle before the search. The beam then climbed the shaft in ~325f.
- **New skill** `business_climb.play_business_frog_to_warehouse_climb`: no unmorph unless morphed; a guide traced from our own climb; the climbing beam (`miss_cost` 40, `footing_quota` 0.25, `max_drop` 96); and `beam.play_beam_best`, best of three wide-tube specs. One spec swung 255–400f to the pad across entries a few frames apart. The elevator ride after the pad is fixed (~670f with the transition).
- **Entry offsets 0/3/7/13:** 891, 930, 930, 919f, all with no damage and no ammo spent.
- **Re-chain** (`prkd_v5/build_v5_w4_r136.log`, bank `scratch/prkd_v5_rows`, old rows in `prev_frog/`): R136–R142 take 5,834f against 5,939f. R138 −2, R140 −2, Kraid +4 (RNG). Kraid leave E220 M14 S1 PB5 against E215 M18 S1 PB3: Missiles are back at the proven v4 level (M14), PBs +2.
- **WR line, for later:** the VOD buttons (leg 135) show the WR on the pad at about f190 against our f219: a left-wall climb after shooting an enemy for two energy drops. A raw replay from our entry loses it within 30f.
- **Open:** `unmorph` also fires on running entries elsewhere. The bank shows its Up×8, A×8, idle×10 signature in R72, R74, R80, R84, R97, R109, R113, R140 and R170. `probes/unmorph_fix.py` measures each row with running poses excluded; the shared fix waits on those numbers and a KPDR eval. First numbers: R84 440→402f, R140 440→388f. Handoff for Codex (ember review, open probes): `docs/tasks/EMBER_HANDOFF.md`.

#### V5-24 Big Boy and Seaweed

**Room candidate, 2026-12-11.** From the 49:28.35 bank's actual R190 leave,
the stock snes9x replay saves **1,713f (28.55s)** to the Mother Brain entrance.
The R191 and R192 leaves matched the two-row build exactly with RAM writes
blocked. Samus kept E369 throughout and never entered Recharge (`$DD2E`).

| Row | Banked frames | Trial frames | Saved | Trial leave |
|---|---:|---:|---:|---|
| R191 Big Boy | 2,605 | 1,723 | 882 | Seaweed, E369 M20 S9 PB5 |
| R192 Seaweed | 1,145 | 314 | 831 | Eye Door, E369 M20 S8 PB5 |
| R193 Eye Door | 618 | 618 | 0 | Rinka Shaft, E369 M20 S7 PB5 |
| R194 Rinka Shaft | 445 | 445 | 0 | Mother Brain, E369 M20 S6 PB5 |

- **What can be skipped.** In `sm_rev/src/enemy_shitroid.c`, `Shitroid_Func_4`
  locks the camera at x512. The Sidehopper meal must finish. `Func_12` unlocks
  movement and `Func_13` starts pursuit when Samus crosses x512. The skip
  avoids the grab, drain and recovery. The [room guide](https://wiki.supermetroid.run/Big_Boy_Room#Slowdown)
  explains why the fade matters. An early trial reached the door at E369 but
  settled at E341 with a persistent speed penalty. Require unchanged energy,
  `$0A66=0`, game state 8 and room to move west in Seaweed.
- **How to repeat it.** `routes/kpdr/tourian/searched.py:play_big_boy_skip`
  tries moving approaches from the live snapshot. The Baby's animation phase
  at wake determines its final shake on the Hopper. Choose a wake with
  `$0FA4 % 4` equal to 0 or 3 and confirm the Baby at x727. During the forced
  lock, cross the corpse and turn off the step at x571 to start from x568.
  Run when `$0FA8=F138` and `$0FB2=19` (decimal). Jump at x444, shoot the
  vines on the descents and turn back to draw the Baby into wide loops.
  Time the last hops on gameplay ticks (`$05B6`). Morph as the hatch triggers.
  Reject the trial if the Baby attaches during fadeout. No entry padding.
- **Reuse.** The fast core passed 384/384 R191 trials, offsets 0–63 on each
  of two PRKD v1 entries and one each from v2, v3, v4 and v5. V5 took
  1,701–1,734f excluding the test offset. A separate offset sweep before
  R190 produced 58 settled entries and all 58 cleared. The old Dust Torizo
  inputs stayed in R190 at offsets 1–6. The ROM tests in
  `tests/test_tourian_searched.py` cover three arrivals on stock snes9x.
- **R195 entry.** `scratch/prkd_v5_baby/checked/v4_row_195_entry.state`.
  R193–R194 used the banked buttons unchanged. Mother Brain gets the same
  position, pose and ammo, but E369 vs E399 and RNG `$852A` vs `$A0EF`.
  Keep R192's energy check
  for other arrivals. The trial profile removes the R192 detour allowance.
  It and the local logs (`build.log`, `verify.log`, `verified64.log`,
  `from190settle.log`) live under `recordings/speed_benchmarks/prkd_v5/baby/`.
  The active profile still uses the drain. No full build or audit yet.
- **R195–R202 saved-state re-chain (2026-12-11).** From that entry, the
  guarded snes9x builder solved and replayed Mother Brain in **15,789f**
  (bank 15,491f); pre-Rainbow energy was 333. It continued to ship launch:
  R196–R202 took 282/258/454/1,590/583/724/941f. The suffix totaled
  **20,621f**, versus 19,798f in `scratch/prkd_v5_escape_finish/` (+823f).
  Together with R191–R194, the net gain is **890f (14.83s)**; the implied
  time against 49:28.35 is 49:13.52, not a power-on result. The new rows and
  entry states are in `scratch/prkd_v5_baby/mb_suffix/`. R198 reused banked
  buttons; the other rows were solved and their buttons replayed. No full
  build or independent audit was run. Next: improve the shifted escape joins,
  especially R199 (+394f), and incorporate this chain into the v5 re-chain;
  retain the sub-48:00 gate for the power-on proof and audit.

**PRKD v5 Brinstar first pass (2026-12-11).** R38–R39 replay bit-exact
from the banked Dachora leave in **3,006f**, down 183f from 3,189f.
The inputs use zero RAM writes and leave E44/M7/S3/PB0 at Noob Bridge.

- **R38 Big Pink, 2,056f (−121f).** The TAS-guided east descent lands
  upright for the west sprint. Keep the lower Missile pack and Charge Beam.
  The pickup takes capacity to 10 and both message boxes take 399f each.
  Charge is collected at f1100. Use quick weapon selection for the same
  one-Super exit. The 3653M reference takes 1,365f from settled entry
  to settled exit and skips this pack. Excluding its message from the
  PRKD split leaves 1,657f, with the pack movement still included.
- **R39 Green Hill Zone, 950f (−62f).** The beam opens the blue gate at
  f577. Run off the first vault instead of backing up for another.
  The exit search carries pose 25 and the TAS's exact horizontal speed
  of 3.375 px/frame and vertical speed of 2.078125 px/frame into settled
  Noob Bridge. The 3653M settled split is 662f. Further savings are in
  the upper descent and in reaching the gate with less damage.
  Entry offsets 0/3/7/13 all clear with the spin exit and save
  62/54/72/69f over the old controller at the same offset. Both
  controllers leave E44/E44/E4/E24 across those arrivals.
- **Replay evidence:** `recordings/speed_benchmarks/prkd_v5/eval_first_brinstar_contracts.log`.
  The legs run in `prkd_v5.json` alongside the banked Frog rooms and
  Business Center climb.
- **Phantoon window:** The first re-chain is 182f faster through R52, then
  takes 7,198f at R53 (+1,440f), leaving E199/M15/S4/PB4. The faster
  candidate removes one idle frame during R51's unmorph and settles from
  the R52 door at the first controlled frame. The banked 5,758f fight
  then replays on the natural arrival, bringing the window to −184f.
  Its death drops leave E138/M9/S2/PB5 against v4's E78/M9/S5/PB5.
  The lower Super stock clears the Attic after the West Super pickup.
  Re-chain the rest of the route before banking the faster candidate.
- **R91 join:** The faster Ice Gate arrival missed the ledge Super
  with the old combined search. The v5 skill ends its first search
  on the ledge with the Super, then crosses to Cathedral Entrance in
  283f total. The natural arrival leaves E299/M8/S1/PB0 and clears
  the next two rooms.
- **Audited later-window pass:** `speed_benchmarks/prkd_v5/prkd_v5_w4_escape_first_clean`
  runs 178,604f (49:36.73), 1,272f faster than v4. It carries R134–R136
  and the tested R198 rising-spin splice with the searched R199–R202
  continuation. Both power-on proof and independent ROM audit passed
  through credits. This tape uses the v4 Brinstar prefix. The new
  Brinstar lines are in the separate re-chain above.
  The complete any% escape trial runs R198–R202 in 4,116f from the
  original v4 entry. Its R199 inputs miss the exit when replayed from
  the re-chained W4 arrival. Keep the verified continuation above
  until the live any% R199 search clears that arrival.

**PRKD v5 Amphitheatre and Red Kihunter Shaft, 2026-12-11.** The room skills now search the
Amphitheatre upper climb and east ramp as one line, start the shaft search above the first
Kihunter's swoop, and search the two lower turns together with enemy positions, health and AI in
the beam key. The lower search crosses the spire while carrying momentum. In the tunnel a single
Power Bomb at the east end opens both the bomb block and the yellow hatch while Samus is rolling.

| Entry | R116 settled frames | R117 settled frames | R118 leave |
| --- | ---: | ---: | --- |
| Audited v4 bank at R116 | 1,225 | 1,638 | Cleared in 1,376f |
| v4 predecessor, re-chained through both controllers | 1,088 | 1,422 | Cleared in 1,496f at E49, 1 Super |
| v4 predecessor with a five-frame entry test offset | 1,117 | 1,526 | Cleared in 1,496f at E49, 1 Super |
| Earlier v5 re-chain with one PB at R116 | 1,096 | 1,491 | R117 leaves E49, 2 Supers, 0 PB |

The natural v4 chain saves 353f across R116–R117 and 233f through Wasteland. The guarded ROM
replay matched each settled state from its generated button stream. The trial logs are
`amphi-joined.log`, `spire-v4.log`, `spire-offset5.log`, and `spire-v5.log` under
`recordings/speed_benchmarks/prkd_v5/lower_norfair/`.

- ShinyZeni #91 at 21:19–21:31 drops to the bottom and climbs the platforms with dash-jumps.
  The last jump links the west turn to the east ramp. At 21:34–21:50 Zeni crouch-stores with
  carried speed, sparks into the west wall, collects the resulting Kihunter drop, and lays two
  Power Bombs. The local overlay uses **B for jump, A for dash, Y to shoot, X to select**. The
  ROM harness uses **A for jump, B for dash, X to shoot, Select to select**.
  [ShinyZeni #91 Amphitheatre and shaft](https://www.youtube.com/watch?v=dbDYK6db_uo&t=1279s)
- The Sniq chain uses a **shinespark suit from the Worst Room spikes**. The trace shows the
  spike hit at control frame 25, immediate unmorph, and A+X at the end of knockback.
  The vertical spark clears the bomb ceiling and the retained charge enters Amphitheatre.
  The TAS author's notes confirm the spark suit and a separate charge for the shaft.
  [Sniq's submission notes](https://tasvideos.org/Forum/Topics/18579?CurrentPage=3&Highlight=443740)
- For the charge route, a 699f guarded R113 probe reached Pillar Room at speed level 4, E166,
  and 3 PB from the natural v4 entry. Shooting from the low floor early gives the hatch time to open before
  the blue run reaches it. Carrying that speed through the pillar corners and storing it for
  R115 is still open. The local probes and logs are in `recordings/speed_benchmarks/prkd_v5/lower_norfair/`.
  The generated states are under `custom_integrations/SuperMetroid-Snes/scratch/prkd_v5_lower_norfair_probes/`.
- The re-chained v5 prefix arrives at R116 with one Power Bomb. R117 can open the hatch with it,
  and the Wasteland floor in R118 needs another. Carrying a charge to R115 could save its ceiling
  bomb and close that stock deficit. Re-evaluate from the real R113 leave before promoting a
  charged route.

**Earlier PRKD v5 Lower Norfair spark-chain experiments, R113–R117 (2026-12-11).** The baseline rows R116 Amphitheatre
1,225f and R117 Red Kihunter Shaft 1,638f against ShinyZeni 733/725f and 962/958f (Sniq low% 3273M: 498f and
1,065f). The first re-chained v5 build also dies in R117 (E49 arrival, `prkd_red_kihunter_zig3` finds no goal;
`recordings/review/prkd_v5_desync_r115_r117.mp4` shows v4's R117 inputs ending in Game Over from that arrival).
- **What the movie does.** Sniq low% 3273M (`recordings/tas_oracle/sniq_low_3273M_charge/series.jsonl`) carries
  Speed Booster from B3A5 into B457 and uses stored sparks farther along: it enters Pillar Room
  running at speed level 3–4, fires a vertical spark ~33f into Worst Room (y 1368 → 899), and enters Amphitheatre
  with the spike-suit charge, sparking diagonally from (318,782) to (699,194) at f100 and walking to the east door.
  Zeni's Red Kihunter kill is also a spark (echo shine spark). Our rows each start from a standing entry.
- **Slices and legs (new, uncommitted).** `tas/slices/norfair_low_3273M/{B3A5,B457,B4AD,B4E5,B585}.json` from the
  3273M series; `tas_rooms.FAST_PILLARS / PILLAR_ROOM / WORST_ROOM / AMPHITHEATRE / RED_KIHUNTER` (fallback is the old
  controller); probe `scripts/probe/amph_tas.py ROOM ENTRY_STATE` chains them from a banked entry.
- **First result: every leg stalls at its first spark.** From the proven v4 entries: B3A5 stalls at trace step
  40/186, B457 at 76/395 (the movie enters at speed 3), B4AD at 34/340 (spark at f33), B4E5 at 98/238 (spark at f100).
  The follow cannot make a charge the entry does not carry. `prkd_v5.json` R116 stays on `play_prkd_amphitheatre`
  (the TAS leg only costs a 150s search and falls back).
- **Session 2 findings (2026-12-11, uncommitted).**
  - **B3A5 slice was bad.** It was cut with `--after 58000` (room entry is 57818), so it began at x123 and the follow stalled at
    frame 0. Re-exported with `--after 57800` (`tas/slices/norfair_low_3273M/B3A5.json`, control_frame 57941). The other four
    slices start at the door. B3A5 now follows to 78/224 from the v4 R113 entry, then stalls at the movie's Power Bomb wait.
    R113 is not in the ask; our R113 already lays a PB too.
  - **R117 Red Kihunter is nearly followable.** From the real v4 R117 entry (`prkd_v4_rows_chain_ridley_finish/v4_row_117_entry.state`,
    E49, running sc2) the follow tracks the movie to **745/751** (the final fall into Wasteland) with this recipe:
    `STEPS="F299,C345,P560,F" PICKUPS="400:09D2:3" SLICE=norfair_low_3273M` through
    `recordings/speed_benchmarks/prkd_v4/probes/tas_follow_room.py ENTRY B585 B5D5 TAG 1400 300 2` (run from repo root,
    `PYTHONPATH=` that probes dir). Three things were needed:
    1. **Frame-by-frame step `C345`** (chunk 1, `TRACK_CHORDS`) over the shoulder-alternation run at trace 316-331 (x84-126, y764):
       the default chunk 2 stalls at 332. Token `C` is new in the probe.
    2. **A Replay from 299 loses the movie**; do not use it there.
    3. **Item selection is invisible to the follow.** The movie presses Select 3x at trace 392-399 to reach Power Bombs (we enter on
       item 0) and lays a PB at trace 430 (x66 y969, falling in ball) that opens the bomb blocks at the west end of the tunnel.
       The follow only scores motion, so without help the nodes never select and the blocks stay solid (stall at 558, ball on top at y1144).
       `pickups=((400, 0x09D2, 3),)` forces item index >= 3 from trace 400 on. Token `P` applies PICKUPS (`;`-separated now).
    **`tas_rooms.RED_KIHUNTER` has `keep_ammo=True`, which drops the movie's Select presses (`without_select`). Remove it, or it
    can never open the hatch.** Add the 09D2 guard to its `Follow` steps.
  - **Open at 745/751.** With the guard also on the last step (`P560,P`) it gets worse (stalls 700): after trace ~567 the movie
    presses Select again and lays a second PB at trace 612 (x361 y1162, rolling ball, pad 0x140). The final hatch is
    at y1232. To diagnose the old follow, rerun `STEPS="F299,C345,P560,F"` with
    `TAS_DEBUG=1` and look at the best node's x/y/pose at the stall (near x600 y1170-1240, where the movie falls through).
    A frame-by-frame `C` step over 560-640 may fix the Select/bomb timing. Then wire the steps into `tas_rooms.leg_steps`
    (TasLeg needs per-step options: C steps, pickups on the P steps) and gate on a KPDR eval. Movie room is 1,085f vs our 1,638f.
  - **Why R116 and R115 do not follow yet.** The movie does not carry one run; it builds charges. Pillar Room it never sparks:
    it runs blue through the first half, then re-charges (x797-951, sc 1-4), crouch-stores, and leaves with a stored spark. In Worst
    Room that stored spark fires after a 30-energy hit: vertical spark y1368 to 899 (pose 200 windup 60f, then 204), idle 70f
    crash, wall-jumps 899 to 333, then a run to the east door. Amphitheatre: it drops with no input from (39,387) down to
    (318,782), then arms the spark in mid-air with A+R (pad 0x90) and flies diagonally to (699,194) in ~40f (energy 69 to 29).
    So R116's spark needs a charge stored through the Worst Room door, and R115's spark needs one stored through the Pillar
    Room door. Ours: R114 already sparks across Pillar Room (E166 to 99, 410f incl. ~100f of crash recovery and door) and
    enters Worst Room with nothing stored (timer 0, E99). Worst Room is then 1,060f of PB-ceiling plus wall jumps.
    Gap, ours vs movie vs ShinyZeni (rows R113-R117): 725/506/367, 410/596/215, 1060/623/647, 1225/499/725, 1638/1085/958.
    Ctrl-to-ctrl vs door-to-door bookkeeping differs; compare sums. Energy is the budget: sparks cost ~35-40 each and R118
    expects E49 (the movie picks up a drop after the Amphitheatre spark).
  - **Charge route for R115/R116.** Carry a conventional charge from Pillar Room to the spike setup in Worst Room. Its
    vertical spark opens the ceiling, and the spark suit retains the second activation through the Amphitheatre door.
    The short run at the top of Worst Room carries the exit's horizontal momentum. The trace shows speed level 0
    throughout that run. The short-charge machinery lives in `routes/skills/shinespark.py`.
  - **Probe traps hit this session.** (a) A driver script that builds a beam/follow pool needs `if __name__ == "__main__":`
    or the spawn pool respawns it until load hits 100 (it did; killed). (b) `pkill -f <script>` run from the Bash tool matches
    its own shell and kills it (exit 144); use a narrower pattern or the task id. (c) `TAS_DEBUG=1` prints the best node every
    20 depth. (d) Probe helpers: `recordings/speed_benchmarks/prkd_v4/probes/seeddrv.py` (saves the best seed's buttons after
    non-final steps), `replay_tape.py ENTRY TAPE.npy EVERY` (prints state incl. PB and selected item), gitignored with the rest.
  - The earlier TAS-follow experiments did not replace the R115–R117 skill rules. The live changes above use those rules.

**PRKD campaign history.** The v4 and later build notes below are historical. Follow the [current v8 plan](routes/PRKD_SUB_WR_PLAN.md) for next steps.

**PRKD v4 → sub-50:00 (2026-12-09, in progress).** The target is 180,000f or less, so −5,039f from 185,038f. The handoff ranks the rows that are slower than v3: R195, R146, R119, R58, R126.
- **Sub-50 candidate banked through the ship (2026-12-10).** Rows 1–202 total **179,876f (49:57.93)**, −2,915f vs the proven 182,791f and 124f under 50:00. The verified prefix through R118 matches the proven bank. A single guarded ROM replay from the banked R119 entry matched all 84 exits byte for byte, with zero RAM writes and zero deaths. It ended in `0x91F8` with snapshot SHA-256 `e7fc8fdcc0fabac6512767665ab733b5d8c4c2319f6915eee09872b0fff0c699`.
  - Bank: `scratch/prkd_v4_rows_chain_ridley_finish/`. Logs: `scratch/build_v4_chain_ridley_finish*.log` and `scratch/replay_v4_ridley_to_202.log`. The suffix revalidated prior v4 inputs from the new entries using `build_v4.py --reuse-dir`, with live searches where the prior buttons failed the route or resource checks. R195–R202 gave back 791f vs the proven bank, including 526f at Mother Brain.
  - **Proven 2026-12-10:** the power-on proof and the independent audit both PASS. The stem is `prkd_v4_opus_sub50_clean`, endpoint `d166334e9ede…`, detour row R192. See the handoff `prkd_v4/prkd_v4_opus_handoff.md`. It waits on the owner's OK for STATUS. The proven 50:46.52 bank is still available.
- **R122–R123 Ridley drops into a direct Farming Room crossing (2026-12-10, uncommitted).** The candidate bank is `scratch/prkd_v4_rows_chain_ridley_finish/`, built from the R119 echo chain's real entry. R122 settles in **5,143f** (+81f against the first steered row, −677f against the proven fight). R123 settles in **601f** (+26f against WR #2). The earlier steered exit (E119 M2 S0 PB0) stalled during R123's farm.
  - R122 reaches HP zero at f4150, enters `C538` at f4174, and reaches `C551` at f4181. The real entry has little left to gain by shortening the grab or carry. `Ridley_Func_64` releases Samus into the rest of the death sequence at f4374, and `Ridley_Func_67` sets the boss bit and spawns the drops at f4682. While `C5DA` counts down, Samus can move to the west of the drop cloud. The live drop beam starts before they spawn and sweeps toward the right wall. It takes all 16: R123 enters **E189 M10 S1 PB4**.
  - R123 can skip the farm at E≥130, S≥1 and PB≥4. It searches for a damage-free route directly to the east door, with the existing farm as fallback. The stock covers the Power Bombs used on the Lower Norfair return and in Bubble Mountain.
  - The farm's crossing target now lands on the side of the c34 pillar with the next drop. The old E119/PB0 exit clears R123 in 1,193f with that fix. The stocked R122–R123 pair saves 511f against the first steered R122 plus the repaired farm, and 1,221f against the proven pair.
  - **R127 Red Kihunter Shaft:** the new R126 exit reached the r48 handoff with the lower Kihunter swooping at (100,757). The original beam ran out of search frames. `KiHunter_Func_1` commits to the swoop when Samus is within 96px in x and at least 32px below it. Keeping the hunter's position, HP and AI in the beam key and including diagonal shots found a damage-free crossing in 258f. R127 now banks in 1,723f and leaves at E177 M10 S1 PB2.
  - **R130 Three Musketeers** clears in 1,142f from the new R129 leave. Chimney 3 and its upper shot blocks clear in 90f and 140f. The earlier R119-echo chain stalled at this room. Resume logs: `scratch/build_v4_chain_ridley_finish*.log`.
  - **R147 Warehouse Kihunter:** the old buttons reach the shaft lip about two frames later on the new entry, and their left press ends the rise too early. Continuing to aim up with Jump for one more frame gives a 311f room in the candidate, using the local `prkd_v4_r147_lip_trial.json` profile. The normal controller now has a one-frame TAS-follow fallback for the shaft that independently cleared the same entry in 337f.
- **R122 Ridley lab and steered fight (2026-12-10, uncommitted).** R122 runs `combat.ridley:play_ridley_steer`. From the R119-echo entry (E129 M11 S5) the lab gave a median room change at 4,861f over 3 seeds; legacy gave 5,987 / 5,681f (the echo build settled in 6,187f). The first steered row is preserved in `scratch/prkd_v4_rows_chain_ridley/` (proven rows 1–118 + echo 119–121).
  - **Lab:** `scripts/probe/ridley_lab.py` (`phases`, `sweep`, `room`). `sweep` writes ammo, energy and RNG into the real R122 entry (LAB ONLY), runs a full-room skill and splits it by phase and by Ridley AI family. `room` (no writes) reproduced the echo build's 6,187f exactly. Results: `scratch/ridley_lab/sweep_*.jsonl`.
  - **From `sm_rev` (`enemy_ridley.c`, `enemy_ceres_ridley.c`, `enemy_shot.c`, ROM `$B4:F1B2`):**
    - 18,000 HP. Missile 100, Super 600, charged beam 300 a projectile (Spazer never lands two), Power Bomb 200 a hit. Uncharged beams, spark, screw and speed do nothing. Only Plasma and Power Bombs set his invincibility timer, and it blocks every weapon.
    - Tangible on a fixed frame, about f268 after the door (`CeresRidley_Func_5`, palette step `$0FB0` reaching 0x160), crouched at (96,394) until he lifts at about f345. His hurt boxes reach x 123, so Samus closer than x ~132 takes 40.
    - `Ridley_Func_4` picks each attack: spin-jumping Samus gets the follow, which turns into the pogo when she lands; HP ≥ 14,400 with Samus at y ≥ 352 always pogo; below 14,400 the pogo or the long swoop, 50/50 on `NextRandom`. The pogo ends at once when Samus is above y 352 (`Ridley_Func_22`). A failed grab gives the 128f top hover (`Ridley_Func_5/6`).
    - At HP 0, the usual finish is to end his current attack and accept the death grab. `Ridley_Func_33` checks movement type and overlap with a grab box 35px below his body. Ten failed death decisions can also start the animation without a grab (`Ridley_Func_32`). The carry heads for (128,328). `Ridley_Func_64` releases Samus before `Ridley_Func_67` sets the boss bit and spawns the drops.
    - A Power Bomb makes him fly to the far corner (`Ridley_Func_43`): one PB laid after the intro hit once for 200. PBs are not a lever.
    - RAM: AI `$0FA8`, HP `$0F8C`, pogo timer `$0FB2`, invincibility `$0FA0`, side `$7E:7820`.
  - **Changes in `combat/ridley.py`:**
    - `_intro_volley`: Samus lands at x 98 from the door's momentum, walks back to x 136, turns left and fires on the last palette step. With S5 that puts 4 Supers in by f331 with no damage, and a save/restore check keeps the 5th for the fight. The first hit is now f269, against f469 before.
    - `steer=True` charges search branches where Ridley entered the swoop (−4,000) or the hover (−2,000), `AI_STEER_PEN`. The search then keeps the branches whose RNG roll gives the pogo. Swoop and hover time went from 900–1,500f to 0 on every real-ammo seed, and Samus leaves with E77–149 against E39–99.
    - The legacy opener (walk to x 168, which oscillated and fired nothing in the f268–345 window) is gone. `play_ridley_search` (v1–v3) now uses the intro volley too, without steering.
  - **Ammo is worth (lab, 2–3 seeds each, leave frame median):**

    | Entry (hacked) | Legacy | Steer |
    |---|---|---|
    | Real M11 S5 PB0 | ~5,834 | 4,861 |
    | M11 S10 | 4,962 | 4,355 |
    | M20 S10 | 4,838 | 4,386 |
    | M20 S15 | 4,590 | – |
    | M11 S5 PB4, M20 S10 PB4 E268 | no gain (PBs unused, energy no help) | – |

    With steering, each Super above S5 is worth about 100f; Missiles and energy add nothing measurable. RNG alone moves a run by ±300f.
  - **Why we arrive with S5, not S10:** v4 already collects the West Super Room (max S10 at R57). R58 Attic spends 9 Supers (WR #2 spends 8 Missiles and 1 Super there). R100 Bat Cave farm then refills to S3 (WR S8), R103 and R118 spend one each, R119 pirate drops give +5, R121's green Gadora eye takes one. The Wrecked Ship East Super Room would raise the max to 15, worth only about −250f more at Ridley against a detour of 20s or more. The cheap +5 is upstream spending (R58 on Missiles, or a longer R100 farm), a v5 routing question.
  - The banked steered fight spends all its Missiles. The two at the exit are a death drop.
  - Next for the fight: on entries with a long carry, rank the death-grab candidates by time to `C551`. Test from multiple natural entries before changing the beam's end condition.
- **R119 Metal Pirates by speed echoes (2026-12-10, uncommitted).** R119 now runs `combat.metal_pirates:play_metal_pirates_echo_room`: **913f from the real banked entry** (was 2,981f; v3 2,069f; WR #2 915f). It leaves at E135 M11 S6, against the old fight's E124 M11 S6. Log: `build_v4_chain_r119b.log`. Old rows R119–R202 are in `scratch/prkd_v4_rows_chain_bak_r119/`.
  - **Mechanics, from `sm_rev`:**
    - A spark crash fires two echoes (type `0x8029`, 4,096 damage) about 70f later, at right angles to the spark.
    - `0x8029` counts as an uncharged Plasma+Wave beam. Metal Pirates take it at ×1, so one echo kills.
    - Ridley, Draygon, Botwoon and Phantoon ignore uncharged beams, so echoes do nothing to them.
    - The pirate guards only against the highest projectile slot within 32px. Collision runs before the AI, so the echo hits first.
  - **Controller:**
    - A race over 7 charge variants × 768 spark plans (direction, crouched turn, run, jump, coast) finds the clean first kills: 55 from this entry.
    - Each is played out through the best last kill and the exit. 3/55 clear the room; the best kills at f269 and f544 and stands in 0xB482 at f913.
    - Search takes about 5.6 min. With no plan, or without Speed Booster, it falls back to the old beam fight, stepping off the ledge first.
    - `routes/skills/race.py:race_map` is the new generic worker map it uses.
  - **Re-chain (`build_v4_chain_r119b.log`, `build_v4_chain_r130.log`):** R119–R129 total **−1,861f** against the proven rows. Rows R123–R129 change by −54, −48, −25, −7, −50, +46 and −21f.

    | Row | Proven | Re-chain | Change |
    |---|---|---|---|
    | R119 | 2,981f | 913f | −2,068f |
    | R120 | 574f | 498f | −76f |
    | R121 | 712f | 787f | +75f |
    | R122 Ridley | 5,820f | 6,187f | +367f |

  - **R130 Three Musketeers is red from the new entry.** The new entry is E88, against the proven E69, but the acid tunnel leaves E41 at chimney 2.
    - Chimney 3 now arrives in 148f (proven 204f), next to a Red Kihunter parked at the top: (314,266), with Samus at (299,275). It hits in 4f for 100, which is fatal.
    - Every r10 beam dies within 5 chunks.
    - Also failed in the lab: a wait before chimney 3 (chimney 3 itself then has no line); one beam from the chimney-2 start (760f); and a wide combined beam (tube 220, width 420).
    - `prkd_escape.py` now has a damage-capped combined fallback (`_c3_r10_wide`), harmless but not enough here.
    - Red Kihunter, from ROM and `enemy_ki_hunter.c`: 1,800 HP, touch 200. Immune to Missiles and PBs; Spazer combos ×1, Supers ×1, spark ×1. Its wings drop below `khr_parameter_1` HP and it falls (`KiHunter_Func_4`). It swoops only when Samus is at least 32px below and close in x.
  - **Bank:** `prkd_v4_rows_chain` holds the proven rows again. The new R119–R129 rows and the R130 entry are in `scratch/prkd_v4_rows_chain_r119echo/` (22 files); copy them back to resume. The cache is `scratch/prkd_v4_cache_r119`.
  - **Next:**
    1. Fix R130 from `prkd_v4_rows_chain_r119echo/v4_row_130_entry.state`. Ideas: shoot the parked Kihunter's wings off from below on the way up; choose a slower chimney-3 arrival in the beam goal (the proven 204f cleared); or race the R129 exit timing against R130.
    2. Then `build_v4.py --from-row 130` from that bank, then the gates.
    - The KPDR beam-fight path still owes a ROM eval. Its changes are behaviour-neutral: `_pirates` reads one WRAM block, and the exit moved into `_exit_to_plowerhouse` with identical code.
  - **Ridley is now the biggest boss gap** (6,187f; WR #2 3,864f). Our entry is E129 M11 S5 PB0; WR's is E268 M20 S10 PB4.
    - Our ammo is spent by f726. The remaining 13,900 HP takes about 4,360f of charged shots, about 3.2 HP/f.
    - WR fires 18 Missiles and 10 Supers (7,800 damage), then charged shots at about 6.5 HP/f.
    - From the ROM table: Supers ×2 (600), Missiles ×1, charged beams ×1, uncharged beams ×0.
    - Levers: arrive with more ammo (WR farms PBs and energy at R121) and a faster charged-shot cadence.
- **R195 Mother Brain lab and wide MB2 (2026-12-09, uncommitted).** R195 now runs `combat.mother_brain:play_mother_brain_full_wide`: **15,572f from the real banked entry** (was 17,466f; v3 15,918f; WR #2 14,667f). Logs: `build_v4_chain_r195.log`. Old rows R195–R202: `scratch/prkd_v4_rows_chain_bak_r195/`.
  - **Proven 2026-12-09: rows 1–202 take 182,791f (50:46.52), −2,163f.** R196–R202 re-chained with no red rows; the escape rows also gained 269f from the new exit (R199 −102f, R202 −90f, R200 −85f).
    - The power-on proof PASSes: 204,750f with credits, detour row R192, endpoint sha `945a8c2f2185…` (`assemble_v4_chain_r195.log`).
    - The independent audit PASSes on the vanilla ROM, and its snapshot sha matches the build. `review trace` is done.
    - The proven tape is in `prkd_v4/proven_50-46.52/`, and the 51:22.57 tape in `prkd_v4/proven_51-22.57/`.
    - Trap: `assemble_v4.py` refuses an existing `prkd_v4_credits_clean` stem. Move the old stem into a `proven_*` folder first, or the gates re-audit the old tape.
  - Next for sub-50 (−2,791f to go before R119): R119 is done above. Then Ridley R122, R58, R126, R163 Draygon, R158 Botwoon, then the MB items below.
  - **Lab:** `scripts/probe/mb_lab.py` (`phases`, `checkpoint`, `sweep`, `room`). `sweep` writes RNG, energy or ammo into copies of the MB2-start checkpoint (`scratch/mb_lab/`) and grades MB2 controllers on 15 conditions in parallel on the fast core, at about 2–4 min per sweep. Lab writes never reach a tape. `room` plays a full-room skill from the real entry with no writes, and its frames matched the stock build exactly.
  - **Where WR #2 wins** (VOD HUD and pad, `refs/yt_reference/dbDYK6db_uo/.../leg_194_0xDD58.npz`): both enter with M20 S7. WR fires a charged shot every 62–68f through MB2 and takes zero damage, from first hit f2065 to last f5942. The old controller had the same median cadence, but 9 stalls of 196–452f while MB2 had walked forward, and it never fired facing right or high in the air.
  - **What the decompiled source says** (`snes_editor/super_metroid_rl/sm_rev/src/enemy_mother_brain.c`):
    - Every hit sets `var_07=0` (`$7E780E`), which makes MB2 walk back; after about 42f with no hit she walks forward.
    - Attack choice (`$A9:B6E2`, table `$A9:B6D4` = idle/rings/laser/bomb): with Samus on the ground, bomb 62.5%; with Samus in the air, laser or rings 50/50; with Samus within 32px of head height, laser 69%.
    - The Rainbow drain is a fixed 300f at 1 E/f with Varia. Samus needs E > 300 when it starts, and below 400 after it, or MB2 fires the Rainbow again.
    - MB2 only notices head HP 0 from Thinking (`$0FA8` = `$B605`), so a kill landed mid-attack waits up to ~260f. After Thinking the Rainbow takes a fixed 534f, plus MB2's slow walk back to x40.
    - Hits give no invulnerability without Plasma. The Missile cooldown is 10f and the Super cooldown 20f, but a Super in flight with another shot lags the cooldown to every other frame, about 26f.
  - **Fixes:**
    - `_find_mb2_shot_wide`: turn, step, hop or air-wait shots with the charge held.
    - `_mb2_plan_kill`: times the kill shot by when the Rainbow charge starts.
    - The post-kill wait now plays the reactive policy its lookahead simulated. A bare steer took a 100 E bomb and died in the Rainbow on 2 of 15 seeds.
  - **Lab numbers (MB2 first hit to kill, 15 RNG seeds):** old controller 4,749 / 5,336 / 6,822f (min/median/max), and v4's real seed 6,420f was second worst. Wide: 4,293 / 4,508 / 5,260f, with the real seed best. Grounded (no hops) was worse at median 4,620f. Extra energy (462, 662) bought nothing, so the only energy condition is E ≳ 345 at room entry.
  - **Left against WR #2 (+905f):** entry to first shot +93f (the zeb bump lands at f83 against WR's f37, then about 50f in the acid at x229); MB1 +103f; MB2 fire +513f; kill to exit +213f.
    - A cooldown-exact MB1 (`_mb1_shot_gain` fire-vs-hold rollout) reached 10f Missiles but lost in the full room: a Rinka knocks Samus off the ledge at f639, and the shifted MB2 RNG cost about 1,000f. It was deleted to keep the module under 2,000 LOC.
    - Next for MB1: shoot or dodge that Rinka, and fire Supers only when no Missile is in flight.
- **R146 Baby Kraid return, found and wired (uncommitted):** the room holds 3 pink pirates (90 HP) and Mini-Kraid (400 HP, 200 per Missile), and its gray door opens when all 4 are dead.
  - The movie's Select presses shift onto Supers. The 447f build spent all 3 Supers, and R149 then had none for its green door.
  - The Select/Y strip that replaced it left only one Missile shot, so the door stayed shut. The follow stalled at 284/287, and the Charge fallback took 1,436f.
  - `tas_rooms.play_baby_kraid_return_tas` now follows the unstripped movie with `Follow.pickups` guards: Supers (`$09CA`) never fall below the entry count, and Missiles (`$09C6`) never fall more than 6 below it.
  - From the banked entry (E109 M8 S3) it takes **441f and leaves E129 M3 S6**. Mini-Kraid drops 3 Supers and a big energy on the path. A 4th Super spawns about 128f later, after Samus has left.
  - Results with other Missile floors: M≥3 never opens the door; with no floor it leaves M0. Every fast line leaves at most S6, against S8 from the 1,436f fallback.
  - The rows after it spend 8 Supers before the R178 refill: green doors R149, R155, R161 and R174, plus 4 at R158 Botwoon. Botwoon raced a 1-Super config and picked up Missile drops, so R160 entered S3 M7, enough for every gate.
  - **Re-chained R146–R202** (logs `build_v4_chain_r146c`, `r147`, `r162b`, `r173`, `r191`). The old rows are in `scratch/prkd_v4_rows_chain_bak_r146/`. Four rows went red from the new entries and are fixed:
    - **R147 Kihunter return:** R146 now leaves Missiles selected, and the movie shoots the beam. `tas_rooms.beam_first` adds item cancel (Y) to the movie's first 4 pads when the entry is not on the beam. It costs no frames: 310f (old 376f).
    - **R162/R163:** `play_precious_room_keep_super` now pays Draygon's eye door with 3 Missiles whenever it has them. From this entry that took R162+R163 4,840f, against 5,262f when paying a Super.
    - **R173 Red Fish:** the climb landed at the east edge of its goal (x=607), so the tunnel beam is wider: width 400, per_cell 60, tube 140, max 300f, plus L+B+A and R+A. 762f (old 730f).
    - **R191 Big Boy:** the Baby reads Samus's x a frame late. `_see_baby_wake` keeps her going west for up to 4 frames until `$0FA8` leaves `EFE6`.
  - **Net R146–R202: 62,557f against 62,641f, so −84f.** **Proven 2026-12-09: rows 1–202 take 184,954f (51:22.57).** The power-on proof PASSes: 206,912f with credits, detour row R192, endpoint sha `b7d676ac06ac…` (`assemble_v4_chain_r146.log`). The independent audit PASSes, and `review trace` is done. The proven 51:23.97 tape is in `prkd_v4/proven_51-23.97/`.
    - Gains: R146 −995f, R200 −157f, R189 −119f, R147 −66f, R191 −62f.
    - Losses: R195 Mother Brain +464f (17,466f), R163 Draygon +316f, R158 Botwoon +193f, R154 Everest +127f, R192 +63f.
  - **Lesson:** boss rows swing by hundreds of frames with entry state (Draygon has given 3,501f, 3,817f and 4,414f), so a 1,000f upstream gain can vanish downstream. Re-chain before counting a gain. The v3 "ceiling" (49:46.7) assumed fixed boss times and does not hold.

**PRKD v4 power-on chain (2026-12-09, all 202 rows banked, power-on proof and audit PASS, 51:23.97).** `build_v4.py` built rows 1–122 from power-on into `SCRATCH_STATE_DIR/prkd_v4_rows_chain`. Each row is banked with its entry state, and nothing is resumed from a v3 state. Rows 1–122 total **103,106f, against 110,025f for v3 on the same rows (−6,919f / −1:55.3)**. Logs: `prkd_v4/build_v4_chain_r{30,40,62,84,119}.log`. `prkd_v4/assemble_v4.py` concatenates rows 0–202 and runs the power-on proof.
- **Done (R175–R202, 2026-12-09, `build_v4_chain_r175.log`): the chain is complete, and all 202 rows are banked in `prkd_v4_rows_chain`.** R175–R202 took 38,981f with no red rows. The R178 ship refill restores the Supers that R181 needs. Rows 1–202 total **185,038f (51:23.97)**: **−6,911f (−1:55.2)** against v3's 191,949f, and +38,453f against WR #2's 146,585f. Every R175–R202 row runs the same skill as v3, so the rows slower than v3 come from different entry states:
  - R195 Mother Brain: 17,002f, +1,084f (MB2 took 6,476f).
  - R189 Hopper: 476f, +184f.
  - R200 Climb: 742f, +154f.
  - R191 Big Boy: +57f. R188 Metroid 4: +50f. R186 Metroid 2: +33f. R201 Parlor: +29f.
  - Gains: R199 Escape 4 −297f, R197 Escape 2 −90f, R187 Metroid 3 −50f.
  - **Proven 2026-12-09.** `assemble_v4.py` power-on proof PASS (`prkd_v4_credits_clean`): 206,997f with credits, 0 state loads, 0 RAM writes, 0 deaths, every row's exit matched its banked state, detour row R192 as in v3. The independent audit `audit_master_tape.py` PASSes with the endpoint sha `c599d4b9c5d8…` matching (`credits_independent_audit.log`). `review trace` is done. The owner asked for no video.
  - Next: revisit Mother Brain (+1,084f against v3), Hopper (+184f) and Climb (+154f) from their banked v4 entries. Then the owed ROM evals, the 1,000-LOC trim of `lower_norfair_approach.py`, and a commit.
- **Done (R162–R174, 2026-12-09, `build_v4_chain_r162.log`):** agy's R123 resume reached R173 and stopped at R174 Caterpillar, whose only way west is a green gate (PLM `0xC836` arg `0x0A`). A Missile, a beam shot and a Power Bomb all leave it shut; it needs one Super. v4 has been one Super short of v3 since Kraid (R142), and R162 spent its last Super on Draygon's eye door. R162 now runs `halfie_climb:play_precious_room_keep_super` (3 Missiles, +174f), so Draygon enters with S1 M7. Draygon also races faster from there: 3,501f, against 4,056f. R162–R173: 10,663f (−321f against agy's rows). **R174: 906f** (v3 924f, WR #2 +64f). **R175 entry: E34 M5 S0 PB4.** agy's old rows 162–174 are backed up in `scratch/prkd_v4_rows_chain_bak_r162/`. Next: `build_v4.py --from-row 175 --to-row 202`. If a later row runs short of Supers, the fallback is the Wrecked Ship Super detour; v3 finished from S0 at R175, so it is not wired.
- **Done (R119–R122, `build_v4_chain_r119.log`):**
  - **R119 Metal Pirates (`combat/metal_pirates.py`):** Split `_laser_dodge` so active lasers keep the fast 16f lookahead while nearby pirate bodies (`dist <= 145`) use a 44f landing-arc contact dodge (crouch / east-jump / east-dash, keeping Samus east of `x=231`), added the west-facing guard loop (`0xF304..0xF328`) to `_GUARD`, prioritized `fire_spazer` over spacing tweaks, and raised `max_fight_frames=3600`. Reuse check 4/4 PASS (`chain+0`: `2,981f`, `E=124 S=6`; `chain+3`: `2,921f`, `E=159 S=4`; `chain+7`: `2,917f`, `E=159 S=4`; `v3+0`: `2,885f`, `E=133 S=8`). Note: ROM `$B4:EC74` confirms Metal Pirates (`0xF593`) have `SpeedBoost=0x00` and `Shinespark=0x00` (immune); the wiki shinespark strat uses Speed Echoes / exit blue-suit.
  - **R120–R122 chained from R119's real leave (`E=124 M=11 S=6 PB=0`):** R120 Plowerhouse `574f`, R121 LN Farming `712f` (`WR #2 -90f`), **R122 Ridley `5,820f` (`-730f` vs v3 `6,550f`, kill at chunk 280 / `4,474f`)**. Leaves **R123 entry (`v4_row_123_entry.state`) at `E=68/299, M=0, S=0, PB=1`**.
- **Next steps to stitch & ship the PRKD v4 tape today:**
  1. Resume the chain from R123 to R202 (working tree already has our verified post-Ridley speed wins on R140 Baby Kraid `−1,243f`, R153 Fish Tank `−221f`, R165 Colosseum Return `−288f`, R172–R177 Everest Return `−550f`, R199–R202 Escape 4 `−321f` — ~`−2,600f` more already wired):
     ```bash
     QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python \
       recordings/speed_benchmarks/prkd_v4/build_v4.py \
       --row-dir snes/super_metroid/custom_integrations/SuperMetroid-Snes/scratch/prkd_v4_rows_chain \
       --cache-dir snes/super_metroid/custom_integrations/SuperMetroid-Snes/scratch/prkd_v4_cache_r123 \
       --from-row 123 --to-row 202 2>&1 | tee recordings/speed_benchmarks/prkd_v4/build_v4_chain_r123.log
     ```
     (Check R123 LN Farming first — Samus enters at `E=68, PB=1` vs the lane's `E=77, PB=0`, which is better PB-wise.)
  2. Repair any shifted join between R123 and R202 until all 202 rows are banked in `prkd_v4_rows_chain`.
  3. Assemble & prove from power-on: run `recordings/speed_benchmarks/prkd_v4/assemble_v4.py` (point it at `prkd_v4_rows_chain`) with `use_checkpoint_seed=False, verify_power_on=True`.
  4. Independent vanilla ROM audit + sidebar video:
     - `Xvfb :97 &` then `DISPLAY=:97 QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python snes/super_metroid/scripts/tools/audit_master_tape.py --stem speed_benchmarks/prkd_v4/prkd_v4_credits_clean`
     - `uv run python -m super_metroid.review trace STEM` then `uv run python -m super_metroid.review video STEM --out OUT.mp4`
  5. Post-tape cleanup/tests: trim `routes/kpdr/norfair/lower_norfair_approach.py` back under 1,000 LOC (currently 1,083 LOC, failing `test_new_controller_modules_stay_under_1000_loc`), and run the owed ROM evals for `beam.py`, `fastcore`, `ceres/searched.py`, `early_spine.py`.
- **Fixes made for the chain (uncommitted; ROM eval still owed for `beam.py`, `fastcore`, `ceres/searched.py`, `early_spine.py`):**
  - **Harness, R38:** `BeamSpec.footing_quota` is now validated to [0, 1], and `StateSlots.slot` bounds-checks the index. `footing_quota=30` had overflowed the shared slots, the fast core segfaulted and the build hung. The R38 legs now use quotas 1.0 and 0.25 (2,177f). `bubble_to_farm` has the same fix.
  - **R11 Ceres climb:** the beam is widened to 500/48 (2,376f).
  - **R16–R22:** new `routes/kpdr/brinstar/morph_loop.py`, promoted from `probes/morph_probe.py` and `cz_msl_probe.py`. R18's door leg is wider, R20 uses footing 0.6, and R22 shoots the elevator-room cap `0x100C4`.
  - **R23 Pit:** new opt-in `ClearSpec.key_shots`, so the gray door's cap shot is keyed (553f, E99 M5). The 410f TAS line needs a lucky Missile drop.
  - **R30–R33:** new `routes/kpdr/crateria/terminator_descent.py`, TAS-follow on `post_torizo_4010M` with Select stripped from the movie so Missiles stay at 5 for R34.
    - Terminator: follow, then a morph-roll leg (888f vs v3 1,060f).
    - R31 542f, R32 385f, R33 363f.
  - **R40 Noob Bridge:** the drop plan now reads the low-energy drop flag `$0E1A`, so 30–49 energy with the flag clear takes the Super table (805f).
  - **R62 Bowling:** the suitless grab uses tube 128, width 500, per_cell 50 (2,561f).
  - **R84 Ice Gate:** the no-Speed run uses width 800, per_cell 60 (440f).
- **Known slow spots to revisit after the tape:** R18 (+20f vs v3), R23 (553f vs the TAS line's 410f), R35 (+464f vs WR #2), R53 Phantoon (5,758f, +1,906f vs WR #2), R82 (+1,002f vs WR #2), R119 Metal Pirates (2,981f vs v3 2,069f; +912f — revisit with echoes or faster west-pirate cadence after the tape ships).

**M1 lane results (2026-12-08 evening).** The lanes were resumed after a quota cutoff. Reports are in `recordings/speed_benchmarks/prkd_v4/lanes/`. Every result below comes from a saved v3 entry state at offsets 0/3/7/13; none has been chained from power-on yet.
- **Kept:**
  - R94 Rising Tide Gravity tunnel: 766–793f vs v3 1,833f, E264–270, wired in `prkd_v4.json`.
  - R122 Ridley: 5,352–5,365f vs 6,550f by selecting Supers during the drop-in. Bit-exact, `FASTCORE=0`. It exits E77 M2 PB0; R123–R127 were re-run from that exit (next bullet).
  - **R123–R127 after Ridley (2026-12-08 night, `prkd_escape.py`).** Chained with the live skills from Ridley's new leave (the lane tape replayed from `v3_row_122_entry`), then replayed loadless, bit-exact, with RAM writes guarded. Not power-on proven. Ridley's entry offsets 0/3/7/13 give identical R123 states, so offsets are no reuse test here; v3's own R123 entry was the second entry.

    | Row | v3 | New chain | From v3 R123 entry | TAS / WR #2 | Change |
    |---|---:|---:|---:|---:|---|
    | R123 LN Farming | 1,288 | 1,245 | 1,243 | 508 / 575 | Leave the PB at 120f, not 175f, when the first drop is ≥150 px away; sweep the predicted drops, so a leftover PB is still there. The old code from the new exit left E60 (v3 E106) |
    | R124 Plowerhouse | 571 | 543 | 491 | 392 / 370 | Beam width 400, raced against a damage-free twin at 5f per E. The old skill took 617f from the new entry |
    | R125 Metal Pirates | 512 | 355 | 366 | ~300 / 335 | The TAS floor line: drop to y 188 and speed-boost along the floor |
    | R126 Wasteland | 1,385 | 1,291 | 1,331 | 717 / 980 | Unchanged code. An earlier R123 that left E60 sent its sprint to the damage fallback (−55 E) |
    | R127 Red Kihunter | 1,749 | 1,709 | 1,654 | 678 / 1,084 | Legs 1b and 2a are now one damage-free leg; split, leg 2a had no line from the new entry. From v3's own R127 entry it takes 1,636f (−113f) |
    | **Total** | **5,505** | **5,143 (−362f)** | **5,085 (−420f)** | | R128 entry E84 M2 S1 PB1 (v3 E91 M0 S1 PB1) |

    States in `SCRATCH_STATE_DIR/prkd_v4_post_ridley/`: tapes `c2_o0_r123..126.npy`, `r127_c2_o0_r127.npy`, `r128_c2_o0_r128.npy`; each row's leave is the next row's `*_entry.state`.
    Next, in order:
    1. R128 Fireflea clears unchanged from the new leave: 725f (v3 679f, +46f), E84 kept, so the net through R128 is −316f. Run R129+ from `r128_c2_o0_r129_entry.state`; E is 7 below v3, and R130 Three Musketeers costs ~47 E.
    2. In this older bank R124 was about 150f behind the TAS, which takes two lava-creature damage boosts. The R123 door leg in this probe left Samus turning left. The current sub-50 bank already carries a rightward run through that door, as measured in the survey above.
    3. R123's pillar crossing still takes 348f damage-free against the TAS's ~230f.
  - R197 factory tapes: 274–291f vs 347f.
  - **R24–R29 Climb Return → Parlor Return → Flyway East → Bomb Torizo → Flyway West → Parlor Alcatraz (2026-12-08 night, live & wired in `prkd_v4.json`, `route_policy.py`, `routes/rooms/__init__.py`):**
    - Built & leg-cached end-to-end with `build_v4.py --from-row 24 --to-row 29` from `v4_row_024_entry.state` (`5,209f` total vs v3 `6,318f` = **`-1,109f`**, **`-106f` ahead of WR #2 `5,315f`**; cached rerun `6/6` hits in 3.5s; `polish.py` Stage-1 confirmed `0f` left on R24/R25):
      - **R24 Climb Return (`crateria.climb_return_tas`, `climb_descent.py`):** **`761f`** (`gap=0.0`, `WR #2 -219f`, `-11f` vs v3 static `772f`, within `+3f` of the illegal-`L+R` 3653M TAS `758f`). Bridges the 5 illegal `L+R` bursts (`f207..211`, `f278..282`, `f349..353`, `f419..424`, `f491..495`) with short `Follow` steps and replays the clean stretches verbatim (`play_climb_to_parlor` fallback). `prkd_envelope` on `tf_pit_up_leave.state` (`+0/+3/+7/+13f`): **4/4 PASS** (`762 / 773 / 770 / 784f`, `gap=0.0`, `E=99`).
      - **R25 Parlor Return (`crateria.parlor_climb_to_flyway_tas`, `parlor_descent.py`):** **`705f`** from R24's real leave (`WR #2 -87f`, `-336f` vs v3 `1,041f`, exact 3653M TAS ctrl-to-ctrl, `E=99`; bridges the single illegal `L+R` frame `f74`). `prkd_envelope` (`+0/+3/+7/+13f`): **4/4 PASS** (`705 / 714 / 712 / 709f`, `E=99`).
      - **R26 Flyway East (`crateria.flyway_to_bomb_torizo_fast`, `combat/bomb_torizo.py`):** **`437f`** from R25's real leave (`-68f` vs v3 `505f`, `WR #2 +24f`, `E=99`, L-pump dash + air-select Missiles + early pink-hatch shots). `prkd_envelope` (`+0/+3/+7/+13f`): **4/4 PASS** (`443 / 441 / 440 / 437f`, `E=99`).
      - **R27–R29 chained from R26's new leave:** R27 `2,324f` (`E=99 M=5`), R28 `350f` (`WR #2 -8f`), R29 `632f` (`WR #2 -11f`; `prkd_envelope` `2/2` PASS at `632f` confirming no `tas_follow.py` regression).
    - Also added waypoint hit deduplication + `limit=32` seed cap in `routes/skills/tas_follow.py` (`_follow`/`_seeds_from`/`_replay`), cutting multi-step waypoint materialization by ~5–8×.
    - Next: wire R23 Pit Return (`tf_pit_up`, `-120f`) into `prkd_v4.json` so R23→R29 is one unbroken live TAS-quality chain, and commit M0 + kept M1 wins.
- **Not kept:**
  - Phantoon is ammo-bound (entry M9 S1). Each Super that hits during the swoop without killing starts a rage (+1,117f); a Super in the eye window does not. The unproven patch is `lanes/opus_l3_phantoon_pass1.patch`.
  - Baby Skip: the Baby grabs Samus near x 267–309. Next, search the run's lead and waiting spot first.
  - R15 Pit from x=59 stalls at x 427.
  - Factory Wave 1 rows R057, R073, R074, R086, R117, R127, R131 and R165 all failed.
- **Before a v4 build:**
  - Commit `retro_harness/fastcore/pool.py` with `beam.py`: `beam.py` imports it and the file is untracked.
  - Run fewer lanes at once: box load hit 72–90 this run.
  - Codex quota is out until 2026-12-10 08:55.

**Sniq Any% (KRDP).** The [native baseline and room plan](routes/ROUTE_SNIQ_ANY.md)
pin all 198 legs of #3653M. Continue the live Reserve Tank sequence with the
Early Supers entry and east-side return. The next route-defining chunk is
the X-Ray pickup and G-Mode entry through Three Musketeers. Atlas timing gaps
jump directly to passages shared with the PRKD tape.

**Full route review.** The [Zebes atlas](../maps/README.md#full-zebes-atlas) overlays PRKD v3 and the native lsnes Sniq Any% and 100% movie paths from Ceres through the escape. For ShinyZeni's local `dbDYK6db_uo` VOD, use the existing room event timestamps to validate the visits, then calibrate the viewport against editor room geometry and track Samus's center before importing it as a reference trace.

**PRKD v3 BUILT, PROVEN AND AUDITED FROM POWER-ON: `53:19.15` (2026-12-08).**
- **Tape:** `recordings/speed_benchmarks/prkd_v3/prkd_v3_credits_clean`. Ceres→Ship is `191,949f`, **`-5,460f` / `-1:31.00` vs v2**. The proof passed and the independent audit passed (`credits_independent_audit.log`, endpoint `ee638e7e…`). Sidebar video: `prkd_v3_credits_clean.mp4`, captions in `prkd_v3_video_captions.json`.
- **Builder:** `prkd_v3/build_v3.py`, resumable with `--from-row` and rows in `SCRATCH_STATE_DIR/prkd_v3_rows`. Probe one row with `prkd_v3/row_probe.py --row N --bank v3`. `assemble_v3.py` runs the proof.
- **Chain-measured gains vs v2** (lane claims did not add up; these are the real numbers):
  - Phantoon −1,491f.
  - Wrecked Ship r57–59 −823f.
  - Mother Brain −772f.
  - Big Boy −538f.
  - Ridley −487f.
  - Escape room 3 −453f.
  - Draygon −420f.
  - Fish Tank −411f.
  - Everest r172 −313f.
  - Rising Tide −311f.
  - Hopper −184f.
  - Hellway −107f.
  - Losses: Baby Kraid r140 +358f, Botwoon +140f, r109 +196f, r95 +132f, r132 +106f, escape room 2 +86f.
- **Fixes made in the chain, each one a red row from v3's real leave:**
  - r123 drop sweep: one pass from west to east.
  - r126 Wasteland legs: damage-free first (`_play_clean_first`).
  - r128 Fireflea legs 3+4: planned jointly.
  - r130 Three Musketeers: joint leg with the movers' y in `watch`.
  - r153 Fish Tank chimney: beam climb, cross leg damage-free first.
  - r158 Botwoon: dodge-override search fallback when no config clears.
  - r163 Draygon: `_guard_turret_shot` lookahead in the intro, plus a wider plan race.
  - **Owed:** the r163 Draygon guard and wider race (`combat/draygon.py`) are shared with KPDR and need a KPDR ROM eval. So do the Tourian `SKIP_RECHARGE_ENERGY` 460→340 and the escape climb-spark threshold.
- **PRKD v4 Ceres live default built, power-on proven, and independently audited: `7,062f` / `1:57.70` (`-47f` ahead of WR #2, `-449f` vs PRKD v3, 2026-12-08):**
  - **Profile:** `policies/route_profiles/prkd_v4.json` (`leg_plan.prefix_end_frames = [8542]`, rows 1–11 live Ceres rules as default; rows 34–202 preserved from `prkd_v3.json`). All 11 Ceres crossings are also registered route-agnostically in `routes/rooms/__init__.py` (`ROOM_CROSSINGS`) and `splice/route_policy.py` (`SKILL_REGISTRY`, including `ceres.elevator_to_landing`).
  - **Skills:** `routes/kpdr/ceres/searched.py` (R1 exact 412f moonfall; R2/R3/R9/R10 live `beam.play_door_leg` with `$E23F` proximity-shutter `+0x16` spritemap `watch`, R10 enforcing airborne spin entry into `0xDF45`; R4/R5/R7/R8 live-raced proximity-shutter brake + TAS L-pump dashes; R11 live `beam.play_beam` 6-WJ central chimney climb with 0 wasted jumps) + `combat/ceres_ridley.py:play_ceres_ridley_fast` (R6 exact 96f tail-tank + west-ledge pre-position exit).
  - **Verified power-on proof & audit (Seed A):** `recordings/speed_benchmarks/prkd_v4/prkd_v4_ceres_clean` (`15,604f` power-on → settled Landing Site `0x91F8 (1152, 263)`, `7,062f` Ceres R1–R11: R1 `412`, R2 `285`, R3 `375`, R4 `271`, R5 `325`, R6 `1781`, R7 `262`, R8 `268`, R9 `389`, R10 `310` → `(216,627) p=25`, R11 `2384` / `190f` climb). Guarded power-on proof (`0L/0W/0D`) and independent zero-harness vanilla ROM audit (`prkd_v4/ceres_independent_audit.log`, snapshot `c263282d2c3b…`) both **PASS**.
  - **Multi-seed check (Seed B, +97f file-select wait, `RNG=0x3A37`):** all 11 live Ceres skills clear in **`7,054f` (`-55f` ahead of WR #2, `-457f` vs PRKD v3)**, with R10 delivering `(216, 629) p=25` and R11 climbing in `190f` (`2,383f` total, 0 wasted jumps).
  - The accepted Ceres buttons feed the row-15 opening in [STATUS](STATUS.md#clean-track).
- **PRKD v4 opening work for Climb and Pit:**
  - Keep row 15 as the checkpoint for this pass. Samus stops at the Blue Brinstar Elevator Room entrance, before boarding in row 16.
  - The current profile banks the fast search results as recorded inputs for rows 13–15. From the actual Ceres leave, the live Parlor and Climb search produced a Pit entrance at x 59. The banked 438-frame Pit inputs start at x 39 and fail from x 59. Make the Pit crossing work from both entries before switching these rules to live skills.
  - Climb's right-wall route takes 413f in the banked run. The moonfall setup takes about 65f to y 150 against about 47f in the TAS. Search the landing and moonfall setup together from the Parlor handoff.
  - Pit takes 438f against 388f in the TAS. From the banked entry, the existing fast live controller stalls at x 555 just before `pit_run_to_556`. Search that jump and the next landing from the live approach.
- **Earlier Parlor and Climb probes from the saved row-13 state (2026-12-08):**
  - Row 13 entry (`prkd_v4_rows/v4_row_013_entry.state`) to Pit settle: **1083f vs v3 868+449 = 1317f (−234f, −3.9s)**.
    The recorded 1083 buttons replay to a byte-identical Pit leave (39,139) E99; tape and leave are
    `recordings/speed_benchmarks/prkd_v4/out/chain_final{.npy,_leave.state}`.
  - `parlor_descent:play_parlor_descent_searched`, 670f (v3 868f, WR VOD 638f). It follows the Zeni/Oats middle-platform
    line (youtube `RV503vm1Ee4` at 1:24).
    - The top run takes 226f to the ledge, down from 247f. It alternates the L shoulder frame by frame, as the Sniq TAS does.
    - The hatch door leg aims at Climb's right post (x 395–425) at the same cost.
  - `climb_descent:play_climb_descent_searched`, 413f (v3 449f). It picks its line from the entry x.
    - From the right post (x ≥ 390) it takes the Sniq TAS line: slide off the post, fall the right wall, shoot the
      Pit door cap (`0x1327E`: 0xC closed, 0x8 opening, 0x0 open) on the way down.
    - From the left post it uses v3's left lip instead (458f).
  - Reuse: with a 3-frame entry offset the chain still settles in Pit (Parlor 682f, Climb 413f).
  - Shared code:
    - `skills/moonfall.search_moonfall_start` replaces Parlor's `moonwalk_off`. It tries both sides, waits through a
      door drop-in, and cuts each try at the best total. `play_drift` also plays the drop, which Climb needs and Parlor
      does not (the drift cost Parlor 66f).
    - `beam.chord_cycle` adds per-frame cycles such as `"R+B/R+B+l"`. Single chords play exactly as before.
  - **Shoulder alternation is a general speed trick:** B+R with L pressed every other frame runs faster in the ROM
    (Pit: x 154 vs 126 after 30f). The Sniq TAS uses it on every straight run. Beam legs only find it if their chords
    offer it: a `+l` chord at chunk 1, or a `chord_cycle` at chunk 2+.
  - The Sniq TAS is per-frame in `recordings/review/zebes_tas_map/traces.json`; its inputs are in
    `tas/ref/sniq_any_3653M.lsmv`. A visit's sample `i` is the state after input frame `start + i - 1`.
    - `prkd_v4/probes/v4lib.tas_guide` turns a visit into a beam guide.
    - `prkd_v4/probes/tas_inputs.py ROOMHEX` prints its run-length inputs with positions for a room.
    - Another session was editing `map_viewer/` on 2026-12-08, so the helper stayed in the probes.
  - **Earlier join failures:**
    - Rows 15+ do not replay from the new leave. A Pit beam leg (`probes/pit_tas.py`) settles in 474f, same as v3; row
      16 then replays, but row 17 (Morph Ball Room) desyncs. The Morph room arrives at x 1408:4000 instead of v3's
      1408:CFFF, a sub-pixel carried from the Pit door, so Morph needs a live skill. The owner parked it on 2026-12-08.
    - The Pit beam misses the TAS line by about 88f (TAS ~225f in the room).
    - Climb gap to the TAS: our right-post start takes 65f to y 150; the TAS lands at x 411.5 and needs about 47f. The
      Parlor top still trails the TAS by about 12f, mostly its faster Landing Site entry.
  - ROM eval of `beam.py` (`probes/beam_eval.py`): the pre-change Parlor top spec still lands at 247f. A chunk-2 spec
    with `L+B/L+B+l` lands at 221f and replays to the position it scored. Rerun it after any change to `chord_cycle`.
  - After Climb and Pit, resume the elevator and Morph Ball Room work from the new row-15 leave.
- **PRKD v4 R27 / KPDR R31–32 Bomb Torizo RNG-adaptive unified controller (`combat/bomb_torizo.py`, 2026-12-08):**
  - Unified `play_bomb_torizo_room` (`0x9804 -> 0x9879`) registered in `routes/rooms/__init__.py` (`ROOM_CROSSINGS`) and `splice/route_policy.py` (`crateria.bomb_torizo_room`), and wired into `play_bomb_torizo_fast_leave` / `play_bomb_torizo_one_pack_leave` while preserving all legacy `play_clean_bomb_torizo_leave` / `search_bomb_torizo_fight` exports.
  - **Method:** TAS L-shoulder arm-pump pickup + reactive hop retry; morph at `x=133` during wakeup swipe (`0 dmg -> E=99/99` for full-health `$86:F106` Missile drop boost); 2-stage live `$05E5` read-only lookahead (30 orb-harvest schedules deduplicated by drop cloud + branch-and-bound reactive `$0F9C`/Phase-2 crumble Missile kill); height-exact `vertical_direction` death-drop sweep + immediate post-`boss_bit` arm-pump exit.
  - **Verified ROM benchmark (14/14 PASS, 100% `E=99/99`, `M>=5`, `boss=1`, bit-exact loadless replay `rep=1`):**
    - `v4_row_027_entry.state` across 12 entry offsets (`0,1,2,3,5,7,9,11,13,15,17,19`): **`2,378.9f` mean** (`-567.1f` vs v3 `2,946f`), **`2,245f` min** (`-701f`, within `+116f` of WR #2 `2,129f`), `2,310f` on `+off=0`, `2,411f` max; verified R28 (`play_flyway_to_parlor_fast`) handoff -> `0x92FD` (`350f`, `E=99`, `M=5`) on offsets `0, 7, 15`.
    - `Bomb Torizo Room [from Flyway].state` (`M=5/10, E=90`): **`2,214f`** (`E=99/99, M=8/10`); KPDR 2-row (`play_bomb_torizo_pickup` `39f` + `play_bomb_torizo_one_pack_leave` `2,175f`) matches at **`2,214f`**.
    - `human_prefix_s2_clean.state` (post-Bombs `M=3/10, E=94`): **`1,846f`** (`E=99/99, M=6/10`).
  - **Next for R27:** Wired `crateria.bomb_torizo_room` into `prkd_v4.json` row 27 (alongside R28 `crateria.flyway_to_parlor_fast` and R29 `crateria.parlor_alcatraz_tas`); optional WR #2 polish (~70–120f further upside): wait inside Torizo's corpse (`x≈200`) during the 375f death explosion and start dashing left ~20f before `boss_bit` to grab death-drop Missiles at full sprint without stopping (matching `leg_026_0x9804.npz`), plus test post-fade `$05E5` seeds to close the `+160f` odd-offset gap.
- **PRKD v4 post-Torizo opening upgrades (R27–R34, 2026-12-08):**
  - **Wired in `policies/route_profiles/prkd_v4.json`, `routes/rooms/__init__.py`, and `splice/route_policy.py`:**
    - **R27 Bomb Torizo (`crateria.bomb_torizo_room`):** `2,310f` on `v4_row_027_entry.state` (`-636f` vs v3 `2,946f`, `E=99/99, M=5/5`).
    - **R28 Flyway (`crateria.flyway_to_parlor_fast`):** `350f` from natural R27 leave (`-12f` vs v3 `362f`, **`-8f` ahead of WR #2 `358f`**, `E=99/99, M=5/5`).
    - **R29 Parlor Alcatraz chute climb (`crateria.parlor_alcatraz_tas`, `routes/kpdr/crateria/alcatraz_escape.py`):** exported 4010M slices `tas/slices/post_torizo_4010M/{92FD,990D,99BD,9969,9938}.json` and added `door_limit` to `tas_follow.play_tas_room` (default 400). Natural R27→R28→R29 clears in **`632f`** (`-60f` vs v3 `692f`, **`-11f` ahead of WR #2 `643f`**, `E=99/99`, `p=18` into Terminator; `play_parlor_alcatraz_beam` fallback).
    - **R34 Green Brinstar Main Shaft → Early Supers (`early_supers.py:play_main_shaft_to_early_supers`):** when arriving stocked (`M >= 5`), skips the 600f human-tape Zeela farm via `_fast_stocked_early_supers_entry` (**`897f`**, **`-132f` vs v3 `1,029f`**, 0 damage, verified clean handoff into R35 `1,574f -> 0x9AD9 (216,1159) E=119/199 SM=5/5`; preserves Zeela-farm fallback when `M < 5`).
  - **Next post-Torizo through Big Pink:**
    - **R30–R33 (`Terminator → Green Pirates → Lower Mushrooms → Green Elevator`):** slices are already exported in `tas/slices/post_torizo_4010M/` (`843f / 510f / 389f / 361f` TAS vs `1060f / 670f / 457f / 411f` v3, ~450f combined upside); run with `door_limit=48` and wire into `prkd_v4.json`.
    - **R35 Early Supers (`0x9BC8`, `1,574f` v3 vs `1,110f` WR #2):** tile map confirmed col 4 (`x=64..79`) left chute is pure crumble blocks (`0xB` at `r=6,7,18`), zero bomb blocks — replacing `_descend_left_chute` + `_exit_to_main_shaft` with crumble-chute freefall + fast ceiling-block climb targets ~400–480f.
    - **R36 Main Shaft → Dachora (`501f` v3 vs `408f` WR #2):** pre-select Super in midair + beam door leg (~95f upside), then verify R37 Dachora → R38 Big Pink handoff.
- **PRKD v4 way up: Pit, Climb and Parlor rows 23–25 as TAS-follow (2026-12-08, probes only, not wired):**
  - Sniq any% 3653M dumped per frame with lsnes (`recordings/tas_oracle/sniq_any_3653M_{opening,return}`). Slices in
    `tas/slices/return_any_3653M/` (975C, 96BA, 92FD up) and `tas/slices/opening_any_3653M/` (down). TAS ctrl-to-ctrl
    going up: Pit 393f, Climb 757f, Parlor to Flyway 704f. v3/v4 rows today: 542f, 772f, 1041f.
  - Probe: `recordings/speed_benchmarks/prkd_v4/probes/tas_follow_room.py` (env `SLICE`, `CHUNK=1`, `STEPS`
    `F<goal>[w<width>]`/`R<goal>`, `PICKUPS at:addr:rise`, `PRE` chords). Tapes and leaves are in `prkd_v4/out/tf_*`.
  - **Row 25 Parlor up: 707f** (`tf_parlor_up2`, −334f vs v3, TAS 705f, Flyway entry gap 2.0, E94):
    `STEPS=F345,R530,F`. A plain follow (742f) jumps one frame late into the mid-air morph tunnel at x 704, and its
    shot does not open the Flyway door in time. Replaying the movie through that stretch fixes both.
  - **Row 23 Pit up: 422f** (`tf_pit_up`, −120f vs v3, TAS 393f, Climb entry gap 0.0, E99; TAS leaves with E69):
    `PRE=SE PICKUPS=14:0E50:2,46:0E50:3,114:0E50:4,158:0E50:5`. Both Pit doors are grey (PLM C848/C842); they open
    only once `$0E50` kills reach `$0E52` = 5. The TAS enters with Missiles selected, fires on frame 1 (2 kills by
    frame 12), switches back to beam on frame 7, then gets kills at 43, 111, and 153 (Missile on frame 138).
    The remaining 29f are lost in the first 70 frames: our wall jump off the right wall lands short at x 613. Our entry
    carries momentum 2.75 against the TAS's 4.31. Next: a wider beam on the opening (`F60w900,F`, interrupted) or
    select Missiles in row 22.
  - **Row 24 Climb up:** not run; v3 is already within 15f of the TAS. Next: same probe from `v4_row_024_entry`.
  - Side result, way down: row 13 Parlor follows the TAS exactly in **600f** (`tf_parlor_c1`, v4 banked 666f,
    Climb entry gap 0.0) with `CHUNK=1`; the 2-frame chunks miss the moonfall's one-frame inputs.
  - The entries are the 07:15 `prkd_v4_rows` states (rows 16+ still replay v3; Morph is parked). To wire a room:
    a `routes/kpdr/crateria` skill calling `play_tas_room` with these steps, run from the real row-22/24 leave, plus a
    ROM eval of `tas_follow.py` users (escape rooms) if anything shared changes. Nothing shared changed this session.
- **Next for PRKD v4:**
  1. Rising Tide door leg with two damage boosts: reached Bubble in 870f vs 2,144f in a probe. Not wired yet.
  2. Remove the r192 Recharge detour with a full Big Boy skip.
  3. Search a line for escape room 4's east shaft.
  4. Win back r140 Baby Kraid (+358f) and Botwoon (+140f).
  5. Split the over-size files: `prkd_escape.py` ~1,180, `escape.py` 1,046, `botwoon.py` 1,085, `draygon.py` 1,334, `ridley.py` 1,934, `mother_brain.py` 1,822.

**PRKD v3 LANE UPGRADES & UNIFICATION VERIFIED (25/25 MULTI-SEED/OFFSET ROM PASSES) + PRKD v2 SIDEBAR VIDEO DONE (2026-12-08)!**
- **PRKD v2 video (`prkd_v2_credits_clean.mp4`):** rendered & verified (`1920x1080 @ 60fps`, H.264+AAC, `58:33.9`, `1.22 GB`) at `recordings/speed_benchmarks/prkd_v2/prkd_v2_credits_clean.mp4`.
- **Architecture de-siloing (no route siloing, −2,325 LOC deleted from `combat/prkd_*.py`):**
  - Created route-agnostic, room-indexed, inventory-adaptive `routes/rooms/` (`routes/rooms/__init__.py` `ROOM_CROSSINGS`/`play_room_crossing`, `routes/rooms/hellway.py` `play_hellway` capping to 2 ceiling-spike d-boosts by live suit/HP). Reduced `routes/kpdr/red_tower/hellway_to_caterpillar.py` to a thin compatibility re-export.
  - Deleted siloed `combat/prkd_draygon.py`, `combat/prkd_ridley.py`, `combat/prkd_mother_brain.py`; unified all adaptive logic into `combat/draygon.py`, `combat/ridley.py`, `combat/mother_brain.py`, and upgraded `combat/phantoon.py`.
  - Created `policies/route_profiles/prkd_v3.json` wired to the unified route-agnostic targets (and updated `prkd_v1.json`/`prkd_v2.json`/`splice/route_policy.py` so zero dangling targets remain).
- **Verified multi-seed & shifted-entry ROM benchmarks (25/25 pass, **−3,901f / −1:05.0s** combined on `v2` row entries alone):**
  - **Hellway East R42 & West R69 (`routes/rooms/hellway.py`, 5/5):** East `v2` **399f** (−107f vs v2, 4f faster than WR #2, exact 2 d-boosts / 32 HP), `v1B` **399f**, `v2+7f` **390f**; West `v2` **402f** (−105f vs v2, 2 Gravity d-boosts / 8 HP), `v1B+11f` **422f** (6 HP).
  - **R53 Phantoon (`combat/phantoon.py`, 5/5, `macro_frames=8, width=84`, RNG bucketing + damage-protected beam + rapid doppler taps):** `v2` **5,971f** (−1,990f vs v2, `E=199`; `width=96` hit **5,435f** / −2,526f), `v1B` **6,559f** (`S=0→1, E=199`), `v1A` **6,083f** (`M=7,S=0→E=199,M=15,S=5,PB=5`), `v2+19f` **7,197f** (`E=199`), `v1B+37f` **5,826f** (−2,135f, `S=0→5, E=199`).
  - **R122 Ridley (`combat/ridley.py`, 5/5, 3-way Pareto beam + turn-while-charging + `range(1)` east exit):** `v2` **6,335f** (−702f vs v2, `E=88, PB=1`), `v1B` **5,993f** (−1,351f vs v1 Seed B, `E=66, PB=1`), `v1A` **5,896f** (`E=87, PB=1`), `v2+13f` **5,330f** (−1,707f, `E=65, PB=1`), `v1B+29f` **5,227f** (−1,810f, `E=51, PB=1`).
  - **R163 Draygon (`combat/draygon.py`, 5/5, raced spark plans + low-HP Charge finish + 0-HP deterministic top-right wall-jump exit):** `v2` **4,187f** (−202f vs v2, `E=65` vs old `E=7`), `v1B` **4,023f** (3-spark, `E=51`), `v1A` **3,498f** (−1,044f vs old, 3-spark, `E=104`), `v2+17f` **3,965f** (3-spark, `E=31`), `v1B+31f` **3,875f** (`E=59`).
  - **R195 Mother Brain (`combat/mother_brain.py`, 5/5, early MB2 onset `660f` + fast `_lookahead_hyper_kill`):** `v2` **15,893f** (−797f vs v2, `final_E=319`), `v1A` **16,509f** (`final_E=269`), `v1B_r194+23f` **16,510f** (`final_E=259`), `v2_r194+11f` **16,636f** (`final_E=249`), `v1B` **16,738f** (`final_E=319`).
- **Next for PRKD v3:**
  1. Build **PRKD v3** (`policies/route_profiles/prkd_v3.json`) from power-on on **≥2 seeds** (Seed A + Seed B), repair any shifted downstream joins from natural leaves, and run the independent zero-harness vanilla ROM audit (target **sub-53:45** before tackling the next movement/detour lanes).
  2. Next highest-ROI lanes to migrate into `routes/rooms/` or existing combat modules: **R191–192 Big Boy Baby Skip** (+2,425f, removes Recharge detour), **R94 Rising Tide** (+1,528f), **R172 Mt. Everest Return** (+1,486f, already helped by Draygon's +58 HP exit!), **R119 Metal Pirates** (+1,154f), **R198–199 Escape 3–4** (+1,270f).
  3. Trim remaining legacy `developmentOnly` / unused autopilot helpers from `combat/{ridley,mother_brain,draygon,phantoon}.py` toward the ~1,000 LOC soft max once KPDR `v11_mainline` transitions to the unified skills.

**PRKD v2 IS COMPLETE, SUB-55, AND INDEPENDENTLY AUDITED FROM POWER-ON (2026-12-07)!**
- **PRKD v2 (`prkd_v2_credits_clean`):** **`54:50.15`** Ceres→Ship (`197,409f`, **`-8,412f` / `-2:20.20` faster than PRKD v1**), `219,367f` power-on→credits, snapshot `93b9c30f855e…`, guarded proof + independent zero-harness vanilla ROM audit (`recordings/speed_benchmarks/prkd_v2/credits_independent_audit.log`) **PASS**, `0L/0W/0D`, `detour_rows=[192]` (declared Tourian Recharge `0xDD2E` dip).
- **202-room WR #2 comparison (`dbDYK6db_uo`, 40:36.63 LiveSplit / `40:43.08` e2e):** [`PRKD_V2_ROOM_COMPARE.md`](routes/PRKD_V2_ROOM_COMPARE.md) · [`PRKD_V2_ROOM_COMPARE.csv`](routes/PRKD_V2_ROOM_COMPARE.csv) — remaining gap **`+50,824f` (`+14:07.07`)**; Top 40 rooms account for **73.0%** (`+37,123f` / `+10:18.7`).
- **PRKD v1 archive (2026-12-06):** Seed A (`57:10.35`, `205,821f`) and Seed B (`57:26.25`, `206,775f`) + side-by-side race MP4 (`prkd_v1_multiseed_race.mp4`). [PRKD v2 summary](routes/ROUTE_PRKD.md#prkd-v2--kpdr-v11--tas-port-pass-2026-12-07)

### PRKD v2.1+ Priority Hit-List (from `PRKD_V2_ROOM_COMPARE.md` Top Losses vs WR #2)

1. **Boss speedups (+10,716f / +2:58.6 across 4 bosses):**
   - **R53 Phantoon (`+4,109f` / `+68.5s`):** 7,961f vs WR #2 3,852f (V11 already did 5,311f) — fast/mid-pattern 2-round search (`wrecked_ship.phantoon_search`).
   - **R122 Ridley (`+3,173f` / `+52.9s`):** 7,037f vs WR #2 3,864f — tighter Charge+Super punish windows (`combat/prkd_ridley.py`).
   - **R195 Mother Brain (`+2,023f` / `+33.7s`):** 16,690f vs WR #2 14,667f — faster MB1/MB2 shot cadence (`combat/prkd_mother_brain.py`).
   - **R163 Draygon (`+1,411f` / `+23.5s`):** 4,389f vs WR #2 2,978f — 3-spark kill + Blue Suit exit (`combat/prkd_draygon.py`).
2. **Route & detour cuts (+5,049f / +1:24.2):**
   - **R191–192 Big Boy + Recharge (`+2,425f`):** replace Big Boy drain + Tourian Recharge (`0xDD2E`) dip with reliable no-SJ Baby Skip (`play_big_boy_skip` + `play_seaweed_to_eye_direct`) for a strict 0-detour 202-leg proof.
   - **R172 Mt. Everest → Red Fish (`+1,486f`):** 1,958f vs WR #2 472f — eliminate Sciser energy farm (via higher Draygon exit HP or direct wall-jump/spark climb).
   - **R178 Landing Site Gunship Refill (`+1,138f`):** skip Gunship refill once Baby Skip / higher Maridia exit HP leaves enough HP/ammo for Tourian.
3. **High-leverage movement & combat rooms (+6,247f / +1:44.1):**
   - **R94 Rising Tide (`+1,528f`):** 2,144f vs WR #2 616f — Gravity+HJ fast climb / morph-roll to Bubble Mountain.
   - **R198–199 Escape Rooms 3 & 4 (`+1,270f`):** hybrid no-SJ `DEA7`/`DEDE` TAS run + wall-jump shafts (replaces slow search fallback when Space Jump is absent).
   - **R119 Metal Pirates (`+1,154f`):** 2,069f vs WR #2 915f — faster no-Plasma kill (`combat/metal_pirates.py`).
   - **R165 Colosseum Return (`+1,083f`):** 1,590f vs WR #2 507f — shinespark/fast wall-jump west crossing (`maridia/prkd_return.py`).
   - **R140 Baby Kraid (`+1,018f`), R82 Hi-Jump Return (`+1,002f`), R153 Fish Tank (`+993f`), R74 Below Spazer Return (`+827f`).**
4. **Validation & KPDR hygiene:**
   - Run KPDR ROM evals for shared files touched in PRKD v2 (`pink_to_ghz.py`, `ghz_to_red.py`, `gravity_run.py`, `spazer/approach.py`, `ice/fast_route.py`, `maridia/entry.py`, `maridia/prkd_return.py`, `combat/botwoon.py`, `combat/prkd_draygon.py`, `combat/prkd_mother_brain.py`). All edits were gated on PRKD-only branches or fallback-only retries.
   - `dev/common.py:rollout_jobs` honors `RETRO_SM_MAX_JOBS` (e.g. `RETRO_SM_MAX_JOBS=20`) to cap worker pool core usage during search.
5. ROM eval owed for the earlier KPDR refactors. Replay their KPDR rows
   from saved row states and compare frames:
   - `maridia.entry._run_and_lay_power_bomb` (`play_tube_direct`);
   - the `ice.fast_route` mockball split (`play_ice_return_mockball`);
   - `red_stack` `farm=` (`play_red_tower_hellway_to_skree_maridia`);
   - `gravity_run` `_bowling` and `_SHAFT_CLIMB`.
   `beam.ClearSpec.min_energy` defaults to a no-op; its only user, row 58,
   matches in the power-on build.
5. Slow rows against the VOD, door to door (+7,786f over rows 54–90):
   - Hi-Jump return 82: +1,002f.
   - Attic 58: +948f.
   - Spazer rows 72–74: +2,158f. They are KPDR's RLE scripts; the VOD
     takes 350f into the Spazer room.
   - Trippers and Snake 85–86: +989f.
   - Red Tower 70: +408f.
   - Phantoon: about +3,500f.
6. Enemy-drop searches exist twice, as the Kihunter Power Bombs
   (`ocean_return`) and the Zeela Super (`ice.business_to_gate`). Merge them
   with the `$F345` fix: `beam.live_drops` only matches `$F337`, so
   `sweep_drops` misses ordinary drops. A/B the boss sweeps first.
7. The upper Caterpillar Cacatac (row 71 of the opening) is a second Super the
   search could not reach.

### Moonfall candidates for V11 and PRKD v2

Checked `v11_r339_fast9_clean` and the available PRKD v2 opening tape and
row recordings. Use the existing drop as the baseline and compare through
the next settled room, including energy and ammo needed by the successor.

- **Climb → Pit (V11 r15, PRKD v2 r14).** Both use the same left-lip
  moonfall from the opening tape. Test a right-side drop from Parlor's real
  leave. The floater and pirate near `(395, 107)` intercept a direct jump
  right, so search the takeoff and steering and measure through the Pit door.
  [Climb controller](../routes/kpdr/crateria/climb_descent.py)
- **Red Tower → Skree (V11 r156–160, PRKD v2 r70).** Neither recording shows
  an uncapped moonfall. Try it below the upper shot blocks and again below
  the lower shot-block floor, accounting for Rippers and V11's Geega farm.
  The nearby **Caterpillar → Alpha Power Bombs** right-opening moonfall is
  verified in V11 r129. PRKD v2 r43 uses the ordinary descent.
  [V11 Caterpillar test](tasks/v11-handoff.md#speed-pass-through-the-first-power-bombs)
- **Before Draygon (V11 r209, PRKD v2 r162).** Try the Precious Room drop
  to the first bomb-block shelf and the lower drop to the eye door. Both
  recordings use the direct descent, with no sustained uncapped moonfall.
- **After Draygon.** Start with Halfie Climb (V11 r216 to East Cactus Alley,
  PRKD v2 r166 to Botwoon Energy Tank Room). Also check V11's West Cactus
  Alley and Toilet Bowl drops (r218 and r228). The checked Maridia return
  recordings show no sustained uncapped moonfall.
- **Tourian escape.** V11 r336 confirms the long Escape Room 4 moonfall,
  peaking at about 16.4 px/frame. PRKD v2 r199 selects the same TAS follower,
  and the saved v2 rows end before escape. PRKD v1 r199 took the search
  fallback. Check the Room 3 → 4 entry pose on v2, then recover the Room 4
  moonfall from that entry if the follower falls back again.
  [Escape controller](../combat/escape.py) · [PRKD v1 escape](routes/ROUTE_PRKD.md#kraid-exit-through-draygon-tourian-mother-brain-and-credits-legs-143201-build-rows-144202)

**Owner's ask of 2026-12-01: Charge Beam and escape speed**
([handoff](tasks/v11-charge-escape-handoff.md)). The escape candidate saves 1,412f
to credits (not power-on proven); next are rows 337 and 339, then rows 40–41.

**First: make builds and checks fast** ([handoff](tasks/validation-speed-handoff.md)),
the owner's ask of 2026-11-30. Unattended gate, then the single-core escape search
(15 of the 57 build minutes).

**Sniq 100%** uses the same splice workflow on both cores. On [native lsnes](routes/ROUTE_SNIQ_100.md#native-lsnes), use the published tape to test extracted windows and replace them with live skills from their natural entries. On snes9x, the [V11 opening](routes/ROUTE_SNIQ_100.md#start-after-bomb-torizo-or-flyway) still needs a controller for row 35 into Brinstar Reserve.

The native tape reached final credits at 236,846 frames and passed its loadless power-on replay through row 332. The opening also passed the independent audit at 26,554 frames. The Flyway and Parlor extractions reached their downstream joins. The existing Python skills reached their destination rooms and need matching successor inputs.

**V11 finishes the game** ([handoff](tasks/v11-handoff.md)):
`v11_tas_f_clean`, 1:05:46.22 Ceres → Ship, 258,731f power-on → credits, audit
PASS. Sub-hour needs 20,773f (5:46) less. In order, before the V10 items below:

1. [Escape rows 337 and 339](tasks/v11-charge-escape-handoff.md#next-in-order):
   369f over the probe on the candidate's arrival.
2. Post-Ridley chunks still open: the
   [Baby skip](tasks/v11-handoff.md#baby-skip-unfinished-in-no-profile) (found
   once by hand, unreliable), Mother Brain, rows 278–279, the escape rooms.
3. [Earlier follow-ups](tasks/v11-handoff.md#next-in-route-order): row 217, the
   rows that swing with the entry (226, 235), Ridley's Supers.
4. Promote V11 over V10 as the mainline (owner's call).
5. Pre-Ridley: the farms (rows 99, 156, 41), row 84, the tape rows left (10–12,
   18, 20–22, 25–26, 35, 121–126, 137–138, 161, 163); trim rows 138–139; replace
   the row-107 wait; searched climbs for r117, r86, r99; bomb jumps at rows 79
   and 85; the Big Pink, Hi-Jump and Baby Kraid pauses.

**Mainline is still V10**: [`policies/route_profiles/v10_mainline.json`](../policies/route_profiles/v10_mainline.json).
One file names the executor of every leg (174 rules, no Spazer, 86.2% live
room-controller frames, only 1 static override left: `waver_climb_r134`). Unlisted
rows replay V9's buttons (the source stem) with `--max-delay 24` retime.

| Fact | Value |
|---|---|
| Best full run | V9 credits, `speed_benchmarks/v9_ridley_to_credits_sol/v9_ridley_credits_clean`: 1:14:46.57 Ceres→Ship, 291,153f power-on→credits. Re-audited 2026-11-27 (snapshot `18c4f524…`); video beside it (`.mp4`) |
| V10 mainline | **Credits complete**, `speed_benchmarks/v10_mainline/v10_mainline_credits_clean`: **1:16:42.63** Ceres→Ship (276,158f), **298,117f** power-on→credits (`+6,964f` / `+1:56.07` vs V9). Fresh `--no-checkpoint-seed` proof + independent audit PASS 2026-11-28 (snapshot `de0099bdec21…`, WRAM credits verified, 0 deaths, MP4 beside tape; [STATUS](STATUS.md#clean-track)) |
| Biggest V10 losses vs V9 | `draygon_r210` −8,322f (−138.7s), `v10_ridley_r271` −2,135f (−35.6s), `v10_bat_cave_return_r99` −1,725f (−28.8s), Baby Kraid `r71/r78` −1,410f, `red_tower_maridia_r156_160` −1,109f |
| Sub-hour budget | 216,000f Ceres→Ship; V9 is 269,194f (−53,194f / 14:47 to cut), V10 is 276,158f (−60,158f / 16:43 to cut) |

### Next actions, in order

1. **Reclaim Draygon (`draygon_r210`, −8,322f / −2:18.70) to beat V9.** V10
   entered Draygon at `E=136`, forcing the no-Spazer fallback Charge Wave+Ice
   finish (`12,874f` vs V9's `4,552f`). Preserve more energy across `r201–r209`
   (or add a 4th shinespark / fast finish in `combat/draygon.py`) — this single
   fix cuts V10 below V9 (~289,800f, ~`1:14:24` Ceres→Ship).
2. **Speed up Ridley (`v10_ridley_r271`, −2,135f / −35.6s) and Red Tower farm
   (`red_tower_maridia_r156_160`, −1,109f / −18.5s).** Give `play_ridley_lookahead`
   a fast ceiling-phase opening (or use collected Supers) and keep higher energy /
   PB into `r156` so the Geega farm needs fewer cycles.
3. **Beam the early/mid-game legs V10 loses to V9** (measured in the credits
   build, V10 minus V9 frames): `v10_bat_cave_return_r99` −1,725f, Baby Kraid
   `r71/r78` −1,410f (Charge-only), `v10_speed_collect_r96` −785f,
   `v10_tourian_r331` −628f, `v10_cathedral_entrance_r85` −570f, `botwoon_r205`
   −455f, `attic_r143` −450f, `v10_ice_snake_to_ice_r114_115` −419f (~6,400f /
   1:47 combined).
4. **Replace the last static override (`waver_climb_r134`, 1,639f)** with a beam
   or reactive climb skill so `v10_mainline.json` has zero overrides, then run
   the full speed campaign below toward sub-hour.

### Build-side work (ADR 0010)

- **Executor fallback per leg** in `build_policy_chain`: skill, then beam,
  then retimed tape, instead of STOP at the first failure.
- **Beam throughput** (merged to main 2026-12-08, 1f35cf6; v3 speedups on branch `fastcore-speed`, 2026-12-11):
  - **v3 fastcore (`fastcore-speed` branch):** deferred SMP timers + backward-branch-only idle skip + `oppseudo_mov` `clock<0` fallthrough, lazy scanline APU sync in `skip_dsp=1`, zero-resampler sample drop, inlined `S9xCheckInterrupts` / `getset.h` fast paths, headless VRAM/WRAM bulk DMA + skipped `IPPU.TileCached` invalidation, zero-alloc libretro unfreeze/freeze, raw binary `FSRAW001` snapshots for `StateSlots`, fast `FastEnv.step`/`get_ram` & zero-copy `ram.py` views, incremental `build.sh` + fast 8-state PGO training, and persistent `get_pool` + `skip_dsp` + `StateSlots`/fast-state wiring in `race.py`, `kraid.py`, `ridley.py`, `metroid_search.py`, and `beam.py`.
  - Verified bit-exact: `test_search_env.py -m rom` 6/6 PASS (all 5 pins + `FSRAW001` round-trip), `fastcore verify --frames 3000` 5/5 OK on both `skip_dsp=0` and `skip_dsp=1`, `retro_harness/tests` 391 passed. A/B vs baseline PGO: `skip_dsp=0` 1.48–1.61× (`5,137 fps`), `skip_dsp=1` 1.67–2.29× (`7,562 fps`, ~5.3× stock), libretro restore ~4.7× (`12 us`), `StateSlots` `FSRAW001` restore ~6–8× (`~10 us`), real `beam_search` 2.33× faster (`19.16s → 8.22s`).
  - Remaining: merge `fastcore-speed` into `main` once active `build_v4.py`/`maprando` runs finish, rebuild `snes9x_fast_libretro.so` with `--pgo` in `main`, and switch `spore_spawn.py` after masking `render_flag_offset`.
  - Spore Spawn and Big Pink pools stay on stock. Spore checks its replay with
    `get_state() !=` (`combat/spore_spawn.py`), and that fails on the fast core's
    renderer flag byte (`fastcore.__main__.render_flag_offset`). Mask that byte,
    then switch it. Big Pink's ROM test pin (`master_tape_clean.state`) is stale:
    it loads in the credits.
  - Phantoon/Kraid/Ridley/race/TAS-follow/Metroid pools are switched (same
    env API, `test_search_env` proves step/RAM/state equality) but were not
    A/B'd end to end. Phantoon still pickles 430 KB states back each layer
    (`_search_materialize`): give it `StateSlots` like the beam.
  - `sweep_drops` and `clear_room` could share the beam's slot protocol.
  - Next emulator win: the APU is ~45% of a frame now (SMP `enter` 21%, DSP
    ~23%). An exact SPC700 idle-loop skip like the `$80:8343` CPU one is next.
  - `beam.py` is 1,045 LOC: fold `_rank` or the clear path to get under 1k.
- **Guide extraction tool**: turn any stem's rows into guide polylines
  (the r111 tracer is `scratchpad/trace_v9_r111.py` in the 2026-11-27 session;
  promote it next to `beam.py` once a second leg uses it).
- **Leg cache** keyed by entry snapshot, so a rebuild only re-solves legs whose
  entry changed.
- **Beam door goal**: r111 still hands the door to the old Super-pressure
  loop, which fires two Supers. A door goal with X in the chord set would
  fire one and shave the 270f door phase.

## Speed campaign (after V10 credits)

V9 minus the 56:28.88 KPDR reference, per split segment, biggest loss first.
V9 takes Ice early, inside Wave→Power Bomb (≈160s); the reference takes it
between Plasma and Ridley (134s). Re-measure on the V10 tape before choosing.

| Segment (ends at) | V9 | Reference | Loss |
|---|---:|---:|---:|
| First Power Bomb (incl. early Ice) | 7:07.4 | 2:57.3 | +4:10.2 |
| Ridley (Plasma →) | 10:35.7 | 7:53.1 | +2:42.6 |
| G4 (Ridley →) | 8:01.9 | 5:30.6 | +2:31.3 |
| Ship (MB2 → escape) | 4:54.8 | 2:54.2 | +2:00.6 |
| Kraid | 4:22.7 | 3:09.0 | +1:13.7 |
| Speed Booster | 3:09.2 | 1:56.6 | +1:12.6 |
| Draygon | 7:18.4 | 6:29.7 | +48.7 |
| Phantoon | 3:48.3 | 3:02.2 | +46.1 |
| Charge Beam | 1:41.1 | 0:58.0 | +43.1 |
| Hi-Jump Boots | 2:41.8 | 2:01.8 | +39.9 |
| Bomb, Plasma, Wave, Gravity, First Super, MB1, Varia | | | +2:19.2 |
| Ceres, Morph, Missiles, Space Jump, MB2 | | | −50.4 |
| **Total** | **1:14:46.6** | **56:28.9** | **+18:17.7** |

V10 already moves the early game: −72s at Warehouse (r60) from the Parlor
wall jumps and the Spazer skip. Method per leg: race candidates from the real
predecessor leave, score own frames plus the successor's, keep resources above
the next legs' needs. Route-level questions to settle with whole-run numbers:
early vs late Ice; whether the Ridley trip (Plasma→Ridley) can drop detours.

Merged from the V7 TAS branch (2026-11-27): the Pit→Parlor Climb ascent has a
faster single-direction short-hop return and a TAS wall-kick variant
(`policies/route_profiles/{climb_short_hops,climb_tas_kick,v7_fast_climb_return}.json`,
[tasks/climb-tas-extraction.md](tasks/climb-tas-extraction.md)). They are opt-in
and unproven on the V10 tape. Try them as the `crateria.climb_ascent` leg of
`v10_mainline`; the TAS movement/skill-window tooling is in `tas/`.

