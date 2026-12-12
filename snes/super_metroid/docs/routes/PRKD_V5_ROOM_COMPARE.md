# PRKD v5 vs PRKD v4 vs ShinyZeni #2 WR (`dbDYK6db_uo`, 40:36.63) & KPDR V11/TAS

- **PRKD v5 tape:** `recordings/speed_benchmarks/prkd_v5/prkd_v5_integrated_clean` (**`47:30.90`** / `171,054f` Ceres→Ship across 202 rooms; `193,013f` power-on→credits, boot `8,542f`)
- **PRKD v4 baseline:** `recordings/speed_benchmarks/prkd_v4/prkd_v4_opus_sub50_clean` (`49:57.93` / `179,876f` Ceres→Ship; `201,835f` power-on→credits, boot `8,542f`)
- **PRKD v5 gain vs v4:** **`-8822f (-147.03s)`** Ceres→Ship (**`-8822f (-147.03s)`** power-on→credits)
- **WR #2 reference:** ShinyZeni `dbDYK6db_uo` (40:36.63 LiveSplit; `40:43.08` / `146,585f` entry-to-entry across 202 rooms, including door transitions)
- **Remaining gap vs WR #2:** **`+24469f (+407.82s)`** (`+6:47.82`)
- **KPDR V11 reference:** `recordings/speed_benchmarks/v11_wip/v11_r339_fast9_clean` (`v11_mainline.json`, 1:00:31 Ceres→Ship)

> **Timing method:** `PRKD` frames count settled-entry of room N to settled-entry of room N+1 (including the outgoing door transition). `WR#2 (e2e)` uses `vod_enter_s[N+1] - vod_enter_s[N]` from `dbDYK6db_uo/dataset/room_splits.json` so every room is apples-to-apples. `WR#2 RTA` is the raw AutoSplitter room-only time without doors.

## 1. Segment Summary (10 LiveSplit Splits)

| Segment | Rooms | PRKD v4 | PRKD v5 | Δ v5−v4 | WR #2 (e2e) | Gap vs WR #2 | Share of Gap |
|---|---:|---:|---:|---:|---:|---:|---:|
| `s01_bombs` | 27 | 5:10.82 | 5:10.82 (`18,649f`) | 0f (0.00s) | 5:13.42 (`18,805f`) | -156f (-2.60s) | -0.6% |
| `s02_alpha_pb` | 17 | 3:45.72 | 3:42.68 (`13,361f`) | -182f (-3.03s) | 3:22.35 (`12,141f`) | +1220f (+20.33s) | 5.0% |
| `s03_gravity` | 19 | 6:10.35 | 5:35.90 (`20,154f`) | -2067f (-34.45s) | 4:56.00 (`17,760f`) | +2394f (+39.90s) | 9.8% |
| `s04_wave` | 41 | 7:21.72 | 7:07.92 (`25,675f`) | -828f (-13.80s) | 5:50.48 (`21,029f`) | +4646f (+77.43s) | 19.0% |
| `s05_ridley` | 17 | 3:58.35 | 3:54.45 (`14,067f`) | -234f (-3.90s) | 3:10.67 (`11,440f`) | +2627f (+43.78s) | 10.7% |
| `s06_kraid_varia` | 22 | 6:12.10 | 6:05.33 (`21,920f`) | -406f (-6.77s) | 4:38.30 (`16,698f`) | +5222f (+87.03s) | 21.3% |
| `s07_draygon` | 20 | 4:50.42 | 4:20.30 (`15,618f`) | -1807f (-30.12s) | 3:18.10 (`11,886f`) | +3732f (+62.20s) | 15.3% |
| `s08_g4` | 20 | 4:14.07 | 4:07.58 (`14,855f`) | -389f (-6.48s) | 3:14.23 (`11,654f`) | +3201f (+53.35s) | 13.1% |
| `s09_big_boy` | 8 | 1:45.50 | 1:29.68 (`5,381f`) | -949f (-15.82s) | 1:23.02 (`4,981f`) | +400f (+6.67s) | 1.6% |
| `s10_ship` | 11 | 6:28.90 | 5:56.23 (`21,374f`) | -1960f (-32.67s) | 5:36.52 (`20,191f`) | +1183f (+19.72s) | 4.8% |
| **Total** | **202** | **49:57.93** | **47:30.90** (`171,054f`) | **-8822f (-147.03s)** | **40:43.08** (`146,585f`) | **+24469f (+407.82s)** | **100.0%** |

## 2. Top 40 Biggest Room Losses of PRKD v5 vs WR #2 (Next Work Priority Hit-List)

| Rank | Row | Window | Segment | Room | PRKD v5 | Δ v5−v4 | WR #2 (e2e) | Loss vs WR #2 | Best V11/TAS | PRKD v5 Skill / Note |
|---:|---:|---|---|---|---:|---:|---:|---:|---:|---|
| 1 | R122 | W3 | `s06_kraid_varia` | Ridley's Room (`0xB32E→0xB37A`) | 5483f | +340f | 3864f | **+1619f** (+27.0s) | `407f` (r274) | `play_ridley_steer` |
| 2 | R178 | W6 | `s08_g4` | Landing Site (`0x91F8→0x92FD`) | 1519f | -82f | 461f | **+1058f** (+17.6s) | `1600f` (r307) | `play_prkd_landing_site_gunship_refill` — V11 Gunship refill |
| 3 | R82 | W3 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA7DE`) | 1419f | -71f | 488f | **+931f** (+15.5s) | — | `play_hj_shaft_to_business_fast` — bundled in V11 r84 |
| 4 | R165 | W6 | `s08_g4` | Colosseum (`0xD72A→0xD913`) | 1305f | 0f | 507f | **+798f** (+13.3s) | `2309f` (r215) | `play_prkd_colosseum_return` |
| 5 | R195 | W6 | `s10_ship` | Mother Brain Room (`0xDD58→0xDE4D`) | 15402f | -696f | 14667f | **+735f** (+12.2s) | `13799f` (r331+332) | `play_mother_brain_full_wide` — V11 r331+332 has Plasma Beam (PRKD has Spazer) |
| 6 | R127 | W4 | `s06_kraid_varia` | Red Kihunter Shaft (`0xB585→0xB6EE`) | 1723f | 0f | 1084f | **+639f** (+10.7s) | `1803f` (r279) | `play_prkd_red_kihunter_return` |
| 7 | R110 | W3 | `s05_ridley` | Lava Dive Room (`0xAF14→0xAF3F`) | 1238f | 0f | 629f | **+609f** (+10.2s) | `960f` (r247) | `play_prkd_lava_dive` |
| 8 | R154 | W5 | `s07_draygon` | Mt. Everest (`0xD0B9→0xD1A3`) | 996f | 0f | 455f | **+541f** (+9.0s) | `1243f` (r201) | `play_prkd_everest_from_fish_tank` |
| 9 | R131 | W4 | `s06_kraid_varia` | Single Chamber (`0xAD5E→0xACB3`) | 1386f | -39f | 869f | **+517f** (+8.6s) | `1362f` (r283) | `play_prkd_single_chamber_return` — V11 r283 LN escape return (has SJ) |
| 10 | R163 | W5 | `s07_draygon` | Draygon's Room (`0xDA60→0xD78F`) | 3485f | -499f | 2978f | **+507f** (+8.4s) | `3746f` (r210) | `play_draygon_to_precious` — V11 draygon_clean exits to SJ room; PRKD exits back to Precious |
| 11 | R158 | W5 | `s07_draygon` | Botwoon's Room (`0xD95E→0xD7E4`) | 1581f | -943f | 1080f | **+501f** (+8.3s) | `3090f` (r205) | `play_botwoon_stocked` |
| 12 | R126 | W4 | `s06_kraid_varia` | Wasteland (`0xB5D5→0xB585`) | 1469f | -66f | 980f | **+489f** (+8.2s) | `1602f` (r278) | `play_prkd_wasteland_return` |
| 13 | R35 | W2 | `s02_alpha_pb` | Early Supers Room (`0x9BC8→0x9AD9`) | 1574f | 0f | 1110f | **+464f** (+7.7s) | — | `play_supers_only_to_main_shaft` — V11 takes Bridge Missile |
| 14 | R58 | W3 | `s03_gravity` | Attic (`0xCA52→0x93FE`) | 1391f | +110f | 929f | **+462f** (+7.7s) | `1862f` (r143) | `play_prkd_attic_to_ocean` |
| 15 | R86 | W3 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA890`) | 821f | 0f | 360f | **+461f** (+7.7s) | `848f` (r114..115) | `play_ice_snake_to_ice_fast` — V11 r114..115 (848f for Snake+Ice pickup) |
| 16 | R118 | W3 | `s05_ridley` | Wasteland (`0xB5D5→0xB62B`) | 1496f | +120f | 1038f | **+458f** (+7.6s) | `1787f` (r266) | `play_prkd_wasteland` |
| 17 | R199 | W7 | `s10_ship` | Tourian Escape Room 4 (`0xDEDE→0x96BA`) | 1574f | -11f | 1149f | **+425f** (+7.1s) | `1204f` (r336) | `escape.room4_nosj` |
| 18 | R51 | W2 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCC6F`) | 1208f | -1f | 805f | **+403f** (+6.7s) | `1205f` (r138) | `play_ws_main_to_basement` |
| 19 | R70 | W3 | `s04_wave` | Red Tower (`0xA253→0xA3DD`) | 1164f | 0f | 763f | **+401f** (+6.7s) | `1714f` (r156..160) | `play_prkd_red_tower_to_skree` |
| 20 | R153 | W5 | `s07_draygon` | Fish Tank (`0xD017→0xD0B9`) | 719f | 0f | 326f | **+393f** (+6.5s) | — | `play_prkd_fish_tank_to_everest` |
| 21 | R96 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACF0`) | 755f | +7f | 375f | **+380f** (+6.3s) | `423f` (r94..95) | `norfair.bat_cave_to_speed_fast` |
| 22 | R130 | W4 | `s06_kraid_varia` | Three Musketeers' Room (`0xB656→0xAD5E`) | 1338f | +196f | 958f | **+380f** (+6.3s) | `1283f` (r282) | `play_prkd_three_musketeers_return` |
| 23 | R156 | W5 | `s07_draygon` | Aqueduct (`0xD5A7→0xD617`) | 938f | 0f | 576f | **+362f** (+6.0s) | `905f` (r203) | `play_prkd_aqueduct_walljump` |
| 24 | R138 | W4 | `s06_kraid_varia` | Warehouse Zeela Room (`0xA471→0xA4DA`) | 815f | 0f | 455f | **+360f** (+6.0s) | `1109f` (r69) | `play_prkd_zeela_to_kihunter` |
| 25 | R173 | W6 | `s08_g4` | Red Fish Room (`0xD104→0xA322`) | 1009f | +247f | 655f | **+354f** (+5.9s) | — | `play_prkd_red_fish_to_caterpillar` |
| 26 | R57 | W3 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCA52`) | 1258f | 0f | 918f | **+340f** (+5.7s) | `1462f` (r142) | `play_prkd_west_super_to_attic` |
| 27 | R117 | W3 | `s05_ridley` | Red Kihunter Shaft (`0xB585→0xB5D5`) | 1468f | -170f | 1141f | **+327f** (+5.5s) | `1620f` (r263..265) | `play_prkd_red_kihunter` |
| 28 | R72 | W3 | `s04_wave` | Below Spazer (`0xA408→0xA447`) | 818f | 0f | 501f | **+317f** (+5.3s) | — | `play_prkd_below_spazer_to_spazer` |
| 29 | R52 | W2 | `s03_gravity` | Basement (`0xCC6F→0xCD13`) | 868f | -156f | 554f | **+314f** (+5.2s) | `1024f` (r139) | `play_ws_basement_fast_entry` |
| 30 | R132 | W4 | `s06_kraid_varia` | Bubble Mountain (`0xACB3→0xAF72`) | 922f | -13f | 624f | **+298f** (+5.0s) | `1052f` (r107) | `play_prkd_bubble_direct_to_farm` |
| 31 | R100 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACB3`) | 831f | -530f | 547f | **+284f** (+4.7s) | `2524f` (r99) | `play_prkd_bat_cave_return_ridley_stock` |
| 32 | R59 | W3 | `s03_gravity` | West Ocean (`0x93FE→0x9461`) | 1215f | 0f | 944f | **+271f** (+4.5s) | `992f` (r144) | `play_ocean_to_pancakes` |
| 33 | R66 | W3 | `s04_wave` | Crateria Kihunter Room (`0x948C→0x962A`) | 753f | 0f | 509f | **+244f** (+4.1s) | `632f` (r152) | `play_prkd_kihunter_to_elevator` |
| 34 | R137 | W4 | `s06_kraid_varia` | Warehouse Entrance (`0xA6A1→0xA471`) | 775f | 0f | 545f | **+230f** (+3.8s) | `798f` (r61..68) | `play_prkd_warehouse_to_zeela` |
| 35 | R151 | W5 | `s07_draygon` | Maridia Tube (`0xCEFB→0xCFC9`) | 562f | 0f | 334f | **+228f** (+3.8s) | `864f` (r164..199) | `play_prkd_broken_tube_to_main_street` — V11 tube_direct breaks glass too; PRKD glass already broken |
| 36 | R97 | W3 | `s04_wave` | Speed Booster Hall (`0xACF0→0xAD1B`) | 982f | +3f | 759f | **+223f** (+3.7s) | `1716f` (r96) | `norfair.speed_hall_to_speed_room` — V11 r96 (1,716f for Hall+Speed pickup vs PRKD R97+R98 = 2,095f) |
| 37 | R112 | W3 | `s05_ridley` | Main Hall (`0xB236→0xB3A5`) | 1110f | 0f | 896f | **+214f** (+3.6s) | — | `play_prkd_main_hall_east` |
| 38 | R162 | W5 | `s07_draygon` | The Precious Room (`0xD78F→0xDA60`) | 669f | -354f | 455f | **+214f** (+3.6s) | `848f` (r209) | `play_precious_room_keep_super` |
| 39 | R172 | W6 | `s08_g4` | Mt. Everest (`0xD0B9→0xD104`) | 684f | -397f | 472f | **+212f** (+3.5s) | — | `play_prkd_everest_to_red_fish` |
| 40 | R179 | W6 | `s08_g4` | Parlor and Alcatraz (`0x92FD→0x990D`) | 680f | 0f | 472f | **+208f** (+3.5s) | `716f` (r308) | `play_prkd_parlor_to_terminator` |

Top 40 rooms account for **`+18,171f` (`+5:02.85`, 74.3% of the remaining gap to WR #2)**.

## 3. KPDR V11 / TAS Upgrades Ported in PRKD v5 vs Remaining Port Candidates

| PRKD Row(s) | Room(s) | PRKD v4 | PRKD v5 | Realized Δ | V11 / TAS | Status / Notes |
|---|---|---:|---:|---:|---:|---|
| R0–33 | Opening (Ceres → Early Supers prefix) | 30,351f | 30,351f | 0f | 33,250f | **DONE in v5** — V11/TAS Climb Return, Parlor→Flyway, Bomb Torizo, Parlor Alcatraz |
| R37 | Dachora Room | 955f | 955f | 0f | 955f | **DONE in v5** — `brinstar.dachora_to_big_pink_fast` (+20 HP) |
| R38 | Big Pink (Missile + Charge Beam) | 2,177f | 2,056f | **-121f** (-2.0s) | 1,770f | **DONE in v5** — `play_dachora_entry_missile_charge_fast` (0 dmg, `-2,208f`!) |
| R45 | Caterpillar → Red Brinstar Elevator | 1,223f | 1,223f | 0f | 1,221f | **DONE in v5** — `play_caterpillar_to_elevator_searched` (skips Cacatac farm via R40 Supers) |
| R58 | Wrecked Ship Attic | 1,281f | 1,391f | **+110f** (+1.8s) | 1,322f | **DONE in v5** — cascade from R40/R53 Supers (`-555f`) |
| R62 | Bowling Alley → Gravity | 2,561f | 2,561f | 0f | 2,597f | **DONE in v5** — `+52f` off WR #2 (`-248f` vs v4) |
| R72 | Below Spazer → Spazer | 818f | 818f | 0f | 863f | **DONE in v5** — reactive `play_prkd_below_spazer_to_spazer` (`-428f`) |
| R83 | Business Center → Ice Gate | 606f | 549f | **-57f** (-0.9s) | 403f | **DONE in v5** — cascade skips Zeela farm (**3f faster than WR #2!**) |
| R136 | Business Center → Warehouse | 981f | 891f | **-90f** (-1.5s) | 813f | **DONE in v5** — `norfair.business_super_to_warehouse_search` (`-73f`) |
| R142 | Kraid Room → Varia | 1,854f | 1,451f | **-403f** (-6.7s) | 1,796f | **DONE in v5** — 4-Super quick-kill (`1,807f`, `-1,323f` vs v4!) |
| R145–147 | Kraid Return TAS (Eye→Baby→Kihunter) | 1,087f | 1,094f | **+7f** (+0.1s) | 1,164f | **DONE in v5** — all 3 TAS skills (`1,108f`, `-1,896f` vs v4, 15f off WR #2!) |
| R154–173 | Maridia + Botwoon + Draygon + Red Fish | 19,172f | 17,040f | **-2,132f** (-35.5s) | — | **DONE in v5** — low-HP Everest, Botwoon `-206f`, Draygon `-152f`, Everest Return `-219f`, Red Fish `-246f` |
| R53 | Phantoon's Room | 5,758f | 3,744f | **-2,014f** (-33.6s) | 5,311f | **NEXT (v5.1)** — faster 2-round / fast-pattern Phantoon (`+5,049f` vs WR #2) |
| R94 | Rising Tide → Bubble Mountain | 770f | 797f | **+27f** (+0.5s) | 963f | **NEXT (v5.1)** — adapt Bubble climb with Gravity+HJ (no-HJ skill & 4010M TAS mismatched) |
| R149 | Warehouse Entrance → Boyon Gate | 528f | 528f | 0f | 330f | **NEXT (v5.1)** — no-SJ beam/TAS climb (`warehouse_return` needs SJ) |
| R196–202 | Tourian Escape 1–4 + Climb + Parlor + Ship | 5,015f | 4,595f | **-420f** (-7.0s) | 4,295f | **NEXT (v5.1)** — hybrid no-SJ `DEA7`/`DEDE` TAS run + wall-jump shafts (`~1,270f` left) |

## 4. Complete 202-Room Comparison (PRKD v4 vs PRKD v5 vs WR #2 `dbDYK6db_uo` vs Best V11/TAS)

| Row | Window | Seg | Room (`from→to`) | PRKD v4 | PRKD v5 | Δ v5−v4 | WR #2 (e2e) | WR #2 RTA | TAS (Sniq any%) | Gap vs WR #2 | V11 / TAS | PRKD v5 Skill | Notes |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | W0 | `s01_bombs` | Ceres Elevator Room (`0xDF45→0xDF8D`) | 412f | 412f | 0f | 449f | 289f | 324f | -37f | 412f (r2) | `play_ceres_elevator_out` |  |
| 2 | W0 | `s01_bombs` | Falling Tile Room (`0xDF8D→0xDFD7`) | 285f | 285f | 0f | 304f | 139f | 282f | -19f | — | `play_ceres_falling_out` | bundled in V11 r3 (3,709f for R2-R8) |
| 3 | W0 | `s01_bombs` | Magnet Stairs Room (`0xDFD7→0xE021`) | 358f | 358f | 0f | 365f | 206f | 344f | -7f | — | `play_ceres_magnet_out` | bundled in V11 r3 |
| 4 | W0 | `s01_bombs` | Dead Scientist Room (`0xE021→0xE06B`) | 267f | 267f | 0f | 276f | 116f | 265f | -9f | — | `play_ceres_scientist_out` | bundled in V11 r3 |
| 5 | W0 | `s01_bombs` | 58 Escape (`0xE06B→0xE0B5`) | 325f | 325f | 0f | 338f | 109f | 256f | -13f | — | `play_ceres_flat_out` | bundled in V11 r3 |
| 6 | W0 | `s01_bombs` | Ceres Ridley's Room (`0xE0B5→0xE06B`) | 1784f | 1784f | 0f | 1771f | 1613f | 1842f | +13f | — | `play_ceres_ridley` | bundled in V11 r3 |
| 7 | W0 | `s01_bombs` | 58 Escape (`0xE06B→0xE021`) | 262f | 262f | 0f | 268f | 105f | 258f | -6f | — | `play_ceres_flat_return` | bundled in V11 r3 |
| 8 | W0 | `s01_bombs` | Dead Scientist Room (`0xE021→0xDFD7`) | 268f | 268f | 0f | 278f | 112f | 264f | -10f | — | `play_ceres_scientist_return` | bundled in V11 r3 |
| 9 | W0 | `s01_bombs` | Magnet Stairs Room (`0xDFD7→0xDF8D`) | 345f | 345f | 0f | 387f | 212f | 332f | -42f | 467f (r10) | `play_ceres_magnet_return` |  |
| 10 | W0 | `s01_bombs` | Falling Tile Room (`0xDF8D→0xDF45`) | 307f | 307f | 0f | 274f | 144f | 276f | +33f | 337f (r11) | `play_ceres_falling_return` |  |
| 11 | W0 | `s01_bombs` | Ceres Elevator Room (`0xDF45→0x91F8`) | 2376f | 2376f | 0f | 2399f | 279f | 2247f | -23f | 2586f (r12) | `play_ceres_elevator_return` |  |
| 12 | W1 | `s01_bombs` | Landing Site (`0x91F8→0x92FD`) | 1069f | 1069f | 0f | 1089f | 917f | 1130f | -20f | 1069f (r13) | `recordings/speed_benchmarks/prkd_v4/legs/r012_landing.npz` |  |
| 13 | W1 | `s01_bombs` | Parlor and Alcatraz (`0x92FD→0x96BA`) | 666f | 666f | 0f | 638f | 474f | 605f | +28f | 868f (r14) | `recordings/speed_benchmarks/prkd_v4/legs/r013_parlor.npz` |  |
| 14 | W1 | `s01_bombs` | Climb (`0x96BA→0x975C`) | 413f | 413f | 0f | 393f | 230f | 389f | +20f | 449f (r15) | `recordings/speed_benchmarks/prkd_v4/legs/r014_climb.npz` |  |
| 15 | W1 | `s01_bombs` | Pit Room (`0x975C→0x97B5`) | 438f | 438f | 0f | 545f | 345f | 388f | -107f | 474f (r16) | `recordings/speed_benchmarks/prkd_v4/legs/r015_pit.npz` |  |
| 16 | W1 | `s01_bombs` | Blue Brinstar Elevator Room (`0x97B5→0x9E9F`) | 288f | 288f | 0f | 243f | 77f | 277f | +45f | 287f (r17) | `play_prkd_elevator_to_morph` |  |
| 17 | W1 | `s01_bombs` | Morph Ball Room (`0x9E9F→0x9F11`) | 1478f | 1478f | 0f | 1478f | 1319f | 1409f | 0f | 1657f (r18) | `play_prkd_morph_pickup` |  |
| 18 | W1 | `s01_bombs` | Construction Zone (`0x9F11→0xA107`) | 380f | 380f | 0f | 388f | 239f | 294f | -8f | 360f (r20) | `play_prkd_cz_to_first_missile` |  |
| 19 | W1 | `s01_bombs` | First Missile Room (`0xA107→0x9F11`) | 671f | 671f | 0f | 645f | 485f | 624f | +26f | 657f (r21) | `play_prkd_first_missile` |  |
| 20 | W1 | `s01_bombs` | Construction Zone (`0x9F11→0x9E9F`) | 375f | 375f | 0f | 343f | 166f | 289f | +32f | 746f (r22..24) | `play_prkd_cz_return` |  |
| 21 | W1 | `s01_bombs` | Morph Ball Room (`0x9E9F→0x97B5`) | 772f | 772f | 0f | 755f | 611f | 762f | +17f | 800f (r25) | `play_prkd_morph_return` |  |
| 22 | W1 | `s01_bombs` | Blue Brinstar Elevator Room (`0x97B5→0x975C`) | 367f | 367f | 0f | 366f | 151f | 294f | +1f | — | `play_prkd_elevator_to_pit` | bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f) |
| 23 | W1 | `s01_bombs` | Pit Room (`0x975C→0x96BA`) | 553f | 553f | 0f | 499f | 316f | 435f | +54f | — | `crateria.pit_return_tas` | bundled in V11 r26..28 (1,686f vs 3,281f = -1,595f) |
| 24 | W1 | `s01_bombs` | Climb (`0x96BA→0x92FD`) | 769f | 769f | 0f | 980f | 811f | 766f | -211f | 1686f (r26..28) | `crateria.climb_return_tas` | V11 TAS climb return r26..28 (1,686f for R22-R24 vs 3,281f) |
| 25 | W1 | `s01_bombs` | Parlor and Alcatraz (`0x92FD→0x9879`) | 705f | 705f | 0f | 792f | 634f | 708f | -87f | 1041f (r29) | `crateria.parlor_climb_to_flyway_tas` | V11 parlor_climb_to_flyway |
| 26 | W1 | `s01_bombs` | Flyway (`0x9879→0x9804`) | 437f | 437f | 0f | 413f | 198f | 338f | +24f | 505f (r30) | `crateria.flyway_to_bomb_torizo_fast` |  |
| 27 | W1 | `s01_bombs` | Bomb Torizo Room (`0x9804→0x9879`) | 2279f | 2279f | 0f | 2129f | 1916f | 723f | +150f | 2946f (r31+32) | `crateria.bomb_torizo_room` |  |
| 28 | W2 | `s02_alpha_pb` | Flyway (`0x9879→0x92FD`) | 350f | 350f | 0f | 358f | 175f | 375f | -8f | 362f (r33) | `crateria.flyway_to_parlor_fast` |  |
| 29 | W2 | `s02_alpha_pb` | Parlor and Alcatraz (`0x92FD→0x990D`) | 632f | 632f | 0f | 643f | 474f | 583f | -11f | 692f (r34) | `crateria.parlor_alcatraz_tas` | V11 parlor_alcatraz_beam |
| 30 | W2 | `s02_alpha_pb` | Terminator Room (`0x990D→0x99BD`) | 888f | 888f | 0f | 915f | 728f | 838f | -27f | 1060f (r35) | `play_prkd_terminator_tas` |  |
| 31 | W2 | `s02_alpha_pb` | Green Pirates Shaft (`0x99BD→0x9969`) | 542f | 542f | 0f | 591f | 430f | 520f | -49f | — | `play_prkd_green_pirates_tas` | bundled in V11 r36..38 (1,538f vs 1,538f) |
| 32 | W2 | `s02_alpha_pb` | Lower Mushrooms (`0x9969→0x9938`) | 385f | 385f | 0f | 450f | 250f | 389f | -65f | — | `play_prkd_lower_mushrooms_tas` | bundled in V11 r36..38 |
| 33 | W2 | `s02_alpha_pb` | Green Brinstar Elevator Room (`0x9938→0x9AD9`) | 363f | 363f | 0f | 331f | 76f | 277f | +32f | 1538f (r36..38) | `play_prkd_green_elevator_tas` | V11 r36..38 (1,538f for R31-R33) |
| 34 | W2 | `s02_alpha_pb` | Green Brinstar Main Shaft (`0x9AD9→0x9BC8`) | 897f | 897f | 0f | 873f | 673f | 978f | +24f | — | `play_main_shaft_to_early_supers` | V11 r39 bundles Early Supers + Bridge Missile |
| 35 | W2 | `s02_alpha_pb` | Early Supers Room (`0x9BC8→0x9AD9`) | 1574f | 1574f | 0f | 1110f | 909f | 879f | **+464f** | — | `play_supers_only_to_main_shaft` | V11 takes Bridge Missile |
| 36 | W2 | `s02_alpha_pb` | Green Brinstar Main Shaft (`0x9AD9→0x9CB3`) | 501f | 501f | 0f | 408f | 178f | 1591f | +93f | — | `play_main_shaft_to_dachora_with_super` | V11 r39 bundles Main Shaft -> Dachora |
| 37 | W2 | `s02_alpha_pb` | Dachora Room (`0x9CB3→0x9D19`) | 955f | 955f | 0f | 937f | 739f | 670f | +18f | 955f (r40) | `brinstar.dachora_to_big_pink_fast` |  |
| 38 | W2 | `s02_alpha_pb` | Big Pink (`0x9D19→0x9E52`) | 2177f | 2056f | **-121f** | 1963f | 1771f | 1375f | +93f | 1770f (r41..47) | `play_dachora_entry_missile_charge_v5` | V11 charge_fast (1,770f; skips Big Pink Missile, PRKD needs +Missile) |
| 39 | W2 | `s02_alpha_pb` | Green Hill Zone (`0x9E52→0x9FBA`) | 1012f | 950f | -62f | 781f | 615f | 674f | +169f | — | `play_ghz_to_noob_v5` |  |
| 40 | W2 | `s02_alpha_pb` | Noob Bridge (`0x9FBA→0xA253`) | 805f | 806f | +1f | 600f | 378f | 502f | +206f | — | `play_noob_drops_search` |  |
| 41 | W2 | `s02_alpha_pb` | Red Tower (`0xA253→0xA2F7`) | 617f | 617f | 0f | 607f | 430f | — | +10f | — | `play_prkd_red_ascent` | PRKD climbs Red Tower with no HJ/Speed (V11 r127 has HJ/Speed) |
| 42 | W2 | `s02_alpha_pb` | Hellway (`0xA2F7→0xA322`) | 420f | 420f | 0f | 403f | 228f | — | +17f | 396f (r128) | `play_hellway_east` | V11 r128 uses Speed Booster (PRKD has no Speed yet) |
| 43 | W2 | `s02_alpha_pb` | Caterpillar Room (`0xA322→0xA3AE`) | 445f | 445f | 0f | 346f | 177f | — | +99f | 496f (r129) | `play_caterpillar_descent` | V11 moonfall |
| 44 | W2 | `s02_alpha_pb` | Alpha Power Bomb Room (`0xA3AE→0xA322`) | 980f | 980f | 0f | 825f | 641f | — | +155f | 964f (r130+131) | `play_alpha_pb_collect_and_return` | V11 alpha_pb collect+return |
| 45 | W2 | `s03_gravity` | Caterpillar Room (`0xA322→0x962A`) | 1223f | 1223f | 0f | 1120f | 968f | — | +103f | 1045f (r132) | `play_caterpillar_to_elevator_searched` | V11 r132 has no Cacatac Super farm |
| 46 | W2 | `s03_gravity` | Red Brinstar Elevator Room (`0x962A→0x948C`) | 390f | 390f | 0f | 441f | 283f | — | -51f | 391f (r133) | `play_elevator_to_kihunter_bombed` |  |
| 47 | W2 | `s03_gravity` | Crateria Kihunter Room (`0x948C→0x95FF`) | 638f | 638f | 0f | 600f | 444f | — | +38f | — | `play_prkd_kihunter_to_moat` | V11 r134..136 shinesparks across Moat/Ocean (PRKD has no Speed yet) |
| 48 | W2 | `s03_gravity` | The Moat (`0x95FF→0x93FE`) | 847f | 847f | 0f | 835f | 572f | — | +12f | — | `play_prkd_moat_to_west_ocean` | PRKD CWJ Moat Missile (no Speed) |
| 49 | W2 | `s03_gravity` | West Ocean (`0x93FE→0xCA08`) | 833f | 834f | +1f | 796f | 583f | — | +38f | — | `play_west_ocean_floor_run` | PRKD West Ocean floor run (no Speed) |
| 50 | W2 | `s03_gravity` | Wrecked Ship Entrance (`0xCA08→0xCAF6`) | 407f | 407f | 0f | 362f | 179f | — | +45f | 397f (r137) | `play_ws_entrance_to_main` |  |
| 51 | W2 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCC6F`) | 1209f | 1208f | -1f | 805f | 646f | 534f | **+403f** | 1205f (r138) | `play_ws_main_to_basement` |  |
| 52 | W2 | `s03_gravity` | Basement (`0xCC6F→0xCD13`) | 1024f | 868f | **-156f** | 554f | 347f | 462f | **+314f** | 1024f (r139) | `play_ws_basement_fast_entry` |  |
| 53 | W2 | `s03_gravity` | Phantoon's Room (`0xCD13→0xCC6F`) | 5758f | 3744f | **-2014f** | 3852f | 3641f | 2219f | -108f | 5311f (r140) | `wrecked_ship.phantoon_search` |  |
| 54 | W3 | `s03_gravity` | Basement (`0xCC6F→0xCAF6`) | 597f | 591f | -6f | 497f | 309f | 491f | +94f | 601f (r141) | `play_basement_to_main` |  |
| 55 | W3 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCDA8`) | 558f | 567f | +9f | 425f | 260f | — | +142f | — | `play_prkd_main_to_west_super` |  |
| 56 | W3 | `s03_gravity` | Wrecked Ship West Super Room (`0xCDA8→0xCAF6`) | 790f | 791f | +1f | 710f | 519f | — | +81f | — | `play_prkd_west_super` |  |
| 57 | W3 | `s03_gravity` | Wrecked Ship Main Shaft (`0xCAF6→0xCA52`) | 1258f | 1258f | 0f | 918f | 762f | — | **+340f** | 1462f (r142) | `play_prkd_west_super_to_attic` |  |
| 58 | W3 | `s03_gravity` | Attic (`0xCA52→0x93FE`) | 1281f | 1391f | +110f | 929f | 628f | — | **+462f** | 1862f (r143) | `play_prkd_attic_to_ocean` |  |
| 59 | W3 | `s03_gravity` | West Ocean (`0x93FE→0x9461`) | 1215f | 1215f | 0f | 944f | 767f | — | +271f | 992f (r144) | `play_ocean_to_pancakes` |  |
| 60 | W3 | `s03_gravity` | Pancakes and Wavers Room (`0x9461→0x968F`) | 384f | 373f | -11f | 301f | 141f | — | +72f | 366f (r145) | `play_pancakes_to_geemer` |  |
| 61 | W3 | `s03_gravity` | Homing Geemer Room (`0x968F→0xC98E`) | 294f | 294f | 0f | 276f | 42f | — | +18f | 283f (r146) | `play_geemer_to_bowling` |  |
| 62 | W3 | `s03_gravity` | Bowling Alley (`0xC98E→0xCE40`) | 2561f | 2561f | 0f | 2486f | 2335f | — | +75f | 2597f (r147) | `play_prkd_bowling_to_gravity` |  |
| 63 | W3 | `s03_gravity` | Gravity Suit Room (`0xCE40→0x93FE`) | 954f | 954f | 0f | 909f | 638f | — | +45f | 949f (r148+149) | `play_prkd_gravity_to_ocean` |  |
| 64 | W3 | `s04_wave` | West Ocean (`0x93FE→0x95FF`) | 615f | 615f | 0f | 574f | 414f | 534f | +41f | 580f (r150) | `play_west_ocean_to_moat` |  |
| 65 | W3 | `s04_wave` | The Moat (`0x95FF→0x948C`) | 382f | 382f | 0f | 337f | 163f | 246f | +45f | 425f (r151) | `play_moat_to_kihunter` |  |
| 66 | W3 | `s04_wave` | Crateria Kihunter Room (`0x948C→0x962A`) | 753f | 753f | 0f | 509f | 318f | — | +244f | 632f (r152) | `play_prkd_kihunter_to_elevator` |  |
| 67 | W3 | `s04_wave` | Red Brinstar Elevator Room (`0x962A→0xA322`) | 392f | 392f | 0f | 323f | 92f | — | +69f | 381f (r153) | `play_elevator_to_caterpillar` |  |
| 68 | W3 | `s04_wave` | Caterpillar Room (`0xA322→0xA2F7`) | 936f | 938f | +2f | 823f | 667f | — | +115f | 925f (r154) | `play_caterpillar_to_hellway` |  |
| 69 | W3 | `s04_wave` | Hellway (`0xA2F7→0xA253`) | 412f | 423f | +11f | 352f | 177f | — | +71f | 558f (r155) | `play_hellway_west` |  |
| 70 | W3 | `s04_wave` | Red Tower (`0xA253→0xA3DD`) | 1164f | 1164f | 0f | 763f | 605f | 504f | **+401f** | 1714f (r156..160) | `play_prkd_red_tower_to_skree` |  |
| 71 | W3 | `s04_wave` | Skree Boost Room (`0xA3DD→0xA408`) | 360f | 360f | 0f | 319f | 152f | 289f | +41f | 496f (r161) | `play_prkd_skree_to_below_spazer` |  |
| 72 | W3 | `s04_wave` | Below Spazer (`0xA408→0xA447`) | 818f | 818f | 0f | 501f | 350f | — | **+317f** | — | `play_prkd_below_spazer_to_spazer` |  |
| 73 | W3 | `s04_wave` | Spazer Room (`0xA447→0xA408`) | 705f | 675f | -30f | 683f | 520f | — | -8f | — | `play_prkd_spazer_collect_return` |  |
| 74 | W3 | `s04_wave` | Below Spazer (`0xA408→0xCF54`) | 614f | 639f | +25f | 582f | 423f | 322f | +57f | 407f (r162) | `play_spazer_top_to_west_fast` | V11 enters from lower west floor (skipped Spazer); PRKD drops from Spazer |
| 75 | W3 | `s04_wave` | West Maridia Tube Tunnel (`0xCF54→0xCEFB`) | 274f | 274f | 0f | 215f | 47f | 199f | +59f | 213f (r163) | `play_west_to_glass` |  |
| 76 | W3 | `s04_wave` | Maridia Tube (`0xCEFB→0xCF80`) | 491f | 519f | +28f | 412f | 241f | 202f | +107f | — | `play_prkd_tube_break_east` |  |
| 77 | W3 | `s04_wave` | Boyon Gate Hall (`0xCF80→0xA6A1`) | 263f | 264f | +1f | 247f | 41f | 210f | +17f | 881f (r235) | `play_east_to_warehouse` |  |
| 78 | W3 | `s04_wave` | Warehouse Entrance (`0xA6A1→0xA7DE`) | 382f | 382f | 0f | 280f | 77f | 425f | +102f | 383f (r236) | `play_warehouse_down_to_business` |  |
| 79 | W3 | `s04_wave` | Business Center (`0xA7DE→0xAA41`) | 1011f | 1011f | 0f | 891f | 695f | 207f | +120f | — | `play_business_to_hj_shaft_fast` | V11 r84 bundles Business->HJ->Cathedral (4,446f) |
| 80 | W3 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA9E5`) | 695f | 695f | 0f | 886f | 706f | 1154f | -191f | — | `play_hj_shaft_to_hj_room_fast` | bundled in V11 r84 |
| 81 | W3 | `s04_wave` | Hi Jump Boots Room (`0xA9E5→0xAA41`) | 897f | 897f | 0f | 753f | 577f | 739f | +144f | — | `play_prkd_hj_room_to_shaft` | bundled in V11 r84 |
| 82 | W3 | `s04_wave` | Hi Jump Energy Tank Room (`0xAA41→0xA7DE`) | 1490f | 1419f | -71f | 488f | 321f | 418f | **+931f** | — | `play_hj_shaft_to_business_fast` | bundled in V11 r84 |
| 83 | W3 | `s04_wave` | Business Center (`0xA7DE→0xA815`) | 606f | 549f | -57f | 406f | 202f | 304f | +143f | 458f (r111) | `play_prkd_business_to_ice_gate` |  |
| 84 | W3 | `s04_wave` | Ice Beam Gate Room (`0xA815→0xA75D`) | 440f | 440f | 0f | 375f | 216f | 301f | +65f | 395f (r112) | `play_prkd_ice_gate_to_acid` |  |
| 85 | W3 | `s04_wave` | Ice Beam Trippers Room (`0xA75D→0xA8B9`) | 391f | 391f | 0f | 344f | 174f | 220f | +47f | 652f (r113) | `play_ice_acid_to_snake_fast` |  |
| 86 | W3 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA890`) | 821f | 821f | 0f | 360f | 198f | 344f | **+461f** | 848f (r114..115) | `play_ice_snake_to_ice_fast` | V11 r114..115 (848f for Snake+Ice pickup) |
| 87 | W3 | `s04_wave` | Ice Beam Room (`0xA890→0xA8B9`) | 219f | 219f | 0f | 666f | 497f | 641f | -447f | — | `play_ice_to_snake_fast` | bundled in V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f) |
| 88 | W3 | `s04_wave` | Ice Beam Snake Room (`0xA8B9→0xA75D`) | 411f | 411f | 0f | 387f | 229f | 349f | +24f | — | `play_ice_snake_to_acid_fast` | bundled in V11 r116..119 |
| 89 | W3 | `s04_wave` | Ice Beam Trippers Room (`0xA75D→0xA815`) | 495f | 446f | -49f | 336f | 150f | 287f | +110f | — | `play_ice_acid_to_gate_mockball` | bundled in V11 r116..119 |
| 90 | W3 | `s04_wave` | Ice Beam Gate Room (`0xA815→0xA7DE`) | 334f | 383f | +49f | 372f | 208f | 336f | +11f | 1419f (r116..119) | `play_ice_gate_run_to_business` | V11 r116..119 (1,419f for R87-R90 vs PRKD 1,459f) |
| 91 | W3 | `s04_wave` | Business Center (`0xA7DE→0xA7B3`) | 316f | 283f | -33f | 240f | 61f | 795f | +43f | 4446f (r84) | `play_business_ice_lip_to_cathedral_v5` |  |
| 92 | W3 | `s04_wave` | Cathedral Entrance (`0xA7B3→0xA788`) | 567f | 567f | 0f | 459f | 291f | 439f | +108f | 570f (r85) | `norfair.cathedral_entrance_fast` |  |
| 93 | W3 | `s04_wave` | Cathedral (`0xA788→0xAFA3`) | 613f | 597f | -16f | 528f | 325f | 451f | +69f | 674f (r86) | `norfair.cathedral_fast` |  |
| 94 | W3 | `s04_wave` | Rising Tide (`0xAFA3→0xACB3`) | 770f | 797f | +27f | 616f | 443f | 521f | +181f | 963f (r87) | `play_rising_tide_to_bubble` |  |
| 95 | W3 | `s04_wave` | Bubble Mountain (`0xACB3→0xB07A`) | 906f | 876f | -30f | 721f | 561f | 444f | +155f | 609f (r88..93) | `play_prkd_bubble_to_bat_cave` |  |
| 96 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACF0`) | 748f | 755f | +7f | 375f | 188f | 323f | **+380f** | 423f (r94..95) | `norfair.bat_cave_to_speed_fast` |  |
| 97 | W3 | `s04_wave` | Speed Booster Hall (`0xACF0→0xAD1B`) | 979f | 982f | +3f | 759f | 575f | 725f | +223f | 1716f (r96) | `norfair.speed_hall_to_speed_room` | V11 r96 (1,716f for Hall+Speed pickup vs PRKD R97+R98 = 2,095f) |
| 98 | W3 | `s04_wave` | Speed Booster Room (`0xAD1B→0xACF0`) | 755f | 757f | +2f | 726f | 514f | 681f | +31f | — | `play_prkd_speed_pickup_to_hall_fast` | bundled in V11 r96 (collect) + r97..98 (exit) |
| 99 | W3 | `s04_wave` | Speed Booster Hall (`0xACF0→0xB07A`) | 628f | 623f | -5f | 539f | 338f | 520f | +84f | 964f (r97..98) | `play_speed_hall_to_bat_cave` | V11 r97..98 (964f for Speed exit+Hall return) |
| 100 | W3 | `s04_wave` | Bat Cave (`0xB07A→0xACB3`) | 1361f | 831f | **-530f** | 547f | 382f | 344f | +284f | 2524f (r99) | `play_prkd_bat_cave_return_ridley_stock` |  |
| 101 | W3 | `s04_wave` | Bubble Mountain (`0xACB3→0xAD5E`) | 354f | 321f | -33f | 312f | 114f | 256f | +9f | 313f (r100) | `norfair.bubble_to_single_searched` |  |
| 102 | W3 | `s04_wave` | Single Chamber (`0xAD5E→0xADAD`) | 470f | 449f | -21f | 392f | 176f | 347f | +57f | 464f (r101) | `norfair.single_to_double_searched` |  |
| 103 | W3 | `s04_wave` | Double Chamber (`0xADAD→0xADDE`) | 934f | 802f | **-132f** | 931f | 761f | 897f | -129f | 1576f (r102..103) | `play_double_chamber_to_wave_skip_pack` | V11 r102..103 includes Wave pickup (1,576f vs PRKD R103+R104 = 1,488f) |
| 104 | W3 | `s04_wave` | Wave Beam Room (`0xADDE→0xADAD`) | 731f | 755f | +24f | 700f | 509f | 657f | +55f | 259f (r104) | `play_wave_pickup_to_double_chamber` | V11 r104 exit only (259f; pickup in r102..103) |
| 105 | W3 | `s05_ridley` | Double Chamber (`0xADAD→0xAD5E`) | 627f | 603f | -24f | 483f | 272f | 441f | +120f | 559f (r105) | `norfair.double_to_single_searched` |  |
| 106 | W3 | `s05_ridley` | Single Chamber (`0xAD5E→0xAE07`) | 394f | 404f | +10f | 374f | 174f | — | +30f | — | `play_single_chamber_to_spiky` |  |
| 107 | W3 | `s05_ridley` | Spiky Platforms Tunnel (`0xAE07→0xAE32`) | 547f | 546f | -1f | 654f | 484f | — | -108f | — | `play_spiky_platforms_to_volcano` |  |
| 108 | W3 | `s05_ridley` | Volcano Room (`0xAE32→0xAE74`) | 700f | 700f | 0f | 624f | 449f | — | +76f | — | `play_volcano_to_kronic` |  |
| 109 | W3 | `s05_ridley` | Kronic Boost Room (`0xAE74→0xAF14`) | 623f | 623f | 0f | 510f | 347f | — | +113f | 881f (r246) | `play_prkd_kronic_boost_high_bomb` |  |
| 110 | W3 | `s05_ridley` | Lava Dive Room (`0xAF14→0xAF3F`) | 1238f | 1238f | 0f | 629f | 412f | — | **+609f** | 960f (r247) | `play_prkd_lava_dive` |  |
| 111 | W3 | `s05_ridley` | Lower Norfair Elevator (`0xAF3F→0xB236`) | 430f | 430f | 0f | 305f | 79f | — | +125f | 418f (r248) | `norfair.ln_elevator_down` |  |
| 112 | W3 | `s05_ridley` | Main Hall (`0xB236→0xB3A5`) | 1110f | 1110f | 0f | 896f | 710f | — | +214f | — | `play_prkd_main_hall_east` |  |
| 113 | W3 | `s05_ridley` | Fast Pillars Setup Room (`0xB3A5→0xB457`) | 725f | 725f | 0f | 532f | 375f | — | +193f | 229f (r259) | `play_prkd_fast_pillars_setup` |  |
| 114 | W3 | `s05_ridley` | Pillar Room (`0xB457→0xB4AD`) | 410f | 411f | +1f | 406f | 214f | — | +5f | 885f (r260) | `play_prkd_pillar_room` |  |
| 115 | W3 | `s05_ridley` | The Worst Room In The Game (`0xB4AD→0xB4E5`) | 1060f | 1036f | -24f | 888f | 647f | — | +148f | 850f (r261) | `play_prkd_worst_room` |  |
| 116 | W3 | `s05_ridley` | Amphitheatre (`0xB4E5→0xB585`) | 1225f | 1109f | **-116f** | 921f | 727f | — | +188f | 1224f (r262) | `play_prkd_amphitheatre` |  |
| 117 | W3 | `s05_ridley` | Red Kihunter Shaft (`0xB585→0xB5D5`) | 1638f | 1468f | **-170f** | 1141f | 955f | 943f | **+327f** | 1620f (r263..265) | `play_prkd_red_kihunter` |  |
| 118 | W3 | `s05_ridley` | Wasteland (`0xB5D5→0xB62B`) | 1376f | 1496f | +120f | 1038f | 867f | 1356f | **+458f** | 1787f (r266) | `play_prkd_wasteland` |  |
| 119 | W3 | `s05_ridley` | Metal Pirates Room (`0xB62B→0xB482`) | 913f | 919f | +6f | 915f | 753f | 570f | +4f | 1013f (r267..268) | `play_metal_pirates_echo_room` |  |
| 120 | W3 | `s05_ridley` | Plowerhouse Room (`0xB482→0xB37A`) | 498f | 498f | 0f | 322f | 153f | 289f | +176f | 487f (r269) | `play_prkd_plowerhouse` |  |
| 121 | W3 | `s05_ridley` | Lower Norfair Farming Room (`0xB37A→0xB32E`) | 787f | 751f | -36f | 802f | 494f | 495f | -51f | 974f (r270) | `play_prkd_farming_to_ridley` |  |
| 122 | W3 | `s06_kraid_varia` | Ridley's Room (`0xB32E→0xB37A`) | 5143f | 5483f | +340f | 3864f | 3647f | 2674f | **+1619f** | 407f (r274) | `play_ridley_steer` |  |
| 123 | W4 | `s06_kraid_varia` | Lower Norfair Farming Room (`0xB37A→0xB482`) | 601f | 531f | -70f | 575f | 412f | 508f | -44f | 708f (r275) | `play_prkd_ln_farming_return` |  |
| 124 | W4 | `s06_kraid_varia` | Plowerhouse Room (`0xB482→0xB62B`) | 479f | 564f | +85f | 370f | 200f | 392f | +194f | 707f (r276) | `play_prkd_plowerhouse_return` |  |
| 125 | W4 | `s06_kraid_varia` | Metal Pirates Room (`0xB62B→0xB5D5`) | 361f | 366f | +5f | 335f | 138f | 299f | +31f | 477f (r277) | `play_prkd_metal_pirates_return` |  |
| 126 | W4 | `s06_kraid_varia` | Wasteland (`0xB5D5→0xB585`) | 1535f | 1469f | -66f | 980f | 813f | 727f | **+489f** | 1602f (r278) | `play_prkd_wasteland_return` |  |
| 127 | W4 | `s06_kraid_varia` | Red Kihunter Shaft (`0xB585→0xB6EE`) | 1723f | 1723f | 0f | 1084f | 906f | 678f | **+639f** | 1803f (r279) | `play_prkd_red_kihunter_return` |  |
| 128 | W4 | `s06_kraid_varia` | Lower Norfair Fireflea Room (`0xB6EE→0xB510`) | 725f | 725f | 0f | 554f | 390f | 359f | +171f | 1067f (r280) | `play_prkd_fireflea_return` |  |
| 129 | W4 | `s06_kraid_varia` | Lower Norfair Spring Ball Maze (`0xB510→0xB656`) | 450f | 450f | 0f | 379f | 183f | 469f | +71f | 678f (r281) | `play_prkd_spring_ball_maze_return` |  |
| 130 | W4 | `s06_kraid_varia` | Three Musketeers' Room (`0xB656→0xAD5E`) | 1142f | 1338f | +196f | 958f | 729f | 763f | **+380f** | 1283f (r282) | `play_prkd_three_musketeers_return` |  |
| 131 | W4 | `s06_kraid_varia` | Single Chamber (`0xAD5E→0xACB3`) | 1425f | 1386f | -39f | 869f | 679f | 857f | **+517f** | 1362f (r283) | `play_prkd_single_chamber_return` | V11 r283 LN escape return (has SJ) |
| 132 | W4 | `s06_kraid_varia` | Bubble Mountain (`0xACB3→0xAF72`) | 935f | 922f | -13f | 624f | 458f | 585f | +298f | 1052f (r107) | `play_prkd_bubble_direct_to_farm` |  |
| 133 | W4 | `s06_kraid_varia` | Upper Norfair Farming Room (`0xAF72→0xB106`) | 314f | 314f | 0f | 271f | 99f | 259f | +43f | 306f (r287) | `play_un_farm_to_frog_speedway` |  |
| 134 | W4 | `s06_kraid_varia` | Frog Speedway (`0xB106→0xB167`) | 419f | 377f | -42f | 372f | 216f | 367f | +5f | 419f (r288) | `play_frog_speedway_tas` |  |
| 135 | W4 | `s06_kraid_varia` | Frog Savestation (`0xB167→0xA7DE`) | 281f | 198f | -83f | 214f | 43f | 209f | -16f | 281f (r289) | `play_frog_save_tas` |  |
| 136 | W4 | `s06_kraid_varia` | Business Center (`0xA7DE→0xA6A1`) | 981f | 891f | -90f | 901f | 697f | 668f | -10f | 813f (r120) | `play_business_frog_to_warehouse_climb` | V11 r120 business_super_to_warehouse_search (no SJ!) |
| 137 | W4 | `s06_kraid_varia` | Warehouse Entrance (`0xA6A1→0xA471`) | 775f | 775f | 0f | 545f | 380f | 327f | +230f | 798f (r61..68) | `play_prkd_warehouse_to_zeela` |  |
| 138 | W4 | `s06_kraid_varia` | Warehouse Zeela Room (`0xA471→0xA4DA`) | 815f | 815f | 0f | 455f | 295f | 440f | **+360f** | 1109f (r69) | `play_prkd_zeela_to_kihunter` |  |
| 139 | W4 | `s06_kraid_varia` | Warehouse Kihunter Room (`0xA4DA→0xA521`) | 623f | 410f | **-213f** | 423f | 209f | 330f | -13f | 723f (r70) | `play_prkd_kihunter_to_baby_kraid` |  |
| 140 | W4 | `s06_kraid_varia` | Baby Kraid Room (`0xA521→0xA56B`) | 440f | 441f | +1f | 372f | 213f | 541f | +69f | 1709f (r71) | `play_prkd_baby_kraid_to_eye` |  |
| 141 | W4 | `s06_kraid_varia` | Kraid Eye Door Room (`0xA56B→0xA59F`) | 481f | 454f | -27f | 336f | 175f | 362f | +118f | 450f (r72) | `play_eye_to_kraid_searched` |  |
| 142 | W4 | `s06_kraid_varia` | Kraid Room (`0xA59F→0xA6E2`) | 1854f | 1451f | **-403f** | 1395f | 1237f | 1264f | +56f | 1796f (r73) | `play_prkd_kraid_to_varia` | V11 kraid.adaptive_kill (needs Supers for quick-kill) |
| 143 | W5 | `s06_kraid_varia` | Varia Suit Room (`0xA6E2→0xA59F`) | 824f | 837f | +13f | 822f | 656f | 804f | +15f | 829f (r74+75) | `play_prkd_varia_collect_and_return` | V11 varia_collect + varia_to_kraid |
| 144 | W5 | `s07_draygon` | Kraid Room (`0xA59F→0xA56B`) | 293f | 288f | -5f | 289f | 125f | 286f | -1f | 304f (r76) | `kraid.kraid_to_eye_searched` |  |
| 145 | W5 | `s07_draygon` | Kraid Eye Door Room (`0xA56B→0xA521`) | 334f | 339f | +5f | 315f | 146f | 289f | +24f | 340f (r77) | `kraid.eye_to_baby_tas` | V11 TAS follow: kraid.eye_to_baby_tas |
| 146 | W5 | `s07_draygon` | Baby Kraid Room (`0xA521→0xA4DA`) | 442f | 444f | +2f | 438f | 217f | 451f | +6f | 509f (r78) | `kraid.baby_kraid_return_tas` | V11 TAS follow: kraid.baby_kraid_return_tas |
| 147 | W5 | `s07_draygon` | Warehouse Kihunter Room (`0xA4DA→0xA471`) | 311f | 311f | 0f | 340f | 185f | 381f | -29f | 315f (r79) | `kraid.kihunter_return_tas` | V11 TAS follow: kraid.kihunter_return_tas |
| 148 | W5 | `s07_draygon` | Warehouse Zeela Room (`0xA471→0xA6A1`) | 625f | 625f | 0f | 434f | 281f | 383f | +191f | 606f (r82) | `play_prkd_zeela_return` |  |
| 149 | W5 | `s07_draygon` | Warehouse Entrance (`0xA6A1→0xCF80`) | 528f | 528f | 0f | 350f | 181f | 354f | +178f | 330f (r291) | `play_prkd_warehouse_east_to_boyon` | V11 red_tower.warehouse_return |
| 150 | W5 | `s07_draygon` | Boyon Gate Hall (`0xCF80→0xCEFB`) | 246f | 246f | 0f | 209f | 42f | — | +37f | 208f (r292) | `red_tower.boyon_return` |  |
| 151 | W5 | `s07_draygon` | Maridia Tube (`0xCEFB→0xCFC9`) | 562f | 562f | 0f | 334f | 91f | — | +228f | 864f (r164..199) | `play_prkd_broken_tube_to_main_street` | V11 tube_direct breaks glass too; PRKD glass already broken |
| 152 | W5 | `s07_draygon` | Main Street (`0xCFC9→0xD017`) | 408f | 408f | 0f | 361f | 163f | — | +47f | — | `play_prkd_main_street_to_fish_tank` |  |
| 153 | W5 | `s07_draygon` | Fish Tank (`0xD017→0xD0B9`) | 719f | 719f | 0f | 326f | 137f | — | **+393f** | — | `play_prkd_fish_tank_to_everest` |  |
| 154 | W5 | `s07_draygon` | Mt. Everest (`0xD0B9→0xD1A3`) | 996f | 996f | 0f | 455f | 288f | — | **+541f** | 1243f (r201) | `play_prkd_everest_from_fish_tank` |  |
| 155 | W5 | `s07_draygon` | Crab Shaft (`0xD1A3→0xD5A7`) | 553f | 553f | 0f | 367f | 182f | — | +186f | 699f (r202) | `play_prkd_crab_shaft` |  |
| 156 | W5 | `s07_draygon` | Aqueduct (`0xD5A7→0xD617`) | 938f | 938f | 0f | 576f | 427f | — | **+362f** | 905f (r203) | `play_prkd_aqueduct_walljump` |  |
| 157 | W5 | `s07_draygon` | Botwoon Hallway (`0xD617→0xD95E`) | 712f | 711f | -1f | 562f | 352f | — | +149f | 713f (r204) | `play_botwoon_hallway_direct` |  |
| 158 | W5 | `s07_draygon` | Botwoon's Room (`0xD95E→0xD7E4`) | 2524f | 1581f | **-943f** | 1080f | 856f | — | **+501f** | 3090f (r205) | `play_botwoon_stocked` |  |
| 159 | W5 | `s07_draygon` | Botwoon Energy Tank Room (`0xD7E4→0xD913`) | 1227f | 1226f | -1f | 1155f | 953f | — | +71f | — | `play_botwoon_etank_to_halfie` | bundled in V11 r206..208 (2,184f vs PRKD R159-R161 = 2,136f) |
| 160 | W5 | `s07_draygon` | Halfie Climb Room (`0xD913→0xD72A`) | 361f | 350f | -11f | 343f | 164f | 318f | +7f | — | `play_halfie_charge_to_colosseum` | bundled in V11 r206..208 |
| 161 | W5 | `s07_draygon` | Colosseum (`0xD72A→0xD78F`) | 639f | 639f | 0f | 519f | 350f | 934f | +120f | 2184f (r206..208) | `play_colosseum_spark_to_precious` | V11 r206..208 (2,184f for R159-R161 vs PRKD 2,136f) |
| 162 | W5 | `s07_draygon` | The Precious Room (`0xD78F→0xDA60`) | 1023f | 669f | **-354f** | 455f | 225f | 397f | +214f | 848f (r209) | `play_precious_room_keep_super` |  |
| 163 | W5 | `s07_draygon` | Draygon's Room (`0xDA60→0xD78F`) | 3984f | 3485f | **-499f** | 2978f | 2760f | 2589f | **+507f** | 3746f (r210) | `play_draygon_to_precious` | V11 draygon_clean exits to SJ room; PRKD exits back to Precious |
| 164 | W6 | `s08_g4` | The Precious Room (`0xD78F→0xD72A`) | 325f | 325f | 0f | 336f | 156f | 410f | -11f | 354f (r214) | `play_prkd_precious_return` |  |
| 165 | W6 | `s08_g4` | Colosseum (`0xD72A→0xD913`) | 1305f | 1305f | 0f | 507f | 331f | 856f | **+798f** | 2309f (r215) | `play_prkd_colosseum_return` |  |
| 166 | W6 | `s08_g4` | Halfie Climb Room (`0xD913→0xD7E4`) | 331f | 331f | 0f | 340f | 163f | — | -9f | — | `play_prkd_halfie_to_botwoon_etank` |  |
| 167 | W6 | `s08_g4` | Botwoon Energy Tank Room (`0xD7E4→0xD95E`) | 535f | 436f | -99f | 365f | 200f | — | +71f | — | `play_prkd_botwoon_etank_return` |  |
| 168 | W6 | `s08_g4` | Botwoon's Room (`0xD95E→0xD617`) | 354f | 331f | -23f | 253f | 79f | — | +78f | — | `play_prkd_botwoon_room_return` |  |
| 169 | W6 | `s08_g4` | Botwoon Hallway (`0xD617→0xD5A7`) | 481f | 491f | +10f | 444f | 270f | — | +47f | — | `play_prkd_botwoon_hallway_return` |  |
| 170 | W6 | `s08_g4` | Aqueduct (`0xD5A7→0xD1A3`) | 597f | 548f | -49f | 396f | 224f | — | +152f | — | `play_prkd_aqueduct_return` |  |
| 171 | W6 | `s08_g4` | Crab Shaft (`0xD1A3→0xD0B9`) | 444f | 432f | -12f | 380f | 173f | — | +52f | — | `play_prkd_crab_shaft_return` |  |
| 172 | W6 | `s08_g4` | Mt. Everest (`0xD0B9→0xD104`) | 1081f | 684f | **-397f** | 472f | 305f | — | +212f | — | `play_prkd_everest_to_red_fish` |  |
| 173 | W6 | `s08_g4` | Red Fish Room (`0xD104→0xA322`) | 762f | 1009f | +247f | 655f | 421f | — | **+354f** | — | `play_prkd_red_fish_to_caterpillar` |  |
| 174 | W6 | `s08_g4` | Caterpillar Room (`0xA322→0x962A`) | 924f | 940f | +16f | 842f | 699f | — | +98f | 1093f (r303) | `play_prkd_caterpillar_from_red_fish` | V11 r303 has SJ (PRKD enters from Red Fish) |
| 175 | W6 | `s08_g4` | Red Brinstar Elevator Room (`0x962A→0x948C`) | 342f | 343f | +1f | 315f | 150f | — | +28f | 399f (r304) | `play_elevator_to_kihunter_bombed` |  |
| 176 | W6 | `s08_g4` | Crateria Kihunter Room (`0x948C→0x95D4`) | 500f | 498f | -2f | 387f | 235f | 298f | +111f | 700f (r305) | `play_prkd_crateria_kihunter_return` |  |
| 177 | W6 | `s08_g4` | Crateria Tube (`0x95D4→0x91F8`) | 295f | 295f | 0f | 269f | 25f | 177f | +26f | 296f (r306) | `tourian.crateria_tube_return` |  |
| 178 | W6 | `s08_g4` | Landing Site (`0x91F8→0x92FD`) | 1601f | 1519f | -82f | 461f | 233f | 407f | **+1058f** | 1600f (r307) | `play_prkd_landing_site_gunship_refill` | V11 Gunship refill |
| 179 | W6 | `s08_g4` | Parlor and Alcatraz (`0x92FD→0x990D`) | 680f | 680f | 0f | 472f | 310f | 399f | +208f | 716f (r308) | `play_prkd_parlor_to_terminator` |  |
| 180 | W6 | `s08_g4` | Terminator Room (`0x990D→0x99BD`) | 415f | 415f | 0f | 370f | 191f | 331f | +45f | 425f (r309) | `tourian.terminator_to_green_pirates` |  |
| 181 | W6 | `s08_g4` | Green Pirates Shaft (`0x99BD→0xA5ED`) | 647f | 647f | 0f | 706f | 552f | 501f | -59f | 647f (r310) | `tourian.green_pirates_fast` |  |
| 182 | W6 | `s08_g4` | Statues Hallway (`0xA5ED→0xA66A`) | 392f | 392f | 0f | 406f | 189f | 339f | -14f | 392f (r311) | `tourian.statues_hallway_sprint` |  |
| 183 | W6 | `s08_g4` | Statues Room (`0xA66A→0xDAAE`) | 3233f | 3234f | +1f | 3278f | 3070f | 3121f | -44f | 3234f (r312) | `tourian.statues_room_to_tourian` |  |
| 184 | W6 | `s09_big_boy` | Tourian First Room (`0xDAAE→0xDAE1`) | 887f | 887f | 0f | 755f | 598f | 789f | +132f | 887f (r313..315) | `tourian.first_room_direct` |  |
| 185 | W6 | `s09_big_boy` | Metroid Room 1 (`0xDAE1→0xDB31`) | 581f | 581f | 0f | 630f | 470f | 493f | -49f | — | `play_metroid_room_1_searched` | bundled in V11 r316..319 (2,128f vs PRKD R185-R188 = 2,064f) |
| 186 | W6 | `s09_big_boy` | Metroid Room 2 (`0xDB31→0xDB7D`) | 485f | 485f | 0f | 379f | 208f | 290f | +106f | — | `play_metroid_room_2_searched` | bundled in V11 r316..319 |
| 187 | W6 | `s09_big_boy` | Metroid Room 3 (`0xDB7D→0xDBCD`) | 594f | 591f | -3f | 561f | 400f | 524f | +30f | — | `play_metroid_room_3_searched` | bundled in V11 r316..319 |
| 188 | W6 | `s09_big_boy` | Metroid Room 4 (`0xDBCD→0xDC19`) | 513f | 548f | +35f | 582f | 372f | 402f | -34f | 2128f (r316..319) | `play_metroid_room_4_searched` | V11 r316..319 (2,128f for R185-R188 vs PRKD 2,064f) |
| 189 | W6 | `s09_big_boy` | Tourian Hopper Room (`0xDC19→0xDC65`) | 415f | 292f | **-123f** | 273f | 108f | 291f | +19f | 303f (r320) | `play_hopper_room_searched` |  |
| 190 | W6 | `s09_big_boy` | Dust Torizo Room (`0xDC65→0xDCB1`) | 277f | 286f | +9f | 274f | 101f | 252f | +12f | 271f (r321) | `play_dust_torizo_searched` |  |
| 191 | W6 | `s09_big_boy` | Big Boy Room (`0xDCB1→0xDCFF`) | 2578f | 1711f | **-867f** | 1527f | 1319f | 1392f | +184f | 3191f (r322..323) | `play_big_boy_skip` |  |
| 192 | W6 | `s10_ship` | Seaweed Room (`0xDCFF→0xDDC4`) | 1158f | 314f | **-844f** | 307f | 115f | 324f | +7f | 259f (r326) | `play_seaweed_to_eye_after_skip` | V11 r326 is direct (259f); with Recharge r324+325+326 = 1,132f |
| 193 | W6 | `s10_ship` | Tourian Eye Door Room (`0xDDC4→0xDDF3`) | 618f | 618f | 0f | 581f | 422f | 534f | +37f | 573f (r327) | `play_eye_door_searched` |  |
| 194 | W6 | `s10_ship` | Rinka Shaft (`0xDDF3→0xDD58`) | 445f | 445f | 0f | 294f | 116f | 266f | +151f | 406f (r328..330) | `tourian.rinka_shaft_direct` |  |
| 195 | W6 | `s10_ship` | Mother Brain Room (`0xDD58→0xDE4D`) | 16098f | 15402f | **-696f** | 14667f | 14503f | 10190f | **+735f** | 13799f (r331+332) | `play_mother_brain_full_wide` | V11 r331+332 has Plasma Beam (PRKD has Spazer) |
| 196 | W7 | `s10_ship` | Tourian Escape Room 1 (`0xDE4D→0xDE7A`) | 280f | 271f | -9f | 305f | 130f | 266f | -34f | 293f (r333) | `escape.room1_tas` |  |
| 197 | W7 | `s10_ship` | Tourian Escape Room 2 (`0xDE7A→0xDEA7`) | 257f | 259f | +2f | 270f | 96f | 244f | -11f | 257f (r334) | `escape.room2_tas` |  |
| 198 | W7 | `s10_ship` | Tourian Escape Room 3 (`0xDEA7→0xDEDE`) | 625f | 448f | **-177f** | 542f | 368f | 435f | -94f | 440f (r335) | `play_tourian_escape_three_any` |  |
| 199 | W7 | `s10_ship` | Tourian Escape Room 4 (`0xDEDE→0x96BA`) | 1585f | 1574f | -11f | 1149f | 960f | 1012f | **+425f** | 1204f (r336) | `escape.room4_nosj` |  |
| 200 | W7 | `s10_ship` | Climb (`0x96BA→0x92FD`) | 579f | 497f | -82f | 483f | 318f | 481f | +14f | 498f (r337) | `escape.climb_spark` | V11 escape.climb_spark |
| 201 | W7 | `s10_ship` | Parlor and Alcatraz (`0x92FD→0x91F8`) | 745f | 724f | -21f | 703f | 546f | 573f | +21f | 728f (r338) | `escape.parlor_beam` |  |
| 202 | W7 | `s10_ship` | Landing Site (`0x91F8→Ship`) | 944f | 822f | **-122f** | 890f | 892f | 286f | -68f | 875f (r339) | `play_ship_launch_searched` |  |
