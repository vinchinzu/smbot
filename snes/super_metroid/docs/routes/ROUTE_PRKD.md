# Route plan: Any% PRKD (ShinyZeni 40:22.01 reference)

For v8 pass 1 use the [matched record comparison and plan](PRKD_SUB_WR_PLAN.md)
and [all 202 timed visits](PRKD_WR_ROOMS.csv). The leg estimates and older second-run comparisons below serve as historical references.

Machine-readable route data object: [`prkd_route.json`](prkd_route.json).
Local VOD reference (gitignored): `refs/yt_reference/NmMx9s-77Qo/` (`segments/prkd_paths.json`).
The second run, `refs/yt_reference/dbDYK6db_uo/`, follows the same 202 legs
and provides SNES-12 button seeds and room RTA targets in `dataset/per_leg/`.
The WR timing corrections for legs 78, 100, 150, 188 and 195 come from its
own ticker. The WR Mother Brain time (leg 194) is a 243.5s video estimate
from fade-in to the first escape door. The ticker holds the MB1 glass-break
sub-split through that exit.
Architecture model: [ADR 0010](../adr/0010-route-of-legs-compiled-to-a-tape.md) · Tech catalog: [TECH_TREE.md](../TECH_TREE.md) · Existing spine: [ROUTE_KPDR.md](ROUTE_KPDR.md).

## PRKD v1 opening

[`prkd_v1`](../../policies/route_profiles/prkd_v1.json) uses the 202 ordered
legs in the reference plan. The opening reuses 37,075 frames from the pinned
V10 credits tape through the Early Supers entrance. The next seven legs collect
the Super pack, skip the Bridge Missile, spend one Super at the Dachora door,
take the lower Big Pink Missile and Charge Beam, and climb Red Tower to Hellway.
The compiler checks the collected item and beam masks and resource capacities
at every leave. Replay checks the ordered room crossings and the same loadouts.

The banked `speed_benchmarks/prkd_v1/prkd_v1_kihunter_clean` tape reaches
Crateria Kihunter in **50,919 frames from power-on**. It preserves the
47,358-frame `prkd_v1_red_climb_clean` opening and adds five searched legs.
Guarded replay verified all 46 crossings with zero state loads, RAM writes,
deaths, or detours. Both independent vanilla ROM audits matched the final
snapshot (`0fade3d8f0df…`, `kihunter_independent_audit.log` and
`kihunter_committed_audit.log`). The earlier
`prkd_v1_elevator_clean` tape (50,529 frames, snapshot `73108fc78ab8…`) stays
banked beside it.

The `speed_benchmarks/prkd_v1/prkd_v1_west_ocean_clean` tape extends that
opening to **48 crossings in 52,404 frames**. The build reused the first
50,919 controller frames byte for byte. Guarded replay of the full tape from
power-on matched every planned crossing and settled leave, with zero state
loads, RAM writes, deaths, or detours. The West Ocean snapshot is
`36836c43366d…`. Both independent vanilla ROM audits matched it
(`west_ocean_independent_audit.log` and `west_ocean_committed_audit.log`).

The `speed_benchmarks/prkd_v1/prkd_v1_phantoon_clean` tape (2026-12-03) runs
**53 crossings in 63,335 frames (17:33.85) from power-on**, out of Phantoon's
room with 189 energy, 10 Missiles, 0 Supers and 2 Power Bombs. It was rebuilt
from power-on rather than extended, because rows 40 and 45 changed to take
enemy drops ([why](#supers-and-energy-before-the-wrecked-ship-2026-12-03)).
Every row from 40 to 53 matched its saved-state probe to the frame. The
harness proof reports zero state loads, RAM writes, deaths and detours, with
every planned crossing and settled leave matched. The endpoint snapshot is
`33f617b1b904…`. The independent vanilla ROM audits have **not** been run on
this tape: the owner's rule keeps both audits for the whole-run proof. The
West Ocean tape above (48 crossings) is the last one audited.

Run from the repository root with the vanilla ROM and banked V10 tape present.
Row 0 is boot. Build rows 1–202 correspond to reference legs 0–201.

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy PYGLET_HEADLESS=1
uv run python -m super_metroid.splice policy build prkd_v1 --through-row 48 --no-checkpoint-seed \
  --stem snes/super_metroid/recordings/speed_benchmarks/prkd_v1/prkd_v1_candidate_clean
uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \
  --stem speed_benchmarks/prkd_v1/prkd_v1_candidate_clean
```

### Red Tower climb (leg 40, build row 41)

`red_tower/beam_climb.py:play_prkd_red_ascent` goes from the Noob Bridge leave
to the Hellway door trigger in **452 frames**, with no damage and no ammo.

- Two beam legs reach the ledge under y=600 (222f).
- The hatch under the top room must be open on arrival. A mid-air shot ends the
  spin, and with it the wall kicks, so Samus fires straight up from that ledge
  and climbs after the beam. The game deletes a shot 64px above the screen.
- The skill searches the firing frame from the live ledge. On this entry the
  first shot a climb can follow is after a 10f wait; earlier ones are lost.
- Reference: the runner's inputs, decoded from the VOD's controller display and
  shifted by up to 3f to follow the picture, take 469f from the same entry.
  Local tools: `refs/yt_reference/NmMx9s-77Qo/vod_input_decode/`.
- Tested on this one entry only. Other entry offsets have not been tried.

### Hellway through Alpha Power Bombs (legs 41–43, build rows 42–44)

The decoded Hellway and Caterpillar windows were tried from the settled
predecessor states with shifted start offsets. Neither room cleared with the
raw seed. The profile uses the existing live searches for both crossings and
chains the searched Alpha pickup and return as one room leg.
Build durations run from settled entry to settled leave. The VOD RTA
targets measure time within each room.

- **Leg 41, Hellway → Caterpillar.** The live beam search reached the door
  trigger in 325f and settled in 506f, preserving 19 energy and two Supers.
  The second VOD's room RTA is 228f.
- **Leg 42, Caterpillar → Alpha.** The searched descent fires one Super at
  the green door and settles in 435f. The second VOD's room RTA is 177f.
- **Leg 43, Alpha → Caterpillar.** The route collects the five Power Bombs
  and returns through the east door in 980f, including the 399f item message
  and the door transition. The Caterpillar leave is `(39, 1931)` with 19
  energy, five Missiles, one Super and five Power Bombs. The second VOD's
  room RTA is 641f.

### Caterpillar return climb (leg 44, build row 45)

The two-leg wall-kick search opened the shot blocks with Charge Beam and
reached the elevator pad in 636f from the Alpha leave. It boarded three
frames later and settled in Red Brinstar Elevator at `(128, 294)` in
1,250f. The leave retained 19 energy and all five Power Bombs. The second
VOD's room RTA is 968f.

### Elevator to Kihunter (leg 45, build row 46)

`alpha_pb_escape:play_elevator_to_kihunter_bombed`, the skill the V11 mainline
runs on its row 133, crosses in **390f** from the settled elevator leave to the
settled Kihunter room, with no damage. The elevator leave has the beam
selected and the VOD window has no Select presses, so the skill selects Power
Bombs itself. It jumps as the ride hands back control, morphs and lays the
Power Bomb in mid-air, and the live beam search climbs into the yellow ceiling
door as the blast opens it (first goal hit at 129f). The Kihunter leave is
`(373, 698)` with 19 energy, five Missiles, one Super and **four** Power
Bombs, with Power Bombs left selected. The second VOD's room RTA is 283f; the
build figure also counts the ride and the settle.

An offset sweep of the decoded window found no success (`elevator_exit_seed.log`,
start offsets -140 to -110f), so the profile uses the live search. Tested on
this one entry only; other entry offsets have not been tried.

### Kihunter to Moat (leg 46, build row 47)

`alpha_pb_escape:play_prkd_kihunter_to_moat` reused the V11 shaft climb to
break the shot blocks and reach the corridor in 263f. It laid one Power Bomb
within range of the yellow door, searched the rightward jump past the
Kihunter, and held dash through the hatch. The leg took **637f** from settled
entry to settled leave. The second VOD's room RTA is 444f. The Moat leave
is `(39.1875, 139)` with 3.4375 px/f of rightward speed, 19 energy, five
Missiles, one Super and three Power Bombs.

### Moat Missile and continuous wall jump (leg 47, build row 48)

`moat:play_prkd_moat_to_west_ocean` follows the inputs at 9:22–9:32 in the
second VOD. From the Moat leave, hold Right+Dash for **7f**, then add Jump
at `(62.1875, 153)` with 3.875 px/f of rightward speed. Samus collects the
Missile while descending in spin. The item box freezes her at
`(237.8125, 136)` and resumes with the same forward carry. Once control returns,
hold Right for **3f** and press Right+Jump without turning. The kick was
accepted at `(248, 154)` with 2.5625 px/f. At **4f** of coast it also reached
the east bank. The kicks tested at 0–2f and 5–8f missed.

The skill searches both press frames before playing them. It cleared when
called 0–7 dash frames after the natural room settle. At +8f Samus was past
the takeoff and the search returned without playing a jump. On the banked
entry, the blue door triggered at **587f**, including the **400f** item box.
The second VOD's room RTA is 572f. The leg settled in West Ocean at
`(39, 1163)` in **848f**. It retained 19 energy, ten of 15 Missiles, one
Super and three Power Bombs, with the beam selected.

The West Ocean tape's kit could not get past leg 49 (see the next section).
The Phantoon tape replaces it from row 40 on.

### Supers and energy before the Wrecked Ship (2026-12-03)

The banked West Ocean leave has **1 Super and 19 energy**. The Wrecked Ship
needs two Supers before Phantoon: the green door from West Ocean (PLM
`0xC872`, the only door into the ship) and the green floor hatch from the Main
Shaft to the Basement (PLM `0xC87E`). The survey's legs 50–52 did not come from
the banked leave. They ran from the `prkd20/wrecked_ship/shaft_down` practice
save (127 energy, 4 Supers), so they say nothing about this kit.

The runner gets the Supers from enemy drops on the way: +2 in Noob Bridge and
+1 in the Caterpillar Room. The ROM sets the rule for drops:

- The Cacatacs (`0xCFFF`, 60 HP) in Noob Bridge and the Caterpillar Room have
  drop weights `[small E, big E, M, none, S, PB] = [0, 1, 0, 0, 254, 0]`.
- The drop routine (`$86:F106`) adds health and reserve. **Under 30 it rolls
  only small or big energy**; at 50 or more it uses the table; from 30 to 49 it
  repeats the previous choice. At 19 energy, every Cacatac kill drops 20 energy.
- A shot hits an enemy only while it is on screen, and an uncrouched beam
  passes over a Cacatac on flat floor (shots at y=163, Cacatac at y=179).
- The death blast lasts about 31f. The pickup then appears at the same spot
  as enemy projectile `$F345`, with instruction list `$EDA7`–`$EDB3` for big
  energy. `beam.live_drops` only looks for `$F337`, so `sweep_drops` does not
  see ordinary enemy drops.

`ghz_to_red:play_noob_drops_search` (build row 40) kills the Cacatac by the
entry and the one by the exit door with three beam legs from the live entry,
then opens the green door. From the banked entry it takes **795f** (banked skill:
814f) and settles in Red Tower with **59 energy** instead of 19. The other two
Noob Bridge Cacatacs stand on the floor under the bridge, which is walled off at
x=1152. Killing them would mean a round trip of about 400 px.

Rows 41–48 replayed from that leave with the profile's skills and all cleared:
the same frames ±2 per row, 16f sooner than the bank at West Ocean, with 59
energy, 10 Missiles, 1 Super and 3 Power Bombs.

At 59 energy the next kill rolls the table. The Caterpillar Room has two more
Cacatacs. `alpha_pb_escape:play_prkd_caterpillar_super_to_elevator` (build
row 45) inserts a searched leg between the two climb legs that kills the one
on the ledge beside the climb (row 80) and takes its Super. From the new Alpha
leave it takes **1,360f** (KPDR climb: 1,250f) with no damage and leaves with
**2 Supers**: enough for both green doors. The search found no kill of the one
on the platform above (row 71), with no damage or with a 30-energy budget. Both
climbs share `_caterpillar_climb_legs`. The KPDR skill replays the same 1,250
buttons after the refactor.

### West Ocean to Phantoon (legs 48–52, build rows 49–53)

Replayed from saved row states on 2026-12-03, each leg from the previous
one's real leave (Noob drops and Caterpillar Super upstream). Every leg except
West Ocean runs an existing KPDR skill unchanged:

| Row | Leg | Skill | Frames | Leave |
|---:|---|---|---:|---|
| 49 | West Ocean → WS Entrance | `west_ocean:play_west_ocean_floor_run` (new) | 831 | E59 M10 S1 PB3 |
| 50 | WS Entrance → Main Shaft | `ws_entrance:play_ws_entrance_to_main` | 407 | E59 M10 S1 PB3 |
| 51 | Main Shaft → Basement | `ws_main:play_ws_main_to_basement` | 1,209 | E59 M10 S0 PB2 |
| 52 | Basement → Phantoon | `ws_basement:play_ws_basement_stocked_arrival` | 1,021 | E59 M7 S0 PB2 |
| 53 | Phantoon → Basement | `wrecked_ship.phantoon_search` (V11 row 140) | 7,371 | E189 M10 S0 PB2 |

- KPDR crosses West Ocean with a shinespark carried from the Kihunter room,
  and PRKD has no Speed Booster yet. The floor run is a beam leg along the
  bottom corridor to the door seat (576f), then `open_right_green_door`
  fires exactly one Super. KPDR's `open_green_super_ws` refires every 24f,
  and PRKD cannot spare the second Super. The old probe's fixed hop list took
  904f; the second VOD's room RTA is 845f.
- Row 51 is KPDR's human-tape body. It spends a Power Bomb on the pipes and the
  last Super on the green hatch.
- Row 52 picks Missiles for the eye door by itself when fewer than 2 Supers are left.
- Phantoon: the lookahead fight went down to 4 energy twice before the kill.
  The fight plays the ROM's real future, so it is deterministic from this
  entry, but any upstream change re-rolls it. The VOD's fight is 3,843f, so
  the fight costs about 3,500f.

### Basement to Business Center (legs 53–89, build rows 54–90)

Bound on 2026-12-03 and replayed from saved row states, each leg from the
previous one's real leave. Row states are in
`custom_integrations/SuperMetroid-Snes/scratch/prkd_v1_phantoon_rows/`:
`p_row_054..058`, `q_row_059..066`, then `r_row_067..091_entry.state`.
`r_row_091` is the row-90 leave.

Rows 1–90 are power-on proven in **92,700f (25:42.46)** on
`speed_benchmarks/prkd_v1/prkd_v1_business_clean`. The build used the banked
`prkd_v1_gravity_clean` inputs through row 68 (77,189f) and the recorded
controller inputs for rows 69–90. The guarded replay matched all 90 planned
crossings, all settled leaves, and the endpoint with zero state loads, RAM
writes, deaths, or detours. Every row leave from 68 through 90 matched the
next saved entry byte for byte, including `r_row_091_entry.state`
(snapshot `7a6612e9fab4…`). The logs are `business_build.log` and
`business_checkpoint_compare.log`. Independent ROM audits are reserved
for the whole run.

"Ours" counts from the settled entry to the settled leave, so it includes the
door. The VOD column is door to door (next room's entry minus this one's).

| Row | Leg | Skill (`routes/kpdr/…`) | Ours | VOD | Leave |
|---:|---|---|---:|---:|---|
| 54 | Basement → Main Shaft | `wrecked_ship.gravity_run:play_basement_to_main` | 600 | 497 | E189 M10 S0 PB2 |
| 55 | Main Shaft → West Super | `gravity_run:play_prkd_main_to_west_super` (new) | 567 | 425 | PB1 |
| 56 | West Super → Main Shaft | `gravity_run:play_prkd_west_super` (new) | 791 | 710 | S5 |
| 57 | Main Shaft → Attic | `gravity_run:play_prkd_west_super_to_attic` (new) | 1,258 | 918 | |
| 58 | Attic → West Ocean | `gravity_run:play_prkd_attic_to_ocean` (new) | 1,877 | 929 | E199 M0 S1 |
| 59–61 | West Ocean → Bowling Alley | KPDR `gravity_run` legs | 1,933 | 1,521 | |
| 62 | Bowling Alley → Gravity | `gravity_run:play_prkd_bowling_to_gravity` (new) | 2,786 | 2,486 | E79 |
| 63 | Gravity → West Ocean | `gravity_run:play_prkd_gravity_to_ocean` (new) | 956 | 909 | |
| 64–65 | West Ocean → Kihunter | KPDR `ocean_return` legs | 997 | 911 | |
| 66 | Kihunter → Elevator | `ocean_return:play_prkd_kihunter_to_elevator` (new) | 781 | 509 | E77 PB3 |
| 67–68 | Elevator → Hellway | KPDR `ocean_return` legs | 1,308 | 1,146 | E77 M0 S1 PB2 |
| 69 | Hellway → Red Tower | `red_tower.hellway_to_caterpillar:play_hellway_to_red_tower_search` | 533 | 352 | |
| 70 | Red Tower → Skree Boost | `red_tower.red_stack:play_prkd_red_tower_to_skree` (new) | 1,171 | 763 | E74 |
| 71 | Skree Boost → Below Spazer | `red_tower.below_spazer_west:play_prkd_skree_to_below_spazer` (new) | 360 | 319 | E72 |
| 72 | Below Spazer → Spazer | `spazer.approach:play_below_spazer_to_spazer` | 1,291 | 501 | S0 |
| 73 | Spazer → Below Spazer | `spazer.collect:play_prkd_spazer_collect_return` (new) | 1,223 | 683 | Spazer |
| 74 | Below Spazer → West Tube Tunnel | `spazer.drop:play_spazer_top_to_west` | 1,410 | 582 | E56 S1 |
| 75 | West Tube Tunnel → Maridia Tube | `red_tower.red_stack:play_west_to_glass` | 213 | 215 | |
| 76 | Maridia Tube → Boyon Gate | `maridia.entry:play_prkd_tube_break_east` (new) | 491 | 412 | PB1 |
| 77 | Boyon Gate → Warehouse | `red_tower.red_stack:play_east_to_warehouse` | 264 | 247 | |
| 78 | Warehouse → Business Center | `norfair.lower_norfair_approach:play_warehouse_down_to_business` | 381 | 280 | E56 M0 S1 PB1 |
| 79 | Business → Hi-Jump E-Tank room | `kraid.collect_hijump:play_business_to_hj_shaft_fast` | 970 | 891 | S0 |
| 80 | E-Tank room → Hi-Jump | `kraid.collect_hijump:play_hj_shaft_to_hj_room_fast` | 710 | 886 | M2 |
| 81 | Hi-Jump → E-Tank room | `kraid.return_hijump:play_prkd_hj_room_to_shaft` (new) | 918 | 753 | |
| 82 | E-Tank room → Business | `kraid.return_hijump:play_hj_shaft_to_business_fast` | 1,490 | 488 | E299 M7 S0 PB1 |
| 83 | Business → Ice Gate | `ice.business_to_gate:play_prkd_business_to_ice_gate` (new) | 495 | 406 | S0 |
| 84 | Ice Gate → Trippers | `ice.gate_to_acid:play_prkd_ice_gate_to_acid` (new) | 439 | 375 | |
| 85 | Trippers → Snake | `ice.acid_to_snake:play_ice_acid_to_snake` | 880 | 344 | |
| 86 | Snake → Ice Beam | `ice.fast_route:play_ice_snake_to_ice_fast` | 813 | 360 | E294, Ice |
| 87 | Ice Beam → Snake | `ice.fast_route:play_ice_to_snake_fast` | 219 | 666 | |
| 88 | Snake → Trippers | `ice.fast_route:play_ice_snake_to_acid_fast` | 411 | 387 | |
| 89 | Trippers → Ice Gate | `ice.fast_route:play_ice_acid_to_gate_mockball` (split) | 495 | 336 | |
| 90 | Ice Gate → Business | `ice.fast_route:play_ice_gate_run_to_business` (split) | 334 | 372 | E294 M7 S0 PB1 |
| | **Rows 54–90** | | **29,365** | **21,579** | +7,786f (2:10) |

What these legs needed:

- **Main Shaft Power Bomb (row 55).** The bomb opens the pit blocks only from
  y ≤ 1,888, and Samus enters under a ledge. A grid over run-up, jump length and
  drift picks the earliest mid-air lay. X lays only once the pose is 0x31/0x32.
- **Attic (row 58).** `ClearSpec` reserved 3 Supers, and that blocked the door.
  It now keeps (0, 1, 1), and the new `ClearSpec.min_energy` keeps the entry
  energy for the Bowling Alley spikes (+653f). The clear spends **4 Supers**
  (S5 → S1). The VOD leaves with 8, and every Super shortage below comes
  from this.
- **Kihunter (row 66).** The crabs' drop rolls depend on Samus's path. After
  KPDR's hatch bomb, the search goes up to the upper crab's ledge first, then
  down to the lower crab's Power Bomb. That gives PB 3 at the elevator; the
  reverse order rolls energy.
- **Red Tower (row 70).** KPDR's Hellway descent now takes `farm=False`, which
  skips the Geega farm.
- **Skree Boost Room (row 71).** KPDR's fixed controller misses the middle
  platform from the top entry. A beam search shoots the one-block shot wall
  (column 30) in front of the exit.
- **Spazer door (row 72).** The green door's transition lasts about 145f, and
  KPDR's settle cap was 120f, so the leave was still in game state 11. The cap
  is now 280; it still returns at the first settled frame.
- **Maridia Tube glass (row 76).** The tube's PLM `$D70C` (column 2, row 21,
  by the west door) arms when a Power Bomb blast hits it. It then breaks the
  glass on the next *new press* of B, Y, A, X, Left or Right (pre-instruction
  `$84:D4BF`). KPDR's wait loop presses A by chance. The PRKD skill lays at
  the west door, rolls east tapping Y (which also cancels the item), and holds
  at x 200 until event `$0B` is set.
- **Warehouse (row 78).** `kraid.to_kraid:play_warehouse_to_business_no_hijump`
  stalls at this entry; the Lower Norfair elevator skill works.
- **Hi-Jump red door (row 79).** `open_red_door_missiles` falls back to a
  Super when Missiles are short (M0).
- **Pickup order.** The PRKD profile expects the Energy Tank and a Missile
  pack on row 82, and Ice Beam on row 86. The Missile pack brings capacity
  to 20 ahead of the reference's Double Chamber pickup on row 103. The
  reference route data keeps the VOD's pickup order.
- **Ice Gate's Super (row 83).** The kit arrives with S0. A floor Zeela
  (drops 80/70/30/25/50/0) is killed after a searched delay of 0–23 frames
  (5 here). The kill is replayed, and a pickup beam collects the Super.
  - The drop is rolled about 20f after the kill by `$86:EEAF` → `$F106`.
  - `$86:EF04` maps the drop type to an instruction list: 1 small energy
    `$ED8D`, 2 big energy `$EDA3`, 3 Power Bomb `$EDEB`, 4 Missile `$EDB9`,
    5 Super `$EDDD`. 0 is nothing (`$ECA3`).
  - Supers are `$09CA`; `$09CC` is the capacity.
- **Ice Gate pistons (row 84).** Two ceiling pistons (enemy `$D4FF`, x 1544
  and 1032) start lowering about 100 px before Samus reaches them. KPDR's
  skill assumes Speed Booster. The PRKD beam slides and rolls under both, and
  their heights are in its key.
- **Gate return (rows 89–90).** KPDR's `play_ice_acid_to_business_mockball`
  crossed two rooms. It is now split at x ≥ 1048 inside the Ice Gate, and the
  composite calls both halves. Row 89 keeps KPDR's 80f Tripper-0 sync wait,
  which the skill prints.

### Business Center to Cathedral (legs 90–92, build rows 91–93)

Bound in `prkd_v1` on 2026-12-03 and replayed from saved row states
(`r_row_091..093`, leaves `r_row_092..094_entry.state`). Not power-on built.

| Row | Leg | Skill | Ours | VOD | Leave |
|---:|---|---|---:|---:|---|
| 91 | Business → Cathedral Entrance | `norfair.cathedral:play_business_ice_lip_to_cathedral` | 316 | 178 | E294 M7 S1 PB1 |
| 92 | Cathedral Entrance → Cathedral | `norfair.cathedral_entrance_fast` (KPDR) | 567 | 291 | M2 |
| 93 | Cathedral → Rising Tide | `norfair.cathedral_fast` (KPDR) | 588 | 494 | E294 M2 S0 PB1 |

- **Super for the Cathedral green door (row 91).** The kit has S0 from row 83.
  Row 91's door leg now freezes and kills the ledge Zeela (slot 1, drops
  80/70/30/25/50/0) and takes its Super, when S < 1: +14f (302f → 316f).
  The old S0 tapes are in `prkd_v1_phantoon_rows/superseded/`.
- **Ice freezes first.** With Ice, the first beam hit only freezes an enemy (HP
  unchanged, projectile damage 60). A second hit on the frozen enemy kills it.
  A frozen enemy stays put for 300f, so the kill frame is free to choose.
- **The drop depends on the kill frame.** Four continuations after one kill
  gave the same RNG sequence. Freezing the Zeela at f9 from the lip gave Supers
  for kills at f45, 47, 50, 57, 70, 72, 75, 78, 79 and others. The drop is
  enemy projectile slot 17, instruction list `$EDDD–$EDEA` for a Super.
  The beam key needs that word and the freeze timer, or kills on different
  frames merge.
- **Level data in `get_ram()`** starts at offset `0x14002`. Beam code reads
  `env.data.memory.blocks[0x7E0000]`, where it is `0x10002`.
- Row 92 from the new leave is 43f slower than from the S0 leave (pose 49 entry).

### Rising Tide to Double Chamber (legs 93–101, build rows 94–102)

`prkd_v1` binds these rows from each predecessor's saved leave. A continuous
8,519f replay from the row 91 save matched each endpoint through row 102, with
no in-chain state loads or RAM writes (`rows_091_102_replay.log`). Rows 1–90
remain the latest power-on proof.

| Row | Leg | Ours | VOD | Leave |
|---:|---|---:|---:|---|
| 94 | Rising Tide → Bubble Mountain | 1,653 | 439 | E282 M4 S0 PB1 |
| 95 | Bubble Mountain → Bat Cave | 630 | 419 | E282 M6 S0 PB1 |
| 96 | Bat Cave → Speed Booster Hall | 435 | 182 | E280 M6 S0 PB1 |
| 97 | Speed Booster Hall → Speed Booster Room | 996 | 645 | E280 M1 S0 PB1 |
| 98 | Speed Booster pickup → Speed Booster Hall | 1,099 | 514 | E280 M1 S0 PB1, Speed |
| 99 | Speed Booster Hall → Bat Cave | 621 | 338 | E280 M1 S0 PB1 |
| 100 | Bat Cave → Bubble Mountain | 840 | 394 | E299 M5 S1 PB2 |
| 101 | Bubble Mountain → Single Chamber | 322 | 114 | E299 M5 S1 PB2 |
| 102 | Single Chamber → Double Chamber | 452 | 175 | E299 M5 S0 PB2 |

- **Rising Tide.** The older Hi-Jump controller clears from the Cathedral
  exit ((39, 133), pose 41) and picks up 2 Missiles. The faster morph-tunnel
  candidate takes 769f and leaves at (39, 647), pose 26, with E264 M2 S0 PB1.
  Its Bubble Mountain climb stalls before the upper pillar. The candidate
  buttons and leave are `r_row_094_roll.npy` and `r_row_095_entry_roll.state`.
- **Bubble Mountain.** The wall-kick route reaches the upper Cacatac
  (`0xCFFF`, 60 HP). A short beam search freezes it, kills it, and collects
  its Super. The Bat Cave green hatch uses that Super. The climb also
  collects 2 Missiles, giving the Speed Hall hatch its five-Missile volley.
- **Speed Booster and return.** The pickup and return occupy separate room
  legs. On the way back, the upper Bat Cave Gamets refill energy, add 4
  Missiles and a Power Bomb, and supply a Super for Single Chamber. The
  bottom-door hop is searched from the falling-ball handoff below the shaft.
- **Double Chamber handoff.** The route enters at the upper-left door with
  five Missiles and 20-Missile capacity from the row 82 pack.

### Wave Beam detour (legs 102–103, build rows 103–104)

`prkd_v1` binds both legs. The 10,007f replay from the row 91 save matched
every saved leave through row 104, with zero in-chain loads or RAM writes
(`rows_091_104_replay.log`). The latest power-on proof covers rows 1–90.

- **Row 103, Double Chamber → Wave Beam Room (730f, VOD 12.80s).** The
  gate beam opens the blue gate, then a short hop crosses the Missile
  pedestal and lands around x545 with runway left for the gap. The
  wall kick reaches the hatch ledge, and the five-Missile volley starts
  there. The frame-by-frame replay held capacity at 20 and left
  E297 M0 S0 PB2 in `r_row_104_entry.state`. At a +1f test offset, the
  gate search reached (430, 139) and the pack-hop search timed out.
  The live search cleared the +7f offset in 901f with the same resources.
- **Row 104, Wave Beam pickup → Double Chamber (758f, VOD 9.75s).**
  The orb search collects Wave in 65f after the first input. After the
  399f item message, the west-door search returns to (984, 126) in
  Double Chamber with E297 M0 S0 PB2 and beam mask `0x1007`
  (`r_row_105_entry.state`).

The shared KPDR controller replayed its original 1,577f V11 Wave leg from
the saved KPDR entry with identical buttons and endpoint
(`wave_kpdr_rom_eval.log`).

### Wave return to Volcano Room (legs 104–106, build rows 105–107)

The existing V11 Double Chamber return clears the PRKD entry with Wave and
zero Missiles or Supers. The two following legs use the lower Single Chamber
shafts and a searched spin-jump line through the Spiky Platforms pistons.
A continuous replay from the row 91 entry matched every saved leave through
row 107 in 11,568f, with zero loads after the initial checkpoint and zero RAM
writes (`rows_091_107_replay.log`).

`prkd_v1_volcano_clean` reaches this leave after **107 crossings in 104,268f
from power-on**. The vanilla-ROM replay verified every crossing and settled
leave with zero state loads, RAM writes, deaths or detours. The final snapshot
matches `r_row_108_entry.state` byte for byte (`fa4baf315d4c…`).

- **Row 105, Double Chamber → Single Chamber (610f).** The V11 crumble-column
  controller preserved E297 M0 S0 PB2 and reached the lower Single Chamber
  crossing at (216, 635). The decoded VOD inputs stalled from the PRKD entry.
- **Row 106, Single Chamber → Spiky Platforms Tunnel (404f).** The two lower
  drops lead to the east hatch and leave E285 M0 S0 PB2.
- **Row 107, Spiky Platforms Tunnel → Volcano Room (547f).** The run-up reaches
  the center at x377. A 98f search crosses the pistons, then a second search
  reaches the east hatch and times its settle. Volcano Room starts at
  (551, 128) with E270 M0 S0 PB2.

### Volcano Room to Lava Dive (legs 107–108, build rows 108–109)

`prkd_v1_lava_dive_clean` replays **109 crossings in 105,894f from
power-on**, matching `r_row_110_entry.state` byte for byte
(`781b33c6cbb8…`). It preserves the Volcano Room tape's inputs through
row 107. The vanilla-ROM replay verified all planned crossings and settled
leaves with zero state loads, RAM writes, deaths or detours.

- **Row 108, Volcano Room → Kronic Boost (699f).** Two searches drop through the
  shaft's shot blocks and roll west through the lava passage. The Kronic Boost
  entry is (472, 139) with E270 M0 S0 PB2.
- **Row 109, Kronic Boost → Lava Dive (927f).** The Power Bomb opens the yellow
  hatch and kills nearby Violas. Two short searches collect their Power Bomb
  drops before leaving. The route enters Lava Dive at (984, 139) with
  E261 M0 S0 PB3. The default V11 Kronic Boost controller clears the same
  entry in 756f and leaves PB1. It also reproduced its earlier coverage
  buttons and endpoint from the survey pin in 821f.

### Lava Dive to the Lower Norfair Elevator (build row 110)

`play_prkd_lava_dive` clears from the banked Kronic Boost leave in 1,239f.
It runs down the lava steps, starts a Hi-Jump during the pause fade and
unequips Gravity Suit through the equipment menu. The jump carries Samus up
the shaft to the west shelf. The controller re-equips Gravity Suit there
and crosses the west hatch. It settles at (216, 116) in room `0xAF3F` with
E160 M0 S0 PB3 and the original loadout. Six entry-offset trials from +1f
to +13f also cleared. [Gravity Jump mechanics](https://wiki.supermetroid.run/Gravity_Jump).

The row 110 tape, `prkd_v1_ln_elevator_clean`, preserves the 105,894f Lava
Dive entrance tape and adds row 110 for a total of 107,133f. The power-on
proof matched all 110 crossings and settled leaves with zero state loads,
RAM writes, deaths or detours. Its endpoint matches
`r_row_111_entry.state` (`4a6e676d03c2…`). The elevator ride starts at
row 111.

### Lower Norfair Elevator to the Worst Room in the Game (build rows 111–114)

`prkd_v1_writg_entry_clean` extends the elevator tape by 3,381f.
The guarded power-on replay verified all 114 crossings, and the independent
audit matched the core snapshot at 110,514f (`2f7d77bc7c04…`).

- **Row 111 (430f)** rides the elevator into Main Hall.
- **Row 112 (1,110f)** finishes the elevator descent and crosses Main Hall
  eastbound to Fast Pillars Setup with E160 M0 S0 PB3.
- **Row 113 (622f)** morphs before the standing pirate's laser and drops the
  Power Bomb at the shaft. The two Viola drops refill the spent bomb and
  add one more. The Pillar Room entry has E160 M0 S0 PB4.
- **Row 114 (1,219f)** breaks the pillars with two midair Power Bombs and
  jumps across their bases. The Worst Room in the Game entry settles at
  (39, 1413) with E96 M0 S0 PB2. [Two-Power-Bomb line](https://maprando.com/logic/room/134/1/2/8).

The stocked branch changes row 109. A midair Power Bomb in Kronic Boost
opened the Lava Dive hatch and yielded three Viola refills in 897f.
Guarded row replay matched rows 108–114 and reached the Worst Room in the
Game at (39, 1397) with E110 M0 S0 PB3. The Lava Dive and Pillar Room
controllers recalculated their inputs from the new arrivals.

### Worst Room in the Game through Ridley (legs 114–121, build rows 115–122)

Bound in `prkd_v1` on 2026-12-05 using the `ridley_stock` branch from row 100
(`speed_return:play_prkd_bat_cave_return_ridley_stock`, carrying 3 Supers and
11 Missiles out of Bat Cave so Wasteland and Ridley's green eye door both have
Supers). Continuous guarded replay from `r_row_100_entry.state` verified all
23 crossings (rows 100–122, **27,141f**) with zero in-chain state loads, zero
RAM writes, zero deaths, and zero detours, matching every saved leave byte for
byte through `r_row_123_entry_ridley_stock.state` (`27452994ccb8…`). Not yet
power-on built from boot (`prkd_v1_writg_stocked_clean` through row 114 remains
the latest power-on proof).

| Row | Leg | Skill | Ours | VOD | Leave |
|---:|---|---|---:|---:|---|
| 114 | Pillar Room → Worst Room | `lower_norfair_approach:play_prkd_pillar_room` | 1,178 | 216 | E120 M6 S2 PB3 |
| 115 | Worst Room → Amphitheatre | `prkd_gauntlet:play_prkd_worst_room` | 1,023 | 672 | E20 M6 S2 PB2 |
| 116 | Amphitheatre → Red Kihunter Shaft | `prkd_gauntlet:play_prkd_amphitheatre` | 1,187 | 726 | E20 M6 S2 PB2 |
| 117 | Red Kihunter Shaft → Wasteland | `prkd_gauntlet:play_prkd_red_kihunter` | 1,636 | 966 | E20 M6 S2 PB1 |
| 118 | Wasteland → Metal Pirates | `prkd_gauntlet:play_prkd_wasteland` | 1,376 | 828 | E20 M6 S1 PB0 |
| 119 | Metal Pirates → Plowerhouse | `lower_norfair_gauntlet:play_metal_pirates_from_door` | 2,069 | 972 | E115 M6 S2 PB0 |
| 120 | Plowerhouse → LN Farming Room | `prkd_gauntlet:play_prkd_plowerhouse` | 545 | 150 | E115 M6 S2 PB0 |
| 121 | LN Farming Room → Ridley's Room | `prkd_gauntlet:play_prkd_farming_to_ridley` | 708 | 492 | E114 M6 S1 PB0 |
| 122 | Ridley's Room → LN Farming Room | `combat.prkd_ridley:play_prkd_ridley` | 6,901 | 4,200 | E84 M4 S0 PB4 |

What these legs needed:

- **Kronic Boost & Pillar Room (rows 109, 114).** `play_prkd_kronic_boost_high_bomb`
  steps off the `y=443` ledge (`x=320` when `y < 520`) before heading to the
  Lava Dive hatch. `play_prkd_pillar_room` pre-selects Power Bombs before each
  midair lay (ammo-agnostic for `M>0, S>0`), clears the fourth pillar lip at
  `y<=134`, and searches a 0–20f sync wait before the pillar hops (`8f` here,
  saving 49f and leaving `E120` instead of falling into acid).
- **Worst Room in the Game (row 115).** Interleaves `SELECT` with morph
  presses for ammo-agnostic Power Bomb selection, searches a retreat during the
  155f fuse, climbs through the wide left gap at `r39` (`x=32..96`), swings
  past `r32`, and enters the `r26` left opening to the east door. (On the
  earlier `S=0` `extra_pb` branch it also cleared damageless in 1,078f.)
- **Amphitheatre (row 116).** Drops to the floor in 175f holding `RIGHT+B`,
  then chains four beam legs with grounded handoffs on `r59` (`x=774..828`) and
  `r28` (`x=530..610`), climbing via the `r20` ledge (`x=320..384`) onto `r15`
  and across to Red Kihunter Shaft damageless.
- **Red Kihunter Shaft (row 117).** Splits the descent past the three Red
  Kihunters into three single-zig damageless beam legs (avoiding floor
  projection traps), backs away from the `c6` spire before jumping over it, and
  reuses the morph-bomb tunnel and 1-PB yellow floor hatch.
- **Wasteland (row 118).** Lands grounded on the solid `c81` tile (`x=1294..1309`)
  ahead of the morph tunnel damageless, crosses the west corridor damageless
  (`109f`), lays 1 PB staying east of the `slot 5` enemy, drops the spike
  shaft, and opens the green door with 1 Super.
- **Metal Pirates (row 119).** `combat/metal_pirates.py:play_metal_pirates_clean_room`
  now supports PRKD's `0x1007` beams (Charge+Spazer+Ice+Wave, keeping KPDR's
  `0x100B` Plasma path untouched): single-frame shot lookahead (`_spazer_shot_hits`),
  crouch/hop laser dodging (`_laser_dodge`), and a mid-fight drop sweep after
  Pirate 1 dies (including `$F345` drops), turning `E20 S1` into `E115 S2`.
- **Plowerhouse & Farming Room (rows 120–121).** Beam crossings above the lava
  and acid (`545f` and `306f` damageless), followed by a 1-core rollout over
  jump height (`jf in 0..6`) to kill Ridley's Gadora eye in 1 Super.
- **Ridley (row 122).** `combat/prkd_ridley.py:play_prkd_ridley` raised low-HP
  survival weight (`hp * 55` below `E160`) and `width=20` (`jobs=6`, capped by
  `RETRO_SM_MAX_JOBS`), killing Ridley in 5,396f of fight (taking only 2 hits
  from `E114`), sweeping drops to `E84 M4 PB4`, and wall-jumping east to `0xB37A`.

### Lower Norfair escape through Kraid and Varia Suit (legs 122–142, build rows 123–143)

Bound in `prkd_v1` on 2026-12-05 on the `ridley_stock` branch, completing split
`s06_kraid_varia` ("Rainbow Shield"). Continuous guarded loadless replay from
`r_row_100_entry.state` verified all **44 crossings** (rows 100–143, **47,356f**
total; rows 123–143 **20,215f** vs 8,402f VOD RTA) with zero in-chain state
loads, zero RAM writes, zero deaths, and zero detours, matching every saved
leave byte for byte through `r_row_144_entry_ridley_stock.state` (`db93821e5dc6…`,
Kraid's Room `0xA59F`, `E139/299 M4/20 S0/10 PB2/5`, `items=0x3125`, `beams=0x1007`).

| Row | Leg | Skill | Ours | VOD | Leave |
|---:|---|---|---:|---:|---|
| 123 | LN Farming Room → Plowerhouse | `norfair.prkd_escape:play_prkd_ln_farming_return` | 1,011 | 419 | E115 M4 S1 PB5 |
| 124 | Plowerhouse → Metal Pirates | `norfair.prkd_escape:play_prkd_plowerhouse_return` | 684 | 210 | E115 M4 S1 PB5 |
| 125 | Metal Pirates → Wasteland | `norfair.prkd_escape:play_prkd_metal_pirates_return` | 433 | 156 | E115 M4 S1 PB5 |
| 126 | Wasteland → Red Kihunter Shaft | `norfair.prkd_escape:play_prkd_wasteland_return` | 1,266 | 731 | E60 M4 S1 PB4 |
| 127 | Red Kihunter Shaft → LN Fireflea | `norfair.prkd_escape:play_prkd_red_kihunter_return` | 1,765 | 937 | E60 M4 S1 PB3 |
| 128 | LN Fireflea → LN Spring Ball Maze | `norfair.prkd_escape:play_prkd_fireflea_return` | 721 | 403 | E60 M4 S1 PB3 |
| 129 | LN Spring Ball Maze → Three Musketeers | `norfair.prkd_escape:play_prkd_spring_ball_maze_return` | 450 | 214 | E60 M4 S1 PB3 |
| 130 | Three Musketeers → Single Chamber | `norfair.prkd_escape:play_prkd_three_musketeers_return` | 1,310 | 695 | E9 M4 S1 PB3 |
| 131 | Single Chamber → Bubble Mountain | `norfair.business_frog:play_prkd_single_chamber_return` | 1,436 | 692 | E9 M4 S1 PB3 |
| 132 | Bubble Mountain → UN Farming Room | `norfair.business_frog:play_prkd_bubble_direct_to_farm` | 915 | 415 | E9 M4 S1 PB2 |
| 133 | UN Farming Room → Frog Speedway | `norfair.business_frog:play_un_farm_to_frog_speedway` | 314 | 100 | E9 M4 S1 PB2 |
| 134 | Frog Speedway → Frog Savestation | `norfair.business_frog:play_frog_speedway_return` | 419 | 240 | E9 M4 S1 PB2 |
| 135 | Frog Savestation → Business Center | `norfair.business_frog:play_frog_save_return` | 281 | 45 | E9 M4 S1 PB2 |
| 136 | Business Center → Warehouse Entrance | `norfair.business_frog:play_prkd_business_center_to_warehouse` | 1,054 | 706 | E9 M4 S1 PB2 |
| 137 | Warehouse Entrance → Zeela Room | `kraid.varia_return:play_prkd_warehouse_to_zeela` | 772 | 390 | E9 M4 S0 PB2 |
| 138 | Zeela Room → Kihunter Room | `kraid.varia_return:play_prkd_zeela_to_kihunter` | 815 | 304 | E8 M4 S0 PB2 |
| 139 | Kihunter Room → Baby Kraid Room | `kraid.varia_return:play_prkd_kihunter_to_baby_kraid` | 721 | 225 | E18 M4 S0 PB2 |
| 140 | Baby Kraid Room → Kraid Eye Door | `kraid.from_kraid:play_baby_kraid_to_eye_clean` | 1,448 | 212 | E119 M4 S1 PB2 |
| 141 | Kraid Eye Door → Kraid Room | `kraid.to_kraid:play_eye_to_kraid_searched` | 446 | 177 | E119 M4 S0 PB2 |
| 142 | Kraid Room → Varia Suit Room | `kraid.varia_return:play_prkd_kraid_to_varia` | 3,130 | 1,294 | E139 M4 S0 PB2 |
| 143 | Varia Suit Room → Kraid Room | `kraid.varia_return:play_prkd_varia_collect_and_return` | 824 | 653 | E139 M4 S0 PB2 |

What these legs needed:

- **LN Farming Room stock (row 123).** Three Musketeers' `r44` morph tunnel is
  submerged in acid (~50 HP with Gravity), and Warehouse Entrance (row 137)
  needs 1 Super for the lower Super block. A live PB-delay rollout on `c34..35`
  pays for itself (`PB5`) and yields `E115 S1`, carrying the entire Lower and
  Upper Norfair escape without another farm.
- **No-Space-Jump Lower Norfair escape (rows 124–130).** Plowerhouse (`684f`)
  and Metal Pirates (`433f`) clear damageless. Wasteland climbs the staggered
  spike shaft, bombs the `r11 c23` PB ceiling, sprints high over Red Kihunters,
  and exits via the ceiling door. Red Kihunter Shaft (`1,765f`), Fireflea
  (`721f`), and Spring Ball Maze (`450f`) all clear damageless by splitting the
  no-SJ climbs into single-zig beam legs. Three Musketeers hops the east walls,
  crosses the `r44` acid morph tunnel (`E60 -> E9`), jumps clear of the acid,
  and climbs all three chimneys damageless.
- **Upper Norfair & Warehouse approach (rows 131–141).** Single Chamber,
  Bubble Mountain (`1 PB`), and Business Center (`1,054f` wall-jump climb +
  elevator) cross damageless at `E9`, directly reusing KPDR's `business_frog`
  controllers for rows 133–135. Warehouse Entrance breaks the lower lip with
  the 1 stocked Super; Zeela descends via morph-bomb; Kihunter farms low-HP
  energy drops (`E8 -> E18`) so KPDR's `play_baby_kraid_to_eye_clean` heals to
  `E119` and gets a Mini-Kraid Super (`S1`) for `play_eye_to_kraid_searched`.
- **Kraid & Varia Suit (rows 142–143).** Entering Kraid at `S=0`,
  `play_prkd_kraid_to_varia` lands two 300-HP Charge+Wave+Ice+Spazer hits in
  Phase 1 (`1,000 -> 400 HP`, 0 ammo), then finishes Phase 2 from the belly
  spikes with two beam-searched Charge+Wave legs (`740f` to `100 HP`, `244f` to
  `0 HP`, Wave piercing Kraid's claws to open his eye), sweeps drops to `E139`,
  and exits east. Row 143 reuses `play_varia_collect_prompt` and
  `play_varia_to_kraid_searched`, completing the endgame PRKD kit (`items=0x3125`,
  `beams=0x1007`).

### Kraid Exit through Draygon, Tourian, Mother Brain, and Credits (legs 143–201, build rows 144–202)

Bound in `prkd_v1.json` on 2026-12-06 and verified in a **byte-exact continuous
guarded loadless replay across rows 100–202** from `r_row_100_entry.state`
(**103 consecutive crossings**, **114,758f** total; rows 144–202 = **67,402f**;
0 in-chain state loads, 0 RAM writes, 0 deaths; final Gunship launch `gs=38`
`ENDING_OR_CREDITS` snapshot `3abdf3838d73…`), followed by `play_credits_tail`
reaching final credits (`13,417f`, `credits_complete=True`). This completes the
initial rough pass of PRKD through Credits. Full power-on proof + independent
ROM audit across rows 1–202 remains pending.

| Row | Leg | Skill | Ours | VOD | Leave |
|---:|---|---|---:|---:|---|
| 144 | Kraid Room → Kraid Eye Door Room | `kraid.kraid_to_eye_searched` | 293 | 135 | E139 M4 S0 PB2 |
| 145 | Kraid Eye Door Room → Baby Kraid Room | `kraid.eye_to_baby_return` | 808 | 134 | E127 M4 S0 PB2 |
| 146 | Baby Kraid Room → Kihunter Room | `kraid.baby_kraid_return_clean` | 1,271 | 215 | E152 M6 S4 PB2 |
| 147 | Kihunter Room → Zeela Room | `kraid.varia_return:play_prkd_kihunter_return` | 925 | 187 | E147 M6 S4 PB2 |
| 148 | Zeela Room → Warehouse Entrance | `kraid.varia_return:play_prkd_zeela_return` | 594 | 319 | E147 M8 S4 PB2 |
| 149 | Warehouse Entrance → Boyon Gate Hall | `kraid.varia_return:play_prkd_warehouse_east_to_boyon` | 490 | 179 | E147 M8 S3 PB2 |
| 150 | Boyon Gate Hall → Maridia Tube | `red_tower.boyon_return` | 244 | 42 | E147 M8 S3 PB2 |
| 151 | Maridia Tube → Main Street | `maridia.entry:play_prkd_broken_tube_to_main_street` | 581 | 91 | E147 M8 S3 PB2 |
| 152 | Main Street → Fish Tank | `maridia.main_street:play_prkd_main_street_to_fish_tank` | 455 | 169 | E147 M8 S3 PB2 |
| 153 | Fish Tank → Mt. Everest | `maridia.main_street:play_prkd_fish_tank_to_everest` | 1,060 | 146 | E127 M8 S3 PB2 |
| 154 | Mt. Everest → Crab Shaft | `maridia.entry:play_prkd_everest_from_fish_tank` | 992 | 284 | E47 M8 S3 PB2 |
| 155 | Crab Shaft → Aqueduct | `maridia.entry:play_prkd_crab_shaft` | 525 | 184 | E47 M8 S2 PB2 |
| 156 | Aqueduct → Botwoon Hallway | `maridia.entry:play_prkd_aqueduct_walljump` | 938 | 419 | E47 M8 S2 PB1 |
| 157 | Botwoon Hallway → Botwoon's Room | `maridia.entry:play_botwoon_hallway_direct` | 712 | 311 | E47 M8 S2 PB1 |
| 158 | Botwoon's Room → Botwoon E-Tank Room | `combat.botwoon:play_botwoon_stocked` | 2,103 | 791 | E187 M8 S5 PB2 |
| 159 | Botwoon E-Tank Room → Halfie Climb | `maridia.halfie_climb:play_botwoon_etank_to_halfie` | 1,145 | 1,052 | E384/399 M8 S5 PB2 |
| 160 | Halfie Climb → Colosseum | `maridia.halfie_climb:play_halfie_charge_to_colosseum` | 352 | 170 | E384 M8 S5 PB2 |
| 161 | Colosseum → The Precious Room | `maridia.halfie_climb:play_colosseum_spark_to_precious` | 639 | 352 | E235 M8 S4 PB2 |
| 162 | The Precious Room → Draygon's Room | `maridia.precious_direct` | 849 | 224 | E235 M8 S3 PB2 |
| 163 | Draygon's Room → The Precious Room | `combat.prkd_draygon:play_draygon_prkd_shinespark` | 4,541 | 2,734 | E50 M5 S1 PB2 |
| 164 | The Precious Room → Colosseum | `maridia.prkd_return:play_prkd_precious_return` | 325 | 177 | E50 M5 S1 PB2 |
| 165 | Colosseum → Halfie Climb | `maridia.prkd_return:play_prkd_colosseum_return` | 1,593 | 360 | E35 M5 S1 PB2 |
| 166 | Halfie Climb → Botwoon E-Tank Room | `maridia.prkd_return:play_prkd_halfie_to_botwoon_etank` | 335 | 164 | E35 M5 S1 PB2 |
| 167 | Botwoon E-Tank Room → Botwoon's Room | `maridia.prkd_return:play_prkd_botwoon_etank_return` | 543 | 200 | E35 M5 S1 PB2 |
| 168 | Botwoon's Room → Botwoon Hallway | `maridia.prkd_return:play_prkd_botwoon_room_return` | 354 | 90 | E35 M5 S1 PB2 |
| 169 | Botwoon Hallway → Aqueduct | `maridia.prkd_return:play_prkd_botwoon_hallway_return` | 480 | 290 | E35 M5 S1 PB2 |
| 170 | Aqueduct → Crab Shaft | `maridia.prkd_return:play_prkd_aqueduct_return` | 583 | 221 | E35 M5 S1 PB2 |
| 171 | Crab Shaft → Mt. Everest | `maridia.prkd_return:play_prkd_crab_shaft_return` | 407 | 195 | E35 M5 S1 PB2 |
| 172 | Mt. Everest → Red Fish Room | `maridia.prkd_return:play_prkd_everest_to_red_fish` | 2,177 | 304 | E42 M5 S1 PB1 |
| 173 | Red Fish Room → Caterpillar Room | `maridia.prkd_return:play_prkd_red_fish_to_caterpillar` | 926 | 415 | E42 M5 S1 PB1 |
| 174 | Caterpillar Room → Red Brinstar Elevator | `maridia.prkd_return:play_prkd_caterpillar_from_red_fish` | 920 | 700 | E42 M5 S0 PB1 |
| 175 | Red Brinstar Elevator → Crateria Kihunter | `wrecked_ship.alpha_pb_escape:play_elevator_to_kihunter_bombed` | 342 | 157 | E42 M5 S0 PB0 |
| 176 | Crateria Kihunter → Crateria Tube | `tourian.entry:play_prkd_crateria_kihunter_return` | 540 | 254 | E42 M5 S0 PB0 |
| 177 | Crateria Tube → Landing Site | `tourian.crateria_tube_return` | 306 | 24 | E42 M5 S0 PB0 |
| 178 | Landing Site → Parlor and Alcatraz | `tourian.entry:play_prkd_landing_site_gunship_refill` | 1,595 | 233 | E399 M20 S10 PB5 |
| 179 | Parlor and Alcatraz → Terminator Room | `tourian.entry:play_prkd_parlor_to_terminator` | 680 | 191 | E399 M20 S10 PB5 |
| 180 | Terminator Room → Green Pirates Shaft | `tourian.terminator_to_green_pirates` | 415 | 191 | E399 M20 S10 PB5 |
| 181 | Green Pirates Shaft → Statues Hallway | `tourian.green_pirates_fast` | 647 | 427 | E384 M20 S9 PB5 |
| 182 | Statues Hallway → Statues Room | `tourian.statues_hallway_sprint` | 392 | 210 | E384 M20 S9 PB5 |
| 183 | Statues Room → Tourian First Room | `tourian.statues_room_to_tourian` | 3,234 | 3,077 | E384 M20 S9 PB5 |
| 184 | Tourian First Room → Metroid Room 1 | `tourian.first_room_direct` | 887 | 601 | E370 M20 S9 PB5 |
| 185 | Metroid Room 1 → Metroid Room 2 | `tourian.metroid_search:play_metroid_room_1_searched` | 521 | 646 | E399 M20 S6 PB5 |
| 186 | Metroid Room 2 → Metroid Room 3 | `tourian.metroid_search:play_metroid_room_2_searched` | 411 | 210 | E399 M20 S8 PB5 |
| 187 | Metroid Room 3 → Metroid Room 4 | `tourian.metroid_search:play_metroid_room_3_searched` | 636 | 484 | E399 M20 S10 PB5 |
| 188 | Metroid Room 4 → Tourian Hopper Room | `tourian.metroid_search:play_metroid_room_4_searched` | 496 | 421 | E399 M20 S10 PB5 |
| 189 | Tourian Hopper Room → Dust Torizo Room | `tourian.searched:play_hopper_room_searched` | 368 | 108 | E369 M20 S10 PB5 |
| 190 | Dust Torizo Room → Big Boy Room | `tourian.searched:play_dust_torizo_searched` | 271 | 110 | E369 M20 S10 PB5 |
| 191 | Big Boy Room → Seaweed Room | `tourian.searched:play_big_boy_searched` | 3,058 | 1,317 | E1 M20 S10 PB5 |
| 192 | Seaweed Room → Tourian Eye Door Room | `tourian.searched:play_seaweed_to_eye_after_skip` | 1,175 | 75 | E399 M20 S9 PB5 |
| 193 | Tourian Eye Door Room → Rinka Shaft | `tourian.searched:play_eye_door_searched` | 618 | 429 | E399 M20 S8 PB5 |
| 194 | Rinka Shaft → Mother Brain Room | `tourian.rinka_shaft_direct` | 445 | 119 | E399 M20 S7 PB5 |
| 195 | Mother Brain Room → Tourian Escape 1 | `combat.prkd_mother_brain:play_prkd_mother_brain_full` | 16,549 | 14,610 | E339 M0 S0 PB0 |
| 196 | Tourian Escape 1 → Tourian Escape 2 | `escape.room1_tas` | 293 | 128 | E339 |
| 197 | Tourian Escape 2 → Tourian Escape 3 | `escape.room2_tas` | 334 | 120 | E336 |
| 198 | Tourian Escape 3 → Tourian Escape 4 | `escape.room3_tas` (search fallback) | 846 | 367 | E336 |
| 199 | Tourian Escape 4 → Climb | `escape.room4_tas` (search fallback) | 1,942 | 970 | E330 |
| 200 | Climb → Parlor and Alcatraz | `escape.climb_spark` | 580 | 360 | E187 |
| 201 | Parlor and Alcatraz → Landing Site | `escape.parlor_beam` | 726 | 544 | E187 |
| 202 | Landing Site → Gunship (Credits) | `combat.escape:play_ship_launch_searched` | 935 | 812 | E187 (`gs=38`) |
| | **Rows 144–202** | | **67,402** | **37,114** | Credits complete (`+13,417f` tail) |

What these legs needed:

- **Kraid exit & Maridia ascent (rows 144–158).** Reused KPDR Kraid exit skills
  for rows 144–146 and added Hi-Jump / no-SJ returns in `kraid/varia_return.py`
  for rows 147–149. In Maridia, `play_prkd_fish_tank_to_everest` crosses upper
  Fish Tank to the east ceiling hatch; `play_prkd_everest_from_fish_tank` uses
  Spark 1 + wall-jump (avoiding Spark 2 HP drain); `play_prkd_aqueduct_walljump`
  uses 1 PB + wall-jump (`0` spark HP). Added a low-HP `wall_x in (226,224,218)`
  fallback inside `combat/botwoon.py:play_botwoon_stocked` (triggered only when
  KPDR's default `wall_x=234` finds no clear), which cleared Botwoon damageless
  from `E47` (`minE=47`, leave `E187 S5 PB2`).
- **Botwoon E-Tank through Draygon (rows 159–163).** Directly reused KPDR's
  `halfie_climb` and `maridia.precious_direct` skills to collect E-Tank #3
  (`399` max HP). Upgraded `combat/prkd_draygon.py`'s low-HP no-SJ exit fallback
  to `play_beam`, climbing to the top-right ledge in `106f` (`E50`).
- **Westbound Maridia return via Red Fish Room (rows 164–174).** Added
  `maridia/prkd_return.py` (859 LOC) covering Precious Room through Caterpillar
  without Space Jump. On row 172 (`Mt. Everest -> Red Fish`), Samus bumps Sciser
  `s9` below 30 HP for guaranteed Big Energy drops (`E35 -> E65`), short-charges
  the `r24..28` slope, spin-coasts into the bay, unspins with `X`, and fires a
  midair `R+A` diagonal shinespark onto the 2-tile grapple block (`r12 c39..40`)
  under the Red Fish ceiling hatch. Row 173 climbs the east chimney and morphs
  through the `r6` tunnel into Caterpillar; row 174 opens the `c38` Green Gate
  with 1 Super and rides the elevator up.
- **Crateria refill through Tourian (rows 175–194).** Added no-SJ Crateria
  Kihunter, Landing Site Gunship refill (`E399 M20 S10 PB5`), and Parlor
  crossing helpers in `tourian/entry.py`, and single-room wrappers
  (`play_metroid_room_1..4_searched`) in `tourian/metroid_search.py`. Reused
  KPDR's G4, Tourian First Room, Metroid 1–4, Hopper, Dust Torizo, Eye Door, and
  Rinka Shaft skills verbatim. On rows 191–192, the rough pass uses Big Boy
  drain (`play_big_boy_searched`) plus `play_seaweed_to_eye_after_skip` (which
  dips into Tourian Recharge `0xDD2E` to restore `E399`) rather than no-SJ Baby
  Skip; replacing that with a no-SJ Baby Skip removes the Recharge dip and saves
  ~2,500f.
- **Mother Brain & Escape to Credits (rows 195–202).** Fixed a bug in
  `combat/prkd_mother_brain.py` where `_mb2_rollout_fast` exited on `mhp == 0`,
  disabling post-MB2 dodging during `wait_rainbow`, and added buffered 50-frame
  checkpoint-rewind hit-avoidance inside `play_mb2_no_plasma` (zero RAM writes).
  MB2 cleared damageless (`pre-rainbow E=357`), surviving Rainbow Beam and
  exiting MB3 at `E339`. All seven escape rows (196–202) cleared on the first
  attempt using KPDR escape skills (`escape.climb_spark` vertical shinespark in
  `580f`, `play_ship_launch_searched` to `gs=38` in `935f`).

### V11 opening trial

`prkd_v11_phantoon_entry_clean` replays **52 crossings in 53,170f from
power-on**, 2,794f faster than the corresponding part of the Business Center
tape. It uses the opening of `v11_r339_fast9_clean` through row 33, Green
Brinstar Main Shaft. PRKD then branches to Early Supers with
`early_supers:play_main_shaft_to_early_supers`. The trial reuses the PRKD
room inputs where they clear, finishes the shifted Noob Bridge transition,
and recalculates the Moat Missile crossing. It enters Phantoon with
E59 M7 S0 PB2. Guarded power-on replay matched every planned crossing, leave
and final state with zero state loads, RAM writes or deaths.

`prkd_v11_phantoon_clean` extends the trial through the Phantoon fight and
Basement exit in **60,621f from power-on**. The rematched fight and drop
sweep leave E64 M15 S2 PB5. The older opening reaches the same crossing
in 63,335f and leaves E189 M10 S0 PB2. The V11 trial saves **2,714f through
row 53**. The full guarded replay matched all 53 crossings, settled leaves
and the final snapshot (`2f5975b11e3f…`) with zero interventions or deaths.
The lower-energy Phantoon leave still needs to be carried through the
Wrecked Ship and the spikes in Bowling Alley.

The V11 mainline skips the Spazer pickup. Its fast Below Spazer crossing
starts on the lower west floor. A direct run from PRKD's higher east entry,
after collecting Spazer, stalled before the drop (`row_074_v11_baseline.log`).
The PRKD route needs a descent that also replaces the Super recovered by the
current return.

### Coverage survey (2026-12-02)

`scripts/tools/prkd_coverage.py` reads the per-leg results the three coverage
probes left in `recordings/speed_benchmarks/prkd_v1/{norfair,gravity,late}_coverage/`
and writes [`prkd_coverage.json`](prkd_coverage.json), one row per leg. It reads
the probe records without starting the emulator. The table captures the
original survey. The sections above record later power-on proofs.

| Legs of 202 | Count |
|---|---:|
| On the power-on tape, rows 1–48, audited twice | 48 |
| On the power-on tape since 2026-12-03, rows 49–53, not audited | 5 |
| Covered by a probe from a pin or an earlier leave | 145 |
| – entry kit equals the plan | 73 |
| – only max energy and ammo differ (V10 pins: 5 E-tanks, 25 M) | 65 |
| – item or beam masks differ | 12 |
| Open: 102, 109, 110, 152 | 4 |

The load check of 2026-12-02 put every one of the 193 result files' leave
states into the room and energy its result records.

What the 150 do not show:

- **Few are chained.** 79 start from the previous leg's leave; 70 runs start
  from a pin. The longest run is legs 72–80, and only legs 48–52 hang off the
  banked West Ocean leave. Of the 67 pin starts that follow a covered leg, 16
  match that leave in energy and ammo and 34 start richer in at least one
  (leg 53 starts with +142 energy, +9 M, +1 S, +5 PB over leg 52's leave).
  Rerun those from the real leave when the tape reaches them.
- **The code is off the tape path.** About 110 results come from functions
  defined in the probe scripts (`gravity_coverage/prkd_gravity.py`, 1,217
  lines; `late_coverage/probe.py`, 1,095; `norfair_coverage/traversal.py`, 376),
  about 20 replay decoded VOD inputs, and about 20 call package skills. All of
  `recordings/` is gitignored. Only the Ridley, Draygon and Mother Brain
  fights live in `combat/prkd_*.py`, and `prkd_v1.json` binds rules through
  row 48.
- **Open legs.** 102: `double_to_wave_prkd` ran past the missile pack
  (`gravity_coverage/un_speed_94_103.log`). 109: two attempts in
  `traversal.py`, none pass. 110: no attempt. 152: `fishtank_up_beam` timed
  out (`late_coverage/p_fish152.log`).
- **Pace.** The banked 48 legs end at 52,404f (14:32); the second VOD is at
  9:26 at the same point. The covered legs total 122,455f against the VOD's
  110,722f over the same legs, but on pins with the wrong kit, so read that as
  rough.

Legs 48–52 are now bound and on the tape (see
[West Ocean to Phantoon](#west-ocean-to-phantoon-legs-4852-build-rows-4953)),
so the 150 covered legs above became 145. Next is leg 53 from the real
Phantoon leave.

### Reference HUD & ammo budget (`dbDYK6db_uo`, 60fps)

Frame-by-frame HUD extraction across all 202 legs of the second VOD lives in
`refs/yt_reference/dbDYK6db_uo/inputs/hud_60fps.npz`,
`dataset/room_hud_metrics.{json,csv}`, `dataset/hud_events.json`,
`dataset/prkd_v1_vs_vod_hud.json`, and the enriched `dataset/per_leg/*.npz`
files (exact conservation across all 202 legs: 140 M, 61 S, 32 PB spent/gained).

- **Entering West Ocean (leg 48):** ShinyZeni arrives with **121 HP, 14/15 M,
  4/5 S, 2/5 PB** vs `prkd_v1_west_ocean_clean`'s **19 HP, 10/15 M, 1/5 S,
  3/5 PB**. Both spent the same 4 Supers on mandatory green doors (legs 35, 37,
  39, 42); ShinyZeni gained +2 S in Noob Bridge (leg 39) and +1 S in
  Caterpillar return (leg 44, where he spent 1 PB + 1 M while `prkd_v1` kept
  the PB). The −102 HP gap comes from Green Pirates Shaft (−60), Early Supers
  (−30), Dachora (−25), Big Pink (−15), and Green Hill Zone (−50); `prkd_v1`
  took 0 damage across legs 40–47 (vs ShinyZeni's −68).
- **West Ocean → Phantoon ammo requirement (legs 48–52):** Leg 48 (West Ocean)
  spends **1 mandatory Super** on the green Wrecked Ship Entrance door
  (`rel=480f`), dropping `prkd_v1` to **0 Supers**. Leg 50 (WS Main Shaft)
  drops through the floor hatch to the Basement. That hatch is **green**
  (PLM `0xC87E` at (1128, 2008), read from the ROM on 2026-12-03), not red, so
  it takes a Super and the banked tape cannot pass it: see
  [Supers and energy before the Wrecked Ship](#supers-and-energy-before-the-wrecked-ship-2026-12-03).
  Leg 51 (Basement) opens Phantoon's Gadora eye door (`1 S` in VOD, or **3 M**
  at 0 S). The VOD reaches Phantoon with **121 HP, 13 M, 1 S, 2 PB** (VOD spends
  30 M + 1 S and farms +26 M, +4 S, +1 PB, +118 HP inside Phantoon to exit at
  **199 HP, 9 M, 4 S, 3 PB**, needed for Bowling Alley's −120 HP spike run).

---

## Why PRKD as a leg-level skill target

**Boss order:** **Phantoon → Ridley → Kraid → Draygon → Mother Brain** (`P → R → K → D`).

Extracted and 100% graph-verified (`full_room_graph.json`, **0** adjacency mismatches) from ShinyZeni's **40:22.01** Any% World Record (`https://www.youtube.com/watch?v=NmMx9s-77Qo`, 2025-01-31):

| Metric | PRKD (`prkd_route.json`) | KPDR (`v10_mainline.json`) |
|---|---:|---:|
| Total room legs | **202** (201 transitions + Ship) | 221 rooms |
| Unique rooms visited | **128** | ~150+ |
| Rooms shared with KPDR | **124 / 128 (96.9%)** | — |
| PRKD-only rooms | **4** (`0xCDA8`, `0xAE07`, `0xAE32`, `0xD104`) | — |
| Final `items_mask` (`$09A4`) | `0x3125` (Morph, Bombs, Gravity, Hi-Jump, Speed, Varia) | `0x332D` (+Space Jump, +Screw Attack) |
| Final `beams_mask` (`$09A8`) | `0x1007` (Charge, Spazer, Ice, Wave) | `0x100B` (Charge, Ice, Wave, Plasma) |
| Final capacity | **3 E-Tanks** (399 HP), **20 M**, **10 S**, **5 PB** | 4 E-Tanks (499 HP), 25 M, 10 S, 5 PB |
| Skipped major items | **Plasma, Space Jump, Screw Attack**, Grapple, Spring Ball, X-Ray, Reserves | Grapple, Spring Ball, X-Ray, Spazer |
| Skipped bosses | **Spore Spawn, Crocomire, Golden Torizo** | Spore Spawn, Crocomire |

**Key route mechanics observed in the VOD:**
- **Gravity before Norfair (12:59):** In vanilla Super Metroid, Gravity Suit prevents both superheated room damage and lava damage. Getting Gravity first eliminates the need for Varia before Norfair/Ridley.
- **Spazer instead of Plasma:** Skipping Plasma Beam saves the entire east-Maridia Plasma loop; Charge+Spazer+Ice+Wave supplies endgame DPS for Ridley, Metal Pirates, Botwoon, and Mother Brain.
- **Lower Norfair GT / Screw Attack Skip:** Enters `Fast Pillars Setup Room` (`0xB3A5`) directly east from `Main Hall` (`0xB236`), skipping Acid Statue, Golden Torizo, and Screw Attack.
- **Varia after Kraid ("Rainbow Shield", 26:43):** Grabbed strictly so Mother Brain's Rainbow Beam deals 300 instead of 600, letting 3 E-Tanks (399 HP) survive without a Reserve Tank.
- **Draygon without Space Jump (30:10):** Shinespark / Blue Suit kill and immediate wall-jump/spark exit, skipping Space Jump Room and exiting Maridia westbound via `Botwoon → Mt. Everest → Red Fish Room → Caterpillar`.
- **Mother Brain Zeb Skip:** Clips past the Zebetites without spending ammo, then clears MB1/MB2 with Wave+Ice+Spazer+Charge.

---

## Split overview (10 LiveSplit segments)

| Split | LiveSplit | RTA | Legs | Key pickups / Boss | Core PRKD delta vs KPDR |
|---|---|---:|---:|---|---|
| `s01_bombs` | `its too hard` | 4:37 | 0–26 | Morph, 5M, Bombs · **Bomb Torizo** | Identical path to KPDR V6/V11 opening |
| `s02_alpha_pb` | `Alpha PB` | 8:24 | 27–43 | E-Tank #1, Early Supers (5S), 5M, Charge, Alpha PB (5PB) | Climbs Red Tower UP immediately (**no HJ / Speed / Varia**) |
| `s03_gravity` | `Purple Suit!` | 12:59 | 44–62 | Moat 5M, WS West 5S, **Gravity Suit** · **Phantoon** | **CWJ Moat**, no-Speed West Ocean, low-kit Phantoon, WS West Super |
| `s04_wave` | `E Z Segment` | 18:52 | 63–103 | Spazer, E-Tank #2, Hi-Jump, Ice, Speed, 5M, Wave | Gravity blocks heat; picks up Spazer + Ice before Speed/Wave |
| `s05_ridley` | `Myah!` | 23:15 | 104–120 | *(none)* · **Ridley** (skips Ridley E-Tank) | Single Chamber → Spiky Platforms → Volcano; **GT Skip**; **no SJ/Screw/Plasma** |
| `s06_kraid_varia` | `Rainbow Shield` | 26:43 | 121–142 | **Varia Suit** · **Kraid** | No-SJ LN escape; enters Kraid with full midgame kit |
| `s07_draygon` | `Bubba Gump` | 30:10 | 143–162 | E-Tank #3 (Botwoon) · **Botwoon**, **Draygon** | Skips Space Jump Room; **Blue Suit / shinespark + wall-jump exit** |
| `s08_g4` | `Tiny Details` | 32:28 | 163–182 | *(none)* | Westbound Maridia exit via `Red Fish Room → Caterpillar`; skips Gunship refill |
| `s09_big_boy` | `32x32` | 35:28 | 183–190 | *(none)* | Identical to KPDR Tourian entry + Metroids 1–4 + Big Boy |
| `s10_ship` | `Oats` | 40:22.01 | 191–201 | *(none)* · **Mother Brain** | **Zeb Skip** + 3-ETank/no-Plasma MB + Escape Climb spark |

---

## Leg reuse breakdown (202 legs)

| Reuse class | Legs | Meaning |
|---|---:|---|
| `direct_reuse` | **68** | Exact `(from_room, to_room)` exists in KPDR `v10/v11` with compatible loadout |
| `multi_room_decomposed` | **63** | Already cleared in KPDR inside bundled multi-room skills or baseline tape; decompose into 1-room leg skills per ADR 0010 |
| `loadout_adapted` | **53** | Same `(from_room, to_room)` as KPDR, different loadout (leaner in P/R/D/MB, richer in K) |
| `prkd_new_crossing` | **18** | 4 PRKD-only rooms + `Main Hall → Fast Pillars` GT Skip + 9 westbound Maridia exit legs |

### The 4 PRKD-only rooms
1. `0xCDA8` **Wrecked Ship West Super Room** (leg 55) — +5 Supers (total 10S for Ridley/Kraid/Draygon).
2. `0xAE07` **Spiky Platforms Tunnel** (leg 106) — direct shortcut from Single Chamber toward Kronic Boost.
3. `0xAE32` **Volcano Room** (leg 107) — links Spiky Platforms Tunnel to Kronic Boost.
4. `0xD104` **Red Fish Room** (leg 172) — Maridia westbound exit (`Mt. Everest → Red Fish → Caterpillar`).

---

## Skill isolation & KPDR reuse matrix

Every leg in [`prkd_route.json`](prkd_route.json) tags its required atomic skills (`skill_catalog`: **34** total, **19 green**, **15 partial**, **0 missing**).
The tables use zero-based leg indexes. R numbers in the comparison are one-based.
Partial includes route-specific implementations and damage-based substitutes. A profile binding alone cannot establish that a technique fired or works on shifted entries.

### Priority 1 — High KPDR backport value (build once, upgrades both PRKD and KPDR `v10_mainline`)

| Skill / Tech | Status | PRKD legs | Direct KPDR `v10_mainline` payoff |
|---|---|---:|---|
| `canZebSkip` | **partial** | 1 (leg 194 MB) | Ice clip in `combat/mother_brain.py`. Verify actual entry and ammo before KPDR reuse. |
| `boss.draygon_shinespark_bluesuit` | **partial** | 1 (leg 162) | Directly fixes V10's #1 loss (`draygon_r210`, −8,322f / −2:18.7) |
| `boss.ridley_no_plasma` | **partial** | 1 (leg 121) | Faster Ridley lookahead fixes V10's #2 loss (`v10_ridley_r271`, −2,135f) |
| `boss.phantoon_prkd_fast` | **partial** | 1 (leg 52) | Faster 1–2 round Phantoon cuts KPDR `r140` |
| `combat.kihunter_dodge` | **partial** | 2 (legs 46, 129) | Replaces the **last static override** (`waver_climb_r134`) in `v10_mainline.json` |
| `canMockball` | **partial** | 2 (legs 34, 83) | Reusable builder for Early Supers & Ice Gate on KPDR |
| `canBombHorizontally` / `canCarefulJump` | **partial** | 9 / 119 | Replaces KPDR bomb-jump / climb losses (plan items `r79`, `r85`, `r88`, `r127`) |
| `boss.mother_brain_no_plasma` | **partial** | 1 (leg 194) | Tighter MB1/MB2 search speeds up KPDR `r331` |

### Priority 2 — PRKD-enabling skills (also serve Map Rando & leaner-loadout KPDR)

| Skill / Tech | Status | PRKD legs | Rooms / Notes |
|---|---|---:|---|
| `canCWJ` | **partial** | 1 (leg 47) | Verified for the PRKD Moat Missile setup in `play_prkd_moat_to_west_ocean` |
| `canBlueSuit` | **partial** | 1 (leg 162) | v8 exits with Blue Suit at E150 and sparks through Colosseum. Check health and carry through R165. |
| `combat.ninja_pirate_dodge` | **partial** | 1 (leg 114) | Worst Room clears with 50 damage on v8. Test a clean dodge through the PB descent. |
| `combat.metal_pirates_no_plasma` | **partial** | 1 (leg 118) | `Metal Pirates Room` (`0xB62B → 0xB482`) on Charge+Wave+Ice+Spazer / Supers |
| `canMoonfall` | **partial** | 3 (legs 2, 12, 13) | Check approach pose and the next landing. |
| `canSpecialBeamAttack` | **partial** | 5 (legs 52, 118, 121, 141, 157) | Verify beam selection, PB cost and kill time against the room-specific clear. |

### Already `green` and directly reusable across PRKD (19 skills)
- **Movement (`routes/skills/`):** `canDash`, `canDoorCarry`, `canMidAirMorph`, `canWallJump`, `canPreciseWallJump`, `canConsecutiveWallJump`, `canShinespark`, `canHorizontalShinespark`, `canShinechargeMovement`, `canMidairShinespark`, `canShortCharge`.
- **Combat & bosses (`SKILL_REGISTRY`):** `boss.ceres_ridley_wait_damage`, `boss.bomb_torizo`, `boss.kraid_quick_kill`, `boss.botwoon_fast`, `boss.mb3_hyper_closeout`, `combat.attic_clear`, `combat.baby_kraid_clear`, `combat.metroid_ice_missile`.

---

## Power-on Clean credits and multi-seed race (2026-12-06)

Both full power-on Clean PRKD completions (`prkd_v1`) passed guarded loadless
replay (`build_policy_chain` with `use_checkpoint_seed=False, verify_power_on=True`,
`allowed_detour_rooms={"192": ["0xDD2E"]}`) and independent zero-harness vanilla
ROM audit (`audit_master_tape.py`, ROM SHA-1
`da957f0d63d14cb441d215462904c4fa8519c613`, WRAM `gs=39` final credits verified,
0 state loads, 0 RAM writes, 0 deaths):

| Run | Ceres RNG (`$05E5`) | Ceres→Ship RTA | Power-on→Credits | Final Snapshot SHA-256 | Independent Audit |
|---|---|---:|---:|---|---|
| **Seed A** (`prkd_v1_credits_clean`) | `0x2424` (default boot) | **57:10.35** (`205,821f`) | `227,780f` | `95f219c434aa330d…` | `PASS` (`credits_independent_audit.log`) |
| **Seed B** (`prkd_v1_seed_b_credits_clean`) | `0x9BE5` (+97f `gs=4` wait) | **57:26.25** (`206,775f`) | `228,830f` | `949bd15ee965841d…` | `PASS` (`seed_b_credits_independent_audit.log`) |

Across `205,821` aligned frames from Ceres control start, Seed A and Seed B
diverge on **99.99%** of `$05E5` RNG frames (`205,810 / 205,821`) and **67.46%**
of controller inputs (`138,840 / 205,821`), trading the lead three times:

| Split | Seed A | Seed B | Delta (B − A) | Key Swing |
|---|---:|---:|---:|---|
| `s01_bombs` | `06:30.23` | `06:17.12` | `-13.12s` | Parlor `-883f`, Bomb Torizo `+119f` |
| `s02_alpha_pb` | `11:18.63` | `11:06.27` | `-12.37s` | Early Supers `-28f` |
| `s03_gravity` | `18:12.68` | `17:43.53` | `-29.15s` | Phantoon `+173f`, Attic `-749f`, Bowling `-248f` |
| `s04_wave` | `26:19.42` | `26:25.90` | `+6.48s` | **Lead change #1:** Bat Cave stock `+1,624f` |
| `s05_ridley` | `30:55.05` | `30:59.30` | `+4.25s` | Ridley `+443f` (`7,344f` vs `6,901f`) |
| `s06_kraid_varia` | `38:26.98` | `38:19.62` | `-7.37s` | **Lead change #2:** Kraid 4-Super quick-kill `-1,310f` (`-21.83s`) |
| `s07_draygon` | `43:52.27` | `43:42.93` | `-9.33s` | Botwoon `+313f`, Draygon `-448f` (`-7.47s`) |
| `s08_g4` | `48:32.17` | `48:25.53` | `-6.63s` | Everest `+187f`, Red Fish `-60f` |
| `s09_big_boy` | `50:22.97` | `50:18.50` | `-4.47s` | Metroids 1–4 `+145f` net, Hopper `-71f` |
| `s10_ship` | `57:10.35` | `57:26.25` | `+15.90s` | **Lead change #3:** Mother Brain `+1,357f` (`+22.62s`), Ship `-153f` |

Side-by-side 1080p60 race video (`review race` subcommand in `review/race.py`):
`snes/super_metroid/recordings/speed_benchmarks/prkd_v1/prkd_v1_multiseed_race.mp4`
(`1920×1080 @ 60fps`, `220,222` frames, H.264 + 32 kHz stereo AAC).

---

## PRKD v2 — KPDR V11 & TAS Port Pass (2026-12-07)

[`prkd_v2`](../../policies/route_profiles/prkd_v2.json) ports the fastest existing KPDR V11 & TAS room skills into the 202-leg PRKD route and benchmarks every single room apples-to-apples against ShinyZeni's #2 WR (`dbDYK6db_uo`, 40:36.63 LiveSplit / `40:43.08` entry-to-entry): see [`PRKD_V2_ROOM_COMPARE.md`](PRKD_V2_ROOM_COMPARE.md) and [`PRKD_V2_ROOM_COMPARE.csv`](PRKD_V2_ROOM_COMPARE.csv) (generated by `scripts/tools/prkd_room_compare.py`).

- **Tape:** `recordings/speed_benchmarks/prkd_v2/prkd_v2_credits_clean.{json,npz}`
- **Ceres→Ship RTA:** **`54:50.15`** (`197,409f`) — **`-8,412f` (`-2:20.20`)** faster than `prkd_v1` Seed A (`57:10.35`)
- **Power-on→Credits:** **`219,367f`** (`13,416f` credits tail; `0` state loads, `0` RAM writes, `0` deaths, `detour_rows=[192]` declared Tourian Recharge dip)
- **Independent zero-harness vanilla ROM audit:** **PASS** (`recordings/speed_benchmarks/prkd_v2/credits_independent_audit.log`, ROM SHA-1 `da957f0d63d14cb441d215462904c4fa8519c613`, snapshot `93b9c30f855e9679…` exact match, WRAM `gs=39` final credits verified)

### Key V11 / TAS upgrades realized in PRKD v2

| Rows | Rooms / Upgrades | PRKD v1 | PRKD v2 | Gain |
|---|---|---:|---:|---:|
| R0–33 | V11/TAS opening (Climb Return, Parlor→Flyway, Bomb Torizo, Parlor Alcatraz) | `36,046f` | `33,250f` | **`-2,796f`** (`-46.6s`) |
| R37 | Dachora (`brinstar.dachora_to_big_pink_fast`) | `1,270f` | `955f` | **`-315f`** (`-5.2s`) |
| R38 | Big Pink Missile + Charge (`play_dachora_entry_missile_charge_fast`, 0 dmg) | `4,406f` | `2,198f` | **`-2,208f`** (`-36.8s`) |
| R45 | Caterpillar (`play_caterpillar_to_elevator_searched`, skips Cacatac farm) | `1,360f` | `1,221f` | **`-139f`** (`-2.3s`) |
| R58, R62 | Attic (`-555f`) + Bowling Alley (`-248f`, +52f off WR #2) | `4,663f` | `3,860f` | **`-803f`** (`-13.4s`) |
| R72 | Below Spazer reactive (`play_prkd_below_spazer_to_spazer`, replaces RLE) | `1,291f` | `863f` | **`-428f`** (`-7.1s`) |
| R83 | Business → Ice Gate (skips Zeela farm — **3f faster than WR #2**) | `495f` | `403f` | **`-92f`** (`-1.5s`) |
| R136 | Business → Warehouse (`norfair.business_super_to_warehouse_search`) | `1,054f` | `981f` | **`-73f`** (`-1.2s`) |
| R142 | Kraid 4-Super quick-kill (`play_prkd_kraid_to_varia`) | `3,130f` | `1,807f` | **`-1,323f`** (`-22.1s`) |
| R145–147 | Kraid Return TAS (`eye_to_baby_tas`, `baby_kraid_return_tas`, `kihunter_return_tas`) | `3,004f` | `1,108f` | **`-1,896f`** (`-31.6s`, 15f total off WR #2) |
| R154–173 | Everest low-HP (`-130f`), Botwoon (`-206f`), Draygon (`-152f`), Everest Return (`-219f`), Red Fish (`-246f`) | `20,519f` | `19,561f` | **`-958f`** (`-16.0s`) |

