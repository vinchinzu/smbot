# Sniq Any% route

The native [splice profile](../../policies/route_profiles/sniq_any_lsnes.json)
uses Sniq's 2018 movie as a baseline. The [room plan](sniq_any_route.json) follows
Kraid → Ridley → Draygon → Phantoon → Mother Brain. It records 197 door
crossings, 21 pickups, and the final ship leg. Each leg carries the settled
movie frame window, exit door, and entry loadout. Row 0 is boot. The published
movie ends at 129,712 frames with the last boarding input.
[TASVideos publication](https://tasvideos.org/3653M) · [Sniq's route notes](https://tasvideos.org/5833S)

## Work from a natural entry

Use native lsnes with bsnes v085 Compatibility and the vanilla ROM. To bank
the opening and checkpoint the arrival into the Reserve Tank room:

```bash
export QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
game=snes/super_metroid
out="$game/recordings/speed_benchmarks/sniq_any_lsnes"
uv run python -m super_metroid.splice policy build sniq_any_lsnes \
  --through-row 37 --checkpoint-row 34 --checkpoint-row 35 --checkpoint-row 36 \
  --stem "$out/reserve_opening_clean"
uv run python -m super_metroid.splice policy ab sniq_any_lsnes brinstar_reserve_tank \
  --follow-rows 1 --max-delay 0
```

The candidate collects the Reserve Tank and searches the jump back to the
west hatch. From the native row 35 leave, the grounded exit reached the
planned door and loadout in 768 frames (reference 675). The next row's movie
inputs missed the first shelf. The candidate arrived at the same integer
position and running pose as the movie but carried different speed and
subpixels into the first jump. The rule is disabled by default. Enable it
on a candidate stem when testing a replacement for the successor. The
recorded report is `recordings/speed_benchmarks/sniq_any_lsnes/reserve_tank_grounded_ab.log`.
The candidate's verified leave is saved in the integration's
`scratch/sniq_any_lsnes/reserve_tank_live_leave.state`. Row 37's reference
inputs are movie frames `[29754, 30656)`.

Open **Timing gaps** in the [Zebes atlas](../../maps/README.md#full-zebes-atlas)
and compare PRKD v3 against Sniq Any% to find shared passages. Switching the
run while a matching passage is selected jumps to that run's visit. Atlas
windows start at the room header change. Use the settled windows in the
room plan for splice inputs. Row 43 is a Green Brinstar Main Shaft self-door
with a Power Bomb pickup, so it retains its own splice row.

## Next route chunks

1. **Rows 34–37, Stocked Main Shaft, Reserve Tank, and Early Supers (VERIFIED on snes9x `sniq_any_v1`).**
   - Row 34 (`0x9AD9 -> 0x9BC8`): unlocks Early Supers red door (5M) and snipes 3 Main Shaft Zeelas with live ROM lookahead to arrive stocked at `M=5/5` (`1536f`, ref `908f`).
   - Row 35 (`0x9BC8 -> 0x9C07`): crosses the `y=347` crumble bridge and opens the Reserve Tank red door (`PLM 0xC88A`) with 5 Missiles (`456f`, ref `358f`, `E=129/199`, `M=0/5`).
   - Row 36 (`0x9C07 -> 0x9BC8`): collects Reserve Tank only (skipping both Reserve Room Missiles) in `679f` (ref `675f`, `+4f`, `entry gap 0.0`).
   - Row 37 (`0x9BC8 -> 0x9AD9`): climbs the east shaft, collects Early Supers (skipping Bridge Missile), and exits west in `901f` (ref `902f`, **`-1f`**, `entry gap 0.0`, `E=119/199`, `S=5/5`, `R=100`).
2. **Rows 38–44, SFS PB-Floor Clip, Etecoons, Main Shaft PB, and Dachora Entry (VERIFIED on snes9x `sniq_any_v1`).**
   - Row 38 (`0x9AD9 -> 0x9FE5`): pumps Stored Fall Speed (`vy = -17 px/f`) on the elevator edge and clips straight through the `y=1696` Power Bomb floor without Power Bombs (`1308f`, ref `851f`, `E=114/199`).
   - Rows 39–42 (`0x9FE5 -> 0xA011 -> 0xA051 -> 0xA011 -> 0x9AD9`): collects Etecoon E-Tank (`299/299`) and Etecoon Super (`10` max Supers) (`269f`, `712f`, `645f`, `595f` — within `+2f` on R42!).
   - Row 43 (`0x9AD9 -> 0x9AD9` self-door): bridges 16 illegal L+R frames, collects Main Shaft Power Bombs (`PB=5/5`), and exits with `entry gap 0.0` (`1285f`, ref `1218f`, `E=251/299`).
   - Row 44 (`0x9AD9 -> 0x9CB3`): lays Power Bomb on frame 0 to clear `y=1696`, climbs to `y=1675`, clears stray Missile (`M=0/5`), opens Dachora red door (`0x8CE2`) with 1 Super (`492f`, ref `380f`, `E=251/299`, `M=0/5`, `S=3/10`, `PB=4/5`, `R=100`).
   - Banked continuation state: `custom_integrations/SuperMetroid-Snes/scratch/sniq_any_v1/row044_leave.state` (`0x9CB3` Dachora Room entry, `xy=(39,139)`).
3. **Rows 45–71, Big Pink Charge, X-Ray Scope, and Kraid + Varia (NEXT SESSION).**
   - Rows 45–48 (`0x9CB3 -> 0x9D19 -> 0x9E52 -> 0x9FBA -> 0xA253`): Dachora → Big Pink (Charge Beam `0x1000` only; skip Pink Missile, keep `max_missiles=5`) → Green Hill Zone → Noob Bridge → Red Tower (`0xA253`).
   - Rows 49–52 (`0xA253 -> 0xA293 -> 0xA2CE -> 0xA293 -> 0xA253`): Red Tower PB yellow door (`0x9036`) → Fireflea (dark) → X-Ray Scope (`0x8000`) → Fireflea return → Red Tower.
   - Rows 53–71 (`0xA253 -> ... -> 0xA59F -> 0xA6E2 -> ... -> 0xA7DE`): Red Tower descent → Warehouse → Kraid Quick Kill → Varia Suit (`0x0001`, `items_mask=0x9005`) → return to Business Center (`0xA7DE`).
   - Slices `r035`–`r071` are already exported in `routes/sniq_any/slices/` and wired in `policies/route_profiles/sniq_any_v1.json`.
4. **Rows 72–111, Upper Norfair, X-Ray G-Mode Lower Norfair, and Ridley.**
   - Rows 72–86: Business Center → Speed Booster (`0xAD1B`, `items=0xB005`) → Double Chamber Missile (`max_missiles=10`) → Wave Beam (`0xADDE`, `beams=0x1001`).
   - Rows 87–90 (`0xAD5E -> 0xACB3 -> 0xAD5E -> 0xB656`): X-Ray G-Mode Reserve setup; **Row 88 enters Bubble Mountain at `energy=0`** (`allow_zero_energy_on_exit`) to trigger Reserve auto-refill and clip through Single Chamber into Three Musketeers (`0xB656`) suitless/without Space Jump or Screw Attack.
   - Rows 91–111: Lower Norfair → Wasteland Power Bomb (`max_power_bombs=10`) → Ridley (`0xB32E`) → return to Business Center (`0xA7DE`).
5. **Rows 112–169, Hi-Jump/Ice, Suitless Maridia + Plasma, Draygon, Forgotten Highway, and Phantoon.**
   - Rows 112–126: Hi-Jump E-Tank (`399/399`), Hi-Jump Missile (`15`), Hi-Jump Boots (`0xB105`), Ice Beam (`0x1003`) → Crab Hole (`0xD21C`).
   - Rows 127–154: Suitless Maridia → Plasma Beam (`0xD2AA`, `beams=0x100B`) → Draygon (`0xDA60`, X-Ray + charged Plasma) → Maridia Elevator (`0xD30B`).
   - Rows 155–169: Forgotten Highway → East Ocean → Wrecked Ship → Phantoon (`0xCD13`, X-Ray + charged Plasma) → West Ocean (`0x93FE`).
6. **Rows 170–198, Tourian Approach, Baby Skip, Mother Brain, and Escape.**
   - Rows 170–179: Moat → Crateria → Statues (`0xA66A`) → Tourian Elevator (`0xDAAE`).
   - Rows 180–191: Metroid Rooms 1–4 → Big Boy Baby Skip (`0xDCB1`) → direct Seaweed exit (`0xDCFF`) → Mother Brain (`0xDD58`) with `items=0xB105`, `beams=0x100B`, `399E / 100R / 15M / 10S / 10PB`.
   - Rows 192–198: Tourian Escape 1–4 → Climb → Parlor → Landing Site Gunship (`129,712f` ref).

## snes9x Clean route (`sniq_any_v1`)

Package: `routes/sniq_any/` (`slices.py`, `early_supers.py`, `brinstar_etecoons.py`, `xray_kraid.py`, `runner.py`, `test_sniq_any.py`).
Profile: `policies/route_profiles/sniq_any_v1.json`.
Verified power-on Clean stem (rows 0–44, zero RAM writes, zero illegal L+R/U+D):
`recordings/speed_benchmarks/sniq_any_v1/sniq_any_v1_r044_clean.{npz,json}`.

```bash
export RETRO_SM_MAX_JOBS=4 QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
# Continue chaining from the banked row 44 leave (Dachora Room 0x9CB3):
uv run python -m super_metroid.routes.sniq_any.runner chain --start 45 --end 65
# Run entry-offset sweep (0/3/7/13) on any verified row:
uv run python -m super_metroid.routes.sniq_any.runner sweep --rows 35 36 37
```

Regenerate the plan from the complete stride-1 oracle RAM series. The same
exporter retains its 100% default.

```bash
uv run python -m super_metroid.scripts.export.sniq_100_route --category any \
  "$out/oracle/series.jsonl"
```
