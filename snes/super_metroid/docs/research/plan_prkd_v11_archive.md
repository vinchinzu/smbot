# PRKD v11 Working Notes Archive (2026-12-16)

Archived from `snes/super_metroid/docs/plan.md` on 2026-12-18 after PRKD v12 pass 3
(`41:43.72` matched, `150,223f`) superseded v11 pass 2 (`42:00.43` ledger).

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
  ([VIDEO_REVIEW](../VIDEO_REVIEW.md#strip)).
- **R106 → R107 hatch trap:** R106 passes `ready=_runs_east` to `play_door_leg`.
- **R132 Bubble Mountain door leg:** width 400 / per_cell 30 / 260f fallback
  finds the door at 125f with no damage (room 740f).
- **R178 Landing Site Gunship skip:** skip gate lowered to E≥65 and S≥2
  (R178 501f, R178–R202 −1,012f; Metroids refill Samus by R188).

### PRKD v11 pass 2 · 2026-12-16

Bank `scratch/prkd_v11b_rows` (v11 R1–R114, re-chained R115→R202), stem
`recordings/speed_benchmarks/prkd_v11/prkd_v11_pass2_clean`.
**R1–R202 151,226f (42:00.43 ledger), −515f (−8.58s) vs v10 pass 1, −580f
vs v11 pass 1.** Power-on proof: 173,185f to credits, 0 loads, 0 RAM
writes, 0 deaths, every leave matches. Independent audit: see STATUS.

- **Wasteland folded in:** R115 clean top line (983f, E115→115), R117 zigs
  2+3 combined fallback, R118 Kzan boost (1,164f vs 1,397f). R115–R135 −423f.
- **R191 Big Boy:** wake search ranks first three wake lengths by settle frame
  (1,682f from v11b entry).
- **Infeasible, documented:** R126 Wasteland return speedball (shaft exit never
  builds speed counter past 2); R179 blue through Parlor wall (lost at hump).
- **R152 → R153 boost (+102f vs v10):** v11 climb lands at x=349 with vx=0;
  needs a climb goal preserving run speed on landing or testing R153 `_run_sc4_full`
  inside R152's lookahead.
