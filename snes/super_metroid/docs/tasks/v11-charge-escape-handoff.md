# V11 handoff: Charge Beam and escape-to-Ship speed (2026-12-01)

Owner brief: "work on speeding up charge beam segment and also escape to ship",
with TAS examples for both. Baseline is `v11_tas_f_clean`
([V11 handoff](v11-handoff.md)): 1:05:46.22 Ceres → Ship, Charge Beam segment
+44.6s and Ship segment +78.1s against 55:00.

**Neither is finished.** The escape has a candidate run to credits. Charge Beam
has one probe result and is in no profile. Nothing is committed or promoted.

## Escape: candidate `v11_escape_a_clean`

`policies/route_profiles/v11_escape_candidate.json` is `v11_mainline.json` with
new rules on rows 333–336 and 338. It was built from the old tape's rows 1–332
with `--skip-replay` and reached credits.

| Row | Room | TAS F | Candidate | Probe |
|---|---|---:|---:|---:|
| 333 | Escape Room 1, TAS follow | 424f | 282f | 281f |
| 334 | Escape Room 2, TAS follow | 351f | 258f | 260f |
| 335 | Escape Room 3, TAS follow | 918f | 440f | 440f |
| 336 | Escape Room 4, TAS follow | 2,050f | 1,201f | 1,207f |
| 337 | Climb spark (skill unchanged) | 580f | **743f** | 506f |
| 338 | Parlor, three chord-beam legs | 848f | 723f | 725f |
| 339 | Ship search (skill unchanged) | 806f | **917f** | 785f |
| | Total | 5,977f | 4,564f | 4,204f |

- 257,319f power-on → credits against 258,731f: **1,412f (23.5s) less**.
- Estimated 1:05:22.7 Ceres → Ship and a Ship segment near 3:44.2 (+54.5s).
  These subtract the saving from TAS F; `splice benchmark` was not run.
- Energy at the end is 262 (TAS F: 287).
- The build log's "saved" column compares with the V10 source tape, not TAS F.

**Verified:** the build, and rows 333–339 replayed from the row-332 checkpoint
with all seven leave positions and energy matching the build. **Not done:**
power-on proof, audit, review report, video.

## Charge Beam + Sync through Moat (`v11_r136_charge_ice_synced_clean`)

Wired into `policies/route_profiles/v11_mainline.json` and rebuilt live from `v11_tas_f_clean`'s row-39 leave all the way through **row 136** (Kihunter → Moat → West Ocean shinespark into Wrecked Ship Entrance `0xCA08`), including the new **Ice Beam** route (rows 114–119), searched **Bubble Mountain → Farm** (row 107), and 1-Super **Business → Ice Gate** (row 111):

- **Total through row 136 (`0xCA08 (39, 139)`):** **95,424f** vs `v11_tas_f_clean`'s **101,763f** — **−6,339f (−105.65s / −1m 45.7s)**.
- **Exit resources at Wrecked Ship Entrance:** `E=203/399, M=14/20, S=1/5, PB=3/5, items=0x3105, beams=0x1003` (exact match to `v11_tas_f_clean`).
- **Row 40 (`v11_dachora_fast_r40`, `brinstar.dachora_to_big_pink_fast` in `early_brinstar.py`):** beam sprint past Zeelas, rhythmic 5-bomb wall clear (no bounce), and beam door leg — **955f** vs `1,270f` (**−315f / −5.25s**), `E=88/199` (+10 energy). (Cause of prior `dachora_4010M` wall mismatch: the 100% TAS blew the wall with a Power Bomb.)
- **Rows 41–47 (`v11_charge_fast_r41_47`, `brinstar.charge_fast` in `pink_to_ghz.py`):** zero-damage east-wall beam drop (`298f`), shaft drop (`205f`), single-bomb open of `r105 col 43` into open `col 46` chute, beam drop + Chozo collect (`116f`), forced 399f box, beam pit climb + morph-under `col 43` + upper-tunnel roll (`297f`), single-Super GHZ sprint — **1,770f** vs `4,039f` (**−2,269f / −37.82s**), zero damage in Big Pink (`E=88, M=2, S=4, beams=0x1000`). Verified on offsets `+0/+7/+23f` (`2,692f` / `2,718f` / `2,718f` for r40+41).
- **Row 107 (`v11_bubble_to_farm_r107`, `norfair.bubble_to_farm_searched` in `wave/bubble_to_farm.py`):** replaced the brittle RLE + 15f enemy-phase wait with searched peak climb, shot-block chute drop, 3 reactive bomb chambers, and beam door leg — **1,052f** vs `1,556f` (**−504f / −8.40s**).
- **Row 111 (`v10_business_to_ice_gate_r111`, `norfair.business_floor_to_ice_gate_v11` in `ice/business_to_gate.py`):** spends exactly 1 Super on the green Ice Gate door instead of 2 (`458f`, `S=3/5`), removing the accidental dependence on a Bubble Mountain Super drop.
- **Rows 114–119 (`v11_ice_snake_to_ice_fast_r114_115` + `v11_ice_return_mockball_r116_119`):** **848f + 1,419f = 2,267f** vs `5,213f` (**−2,946f / −49.10s**). Fixed Pillar 2 alignment in `ice/fast_route.py` (`x=306..308` after waiting for Tripper 1 turnaround at `x=286` to clear so Samus is never carried off Pillar 2).
- **Rows 134–136 (`v11_kihunter_spark_r134_136`):** **1,662f** (vs `1,661f`), cleared cleanly with all contracts passing.
- **Verification:** Loadless power-on replay proof PASS (`rom_vanilla=True, state_loads=0, ram_writes=0, deaths=0, endpoint_matches=True`) and independent vanilla ROM audit (`v11_r136_charge_ice_synced_audit.log`). Artifact: `recordings/speed_benchmarks/v11_wip/v11_r136_charge_ice_synced_clean.{json,npz}` (`_build.log`, `_audit.log`).

## Ice Beam (rows 114–119): TAS-style entry + mockball exit wired into `v11_mainline.json`

New owner module: `routes/kpdr/ice/fast_route.py` (registered in `splice/route_policy.py` and wired into `policies/route_profiles/v11_mainline.json` as `v11_ice_snake_to_ice_fast_r114_115` and `v11_ice_return_mockball_r116_119`; V10 skills untouched).

- **Entry (`r114–115`, `norfair.ice_snake_to_ice_fast`):** skips the left snake ladder. Climbs straight up the right column onto the mid-shelf (`62f`), wall-kicks + mid-air morphs into the `y=377` tunnel (`45f`), enters Ice Beam Room (`403f` settled), collects Ice Beam (`46f`), and closes the full `399f` message box holding `LEFT+B` — **848f** total (vs `1,755f` + `279f` leftover message box = `2,034f`).
- **Exit (`r116–119`, `norfair.ice_return_mockball`):** exits back the way Samus came in (skips the second snake climb and Ice Tutorial `0xA865`). Carries `LEFT+B` run speed out of Ice Room (`218f`), jumps into the tunnel and drops down the right shaft back into Ice Acid (`97f + 308f`), crosses Acid to Pillar 2 (`129f`), syncs to Tripper 0 (`56f` wait printed at runtime) and mockballs through the door (`vx=1.81`) straight under Ice Gate's closing shutter (`48f` to `x>=1048`, `344f` total), then unmorphs and runs right into Business Center (`299f`) — **1,415f** total (vs `3,458f`).
- **Verified from `v11_tas_f_clean`'s `row113_leave.state`:**
  - `+0f`: **2,263f vs 5,213f (−2,950f / −49.2s)**, leaving `0xA7DE (47, 892)` with `E=329, M=15, S=3, items=0x3105, beams=0x1003` (same resources as `v11_tas_f_clean`).
  - Row 120 join (`business_super_to_warehouse_search`): **PASS** (`814f` -> `0xA6A1 (128, 294) E=329`).
  - Buttons-only deterministic replay (zero loads / RAM writes): **PASS** (`3,077f` exact match).
  - Entry offsets `+7f` (`905f + 1,415f = 2,320f`, −2,893f) and `+23f` (`886f + 1,415f = 2,301f`, −2,912f): both **PASS** with identical exit state.
- **Not run (per owner brief):** no full pytest suite and no full policy build; ready to sync/rebuild from `N=114` next session (or combine with Charge/Escape rebuild).

## Next, in order

1. **Rows 337 and 339 on the new arrival:** 369f (6.1s) over the probe. The
   probe's room-4 exit differed from the build's; the cause is not examined.

   ```bash
   SM=snes/super_metroid; P=$SM/recordings/speed_benchmarks/v11_wip/tas_follow_probes
   QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
     uv run python $P/probe_escape.py 337 339 $P/escape_a/row336_leave.state
   ```

2. **Big Pink descent and collect** (row 41): about 1,888f, against about 760f
   in the low% TAS, 408f of that the missile fanfare. Follow the low% slice from
   the floor near (953, 1451), split around the fanfare. Guess: 1,100f to gain.
3. **Dachora** (row 40, now 1,270–1,316f, about 634f of it at the bomb wall):
   follow the TAS to about trace frame 180 (x ≈ 763), then a beam that rewards
   broken blocks through the wall, then a door leg.
4. **Wire and rebuild.** Add rows 40/41 to a copy of the candidate profile. Any
   change there re-rolls rows 42–339 (about 1–2 h, and fixed skills may miss).
   Use the [build command](v11-handoff.md#where-to-resume) with `N=40`, the
   copied profile, `--prefix-stem $W/v11_escape_a_clean` and `--skip-replay`.
   Run it detached, and do not edit package code while it runs.
5. Smaller: Escape Room 4's step to trace goal 378 loses about 33f; the TAS
   Climb is 333f.

To wait on a detached build use its PID (`tail --pid=PID -f /dev/null`). A
`pgrep -f <stem>` loop matches its own shell and never exits: on 2026-12-01 the
build ended at 02:07 and nobody was told.

## Files

All uncommitted, in a tree that was already dirty; stage by file and check
`git diff` first, since the modified ones may hold earlier changes.

- New: `routes/skills/tas_follow.py` (beam search that follows a movie's room
  trace from the live entry), `scripts/export/tas_room_refs.py` (cuts those
  traces from an lsnes dump), `tas/slices/{escape_4010M,dachora_4010M,charge_exit_3273M}/`,
  `tests/test_tas_follow.py`, `policies/route_profiles/v11_escape_candidate.json`.
- Changed: `combat/escape.py`, `splice/route_policy.py`,
  `routes/kpdr/brinstar/early_brinstar.py`, `routes/kpdr/brinstar/pink_to_ghz.py`.
- Tests (`snes/super_metroid/tests tests/test_docs.py -m "not rom"`): 1,439
  passed, 3 skipped.

Local only, under `recordings/speed_benchmarks/v11_wip/`:

- `v11_escape_a_clean.{json,npz}`, `v11_escape_a_build.log`,
  `v11_escape_a_profile.json`.
- `tas_follow_probes/`: `escape_a/rowNNN_leave.state` (333–339, from
  `leaves.py`); `probe_escape.py FIRST LAST [STATE]`; `probe_charge.py 40|41`
  with its saved leaves; `gsteps.py dach FIRST LAST` and `steps.py TAG ENTRY
  FIRST LAST` (one follow step at a time, cached seeds); `dachwatch.py` (the
  bomb wall); `dbg41*.py` (the walk off the pedestal).
- The low% TAS dump: `recordings/tas_oracle/sniq_low_3273M_charge/series.jsonl`.
