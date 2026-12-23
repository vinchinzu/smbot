# Status: Super Metroid

Glossary: [`CONTEXT.md`](../CONTEXT.md). Working board: [plan.md](plan.md).

## Program gate

| Field | Value |
|-------|-------|
| Current maturity | M5 (matrix sticker; rungs are the board) |
| Best verified result | Continuous power-on → **Phantoon defeat + basement leave** (KPDR K6) |
| Last verification | 2026-08-24 (STATUS promote 2026-08-25, `rr-b926`) |
| Runtime class | Bronze |
| Intervention class | Survival (resource-assisted: energy + unlocked ammo) |
| Target | Power-on through end of credits with an RTA (any% KPDR, noob loadout) |
| Current assists | Current energy on Zebes + naturally unlocked current ammo |
| Default CLI tip | `phantoon` |
| Acceptance | Ordinary WS Basement `0xCC6F` `(1240,139)` p10 gs=8 + `$D82B` bit 0 |
| Machine report | `recordings/phantoon.json` + `phantoon_dual.json` (**195,336f** each, exact) |
| Save-state loads | 0 |
| Progression / capacity writes | 0 |
| Deaths | 0 |
| Video | `recordings/phantoon.mp4` (Ceres on tape; frames match) |
| Shared ROM SHA-256 | `12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72` |
| Milestone board | [routes/MILESTONES.md](routes/MILESTONES.md) |
| Ready work | [Speed optimization toward the 198,000-frame budget and tape-to-policy conversion](plan.md#start-here-next-session) |
| Clean track | **PRKD v17 pass 1 (40:21.68 matched Ceres control to boarding, 145,301f — SUB-40:22!)** · 40:32.35 ledger (145,941f) · **289f / 4.82s faster than v16 pass 1** (`v15 pass 3 -1,181f`, `v15 pass 2 -1,303f`, `v15 pass 1 -1,652f`, `v14 pass 2 -1,781f`, `v8 pass 1 -7,574f`, WR rooms `+220f` matched / `+860f` ledger). Power-on proof and independent vanilla audit passed 2026-12-22 (`RESULT PASS`, `proof_v17_pass1.log` + `audit_v17_pass1.log`). All exits and transitions matched through credits (167,900f, snapshot `7122ac2d91f7…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v17_pass1_rows` (working `prkd_v16_p2_end_rows`), stem `speed_benchmarks/prkd_v17/prkd_v17_pass1_clean`, video `recordings/speed_benchmarks/prkd_v17/prkd_v17_pass1_clean.mp4` (159,389f 1280×896 60 fps H.264+AAC from Ceres entry through credits). Previous: **PRKD v16 pass 1 (40:26.50 matched Ceres control to boarding, 145,590f — SUB-40:27!)** · 40:37.17 ledger (146,230f) · **892f / 14.87s faster than v15 pass 3** (`v15 pass 2 -1,014f`, `v15 pass 1 -1,363f`, `v14 pass 2 -1,492f`, `v8 pass 1 -7,285f`, WR rooms `+509f` matched / `+1,149f` ledger). Power-on proof and independent vanilla audit passed 2026-12-22 (`RESULT PASS`, `proof_v16_pass1.log` + `audit_v16_pass1.log`). All exits and transitions matched through credits (168,189f, snapshot `19b4789669e0…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v16_pass1_rows` (working `prkd_v16_sq_rows`), stem `speed_benchmarks/prkd_v16/prkd_v16_pass1_clean`. Previous: **PRKD v15 pass 3 (40:41.37 matched Ceres control to boarding, 146,482f — SUB-40:42!)** · 40:52.03 ledger (147,122f) · **122f / 2.03s faster than v15 pass 2** (`v15 pass 1 -471f`, `v14 pass 2 -600f`, `v8 pass 1 -6,393f`, WR rooms `+1,401f` matched / `+2,041f` ledger). Power-on proof and independent vanilla audit passed 2026-12-21 (`RESULT PASS`, `proof_v15_pass3.log` + `audit_v15_pass3.log`). All exits and transitions matched through credits (169,081f, snapshot `c9d9f63d3412…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v15_pass3_rows`, stem `speed_benchmarks/prkd_v15/prkd_v15_pass3_clean`. Previous: **PRKD v15 pass 2 (40:43.40 matched Ceres control to boarding, 146,604f — SUB-40:45!)** · 40:54.07 ledger (147,244f — SUB-40:55 ledger!) · **349f / 5.82s faster than v15 pass 1** (`v14 pass 2 -478f`, `v14 pass 1 -803f`, `v8 pass 1 -6,271f`, WR rooms `+1,523f` matched / `+2,163f` ledger). Power-on proof and independent vanilla audit passed 2026-12-21 (`RESULT PASS`, `proof_v15_pass2.log` + `audit_v15_pass2.log`). All exits and transitions matched through credits (169,203f, snapshot `2f7d92e65b27…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v15_pass2_rows`, stem `speed_benchmarks/prkd_v15/prkd_v15_pass2_clean`. Previous: **PRKD v15 pass 1 (40:49.22 matched Ceres control to boarding, 146,953f — SUB-40:50)** · 40:59.88 ledger (147,593f — SUB-41 ledger!) · **129f / 2.15s faster than v14 pass 2** (`v14 pass 1 -454f`, `v8 pass 1 -5,922f`, WR rooms `+1,872f` matched / `+2,512f` ledger). Power-on proof and independent vanilla audit passed 2026-12-21 (`RESULT PASS`, `proof_v15_pass1.log` + `audit_v15_pass1.log`). All exits and transitions matched through credits (169,552f, snapshot `8790356fa40f…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v15_pass1_rows`, stem `speed_benchmarks/prkd_v15/prkd_v15_pass1_clean`. Previous: **PRKD v14 pass 2 (40:51.37 matched Ceres control to boarding, 147,082f)** · 41:02.03 ledger (147,722f) · **325f / 5.42s faster than v14 pass 1** (`v8 pass 1 -5,793f`, WR rooms `+2,001f` matched / `+2,641f` ledger). Power-on proof and independent vanilla audit passed 2026-12-20 (`RESULT PASS`, `proof_v14_pass2.log` + `audit_v14_pass2.log`). All exits and transitions matched through credits (169,681f, snapshot `d8d488c93888…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v14_w3_pass2_rows`, stem `speed_benchmarks/prkd_v14/prkd_v14_pass2_clean`. Previous: **PRKD v14 pass 1 (40:56.78 matched Ceres control to boarding, 147,407f)** · 41:07.45 ledger (148,047f) · **141f / 2.35s faster than v13 pass 7** (`v8 pass 1 -5,468f`, WR rooms `+2,326f` matched / `+2,966f` ledger). Power-on proof and independent vanilla audit passed 2026-12-20 (`RESULT PASS`, `proof_v14_pass1.log` + `audit_v14_pass1.log`). All exits and transitions matched through credits (170,005f, snapshot `f35dab5324f9…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v14_mb6813_rows`, stem `speed_benchmarks/prkd_v14/prkd_v14_pass1_clean`. Previous: **PRKD v13 pass 7 (40:59.13 matched Ceres control to boarding, 147,548f — SUB-41!)** · 41:09.80 ledger (148,188f) · **357f / 5.95s faster than v13 pass 6** (`v8 pass 1 -5,327f`, WR rooms `+2,467f` matched / `+3,107f` ledger). Power-on proof and independent vanilla audit passed 2026-12-19 (`RESULT PASS`). All exits and transitions matched through credits (170,147f, snapshot `8e2af317cf7c…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v13_pass7_rows`, stem `speed_benchmarks/prkd_v13/prkd_v13_pass7_clean`, video `recordings/speed_benchmarks/prkd_v13/prkd_v13_pass7_clean.mp4`. Previous: **PRKD v13 pass 6 (41:05.08 matched Ceres control to boarding, 147,905f)** · 41:15.75 ledger (148,545f) · **245f / 4.08s faster than v13 pass 5** (`v8 pass 1 -4,970f`, WR rooms `+2,824f` matched / `+3,464f` ledger). Power-on proof and independent vanilla audit passed 2026-12-19 (`RESULT PASS`). All exits and transitions matched through credits (170,503f, snapshot `69debe71fd13…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v13_pass6_rows`, stem `speed_benchmarks/prkd_v13/prkd_v13_pass6_clean`. Previous: **PRKD v13 pass 5 (41:09.17 matched Ceres control to boarding, 148,150f)** · 41:19.83 ledger (148,790f) · **1,481f / 24.68s faster than v13 pass 4** (`v8 pass 1 -4,725f`, WR rooms `+3,709f`). Power-on proof and independent vanilla audit passed 2026-12-19 (`RESULT PASS`). All exits and transitions matched through credits (170,749f, snapshot `b59e1bd0cab9…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v13_pass5_rows`, stem `speed_benchmarks/prkd_v13/prkd_v13_pass5_clean`. Previous: **PRKD v13 pass 4 (41:33.85 matched Ceres control to boarding, 149,631f)** · 41:44.52 ledger (150,271f) · **592f / 9.87s faster than v12 pass 3** (`v8 pass 1 -3,244f`, WR rooms `+5,190f`). Power-on proof and independent vanilla audit passed 2026-12-19 (`RESULT PASS`). All exits and transitions matched through credits (172,229f, snapshot `12115b0c5eff…`), zero loads, writes, deaths or detours (`202/202` skill rows, `0f` stored buttons). Bank `prkd_v13_pass4_rows`, stem `speed_benchmarks/prkd_v13/prkd_v13_pass4_clean`. Previous: **PRKD v12 pass 3 (41:43.72 matched Ceres control to boarding, 150,223f)** · 41:54.38 ledger (150,863f) · **363f / 6.05s faster than v11b**. Power-on proof and independent vanilla audit passed 2026-12-17. All exits and transitions matched through credits (172,822f, snapshot `28e79ef5fa82…`), zero loads, writes, deaths or detours. Bank `prkd_v12_pass3_rows`, stem `speed_benchmarks/prkd_v12/prkd_v12_pass3_clean` (tape, proof and 164,311-frame MP4 from Ceres entry), comparison `recordings/review/prkd_v12_pass3_clean/prkd_wr.md`. Previous: **PRKD v11 pass 2 (`42:00.43` ledger Ceres→boarding, `151,226f`)** power-on proof + independent vanilla audit PASS 2026-12-16 (`speed_benchmarks/prkd_v11/prkd_v11_pass2_clean`, bank `prkd_v11b_rows`, `173,185f` power-on→credits, snapshot `9419ad7a762c…`, `0L/0W/0D`, every leave matches; **`-515f` / `-8.58s` vs v10 pass 1**; Wasteland fixes R115/R117/R118 folded in, R191 Big Boy −51f). Previous: **PRKD v10 pass 1 (`42:09.02` ledger / `41:58.35` matched Ceres→boarding)** power-on proof + independent vanilla audit PASS 2026-12-16 (`speed_benchmarks/prkd_v10/prkd_v10_pass1_clean`, `173,700f` power-on→credits, snapshot `eb02fba8be92…`, `0L/0W/0D`, no detours; `-270f` / `-4.50s` vs v9 pass 1; WR gap `+100.33s` / `+6,020f`; video `prkd_v10_pass1_clean.mp4`; gap report `recordings/review/prkd_v10_pass1_clean/prkd_gap.html`). **PRKD v11 pass 1** (every fix since v9 in the tape, re-chained R017–R202): power-on proof + independent audit PASS 2026-12-16, `173,765f` power-on→credits (`42:10.10` ledger, `+65f` / `+1.08s` vs v10, so not promoted), snapshot `58cc4293a3e7…`, `0L/0W/0D`, video `prkd_v11/prkd_v11_pass1_clean.mp4`. Previous: **PRKD v9 pass 1 (`42:13.52` ledger / `42:02.85` matched Ceres→boarding)** independently audited power-on completion through final credits (`speed_benchmarks/prkd_v9/prkd_v9_pass1_clean`): **`42:13.52`** Ceres→Ship (`152,011f`; `151,371f` matched Ceres→boarding; `173,970f` power-on→credits; **`-25.07s` / `-1,504f` vs PRKD v8 pass 1**, clearing Milestone 1 `≤152,100f` / `42:15`; WR gap `+104.83s` / `+6,290f` vs ShinyZeni `40:22.010` matched `145,081f`; snapshot `6128ebbfd8a3…`; guarded power-on proof plus zero-harness vanilla ROM audit PASS 2026-12-15; `0L/0W/0D`, `0` illegal D-pad; **`detour_rows=[]`**, `max_missiles=15`, `s04_wave -764f`, `s05_ridley -236f`, `s07_draygon -424f`, `s08_g4 -209f`, `s10_ship -90f`). Supersedes **PRKD v8 pass 1** (`42:38.58`, `prkd_v8_pass1_clean`), **PRKD v7 pass 3** (`43:03.02`, `prkd_v7_pass3_clean`), **PRKD v7 pass 2** (`43:16.27`, `prkd_v7_pass2_clean`), **PRKD v7 pass 1** (`44:54.75`, `prkd_v7_pass1_clean`), **PRKD v6** (`46:50.70`, `prkd_v6_pass1_clean`), **PRKD v5** (`47:30.90`, `prkd_v5_integrated_clean`), **PRKD v4** (`49:57.93`), and **PRKD v3** (`53:19.15`). Next: [v15 pass 4 follow-up](plan.md#prkd-v15--below-4022--2026-12-21-verified-404137-record--pass-3-sub-4042) · [process and cleanup](plan.md#process-and-cleanup--2026-12-16) · [Clean track](#clean-track) |

## Current verified tip: Phantoon (K6)

Two matching `--to phantoon` runs (2026-08-24, `rr-8g2u`) reached ordinary
Wrecked Ship Basement `0xCC6F` after doppler kill + loot/exit. Exact frame
match both runs (**195,336f**). Integrity green: known transitions, ordered
splits, **0** loads / progression / capacity writes / deaths. Beams **`0x1007`**
(Charge+Spazer+Wave+Ice). Items **`0x3105`**. Video frames match. Planner
STATUS promote `rr-b926` (2026-08-25): this is the **one living tip**. Ice /
Wave / Speed / Moat / WS are prefix CI, not extra products.

| Metric | Value |
|--------|------:|
| Total frames | **195,336** (~54.26 min @ 60 fps), ×2 exact |
| WO → WS | 175,967 @ `0xCA08` |
| Entrance | 176,402 @ `0xCAF6` |
| Main | 177,636 @ `0xCC6F` |
| Basement → room | 178,300 @ `0xCD13` |
| Fight | 195,000 @ `0xCD13` |
| Loot-exit | 195,168 @ `0xCC6F` |
| Final room | `0xCC6F` ordinary gameplay `(1240,139)` p10 gs=8 |
| Beams | **`0x1007`** (Charge+Spazer+Wave+Ice) |
| Items | **`0x3105`** |
| Outcome | `phantoon_defeated` |
| Report | `recordings/phantoon.json` + `phantoon_dual.json` |
| Video | `recordings/phantoon.mp4` |

Previous living tip (still valid prefix): Ice Beam `--to ice` **148,167f** ×2
(`recordings/ice.json` + `ice_dual.json`, 2026-08-10, room `0xA890`, beams
`0x1007`). Superseded as default CLI tip. Not false.

Previous prefix: Wave Beam `--to wave` **136,361f** ×2. Speed Booster
`--to speed` **130,388f** ×2. Frog Save `--to frog` **114,923f** ×2 (side).
Non-Spazer Bat Cave **122,304f** ×2 remains valid history.

Gravity (`rr-kw8t`) is the next spine bead. The residual owns the pin.
Do not treat that pin as this gate.
[`tasks/rr-kw8t-residual.md`](tasks/rr-kw8t-residual.md).
Work: `bd ready -l super_metroid -l spine`.

## Continuous prefix tips (frames only)

| Tip | CLI | Frames | Notes |
|-----|-----|-------:|-------|
| Morph | `morph` | **24,187** | K0; TAS-close Ceres spine, dual-exact (`morph.json`, `morph_dual.json`; was 24,475) |
| Bombs / Torizo | `bombs` | 47,132 | K0 |
| Spore exit | `spore` | 73,216 | K0 |
| Spore Supers | `supers` | 73,251 | K0 |
| Red Tower | `red_tower` | 80,445 | K1 |
| Bat Room | `bat` | 81,652 | K2 |
| Below Spazer | `below_spazer` | 82,300 / **84,880** w/ Charge | K2; Charge mainline `below_spazer_with_charge.json` |
| Warehouse | `warehouse` | 83,512 / 85,992 Charge / **89,416+90,904** Spazer dual | K2; Spazer mainline dual (below) |
| Hi-Jump | `hijump` | 87,696 | K2 |
| Kraid entry | `kraid` | 97,170 | K2 |
| Varia | `varia` | 101,954 best / 104,382 re-verify | K3; keep best published |
| Business return | `business` | 113,723 | K3→K4 |
| Frog Save | `frog` | 114,923 | K4.0 side tip |
| Bat Cave | `bat_cave` | **122,304** | K4.4 previous default tip (non-Spazer dual) |
| Speed Booster | `speed` | **130,388** | K4.5 previous default (Spazer dual) |
| Wave Beam | `wave` | **136,361** | K4.10 prefix CI |
| Ice Beam | `ice` | **148,167** | K4 previous living tip |
| **Phantoon** | **`phantoon`** | **195,336** | **K6 living tip** (rr-8g2u dual exact match; STATUS `rr-b926`) |

All listed tips are integrity-green continuous (0 loads / progression / capacity).
Detail and history: [routes/MILESTONES.md](routes/MILESTONES.md).

## Spazer prefix

Warehouse Spazer is a prefix of the Speed tip, not a second gate. Dual
reports: `recordings/warehouse_with_spazer.json` (**89,416f**) and
`recordings/warehouse_with_spazer_dual.json` (**90,904f**), room `0xA6A1`,
beams `0x1004`. Frame delta is Spore combat variance. The older single
`--to bat_cave` with Spazer (**127,806f**, `recordings/bat_cave_spazer_cwu.json`)
is folded into the Speed dual at **130,388f**.

## Clean track

The default Clean replay and benchmark use Grapple Skip. The program gate
above tracks the assisted route separately.

**PRKD v5 integrated credits** (2026-12-11, `speed_benchmarks/prkd_v5/prkd_v5_integrated_clean`)
is the fastest verified Clean run: **47:30.90** Ceres control → Ship (`171,054f` for
rows 1–202), **193,013 frames** power-on → final credits screen. That is **8,822f
(2:27.03) faster** than PRKD v4 (`49:57.93`) and clears the **48:00** gate by 29.10s.
The guarded power-on proof and the independent vanilla-ROM audit (`audit_prkd_v5_integrated.log`)
both PASS with the same endpoint snapshot (`936361d8311ac74928f76dd37e181cfabd6251dd14fb96bdde355024e6eaa8f5`),
credits verified in WRAM, 0 state loads, 0 RAM writes, 0 deaths, **zero detours**
(`allowed_detour_rooms={}`, V5-24 Baby Skip integrated), and **45/202 rows ≤ WR #2**
(up from 36/202). Trail vs WR #2 (`146,585f`): `+24,469f`. Bank: `scratch/prkd_v5_int_rows/`.

**PRKD v4 sub-50 credits** (2026-12-10, `speed_benchmarks/prkd_v4/prkd_v4_opus_sub50_clean`)
was the prior Clean best: **49:57.93** Ceres control → Ship (179,876f for
rows 1–202), **201,835 frames** power-on → final credits screen. That is 12,073f
(3:21.22) faster than PRKD v3. The guarded power-on proof and the independent
vanilla-ROM audit both PASS with the same endpoint snapshot (`d166334e9ede…`),
credits verified in WRAM, 0 state loads, 0 RAM writes, 0 deaths, detour row R192
(Seaweed Room). Rows 0–118 are byte-identical to the proven 50:46.52 tape. The
run still trails WR #2 (146,585f) by 33,291f. Handoff with the raw logs:
`prkd_v4/prkd_v4_opus_handoff.md`; per-row ledger:
`prkd_v4_opus_sub50_clean_ledger.json`.

**PRKD v4 opening through Pit Room** (2026-12-08) cleared rows 1–15 in
**18,190f from power-on**, **723f (12.05s) faster** than PRKD v3 at the same
boundary. Climb took 413f and Pit took 438f, saving 36f each. Samus settled in
the Blue Brinstar Elevator Room `0x97B5` at `(39,139)`, 99 HP, before boarding.
The tape `speed_benchmarks/prkd_v4/prkd_v4_pit_clean` passed guarded replay and
the independent vanilla-ROM audit (`pit_independent_audit.log`). Both reached
the same snapshot with zero state loads, RAM writes, or deaths. The opening uses
the accepted Ceres inputs and banked Landing Site, Parlor, Climb, and Pit inputs.

**PRKD v1 — two sub-hour power-on Clean completions + multi-seed race MP4** (2026-12-06):
- **Seed A** (`speed_benchmarks/prkd_v1/prkd_v1_credits_clean`, Ceres RNG `0x2424`): **57:10.35** Ceres control → Ship (`205,821f`), **227,780 frames** power-on → final credits screen (`214,363f` launch + `13,417f` credits tail). Guarded loadless power-on proof (`proof_success=True`, `credits_complete=True`, `detour_rows=[192]` declared Tourian Recharge `0xDD2E` dip, `0L/0W/0D`) and independent zero-harness vanilla ROM audit (`credits_independent_audit.log`) both **PASS** (ROM SHA-1 `da957f0d63d14cb441d215462904c4fa8519c613`, snapshot `95f219c434aa330d86ba391dbcd48c66eeee6b70655df09ef82976d1189a3ff9`, WRAM `gs=39` credits verified).
- **Seed B** (`speed_benchmarks/prkd_v1/prkd_v1_seed_b_credits_clean`, Ceres RNG `0x9BE5` via 97-frame file-select `gs=4` wait, zero RAM writes): **57:26.25** Ceres control → Ship (`206,775f`, `+15.90s`), **228,830 frames** power-on → final credits screen (`215,413f` launch + `13,417f` credits tail). Guarded loadless power-on proof and independent vanilla ROM audit (`seed_b_credits_independent_audit.log`) both **PASS** (snapshot `949bd15ee965841d399944b68def7b681a0792c465073fec8f02b50cb939880e`, WRAM `gs=39` credits verified, `0L/0W/0D`, `detour_rows=[192]`). Across `205,821` aligned frames from Ceres control start, Seed A and Seed B diverge on **99.99%** of `$05E5` RNG frames and **67.46%** of controller inputs, trading the lead 3 times (Seed B `-29.15s` at Gravity, Seed A `+6.48s` at Wave / `+4.25s` at Ridley, Seed B `-21.83s` Kraid quick-kill / `-7.47s` Draygon to lead `-4.47s` at Big Boy, Seed A `+22.62s` on Mother Brain for the finish).
- **Side-by-side race video:** `speed_benchmarks/prkd_v1/prkd_v1_multiseed_race.mp4` (`1920×1080 @ 60fps`, `220,222f`, H.264 + AAC stereo, rendered via `python -m super_metroid.review race`). [Full PRKD multi-seed report](routes/ROUTE_PRKD.md#power-on-clean-credits-and-multi-seed-race-2026-12-06).

**PRKD to the Worst Room in the Game** (earlier milestone)
(`speed_benchmarks/prkd_v1/prkd_v1_writg_entry_clean`, 2026-12-04) runs
**114 crossings in 110,514f from power-on**. The four new crossings ride
the elevator, skip Golden Torizo via Main Hall, and pass both Pillar rooms.
The vanilla-ROM proof and independent audit matched the endpoint
(`2f7d77bc7c04…`) with E96 M0 S0 PB2. The proof matched all crossings
and leaves with zero state loads, RAM writes, deaths or detours. The next
gate is the Worst Room in the Game climb in row 115.
[Lower Norfair crossings](routes/ROUTE_PRKD.md#lower-norfair-elevator-to-the-worst-room-in-the-game-build-rows-111114).

**V11 credits, searched Plasma Room exit**
(`speed_benchmarks/v11_wip/v11_tas_f_clean`, 2026-11-30) is the fastest
verified full run: **1:05:46.22** Ceres control → Ship (236,773f), **258,731
frames** power-on → final credits screen, 4,862f faster than the Metroid-rooms
run below. Rows 1–223 are `v11_tas_e_clean`'s (rows 150–154 and 200 searched);
rows 224–339 ran live, with row 224 now a searched six-pirate clear (871f).
Power-on proof, `chain --replay --require-credits` and independent audit
(`v11_tas_f_audit.log`) **RESULT PASS**, snapshot `bf7eba220c4d…`, credits
verified in WRAM, 0 state loads, 0 RAM writes, 0 deaths, vanilla ROM; the
committed audit script passed with the same snapshot. Coverage:
94.0% skill/controller, 4.8% searched, 1.2% human verbatim, 0% retimed human.
No video watched or rendered. [V11 handoff](tasks/v11-handoff.md).

**V11 credits, searched Metroid rooms**
(`speed_benchmarks/v11_wip/v11_tas_a_clean`, 2026-11-30), the previous best:
**1:07:07.25** Ceres control → Ship (241,635f), **263,594
frames** power-on → final credits screen, 4,431f faster than the Tourian run
below. Rows 1–315 are that run's; rows 316–339 ran live, with the four Metroid
rooms searched (6,018f to 2,242f) and the run to the gunship searched. Power-on
proof, `chain --replay --require-credits` and independent audit
(`v11_tas_a_audit.log`) **RESULT PASS**, snapshot `c6233753d7a8…`, credits
verified in WRAM, 0 state loads, 0 RAM writes, 0 deaths, vanilla ROM. Coverage:
91.1% skill/controller, 6.7% searched, 2.2% human verbatim, 0% retimed human.
No video watched or rendered. [V11 handoff](tasks/v11-handoff.md).

**V11 credits, Tourian without tapes**
(`speed_benchmarks/v11_wip/v11_tourian_g_clean`, 2026-11-30), the previous
best: **1:08:21.10** Ceres control → Ship (246,066f), **268,025
frames** power-on → final credits screen, 2,235f faster to the Ship than the
row-209-prefix run below and 1,433f faster than the 2026-11-29 best. Rows 1–316
are that run's; rows 320–338 ran live from `v11_mainline.json`, with rows 320–327
now searched (7,272f to 5,566f). Guarded replay proof and independent audit
(`v11_tourian_g_audit.log`) **RESULT PASS**, snapshot `f32655faf7d7…`, credits
verified in WRAM, 0 state loads, 0 RAM writes, 0 deaths, vanilla ROM. Coverage:
91.3% skill/controller, 6.5% searched, 2.2% human verbatim, 0% retimed human.
No video watched or rendered. [V11 handoff](tasks/v11-handoff.md).

**V11 credits** (`speed_benchmarks/v11_wip/v11_credits_clean`, 2026-11-29), the
earlier best: **1:08:44.98** Ceres control → Ship
(247,499f), **269,458 frames** power-on → final credits screen, 21,695f (6:01.6)
faster than V9 and 28,659f (7:57.6) faster than V10. Built from
`policies/route_profiles/v11_mainline.json`; rows 1–209 are the audited
`v11_r209_etank_clean` prefix, rows 210 on ran live from it. Guarded replay
proof and independent zero-harness audit (`v11_credits_audit.log`): **RESULT
PASS**, snapshot `803e3f8d1136…` matches the build report, final credits
verified in WRAM, 0 state loads, 0 RAM writes, 0 deaths, vanilla ROM.
Benchmark coverage: 89.4% skill/controller, 8.3% searched, 2.2% human verbatim,
0% retimed human. No video rendered yet. Draygon is 3,695f (raced spark plan),
Ridley 5,123f. [V11 handoff](tasks/v11-handoff.md).

**V11 credits from the row-209 prefix**
(`speed_benchmarks/v11_wip/v11_credits_f_clean`, 2026-11-29): what
`v11_mainline.json` built before the Tourian rows changed, with
fixes so the later rooms finish from any entry (Draygon keeps a Super, Metroid
rooms keep 9 Supers, Mother Brain's phase 2 dodges by lookahead, searched rows
212–216). **270,261 frames** power-on → credits, 803f behind the run above
(its Ridley was 836f luckier). Proof and independent audit PASS, snapshot
`1cf7d6de3624…`, credits verified in WRAM, 0 loads, 0 RAM writes, 0 deaths.

**V9 credits** (`speed_benchmarks/v9_ridley_to_credits_sol/v9_ridley_credits_clean`),
the best before V11: **1:14:46.57** Ceres control → Ship,
**1:20:52.55** power-on → final credits screen (291,153f). The zero-harness
audit was re-run from power-on on 2026-11-27 with `--video`: RESULT PASS,
snapshot `18c4f5249583…` matches the build report, final credits verified in
WRAM, 0 deaths. That run also wrote the watchable MP4 beside the tape.

**V10 mainline credits** (`speed_benchmarks/v10_mainline/v10_mainline_credits_clean`):
fresh power-on build (`--no-checkpoint-seed`) of `policies/route_profiles/v10_mainline.json`
finishes through the final `SEE YOU NEXT MISSION` credits screen in **298,117 frames**
(**1:22:48.62** power-on → credits; **`1:16:42.63`** / 276,158f Ceres control → Ship,
`+6,964f` / `+1:56.07` behind V9, dominated by Draygon `-8,322f` and Ridley `-2,135f`).
Guarded replay proof: `stopped=None`, 221 rooms cleared, `endpoint_matches=True`,
`all_leaves_match=True`, `credits_complete=True`, 0 state loads, 0 RAM writes, 0 deaths
on the vanilla ROM. Independent zero-harness audit (`audit_master_tape.py --video`,
2026-11-28): **RESULT PASS**, snapshot `de0099bdec21…` matches the build report, final
credits verified in WRAM, 0 deaths, ends at `0x91F8` with 293/499 energy, items `0x332D`,
beams `0x100B` (no Spazer). Watchable MP4 written beside the tape
(`v10_mainline_credits_clean.mp4`). 174 rules applied, **86.2%** of gameplay frames
(`245,440 / 284,700f`) from live room controllers, and only **1** override remains in the
profile (`waver_climb_r134`; Ridley `r271` and Mother Brain `r331` are live lookahead
skills, and the 6 Tourian static overrides were removed).

Earlier V10 checkpoint: **V10 mainline r116** (`speed_benchmarks/v10_mainline/v10_mainline_r116_clean`):
power-on to the Ice Beam Snake Room after Ice Beam in **96,949 frames**, 912f
(15.2s) ahead of V9 at the same row and 3,327f ahead of the earlier V10 r116
tape. Independent audit: PASS, snapshot `9b15b30a4aec…`.

The V10 mainline (`policies/route_profiles/v10_mainline.json`) is the active
route; its next speed targets are in [plan.md](plan.md#start-here-next-session).

**V11 candidate through Red Brinstar Elevator** (`speed_benchmarks/v11_wip/v11_r132_caterpillar_climb_clean`,
2026-11-28). Extends `v11_r130_moonfall_clean` (100,888f through Alpha Power
Bombs) by two rooms: Alpha PB return drops from 455f (V10) / 427f (prior V11
probe) to **370f**, and Caterpillar climb to the Red Brinstar Elevator drops
from 1,870f (V10) to **1,045f** (431f two-leg wall-kick climb with zero wasted
jumps + 3f elevator board + 611f ride/settle), saving **910f (15.17s)** across
the two rooms. Power-on to settled `0x962A` `(128, 294)` takes **102,303 frames**
(11,427f / 190.45s ahead of V10), preserving 375/399 energy, two Supers and
five Power Bombs with zero damage and zero invulnerability rises on rows 131–132.
Guarded replay and the independent vanilla ROM audit passed with matching
snapshot `9697b3c5012f…`, zero state loads, RAM writes and deaths. V10's row 133
replays cleanly from this leave to `0x948C` `(378, 697)`.
[V11 handoff](tasks/v11-handoff.md).

**V11 candidate through the Wrecked Ship approach**
(`speed_benchmarks/v11_wip/v11_r139_ocean_spark_clean`, 2026-11-29). From the
row-132 tape, a searched Elevator Room exit (546f to **391f**) and one
shinespark from the Kihunter corridor to the Wrecked Ship (rows 134–136,
3,795f to **1,662f**) reach the settled Phantoon's Room `0xCD13` in
**106,982 frames** from power-on, **2,288f (38.1s)** faster than V10's
executors on the same rows, with 203/399 energy, one Missile, no Supers, two
Power Bombs and no hits (the spark spends 177 energy). Guarded replay and the
independent vanilla ROM audit passed with matching snapshot `351356c88847…`,
zero state loads, RAM writes and deaths. Row 140 (Phantoon) did not join from
that tape: the fight was won but its exit rule asks for five Missiles and the
probe left with two. [V11 handoff](tasks/v11-handoff.md).

**V11 candidate through the Attic**
(`speed_benchmarks/v11_wip/v11_r143_gravity_wip_clean`, 2026-11-29). Phantoon
now joins: a searched drop sweep leaves with six Missiles and five Power Bombs.
The powered Basement (1,641f to **595f**), Main Shaft (2,194f to **1,462f**) and
Attic (2,096f to **1,873f**) follow. The tape reaches settled West Ocean in
**115,955 frames** from power-on, 249.0s ahead of V10 at row 143, with 196/399
energy, seven Missiles, no Supers and five Power Bombs. The guarded replay and
the independent vanilla ROM audit passed with matching snapshot
`5e7ffcf01077…`, zero state loads, RAM writes and deaths. Rows 141–143 replay
buttons the searches produced from this tape; a build that searches them again
from `v11_mainline.json` has not been run. [V11 handoff](tasks/v11-handoff.md).

**V11 candidate through the Gravity Suit and the Red Tower return**
(`speed_benchmarks/v11_wip/v11_r160_suit_clean`, 2026-11-29). Rows 109–149 run
live from `v11_mainline.json` on the new Wave Beam rows, including new searched
legs for West Ocean, Pancakes and Wavers, Homing Geemer, Bowling Alley, the
Gravity Suit and its exit (rows 144–149). The settled return to `0xA3DD`
`(39, 139)` takes **127,312 frames** from power-on, **18,648f (310.8s) ahead of
V10** at row 160, with 385/399 energy, 16 Missiles, five Supers, five Power
Bombs and items `0x3125`. The guarded replay and the independent vanilla ROM
audit passed with matching snapshot `1995e0074b57…`, zero state loads, RAM writes
and deaths.

**V11 candidate to Draygon's door with the Botwoon Energy Tank**
(`speed_benchmarks/v11_wip/v11_r209_etank_clean`, 2026-11-29). Settled
Draygon's Room in 141,570 frames from power-on with 335/499 energy, eight
Missiles, one Super and four Power Bombs; +553f on the tape below. Power-on
replay and independent vanilla ROM audit match snapshot `f53bbde1a336…`, zero
state loads, RAM writes or deaths. Draygon not yet tried.
[V11 handoff](tasks/v11-handoff.md).

**V11 candidate to Draygon's door**
(`speed_benchmarks/v11_wip/v11_r209_maridia_clean`, 2026-11-29). Settled
`0xDA60` `(472, 139)` in **141,017 frames**, 18,061f (301.0s) ahead of V10 at
row 209, with 111/399 energy. The guarded power-on replay passed (snapshot
`947720928fc8…`, zero state loads, RAM writes and deaths); the independent audit
has **not** been run past row 160. Row 210 (Draygon) kills Samus from this leave.
[V11 handoff](tasks/v11-handoff.md).

The V7 Early Supers candidate crosses all three shutters with a mockball
from the natural V6 opening. It collects Early Supers, Bridge Missile,
Charge, Spazer, Wave, Ice, and Gravity. The power-on replay and independent
vanilla ROM audit reach Botwoon at row 204 in **177,723 frames**,
**7:23.45** ahead of V5, with zero loads, RAM writes, or deaths. Samus
enters with 287/399 energy, 20 Missiles, three Supers, and three Power
Bombs.
[V7 splits and replay](SPEED_SPLITS.md#v7-early-supers)

The V7 post-Kraid Hi-Jump candidate clears the Attic with the live beam and
drop-harvest skill and keeps its Power Bomb. It collects Gravity Suit at
**143,297 frames** with 90/399 energy and two Power Bombs, reaches Botwoon
at row 204 in **169,083 frames** (**2:24.00 ahead of stock V7**), beats
Botwoon with the live right-wall sniper skill (`maridia.botwoon_clean`) to
settle in `0xD7E4` at **171,195 frames** (**2:51.15 ahead of stock V7**
`pilot17`, 399/399 energy, 8 Missiles, 3 Supers, 3 Power Bombs), and chains through Full Halfie (rows 206–208) and Precious Room (row 209) to settled
Draygon entry (`0xDA60`, `(472,139)`) at **173,651 frames** (**10:05.83
ahead of V5**) with 250/399 energy, 8 Missiles, 1 Super, and 3 Power Bombs.
From that unchanged power-on prefix, the reactive horizontal-shinespark Draygon skill
(`maridia.draygon_clean`, row 210, **4,130f**, **-45.77s** vs V5, `E=85/399`, `M=5`)
and Space Jump pickup skill (`maridia.space_jump_pickup`, row 211, **464f**,
**-5.50s** vs V5, `items=0x3325`) settle in `0xD9AA` `(86,155)` at **178,245 frames**
(**10:57.10 ahead of V5**, audit `84c4327c2fea…`), and unchanged successor rows
212–218 chain live to settled Butterfly Room (`0xD5EC`, `(216,139)`) at
**185,930 frames** (**10:57.15 ahead of V5**, `E=258/399`, `M=0`, `S=1`, `PB=3`,
audit `2ec284948900…`).
All power-on replays and independent vanilla ROM audits passed with zero
loads, RAM writes, or deaths. [Attic → Gravity → Botwoon → Draygon](research/plan_v5_v9_archive.md#v7-post-kraid-hi-jump--west-ocean--phantoon-reactive-advance-2026-11-22)

From the audited `v7_plasma_fallback_r229_clean` prefix (**198,056f**), the
**V7 Fallback → Credits** profile (`v7_fallback_credits`, combining the five
explicit Sol fallback joins on rows 230/235/251/268/271 with three new
restore-free reactive Skills — `norfair.bubble_floor_exit` at row 284,
`tourian.green_pirates_to_statues` at row 310, and
`tourian.mother_brain_phase12` at row 331 — plus hardened Metroid Room 1–4
navigation and live escape/credits) finishes the game from power-on through
the final `SEE YOU NEXT MISSION` screen in **329,657 frames** (**`-50,066f` /
`-13:54.43`** vs V5) and **`1:25:28.30` Ceres→Ship** (`307,698f` @ 60 fps,
**`-47,124f` / `-13:05.40`** vs V5, **35.8%** controller coverage on
`button_diff`). Both `splice chain --replay --require-credits` (251 rooms,
290 transitions, all planned crossings matched) and the independent zero-harness
vanilla ROM audit (`audit_master_tape.py`, snapshot `2176f0f71122…`, `0x91F8`,
493/499 energy, items `0x332D`, beams `0x100F`, WRAM credits verified) passed
with zero state loads, RAM writes, or deaths. The intermediate `r283` bank
(`v7_fallback_r283_clean`, 257,884f, snapshot `bae17a6cfd83…`) and prior
fallbacks (`r229`, `r270`) remain independently audited and untouched.
[V7 Fallback → Credits proof and diagnostics](research/plan_v5_v9_archive.md#v7-fallback--credits-full-game-finish-2026-11-23)

The v5 finish takes **`1:38:33.70` Ceres→Ship** (354,822 frames at 60 fps),
**30.77s faster** than v4 and **43:33.70** above 55:00. Five live Space Jump
rooms carry forward through rebuilt Ridley and Mother Brain fights. The
guarded replay matched all 315 room transitions through row 339 with zero
state loads, RAM writes, or deaths. The independent audit matched snapshot
`1507fd3b589d…` on the final credits screen at frame 379,723, with items
`0x332D` and 376/499 energy. [V5 splits and replay](SPEED_SPLITS.md#v5-through-credits)

The V6 Moonfall opening reaches Big Pink (row 40) in **40,228 frames**
from power-on. Ceres splits at **1:28.65**, 2.66s ahead of the KPDR
56:28.88 reference, and Morph Ball at **3:10.62**, 3.51s ahead. Samus skips
the second Missile pack and beats Bomb Torizo, returning to Parlor **2:09.02
ahead of V5**. The guarded replay and independent vanilla ROM audit passed
with zero loads, RAM writes, or deaths. Big Pink entry has 109/199 energy and
0/5 Missiles.
[V6 opening splits and replay](SPEED_SPLITS.md#v6-moonfall-opening)

The Red Tower and Phantoon candidate collects Gravity Suit in **`45:16.02`** from Ceres
control, **60.75s faster** than v4 at the pickup. The guarded replay and
independent vanilla ROM audit both passed through row 148 in **174,633
frames** from power-on with Phantoon defeated, Gravity collected, and zero
loads, RAM writes, or deaths.
Samus ends in `0xCE40` with 13/399 energy and three Power Bombs.
[Gravity candidate splits and replay](SPEED_SPLITS.md#v5-through-gravity-suit)

The reactive opening clears Ceres Station in **1:32.70** and returns to
Parlor after Bomb Torizo in **7:24.55**, **92.37s** faster than the v4 opening.
The power-on proof and independent audit reached the Green Brinstar elevator
(row 38) with zero loads, RAM writes, or deaths. [Opening splits](SPEED_SPLITS.md#reactive-opening-on-grapple-skip)

The `no_crocomire` policy (no Crocomire, Grapple, or Spring Ball; items
`0x332D`) is the v3 Grapple Skip baseline at **384,844 frames
from power-on** through the credits screen (272 rooms cleared by the policy
build, 13,417f credits tail), **`1:39:59.05` Ceres→Ship** (359,943f @ 60 fps).
The `policy build no_crocomire` proof passed on the vanilla ROM with zero
state loads, RAM writes, and deaths, `endpoint_matches` and `credits_complete`
true. The independent zero-harness audit (`audit_master_tape.py --stem
speed_benchmarks/master_tape_no_crocomire_clean`, all 384,844f) passed:
snapshot `c60e1eb9d86a…` matches the build report and the credits screen is
verified in WRAM (2026-11-19). The tape ends at 476/499 energy. Benchmark
`v3_no_crocomire`: `+43:30.17` vs the `0:56:28.88` reference, `-18:14.90` vs
`v0_baseline`, 15.1% Skill coverage
([v3 report](../recordings/speed_benchmarks/v3_no_crocomire.md)).
[Grapple Skip route and replay](GRAPPLE_SKIP_SCOPE.md) · [Split history](SPEED_SPLITS.md)

| Fact | Value |
|------|-------|
| Morph on clean bombs path | **26,824f** (split; older than assisted 24,187 tip) |
| Clean bombs tip | **GREEN** **49,321f** ×2 (2026-08-06). Parlor `0x92FD`, items `0x1004`. |
| Clean integrity | 0 energy/ammo writes; 0 loads/progression/capacity; dual reverify |
| Evidence | `recordings/bombs_clean*.json`. Residual purged. |
| Next | Superseded by the master tape; see [plan.md](plan.md#start-here-next-session). |

Contract: [CLEAN_TRACK.md](CLEAN_TRACK.md) · [ASSIST_CONTRACT.md](ASSIST_CONTRACT.md).
No Clean dual. The master tape's full-game Clean finish claim is in the program-gate table above.

## Reproduce

```bash
uv run python snes/super_metroid/scripts/record/continuous.py --to phantoon --no-video
uv run python snes/super_metroid/scripts/record/continuous.py --no-video   # default tip = phantoon
uv run python snes/super_metroid/scripts/record/continuous.py --to ice --no-video     # previous living tip
uv run python snes/super_metroid/scripts/record/continuous.py --to wave --no-video
uv run python snes/super_metroid/scripts/record/continuous.py --to speed --no-video
uv run python snes/super_metroid/scripts/record/continuous.py --to morph --clean
```

## Pointers

| Doc | Role |
|-----|------|
| [routes/MILESTONES.md](routes/MILESTONES.md) | Prefix / tip names |
| [ASSIST_CONTRACT.md](ASSIST_CONTRACT.md) | Allowed assists |
| [CLEAN_TRACK.md](CLEAN_TRACK.md) | Clean intervention track |
| [plan.md](plan.md) | Future work only |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Layers |
| [routes/ROUTE_KPDR.md](routes/ROUTE_KPDR.md) · [routes/KPDR_TRACKER.md](routes/KPDR_TRACKER.md) | KPDR spine / progress chart |
