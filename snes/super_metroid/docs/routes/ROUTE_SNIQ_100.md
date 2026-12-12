# Sniq 100% route

The splice tool offers [`sniq_100_lsnes`](../../policies/route_profiles/sniq_100_lsnes.json) with the published inputs and [`sniq_100_v1`](../../policies/route_profiles/sniq_100_v1.json) with the V11 snes9x opening. Both use the [room plan](sniq_100_route.json), which follows Kraid → Ridley → Phantoon → Draygon → Mother Brain and records 331 door crossings, 100 pickups, and the final ship leg. The completion target is the game's item percentage and credits. [Sniq's submission](https://tasvideos.org/6381S) · [Published movie](https://tasvideos.org/4010M)

## Native lsnes

Use native `lsnes` with bsnes v085 Compatibility on `PATH`, plus `Xvfb` and the vanilla NTSC ROM in `roms/SuperMetroid.sfc`. The commands below use rr2-beta25 on Linux. Set `RETRO_SM_LSNES` to the executable or its launcher if needed.

```bash
game=snes/super_metroid
out="$game/recordings/speed_benchmarks/sniq_100_lsnes"
stem="$out/opening_clean"
uv run python -m super_metroid.splice policy build sniq_100_lsnes \
  --through-row 30 --checkpoint-row 26 --checkpoint-row 27 --checkpoint-row 28 --checkpoint-row 30 \
  --stem "$stem"
uv run python -m super_metroid.splice chain --replay --stem "$stem" --through-row 30
uv run python "$game/scripts/tools/audit_master_tape.py" --stem "$stem"
```

The build records the same JSON ledger and SNES-12 NPZ as other splice profiles. It reports checkpoint paths under the integration's `scratch/clean_checkpoints/lsnes` directory. Row 27 lands in Flyway at frame 24,801. Row 28 lands in Parlor at frame 25,134. Row 30 arrives in Green Pirates Shaft after the Terminator Energy Tank at frame 26,554. Each checkpoint is a native lsnes state. The final replay boots from power-on and checks the planned doors, settles, and loadouts.

Omit `--through-row` and choose a new stem for the full build. After the published input ends the builder follows the ship sequence to the ending and plays through the final credits screen. Use `chain --replay --require-credits` to require that endpoint.

The native power-on proof cleared all 331 crossings and reached final credits in 236,846 frames with zero state loads, RAM writes, or deaths.

### Extract and test a room

```bash
movie="$game/tas/ref/sniq_100_4010M.lsmv"
trace="$game/recordings/tas_import/sniq_100_opening_lsnes"
uv run python -m super_metroid.tas.replay --backend lsnes --movie "$movie" \
  --max-frames 26554 --series-stride 1 --out "$trace"
uv run python -m super_metroid.tas.skill_windows extract "$movie" "$trace/series.jsonl" \
  --edge 0x9804 0x9879 0x92FD --input-offset 0 --out "$trace/flyway.json"
uv run python -m super_metroid.tas.skill_windows verify "$stem" --row 28 --through-row 30 \
  --seed "$trace/flyway.json" --out "$trace/flyway_ab.json" --override-out "$trace/flyway.npz"
```

For a live Python skill, add the usual splice rule with `mode: skill` and a registered skill ID, then run `splice policy ab PROFILE RULE --source-stem "$stem"`. The A/B test restores the natural predecessor checkpoint and tests the downstream join. Set `mode: override` and use the generated NPZ to test extracted buttons as a route rule. The same profile can build either type of rule into the power-on tape. The Flyway extraction and its join through Green Pirates Shaft passed on lsnes. The existing `crateria.flyway_to_parlor_fast` controller reached Parlor and needs a matching Alcatraz continuation.

The ledger selects its recorded core for replay, A/B, and audit. Use `tas.replay --backend lsnes --tape STEM` to test a legacy tape's buttons on lsnes and inspect where its route diverges. Use `scripts/probe/kpdr.py --backend lsnes pure SEGMENT --source STATE` for a Clean room probe from a native checkpoint. Scripts that use `make_dev_env` can also select lsnes with `RETRO_SM_BACKEND=lsnes`. Use the snes9x tooling for its existing headed and video workflows.

## Start after Bomb Torizo or Flyway

The snes9x profile uses the V11 Tourian G tape through the settled Early Supers entrance at row 34. The independent ROM audit passed at 34,279 frames from power-on. The two development starts come from that same opening. Both already have Morph, Bombs, and the first Missile pack.

| Start | Settled room and door | Power-on frame | Next leg |
| --- | --- | ---: | --- |
| After Bomb Torizo, row 27 | Flyway `0x9879`, door `0x8BAA` | 29,598 | Row 28, west through Flyway to Parlor |
| After Flyway, row 28 | Parlor `0x92FD`, door `0x8BB6` | 29,960 | Row 29, the Alcatraz climb to Terminator |

Both starts replayed through the Terminator Energy Tank to Green Pirates Shaft (row 30) with the planned doors and inventory. Direct trials of Sniq's Flyway and Parlor inputs missed their exits from these entries. The banked continuation uses the tested V11 buttons.

Play either start locally. These saved starts are for chunk work. A button sequence developed from them can be retested against the live predecessor when patching the power-on run.

```bash
./snes/super_metroid/play sniq_after_bomb_torizo_clean sniq_after_bomb_torizo --no-assist
./snes/super_metroid/play sniq_after_flyway_clean sniq_after_flyway --no-assist
```

Rebuild the starts from power-on when needed. The builder saves a state alongside its normal tape proof in the integration's `scratch` directory.

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy PYGLET_HEADLESS=1
out=snes/super_metroid/recordings/speed_benchmarks/sniq_100_v1
uv run python -m super_metroid.splice policy build sniq_100_v1 --through-row 27 --no-checkpoint-seed \
  --stem "$out/sniq_after_bomb_torizo_clean"
uv run python -m super_metroid.splice policy build sniq_100_v1 --through-row 28 --no-checkpoint-seed \
  --stem "$out/sniq_after_flyway_clean"
```

Row 0 is boot. Build row `n` uses `leg_index` `n - 1`.

## Chunks and techniques

Work in room order inside each chunk. Test an input window from the candidate's actual predecessor leave and observe the next room before reusing it. When buttons drift, use the recorded path to guide a live skill or beam search. Preserve the route's door, pickup order, and resource prerequisites. Exact frame counts are optional.

| Rows | Chunk | Route and techniques to reproduce |
| --- | --- | --- |
| 1–33 | Ceres and opening Crateria | Moonfall descents, Ceres knockback carry, then Morph, first Missile, Bomb Torizo, and the Terminator Energy Tank. Keep the Missile pickup on the first Blue Brinstar pass. |
| 34–58 | Green and Pink Brinstar | Early Supers mockball into Reserve first. Use moonfall for the lower Green Shaft and its Etecoon pickups, then sweep Dachora and Big Pink. Enter the Spore Spawn Super Room from the farming-room side. Save Waterway for the cleanup pass. |
| 59–83 | X-Ray and Kraid | Take X-Ray before Kraid, then Varia before Norfair. Retain the Reserve Tank and plan health and ammo around the Lower Norfair setup. |
| 84–109 | Upper Norfair | Take Hi-Jump, the reserve detour, Speed and Wave. Work from the Single Chamber leave into the Three Musketeers entrance. |
| 110–136 | Lower Norfair and Ridley | Recreate the X-Ray/G-Mode entry through the usual exit. Follow the lower sweep to Ridley and the tank behind him, then collect Screw Attack before crossing Golden Torizo's room from the right. |
| 137–183 | Crocomire, Ice and Spazer | Sweep Crocomire's rooms and Grapple on the Norfair return. Trial Grapple speedkeep in the post-Crocomire farming room. Collect Ice and then Spazer on the way back through Red Brinstar. |
| 184–217 | Wrecked Ship | Trial the double-Super timing on Phantoon. Complete the ship sweep, use Grapple supersink and the pause input release at Bowling Alley, and take Gravity before leaving. |
| 218–232 | West Maridia | Recreate the Caterpillar → Red Fish entry from Red Brinstar. Sweep the west-side items and reach Aqueduct with Grapple and Gravity. |
| 233–257 | Sand pits, Spring Ball and Plasma | Trial the first Aqueduct Grapple supersink, sand moonturns, Yard-assisted digging in Shaktool, and the extra door in Plasma Spark Room (`0xD340`). Use Plasma before Draygon. |
| 258–277 | Draygon and Maridia exit | Try X-Ray microwave, collect Space Jump, and carry the resulting movement and resources into the return. Trial repeated continuous wall jumps with Screw Attack or Space Jump active and soft crumbling in West Sand Hole. |
| 278–313 | Brinstar and Crateria cleanup | Pick up Waterway's Energy Tank after Speed, then sweep Blue Brinstar and Crateria. Trial soft crumbling in Blue Brinstar Energy Tank Room and the frozen-Beetom midair moonfall in Green Pirates Shaft. Verify all 100 pickups before entering Tourian. |
| 314–332 | Tourian, escape and ship | Use the reference Metroid traversal, Baby Skip, Ice Zebetite skip, Mother Brain stand-up, and escape momentum carry. Finish at the ship and play through credits. |

Technique sources and existing frame windows are in [Sniq's 100% notes](https://tasvideos.org/6381S), [Sniq's 2018 Any% notes](https://tasvideos.org/5833S), the [Draygon traces](../research/draygon/RESEARCH_REPORT.md), and the [Tourian and escape traces](../research/post_g4/RESEARCH_REPORT.md).

## Continue the snes9x opening

1. Work through Parlor and Alcatraz to Terminator. Collect the Terminator Energy Tank and continue through Green Pirates Shaft into Green Brinstar.
2. The first unbound leg is row 35, Early Supers → Brinstar Reserve Tank Room. Enter before either Early Supers pickup. Collect the two Missiles and Reserve Tank, then return through Early Supers for the two packs there.
3. Keep the settled door and loadout at each chunk boundary. Then patch the joins from the preceding room and replay from power-on.

## Regenerate the reference

The original rr2-beta23 Wine oracle emits the input and WRAM series used to regenerate the room plan.

```bash
out=snes/super_metroid/recordings/tas_oracle/sniq_100_route
EARLY_EXIT=0 MAX_FRAMES=222788 SERIES_STRIDE=1 SERIES_START=8000 \
  ./snes/super_metroid/tas/oracle/run_lsnes_100.sh "$out"
uv run python -m super_metroid.scripts.export.sniq_100_route "$out/series.jsonl"
```
