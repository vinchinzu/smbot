# V11 handoff: video fixes, then speed from Draygon to the credits (2026-11-28/29)

Owner briefs: make V11 look better than V10 before the Wrecked Ship; then (late
2026-11-29) "carry on with v11 ... keep moving forward segment by segment trimming".

**V11 finishes the game**: `v11_tas_f_clean` is the fastest build, audited
(below). V10 is still the profile named in `AGENTS.md`; promoting V11 is the
owner's call.

**Newest (2026-12-01):** [Faster to Phantoon](v11-phantoon-handoff.md) (rows 77-84,
TAS room follow, Phantoon split against the references), then
[Charge Beam and escape speed](v11-charge-escape-handoff.md). Start with the first.

## Searched Plasma Room exit, rows 224 to the credits joined (2026-11-30, evening)

Owner brief: carry on from the afternoon's next action (row 224).

### Verified full run: `v11_tas_f_clean`

**258,731 frames** power-on → credits, **1:05:46.22 Ceres → Ship** (236,773f),
**4,862f (81.0s) faster** than `v11_tas_a_clean`. Rows 1–223 are
`v11_tas_e_clean`'s; rows 224–339 ran live and **nothing after row 224
missed**. Power-on proof, `chain --replay --require-credits` and the independent
audit (`v11_tas_f_audit.log`) PASS: snapshot `bf7eba220c4d…`, credits verified
in WRAM, vanilla ROM, zero state loads, RAM writes or deaths. The audit script
still carries the uncommitted `dev/common.py` change, so the committed version
(raw `retro`, no repo code, run on `Xvfb`) was run too: PASS, same snapshot
(`v11_tas_f_audit_committed.log`). 94.0% controller frames, 4.8% searched, 1.2%
verbatim human (2,918f). No video watched.

| Rows | What | TAS A | TAS F |
|---|---|---:|---:|
| 150–154 | West Ocean to the Caterpillar | 4,363f | 2,927f |
| 155–199 | Hellway and Red Tower to Main Street's door | 6,431f | 6,268f |
| 200 | Main Street | 2,344f | 928f |
| 205 | Botwoon | 3,115f | 3,326f |
| 210 | Draygon | 4,401f | 3,485f |
| 219–222 | Butterfly to Plasma Tutorial | 2,453f | 2,736f |
| 224 | Plasma Room exit | 1,150f | 871f |
| 225–235 | Maridia return | 5,458f | 4,804f |
| 271–274 | Ridley and the tank | 6,650f | 5,757f |
| 316–330 | Metroid rooms to the Rinka Shaft | 8,116f | 8,117f |
| 333–339 | Escape and Ship | 5,451f | 5,977f |

Outside rows 150–154, 200, 219, 222, 224 and the Botwoon reserve, the
differences are the same skills meeting a new arrival.

Artifacts in `recordings/speed_benchmarks/v11_wip/`: `v11_tas_f_clean`
(+ `_splits.json`), `v11_tas_f_{build,replay,audit,audit_committed}.log` and
`v11_tas_f_profile.json`. Nothing is committed.

Every segment against 55:00 is in
`recordings/review/v11_tas_f_clean/review.md`: **+10:46 at the Ship**, most of
it Ridley (+4:50, Plasma to Ridley), G4 (+2:31), the Ship segment (+1:18),
Hi-Jump (+1:02), Speed (+46s) and Charge (+45s). `review video` starts at Ceres
entry and shows the same table; the full-run video has not been rendered.

### The Plasma Room exit (row 224)

`maridia/plasma_return.py:play_plasma_room_exit_searched` runs
`beam.clear_room` on the six pirates, beam only, so it leaves with every round
it came in with. A vertical room needed three things the clear search lacked;
each applies only to a spec that sets it. The Attic clear, the other user, run
again from the tape's row-143 pin, produced the tape's 1,074 frames of buttons
exactly:

- `owed`: a `Tour`, the shortest travel through the room's open blocks to every
  live pirate and then the hatch (distance in x says nothing across floors);
- `flights` + `pilot`: macros whose A button is chosen from live RAM, because an
  8-frame macro cannot hit the Space Jump cadence;
- `holds`: aim-down shots.

Before `flights` the search cleared once in 1,445f and then timed out. With
them it cleared from all four arrivals tried (the TAS E pin at +0 and +7f, the
Tourian G pin at +0 and +23f): **871, 875, 855 and 921f** to settled, against
1,150f for the scripted order on Tourian G (which fails on the new arrival).
A clear takes about 4 minutes of search alone. There is no fallback.

Seen on a contact sheet of the +0 clear, not tuned: after the right wall pirate
Samus drops about 115px and hunts in the right shaft before the last kill,
about 100–150f. The review report flags nothing in row 224.

### Where to resume

`v11_mainline.json` now holds the candidate's rules (the candidate profile is
removed; the build's exact input is `v11_wip/v11_tas_f_profile.json`). It has
**not been rebuilt from power-on as written**: rows 1–223 come from tapes built
with earlier work profiles. To change row N, build from `v11_tas_f_clean`:

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip; N=335
ONLY=$(python3 -c "import json;d=json.load(open('$SM/policies/route_profiles/v11_mainline.json'));print(' '.join('--only '+r['rule_id'] for r in d['rules'] if r.get('enabled',True) and r.get('mode')!='tape' and r['start_row']>=$N))")
uv run python -m super_metroid.splice policy build $SM/policies/route_profiles/v11_mainline.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_tas_f_clean --stem $W/NEW_clean --no-checkpoint-seed $ONLY
```

- **Escape rooms 3 and 4 (rows 335–336): 2,968f against 2,427f.** Only rows
  337–339 follow, so this is the cheapest next lever. Not investigated.
- Rows 220–221 take 395f more than in TAS A, and Botwoon 211f more.
- Sub-hour is 216,000f Ceres → Ship: **20,773f (5:46) to go.**

## Earlier 2026-11-30 (afternoon): searched Metroid rooms, rows 150-154, and the longer rebuild

Owner brief: "for v11 .. fix the tape rows in the 150s range.. and also pull in
TAS skills for post ridley rooms for biggest chunks; goal is sub 1-hour for v11
or better". Closed at the owner's request with one verified full run and one
verified partial candidate that is not yet joined to it.

### Verified full run: `v11_tas_a_clean`

**263,594 frames** power-on → credits, **1:07:07.25 Ceres → Ship** (241,635f),
**4,431f (73.9s) faster** than `v11_tourian_g_clean`. Rows 1–315 are that
tape's; rows 316–339 ran live. Power-on proof, `splice chain --replay
--require-credits` and the independent audit (`v11_tas_a_audit.log`) PASS:
snapshot `c6233753d7a8…`, credits verified in WRAM, vanilla ROM, zero state
loads, RAM writes or deaths. The other session changed the audit script that day
to build its emulator through `dev/common.py`; the committed version, which uses
raw `retro` and no repo code, passed too with the same snapshot
(`v11_tas_a_audit_committed.log`). No video watched.

| Row | Room | Tourian G | Now | |
|---|---|---:|---:|---|
| 316–319 | Metroid rooms | 6,018f | **2,242f** | new `tourian/metroid_search.py` |
| 322–326 | Big Boy and recharge | 4,398f | 4,323f | same drain and recharge, new arrival |
| 331–332 | Mother Brain | 13,822f | 13,598f | same skill, new arrival |
| 335–338 | Escape rooms | 4,134f | 3,843f | same skills, new arrival |
| 339 | Landing Site | 892f | 836f | new `escape:play_ship_launch_searched` |

- **Metroid rooms:** a search plays short button macros from the live frame and
  ranks them by kills, frozen targets, energy, ammo and progress to the hatch.
  Rooms took 411, 322, 441 and 349f to the hatch and left 499 energy, 25
  Missiles, 10 Supers and 5 Power Bombs. **It has run from one row-316 arrival
  only** (this one; an earlier version cleared from it in 399, 249, 444 and
  647f). Entry offsets and the candidate lineage were not tried. Contrary to
  the usual rule, this skill has no fallback: a room it cannot clear stops the
  build.
- **Row 339 is mostly forced.** The earlier "892f against 286f with a 10s fall"
  was wrong to compare: the "fall" is the gunship's launch, which starts about
  260f into the old row. The reference window ends before it.
- **Profiles:** `v11_mainline.json` now names the Metroid search and the ship
  run. This tape was built from a work copy
  (`v11_wip/v11_tas_a_profile.json`) that also named the Baby skip; the skip
  found nothing and ran the same drain and recharge skills. The mainline names
  those directly and **has not been rebuilt as written**.

### Rows 150–223: verified to row 223, not in a full run

`v11_tas_e_clean` passes the power-on replay to settled row 223 (151,408f, 0
state loads, RAM writes or deaths), **3,415f (56.9s) ahead** of Tourian G at
that row. The independent audit was not run on it. Route:
`policies/route_profiles/v11_tas_candidate.json` (new; mainline plus these rows).

| Row | Room | Tourian G | Candidate |
|---|---|---:|---:|
| 150 | West Ocean (was tape) | 896f | 580f |
| 151 | Moat (was tape) | 641f | 425f |
| 152 | Crateria Kihunter (was tape) | 1,094f | 619f |
| 153 | Red Brinstar elevator (was tape) | 438f | 376f |
| 154 | Caterpillar (was tape) | 1,294f | 927f |
| 156–160 | Red Tower descent and farm | 3,645f | 3,485f |
| 200 | Main Street (was tape) | 2,344f | 928f |
| 205 | Botwoon | 3,115f | 3,326f |
| 210 | Draygon | 4,401f | 3,485f |
| 219 | Butterfly Room (was tape) | 363f | 300f |
| 220–221 | Plasma Spark and Kassiuz | 1,782f | 2,177f |

- **Rows 150–154: 4,363f → 2,927f.** `wrecked_ship/ocean_return.py`. The review
  report flags only a short stall and direction taps in row 152 while the Power
  Bomb on the bottom hatch burns (she wiggles on the hatch; contact sheets in
  `recordings/review/v11_tas_c_clean/sheets/`). Rows 150 and 152 were looked at
  as sheets; no video was watched.
- **Row 200** (`maridia/main_street.py`) was forced: the tape would not rejoin.
  The review flags one 76px fall and one 30-energy hit.
- **Draygon needed Botwoon's ammo.** The new arrival made Botwoon end at 4
  Missiles and 2 Supers, and no Draygon plan finished. `botwoon_r205` now runs
  `combat/botwoon.py:play_botwoon_stocked` (stop at 8 and 3), and Draygon only
  asks to keep a Super she walked in with.
- Row 222 is searched too (`maridia/halls_searched.py`, 259f against 308f).

### Where the candidate stopped (fixed that evening)

**Row 224 was the break:** `maridia.plasma_room_exit` timed out, "pirate in slot 3
still alive", from the new entry (447 energy, 8 Missiles, 2 Supers). It is a
fixed kill order. Replace it with a searched clear (`beam.clear_room`, pirate
ids as `targets`), then continue from the candidate tape:

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip
ONLY=$(python3 -c "import json;d=json.load(open('$SM/policies/route_profiles/v11_tas_candidate.json'));print(' '.join('--only '+r['rule_id'] for r in d['rules'] if r.get('enabled',True) and r.get('mode')!='tape' and r['start_row']>=224))")
uv run python -m super_metroid.splice policy build $SM/policies/route_profiles/v11_tas_candidate.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_tas_e_clean --stem $W/NEW_clean --no-checkpoint-seed $ONLY
```

Rows after 223 have not run from this lineage; expect more fixed skills to miss
(Ridley, Mother Brain and the Super budget are the known swing points). A stopped
build still writes its partial tape, which is the next `--prefix-stem`.

### Baby skip: unfinished, in no profile

`tourian/searched.py:play_big_boy_skip` (falls back to the drain) and
`play_seaweed_to_eye_after_skip`.

- Samus is held in x 517–763 until the Baby lifts off the Sidehopper, so the
  dash west has to arrive at the screen edge as it unlocks.
- A hand-run two-stage search from Tourian G's row-322 pin escaped: about 1,680f
  in the room against 3,065f, but she reached the Seaweed Room with **95 energy**
  (from 283), so the recharge trip would still be needed.
- The packaged skill failed all five dash timings from the new arrival, after
  more than half an hour of searching. It was never seen to succeed end to end.
- Replaying either TAS movie's inputs at many offsets did not escape.

### Sub-hour budget

The goal is 216,000f Ceres → Ship; the verified run needs **25,635f (7:07)**
less. Adding the candidate's 3,415f would give about 238,200f (1:06:10) if the
later rows held, which is a projection, not a run. Known post-Ridley gaps
against the TAS (ceilings): Big Boy and recharge ~2,600f, Mother Brain ~2,100f,
Wasteland and Red Kihunter (rows 278–279, not started) ~2,000f, escape rooms
335–338 ~1,300f, Metroid rooms ~500f. That is about 8,500f, so the rest has to
come from before Ridley (farms at rows 99, 156 and 41, row 84, and the remaining
tape rows 10–12, 18, 20–22, 25–26, 35, 121–126, 137–138, 161, 163).

Artifacts in `recordings/speed_benchmarks/v11_wip/`: `v11_tas_{a,c,e}_clean`,
`v11_tas_a_{build,replay,audit}.log`, `v11_tas_e_{build,replay}.log` and the two
work profiles. Over the ~1,000-line soft max: `maridia/post_draygon.py` 1,010
(plus the files listed further down). Nothing is committed. Another session was
editing `splice/` in this checkout; this one added two small fixes in
`splice/route_policy.py` (the gunship row's ending leave, and a rule whose last
row is folded into an earlier source row) and built from frozen code copies.

## Earlier 2026-11-30: Tourian without tapes, and the slow spots

Owner brief: carry on trimming after Ridley, get rid of tapes, find the slow
spots; the chain may be left broken as long as the breaks are known.

`v11_tourian_g_clean` reaches the credits in **268,025 frames from power-on**,
**1:08:21.10 Ceres → Ship** (246,066f): 2,235f faster than build F to the Ship
and 1,433f faster than build A. Rows 1–316 are build F's; rows 320–338 ran live.
Power-on proof and independent audit (`v11_tourian_g_audit.log`) PASS: snapshot
`f32655faf7d7…`, zero state loads, RAM writes or deaths. 91.3% controller
frames; 28 tape or override rows remain (was 34), all before Ridley. **No video
watched or rendered.**

The build's own proof step crashed with a `TypeError`: another session edited
`splice/assemble.py` while the build was running. The same `replay_tape_chain`
passed when run again, and the report records that second run.

### Tourian rows 320–327 (`routes/kpdr/tourian/searched.py`)

| Row | Room | Build F | Build G | How |
|---|---|---:|---:|---|
| 320 | Hopper Room (was tape) | 483f | 319f | searched, no hits (tape took 90 energy) |
| 321 | Dust Torizo (was tape) | 717f | 277f | searched |
| 322–323 | Big Boy | 3,261f | 3,065f | old drain, searched exit |
| 324 | Seaweed descent (was tape) | 423f | 363f | searched |
| 325 | Recharge (was tape) | 829f | 711f | Missile station only if short, searched hops |
| 326 | Seaweed red hatch (was tape) | 392f | 259f | searched approach, raced Super |
| 327 | Eye Door (was tape) | 1,167f | 572f | searched approach, raced eye shot; waits 43f for the body |
| | **Rows 320–327** | **7,272f** | **5,566f** | **−1,706f** |

The other 529f to the Ship came from the new entries downstream: row 328 −41,
Mother Brain 1–2 −529, escape room 4 −161, escape room 3 +65, Escape Parlor
+138, others ±12. That part is arrival RNG, not a skill change.

### Where the chain broke, and what fixed it

1. **Old Big Boy script, from the new Dust Torizo exit.** Samus settled facing
   east, drifted back into the closing hatch and stayed stuck for all 4,800f.
   `beam.play_door_leg` now takes `ready`, a check run after the settle; these
   legs require that Samus can still run on.
2. **Same script, next try:** its exit stalled on the x=309 pillar. The script is
   split (`metroid_rooms.drain_by_big_boy`; `play_big_boy_room` still produces
   build F's 3,261 frames of buttons exactly) and V11 searches the exit.
3. **A beam does not get through a door that is still opening** (the red hatch):
   race the shot and the hops instead.
4. Nothing after row 327 broke.

Entry offsets (from the row-316 leave, `v11_tourian_offsets.log`): +0, +7 and
+23f all clear rows 320–327, in 5,566f, 5,527f and 5,526f, with the same
Missiles, Supers and energy at the Rinka Shaft. Later offsets and a different
Metroid-room finish were not tried.

### Slow spots after Ridley

Ours is build G from row 320, build F before it. TAS is Sniq any% #3653M room
intervals ([post-G4 report](../research/post_g4/RESEARCH_REPORT.md), [playbook](../research/v7_tas_playbook/PLAYBOOK.md)),
a different core and loadout, so read the gap as a ceiling, not a promise.

| Rows | What | Ours | TAS | Gap | Note |
|---|---|---:|---:|---:|---|
| 316–319 | Metroid rooms | 5,982f | 1,709f | 4,273f | freeze, one Super each, run through the drops |
| 322–326 | Big Boy and the recharge trip | 4,398f | 1,716f | 2,682f | TAS skips the drain and the recharge; Mother Brain then needs the energy from drops |
| 331–332 | Mother Brain | 13,822f | ~11,500f | ~2,300f | Zebetite skip, faster phase 2, close-range phase 3 (estimate without X-Ray) |
| 335–339 | Escape rooms 3, 4, Climb, Parlor, Landing Site | 5,026f | 2,787f | 2,239f | row 339 is 892f against 286f with a 10s fall, and nothing follows it |
| 278–279 | Wasteland and Red Kihunter return | 3,411f | 1,395f | 2,016f | TAS uses no Power Bombs in Red Kihunter |
| 320–321, 327–328 | Tourian rooms just rebuilt | 1,574f | 1,343f | 231f | little left |

No TAS reference, but the review flags missed jumps in rows 280 and 282
(1,164f and 1,266f in all). Statues Room (3,195f) and the gunship refill (1,923f)
are mostly forced.

### Slow spots and tapes before Ridley

Replayed rows left, 22,161f in all: 10–12 (3,390f, override), 18 (1,657f), 20–22
(1,763f), 25–26 (2,486f), 35 (1,060f), 121–126 (2,116f), 137–138 (1,602f),
150–154 (4,363f), 161 and 163 (709f), 200 (2,344f), 219 and 222 (671f). Rows
18, 21 and 35 include forced item boxes.

Worst live or tape rows by flagged idle, fall and bomb-jump time
(`recordings/review/v11_credits_f_clean/review.md`): r156 Red Tower farm (41s at
one spot), r99 Bat Cave farm, r84 Business Center to Hi-Jump, r41 Big Pink, r251
Golden Torizo, r250 Acid Statue (13s stand), r223 Plasma Room (22s fall), r201
Everest, r200 Main Street (tape, seven falls), r117 Ice Snake (12s fall).

Changing any row before Ridley re-rolls everything after it.

### Next

1. Row 339: a searched run to the Ship (no successor to break).
2. Rows 150–154, then 200: searched legs in place of tape.
3. Metroid rooms: a searched clear (`beam.clear_room` with the freeze timer in
   its score) instead of the current kite-and-shoot controller.
4. Rows 278–279, then the Big Boy skip together with the Mother Brain energy
   budget.
5. Ridley's Super budget (below) is still open.

Rebuild from build F's row-316 checkpoint (about 30 minutes):

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip
ONLY=$(python3 -c "import json;d=json.load(open('$SM/policies/route_profiles/v11_mainline.json'));print(' '.join('--only '+r['rule_id'] for r in d['rules'] if r.get('enabled',True) and r.get('mode')!='tape' and 320<=r['start_row']))")
uv run python -m super_metroid.splice policy build $SM/policies/route_profiles/v11_mainline.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_credits_f_clean --stem $W/NEW_clean $ONLY
```

New files: `routes/kpdr/tourian/searched.py`,
`tests/test_tourian_searched.py`. `metroid_rooms.py` is now 1,017 lines. Nothing
is committed.

## Earlier the same line: V11 credits, and the rooms that swing with the entry

`v11_credits_clean` reaches the final credits screen in **269,458 frames from
power-on**: **1:08:44.98 Ceres → Ship** (247,499f), 6:01.6 faster than V9 and
7:57.6 faster than V10. Rows 1–209 are the audited `v11_r209_etank_clean`; rows
210 on ran live from `v11_mainline.json`. Guarded proof and independent audit
(`v11_credits_audit.log`) PASS: snapshot `803e3f8d1136…`, credits verified in
WRAM, zero state loads, RAM writes or deaths. Coverage: 89.4% skill/controller,
8.3% searched, 2.2% human verbatim. **No video watched or rendered.**

Builds on the way (all in `recordings/speed_benchmarks/v11_wip/`):

| Stem | Reaches | Frames | Check |
|---|---|---:|---|
| `v11_r214_etank_clean` | Draygon killed, row 214 | 147,759 | audit PASS `303daae9…` (first-fit fight, 4,611f) |
| `v11_r214_draygon_race_clean` | row 214 | 146,892 | audit PASS `8e79ef6c…` (raced fight, 3,695f) |
| `v11_r270_ln_clean` | Ridley's door | 187,625 | proof PASS; 458.5s ahead of V10, 335s ahead of V9 |
| `v11_credits_clean` | credits | 269,458 | audit PASS `803e3f8d…` |
| `v11_credits_b_clean` | stopped at row 331 | — | rows 212–214 searched; Mother Brain short of Supers |
| `v11_credits_d_clean` | stopped at row 331 | — | kept Super, rows 212–216 searched, Metroid race; Mother Brain died in the rainbow |
| `v11_credits_e_clean` | stopped at row 218 | — | searched 217 left a flying entry the scripted 218 missed |
| `v11_credits_f_clean` | credits | 270,261 | audit PASS `1cf7d6de…`; everything below |

### Changed this session

- **Draygon (row 210), 3,695f** (V10 12,874f, V9 4,552f). `combat/draygon.py`
  `race_draygon_plan` races a per-spark plan (`DraygonCleanConfig.spark_plan`:
  aim offset, frames to hold an open window) from the live entry, one spark at a
  time (144 plans for the first spark, 42 for each next). Holding the first
  window 28f and aiming 4px lower makes it a 2,250 spark, so three sparks kill.
  The skill prints each hold it chose. Replaces the old first-fit lookahead.
- **Draygon hang fixed:** with 1–32 frames of stored spark left, the main loop
  re-entered the armed loop without stepping a frame, forever. The shipped tape
  never got there; holding a window does. It now lets the timer run out.
- **Draygon keeps its Super** (`keep_supers=1`, in build D only). Row 227's gate
  takes a Super. On build A an enemy in row 220 dropped one; on build B none did,
  and row 227 farmed Hirus for 3,326f instead of 1,020f. Keeping it costs 706f at
  Draygon (4,401f). No spark plan picks a Super up from goop drops.
- **Rows 212–216 are searched door legs** (`routes/kpdr/maridia/space_jump_run.py`,
  new; scripted ones stay in `post_draygon.py` for V10). `beam.play_door_leg`
  (new, shared) keeps the best hits of one or more guides and plays the one that
  **settles** first in the next room: the same door frame settled 30f apart
  depending on Samus's height. From the race tape's leaves: row 212 237f (was
  275), 213 417f (471; the arena searches a diagonal and a floor guide), 214 346f
  (413), 215 2,298f (2,718; only the crossing back west is searched, the refill
  trip is unchanged), 216 311f (352). Row 217 then takes 1,326f instead of
  1,171f from the airborne entry. A searched 217 (`play_east_cactus_searched`:
  top crossing and shaft, then tunnel, climb and door) took 1,037f from one entry
  and 1,323f from build E's, where the tunnel leg stalled about 300f at the
  mouth; the scripted 218 then missed its hatch. So row 216 now runs through its
  hatch grounded (319f) and 217–218 stay scripted (1,229f and 317f from that
  entry). The searched 217 is kept, not used.
- **Metroid rooms (rows 316–319) race their weapon plan** (`metroid_rooms.py`
  `play_metroid_rooms_raced`, `MetroidPlan`). Mother Brain fails with 3 Supers
  (no entry delay 0–24 reaches the kneel); she gets 6 only if the Metroid rooms
  leave 9 (`SUPER_RESERVE`; the doors after Big Boy take 3). On build B the fixed
  rule ran low on Missiles and spent 4 Supers. The race keeps the fastest of four
  plans that leaves 9: 6,862f from B's entry (B spent them in 5,878f), and the
  same 5,993f as before from A's.
- **Mother Brain phase 2 dodges by lookahead** (`combat/mother_brain.py`,
  `dodge_lookahead`, off by default; V11 row 331 calls
  `metroid_rooms.play_mother_brain_phase12_dodging`). On build D's entry (7 Supers,
  25 Missiles, 498 energy, the same as build A) every entry delay 0–24 died in
  the rainbow: phase 1 costs about 120, MB2 landed two 80-energy hits, and the
  rainbow drains about 300. Each frame with an MB2 projectile out, the default
  controller is rolled 40f ahead; if it would be hit, eight dodge macros are
  tried and the first 4 frames of the least damaging are played. From D's entry:
  MB2 costs 20 (5 dodges), the rainbow starts at 358, Samus kneels with 58, 5,856f.
- `routes/skills/race.py`: `RolloutSession` is public (the door leg uses it).

### What swings with the entry (build A against B)

Same skills, different arrival after rows 212–214 got faster:

| Row | Room | A | B | Why |
|---|---|---:|---:|---|
| 226 | Kassiuz return | 463 | 839 | not traced |
| 227 | Plasma Spark return | 1,020 | 3,326 | no Super: Hiru farm (fixed by keeping it) |
| 235 | Boyon Gate | 1,505 | 1,913 | not traced |
| 251 | Golden Torizo | 2,393 | 2,515 | not traced |
| 271 | Ridley | 5,123 | 5,959 (build D) | lookahead fight; not traced |
| 331 | Mother Brain | kneel | died (build D) | MB2 hits (fixed by the lookahead dodge) |
| 316 | Metroid rooms | 5,993 | 5,878 | B spent 4 Supers (fixed by the race) |

Build A was the lucky one on rows 226, 227 and 235; a frame saved upstream can
cost far more here. Make these hold up from any entry before trusting a chain
total.

### Build F against build A

`v11_credits_f_clean` is what `v11_mainline.json` builds now from the row-209
prefix: **270,261f**, credits verified, audit PASS (snapshot `1cf7d6de…`). It
is 803f slower than A, but it does not depend on A's lucky rolls:

| Rows | Change | Frames |
|---|---|---:|
| 210 | Draygon keeps its Super (row 227 insurance) | +706 |
| 212–216 | searched legs | −582 |
| 217 | scripted East Cactus from the new entry | +173 |
| 271 | Ridley, same skill, different entry | +836 |
| 331–332 | Mother Brain with the dodge | −437 |
| 336 | escape room 4 | +118 |

With A's Ridley, F would be 33f ahead of A.

### Ridley with Supers (tried, not in the profile)

`lower_norfair_gauntlet.play_ridley_lookahead_supers` adds Super shots to the
40f lookahead while more than 3 Supers remain. From A's entry 4,344f (old
5,123f), from F's 4,967f (old 5,959f). But Samus leaves with 4–5 Supers instead
of 10: the death drops only topped her up before because she was nearly full.
Tourian needs about 10 after Ridley (the Metroid rooms must leave 9, then 3
doors and Mother Brain's 6), so this needs a Super source on the way, or a
check of how many Mother Brain really needs now that phase 2 dodges. A floor of
7 Supers is worse than none (A 5,428f, F 5,763f).

### Next, in route order

1. Ridley: settle the Super budget above, then use the Super lookahead
   (about −800 to −1,000f).
2. Rows 217 and 235. Row 217 took 1,171–1,344f across entries; the searched
   version stalls at the tunnel mouth. Row 235 is 882f with a Super and 1,509f
   without one.
3. Tourian: the Metroid rooms swing by 2,000f with arrival RNG; Mother Brain 3
   (row 332) is about 8,000f, the longest row in the run. Phase 1 still takes
   ~12 ten-energy hits that the same lookahead could avoid. Escape room 4 varied
   by 118f.
4. Promote V11 over V10 as the mainline (owner's call). Changing
   `maridia.draygon_clean` (raced plan, kept Super) also changes what a V10
   rebuild would do at Draygon; V10's banked tape is unaffected.
5. Over the ~1,000-line soft max: `combat/draygon.py` 1,054,
   `combat/mother_brain.py` 1,061, `post_draygon.py` 1,008, `metroid_rooms.py`
   1,006. Candidates to delete: the V8 entry-delay wrappers and the older
   `play_mother_brain_fight`, if nothing calls them.

Nothing is committed. New files: `routes/kpdr/maridia/space_jump_run.py`,
`tests/test_space_jump_run.py`; probes are in the session scratchpad only.

## Draygon's door with the Botwoon tank (row 209), 2026-11-29

`v11_r209_etank_clean` reaches settled Draygon's Room in **141,570 frames from
power-on** with **335/499 energy** (was 111/399), eight Missiles, one Super and
four Power Bombs. Power-on replay and independent vanilla ROM audit
(`v11_r209_etank_audit.log`) match snapshot `f53bbde1a336…`, zero state loads,
RAM writes or deaths. **`draygon_r210` has not been tried from this tape.**

Rows 206–208 are one rule, `etank_halfie_r206`
(`maridia/halfie_climb.py:play_etank_halfie_chain`):

- Searched mid-air morph into the item tunnel (150f), forced message box (399f),
  searched walk west, then a raced short charge that runs through the speed
  blocks into Halfie Climb (614f). The crouch spot in Halfie is raced too, since
  the faster entry slides farther.
- Cost against `v11_r209_maridia_clean`: **+553f** (399f of it the message box).
- Four Puyos in the run-up lane break a run on any hit. The race offers seats at
  x 456–500, 380–440 and 60–140 and plays the fastest clear one. Offsets 0, 3, 7,
  13, 23, 29, 41 and 59 all reached Draygon's door from the row-206 pin with
  335 energy; rows 206–209 took 3,014–3,092f.
- The Puyos are not farmed (energy is full after the tank). Ammo could be farmed
  there if Draygon needs it.
- `routes/skills/race.py` is the trial race moved out of `wrecked_ship/moat.py`;
  the Moat rows were not rebuilt on it.
- No video was watched.

Rebuild from the row-209 tape:

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip
uv run python -m super_metroid.splice policy build $SM/policies/route_profiles/v11_mainline.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_r209_maridia_clean --through-row 209 --stem $W/NEW_clean \
  --only etank_halfie_r206 --only precious_direct_r209
```

## Maridia to Draygon's door (rows 161–209), 2026-11-29

`v11_r209_maridia_clean` reaches settled Draygon's Room (`0xDA60`, `(472, 139)`)
in **141,017 frames from power-on**, **18,061f (301s) ahead of V10** at row 209,
with 111/399 energy, eight Missiles, one Super and four Power Bombs. Every row
ran the V10 executor or tape from the new entry with no changes.

- Rows match V10 within 11f except Botwoon (row 205): 3,115f against 2,541f,
  leaving 260 energy (V10 285), eight Missiles (10) and three Supers (4).
- Energy runs 25 below V10 at the Draygon door: 9 behind at row 161, 16 after
  Main Street, 25 after Botwoon.
- The guarded power-on replay passed (snapshot `947720928fc8…`, zero state
  loads, RAM writes or deaths). The independent audit was **not run** past row
  160.

## One tape to the Gravity Suit and back to Red Tower (rows 109–160), 2026-11-29

`v11_r160_suit_clean` carries the new Wave rows through the Gravity Suit to the
settled Red Tower return (`0xA3DD`, `(39, 139)`) in **127,312 frames from
power-on**, **18,648f (310.8s) ahead of V10** at row 160. Samus leaves with
385/399 energy, 16 Missiles, five Supers, five Power Bombs and items `0x3125`.
The guarded power-on replay and the independent vanilla ROM audit
(`v11_r160_suit_audit.log`) match snapshot `1995e0074b57…` with zero state
loads, RAM writes or deaths.

| Row | Room | V10 | Now |
|---|---|---:|---:|
| 140 | Phantoon (fight, drop sweep, exit) | 4,268f | 5,953f |
| 141 | Powered Basement | 1,641f | 600f |
| 142 | Main Shaft | 2,194f | 1,462f |
| 143 | Attic | 2,096f | 1,074f |
| 144 | West Ocean | 1,006f | 1,044f |
| 145 | Pancakes and Wavers | 558f | 364f |
| 146 | Homing Geemer | 284f | 287f |
| 147 | Bowling Alley (1,938f of it is the statue ride) | 2,949f | 2,624f |
| 148–149 | Gravity Suit pickup and exit | 1,120f | 949f |
| 150–154 | West Ocean to Caterpillar, still old tape | 4,363f | 4,363f |
| 155 | Hellway to Red Tower | 564f | 558f |
| 156–160 | Red Tower descent and farm | 4,220f | 3,645f |

- **Rows 109–149 ran live** from `v11_mainline.json`, from the Wave leave, with
  no replayed search buttons. Rows 1–108 are the `v11_r108_wave_clean` prefix,
  whose rows 100–106 still replay recorded buttons.
- **Two builds, not one:** rows 109–142 come from `v11_r160_merged_clean` (it
  stopped at row 152), rows 143–160 from a second build on that prefix. One
  build from row 109 with the final code has not been run.
- **Bowling Alley:** the floor is all spikes. The grab search now sees the
  invulnerability timer and may lose at most 90 energy (`BeamSpec.max_damage`),
  so it takes three hits instead of four. From one entry that was also faster:
  a 452f grab leaving 106 energy, against 509f and 76. Two hits found nothing.
- **Attic keeps one Super** (`ClearSpec.keep`). Without it the old tape at row
  152 presses Select past the missing weapon and never lays its Power Bomb. A
  reserve alone did not work: paths spent the Super for a kill and could not
  leave.
- **Row 149 is new** (`gravity_run:play_gravity_to_ocean`); row 148 ends after
  the suit sequence.

### What a viewer still sees on rows 140–160

From `recordings/review/v11_r160_suit_clean/review.md` and one contact sheet
(row 144). No video was watched.

| Rows | Findings |
|---|---|
| 140 | 14 pauses (one of 17s after the last hit), 4 hits |
| 141–143 | short stands, two flagged dips, one 8-energy hit |
| 144 | the ball rolls back and forth about 90f under one bomb jump |
| 147 | the three planned spike hits, then the forced ride |
| 150–154 | old tape: bomb jumps at rows 151 and 152, about 7s of stands in row 154 |
| 156 | 41s of farming at one spot |

### Follow-ups, row 150 on

1. Rows 150–154 want searched legs. They also remove the reason for the Attic's
   Super floor.
2. Row 144: reward a bomb at column 28 (`_BOMB_X`, as the Basement tunnel does).
3. Row 156: Samus now arrives with 168 energy and one Super; see whether the
   farm can be shorter.
4. Row 140: the Phantoon fight ran 5,953f here and 5,043f on the earlier tape,
   against V10's 4,268f. It is the largest loss to V10 in these rows.
5. Rows 117–118 are 235f slower than V10; row 107 still waits 15f.
6. `gravity_collect.py` tape hops stay: V10's profile and the assisted spine
   still use them.
7. Searches were tried from the entries the builds produced, not across entry
   offsets.

Rebuild from the Wave leave (writes a new stem; the searches take about an hour):

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip
ONLY=$(python3 -c "import json;d=json.load(open('$SM/policies/route_profiles/v11_mainline.json'));print(' '.join('--only '+r['rule_id'] for r in d['rules'] if r.get('enabled',True) and 109<=r['start_row'] and r['end_row']<=160))")
uv run python -m super_metroid.splice policy build $SM/policies/route_profiles/v11_mainline.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_r108_wave_clean --through-row 160 --stem $W/NEW_clean $ONLY
```

## Wave Beam detour (rows 100–107), 2026-11-29

Owner brief: the Wave Beam rooms looked human, slow and full of misses. Make them
fast from the TAS and join the next room; do not run the whole route.

`v11_r108_wave_clean` is power-on proven (84,514f, settled Frog Speedway, vanilla
ROM, zero state loads, RAM writes or deaths). It is built on rows 1–99 of
`v11_r139_ocean_spark_clean`. No independent audit yet.

| Row | Room | Before | Now | Saved |
|---|---|---:|---:|---:|
| 100 | Bubble Mountain drop | 418f | 312f | 106f |
| 101 | Single Chamber | 710f | 464f | 246f |
| 102 | Double Chamber and Wave Beam | 2,377f | 1,577f | 800f |
| 104 | Wave Beam Room exit | 633f | 258f | 375f |
| 105 | Double Chamber return | 1,209f | 555f | 654f |
| 106 | Single Chamber climb | 831f | 465f | 366f |
| 107 | Bubble Mountain to Farm | 1,614f | 1,556f | 58f |

- **2,605f (43s) ahead** at row 108. Leave there: 377 energy (was 207), 15
  Missiles (was 5), 5 Supers (same).
- Review findings, rows 100–106: was 14 pauses, 6 damage events, 3 falls and a
  dither; now two pauses, both forced item boxes (399f each).
- Skills are `*_searched` functions in `routes/kpdr/wave/` (shared parts in
  `searched.py`). The line follows Sniq 100% #4010M without its shinesparks or
  damage boost. The Wave door takes five Missiles; one Super is 38f faster but
  leaves the route a Super short.
- **How the tape was built:** rows 100–106 replay the buttons the searches made
  from this tape's own leaves (`v11_wip/wave_overrides/`, `PYTHONPATH` that
  folder). `v11_mainline.json` names the live skills; a build from it has not been
  run, and the skills were not tried at other entry offsets.
- **Rows 108 on:** rebuilt on this leave in `v11_r160_suit_clean` above. The row
  140–143 tapes below still carry the old rows 100–107.

Open: row 107 is still the old button script behind a **15f stopgap wait**
(`bubble_to_farm_after_wave`; it clears 12 of entry offsets 0–47) and wants
searched legs. The Kamer crossing (303f) still has stray shots. Row 99's Gamet
farm (2,524f) is the next big wait and may now be unnecessary.

Video: `v11_wip/ab_wave_r100-107.mp4` (old beside new).

## Phantoon to the Attic exit (rows 140–143), 2026-11-29

Owner brief: take Phantoon's pickups, make sure the room still joins, speed up
the rows to Gravity Suit, and replace tape replays with searched skills. Closed
early at the owner's request.

`v11_r143_gravity_wip_clean` reaches settled West Ocean after the Attic
(`0x93FE`, `(2008, 114)`) in **115,955 frames from power-on**, 249.0s ahead of
V10 at the same row. Samus leaves with 196/399 energy, seven Missiles, no
Supers and five Power Bombs. The guarded power-on replay and the independent
vanilla ROM audit (`v11_r143_gravity_wip_audit.log`) match snapshot
`5e7ffcf01077…` with zero state loads, RAM writes or deaths.

| Row | Room | V10 | Now |
|---|---|---:|---:|
| 140 | Phantoon (fight, drop sweep, exit) | 4,268f | 5,043f |
| 141 | Powered Basement | 1,641f | 595f |
| 142 | Main Shaft | 2,194f | 1,462f |
| 143 | Attic | 2,096f | 1,873f |

- **Phantoon** now takes the death drops with `beam.sweep_drops` (60f): it
  leaves with 233 energy, six Missiles, two Supers, five Power Bombs and passes
  its exit rule. The fight itself runs longer than V10's on this entry; it was
  not tuned.
- **New owner:** `routes/kpdr/wrecked_ship/gravity_run.py`, one searched leg per
  room, with only room geometry fixed. Shared additions: `BeamSpec.goal_words`
  (blocks that must be open at the goal), `beam.clear_room` (kill what a gray
  door counts, then leave, with an ammo reserve) and
  `controller_common.wait_item_box` (Varia uses it too).
- **How the tape was built:** rows 141–143 are the buttons the searches produced
  from this tape's own leaves, replayed as `override` rules
  (`v11_wip/gravity_overrides/profile.json`). The build did not search them
  again. `v11_mainline.json` names the skills; a build from it has not been run.
- **Not reviewed:** no video or damage trace. The Attic costs 37 energy. The
  climb legs report no wasted jumps, the Basement tunnel reports one.

Rebuild the banked tape (no searching):

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip
uv run python -m super_metroid.splice policy build $W/gravity_overrides/profile.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_r140_phantoon_sweep_clean --through-row 143 --stem $W/NEW_clean \
  --only v11_basement_to_main_r141 --only v11_main_to_attic_r142 --only v11_attic_to_ocean_r143
```

## Wrecked Ship approach (rows 133–136)

`v11_r139_ocean_spark_clean` reaches the settled Phantoon's Room (`0xCD13`,
`(39, 139)`) in **106,982 frames from power-on**, **2,288f (38.1s) faster**
than the same tape with V10's executors on rows 133–139 (`base_r139_clean`,
109,270f). Samus arrives with 203/399 energy, one Missile, no Supers and two
Power Bombs (baseline: 197, four, none, two). The guarded power-on replay and
the independent vanilla ROM audit match snapshot `351356c88847…` with zero
state loads, RAM writes or deaths.

| Row | Room | Before | Now | Saved |
|---|---|---:|---:|---:|
| 133 | Red Brinstar Elevator Room | 546f | 391f | +155f |
| 134–136 | Kihunter, Moat, West Ocean | 3,795f | 1,662f | +2,133f |

- **Elevator (`alpha_pb_escape:play_elevator_to_kihunter_bombed`):** jumps as
  the ride hands back control, lays the Power Bomb in mid-air and searches the
  climb into the yellow door as the blast opens it. This replaces a 2.4s stand.
- **One spark to the Wrecked Ship (`moat:play_kihunter_spark_to_ws`):** searched
  shaft climb (248f, one wasted jump), Power Bomb on the yellow Moat door,
  searched walk back that shoots the Kihunter over the runway, short charge and
  crouch-store while the fuse burns, the stored spark carried through the door,
  a Missile fired on the first Moat frame, a 21f windup, then one flight above
  the Missile tank, through the opening door, across West Ocean to the green
  door. Rows 134–136 are one ledger row now.
- **Damage:** no hits and no invulnerability rises on rows 133–139. The only
  energy spent is the spark's 177 (`v11_r139_ocean_spark_damage.log`).
- **Forced waits:** the elevator ride, the two Power Bomb fuses (the Kihunter
  one is hidden by the walk back), the 21f windup, the spark crash (about 70f)
  and the door transitions.
- **The Moat is a narrow target.** The door finishes opening on about the frame
  the spark arrives, because a Missile fired earlier leaves the still camera
  and dies. Only the 21f wait has ever cleared, from about 2–3% of trials
  (10 of 495 in this build), depending on sub-pixel position at the door. The
  skill races several hundred carries from the live store; a search over 12
  entries failed at one entry offset.
- **Entry offsets:** from this tape's row-134 entry, 0, +7, +23 and +41f all
  cleared rows 134–136 in 1,662, 1,647, 1,636 and 1,652f with 198–203 energy,
  four or six Missiles, one Super, three Power Bombs and 10–16 winning Moat
  trials each. Offset 0 reproduced the built frame count.
- **Reference:** Kentroid's KPDR video (`TFsGVxQReMw`, 1292–1348s) bombs the
  same door, charges in the corridor and sparks through it, then collects the
  Moat Missile mid-spark (about 10s of fanfare) and recharges in West Ocean.
- **Artifacts** (`recordings/speed_benchmarks/v11_wip/`):
  `v11_r133-r136_ocean_spark.mp4` (34s), `v11_r139_ocean_spark_{build,audit,damage}.log`.

Rebuild from the row-132 tape (writes a new stem; about 7 minutes):

```bash
SM=snes/super_metroid; W=$SM/recordings/speed_benchmarks/v11_wip
uv run python -m super_metroid.splice policy build $SM/policies/route_profiles/v11_mainline.json \
  --source-stem $SM/recordings/speed_benchmarks/v10_mainline/v10_mainline_credits_clean \
  --prefix-stem $W/v11_r132_caterpillar_climb_clean --through-row 139 --stem $W/NEW_clean \
  --only v11_elevator_bomb_r133 --only v11_kihunter_spark_r134_136 --only stocked_basement_r139
```

## Post-Alpha Power Bomb speed pass (rows 131–132)

`v11_r132_caterpillar_climb_clean` reaches the settled Red Brinstar Elevator
Room (`0x962A`, `(128, 294)`) in **102,303 frames from power-on**, **910f
(15.17s) faster across rows 131–132 than V10** (and **11,427f / 190.45s**
ahead of V10 overall at row 132). Samus arrives with 375/399 energy, five
Missiles, two Supers and five Power Bombs — zero damage and zero
invulnerability-timer rises on every frame of both rooms. The guarded power-on
replay (`splice chain --replay`) and independent vanilla ROM audit
(`v11_r132_caterpillar_climb_audit.log`) passed with matching snapshot
`9697b3c5012f…`, zero state loads, RAM writes or deaths.

| Row | Room | V10 | Previous V11 probe | New V11 | Saved vs V10 |
|---|---|---:|---:|---:|---:|
| 131 | Alpha Power Bomb return (`0xA3AE → 0xA322`) | 455f | 427f | 370f | +85f |
| 132 | Caterpillar climb → Elevator (`0xA322 → 0x962A`) | 1,870f | — | 1,045f | +825f |

- **Alpha return (`play_alpha_pb_return_fast`):** skips the unneeded `unmorph`
  jump on the standing pickup pose (`p138`), hops cleanly across the frozen
  Boyons onto the east ledge, and pre-opens the blue door with a Wave shot on
  approach (`189f` movement + `181f` door settle).
- **Caterpillar climb (`play_caterpillar_to_elevator_searched`):** two-leg
  searched wall-kick climb (`play_climb`, zero wasted jumps) that opens the
  three shaft shot blocks with diagonal-up Wave shots without pausing
  (`187f` lower + `244f` upper = `431f` climb), brakes onto the elevator pad
  (`+3f` board) and rides up (`611f` ride + room settle).
- **Downstream & robustness:** V10's row 133 (`Red Brinstar Elevator Room`,
  `546f`) replays cleanly from this leave into `0x948C` at `(378, 697)` (`E=375`,
  `S=2`, `PB=4`), matching row 134's entry contract. Tested at `+7`, `+23` and
  `+41` entry offsets from the pickup leave, both skills cleared 3 of 3 with
  zero damage and zero wasted jumps (`r131`: `370–371f`, `r132`: `1,047f`).
- **Artifacts:** `recordings/speed_benchmarks/v11_wip/v11_r131-r132_caterpillar_climb.mp4`
  (23.58s clip), `v11_r132_caterpillar_climb_audit.log`,
  `v11_r132_caterpillar_climb_replay.log`, and `v11_r132_caterpillar_climb_damage.log`.

## Speed pass through the first Power Bombs

`v11_r130_moonfall_clean` reaches five Power Bombs in **100,888 frames
from power-on**, 79f faster than the previous V11 clip. The pickup leave
has 375/399 energy, five Missiles and two Supers.
The guarded power-on replay and independent audit match snapshot
`76871ae2ee49…` with zero state loads, RAM writes or deaths.

| Row | Room | Previous V11 | Speed pass | Energy spent |
|---|---|---:|---:|---:|
| 128 | Hellway | 507f | 396f | 24 |
| 129 | Caterpillar → Alpha | 435f | 496f | 0 |
| 130 | Alpha Power Bomb pickup | 623f | 594f | 0 |

Hellway turns into three ceiling spikes and converts each knockback to a
forward boost. The search crosses the east door grounded to give the
descent a stable entry. [Hellway speedrunning guide](https://wiki.supermetroid.run/Hellway)

Caterpillar shoots through the upper blocks, opens the lower block from
the shelf at y=1611, and uses a spinning moonfall through the narrow right
opening. Samus falls with the direction word still zero and reaches
8.2 pixels per frame before dodging the bottom Cacatac. This crossing saves
46f against the 542f ordinary descent from the same post-boost entry.
The old V11 crossing entered with more running speed, so it remains 61f
faster locally. [Moonfall mechanics](https://wiki.supermetroid.run/Moonwalk)

Alpha cancels the selected Super on its first running frame, freezes the
Boyons with timed shots and reaches the pack in 195f. The pickup message
takes a further 399f. The speed pass clip and audit are under
`recordings/speed_benchmarks/v11_wip/` as
`v11_r128-r130_boost_moonfall.mp4` and `v11_r130_moonfall_audit.log`.
The existing Alpha return at row 131 cleared from this pickup leave in
427f with no damage in a live probe.

## Previous damage-free Power Bomb checkpoint

The banked tape `speed_benchmarks/v11_wip/v11_r130b_clean` reaches the
first five Power Bombs in **100,967 frames from power-on**, 10,438f
(173.97s) ahead of V10. Samus leaves the pickup with 399/399 energy,
7 Missiles and 3 Supers. The guarded replay and independent vanilla ROM
audit matched snapshot `2ac7db382850…` with zero state loads, RAM writes
or deaths. Frame-by-frame telemetry recorded 399 energy and zero rises in
the invulnerability timer from the Hellway entry through the pickup.
The audit log, damage trace and 26-second gameplay clip are under
`recordings/speed_benchmarks/v11_wip/`.

The new legs in `v11_mainline.json` start from the banked V11 Caterpillar
entry. The Caterpillar search follows the shootable blocks and alternating
shelf openings down the shaft, then fires one Super into the green cap and
runs through. The Alpha search times the platform jumps around the Boyons and
opens the Chozo shot block. It watches the gameplay clock to detect the end
of the 399f pickup message. Both searches reject any frame with energy loss,
including during input smoothing.

| Row | Room | V10 frames | V11 frames | V10 damage | V11 damage |
|---|---|---:|---:|---:|---:|
| 128 | Hellway | 508 | 507 | 32 | 0 |
| 129 | Caterpillar → Alpha | 675 | 435 | 20 | 0 |
| 130 | Alpha Power Bomb pickup | 1,493 | 623 | 26 | 0 |

Sniq's any% and 13% TAS movies (#3362M and #3273M) fire down
through Caterpillar, steer between ledges, and Super the green door. Their
native room-ID intervals are 333f and 335f for the descent, both damage-free.
The two movies take damage in Hellway and on the Alpha visit. The V11
timings include arrival at settled doors on the local snes9x core.

The next row, the eastbound Alpha return, also passed a live probe from the
new pickup leave in 446f at full energy. Continue the candidate from that
return through Caterpillar's elevator and on to the Wrecked Ship.
The new legs also cleared without damage when tested from the Caterpillar
entry 7, 23 and 41 frames later. The production tape enters immediately.

## Previous checkpoint through Hellway

Tape `recordings/speed_benchmarks/v11_wip/v11_r128c_clean` from
[`v11_mainline.json`](../../policies/route_profiles/v11_mainline.json). Rows
1-126 are button-for-button a full power-on build (`v11_r128b_clean`,
`--no-checkpoint-seed`); rows 127-128 were rebuilt on that prefix. The whole
tape passed the power-on replay proof and the independent audit
(`v11_r128c_audit.log`): **PASS**, 99,909f to settled Caterpillar Room,
snapshot `7bb7d8e2e254…`, vanilla ROM, 0 state loads, 0 RAM writes, 0 deaths.

At row 128 it is **9,328f (155.5s) ahead of V10**. At row 87 it is 986f ahead
of the morning's audited row-87 tape. From Ceres control, Bombs are at
**5:03.37** and First Super is at **7:20.18**, 16.8s and 22.5s ahead of
the 56:28.88 reference.

| Rows | Change | Before | Now |
|---|---|---:|---:|
| 26-34 | Climb return, Parlor and Alcatraz beam legs (earlier) | V10 | unchanged |
| 72 | Eye Door crossing searched from any entry | 883f | 452f |
| 73 | Kraid: searched kill, death drops (leaves E=165, was 53) | 1,746f | 1,795f |
| 74-76 | Varia pickup and both return doors | 1,823f | 1,133f |
| 88-93 | Bubble Mountain wall-kick climb, no bomb jump | V10 1,648f (V11 fell) | 618f |
| 127 | Sloaters refill and Red Tower climb (climb 772f) | V10 6,205f | 1,658f |
| 128 | Hellway searched (old tape no longer joined) | tape 508f | 507f |

"Before" for rows 72-76 is the first Kraid build (73-76) and the audited
row-87 tape (72).

### What a viewer still sees (review findings, V10 → this tape)

| Rows | V10 | Now |
|---|---|---|
| 74-76 | 6 pauses, 1 dither | 1 pause: Varia message box and suit sequence |
| 88-93 | 10 bomb jumps, 4 pauses | 1 flagged 81px dip |
| 127 | 21 falls, 11 bomb jumps, 14 pauses | 1 pause (energy station), 1 flagged 59px dip; no bomb jumps, no damage |
| 128 | | none |

The two flagged dips are the searched line, not retried jumps: r127+1156 is one
arc from an opening onto the floor beside an overhang, then the next jump;
r88+190 drops into the second gap and wall-kicks out. Every searched climb leg
reports zero wasted jumps.

Forced waits (the game, not the route): Kraid rising (17s holding the charge),
the Varia box (399f from pickup) and suit sequence (165f), the energy station.
The Eye Door's pause after its Super (about 100f, of which about 16 are
avoidable) was not changed.

### Climb robustness (full skills, 7, 23 and 41f later at row entry)

| Skill | Cleared | Frames | Wasted jumps |
|---|---|---:|---|
| Red Tower (row 127) | 3 of 3 | 1,647-1,653 | 0 each |
| Bubble Mountain (row 88) | 3 of 3 | 538-613 | 1, 0 and 2 |

Red Tower reloads its Rippers on the way back from the refill room, so all three
runs searched the same 772f climb: the test covers the route, not a different
Ripper phase at the foot of the shaft. The two-leg split has not run from such a
phase (the earlier four-leg split wasted two jumps at one). Bubble Mountain is
always clear but only sometimes clean off the tape's own entry (0 wasted there).

## How the climbs are searched

`routes/skills/beam.py` gained a footing rule, off by default:

- `max_drop` drops a path that falls below its last ground or wall kick;
  `miss_cost` charges a jump or kick that gains no height; `footing_quota`
  keeps high seats in the beam; a grounded Samus may wait for a platform.
  `play_climb` carries the footing across legs.
- `goal="item"` ends a leg when an item is collected (Varia pickup).

What made the difference: without the rule the old Red Tower search fell back
seven times (1,271f). Row 88 only cleared once leg one ended at the far left of
the door shelf (run-up) and leg two's guide was traced from the V9 tape.
Splitting the Red Tower into four legs cost 82f and a visible jump to nowhere.

The first full build exposed a bug in the new code: smoothing counted misses on
ordinary legs and changed row 29's buttons. Fixed; the rebuild's rows 1-73 are
identical to the build made before the change.

## Open

1. **Rows 210 on:** [next, in route order](#next-in-route-order).
   Speed work from row 150 is in [follow-ups](#follow-ups-row-150-on).
2. **Rows 88-126 clear but were not reviewed or sped up.** Worst there: r102
   Double Chamber (25s fall), r117 Ice Snake Room (12s fall, 186f slower than
   V10), r99 Bat Cave (direction tapping).
3. **Before row 88:** Cathedral r86 (235px fall, 9.4s), Rising Tide r87, Hi-Jump
   rooms r84, bomb jumps at r79 (9) and r85 (5), Big Pink, both Baby Kraid
   crossings. r77 Eye Door return still stands about 1.7s.
4. Construction Zone return (row 22) is still switched off: with
   `--enable v11_construction_return_r22` the build stopped at row 73 on the old
   Kraid skill; not retried with the new one.
5. The Alcatraz bomb wall still unmorphs once while the fuse burns.

## Before committing

- Changed on the afternoon of 2026-11-29: `routes/skills/beam.py`
  (`BeamSpec.max_damage`, `ClearSpec.keep`, both off by default),
  `wrecked_ship/gravity_run.py`, `tests/test_gravity_run.py`,
  `policies/route_profiles/v11_mainline.json` (rows 144–149 on), `AGENTS.md`,
  `docs/STATUS.md`, `docs/plan.md` and this file. `gravity_run.py`, its test,
  the profile and this file are untracked.
- `tas/bodies/v11_climb_return.npz` matches the `*.npz` ignore rule:
  `git add -f` it, or the profile cannot build from a fresh clone.
- The tree already held uncommitted V10-credits work, and **another session
  edited this checkout on 2026-11-28 (PRKD route: `routes/leg_plan.py`,
  `splice/assemble.py`, `splice/__main__.py`, three Brinstar modules,
  `prkd_v1.json`, `ROUTE_PRKD.md`)**. Stage by file.
- At 17:57, after the final V11 build, that session also edited
  `routes/skills/beam.py` (new `BeamSpec.need`, off by default) and added a PRKD
  climb to `red_tower/beam_climb.py`. Row 127's legs searched the same frames
  afterwards and the beam tests pass, but the tape was not rebuilt on that code.

## Review it

Under `recordings/speed_benchmarks/v11_wip/`:

- `ab_red_tower.mp4`: row 127, V10 beside V11
- `v11_r128.mp4`: the audited run from power-on (99,909f)
- `ab_climb_parlor.mp4`, `ab_alcatraz.mp4`: rows 26-34
- `../../review/v11_r128c_clean/review.md`: splits against V10 and ranked moments

Write `m:ss comment` lines while watching and turn them into captions and
contact sheets with `review notes` ([VIDEO_REVIEW.md](../VIDEO_REVIEW.md)). The
split-sidebar video has still never rendered from power-on.
