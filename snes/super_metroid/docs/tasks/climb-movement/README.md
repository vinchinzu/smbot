# Pit to Climb to Parlor movement study

Sniq’s native return reaches settled Parlor in **757 frames**, including 165
frames of door transition. The movement in Climb consists of 28 ground
launches and 13 wall kicks, plus the spin carried in from Pit. The natural V7
return takes **2,001 frames** and uses the western platform line. The adapted V7
return uses the first kick, rejoins that platform line, and takes **1,906
frames**. The adapted Pit and Climb splice also saves 102 frames through the
unchanged Flyway and Bomb Torizo successor inputs, with one extra neutral
frame to settle the last door. The movie and both tapes play from power-on.

| Replay | Pit control → Climb control | Climb control → hatch trigger | Trigger → Parlor control | Parlor entry |
|---|---|---|---|---|
| Sniq, lsnes/bsnes v085 Compatibility | 21833 → 22225 (392) | 22225 → 22817 (592) | 22817 → 22982 (165) | x411.250, 69 energy |
| V7, stable-retro 0.9.8/Snes9x | 24441 → 25350 (909) | 25350 → 27179 (1,829) | 27179 → 27351 (172) | x366.937, 89 energy, 5 Missiles |
| Adapted V7, same Snes9x | 24441 → 25342 (901) | 25342 → 27076 (1,734) | 27076 → 27248 (172) | x367.187, 89 energy, 5 Missiles |

## Where the paths diverge

**Pit.** The first comparable states already differ on Pit entry. Sniq is at
x728+F000 in pose `$0A` with X base/extra speeds 2+C000/1+4000. V7 and the
adapted prefix enter at x728+8000 in pose `$0C` with 2+C000/0+1000. Both have
99 energy. Sniq jumps immediately with A+X. V7 begins with four Left+B
inputs. The Sniq route takes 15 damage at 21842 and 15 more at 21943. The
second hit gives the upward knockback at 21944. Its commanded Pit launches at
21834, 21911, 21986, and 22043 target, respectively, the shelves at
(580,123), (400,123), (147,139), and the left doorway at (28,108). The
knockback lands at (272,123). The first jump also drops from the shelf near
x531 and lands again at x529 before the next commanded launch. The last jump
leaves Pit in rising spin. Both V7 approaches keep 99 energy in Pit.

**Climb entry.** V7 arrives falling in left spin `$1A` at
(472+C000, 2157+1800), vertical speed +0+8C00. Sniq arrives rising in right
spin `$19` at (472+E000, 2156+2BFF), vertical speed −4+1C00. With the
complete native input window overlaid on stock V7 from first control, V7
*does* enter wall-kick pose at +10, around 39.6 px lower than Sniq
(y2165+F400 versus y2126+5BFF). It misses the y2067 shelf and finishes the
757-input test in Climb near (416,2187). The stock V7 route itself descends to
the y2187 floor before making its first ground jump.

**Adapted entry.** The improved Pit run-up arrives in the right pose and
vertical state. Its first-control x-subpixel is `A000` and its X base
fraction is `E000`, versus `E000` and `F000` in the native movie. The
existing adapted tape skips the first native frame and takes the kick at +9
from y2129+B3FF. It continues left to the y2131 ledge to join the V7 platform
line. V7 lands there at frame 25459 near x418 after its first floor jump.
The adapted path lands there at 25430 near x415 after its kick. Both
next land at (377,2011) before continuing up the western ledges. V7 uses
27 ground jumps in Climb. The adapted return uses 26 and one wall kick.
A separate full native input overlay on that same natural adapted
entry matches the reference movement fields by +8 and executes the first
shelf and wall chain. It reaches the y1443 shelf on the native schedule.

**First consequential disagreement after that join.** The native input at
index **22430** takes state 22431 to 22432 (+207) with **Left+Right+A**
(`$0380`). The Snes9x overlay submits exactly that mask at absolute step
25548 and reports **Right+A** (`$0180`) in `$008B` at 25549. In Sniq’s
movie this combination continues rightward while the wall check sees Left
first and probes to the right. On the third dual-direction sample, at
+209, native reaches x397+FFFF and wall-ready animation 11. The overlay
reaches x397+7FFF in animation 2. On the native landing sample 22439 (+214),
the overlay is airborne at x403+FFFF, y1396+7FFF. It ends at (376,1755)
after the 757-input test. The initial loaded Climb tilemap matches
byte-for-byte across these captures. The Snes9x comparison measures the
dropped bit in the installed route stack. It leaves the precise layer in
that stack unresolved. Removing the Left bit from the native movie over
this hold independently reproduces the missed shelf. [Wall-jump selection and movement order](https://github.com/InsaneFirebat/sm_disassembly/blob/master/src/bank_90.asm)

## Use the state to read the jumps

Each time in the tables is a sampled **state**. Input `i` in the native
movie drives the transition from state `i+1` to `i+2`. A hold written
`[a,b)` starts from state `a`, produces its first post-input sample at
`a+1`, and ends with state `b`. Snes9x tape input `i` drives `i` to
`i+1`. During the native Climb visit the WRAM controller word matches
592/592 submitted masks on samples ending in settled control. The hatch
trigger has its own verified sample. Shifting the movie clock one frame
earlier or later gives 320/592 and 321/592 matches. Transition inputs are
listed because they consume elapsed frames. Most gameplay RAM during such
ranges is preserved or relocated by the door engine.

Coordinates are room-local center positions. A fraction printed as
`+FFFF` is 65535/65536 px. X base speed is `$0B46/$0B48`, X extra
running speed is `$0B42/$0B44`, and signed displacement comes from
successive `$0AF6–$0AFC` positions. Facing and travel can disagree for a
frame or several. Signed Y speed uses `$0B2E/$0B2C` and `$0B36`. Changes
of collision radius can also move the sampled center. The trace includes the
animation frame, current and last movement type, collision scratch words,
projectile count and cooldown, item selection, and actual controller input.
A wall-ready pose is evidence of a probe near a surface. A kick requires
the subsequent kick pose and upward displacement. Scratch collision flags
can clear by the time the frame callback samples them. The tilemap is a
separate geometry sample and four rows at the ceiling are diffed every
ordinary game frame. [WRAM field definitions](https://github.com/InsaneFirebat/sm_disassembly/blob/master/src/memory.asm)

The generated jump table supplies the exact entry state, signed previous
X delta, launch and outcome frames, each A hold, release, apex, and nearby
geometry for every native maneuver. The grouped controller table covers
every action, including neutral and the transition. The event ledger
includes reversals, spin changes, wall-ready animations, kick poses,
landings, and hatch tile changes. For tolerances, the takeoff samples are
seeds. An X-overlap interval for an overlapping 16-px tile accounts for
the sampled collision radius and bounds where contact *could* occur. A
slope’s shape, pose, subpixel and motion shrink or shift the usable range.
The native wall check uses a block distance below eight pixels and checks
the recent spin or wall-jump movement type. Successful timing deltas and
measured points below apply to their replayed entry states.
[Collision code](https://github.com/InsaneFirebat/sm_disassembly/blob/master/src/bank_90.asm)

### Entry and lower shelves

| Launch or entry | Outcome | A frames before next phase | Movement and target |
|---|---|---:|---|
| 22225 carried | 22235 kick at (475.999,2126.359) | 8 | Retain rising spin from Pit. Facing changes before travel reverses. Left probes the right wall at column 30. Release A for the input from 22233, then re-press from animation 11 with Left. |
| 22235 kick | 22249 land at (468.250,2067.999) | 13 | Move slightly left off the right wall. X changes spin to a normal jump pose at 22246, Down changes it again at 22247. Release A while holding Left from 22247 and intercept the slope at column 28, row 130. |
| 22251 shelf hop | 22268 kick at (468.999,2006.359) | 16 | From the stationary right turn (pose `$26`), jump Right+A for one frame, then coast almost vertically with A. Left reacquires the right wall and one A-off sample seats the kick. |
| 22268 kick | 22288 kick near (442,1939.844) | 19 | Kick left across to the slope at column 26, row 120. Preserve rise with A. Press Right near x445 to face off its east side, release, and re-press. |
| 22288 kick | 22297 land at (435.500,1899.999) | 8 | Soon after kicking from the left, steer Left to limit rightward carry. B and Down occur around the unspin. Release A before landing on the same slope’s upper face. |
| 22300 shelf hop | 22312 kick at (420.999,1856.172) | 11 | Launch left from a moving `$12` pose, float through a short right turn, then probe the slope to the right. |
| 22312 kick | 22324 land at (412.250,1803.999) | 11 | Recover leftward travel. Down and R appear around the release. The X sample at 22324 spawns a projectile at landing. The sampled support tile is (25,114). |
| 22326 shelf hop | 22344 kick at (415,1739.125) | 17 | Launch left from near-rest, then change facing repeatedly with very little X travel before pressing Right at the left-hand slope face. |
| 22344 kick | 22353 land at (410.500,1699.999) | 8 | Kick right, steer back left, then unspin with Down and end the rise. |
| 22355 shelf hop | 22368 land at (404.750,1643.999) | 12 | Steer left then switch to right spin to seat near x404. Down and release A set up the short landing. |
| 22370 shelf hop | 22386 kick at (383.999,1585.703) | 15 | From a stationary left turn, move left toward x385. Use Left and the release/re-press at the slope face to set up the next short kick. |

The bottom kick is height-dependent. Just before the re-press at 22234 the
sample is left spin `$1A`, animation 11, downward speed +0+1C00, X base
0+E000, X extra zero, and x475+FFFF adjacent to the column-30 wall. The kick
sets upward speed −4+A000 and maintains lift only while the following
inputs preserve rise. The direct V7 overlay shows that the pose alone is
insufficient evidence of a successful shelf maneuver.

### The repeating slope chain

These rows enumerate each launch and each kick in the repeated section.
A ground launch begins at the previous row’s support y, or a small ground
seat on that support. The preconditions and the control changes are
repeatable across the similar geometry. Timing is an observed starting
point for a controller.

| Maneuver and state to seek | Observed instances, launch → outcome | A held before release |
|---|---|---:|
| **Kick into right-side shelf.** Left spin `$1A`, animation 11, y speed +0+1C00 around x385–387. Kick near the right slope edge. The Right+A countersteer preserves rising speed and seats near x388+BFFF. Down+A, release A with Right, then neutral finish the landing. | 22386→22395 (y1547), 22457→22466 (1291), 22528→22537 (1035), 22599→22608 (779), 22670→22679 (523) | 8 |
| **Short left hop.** Left-turn pose `$25`, x388+BFFF and zero base/extra speed. Launch Left+A, unspin with Down+A around x381 at the crest, release with Left to descend to x379 on the next slope. X or B can accompany these steps. | 22397→22408 (1499), 22468→22479 (1243), 22539→22550 (987), 22610→22621 (731), 22681→22692 (475) | 10 |
| **Short hop into central shelf.** Seat near x378 in left run pose `$0A` with near-zero speed. Start Left+A, change to right spin, use A with no direction while x is nearly fixed, then steer right before the Down+A unspin and the release. Land around x382.5–383. | 22410→22423 (1443), 22481→22494 (1187), 22552→22565 (931), 22623→22636 (675), 22694→22707 (419) | 12 |
| **Drift right onto rising slope.** Start at x384+BFFF to x385+3FFF in right run pose `$11`, base 0+3000 and extra 0+1000. Run+jump Right, coast with A, feed both horizontal directions through the wall check, and unspin near x403 before releasing. Land around x405–406. | 22426→22439 (1387), 22497→22510 (1131), 22568→22581 (875), 22639→22652 (619), 22710→22723 (363) | 12 |
| **Relaunch to next wall.** At x406+5FFF after a grounded left turn, start Left+A and carry base speed near 1+6000. Set a one-frame release when the short spin approaches the slope at x386. Re-press at wall-ready animation and near-zero falling speed. | 22441→22457 (1329), 22512→22528 (1073), 22583→22599 (817), 22654→22670 (561) | 15 |

Each set of four ground jumps and a kick gains about 256 px. On the first
rightward drift the decisive contact is near the slope block at
(25,88), with repeated geometry every 16 tile rows. The X effect of B is
context dependent. At the y1899 takeoff the run button carries a small
measurable extra speed. The trial changes an intermediate kick and
reconverges. Other B pulses occur with no horizontal input or a speed table
that leaves their effect unresolved. D-pad directions can change facing
in advance of travel. The detailed ledger shows both the requested
direction and signed displacement. These repeats give observed entry bands across similar geometry.
Individual shelf tolerances remain unmeasured across varied entries.

### The upper turns and hatch

| Launch | Outcome | A frames before next phase | Movement and target |
|---|---|---:|---|
| 22726 | 22742 kick at (409,305.703) | 15 | Turn right on the y363 shelf around x405, jump almost vertically, then Right near x405–409 to probe the next slope on the left. |
| 22742 kick | 22751 land at (403.875,267.999) | 8 | Reverse left after the kick. Down while A is still held selects the unspun pose. Release, land, then turn right. |
| 22753 | 22766 land at (413.999,211.999) | 12 | Jump from stationary right-facing turn at x403.875. Carry rightward drift to x411. Up+A at 22759 changes pose, followed by the Right+A+X shot at 22760. Finish the short hop with Down and release. |
| 22768 | 22782 kick at (431.999,160.719) | 13 | Jump right from the y211 shelf, then change to Left at x429–432 to probe the right slope at column 27. Release for a frame and re-press. |
| 22782 kick | 22799 land at (419,91.999) | 16 | Steer left on the kick. L accompanies the first pose change, then Down and A release seat the landing. Contact comes from the solid ledge tile at (25,7). |
| 22801 | 22816 kick at (411.999,37.156) | 14 | Launch left from x418, stop lateral travel at x411.999, and use Right then Left to stay next to the right hatch jamb. Left with A released produces animation 11 at 22815. |
| 22816 kick | 22817 trigger at (411.250,32.531) | 2 | Re-press A with Left at the right jamb. Keep A through the first lift frame to cross the open door. The hatch spans tile columns 22–25 (x352–416), with a solid right jamb at x416. |

The projectile fired at 22760 opens the hatch. Its four blocks in row 2
start the opening animation at **22788**, change again at 22794 and
22800, and become passable at **22806**. The final wall kick crosses the
trigger at 22817 (game state 9, door `$8B3E`). The room ID changes at
22859 and Parlor settles at 22982. V7 fires from the left of the same
opening, starts its opening animation at 27105, and crosses at 27179.
The adapted return also uses that opening from the left. Its y91 shelf
and final approach differ from the native right-side climb.

## What changes when the inputs change

Twenty edited movies each booted on the native lsnes core with the
original inputs outside the declared edits. The comparison verifies the
changed WRAM controller samples, checks for earlier state divergence, and
follows each replay through native frame 23010. “Same” means equality of
the sampled motion, pose, collision, weapon, resource, and ceiling tile
fields at every frame after the edit. “Miss” describes the fixed
follow-up inputs within this horizon. It leaves possible recovery
inputs open. Exact zero-based intervals are in [the trial definitions](native-trials.json).

| Edit | Observed causal result on this approach |
|---|---|
| Remove first Right, at 22226 | Same. The carried horizontal movement still goes left on that sample. |
| Remove the first Left hold, 22227–22229 | First kick shifts to x469+FFFF instead of x475+FFFF at the same y. The next landing is the y2187 floor. |
| Hold A through the first release at 22234 | The rise continues, the new Jump edge is gone, and the wall kick is missed. |
| Remove first kick A hold | No kick at 22235 and the floor is reached at 22273. |
| Delay the first kick A hold by +1 or +2 frames | Still kicks at 22236 or 22237. The delayed kicks miss the y2067 shelf with the original following inputs. The tested states are x475+FFFF/y2126+77FF and x474+FFFF/y2126+AFFF. |
| Remove X at 22246 | The kick stays in the wall-jump movement type on that sample. The original quick landing is missed. There is no projectile from the baseline X at this point. |
| Remove Down at 22247 | Pose changes on that sample and the first shelf is missed. |
| Release first hop A one frame early, at 22247 | The rise ends a frame early and the first shelf is missed. |
| Hold A two frames longer, at 22248–22249 | The first shelf is reached nine frames late, at 22258, and the later sequence misses. |
| Remove the y2067 relaunch A hold | The landed state persists initially. Samus later drops from the shelf. |
| Remove the re-press at 22288 | Removes the second consecutive kick at y1939. The y1899 fast landing is lost. |
| Remove B over 22295–22302 | Changes the y1899 run and the next kick’s x by +1 px. The y1803 landing remains and Parlor still settles at 22982. |
| Remove X at the y1803 landing | Removes the projectile and cooldown increase. The later hatch timeline and the Parlor entry frame are identical. |
| Remove B over 22393–22400 | Same. This is a subset of the B holds around the y1547 landing. |
| Remove Left from the first dual-direction hold, 22432–22436 | At 22434 the animation stays at 2 instead of 11. At 22439 Samus is airborne at x403+FFFF, y1396+7FFF, the same miss as on the Snes9x overlay. |
| Remove X from the 22760 shot | The four hatch tiles never start opening. Samus ends on the upper shelf. |
| Remove Left over the last three pre-kick inputs, 22814–22816 | No wall-ready animation at 22815 and no final kick. The hatch itself still opens. |
| Remove the A press at 22816 | No final kick. Samus ends on the y91 shelf with the hatch open. |
| Remove only Right at 22817 and retain A | The hatch triggers at the same frame in wall-kick pose. Parlor settles five frames later, 22987. |

The other sampled X increases at 22423, 22479, 22531, 22636, 22683 and
22723 establish when a shot or cooldown was created. Their purposes and
necessity are unresolved. Other X presses can change the animation without
spawning a shot, as at 22246. L and R samples near landings are labeled with
the actual pose they accompany. Isolating their individual effect elsewhere
requires more replays. A neutral frame can retain horizontal carry, finish
a landing, or let the transition run. The ledger reports its measured
motion wherever the room is under ordinary control.

## Reproduce

Run from this worktree’s root with the local vanilla ROM, the Sniq LSMV,
and the V7 row-204 JSON/NPZ tape from [the extraction task](../climb-tas-extraction.md).
The native runner copies its executable and data, uses a distinct Xvfb
display and Wine prefix per run, and writes its logs under the chosen
output directory. Point `LSNES_SOURCE` and `WINE_TEMPLATE` at read-only
source copies. The latter is optional when starting a fresh Wine prefix
works on the host. The local inputs used here are under
`recordings/tas_skill_windows/session`.

```bash
umask 077
game="$PWD/snes/super_metroid"
out="$game/recordings/climb_movement"
task="$game/docs/tasks/climb-movement"
session="$game/recordings/tas_skill_windows/session"
movie="$game/tas/ref/sniq_100_4010M.lsmv"
stem="$game/recordings/speed_benchmarks/master_tape_grapple_skip_v7_row204_clean"

mkdir -p "$out"/{tmp,cache,config,data,native}
export PYTHONPATH="$PWD:$PWD/snes" PYTHONPYCACHEPREFIX="$out/pycache"
export TMPDIR="$out/tmp" UV_CACHE_DIR="$out/uv-cache"
export XDG_CACHE_HOME="$out/cache" XDG_CONFIG_HOME="$out/config" XDG_DATA_HOME="$out/data"
export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy QT_QPA_PLATFORM=offscreen
export LSNES_SOURCE="$session/lsnes" WINE_TEMPLATE="$session/wine-new"
# Honor an explicit Wine path, then try PATH and the local Oracle install.
export WINE="${WINE:-$(command -v wine || printf '%s' "$HOME/.local/opt/wine/bin/wine")}"
runner="$game/tas/oracle/run_movement_trials.sh"

"$runner" "$out/native/reference" "$movie"
uv run --no-sync python -m super_metroid.tas.movement_inputs \
  "$movie" "$task/native-trials.json" "$out/movies"
for variant in "$out"/movies/*.lsmv; do
  name="${variant##*/}"
  "$runner" "$out/native/${name%.lsmv}" "$variant"
done

series="$out/native/reference/series.jsonl"
uv run --no-sync python -m super_metroid.tas.movement_trace native \
  "$movie" "$series" "$out/sniq.json" --frames 21659 22982
uv run --no-sync python -m super_metroid.tas.movement_trace native \
  "$movie" "$series" "$out/sniq-horizon.json" --frames 21659 23010
uv run --no-sync python -m super_metroid.tas.movement_compare \
  "$out/sniq-horizon.json" "$task/native-trials.json" "$out/movies" "$out/native" \
  "$out/native-comparison.json"

uv run --no-sync python -m super_metroid.tas.skill_windows verify "$stem" \
  --row 28 --replace-from-row 27 --through-row 30 --settle-tail 8 \
  --seed "$game/tas/bodies/climb_return_tas_kick.json" \
  --out "$out/adapted-proof.json" --override-out "$out/adapted.npz"
uv run --no-sync python -m super_metroid.tas.movement_trace tape \
  "$stem" "$out/v7.json" --rows 27 28
uv run --no-sync python -m super_metroid.tas.movement_trace tape \
  "$stem" "$out/adapted.json" --rows 27 28 --replacement "$out/adapted.npz"
uv run --no-sync python -m super_metroid.tas.movement_trace tape \
  "$stem" "$out/direct-v7.json" --rows 27 28 --overlay "$out/sniq.json" --overlay-after 909
uv run --no-sync python -m super_metroid.tas.movement_trace tape \
  "$stem" "$out/direct-adapted.json" --rows 27 28 --replacement "$out/adapted.npz" \
  --overlay "$out/sniq.json" --overlay-after 901

for name in sniq v7 adapted direct-v7 direct-adapted; do
  uv run --no-sync python -m super_metroid.tas.movement_report \
    "$out/$name.json" "$out/$name-report"
done

uv run --no-sync pytest -o "cache_dir=$out/pytest-cache" --basetemp "$out/pytest-tmp" \
  "$game/tests/test_tas_movement.py" "$game/tests/test_tas_skill_windows.py" \
  "$game/tests/test_tas_movies.py" -m 'not rom' -q
uv run --no-sync pytest -o "cache_dir=$out/pytest-cache" --basetemp "$out/rom-pytest-tmp" \
  "$game/tests/test_tas_movement.py" -m rom -q
uv run --no-sync python -m super_metroid.splice chain --replay --through-row 30 --stem "$stem"
PYGLET_HEADLESS=True uv run --no-sync python "$game/scripts/tools/audit_master_tape.py" \
  --stem "$session/tas_kick_verified_row48_clean"
```

Local outputs under `recordings/climb_movement` include each named trace,
paired `*-report.json` and `*-report.md`, the native trial comparison, and
the adapted power-on successor proof. Raw oracle samples and reproducible
movie edits stay in the local recordings tree. The JSON clock reports give
absolute and elapsed frames. The traces also record hashes of their
sources. The native reference ROM SHA-256 is
`12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72`.

The focused offline suite passed with 13 passes and eight local asset
skips. The V7 trace ROM test passed. The guarded V7 master replay
completed row 204 in 177,723 frames with matching transitions and
endpoint, zero state loads, and zero RAM writes. The independent audit of
the previously built adapted row-48 tape reproduced its 48,142-frame
endpoint digest. The repository docs gate passed seven checks and failed
the existing manifest-path check for eight absent local recordings.

## Remaining work

A diagnostic Snes9x fork replayed the adapted prefix to frame 25548 from
power-on, then restored that snapshot for each of the 243 combinations of
Left, Right, or neutral on the five missing dual-direction frames. Other
buttons and the next 33 frames were fixed. None reached a grounded y1387
sample in that horizon. The all-Right fork reproduced the ordinary
overlay’s failure. This tests that one local timing window and says
nothing about approaches that change the y1443 takeoff or the release.

A portable controller needs a different approach to that shelf. Start at
the grounded running seat near (384.75,1444) and vary the launch seat,
rightward momentum, adjacent slope approach, and release jointly. Bench
the landing and unchanged next jump over more than one natural Pit
approach before promoting a skill. Other jump windows in the report
remain observed samples outside the ablations listed above.
