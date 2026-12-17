# Closing the PRKD gap · v8 pass 1

**Start with the [202-visit comparison](PRKD_WR_ROOMS.csv).** Filter `gap_f` descending to find losses, `delta_v7p3_f` descending to find regressions, or `row` ascending to follow the actual route. Positive means we take longer. R numbers are one-based, so R48 is leg 47 in [the route](prkd_route.json). All figures below use the 2026-12-14 baseline.

**We lose about 2:09.90 over comparable play.** The opening and finish together save 831 frames. All six middle stretches lose time. The largest opportunity is Lower Norfair, but the first experiment should keep a Super through Bubble Mountain. It has a measurable effect on the next two rooms and exposes whether our new stock plan actually saves time through Ridley.

## Establish the clock first

| Clock | Start → stop | Frames | Time |
|---|---|---:|---:|
| Published [ShinyZeni SNES Any% PRKD record](https://www.speedrun.com/supermetroid/runs/yvnre2om) | [File select → boarding](https://wiki.supermetroid.run/Timing) | — | 40:22.010 |
| [Record video](https://www.youtube.com/watch?v=NmMx9s-77Qo) matched interval | Ceres fade complete f275 → forward pose f145356 | 145,081 | ≈40:18.02 |
| v8 pass 1 matched interval | Ceres control f8542 → first boarding pose `0x9B` f161417 | 152,875 | 42:27.92 |
| v8 pass 1 internal ledger | Ceres control f8542 → ship game state 38 f162057 | 153,515 | 42:38.58 |
| v8 pass 1 Clean proof | Power-on including intro → credits | 175,475 | Outside comparison |

The project starts a new game with the intro. The human timer starts on an intro-skipped file. We align at Ceres and remove the 640 frames after boarding. All frame conversions use the project's nominal 60 fps, including the 60 fps video. Use the estimate for planning. To make a head-to-head RTA claim would also require identical starts, platform timing and category eligibility. The older comparison (`dbDYK6db_uo`, 40:36.63, “WR #2”) measured a different run and used skill cuts. Retain it for history and button seeds only.

The v8 anchor is `recordings/speed_benchmarks/prkd_v8/prkd_v8_pass1_clean`. Its existing power-on proof and vanilla audit agree on endpoint `666767afca38c1a42a7852e59059244300b6691a0c1769c6746bc3d4751652bd`, zero loads, writes, deaths and detours. A new ROM replay from the saved Ceres entry reproduced 153,516 snapshots including the entry through ship state 38 on room ID, game state, door, pose, E/M/S/PB and RNG. That checks this comparison. The later `prkd_v8_rows` bank contains experiments and has no standing as a faster full run.

## Where the lead goes

| Visits | Stretch | v8 f | WR f | Δ f | Δ s | Running Δ f | Change vs v7 pass 3 |
|---|---|---:|---:|---:|---:|---:|---:|
| 1–44 | Ceres to Alpha PB | 30,347 | 30,726 | −379 | −6.32 | −379 | 0 |
| 45–63 | Wrecked Ship to Gravity | 17,853 | 16,650 | +1,203 | +20.05 | +824 | −527 |
| 64–78 | Ocean to Norfair elevator | 7,584 | 7,006 | +578 | +9.63 | +1,402 | −153 |
| 79–104 | Hi-Jump, Ice, Speed, Wave | 15,683 | 13,998 | +1,685 | +28.08 | +3,087 | **+699** |
| 105–132 | Lower Norfair and return | 24,784 | 22,174 | **+2,610** | **+43.50** | +5,697 | +53 |
| 133–158 | Kraid through Botwoon | 13,814 | 12,569 | +1,245 | +20.75 | +6,942 | −364 |
| 159–178 | Draygon through Landing Site | 13,316 | 12,012 | +1,304 | +21.73 | +8,246 | −1,051 |
| 179–202 | Tourian approach to boarding | 29,494 | 29,946 | −452 | −7.53 | +7,794 | −123 |
| **All** | **128 distinct rooms** | **152,875** | **145,081** | **+7,794** | **+129.90** | | **−1,466** |

Our lead peaks at 646f after R33. R52–53 cost 523f and turn a 473f lead into a 50f deficit. The deficit peaks at 8,402f after R181. Of 202 visits, 132 lose 10,723f in total, 66 gain 2,929f and four tie. The ten largest losses sum to 4,047f, only 52% of the net gap. Even perfect parity on those ten leaves 3,747f to find.

### The ten largest losses

| R | Room | v8 / WR f | Lost | First thing to test |
|---:|---|---:|---:|---|
| 158 | Botwoon | 1,697 / 1,025 | 11.20s | Enter with enough Supers to front-load damage and still supply R161–162. |
| 96 | Bat Cave | 938 / 368 | 9.50s | Avoid the empty-ammo shelf farm by changing R93–95. |
| 82 | Hi Jump Energy Tank | 993 / 463 | 8.83s | Move tank pickup to the first pass. Count the full R80–82 loop. |
| 118 | Wasteland | 1,396 / 1,027 | 6.15s | Race an earlier PB and damage line with a healthier entry. |
| 117 | Red Kihunter Shaft | 1,509 / 1,141 | 6.13s | Enable the two-blast descent while reserving one PB for R118. |
| 163 | Draygon | 3,313 / 2,966 | 5.78s | Test richer turret and spark setups. Keep Blue Suit and health for R165. |
| 127 | Red Kihunter return | 1,443 / 1,121 | 5.37s | Shorten the bomb approach and wall kicks. Check the return climb separately. |
| 53 | Phantoon | 2,975 / 2,665 | 5.17s | Separate eye-door stock, first opening, damage cycles and drop sweep. |
| 58 | Attic | 1,153 / 871 | 4.70s | Test the early PB kill order and follow the stock cost to Bat Cave. |
| 173 | Red Fish | 926 / 649 | 4.62s | Pay for the minimum refill that still skips the ship after R174. |

### How to read the diagnoses

The CSV gives each visit one first investigation. **Stock** includes ammo, energy and pickup order (55 visits, +3,673f net). **Move** covers line, speed and landing (74, +1,670f). **Trick** tests technique availability or execution (37, +1,421f). **Fight** includes patterns, kill time and drops (16, +1,135f). **Door** checks handoffs and timing cuts (20, −105f). These totals group the work. Several causes can affect the same visit. No frame has been assigned solely to RNG.

- Tape boundaries use the first settled target frame (`gs=8` and `door=0`). `v8_ledger_f` preserves the original skill duration. R73, R86 and R89 ran 30, 446 and 48 frames into their successors. **Ice Snake R86 is 371f vs 418f**, and Ice R87 is 665f vs 654f. Together they win 36f. A standalone 817f Snake optimization would chase the wrong problem.
- `v8_dwell_f` includes freezes, pickups, lag and waits before the final transition. `v8_still_f` counts consecutive unchanged positions, including forced stops. `v8_path_px` sums successive wrapped XY distances during dwell. `v8_px_per_f` divides that distance by dwell. `moving_px_per_f` averages path length over intervals when XY changes. Dwell includes the initial position sample, so moving + still + 1 = dwell. Path is rounded to the nearest pixel. Use moving speed alongside path length and wait time. The video does not give subpixel velocity or enemy state.
- Video cuts use the ordered route as a guide, then the final dark-to-light ramp into each room in the 60 fps game feed. Recheck elevators, flashes, water transitions and Ceres visually. `wr_start` and `wr_end` are zero-based video frames, `wr_video_s` is the start in seconds. Treat ±15f as a review band (66 visits). This rule helps prioritize video review. The uncertainty varies by cut. Check adjacent totals whenever a cut is ambiguous.
- E/M/S/PB means current energy, missiles, Supers and Power Bombs. Human values are estimates from HUD digits sampled around the transitions at six-frame intervals. Pickups or early shots can fall on either side. Use the linked video before enforcing a budget. Route requirements and `owner` identify the expected trick and current Python callable. They do not prove the winning buttons used that trick.

## Execution order and acceptance criteria

### 1. Recover the lost Norfair stock · R79–104

1. **R95–100 cost 965f.** In [Bubble Mountain](../../routes/kpdr/norfair/_to_bat_cave_mid.py) a Super picked up at +429f is spent at +569f. We leave M0 S0 against about M12 S2. [Bat Cave](../../routes/kpdr/norfair/speed_return.py) takes the shelf farm at S<1 and M<5. R96 gains 267 still frames and 384 px over v7. R96–97 regress 694f and lose 681f to the record. Search R93–95 shot choices and drops for S≥1 or M≥5.
2. A fresh ROM check reproduced R96 **938f at E282 M0 S0 vs 425f at E264 M2 S1**. The alternate bank also has R97 at 721 vs 868f, then R100 at 725 vs 598f. These are different entries. Require a win including acquisition cost through R100, then check PB at R117 and drops at R123. Keep R103's 15-missile route (−202f there) unless a 20-missile alternative wins the whole chain.
3. **R79–82 cost 622f.** First Super spend in Business Center is +709f vs about +582f. In [Hi-Jump entry](../../routes/kpdr/kraid/collect_hijump.py) compare the Sova kill and three missiles with picking up the tank outbound. Today [the return](../../routes/kpdr/kraid/return_hijump.py) has a 399f stop. WR uses a PB on return. R80 wins 180f, R81 loses 137f and R82 loses 530f, a **487f** loop loss. Try the order on a copied profile with the earlier max-energy change. Verify the gray door, boots, tank, Ice entry and no unintended pack.

### 2. Keep Supers from Kraid through Draygon · R133–165

- [R146–147](../../routes/kpdr/tas_rooms.py) are a supply problem even though they lose just 61f on this tape. R146 starts S4, reaches S8 and spends three after pickup (+155, +181, +201f). Its floor is relative to entry. R147 stalls at waypoint 64/156 and spends two more in fallback. WR goes S6→10 and keeps them. Try guarding the post-pickup count and clearing without those five shots. After the R149 and R155 costs, target S6 at Botwoon from the original entry. Verify both doors and score to R165.
- **Fix the R146 failure before banking downstream wins.** On the later natural E124 M7 S1 PB4 entry, normal and wide attempts both stall at 284/287. Both return the exact original emulator hash and session frame. [The follower](../../routes/skills/tas_follow.py) already restores. Inspect the last shots, enemy/gray-door state, ammo selection and lag at the furthest waypoint. Search a live finish from there. The fallback takes 1,887f vs 448f on the E118 M7 S4 PB4 pass-1 entry at the same (1496,139) pose 18. On pass 1 the +0/3/7/13f probes take 448/455/453/455f and exit S5/5/7/8. Offset checks alone miss the natural failure. Also test the low-ammo predecessor.
- [Botwoon](../../combat/botwoon.py) starts E56 M1 S1 PB3 against about E75 M6 S8 PB4. WR spends five Supers at roughly +294…378f. First energy increase is around +618f vs +1,171f here. Time emergence, damage, last hit and loot separately. ROM probes reproduced 1,697f on S1 and 1,473f on the later E52 M13 S4 entry. The latter saves 224f but the R146 fallback alone costs 1,439f. Require S≥3 leaving Botwoon and verify the two Super spends into Draygon.
- [Draygon](../../combat/draygon.py) already leaves Blue Suit at E150. Test better turret and spark timing with the alternate ammo. Protect the [R165 spark](../../routes/kpdr/maridia/prkd_return.py) (533f, −573f vs v7). E118 is the current gate, E152 the preferred fight bonus threshold. Track post-spark HP to R173. We leave E35 vs about E66.

### 3. Remove the late refill penalty · R166–185

R170–174 cost 795f. Compare a healthier spark exit, R171 health pickup, R172 direct climb vs diagonal spark and the Red Fish pipe as one window. The pipe takes 327f and turns E29 S1 into E89 S4. R174 spends one Super. [The Gunship skip](../../routes/kpdr/tourian/entry.py) requires **E≥65 and (S≥3 or S≥2 with M≥5)**. With that spend and otherwise unchanged stock, R173 must leave S4 at M2, or S3 at M≥5.

The later 674f Red Fish saves 252f but exits E72 M2 S1. R178 ROM probes reproduced **514f** on E89 M2 S3 and **1,515f** on E72 M2 S0. The two visits alone cost **749f more**. Require the direct crossing and a faster sum through the first Metroid room, including ammo and health after the clear.

### 4. Route health and bombs through Lower Norfair · R105–132

- R105–114 lose 381f. Try leaving [Fast Pillars Setup](../../routes/kpdr/norfair/lower_norfair_gauntlet.py) with PB≥4 vs three today. [The gauntlet](../../routes/kpdr/norfair/prkd_gauntlet.py) spends a PB in Worst Room and loses 50 health vs no visible loss on WR. The remaining technique gap is a clean pirate climb. Measure the damage line against a dodge through the shaft.
- R115–121 lose 1,078f. At R117 PB2 misses the PB≥3 branch. We use one at +1,082f vs approximately +576 and +792f on WR. Keep a third for R118, where the fast shaft search found no hit and the blast is about 99f later. Preserve the R119 echo clear (−78f, S10). R120 regressed 138f with 155 extra px and only three extra still frames. Test the 357f sprint in place of the 497f line.
- [Ridley](../../combat/ridley.py) wins 30f despite M4 S9 PB0 vs about M20 S10 PB4. Protect the kill, drops and direct R123. On [escape](../../routes/kpdr/norfair/prkd_escape.py) R126–127 cost 595f. Move the Wasteland PB earlier (+306f vs about +210f) and shorten the return kick setup (R127 +144 px vs v7 at equal still time). Race the R130 damage line from a higher-health leave (E97 vs about E164). Score to the R133 entry including all healing.

### 5. Win back the lead at Wrecked Ship · R44–78

- R44 loses 188f preserving health. Try a faster contact line with R45 Super drops and R51 conservation. Keep the R48 Moat CWJ and missile. [R52](../../routes/kpdr/wrecked_ship/ws_basement.py) spends three missiles and a PB vs one Super. [R53](../../routes/kpdr/wrecked_ship/phantoon_fight.py) starts E57 M7 S1 vs E152 M13 S2 but leaves S5 vs S1. Race R44–56 and check the fights with comparable stock before blaming the first pattern.
- [R58 Attic](../../routes/kpdr/wrecked_ship/gravity_run.py) already gained 376f over v7. Race an earlier PB and check the price into Gravity and [R66 Kihunter](../../routes/kpdr/wrecked_ship/ocean_return.py) (+202f, E20 vs E50). Test a faster direct crossing if health permits. Verify the resulting Norfair stock through R100.

### 6. Protect the bookends and finish the smaller losses

Lock cumulative times at R44 and R202 on each candidate. Preserve the R185–188 Metroid clears (−376f), R192 direct exit, [R195 Ice Zeb Skip and fight](../../combat/mother_brain.py) (−57f) and R196–202 escape (−274f). [R191 Baby Skip](../../routes/kpdr/tourian/searched.py) already works without Space Jump. Investigate +143f by separating approach and wake from the 617+72f camera waits. On movement rooms, rank remaining losses after every accepted chain. Search the exit and next entry together using [door and beam scoring](../../routes/skills/beam.py), [TAS following](../../routes/skills/tas_follow.py) and [local polishing](../../routes/skills/polish.py). Include the predecessor's actual carry speed, subpixel position, pose and equipment. Confirm the successor settles on the intended side.

## Milestones and regression policy

These checkpoints set budgets. Actual gains require replay. Score each accepted full tape once. Overlapping experiments above cannot be added together.

| Milestone | Maximum internal ledger | Net saving from v8 | Acceptance |
|---|---:|---:|---|
| Recover regressions | 152,100f · 42:15 | 1,415f | R96 stocked, R146 fast on both natural entries, R178 direct. Verify downstream gains. |
| Resolve the middle | 148,500f · 41:15 | 5,015f | Show segment gains through R132 and R178 with no unpriced refill, fallback or lost spark. |
| Pass the matched interval | Compare at pose, ≤145,080f | 7,795f on matched clock | Recut the candidate at boarding, then check the lead exceeds measurement uncertainty. |
| Retain the project target | ≤144,899f · under 40:15 | 8,616f on ledger | Two distinct natural RNG trajectories, each with full power-on proof and independent audit. |

Matching the record across R45–178 (93,034 → 84,409f) while preserving both ends and the same launch would save 8,625f, leaving **144,890f** on the ledger. That is only ten frames under 40:15. Seek margin in the smaller movement rooms. If launch duration changes, recompute the two clocks independently.

**Why check individual losses?** v7 pass 3 → v8 pass 1 gained 3,476f on 56 visits and gave back **2,010f** on 54. The other 92 were unchanged. That gave away 58% of gross gains despite improving 24.43s overall. Review all nine losses of a second or more first. The Wave segment regressed 546f.

On those 54 slower visits the net additions are **1,327f moving, 623f stationary and 60f in transitions**. The split identifies which part changed. For example R171 takes a longer line, while most of R173's regression happens stationary. These are differences between our tapes. The WR comparison only supplies total visit time and visible evidence.

| Visit | Δ vs v7 f | Moving Δ f | Still Δ f | Transition Δ f | Path Δ px | Moving px/f v7 → v8 |
|---|---:|---:|---:|---:|---:|---:|
| R96 Bat Cave | +540 | +272 | +267 | +1 | +384 | 3.30 → 2.18 |
| R97 Speed Booster Hall | +154 | +47 | +107 | 0 | +43 | 5.61 → 5.24 |
| R120 Plowerhouse | +138 | +134 | +3 | +1 | +155 | 4.61 → 3.15 |
| R117 Red Kihunter | +131 | +117 | +14 | 0 | +86 | 2.85 → 2.61 |
| R79 Business Center | +121 | +97 | +26 | −2 | +85 | 2.35 → 2.17 |
| R171 Crab Shaft | +114 | +113 | −3 | +4 | +286 | 3.65 → 3.25 |
| R173 Red Fish | +103 | +21 | +82 | 0 | +41 | 2.89 → 2.84 |
| R147 Warehouse Kihunter | +86 | +75 | +11 | 0 | +74 | 4.44 → 3.24 |
| R127 Red Kihunter | +76 | +75 | 0 | +1 | +144 | 3.07 → 2.99 |

### What must pass

1. **Before coding** use a copied profile and stem. The [v8 profile](../../policies/route_profiles/prkd_v8.json) dispatches 202 visits through 201 targets in 70 modules. The [contract tests](../../tests/test_leg_plan.py) check graph edges, loadout changes, callable ownership, route order and forward/reverse skill indexes. Of 34 catalog skills, 19 are green and 15 partial. Reusable execution across entries remains unproven for partial skills. A source-prefix replay alone proves no skill invocation.
2. **For a proposed trick** keep the natural predecessor, at least one changed upstream leave, and the failed example. Record attempted branch, success/fallback, inputs, entry and exit resources, room/door, pose, speed and times through the affected successor. Cover Moat CWJ and missile, both mockball gates, pirate damage, two-blast descent, echo clear, Kraid return, Botwoon stock, Blue Suit carry, Baby Skip and Ice Zeb Skip. Include a case on either side of each stock or HP gate using real leaves. Recheck shared KPDR legs when their owners change.
3. **For RNG** log entry `$05E5`, first opening or emergence, first hit, kill, pickup times, loot, exit and downstream cost. Compare old and new skills on the same inputs to the room. Group natural entries by stock and pattern for Phantoon, Kraid, Botwoon, Draygon and farms. Report sample count, median, worst, fallback count and failures. Use +0/3/7/13f only as stress probes. A route starts immediately, without RNG padding or RAM writes. A favorable pull on one entry earns no projected saving.
4. **For a candidate tape** run the comparator below. It checks the tape hash, route, settled visits and boarding. `--check` flags any slower total, any visit losing ≥60f, or any of the ten route segments losing ≥60f against the selected baseline. Inspect smaller losses together. Explain any intentional trade in the affected window with before/after resources and measured net time. Reject broken doors, missing pickups, new detours or lost required tricks regardless of total. Keep the prior bank intact.
5. **For promotion** rebuild the changed suffix from the real predecessor. Compare to the last accepted tape and v8. Require [Clean](../CLEAN_TRACK.md) power-on proof, matching credits snapshot, zero loads, writes, deaths, illegal directions or detours, then [independent vanilla audit](../SPEED_SPLITS.md#v5-through-credits) on each final trajectory. Keep proof, split report and regression exceptions with the stem.

### Reproduce

From repo root with the venv active. The CSV and profile check need no VOD. Tape comparisons need local stems and cached `review trace` telemetry. At whole-run verification time create missing traces with `python -m super_metroid.review trace "$CANDIDATE"`. Use existing row states while iterating.

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
G=snes/super_metroid
B=$G/recordings/speed_benchmarks
V8=$B/prkd_v8/prkd_v8_pass1_clean
V7=$B/prkd_v7/prkd_v7_pass3_clean
python "$G/scripts/tools/prkd_room_compare.py" --wr --stem "$V8" --baseline-stem "$V7"
python -m pytest "$G/tests/test_leg_plan.py" -m "not ml" -q
```

For a distinct new stem set `CANDIDATE` to its path without extension. The report goes to `recordings/review/<stem>/prkd_wr.{md,csv}` even when the review check fails. The human cuts are fixed. The review notes always describe v8 pass 1.

```bash
python "$G/scripts/tools/prkd_room_compare.py" --wr --stem "$CANDIDATE" --baseline-stem "$V8" --check
```

For offset testing use the bank loop (the envelope tool was deleted 2026-12-16):

```bash
uv run python -m super_metroid.splice bank chain prkd_v8_p1_rows 146 146 --offsets 0,3,7,13
```

The former v3–v7 campaign and original fastcore measurements are in this file at revision `7952fba`. See [build speed notes](../research/build_speed_notes.md) for the historical benchmark.
