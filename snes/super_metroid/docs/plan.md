# Super Metroid plan

Goal: a Clean any% KPDR run (power-on, zero state loads, zero RAM writes)
under one hour from Ceres control to Ship, on legs that also serve Map Rando,
voice play and "start from anywhere". Verified results: [STATUS.md](STATUS.md).
Architecture decision: [ADR 0010](adr/0010-route-of-legs-compiled-to-a-tape.md).
The V5–V9 working notes are archived in
[`research/plan_v5_v9_archive.md`](research/plan_v5_v9_archive.md).

## PRKD v12 · sub-41 plan · 2026-12-17

Record: v11 pass 2, **150,586f matched (41:49.77)**, WR gap +5,505f. Sub-41
matched is ≤147,599f: **−2,987f (−49.8s)**, about 4× what v9 pass 1 → v11
pass 2 gained (−785f). The v10 roadmap budgeted −3,900f and landed about a
fifth of it; room wins were lost to economy and boss RNG in the chain. Gap
report: `recordings/review/prkd_v11_pass2_clean/prkd_wr.{md,csv}`.

We lead by 604f at R34, lose +5,943f over R45–R183, and win back 445f in
Tourian. The loss has two root causes:
- **Missiles.** From R58 to R121 we carry M0–M4; the record carries M6–M20
  and picks drops up on the way (M4→M14 over R63–R86). Every Norfair door,
  Sova and stock stop pays for it (R74 R79 R80 R82 R83 R93 R95 R100: +1,278f).
- **Energy into the Lower Norfair escape.** We leave Ridley at E136 and reach
  R126 at E60; the record leaves at E196, farms R123 to E251 and reaches R126
  at E164. The low-HP lines in R126/R127/R130/R131 cost +971f.

| Window | Rows | Gap vs WR | Budget | Levers |
|---|---|---:|---:|---|
| W1 Wrecked Ship | R45–R63 | +579 | −250 | Attic spends 7 M + 6 S, record uses PBs and keeps M4 (R58 +182); R52 one-Super eye (+211) once Norfair has missiles |
| W2 Upper Norfair | R64–R104 | +1,683 | −700 | Fish missile drops on the way (R66, R74, R79, R83, R86); R80 Sova without missiles; R83 +171 and R93/R100 +99 each vs v10 |
| W3 LN, Ridley, Kraid | R105–R143 | +2,430 | −850 | Fish Ridley and R123 drops to E≥155: R130 damage boost (−144), R127 (+322), R131 (+127); R117 shoot-on-the-move descent (+259); R109 PB drop (+121) |
| W4 Maridia | R144–R165 | +1,209 | −600 | Botwoon lab (+652; v10 did 1,386f, +291 better); Draygon missile cycles (+369); R152→R153 boost (−102) |
| W5 Tourian | R166–R202 | +42 | −350 | R172 crab spark (−239, fish R166's drop to E≥88); R166 scored with R167 (−31); R191 (+145); R189 Hopper; MB phase |
| Movement sweep | all | +2,341 in 60 visits | −250 | Beam / TAS-follow on the 20 largest `move` visits, chained with their window |
| **Total** | | **+5,505** | **−3,000** | 147,586f ≈ 40:59.8: no margin |

Order:
1. Fork `prkd_v12_rows` from `prkd_v11b_rows`. Build the economy table
   (process item 2) first: W2, W3 and W5 all pay for gates.
2. One drop-fishing chooser (process items 1 and 3): shot or kill timing
   scored by frames plus the economy price of the drop. W2, W3 and W5 use it.
3. Labs from saved entries of the v10, v11 and v11b banks, in parallel, no
   chaining: Botwoon, Attic ammo, Ridley + R123 drops.
4. Chain front to back by window. Accept a window when its dry chain through
   the window's boss beats the bank and `bank diff` shows no gate crossed
   for the worse; then `--write` it and start the next from its real exit.
5. `bank assemble`, audit, video. Checkpoint: sub-41:30 (≤149,399f, −1,187f)
   after W3 is on track; below that, stop and re-plan.

## PRKD v11 · 2026-12-16

Owner review of the v10 video: v10 kept v9's rows, so fixes made since never
reached the tape. v11 re-chains from R017 (the earliest changed row) with
current code into `scratch/prkd_v11_rows` (`policies/route_profiles/prkd_v11.json`,
logs `recordings/speed_benchmarks/prkd_v11/`).

Fixes in v11, each measured on a dry chain from the v10 leave:
- **R017 Morph Ball → R018 Construction Zone:** the morph TAS follow now
  touches the door rising at y≈622 (TAS wall-kick off the door frame), so CZ
  is entered on the block row. R017–R020 2,679f vs v10 2,697f (−18f, all in
  R019/R020; R018 itself is TAS pace, WR −37f). A beam-only R018 ran 381f.
- **R035 Early Supers:** kill the slot-5 flyer before the pickup, then a
  zero-damage chute exit (falls back to the 15-HP exit). 1,118f, E139→139
  (v10 1,199f at −10 HP). Ends the missed diagonal shot and missed jump.
- **R044 Alpha PB:** `min_exit_hp` default 30 → 50. From E67 the old default
  took both Boyon hits and left E47, so Phantoon fought in its low-entry mode
  (R053 4,930f, +1,955f; R034–R053 +1,612f vs v10). With 50: one hit, 904f
  (−107f vs v10), Phantoon at E57, 3,425f exiting E199 M15 S4 PB3 (v10: 2,975f
  exiting E102 M4 S5 PB5; Phantoon swings with RNG and now fights for drops).
- **R053 Phantoon search width:** on v11's real entry (E57, RNG after R052
  0x5315) the 160-wide doppler beam found its first clean kill at f=2,595
  (room 4,036f, +1,061f vs v10). Same entry, width 320: kill f=1,346, room
  2,720f (E120 M8 S3 PB5); width 640: 2,788f. Not monotone, so
  `PhantoonSearchConfig.width` is 320 and `race_widths=(160,)`: the live fight
  plans every width and plays the earliest kill (~2x search time, ~3.5 min).
- **R158 Botwoon:** the post-kill sweep kept going only until the east wall
  opened, leaving a Super and three Missile drops on the path (owner saw it).
  `BotwoonFastConfig.harvest_after_wall` sweeps every drop to capacity until
  `harvest_until_dt` (420). R158 +69f but exits M13 S6 (v10 M7 S5); R158–R165
  8,120f vs 8,115f.
- **Video:** `review video` is now 1280x896, game 4x + 256 px strip (20%):
  run clock, pace vs the PRKD WR room table, room time vs WR, an 8-split window
  vs WR, and a scrolling input roll instead of the pad
  ([VIDEO_REVIEW](VIDEO_REVIEW.md#strip)).

- **R106 → R107 hatch trap:** R106's door leg settled with Samus falling back
  into the closing Spiky Platforms hatch (x=36, stuck); R107's run-up timed out.
  R106 now passes `ready=_runs_east` to `play_door_leg`.
- **R132 Bubble Mountain door leg:** from v11's entry (E72 M6 S2 PB4, RNG
  0xF41E) the width-200 door beam found 0 hits and stopped the chain. Width
  400 / per_cell 30 / 260f finds the door at 125f with no damage (room 740f).
  `play_prkd_bubble_direct_to_farm` now runs both specs and plays the fastest.
- **R178 Landing Site Gunship skip:** the first full chain (152,818f, +1,077f
  vs v10) reached Landing Site at E69 M4 S2, one Missile under the old
  "S2 needs M5" branch, and refilled at the ship (1,517f; R179 +103f). R181's
  red door always spends one pre-selected Super, so Missiles are not used
  before Metroid 1. The skip now needs only E≥65 and S≥2. From that entry R178
  takes 501f and R178–R202 30,796f (−1,012f), and the Metroid drops refill Samus by R188.

Measured while chaining, not taken:
- **R158 Botwoon with the committed (HEAD) fight code** from v11's R158 entry: R158
  1,586f (−48f) but leaves M4 instead of M8. Draygon then exits M0 and R165
  Colosseum costs +137f, so it is 32f worse by R178. The drop sweep stays.
- **R152 → R153 boost (+102f vs v10 over the two rooms):** v11's climb lands on
  the corridor at x=349 with vx=0. No sc=4 boost enters Fish Tank spinning
  upward (75/110 tries peak at sc=3; the rest enter too low or with vy=0), so R152
  takes the fallback door leg and R153 the slow climb. A lookahead over 10 climb
  hits gained nothing, because they all land in the same place. Next: a climb
  goal that keeps run speed on landing, or test R153's own `_run_sc4_full`
  inside R152's lookahead instead of the 18-frame height proxy.

**Status / next action:** v11 pass 1 is proven and audited, and v10 stays
the record by 65f. `prkd_v11_rows` is R1–R16 from v10 and R017–R202 re-chained
with current code. `assemble_v11.py --bank prkd_v11_rows --name prkd_v11_pass1`:
151,806f ledger (42:10.10, ≈41:59.43 matched), 173,765f power-on → credits,
0 loads / 0 writes / 0 deaths, all leaves match. Independent audit PASS
(snapshot `58cc4293a3e7…`, `audit_prkd_v11_pass1.log`). Video
`prkd_v11/prkd_v11_pass1_clean.mp4` (new strip, `--base-label v10`; the
base pace now shrinks, then drops its label, so a long label no longer runs
into the WR pace). At 15:00 v11 is 12.4 s ahead of v10; R123–R202 gives it back.
Against v10 by stretch: R1–R53 −366f, R54–R121 −97f, Ridley −184f,
R123–R141 +344f (R127 +113, R130 +126 at −30 HP, R132 +81), R158 Botwoon
+248f, R163 Draygon +86f, Mother Brain +143f (RNG; every run so far lands in
14,677–14,877f). Next, in order:
R152→R153 boost (−102f, see below), R130 zero damage, R119 entry HP (R117
−50 HP at E65 → R119 +131f), then the upstream leaks R083 Zeela Super farm
(+171f), R093 Cathedral fast line (+99f), R100 Bat Cave stock (+99f), R027
Bomb Torizo (+68f). Fixes after R178 re-chain in ~25 min; earlier ones
re-chain the tail, where the boss rooms swing.

Tried, not taken:
- **R031 Green Pirates Shaft zero damage:** the Missile zigzag (Missiles armed,
  shots on a period) gets 2 hits at best (531f to the door touch, vs the TAS
  line's 536f room including the transition); the clean zigzag
  (`play_prkd_green_pirates_clean`) always takes 3 hits and falls back. The
  v10-era 0-damage probe took 753f (+217f). The HP it saves is what R044's
  second hit spends, so R044's floor covers the Phantoon cascade instead.
- **R039 zero damage (`play_ghz_to_noob_clean`):** 1,012f and still −50 HP
  from this entry (v10 680f, −40).
- **R045 Cacatac:** below 50 energy its drop is energy, so the skill now tries
  an energy grab at E45–49; the search found no kill line in 320f from E47.
  At E57 the Super grab also found none in 320f. The 600f variant
  (`play_prkd_caterpillar_super_to_elevator`) takes it: R045 1,394f (+241f),
  R052 Supers the eye (591f, −180f), Phantoon 3,340f exiting E172 M7 S5 PB3.
  R045–R053 9,101f vs 9,129f without it (−28f) but 8 fewer Missiles and 27 less
  energy out of Phantoon; on 2026-12-15 the same trade netted +702f by R101
  (Bat Cave farming). Not in the v11 chain; to test: chain R045–R101 both ways
  from v11's R045 entry.

### PRKD v11 pass 2 · 2026-12-16

Bank `scratch/prkd_v11b_rows` (v11 R1–R114, re-chained R115→R202), stem
`recordings/speed_benchmarks/prkd_v11/prkd_v11_pass2_clean`.
**R1–R202 151,226f (42:00.43 ledger), −515f (−8.58s) vs v10 pass 1, −580f
vs v11 pass 1.** Power-on proof: 173,185f to credits, 0 loads, 0 RAM
writes, 0 deaths, every leave matches. Independent audit: see STATUS.

- **Wasteland folded in.** R115 Worst Room takes a clean top line first
  (guide via y≈330, `no_damage`, 350f to the door): 983f at E115→115 where
  v11 fell back and took 50 HP. R117 Red Kihunter plays zigs 2+3 as one leg
  when zig 3 alone fails (rollout lookahead). R118 then has E≥100 and rides
  the Kzan boost: 1,164f (v11 1,397f). R115–R135 −423f.
- **R191 Big Boy:** the wake search ranks its first three wake lengths by the
  frame the skip settles, not by wake length (from v11's entry 1,730f vs
  1,733f; from v11b's entry 1,682f).
- **R201 escape Parlor:** six finish seeds instead of two (−25f over
  R201+R202 from v11's entry). From v11b's entry the finish found no route
  and fell back: R201 735f (+21f vs v11).
- **Swings with RNG, not code:** Mother Brain −113f, Draygon −86f (exits
  E187 vs E155), Metroid rooms ±40f.
- **Infeasible, documented:** R126 Wasteland return speedball (our shaft exit
  never builds the speed counter past 2); R179 blue through the Parlor wall
  (blue is lost at the hump).
- **Still open (priced, not fixed):** R172 Everest crab spark −239f needs
  E≥88; v11b reaches R171 at E72 and R166's Mochtroid scoop finds no +20
  drop from this entry even with waits to 60f (tried, reverted). R166→R167
  are coupled: R167's blue sprint depends on R166's door arrival (v11 136f →
  R167 386f; v11b 158f → 463f), so R166 should pick its hit by R166+R167
  frames (+31f here). R130 still leaves E30. R189 Hopper's second beam leg
  took 511f to a goal (room 300f; v8 286f).

## Start here next session

### Super Norfair v1.1 — HELL Mode RBO (updated 2026-12-13)

- **Setup & verified 4 MiB ROM:** Installed updated `Super Norfair-v1.1.ips` (`1,186,425` bytes, `sha1=c0675641...`) into `roms/patches/Super_Norfair-v1.1.ips`, rebuilt `roms/SuperMetroid_SuperNorfair.sfc` (`4,194,304` bytes / 4 MiB, `sha1=3bf91061c853398951cf12f5aaaf5f5e9266d57c`), and updated [setup_super_norfair_rom.py](../scripts/setup_super_norfair_rom.py) and [super_norfair_rbo_route.json](routes/super_norfair_rbo_route.json). Verified updated GT Code at `$AA:FA00` / SMEDIT-editable table `$AA:FA80` (`items=0xF336`, no longer grants Varia Suit `0x0001` or Screw Attack `0x0008`).
- **Verified power-on Clean tape (rows 0–46, `34,235f` / `569.65s`):** `recordings/speed_benchmarks/super_norfair_rbo_v1/super_norfair_rbo_r046_clean.{npz,json}` — `0` RAM writes, `0` state loads, `0` illegal opposing D-pad, `HEAT: HELL ($09EC=7)` and strict RBO boss order (`Ridley -> Draygon -> Phantoon -> Kraid`, `0` bosses killed) verified bit-exact from power-on. Completes Act 1 Crateria/Blue Brinstar (Morph, 10M, Gunship refill, Bomb Torizo/Bombs, Terminator E-Tank `199 HP`), Act 2 Brinstar (Early Supers `5S`, Charge Beam, GHZ Zebbo `+20E`, hitless Noob Bridge Cacatac bounce Super refill to `5/5 S`, Sloaters Energy Recharge `199/199 HP`, Bat → Below Spazer → Glass Tube → Warehouse Elevator), and opens Act 3 Upper Norfair (Business Center Sova `#1` `+20E` lookahead harvest, Hi-Jump E-Tank `299 HP`, Hi-Jump Boots `0x0100`, Hi-Jump Missile Pack `M=5/15`, returning to Business Center `0xA7DE` at `E=77/299`, `M=5/15`, `S=1/5`).
- **Next:** From `row046_leave.state` (`0xA7DE`, `E=77/299`, `M=5/15`, `S=1/5`, Hi-Jump Boots), climb Business Center to **Ice Beam** (`0xA815` green door using `S=1` -> `0xA890`, or Sloaters refill / Sova `+20E` harvest as needed), then Upper Norfair (**Speed Booster** with 0-energy shinesparks, **Wave Beam**, **Norfair Reserve**, **Crocomire E-Tank + Power Bombs** or Red Tower Alpha/Beta PB + Spazer) and Acts 4–8 (Ridley → Draygon → Phantoon → Kraid Last → Tourian; remember to **freeze Baby Metroid for free Baby Skip and never kill it**). Details: [ROUTE_SUPER_NORFAIR_RBO.md](routes/ROUTE_SUPER_NORFAIR_RBO.md).

### Map Rando — AGY work plan (2026-12-12)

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

**Next, in order:**

1. **One chooser.** `race.best_line(session, {name: play}, cost)`: play each
   alternative on a rollout from the live frame, score frames plus an economy
   price, replay the winner's recorded buttons (no second search on the real
   session). Then convert the clean-first `try/except TimeoutError` chains
   (172 in `routes`+`combat`) and inline `RolloutSession(env)` lookaheads (72)
   as each room is touched. Start with R115 and R117, priced by R118's gate.
2. **Economy table.** One place for the thresholds rooms pay for: R118 E≥100
   (Kzan boost), R172 E≥88 and spark timer ≥35 (crab spark, −239f), R178
   E≥65 S≥2 (ship skip), Kraid E≥56 (pit rise), Phantoon E<50 (low-entry
   line), E<30 (all drops become Energy). Skills read their gate there;
   `bank diff` flags an exit that crosses one.
3. **Drop fishing, now allowed.** R166 Halfie scoop can wait for a +20 drop
   into R172's E≥88; R130 Three Musketeers leaves E30 and decides Kraid's
   economy. Price each through the chain (`bank chain` to R202).
4. **Skill registry and what only it keeps alive.** 91 of the 265
   `route_policy._SKILL_SPECS` entries are in no profile (29 more are named
   by tests or `prkd_route.json`). Drop the unused entries, then delete the
   functions nothing else calls. Still unreachable from any entry point and
   awaiting the owner: `generalist/` (ADR 0009), the `direct_weights` demo,
   env bridge and VOD compiler (`circuit_compiler` is live), the human-tape
   recording scripts in `scripts/tools/`, `dev/*_dev.py`, `demo/`.
5. **File size.** `routes/kpdr/maridia/prkd_return.py` is 2,035 lines (over
   the soft max); 12 more are over 1,500 (`combat/*` bosses, `splice/route_policy.py`,
   `review/vod_trace.py`, `routes/skills/beam.py`). Each Wasteland/Maridia
   room skill carries its own probe-era fallbacks; item 1 removes most.
6. `routes/super_norfair_rbo/` holds 48 unreferenced `play_*` functions;
   that hack's owner decides.

## Commands

The bank loop, proof and audit: `AGENTS.md` → Commands. A script that starts
a beam search (directly or through a skill) must guard its body with
`if __name__ == "__main__":`; the pool uses `spawn` and an unguarded probe
respawns itself until the box hits load 100.
